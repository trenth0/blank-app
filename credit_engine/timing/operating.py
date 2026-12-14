"""V065 T2: deterministic annual -> monthly operating allocation (TD4-TD6, TD33).

Annual operating forecasts remain the foundation. Each FLOW of a fiscal year is
allocated to its calendar months with weights that sum to one over the fiscal year:

    owned flow of month m = annual value x w_m x o_m

where w_m is the month's weight (default: day-weighted, days_m / days in the fiscal
year) and o_m the owned fraction of the month (1 if fully owned, owned days / days in
the month for the closing or horizon month, 0 otherwise). The full-year annual value
is never prorated a second time by the stub's day fraction.

STOCKS (opening cash, minimum cash) are carried, not allocated.

Analyst inputs (all optional):
  seasonality        monthly (12) or quarterly (4) weights for revenue,
                     maintenance_capex, growth_capex, working_capital_investment and
                     other_operating_cash_costs; quarterly weights are split by day
                     inside each quarter
  monthly_forecasts  explicit monthly values per fiscal year, either as a
                     'shape_anchor' (values fix the shape; the annual value sets the
                     level) or as 'reconciled_values' (used as given; must sum to the
                     annual value)
  margin_profile     monthly EBITDA margins per fiscal year; EBITDA must reconcile
  working_capital_stock_profile
                     month-end deviations of the working-capital stock from its
                     annual-consistent path; the year must close at zero deviation
Conflicts with the annual assumptions are rejected (relative tolerance 1e-9), never
rescaled. Nothing here generates stochastic paths or executes debt.
"""
import functools
import copy
import math
from dataclasses import dataclass
from fractions import Fraction

from .calendar import (Clock, Period, accounting_grid, coverage_problems, fiscal_year_period,
                       grid_adequacy, month_ownership, next_month_start)
from .errors import IdentityMismatchError, OperatingInputError, TimingRefusal
from .identity import fingerprint, readonly

FLOW_VARIABLES = ('revenue', 'maintenance_capex', 'growth_capex', 'working_capital_investment',
                  'other_operating_cash_costs')
DAY_WEIGHTED_ONLY = ('tax_d_and_a',)           # allocated by day; affects stub taxable income
ALL_FLOWS = ('revenue', 'ebitda') + FLOW_VARIABLES[1:] + DAY_WEIGHTED_ONLY
FORECAST_MODES = ('shape_anchor', 'reconciled_values')
OPERATING_KEYS = {'seasonality', 'monthly_forecasts', 'margin_profile',
                  'working_capital_stock_profile'}
TOLERANCE = 1e-9


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _close(a, b):
    return abs(a - b) <= TOLERANCE * max(1.0, abs(a), abs(b))


def _years_map(obj, label, years, length, errors):
    """{"2027": [..]} keyed by fiscal-year label; must cover exactly `years`."""
    if not isinstance(obj, dict):
        errors.append(f'{label} must be an object keyed by fiscal year')
        return {}
    out = {}
    for k, v in obj.items():
        if not (isinstance(k, str) and k.isdigit()):
            errors.append(f'{label}: fiscal year keys must be strings like "2027", got {k!r}')
            continue
        if not (isinstance(v, list) and len(v) == length and all(_num(x) for x in v)):
            errors.append(f'{label} {k}: must be a list of {length} finite numbers')
            continue
        out[int(k)] = [float(x) for x in v]
    if years is not None:
        missing = sorted(set(years) - set(out))
        extra = sorted(set(out) - set(years))
        if missing:
            errors.append(f'{label}: missing fiscal years {missing} (every owned fiscal year must '
                          'be given; there is no silent default)')
        if extra:
            errors.append(f'{label}: fiscal years {extra} are outside the horizon')
    return out


