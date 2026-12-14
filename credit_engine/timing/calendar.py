"""V065-TIME T0: calendar, grids, schedules and day counts (pure, standard library only).

Approved conventions (DECISIONS.md, V065 tranche I):
  * Calendar days only (TD23): no business-day or holiday calendar exists here.
  * Half-open intervals (TD34): a period [start, end) contains the days
    start, start+1, ..., end-1. A payment due on `end` belongs to the NEXT period.
  * Day counts are named exactly (TD13). ACT/360 and ACT/365F count actual days;
    30E/360 (ISDA) and 30/360 Bond Basis follow ISDA 2006 s.4.16(h) and (f).

Two different questions are kept apart on purpose:
  * CALENDAR COVERAGE - which actual days a set of periods owns. Coverage is
    additive: splitting a period never adds or loses a day (`coverage_problems`).
  * CONTRACTUAL DAY-COUNT ARITHMETIC - the fraction a day-count convention assigns
    to a date pair. For 30/360 variants this is NOT additive across splits (e.g.
    Bond Basis Jan 29->Jan 31 plus Jan 31->Feb 1 is 3/360, but Jan 29->Feb 1 is
    2/360). Callers must evaluate each contractual date pair, never sum segments.

All fractions are exact `fractions.Fraction` values so tests compare exact formulas.
Nothing here executes any financing mechanic.
"""
import calendar as _cal
import functools
import datetime as _dt
import re
from dataclasses import dataclass
from fractions import Fraction

ISO_DATE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
GRID_MONTHS = (1, 3, 6, 12)            # monthly, quarterly, semiannual, annual ledgers
FREQUENCY_MONTHS = (1, 2, 3, 4, 6, 12)  # contractual schedule frequencies representable here
STUB_KINDS = ('none', 'short', 'long')
ROLL_RULES = ('eom', 'same_day')


class TimingError(ValueError):
    """Invalid date, period, schedule or convention."""


# ------------------------------------------------------------------ dates
def parse_date(value, label='date'):
    """Strict ISO calendar date 'YYYY-MM-DD' (or a datetime.date) -> datetime.date."""
    if isinstance(value, _dt.datetime):
        raise TimingError(f'{label} must be a calendar date, not a date-time: {value!r}')
    if isinstance(value, _dt.date):
        return value
    if not (isinstance(value, str) and ISO_DATE.match(value)):
        raise TimingError(f'{label} must be an ISO date "YYYY-MM-DD", got {value!r}')
    try:
        return _dt.date.fromisoformat(value)
    except ValueError:
        raise TimingError(f'{label} is not a valid calendar date: {value!r}') from None


def iso(d):
    return d.isoformat()


def days_in_month(year, month):
    return _cal.monthrange(year, month)[1]


def is_month_end(d):
    return d.day == days_in_month(d.year, d.month)


def is_last_day_of_february(d):
    return d.month == 2 and is_month_end(d)


def month_start(d):
    return d.replace(day=1)


def next_month_start(d):
    return _dt.date(d.year + (d.month == 12), d.month % 12 + 1, 1)


def add_months(d, months, roll='same_day'):
    """Shift `d` by whole months. 'same_day' keeps the day number, clipped to the
    month length; 'eom' maps a month-end date to the month-end of the target month
    (and behaves like 'same_day' for any other date)."""
    if roll not in ROLL_RULES:
        raise TimingError(f'roll must be one of {ROLL_RULES}, got {roll!r}')
    total = d.year * 12 + (d.month - 1) + months
    year, month = divmod(total, 12)
    month += 1
    last = days_in_month(year, month)
    if roll == 'eom' and is_month_end(d):
        return _dt.date(year, month, last)
    return _dt.date(year, month, min(d.day, last))


# ------------------------------------------------------------------ periods
@dataclass(frozen=True)
class Period:
    """Half-open calendar interval [start, end): owns the days start .. end-1."""
    start: _dt.date
    end: _dt.date

    def __post_init__(self):
        if not (isinstance(self.start, _dt.date) and isinstance(self.end, _dt.date)) \
                or isinstance(self.start, _dt.datetime) or isinstance(self.end, _dt.datetime):
            raise TimingError('period bounds must be calendar dates')
        if not self.start < self.end:
            raise TimingError(f'period start {self.start} must be before end {self.end}')

    @property
    def days(self):
        return (self.end - self.start).days

    def contains(self, d):
        return self.start <= d < self.end

    def intersect(self, other):
        start, end = max(self.start, other.start), min(self.end, other.end)
        return Period(start, end) if start < end else None


