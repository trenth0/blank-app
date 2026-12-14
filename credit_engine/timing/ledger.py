"""V065 T4a: the dated debt ledger (term loans) and the P0-P9 phase engine.

Executes a base contract version (V042-CONTRACT-1 / V05-CONTRACT-2) together with its
V065-CONTRACT-3 timing terms on exact calendar dates, reading one PathFeed (operating
flows and one monthly reference-rate path). Approved decisions: TD12 (resets), TD14
(actual-balance accrual), TD15 (operating cash recognition), TD18 (phases), TD19
(default timing), TD29 (scheduled PIK), TD35 (operating cash deficits); tranche I
conventions TD13, TD16, TD17, TD33, TD34, TD38 unchanged.

Phases on every event date D (architecture 7.2):
  P0  contract-version effectiveness (no-op; V0.8)
      accrual of every open facility for the days [last accrual date, D) on the balance
      outstanding at the end of the previous event date (balances change only on event
      dates, so this is exact actual-balance accrual under [S, E))
  P1  funding at closing (principal established; proceeds are sources and uses of the
      transaction, so company cash is unchanged - the opening cash is post-transaction)
  P2  operating cash recognized for elapsed owned days [last recognized, D) at each
      month's constant daily rate (owned monthly flow / owned days); negative live cash
      after P2 is an operating cash deficit (flag, never funding, never a default by
      itself)
  P3  accrual close for interest periods ending on D (the period's interest becomes due)
  P4  mandatory obligations fixed: fiscal-year taxes (on the fiscal year's last owned
      day), cash interest due, scheduled principal, maturity principal (with accrued
      PIK), PIK capitalization amounts
  P5  funding sources (refinancing, revolver draws: tranche II block T4b)
  P6  payments from non-negative live cash: (0) taxes, (a) cash interest, (b) scheduled
      principal, then maturity principal from cash above the minimum (legacy maturity
      funding rule, all-or-nothing or partial closing); within a class by repayment
      priority, pro rata within equal priority; never from negative cash
  P7  PIK capitalization (accrued PIK -> principal)
  P8  default checks: an unpaid tax, interest or scheduled-principal obligation ->
      payment default (no-grace proxy, TD19); unpaid maturity principal -> maturity
      default; cash below minimum -> liquidity warning (not a default)
  P9  end-of-day observation snapshots on reporting measurement dates (released at the
      availability date = measurement date + reporting lag)
Ties: (repayment priority, facility id) - never input listing order.

Fiscal year-end settlement (FYE-1). Taxes are determined and paid on the fiscal year's
last owned day L (the T2 payment date, unchanged). The fiscal year's taxable income is
the T2 owned operating income less the financing deductions accrued for every owned day
of the fiscal year, including day L itself. Under [S, E) day L accrues on the balance
outstanding at the END of day L, which is known at P4 only from the contractual changes
fixed at P4 (scheduled and maturity principal assumed paid, PIK capitalized). The engine
uses exactly those balances and, at the end of day L, checks that every facility's
balance equals the one assumed. If it differs (an unpaid scheduled or maturity amount, a
same-day draw, repayment, sweep or refinancing), the deduction would depend on same-day
events that depend on the tax itself: the run is REFUSED (FiscalYearEndTimingRefusal)
rather than solved circularly or re-dated. See METHODOLOGY 17.2 (open owner decision).

The annual-equivalent validation configuration ('legacy_annual' phase map) settles each
fiscal year's tax on the first day after it, together with that day's annual debt
service, in the legacy order. It is a validation configuration only.
"""
import copy
import datetime as _dt
from dataclasses import dataclass, field
from fractions import Fraction

from ..contracts.adapter import contract_to_financing, evaluation_scope, execution_problems
from ..facilities import allocate
from ..inputs import (REVOLVER, SHORTFALL_PARTIAL_CLOSING, SWEEP_NONE, build_financing)
from .calendar import (DAY_COUNTS, fiscal_year_label, fiscal_year_period,
                       grid_boundaries, is_month_end, parse_date, schedule_dates, year_fraction)
from .contract_time import EVENT_PHASES, _period_end_dates, assess_timing
from .errors import IdentityMismatchError, TimingRefusal
from .history import trailing_measure
from .identity import canonical, fingerprint, load, readonly
from .taxes import compute_annual_taxes, validate_settings

ENGINE_VERSION = 'V065-DATED-LEDGER-1'
TOLERANCE = 1e-9
PHASE_MAPS = ('default', 'legacy_annual')
EXECUTION_CONVENTIONS = {
    'phase_order': ('V065-P0-P9',),
    'amortization_instalments': ('equal_per_regular_period',),
    'segment_allocation_30_360': ('cumulative_from_period_start',),
}
CONVENTION_TEXT = {
    'phase_order': 'P0-P9 phase order of architecture 7.2 (TD18) as the analyst convention '
                   '(the contract states no event order)',
    'amortization_instalments': 'the annual amortization percentage of the base contract is paid '
                                'in equal instalments per regular amortization period: instalment '
                                '= annual % x original principal x frequency / 12, using the '
                                'forecast year containing the last day of the period',
    'segment_allocation_30_360': '30/360 interest of a period split at a balance change or '
                                 'fiscal-year boundary is allocated by differences of cumulative '
                                 'contractual fractions from the period start (TD14)',
}
THIRTY_360 = ('30E/360_ISDA', '30/360_BOND_BASIS')


class DatedExecutionRefusal(TimingRefusal):
    """A contract, convention or event cannot be executed faithfully (fail closed)."""


class FiscalYearEndTimingRefusal(DatedExecutionRefusal):
    """FYE-1: a balance changed on a fiscal year's last day in a way the tax determination
    at P4 could not know (see the module docstring)."""


class NotYetFixedRefusal(DatedExecutionRefusal):
    """An event needs interest whose reference rate is not yet observed (TD12)."""