def validate_operating_block(op, years):
    """Structural validation of time_grid.operating (annual reconciliation happens at
    allocation, where the annual assumptions are known)."""
    errors = []
    if not isinstance(op, dict):
        return ['operating must be an object']
    for k in sorted(set(op) - OPERATING_KEYS):
        errors.append(f'operating: unknown field "{k}"')
    seas = op.get('seasonality', {})
    fc = op.get('monthly_forecasts', {})
    for name, block in (('seasonality', seas), ('monthly_forecasts', fc)):
        if not isinstance(block, dict):
            errors.append(f'operating.{name} must be an object')
            return errors
        for var in block:
            if var not in FLOW_VARIABLES:
                errors.append(f'operating.{name}: unsupported variable "{var}" '
                              f'(allowed: {", ".join(FLOW_VARIABLES)})')
    for var in sorted(set(seas) & set(fc)):
        errors.append(f'operating: "{var}" has both seasonality and monthly_forecasts')
    for var, s in seas.items():
        label = f'operating.seasonality.{var}'
        if not isinstance(s, dict) or s.get('granularity') not in ('monthly', 'quarterly') \
                or len({'weights', 'weights_by_fiscal_year'} & set(s)) != 1 \
                or set(s) - {'granularity', 'weights', 'weights_by_fiscal_year'}:
            errors.append(f'{label} must have granularity "monthly" or "quarterly" and exactly '
                          'one of weights / weights_by_fiscal_year')
            continue
        n = 12 if s['granularity'] == 'monthly' else 4
        lists = ([s['weights']] if 'weights' in s else
                 list(_years_map(s['weights_by_fiscal_year'], label, years, n, errors).values()))
        for w in lists:
            if not (isinstance(w, list) and len(w) == n and all(_num(x) for x in w)):
                errors.append(f'{label}: weights must be {n} finite numbers')
                continue
            if any(x < 0 for x in w):
                errors.append(f'{label}: weights must be non-negative')
            if not _close(sum(w), 1.0):
                errors.append(f'{label}: weights sum to {sum(w)!r}, must sum to 1 '
                              '(never rescaled)')
    for var, f in fc.items():
        label = f'operating.monthly_forecasts.{var}'
        if not isinstance(f, dict) or set(f) != {'mode', 'values_by_fiscal_year'} \
                or f.get('mode') not in FORECAST_MODES:
            errors.append(f'{label} must have mode {FORECAST_MODES} and values_by_fiscal_year')
            continue
        for fy, vals in _years_map(f['values_by_fiscal_year'], label, years, 12, errors).items():
            if f['mode'] == 'shape_anchor':
                if any(x < 0 for x in vals) or not sum(vals) > 0:
                    errors.append(f'{label} {fy}: a shape_anchor needs non-negative values with a '
                                  'positive sum')
            elif var == 'revenue' and any(x < 0 for x in vals):
                errors.append(f'{label} {fy}: revenue values must be non-negative')
    for name in ('margin_profile', 'working_capital_stock_profile'):
        if name in op:
            prof = op[name]
            label = f'operating.{name}'
            if not isinstance(prof, dict) or set(prof) != {'by_fiscal_year'}:
                errors.append(f'{label} must be an object with by_fiscal_year')
                continue
            vals = _years_map(prof['by_fiscal_year'], label, years, 12, errors)
            if name == 'working_capital_stock_profile':
                if 'working_capital_investment' in fc:
                    errors.append(f'{label} cannot be combined with monthly_forecasts for '
                                  'working_capital_investment')
                for fy, d in vals.items():
                    if abs(d[-1]) > TOLERANCE:
                        errors.append(f'{label} {fy}: the stock must close the fiscal year at the '
                                      f'annual-consistent level (last deviation 0, got {d[-1]!r})')
    return errors


# ------------------------------------------------------------------ allocation
@dataclass(frozen=True)
class MonthRecord:
    fiscal_year: int
    forecast_year: int
    fiscal_month: int
    month_start: object
    owned: Period                  # owned portion of the calendar month
    owned_fraction: Fraction
    values: tuple                  # ((variable, owned value), ...) in ALL_FLOWS order

    def value(self, name):
        return dict(self.values)[name]


@dataclass(frozen=True)
class FiscalYearRecord:
    fiscal_year: int
    forecast_year: int
    period: Period                 # full fiscal year
    owned: Period                  # owned portion
    stub: str                      # 'full' | 'first_stub' | 'final_stub' | 'single_stub'
    annual: tuple                  # full-year annual values ((variable, value), ...)
    owned_totals: tuple            # sums of owned monthly values
    owned_shares: tuple            # Sigma w_m o_m per variable
    cash_tax_rate: float
    ebitda_margin: float

    def total(self, name):
        return dict(self.owned_totals)[name]

    def annual_value(self, name):
        return dict(self.annual)[name]