def coverage_problems(periods, span):
    """Problems if `periods` (in order) do not partition `span` exactly: every
    actual day of the span owned exactly once - none missing, none duplicated."""
    problems = []
    if not periods:
        return [f'no periods cover {span.start}..{span.end}']
    if periods[0].start != span.start:
        problems.append(f'first period starts {periods[0].start}, span starts {span.start}')
    for a, b in zip(periods, periods[1:]):
        if b.start > a.end:
            problems.append(f'gap: days {a.end}..{b.start} not owned')
        elif b.start < a.end:
            problems.append(f'overlap: days {b.start}..{a.end} owned twice')
    if periods[-1].end != span.end:
        problems.append(f'last period ends {periods[-1].end}, span ends {span.end}')
    if sum(p.days for p in periods) != span.days and not problems:
        problems.append('owned day count differs from the span')
    return problems


# ------------------------------------------------------------------ day counts
def _ordered(d1, d2):
    d1, d2 = parse_date(d1, 'start date'), parse_date(d2, 'end date')
    if d2 < d1:
        raise TimingError(f'day count end {d2} precedes start {d1}')
    return d1, d2


def _thirty(y1, m1, d1, y2, m2, d2):
    return 360 * (y2 - y1) + 30 * (m2 - m1) + (d2 - d1)


def days_act(d1, d2):
    d1, d2 = _ordered(d1, d2)
    return (d2 - d1).days


def days_30e_360_isda(d1, d2, termination_date):
    """ISDA 2006 s.4.16(h). `termination_date` is REQUIRED (pass None only when the
    contract has no termination date inside the evaluated pair - an explicit choice)."""
    d1, d2 = _ordered(d1, d2)
    term = None if termination_date is None else parse_date(termination_date, 'termination date')
    a = 30 if (d1.day == 31 or is_last_day_of_february(d1)) else d1.day
    if d2.day == 31 or (is_last_day_of_february(d2) and d2 != term):
        b = 30
    else:
        b = d2.day
    return _thirty(d1.year, d1.month, a, d2.year, d2.month, b)


def days_30_360_bond_basis(d1, d2):
    """ISDA 2006 s.4.16(f): D1 31 -> 30; D2 31 -> 30 only if D1 (adjusted) > 29."""
    d1, d2 = _ordered(d1, d2)
    a = 30 if d1.day == 31 else d1.day
    b = 30 if (d2.day == 31 and a > 29) else d2.day
    return _thirty(d1.year, d1.month, a, d2.year, d2.month, b)


_NOT_GIVEN = object()
DAY_COUNTS = {
    'ACT/360': 360, 'ACT/365F': 365, '30E/360_ISDA': 360, '30/360_BOND_BASIS': 360,
}
UNSPECIFIED_DAY_COUNTS = ('30/360', '30E/360', 'ACT/365', 'ACT/ACT')   # variant missing


def day_count_days(convention, d1, d2, termination_date=_NOT_GIVEN):
    """Day-count numerator for one contractual date pair (never summed across splits)."""
    if convention in UNSPECIFIED_DAY_COUNTS:
        raise TimingError(f'day count "{convention}" does not name an exact variant; '
                          f'use one of {sorted(DAY_COUNTS)} or an explicitly accepted convention')
    if convention not in DAY_COUNTS:
        raise TimingError(f'unknown day count {convention!r}; supported: {sorted(DAY_COUNTS)}')
    if convention == '30E/360_ISDA':
        if termination_date is _NOT_GIVEN:
            raise TimingError('30E/360_ISDA requires an explicit termination_date '
                              '(the date or None)')
        return days_30e_360_isda(d1, d2, termination_date)
    if termination_date is not _NOT_GIVEN and termination_date is not None:
        parse_date(termination_date, 'termination date')     # validated, not used
    if convention == '30/360_BOND_BASIS':
        return days_30_360_bond_basis(d1, d2)
    return days_act(d1, d2)


def year_fraction(convention, d1, d2, termination_date=_NOT_GIVEN):
    """Exact Fraction for one contractual date pair."""
    return Fraction(day_count_days(convention, d1, d2, termination_date), DAY_COUNTS[convention])


def discount_year_fraction(d1, d2):
    """ACT/365F elapsed-year fraction for discounting (architecture 9.4); independent
    of any loan day count. Provided as a function only; used from tranche III."""
    return Fraction(days_act(d1, d2), 365)


