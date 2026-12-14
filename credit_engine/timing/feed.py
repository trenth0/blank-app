"""V065 T3/T4: the operating and market feed of ONE path on a time grid.

A PathFeed is what the dated debt engine reads: monthly owned operating flows (a T2
OperatingAllocation, financing-independent) and one monthly reference-rate path
(TD12: one reference path; a rate observed on date d is the value of d's calendar
month). Three constructors:

* scenario_feed  - deterministic scenario: T2 allocation; each month's reference rate
                   equals the fiscal year's annual value (zero intra-year volatility).
* path_feed      - one path of a verified SubannualPathSet (T3): T2 allocation of the
                   path's annual values, with revenue and EBITDA replaced by the path's
                   intra-year values (x owned fraction) and the path's monthly rates.
* custom_feed    - explicit monthly rates for reference cases (synthetic).

Immutable; the fingerprint covers the allocation fingerprint, every monthly rate and
the provenance. Feeds are shared across contract structures (common random numbers):
nothing in a feed depends on financing.
"""
import datetime as _dt
import math
from types import MappingProxyType

from .calendar import fiscal_year_period, next_month_start
from .errors import IdentityMismatchError, OperatingInputError
from .identity import fingerprint, readonly
from .operating import FiscalYearRecord, MonthRecord, OperatingAllocation, allocate_operating


class PathFeed:
    def __init__(self, allocation, monthly_rates, time_grid, provenance):
        allocation.verify(time_grid)
        rates = []
        for d, r in monthly_rates:
            if isinstance(r, bool) or not isinstance(r, (int, float)) or not math.isfinite(r):
                raise OperatingInputError([f'reference rate for {d} must be a finite number '
                                           f'(not bool, text or NaN/inf), got {r!r}'])
            rates.append((d if isinstance(d, _dt.date) else _dt.date.fromisoformat(d), float(r)))
        rates = tuple(rates)
        expected = []
        fye = time_grid.fiscal_year_end_month
        for fy in time_grid.owned_fiscal_years():
            p = fiscal_year_period(fy, fye)
            d = p.start
            while d < p.end:
                expected.append(d)
                d = next_month_start(d)
        if [d for d, _ in rates] != expected:
            raise OperatingInputError(['monthly_rates must give one rate per calendar month of '
                                       'every owned fiscal year, in order, keyed by month start'])
        object.__setattr__(self, 'allocation', allocation)
        object.__setattr__(self, '_rates', MappingProxyType(dict(rates)))
        object.__setattr__(self, 'rate_months', rates)
        object.__setattr__(self, 'time_grid_fingerprint', time_grid.fingerprint)
        object.__setattr__(self, 'provenance', readonly(provenance))
        object.__setattr__(self, 'fingerprint', self._derive())

    def _derive(self):
        return fingerprint(dict(allocation=self.allocation.fingerprint,
                                rates=[[d.isoformat(), repr(r)] for d, r in self.rate_months],
                                time_grid=self.time_grid_fingerprint,
                                provenance=dict(self.provenance)))

    def __setattr__(self, name, value):
        raise AttributeError('PathFeed is immutable')

    def __delattr__(self, name):
        raise AttributeError('PathFeed is immutable')

    def verify(self, time_grid):
        self.allocation.verify(time_grid)
        if self.time_grid_fingerprint != time_grid.fingerprint or \
                self._derive() != self.fingerprint or dict(self._rates) != dict(self.rate_months):
            raise IdentityMismatchError('path feed does not match its fingerprint or time grid')
        return self

    def rate_on(self, d):
        """Reference value observed on date d (its calendar month's value)."""
        key = _dt.date(d.year, d.month, 1)
        if key not in self._rates:
            raise OperatingInputError([f'no reference rate for {d} (outside the owned fiscal '
                                       'years)'])
        return self._rates[key]


