"""AASC Tranche III: the joint operating-driver PREVIEW (gate, specification, approval,
sampler, diagnostics, joint events). Uses ``dependence`` for the mathematics.

Gate: every selected driver-period passes ``AnchorLedger.eligibility`` (approved, current,
exact forecast / calibration identity, economically coherent support, numerically supported,
finite mean, finite non-negative variance, no unresolved legacy requirement). Nothing is
substituted for an ineligible marginal. Every realised draw passes ``methods.validate_draws``;
an invalid draw fails the run (never clipped, dropped, redrawn, replaced or truncated).

Preview only: no production forecast, financing, debt, covenant or credit metric is read for
writing or changed.
"""
import hashlib
import json
import math
import platform
import sys

from . import dependence as D
from . import methods as M
from .canonical import canonical_json, fingerprint
from .drivers import DRIVERS
from .schema import SCENARIOS, AascError

SPEC_FORMAT = 'AASC-DEPENDENCE-SPEC-1'
LEDGER_FORMAT = 'AASC-DEPENDENCE-LEDGER-1'
RUN_FORMAT = 'AASC-JOINT-RUN-1'
ACTIONS = ('proposed', 'approved', 'withdrawn')
RUN_KINDS = ('approved', 'illustrative', 'independence')
PREVIEW_ONLY = ('JOINT OPERATING-DRIVER PREVIEW ONLY: not a production credit simulation, not '
                'completed financial statements; no PD, LGD, EAD, expected loss, lender IRR, '
                'financing, debt or covenant result is calculated or changed. Synthetic data.')


# ---- marginal gate -----------------------------------------------------------------------
def period_problems(periods):
    if not isinstance(periods, (list, tuple)) or not periods:
        return ['select at least one forecast period']
    if any(isinstance(p, bool) or not isinstance(p, int) for p in periods):
        return ['periods must be whole numbers']
    out = []
    if list(periods) != sorted(set(periods)):
        out.append('periods must be unique and ascending')
    elif any(b - a != 1 for a, b in zip(periods, periods[1:])):
        out.append('periods must be consecutive: one AR(1) step is one forecast period')
    if len(periods) > D.MAX_PERIODS:
        out.append(f'at most {D.MAX_PERIODS} periods')
    return out


def gate(anchors, drivers, periods, version=None):
    """Marginal eligibility for every selected (driver, period), with NO substitution. Returns
    dict(ok, problems, stochastic, fixed, cells) where cells[(d, p)] holds the governing
    record identity, the distribution, the bear / base / bull values and the percentiles."""
    problems = D.selection_problems(list(drivers)) + period_problems(periods)
    cells, by_driver = {}, {}
    if problems:
        return dict(ok=False, problems=problems, stochastic=[], fixed=[], cells={})
    snap = anchors.forecast.snapshot(version)
    for d in drivers:
        for p in periods:
            e = anchors.eligibility(d, p, version)
            if not e['joint_simulation_eligible']:
                problems.append(f'{d}, period {p}: NOT eligible (no substitute is used) - '
                                + '; '.join(e['reasons'] or [f'approval status {e["approval"]}']))
                continue
            rec = anchors.get(d, p, version)
            vals = {s: (lambda q: None if q is None or q['status'] != 'present' else
                        q['value'])(snap.point(s, d, p)) for s in SCENARIOS}
            res = M.calibrate(d, vals, rec['percentiles'], rec['spec'])
            if res['status'] != 'ok':
                problems.append(f'{d}, period {p}: calibration not available ({res["status"]})')
                continue
            det = isinstance(res['dist'], M.Deterministic)
            cells[(d, p)] = dict(driver_id=d, period_index=p, dist=res['dist'], values=vals,
                                 percentiles=rec['percentiles'], deterministic=det,
                                 method=rec['spec']['method'],
                                 calibration_fingerprint=rec['calibration_fingerprint'])
            by_driver.setdefault(d, []).append(det)
    stochastic = [d for d in drivers if d in by_driver and not all(by_driver[d])]
    fixed = [d for d in drivers if d in by_driver and all(by_driver[d])]
    return dict(ok=not problems, problems=problems, stochastic=stochastic, fixed=fixed,
                cells=cells, forecast_version=snap.version, forecast_fingerprint=snap.fingerprint)


def marginal_identities(g, drivers, periods):
    return [dict(driver_id=d, period_index=p,
                 calibration_fingerprint=g['cells'][(d, p)]['calibration_fingerprint'],
                 method=g['cells'][(d, p)]['method'],
                 deterministic=g['cells'][(d, p)]['deterministic'])
            for d in drivers for p in periods if (d, p) in g['cells']]


# ---- dependence specification -------------------------------------------------------------
def pair_key(a, b):
    return f'{a}|{b}'


