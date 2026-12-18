"""AASC-04a: probability-anchor schema, explicit approval and an ILLUSTRATIVE calibration
preview (piecewise-normal quantile transformation).

SCOPE. Tranche I preview only. Nothing here alters any production simulation, PD, LGD, EAD,
expected loss, lender IRR or covenant result; no module outside ``credit_engine.aasc`` and the
workspace AASC pages imports this code (a test enforces it). It is not an empirical
calibration, not a rating and not a production distribution.

THE ANALYST OWNS THE ANCHORS. A deterministic bear / base / bull scenario is NOT a probability
statement. It becomes a statistical quantile anchor only when the analyst explicitly assigns
percentiles and approves them. A coherent multi-driver bear scenario does not have the joint
probability of its marginal percentile (that needs the dependence layer, Tranche III), and a
bear case is not automatically the 10th percentile.

THE PREVIEW METHODOLOGY (candidate, not mandatory). With base b treated as the MEDIAN
(explicit approval; Phi = standard normal CDF, z = Phi^-1(u)):

    Q(u) = b + s_d * z   for u <  0.5          s_d = (v_lo - b) / Phi^-1(p_lo)
    Q(u) = b + s_u * z   for u >= 0.5          s_u = (v_hi - b) / Phi^-1(p_hi)

where (p_lo, v_lo) and (p_hi, v_hi) are the approved lower and upper anchors. Properties (exact,
tested numerically):
  * Q(p_lo) = v_lo, Q(0.5) = b, Q(p_hi) = v_hi exactly; the CDF is Phi((x-b)/s_d) below b and
    Phi((x-b)/s_u) at or above b, so each half carries probability 1/2 and the total is 1.
  * median = b exactly. mean = b + (s_u - s_d)/sqrt(2*pi): the mean differs from the base
    whenever the two scales differ, so the base case is NOT the mean. Variance =
    (s_d^2 + s_u^2)/2 - (s_u - s_d)^2/(2*pi).
  * density: phi(z)/s_d below b, phi(z)/s_u above b. It is DISCONTINUOUS at the median when
    s_u != s_d (a jump of ratio s_u/s_d); this is a property of the candidate construction, not
    a feature of the data.
  * tails are Gaussian (thin) on each side with that side's scale; outcomes beyond the
    analyst's original bear and bull are possible and have the exact probabilities reported.
    The thin tails are an assumption, not evidence; heavier tails are Tranche II (AASC-05).
  * UNBOUNDED: the support is the whole real line. For a driver with a strict economic domain
    ('bounded' in the registry) the preview is REFUSED, with the exact probability the
    construction would put outside the domain; for an 'unbounded' driver with a theoretical
    bound (e.g. growth <= -100%) that probability is reported, never silently clipped.
"""
import math
from statistics import NormalDist

import json

from .canonical import canonical_json, fingerprint
from .drivers import DRIVERS
from .schema import SCENARIOS, AascError

_N = NormalDist()
METHOD_ID = 'piecewise_normal_quantile_v1'
METHOD_NAME = 'Piecewise-normal quantile transformation (illustrative preview)'
SCENARIO_TREATMENTS = ('deterministic_underwriting', 'quantile_anchor', 'unweighted_stress',
                       'probability_weighted')
SUPPORTED_TREATMENTS = ('deterministic_underwriting', 'quantile_anchor', 'unweighted_stress')
ANCHOR_STATUSES = ('proposed', 'approved')
ANCHOR_ACTIONS = ANCHOR_STATUSES + ('removed',)
ANCHOR_FORMAT = 'AASC-ANCHOR-LEDGER-3'
ANCHOR_FORMAT_V2 = 'AASC-ANCHOR-LEDGER-2'
ANCHOR_EVENT_KEYS_V2 = ('seq', 'action', 'driver_id', 'period_index', 'interpretation',
                        'percentiles', 'bound_values', 'point_fingerprints', 'version', 'by',
                        'rationale', 'recorded_at')
ANCHOR_EVENT_KEYS = ANCHOR_EVENT_KEYS_V2 + ('spec', 'forecast_fingerprint',
                                            'calibration_fingerprint', 'origin')
ORIGINS = ('recorded', 'upgraded_from_format_2')
V2_UPGRADE_SOURCE = ('Tranche I record (format 2): the piecewise-normal method was the only '
                     'method, so the specification is exactly piecewise_normal_quantile v1, '
                     'unbounded')
BASE_INTERPRETATIONS = ('median',)
JOINT_DISCLOSURE = ('The percentile assigned to a scenario applies to THIS driver and period '
                    'only. A coherent multi-driver bear or bull scenario does not have the '
                    'probability of its individual marginal percentiles; joint probabilities '
                    'require an approved dependence specification (Joint dependence preview, '
                    'Tranche III).')
LIMITATIONS = (
    'Illustrative preview only: not an empirical calibration, not a rating, not a production '
    'distribution.',
    'The base case is treated as the median; the implied mean differs from it when the downside '
    'and upside scales differ.',
    'The density is discontinuous at the median when the two scales differ.',
    'Each side has Gaussian (thin) tails: probability beyond the analyst anchors is a '
    'consequence of that choice, not an estimate. Alternative tails are planned (AASC-05).',
    'Strictly bounded drivers are refused until an explicit bounded treatment exists.',
    JOINT_DISCLOSURE,
    'Increasing the number of simulated paths in later tranches does not reduce uncertainty '
    'about these assumptions.',
)
PRODUCTION_EFFECT = 'none'


def propose_percentiles(driver_id):
    """A PROPOSAL (never an approval) for the bear / base / bull percentiles: the adverse
    scenario maps to the adverse tail of the driver's numerical direction. None when the
    adverse direction is context dependent and the analyst must choose."""
    d = DRIVERS[driver_id]
    if d['adverse_direction'] == 'lower':
        return dict(bear=0.10, base=0.50, bull=0.90)
    if d['adverse_direction'] == 'higher':
        return dict(bear=0.90, base=0.50, bull=0.10)
    return None