def scenario_feed(assumptions, scenario_name, time_grid):
    from .operating import allocate_scenario
    from .. import prepare_assumptions
    from ..inputs import build_operating_path
    import copy
    alloc = allocate_scenario(assumptions, scenario_name, time_grid)
    a = prepare_assumptions(copy.deepcopy(assumptions))
    path = build_operating_path(a, a['scenarios'][scenario_name])
    return PathFeed(alloc, _annual_rates(path, time_grid), time_grid,
                    dict(kind='deterministic_scenario', scenario=scenario_name,
                         rate_aggregate='annual value in every month (zero intra-year '
                                        'volatility; day-weighted aggregate exact, TD39)'))


def _annual_rates(path_years, time_grid):
    out = []
    fye = time_grid.fiscal_year_end_month
    for i, fy in enumerate(time_grid.owned_fiscal_years()):
        p = fiscal_year_period(fy, fye)
        d = p.start
        while d < p.end:
            out.append((d, path_years[i].reference_rate))
            d = next_month_start(d)
    return out


def custom_feed(allocation, monthly_rates, time_grid, label):
    return PathFeed(allocation, monthly_rates, time_grid,
                    dict(kind='custom_reference_case', label=str(label)))


def path_feed(sub, parent, time_grid, index):
    """Feed for path `index` of a verified SubannualPathSet bound to `parent`."""
    sub.require_binding(parent, time_grid)
    if not 0 <= index < sub.path_count:
        raise IndexError(f'path index {index} out of range')
    py = parent.operating_path(index)
    company = parent.metadata['inputs']['company']
    base = allocate_operating(py, time_grid, company['opening_cash'], company['minimum_cash'])
    arr = sub.arrays
    rev, ebt, rate = arr['revenue'][index], arr['ebitda'][index], arr['reference_rate'][index]
    fy_index = {fy: k for k, fy in enumerate(sub.fiscal_years)}
    months = []
    totals = {}
    shares = {}
    for m in base.months:
        y, k = fy_index[m.fiscal_year], m.fiscal_month - 1
        frac = float(m.owned_fraction)
        new = dict(m.values)
        new['revenue'] = float(rev[y, k]) * frac
        new['ebitda'] = float(ebt[y, k]) * frac
        vals = tuple((name, new[name]) for name, _ in m.values)
        months.append(MonthRecord(m.fiscal_year, m.forecast_year, m.fiscal_month, m.month_start,
                                  m.owned, m.owned_fraction, vals))
        t = totals.setdefault(m.fiscal_year, {'revenue': 0.0, 'ebitda': 0.0})
        t['revenue'] += new['revenue']
        t['ebitda'] += new['ebitda']
        shares[m.fiscal_year] = shares.get(m.fiscal_year, 0.0) + \
            float(arr['revenue_share'][index][y, k]) * frac
    years = []
    for yr in base.years:
        ot = dict(yr.owned_totals)
        ot.update(totals[yr.fiscal_year])
        osh = dict(yr.owned_shares)
        osh['revenue'] = shares[yr.fiscal_year]
        years.append(FiscalYearRecord(yr.fiscal_year, yr.forecast_year, yr.period, yr.owned,
                                      yr.stub, yr.annual, tuple(ot.items()), tuple(osh.items()),
                                      yr.cash_tax_rate, yr.ebitda_margin))
    conventions = sorted(set(base.conventions) | {
        'revenue and ebitda: V065-PATHS-1 intra-year path values x owned fraction'})
    basis = dict(base.basis, subannual_path_set=sub.fingerprint,
                 path_id=parent.path_ids[index], path_index=index)
    alloc = OperatingAllocation(months, years, dict(base.carried_stocks), conventions, basis)
    rates = []
    for y, layout in enumerate(sub.metadata['layout']):
        for k, mo in enumerate(layout['months']):
            rates.append((mo['month_start'], float(rate[y, k])))
    return PathFeed(alloc, rates, time_grid,
                    dict(kind='subannual_path', subannual_path_set=sub.fingerprint,
                         parent_path_set=sub.parent_fingerprint, path_id=parent.path_ids[index]))


__all__ = ['PathFeed', 'custom_feed', 'path_feed', 'scenario_feed']
