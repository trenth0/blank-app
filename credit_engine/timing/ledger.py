"""V065 T4a/T4b: the dated debt ledger and the P0-P9 phase engine.

Executes a base contract version (V042-CONTRACT-1 / V05-CONTRACT-2) together with its
V065-CONTRACT-3 timing terms on exact calendar dates, reading one PathFeed (operating
flows and one monthly reference-rate path). Approved decisions: TD12 (resets), TD14
(actual-balance accrual), TD15 (operating cash recognition), TD18 (phases), TD19
(default timing), TD26 (refinancing), TD27 (revolver), TD28 (sweep), TD29 (scheduled
PIK), TD35 (operating cash deficits); tranche I conventions unchanged.

Phases on every event date D (architecture 7.2; METHODOLOGY 17.2-17.3):
  P0  contract-version effectiveness (no-op; V0.8)
      accrual of interest, PIK and commitment fees for the days [last accrual date, D)
      on the balances outstanding at the end of the previous event date
  P1  funding at closing (company cash is the post-transaction opening cash)
  P2  operating cash recognized for elapsed owned days at each month's daily rate;
      negative live cash is an operating cash deficit (flag, never funding)
  P3  accrual close: interest and fee periods ending on D become due
  P4  mandatory obligations fixed: fiscal-year tax (first day after the year), cash interest and
      fees, scheduled principal, maturity principal (with accrued PIK), PIK
      capitalization amounts
  P5  funding sources: revolver draws for the P4 obligations payable from cash and,
      under the accepted policy, to restore the minimum cash (TD27); refinancing
      capacity for maturing facilities from the last RELEASED LTM and live balances (TD26)
  P6  payments from non-negative cash: (0) taxes, (a) cash interest and fees,
      (b) scheduled principal, then maturity principal (refinancing proceeds and cash
      above the minimum; all-or-nothing or partial closing), (c) sweeps (cash above
      the minimum; never a default), (d) voluntary revolver repayment from cash above
      the minimum at ledger-period ends; within a class by repayment priority, pro rata
      within equal priority, ties by facility id
      Default remedies in the terms (RMD-1, credit_engine/remedies.py): after the draws, a
      shortfall is covered by a PIK toggle, principal deferral and sponsor equity cure when
      their conditions hold; interest and fees may be paid within a grace period; a maturity
      that cannot be funded is extended when the terms allow it. Without such terms: none.
  P7  PIK capitalization (accrued PIK -> principal)
  P8  default checks: an unpaid tax, interest, fee or scheduled-principal obligation ->
      payment default (no-grace proxy, TD19); unpaid maturity principal -> maturity
      default; cash below minimum -> liquidity warning (never a default)
  P9  end-of-day snapshots on reporting measurement dates (released at measurement +
      reporting lag) and sweep measurements

Fiscal year-end settlement (FYE-1, accepted convention tax_settlement_timing): a completed
fiscal year's tax is determined at P4 on the first day D after the year from the financing
cost accrued through the year's last day (balances that existed before D) and paid at P6(0)
on D. Same-day draws, payments, sweeps and PIK capitalization accrue from D into the next
year, so the tax never depends on its own funding. A tax due on or after the horizon end is a
finalized liability (disclosed, unpaid, not a default); an incomplete year is a noncash
horizon provision (METHODOLOGY 17.2).

The 'legacy_annual' phase map is a validation configuration that settles each fiscal
year's taxes and annual debt service on the first day after it, in the legacy order.
"""
import copy
import dataclasses as _dc
import datetime as _dt
import math
import itertools
from dataclasses import dataclass, field
from collections.abc import Mapping
from fractions import Fraction
from types import MappingProxyType

from ..closing import closing_charges, starting_cash
from ..contracts.adapter import contract_to_financing, evaluation_scope, execution_problems
from ..facilities import FacilityState as LegacyFacilityState
from ..facilities import allocate, can_be_replaced, make_replacement, replacement_commitment
from ..inputs import (FUND_CASH_FIRST, FUND_SPECIFIED_CASH, REVOLVER, SHORTFALL_PARTIAL_CLOSING,
                      SWEEP_EXCESS_CASH_FLOW, SWEEP_NONE, build_financing)
from ..refinancing import refinancing_capacity
from ..remedies import (LABELS, extended_terms, extension_problem, new_usage, shortfall_plan, use)
from .calendar import (DAY_COUNTS, add_months, fiscal_year_label, fiscal_year_period,
                       grid_boundaries, is_month_end, parse_date, schedule_dates, year_fraction)
from .contract_time import EVENT_PHASES, _period_end_dates, assess_timing
from .errors import IdentityMismatchError, TimingRefusal
from .history import observations, trailing_measure
from .identity import canonical, fingerprint, load, readonly
from .taxes import compute_annual_taxes, compute_annual_taxes_verified, validate_settings

ENGINE_VERSION = 'V065-DATED-LEDGER-1'
TOLERANCE = 1e-9
PHASE_MAPS = ('default', 'legacy_annual')
EXECUTION_CONVENTIONS = {
    'phase_order': ('V065-P0-P9',),
    'amortization_instalments': ('equal_per_regular_period',),
    'segment_allocation_30_360': ('cumulative_from_period_start',),
    'revolver_cash_management': ('restore_minimum_and_repay_at_ledger_period_ends',),
    'replacement_timing': ('inherit_from_replaced_facility',),
    'tax_settlement_timing': ('first_day_after_fiscal_year_end',),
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
    'revolver_cash_management': 'month-end minimum-cash policy (TD27): on obligation dates and at '
                                'ledger-period ends the revolver is drawn to restore the minimum '
                                'cash (within availability); at ledger-period ends cash above the '
                                'minimum repays drawn revolvers (if the contract repays from '
                                'excess cash)',
    'replacement_timing': 'a replacement facility created at a maturity has the dated terms of the '
                          'facility it replaces (day count, frequencies, roll, reset convention and '
                          'look-back), anchored on its own maturity date',
    'tax_settlement_timing': 'FYE-1: a completed fiscal year\'s tax is determined from actual '
                             'financing deductions accrued through the fiscal year\'s last day '
                             'and settled on the first calendar day after it; a tax that falls '
                             'due on or after the horizon end is disclosed as a finalized '
                             'liability, not paid and not a default',
}
THIRTY_360 = ('30E/360_ISDA', '30/360_BOND_BASIS')
PAYMENT_CLASSES = ('tax', 'interest', 'scheduled', 'maturity', 'sweep', 'revolver_repay')


class DatedExecutionRefusal(TimingRefusal):
    """A contract, convention or event cannot be executed faithfully (fail closed)."""


class NotYetFixedRefusal(DatedExecutionRefusal):
    """An event needs interest whose reference rate is not yet observed (TD12)."""


class RefinancingInputRefusal(DatedExecutionRefusal):
    """Refinancing capacity needs a released LTM measure that does not exist (TD26)."""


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
    lookback_days: int
    interest_terms: tuple            # (frequency, roll, first_stub, final_stub) for inheritance
    amortization: tuple              # ((date, period_start), ...) instalment dates < maturity
    amortization_frequency: int
    pik_dates: tuple                 # capitalization dates (< maturity)
    fee_dates: tuple                 # fee period boundaries (revolvers with a fee)
    fee_terms: tuple                 # (frequency, roll, first_stub, final_stub) or ()