# ------------------------------------------------------------------ preparation
def _validate_conventions(conv):
    if conv is None:
        return {}
    if not isinstance(conv, dict):
        raise DatedExecutionRefusal(['execution_conventions must be an object'])
    errors = []
    for k, v in conv.items():
        if k not in EXECUTION_CONVENTIONS:
            errors.append(f'unknown execution convention "{k}"')
            continue
        if not (isinstance(v, dict) and set(v) == {'value', 'accepted_by', 'reason'}):
            errors.append(f'execution convention {k} must have exactly value, accepted_by, reason')
            continue
        if v['value'] not in EXECUTION_CONVENTIONS[k]:
            errors.append(f'execution convention {k}: value must be one of '
                          f'{EXECUTION_CONVENTIONS[k]}, got {v["value"]!r}')
        if not (isinstance(v['accepted_by'], str) and v['accepted_by'].strip()
                and isinstance(v['reason'], str) and v['reason'].strip()):
            errors.append(f'execution convention {k}: accepted_by and reason must be non-empty')
    if errors:
        raise DatedExecutionRefusal(errors)
    return copy.deepcopy(conv)


def _regular(s, e, freq):
    months = (e.year - s.year) * 12 + e.month - s.month
    return months == freq and (s.day == e.day or (is_month_end(s) and is_month_end(e)))


@dataclass(frozen=True)
class FacilitySchedule:
    id: str
    day_count: str
    funding: _dt.date
    maturity: _dt.date
    interest_dates: tuple            # period boundaries incl. funding and maturity
    observations: tuple              # observation date per interest period
    reset_convention: str
    amortization: tuple              # ((date, period_start), ...) instalment dates < maturity
    amortization_frequency: int
    pik_dates: tuple                 # capitalization dates (< maturity)


class DatedContract:
    """A base contract version + timing terms prepared for dated execution on one time
    grid: validated, scope-checked, conventions resolved, schedules generated. Immutable."""

    def __init__(self, version, timing, time_grid, execution_conventions=None, *,
                 acknowledge_unexecuted_covenants=False, acknowledge_dependencies=False,
                 economic_inputs_fingerprint=None, phase_map='default'):
        if phase_map not in PHASE_MAPS:
            raise DatedExecutionRefusal([f'phase_map must be one of {PHASE_MAPS}'])
        version.require_valid()
        timing.verify(version)
        time_grid.verify()
        conv = _validate_conventions(execution_conventions)
        assessment = assess_timing(timing, time_grid)          # raises TimingRefusal
        problems, notes, deps = execution_problems(
            version, acknowledge_unexecuted_covenants, acknowledge_dependencies,
            economic_inputs_fingerprint)
        if problems:
            raise DatedExecutionRefusal(problems)
        fiscal_years = time_grid.owned_fiscal_years()
        financing = contract_to_financing(version, len(fiscal_years),
                                          acknowledge_unexecuted_covenants,
                                          acknowledge_dependencies, economic_inputs_fingerprint)
        structure = build_financing(financing, len(fiscal_years))
        res = timing.resolved()
        refusals = []
        for f in structure.facilities:
            if f.type == REVOLVER:
                refusals.append(f'{f.id}: revolving facilities execute in block T4b (not in T4a)')
        if structure.sweep_method != SWEEP_NONE and structure.sweep_pct > 0:
            refusals.append('cash sweeps execute in block T4b (not in T4a)')
        eo = res.get('/event_order', (None,))[0]
        if eo is None:
            if conv.get('phase_order', {}).get('value') != 'V065-P0-P9':
                refusals.append('the contract states no event order: accept the P0-P9 phase '
                                'order explicitly (execution convention "phase_order")')
        elif list(eo) != list(EVENT_PHASES):
            refusals.append('a contract event order other than P0-P9 is not supported (its data '
                            'dependencies are not verified); refused')
        schedules, needs_segment = [], []
        fy_starts = [fiscal_year_period(fy, time_grid.fiscal_year_end_month).start
                     for fy in fiscal_years]
        tax_days = [fiscal_year_period(fy, time_grid.fiscal_year_end_month).end
                    - _dt.timedelta(days=1) for fy in fiscal_years]
        for f in structure.facilities:
            p = f'/facilities/{f.id}'
            val = {k: v[0] for k, v in res.items() if k.startswith(p + '/')}
            fund, mat = parse_date(val[f'{p}/funding_date']), parse_date(val[f'{p}/maturity_date'])
            dc = val[f'{p}/day_count']

            def sched(blk):
                return schedule_dates(fund, mat, val[f'{p}/{blk}/frequency_months'],
                                      anchor=val[f'{p}/{blk}/anchor'], roll=val[f'{p}/{blk}/roll'],
                                      first_stub=val[f'{p}/{blk}/first_stub'],
                                      final_stub=val[f'{p}/{blk}/final_stub'])
            idates = tuple(sched('interest_payment'))
            conv_r = val[f'{p}/rate_reset/convention']
            look = _dt.timedelta(days=val[f'{p}/rate_reset/lookback_days'])
            obs = tuple((s - look) if conv_r == 'in_advance' else (e - look)
                        for s, e in zip(idates, idates[1:]))
            if obs and obs[0] < time_grid.closing:
                refusals.append(f'{f.id}: the first reference observation ({obs[0]}) precedes '
                                'closing; pre-closing reference observations have no approved '
                                'history source (TD12, history rules) - refused')
            amort, afreq = (), 0
            if any(x > 0 for x in f.amortization_pct):
                if conv.get('amortization_instalments', {}).get('value') != \
                        'equal_per_regular_period':
                    refusals.append(f'{f.id}: annual amortization percentages need the explicit '
                                    'convention "amortization_instalments" to size dated '
                                    'instalments')
                ad = sched('amortization')
                afreq = val[f'{p}/amortization/frequency_months']
                for s, e in zip(ad, ad[1:]):
                    if e < mat and not _regular(s, e, afreq):
                        refusals.append(f'{f.id}: amortization period [{s}, {e}) is irregular; '
                                        'instalment sizing for stub periods is not defined - '
                                        'refused')
                amort = tuple((e, s) for s, e in zip(ad, ad[1:]) if e < mat)
            pik = ()
            if f.pik_rate > 0:
                rule = val[f'{p}/pik_capitalization/rule']
                pdates = idates if rule == 'interest_payment_dates' else sched(
                    'pik_capitalization/schedule')
                pik = tuple(d for d in pdates[1:] if d < mat)
            if dc in THIRTY_360:
                material = set(fy_starts) | {d + _dt.timedelta(days=1) for d in tax_days} | \
                    {d for d, _ in amort} | set(pik)
                if any(s < x < e for s, e in zip(idates, idates[1:]) for x in material):
                    needs_segment.append(f.id)
            schedules.append(FacilitySchedule(f.id, dc, fund, mat, idates, obs, conv_r, amort,
                                              afreq, pik))
        if needs_segment and conv.get('segment_allocation_30_360', {}).get('value') != \
                'cumulative_from_period_start':
            refusals.append(f'{", ".join(needs_segment)}: 30/360 interest periods are split at '
                            'balance changes or fiscal-year boundaries; accept the segment '
                            'allocation convention "segment_allocation_30_360" (TD14)')
        if phase_map == 'legacy_annual':
            refusals += _legacy_map_problems(time_grid, schedules, structure)
        if refusals:
            raise DatedExecutionRefusal(refusals)
        conventions = list(assessment.conventions_in_force) + [
            f'{k} = {v["value"]!r}: {CONVENTION_TEXT[k]} (accepted by {v["accepted_by"]}: '
            f'{v["reason"]})' for k, v in sorted(conv.items())]
        if phase_map == 'legacy_annual':
            conventions.append('VALIDATION CONFIGURATION: legacy annual phase map (taxes settled '
                               'on the first day after each fiscal year with the annual debt '
                               'service, legacy order)')
        scope = evaluation_scope(notes, deps)
        timing_values = {k: v[0] for k, v in res.items() if not isinstance(v[0], (dict, list))}
        values = dict(
            _financing=canonical(financing), _schedules=tuple(schedules), phase_map=phase_map,
            _timing_values=readonly(timing_values), _pre_history=canonical(timing.pre_history),
            fiscal_years=tuple(fiscal_years), conventions_in_force=tuple(conventions),
            evaluation_scope=scope, covenant_notes=tuple(n['covenant_id'] for n in notes),
            basis=readonly(dict(engine=ENGINE_VERSION, version=version.version_fingerprint,
                                timing=timing.combined_fingerprint,
                                time_grid=time_grid.fingerprint,
                                assessment=assessment.fingerprint,
                                execution_conventions=fingerprint(conv),
                                phase_map=phase_map, evaluation_scope=scope)))
        for k, v in values.items():
            object.__setattr__(self, k, v)
        object.__setattr__(self, 'fingerprint', fingerprint(dict(self.basis)))

    def __setattr__(self, name, value):
        raise AttributeError('DatedContract is immutable')

    def __delattr__(self, name):
        raise AttributeError('DatedContract is immutable')

    @property
    def financing(self):
        return load(self._financing)

    @property
    def pre_history(self):
        return load(self._pre_history)

    def structure(self):
        return build_financing(self.financing, len(self.fiscal_years))

    @property
    def schedules(self):
        return {s.id: s for s in self._schedules}