class OperatingAllocation:
    """Financing-independent operating flows for one scenario on one time grid.

    Immutable: records are frozen dataclasses in tuples, `basis` and `carried_stocks`
    are read-only views. The fingerprint covers EVERY financially material value: the
    monthly records, the fiscal-year records (fiscal-year mapping, stubs, annual values,
    owned totals and shares, annual cash tax rates, margins), the carried cash stocks,
    the conventions and the basis (time-grid fingerprint, economic inputs). It contains
    no taxes, so it may be shared across contract structures; consumers call verify()."""

    def __init__(self, months, years, carried_stocks, conventions, basis):
        object.__setattr__(self, 'months', tuple(months))
        object.__setattr__(self, 'years', tuple(years))
        object.__setattr__(self, 'carried_stocks', readonly(carried_stocks))
        object.__setattr__(self, 'conventions', tuple(conventions))
        object.__setattr__(self, 'basis', readonly(basis))
        object.__setattr__(self, 'fingerprint', self._derive())

    def _derive(self):
        def per(p):
            return [p.start.isoformat(), p.end.isoformat()]
        return fingerprint(dict(
            basis=dict(self.basis), carried_stocks={k: repr(v) for k, v in
                                                     self.carried_stocks.items()},
            conventions=list(self.conventions),
            months=[[m.fiscal_year, m.forecast_year, m.fiscal_month, m.month_start.isoformat(),
                     per(m.owned), str(m.owned_fraction), [[k, repr(v)] for k, v in m.values]]
                    for m in self.months],
            years=[[y.fiscal_year, y.forecast_year, per(y.period), per(y.owned), y.stub,
                    [[k, repr(v)] for k, v in y.annual], [[k, repr(v)] for k, v in y.owned_totals],
                    [[k, repr(v)] for k, v in y.owned_shares], repr(y.cash_tax_rate),
                    repr(y.ebitda_margin)] for y in self.years]))

    def __setattr__(self, name, value):
        raise AttributeError('OperatingAllocation is immutable')

    def __delattr__(self, name):
        raise AttributeError('OperatingAllocation is immutable')

    def verify(self, time_grid=None):
        """Re-derive the fingerprint; optionally require the allocation's own time grid."""
        if self._derive() != self.fingerprint:
            raise IdentityMismatchError('operating allocation content does not match its '
                                        'fingerprint')
        if time_grid is not None:
            time_grid.verify()
            if self.basis.get('time_grid') != time_grid.fingerprint:
                raise IdentityMismatchError('operating allocation was built on a different time '
                                            'grid')
            problems = coverage_problems([m.owned for m in self.months], time_grid.span)
            if problems:
                raise IdentityMismatchError('operating allocation does not cover the time grid '
                                            'exactly: ' + '; '.join(problems))
        return self

    def series(self, name):
        """(Period, value) records for one variable (for trailing measures)."""
        return tuple((m.owned, m.value(name)) for m in self.months)

    def shareable_components(self):
        """Financing-independent per-fiscal-year components that may be shared across
        structures. Taxes and NOL are deliberately absent (they depend on financing)."""
        return tuple(dict(fiscal_year=y.fiscal_year, forecast_year=y.forecast_year,
                          ebitda=y.total('ebitda'),
                          other_operating_cash_costs=y.total('other_operating_cash_costs'),
                          tax_d_and_a=y.total('tax_d_and_a'),
                          pre_financing_taxable_income=y.total('ebitda')
                          - y.total('other_operating_cash_costs') - y.total('tax_d_and_a'),
                          cash_tax_rate=y.cash_tax_rate, stub=y.stub)
                     for y in self.years)


def _day_weights(fy, fye_month):
    return list(_day_weights_cached(fy, fye_month))      # fresh list per caller


@functools.lru_cache(maxsize=4096)
def _day_weights_cached(fy, fye_month):
    """Pure calendar function (exact Fractions), memoized: identical for every path."""
    p = fiscal_year_period(fy, fye_month)
    out, d = [], p.start
    while d < p.end:
        n = next_month_start(d)
        out.append(Fraction((n - d).days, p.days))
        d = n
    return tuple(out)


def _quarter_split(qw, fy, fye_month):
    p = fiscal_year_period(fy, fye_month)
    months, d = [], p.start
    while d < p.end:
        n = next_month_start(d)
        months.append((n - d).days)
        d = n
    out = []
    for q in range(4):
        block = months[3 * q:3 * q + 3]
        out += [qw[q] * Fraction(x, sum(block)) for x in block]
    return out