def build_spec(anchors, drivers, periods, matrix=None, relationships=None,
               independence_rationale='', persistence=None, version=None):
    """A dependence specification over the CURRENT eligible marginals. The matrix covers the
    stochastic drivers only, in selection order; ``matrix=None`` gives an initial identity
    DRAFT whose independence still has to be justified before approval."""
    g = gate(anchors, drivers, periods, version)
    if not g['ok']:
        raise AascError(['the selection cannot form a dependence specification:']
                        + g['problems'])
    st = g['stochastic']
    if matrix is None:
        matrix = D.identity(len(st))
    return dict(format=SPEC_FORMAT, deal_id=anchors.forecast.deal_id, drivers=list(st),
                fixed_drivers=list(g['fixed']), periods=list(periods),
                copula=dict(method=D.METHOD, version=D.METHOD_VERSION),
                matrix=[[float(x) for x in row] for row in matrix],
                relationships=dict(relationships or {}),
                independence_rationale=independence_rationale,
                persistence=dict(persistence or dict(method=D.PERSISTENCE_METHOD,
                                                     version=D.PERSISTENCE_VERSION, phi=None,
                                                     source=None, rationale='')),
                marginals=marginal_identities(g, list(st) + list(g['fixed']), periods))


def spec_fingerprint(spec):
    return fingerprint(spec)


def spec_problems(spec, for_approval=False):
    """Structure, matrix and (for approval) provenance problems of a specification."""
    if not isinstance(spec, dict) or spec.get('format') != SPEC_FORMAT:
        return [f'not a {SPEC_FORMAT} specification']
    out = []
    drv, fixed = list(spec.get('drivers', [])), list(spec.get('fixed_drivers', []))
    out += D.selection_problems(drv + fixed) + period_problems(spec.get('periods'))
    if spec.get('copula') != dict(method=D.METHOD, version=D.METHOD_VERSION):
        out.append(f'copula must be {D.METHOD} v{D.METHOD_VERSION} (Student-t copulas are a '
                   'documented candidate extension, not executable)')
    if out:
        return out
    rep = D.matrix_report(drv, spec.get('matrix'))
    out += rep['problems']
    out += D.persistence_problems(spec.get('persistence'), require_provenance=for_approval)
    cells = len(drv) * len(spec['periods'])
    if cells == 0:
        out.append('no stochastic driver is selected: there is nothing to make dependent')
    if for_approval and rep['status'] == 'ok':
        rel = spec.get('relationships', {})
        zero = []
        for i in range(len(drv)):
            for j in range(i + 1, len(drv)):
                key, v = pair_key(drv[i], drv[j]), spec['matrix'][i][j]
                if v == 0.0:
                    zero.append(key)
                    continue
                r = rel.get(key) or {}
                if r.get('source') not in D.SOURCES:
                    out.append(f'{key} = {v:g}: the source must be one of {list(D.SOURCES)}')
                if not str(r.get('rationale') or '').strip():
                    out.append(f'{key} = {v:g}: a rationale is required (why this correlation)')
                if r.get('confidence') not in D.CONFIDENCE:
                    out.append(f'{key} = {v:g}: the confidence designation must be one of '
                               f'{list(D.CONFIDENCE)} (an analyst designation, not a '
                               'statistical confidence level)')
        if zero and not str(spec.get('independence_rationale') or '').strip():
            out.append(f'{len(zero)} pair(s) are set to zero correlation ({", ".join(zero)}): '
                       'independence is also an assumption and needs a rationale')
    return out


def spec_view(spec):
    """Validation report for display (never mutates the specification)."""
    rep = D.matrix_report(spec['drivers'], spec['matrix'])
    return dict(fingerprint=spec_fingerprint(spec), matrix=rep,
                draft_problems=spec_problems(spec, for_approval=False),
                approval_problems=spec_problems(spec, for_approval=True))