def _legacy_map_problems(time_grid, schedules, structure):
    out = []
    fye = time_grid.fiscal_year_end_month
    first = fiscal_year_period(fiscal_year_label(time_grid.closing, fye), fye)
    if time_grid.ledger_period_months != 12:
        out.append('legacy_annual map needs an annual ledger')
    if time_grid.closing != first.start:
        out.append('legacy_annual map needs closing on a fiscal-year start')
    if time_grid.horizon_end.day != 2 or time_grid.horizon_end.month != first.start.month:
        out.append('legacy_annual map needs horizon_end one day after a fiscal-year boundary '
                   '(the last compared year settles on that boundary)')
    starts = {fiscal_year_period(fy, fye).start for fy in range(first.end.year - 1,
                                                                first.end.year + 200)}
    for s in schedules:
        if s.day_count not in THIRTY_360:
            out.append(f'{s.id}: legacy_annual map needs a 30/360 day count (full year = 1)')
        if any(d not in starts for d in s.interest_dates) or s.reset_convention != 'in_advance':
            out.append(f'{s.id}: legacy_annual map needs annual interest periods on fiscal-year '
                       'starts, reset in advance')
        if any(d not in starts for d, _ in s.amortization):
            out.append(f'{s.id}: legacy_annual map needs annual amortization on fiscal-year starts')
        if any(o != d for o, d in zip(s.observations, s.interest_dates)):
            out.append(f'{s.id}: legacy_annual map needs reset look-back 0')
    return out


# ------------------------------------------------------------------ state
CLASSES = ('tax', 'interest', 'scheduled', 'maturity')


@dataclass
class FacilityState:
    id: str
    terms: object
    schedule: FacilitySchedule
    principal: float = 0.0
    accrued_pik: float = 0.0
    accrued_from: _dt.date = None            # first day not yet accrued
    period_index: int = 0
    segments: list = field(default_factory=list)    # open period: (start, end, balance, frac, fy)
    booked: dict = field(default_factory=dict)      # fiscal year -> deductions of closed periods
    funded: bool = False
    closed: bool = False
    days_accrued: int = 0
    totals: dict = field(default_factory=lambda: dict(
        funded=0.0, cash_interest_due=0.0, cash_interest_paid=0.0, pik_accrued=0.0,
        pik_capitalized=0.0, principal_paid=0.0, scheduled_paid=0.0, maturity_paid=0.0))

    def clone(self):
        c = copy.copy(self)
        c.segments = list(self.segments)
        c.booked = dict(self.booked)
        c.totals = dict(self.totals)
        return c