def _weights(var, fy, op, fye_month, annual_value, errors, conventions):
    """Monthly weights (or explicit monthly values) for one variable and fiscal year.
    Returns ('weights', list) or ('values', list)."""
    seas = op.get('seasonality', {}).get(var)
    fc = op.get('monthly_forecasts', {}).get(var)
    if fc:
        vals = [float(x) for x in fc['values_by_fiscal_year'][str(fy)]]
        if fc['mode'] == 'shape_anchor':
            conventions.add(f'{var}: explicit monthly forecast used as shape anchor')
            total = sum(vals)
            return 'weights', [v / total for v in vals]
        if not _close(sum(vals), annual_value):
            errors.append(f'monthly_forecasts.{var} {fy}: monthly values sum to {sum(vals)!r} but '
                          f'the annual assumption is {annual_value!r} (rejected, not rescaled)')
        conventions.add(f'{var}: explicit monthly forecast values reconciled to the annual value')
        return 'values', vals
    if seas:
        w = seas['weights'] if 'weights' in seas else seas['weights_by_fiscal_year'][str(fy)]
        if seas['granularity'] == 'quarterly':
            conventions.add(f'{var}: analyst quarterly seasonality, split by day within quarters')
            return 'weights', [float(x) for x in _quarter_split([Fraction(str(q)) for q in w],
                                                                 fy, fye_month)]
        conventions.add(f'{var}: analyst monthly seasonality')
        return 'weights', [float(x) for x in w]
    conventions.add(f'{var}: day-weighted default allocation')
    return 'weights', _day_weights(fy, fye_month)


def operating_granularity_months(op):
    """Finest operating-input granularity in months (None = day-weighted only)."""
    g = None
    for var, s in op.get('seasonality', {}).items():
        g = min(g or 12, 1 if s['granularity'] == 'monthly' else 3)
    if op.get('monthly_forecasts') or op.get('margin_profile') \
            or op.get('working_capital_stock_profile'):
        g = 1
    return g


def allocate_operating(path_years, time_grid, opening_cash, minimum_cash, basis=None):
    """Allocate annual PathYear values (forecast year 1 = the fiscal year containing the
    closing date) to owned calendar months on `time_grid`."""
    fye = time_grid.fiscal_year_end_month
    op = time_grid.operating
    fiscal_years = time_grid.owned_fiscal_years()
    errors = []
    if len(path_years) < len(fiscal_years):
        raise OperatingInputError([
            f'the horizon touches fiscal years {fiscal_years[0]}..{fiscal_years[-1]} '
            f'({len(fiscal_years)} years) but the annual forecast has only {len(path_years)} '
            'year(s); extend forecast_years or shorten the horizon'])
    span = time_grid.span
    months, years, conventions = [], [], set()
    for i, fy in enumerate(fiscal_years):
        py = path_years[i]
        annual = dict(revenue=py.revenue, ebitda=py.ebitda,
                      maintenance_capex=py.maintenance_capex, growth_capex=py.growth_capex,
                      working_capital_investment=py.working_capital_investment,
                      other_operating_cash_costs=py.other_operating_cash_costs,
                      tax_d_and_a=py.tax_d_and_a)
        margin = py.ebitda / py.revenue if py.revenue else 0.0
        fy_period = fiscal_year_period(fy, fye)
        owned_fy = fy_period.intersect(span)
        stub = ('full' if owned_fy == fy_period else
                'single_stub' if owned_fy.start > fy_period.start and owned_fy.end < fy_period.end
                else 'first_stub' if owned_fy.start > fy_period.start else 'final_stub')
        alloc = {}
        for var in FLOW_VARIABLES:
            alloc[var] = _weights(var, fy, op, fye, annual[var], errors, conventions)
        alloc['tax_d_and_a'] = ('weights', _day_weights(fy, fye))
        # full-year monthly values (before ownership)
        full = {}
        for var, (kind, w) in alloc.items():
            full[var] = list(w) if kind == 'values' else [annual[var] * float(x) for x in w]
        prof = op.get('margin_profile', {}).get('by_fiscal_year', {}).get(str(fy))
        if prof:
            ebitda_full = [m * r for m, r in zip(prof, full['revenue'])]
            if not _close(sum(ebitda_full), annual['ebitda']):
                errors.append(f'margin_profile {fy}: monthly EBITDA sums to {sum(ebitda_full)!r} '
                              f'but the annual EBITDA is {annual["ebitda"]!r} (rejected)')
            conventions.add('ebitda: analyst monthly margin profile (reconciled)')
        else:
            ebitda_full = [margin * r for r in full['revenue']]
        full['ebitda'] = ebitda_full
        wc = op.get('working_capital_stock_profile', {}).get('by_fiscal_year', {}).get(str(fy))
        if wc:
            prev = [0.0] + wc[:-1]
            full['working_capital_investment'] = [b + d - p for b, d, p in
                                                  zip(full['working_capital_investment'], wc, prev)]
            conventions.add('working_capital_investment: seasonal stock profile closing at the '
                            'annual-consistent stock')
        # ownership and records
        totals = {k: 0.0 for k in ALL_FLOWS}
        shares = {k: Fraction(0) for k in ALL_FLOWS}
        d, m_index = fy_period.start, 0
        while d < fy_period.end:
            frac, part = month_ownership(d.year, d.month, span)
            if frac:
                vals = tuple((k, full[k][m_index] * float(frac)) for k in ALL_FLOWS)
                for k, v in vals:
                    totals[k] += v
                months.append(MonthRecord(fy, i + 1, m_index + 1, d, part, frac, vals))
                for k in ALL_FLOWS:
                    kind, w = alloc.get(k, ('weights', None))
                    if k != 'ebitda' and kind == 'weights':
                        shares[k] += Fraction(w[m_index]) * frac
            d = next_month_start(d)
            m_index += 1
        years.append(FiscalYearRecord(
            fy, i + 1, fy_period, owned_fy, stub, tuple(annual.items()),
            tuple((k, totals[k]) for k in ALL_FLOWS),
            tuple((k, float(shares[k])) for k in ALL_FLOWS if k != 'ebitda'),
            py.cash_tax_rate, margin))
        if stub == 'full':                                       # annual reconciliation
            for k in ALL_FLOWS:
                if not _close(totals[k], annual[k]):
                    errors.append(f'{fy} {k}: allocated {totals[k]!r} != annual {annual[k]!r}')
    if errors:
        raise OperatingInputError(errors)
    conventions.add('opening and minimum cash carried as stocks (not allocated)')
    return OperatingAllocation(months, years,
                               dict(opening_cash=float(opening_cash),
                                    minimum_cash=float(minimum_cash),
                                    opening_cash_date=time_grid.closing.isoformat()),
                               sorted(conventions),
                               dict(basis or {}, time_grid=time_grid.fingerprint,
                                    fiscal_year_end_month=fye,
                                    fiscal_years=','.join(map(str, fiscal_years))))


