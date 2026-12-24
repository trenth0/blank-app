"""AASC Tranche V-B: comprehensive operating, dependence and financing attribution (opt-in).

Exact Shapley attribution, over the IDENTICAL random innovations of an approved AASC run, of the
change in model-implied credit outcomes from the approved reference evaluation to a set of
SENSITIVITY COUNTERFACTUAL alternatives (docs/AASC_TRANCHE_VB.md, decisions AASC-T5B-D1..):

- players (K <= 7): one per changed stochastic driver's marginal calibration (all periods), the
  whole latent correlation matrix, the common persistence phi in [0, 1), and grouped supported
  financing terms;
- coalitions: the empty and financing-only coalitions are evaluated through the Tranche IV route
  itself (evaluate on the approved run); coalitions with an operating player regenerate the
  operating paths from the SAME seeded innovations (verbatim copy of joint._generate's loop) with
  the coalition's cells, factor and phi, and run the shared deterministic core (evaluate.execute)
  with full same-path parity on every path;
- dependence coupling: an alternative matrix uses the Procrustes alignment of its pivoted-Cholesky
  factor to the reference factor (the factor of R1 closest to the reference factor; Bures distance);
  an unchanged matrix uses the reference factor itself;
- gates: the counterfactual generator must reproduce the approved run's path digest and mapped
  inputs bit-for-bit; the empty coalition must be the supplied reference evaluation (same id);
- outputs: horizon default frequency, borrower EL, lender EL and (only when every path of every
  coalition is resolved and representable) expected lender NPV; per-path efficiency, one-at-a-time
  effects, interactions and sampling uncertainty from the i.i.d. per-path contributions.

Alternatives are labelled SENSITIVITY COUNTERFACTUAL, validated and fingerprinted. They are never
written to a ledger, never approved, never executable and never saved in a package. All results are
model-implied sensitivity estimates for a synthetic borrower: not calibrated default probabilities,
ratings or causal explanations. Not imported by credit_engine.aasc or any production module.
"""
import copy
import importlib
import json
import math
from fractions import Fraction
from itertools import combinations

from .. import dependence as D
from .. import joint as J
from .. import methods as M
from ...contracts.hashing import canonical_json, sha256
from ..schema import AascError
from .baseline import AascCreditError
from .lender import SAFE_DIRECT
from .mapping import MAPPING

ATTRIBUTION_FORMAT = 'AASC-ATTRIBUTION-2'
SPEC_FORMAT = 'AASC-COUNTERFACTUAL-SPEC-1'
LABEL = 'SENSITIVITY COUNTERFACTUAL'
ATTRIBUTION_METHOD = 'AASC-COMPREHENSIVE-SHAPLEY-1'
COUPLING = 'procrustes-aligned-pivoted-cholesky-1'
MAX_PLAYERS = 7
MAX_PATH_EVALUATIONS = 128_000
SIGMA_TOL = 1e-10            # singular values <= SIGMA_TOL * max(1, sigma_max) are zero
ORTHO_TOL = 1e-12            # max |Q'Q - I| allowed for the alignment rotation
EFFICIENCY_TOL = 1e-9
METRICS = ('horizon_default_frequency', 'borrower_expected_loss', 'lender_expected_loss',
           'lender_expected_npv')
METRIC_LABELS = dict(horizon_default_frequency='Horizon default frequency',
                     borrower_expected_loss='Borrower expected loss (USD m)',
                     lender_expected_loss='Lender expected loss (USD m)',
                     lender_expected_npv='Expected lender NPV (USD m)')
NOTICE = ('SENSITIVITY COUNTERFACTUAL attribution: model-implied sensitivity estimates for a '
          'synthetic borrower under stated alternative assumptions; population contributions, '
          'not causal explanations; not calibrated default probabilities, ratings or advice.')
_KEEP = object()
_ISSUED_ARTIFACTS = set()    # integrity digests of artifacts issued in this process (AASC-VB-R02)
INTEGRITY_METHOD = ('sha256 of the canonical JSON of the artifact without this field: detects '
                    'alteration after issue; not a signature and no authorship claim')


def _E():
    return importlib.import_module(__package__ + '.evaluate')


def methodology():
    E = _E()
    return dict(attribution=ATTRIBUTION_METHOD, coupling=COUPLING, generator=D.RNG_IMPL,
                engine_model=E.MODEL_VERSION)


# ------------------------------------------------------------------ exact Shapley core
def _subsets(K):
    return [tuple(c) for r in range(K + 1) for c in combinations(range(K), r)]


def _weights(K):
    f = math.factorial
    return {s: Fraction(f(s) * f(K - s - 1), f(K)) for s in range(K)}


def shapley(K, per_sub, floors=None):
    """Exact per-path Shapley values from per-path coalition values ``per_sub`` ({sorted index
    tuple: [n floats]} for all 2^K coalitions). Same arithmetic as the Tranche IV attribution
    (exact fractional weights, same coalition order). Returns dict(phi=[K][n],
    efficiency_max_relative_error). Efficiency per path: |sum phi - (v(all) - v({}))| /
    max(floor_i, |v(all) - v({})|), floor_i = 1 (the Tranche IV criterion); for values divided by a
    per-path scale s_i the caller passes floor_i = 1 / s_i, which is the SAME criterion in the
    original units (AASC-VB-R01)."""
    subs = _subsets(K)
    n = len(per_sub[()])
    W = _weights(K)
    phi = [[0.0] * n for _ in range(K)]
    for k in range(K):
        row = phi[k]
        for sub in subs:
            if k in sub:
                continue
            w = float(W[len(sub)])
            a, b = per_sub[tuple(sorted(sub + (k,)))], per_sub[sub]
            for i in range(n):
                row[i] += w * (a[i] - b[i])
    full = tuple(range(K))
    worst = 0.0
    for i in range(n):
        tot = per_sub[full][i] - per_sub[()][i]
        got = math.fsum(phi[k][i] for k in range(K))
        fl = 1.0 if floors is None else floors[i]
        worst = max(worst, abs(got - tot) / max(fl, abs(tot)))
    return dict(phi=phi, efficiency_max_relative_error=worst)


UNC_METHOD = 'normal approximation over i.i.d. per-path contributions (sampling only)'