@dataclass
class EngineState:
    cash: float
    recognized_to: _dt.date
    facilities: list
    operating_total: float = 0.0
    taxes_paid: float = 0.0
    tax_used: dict = field(default_factory=dict)        # fiscal year -> deduction used
    tax_years: dict = field(default_factory=dict)       # fiscal year -> TaxYear
    unpaid: dict = field(default_factory=dict)          # arrears after a default
    deficit_episode: dict = None
    deficits: list = field(default_factory=list)
    default: dict = None

    def clone(self):
        c = copy.copy(self)
        c.facilities = [f.clone() for f in self.facilities]
        c.tax_used = dict(self.tax_used)
        c.tax_years = dict(self.tax_years)
        c.unpaid = dict(self.unpaid)
        c.deficit_episode = dict(self.deficit_episode) if self.deficit_episode else None
        c.deficits = list(self.deficits)
        return c


# ------------------------------------------------------------------ results
@dataclass(frozen=True)
class Snapshot:
    measurement_date: _dt.date
    availability_date: _dt.date
    debt: float
    cash: float
    ltm_ebitda: float                 # None when undefined (never 0)
    ltm_reason: str                   # None when defined
    ltm_source: str


class DatedResult:
    """Immutable outcome of one dated run (one path, one contract)."""

    def __init__(self, **values):
        for k, v in values.items():
            object.__setattr__(self, k, v)
        object.__setattr__(self, 'fingerprint', fingerprint(self._payload()))

    def _payload(self):
        return dict(basis=dict(self.basis), status=self.status,
                    default=_jsonable(self.default),
                    events=[_jsonable(e) for e in self.events],
                    closing=_jsonable(self.closing_state))

    def __setattr__(self, name, value):
        raise AttributeError('DatedResult is immutable')

    def __delattr__(self, name):
        raise AttributeError('DatedResult is immutable')

    def released_snapshot(self, as_of):
        """Latest snapshot released on or before `as_of` (released at P0 of its
        availability date), or None. Never returns an unreleased snapshot."""
        ok = [s for s in self.snapshots if s.availability_date <= as_of]
        return max(ok, key=lambda s: s.measurement_date) if ok else None

    def events_of(self, kind):
        return [e for e in self.events if e['kind'] == kind]

    def total(self, kind):
        return sum(e['amount'] for e in self.events if e['kind'] == kind)


def _jsonable(x):
    if isinstance(x, dict):
        return {str(k): _jsonable(v) for k, v in sorted(x.items(), key=lambda kv: str(kv[0]))}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, _dt.date):
        return x.isoformat()
    if isinstance(x, float):
        return repr(x)
    return x


