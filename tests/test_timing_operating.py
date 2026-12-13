"""V065 T2: operating allocation, stubs, history and trailing measures, annual taxes
with supplied financing deductions. Expected values come from exact formulas
(Fractions) or independent recomputation, never from rounded displays."""
import copy
import datetime as dt
import random
import unittest
from fractions import Fraction

from credit_engine import forecast
from credit_engine.inputs import build_operating_path
from credit_engine.taxes import TaxLossSettings, apply_year, build_tax_loss
from credit_engine.timing.calendar import Period, fiscal_year_period
from credit_engine.timing.errors import (OperatingInputError, StaleTaxResultError, TaxInputError,
                                         TimingRefusal, TimingValidationError, UndefinedMetricError)
from credit_engine.timing.history import observations, trailing_measure
from credit_engine.timing.operating import aggregate_to_grid, allocate_scenario
from credit_engine.timing.taxes import TaxResultCache, compute_annual_taxes
from credit_engine.timing.time_grid import TimeGrid

from tests.timing_helpers import assumptions, time_grid_block

D = dt.date
REL = 1e-9


def close(a, b):
    return abs(a - b) <= REL * max(1.0, abs(a), abs(b))


def custom(revenue0=200.0, growth=0.0, margin=0.3, years=7, tax_loss=None, **op):
    a = assumptions()
    a['forecast_years'] = years
    a['company']['opening_revenue'] = revenue0
    if tax_loss is not None:
        a['company']['tax_loss_carryforward'] = tax_loss
    a['scenarios']['base']['market']['reference_rate'] = 0.04
    o = a['scenarios']['base']['operating']
    o.update(revenue_growth=growth, ebitda_margin=margin, cash_tax_rate=0.25)
    o.update(op)
    for name in list(a['scenarios']):
        if name != 'base':
            del a['scenarios'][name]
    return a


def grid(**kw):
    return TimeGrid(time_grid_block(**kw))


class TestAnnualEquivalentAllocation(unittest.TestCase):
    """Closing on a fiscal-year start, whole fiscal years, default weights: owned
    totals reproduce the legacy annual operating values (TD24 validation device)."""

    def test_matches_legacy_operating_rows(self):
        a = assumptions()
        rows = forecast(a, 'base').rows
        alloc = allocate_scenario(a, 'base', grid())
        self.assertEqual([y.stub for y in alloc.years], ['full'] * 7)
        pairs = (('revenue', 'revenue'), ('ebitda', 'ebitda'),
                 ('maintenance_capex', 'maintenance_capex'), ('growth_capex', 'growth_capex'),
                 ('working_capital_investment', 'working_capital'),
                 ('other_operating_cash_costs', 'other_operating_cash_costs'),
                 ('tax_d_and_a', 'tax_d_and_a'))
        for y, r in zip(alloc.years, rows):
            for ours, legacy in pairs:
                with self.subTest(year=y.fiscal_year, var=ours):
                    self.assertTrue(close(y.total(ours), r[legacy]), (y.total(ours), r[legacy]))

    def test_legacy_taxes_reproduced_with_legacy_deductions(self):
        for tax_loss in (None, dict(mode='carryforward', opening_balance=30.0,
                                    utilization_cap_pct=0.5, expiry_years=None)):
            a = custom(revenue0=100.0, growth=[0.1, 0.09, 0.08, 0.07, 0.06, 0.05, 0.05],
                       margin=[0.0, 0.33, 0.34, 0.34, 0.35, 0.35, 0.35], tax_loss=tax_loss)
            rows = forecast(a, 'base').rows
            g = grid()
            alloc = allocate_scenario(a, 'base', g)
            ded = {2027 + i: r['cash_interest'] + r['commitment_fees'] + r['pik_interest']
                   for i, r in enumerate(rows)}
            res = compute_annual_taxes(alloc, build_tax_loss(tax_loss), ded, g)
            for y, r in zip(res.years, rows):
                with self.subTest(tax=tax_loss is not None, year=y.fiscal_year):
                    self.assertTrue(close(y.taxable_income, r['taxable_income']))
                    self.assertTrue(close(y.taxes_paid, r['cash_taxes']))
                    self.assertTrue(close(y.nol_closing, r['nol_closing']))
                    self.assertEqual(y.payment_date, D(y.fiscal_year, 12, 31))