def _real(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _finite(x):
    return _real(x) and math.isfinite(x)


def _moments(xs):
    """(mean, standard error of the mean, scale) with the scale-safe rule of lender._dist
    (AASC-IV-R09): |x| <= SAFE_DIRECT (1e150) uses the direct sums (bit-identical to the original
    formulas); larger finite values are divided by the largest magnitude G first and the mean and
    standard error are returned in units of G (scale = G), so no square is ever formed outside
    [0, 4]. Values must be finite."""
    n = len(xs)
    G = max(abs(x) for x in xs)
    y, scale = (xs, 1.0) if G <= SAFE_DIRECT else ([x / G for x in xs], G)
    m = math.fsum(y) / n
    var = math.fsum((x - m) ** 2 for x in y) / (n - 1) if n > 1 else 0.0
    return m, math.sqrt(var / n), scale


def uncertainty(xs, z):
    """Mean of i.i.d. per-path contributions with its standard error and a normal interval
    (Monte Carlo sampling uncertainty only). Scale-safe (AASC-VB-R01): ordinary values use the
    direct formulas unchanged; values above 1e150 in magnitude are normalised first. A quantity
    that is still not representable as a float is None with ``reason``; nothing is raised and no
    NaN or infinity is returned."""
    n = len(xs)
    out = dict(estimate=None, standard_error=None, lower=None, upper=None, paths=n,
               distinguishable_from_zero=None, method=UNC_METHOD, reason=None)
    if n == 0:
        out['reason'] = 'no values'
        return out
    bad = sum(1 for x in xs if not _finite(x))
    if bad:
        out['reason'] = f'numerical_failure: {bad} of {n} values are not finite'
        return out
    m, se, g = _moments(xs)
    lo, hi = m - z * se, m + z * se
    if g == 1.0:
        est, sev, lov, hiv = m, se, lo, hi
    else:
        est, sev, lov, hiv = m * g, se * g, lo * g, hi * g
    why = []
    if not math.isfinite(est):
        est = None
        why.append('mean')
    if not math.isfinite(sev):
        sev = None
        why.append('standard error')
    if not (math.isfinite(lov) and math.isfinite(hiv)):
        lov = hiv = None
        why.append('interval')
    out.update(estimate=est, standard_error=sev, lower=lov, upper=hiv,
               distinguishable_from_zero=None if lov is None else (lov > 0.0 or hiv < 0.0))
    if why:
        out['reason'] = ('numerical_failure: ' + ', '.join(why) + ' not representable as a float '
                         f'(largest |value| {max(abs(x) for x in xs):.3g})')
    return out


# ------------------------------------------------------------------ dependence coupling
def _pad(c, N):
    return [list(map(float, row)) + [0.0] * (N - len(row)) for row in c]


def _unit(v):
    nrm = math.sqrt(math.fsum(x * x for x in v))
    return [x / nrm for x in v], nrm


def _orth(v, basis):
    """v minus its projections on the orthonormal ``basis`` (modified Gram-Schmidt, twice)."""
    w = list(v)
    for _ in range(2):
        for b in basis:
            d = math.fsum(x * y for x, y in zip(w, b))
            w = [x - d * y for x, y in zip(w, b)]
    return w


def svd_jacobi(a):
    """One-sided (Hestenes) Jacobi SVD of a square matrix: (U columns, singular values, V
    columns), descending, with A = U S V'. Deterministic pure Python; singular values are
    computed directly from orthogonalised columns (no squaring of the condition number), so a
    zero singular value is returned at rounding level."""
    n = len(a)
    U = [list(map(float, row)) for row in a]                 # columns are rotated in place
    V = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for _ in range(100):
        rotated = False
        for p in range(n - 1):
            for q in range(p + 1, n):
                alpha = math.fsum(U[i][p] ** 2 for i in range(n))
                beta = math.fsum(U[i][q] ** 2 for i in range(n))
                gamma = math.fsum(U[i][p] * U[i][q] for i in range(n))
                if gamma == 0.0 or abs(gamma) <= 1e-15 * math.sqrt(alpha * beta):
                    continue
                rotated = True
                zeta = (beta - alpha) / (2.0 * gamma)
                t = math.copysign(1.0, zeta) / (abs(zeta) + math.sqrt(1.0 + zeta * zeta))
                c = 1.0 / math.sqrt(1.0 + t * t)
                sn = c * t
                for M_ in (U, V):
                    for i in range(n):
                        x, y = M_[i][p], M_[i][q]
                        M_[i][p], M_[i][q] = c * x - sn * y, sn * x + c * y
        if not rotated:
            break
    sig = [math.sqrt(math.fsum(U[i][j] ** 2 for i in range(n))) for j in range(n)]
    order = sorted(range(n), key=lambda j: -sig[j])
    us = [[U[i][j] / sig[j] if sig[j] > 0 else 0.0 for i in range(n)] for j in order]
    vs = [[V[i][j] for i in range(n)] for j in order]
    return us, [sig[j] for j in order], vs


def procrustes_align(f1, c0p):
    """The rotation of the factor ``f1`` (n x m, m <= N) closest to the target ``c0p`` (n x N):
    F = f1p Q*, Q* = U V' from the SVD f1p' c0p = U S V' (orthogonal Procrustes), by the
    deterministic one-sided Jacobi SVD. Singular values <= SIGMA_TOL * max(1, s_max) are zero;
    their U columns are replaced by Gram-Schmidt completion over the standard basis in index
    order (deterministic); the retained U columns are re-orthonormalised."""
    n, N = len(c0p), len(c0p[0])
    if any(len(r) > N for r in f1):
        raise AascCreditError('procrustes_align: the factor has more columns than the target')
    f1p = _pad(f1, N)
    Mx = [[math.fsum(f1p[i][a] * c0p[i][b] for i in range(n)) for b in range(N)]
          for a in range(N)]
    u0, sig, vs = svd_jacobi(Mx)
    tol = SIGMA_TOL * max(1.0, sig[0])
    us, basis = [None] * N, []
    for idx in range(N):
        if sig[idx] > tol:
            u, _ = _unit(_orth(u0[idx], basis))
            us[idx] = u
            basis.append(u)
    e_idx = 0
    for idx in range(N):
        if us[idx] is not None:
            continue
        while True:
            e = [1.0 if r == e_idx else 0.0 for r in range(N)]
            e_idx += 1
            w = _orth(e, basis)
            u, nrm = _unit(w) if math.fsum(x * x for x in w) > 0 else (None, 0.0)
            if nrm > 1e-8:
                break
        us[idx] = u
        basis.append(u)
    Q = [[math.fsum(us[j][a] * vs[j][b] for j in range(N)) for b in range(N)] for a in range(N)]
    F = [[math.fsum(f1p[i][a] * Q[a][b] for a in range(N)) for b in range(N)] for i in range(n)]
    ortho = max(abs(math.fsum(Q[k][a] * Q[k][b] for k in range(N)) - (1.0 if a == b else 0.0))
                for a in range(N) for b in range(N))
    dist = math.sqrt(math.fsum((F[i][b] - c0p[i][b]) ** 2 for i in range(n) for b in range(N)))
    return dict(factor=F, rotation=Q, singular_values=sig, orthogonality_error=ortho,
                procrustes_distance=dist, zero_singular_values=sum(1 for x in sig if x <= tol))


def _same_matrix(a, b):
    return [list(map(float, r)) for r in a] == [list(map(float, r)) for r in b]


def aligned_factor(drivers, r0, r1):
    """Factor used for the alternative matrix r1 (n x columns): the reference pivoted-Cholesky
    factor itself when r1 equals r0 entry for entry (identity rule); otherwise the Procrustes
    alignment of r1's pivoted-Cholesky factor to the zero-padded reference factor. r1 must pass
    dependence.matrix_report (no repair). Reconstruction, orthogonality and the distance to the
    reference factor are reported and checked."""
    rep0 = D.matrix_report(list(drivers), r0)
    if rep0['status'] != 'ok':
        raise AascCreditError(['reference correlation matrix not factorable'] + rep0['problems'])
    rep1 = D.matrix_report(list(drivers), r1)
    if rep1['status'] != 'ok':
        raise AascCreditError(['alternative correlation matrix refused (no repair, no '
                               'projection, no jitter)'] + rep1['problems'])
    if _same_matrix(r0, r1):
        return dict(identity=True, factor=rep0['factor'], columns=rep0['rank'],
                    rank=rep0['rank'], reference_rank=rep0['rank'], procrustes_distance=0.0,
                    orthogonality_error=0.0, reconstruction_error=rep0['reconstruction_error'],
                    singular_values=None, zero_singular_values=0, warnings=rep1['warnings'],
                    fingerprint=sha256(canonical_json(rep0['factor'])))
    N = len(drivers)
    res = procrustes_align(rep1['factor'], _pad(rep0['factor'], N))
    F = res['factor']
    recon = max(abs(math.fsum(F[i][q] * F[j][q] for q in range(N)) - r1[i][j])
                for i in range(N) for j in range(N))
    if recon > D.RECON_TOL:
        raise AascCreditError(f'aligned factor reconstruction error {recon:.3g} exceeds '
                              f'{D.RECON_TOL:g}: refused')
    if res['orthogonality_error'] > ORTHO_TOL:
        oe = res['orthogonality_error']
        raise AascCreditError(f'alignment rotation not orthogonal ({oe:.3g}): refused')
    return dict(identity=False, factor=F, columns=N, rank=rep1['rank'],
                reference_rank=rep0['rank'], procrustes_distance=res['procrustes_distance'],
                orthogonality_error=res['orthogonality_error'], reconstruction_error=recon,
                singular_values=res['singular_values'],
                zero_singular_values=res['zero_singular_values'], warnings=rep1['warnings'],
                fingerprint=sha256(canonical_json(F)))


# ------------------------------------------------------------------ counterfactual specification
def _run_driver(run, driver):
    if driver not in run.drivers:
        extra = ' (fixed drivers have no stochastic shape to change)' \
            if driver in run.fixed_drivers else ''
        raise AascCreditError(f'{driver} is not a stochastic driver of the run{extra}: it cannot '
                              'be a marginal player')


def uniform_marginal(run, ledger, driver, percentiles=_KEEP, spec_changes=None):
    """Alternative calibration entries for ``driver`` in every run period, built from the
    approved reference calibration of each period: percentiles replaced (or kept when omitted;
    None = no percentiles, for a deterministic method) and spec keys replaced by
    ``spec_changes``. The approved forecast values are never changed."""
    _run_driver(run, driver)
    out = {}
    for p in run.periods:
        cell = run.cell(driver, p)
        ev = ledger.anchors.event(cell['anchor_seq'])
        spec = copy.deepcopy(ev['spec'])
        spec.update(copy.deepcopy(spec_changes or {}))
        pct = copy.deepcopy(ev['percentiles']) if percentiles is _KEEP else \
            copy.deepcopy(percentiles)
        out[str(p)] = dict(percentiles=pct, spec=spec)
    return out


def spec_fingerprint(doc):
    return sha256(canonical_json({k: v for k, v in doc.items() if k != 'fingerprint'}))


def _alt_cell(run, driver, p, entry):
    """(dist, problems) for one alternative cell under the run's approved forecast values."""
    cell = run.cell(driver, p)
    vals, pct, spec = cell['values'], entry.get('percentiles'), entry.get('spec')
    res = M.calibrate(driver, vals, pct, spec)
    if res['status'] != 'ok':
        return None, [f'marginal:{driver} period {p}: the alternative cannot be calibrated '
                      f'({res["status"]}): ' + '; '.join(res.get('problems', []))]
    dist = res['dist']
    if isinstance(dist, M.Deterministic) != bool(cell['deterministic']):
        return None, [f'marginal:{driver} period {p}: the stochastic/fixed layout must be '
                      f'preserved (reference cell is '
                      f'{"deterministic" if cell["deterministic"] else "stochastic"})']
    e = M.eligibility(driver, vals, pct, spec, approval='sensitivity counterfactual (never '
                                                         'approved)')
    p_ = [f'marginal:{driver} period {p}: economic: {r}' for r in e['economic']['reasons']]
    p_ += [f'marginal:{driver} period {p}: numerical: {r}' for r in e['numerical']['reasons']]
    return (None if p_ else dist), p_


_PCT_KEYS = ('bear', 'base', 'bull')
_ENTRY_KEYS = ('percentiles', 'spec')


def _tname(x):
    return type(x).__name__


def matrix_input_problems(matrix, drivers):
    """Shape and type of an alternative correlation matrix BEFORE any conversion (AASC-VB-R03):
    a list of len(drivers) rows, each a list of len(drivers) finite real numbers (bool, str, None
    and other types are refused, never coerced). None means 'unchanged'. Positive
    semidefiniteness and the unit diagonal are checked afterwards by dependence.matrix_report."""
    N = len(drivers)
    if matrix is None:
        return []
    if not isinstance(matrix, (list, tuple)):
        return [f'dependence:matrix must be a list of {N} rows in driver order '
                f'({", ".join(drivers)}), got {_tname(matrix)} {matrix!r:.40}']
    if len(matrix) != N:
        return [f'dependence:matrix needs {N} rows (driver order {", ".join(drivers)}), got '
                f'{len(matrix)}']
    p = []
    for i, row in enumerate(matrix):
        if not isinstance(row, (list, tuple)) or len(row) != N:
            p.append(f'dependence:matrix row {i + 1} must be a list of {N} real numbers, got '
                     f'{_tname(row)} {row!r:.40}')
            continue
        for j, v in enumerate(row):
            if not _finite(v):
                p.append(f'dependence:matrix row {i + 1}, column {j + 1}: {v!r:.30} is not a '
                         f'finite real number ({_tname(v)}; strings and booleans are not '
                         'converted)')
    return p


def persistence_input_problems(phi):
    if phi is None:
        return []
    if not _real(phi):
        return [f'persistence phi must be a real number in [0, 1), got {_tname(phi)} '
                f'{phi!r:.30} (strings and booleans are not converted)']
    if not (math.isfinite(phi) and 0.0 <= phi < 1.0):
        return [f'persistence phi must be a real number in [0, 1), got {phi!r}']
    return []


def marginals_input_problems(marginals, run):
    """Container shape and types of the marginal players (AASC-VB-R03): {driver id (str): {period
    (str): {'percentiles': {bear, base, bull: finite real} | None, 'spec': dict}}}."""
    if marginals is None:
        return []
    if not isinstance(marginals, dict):
        return [f'marginals must be a mapping driver -> per-period alternatives, got '
                f'{_tname(marginals)} {marginals!r:.40}']
    p, periods = [], {str(t) for t in run.periods}
    for d, entries in marginals.items():
        if not isinstance(d, str):
            p.append(f'marginal driver ids must be strings, got {_tname(d)} {d!r:.30}')
            continue
        if d not in run.drivers:
            p.append(f'marginal:{d}: {d} is not a stochastic driver of the run: it cannot be a '
                     'marginal player')
            continue
        if not isinstance(entries, dict) or set(entries) != periods:
            p.append(f'marginal:{d} needs one alternative per run period {run.periods} (keys '
                     f'"{", ".join(sorted(periods))}"), got {_tname(entries)} {entries!r:.40}')
            continue
        for t in sorted(entries, key=lambda x: int(x) if x.isdigit() else 0):
            e = entries[t]
            where = f'marginal:{d} period {t}'
            if not isinstance(e, dict) or set(e) - set(_ENTRY_KEYS) or 'spec' not in e:
                p.append(f'{where}: an alternative is {{"percentiles", "spec"}}, got '
                         f'{_tname(e)} {e!r:.40}')
                continue
            if not isinstance(e['spec'], dict):
                p.append(f'{where}: spec must be a mapping, got {_tname(e["spec"])}')
            pct = e.get('percentiles')
            if pct is None:
                continue
            if not isinstance(pct, dict) or set(pct) - set(_PCT_KEYS) or not pct:
                p.append(f'{where}: percentiles must be a mapping of bear/base/bull to numbers, '
                         f'got {_tname(pct)} {pct!r:.40}')
                continue
            for k, v in pct.items():
                if not _finite(v):
                    p.append(f'{where}: percentile {k} = {v!r:.20} is not a finite real number '
                             f'({_tname(v)}; strings and booleans are not converted)')
    return p


def spec_problems(doc, run, ledger):
    p = []
    if not isinstance(doc, dict) or doc.get('format') != SPEC_FORMAT:
        return [f'not a {SPEC_FORMAT} document']
    if doc.get('label') != LABEL:
        p.append(f'the specification must be labelled {LABEL}')
    for k in ('by', 'rationale'):
        if not (isinstance(doc.get(k), str) and doc[k].strip()):
            p.append(f'{k} is required')
    if doc.get('reference_run_id') != run.run_id:
        p.append('the specification belongs to another run')
    if doc.get('reference_dependence_spec_fingerprint') != \
            run.record['dependence_spec_fingerprint']:
        p.append('the specification was built on another dependence specification')
    shape = (marginals_input_problems(doc.get('marginals'), run)
             + matrix_input_problems(doc.get('matrix'), list(run.drivers))
             + persistence_input_problems(doc.get('persistence_phi')))
    if shape:
        return p + shape
    for d, entries in sorted((doc.get('marginals') or {}).items()):
        for t in run.periods:
            p += _alt_cell(run, d, t, entries[str(t)])[1]
    if doc.get('matrix') is not None:
        rep = D.matrix_report(run.drivers, doc['matrix'])
        if rep['status'] != 'ok':
            p += ['dependence:matrix: ' + x for x in rep['problems']]
    phi = doc.get('persistence_phi')
    if phi is not None:
        per = dict(run.spec['persistence'], phi=phi)
        p += ['persistence phi: ' + x for x in D.persistence_problems(per)]
    return p


def counterfactual_spec(run, ledger, by, rationale, marginals=None, matrix=None,
                        persistence_phi=None):
    """A validated, fingerprinted SENSITIVITY COUNTERFACTUAL specification. Never written to any
    ledger; never an approval. Inputs are type-checked BEFORE conversion (AASC-VB-R03):
    malformed inputs are refused with AascCreditError and reasons, never coerced."""
    shape = (marginals_input_problems(marginals, run)
             + matrix_input_problems(matrix, list(run.drivers))
             + persistence_input_problems(persistence_phi))
    if shape:
        raise AascCreditError(['counterfactual specification refused'] + shape)
    doc = dict(format=SPEC_FORMAT, label=LABEL, by=by, rationale=rationale,
               reference_run_id=run.run_id,
               reference_dependence_spec_fingerprint=run.record['dependence_spec_fingerprint'],
               marginals={d: copy.deepcopy(marginals[d]) for d in sorted(marginals or {})},
               matrix=None if matrix is None else [[float(v) for v in r] for r in matrix],
               persistence_phi=None if persistence_phi is None else float(persistence_phi),
               note=NOTICE)
    p = spec_problems(doc, run, ledger)
    if p:
        raise AascCreditError(['counterfactual specification refused'] + p)
    doc['fingerprint'] = spec_fingerprint(doc)
    return doc


def alternative_cells(run, ledger, doc):
    out = {}
    for d, entries in (doc.get('marginals') or {}).items():
        out[d] = {}
        for t in run.periods:
            dist, p = _alt_cell(run, d, t, entries[str(t)])
            if p:
                raise AascCreditError(['counterfactual specification refused'] + p)
            out[d][t] = dist
    return out


def players_of(run, doc, groups=()):
    """Player ids in canonical order: marginals (run driver order), matrix, persistence,
    financing groups (given order)."""
    ids = [f'marginal:{d}' for d in run.drivers if d in (doc.get('marginals') or {})]
    if doc.get('matrix') is not None:
        ids.append('dependence:matrix')
    if doc.get('persistence_phi') is not None:
        ids.append('persistence:phi')
    return ids + [f'financing:{g.id}' for g in groups]


# ------------------------------------------------------------------ counterfactual generation
def _generate_cf(dists, drivers, periods, c, rank, phi, seed, n_paths):
    """Verbatim copy of joint._generate's loop with the factor, phi and cells as inputs (same
    RNG, consumption order and arithmetic; the reference parameters reproduce the run's digest,
    which is checked at run time)."""
    N, T = len(drivers), len(periods)
    a = math.sqrt(1.0 - phi * phi)
    rng = D.LatentRng(seed)
    lat, val = D.new_values_array(n_paths * T * N), D.new_values_array(n_paths * T * N)
    for k in range(n_paths):
        prev = None
        for t in range(T):
            e = [rng.normal() for _ in range(N)]
            w = [math.fsum(c[i][q] * e[q] for q in range(rank)) for i in range(N)]
            z = w if prev is None else [phi * prev[i] + a * w[i] for i in range(N)]
            base = (k * T + t) * N
            for i in range(N):
                zi = z[i]
                if not math.isfinite(zi):
                    raise AascError(f'path {k}, period {periods[t]}, {drivers[i]}: non-finite '
                                    'latent shock')
                lat[base + i] = zi
                val[base + i] = D.latent_value(dists[t][i], zi)
            prev = z
    for t, p in enumerate(periods):
        for i, d in enumerate(drivers):
            col = [val[(k * T + t) * N + i] for k in range(n_paths)]
            try:
                M.validate_draws(dists[t][i], col)
            except AascError as e:
                raise AascError([f'{d}, period {p}: per-draw validation failed (nothing is '
                                 'clipped, dropped or redrawn)'] + e.problems)
    return lat, val


def _parameters(run, ledger, doc, on, alt=None, factor=None):
    """(dists, factor, columns, phi) of the coalition whose operating players are ``on``."""
    drivers, periods = run.drivers, run.periods
    dists = [[run.cell(d, p)['dist'] for d in drivers] for p in periods]
    if alt is None:
        alt = alternative_cells(run, ledger, doc)
    for d in drivers:
        if f'marginal:{d}' in on:
            i = drivers.index(d)
            for t, p in enumerate(periods):
                dists[t][i] = alt[d][p]
    spec = run.spec
    if 'dependence:matrix' in on:
        f = factor or aligned_factor(drivers, spec['matrix'], doc['matrix'])
        c, cols = f['factor'], f['columns']
    else:
        rep = D.matrix_report(drivers, spec['matrix'])
        c, cols = rep['factor'], rep['rank']
    phi = float(doc['persistence_phi']) if 'persistence:phi' in on else \
        float(spec['persistence']['phi'])
    return dists, c, cols, phi


def generate(run, ledger, doc, players=(), seed=None, alt=None, factor=None):
    """Counterfactual operating paths for the operating ``players`` that are on, from the run's
    own seeded innovations (or ``seed`` for the independent-innovation study)."""
    on = set(players)
    dists, c, cols, phi = _parameters(run, ledger, doc, on, alt, factor)
    rec = run.record
    lat, val = _generate_cf(dists, run.drivers, run.periods, c, cols, phi,
                            rec['seed'] if seed is None else seed, rec['n_paths'])
    return dict(latent=lat, values=val, path_digest=J._digest(lat, val),
                factor_fingerprint=sha256(canonical_json(c)), phi=phi)


def _inputs_from(values, run, baseline):
    """PathMapper semantics for counterfactual arrays."""
    H = baseline['horizon_years']
    drivers, periods = run.drivers, run.periods
    N, T = len(drivers), len(periods)
    stoch = [d for d in drivers if d in MAPPING]
    cols = {d: drivers.index(d) for d in stoch}
    tix = [periods.index(t) for t in range(1, H + 1)]
    base = {d: list(v) for d, v in baseline['operating'].items()}

    def inputs_of(k):
        out = {}
        for d in MAPPING:
            if d in cols:
                out[d] = [values[(k * T + t) * N + cols[d]] for t in tix]
            else:
                out[d] = list(base[d])
        return out
    return inputs_of


# ------------------------------------------------------------------ per-path metrics
def _vectors(paths, settings, H):
    from .lender import npv
    out = dict(horizon_default_frequency=[
        1.0 if p['outcome']['default_year'] is not None and p['outcome']['default_year'] <= H
        else 0.0 for p in paths],
        borrower_expected_loss=[p['outcome']['claim_loss'] for p in paths],
        lender_expected_loss=[p['outcome']['lender_claim_loss'] for p in paths],
        lender_expected_npv=None, npv_reason=None)
    d = settings['discount_rate']
    if d is None:
        out['npv_reason'] = 'not requested: no discount rate entered'
    elif not all(p['lender']['resolved'] for p in paths):
        k = sum(1 for p in paths if not p['lender']['resolved'])
        out['npv_reason'] = (f'unavailable: {k} path(s) not resolved at the horizon (terminal '
                             'claim outstanding); NPV is attributed only for a fully resolved '
                             'population')
    else:
        try:
            out['lender_expected_npv'] = [npv(p['lender']['flows'], d) for p in paths]
        except (ValueError, OverflowError) as exc:
            out['npv_reason'] = f'numerical_failure: a path NPV is not representable ({exc})'
    return out


# ------------------------------------------------------------------ attribution
def _nonblank(x):
    return isinstance(x, str) and bool(x.strip())


def financing_group(gid, label, edits, by, reason):
    """One attribution player made of one or more supported term edits (canonical change
    requests on the five editable fields; validated by terms). by and reason are required."""
    from ...comparison.attribution import ChangeGroup
    from .terms import _check, _request
    if not (_nonblank(by) and _nonblank(reason)):
        raise AascCreditError('a financing group needs the requester (by) and a reason')
    edits = list(edits)
    if not edits:
        raise AascCreditError('a financing group needs at least one edit')
    for e in edits:
        _check(e)
    return ChangeGroup(id=gid, changes=tuple(_request(e, by, reason) for e in edits),
                       label=label, documentation=reason)


def financing_scope_problems(groups, contract):
    """AASC-VB-R04: every financing player, however constructed, is a ChangeGroup of
    origination set_facility_term ChangeRequests on one of the five editable fields
    (terms.EDITABLE_FIELDS) of an existing facility, with the elected editor's value checks
    (terms._check) and provenance (requested_by and reason); no other operation, no amendment
    context and no alternate payload (covenant_id, payload, dependency_id). Checked before any
    coalition work; the generic change and contract validation still follows."""
    from ...comparison.attribution import ChangeGroup
    from ...contracts.changes import ChangeRequest
    from .terms import EDITABLE_FIELDS, _check
    if not isinstance(groups, (list, tuple)):
        return [f'financing groups must be a list of ChangeGroups, got {_tname(groups)}']
    fids = {f.get('id') for f in contract.terms.get('facilities', [])}
    p = []
    for g in groups:
        if not isinstance(g, ChangeGroup):
            p.append(f'{g!r:.60} is not a ChangeGroup')
            continue
        gid = g.id if isinstance(g.id, str) else repr(g.id)
        if not _nonblank(g.id):
            p.append(f'group {gid}: the id must be a non-empty string')
        for a in ('label', 'documentation'):
            if not isinstance(getattr(g, a), str):
                p.append(f'group {gid}: {a} must be a string')
        if not isinstance(g.changes, tuple) or not g.changes:
            p.append(f'group {gid}: changes must be a non-empty tuple of ChangeRequests, got '
                     f'{_tname(g.changes)}')
            continue
        for c in g.changes:
            if not isinstance(c, ChangeRequest):
                p.append(f'group {gid}: {c!r:.60} is not a ChangeRequest')
                continue
            where = f'group {gid}: {c.operation} {c.facility_id}/{c.field}'
            if c.operation != 'set_facility_term':
                p.append(f'{where}: operation {c.operation!r} is not authorized here (only '
                         'set_facility_term on the editable fields: ' + ', '.join(EDITABLE_FIELDS)
                         + ')')
                continue
            if c.context != 'origination' or c.effective_year is not None:
                p.append(f'{where}: only origination changes are attributable (no amendment '
                         'context or effective year)')
            for a in ('covenant_id', 'payload', 'dependency_id'):
                if getattr(c, a) is not None:
                    p.append(f'{where}: {a} is an alternate payload and is not authorized for '
                             'set_facility_term')
            if not (_nonblank(c.requested_by) and _nonblank(c.reason)):
                p.append(f'{where}: provenance is required (requested_by and reason)')
            try:
                _check(dict(facility_id=c.facility_id, field=c.field, value=c.value))
            except AascCreditError as exc:
                p.append(f'{where}: {exc}')
                continue
            if c.facility_id not in fids:
                p.append(f'{where}: facility {c.facility_id!r} is not in the base contract')
    return p


def _own_groups(groups):
    """Private canonical copies (scalar fields only) of scope-checked groups (AASC-VB-R02)."""
    from ...comparison.attribution import ChangeGroup
    from ...contracts.changes import ChangeRequest
    return [ChangeGroup(id=g.id, label=g.label, documentation=g.documentation,
                        changes=tuple(ChangeRequest(operation='set_facility_term',
                                                    facility_id=c.facility_id, field=c.field,
                                                    value=c.value, reason=c.reason,
                                                    requested_by=c.requested_by)
                                      for c in g.changes))
            for g in groups]


def _groups_identity(groups):
    return [dict(id=g.id, label=g.label, documentation=g.documentation,
                 changes=[dict(operation=c.operation, facility_id=c.facility_id,
                               field=c.field, value=c.value, requested_by=c.requested_by,
                               reason=c.reason) for c in g.changes])
            for g in groups]


def _own_spec(doc):
    """A private canonical copy of the specification (canonical JSON round trip)."""
    if not isinstance(doc, dict):
        raise AascCreditError(f'the counterfactual specification must be a {SPEC_FORMAT} '
                              f'document, got {_tname(doc)}')
    try:
        return json.loads(canonical_json(doc))
    except (TypeError, ValueError) as exc:
        raise AascCreditError(f'the counterfactual specification is not canonical JSON ({exc})')


def _fingerprints(ctx):
    from .baseline import baseline_fingerprint
    return dict(spec=spec_fingerprint(ctx['doc']), spec_field=ctx['doc'].get('fingerprint'),
                settings=sha256(canonical_json(ctx['settings'])),
                baseline=baseline_fingerprint(ctx['baseline']),
                groups=sha256(canonical_json(_groups_identity(ctx['groups']))))


def _authority_problems(ctx):
    """Live authority and owned-input integrity (AASC-VB-R02): the run is current (approvals,
    ledgers), the reference evaluation is CURRENT for the live run and ledger with the owned
    baseline, contract and settings, the Tranche IV publication guard passes for the reference
    (forecast snapshot, bound baseline, manifest, contract version and contract execution), and
    the private copies are unchanged."""
    E = _E()
    run, ledger, ref = ctx['run'], ctx['ledger'], ctx['reference']
    p = []
    try:
        J.require_current(run, ledger)
    except Exception as exc:                               # noqa: BLE001 - reported
        p.append(f'the AASC run is no longer current: {exc}')
    try:
        st = ref.status(run, ledger, ctx['baseline'], ctx['contract'], ctx['settings'])
    except Exception as exc:                               # noqa: BLE001 - reported
        st = dict(status='historical', reasons=[f'status not determinable: {exc}'])
    if st['status'] != 'current':
        p += ['the reference evaluation is not CURRENT: ' + r for r in st['reasons']]
    m = ref.manifest
    try:
        E.publication_problems(run, ledger, m, ctx['contract'],
                               m['contract']['acknowledgements']['unexecuted_covenants'],
                               copy.deepcopy(m['baseline']), copy.deepcopy(m['financing']))
    except AascCreditError as exc:
        p += [x for x in exc.problems if x != 'nothing is published']
    except Exception as exc:                               # noqa: BLE001 - reported
        p.append(f'the reference publication guard could not be evaluated: {exc}')
    fp = _fingerprints(ctx)
    if fp != ctx['fingerprints'] or fp['spec'] != fp['spec_field']:
        p.append('a private copy of the inputs changed during the computation')
    return p


def _ledger_token(run, ledger):
    """Identity of everything J.require_current derives authority from: the run record and the
    heads of the append-only dependence, anchor and forecast ledgers. Unchanged token => the
    ledger-derived part of the authority check cannot have changed."""
    h = ledger.history()
    snap = ledger.anchors.forecast.snapshot()
    return (run.run_id, sha256(canonical_json(run.record)), len(h),
            sha256(canonical_json(h[-1])) if h else None, ledger.anchors.event_count(),
            snap.version, snap.fingerprint)


def _require_authority(ctx, when, full=True):
    """Raise (nothing is published) unless the authority and the private copies are unchanged.
    full=True: the complete check (_authority_problems). full=False (before each coalition): the
    run integrity check and the private-copy fingerprints always, and the complete check whenever
    the ledger token differs from the last complete verification."""
    run, ledger = ctx['run'], ctx['ledger']
    if not full:
        try:
            tok = _ledger_token(run, ledger)
        except Exception:                                  # noqa: BLE001 - full check reports
            tok = None
        p = list(J.integrity_problems(run))
        fp = _fingerprints(ctx)
        if fp != ctx['fingerprints'] or fp['spec'] != fp['spec_field']:
            p.append('a private copy of the inputs changed during the computation')
        if tok is not None and tok == ctx.get('verified_token') and not p:
            return
        full = True
    p = _authority_problems(ctx)
    if p:
        raise AascCreditError([f'nothing is published: the authority or inputs changed ({when})']
                              + p)
    ctx['verified_token'] = _ledger_token(run, ledger)


def _publication_guard(ctx, manifest, version, ack, B, fin):
    """Post-execution guard of a counterfactual coalition (AASC-VB-R02): the Tranche IV
    publication guard (evaluate.publication_problems) VERBATIM whenever the ledger token differs
    from the last complete verification in this computation or the run integrity check fails;
    otherwise the same checks except J.require_current, whose inputs (run record and integrity,
    dependence, anchor and forecast ledger heads) are then provably unchanged: forecast snapshot
    = bound, bound baseline fingerprint, manifest fingerprint, contract version and contract
    execution to the recorded financing. Raises AascCreditError (nothing is published)."""
    from ...contracts.adapter import contract_to_financing
    from .baseline import baseline_fingerprint
    E = _E()
    run, ledger = ctx['run'], ctx['ledger']
    try:
        tok = _ledger_token(run, ledger)
    except Exception:                                      # noqa: BLE001 - verbatim guard reports
        tok = None
    if tok is None or tok != ctx.get('verified_token') or J.integrity_problems(run):
        E.publication_problems(run, ledger, manifest, version, ack, B, fin)
        ctx['verified_token'] = _ledger_token(run, ledger)
        return
    p = []
    cur = ledger.anchors.forecast.snapshot()
    if (cur.version, cur.fingerprint) != (B['forecast_version'], B['forecast_fingerprint']):
        p.append(f'the forecast changed during the evaluation (bound {B["forecast_version"]}, '
                 f'current {cur.version})')
    if baseline_fingerprint(B) != manifest['baseline_fingerprint']:
        p.append('the bound baseline changed during the evaluation')
    body = {k: v for k, v in manifest.items() if k != 'manifest_fingerprint'}
    if sha256(canonical_json(body)) != manifest['manifest_fingerprint']:
        p.append('the evaluation manifest changed during the evaluation')
    if version.version_fingerprint != manifest['contract']['version_fingerprint']:
        p.append('the contract version changed during the evaluation')
    elif contract_to_financing(version, B['horizon_years'], ack, False,
                               manifest['baseline_fingerprint']) != fin:
        p.append('the contract no longer executes to the recorded financing')
    if p:
        raise AascCreditError(['nothing is published'] + p)


def _prepare(reference, run, ledger, baseline, contract, doc, groups, settings, ack,
             max_path_evaluations):
    """Checks and PRIVATE canonical copies of every caller-supplied input (AASC-VB-R02, R03,
    R04): validated return settings (normalised once, used on every route), the full bound
    baseline, the specification and the financing groups; the contract version is immutable.
    Only these copies are used afterwards."""
    from ...comparison.attribution import _conflicts, _validate_groups
    from ...contracts.version import ContractVersion
    from .baseline import baseline_fingerprint
    from .lender import validate_return_settings
    from .record import EvaluationRecord, _is_issued
    if ack is not True:
        raise AascCreditError('the comprehensive attribution evaluates SENSITIVITY '
                              'COUNTERFACTUALS: pass acknowledge_sensitivity_counterfactual=True')
    if type(max_path_evaluations) is not int or not 1 <= max_path_evaluations <= \
            MAX_PATH_EVALUATIONS:
        raise AascCreditError(f'max_path_evaluations must be a whole number in [1, '
                              f'{MAX_PATH_EVALUATIONS:,}] (the authorized ceiling)')
    s = copy.deepcopy(validate_return_settings(settings))
    if s['parity_audit'] != 'all':
        raise AascCreditError('full canonical parity on every path of every coalition is '
                              'required: parity_audit must be "all" (coverage is never reduced)')
    if not isinstance(reference, EvaluationRecord) or reference.origin == 'restored' or \
            not _is_issued(reference):
        raise AascCreditError('the reference evaluation must be an evaluation issued by '
                              'evaluate() in this session (a restored or foreign record has no '
                              'live authority)')
    if not isinstance(contract, ContractVersion):
        raise AascCreditError('the base contract must be a ContractVersion')
    if not isinstance(baseline, dict):
        raise AascCreditError(f'the financial baseline must be a mapping, got {_tname(baseline)}')
    B = copy.deepcopy(baseline)
    try:
        bfp = baseline_fingerprint(B)
    except Exception as exc:                               # noqa: BLE001 - reported
        raise AascCreditError(f'the financial baseline cannot be fingerprinted ({exc})')
    if bfp != reference.manifest['baseline_fingerprint']:
        raise AascCreditError('the supplied financial baseline differs from the reference '
                              'evaluation\'s bound baseline')
    docc = _own_spec(doc)
    if docc.get('fingerprint') != spec_fingerprint(docc):
        raise AascCreditError('the counterfactual specification is not intact (its contents do '
                              'not match its fingerprint)')
    p = spec_problems(docc, run, ledger)
    if p:
        raise AascCreditError(['counterfactual specification refused'] + p)
    r = financing_scope_problems(groups, contract)
    if r:
        raise AascCreditError(['financing groups refused (only the five editable terms, as '
                               'set_facility_term changes with provenance)'] + r)
    owned = _own_groups(groups)
    r = (_validate_groups(owned) + _conflicts(contract, owned)) if owned else []
    if r:
        raise AascCreditError(['financing groups refused'] + r)
    players = players_of(run, docc, owned)
    K = len(players)
    if K == 0:
        raise AascCreditError('no player: the specification and the financing groups change '
                              'nothing')
    if K > MAX_PLAYERS:
        raise AascCreditError(f'exact Shapley is authorized for at most {MAX_PLAYERS} players '
                              f'({2 ** MAX_PLAYERS} coalitions); got {K}')
    need = 2 ** K * run.n
    if need > max_path_evaluations:
        raise AascCreditError(f'attribution budget exceeded: {2 ** K} coalitions x {run.n} paths '
                              f'= {need:,} path evaluations (each fully parity-audited) > '
                              f'{max_path_evaluations:,}; reduce players or paths (no '
                              'approximation is used)')
    alt = alternative_cells(run, ledger, docc)
    factor = aligned_factor(run.drivers, run.spec['matrix'], docc['matrix']) \
        if docc.get('matrix') is not None else None
    ctx = dict(reference=reference, run=run, ledger=ledger, baseline=B, contract=contract,
               doc=docc, groups=owned, settings=s, s=s, players=players, K=K, need=need,
               alt=alt, factor=factor, max_path_evaluations=max_path_evaluations)
    ctx['fingerprints'] = _fingerprints(ctx)
    _require_authority(ctx, 'before computation')
    return ctx


def _gate_generator(ctx):
    """The counterfactual generator and mapping with NO operating player reproduce the approved
    run (path digest) and the reference evaluation's mapped inputs bit-for-bit."""
    run, ref = ctx['run'], ctx['reference']
    g = generate(run, ctx['ledger'], ctx['doc'], (), alt=ctx['alt'], factor=ctx['factor'])
    if g['path_digest'] != run.record['path_digest']:
        raise AascCreditError('generator equivalence failed: the counterfactual generator does '
                              'not reproduce the approved run\'s path digest; nothing computed')
    inputs_of = _inputs_from(g['values'], run, ref.manifest['baseline'])
    fps = [sha256(canonical_json(inputs_of(k))) for k in range(run.n)]
    if sha256(canonical_json(fps)) != ref.validation['mapped_path_set_fingerprint']:
        raise AascCreditError('generator equivalence failed: counterfactual mapped inputs differ '
                              'from the reference evaluation; nothing computed')
    return True


def _evaluate_coalition(ctx, sub, seed=None):
    """dict(status, vectors | reason, ident, returns) for coalition ``sub`` (player indices).
    AASC-VB-R02: the live authority is re-checked before the coalition; the counterfactual route
    applies the Tranche IV publication guard (evaluate.publication_problems) after execution; an
    authority change raises (nothing is published, not even a partial result) and is never
    reported as an infeasible coalition. Only the private copies in ``ctx`` are used; the
    normalised return settings are used on every route (AASC-VB-R03)."""
    from ...comparison.attribution import AttributionError, _build
    from ...contracts.adapter import forecast_contract
    from ..scenarios import operating_years
    from .baseline import evaluation_manifest
    E = _E()
    run, ledger, s = ctx['run'], ctx['ledger'], ctx['settings']
    players = ctx['players']
    ids = [players[i] for i in sub]
    _require_authority(ctx, f'before coalition {ids or "(reference)"}', full=False)
    on = {x for x in ids if not x.startswith('financing:')}
    gidx = [ctx['groups'].index(next(g for g in ctx['groups'] if f'financing:{g.id}' == x))
            for x in ids if x.startswith('financing:')]
    ident = dict(coalition=ids, route='tranche_iv' if not on and seed is None else
                 'counterfactual', status='infeasible', reason=None, evaluation_id=None)
    H = ctx['baseline']['horizon_years']
    try:
        version = _build(ctx['contract'], ctx['groups'], tuple(gidx))
    except (AttributionError, AascCreditError, ValueError) as exc:
        ident['reason'] = f'contract: {exc}'
        return dict(status='infeasible', ident=ident)
    ident['contract_version_fingerprint'] = version.version_fingerprint
    if ident['route'] == 'tranche_iv':
        try:
            rec = E.evaluate(run, ledger, copy.deepcopy(ctx['baseline']), version,
                             copy.deepcopy(s))
        except (AascCreditError, ValueError) as exc:
            _require_authority(ctx, f'after coalition {ids or "(reference)"}')
            ident['reason'] = str(exc)
            return dict(status='infeasible', ident=ident)
        ident.update(evaluation_id=rec.evaluation_id,
                     parity=rec.validation['same_path_parity']['coverage'],
                     results_status=rec.results['status'])
        if rec.results['status'] != 'complete':
            ident['reason'] = rec.results.get('reason', rec.results['status'])
            return dict(status='infeasible', ident=ident)
        out = dict(status='feasible', vectors=_vectors(rec.paths, rec.manifest['settings'], H),
                   returns=rec.results['returns'], ident=ident)
        ident['status'] = 'feasible'
        return out
    try:
        g = generate(run, ledger, ctx['doc'], on, seed=seed, alt=ctx['alt'],
                     factor=ctx['factor'])
    except (AascError, AascCreditError) as exc:
        ident['reason'] = f'generation: {exc}'
        return dict(status='infeasible', ident=ident)
    ident.update(path_digest=g['path_digest'], factor_fingerprint=g['factor_fingerprint'],
                 phi=g['phi'], seed=run.record['seed'] if seed is None else seed)
    ack = False
    try:
        manifest, _ = evaluation_manifest(run, ledger, copy.deepcopy(ctx['baseline']), version,
                                          copy.deepcopy(s), ack)
        B = copy.deepcopy(manifest['baseline'])
        fin = copy.deepcopy(manifest['financing'])
        snap = ledger.anchors.forecast.snapshot(B['forecast_version'])
        years, missing = operating_years(snap, 'base')
        if missing or years is None:
            raise AascCreditError('independent route: snapshot base scenario incomplete')

        def canonical(doc_, name):
            return forecast_contract(doc_, name, version, ack, False)[0]
        paths, validation, results = E.execute(manifest, B, fin, _inputs_from(g['values'], run,
                                                                               B),
                                               run.n, years[:H], canonical)
    except (AascCreditError, AascError, ValueError) as exc:
        _require_authority(ctx, f'after coalition {ids}')
        ident['reason'] = f'evaluation: {exc}'
        return dict(status='infeasible', ident=ident)
    _publication_guard(ctx, manifest, version, ack, B, fin)    # raises: nothing is published
    ident.update(mapped_path_set_fingerprint=validation['mapped_path_set_fingerprint'],
                 parity=validation['same_path_parity']['coverage'],
                 results_status=results['status'])
    if results['status'] != 'complete':
        ident['reason'] = results.get('reason', results['status'])
        return dict(status='infeasible', ident=ident)
    ident['status'] = 'feasible'
    return dict(status='feasible', vectors=_vectors(paths, s, H), returns=results['returns'],
                ident=ident)


def _mean(v):
    return math.fsum(v) / len(v)


def _mean_difference(b, a):
    """mean(b) - mean(a), scale-safe; None when not representable."""
    if not a or not b or not all(_finite(x) for x in a + b):
        return None
    G = max(abs(x) for x in a + b)
    if G <= SAFE_DIRECT:
        return _mean(b) - _mean(a)
    v = (_mean([x / G for x in b]) - _mean([x / G for x in a])) * G
    return v if math.isfinite(v) else None


def _unavailable(reason):
    return dict(value=None, reason=reason)


def _scaled_unc(col, G, z):
    """uncertainty() of the column col * G, computed on col (|col| small) and scaled back."""
    u = uncertainty(col, z)
    if G == 1.0 or u['estimate'] is None:
        return u
    why = [u['reason']] if u['reason'] else []
    for k in ('estimate', 'standard_error', 'lower', 'upper'):
        if u[k] is not None:
            v = u[k] * G
            u[k] = v if math.isfinite(v) else None
            if u[k] is None:
                why.append(f'{k.replace("_", " ")} not representable as a float')
    if u['lower'] is None or u['upper'] is None:
        u['lower'] = u['upper'] = u['distinguishable_from_zero'] = None
    u['reason'] = ('numerical_failure: ' + '; '.join(w.replace('numerical_failure: ', '')
                                                     for w in why)) if why else None
    return u


def _metric_result(metric, per_sub, K, players, n, z):
    """Exact Shapley result of one metric (AASC-VB-R01). Per-path values with |v| <= 1e150 use
    the direct arithmetic (unchanged). Larger finite values are divided by a per-path scale
    s_i = max_S |v_S,i| for the Shapley values and the per-path efficiency check (same criterion
    in original units), and by the global scale G = max_i s_i for means and standard errors. Both
    the per-path and the AGGREGATE reconciliation (|reference + sum contributions - target| <=
    1e-9 x max(1, |target - reference|)) must pass before anything is published (else the whole
    attribution is refused). A value that is not representable makes this metric unavailable
    with the reason; the other metrics are unaffected."""
    subs = list(per_sub)
    full = tuple(range(K))
    allv = [x for s_ in subs for x in per_sub[s_]]
    bad = sum(1 for x in allv if not _finite(x))
    if bad:
        return _unavailable(f'numerical_failure: {bad} per-path coalition value(s) are not '
                            'finite')
    G = max((abs(x) for x in allv), default=0.0)
    if G <= SAFE_DIRECT:
        ys, floors, w, G = per_sub, None, None, 1.0
    else:
        si = [max(abs(per_sub[s_][i]) for s_ in subs) for i in range(n)]
        ys = {s_: [per_sub[s_][i] / si[i] if si[i] > 0 else 0.0 for i in range(n)]
              for s_ in subs}
        floors = [1.0 / x if x > 0 else 1.0 for x in si]
        w = [x / G for x in si]
    sh = shapley(K, ys, floors)
    if not sh['efficiency_max_relative_error'] <= EFFICIENCY_TOL:
        raise AascCreditError(f'{metric}: per-path Shapley efficiency (reconciliation) fails '
                              f'(relative error {sh["efficiency_max_relative_error"]:.3g}); '
                              'nothing is published')

    def col(v):
        return v if w is None else [v[i] * w[i] for i in range(n)]
    ref_y, tgt_y = _mean(col(ys[()])), _mean(col(ys[full]))
    con_y = {players[k]: _mean(col(sh['phi'][k])) for k in range(K)}
    oat_y = {players[k]: _mean(col(ys[(k,)])) - ref_y for k in range(K)}
    res_y = ref_y + math.fsum(con_y.values()) - tgt_y
    floor = 1.0 / G
    if not abs(res_y) <= EFFICIENCY_TOL * max(floor, abs(tgt_y - ref_y)):
        raise AascCreditError(f'{metric}: aggregate reconciliation fails (reference + sum of '
                              f'contributions - target = {res_y * G:.3g}, more than 1e-9 relative '
                              'to the total change); nothing is published')
    vals = dict(reference_value=ref_y, target_value=tgt_y, total_change=tgt_y - ref_y,
                residual=res_y)
    if G != 1.0:
        vals = {k: v * G for k, v in vals.items()}
        con_y = {k: v * G for k, v in con_y.items()}
        oat_y = {k: v * G for k, v in oat_y.items()}
    nums = list(vals.values()) + list(con_y.values()) + list(oat_y.values())
    if not all(math.isfinite(x) for x in nums):
        big = max(abs(x) for x in allv)
        return _unavailable(f'numerical_failure: {METRIC_LABELS[metric]} values are finite per '
                            'path but a mean, contribution or total change is not representable '
                            f'as a float (largest |value| {big:.3g})')
    inter = {p: con_y[p] - oat_y[p] for p in players}
    if not all(math.isfinite(x) for x in inter.values()):
        return _unavailable('numerical_failure: an interaction (contribution minus one-at-a-time '
                            'effect) is not representable as a float')
    totals = col([a - b for a, b in zip(ys[full], ys[()])])
    return dict(
        label=METRIC_LABELS[metric], reference_value=vals['reference_value'],
        target_value=vals['target_value'], total_change=vals['total_change'],
        total_uncertainty=_scaled_unc(totals, G, z), contributions=con_y,
        uncertainty={players[k]: _scaled_unc(col(sh['phi'][k]), G, z) for k in range(K)},
        one_at_a_time=oat_y, interactions=inter,
        efficiency_max_relative_error=sh['efficiency_max_relative_error'],
        efficiency_paths_checked=n, residual=vals['residual'],
        aggregate_reconciliation='passed: |reference + sum of contributions - target| <= 1e-9 x '
                                 'max(1, |total change|)',
        scaling='direct' if G == 1.0 else f'normalised (largest |value| {G:.3g} > 1e150)',
        exact=True)


def attribute_comprehensive(reference, run, ledger, baseline, contract, counterfactual_spec_doc,
                            financing_groups, settings,
                            acknowledge_sensitivity_counterfactual=False,
                            max_path_evaluations=MAX_PATH_EVALUATIONS):
    """Exact Shapley attribution of reference -> all alternatives (see module doc). Returns a
    JSON-able artifact; status 'complete' or 'partial (no exact Shapley)'."""
    from ...risk.uncertainty import z_value
    ctx = _prepare(reference, run, ledger, baseline, contract, counterfactual_spec_doc,
                   financing_groups, settings, acknowledge_sensitivity_counterfactual,
                   max_path_evaluations)
    K, players, n = ctx['K'], ctx['players'], run.n
    _gate_generator(ctx)
    subs = _subsets(K)
    vecs, idents, returns = {}, [], {}
    for sub in subs:
        r = _evaluate_coalition(ctx, sub)
        idents.append(r['ident'])
        if r['status'] == 'feasible':
            vecs[sub] = r['vectors']
            if sub == tuple(range(K)):
                returns['target'] = r['returns']
    empty = next(i for i in idents if i['coalition'] == [])
    if empty.get('evaluation_id') != reference.evaluation_id:
        raise AascCreditError('empty-coalition identity failed: the empty coalition is not the '
                              'reference evaluation bit-for-bit; nothing is published')
    doc = ctx['doc']
    rr = run.record
    rep0 = D.matrix_report(run.drivers, run.spec['matrix'])
    alt_cal = [dict(driver_id=d, period_index=int(t),
                    percentiles=e['percentiles'],
                    calibration_spec_fingerprint=M.spec_fingerprint(e['spec']))
               for d, entries in sorted((doc.get('marginals') or {}).items())
               for t, e in sorted(entries.items(), key=lambda kv: int(kv[0]))]
    fac = ctx['factor']
    basis = dict(
        reference_evaluation_id=reference.evaluation_id, run_id=rr['run_id'],
        path_digest=rr['path_digest'], seed=rr['seed'], n_paths=rr['n_paths'], rng=D.RNG_IMPL,
        approvals=reference.manifest['approvals'],
        dependence_spec_fingerprint=rr['dependence_spec_fingerprint'],
        reference_persistence_phi=run.spec['persistence']['phi'],
        reference_factor_fingerprint=sha256(canonical_json(rep0['factor'])),
        reference_factor_rank=rep0['rank'],
        counterfactual_spec_fingerprint=doc['fingerprint'],
        alternative_calibrations=alt_cal,
        alternative_matrix=doc.get('matrix'),
        alternative_persistence_phi=doc.get('persistence_phi'),
        alternative_factor=None if fac is None else {k: v for k, v in fac.items()
                                                      if k not in ('factor',)},
        base_contract=contract.version_fingerprint,
        financing_groups=_groups_identity(ctx['groups']),
        baseline_fingerprint=reference.manifest['baseline_fingerprint'],
        settings=reference.manifest['settings'], methodology=methodology())
    infeasible = [dict(coalition=i['coalition'], reason=i['reason']) for i in idents
                  if i['status'] != 'feasible']
    out = dict(format=ATTRIBUTION_FORMAT, label=LABEL, notice=NOTICE,
               players=_player_rows(ctx), coalitions=idents, coalitions_total=len(subs),
               coalitions_feasible=len(vecs),
               budget=dict(path_evaluations=ctx['need'],
                           max_path_evaluations=ctx['max_path_evaluations'],
                           ceiling=MAX_PATH_EVALUATIONS),
               basis=basis, counterfactual_spec=copy.deepcopy(doc),
               gates=dict(generator_equivalence=True, empty_coalition_identity=True),
               infeasible=infeasible, confidence=ctx['s']['risk']['confidence'],
               returns=dict(reference=reference.results['returns'],
                            target=returns.get('target'),
                            note='lender IRR and the other lender-return metrics are reported '
                                 'for the reference and the target; they are NOT attributed'),
               scope='exact Shapley over all 2^K coalitions of marginal, dependence, persistence '
                     'and financing players on the identical random innovations; population '
                     'contributions, not causal explanations')
    full = tuple(range(K))
    if infeasible:
        both = () in vecs and full in vecs
        out.update(status='partial (no exact Shapley)', shapley=None,
                   total=({m: _mean_difference(vecs[full][m], vecs[()][m]) for m in METRICS[:3]}
                          if both else None))
        return _publish(ctx, out)
    z = z_value(ctx['s']['risk']['confidence'])
    res = {}
    for metric in METRICS:
        if any(vecs[s_][metric] is None for s_ in subs):
            why = next(vecs[s_]['npv_reason'] for s_ in subs if vecs[s_][metric] is None)
            res[metric] = _unavailable(why + ' (in at least one coalition)')
            continue
        res[metric] = _metric_result(metric, {s_: vecs[s_][metric] for s_ in subs}, K, players,
                                     n, z)
    out.update(status='complete', shapley=res, total=None,
               method='exact Shapley over all 2^K coalitions; per-path efficiency checked on '
                      'every path and the aggregate reconciliation checked for every metric')
    return _publish(ctx, out)


def _publish(ctx, out):
    """AASC-VB-R02: re-check the live authority and the private copies IMMEDIATELY before
    publication (complete or partial); return a private canonical copy carrying an integrity
    digest registered as issued by this process."""
    _require_authority(ctx, 'immediately before publication')
    try:
        body = json.loads(canonical_json(out))
    except (TypeError, ValueError) as exc:
        raise AascCreditError(f'numerical_failure: the artifact is not finite canonical JSON '
                              f'({exc}); nothing is published')
    digest = sha256(canonical_json(body))
    body['integrity'] = dict(digest=digest, method=INTEGRITY_METHOD)
    _ISSUED_ARTIFACTS.add(digest)
    return body


ARTIFACT_KEYS = ('format', 'label', 'notice', 'players', 'coalitions', 'coalitions_total',
                 'coalitions_feasible', 'budget', 'basis', 'counterfactual_spec', 'gates',
                 'infeasible', 'confidence', 'returns', 'scope', 'status', 'shapley', 'total')


def artifact_problems(att):
    """Structural and integrity checks of an attribution artifact (AASC-VB-R02): the digest
    over its canonical JSON must match and must have been issued by attribute_comprehensive in
    this process; the embedded specification must match its own and the basis fingerprint.
    Detects alteration; it is not an authorship or cryptographic claim."""
    if not isinstance(att, dict):
        return [f'not an attribution artifact ({_tname(att)})']
    p = []
    integ = att.get('integrity')
    if not isinstance(integ, dict) or not isinstance(integ.get('digest'), str):
        return ['the attribution artifact has no integrity record (not issued by '
                'attribute_comprehensive)']
    body = {k: v for k, v in att.items() if k != 'integrity'}
    try:
        digest = sha256(canonical_json(body))
    except (TypeError, ValueError) as exc:
        return [f'the attribution artifact was altered: it is not finite canonical JSON ({exc})']
    if digest != integ['digest']:
        p.append('the attribution artifact was altered after it was issued (integrity digest '
                 'mismatch)')
    elif digest not in _ISSUED_ARTIFACTS:
        p.append('the attribution artifact was not issued by attribute_comprehensive in this '
                 'process (its digest is unknown)')
    missing = [k for k in ARTIFACT_KEYS if k not in att]
    if missing or att.get('format') != ATTRIBUTION_FORMAT or att.get('label') != LABEL:
        p.append(f'the attribution artifact is malformed (format, label or keys {missing})')
        return p
    b, sp = att['basis'], att['counterfactual_spec']
    if not isinstance(b, dict) or not isinstance(sp, dict) or \
            spec_fingerprint(sp) != sp.get('fingerprint') or \
            sp.get('fingerprint') != b.get('counterfactual_spec_fingerprint'):
        p.append('the attribution artifact\'s specification does not match its fingerprint')
    return p


def _player_rows(ctx):
    rows = []
    doc, run = ctx['doc'], ctx['run']
    for pid in ctx['players']:
        kind, name = pid.split(':', 1)
        if kind == 'marginal':
            ref = [run.cell(name, p)['percentiles'] for p in run.periods]
            alt = [doc['marginals'][name][str(p)]['percentiles'] for p in run.periods]
            methods = sorted({doc['marginals'][name][str(p)]['spec']['method']
                              for p in run.periods})
            rows.append(dict(id=pid, kind=kind, label=f'{name} marginal (all periods)',
                             reference=dict(percentiles=ref[0]),
                             alternative=dict(percentiles=alt[0], methods=methods)))
        elif kind == 'dependence':
            rows.append(dict(id=pid, kind=kind, label='latent correlation matrix (one player)',
                             reference=run.spec['matrix'], alternative=doc['matrix']))
        elif kind == 'persistence':
            rows.append(dict(id=pid, kind=kind, label='common persistence phi',
                             reference=run.spec['persistence']['phi'],
                             alternative=doc['persistence_phi']))
        else:
            g = next(g for g in ctx['groups'] if g.id == name)
            rows.append(dict(id=pid, kind=kind, label=g.label,
                             alternative=_groups_identity([g])[0]['changes']))
    return rows


def attribution_status(att, reference, run, ledger, baseline, contract, settings, doc, groups):
    """'current' only while the artifact is intact and issued, the reference evaluation is
    current for the live context, the LIVE specification's contents (recomputed fingerprint, not
    a copied string) and financing groups equal the attribution's, and the methodology is
    unchanged; 'historical' with every reason otherwise; 'invalid' (never current, nothing to
    display) when the artifact fails its integrity or structure checks (AASC-VB-R02)."""
    bad = artifact_problems(att)
    if bad:
        return dict(status='invalid', reasons=bad)
    reasons = []
    b = att['basis']
    if b['reference_evaluation_id'] != getattr(reference, 'evaluation_id', None):
        reasons.append('the attribution was built from another reference evaluation')
    else:
        try:
            st = reference.status(run, ledger, baseline, contract, settings)
        except Exception as exc:                           # noqa: BLE001 - reported
            st = dict(reasons=[f'status not determinable ({exc})'])
        reasons += ['the reference evaluation is HISTORICAL: ' + x for x in st['reasons']]
    if run is None or getattr(run, 'run_id', None) != b['run_id']:
        reasons.append('the AASC run changed')
    if not isinstance(doc, dict):
        reasons.append('no counterfactual specification is supplied (the counterfactual '
                       'specification changed)')
    else:
        try:
            fp = spec_fingerprint(doc)
        except (TypeError, ValueError):
            fp = None
        if fp is None or doc.get('fingerprint') != fp:
            reasons.append('the counterfactual specification is not intact (its contents do not '
                           'match its fingerprint)')
        elif fp != b['counterfactual_spec_fingerprint']:
            reasons.append('the counterfactual specification changed since the attribution')
    try:
        same = _groups_identity(list(groups or [])) == b['financing_groups']
    except Exception:                                      # noqa: BLE001 - reported
        same = False
    if not same:
        reasons.append('the financing groups changed since the attribution')
    if b['methodology'] != methodology():
        reasons.append('the attribution methodology version changed')
    return dict(status='historical' if reasons else 'current', reasons=reasons)


def crn_variance_study(reference, run, ledger, baseline, contract, counterfactual_spec_doc,
                       financing_groups, settings, coalition, independent_seed,
                       acknowledge_sensitivity_counterfactual=False):
    """EMPIRICAL check of common random numbers for one coalition: the paired standard error of
    (coalition - reference) on the shared innovations versus the independent-sample standard error
    when the coalition is evaluated on independent innovations (``independent_seed``). Variance
    reduction is not guaranteed; the ratio is an observation."""
    ctx = _prepare(reference, run, ledger, baseline, contract, counterfactual_spec_doc,
                   financing_groups, settings, acknowledge_sensitivity_counterfactual,
                   MAX_PATH_EVALUATIONS)
    players = ctx['players']
    if not isinstance(coalition, (list, tuple)) or not all(isinstance(x, str) for x in coalition):
        raise AascCreditError('the coalition is a list of player ids')
    missing = [x for x in coalition if x not in players]
    if missing:
        raise AascCreditError(f'unknown players {missing}')
    if not any(not x.startswith('financing:') for x in coalition):
        raise AascCreditError('independent innovations only change operating players: include at '
                              'least one operating player')
    if type(independent_seed) is not int or independent_seed == run.record['seed']:
        raise AascCreditError('the independent seed must be a whole number different from the '
                              'run seed')
    sub = tuple(sorted(players.index(x) for x in coalition))
    H = ctx['baseline']['horizon_years']
    refv = _vectors(reference.paths, reference.manifest['settings'], H)
    shared = _evaluate_coalition(ctx, sub)
    indep = _evaluate_coalition(ctx, sub, seed=independent_seed)
    for r, what in ((shared, 'shared'), (indep, 'independent')):
        if r['status'] != 'feasible':
            raise AascCreditError(f'{what}-innovation coalition infeasible: {r["ident"]["reason"]}')
    out, unavailable = {}, {}
    for metric in METRICS:
        a, b, c = refv[metric], shared['vectors'][metric], indep['vectors'][metric]
        if a is None or b is None or c is None:
            continue
        r = _crn_metric(a, b, c)
        if r.get('reason') and r.get('paired_standard_error') is None:
            unavailable[metric] = r['reason']
        out[metric] = r
    _require_authority(ctx, 'immediately before the CRN study is returned')
    return dict(coalition=list(coalition), independent_seed=independent_seed, paths=run.n,
                metrics=out, unavailable=unavailable,
                note='empirical observation for this run and coalition: common random numbers '
                     'reduce the variance of a difference only when the paired path values are '
                     'positively correlated; this is measured here, not assumed')


def _crn_metric(a, b, c):
    """Paired (b - a) and independent (c vs a) standard errors of a mean difference, scale-safe
    (AASC-VB-R01): |values| <= 1e150 use the direct formulas unchanged; larger finite values are
    divided by the largest magnitude G first (differences, variances and the combination
    sqrt(var_c / n + var_a / n) are formed in units of G); a quantity that is not representable
    is None with the reason."""
    n = len(a)
    vals = a + b + c
    if n < 2 or not all(_finite(x) for x in vals):
        return dict(paired_standard_error=None, independent_standard_error=None, ratio=None,
                    mean_difference_shared=None, mean_difference_independent=None,
                    reason='numerical_failure: fewer than 2 paths or non-finite values',
                    vectors=dict(reference=a, alternative=b, independent_alternative=c))
    G = max(abs(x) for x in vals)
    g = 1.0 if G <= SAFE_DIRECT else G
    ya, yb, yc = ([x / g for x in v] for v in (a, b, c)) if g != 1.0 else (a, b, c)

    def var(v):
        m = math.fsum(v) / n
        return math.fsum((x - m) ** 2 for x in v) / (n - 1)
    d = [x - y for x, y in zip(yb, ya)]
    paired_y = math.sqrt(var(d) / n)
    ind_y = math.sqrt(var(yc) / n + var(ya) / n)
    ms_y = math.fsum(yb) / n - math.fsum(ya) / n if g != 1.0 else _mean(b) - _mean(a)
    mi_y = math.fsum(yc) / n - math.fsum(ya) / n if g != 1.0 else _mean(c) - _mean(a)
    why = []

    def back(v, name):
        x = v * g
        if math.isfinite(x):
            return x
        why.append(name)
        return None
    out = dict(paired_standard_error=back(paired_y, 'paired standard error'),
               independent_standard_error=back(ind_y, 'independent standard error'),
               ratio=paired_y / ind_y if ind_y > 0 else None,
               mean_difference_shared=back(ms_y, 'shared mean difference'),
               mean_difference_independent=back(mi_y, 'independent mean difference'),
               scaling='direct' if g == 1.0 else f'normalised (largest |value| {G:.3g})',
               reason=('numerical_failure: ' + ', '.join(why) + ' not representable as a float')
               if why else None,
               vectors=dict(reference=a, alternative=b, independent_alternative=c))
    return out


__all__ = ['attribute_comprehensive', 'attribution_status', 'counterfactual_spec',
           'uniform_marginal', 'financing_group', 'aligned_factor', 'procrustes_align',
           'shapley', 'uncertainty', 'generate', 'svd_jacobi', 'alternative_cells', 'spec_problems',
           'spec_fingerprint', 'crn_variance_study', 'players_of', 'methodology', 'METRICS',
           'artifact_problems', 'financing_scope_problems', 'matrix_input_problems',
           'marginals_input_problems', 'persistence_input_problems',
           'MAX_PLAYERS', 'MAX_PATH_EVALUATIONS', 'ATTRIBUTION_FORMAT', 'SPEC_FORMAT', 'LABEL',
           'COUPLING', 'NOTICE']
