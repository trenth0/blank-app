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
import sys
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


FLOAT_MAX = sys.float_info.max


def _real(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _finite(x):
    """A finite real number representable as a float. Integers are compared with the float range
    EXACTLY (int/float comparison is exact in Python), so an over-envelope integer is refused
    without ever converting it (AASC-VB-R08)."""
    if not _real(x):
        return False
    if isinstance(x, int):
        return -FLOAT_MAX <= x <= FLOAT_MAX
    return math.isfinite(x)


def _num_problem(v):
    """Why ``v`` is not a finite real number ('' if it is), without converting it."""
    if not _real(v):
        return (f'{v!r:.30} is not a real number ({_tname(v)}; strings and booleans are not '
                'converted)')
    if isinstance(v, int) and not _finite(v):
        return (f'an integer of {len(str(abs(v)))} digits is outside the float range (|x| <= '
                f'{FLOAT_MAX:.6g})')
    if not math.isfinite(v):
        return f'{v!r} is not finite'
    return ''


# ---- binary-exact scaling (AASC-VB-R06)
def _p2(G):
    """Scaling exponent k for values of largest magnitude G: 0 (the direct arithmetic, unchanged)
    when G <= SAFE_DIRECT (1e150), else the binary exponent of G, so that G * 2^-k is in
    [0.5, 1). Multiplying by 2^-k is EXACT in binary floating point (absent underflow below
    2^-1022, i.e. for components smaller than ~2^-1021 of G), so every sum, difference, product,
    quotient and square root of scaled values equals the corresponding unscaled float operation
    times 2^-k: representable differences of nearby large values are preserved exactly as the
    direct arithmetic would give them, and no intermediate overflows."""
    return 0 if G <= SAFE_DIRECT else math.frexp(G)[1]


def _down(xs, k):
    return xs if k == 0 else [math.ldexp(x, -k) for x in xs]


def _up(x, k):
    """x * 2^k, or None when not representable as a finite float."""
    if x is None:
        return None
    if k == 0:
        return x if math.isfinite(x) else None
    try:
        v = math.ldexp(x, k)
    except OverflowError:
        return None
    return v if math.isfinite(v) else None


def _exact_sum(xs):
    """Correctly rounded exact sum of finite floats (math.fsum), overflow-safe by binary-exact
    scaling; None when the rounded result is not representable."""
    xs = list(xs)
    if not xs:
        return 0.0
    try:
        return math.fsum(xs)
    except OverflowError:
        k = math.frexp(max(abs(x) for x in xs))[1]
        return _up(math.fsum(math.ldexp(x, -k) for x in xs), k)


def published_residual(r):
    """reference_value + sum(contributions) - target_value of the PUBLISHED numbers, computed
    exactly and rounded once (AASC-VB-R06); None when not representable."""
    xs = [r['reference_value'], *r['contributions'].values(), -r['target_value']]
    if not all(_finite(x) for x in xs):
        return None
    return _exact_sum(xs)


def reconciliation_passes(r):
    """The documented criterion on the PUBLISHED numbers, shared by the backend and the
    dashboard: |reference + sum contributions - target| <= 1e-9 x max(1, |total change|), and
    per-path efficiency <= 1e-9."""
    res = published_residual(r)
    tot = r.get('total_change')
    return (res is not None and _finite(tot)
            and abs(res) <= EFFICIENCY_TOL * max(1.0, abs(tot))
            and r.get('efficiency_max_relative_error', 0.0) <= EFFICIENCY_TOL)


VAR_CORRECTION_THRESHOLD = 2.0 ** -30


def _var(y):
    """Sample variance by the corrected two-pass algorithm (Bjorck): sum (x - m)^2 minus
    (sum (x - m))^2 / n, with sum (x - m) computed exactly (fsum). The rounded mean m can be off
    by up to half an ulp, which biases the plain two-pass formula; when the values differ only
    at the rounding scale (e.g. adjacent large floats) that bias dominates (AASC-VB-R06). The
    correction is applied when it changes sum (x - m)^2 by more than 2^-30 relative (~1e-9, the
    attribution tolerance scale); below that the plain formula is kept, so results with ordinary
    dispersion (sigma / |mean| > ~1e-6) are bit-identical to the original formula."""
    n = len(y)
    if n < 2:
        return 0.0
    m = math.fsum(y) / n
    dev = [x - m for x in y]
    sq = math.fsum(d ** 2 for d in dev)
    c = math.fsum(dev)
    corr = c * c / n
    if corr > sq * VAR_CORRECTION_THRESHOLD:
        sq = max(0.0, sq - corr)
    return sq / (n - 1)


def _moments(xs):
    """(mean, standard error of the mean, k) in units of 2^k (binary-exact scaling; k = 0 is
    the direct arithmetic). Values must be finite."""
    n = len(xs)
    k = _p2(max(abs(x) for x in xs))
    y = _down(xs, k)
    m = math.fsum(y) / n
    return m, math.sqrt(_var(y) / n), k


def uncertainty(xs, z):
    """Mean of i.i.d. per-path contributions with its standard error and a normal interval
    (Monte Carlo sampling uncertainty only). Scale-safe and precision-preserving (AASC-VB-R01,
    R06): ordinary values use the direct formulas unchanged; values above 1e150 in magnitude are
    scaled by an exact power of two. A quantity that is not representable as a float is None
    with ``reason``; nothing is raised and no NaN or infinity is returned."""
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
    m, se, k = _moments(xs)
    est, sev = _up(m, k), _up(se, k)
    lov, hiv = _up(m - z * se, k), _up(m + z * se, k)
    why = []
    if est is None:
        why.append('mean')
    if sev is None:
        why.append('standard error')
    if lov is None or hiv is None:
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
    try:
        res = M.calibrate(driver, vals, pct, spec)
    except (TypeError, ValueError, OverflowError, KeyError, AttributeError) as exc:
        # last-resort boundary (AASC-VB-R08): the typed checks above should already refuse
        return None, [f'marginal:{driver} period {p}: malformed calibration input '
                      f'({type(exc).__name__}: {exc})']
    if res['status'] != 'ok':
        return None, [f'marginal:{driver} period {p}: the alternative cannot be calibrated '
                      f'({res["status"]}): ' + '; '.join(res.get('problems', []))]
    dist = res['dist']
    if isinstance(dist, M.Deterministic) != bool(cell['deterministic']):
        return None, [f'marginal:{driver} period {p}: the stochastic/fixed layout must be '
                      f'preserved (reference cell is '
                      f'{"deterministic" if cell["deterministic"] else "stochastic"})']
    try:
        e = M.eligibility(driver, vals, pct, spec, approval='sensitivity counterfactual (never '
                                                             'approved)')
    except (TypeError, ValueError, OverflowError, KeyError, AttributeError) as exc:
        return None, [f'marginal:{driver} period {p}: malformed calibration input '
                      f'({type(exc).__name__}: {exc})']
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
            why = _num_problem(v)
            if why:
                p.append(f'dependence:matrix row {i + 1}, column {j + 1}: {why}')
    return p


def persistence_input_problems(phi):
    if phi is None:
        return []
    why = _num_problem(phi)
    if why:
        return [f'persistence phi must be a real number in [0, 1): {why}']
    if not 0.0 <= phi < 1.0:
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
            p += [f'{where}: {x}' for x in calibration_spec_type_problems(e['spec'])]
            pct = e.get('percentiles')
            if pct is None:
                continue
            if not isinstance(pct, dict) or set(pct) - set(_PCT_KEYS) or not pct:
                p.append(f'{where}: percentiles must be a mapping of bear/base/bull to numbers, '
                         f'got {_tname(pct)} {pct!r:.40}')
                continue
            for k, v in pct.items():
                why = _num_problem(v)
                if why:
                    p.append(f'{where}: percentile {k}: {why}')
    return p


def _opt(v, kind):
    """'' when v is None or of the stated kind, else the reason (no conversion)."""
    if v is None:
        return ''
    if kind == 'str':
        return '' if isinstance(v, str) else f'must be text or null, got {_tname(v)}'
    return _num_problem(v)


def calibration_spec_type_problems(spec):
    """Types of a raw calibration specification BEFORE it reaches the calibration methods
    (AASC-VB-R08): the methods hash the method name and support kind and convert numbers, so
    every nested field is type-checked here first: method / interpretation text, method_version
    a whole number, kernel text or null, nu null or a finite number, support a mapping of kind
    (text), lower / upper (null or finite number) and basis (text or null), parameter_sources a
    mapping of text to text, stress a list of {label: text, value: finite number}. The methods'
    own validation (supported names, versions, bounds) still follows unchanged."""
    if not isinstance(spec, dict):
        return [f'spec must be a mapping, got {_tname(spec)}']
    if set(spec) != set(M.SPEC_KEYS):
        return [f'spec needs exactly the fields {list(M.SPEC_KEYS)}, got '
                f'{sorted(map(str, spec))}']
    p = []
    for k in ('method', 'interpretation'):
        if not isinstance(spec[k], str):
            p.append(f'spec.{k} must be text, got {_tname(spec[k])} {spec[k]!r:.30}')
    if type(spec['method_version']) is not int:
        p.append('spec.method_version must be a whole number, got '
                 f'{_tname(spec["method_version"])}')
    elif not _finite(spec['method_version']):
        p.append(f'spec.method_version: {_num_problem(spec["method_version"])}')
    for k, kind in (('kernel', 'str'), ('nu', 'num')):
        why = _opt(spec[k], kind)
        if why:
            p.append(f'spec.{k}: {why}')
    sup = spec['support']
    if not isinstance(sup, dict) or set(sup) != {'kind', 'lower', 'upper', 'basis'}:
        p.append(f'spec.support must be a mapping of kind, lower, upper, basis, got '
                 f'{_tname(sup)} {sup!r:.40}')
    else:
        if not isinstance(sup['kind'], str):
            p.append(f'spec.support.kind must be text, got {_tname(sup["kind"])}')
        for k, kind in (('lower', 'num'), ('upper', 'num'), ('basis', 'str')):
            why = _opt(sup[k], kind)
            if why:
                p.append(f'spec.support.{k}: {why}')
    ps = spec['parameter_sources']
    if not isinstance(ps, dict) or not all(isinstance(a, str) and isinstance(b, str)
                                           for a, b in ps.items()):
        p.append('spec.parameter_sources must map text to text')
    st = spec['stress']
    if not isinstance(st, list):
        p.append(f'spec.stress must be a list, got {_tname(st)}')
    else:
        for i, x in enumerate(st, 1):
            if not isinstance(x, dict) or set(x) != {'label', 'value'} or \
                    not isinstance(x['label'], str) or _num_problem(x['value']):
                p.append(f'spec.stress[{i}] must be {{label: text, value: finite number}}')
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
        tp = edit_type_problems(e)
        if tp:
            raise AascCreditError(['financing edit refused'] + tp)
        _check(e)
    return ChangeGroup(id=gid, changes=tuple(_request(e, by, reason) for e in edits),
                       label=label, documentation=reason)


def edit_type_problems(edit):
    """Types of one term edit {facility_id, field, value} BEFORE terms._check (AASC-VB-R08):
    facility_id and field text, value a finite number (integers compared with the float range
    without conversion)."""
    if not isinstance(edit, dict):
        return [f'an edit is {{facility_id, field, value}}, got {_tname(edit)}']
    p = []
    for k in ('facility_id', 'field'):
        if not isinstance(edit.get(k), str):
            p.append(f'edit {k} must be text, got {_tname(edit.get(k))} {edit.get(k)!r:.30}')
    why = _num_problem(edit.get('value'))
    if why:
        p.append(f'edit value: {why}')
    return p


def change_request_type_problems(c):
    """Field types of a ChangeRequest before any hashing, lookup or conversion (AASC-VB-R08):
    operation, facility_id, field, context, requested_by and reason text; effective_year null or
    a whole number; value a finite number."""
    p = []
    for k in ('operation', 'facility_id', 'field', 'context', 'requested_by', 'reason'):
        v = getattr(c, k)
        if not isinstance(v, str):
            p.append(f'{k} must be text, got {_tname(v)} {v!r:.30}')
    ey = c.effective_year
    if ey is not None and (type(ey) is not int or not _finite(ey)):
        p.append(f'effective_year must be null or a whole number, got {_tname(ey)} {ey!r:.20}')
    why = _num_problem(c.value)
    if why:
        p.append(f'value: {why}')
    return p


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
            tp = change_request_type_problems(c)
            if tp:
                p += [f'group {gid}: {x}' for x in tp]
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


CHANGE_FIELDS = ('operation', 'facility_id', 'field', 'value', 'context', 'effective_year',
                 'covenant_id', 'payload', 'dependency_id', 'requested_by', 'reason')


def _groups_identity(groups):
    """FULL identity of financing groups: every ChangeGroup field and every ChangeRequest field
    (AASC-VB-R07; no partial identity is used for authority)."""
    return [dict(id=g.id, label=g.label, documentation=g.documentation,
                 changes=[{f: getattr(c, f) for f in CHANGE_FIELDS} for c in g.changes])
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
    ledgers; J.require_current inside both checks below), the reference evaluation is CURRENT
    for the live run and ledger with the owned baseline, contract and settings, the Tranche IV
    publication guard passes for the reference
    (forecast snapshot, bound baseline, manifest, contract version and contract execution), and
    the private copies are unchanged."""
    E = _E()
    run, ledger, ref = ctx['run'], ctx['ledger'], ctx['reference']
    p = []
    # J.require_current is applied by both ref.status and the publication guard below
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
    """Binding of everything J.require_current derives authority from (AASC-VB-R07): the
    governing ledger OBJECTS themselves (dependence ledger, its bound anchor ledger and that
    ledger's bound forecast ledger, compared by identity and kept alive by the token, so a
    rebinding is always detected) and the full CONTENT of their histories (every dependence
    event, AnchorLedger.fingerprint over every calibration event, the fingerprint of every
    forecast snapshot), plus the run record. Two histories with the same event count but
    different contents give different tokens. An unchanged token => require_current would see
    exactly the same inputs."""
    anchors = ledger.anchors
    forecast = anchors.forecast
    return (ledger, anchors, forecast, run.run_id, sha256(canonical_json(run.record)),
            sha256(canonical_json(ledger.history())), anchors.fingerprint(),
            tuple(v.fingerprint for v in forecast.versions))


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
    rs = reference.results.get('status')
    if rs != 'complete':
        raise AascCreditError(f'the reference evaluation is not complete (results status {rs!r}'
                              + (f': {reference.results.get("reason")}'
                                 if reference.results.get('reason') else '')
                              + '): the attribution and the CRN study need a complete reference '
                              'in which every path was evaluated (refused before any work)')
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
    """mean(b) - mean(a) over the same paths as ONE exactly computed sum (sum b - sum a, rounded
    once) divided by n: no rounded means are subtracted, so nearby large values keep their
    representable difference (AASC-VB-R06); None when not representable."""
    if not a or not b or len(a) != len(b) or not all(_finite(x) for x in a + b):
        return None
    k = _p2(max(abs(x) for x in a + b))
    tot = math.fsum(_down(b, k) + [-x for x in _down(a, k)])
    return _up(tot / len(a), k)


def _unavailable(reason):
    return dict(value=None, reason=reason)


def _scaled_unc(col, k, z):
    """uncertainty() of the column col * 2^k, computed on col and scaled back exactly."""
    u = uncertainty(col, z)
    if k == 0 or u['estimate'] is None:
        return u
    why = [u['reason']] if u['reason'] else []
    for f in ('estimate', 'standard_error', 'lower', 'upper'):
        if u[f] is not None:
            u[f] = _up(u[f], k)
            if u[f] is None:
                why.append(f'{f.replace("_", " ")} not representable as a float')
    if u['lower'] is None or u['upper'] is None:
        u['lower'] = u['upper'] = u['distinguishable_from_zero'] = None
    u['reason'] = ('numerical_failure: ' + '; '.join(w.replace('numerical_failure: ', '')
                                                     for w in why)) if why else None
    return u


def _metric_result(metric, per_sub, K, players, n, z):
    """Exact Shapley result of one metric (AASC-VB-R01, R06).

    Arithmetic: per-path values with |v| <= 1e150 use the direct arithmetic (unchanged); larger
    finite values are scaled by an exact power of two 2^-k (see _p2), so every intermediate
    equals the unscaled float operation times 2^-k and nearby large values keep their exact
    representable differences.

    Checks before anything is published:
    (1) per-path efficiency |sum_k phi_k,i - (v_all,i - v_{},i)| <= 1e-9 x max(1, |total_i|)
        (Tranche IV criterion; in scaled units the floor is 2^-k);
    (2) internal aggregate efficiency on the UNROUNDED per-path quantities, as one exact sum:
        |sum_i (sum_k phi_k,i - total_i)| / n <= 1e-9 x max(1, |total change|);
    (1) or (2) failing indicates a computation error: the whole attribution is refused;
    (3) reconciliation of the PUBLISHED numbers (published_residual, exact), same criterion: when
        it fails because the published levels cannot carry the change at that precision (their
        rounding exceeds 1e-9 x the total change), the metric is unavailable with a
        numerical_limitation reason instead of being claimed exact.
    A published quantity that is not representable makes the metric unavailable with a
    numerical_failure reason; the other metrics are unaffected."""
    subs = list(per_sub)
    full = tuple(range(K))
    allv = [x for s_ in subs for x in per_sub[s_]]
    bad = sum(1 for x in allv if not _finite(x))
    if bad:
        return _unavailable(f'numerical_failure: {bad} per-path coalition value(s) are not '
                            'finite')
    big = max((abs(x) for x in allv), default=0.0)
    k = _p2(big)
    ys = per_sub if k == 0 else {s_: _down(per_sub[s_], k) for s_ in subs}
    floor = math.ldexp(1.0, -k)
    sh = shapley(K, ys, None if k == 0 else [floor] * n)
    if not sh['efficiency_max_relative_error'] <= EFFICIENCY_TOL:
        raise AascCreditError(f'{metric}: per-path Shapley efficiency (reconciliation) fails '
                              f'(relative error {sh["efficiency_max_relative_error"]:.3g}); '
                              'nothing is published')
    ref_y, tgt_y = _mean(ys[()]), _mean(ys[full])
    con_y = {players[j]: _mean(sh['phi'][j]) for j in range(K)}
    oat_y = {players[j]: _mean(ys[(j,)]) - ref_y for j in range(K)}
    tot_y = tgt_y - ref_y
    agg = math.fsum([x for j in range(K) for x in sh['phi'][j]] + [-x for x in ys[full]]
                    + list(ys[()])) / n
    if not abs(agg) <= EFFICIENCY_TOL * max(floor, abs(tot_y)):
        raise AascCreditError(f'{metric}: aggregate reconciliation fails (sum over paths of '
                              'contributions minus total change, per path, = '
                              f'{_up(agg, k) if _up(agg, k) is not None else agg:.3g}, more than '
                              '1e-9 relative to the total change); nothing is published')
    pub = dict(reference_value=_up(ref_y, k), target_value=_up(tgt_y, k),
               total_change=_up(tot_y, k))
    con = {p_: _up(v, k) for p_, v in con_y.items()}
    oat = {p_: _up(v, k) for p_, v in oat_y.items()}
    inter = {p_: _up(con_y[p_] - oat_y[p_], k) for p_ in players}
    if any(v is None for v in list(pub.values()) + list(con.values()) + list(oat.values())
           + list(inter.values())):
        return _unavailable(f'numerical_failure: {METRIC_LABELS[metric]} values are finite per '
                            'path but a mean, contribution, one-at-a-time effect, interaction or '
                            f'total change is not representable as a float (largest |value| '
                            f'{big:.3g})')
    out = dict(label=METRIC_LABELS[metric], **pub, contributions=con,
               efficiency_max_relative_error=sh['efficiency_max_relative_error'])
    res = published_residual(out)
    if res is None or not reconciliation_passes(out):
        lv = max(abs(pub['reference_value']), abs(pub['target_value']))
        return _unavailable(
            'numerical_limitation: the published numbers cannot reconcile to 1e-9 x max(1, '
            f'|total change|) (published residual {res!r}; total change {pub["total_change"]!r};'
            f' level rounding up to {math.ulp(lv):.3g} at level {lv:.3g}): the change is '
            'smaller than the published levels can carry, so no exact result is claimed')
    totals = [a - b for a, b in zip(ys[full], ys[()])]
    out.update(
        total_uncertainty=_scaled_unc(totals, k, z),
        uncertainty={players[j]: _scaled_unc(sh['phi'][j], k, z) for j in range(K)},
        one_at_a_time=oat, interactions=inter, efficiency_paths_checked=n, residual=res,
        aggregate_reconciliation='passed: per-path efficiency, the exact aggregate over '
                                 'unrounded per-path values and the published numbers all '
                                 'within 1e-9 x max(1, |total change|)',
        scaling='direct' if k == 0 else f'binary-exact 2^-{k} (largest |value| {big:.3g} > '
                                        '1e150)',
        exact=True)
    return out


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
    live = list(groups) if isinstance(groups, (list, tuple)) else groups
    scope = financing_scope_problems(live, contract) if live is not None else \
        ['no financing groups supplied (None)']
    if scope:
        reasons.append('the live financing groups are outside the authorized scope: '
                       + '; '.join(scope))
    else:
        try:
            same = _groups_identity(live) == b['financing_groups']
        except Exception:                                  # noqa: BLE001 - reported
            same = False
        if not same:
            reasons.append('the financing groups changed since the attribution (full identity '
                           'of every group and change request)')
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
    """Paired (b - a) and independent (c vs a) standard errors of a mean difference
    (AASC-VB-R01, R06): binary-exact scaling (direct arithmetic unchanged for |values| <= 1e150);
    per-path differences are formed before any averaging; the mean differences are one exactly
    computed sum divided by n (no rounded means are subtracted); quantities that are not
    representable are None with the reason."""
    n = len(a)
    vals = a + b + c
    if n < 2 or not all(_finite(x) for x in vals):
        return dict(paired_standard_error=None, independent_standard_error=None, ratio=None,
                    mean_difference_shared=None, mean_difference_independent=None,
                    reason='numerical_failure: fewer than 2 paths or non-finite values',
                    vectors=dict(reference=a, alternative=b, independent_alternative=c))
    G = max(abs(x) for x in vals)
    k = _p2(G)
    ya, yb, yc = _down(a, k), _down(b, k), _down(c, k)

    d = [x - y for x, y in zip(yb, ya)]
    paired_y = math.sqrt(_var(d) / n)
    ind_y = math.sqrt(_var(yc) / n + _var(ya) / n)
    ms_y = math.fsum(d) / n
    mi_y = math.fsum(yc + [-x for x in ya]) / n
    why = []

    def back(v, name):
        x = _up(v, k)
        if x is None:
            why.append(name)
        return x
    return dict(paired_standard_error=back(paired_y, 'paired standard error'),
                independent_standard_error=back(ind_y, 'independent standard error'),
                ratio=paired_y / ind_y if ind_y > 0 else None,
                mean_difference_shared=back(ms_y, 'shared mean difference'),
                mean_difference_independent=back(mi_y, 'independent mean difference'),
                scaling='direct' if k == 0 else f'binary-exact 2^-{k} (largest |value| {G:.3g})',
                reason=('numerical_failure: ' + ', '.join(why) + ' not representable as a '
                        'float') if why else None,
                vectors=dict(reference=a, alternative=b, independent_alternative=c))


__all__ = ['attribute_comprehensive', 'attribution_status', 'counterfactual_spec',
           'uniform_marginal', 'financing_group', 'aligned_factor', 'procrustes_align',
           'shapley', 'uncertainty', 'generate', 'svd_jacobi', 'alternative_cells', 'spec_problems',
           'spec_fingerprint', 'crn_variance_study', 'players_of', 'methodology', 'METRICS',
           'artifact_problems', 'financing_scope_problems', 'matrix_input_problems',
           'published_residual', 'reconciliation_passes',
           'marginals_input_problems', 'persistence_input_problems',
           'MAX_PLAYERS', 'MAX_PATH_EVALUATIONS', 'ATTRIBUTION_FORMAT', 'SPEC_FORMAT', 'LABEL',
           'COUPLING', 'NOTICE']