# ---- approval ledger ----------------------------------------------------------------------
class DependenceLedger:
    """Append-only dependence approvals for one workspace, bound to an AnchorLedger.

    Identity policy (carry-forward): an approved specification applies while EVERY marginal it
    names is still governed by the identical calibration record (same calibration fingerprint,
    which binds the forecast points, percentiles and full method specification) and is still
    eligible. A forecast edit elsewhere (other drivers or periods) leaves those identities
    unchanged and the approval carries forward, verified by fingerprint equality; any edit,
    recalibration, removal or eligibility loss of a named marginal makes it STALE. History is
    never rewritten: historical approvals stay in the history, separate from current status."""

    def __init__(self, anchors):
        self.anchors = anchors
        self._events = []

    def history(self):
        return [json.loads(t) for t in self._events]

    def _latest(self):
        ev = self.history()
        return ev[-1] if ev else None

    def record(self, spec, who, rationale, status, expected_fingerprint,
               acknowledge_singular=False, recorded_at=None):
        """Record the DISPLAYED specification. ``expected_fingerprint`` is the fingerprint of the
        specification the analyst is looking at; a different specification (unsaved edits,
        another tab, a stale page) is refused, as is one whose marginals are no longer the
        current governing records."""
        problems = []
        if status not in ('proposed', 'approved'):
            problems.append('status must be proposed or approved')
        if not isinstance(who, str) or not who.strip():
            problems.append('the analyst name is required')
        if spec_fingerprint(spec) != expected_fingerprint:
            problems.append('the specification differs from the one displayed (unsaved or '
                            'changed values): review the displayed configuration again')
        problems += spec_problems(spec, for_approval=status == 'approved')
        if not problems:
            if spec.get('deal_id') != self.anchors.forecast.deal_id:
                problems.append('the specification belongs to another deal')
            g = gate(self.anchors, spec['drivers'] + spec['fixed_drivers'], spec['periods'])
            if not g['ok']:
                problems += ['marginal eligibility failed:'] + g['problems']
            elif marginal_identities(g, spec['drivers'] + spec['fixed_drivers'],
                                     spec['periods']) != spec['marginals'] or \
                    g['stochastic'] != spec['drivers']:
                problems.append('STALE displayed configuration: a marginal calibration changed '
                                'since this specification was built; rebuild and review it')
        rep = D.matrix_report(spec['drivers'], spec['matrix']) if not problems else None
        if status == 'approved' and not problems:
            if not str(rationale or '').strip():
                problems.append('an approval needs a rationale')
            if rep['singular'] and not acknowledge_singular:
                problems.append(f'the matrix is SINGULAR (rank {rep["rank"]} of '
                                f'{len(spec["drivers"])}): approval requires an explicit '
                                'acknowledgement of the exact linear dependence')
        if problems:
            raise AascError(problems)
        snap = self.anchors.forecast.snapshot()
        ev = dict(seq=len(self._events) + 1, action=status, spec=json.loads(canonical_json(spec)),
                  spec_fingerprint=expected_fingerprint, by=who.strip(), rationale=rationale or '',
                  recorded_at=recorded_at, forecast_version=snap.version,
                  forecast_fingerprint=snap.fingerprint,
                  matrix_summary=dict(eigenvalues=rep['eigenvalues'], rank=rep['rank'],
                                      singular=rep['singular'],
                                      reconstruction_error=rep['reconstruction_error']),
                  acknowledged_singular=bool(acknowledge_singular and rep['singular']),
                  origin='recorded')
        ev['record_fingerprint'] = fingerprint(ev)
        self._events.append(canonical_json(ev))
        return ev

    def withdraw(self, who, recorded_at=None):
        last = self._latest()
        if last is None or last['action'] == 'withdrawn':
            raise AascError('there is no dependence specification to withdraw')
        if not isinstance(who, str) or not who.strip():
            raise AascError('the analyst name is required')
        ev = dict(last, seq=len(self._events) + 1, action='withdrawn', by=who.strip(),
                  rationale='', recorded_at=recorded_at, origin='recorded')
        ev.pop('record_fingerprint')
        ev['record_fingerprint'] = fingerprint(ev)
        self._events.append(canonical_json(ev))

    def current(self):
        last = self._latest()
        return None if last is None or last['action'] == 'withdrawn' else last

    def status(self):
        """dict(status 'not_set' | 'proposed' | 'approved' | 'stale', reasons, record). 'stale':
        the recorded specification no longer matches the current eligible marginals."""
        cur = self.current()
        if cur is None:
            return dict(status='not_set', reasons=[], record=None)
        spec = cur['spec']
        g = gate(self.anchors, spec['drivers'] + spec['fixed_drivers'], spec['periods'])
        reasons = list(g['problems'])
        if g['ok']:
            now = {(m['driver_id'], m['period_index']): m['calibration_fingerprint'] for m in
                   marginal_identities(g, spec['drivers'] + spec['fixed_drivers'],
                                       spec['periods'])}
            for m in spec['marginals']:
                key = (m['driver_id'], m['period_index'])
                if now.get(key) != m['calibration_fingerprint']:
                    reasons.append(f'{key[0]}, period {key[1]}: the governing calibration '
                                   'record changed since this specification was recorded')
            if g['stochastic'] != spec['drivers']:
                reasons.append('the stochastic / deterministic classification changed')
        return dict(status='stale' if reasons else cur['action'], reasons=reasons, record=cur)

    def approved_spec(self):
        """The approved specification if it is CURRENT; raises otherwise."""
        st = self.status()
        if st['status'] != 'approved':
            raise AascError([f'no current approved dependence specification (status: '
                             f'{st["status"]})'] + st['reasons'])
        return st['record']['spec']

    def to_document(self):
        return dict(format=LEDGER_FORMAT, events=self.history())

    @classmethod
    def from_document(cls, doc, anchors):
        """Validated restore: every event's fingerprints are recomputed, every approved matrix is
        re-validated and every marginal identity must exist as an approved record in the anchor
        history. Nothing is migrated silently; any failure refuses the whole document."""
        if not isinstance(doc, dict) or doc.get('format') != LEDGER_FORMAT:
            raise AascError(f'not a {LEDGER_FORMAT} document')
        led = cls(anchors)
        approved_fps = {e['calibration_fingerprint'] for e in anchors.history()
                        if e['action'] == 'approved'}
        for i, ev in enumerate(doc.get('events', []), 1):
            if not isinstance(ev, dict) or ev.get('seq') != i or ev.get('action') not in ACTIONS:
                raise AascError(f'dependence event {i}: malformed or out of order')
            body = {k: v for k, v in ev.items() if k != 'record_fingerprint'}
            if fingerprint(body) != ev.get('record_fingerprint'):
                raise AascError(f'dependence event {i}: record fingerprint mismatch')
            if spec_fingerprint(ev['spec']) != ev['spec_fingerprint']:
                raise AascError(f'dependence event {i}: specification fingerprint mismatch')
            probs = spec_problems(ev['spec'], for_approval=ev['action'] == 'approved')
            if probs and ev['action'] != 'withdrawn':
                raise AascError([f'dependence event {i}: specification no longer valid:'] + probs)
            if ev['action'] == 'approved':
                missing = [m for m in ev['spec']['marginals']
                           if m['calibration_fingerprint'] not in approved_fps]
                if missing:
                    raise AascError(f'dependence event {i}: {len(missing)} marginal identity(ies) '
                                    'are not approved records of this anchor history')
            led._events.append(canonical_json(ev))
        return led