# ------------------------------------------------------------------ schedules
def schedule_dates(effective, termination, frequency_months, anchor=None, roll='same_day',
                   first_stub='none', final_stub='none'):
    """Contractual period boundaries from `effective` to `termination` (both included).

    Regular dates are anchor + k * frequency months, each computed FROM THE ANCHOR
    (no drift). The anchor defaults to `termination` when a first stub is allowed
    (backward generation), otherwise to `effective`. A stub at either end must be
    declared ('short' keeps the irregular stub; 'long' merges it into the adjacent
    regular period); an undeclared stub is refused.
    """
    eff, term = parse_date(effective, 'effective date'), parse_date(termination, 'termination date')
    if not eff < term:
        raise TimingError(f'effective date {eff} must precede termination {term}')
    if frequency_months not in FREQUENCY_MONTHS:
        raise TimingError(f'frequency_months must be one of {FREQUENCY_MONTHS}, '
                          f'got {frequency_months!r}')
    if roll not in ROLL_RULES:
        raise TimingError(f'roll must be one of {ROLL_RULES}, got {roll!r}')
    for name, kind in (('first_stub', first_stub), ('final_stub', final_stub)):
        if kind not in STUB_KINDS:
            raise TimingError(f'{name} must be one of {STUB_KINDS}, got {kind!r}')
    if anchor is None:
        anchor = term if first_stub != 'none' else eff
    anchor = parse_date(anchor, 'anchor date')
    # every regular date strictly inside (eff, term), each computed from the anchor
    m_eff = (eff.year - anchor.year) * 12 + eff.month - anchor.month
    m_term = (term.year - anchor.year) * 12 + term.month - anchor.month
    ks = range(m_eff // frequency_months - 1, -(-m_term // frequency_months) + 2)
    regular = sorted({add_months(anchor, k * frequency_months, roll) for k in ks})
    inner = [d for d in regular if eff < d < term]
    on_grid = set(regular)
    dates = [eff] + inner + [term]
    first_irregular = eff not in on_grid
    final_irregular = term not in on_grid
    if first_irregular:
        if first_stub == 'none':
            raise TimingError(f'schedule needs a first stub ({eff} is not a regular date) '
                              'but first_stub is "none"')
        if first_stub == 'long' and len(dates) > 2:
            dates.pop(1)
    if final_irregular:
        if final_stub == 'none':
            raise TimingError(f'schedule needs a final stub ({term} is not a regular date) '
                              'but final_stub is "none"')
        if final_stub == 'long' and len(dates) > 2:
            dates.pop(-2)
    return dates


def schedule_periods(dates):
    return [Period(a, b) for a, b in zip(dates, dates[1:])]


# ------------------------------------------------------------------ fiscal and investment years
def fiscal_year_label(d, fiscal_year_end_month=12):
    """Fiscal years are labelled by the calendar year in which they END."""
    if fiscal_year_end_month not in range(1, 13):
        raise TimingError(f'fiscal_year_end_month must be 1..12, got {fiscal_year_end_month!r}')
    return d.year + (1 if d.month > fiscal_year_end_month else 0)


def fiscal_year_period(label, fiscal_year_end_month=12):
    """[first day, first day of next fiscal year) of fiscal year `label`."""
    end_month = fiscal_year_end_month
    end = next_month_start(_dt.date(label, end_month, 1))
    start = _dt.date(end.year - 1, end.month, 1)
    return Period(start, end)


def fiscal_month_index(d, fiscal_year_end_month=12):
    """1..12 position of d's calendar month within its fiscal year."""
    return (d.month - fiscal_year_end_month - 1) % 12 + 1


def investment_year(d, closing):
    """1 for [closing, first anniversary), 2 for the next year, ... Anniversaries are
    computed from the closing date with same-day roll (29 Feb -> 28 Feb)."""
    d, closing = parse_date(d), parse_date(closing, 'closing date')
    if d < closing:
        raise TimingError(f'{d} precedes the closing date {closing}')
    k = 0
    while add_months(closing, 12 * (k + 1)) <= d:
        k += 1
    return k + 1


# ------------------------------------------------------------------ accounting grids
@dataclass(frozen=True)
class LedgerPeriod:
    index: int
    period: Period
    fiscal_year: int
    kind: str                     # 'regular', 'first_stub', 'final_stub', 'single_stub'


def grid_boundaries(start, end, grid_months, fiscal_year_end_month=12):
    """First days of every grid period starting strictly inside (start, end):
    calendar-month boundaries aligned so that grid periods tile each fiscal year."""
    if grid_months not in GRID_MONTHS:
        raise TimingError(f'ledger period must be one of {GRID_MONTHS} months, got {grid_months!r}')
    out = []
    d = next_month_start(start) if start.day != 1 else add_months(start, 1)
    while d < end:
        if (fiscal_month_index(d, fiscal_year_end_month) - 1) % grid_months == 0:
            out.append(d)
        d = add_months(d, 1)
    return out


def accounting_grid(closing, horizon_end, grid_months=1, fiscal_year_end_month=12):
    """Ledger periods tiling [closing, horizon_end): calendar-month aligned, grouped by
    `grid_months` within each fiscal year, with first and final stubs where the span
    does not start or end on a grid boundary."""
    closing = parse_date(closing, 'closing date')
    horizon_end = parse_date(horizon_end, 'horizon end date')
    if not closing < horizon_end:
        raise TimingError(f'closing {closing} must precede horizon end {horizon_end}')
    bounds = [closing] + grid_boundaries(closing, horizon_end, grid_months,
                                         fiscal_year_end_month) + [horizon_end]

    def on_boundary(d):
        return d.day == 1 and (fiscal_month_index(d, fiscal_year_end_month) - 1) % grid_months == 0
    out, last = [], len(bounds) - 2
    for i, (a, b) in enumerate(zip(bounds, bounds[1:])):
        regular_end = add_months(a, grid_months) if on_boundary(a) else None
        if not on_boundary(a):
            kind = 'first_stub' if on_boundary(b) or i < last else 'single_stub'
        elif b != regular_end:
            kind = 'final_stub'
        else:
            kind = 'regular'
        out.append(LedgerPeriod(i, Period(a, b), fiscal_year_label(a, fiscal_year_end_month), kind))
    return out


@functools.lru_cache(maxsize=65536)
def month_ownership(year, month, owned):
    """Owned fraction o_m of a calendar month given the owned span: exact Fraction."""
    m = Period(_dt.date(year, month, 1), next_month_start(_dt.date(year, month, 1)))
    part = m.intersect(owned)
    return Fraction(part.days if part else 0, m.days), part


# ------------------------------------------------------------------ resolution adequacy
@dataclass(frozen=True)
class Clock:
    """A material clock: periodic (frequency_months) and/or dated (dates)."""
    name: str
    kind: str                       # e.g. 'interest_payment', 'reset', 'operating_input'
    frequency_months: int = None    # None for purely dated clocks
    dates: tuple = ()
    sub_monthly: bool = False       # e.g. weekly or daily mechanics: never representable


def grid_adequacy(grid_months, clocks, fiscal_year_end_month=12):
    """Fail-closed adequacy of a ledger grid (TD3). Returns (adequate, reasons).

    Rules: the grid must be at least as fine as every periodic clock and a divisor of
    its frequency; sub-monthly clocks are never adequate; on a grid coarser than one
    month, every dated or periodic clock date must fall on a grid boundary (otherwise
    liquidity inside the ledger period would be hidden)."""
    if grid_months not in GRID_MONTHS:
        return False, [f'ledger period {grid_months!r} months is not one of {GRID_MONTHS}']
    reasons = []
    for c in clocks:
        if c.sub_monthly:
            reasons.append(f'{c.name}: sub-monthly clock cannot be represented by any ledger grid')
            continue
        if c.frequency_months is not None:
            if c.frequency_months < grid_months:
                reasons.append(f'{c.name}: {c.kind} every {c.frequency_months} month(s) is finer '
                               f'than the {grid_months}-month ledger')
            elif c.frequency_months % grid_months:
                reasons.append(f'{c.name}: {c.kind} every {c.frequency_months} months is not a '
                               f'multiple of the {grid_months}-month ledger')
        if grid_months > 1:
            def boundary(x):
                return x.day == 1 and \
                    (fiscal_month_index(x, fiscal_year_end_month) - 1) % grid_months == 0
            for d in c.dates:
                # on a boundary, or the last day of a ledger period (e.g. a quarter-end payment)
                if not (boundary(d) or boundary(d + _dt.timedelta(days=1))):
                    reasons.append(f'{c.name}: {c.kind} date {d} is not on a '
                                   f'{grid_months}-month ledger boundary')
                    break
    return (not reasons), reasons