# ------------------------------------------------------------------ engine
class _Engine:
    def __init__(self, contract, feed, time_grid, tax_settings, market, diagnostics):
        self.c, self.feed, self.grid, self.tax = contract, feed, time_grid, tax_settings
        self.market, self.diagnostics = market, diagnostics
        self.structure = contract.structure()
        self.alloc = feed.allocation
        self.min_cash = float(self.alloc.carried_stocks['minimum_cash'])
        self.fye = time_grid.fiscal_year_end_month
        self.fy_period = {fy: fiscal_year_period(fy, self.fye) for fy in contract.fiscal_years}
        self.legacy = contract.phase_map == 'legacy_annual'
        self.tax_dates = {}
        for fy, per in self.fy_period.items():
            if per.end <= time_grid.horizon_end:
                d = per.end if self.legacy else per.end - _dt.timedelta(days=1)
                if d < time_grid.horizon_end:
                    self.tax_dates[d] = fy
        rep_m = timing_value(contract, '/reporting/measurement_frequency_months')
        lag = timing_value(contract, '/reporting/lag_days')
        self.lag = _dt.timedelta(days=lag)
        self.rep_months = rep_m
        self.measure_dates = set(d for d in _period_end_dates(time_grid, rep_m)
                                 if time_grid.closing <= d < time_grid.horizon_end)
        self.events, self.snapshots, self.ledger, self.warnings, self.ordering = [], [], [], [], []
        self.fye_assumed = None

    def event_dates(self):
        g = self.grid
        dates = {g.closing}
        for s in self.c._schedules:
            dates |= set(s.interest_dates) | {d for d, _ in s.amortization} | set(s.pik_dates)
            dates.add(s.maturity)
        dates |= {p.start for p in self.fy_period.values()}
        dates |= set(self.tax_dates)
        dates |= set(grid_boundaries(g.closing, g.horizon_end, g.ledger_period_months, self.fye))
        return sorted(d for d in dates if g.closing <= d < g.horizon_end)

    # ------------------------------------------------------------ helpers
    def ev(self, d, phase, kind, amount=None, facility=None, **extra):
        e = dict(date=d, phase=phase, kind=kind, facility=facility, amount=amount)
        e.update(extra)
        self.events.append(e)

    def rate(self, fs, k, as_of):
        s = fs.schedule
        if k >= len(s.observations) or s.observations[k] > as_of:
            return None
        return max(self.feed.rate_on(s.observations[k]), fs.terms.rate_floor) + fs.terms.cash_spread

    def need_rate(self, fs, k, as_of, why):
        r = self.rate(fs, k, as_of)
        if r is None:
            raise NotYetFixedRefusal([
                f'{fs.id}: {why} on {as_of} needs interest of the period starting '
                f'{fs.schedule.interest_dates[k]} whose reference rate is observed on '
                f'{fs.schedule.observations[k]} (not yet fixed): refused, never a future rate '
                '(TD12)'])
        return r

    def frac(self, fs, k, start, end):
        s = fs.schedule
        ps = s.interest_dates[k]
        if s.day_count in THIRTY_360:
            def cum(x):
                return Fraction(0) if x == ps else year_fraction(s.day_count, ps, x, s.maturity)
            f = cum(end) - cum(start)
            if f < 0:
                raise DatedExecutionRefusal([f'{fs.id}: negative 30/360 segment increment on '
                                             f'[{start}, {end}) (TD14) - refused'])
            return f
        return Fraction((end - start).days, DAY_COUNTS[s.day_count])

    def open_interest(self, fs, as_of, why, fy=None):
        """Value of the open period's accrued cash interest (optionally of one fiscal year)."""
        segs = [x for x in fs.segments if fy is None or x[4] == fy]
        if not segs:
            return 0.0
        r = self.need_rate(fs, fs.period_index, as_of, why)
        return sum(b * float(f) * r for _, _, b, f, _ in segs)

    # ------------------------------------------------------------ accrual and recognition
    def accrue(self, st, d):
        for fs in st.facilities:
            if not fs.funded or fs.closed or fs.accrued_from >= d:
                continue
            end = min(d, fs.schedule.maturity)
            start = fs.accrued_from
            if start < end:
                f = self.frac(fs, fs.period_index, start, end)
                fy = fiscal_year_label(start, self.fye)
                fs.segments.append((start, end, fs.principal, f, fy))
                pik = fs.principal * fs.terms.pik_rate * float(f)
                fs.accrued_pik += pik
                fs.totals['pik_accrued'] += pik
                fs.booked[fy] = fs.booked.get(fy, 0.0) + pik
                fs.days_accrued += (end - start).days
            fs.accrued_from = end

    def recognize(self, st, d):
        start = st.recognized_to
        flow = 0.0
        if start < d:
            for m in self.alloc.months:
                a, b = max(m.owned.start, start), min(m.owned.end, d)
                if a < b:
                    op = (m.value('ebitda') - m.value('other_operating_cash_costs')
                          - m.value('maintenance_capex') - m.value('growth_capex')
                          - m.value('working_capital_investment'))
                    flow += op * (b - a).days / m.owned.days
            st.recognized_to = d
            st.cash += flow
            st.operating_total += flow
        return flow

    def deficit_check(self, st, d):
        if st.cash < -TOLERANCE:
            if st.deficit_episode is None:
                st.deficit_episode = dict(start=d, peak=-st.cash, cured=None)
                self.ev(d, 'P2', 'operating_cash_deficit', -st.cash)
            st.deficit_episode['peak'] = max(st.deficit_episode['peak'], -st.cash)
        elif st.deficit_episode is not None:
            st.deficit_episode['cured'] = d
            st.deficits.append(st.deficit_episode)
            self.ev(d, 'P2', 'operating_cash_deficit_cured', st.deficit_episode['peak'],
                    started=st.deficit_episode['start'])
            st.deficit_episode = None

    # ------------------------------------------------------------ taxes
    def tax_obligation(self, st, d, fy, sched_due, mat_due, pik_cap):
        """FY tax determined at P4 (default map: on the last owned day L; legacy map: on the
        first day after the fiscal year)."""
        ded = 0.0
        assumed = {}
        for fs in st.facilities:
            if not fs.funded:
                continue
            ded += fs.booked.get(fy, 0.0)
            ded += self.open_interest(fs, d, 'the fiscal-year tax determination', fy)
            if not self.legacy and not fs.closed and d < fs.schedule.maturity:
                # day L itself accrues on the end-of-day balance (FYE-1)
                bal = fs.principal - sched_due.get(fs.id, 0.0) + pik_cap.get(fs.id, 0.0)
                bal = 0.0 if fs.id in mat_due else bal
                assumed[fs.id] = bal
                nxt = d + _dt.timedelta(days=1)
                f = self.frac(fs, fs.period_index, d, nxt)
                r = self.need_rate(fs, fs.period_index, d, 'the fiscal-year tax determination')
                ded += bal * float(f) * (r + fs.terms.pik_rate)
            elif not self.legacy:
                assumed[fs.id] = 0.0 if fs.closed or fs.id in mat_due else fs.principal
        self.fye_assumed = assumed if not self.legacy else None
        st.tax_used[fy] = max(0.0, ded) if abs(ded) <= TOLERANCE else ded
        deductions = {y: st.tax_used.get(y, 0.0) for y in self.c.fiscal_years}
        result = compute_annual_taxes(self.alloc, self.tax, deductions, self.grid)
        rec = next(y for y in result.years if y.fiscal_year == fy)
        if rec.status != 'finalized':
            raise DatedExecutionRefusal([f'fiscal year {fy} is not finalized inside the horizon'])
        st.tax_years[fy] = rec
        return rec.taxes_paid

    # ------------------------------------------------------------ one date
    def process(self, st, d):
        self.accrue(st, d)
        # P1 funding
        if d == self.grid.closing:
            for fs in st.facilities:
                if fs.schedule.funding == d and not fs.funded:
                    fs.funded, fs.principal, fs.accrued_from = True, fs.terms.opening_principal, d
                    fs.totals['funded'] += fs.principal
                    self.ev(d, 'P1', 'funding', fs.principal, fs.id,
                            lender_amount=fs.principal * fs.terms.lender_share)
        # P2 operating cash
        opening_cash = st.cash
        flow = self.recognize(st, d)
        self.deficit_check(st, d)
        # P3 accrual close
        interest_due = {}
        for fs in st.facilities:
            s = fs.schedule
            if fs.funded and not fs.closed and fs.period_index + 1 < len(s.interest_dates) \
                    and s.interest_dates[fs.period_index + 1] == d:
                r = self.need_rate(fs, fs.period_index, d, 'the interest payment')
                amt = 0.0
                for _, _, b, f, fy in fs.segments:
                    v = b * float(f) * r
                    amt += v
                    fs.booked[fy] = fs.booked.get(fy, 0.0) + v
                fs.segments = []
                fs.period_index += 1
                if amt > 0:
                    interest_due[fs.id] = amt
                    fs.totals['cash_interest_due'] += amt
                    self.ev(d, 'P3', 'interest_due', amt, fs.id)
        # P4 obligations
        sched_due, mat_due, pik_cap = {}, {}, {}
        for fs in st.facilities:
            if not fs.funded or fs.closed:
                continue
            s = fs.schedule
            if d == s.maturity:
                if fs.accrued_pik:
                    fs.principal += fs.accrued_pik            # PIK due with maturity principal
                    fs.totals['pik_capitalized'] += fs.accrued_pik
                    self.ev(d, 'P4', 'pik_due_at_maturity', fs.accrued_pik, fs.id)
                    fs.accrued_pik = 0.0
                mat_due[fs.id] = fs.principal
                self.ev(d, 'P4', 'maturity_due', fs.principal, fs.id)
                continue
            for e, start in s.amortization:
                if e == d:
                    fy = fiscal_year_label(e - _dt.timedelta(days=1), self.fye)
                    year = self.c.fiscal_years.index(fy) + 1
                    pct = fs.terms.amortization_pct[year - 1]
                    amt = min(fs.principal, pct * fs.terms.opening_principal
                              * s.amortization_frequency / 12)
                    if amt > 0:
                        sched_due[fs.id] = amt
                        self.ev(d, 'P4', 'scheduled_principal_due', amt, fs.id,
                                period_start=start)
            if d in s.pik_dates and fs.accrued_pik > 0:
                pik_cap[fs.id] = fs.accrued_pik
        tax_due = 0.0
        if d in self.tax_dates:
            fy = self.tax_dates[d]
            tax_due = self.tax_obligation(st, d, fy, sched_due, mat_due, pik_cap)
            self.ev(d, 'P4', 'tax_due', tax_due, fiscal_year=fy)
        obligations = dict(tax=tax_due, interest=interest_due, scheduled=sched_due,
                           maturity=mat_due)
        # P5 funding sources: none in T4a (revolvers and refinancing are T4b)
        if mat_due and self.market is not None and self.market.available:
            raise DatedExecutionRefusal(['a maturity inside the horizon with an open refinancing '
                                         'market needs refinancing (block T4b)'])
        if mat_due and self.market is None:
            raise DatedExecutionRefusal(['a maturity inside the horizon needs the scenario '
                                         'refinancing market assumptions'])
        pre_payment = st.clone() if self.diagnostics else None
        snap_before = self.snapshot_value(st, d) if self.diagnostics and d in self.measure_dates \
            else None
        paid = self.pay(st, d, obligations, CLASSES)
        self.capitalize(st, d, pik_cap)
        self.default_check(st, d, obligations, paid)
        if d in self.measure_dates:
            self.take_snapshot(st, d)
        if self.diagnostics:
            self.order_diagnostics(d, pre_payment, obligations, pik_cap, paid, snap_before)
        if not self.legacy and d in self.tax_dates:
            self.fye_check(st, d)
        self.ledger.append(dict(
            date=d, opening_cash=opening_cash, operating_flow=flow, taxes_paid=paid['tax'],
            interest_paid=sum(paid['interest'].values()),
            principal_paid=sum(paid['scheduled'].values()) + sum(paid['maturity'].values()),
            closing_cash=st.cash, debt=sum(f.principal for f in st.facilities if f.funded),
            operating_cash_deficit=st.cash < -TOLERANCE))

    def pay(self, st, d, ob, order):
        paid = dict(tax=0.0, interest={}, scheduled={}, maturity={})
        fac = {fs.id: fs for fs in st.facilities}
        for cls in order:
            if cls == 'tax':
                amt = min(max(0.0, st.cash), ob['tax'])
                paid['tax'] = amt
                st.cash -= amt
                st.taxes_paid += amt
                if ob['tax'] > 0:
                    self.ev(d, 'P6', 'tax_paid', amt)
            elif cls in ('interest', 'scheduled'):
                claims = [(k, fac[k].terms.repayment_priority, v) for k, v in
                          sorted(ob[cls].items(), key=lambda kv: (fac[kv[0]].terms.
                                                                  repayment_priority, kv[0]))]
                got = allocate(max(0.0, st.cash), claims)
                for k, v in got.items():
                    paid[cls][k] = v
                    st.cash -= v
                    fs = fac[k]
                    if cls == 'interest':
                        fs.totals['cash_interest_paid'] += v
                        self.ev(d, 'P6', 'interest_paid', v, k,
                                lender_amount=v * fs.terms.lender_share)
                    else:
                        fs.principal -= v
                        fs.totals['principal_paid'] += v
                        fs.totals['scheduled_paid'] += v
                        self.ev(d, 'P6', 'scheduled_principal_paid', v, k,
                                lender_amount=v * fs.terms.lender_share)
            elif cls == 'maturity' and ob['maturity']:
                total = sum(ob['maturity'].values())
                avail = max(0.0, st.cash - self.min_cash)
                if total <= avail + TOLERANCE:
                    got = dict(ob['maturity'])
                elif self.structure.shortfall_treatment == SHORTFALL_PARTIAL_CLOSING:
                    got = allocate(avail, [(k, fac[k].terms.repayment_priority, v)
                                           for k, v in sorted(ob['maturity'].items())])
                else:
                    got = {k: 0.0 for k in ob['maturity']}
                for k, v in got.items():
                    paid['maturity'][k] = v
                    st.cash -= v
                    fs = fac[k]
                    fs.principal -= v
                    fs.totals['principal_paid'] += v
                    fs.totals['maturity_paid'] += v
                    self.ev(d, 'P6', 'maturity_principal_paid', v, k,
                            lender_amount=v * fs.terms.lender_share)
                    if abs(fs.principal) <= TOLERANCE:
                        fs.principal, fs.closed = 0.0, True
                        self.ev(d, 'P6', 'facility_closed', 0.0, k)
        return paid

    def capitalize(self, st, d, pik_cap):
        for fs in st.facilities:
            if fs.id in pik_cap and not fs.closed:
                fs.principal += pik_cap[fs.id]
                fs.totals['pik_capitalized'] += pik_cap[fs.id]
                fs.accrued_pik -= pik_cap[fs.id]
                self.ev(d, 'P7', 'pik_capitalized', pik_cap[fs.id], fs.id)

    def default_check(self, st, d, ob, paid):
        unpaid = []
        if ob['tax'] - paid['tax'] > TOLERANCE:
            unpaid.append(('tax', None, ob['tax'] - paid['tax']))
        fac = {fs.id: fs for fs in st.facilities}
        for cls in ('interest', 'scheduled', 'maturity'):
            for k in sorted(ob[cls], key=lambda k: (fac[k].terms.repayment_priority, k)):
                gap = ob[cls][k] - paid[cls].get(k, 0.0)
                if gap > TOLERANCE:
                    unpaid.append((cls, k, gap))
        if not unpaid:
            if st.cash < self.min_cash - TOLERANCE and st.cash >= -TOLERANCE:
                self.ev(d, 'P8', 'liquidity_warning', self.min_cash - st.cash)
            return
        mandatory = [u for u in unpaid if u[0] != 'maturity']
        kind = 'payment_default' if mandatory else 'maturity_default'
        first = (mandatory or unpaid)[0]
        accrued = {}
        for fs in st.facilities:
            if fs.funded and not fs.closed:
                accrued[fs.id] = dict(
                    principal=fs.principal, accrued_pik=fs.accrued_pik,
                    accrued_cash_interest=self.open_interest(fs, d, 'the default record'),
                    unpaid_interest=ob['interest'].get(fs.id, 0.0)
                    - paid['interest'].get(fs.id, 0.0),
                    lender_share=fs.terms.lender_share)
        st.default = dict(date=d, type=kind, fiscal_year=fiscal_year_label(d, self.fye),
                          first_missed_obligation=dict(kind=first[0], facility=first[1],
                                                       amount=first[2]),
                          unpaid=[dict(kind=c, facility=k, amount=a) for c, k, a in unpaid],
                          cash_after=st.cash, facilities=accrued,
                          note='no-grace missed-payment proxy (TD19); not a legal event of '
                               'default, no acceleration implied')
        self.ev(d, 'P8', kind, sum(a for _, _, a in unpaid), first[1], first_kind=first[0])

    def snapshot_value(self, st, d):
        return dict(debt=sum(f.principal for f in st.facilities if f.funded), cash=st.cash)

    def take_snapshot(self, st, d):
        m = trailing_measure('ebitda', d + _dt.timedelta(days=1), 12,
                             closing=self.grid.closing, horizon_end=self.grid.horizon_end,
                             history=_obs(self.grid.history),
                             post_closing=self.alloc.series('ebitda'),
                             contract_stated=self.c.pre_history,
                             fallbacks=[f for f in self.grid.history_fallbacks
                                        if f.get('accepted') is True])
        v = self.snapshot_value(st, d)
        self.snapshots.append(Snapshot(d, d + self.lag, v['debt'], v['cash'],
                                       m.value if m.defined else None,
                                       None if m.defined else m.reason, m.source))

    def fye_check(self, st, d):
        for fs in st.facilities:
            if fs.id in (self.fye_assumed or {}):
                actual = 0.0 if fs.closed else fs.principal
                if abs(actual - self.fye_assumed[fs.id]) > TOLERANCE * max(1.0, abs(actual)):
                    raise FiscalYearEndTimingRefusal([
                        f'{fs.id}: the balance at the end of {d} (the last day of fiscal year '
                        f'{self.tax_dates[d]}) is {actual!r}, but the tax determined at P4 had to '
                        f'assume {self.fye_assumed[fs.id]!r}; the fiscal year\'s deduction for '
                        'that day would depend on same-day events that depend on the tax '
                        '(FYE-1). Refused rather than solved circularly or re-dated '
                        '(METHODOLOGY 17.2, open owner decision)'])

    def order_diagnostics(self, d, pre, ob, pik_cap, paid, snap_before):
        """Same-date ordering sensitivity over FEASIBLE orders only: every obligation is
        fixed at P4 before any payment; payments always precede the default check."""
        n_classes = sum(1 for k in ('tax', 'interest', 'scheduled', 'maturity')
                        if (ob[k] if k == 'tax' else sum(ob[k].values())) > TOLERANCE)
        if n_classes >= 2:
            outcomes = {}
            import itertools
            for perm in itertools.permutations(('tax', 'interest', 'scheduled')):
                order = perm + ('maturity',)
                st = pre.clone()
                saved = (self.events, self.snapshots)
                self.events, self.snapshots = [], []
                p = self.pay(st, d, ob, order)
                self.capitalize(st, d, pik_cap)
                self.default_check(st, d, ob, p)
                self.events, self.snapshots = saved
                outcomes[','.join(perm)] = (st.default['type'] if st.default else 'none',
                                            round(st.cash, 9),
                                            tuple(round(f.principal, 9) for f in st.facilities))
            sensitive = len(set(outcomes.values())) > 1
            self.ordering.append(dict(date=d, group='payment_class_order',
                                      result='ordering_sensitive' if sensitive
                                      else 'ordering_insensitive',
                                      outcomes={k: v[0] for k, v in outcomes.items()},
                                      convention='taxes, interest, scheduled principal, maturity'))
        if snap_before is not None:
            after = self.snapshots[-1]
            sensitive = abs(snap_before['debt'] - after.debt) > TOLERANCE or \
                abs(snap_before['cash'] - after.cash) > TOLERANCE
            self.ordering.append(dict(date=d, group='measurement_vs_payments',
                                      result='ordering_sensitive' if sensitive
                                      else 'ordering_insensitive',
                                      outcomes=dict(measure_before_payments=snap_before['debt'],
                                                    measure_after_payments=after.debt),
                                      convention='measurement at P9 after payments'))