# ---- sampler ------------------------------------------------------------------------------
class JointRun:
    """A reproducible joint preview run. ``latent`` and ``values`` are flat arrays indexed
    [(path * T + t) * N + j] (path, period position, stochastic driver position): the identity of
    every latent shock and its transformed operating value is preserved."""

    def __init__(self, record, latent, values, cells, spec):
        self.record, self.latent, self.values = record, latent, values
        self.cells, self.spec = cells, spec
        self.n = record['n_paths']
        self.drivers, self.periods = record['driver_order'], record['periods']
        self.T, self.N = len(self.periods), len(self.drivers)

    def idx(self, path, t, j):
        return (path * self.T + t) * self.N + j

    def column(self, which, driver, period):
        j, t = self.drivers.index(driver), self.periods.index(period)
        arr = self.latent if which == 'latent' else self.values
        return [arr[self.idx(k, t, j)] for k in range(self.n)]

    def value(self, path, driver, period):
        if driver in self.record['fixed_drivers']:
            return self.cells[(driver, period)]['dist'].base
        return self.values[self.idx(path, self.periods.index(period), self.drivers.index(driver))]


def _digest(*arrays):
    h = hashlib.sha256()
    for a in arrays:
        b = a
        if sys.byteorder == 'big':
            b = type(a)(a.typecode, a)
            b.byteswap()
        h.update(b.tobytes())
    return h.hexdigest()


def independence_spec(spec):
    """The explicitly defined INDEPENDENCE comparison: identity latent matrix, phi = 0, same
    drivers, periods and marginals."""
    out = json.loads(canonical_json(spec))
    out['matrix'] = D.identity(len(spec['drivers']))
    out['relationships'] = {}
    out['independence_rationale'] = 'explicitly defined independence (comparison only)'
    out['persistence'] = dict(method=D.PERSISTENCE_METHOD, version=D.PERSISTENCE_VERSION,
                              phi=0.0, source='analyst_judgment',
                              rationale='independence comparison: no persistence')
    return out