def allocate_scenario(assumptions, scenario_name, time_grid):
    """Allocate a validated V0.3 scenario (assumptions must NOT contain time_grid)."""
    from .. import prepare_assumptions
    from ..economics import assumptions_economic_fingerprint
    from ..inputs import build_operating_path
    if isinstance(assumptions, dict) and 'time_grid' in assumptions:
        raise OperatingInputError(['the time_grid block is a separate input; the V0.3 '
                                   'assumptions object must not contain it'])
    a = prepare_assumptions(copy.deepcopy(assumptions))
    if scenario_name not in a['scenarios']:
        raise OperatingInputError([f'unknown scenario {scenario_name!r}'])
    path = build_operating_path(a, a['scenarios'][scenario_name])
    basis = dict(economic_inputs=assumptions_economic_fingerprint(a, scenario_name),
                 scenario=scenario_name)
    return allocate_operating(path, time_grid, a['company']['opening_cash'],
                              a['company']['minimum_cash'], basis)


def aggregate_to_grid(allocation, time_grid, acknowledge_partial_illustration=False):
    """Sum owned monthly flows into the ledger periods of the time grid. A grid
    coarser than the operating-input granularity is refused (TD3) unless explicitly
    acknowledged as a partial illustration (the literal True)."""
    if type(acknowledge_partial_illustration) is not bool:
        raise TypeError('acknowledge_partial_illustration must be True or False')
    allocation.verify(time_grid)          # same grid, exact coverage (no silent zero rows)
    g = operating_granularity_months(time_grid.operating)
    ok, reasons = grid_adequacy(time_grid.ledger_period_months,
                                [Clock('operating', 'operating_input', g)] if g else [],
                                time_grid.fiscal_year_end_month)
    if not ok and not acknowledge_partial_illustration:
        raise TimingRefusal(reasons)
    grid = accounting_grid(time_grid.closing, time_grid.horizon_end,
                           time_grid.ledger_period_months, time_grid.fiscal_year_end_month)
    rows = []
    for lp in grid:
        inside = [m for m in allocation.months if lp.period.intersect(m.owned)]
        if not inside or coverage_problems([m.owned for m in inside], lp.period):
            raise IdentityMismatchError(f'ledger period {lp.period.start}..{lp.period.end} is not '
                                        'covered exactly by the allocation')
        rows.append(dict(index=lp.index, start=lp.period.start, end=lp.period.end,
                         kind=lp.kind, fiscal_year=lp.fiscal_year,
                         **{k: sum(m.value(k) for m in inside) for k in ALL_FLOWS}))
    scope = 'partial_contract_illustration' if not ok else 'adequate'
    return dict(rows=rows, scope=scope, adequacy_reasons=reasons)