def _obs(history):
    from .history import observations
    return observations(history)


def timing_value(contract, path):
    return contract._timing_values[path]


# ------------------------------------------------------------------ public entry point
def run_dated(contract, feed, time_grid, tax_settings, market=None, ordering_diagnostics=False):
    """Execute one prepared DatedContract on one PathFeed. Returns a DatedResult or raises
    a refusal (never an approximate answer)."""
    time_grid.verify()
    feed.verify(time_grid)
    if contract.basis['time_grid'] != time_grid.fingerprint:
        raise IdentityMismatchError('the dated contract was prepared for a different time grid')
    validate_settings(tax_settings)
    alloc = feed.allocation
    compute_annual_taxes(alloc, tax_settings, {fy: 0.0 for fy in contract.fiscal_years},
                         time_grid)                       # input and convention checks up front
    eng = _Engine(contract, feed, time_grid, tax_settings, market, ordering_diagnostics)
    st = EngineState(cash=float(alloc.carried_stocks['opening_cash']),
                     recognized_to=time_grid.closing,
                     facilities=[FacilityState(f.id, f, contract.schedules[f.id])
                                 for f in eng.structure.facilities])
    opening_cash = st.cash
    dates = sorted(set(eng.event_dates()) | eng.measure_dates)
    for d in dates:
        eng.process(st, d)
        if st.default is not None:
            break
    end = st.default['date'] if st.default else time_grid.horizon_end
    provision = None
    if st.default is None:
        eng.accrue(st, end)
        eng.recognize(st, end)
        eng.deficit_check(st, end)
        deductions = {}
        for fy in contract.fiscal_years:
            if fy in st.tax_used:
                deductions[fy] = st.tax_used[fy]
            else:
                deductions[fy] = sum(fs.booked.get(fy, 0.0) + eng.open_interest(
                    fs, end - _dt.timedelta(days=1), 'the horizon tax provision', fy)
                    for fs in st.facilities if fs.funded)
        final = compute_annual_taxes(alloc, tax_settings, deductions, time_grid)
        for y in final.years:
            if y.status == 'finalized':
                booked = st.tax_years.get(y.fiscal_year)
                if booked is None or abs(booked.taxes_paid - y.taxes_paid) > TOLERANCE:
                    raise DatedExecutionRefusal([f'tax reconciliation failed for {y.fiscal_year}'])
            else:
                provision = y
        _reconcile_deductions(st, eng, end)
    _reconcile(st, eng, opening_cash, end, time_grid, alloc)
    closing = dict(
        date=end, cash=st.cash,
        facilities={fs.id: dict(principal=fs.principal, accrued_pik=fs.accrued_pik,
                                closed=fs.closed, **fs.totals) for fs in st.facilities},
        taxes_paid=st.taxes_paid, operating_cash_recognized=st.operating_total,
        open_deficit=st.deficit_episode)
    status = st.default['type'] if st.default else 'performing'
    basis = dict(contract=contract.fingerprint, feed=feed.fingerprint,
                 time_grid=time_grid.fingerprint, engine=ENGINE_VERSION,
                 tax_settings=repr(tax_settings), market=repr(market),
                 evaluation_scope=contract.evaluation_scope)
    return DatedResult(
        basis=readonly(basis), status=status, default=st.default, events=tuple(eng.events),
        ledger=tuple(eng.ledger), snapshots=tuple(eng.snapshots),
        tax_years=tuple(st.tax_years[fy] for fy in sorted(st.tax_years)),
        horizon_tax_provision=provision, deficits=tuple(st.deficits),
        ordering=tuple(eng.ordering), closing_state=closing,
        conventions_in_force=contract.conventions_in_force,
        evaluation_scope=contract.evaluation_scope)