def _schedule(fid, fund, mat, dc, ip, reset_conv, lookback, amort=(), afreq=0, pik=(), fee=None):
    """ip / fee: (frequency, roll, first_stub, final_stub, dates or None)."""
    idates = tuple(schedule_dates(fund, mat, ip[0], anchor=mat, roll=ip[1], first_stub=ip[2],
                                  final_stub=ip[3])) if ip[4] is None else tuple(ip[4])
    look = _dt.timedelta(days=lookback)
    obs = tuple((s - look) if reset_conv == 'in_advance' else (e - look)
                for s, e in zip(idates, idates[1:]))
    fdates = ()
    if fee is not None:
        fdates = tuple(schedule_dates(fund, mat, fee[0], anchor=mat, roll=fee[1], first_stub=fee[2],
                                      final_stub=fee[3])) if fee[4] is None else tuple(fee[4])
    return FacilitySchedule(fid, dc, fund, mat, idates, obs, reset_conv, lookback,
                            tuple(ip[:4]), tuple(amort), afreq, tuple(pik), fdates,
                            tuple(fee[:4]) if fee is not None else ())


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
        accepted = {k: v['value'] for k, v in conv.items()}
        eo = res.get('/event_order', (None,))[0]
        if eo is None:
            if accepted.get('phase_order') != 'V065-P0-P9':
                refusals.append('the contract states no event order: accept the P0-P9 phase '
                                'order explicitly (execution convention "phase_order")')
        elif list(eo) != list(EVENT_PHASES):
            refusals.append('a contract event order other than P0-P9 is not supported (its data '
                            'dependencies are not verified); refused')
        if phase_map == 'default' and \
                accepted.get('tax_settlement_timing') != 'first_day_after_fiscal_year_end':
            refusals.append('the contract does not state when a fiscal year\'s tax is paid: '
                            'accept the settlement on the first day after the fiscal year '
                            '(execution convention "tax_settlement_timing", FYE-1)')
        if any(f.type == REVOLVER for f in structure.facilities) and \
                accepted.get('revolver_cash_management') != \
                'restore_minimum_and_repay_at_ledger_period_ends':
            refusals.append('revolver draw and repayment timing is not stated by the contract: '
                            'accept the minimum-cash policy (execution convention '
                            '"revolver_cash_management", TD27)')
        sweep = None
        if structure.sweep_method != SWEEP_NONE and structure.sweep_pct > 0:
            sf = res['/cash_sweep/measurement_frequency_months'][0]
            lag = res['/cash_sweep/payment_lag_days'][0]
            if lag < 1:
                refusals.append('cash sweep payment lag 0: the measured period includes the '
                                'measurement date, which is complete only at the end of that day; '
                                'a same-day sweep would read an incomplete measurement (refused, '
                                'TD28)')
            sweep = (sf, lag)
        schedules, needs_segment = [], []
        fye = time_grid.fiscal_year_end_month
        fy_starts = [fiscal_year_period(fy, fye).start for fy in fiscal_years]
        ledger_ends = set(grid_boundaries(time_grid.closing, time_grid.horizon_end,
                                          time_grid.ledger_period_months, fye))
        for f in structure.facilities:
            p = f'/facilities/{f.id}'
            val = {k: v[0] for k, v in res.items() if k.startswith(p + '/')}
            fund, mat = parse_date(val[f'{p}/funding_date']), parse_date(val[f'{p}/maturity_date'])
            dc = val[f'{p}/day_count']

            def terms(blk):
                return tuple(val[f'{p}/{blk}/{k}'] for k in
                             ('frequency_months', 'roll', 'first_stub', 'final_stub'))

            def sched(blk):
                return tuple(schedule_dates(fund, mat, val[f'{p}/{blk}/frequency_months'],
                                            anchor=val[f'{p}/{blk}/anchor'],
                                            roll=val[f'{p}/{blk}/roll'],
                                            first_stub=val[f'{p}/{blk}/first_stub'],
                                            final_stub=val[f'{p}/{blk}/final_stub']))
            idates = sched('interest_payment')
            conv_r = val[f'{p}/rate_reset/convention']
            look = val[f'{p}/rate_reset/lookback_days']
            amort, afreq = (), 0
            if f.type != REVOLVER and any(x > 0 for x in f.amortization_pct):
                if accepted.get('amortization_instalments') != 'equal_per_regular_period':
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
                amort = tuple((e, s) for s, e in zip(ad, ad[1:]) if e <= mat)
            pik = ()
            if f.pik_rate > 0:
                rule = val[f'{p}/pik_capitalization/rule']
                pdates = idates if rule == 'interest_payment_dates' else sched(
                    'pik_capitalization/schedule')
                pik = tuple(d for d in pdates[1:] if d < mat)
            fee = None
            if f.type == REVOLVER and f.commitment_fee > 0:
                fee = terms('fee_payment') + (sched('fee_payment'),)
            s = _schedule(f.id, fund, mat, dc, terms('interest_payment') + (idates,), conv_r, look,
                          amort, afreq, pik, fee)
            if s.observations and s.observations[0] < time_grid.closing:
                refusals.append(f'{f.id}: the first reference observation ({s.observations[0]}) '
                                'precedes closing; pre-closing reference observations have no '
                                'approved history source (TD12) - refused')
            if dc in THIRTY_360:
                material = set(fy_starts) | {d for d, _ in amort} | set(pik)
                if f.type == REVOLVER:
                    material |= ledger_ends
                if any(a < x < b for a, b in zip(idates, idates[1:]) for x in material) or \
                        any(a < x < b for a, b in zip(s.fee_dates, s.fee_dates[1:])
                            for x in material):
                    needs_segment.append(f.id)
            schedules.append(s)
        if needs_segment and accepted.get('segment_allocation_30_360') != \
                'cumulative_from_period_start':
            refusals.append(f'{", ".join(needs_segment)}: 30/360 periods are split at balance '
                            'changes or fiscal-year boundaries; accept the segment allocation '
                            'convention "segment_allocation_30_360" (TD14)')
        if phase_map == 'legacy_annual':
            refusals += _legacy_map_problems(time_grid, schedules, sweep)
        if refusals:
            raise DatedExecutionRefusal(refusals)
        conventions = list(assessment.conventions_in_force) + [
            f'{k} = {v["value"]!r}: {CONVENTION_TEXT[k]} (accepted by {v["accepted_by"]}: '
            f'{v["reason"]})' for k, v in sorted(conv.items())]
        if phase_map == 'legacy_annual':
            conventions.append('VALIDATION CONFIGURATION: legacy annual phase map (taxes and the '
                               'annual debt service settled on the first day after each fiscal '
                               'year, legacy order, legacy refinancing semantics)')
        scope = evaluation_scope(notes, deps)
        timing_values = {k: v[0] for k, v in res.items() if not isinstance(v[0], (dict, list))}
        values = dict(
            _financing=canonical(financing), _schedules=tuple(schedules), phase_map=phase_map,
            _timing_values=readonly(timing_values), _pre_history=canonical(timing.pre_history),
            _accepted=readonly(accepted), sweep_timing=sweep,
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

    def accepts(self, name):
        return name in self._accepted


def _legacy_map_problems(time_grid, schedules, sweep):
    out = []
    fye = time_grid.fiscal_year_end_month
    first = fiscal_year_period(fiscal_year_label(time_grid.closing, fye), fye)
    starts = {fiscal_year_period(fy, fye).start for fy in range(first.end.year - 1,
                                                                first.end.year + 200)}
    if time_grid.ledger_period_months != 12:
        out.append('legacy_annual map needs an annual ledger')
    if time_grid.closing != first.start:
        out.append('legacy_annual map needs closing on a fiscal-year start')
    if time_grid.horizon_end - _dt.timedelta(days=1) not in starts:
        out.append('legacy_annual map needs horizon_end one day after a fiscal-year boundary')
    for s in schedules:
        if s.day_count not in THIRTY_360:
            out.append(f'{s.id}: legacy_annual map needs a 30/360 day count (full year = 1)')
        if any(d not in starts for d in s.interest_dates + s.fee_dates) or \
                s.reset_convention != 'in_advance' or s.lookback_days != 0:
            out.append(f'{s.id}: legacy_annual map needs annual interest and fee periods on '
                       'fiscal-year starts, reset in advance without look-back')
        if any(d not in starts for d, _ in s.amortization):
            out.append(f'{s.id}: legacy_annual map needs annual amortization on fiscal-year starts')
    if sweep is not None and sweep != (12, 1):
        out.append('legacy_annual map needs annual sweep measurement paid the next day')
    return out


# ------------------------------------------------------------------ state
@dataclass
class FacilityState:
    id: str
    terms: object
    schedule: FacilitySchedule
    principal: float = 0.0
    commitment: float = 0.0
    accrued_pik: float = 0.0
    fee_accrued: float = 0.0
    accrued_from: _dt.date = None
    period_index: int = 0
    fee_index: int = 0
    segments: list = field(default_factory=list)    # open period: (start, end, balance, frac, fy)
    booked: dict = field(default_factory=dict)      # fiscal year -> deductions booked
    active: bool = False
    closed: bool = False
    days_accrued: int = 0
    lender_entry: _dt.date = None
    lender_exit: _dt.date = None
    totals: dict = field(default_factory=lambda: dict(
        funded=0.0, draws=0.0, cash_interest_due=0.0, cash_interest_paid=0.0, fees_due=0.0,
        fees_paid=0.0, pik_accrued=0.0, pik_capitalized=0.0, principal_paid=0.0,
        scheduled_paid=0.0, maturity_paid=0.0, refinanced=0.0, sweep_paid=0.0,
        revolver_repaid=0.0))

    @property
    def is_revolver(self):
        return self.terms.type == REVOLVER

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
    tax_used: dict = field(default_factory=dict)
    tax_years: dict = field(default_factory=dict)
    deficit_episode: dict = None
    deficits: list = field(default_factory=list)
    default: dict = None
    sweep_measured: dict = field(default_factory=dict)   # payment date -> (ECF, measurement)
    last_sweep_measure: _dt.date = None
    remedy_usage: dict = field(default_factory=new_usage)
    arrears: list = field(default_factory=list)   # late interest and fees within grace, oldest first

    def clone(self):
        c = copy.copy(self)
        c.remedy_usage = dict(self.remedy_usage)
        c.arrears = [dict(a) for a in self.arrears]
        c.facilities = [f.clone() for f in self.facilities]
        c.tax_used = dict(self.tax_used)
        c.tax_years = dict(self.tax_years)
        c.deficit_episode = dict(self.deficit_episode) if self.deficit_episode else None
        c.deficits = list(self.deficits)
        c.sweep_measured = dict(self.sweep_measured)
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
            object.__setattr__(self, k, _freeze(v))
        for k in self._FIELDS:
            _require_finite(getattr(self, k), k)
        object.__setattr__(self, 'fingerprint', fingerprint(self._payload()))

    _FIELDS = ('status', 'default', 'events', 'ledger', 'snapshots', 'tax_years',
               'tax_settlements', 'horizon_tax_provision', 'finalized_tax_liabilities',
               'deficits', 'ordering', 'closing_state', 'conventions_in_force',
               'evaluation_scope')

    def _payload(self):
        out = dict(basis=_jsonable(self.basis))
        out.update({k: _jsonable(getattr(self, k)) for k in self._FIELDS})
        return out

    def verify(self):
        """Re-derive the fingerprint from every financially material field; consumers call
        this before relying on a result."""
        if fingerprint(self._payload()) != self.fingerprint:
            raise IdentityMismatchError('dated result does not match its fingerprint')
        return self

    def __setattr__(self, name, value):
        raise AttributeError('DatedResult is immutable')

    def __delattr__(self, name):
        raise AttributeError('DatedResult is immutable')

    def released_snapshot(self, as_of):
        """Latest snapshot released on or before `as_of` (released at P0 of its
        availability date), or None. Never returns an unreleased snapshot."""
        ok = [s for s in self.snapshots if s.availability_date <= as_of]
        return max(ok, key=lambda s: s.measurement_date) if ok else None

    def events_of(self, kind, facility=None):
        return [e for e in self.events if e['kind'] == kind
                and (facility is None or e['facility'] == facility)]

    def total(self, kind, facility=None):
        return sum(e['amount'] for e in self.events_of(kind, facility))

    def lender_cash_flows(self):
        """Sparse dated lender ledger: (date, facility, kind, amount); funding negative."""
        out = []
        for e in self.events:
            if e.get('lender_amount'):
                sign = -1.0 if e['kind'] in ('funding', 'revolver_draw', 'replacement_funding') \
                    else 1.0
                out.append((e['date'], e['facility'], e['kind'], sign * e['lender_amount']))
        return out


def _jsonable(x):
    t = type(x)                       # exact-type fast paths; identical output to the general rules
    if t is float:
        return repr(x)
    if t is str or t is int or t is bool or x is None:
        return x
    if t is dict or t is MappingProxyType:
        return {str(k): _jsonable(v) for k, v in sorted(x.items(), key=lambda kv: str(kv[0]))}
    if t is tuple or t is list:
        return [_jsonable(v) for v in x]
    if t is _dt.date:
        return x.isoformat()
    if _dc.is_dataclass(x) and not isinstance(x, type):
        return _jsonable(_dc.asdict(x))
    if isinstance(x, Mapping):
        return {str(k): _jsonable(v) for k, v in sorted(x.items(), key=lambda kv: str(kv[0]))}
    if isinstance(x, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in x]
    if isinstance(x, _dt.date):
        return x.isoformat()
    if isinstance(x, float):
        return repr(x)
    if x is None or isinstance(x, (bool, int, str)):
        return x
    return repr(x)


def _freeze(x):
    """Deep read-only copy: mappings become read-only views, sequences tuples (TII-R01)."""
    if isinstance(x, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in x.items()})
    if isinstance(x, (list, tuple)):
        return tuple(_freeze(v) for v in x)
    return x