class PiecewiseNormal:
    """Two-scale normal quantile distribution anchored at the median."""

    def __init__(self, base, s_down, s_up):
        for n, v in (('base', base), ('downside scale', s_down), ('upside scale', s_up)):
            if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
                raise AascError(f'{n} must be a finite number')
        if s_down <= 0 or s_up <= 0:
            raise AascError('both scales must be positive (degenerate anchors are refused)')
        self.base, self.s_down, self.s_up = float(base), float(s_down), float(s_up)

    @classmethod
    def from_anchors(cls, base, lo, hi):
        """lo / hi are (percentile, value) of the lower and upper anchors (p_lo < 0.5 < p_hi)."""
        (p_lo, v_lo), (p_hi, v_hi) = lo, hi
        return cls(base, (v_lo - base) / _N.inv_cdf(p_lo), (v_hi - base) / _N.inv_cdf(p_hi))

    def ppf(self, u):
        if not 0.0 < u < 1.0:
            raise AascError('the distribution is unbounded: percentile 0 and 1 are undefined')
        z = _N.inv_cdf(u)
        return self.base + (self.s_down if u < 0.5 else self.s_up) * z

    def cdf(self, x):
        s = self.s_down if x < self.base else self.s_up
        return 0.5 * math.erfc(-((x - self.base) / s) / math.sqrt(2.0))   # accurate lower tail

    def sf(self, x):
        """P(X > x), computed directly so that the far upper tail does not cancel to zero."""
        s = self.s_down if x < self.base else self.s_up
        return 0.5 * math.erfc(((x - self.base) / s) / math.sqrt(2.0))

    def pdf(self, x):
        s = self.s_down if x < self.base else self.s_up
        return _N.pdf((x - self.base) / s) / s

    @property
    def mean(self):
        return self.base + (self.s_up - self.s_down) / math.sqrt(2 * math.pi)

    @property
    def variance(self):
        return 0.5 * (self.s_down ** 2 + self.s_up ** 2) - (self.s_up - self.s_down) ** 2 / (
            2 * math.pi)

    @property
    def sd(self):
        return math.sqrt(self.variance)


# ---------------------------------------------------------------------------------------
def validate_anchor(driver_id, values, percentiles, interpretation='median'):
    """Problems with a proposed anchor set (empty = valid).

    values / percentiles: dict scenario -> number for 'bear', 'base', 'bull'.
    Rules: probabilities strictly inside (0, 1); the base is the median (0.5), the only
    supported interpretation; the two outer percentiles are on opposite sides of the median;
    the NUMERICAL values must be strictly ordered in the same order as their percentiles (so
    an adverse driver whose bear value is the HIGHEST must carry the highest percentile);
    equal values at different percentiles are degenerate. Nothing is repaired."""
    out = []
    d = DRIVERS.get(driver_id)
    if d is None:
        return [f'unknown driver "{driver_id}"']
    if interpretation not in BASE_INTERPRETATIONS:
        out.append(f'base interpretation "{interpretation}" is not supported in Tranche I '
                   f'(supported: {list(BASE_INTERPRETATIONS)}); the base case is never silently '
                   'treated as the mean')
    for name, src in (('value', values), ('percentile', percentiles)):
        if not isinstance(src, dict) or set(src) != set(SCENARIOS):
            out.append(f'{name}s must be given for exactly {list(SCENARIOS)}')
            return out
    for s in SCENARIOS:
        v, p = values[s], percentiles[s]
        if not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
            out.append(f'{s} value must be a finite number (a missing value cannot anchor)')
        if not isinstance(p, (int, float)) or isinstance(p, bool) or not 0.0 < p < 1.0:
            out.append(f'{s} percentile must be strictly between 0 and 1')
    if out:
        return out
    if percentiles['base'] != 0.5:
        out.append('the base percentile must be exactly 0.5 (the base is the median)')
    ps = sorted((percentiles[s], s) for s in SCENARIOS)
    if len({p for p, _ in ps}) < 3:
        out.append('the three percentiles must be distinct')
    elif not ps[0][0] < 0.5 < ps[2][0]:
        out.append('one scenario must be assigned a percentile below 0.5 and one above 0.5')
    if not out:
        ordered_by_p = [values[s] for _, s in ps]
        if any(a == b for a, b in zip(ordered_by_p, ordered_by_p[1:])):
            out.append('degenerate anchors: two scenarios share the same value at different '
                       'percentiles (zero dispersion)')
        elif ordered_by_p != sorted(ordered_by_p):
            out.append('the anchor values are not in the same order as their percentiles: '
                       'a lower percentile must have a strictly lower value. For a driver where '
                       'the adverse case is numerically HIGHER, assign the adverse scenario the '
                       'higher percentile')
    return out


def _tail_mass(dist, d):
    lo, hi = d['lower_bound'], d['upper_bound']
    below = dist.cdf(lo) if lo is not None else 0.0
    above = dist.sf(hi) if hi is not None else 0.0
    return below, above