def _reconcile_deductions(st, eng, end):
    """Deductions booked by the ledger equal the ones used for each finalized tax (the FYE-1
    day-L estimate included)."""
    for fy, used in st.tax_used.items():
        actual = sum(fs.booked.get(fy, 0.0) + eng.open_interest(
            fs, end - _dt.timedelta(days=1), 'deduction reconciliation', fy)
            for fs in st.facilities if fs.funded)
        if abs(actual - used) > TOLERANCE * max(1.0, abs(used)):
            raise DatedExecutionRefusal([f'financing deductions of {fy} do not reconcile '
                                         f'({actual!r} booked vs {used!r} used for the tax)'])


def _reconcile(st, eng, opening_cash, end, time_grid, alloc):
    ev = eng.events
    tot = {k: sum(e['amount'] for e in ev if e['kind'] == k) for k in (
        'tax_paid', 'interest_paid', 'scheduled_principal_paid', 'maturity_principal_paid')}
    expected = (opening_cash + st.operating_total - tot['tax_paid'] - tot['interest_paid']
                - tot['scheduled_principal_paid'] - tot['maturity_principal_paid'])
    problems = []
    if abs(expected - st.cash) > TOLERANCE * max(1.0, abs(st.cash)):
        problems.append(f'cash roll-forward does not reconcile ({expected!r} vs {st.cash!r})')
    for fs in st.facilities:
        t = fs.totals
        debt = t['funded'] + t['pik_capitalized'] - t['principal_paid']
        if abs(debt - fs.principal) > TOLERANCE * max(1.0, abs(fs.principal)):
            problems.append(f'{fs.id}: principal roll-forward does not reconcile')
        if t['cash_interest_paid'] > t['cash_interest_due'] + TOLERANCE:
            problems.append(f'{fs.id}: more interest paid than due')
        if fs.funded:
            stop = min(end, fs.schedule.maturity) if not fs.closed or end < fs.schedule.maturity                 else fs.schedule.maturity
            expect_days = (stop - fs.schedule.funding).days
            if fs.days_accrued != expect_days:
                problems.append(f'{fs.id}: accrued {fs.days_accrued} days, expected {expect_days} '
                                '(each owned day exactly once)')
    if st.default is None:
        total = sum((m.value('ebitda') - m.value('other_operating_cash_costs')
                     - m.value('maintenance_capex') - m.value('growth_capex')
                     - m.value('working_capital_investment')) for m in alloc.months)
        if abs(total - st.operating_total) > 1e-9 * max(1.0, abs(total)):
            problems.append('recognized operating cash does not equal the allocated flows')
    if problems:
        raise DatedExecutionRefusal(problems)


__all__ = ['DatedContract', 'DatedExecutionRefusal', 'DatedResult', 'ENGINE_VERSION',
           'EXECUTION_CONVENTIONS', 'FiscalYearEndTimingRefusal', 'NotYetFixedRefusal',
           'Snapshot', 'run_dated']
