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
import math
from fractions import Fraction
from itertools import combinations

from .. import dependence as D
from .. import joint as J
from .. import methods as M
from ...contracts.hashing import canonical_json, sha256
from ..schema import AascError
from .baseline import AascCreditError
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


def shapley(K, per_sub):
    """Exact per-path Shapley values from per-path coalition values ``per_sub`` ({sorted index
    tuple: [n floats]} for all 2^K coalitions). Same arithmetic as the Tranche IV attribution
    (exact fractional weights, same coalition order). Returns dict(phi=[K][n],
    efficiency_max_relative_error)."""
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
        worst = max(worst, abs(got - tot) / max(1.0, abs(tot)))
    return dict(phi=phi, efficiency_max_relative_error=worst)


def uncertainty(xs, z):
    """Mean of i.i.d. per-path contributions with its standard error and a normal interval
    (Monte Carlo sampling uncertainty only)."""
    n = len(xs)
    m = math.fsum(xs) / n
    var = math.fsum((x - m) ** 2 for x in xs) / (n - 1) if n > 1 else 0.0
    se = math.sqrt(var / n)
    lo, hi = m - z * se, m + z * se
    return dict(estimate=m, standard_error=se, lower=lo, upper=hi, paths=n,
                distinguishable_from_zero=lo > 0.0 or hi < 0.0,
                method='normal approximation over i.i.d. per-path contributions (sampling only)')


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
    for d, entries in sorted((doc.get('marginals') or {}).items()):
        if d not in run.drivers:
            p.append(f'{d} is not a stochastic driver of the run: it cannot be a marginal player')
            continue
        if not isinstance(entries, dict) or set(entries) != {str(t) for t in run.periods}:
            p.append(f'marginal:{d} needs one alternative per run period {run.periods}')
            continue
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
        if not p and not (isinstance(phi, (int, float)) and not isinstance(phi, bool)
                          and 0.0 <= phi < 1.0):
            p.append('persistence phi must lie in [0, 1)')
    return p