def simulate(anchors, spec, seed, n_paths, kind='approved', ledger=None, run_label=''):
    """Generate a joint preview run. kind 'approved' needs the CURRENT approved specification of
    ``ledger`` (exactly this one); 'illustrative' runs an unapproved valid specification, labelled;
    'independence' runs independence_spec(...) of a specification. Marginals always pass the gate
    at run time; every draw is validated; any invalid draw fails the whole run."""
    if kind not in RUN_KINDS:
        raise AascError(f'run kind must be one of {list(RUN_KINDS)}')
    if isinstance(n_paths, bool) or not isinstance(n_paths, int) or \
            not 2 <= n_paths <= D.MAX_PATHS:
        raise AascError(f'the number of paths must be a whole number in [2, {D.MAX_PATHS}]')
    if kind == 'approved':
        if ledger is None:
            raise AascError('an approved run needs the dependence ledger')
        appr = ledger.approved_spec()
        if spec_fingerprint(appr) != spec_fingerprint(spec):
            raise AascError('only the CURRENT APPROVED specification can be used for an approved '
                            'run (the displayed specification differs: unsaved values are never '
                            'used by an approved simulation)')
    probs = spec_problems(spec, for_approval=kind != 'illustrative')
    if probs:
        raise AascError(['the specification cannot be simulated:'] + probs)
    drivers, periods = spec['drivers'], spec['periods']
    g = gate(anchors, drivers + spec['fixed_drivers'], periods)
    if not g['ok']:
        raise AascError(['marginal eligibility failed (no substitute is used):'] + g['problems'])
    if marginal_identities(g, drivers + spec['fixed_drivers'], periods) != spec['marginals']:
        raise AascError('the specification is STALE: its marginal identities are no longer the '
                        'current governing calibrations')
    N, T = len(drivers), len(periods)
    if n_paths * N * T > D.MAX_CELLS:
        raise AascError(f'{n_paths} paths x {T} periods x {N} drivers exceeds the preview '
                        f'memory limit of {D.MAX_CELLS} cells')
    rep = D.matrix_report(drivers, spec['matrix'])
    c, rank = rep['factor'], rep['rank']
    phi = float(spec['persistence']['phi'])
    a = math.sqrt(1.0 - phi * phi)
    dists = [[g['cells'][(d, p)]['dist'] for d in drivers] for p in periods]
    rng = D.LatentRng(seed)
    lat, val = D.new_values_array(n_paths * T * N), D.new_values_array(n_paths * T * N)
    beyond = 0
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
                                    'latent shock; the run fails')
                if abs(zi) > D.VALIDATED_Z:
                    beyond += 1
                lat[base + i] = zi
                val[base + i] = D.latent_value(dists[t][i], zi)
            prev = z
    for t, p in enumerate(periods):
        for i, d in enumerate(drivers):
            col = [val[(k * T + t) * N + i] for k in range(n_paths)]
            try:
                M.validate_draws(dists[t][i], col)
            except AascError as e:
                raise AascError([f'{d}, period {p}: per-draw validation failed; the run fails '
                                 '(nothing is clipped, dropped, redrawn, replaced or truncated)']
                                + e.problems)
    snap = anchors.forecast.snapshot()
    record = dict(
        format=RUN_FORMAT, preview_only=True, designation=PREVIEW_ONLY, kind=kind,
        label=run_label, deal_id=anchors.forecast.deal_id, forecast_version=snap.version,
        forecast_fingerprint=snap.fingerprint,
        marginal_calibrations=spec['marginals'], dependence_spec_fingerprint=spec_fingerprint(spec),
        dependence_spec=json.loads(canonical_json(spec)),
        approved_record_fingerprint=(ledger.current()['record_fingerprint']
                                     if kind == 'approved' else None),
        driver_order=list(drivers), fixed_drivers=list(spec['fixed_drivers']),
        periods=list(periods), copula=dict(spec['copula']), matrix=spec['matrix'],
        factor_rank=rank, reconstruction_error=rep['reconstruction_error'],
        persistence=dict(spec['persistence']), rng=D.RNG_NAME, rng_implementation=D.RNG_IMPL,
        rng_note=D.RNG_IMPL_NOTE, python=platform.python_version(), seed=seed,
        n_paths=n_paths,
        validation=dict(marginal_gate='passed for every driver-period (exact calibration '
                                      'identities above)',
                        per_draw=f'{n_paths * N * T} draws finite and inside their support',
                        latent_beyond_validated_grid=beyond,
                        latent_beyond_note=f'|z| > {D.VALIDATED_Z:.4f} (beyond the 1e-9 tail of '
                                           'the Tranche II validation grid): computed by the same '
                                           'closed-form maps and checked per draw'),
        path_digest=_digest(lat, val))
    record['run_id'] = fingerprint(record)
    return JointRun(record, lat, val, g['cells'], spec)


def verify_run(anchors, record, ledger=None):
    """Regenerate a recorded run from its own specification, seed and path count and compare the
    path digest (reproducibility check). The marginals must still be the recorded ones (the gate
    and identity checks apply again); an approved run needs that specification to be the current
    approved one."""
    spec = record['dependence_spec']
    if spec_fingerprint(spec) != record['dependence_spec_fingerprint']:
        raise AascError('the run record\'s specification does not match its fingerprint')
    run = simulate(anchors, spec, record['seed'], record['n_paths'], record['kind'], ledger,
                   record.get('label', ''))
    return run.record['path_digest'] == record['path_digest'], run