class AnchorLedger:
    """Probability anchors per (driver, period), bound to a ForecastLedger (AASC-I-R01).

    An append-only list of events ('proposed' | 'approved' | 'removed'). Each event records the
    percentiles, the analyst, the rationale, the forecast VERSION it was made at and the
    fingerprints of the three bear / base / bull points of that version (their full content:
    value, source, label, commentary, provenance). The values are taken from the forecast,
    never from the caller. The same carry-forward rule as forecast approvals applies: an anchor
    applies to a later version only if that version descends from the anchored one and all
    three points are unchanged on the path; otherwise it is 'stale' (or 'not_set' outside the
    lineage, e.g. after a replacement import). A calibration change never rewrites a forecast;
    a forecast change never rewrites an anchor. Changing the percentiles of an APPROVED anchor
    needs a new rationale, compared with the last approved record that still applies (proposals
    or removals in between do not reset this rule; restored histories are checked the same
    way)."""

    def __init__(self, forecast):
        from .versions import ForecastLedger
        if not isinstance(forecast, ForecastLedger):
            raise AascError('an anchor ledger is bound to a forecast ledger')
        self.forecast = forecast
        self._events = []

    def _list(self):
        return [json.loads(t) for t in self._events]

    def _point_context(self, driver_id, period_index, version):
        from .versions import point_fingerprint
        snap = self.forecast.snapshot(version)
        pts = {s: snap.point(s, driver_id, period_index) for s in SCENARIOS}
        return snap, pts, {s: (None if p is None else point_fingerprint(p, self.forecast.deal_id))
                           for s, p in pts.items()}

    def _effective(self, driver_id, period_index, version=None):
        ch = set(self.forecast.chain(version))
        last = None
        for ev in self._list():
            if (ev['driver_id'], ev['period_index']) == (driver_id, period_index) and \
                    ev['version'] in ch:
                last = ev
        return last

    def set(self, driver_id, period_index, percentiles, who, rationale='', status='proposed',
            interpretation='median', recorded_at=None, spec=None):
        """Record a calibration specification for the CURRENT forecast version: the
        percentiles (None for a deterministic treatment) and the full spec (method, version,
        tail parameter, support, parameter sources, stress scenarios; default: Tranche I
        piecewise normal). An approval needs a rationale and a specification that can be
        calibrated; changing an approved specification needs a new rationale."""
        from . import methods as M
        spec = M.default_spec() if spec is None else spec
        problems = []
        if isinstance(period_index, bool) or not isinstance(period_index, int):
            raise AascError('period index must be a whole number')
        snap, pts, fps = self._point_context(driver_id, period_index, None)
        values = {s: (None if p is None or p['status'] != 'present' else p['value'])
                  for s, p in pts.items()}
        problems += [p for p in M.spec_problems(driver_id, spec) if not (
            status == 'proposed' and M.is_refusal(p))] if isinstance(spec, dict) else \
            ['the specification must be an object']
        deterministic = isinstance(spec, dict) and spec.get('method') == 'deterministic'
        if deterministic:
            if percentiles is not None:
                problems.append('a deterministic treatment has no percentiles')
            if values['base'] is None:
                problems.append('the base value must be present for a deterministic treatment')
        else:
            if any(v is None for v in values.values()):
                problems.append('all three scenario values must be present in the current '
                                'forecast version to set anchors (absent or missing values '
                                'cannot anchor)')
            if not isinstance(percentiles, dict) or set(percentiles) != set(SCENARIOS) or any(
                    isinstance(x, bool) or not isinstance(x, (int, float))
                    for x in percentiles.values()):
                problems.append(f'percentiles must be numbers for exactly {list(SCENARIOS)}')
            if not problems:
                problems += validate_anchor(driver_id, values, percentiles, interpretation)
        if status not in ANCHOR_STATUSES:
            problems.append(f'status must be one of {list(ANCHOR_STATUSES)}')
        if not isinstance(who, str) or not who.strip():
            problems.append('the analyst name is required')
        if not isinstance(rationale, str):
            problems.append('the rationale must be text')
        elif status == 'approved' and not rationale.strip():
            problems.append('an approval needs a rationale (why these assumptions)')
        if not problems and status == 'approved':
            res = M.calibrate(driver_id, values, percentiles, spec)
            if res['status'] != 'ok':
                problems += ['a specification that cannot be calibrated cannot be approved:'] \
                    + res['problems']
            else:
                msg = self._rationale_problem(self._list(), driver_id, period_index,
                                              percentiles, rationale, snap.version, spec)
                if msg:
                    problems.append(msg)
        if problems:
            raise AascError(problems)
        pct = None if deterministic else {s: float(percentiles[s]) for s in SCENARIOS}
        bound = {s: (None if values[s] is None else float(values[s])) for s in SCENARIOS}
        ev = dict(seq=len(self._events) + 1, action=status, driver_id=driver_id,
                  period_index=period_index, interpretation=interpretation, percentiles=pct,
                  bound_values=bound, point_fingerprints=fps, version=snap.version,
                  by=who.strip(), rationale=rationale, recorded_at=recorded_at,
                  spec=json.loads(canonical_json(spec)), forecast_fingerprint=snap.fingerprint,
                  origin='recorded')
        ev['calibration_fingerprint'] = calibration_fingerprint(self.forecast.deal_id, ev)
        self._events.append(canonical_json(ev))

    def eligibility(self, driver_id, period_index, version=None):
        """Approval status and, SEPARATELY, economic and numerical eligibility of the
        governing record for any future joint or production simulation (AASC-II-R05)."""
        from . import methods as M
        rec = self.get(driver_id, period_index, version)
        status = self.status(driver_id, period_index, version)
        if rec is None:
            return dict(approval=status, legacy=False, economic=dict(eligible=False, reasons=[]),
                        numerical=dict(eligible=False, reasons=[]),
                        joint_simulation_eligible=False,
                        reasons=['no calibration is recorded for this driver and period'])
        snap = self.forecast.snapshot(version)
        vals = {s: (lambda p: None if p is None or p['status'] != 'present' else p['value'])(
            snap.point(s, driver_id, period_index)) for s in SCENARIOS}
        return M.eligibility(driver_id, vals, rec['percentiles'], rec['spec'], status,
                             legacy=rec['origin'] == 'upgraded_from_format_2')

    def governing_identity(self, driver_id, period_index, version=None):
        """(event sequence number, calibration fingerprint) of the record governing this
        driver-period in ``version``, or None. The sequence number makes the identity immutable:
        re-approving identical content later (A -> removed -> A, A -> B -> A) is a NEW event with a
        new sequence number even when its content fingerprint repeats (AASC-III-R02)."""
        ev = self._effective(driver_id, period_index, version)
        if ev is None or ev['action'] == 'removed':
            return None
        return ev['seq'], ev['calibration_fingerprint']

    def event_count(self):
        """Number of recorded calibration events: the high-water mark stored on dependence
        approvals and joint runs (AASC-III-R07)."""
        return len(self._list())

    def governing_in_prefix(self, driver_id, period_index, version, count):
        """The event governing this driver-period in ``version`` reconstructed from the FIRST
        ``count`` events only (the events that existed when a dependence approval or run with that
        high-water mark was recorded), or None (none, or removed). Exact: no cross-ledger
        chronology is needed."""
        ch = set(self.forecast.chain(version))
        last = None
        for ev in self._list()[:count]:
            if (ev['driver_id'], ev['period_index']) == (driver_id, period_index) and \
                    ev['version'] in ch:
                last = ev
        return None if last is None or last['action'] == 'removed' else dict(last)

    def prefix_version_problems(self, count, version):
        """A high-water mark ``count`` is consistent with forecast ``version`` only if every event
        in the prefix was recorded at a version <= ``version`` and the next event (if any) at a
        version >= ``version`` (forecast versions only increase)."""
        ev = self._list()
        if not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= len(ev):
            return [f'anchor event count {count!r} is not within the anchor history (0..{len(ev)})']
        out = []
        if count and max(e['version'] for e in ev[:count]) > version:
            out.append(f'the first {count} calibration events include one recorded after forecast '
                       f'version {version}')
        if count < len(ev) and ev[count]['version'] < version:
            out.append(f'calibration event {count + 1}, recorded at forecast version '
                       f'{ev[count]["version"]} < {version}, must already have existed: the '
                       'anchor event count is too small')
        return out

    def event(self, seq):
        """A COPY of the event with this sequence number, or None."""
        ev = self._list()
        return dict(ev[seq - 1]) if isinstance(seq, int) and not isinstance(seq, bool) and \
            1 <= seq <= len(ev) else None

    def event_eligibility(self, ev, version):
        """Eligibility of one RECORDED event evaluated at forecast ``version`` (as if it were the
        governing record there): approval 'approved' only while every bound point is unchanged on
        the version path; then economic and numerical eligibility as in eligibility()."""
        from . import methods as M
        if ev['action'] != 'approved':
            status = ev['action']
        else:
            status = 'approved' if self._unchanged(ev, version) else 'stale'
        snap = self.forecast.snapshot(version)
        vals = {s: (lambda p: None if p is None or p['status'] != 'present' else p['value'])(
            snap.point(s, ev['driver_id'], ev['period_index'])) for s in SCENARIOS}
        return M.eligibility(ev['driver_id'], vals, ev['percentiles'], ev['spec'], status,
                             legacy=ev['origin'] == 'upgraded_from_format_2')

    def superseded_before(self, ev, version):
        """Later events for the same driver-period recorded at a forecast version STRICTLY
        before ``version`` on its chain. Forecast versions only increase, so such an event is
        known to precede anything recorded at ``version``; events at the same version cannot be
        ordered against another ledger's events and are not reported here."""
        ch = set(self.forecast.chain(version))
        return [e for e in self._list()[ev['seq']:]
                if (e['driver_id'], e['period_index']) == (ev['driver_id'], ev['period_index'])
                and e['version'] in ch and e['version'] < version]

    def require_eligible(self, driver_id, period_index, version=None):
        """The gate any future sampler (Tranche III / IV) must call: raises unless the
        calibration is approved, current, economically coherent and numerically supported."""
        e = self.eligibility(driver_id, period_index, version)
        if not e['joint_simulation_eligible']:
            raise AascError(['not eligible for joint or production simulation:'] + e['reasons'])
        return e

    def _rationale_problem(self, events, driver_id, period_index, percentiles, rationale,
                           version, spec=None):
        """AASC-I-R07 extended to Tranche II: approving a specification (percentiles AND
        method, tail parameter, support, sources, stress) that differs from the LAST APPROVED
        record still applying at ``version`` needs a different rationale, whatever proposals or
        removals were recorded in between."""
        from . import methods as M
        spec = M.default_spec() if spec is None else spec
        ch = set(self.forecast.chain(version))
        last = None
        for ev in events:
            if (ev['driver_id'], ev['period_index']) == (driver_id, period_index) and \
                    ev['action'] == 'approved' and ev['version'] in ch:
                last = ev
        if last is None or not self._unchanged(last, version):
            return None
        new = None if percentiles is None else {s: float(percentiles[s]) for s in SCENARIOS}
        changed = new != last['percentiles'] or json.loads(canonical_json(spec)) != \
            last.get('spec', M.default_spec())
        if changed and rationale.strip() == last['rationale'].strip():
            return (f'this specification changes the APPROVED assumption (approved by '
                    f'{last["by"]} at version {last["version"]}): give a new rationale for the '
                    'change (intermediate proposals or removals do not reset this rule)')
        return None

    def _unchanged(self, ev, version=None):
        """Every point the event was bound to is unchanged on the version path; a scenario that
        was absent when the event was recorded must still be absent."""
        snap = self.forecast.snapshot(version)
        for s in SCENARIOS:
            key = (s, ev['driver_id'], ev['period_index'])
            if ev['point_fingerprints'][s] is None:
                if snap.point(*key) is not None:
                    return False
            elif not self.forecast.carried_unchanged(key, ev['version'], version):
                return False
        return True

    def remove(self, driver_id, period_index, who, recorded_at=None):
        if not isinstance(who, str) or not who.strip():
            raise AascError('the analyst name is required')
        prev = self._effective(driver_id, period_index)
        if prev is None or prev['action'] == 'removed':
            raise AascError('there is no anchor record to remove')
        snap, _, fps = self._point_context(driver_id, period_index, None)
        ev = dict(prev, seq=len(self._events) + 1, action='removed', version=snap.version,
                  point_fingerprints=fps, by=who.strip(), rationale='', recorded_at=recorded_at,
                  forecast_fingerprint=snap.fingerprint, origin='recorded')
        ev['calibration_fingerprint'] = calibration_fingerprint(self.forecast.deal_id, ev)
        self._events.append(canonical_json(ev))

    def get(self, driver_id, period_index, version=None):
        """A COPY of the record governing this driver-period in ``version`` (default current);
        None when there is none. 'status' is the recorded status; use status() for whether it
        still applies."""
        ev = self._effective(driver_id, period_index, version)
        if ev is None or ev['action'] == 'removed':
            return None
        return dict(ev, status=ev['action'])

    def status(self, driver_id, period_index, version=None):
        """'not_set' | 'proposed' | 'approved' | 'stale' in ``version`` (default current)."""
        ev = self._effective(driver_id, period_index, version)
        if ev is None or ev['action'] == 'removed':
            return 'not_set'
        if not self._unchanged(ev, version):
            return 'stale'
        return ev['action']

    def records(self, version=None):
        keys = sorted({(e['driver_id'], e['period_index']) for e in self._list()})
        out = [self.get(d, p, version) for d, p in keys]
        return [r for r in out if r is not None]

    def history(self):
        return self._list()

    def fingerprint(self):
        return fingerprint(self._list())

    def to_document(self):
        return dict(format=ANCHOR_FORMAT, deal_id=self.forecast.deal_id, events=self._list())

    @classmethod
    def upgrade_v2(cls, doc, forecast):
        """EXPLICIT, lossless upgrade (AASC-II-R03 policy: every Tranche I event, including
        approvals of combinations that the Tranche II methods cannot calibrate, such as anchors on
        a bounded or derived driver, is kept as HISTORICAL EVIDENCE with origin
        'upgraded_from_format_2'; such approvals keep their status in the history but are never
        eligible and never authorize a new method, so a fresh approval is required) of a Tranche I (format 2) anchor history: every event is
        kept in order with its action, analyst, rationale, version and bindings, and receives
        the specification it actually had (piecewise_normal_quantile v1, unbounded), the
        forecast fingerprint of its version and a calibration fingerprint. The caller must
        disclose the upgrade (AascWorkspace.restore does)."""
        from . import methods as M
        if not isinstance(doc, dict) or doc.get('format') != ANCHOR_FORMAT_V2 or \
                not isinstance(doc.get('events'), list):
            raise AascError(f'not an AASC anchor ledger of format {ANCHOR_FORMAT_V2}')
        events = []
        for n, ev in enumerate(doc['events'], 1):
            if not isinstance(ev, dict) or set(ev) != set(ANCHOR_EVENT_KEYS_V2):
                raise AascError(f'anchor event {n}: malformed format-2 record')
            v = ev['version']
            if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= len(forecast.versions):
                raise AascError(f'anchor event {n}: refers to unknown forecast version {v!r}')
            new = dict(ev, spec=legacy_spec(),
                       forecast_fingerprint=forecast.snapshot(v).fingerprint,
                       origin='upgraded_from_format_2')
            new['calibration_fingerprint'] = calibration_fingerprint(forecast.deal_id, new)
            events.append(new)
        return dict(format=ANCHOR_FORMAT, deal_id=doc.get('deal_id'), events=events)

    @classmethod
    def from_document(cls, doc, forecast):
        """Atomic, validated restore against the (already restored) forecast ledger: events
        numbered 1..N without duplicates, not back-dated, bound to existing versions and to the
        exact points of those versions, with a valid specification, valid anchors, a matching
        calibration fingerprint, a rationale for approvals and the new-rationale rule replayed.
        Format 2 (Tranche I) must be upgraded explicitly with upgrade_v2 first; nothing is
        migrated silently, dropped or repaired."""
        from . import methods as M
        from .versions import point_fingerprint
        led = cls(forecast)
        try:
            if isinstance(doc, dict) and doc.get('format') == ANCHOR_FORMAT_V2:
                raise AascError('this is a Tranche I (format 2) anchor history: it must be '
                                'upgraded explicitly (AnchorLedger.upgrade_v2) and the upgrade '
                                'disclosed')
            if not isinstance(doc, dict) or doc.get('format') != ANCHOR_FORMAT \
                    or not isinstance(doc.get('events'), list):
                raise AascError(f'not an AASC anchor ledger of format {ANCHOR_FORMAT}')
            if doc.get('deal_id') != forecast.deal_id:
                raise AascError('the anchor ledger belongs to another deal')
            last = 0
            for n, ev in enumerate(doc['events'], 1):
                w = f'anchor event {n}'
                if not isinstance(ev, dict) or set(ev) != set(ANCHOR_EVENT_KEYS):
                    raise AascError(f'{w}: malformed record')
                if ev['seq'] != n:
                    raise AascError(f'{w}: sequence number {ev["seq"]!r} (events must be '
                                    'numbered 1..N in order, without duplicates)')
                if ev['action'] not in ANCHOR_ACTIONS:
                    raise AascError(f'{w}: unknown action {ev["action"]!r}')
                v = ev['version']
                if isinstance(v, bool) or not isinstance(v, int) or \
                        not 1 <= v <= len(forecast.versions):
                    raise AascError(f'{w}: refers to unknown forecast version {v!r}')
                if v < last:
                    raise AascError(f'{w}: back-dated (version {v} after version {last})')
                last = v
                if not isinstance(ev['by'], str) or not ev['by'].strip() or \
                        not isinstance(ev['rationale'], str):
                    raise AascError(f'{w}: analyst name or rationale malformed')
                snap = forecast.snapshot(v)
                if ev['forecast_fingerprint'] != snap.fingerprint:
                    raise AascError(f'{w}: forecast fingerprint does not match version {v}')
                pts = {s: snap.point(s, ev['driver_id'], ev['period_index'])
                       if isinstance(ev['driver_id'], str) and isinstance(ev['period_index'], int)
                       else None for s in SCENARIOS}
                fps = {s: None if p is None else point_fingerprint(p, forecast.deal_id)
                       for s, p in pts.items()}
                if ev['point_fingerprints'] != fps:
                    raise AascError(f'{w}: the bound points do not match forecast version {v}')
                if ev['calibration_fingerprint'] != calibration_fingerprint(forecast.deal_id, ev):
                    raise AascError(f'{w}: calibration fingerprint does not match the record')
                if ev['origin'] not in ORIGINS:
                    raise AascError(f'{w}: unknown origin {ev["origin"]!r}')
                legacy = ev['origin'] == 'upgraded_from_format_2'
                if legacy and ev['spec'] != legacy_spec():
                    raise AascError(f'{w}: an upgraded Tranche I record must carry exactly the '
                                    'Tranche I specification')
                probs = [p for p in M.spec_problems(ev['driver_id'], ev['spec'])
                         if not ((ev['action'] != 'approved' or legacy) and M.is_refusal(p))]
                if probs:
                    raise AascError([f'{w}: {p}' for p in probs])
                if ev['action'] == 'removed':
                    continue
                vals = {s: (None if p is None or p['status'] != 'present' else p['value'])
                        for s, p in pts.items()}
                if ev['bound_values'] != vals:
                    raise AascError(f'{w}: the bound values do not match forecast version {v}')
                if ev['spec']['method'] == 'deterministic':
                    if ev['percentiles'] is not None or vals['base'] is None:
                        raise AascError(f'{w}: invalid deterministic record')
                else:
                    if any(x is None for x in vals.values()):
                        raise AascError(f'{w}: the bound values are incomplete')
                    probs = validate_anchor(ev['driver_id'], ev['bound_values'],
                                            ev['percentiles'], ev['interpretation'])
                    if probs:
                        raise AascError([f'{w}: {p}' for p in probs])
                if ev['action'] == 'approved':
                    probs = [] if ev['rationale'].strip() else ['an approval needs a rationale']
                    # an upgraded Tranche I approval is historical evidence: it is kept even when
                    # the combination cannot be calibrated now (it is then never eligible)
                    res = dict(status='ok') if legacy else \
                        M.calibrate(ev['driver_id'], vals, ev['percentiles'], ev['spec'])
                    if res['status'] != 'ok':
                        probs += ['an approved specification must be calibratable'] + \
                            res['problems']
                    if not probs:
                        msg = led._rationale_problem(doc['events'][:n - 1], ev['driver_id'],
                                                     ev['period_index'], ev['percentiles'],
                                                     ev['rationale'], v, ev['spec'])
                        if msg:
                            probs.append(msg)
                    if probs:
                        raise AascError([f'{w}: {p}' for p in probs])
                if ev['recorded_at'] is not None and not isinstance(ev['recorded_at'], str):
                    raise AascError(f'{w}: recorded_at must be text or empty')
            led._events = [canonical_json(ev) for ev in doc['events']]
            return led
        except AascError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise AascError(f'malformed anchor ledger: {type(e).__name__}: {e}')