def counterfactual_spec(run, ledger, by, rationale, marginals=None, matrix=None,
                        persistence_phi=None):
    """A validated, fingerprinted SENSITIVITY COUNTERFACTUAL specification. Never written to any
    ledger; never an approval."""
    doc = dict(format=SPEC_FORMAT, label=LABEL, by=by, rationale=rationale,
               reference_run_id=run.run_id,
               reference_dependence_spec_fingerprint=run.record['dependence_spec_fingerprint'],
               marginals={d: copy.deepcopy(marginals[d]) for d in sorted(marginals or {})},
               matrix=None if matrix is None else [list(map(float, r)) for r in matrix],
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
def financing_group(gid, label, edits, by, reason):
    """One attribution player made of one or more supported term edits (canonical change
    requests; validated by terms)."""
    from ...comparison.attribution import ChangeGroup
    from .terms import _check, _request
    edits = list(edits)
    if not edits:
        raise AascCreditError('a financing group needs at least one edit')
    for e in edits:
        _check(e)
    return ChangeGroup(id=gid, changes=tuple(_request(e, by, reason) for e in edits),
                       label=label, documentation=reason)


def _groups_identity(groups):
    return [dict(id=g.id, label=g.label,
                 changes=[dict(operation=c.operation, facility_id=c.facility_id,
                               field=c.field, value=c.value) for c in g.changes])
            for g in groups]


def _prepare(reference, run, ledger, baseline, contract, doc, groups, settings, ack,
             max_path_evaluations):
    from ...comparison.attribution import _conflicts, _validate_groups
    from .lender import validate_return_settings
    from .record import EvaluationRecord, _is_issued
    if ack is not True:
        raise AascCreditError('the comprehensive attribution evaluates SENSITIVITY '
                              'COUNTERFACTUALS: pass acknowledge_sensitivity_counterfactual=True')
    if type(max_path_evaluations) is not int or not 1 <= max_path_evaluations <= \
            MAX_PATH_EVALUATIONS:
        raise AascCreditError(f'max_path_evaluations must be a whole number in [1, '
                              f'{MAX_PATH_EVALUATIONS:,}] (the authorized ceiling)')
    s = validate_return_settings(settings)
    if s['parity_audit'] != 'all':
        raise AascCreditError('full canonical parity on every path of every coalition is '
                              'required: parity_audit must be "all" (coverage is never reduced)')
    if not isinstance(reference, EvaluationRecord) or reference.origin == 'restored' or \
            not _is_issued(reference):
        raise AascCreditError('the reference evaluation must be an evaluation issued by '
                              'evaluate() in this session (a restored or foreign record has no '
                              'live authority)')
    st = reference.status(run, ledger, baseline, contract, settings)
    if st['status'] != 'current':
        raise AascCreditError(['the reference evaluation is not CURRENT for this run, ledger, '
                               'baseline, contract and settings'] + st['reasons'])
    J.require_current(run, ledger)
    if not isinstance(doc, dict) or doc.get('fingerprint') != spec_fingerprint(doc):
        raise AascCreditError('the counterfactual specification is not intact (fingerprint)')
    p = spec_problems(doc, run, ledger)
    if p:
        raise AascCreditError(['counterfactual specification refused'] + p)
    groups = list(groups)
    r = (_validate_groups(groups) + _conflicts(contract, groups)) if groups else []
    if r:
        raise AascCreditError(['financing groups refused'] + r)
    players = players_of(run, doc, groups)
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
    alt = alternative_cells(run, ledger, doc)
    factor = aligned_factor(run.drivers, run.spec['matrix'], doc['matrix']) \
        if doc.get('matrix') is not None else None
    return dict(reference=reference, run=run, ledger=ledger, baseline=baseline,
                contract=contract, doc=doc, groups=groups, settings=settings, s=s,
                players=players, K=K, need=need, alt=alt, factor=factor,
                max_path_evaluations=max_path_evaluations)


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
    """dict(status, vectors | reason, ident, returns) for coalition ``sub`` (player indices)."""
    from ...comparison.attribution import AttributionError, _build
    from ...contracts.adapter import forecast_contract
    from ..scenarios import operating_years
    from .baseline import evaluation_manifest
    E = _E()
    run, ledger, baseline, s = ctx['run'], ctx['ledger'], ctx['baseline'], ctx['settings']
    players = ctx['players']
    ids = [players[i] for i in sub]
    on = {x for x in ids if not x.startswith('financing:')}
    gidx = [ctx['groups'].index(next(g for g in ctx['groups'] if f'financing:{g.id}' == x))
            for x in ids if x.startswith('financing:')]
    ident = dict(coalition=ids, route='tranche_iv' if not on and seed is None else
                 'counterfactual', status='infeasible', reason=None, evaluation_id=None)
    H = baseline['horizon_years']
    try:
        version = _build(ctx['contract'], ctx['groups'], tuple(gidx))
    except (AttributionError, AascCreditError, ValueError) as exc:
        ident['reason'] = f'contract: {exc}'
        return dict(status='infeasible', ident=ident)
    ident['contract_version_fingerprint'] = version.version_fingerprint
    if ident['route'] == 'tranche_iv':
        try:
            rec = E.evaluate(run, ledger, baseline, version, s)
        except (AascCreditError, ValueError) as exc:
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
    try:
        ack = False
        manifest, _ = evaluation_manifest(run, ledger, baseline, version, s, ack)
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
        ident['reason'] = f'evaluation: {exc}'
        return dict(status='infeasible', ident=ident)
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
        out.update(status='partial (no exact Shapley)', shapley=None,
                   total=({m: _mean(vecs[full][m]) - _mean(vecs[()][m]) for m in METRICS[:3]}
                          if () in vecs and full in vecs else None))
        return out
    z = z_value(ctx['s']['risk']['confidence'])
    res = {}
    for metric in METRICS:
        if any(vecs[s_][metric] is None for s_ in subs):
            why = next(vecs[s_]['npv_reason'] for s_ in subs if vecs[s_][metric] is None)
            res[metric] = dict(value=None, reason=why + ' (in at least one coalition)')
            continue
        per_sub = {s_: vecs[s_][metric] for s_ in subs}
        sh = shapley(K, per_sub)
        if sh['efficiency_max_relative_error'] > EFFICIENCY_TOL:
            raise AascCreditError(f'{metric}: per-path Shapley efficiency fails (relative error '
                                  f'{sh["efficiency_max_relative_error"]:.3g}); nothing published')
        ref_v, tgt_v = _mean(per_sub[()]), _mean(per_sub[full])
        contrib = {players[k]: _mean(sh['phi'][k]) for k in range(K)}
        oat = {players[k]: _mean(per_sub[(k,)]) - ref_v for k in range(K)}
        totals = [a - b for a, b in zip(per_sub[full], per_sub[()])]
        res[metric] = dict(
            label=METRIC_LABELS[metric], reference_value=ref_v, target_value=tgt_v,
            total_change=tgt_v - ref_v, total_uncertainty=uncertainty(totals, z),
            contributions=contrib,
            uncertainty={players[k]: uncertainty(sh['phi'][k], z) for k in range(K)},
            one_at_a_time=oat, interactions={p: contrib[p] - oat[p] for p in players},
            efficiency_max_relative_error=sh['efficiency_max_relative_error'],
            efficiency_paths_checked=n,
            residual=ref_v + math.fsum(contrib.values()) - tgt_v, exact=True)
    out.update(status='complete', shapley=res, total=None,
               method='exact Shapley over all 2^K coalitions; per-path efficiency checked on '
                      'every path')
    return out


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
    """CURRENT only while the reference evaluation is current for the live context and the
    counterfactual specification, financing groups and methodology are unchanged."""
    reasons = []
    b = att['basis']
    if b['reference_evaluation_id'] != getattr(reference, 'evaluation_id', None):
        reasons.append('the attribution was built from another reference evaluation')
    else:
        st = reference.status(run, ledger, baseline, contract, settings)
        reasons += ['the reference evaluation is HISTORICAL: ' + x for x in st['reasons']]
    if run is None or run.run_id != b['run_id']:
        reasons.append('the AASC run changed')
    if (doc or {}).get('fingerprint') != b['counterfactual_spec_fingerprint']:
        reasons.append('the counterfactual specification changed since the attribution')
    if _groups_identity(list(groups)) != b['financing_groups']:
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
    missing = [x for x in coalition if x not in players]
    if missing:
        raise AascCreditError(f'unknown players {missing}')
    if not any(not x.startswith('financing:') for x in coalition):
        raise AascCreditError('independent innovations only change operating players: include at '
                              'least one operating player')
    if independent_seed == run.record['seed']:
        raise AascCreditError('the independent seed must differ from the run seed')
    sub = tuple(sorted(players.index(x) for x in coalition))
    H = baseline['horizon_years']
    refv = _vectors(reference.paths, reference.manifest['settings'], H)
    shared = _evaluate_coalition(ctx, sub)
    indep = _evaluate_coalition(ctx, sub, seed=independent_seed)
    for r, what in ((shared, 'shared'), (indep, 'independent')):
        if r['status'] != 'feasible':
            raise AascCreditError(f'{what}-innovation coalition infeasible: {r["ident"]["reason"]}')
    n = run.n

    def var(v):
        m = math.fsum(v) / n
        return math.fsum((x - m) ** 2 for x in v) / (n - 1)
    out = {}
    for metric in METRICS:
        a, b, c = refv[metric], shared['vectors'][metric], indep['vectors'][metric]
        if a is None or b is None or c is None:
            continue
        d = [x - y for x, y in zip(b, a)]
        paired = math.sqrt(var(d) / n)
        ind = math.sqrt(var(c) / n + var(a) / n)
        out[metric] = dict(paired_standard_error=paired, independent_standard_error=ind,
                           ratio=paired / ind if ind > 0 else None,
                           mean_difference_shared=_mean(b) - _mean(a),
                           mean_difference_independent=_mean(c) - _mean(a),
                           vectors=dict(reference=a, alternative=b, independent_alternative=c))
    return dict(coalition=list(coalition), independent_seed=independent_seed, paths=n,
                metrics=out,
                note='empirical observation for this run and coalition: common random numbers '
                     'reduce the variance of a difference only when the paired path values are '
                     'positively correlated; this is measured here, not assumed')


__all__ = ['attribute_comprehensive', 'attribution_status', 'counterfactual_spec',
           'uniform_marginal', 'financing_group', 'aligned_factor', 'procrustes_align',
           'shapley', 'uncertainty', 'generate', 'svd_jacobi', 'alternative_cells', 'spec_problems',
           'spec_fingerprint', 'crn_variance_study', 'players_of', 'methodology', 'METRICS',
           'MAX_PLAYERS', 'MAX_PATH_EVALUATIONS', 'ATTRIBUTION_FORMAT', 'SPEC_FORMAT', 'LABEL',
           'COUPLING', 'NOTICE']