def _require_finite(x, where, key=None):
    t = type(x)
    if t is float:
        if not math.isfinite(x):
            raise DatedExecutionRefusal([f'non-finite value {x!r} in {where}'
                                         f'{"" if key is None else "." + str(key)}: refused'])
        return
    if t is str or t is int or t is bool or x is None or t is _dt.date:
        return
    if t is dict or t is MappingProxyType:
        for k, v in x.items():
            _require_finite(v, where, k)
        return
    if t is tuple or t is list:
        for v in x:
            _require_finite(v, where, key)
        return
    if _dc.is_dataclass(x) and not isinstance(x, type):
        x = _dc.asdict(x)
    if isinstance(x, float) and not math.isfinite(x):
        raise DatedExecutionRefusal([f'non-finite value {x!r} in {where}: refused'])
    if isinstance(x, Mapping):
        for k, v in x.items():
            _require_finite(v, where, k)
    elif isinstance(x, (list, tuple)):
        for v in x:
            _require_finite(v, where, key)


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
        self.remedies = self.structure.default_remedies
        if self.remedies and self.legacy:
            raise DatedExecutionRefusal(['default remedies are not executed under the '
                                         'legacy_annual validation map'])
        self.policy = contract.accepts('revolver_cash_management')
        self.tax_dates = {}
        for fy, per in self.fy_period.items():
            if per.end <= time_grid.horizon_end:
                if per.end < time_grid.horizon_end:     # due on the first day after the year
                    self.tax_dates[per.end] = fy
        tv = contract._timing_values
        rep_m = tv['/reporting/measurement_frequency_months']
        self.lag = _dt.timedelta(days=tv['/reporting/lag_days'])
        span = (time_grid.closing, time_grid.horizon_end)
        self.measure_dates = {d for d in _period_end_dates(time_grid, rep_m)
                              if span[0] <= d < span[1]}
        self.ledger_ends = set(grid_boundaries(time_grid.closing, time_grid.horizon_end,
                                               time_grid.ledger_period_months, self.fye))
        self.sweep_measures, self.sweep_pays = set(), {}
        if contract.sweep_timing:
            sf, slag = contract.sweep_timing
            for d in _period_end_dates(time_grid, sf):
                if span[0] <= d < span[1]:
                    self.sweep_measures.add(d)
                    pay = d + _dt.timedelta(days=slag)
                    if pay < span[1]:
                        self.sweep_pays[pay] = d
        self.events, self.snapshots, self.ledger, self.ordering = [], [], [], []
        self._ltm = None
        self.pending = set()
        self.measure_before = None

    # ------------------------------------------------------------ calendar
    @staticmethod
    def facility_dates(s):
        dates = set(s.interest_dates) | {d for d, _ in s.amortization} | set(s.pik_dates)
        dates |= set(s.fee_dates)
        dates.add(s.maturity)
        return dates

    def event_dates(self):
        g = self.grid
        dates = {g.closing}
        for s in self.c._schedules:
            dates |= self.facility_dates(s)
        dates |= {p.start for p in self.fy_period.values()}
        dates |= set(self.tax_dates) | self.ledger_ends | self.measure_dates
        dates |= self.sweep_measures | set(self.sweep_pays)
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

    def frac(self, fs, dates, k, start, end):
        s = fs.schedule
        ps = dates[k]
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
        segs = [x for x in fs.segments if fy is None or x[4] == fy]
        if not segs or all(b == 0 for _, _, b, _, _ in segs):
            return 0.0
        r = self.need_rate(fs, fs.period_index, as_of, why)
        return sum(b * float(f) * r for _, _, b, f, _ in segs)

    @staticmethod
    def live(st):
        return [f for f in st.facilities if f.active and not f.closed]

    @staticmethod
    def by_priority(facs):
        return sorted(facs, key=lambda f: (f.terms.repayment_priority, f.id))

    # ------------------------------------------------------------ accrual and recognition
    def accrue(self, st, d):
        for fs in self.live(st):
            if fs.accrued_from >= d:
                continue
            end = min(d, fs.schedule.maturity)
            start = fs.accrued_from
            if start < end:
                s = fs.schedule
                fy = fiscal_year_label(start, self.fye)
                f = self.frac(fs, s.interest_dates, fs.period_index, start, end)
                fs.segments.append((start, end, fs.principal, f, fy))
                pik = fs.principal * fs.terms.pik_rate * float(f)
                fs.accrued_pik += pik
                fs.totals['pik_accrued'] += pik
                fs.booked[fy] = fs.booked.get(fy, 0.0) + pik
                if s.fee_dates:
                    ff = self.frac(fs, s.fee_dates, fs.fee_index, start, end)
                    fee = max(0.0, fs.commitment - fs.principal) * fs.terms.commitment_fee * \
                        float(ff)
                    fs.fee_accrued += fee
                    fs.booked[fy] = fs.booked.get(fy, 0.0) + fee
                fs.days_accrued += (end - start).days
            fs.accrued_from = end

    def operating_between(self, start, end):
        flow = 0.0
        for m in self.alloc.months:
            a, b = max(m.owned.start, start), min(m.owned.end, end)
            if a < b:
                op = (m.value('ebitda') - m.value('other_operating_cash_costs')
                      - m.value('maintenance_capex') - m.value('growth_capex')
                      - m.value('working_capital_investment'))
                flow += op * (b - a).days / m.owned.days
        return flow

    def recognize(self, st, d):
        flow = 0.0
        if st.recognized_to < d:
            flow = self.operating_between(st.recognized_to, d)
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
    def tax_obligation(self, st, d, fy, ob):
        """FY tax fixed at P4 on D = the first day after the fiscal year (FYE-1): the deduction
        is the booked financing cost of the year plus the open accrual through the year's last
        day, all from balances that existed before D. Balance changes on D (draws, payments,
        sweeps, PIK capitalization) accrue from D and belong to the next year, so the tax
        cannot depend on its own funding and nothing after the year is read."""
        ded = 0.0
        for fs in st.facilities:
            if not fs.active:
                continue
            ded += fs.booked.get(fy, 0.0)
            ded += self.open_interest(fs, d, 'the fiscal-year tax determination', fy)
        st.tax_used[fy] = ded
        deductions = {y: st.tax_used.get(y, 0.0) for y in self.c.fiscal_years}
        result = compute_annual_taxes_verified(self.alloc, self.tax, deductions, self.grid)
        rec = next(y for y in result.years if y.fiscal_year == fy)
        st.tax_years[fy] = rec
        return rec.taxes_paid

    # ------------------------------------------------------------ obligations
    def close_periods(self, st, d):
        due = dict(interest={}, fees={}, basis={})
        for fs in self.live(st):
            s = fs.schedule
            if fs.period_index + 1 < len(s.interest_dates) and \
                    s.interest_dates[fs.period_index + 1] == d:
                amt = basis = 0.0                    # basis: balance x year fraction
                if any(b for _, _, b, _, _ in fs.segments):
                    r = self.need_rate(fs, fs.period_index, d, 'the interest payment')
                    for _, _, b, f, fy in fs.segments:
                        v = b * float(f) * r
                        amt += v
                        basis += b * float(f)
                        fs.booked[fy] = fs.booked.get(fy, 0.0) + v
                fs.segments = []
                fs.period_index += 1
                if amt > 0:
                    due['interest'][fs.id] = amt
                    due['basis'][fs.id] = basis
                    fs.totals['cash_interest_due'] += amt
                    self.ev(d, 'P3', 'interest_due', amt, fs.id)
            if s.fee_dates and fs.fee_index + 1 < len(s.fee_dates) and \
                    s.fee_dates[fs.fee_index + 1] == d:
                fs.fee_index += 1
                if fs.fee_accrued > 0:
                    due['fees'][fs.id] = fs.fee_accrued
                    fs.totals['fees_due'] += fs.fee_accrued
                    self.ev(d, 'P3', 'commitment_fee_due', fs.fee_accrued, fs.id)
                fs.fee_accrued = 0.0
        return due

    def amortization_due(self, fs, d, annual):
        s = fs.schedule
        for e, start in s.amortization:
            if e == d:
                fy = fiscal_year_label(e - _dt.timedelta(days=1), self.fye)
                pct = fs.terms.amortization_pct[self.c.fiscal_years.index(fy)]
                share = 1.0 if annual else s.amortization_frequency / 12
                return min(fs.principal, pct * fs.terms.opening_principal * share), start
        return 0.0, None

    def fix_obligations(self, st, d, due):
        ob = dict(tax=0.0, interest=dict(due['interest']), fees=dict(due['fees']), scheduled={},
                  maturity={}, pik={})
        if self.remedies:
            ob.update(basis=dict(due['basis']), new_interest=dict(due['interest']), late={})
            for a in st.arrears:                         # late amounts are payable now
                kind = a['kind']
                ob[kind][a['facility']] = ob[kind].get(a['facility'], 0.0) + a['amount']
        for fs in self.live(st):
            s = fs.schedule
            if d == s.maturity:
                if fs.accrued_pik:
                    fs.principal += fs.accrued_pik
                    fs.totals['pik_capitalized'] += fs.accrued_pik
                    self.ev(d, 'P4', 'pik_due_at_maturity', fs.accrued_pik, fs.id)
                    fs.accrued_pik = 0.0
                ob['maturity'][fs.id] = fs.principal
                self.ev(d, 'P4', 'maturity_due', fs.principal, fs.id)
                continue
            amt, start = self.amortization_due(fs, d, False)
            if amt > 0:
                ob['scheduled'][fs.id] = amt
                self.ev(d, 'P4', 'scheduled_principal_due', amt, fs.id, period_start=start)
            if d in s.pik_dates and fs.accrued_pik > 0:
                ob['pik'][fs.id] = fs.accrued_pik
        if d in self.tax_dates:
            fy = self.tax_dates[d]
            ob['tax'] = self.tax_obligation(st, d, fy, ob)
            self.ev(d, 'P4', 'tax_due', ob['tax'], fiscal_year=fy)
        return ob

    @staticmethod
    def mandatory_total(ob):
        return ob['tax'] + sum(ob['interest'].values()) + sum(ob['fees'].values()) + \
            sum(ob['scheduled'].values())

    @staticmethod
    def mandatory_unpaid(ob, paid):
        gap = ob['tax'] - paid['tax']
        for k in ('interest', 'fees', 'scheduled'):
            gap += sum(ob[k].values()) - sum(paid[k].values())
        return gap > TOLERANCE

    @staticmethod
    def maturity_unpaid(ob, paid):
        return sum(ob['maturity'].values()) - sum(paid['maturity'].values()) > TOLERANCE

    # ------------------------------------------------------------ funding sources
    def draw(self, st, d, amount, reason, allow_on_maturity=False):
        need, total = amount, 0.0
        for fs in self.by_priority(self.live(st)):
            if not fs.is_revolver or need <= TOLERANCE:
                continue
            if d > fs.schedule.maturity or (d == fs.schedule.maturity and not allow_on_maturity):
                continue
            x = min(need, max(0.0, fs.commitment - fs.principal))
            if x > TOLERANCE:
                fs.principal += x
                fs.totals['draws'] += x
                st.cash += x
                need -= x
                total += x
                self.ev(d, 'P5', 'revolver_draw', x, fs.id, reason=reason,
                        lender_amount=x * fs.terms.lender_share)
        return total

    def draws_for(self, st, d, ob, restore):
        """P5 revolver draws for the P4 obligations payable from cash and, under the
        accepted policy, to restore the minimum cash (TD27)."""
        mand = self.mandatory_total(ob)
        target = mand + (self.min_cash if restore and self.policy else 0.0)
        if target - st.cash > TOLERANCE:
            return self.draw(st, d, target - st.cash,
                             'obligations' if mand > 0 else 'minimum_cash_policy')
        return 0.0

    def refinancing_capacity_at(self, st, d, maturing):
        """Default map: last RELEASED LTM EBITDA and live debt (TD26). Legacy map: the
        fiscal year's EBITDA and rate (legacy semantics; validation only)."""
        rate = self.feed.rate_on(d - _dt.timedelta(days=1) if self.legacy else d)
        if self.market is None:
            raise DatedExecutionRefusal(['a maturity inside the horizon needs the scenario '
                                         'refinancing market assumptions'])
        if not self.market.available:
            return refinancing_capacity(0.0, rate, self.market), 'market_closed'
        if self.legacy:
            fy = fiscal_year_label(d - _dt.timedelta(days=1), self.fye)
            yr = next(y for y in self.alloc.years if y.fiscal_year == fy)
            return refinancing_capacity(yr.total('ebitda'), rate, self.market), 'legacy_full_year'
        released = [s for s in self.snapshots if s.availability_date <= d]
        snap = max(released, key=lambda s: s.measurement_date) if released else None
        if snap is None or snap.ltm_ebitda is None:
            why = snap.ltm_reason if snap else 'no snapshot released yet'
            raise RefinancingInputRefusal([
                f'refinancing capacity on {d} for {", ".join(f.id for f in maturing)} needs a '
                f'released LTM EBITDA; none is defined ({why}). Supply pre-closing history, a '
                'contract-stated value or an accepted analyst fallback; future EBITDA is never '
                'substituted (TD26)'])
        cap = refinancing_capacity(snap.ltm_ebitda, rate, self.market)
        cap['ltm_measurement_date'] = snap.measurement_date
        cap['ltm_ebitda'] = snap.ltm_ebitda
        return cap, snap.ltm_source

    # ------------------------------------------------------------ maturities
    def resolve_maturities(self, st, d, due):
        """Repay maturing facilities from replacement financing and cash above the minimum
        (the existing funding methods and shortfall treatments on dated inputs)."""
        fac = {f.id: f for f in st.facilities}
        maturing = [fac[k] for k in sorted(due)]
        total_due = sum(due.values())
        cap, source = self.refinancing_capacity_at(st, d, maturing)
        non_maturing = sum(f.principal for f in self.live(st) if f.id not in due)
        new_money = max(0.0, cap['total_capacity'] - non_maturing)
        legacy_states = {f.id: LegacyFacilityState(f.terms, f.principal, f.commitment)
                         for f in maturing}
        eligible = {}
        for f in maturing:
            ls = legacy_states[f.id]
            if can_be_replaced(ls, self.market):
                eligible[f.id] = min(due[f.id], replacement_commitment(ls)) if f.is_revolver \
                    else due[f.id]
            else:
                eligible[f.id] = 0.0
        refi_max = min(new_money, sum(eligible.values()))
        excess = max(0.0, st.cash - self.min_cash)
        cash_needed = total_due - refi_max
        gap = max(0.0, cash_needed - excess)
        gap = 0.0 if gap <= TOLERANCE else gap
        if gap > 0 and self.remedies:
            debt = sum(f.principal for f in self.live(st))
            why = extension_problem(self.remedies, st.remedy_usage, debt, self.released_ltm(d))
            if why is None:
                self.extend(st, d, maturing)
                return None, 0.0
            self.ev(d, 'P5', 'remedy_unavailable', gap,
                    reasons=(f'{LABELS["maturity_extension"]}: {why}',))
        if gap > 0 and not self.legacy:
            avail = [f.id for f in self.live(st) if f.is_revolver and f.id not in due
                     and d < f.schedule.maturity and f.commitment - f.principal > TOLERANCE]
            if avail:
                raise DatedExecutionRefusal([
                    f'maturity on {d} leaves a funding gap of {gap!r} while undrawn availability '
                    f'exists on {", ".join(avail)}: whether a revolver draw may fund maturity '
                    'principal is not approved (TD27 draws are for cash obligations and the '
                    'minimum-cash policy), so the interaction is refused rather than assumed '
                    'or ignored'])
        self.ev(d, 'P5', 'refinancing_capacity', cap['total_capacity'], None, source=source,
                new_money=new_money, gap=gap, ltm_measurement=cap.get('ltm_measurement_date'),
                ltm_ebitda=cap.get('ltm_ebitda'))
        if gap > 0 and self.structure.shortfall_treatment != SHORTFALL_PARTIAL_CLOSING:
            return {k: (0.0, 0.0) for k in due}, gap
        if gap > 0:
            cash_use = excess
        elif self.structure.maturity_funding_method == FUND_CASH_FIRST:
            cash_use = min(excess, total_due)
        elif self.structure.maturity_funding_method == FUND_SPECIFIED_CASH:
            fy = fiscal_year_label(d - _dt.timedelta(days=1) if self.legacy else d, self.fye)
            contribution = self.structure.cash_contribution[self.c.fiscal_years.index(fy)]
            cash_use = min(excess, total_due, max(cash_needed, contribution))
        else:
            cash_use = cash_needed
        cash_use = max(0.0, cash_use)
        prio = {k: fac[k].terms.repayment_priority for k in due}
        keys = sorted(due, key=lambda k: (prio[k], k))
        cash_inel = allocate(cash_use, [(k, prio[k], due[k] - eligible[k]) for k in keys])
        cash_el = allocate(cash_use - sum(cash_inel.values()),
                           [(k, prio[k], eligible[k]) for k in keys])
        refi = allocate(min(refi_max, total_due - cash_use),
                        [(k, prio[k], eligible[k] - cash_el[k]) for k in keys])
        out = {}
        for k in keys:
            f = fac[k]
            c, r = cash_inel[k] + cash_el[k], refi[k]
            st.cash -= c
            f.principal -= c + r
            f.totals['principal_paid'] += c + r
            f.totals['maturity_paid'] += c
            f.totals['refinanced'] += r
            if c:
                self.ev(d, 'P6', 'maturity_principal_paid', c, k,
                        lender_amount=c * f.terms.lender_share)
            if r:
                self.ev(d, 'P6', 'maturity_refinanced', r, k,
                        lender_amount=r * f.terms.lender_share)
            ls = legacy_states[k]
            renew = f.is_revolver and can_be_replaced(ls, self.market) and gap == 0
            if r > 0 or renew:
                self.create_replacement(st, d, f, ls, r)
            if abs(f.principal) <= TOLERANCE:
                f.principal, f.closed, f.commitment = 0.0, True, 0.0
                f.lender_exit = d if f.terms.lender_share > 0 else None
                self.ev(d, 'P6', 'facility_closed', 0.0, k, lender_exit=f.lender_exit)
            out[k] = (c, r)
        return out, gap

    # ------------------------------------------------------------ default remedies (RMD-1)
    def released_ltm(self, d):
        ok = [s for s in self.snapshots if s.availability_date <= d]
        return max(ok, key=lambda s: s.measurement_date).ltm_ebitda if ok else None

    def apply_remedies(self, st, d, ob):
        """Cover a payment shortfall that remains after the revolver draws, or change nothing."""
        need = self.mandatory_total(ob) - max(0.0, st.cash)
        if need <= TOLERANCE:
            return
        loans = {f.id: f for f in self.live(st) if not f.is_revolver}
        plan = shortfall_plan(
            self.remedies, st.remedy_usage, need,
            {k: (v, loans[k].terms.repayment_priority, loans[k].schedule.interest_terms[0])
             for k, v in ob['new_interest'].items() if k in loans},
            {k: (v, loans[k].terms.repayment_priority, loans[k].schedule.amortization_frequency)
             for k, v in ob['scheduled'].items() if k in loans},
            sum(f.principal for f in self.live(st)), self.released_ltm(d), -st.cash)
        if plan['reasons']:
            self.ev(d, 'P5', 'remedy_unavailable', need, reasons=tuple(plan['reasons']))
        if not plan['covered']:
            return
        use(st.remedy_usage, plan)
        for k, x in sorted(plan['pik'].items()):
            premium = x / ob['new_interest'][k] * ob['basis'][k] * \
                self.remedies['pik_toggle']['premium']
            ob['interest'][k] -= x
            self.capitalize_charge(loans[k], x + premium)
            self.ev(d, 'P5', 'interest_paid_in_kind', x, k, premium=premium)
        for k, x in sorted(plan['deferred'].items()):
            fee = x * self.remedies['principal_deferral']['fee_pct']
            ob['scheduled'][k] -= x
            self.capitalize_charge(loans[k], fee)
            self.ev(d, 'P5', 'scheduled_principal_deferred', x, k, fee=fee)
        if plan['equity']:
            st.cash += plan['equity']
            self.ev(d, 'P5', 'equity_contribution', plan['equity'])

    @staticmethod
    def capitalize_charge(fs, amount):
        fs.principal += amount
        fs.totals['pik_capitalized'] += amount

    def extend(self, st, d, maturing):
        """Extend every maturing facility: no cash moves, the fee is added to principal, interest
        dates continue with the facility's own conventions, no scheduled principal."""
        terms = self.remedies['maturity_extension']
        st.remedy_usage['extensions'] += 1
        for f in maturing:
            s = f.schedule
            expected = (s.maturity - s.funding).days
            if f.days_accrued != expected or f.segments:
                raise DatedExecutionRefusal([f'{f.id}: interest is not settled to {d}; the '
                                             'extension is refused'])
            amount, fee = f.principal, f.principal * terms['fee_pct']
            mat = add_months(d, 12 * terms['years'], 'eom' if is_month_end(d) else 'same_day')
            ip, ft = s.interest_terms, s.fee_terms

            def stub(x):
                return 'short' if x == 'none' else x
            try:
                new = _schedule(f.id, d, mat, s.day_count, (ip[0], ip[1], stub(ip[2]), ip[3], None),
                                s.reset_convention, s.lookback_days,
                                fee=(ft[0], ft[1], stub(ft[2]), ft[3], None) if ft else None)
            except Exception as e:                                # noqa: BLE001
                raise DatedExecutionRefusal([f'extension schedule for {f.id} cannot be '
                                             f'generated: {e}']) from None
            if f.terms.pik_rate > 0:                       # PIK is capitalized on interest dates
                new = _dc.replace(new, pik_dates=tuple(x for x in new.interest_dates[1:] if x < mat))
            f.schedule = new
            f.terms = extended_terms(f.terms, terms, f.terms.maturity_year + terms['years'])
            f.period_index = f.fee_index = f.days_accrued = 0
            f.accrued_from = d
            self.capitalize_charge(f, fee)
            if f.is_revolver:                    # the capitalized fee never exceeds the commitment
                f.commitment = max(f.commitment, f.principal)
            self.ev(d, 'P6', 'maturity_extended', amount, f.id, fee=fee, maturity=mat)
            for x in self.facility_dates(new):
                if d < x < self.grid.horizon_end:
                    self.pending.add(x)

    def start_grace(self, st, d, ob, paid):
        """Late interest and fees within the grace period, oldest first. Returns the amounts that
        are not yet a default: {(class, facility): amount}."""
        days = (self.remedies.get('payment_grace') or {}).get('days')
        before, st.arrears = st.arrears, []
        if not days:
            return {}
        out = {}
        for kind in ('interest', 'fees'):
            for k, due in ob[kind].items():
                left = due - paid[kind].get(k, 0.0)
                old = [a for a in before if (a['kind'], a['facility']) == (kind, k)]
                if left <= TOLERANCE:
                    if old:
                        self.ev(d, 'P8', 'grace_cured', sum(a['amount'] for a in old), k,
                                obligation=kind)
                    continue
                # the oldest amounts are paid first, so what is left is the newest part
                items = [dict(a) for a in old]
                fresh = due - sum(a['amount'] for a in old)
                if fresh > TOLERANCE:
                    items.append(dict(kind=kind, facility=k, amount=fresh, missed=d,
                                      last_day=d + _dt.timedelta(days=days)))
                keep = []
                for a in reversed(items):
                    x = min(left, a['amount'])
                    if x > TOLERANCE:
                        keep.insert(0, dict(a, amount=x))
                        left -= x
                for a in keep:
                    if a['missed'] == d:
                        self.ev(d, 'P8', 'grace_started', a['amount'], k, obligation=kind,
                                last_day=a['last_day'])
                        if a['last_day'] < self.grid.horizon_end:
                            self.pending.add(a['last_day'])
                    if d < a['last_day']:
                        st.arrears.append(a)
                        out[(kind, k)] = out.get((kind, k), 0.0) + a['amount']
        return out

    def create_replacement(self, st, d, f, legacy_state, funded):
        if not self.c.accepts('replacement_timing'):
            raise DatedExecutionRefusal([
                f'{f.id} is refinanced on {d}, but the replacement facility\'s dated terms are not '
                'stated: accept the convention "replacement_timing" (inherit from the replaced '
                'facility)'])
        fy = fiscal_year_label(d - _dt.timedelta(days=1) if self.legacy else d, self.fye)
        year = self.c.fiscal_years.index(fy) + 1
        new = make_replacement(legacy_state, year, funded, self.market, len(self.c.fiscal_years))
        terms = new.terms
        term_years = terms.maturity_year - year
        old = f.schedule
        mat = add_months(d, 12 * term_years, 'eom' if is_month_end(d) else 'same_day')
        ip = old.interest_terms
        fee = None
        if f.is_revolver and terms.commitment_fee > 0:
            if not old.fee_terms:
                raise DatedExecutionRefusal([f'replacement revolver for {f.id} has a commitment '
                                             'fee but the replaced facility has no fee schedule'])
            ft = old.fee_terms
            fee = (ft[0], ft[1], 'short' if ft[2] == 'none' else ft[2], ft[3], None)
        try:
            s = _schedule(terms.id, d, mat, old.day_count,
                          (ip[0], ip[1], 'short' if ip[2] == 'none' else ip[2], ip[3], None),
                          old.reset_convention, old.lookback_days, fee=fee)
        except Exception as e:                                    # noqa: BLE001
            raise DatedExecutionRefusal([f'replacement schedule for {f.id} cannot be generated: '
                                         f'{e}']) from None
        nf = FacilityState(terms.id, terms, s, principal=funded,
                           commitment=new.commitment if f.is_revolver else 0.0, accrued_from=d,
                           active=True, lender_entry=d if terms.lender_share > 0 else None)
        nf.totals['funded'] = funded
        st.facilities.append(nf)
        self.ev(d, 'P5', 'replacement_funding', funded, terms.id, replaces=f.id, maturity=mat,
                lender_amount=funded * terms.lender_share,
                lender_entry=nf.lender_entry)
        for x in self.facility_dates(s):
            if d < x < self.grid.horizon_end:
                self.pending.add(x)

    # ------------------------------------------------------------ payments
    def pay_class(self, st, d, cls, ob, paid):
        fac = {f.id: f for f in st.facilities}
        if cls == 'tax':
            amt = min(max(0.0, st.cash), ob['tax'])
            paid['tax'] = amt
            st.cash -= amt
            st.taxes_paid += amt
            if ob['tax'] > 0:
                self.ev(d, 'P6', 'tax_paid', amt)
        elif cls == 'interest':
            owed = {(k, 'interest'): v for k, v in ob['interest'].items()}
            owed.update({(k, 'fee'): v for k, v in ob['fees'].items()})
            claims = [(key, fac[key[0]].terms.repayment_priority, v) for key, v in
                      sorted(owed.items(),
                             key=lambda kv: (fac[kv[0][0]].terms.repayment_priority, kv[0]))]
            got = allocate(max(0.0, st.cash), claims)
            for (k, kind), v in sorted(got.items()):
                f = fac[k]
                st.cash -= v
                if kind == 'interest':
                    paid['interest'][k] = v
                    f.totals['cash_interest_paid'] += v
                    self.ev(d, 'P6', 'interest_paid', v, k, lender_amount=v * f.terms.lender_share)
                else:
                    paid['fees'][k] = v
                    f.totals['fees_paid'] += v
                    self.ev(d, 'P6', 'commitment_fee_paid', v, k,
                            lender_amount=v * f.terms.lender_share)
        elif cls == 'scheduled':
            claims = [(k, fac[k].terms.repayment_priority, v) for k, v in
                      sorted(ob['scheduled'].items(),
                             key=lambda kv: (fac[kv[0]].terms.repayment_priority, kv[0]))]
            got = allocate(max(0.0, st.cash), claims)
            for k, v in sorted(got.items()):
                f = fac[k]
                paid['scheduled'][k] = v
                st.cash -= v
                f.principal -= v
                f.totals['principal_paid'] += v
                f.totals['scheduled_paid'] += v
                self.ev(d, 'P6', 'scheduled_principal_paid', v, k,
                        lender_amount=v * f.terms.lender_share)
        elif cls == 'maturity' and ob['maturity']:
            if self.mandatory_unpaid(ob, paid):
                return                         # unpaid mandatory obligations come first
            got, gap = self.resolve_maturities(st, d, ob['maturity'])
            if got is None:                              # extended (RMD-1): nothing is due now
                ob['maturity'] = {}
                return
            for k, (c, r) in got.items():
                paid['maturity'][k] = c + r
            paid['maturity_gap'] = gap
        elif cls == 'sweep' and d in self.sweep_pays:
            self.pay_sweep(st, d, ob, paid)
        elif cls == 'revolver_repay' and d in self.ledger_ends:
            self.repay_revolvers(st, d, ob, paid)

    def repay_revolvers(self, st, d, ob, paid):
        if not (self.structure.repay_revolver_from_excess_cash and self.policy):
            return
        if self.mandatory_unpaid(ob, paid) or self.maturity_unpaid(ob, paid) or \
                st.cash < self.min_cash - TOLERANCE:
            return                       # no discretionary paydown after an unpaid maturity
        excess = max(0.0, st.cash - self.min_cash)
        revs = [f for f in self.by_priority(self.live(st)) if f.is_revolver and f.principal > 0
                and f.id not in ob['maturity']]
        got = allocate(excess, [(f.id, f.terms.repayment_priority, f.principal) for f in revs])
        for f in revs:
            v = got.get(f.id, 0.0)
            if v > 0:
                f.principal -= v
                f.totals['principal_paid'] += v
                f.totals['revolver_repaid'] += v
                st.cash -= v
                self.ev(d, 'P6', 'revolver_repayment', v, f.id,
                        lender_amount=v * f.terms.lender_share)

    def pay_sweep(self, st, d, ob, paid):
        """Sweep on its contractual payment date from cash above the minimum (TD28). Under
        the existing approved basis it is capped at cash above the minimum, so a sweep is
        never an unpaid obligation and never a default trigger."""
        if self.mandatory_unpaid(ob, paid) or self.maturity_unpaid(ob, paid) or \
                st.cash < self.min_cash - TOLERANCE:
            self.ev(d, 'P6', 'sweep_skipped', 0.0, reason='unpaid mandatory or maturity '
                                                          'obligation, or cash below minimum')
            return
        excess = max(0.0, st.cash - self.min_cash)
        if self.structure.sweep_method == SWEEP_EXCESS_CASH_FLOW:
            ecf, measured = st.sweep_measured.get(d, (None, None))
            if ecf is None:
                raise DatedExecutionRefusal([f'sweep on {d}: no measurement recorded'])
            target = self.structure.sweep_pct * max(0.0, ecf)
        else:
            target, measured = self.structure.sweep_pct * excess, d
        elig = [f for f in self.by_priority(self.live(st)) if f.terms.sweep_eligible
                and f.principal > 0 and f.id not in ob['maturity']]
        got = allocate(min(target, excess), [(f.id, f.terms.repayment_priority, f.principal)
                                             for f in elig])
        kind = 'mandatory_prepayment' if self.structure.sweep_method == SWEEP_EXCESS_CASH_FLOW \
            else 'voluntary_prepayment'
        for f in elig:
            v = got.get(f.id, 0.0)
            if v > 0:
                f.principal -= v
                f.totals['principal_paid'] += v
                f.totals['sweep_paid'] += v
                st.cash -= v
                self.ev(d, 'P6', 'sweep_paid', v, f.id, sweep_kind=kind, measured=measured,
                        target=target, lender_amount=v * f.terms.lender_share)

    def capitalize(self, st, d, ob):
        for fs in st.facilities:
            if fs.id in ob['pik'] and not fs.closed:
                fs.principal += ob['pik'][fs.id]
                fs.totals['pik_capitalized'] += ob['pik'][fs.id]
                fs.accrued_pik -= ob['pik'][fs.id]
                self.ev(d, 'P7', 'pik_capitalized', ob['pik'][fs.id], fs.id)

    # ------------------------------------------------------------ defaults and snapshots
    def default_check(self, st, d, ob, paid):
        unpaid = []
        if ob['tax'] - paid['tax'] > TOLERANCE:
            unpaid.append(('tax', None, ob['tax'] - paid['tax']))
        fac = {f.id: f for f in st.facilities}

        def order(k):
            return (fac[k].terms.repayment_priority, k)
        for cls in ('interest', 'fees', 'scheduled', 'maturity'):
            for k in sorted(ob[cls], key=order):
                gap = ob[cls][k] - paid[cls].get(k, 0.0)
                if gap > TOLERANCE:
                    unpaid.append((cls, k, gap))
        within_grace = self.start_grace(st, d, ob, paid) if self.remedies else {}
        triggers = [u for u in unpaid if u[2] - within_grace.get(u[:2], 0.0) > TOLERANCE]
        if not triggers:
            if -TOLERANCE <= st.cash < self.min_cash - TOLERANCE:
                self.ev(d, 'P8', 'liquidity_warning', self.min_cash - st.cash)
            return
        mandatory = [u for u in triggers if u[0] != 'maturity']
        kind = 'payment_default' if mandatory else 'maturity_default'
        first = (mandatory or triggers)[0]
        facs = {}
        for f in self.live(st):
            facs[f.id] = dict(
                principal=f.principal, accrued_pik=f.accrued_pik, accrued_fees=f.fee_accrued,
                accrued_cash_interest=self.open_interest(f, d, 'the default record'),
                unpaid_interest=ob['interest'].get(f.id, 0.0) - paid['interest'].get(f.id, 0.0),
                unpaid_fees=ob['fees'].get(f.id, 0.0) - paid['fees'].get(f.id, 0.0),
                lender_share=f.terms.lender_share, lender_entry=f.lender_entry)
        st.default = dict(date=d, type=kind, fiscal_year=fiscal_year_label(d, self.fye),
                          first_missed_obligation=dict(kind=first[0], facility=first[1],
                                                       amount=first[2]),
                          unpaid=[dict(kind=c, facility=k, amount=a) for c, k, a in unpaid],
                          maturity_gap=paid.get('maturity_gap'), cash_after=st.cash,
                          facilities=facs,
                          note='no-grace missed-payment proxy (TD19); not a legal event of '
                               'default, no acceleration implied')
        self.ev(d, 'P8', kind, sum(a for _, _, a in unpaid), first[1], first_kind=first[0])

    def ltm_inputs(self):
        """Read-only inputs of the LTM measure, built once per run (immutable per run)."""
        if self._ltm is None:
            self._ltm = dict(history=tuple(observations(self.grid.history)),
                             post_closing=tuple(self.alloc.series('ebitda')),
                             contract_stated=tuple(self.c.pre_history),
                             fallbacks=tuple(f for f in self.grid.history_fallbacks
                                             if f.get('accepted') is True))
        return self._ltm

    def take_snapshot(self, st, d):
        m = trailing_measure('ebitda', d + _dt.timedelta(days=1), 12,
                             closing=self.grid.closing, horizon_end=self.grid.horizon_end,
                             **self.ltm_inputs())
        debt = sum(f.principal for f in self.live(st))
        self.snapshots.append(Snapshot(d, d + self.lag, debt, st.cash,
                                       m.value if m.defined else None,
                                       None if m.defined else m.reason, m.source))

    def measure_sweep(self, st, d):
        """ECF of the measurement period (previous measurement, d]: realized operating flow
        of its days less taxes, interest, fees and scheduled principal settled in it (the
        existing sweep basis on dated inputs, TD28)."""
        start = st.last_sweep_measure + _dt.timedelta(days=1) if st.last_sweep_measure \
            else self.grid.closing
        end = d + _dt.timedelta(days=1)
        op = self.operating_between(start, end)
        settled = sum(e['amount'] for e in self.events if start <= e['date'] <= d and e['kind'] in (
            'tax_paid', 'interest_paid', 'commitment_fee_paid', 'scheduled_principal_paid'))
        ecf = op - settled
        pay = d + _dt.timedelta(days=self.c.sweep_timing[1])
        st.sweep_measured[pay] = (ecf, d)
        st.last_sweep_measure = d
        self.ev(d, 'P9', 'sweep_measurement', ecf, period_start=start, payment_date=pay)

    # ------------------------------------------------------------ one date
    def process(self, st, d):
        self.accrue(st, d)
        if d == self.grid.closing:
            for fs in st.facilities:
                if fs.schedule.funding == d and not fs.active:
                    fs.active, fs.accrued_from = True, d
                    fs.principal = fs.terms.opening_principal
                    fs.commitment = fs.terms.commitment if fs.is_revolver else 0.0
                    fs.totals['funded'] += fs.principal
                    fs.lender_entry = d if fs.terms.lender_share > 0 else None
                    self.ev(d, 'P1', 'funding', fs.principal, fs.id,
                            lender_amount=fs.principal * fs.terms.lender_share)
            for fid, x in closing_charges(self.structure).items():      # FEE-1
                share = next(f.lender_share for f in self.structure.facilities if f.id == fid)
                for kind, amount in (('oid_withheld', x['oid']), ('upfront_fee_paid',
                                                                  x['upfront_fee'])):
                    if amount:
                        self.ev(d, 'P1', kind, amount, fid, lender_amount=amount * share)
        opening_cash = st.cash
        flow = self.recognize(st, d)
        self.deficit_check(st, d)
        due = self.close_periods(st, d)
        self.measure_before = None
        if self.legacy:
            paid = self.settle_legacy(st, d, due)
        else:
            ob = self.fix_obligations(st, d, due)
            pre = st.clone() if self.diagnostics else None
            n_events = len(self.events)
            paid = self.settle(st, d, ob, PAYMENT_CLASSES, draw_first=True)
            if self.diagnostics:
                self.order_diagnostics(d, pre, ob, n_events)
        if d in self.measure_dates and st.default is None:   # never after a P8 default
            self.take_snapshot(st, d)
            if self.measure_before is not None:
                after = self.snapshots[-1].debt
                self.ordering.append(dict(
                    date=d, group='measurement_vs_payments',
                    result='ordering_sensitive' if abs(self.measure_before - after) > TOLERANCE
                    else 'ordering_insensitive',
                    outcomes=dict(measure_before_payments=self.measure_before,
                                  measure_after_payments=after),
                    convention='measurement at P9 after payments'))
        if d in self.sweep_measures and st.default is None:
            self.measure_sweep(st, d)
        self.ledger.append(dict(
            date=d, opening_cash=opening_cash, operating_flow=flow, taxes_paid=paid['tax'],
            interest_paid=sum(paid['interest'].values()) + sum(paid['fees'].values()),
            principal_paid=sum(paid['scheduled'].values()) + sum(paid['maturity'].values()),
            closing_cash=st.cash, debt=sum(f.principal for f in self.live(st)),
            operating_cash_deficit=st.cash < -TOLERANCE))

    def settle(self, st, d, ob, order, draw_first):
        paid = dict(tax=0.0, interest={}, fees={}, scheduled={}, maturity={})
        restore = d in self.ledger_ends or self.mandatory_total(ob) > 0
        if self.remedies:
            ob = {k: dict(v) if isinstance(v, dict) else v for k, v in ob.items()}
        if draw_first:
            self.draws_for(st, d, ob, restore)
        if self.remedies:
            self.apply_remedies(st, d, ob)
        for cls in order:
            self.pay_class(st, d, cls, ob, paid)
        if not draw_first:
            self.draws_for(st, d, dict(ob, tax=0.0, interest={}, fees={}, scheduled={}), restore)
        self.capitalize(st, d, ob)
        self.default_check(st, d, ob, paid)
        return paid

    def settle_legacy(self, st, d, due):
        """Validation map: the legacy annual order on the first day after each fiscal year
        (taxes; draws to restore the minimum after mandatory service; interest and fees;
        scheduled principal; PIK; revolver paydown; sweep on the legacy excess cash flow;
        maturities with legacy refinancing)."""
        ob = dict(tax=0.0, interest=dict(due['interest']), fees=dict(due['fees']), scheduled={},
                  maturity={}, pik={})
        paid = dict(tax=0.0, interest={}, fees={}, scheduled={}, maturity={})
        if d not in self.tax_dates:          # the legacy map settles only on year boundaries
            if due['interest'] or due['fees']:
                raise DatedExecutionRefusal([f'legacy_annual map: interest due on {d}, which is '
                                             'not a fiscal-year boundary'])
            return paid
        for fs in self.live(st):
            amt, _ = self.amortization_due(fs, d, True)
            if amt > 0:
                ob['scheduled'][fs.id] = amt
                self.ev(d, 'P4', 'scheduled_principal_due', amt, fs.id)
            if (d in fs.schedule.pik_dates or d == fs.schedule.maturity) and fs.accrued_pik > 0:
                ob['pik'][fs.id] = fs.accrued_pik
        if d in self.tax_dates:
            ob['tax'] = self.tax_obligation(st, d, self.tax_dates[d], ob)
            self.ev(d, 'P4', 'tax_due', ob['tax'], fiscal_year=self.tax_dates[d])
        need = self.mandatory_total(ob) + self.min_cash - st.cash
        if need > TOLERANCE and self.policy:
            self.draw(st, d, need, 'legacy', allow_on_maturity=True)
        for cls in ('tax', 'interest', 'scheduled'):
            self.pay_class(st, d, cls, ob, paid)
        self.capitalize(st, d, ob)
        unpaid = self.mandatory_unpaid(ob, paid)
        if not unpaid and st.cash >= self.min_cash - TOLERANCE:
            self.repay_revolvers(st, d, ob, paid)
            if d in self.sweep_pays:
                fy = fiscal_year_label(d - _dt.timedelta(days=1), self.fye)
                yr = next(y for y in self.alloc.years if y.fiscal_year == fy)
                op = (yr.total('ebitda') - yr.total('other_operating_cash_costs')
                      - yr.total('maintenance_capex') - yr.total('growth_capex')
                      - yr.total('working_capital_investment'))
                ecf = op - ob['tax'] - sum(ob['interest'].values()) - sum(ob['fees'].values()) \
                    - sum(ob['scheduled'].values())
                st.sweep_measured[d] = (ecf, d - _dt.timedelta(days=1))
                self.pay_sweep(st, d, ob, paid)
        if not unpaid:
            for fs in self.live(st):
                if d == fs.schedule.maturity:
                    ob['maturity'][fs.id] = fs.principal
                    self.ev(d, 'P4', 'maturity_due', fs.principal, fs.id)
            if ob['maturity']:
                got, gap = self.resolve_maturities(st, d, ob['maturity'])
                for k, (c, r) in got.items():
                    paid['maturity'][k] = c + r
                paid['maturity_gap'] = gap
        self.default_check(st, d, ob, paid)
        return paid

    def order_diagnostics(self, d, pre, ob, n_events):
        """Same-date ordering sensitivity over FEASIBLE orders only: every obligation is
        fixed at P4 before it is funded or paid; payments precede the default check."""
        def outcome(st):
            return (st.default['type'] if st.default else 'none', round(st.cash, 9),
                    tuple(round(f.principal, 9) for f in st.facilities))
        saved = (self.events, self.snapshots, set(self.pending))
        groups = []
        n_classes = sum(1 for k in ('tax', 'interest', 'scheduled')
                        if (ob[k] if k == 'tax' else sum(ob[k].values())) > TOLERANCE)

        def trial(order, first):
            st = pre.clone()
            self.events, self.snapshots = list(saved[0][:n_events]), list(saved[1])
            try:
                self.settle(st, d, ob, order, draw_first=first)
                return outcome(st)
            except DatedExecutionRefusal as e:
                return ('refused', type(e).__name__)
        if n_classes >= 2:
            outs = {','.join(p): trial(p + PAYMENT_CLASSES[3:], True)
                    for p in itertools.permutations(('tax', 'interest', 'scheduled'))}
            groups.append(('payment_class_order', outs,
                           'taxes, interest and fees, scheduled principal, maturity'))
        if any(f.is_revolver for f in pre.facilities) and self.mandatory_total(ob) > 0:
            outs = dict(draw_before_payments=trial(PAYMENT_CLASSES, True),
                        payments_before_draw=trial(PAYMENT_CLASSES, False))
            groups.append(('draw_versus_payments', outs, 'revolver draws (P5) before payments'))
        self.events, self.snapshots, self.pending = saved
        for name, outs, convention in groups:
            self.ordering.append(dict(date=d, group=name,
                                      result='ordering_sensitive' if len(set(outs.values())) > 1
                                      else 'ordering_insensitive',
                                      outcomes={k: v[0] for k, v in outs.items()},
                                      convention=convention))
        if d in self.measure_dates:
            self.measure_before = sum(f.principal for f in pre.facilities
                                      if f.active and not f.closed)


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
    try:                                                 # after OID and upfront fees (FEE-1)
        cash = starting_cash(float(alloc.carried_stocks['opening_cash']), eng.structure)
    except ValueError as e:
        raise DatedExecutionRefusal([str(e)]) from None
    st = EngineState(cash=cash,
                     recognized_to=time_grid.closing,
                     facilities=[FacilityState(f.id, f, contract.schedules[f.id])
                                 for f in eng.structure.facilities])
    opening_cash = st.cash
    eng.pending = set(eng.event_dates())
    done = set()
    while True:
        todo = [x for x in eng.pending if x not in done]
        if not todo:
            break
        d = min(todo)
        done.add(d)
        eng.process(st, d)
        if st.default is not None:
            break
    end = st.default['date'] if st.default else time_grid.horizon_end
    provision, liabilities = None, []
    if st.default is None:
        eng.accrue(st, end)
        eng.recognize(st, end)
        eng.deficit_check(st, end)
        deductions = {}
        for fy in contract.fiscal_years:
            if fy in st.tax_used:
                deductions[fy] = st.tax_used[fy]
            else:
                deductions[fy] = sum(f.booked.get(fy, 0.0) + eng.open_interest(
                    f, end - _dt.timedelta(days=1), 'the horizon tax provision', fy)
                    for f in st.facilities if f.active)
        final = compute_annual_taxes_verified(alloc, tax_settings, deductions, time_grid)
        for y in final.years:
            if y.status == 'finalized':
                booked = st.tax_years.get(y.fiscal_year)
                if booked is None:
                    # FYE-1: finalized at the fiscal year's end, due on the first day after it,
                    # which is on or after the horizon end: disclosed, not paid, not a default
                    due = eng.fy_period[y.fiscal_year].end
                    liabilities.append(dict(
                        fiscal_year=y.fiscal_year, amount=y.taxes_paid, due_date=due,
                        deductions_used=deductions[y.fiscal_year], paid_in_simulation=False,
                        treatment='finalized liability payable on or after the horizon end; not '
                                  'paid inside the simulation and not a default'))
                elif abs(booked.taxes_paid - y.taxes_paid) > TOLERANCE:
                    raise DatedExecutionRefusal([f'tax reconciliation failed for {y.fiscal_year}'])
            else:
                provision = y
        _reconcile_deductions(st, eng, end)
    _reconcile(st, eng, opening_cash, end)
    closing = dict(
        date=end, cash=st.cash,
        facilities={f.id: dict(principal=f.principal, commitment=f.commitment,
                               accrued_pik=f.accrued_pik, closed=f.closed, active=f.active,
                               lender_share=f.terms.lender_share, lender_entry=f.lender_entry,
                               lender_exit=f.lender_exit, replaces=f.terms.replaces, **f.totals)
                    for f in st.facilities},
        taxes_paid=st.taxes_paid, operating_cash_recognized=st.operating_total,
        open_deficit=st.deficit_episode)
    if eng.remedies:
        closing.update(remedy_usage=dict(st.remedy_usage), arrears=tuple(st.arrears))
    status = st.default['type'] if st.default else 'performing'
    basis = dict(contract=contract.fingerprint, feed=feed.fingerprint,
                 time_grid=time_grid.fingerprint, engine=ENGINE_VERSION,
                 tax_settings=repr(tax_settings), market=repr(market),
                 evaluation_scope=contract.evaluation_scope)
    return DatedResult(
        basis=readonly(basis), status=status, default=st.default, events=tuple(eng.events),
        ledger=tuple(eng.ledger), snapshots=tuple(eng.snapshots),
        tax_years=tuple(st.tax_years[fy] for fy in sorted(st.tax_years)),
        tax_settlements=tuple(
            dict(fiscal_year=e['fiscal_year'], due_date=e['date'], amount_due=e['amount'],
                 amount_paid=sum(p['amount'] for p in eng.events
                                 if p['kind'] == 'tax_paid' and p['date'] == e['date']))
            for e in eng.events if e['kind'] == 'tax_due'),
        horizon_tax_provision=provision, finalized_tax_liabilities=tuple(liabilities),
        deficits=tuple(st.deficits),
        ordering=tuple(eng.ordering), closing_state=closing,
        conventions_in_force=contract.conventions_in_force,
        evaluation_scope=contract.evaluation_scope)