def legacy_spec():
    """The specification a Tranche I (format 2) record actually had."""
    from . import methods as M
    return M.default_spec(sources=dict(method=V2_UPGRADE_SOURCE))


def calibration_fingerprint(deal_id, ev):
    """Identity of one calibration record: deal, forecast version and fingerprint, driver,
    period, bound points and values, percentiles, interpretation, full specification, action,
    analyst and rationale."""
    keys = ('action', 'driver_id', 'period_index', 'interpretation', 'percentiles',
            'bound_values', 'point_fingerprints', 'version', 'forecast_fingerprint', 'spec', 'by',
            'rationale', 'origin')
    return fingerprint(dict(deal_id=deal_id, **{k: ev[k] for k in keys}))


def limitations_for(spec):
    m = spec['method']
    out = ['Illustrative preview only: not an empirical calibration, not a rating, not a '
           'production distribution, and not a probability of default.',
           'The base case is treated as the median; the implied mean is reported separately and '
           'differs from it whenever the distribution is asymmetric.']
    if m == 'deterministic':
        out.append('Deterministic treatment: no dispersion is modelled; bear and bull remain '
                   'deterministic, unweighted scenarios.')
    else:
        out.append('The density is discontinuous at the median when the downside and upside '
                   'scales differ (shown as two separate curve segments, not smoothed).')
    if m == 'piecewise_normal_quantile':
        out.append('Each side has Gaussian (thin) tails: probability beyond the analyst anchors is '
                   'a consequence of that choice, not an estimate. Heavier tails need the '
                   'Student-t method with an approved nu.')
        out.append('Strictly bounded drivers are refused for this unbounded method; use the '
                   'bounded method.')
    if m == 'piecewise_student_t_quantile':
        nu = spec.get('nu')
        nu_txt = format(nu, 'g') if isinstance(nu, (int, float)) and not isinstance(nu, bool) \
            else repr(nu)
        srcs = spec.get('parameter_sources')
        src = srcs.get('nu', '') if isinstance(srcs, dict) else ''
        out.append(f'Student-t tails with nu = {nu_txt} are an ANALYST ASSUMPTION (source: '
                   f'{src}); three anchors cannot identify nu.')
    if m == 'bounded_piecewise_normal_quantile':
        out.append('Bounded by an explicit transformation: no probability outside the chosen '
                   'support and nothing is clipped; mean, variance and tail expectations are '
                   'numerical (quadrature) with the error estimate shown.')
    out += [JOINT_DISCLOSURE,
            'Increasing the number of simulated paths in later tranches does not reduce '
            'uncertainty about these assumptions.']
    return out


