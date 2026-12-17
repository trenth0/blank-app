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
ANCHOR_FORMAT = 'AASC-ANCHOR-LEDGER-2'
ANCHOR_EVENT_KEYS = ('seq', 'action', 'driver_id', 'period_index', 'interpretation',
                     'percentiles', 'bound_values', 'point_fingerprints', 'version', 'by',
                     'rationale', 'recorded_at')
BASE_INTERPRETATIONS = ('median',)
JOINT_DISCLOSURE = ('The percentile assigned to a scenario applies to THIS driver and period '
                    'only. A coherent multi-driver bear or bull scenario does not have the '
                    'probability of its individual marginal percentiles; joint probabilities '
                    'require the dependence layer (planned Tranche III).')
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
            interpretation='median', recorded_at=None):
        """Record an anchor set for the CURRENT forecast version. A record means: for THIS
        driver and period the three analyst scenarios are treated as statistical quantile
        anchors at these percentiles. Scenario treatments other than quantile anchor
        (unweighted stress, probability weighted) are planned for Tranche II."""
        problems = []
        if isinstance(period_index, bool) or not isinstance(period_index, int):
            raise AascError('period index must be a whole number')
        snap, pts, fps = self._point_context(driver_id, period_index, None)
        values = {s: (None if p is None or p['status'] != 'present' else p['value'])
                  for s, p in pts.items()}
        if any(v is None for v in values.values()):
            problems.append('all three scenario values must be present in the current forecast '
                            'version to set anchors (absent or missing values cannot anchor)')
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
            problems.append('an approval needs a rationale (why these percentiles)')
        if not problems and status == 'approved':
            msg = self._rationale_problem(self._list(), driver_id, period_index, percentiles,
                                          rationale, snap.version)
            if msg:
                problems.append(msg)
        if problems:
            raise AascError(problems)
        self._events.append(canonical_json(dict(
            seq=len(self._events) + 1, action=status, driver_id=driver_id,
            period_index=period_index, interpretation=interpretation,
            percentiles={s: float(percentiles[s]) for s in SCENARIOS},
            bound_values={s: float(values[s]) for s in SCENARIOS}, point_fingerprints=fps,
            version=snap.version, by=who.strip(), rationale=rationale, recorded_at=recorded_at)))

    def _rationale_problem(self, events, driver_id, period_index, percentiles, rationale,
                           version):
        """AASC-I-R07: approving percentiles that differ from the LAST APPROVED record that still
        applies at ``version`` needs a different rationale, whatever proposals or removals were
        recorded in between (they cannot reset the rule)."""
        ch = set(self.forecast.chain(version))
        last = None
        for ev in events:
            if (ev['driver_id'], ev['period_index']) == (driver_id, period_index) and \
                    ev['action'] == 'approved' and ev['version'] in ch:
                last = ev
        if last is None or not all(self.forecast.carried_unchanged(
                (s, driver_id, period_index), last['version'], version) for s in SCENARIOS):
            return None
        new = {s: float(percentiles[s]) for s in SCENARIOS}
        if new != last['percentiles'] and rationale.strip() == last['rationale'].strip():
            return (f'these percentiles change the APPROVED assumption (approved by '
                    f'{last["by"]} at version {last["version"]}): give a new rationale for the '
                    'change (intermediate proposals or removals do not reset this rule)')
        return None

    def remove(self, driver_id, period_index, who, recorded_at=None):
        if not isinstance(who, str) or not who.strip():
            raise AascError('the analyst name is required')
        prev = self._effective(driver_id, period_index)
        if prev is None or prev['action'] == 'removed':
            raise AascError('there is no anchor record to remove')
        snap, _, fps = self._point_context(driver_id, period_index, None)
        self._events.append(canonical_json(dict(
            prev, seq=len(self._events) + 1, action='removed', version=snap.version,
            point_fingerprints=fps, by=who.strip(), rationale='', recorded_at=recorded_at)))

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
        if not all(self.forecast.carried_unchanged((s, driver_id, period_index), ev['version'],
                                                   version) for s in SCENARIOS):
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
    def from_document(cls, doc, forecast):
        """Atomic, validated restore against the (already restored) forecast ledger: events
        numbered 1..N without duplicates, not back-dated, bound to existing versions and to the
        exact points of those versions, with valid percentiles and a rationale for approvals.
        Anything else is refused; nothing is silently dropped or repaired."""
        from .versions import point_fingerprint
        led = cls(forecast)
        try:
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
                pts = {s: snap.point(s, ev['driver_id'], ev['period_index'])
                       if isinstance(ev['driver_id'], str) and isinstance(ev['period_index'], int)
                       else None for s in SCENARIOS}
                fps = {s: None if p is None else point_fingerprint(p, forecast.deal_id)
                       for s, p in pts.items()}
                if ev['point_fingerprints'] != fps:
                    raise AascError(f'{w}: the bound points do not match forecast version {v}')
                if ev['action'] == 'removed':
                    continue
                if any(p is None or p['status'] != 'present' for p in pts.values()) or \
                        ev['bound_values'] != {s: pts[s]['value'] for s in SCENARIOS}:
                    raise AascError(f'{w}: the bound values do not match forecast version {v}')
                probs = validate_anchor(ev['driver_id'], ev['bound_values'], ev['percentiles'],
                                        ev['interpretation'])
                if ev['action'] == 'approved' and not ev['rationale'].strip():
                    probs.append('an approval needs a rationale')
                if ev['action'] == 'approved' and not probs:
                    msg = led._rationale_problem(doc['events'][:n - 1], ev['driver_id'],
                                                 ev['period_index'], ev['percentiles'],
                                                 ev['rationale'], v)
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