def _reconcile_deductions(st, eng, end):
    for fy, used in st.tax_used.items():
        actual = sum(f.booked.get(fy, 0.0) + eng.open_interest(
            f, end - _dt.timedelta(days=1), 'deduction reconciliation', fy)
            for f in st.facilities if f.active)
        if abs(actual - used) > TOLERANCE * max(1.0, abs(used)):
            raise DatedExecutionRefusal([f'financing deductions of {fy} do not reconcile '
                                         f'({actual!r} booked vs {used!r} used for the tax)'])


def _reconcile(st, eng, opening_cash, end):
    tot = {}
    for e in eng.events:
        tot[e['kind']] = tot.get(e['kind'], 0.0) + (e['amount'] or 0.0)
    expected = (opening_cash + st.operating_total + tot.get('revolver_draw', 0.0)
                - tot.get('tax_paid', 0.0) - tot.get('interest_paid', 0.0)
                - tot.get('commitment_fee_paid', 0.0) - tot.get('scheduled_principal_paid', 0.0)
                - tot.get('maturity_principal_paid', 0.0) - tot.get('sweep_paid', 0.0)
                - tot.get('revolver_repayment', 0.0) + tot.get('equity_contribution', 0.0))
    problems = []
    if abs(expected - st.cash) > TOLERANCE * max(1.0, abs(st.cash)):
        problems.append(f'cash roll-forward does not reconcile ({expected!r} vs {st.cash!r})')
    for f in st.facilities:
        t = f.totals
        debt = t['funded'] + t['draws'] + t['pik_capitalized'] - t['principal_paid']
        if abs(debt - f.principal) > TOLERANCE * max(1.0, abs(f.principal)):
            problems.append(f'{f.id}: principal roll-forward does not reconcile')
        if t['cash_interest_paid'] > t['cash_interest_due'] + TOLERANCE or \
                t['fees_paid'] > t['fees_due'] + TOLERANCE:
            problems.append(f'{f.id}: more interest or fees paid than due')
        if f.active:
            stop = min(end, f.schedule.maturity)
            if f.days_accrued != (stop - f.schedule.funding).days:
                problems.append(f'{f.id}: accrued {f.days_accrued} days, expected '
                                f'{(stop - f.schedule.funding).days} (each day exactly once)')
    refinanced = sum(f.totals['refinanced'] for f in st.facilities)
    replaced = sum(e['amount'] for e in eng.events if e['kind'] == 'replacement_funding')
    if abs(refinanced - replaced) > TOLERANCE * max(1.0, refinanced):
        problems.append('refinanced principal does not equal replacement funding')
    if st.default is None:
        total = eng.operating_between(eng.grid.closing, eng.grid.horizon_end)
        if abs(total - st.operating_total) > 1e-9 * max(1.0, abs(total)):
            problems.append('recognized operating cash does not equal the allocated flows')
    if problems:
        raise DatedExecutionRefusal(problems)


__all__ = ['DatedContract', 'DatedExecutionRefusal', 'DatedResult', 'ENGINE_VERSION',
           'EXECUTION_CONVENTIONS', 'NotYetFixedRefusal',
           'RefinancingInputRefusal', 'Snapshot', 'run_dated']