class TestStubAndSeasonality(unittest.TestCase):
    def test_t5a_day_weighted_stub(self):
        g = grid(closing_date='2027-03-18', horizon_end_date='2028-01-01')
        alloc = allocate_scenario(custom(), 'base', g)
        y = alloc.years[0]
        self.assertEqual(y.stub, 'first_stub')
        exact = 60.0 * 289 / 365
        self.assertTrue(close(y.total('ebitda'), exact))
        self.assertEqual(alloc.months[0].owned, Period(D(2027, 3, 18), D(2027, 4, 1)))
        self.assertEqual(alloc.months[0].owned_fraction, Fraction(14, 31))
        self.assertTrue(close(alloc.months[0].value('ebitda'), 60.0 * 14 / 365))
        self.assertTrue(close(y.annual_value('ebitda'), 60.0))      # full-year anchor kept

    def test_t5b_seasonal_stub_no_double_proration(self):
        w = [.05, .05, .06, .07, .08, .08, .09, .09, .09, .10, .11, .13]
        g = grid(closing_date='2027-03-18', horizon_end_date='2028-01-01',
                 operating=dict(seasonality=dict(revenue=dict(granularity='monthly', weights=w))))
        y = allocate_scenario(custom(), 'base', g).years[0]
        share = Fraction(6, 100) * Fraction(14, 31) + sum(Fraction(str(x)) for x in w[3:])
        self.assertTrue(close(y.total('ebitda'), 60.0 * float(share)))
        self.assertTrue(close(y.total('ebitda'), 60 * 0.8670967741935484))
        self.assertFalse(close(y.total('ebitda'), 60.0 * 289 / 365))
        self.assertFalse(close(y.total('ebitda'), 60.0 * float(share) * 289 / 365))

    def test_final_stub_and_non_calendar_fiscal_year(self):
        g = grid(closing_date='2026-08-15', horizon_end_date='2028-02-10', fiscal_year_end_month=6)
        alloc = allocate_scenario(custom(), 'base', g)
        self.assertEqual([y.fiscal_year for y in alloc.years], [2027, 2028])
        self.assertEqual([y.stub for y in alloc.years], ['first_stub', 'final_stub'])
        first, last = alloc.years
        own1 = (D(2027, 7, 1) - D(2026, 8, 15)).days
        own2 = (D(2028, 2, 10) - D(2027, 7, 1)).days
        self.assertTrue(close(first.total('revenue'), 200.0 * own1 / 365))
        self.assertTrue(close(last.total('revenue'), 200.0 * own2 / 366))       # FY2028 has Feb 29
        self.assertEqual(fiscal_year_period(2028, 6).days, 366)
        days = sum(m.owned.end.toordinal() - m.owned.start.toordinal() for m in alloc.months)
        self.assertEqual(days, (D(2028, 2, 10) - D(2026, 8, 15)).days)

    def test_quarterly_seasonality_split_by_day(self):
        g = grid(horizon_end_date='2028-01-01', operating=dict(seasonality=dict(
            revenue=dict(granularity='quarterly', weights=[0.125, 0.125, 0.25, 0.5]))))
        alloc = allocate_scenario(custom(revenue0=160.0, margin=0.25), 'base', g)
        q = [sum(m.value('ebitda') for m in alloc.months[3 * i:3 * i + 3]) for i in range(4)]
        for got, want in zip(q, (5.0, 5.0, 10.0, 20.0)):
            self.assertTrue(close(got, want))
        jan = alloc.months[0].value('revenue')
        self.assertTrue(close(jan, 160 * 0.125 * 31 / 90))

    def test_explicit_monthly_forecasts(self):
        vals = [10.0] * 11 + [90.0]
        g = grid(horizon_end_date='2028-01-01', operating=dict(monthly_forecasts=dict(
            revenue=dict(mode='shape_anchor', values_by_fiscal_year={'2027': vals}))))
        y = allocate_scenario(custom(), 'base', g).years[0]
        self.assertTrue(close(y.total('revenue'), 200.0))
        dec = allocate_scenario(custom(), 'base', g).months[-1]
        self.assertTrue(close(dec.value('revenue'), 200.0 * 90 / 200))
        ok = [200.0 / 12] * 12
        g2 = grid(horizon_end_date='2028-01-01', operating=dict(monthly_forecasts=dict(
            maintenance_capex=dict(mode='reconciled_values',
                                   values_by_fiscal_year={'2027': [x * 0.02 for x in ok]}))))
        self.assertTrue(close(allocate_scenario(custom(), 'base', g2).years[0]
                              .total('maintenance_capex'), 4.0))
        bad = grid(horizon_end_date='2028-01-01', operating=dict(monthly_forecasts=dict(
            revenue=dict(mode='reconciled_values', values_by_fiscal_year={'2027': [17.0] * 12}))))
        with self.assertRaises(OperatingInputError) as cm:
            allocate_scenario(custom(), 'base', bad)
        self.assertIn('not rescaled', str(cm.exception))

    def test_margin_profile_must_reconcile(self):
        good = [0.2] * 6 + [0.4] * 6
        g = grid(horizon_end_date='2028-01-01', operating=dict(margin_profile=dict(
            by_fiscal_year={'2027': good})))
        with self.assertRaises(OperatingInputError):      # day-weighted halves are unequal
            allocate_scenario(custom(), 'base', g)
        jan_jun = Fraction(181, 365)
        hi = float((Fraction(3, 10) - Fraction(2, 10) * jan_jun) / (1 - jan_jun))
        g = grid(horizon_end_date='2028-01-01', operating=dict(margin_profile=dict(
            by_fiscal_year={'2027': [0.2] * 6 + [hi] * 6})))
        y = allocate_scenario(custom(), 'base', g).years[0]
        self.assertTrue(close(y.total('ebitda'), 60.0))

    def test_working_capital_stock_profile(self):
        dev = [1.0, 2.0, 3.0, 1.0, 0.0, -1.0, -2.0, 0.0, 1.0, 2.0, 1.0, 0.0]
        g = grid(horizon_end_date='2028-01-01', operating=dict(working_capital_stock_profile=dict(
            by_fiscal_year={'2027': dev})))
        a = custom(growth=0.1, working_capital_pct_incremental_revenue=0.05)
        alloc = allocate_scenario(a, 'base', g)
        base = allocate_scenario(a, 'base', grid(horizon_end_date='2028-01-01'))
        self.assertTrue(close(alloc.years[0].total('working_capital_investment'),
                              base.years[0].total('working_capital_investment')))
        diffs = [m.value('working_capital_investment') - b.value('working_capital_investment')
                 for m, b in zip(alloc.months, base.months)]
        self.assertTrue(close(diffs[0], 1.0) and close(diffs[3], -2.0))
        with self.assertRaises(TimingValidationError):
            grid(horizon_end_date='2028-01-01', operating=dict(working_capital_stock_profile=dict(
                by_fiscal_year={'2027': dev[:-1] + [0.5]})))

    def test_stocks_carried_not_allocated(self):
        a = assumptions()
        alloc = allocate_scenario(a, 'base', grid())
        self.assertEqual(alloc.carried_stocks['opening_cash'], a['company']['opening_cash'])
        self.assertEqual(alloc.carried_stocks['minimum_cash'], a['company']['minimum_cash'])
        self.assertEqual(alloc.carried_stocks['opening_cash_date'], '2027-01-01')
        self.assertIn('opening and minimum cash carried as stocks (not allocated)', alloc.conventions)

    def test_forecast_must_cover_horizon(self):
        with self.assertRaises(OperatingInputError):
            allocate_scenario(custom(years=2), 'base',
                              grid(closing_date='2027-03-18', horizon_end_date='2029-06-01'))

    def test_missing_fiscal_year_in_inputs_rejected(self):
        with self.assertRaises(TimingValidationError):
            grid(horizon_end_date='2029-01-01', operating=dict(seasonality=dict(revenue=dict(
                granularity='monthly', weights_by_fiscal_year={'2027': [1 / 12] * 12}))))

    def test_shareable_components_exclude_taxes(self):
        alloc = allocate_scenario(assumptions(), 'base', grid())
        comp = alloc.shareable_components()[0]
        self.assertNotIn('taxes', ' '.join(comp))
        self.assertNotIn('nol', ' '.join(comp))
        self.assertTrue(close(comp['pre_financing_taxable_income'],
                              comp['ebitda'] - comp['other_operating_cash_costs']
                              - comp['tax_d_and_a']))
        with self.assertRaises(AttributeError):
            alloc.months = ()

    def test_randomised_allocations_reconcile(self):
        rng = random.Random(6510)
        for _ in range(60):
            start = D(2026, 1, 1) + dt.timedelta(days=rng.randrange(700))
            end = start + dt.timedelta(days=rng.randrange(40, 2000))
            fye = rng.randrange(1, 13)
            w = [rng.random() for _ in range(12)]
            w = [x / sum(w) for x in w]
            w[-1] = 1.0 - sum(w[:-1])
            op = rng.choice([{}, dict(seasonality=dict(revenue=dict(granularity='monthly',
                                                                     weights=w)))])
            g = grid(closing_date=start.isoformat(), horizon_end_date=end.isoformat(),
                     fiscal_year_end_month=fye, operating=op)
            a = custom(growth=rng.uniform(-0.2, 0.3), margin=rng.uniform(-0.1, 0.6),
                       years=len(g.owned_fiscal_years()))
            path = build_operating_path(a, a['scenarios']['base'])
            with self.subTest(start=start, end=end, fye=fye, seasonal=bool(op)):
                alloc = allocate_scenario(a, 'base', g)
                owned_days = sum((m.owned.end - m.owned.start).days for m in alloc.months)
                self.assertEqual(owned_days, (end - start).days)
                for y, py in zip(alloc.years, path):
                    if op:      # independent: Sigma annual x w_m x o_m over owned months
                        ref = sum(py.revenue * w[m.fiscal_month - 1] * float(m.owned_fraction)
                                  for m in alloc.months if m.fiscal_year == y.fiscal_year)
                    else:       # day-weighted: annual x owned days / fiscal-year days
                        ref = py.revenue * y.owned.days / y.period.days
                    self.assertTrue(close(y.total('revenue'), ref), (y.total('revenue'), ref))
                    self.assertTrue(close(y.total('ebitda'), y.total('revenue') * y.ebitda_margin))