def preview(driver_id, values, percentiles, status='proposed', approved_by=None,
            interpretation='median', forecast_version=None, forecast_fingerprint=None):
    """The illustrative calibration preview for one driver and period.

    Returns dict(status=...) where status is 'ok', 'incomplete' (missing values or
    percentiles), 'invalid' (problems listed), 'refused_bounded' or 'refused_derived'.
    The 'ok' result carries every quantity of the specification; 'production_effect' is
    always 'none'."""
    d = DRIVERS.get(driver_id)
    base_out = dict(driver_id=driver_id, method_id=METHOD_ID, method=METHOD_NAME,
                    production_effect=PRODUCTION_EFFECT, limitations=list(LIMITATIONS),
                    forecast_version=forecast_version, forecast_fingerprint=forecast_fingerprint)
    if d is None:
        return dict(base_out, status='invalid', problems=[f'unknown driver "{driver_id}"'])
    if d['classification'] == 'derived':
        return dict(base_out, status='refused_derived', problems=[
            f'{d["name"]} is a derived variable: it is not calibrated independently of its '
            f'primitives ({", ".join(d["derived_from"])}); doing so would double-count '
            'uncertainty'])
    if values is None or percentiles is None or any(
            (values or {}).get(s) is None for s in SCENARIOS) or any(
            (percentiles or {}).get(s) is None for s in SCENARIOS):
        return dict(base_out, status='incomplete', calibration='incomplete', problems=[
            'probability anchors or forecast values are incomplete; the driver remains '
            'deterministic-only until the analyst assigns and approves percentiles'])
    problems = validate_anchor(driver_id, values, percentiles, interpretation)
    if problems:
        return dict(base_out, status='invalid', problems=problems)
    by_p = sorted(SCENARIOS, key=lambda s: percentiles[s])
    low_s, high_s = by_p[0], by_p[2]
    p_lo, v_lo = percentiles[low_s], values[low_s]
    p_hi, v_hi = percentiles[high_s], values[high_s]
    dist = PiecewiseNormal.from_anchors(values['base'], (p_lo, v_lo), (p_hi, v_hi))
    below, above = _tail_mass(dist, d)
    if d['preview_class'] == 'bounded':
        return dict(base_out, status='refused_bounded', problems=[
            f'{d["name"]} has a strict economic domain [{d["lower_bound"]}, '
            f'{d["upper_bound"]}]; the unbounded piecewise-normal preview would put probability '
            f'{below + above:.4%} outside it. Refused until an explicit bounded treatment '
            'exists (planned AASC-05); nothing is clipped.'],
            probability_outside_domain=dict(below=below, above=above))
    if status not in ('proposed', 'approved', 'draft'):
        return dict(base_out, status='invalid', problems=[f'unknown preview status {status!r}'])
    ap = status == 'approved'
    grid_lo, grid_hi = dist.ppf(0.001), dist.ppf(0.999)
    n = 121
    xs = [grid_lo + (grid_hi - grid_lo) * i / (n - 1) for i in range(n)]
    # exceedance beyond the analyst anchors: by construction P(X<low anchor)=p_lo and
    # P(X>high anchor)=1-p_hi; the table shows further excursions beyond the anchors
    excursions = []
    for k in (1.25, 1.5, 2.0):
        x_lo = values['base'] - k * (values['base'] - v_lo)
        x_hi = values['base'] + k * (v_hi - values['base'])
        excursions.append(dict(multiple=k, lower_value=x_lo, upper_value=x_hi,
                               prob_below_lower=dist.cdf(x_lo), prob_above_upper=dist.sf(x_hi)))
    adverse_low = d['adverse_direction'] == 'lower'
    return dict(
        base_out, status='ok',
        calibration='approved' if ap else 'draft' if status == 'draft' else 'illustrative',
        label=(f'Approved anchors (analyst {approved_by})' if ap and approved_by else
               'Approved anchors' if ap else
               'ILLUSTRATIVE: UNSAVED DRAFT percentiles (not saved, not approved)'
               if status == 'draft' else 'ILLUSTRATIVE: anchors not approved'),
        approved_by=approved_by if ap else None, base_interpretation=interpretation,
        anchors=[dict(scenario=s, value=values[s], percentile=percentiles[s],
                      treatment='quantile_anchor') for s in SCENARIOS],
        low_anchor_scenario=low_s, high_anchor_scenario=high_s,
        downside_scale=dist.s_down, upside_scale=dist.s_up,
        asymmetry_ratio=dist.s_up / dist.s_down,
        density_jump_ratio_at_median=dist.s_down / dist.s_up,   # density just above / just below
        median=dist.ppf(0.5), mean=dist.mean, mean_minus_base=dist.mean - values['base'],
        sd=dist.sd,
        percentiles={str(u): dist.ppf(u) for u in (0.001, 0.01, 0.05, 0.10, 0.25, 0.5, 0.75,
                                                  0.90, 0.95, 0.99, 0.999)},
        p01=dist.ppf(0.01), p99=dist.ppf(0.99),
        probability_beyond_low_anchor=p_lo, probability_beyond_high_anchor=1 - p_hi,
        excursions=excursions,
        probability_outside_theoretical_bounds=dict(below=below, above=above,
                                                    lower_bound=d['lower_bound'],
                                                    upper_bound=d['upper_bound']),
        adverse_scenario_note=('adverse is numerically lower' if adverse_low else
                               'adverse is numerically higher' if d['adverse_direction'] ==
                               'higher' else 'adverse direction is analyst defined'),
        joint_probability_disclosure=JOINT_DISCLOSURE,
        curve=dict(x=xs, pdf=[dist.pdf(x) for x in xs], cdf=[dist.cdf(x) for x in xs]))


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
        pv = preview(drv, full if all(v is not None for v in full.values()) else None,
                     rec['percentiles'], status='approved' if st == 'approved' else 'proposed') \
            if rec else None
        rows.append(dict(driver_id=drv, period_index=pidx, values=full, anchor_status=st,
                         preview_status=None if pv is None else pv['status'],
                         calibration=('approved' if st == 'approved' and pv and pv['status'] == 'ok'
                                      else 'refused' if pv and pv['status'].startswith('refused')
                                      else 'stale' if st == 'stale'
                                      else 'illustrative' if st == 'proposed' else 'incomplete')))
    return rows