def preview(driver_id, values, percentiles, status='proposed', approved_by=None,
            interpretation='median', forecast_version=None, forecast_fingerprint=None,
            spec=None, thresholds=()):
    """The illustrative calibration preview for one driver and period and one calibration
    specification (default: the Tranche I piecewise-normal method).

    Returns dict(status=...): 'ok', 'incomplete' (missing values or percentiles), 'invalid'
    (problems listed), 'refused_bounded' (an unbounded method on a bounded driver),
    'refused_derived' or 'refused' (e.g. anchors on a support bound). 'production_effect' is
    always 'none'. status 'draft' labels an unsaved on-screen specification."""
    from . import methods as M
    spec = spec if spec is not None else M.default_spec()
    if not isinstance(spec, dict) or set(spec) != set(M.SPEC_KEYS) or \
            spec['method'] not in M.METHODS:
        return dict(driver_id=driver_id, method_id=None, method=None, spec=spec,
                    spec_fingerprint=None, production_effect=PRODUCTION_EFFECT,
                    limitations=list(LIMITATIONS), forecast_version=forecast_version,
                    forecast_fingerprint=forecast_fingerprint, status='invalid',
                    problems=M.spec_problems(driver_id, spec) if isinstance(spec, dict) else
                    ['the calibration specification must be an object'])
    d = DRIVERS.get(driver_id)
    meth = M.METHODS.get(spec.get('method')) if isinstance(spec, dict) else None
    base_out = dict(driver_id=driver_id,
                    method_id=(f'{spec["method"]}_v{spec["method_version"]}' if meth else None),
                    method=(meth['name'] if meth else str(spec)),
                    spec=spec, spec_fingerprint=fingerprint(spec) if isinstance(spec, dict) else None,
                    production_effect=PRODUCTION_EFFECT,
                    limitations=limitations_for(spec) if meth else list(LIMITATIONS),
                    forecast_version=forecast_version, forecast_fingerprint=forecast_fingerprint)
    if meth and spec['method'] == 'piecewise_normal_quantile':
        base_out['method'] = METHOD_NAME
    if d is None:
        return dict(base_out, status='invalid', problems=[f'unknown driver "{driver_id}"'])
    if d['classification'] == 'derived':
        return dict(base_out, status='refused_derived', problems=[
            f'{d["name"]} is a derived variable: it is not calibrated independently of its '
            f'primitives ({", ".join(d["derived_from"])}); doing so would double-count '
            'uncertainty'])
    if status not in ('proposed', 'approved', 'draft'):
        return dict(base_out, status='invalid', problems=[f'unknown preview status {status!r}'])
    if interpretation != 'median':
        return dict(base_out, status='invalid', problems=[
            f'base interpretation "{interpretation}" is not supported (supported: median); the '
            'base case is never silently treated as the mean'])
    res = M.calibrate(driver_id, values, percentiles, spec)
    if res['status'] != 'ok':
        if res['status'] == 'refused' and meth and not meth['bounded'] and \
                spec['method'] != 'deterministic' and not M.unbounded_allowed(driver_id):
            out = dict(base_out, status='refused_bounded', problems=res['problems'])
            if values and percentiles and not M.anchor_problems(values, percentiles):
                kern = M.StudentTKernel(spec['nu']) if meth['kernel'] == 'student_t' \
                    else M.NormalKernel()
                by_p = sorted(SCENARIOS, key=lambda s: percentiles[s])
                dist = M.TwoPiece.from_anchors(kern, values['base'],
                                               (percentiles[by_p[0]], values[by_p[0]]),
                                               (percentiles[by_p[2]], values[by_p[2]]))
                below, above = _tail_mass(dist, d)
                out['problems'] = [
                    f'{d["name"]} has a strict economic domain [{d["lower_bound"]}, '
                    f'{d["upper_bound"]}]; the unbounded {meth["name"].lower()} would put '
                    f'probability {below + above:.4%} outside it. Refused: use the bounded method '
                    'or a deterministic treatment; nothing is clipped.']
                out['probability_outside_domain'] = dict(below=below, above=above)
            return out
        return dict(base_out, status=res['status'], problems=res['problems'],
                    calibration='incomplete' if res['status'] == 'incomplete' else None)
    dist = res['dist']
    sm = M.summarize(dist)
    ap = status == 'approved'
    calib = 'approved' if ap else 'draft' if status == 'draft' else 'illustrative'
    label = (f'Approved calibration (analyst {approved_by})' if ap and approved_by else
             'Approved calibration' if ap else
             'ILLUSTRATIVE: UNSAVED DRAFT specification (not saved, not approved)'
             if status == 'draft' else 'ILLUSTRATIVE: calibration not approved')
    if spec['method'] == 'piecewise_normal_quantile':
        label = label.replace('calibration (analyst', 'anchors (analyst').replace(
            'Approved calibration', 'Approved anchors').replace(
            'calibration not approved', 'anchors not approved').replace(
            'UNSAVED DRAFT specification', 'UNSAVED DRAFT percentiles')
    out = dict(base_out, status='ok', calibration=calib, label=label,
               approved_by=approved_by if ap else None, base_interpretation='median',
               median=sm['median'], mode=sm['mode'], mean=sm['mean'], sd=sm['sd'],
               variance=sm['variance'], moment_status=sm['moment_status'],
               numerical_error=sm.get('numerical_error'),
               mean_minus_base=None if sm['mean'] is None else sm['mean'] - values['base'],
               quantile_table=sm['quantiles'],
               percentiles={str(u): q for u, q in (
                   (u, dist.ppf(u)) for u in (0.001, 0.01, 0.05, 0.10, 0.25, 0.5, 0.75, 0.90,
                                              0.95, 0.99, 0.999))},
               p01=dist.ppf(0.01), p99=dist.ppf(0.99),
               downside_spread=sm['downside_spread'], upside_spread=sm['upside_spread'],
               support=dict(lower=dist.support[0], upper=dist.support[1]),
               derived_parameters=res['derived'],
               assumptions=dict(nu=spec['nu'], support=spec['support'],
                                sources=spec['parameter_sources']),
               joint_probability_disclosure=JOINT_DISCLOSURE,
               adverse_scenario_note=('adverse is numerically lower' if d['adverse_direction'] ==
                                      'lower' else 'adverse is numerically higher' if
                                      d['adverse_direction'] == 'higher' else
                                      'adverse direction is analyst defined'))
    out['tail'] = M.tail_report(dist, values, percentiles, driver_id, thresholds, spec['stress'])
    if spec['method'] == 'deterministic':
        out.update(point_masses=[dict(value=dist.base, mass=1.0)], segments=[],
                   curve=dict(x=[], pdf=[], cdf=[]), anchors=[],
                   probability_outside_theoretical_bounds=dict(
                       below=0.0, above=0.0, lower_bound=d['lower_bound'],
                       upper_bound=d['upper_bound']))
        return out
    by_p = sorted(SCENARIOS, key=lambda s: percentiles[s])
    low_s, high_s = by_p[0], by_p[2]
    p_lo, v_lo, p_hi, v_hi = (percentiles[low_s], values[low_s], percentiles[high_s],
                              values[high_s])
    out.update(
        anchors=[dict(scenario=s, value=values[s], percentile=percentiles[s],
                      treatment='quantile_anchor') for s in SCENARIOS],
        low_anchor_scenario=low_s, high_anchor_scenario=high_s,
        probability_beyond_low_anchor=p_lo, probability_beyond_high_anchor=1 - p_hi,
        point_masses=[])
    if isinstance(dist, M.TwoPiece):
        out.update(downside_scale=dist.s_down, upside_scale=dist.s_up,
                   asymmetry_ratio=dist.s_up / dist.s_down,
                   density_jump_ratio_at_median=dist.s_down / dist.s_up)
        below, above = _tail_mass(dist, d)
    else:
        out.update(downside_scale=res['derived']['downside_scale_transformed'],
                   upside_scale=res['derived']['upside_scale_transformed'],
                   asymmetry_ratio=sm['asymmetry_ratio'],
                   density_jump_ratio_at_median=(dist.inner.s_down / dist.inner.s_up),
                   scales_note='scales are in the transformed (log / logit) space')
        below, above = 0.0, 0.0
    out['probability_outside_theoretical_bounds'] = dict(
        below=below, above=above, lower_bound=d['lower_bound'], upper_bound=d['upper_bound'])
    excursions = []
    for k in (1.25, 1.5, 2.0):
        x_lo = values['base'] - k * (values['base'] - v_lo)
        x_hi = values['base'] + k * (v_hi - values['base'])
        excursions.append(dict(multiple=k, lower_value=x_lo, upper_value=x_hi,
                               prob_below_lower=dist.cdf(x_lo), prob_above_upper=dist.sf(x_hi)))
    out['excursions'] = excursions
    # curve: two segments either side of the median so the jump is never smoothed over
    grid_lo, grid_hi = dist.ppf(0.001), dist.ppf(0.999)
    segs = []
    for a, b in ((grid_lo, values['base']), (values['base'], grid_hi)):
        xs = [a + (b - a) * i / 60 for i in range(61)]
        if b == values['base']:
            # the left segment ends at the largest float BELOW the median (its left limit)
            xs = [x for x in xs[:-1] if x < b] + [math.nextafter(b, -math.inf)]
        segs.append(dict(x=xs, pdf=[dist.pdf(x) for x in xs], cdf=[dist.cdf(x) for x in xs]))
    out['segments'] = segs
    out['curve'] = dict(x=segs[0]['x'] + segs[1]['x'], pdf=segs[0]['pdf'] + segs[1]['pdf'],
                        cdf=segs[0]['cdf'] + segs[1]['cdf'])
    return out