# ---- diagnostics --------------------------------------------------------------------------
def adverse_side(driver_id):
    a = DRIVERS[driver_id]['adverse_direction']
    return dict(lower='below', higher='above').get(a)


def _tail(dist, x, side):
    return dist.cdf(x) if side == 'below' else dist.sf(x)


def _hit(v, x, side):
    return v <= x if side == 'below' else v > x


def marginal_reconciliation(run):
    """Per stochastic driver-period: analytic quantile versus empirical quantile, and the
    empirical CDF at the analytic quantile with its binomial standard error (density-free), plus
    the original bear / base / bull values with the simulated breach frequency of the bear value
    against its approved tail probability."""
    rows = []
    for d in run.drivers:
        for p in run.periods:
            cell = run.cells[(d, p)]
            dist = cell['dist']
            if cell['deterministic']:
                continue
            xs = sorted(run.column('values', d, p))
            n = len(xs)
            pct = cell['percentiles']
            probs = sorted({0.01, 0.1, 0.5, 0.9, 0.99, pct['bear'], pct['bull']})
            for u in probs:
                q = dist.ppf(u)
                k = _bisect_le(xs, q)
                se = math.sqrt(u * (1 - u) / n)
                rows.append(dict(driver_id=d, period_index=p, probability=u, analytic=q,
                                 empirical=D.empirical_quantile(xs, u),
                                 empirical_cdf_at_analytic=k / n, standard_error=se,
                                 z=(k / n - u) / se))
    return rows


def _bisect_le(sorted_xs, x):
    lo, hi = 0, len(sorted_xs)
    while lo < hi:
        mid = (lo + hi) // 2
        if sorted_xs[mid] <= x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def scenario_breaches(run):
    """How often simulated drivers breach their ORIGINAL bear value in the adverse direction,
    against the approved tail probability of the bear anchor."""
    out = []
    for d in run.drivers:
        side = adverse_side(d)
        for p in run.periods:
            cell = run.cells[(d, p)]
            if cell['deterministic'] or side is None:
                continue
            bear = cell['values']['bear']
            xs = run.column('values', d, p)
            k = sum(1 for v in xs if _hit(v, bear, side))
            expected = _tail(cell['dist'], bear, side)
            out.append(dict(driver_id=d, period_index=p, bear=bear, side=side,
                            approved_probability=expected, **D.proportion(k, run.n)))
    return out


def correlation_diagnostics(run):
    """Per pair and period: input latent correlation, realised latent Pearson (with its large-
    sample standard error (1 - rho^2) / sqrt(n)), realised Spearman of the operating values with
    the Gaussian-copula reference (6 / pi) asin(rho / 2), and realised Pearson of the operating
    values (depends on the marginals; NOT specified by the matrix)."""
    out = []
    m = run.spec['matrix']
    for i in range(run.N):
        for j in range(i + 1, run.N):
            for p in run.periods:
                zi, zj = run.column('latent', run.drivers[i], p), run.column('latent',
                                                                            run.drivers[j], p)
                xi, xj = run.column('values', run.drivers[i], p), run.column('values',
                                                                            run.drivers[j], p)
                rho = m[i][j]
                out.append(dict(pair=(run.drivers[i], run.drivers[j]), period_index=p,
                                input_latent=rho, realised_latent=D.pearson(zi, zj),
                                latent_se=(1 - rho * rho) / math.sqrt(run.n),
                                spearman_reference=D.spearman_reference(rho),
                                realised_spearman_values=D.spearman(xi, xj),
                                realised_pearson_values=D.pearson(xi, xj)))
    return out


def temporal_diagnostics(run):
    """Lag-1 latent autocorrelation per driver (pooled over consecutive period pairs) against
    phi, and the contemporaneous latent correlation of each pair per period (it must stay R)."""
    phi = run.spec['persistence']['phi']
    out = []
    for d in run.drivers:
        if run.T < 2:
            break
        a, b = [], []
        for t in range(run.T - 1):
            a += run.column('latent', d, run.periods[t])
            b += run.column('latent', d, run.periods[t + 1])
        out.append(dict(driver_id=d, phi=phi, realised_lag1=D.pearson(a, b),
                        se=(1 - phi * phi) / math.sqrt(run.n * (run.T - 1))))
    return out


