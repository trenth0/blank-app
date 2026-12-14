"""Synthetic builders for the V065 dated-engine tests (synthetic data only)."""
import copy

from credit_engine.contracts import financing_to_contract
from credit_engine.inputs import PathYear, RefinancingMarket
from credit_engine.taxes import TaxLossSettings
from credit_engine.timing.contract_time import ContractTiming
from credit_engine.timing.feed import custom_feed
from credit_engine.timing.ledger import DatedContract, run_dated
from credit_engine.timing.operating import allocate_operating
from credit_engine.timing.time_grid import TimeGrid
from tests.timing_helpers import time_grid_block

CLOSED_MARKET = RefinancingMarket(4.0, 2.0, 0.05, 5, False)
OPEN_MARKET = RefinancingMarket(4.0, 2.0, 0.05, 5, True)
NO_TAX = TaxLossSettings()


def conv(*names):
    values = {'phase_order': 'V065-P0-P9', 'amortization_instalments': 'equal_per_regular_period',
              'segment_allocation_30_360': 'cumulative_from_period_start',
              'revolver_cash_management': 'restore_minimum_and_repay_at_ledger_period_ends',
              'replacement_timing': 'inherit_from_replaced_facility',
              'tax_settlement_timing': 'first_day_after_fiscal_year_end'}
    names = tuple(names) + (() if 'tax_settlement_timing' in names else ('tax_settlement_timing',))
    return {n: dict(value=values[n], accepted_by='test analyst', reason='synthetic test case')
            for n in names}


ALL_T4A = ('phase_order', 'amortization_instalments', 'segment_allocation_30_360',
           'tax_settlement_timing')
ALL = ALL_T4A + ('revolver_cash_management', 'replacement_timing')


def revolver(fid='R', commitment=50.0, spread=0.08, fee=0.005, drawn=0.0, maturity_year=3,
             repayment_priority=1, recovery_priority=1, lender_share=0.0, renew=False,
             replacement=None):
    rep = dict(lender_share=0.0, renew=renew)
    rep.update(replacement or {})
    return dict(id=fid, type='revolver', label=fid, opening_principal=drawn, commitment=commitment,
                cash_spread=spread, rate_floor=0.0, commitment_fee=fee, maturity_year=maturity_year,
                repayment_priority=repayment_priority, recovery_priority=recovery_priority,
                lender_share=lender_share, replacement=rep)


def term_loan(fid='A', principal=100.0, spread=0.05, floor=0.0, amort=0.0, pik=0.0, maturity_year=2,
              repayment_priority=1, recovery_priority=1, lender_share=0.5):
    f = dict(id=fid, type='term_loan', label=fid, opening_principal=principal, cash_spread=spread,
             rate_floor=floor, amortization_pct=amort, maturity_year=maturity_year,
             repayment_priority=repayment_priority, recovery_priority=recovery_priority,
             lender_share=lender_share, replacement=dict(lender_share=0.0))
    if pik:
        f['pik_rate'] = pik
    return f


def financing(facilities, sweep=('none', 0.0), shortfall='all_or_nothing', method='refinancing_first'):
    return dict(cash_sweep=dict(method=sweep[0], pct=sweep[1]), repay_revolver_from_excess_cash=True,
                maturity_funding=dict(method=method), maturity_shortfall_treatment=shortfall,
                facilities=facilities)


def version(fin, years):
    return financing_to_contract(fin, 'case', years)


def sched(freq, anchor, roll='eom', first='none', final='none'):
    return dict(frequency_months=freq, anchor=anchor, roll=roll, first_stub=first, final_stub=final)


def fac_timing(funding, maturity, day_count, interest, reset=None, amortization=None, pik=None,
               fee=None):
    d = dict(funding_date=funding, maturity_date=maturity, day_count=day_count,
             interest_payment=interest,
             rate_reset=reset or dict(frequency_months=interest['frequency_months'],
                                      convention='in_advance', lookback_days=0))
    if amortization:
        d['amortization'] = amortization
    if pik:
        d['pik_capitalization'] = dict(rule=pik)
    if fee:
        d['fee_payment'] = fee
    return d


def timing(v, facilities, reporting=(3, 0), sweep_timing=None, event_order=None):
    doc = dict(timing_schema_version='V065-CONTRACT-3', contract_id=v.contract_id,
               base_version_fingerprint=v.version_fingerprint,
               calendar=dict(business_day_adjustment='unadjusted', holiday_calendar=None),
               facilities=facilities,
               reporting=dict(measurement_frequency_months=reporting[0], lag_days=reporting[1]))
    if sweep_timing:
        doc['cash_sweep'] = dict(measurement_frequency_months=sweep_timing[0],
                                 payment_lag_days=sweep_timing[1])
    if event_order:
        doc['event_order'] = event_order
    return ContractTiming(doc, v)


def grid(closing, horizon_end, ledger=1, fye=12, **kw):
    return TimeGrid(time_grid_block(closing_date=closing, horizon_end_date=horizon_end,
                                    ledger_period_months=ledger, fiscal_year_end_month=fye, **kw))


def py(year, revenue=0.0, margin=1.0, other=0.0, capex=0.0, wc=0.0, tax_rate=0.0, tax_da=0.0,
       rate=0.0):
    return PathYear(year=year, revenue=revenue, ebitda=revenue * margin,
                    other_operating_cash_costs=other, tax_d_and_a=tax_da,
                    maintenance_capex=capex, growth_capex_planned=0.0, growth_capex=0.0,
                    working_capital_investment=wc, cash_tax_rate=tax_rate, reference_rate=rate)


def feed(g, path_years, rates, opening_cash=0.0, minimum_cash=0.0, label='case'):
    """`rates`: a number (every month), a dict {'YYYY-MM': rate} with a default under
    None, or a callable(month_start) -> rate."""
    alloc = allocate_operating(path_years, g, opening_cash, minimum_cash)
    months = []
    from credit_engine.timing.calendar import fiscal_year_period, next_month_start
    for fy in g.owned_fiscal_years():
        p = fiscal_year_period(fy, g.fiscal_year_end_month)
        d = p.start
        while d < p.end:
            if callable(rates):
                r = rates(d)
            elif isinstance(rates, dict):
                r = rates.get(d.strftime('%Y-%m'), rates.get(None))
            else:
                r = rates
            months.append((d, float(r)))
            d = next_month_start(d)
    return custom_feed(alloc, months, g, label)


def run(fin, years, fac_timings, g, fd, conventions=ALL_T4A, tax=NO_TAX, market=CLOSED_MARKET,
        reporting=(3, 0), diagnostics=False, **kw):
    v = version(fin, years)
    t = timing(v, fac_timings, reporting=reporting)
    dc = DatedContract(v, t, g, conv(*conventions), **kw)
    return run_dated(dc, fd, g, tax, market, ordering_diagnostics=diagnostics)


def edited(d, fn):
    d = copy.deepcopy(d)
    fn(d)
    return d