def propose_for_snapshot(anchors, who, drivers=None, periods=None):
    """Record PROPOSED (never approved) default percentiles for every complete, calibratable
    driver-period of the CURRENT forecast version that has no anchor record yet. Returns the
    (driver, period) list proposed. The analyst must still review and approve each."""
    snapshot = anchors.forecast.current
    by = {}
    for p in snapshot.points:
        if p['period_index'] >= 1 and p['status'] == 'present':
            by.setdefault((p['driver_id'], p['period_index']), {})[p['scenario_id']] = p['value']
    out = []
    for (drv, pidx), vals in sorted(by.items()):
        d = DRIVERS[drv]
        if (drivers and drv not in drivers) or (periods and pidx not in periods):
            continue
        if d['classification'] != 'primitive' or set(vals) != set(SCENARIOS):
            continue
        pct = propose_percentiles(drv)
        if pct is None or anchors.get(drv, pidx) is not None:
            continue
        if validate_anchor(drv, vals, pct):
            continue                      # e.g. values not ordered as proposed: analyst decides
        anchors.set(drv, pidx, pct, who, rationale='', status='proposed')
        out.append((drv, pidx))
    return out


def calibration_table(anchors, version=None):
    """One row per projected primitive driver-period of a forecast version (default current):
    forecast values, anchor status and the preview status. A driver without approved anchors
    is calibration-INCOMPLETE."""
    snapshot = anchors.forecast.snapshot(version)
    by = {}
    for p in snapshot.points:
        if p['period_index'] >= 1 and DRIVERS[p['driver_id']]['classification'] == 'primitive':
            by.setdefault((p['driver_id'], p['period_index']), {})[p['scenario_id']] = p['value']
    rows = []
    for (drv, pidx), vals in sorted(by.items()):
        full = {s: vals.get(s) for s in SCENARIOS}
        st = anchors.status(drv, pidx, snapshot.version)
        rec = anchors.get(drv, pidx, snapshot.version)
        pv = preview(drv, full if (all(v is not None for v in full.values()) or
                                   rec and rec['spec']['method'] == 'deterministic') else None,
                     rec['percentiles'], status='approved' if st == 'approved' else 'proposed',
                     spec=rec['spec']) if rec else None
        rows.append(dict(driver_id=drv, period_index=pidx, values=full, anchor_status=st,
                         method=rec['spec']['method'] if rec else None,
                         preview_status=None if pv is None else pv['status'],
                         calibration=('approved' if st == 'approved' and pv and pv['status'] == 'ok'
                                      else 'refused' if pv and pv['status'].startswith('refused')
                                      else 'stale' if st == 'stale'
                                      else 'illustrative' if st == 'proposed' else 'incomplete')))
    return rows