def persistence_diagnostics(run):
    """Adverse persistence of bear breaches: P(breach at t+1 | breach at t) against the
    unconditional frequency, and the distribution of the longest run of consecutive breaches."""
    out = []
    for d in run.drivers:
        side = adverse_side(d)
        if side is None or run.T < 2:
            continue
        hits = [[_hit(run.value(k, d, p), run.cells[(d, p)]['values']['bear'], side)
                 for p in run.periods] for k in range(run.n)]
        both = sum(1 for h in hits for t in range(run.T - 1) if h[t] and h[t + 1])
        first = sum(1 for h in hits for t in range(run.T - 1) if h[t])
        uncond = sum(1 for h in hits for t in range(1, run.T) if h[t]) / (run.n * (run.T - 1))
        longest = {}
        for h in hits:
            best = cur = 0
            for x in h:
                cur = cur + 1 if x else 0
                best = max(best, cur)
            longest[best] = longest.get(best, 0) + 1
        out.append(dict(driver_id=d, conditional=both / first if first else None,
                        conditional_n=first, unconditional=uncond,
                        longest_run_distribution=dict(sorted(longest.items()))))
    return out


def percentile_trajectories(run, probs=(0.1, 0.5, 0.9)):
    out = []
    for d in run.drivers + run.record['fixed_drivers']:
        for p in run.periods:
            cell = run.cells[(d, p)]
            if d in run.record['fixed_drivers']:
                emp = {u: cell['dist'].base for u in probs}
            else:
                xs = sorted(run.column('values', d, p))
                emp = {u: D.empirical_quantile(xs, u) for u in probs}
            out.append(dict(driver_id=d, period_index=p, **{f'P{round(u * 100)}': v for u, v in
                                                            emp.items()},
                            bear=cell['values']['bear'], base=cell['values']['base'],
                            bull=cell['values']['bull'], deterministic=cell['deterministic']))
    return out


def path_table(run, path):
    if not 0 <= path < run.n:
        raise AascError(f'path must be in [0, {run.n - 1}]')
    rows = []
    for d in run.drivers + run.record['fixed_drivers']:
        for t, p in enumerate(run.periods):
            fixed = d in run.record['fixed_drivers']
            rows.append(dict(driver_id=d, period_index=p,
                             latent=None if fixed else run.latent[run.idx(path, t,
                                                                          run.drivers.index(d))],
                             value=run.value(path, d, p), **run.cells[(d, p)]['values'],
                             fixed=fixed))
    return rows


# ---- joint events -------------------------------------------------------------------------
EVENT_KINDS = ('all', 'any', 'at_least', 'consecutive')


def event_problems(event, run_or_spec):
    spec = run_or_spec.spec if isinstance(run_or_spec, JointRun) else run_or_spec
    out = []
    if not isinstance(event, dict) or event.get('kind') not in EVENT_KINDS:
        return [f'event kind must be one of {list(EVENT_KINDS)}']
    conds = event.get('conditions') or []
    if not conds:
        out.append('an event needs at least one condition')
    known = spec['drivers'] + spec['fixed_drivers']
    for c in conds:
        if c.get('driver_id') not in known:
            out.append(f'condition driver {c.get("driver_id")!r} is not in the specification')
        if c.get('period_index') not in spec['periods']:
            out.append(f'condition period {c.get("period_index")!r} is not in the specification')
        if c.get('side') not in ('below', 'above'):
            out.append('side must be "below" (X <= x, inclusive) or "above" (X > x, strict)')
        th = c.get('threshold')
        if isinstance(th, dict):
            if th.get('scenario') not in SCENARIOS:
                out.append('a scenario threshold must name bear, base or bull')
        elif isinstance(th, bool) or not isinstance(th, (int, float)) or not math.isfinite(th):
            out.append(f'threshold must be a finite number or a scenario reference: {th!r}')
    if len({(c.get('driver_id'), c.get('period_index')) for c in conds}) != len(conds):
        out.append('each driver-period may appear once per event (define a region by one '
                   'condition per side in separate events, or use "all" with distinct cells)')
    k = event.get('k')
    if event.get('kind') in ('at_least', 'consecutive'):
        if isinstance(k, bool) or not isinstance(k, int) or not 1 <= k <= len(conds):
            out.append(f'k must be a whole number in [1, {len(conds)}]')
    if event.get('kind') == 'consecutive' and not out:
        if len({c['driver_id'] for c in conds}) != 1:
            out.append('a consecutive-period event concerns one driver')
        ps = [c['period_index'] for c in conds]
        if ps != sorted(ps) or any(b - a != 1 for a, b in zip(ps, ps[1:])):
            out.append('a consecutive-period event lists consecutive periods in order')
    return out


def _resolve(cell, threshold):
    return cell['values'][threshold['scenario']] if isinstance(threshold, dict) else \
        float(threshold)