class TestGridAggregation(unittest.TestCase):
    def test_quarterly_aggregation_and_refusal(self):
        alloc = allocate_scenario(assumptions(), 'base', grid(ledger_period_months=3))
        out = aggregate_to_grid(alloc, grid(ledger_period_months=3))
        self.assertEqual(len(out['rows']), 28)
        self.assertTrue(close(sum(r['revenue'] for r in out['rows'][:4]), alloc.years[0].total('revenue')))
        seasonal = grid(ledger_period_months=3, operating=dict(seasonality=dict(revenue=dict(
            granularity='monthly', weights=[1 / 12] * 12))))
        alloc2 = allocate_scenario(assumptions(), 'base', seasonal)
        with self.assertRaises(TimingRefusal):
            aggregate_to_grid(alloc2, seasonal)
        self.assertEqual(aggregate_to_grid(alloc2, seasonal, acknowledge_partial_illustration=True)
                         ['scope'], 'partial_contract_illustration')
        with self.assertRaises(TypeError):
            aggregate_to_grid(alloc2, seasonal, acknowledge_partial_illustration='yes')


def t4_setup(with_history=True):
    """Reference case T4: quarterly EBITDA 20,22,25,30 | 21,23,26,32 and pre-closing
    quarters 18, 19, 19.5, 20.5."""
    q1, q2 = [20, 22, 25, 30], [21, 23, 26, 32]
    a = custom(revenue0=400.0, growth=[388 / 400 - 1, 408 / 388 - 1] + [0.0] * 5, margin=0.25)
    hist = [dict(metric='ebitda', start=s, end=e, value=v, availability_date='2027-02-14')
            for s, e, v in (('2026-01-01', '2026-04-01', 18.0), ('2026-04-01', '2026-07-01', 19.0),
                            ('2026-07-01', '2026-10-01', 19.5), ('2026-10-01', '2027-01-01', 20.5))]
    g = grid(horizon_end_date='2029-01-01', history=hist if with_history else [], operating=dict(
        seasonality=dict(revenue=dict(granularity='quarterly', weights_by_fiscal_year={
            '2027': [x / 97 for x in q1], '2028': [x / 102 for x in q2]}))))
    return a, g


class TestHistoryAndTrailingMeasures(unittest.TestCase):
    def measure(self, g, alloc, end, **kw):
        return trailing_measure('ebitda', end, 12, closing=g.closing, horizon_end=g.horizon_end,
                                history=observations(g.history), post_closing=alloc.series('ebitda'),
                                **kw)

    def test_t4_ttm_values(self):
        a, g = t4_setup()
        alloc = allocate_scenario(a, 'base', g)
        ends = ['2027-04-01', '2027-07-01', '2027-10-01', '2028-01-01', '2028-04-01',
                '2028-07-01', '2028-10-01', '2029-01-01']
        want = [79.0, 82.0, 87.5, 97.0, 98.0, 99.0, 100.0, 102.0]
        for e, w in zip(ends, want):
            m = self.measure(g, alloc, e)
            with self.subTest(end=e):
                self.assertTrue(m.defined)
                self.assertTrue(close(m.value, w), (m.value, w))
        first = self.measure(g, alloc, '2027-04-01')
        self.assertEqual(first.source, 'history_and_allocation')
        self.assertEqual(first.latest_history_availability, D(2027, 2, 14))
        self.assertEqual(self.measure(g, alloc, '2028-01-01').source, 'allocation_only')

    def test_missing_history_is_undefined_not_zero(self):
        a, g = t4_setup(with_history=False)
        alloc = allocate_scenario(a, 'base', g)
        for e in ('2027-04-01', '2027-07-01', '2027-10-01'):
            m = self.measure(g, alloc, e)
            self.assertFalse(m.defined)
            self.assertIsNone(m.value)
            self.assertEqual(m.reason, 'insufficient_history')
            with self.assertRaises(UndefinedMetricError):
                float(m)
            with self.assertRaises(UndefinedMetricError):
                m.require()
            with self.assertRaises(UndefinedMetricError):
                bool(m)
            with self.assertRaises(TypeError):
                m + 1
        self.assertTrue(close(self.measure(g, alloc, '2028-01-01').value, 97.0))

    def test_granularity_mismatch_not_interpolated(self):
        a, g = t4_setup()
        alloc = allocate_scenario(a, 'base', g)
        m = self.measure(g, alloc, '2027-03-01')          # needs Mar 2026..Jan 2027 history
        self.assertFalse(m.defined)
        self.assertEqual(m.reason, 'history_granularity_mismatch')

    def test_post_closing_window_must_align_and_stay_in_horizon(self):
        a, g = t4_setup()
        alloc = allocate_scenario(a, 'base', g)
        mid = self.measure(g, alloc, '2028-03-15')
        self.assertFalse(mid.defined)
        self.assertEqual(mid.reason, 'post_closing_window_not_on_record_boundary')
        beyond = self.measure(g, alloc, '2029-04-01')
        self.assertEqual(beyond.reason, 'window_beyond_horizon')

    def test_exact_partial_month_history_at_mid_month_closing(self):
        hist = [dict(metric='ebitda', start='2026-03-18', end='2027-03-01', value=50.0,
                     availability_date='2027-04-15'),
                dict(metric='ebitda', start='2027-03-01', end='2027-03-18', value=1.5,
                     availability_date='2027-04-15')]
        g = grid(closing_date='2027-03-18', horizon_end_date='2028-04-01', history=hist)
        alloc = allocate_scenario(custom(), 'base', g)
        m = trailing_measure('ebitda', '2028-03-18', 12, closing=g.closing,
                             horizon_end=g.horizon_end, history=observations(g.history),
                             post_closing=alloc.series('ebitda'))
        self.assertEqual(m.reason, 'post_closing_window_not_on_record_boundary')
        at_close = trailing_measure('ebitda', '2027-03-18', 12, closing=g.closing,
                                    horizon_end=g.horizon_end, history=observations(g.history),
                                    post_closing=alloc.series('ebitda'))
        self.assertTrue(at_close.defined)
        self.assertTrue(close(at_close.value, 51.5))
        g2 = grid(closing_date='2027-03-18', horizon_end_date='2028-04-01', history=hist[:1])
        gap = trailing_measure('ebitda', '2027-03-18', 12, closing=g2.closing,
                               horizon_end=g2.horizon_end, history=observations(g2.history),
                               post_closing=alloc.series('ebitda'))
        self.assertEqual(gap.reason, 'insufficient_history')

    def test_fallback_hierarchy(self):
        a, g0 = t4_setup(with_history=False)
        contract = [dict(metric='ebitda', window_end='2027-04-01', months=12, value=80.0,
                         source_reference='credit agreement s.1.1 pro forma LTM')]
        fb = [dict(metric='ebitda', window_end='2027-04-01', months=12, value=81.0,
                   label='management accounts LTM (analyst fallback)', accepted=True,
                   kind='analyst_fallback'),
              dict(metric='ebitda', window_end='2027-07-01', months=12, value=83.0,
                   label='analyst fallback', accepted=True, kind='analyst_fallback')]
        g = TimeGrid(dict(g0.block(), history_fallbacks=fb))
        alloc = allocate_scenario(a, 'base', g)
        m1 = self.measure(g, alloc, '2027-04-01', contract_stated=contract,
                          fallbacks=g.history_fallbacks)
        self.assertEqual((m1.source, m1.value, m1.reason), ('contract_stated', 80.0,
                                                            'insufficient_history'))
        m2 = self.measure(g, alloc, '2027-07-01', contract_stated=contract,
                          fallbacks=g.history_fallbacks)
        self.assertEqual((m2.source, m2.value), ('analyst_fallback', 83.0))
        self.assertEqual(m2.label, 'analyst fallback')
        m3 = self.measure(g, alloc, '2027-10-01', contract_stated=contract,
                          fallbacks=g.history_fallbacks)
        self.assertFalse(m3.defined)
        hist_g = t4_setup()[1]
        m4 = self.measure(hist_g, allocate_scenario(a, 'base', hist_g), '2027-04-01',
                          contract_stated=contract, fallbacks=fb)
        self.assertEqual((m4.source, m4.value), ('history_and_allocation', 79.0))