def describe_condition(c, x):
    d = c['driver_id']
    rel = '<=' if c['side'] == 'below' else '>'
    adv = adverse_side(d)
    direction = ('adverse direction' if adv == c['side'] else 'favourable direction') if adv \
        else 'direction defined by the analyst'
    ref = f' ({c["threshold"]["scenario"]} value)' if isinstance(c['threshold'], dict) else ''
    return f'{d} period {c["period_index"]}: X {rel} {x:g}{ref} [{direction}]'


def evaluate_event(run, event):
    """Simulated frequency with binomial standard error and Wilson 95% interval; analytic
    references: exact independence (product of approved marginal tail probabilities) and, for
    two conditions on continuous marginals, the Gaussian-copula bivariate-normal value under the
    run's own matrix and persistence."""
    probs = event_problems(event, run)
    if probs:
        raise AascError(probs)
    conds = event['conditions']
    res = [(c, run.cells[(c['driver_id'], c['period_index'])]) for c in conds]
    xs = [_resolve(cell, c['threshold']) for c, cell in res]
    hits_per_path = []
    for k in range(run.n):
        h = [_hit(run.value(k, c['driver_id'], c['period_index']), x, c['side'])
             for (c, _), x in zip(res, xs)]
        hits_per_path.append(h)
    kind, kk = event['kind'], event.get('k')

    def occurs(h):
        if kind == 'all':
            return all(h)
        if kind == 'any':
            return any(h)
        if kind == 'at_least':
            return sum(h) >= kk
        run_ = best = 0
        for x in h:
            run_ = run_ + 1 if x else 0
            best = max(best, run_)
        return best >= kk
    flags = [occurs(h) for h in hits_per_path]
    out = dict(name=event.get('name', ''), kind=kind, k=kk,
               inequalities=[describe_condition(c, x) for (c, _), x in zip(res, xs)],
               convention=M.CONVENTION, **D.proportion(sum(flags), run.n), flags=flags)
    marg = [_tail(cell['dist'], x, c['side']) for (c, cell), x in zip(res, xs)]
    out['marginal_probabilities'] = marg
    eq = [describe_condition(c, x) for (c, cell), x in zip(res, xs)
          if cell['deterministic'] and cell['dist'].base == x]
    if eq:
        out['deterministic_equality'] = ['holds by EQUALITY only, not strict deterioration: '
                                         + e for e in eq]
    if kind == 'all':
        out['independence_reference'] = math.prod(marg)
    elif kind == 'any':
        out['independence_reference'] = 1.0 - math.prod(1.0 - m for m in marg)
    if kind == 'all' and len(res) == 2 and not any(cell['deterministic'] for _, cell in res):
        (c1, l1), (c2, l2) = res
        i1, i2 = run.drivers.index(c1['driver_id']), run.drivers.index(c2['driver_id'])
        rho = D.latent_correlation(run.spec['matrix'], run.spec['persistence']['phi'], i1,
                                   run.periods.index(c1['period_index']), i2,
                                   run.periods.index(c2['period_index']))
        h1 = D.latent_threshold(l1['dist'], xs[0], c1['side'])
        h2 = D.latent_threshold(l2['dist'], xs[1], c2['side'])
        s1 = 1 if c1['side'] == 'below' else -1
        s2 = 1 if c2['side'] == 'below' else -1
        a, b = s1 * h1, s2 * h2
        if math.isfinite(a) and math.isfinite(b):
            out['copula_reference'] = D.bivariate_normal_cdf(a, b, s1 * s2 * rho)
            out['copula_reference_latent_correlation'] = rho
    return out


def compare_event(runs, event):
    """The same event under several runs. Runs with the same seed, path count and latent
    dimension are PAIRED by common random numbers (path k uses the same innovations e); the
    paired standard error of a difference uses the discordant counts. Common random numbers do
    NOT make the transformed paths identical when the dependence specifications differ."""
    rows = [dict(label=lab, **{k: v for k, v in evaluate_event(r, event).items()})
            for lab, r in runs.items()]
    base = rows[0]
    r0 = next(iter(runs.values()))
    for row, r in zip(rows[1:], list(runs.values())[1:]):
        paired = (r.record['seed'] == r0.record['seed'] and r.n == r0.n and r.N == r0.N
                  and r.T == r0.T)
        row['paired_with_first'] = paired
        if paired:
            b = sum(1 for x, y in zip(base['flags'], row['flags']) if x and not y)
            c = sum(1 for x, y in zip(base['flags'], row['flags']) if y and not x)
            n = r.n
            row['difference_vs_first'] = (c - b) / n
            row['paired_se'] = math.sqrt(max(0.0, (b + c) - (c - b) ** 2 / n)) / n
            row['discordant_paths'] = b + c
    for row in rows:
        row.pop('flags', None)
    return rows