class TestTaxes(unittest.TestCase):
    NOL20 = dict(mode='carryforward', opening_balance=20.0, utilization_cap_pct=0.5,
                 expiry_years=None)

    def stub_case(self, accept=True, deduction_shift=0.0):
        conv = dict(stub_year_counts_as_vintage_year=True) if accept else {}
        g = grid(closing_date='2027-03-18', horizon_end_date='2029-01-01',
                 accepted_conventions=conv)
        a = custom(tax_loss=self.NOL20)
        alloc = allocate_scenario(a, 'base', g)
        pre = alloc.shareable_components()[0]['pre_financing_taxable_income']
        ded = {2027: pre - 10.0 + deduction_shift, 2028: 0.0}
        return a, g, alloc, ded

    def test_t5c_stub_nol_no_double_proration(self):
        a, g, alloc, ded = self.stub_case()
        y = compute_annual_taxes(alloc, build_tax_loss(self.NOL20), ded, g).years[0]
        self.assertEqual(y.stub, 'first_stub')
        self.assertTrue(close(y.taxable_income, 10.0))
        self.assertTrue(close(y.nol_used, 5.0))
        self.assertTrue(close(y.taxes_paid, 1.25))
        self.assertTrue(close(y.nol_closing, 15.0))
        self.assertEqual(y.payment_date, D(2027, 12, 31))
        prorated = min(20.0, 0.5 * 289 / 365 * 10.0)           # the rejected double reduction
        self.assertFalse(close(y.nol_used, prorated))
        self.assertTrue(close((10.0 - prorated) * 0.25, 1.5102739726027399))

    def test_stub_vintage_convention_must_be_accepted(self):
        a, g, alloc, ded = self.stub_case(accept=False)
        with self.assertRaises(TaxInputError) as cm:
            compute_annual_taxes(alloc, build_tax_loss(self.NOL20), ded, g)
        self.assertIn('stub_year_counts_as_vintage_year', str(cm.exception))
        res = compute_annual_taxes(alloc, build_tax_loss(None), ded, g)   # legacy mode: no NOL
        self.assertTrue(close(res.years[0].taxes_paid, 2.5))

    def test_fiscal_year_vintage_expiry(self):
        settings = TaxLossSettings('carryforward', 1.0, 2, ((0, 4.0), (-1, 3.0)))
        g = grid(closing_date='2027-03-18', horizon_end_date='2030-01-01',
                 accepted_conventions=dict(stub_year_counts_as_vintage_year=True))
        alloc = allocate_scenario(custom(), 'base', g)
        pre = [c['pre_financing_taxable_income'] for c in alloc.shareable_components()]
        ded = {2027: pre[0] + 5.0, 2028: pre[1] - 1.0, 2029: pre[2] - 1.0}   # TI -5, +1, +1
        res = compute_annual_taxes(alloc, settings, ded, g)
        ys = res.years
        # 2027 (forecast year 1, a stub): loss 5 generates vintage 1; vintage -1 expires
        # (generated -1 + 2 <= 1); vintage 0 survives.
        self.assertTrue(close(ys[0].nol_expired, 3.0))
        self.assertTrue(close(ys[0].nol_closing, 9.0))
        # 2028 (year 2): uses 1 (oldest first, vintage 0); vintage 0 (0 + 2 <= 2) expires 3.
        self.assertTrue(close(ys[1].nol_used, 1.0))
        self.assertTrue(close(ys[1].nol_expired, 3.0))
        self.assertTrue(close(ys[1].nol_closing, 5.0))
        state = [[-1, 3.0], [0, 4.0]]
        for i, ti in enumerate((-5.0, 1.0, 1.0)):
            _, fields, state = apply_year(settings, state, i + 1, ti, 0.25)
            self.assertTrue(close(fields['nol_closing'], ys[i].nol_closing))

    def test_annual_netting_t11(self):
        g = grid(horizon_end_date='2028-01-01')
        a = custom(tax_loss=self.NOL20)
        alloc = allocate_scenario(a, 'base', g)
        pre = alloc.shareable_components()[0]['pre_financing_taxable_income']
        res = compute_annual_taxes(alloc, build_tax_loss(self.NOL20), {2027: pre - 30.0}, g)
        y = res.years[0]
        self.assertTrue(close(y.taxes_paid, 3.75) and close(y.nol_closing, 5.0))
        # the rejected per-quarter application would give 5.00 / 10
        st, paid = [[0, 20.0]], 0.0
        for q, ti in enumerate((-10.0, 5.0, 15.0, 20.0)):
            t, _, st = apply_year(build_tax_loss(self.NOL20), st, 1, ti, 0.25)
            paid += t
        self.assertTrue(close(paid, 5.0))
        self.assertFalse(close(paid, y.taxes_paid))

    def test_horizon_provision_is_noncash_and_separate(self):
        g = grid(horizon_end_date='2028-07-01')
        a = custom(tax_loss=self.NOL20)
        alloc = allocate_scenario(a, 'base', g)
        pre = [c['pre_financing_taxable_income'] for c in alloc.shareable_components()]
        res = compute_annual_taxes(alloc, build_tax_loss(self.NOL20),
                                   {2027: pre[0] - 30.0, 2028: pre[1] - 20.0}, g)
        y1, y2 = res.years
        self.assertEqual((y1.status, y2.status), ('finalized', 'horizon_provision'))
        self.assertEqual(y2.taxes_paid, 0.0)
        self.assertIsNone(y2.payment_date)
        self.assertTrue(close(y2.horizon_tax_provision, (20.0 - 5.0) * 0.25))   # uses NOL 5
        self.assertTrue(close(y2.nol_closing, 5.0))              # finalized state unchanged
        self.assertEqual(res.closing_nol_state, ((0, 5.0),))
        self.assertTrue(close(res.total_taxes_paid(), 3.75))

    def test_different_deductions_give_different_taxes_and_no_stale_reuse(self):
        g = grid(horizon_end_date='2029-01-01')
        a = custom(tax_loss=self.NOL20)
        alloc = allocate_scenario(a, 'base', g)
        s = build_tax_loss(self.NOL20)
        r1 = compute_annual_taxes(alloc, s, {2027: 20.0, 2028: 20.0}, g)
        r2 = compute_annual_taxes(alloc, s, {2027: 30.0, 2028: 25.0}, g)
        self.assertNotEqual(r1.total_taxes_paid(), r2.total_taxes_paid())
        with self.assertRaises(StaleTaxResultError):
            r1.verify_for(alloc, {2027: 30.0, 2028: 25.0}, s)
        with self.assertRaises(StaleTaxResultError):
            r1.verify_for(alloc, {2027: 20.0, 2028: 20.0}, build_tax_loss(None))
        r1.verify_for(alloc, {'2027': 20.0, '2028': 20.0}, s)
        cache = TaxResultCache()
        c1 = cache.get_or_compute(alloc, s, {2027: 20.0, 2028: 20.0}, g)
        c2 = cache.get_or_compute(alloc, s, {2027: 30.0, 2028: 25.0}, g)
        self.assertEqual(len(cache), 2)
        self.assertEqual(c1.fingerprint, r1.fingerprint)
        self.assertEqual(c2.fingerprint, r2.fingerprint)

    def test_invalid_deductions_and_grid_mismatch(self):
        g = grid(horizon_end_date='2029-01-01')
        alloc = allocate_scenario(custom(), 'base', g)
        s = build_tax_loss(None)
        for bad in ({2027: 1.0}, {2027: 1.0, 2028: 1.0, 2029: 1.0}, {2027: -1.0, 2028: 0.0},
                    {2027: float('nan'), 2028: 0.0}, {'x': 1.0, 2028: 0.0}, [1.0, 2.0],
                    {2027: 1.0, '2027': 1.0, 2028: 0.0}):
            with self.subTest(bad=bad), self.assertRaises(TaxInputError):
                compute_annual_taxes(alloc, s, bad, g)
        with self.assertRaises(TaxInputError):
            compute_annual_taxes(alloc, s, {2027: 0.0, 2028: 0.0}, grid(horizon_end_date='2029-01-01',
                                                                       ledger_period_months=3))

    def test_instalments_refused(self):
        for t in ('installments', 'instalments', 'ytd_true_up'):
            with self.subTest(t=t), self.assertRaises(TimingValidationError):
                grid(tax_payment_timing=t)


if __name__ == '__main__':
    unittest.main()
