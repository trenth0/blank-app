"""V065 T4b: revolvers, commitment fees, sweeps, maturities, refinancing on released LTM,
replacement and lender exit - reference cases T6, T7, T10, T14a and full-structure legacy
equivalence. Synthetic data only."""
import copy
import datetime as dt
import unittest

from credit_engine import forecast, load_assumptions
from credit_engine.inputs import RefinancingMarket, build_company, build_market
from credit_engine.taxes import TaxLossSettings
from credit_engine.timing.feed import scenario_feed
from credit_engine.timing.ledger import (DatedContract, FiscalYearEndTimingRefusal,
                                         RefinancingInputRefusal, run_dated)
from tests.dated_helpers import (ALL, CLOSED_MARKET, conv, fac_timing, feed, financing, grid, py,
                                 revolver, run, sched, term_loan, timing, version)
from tests.helpers import SHIPPED_ASSUMPTIONS

D = dt.date


def monthly(values, other=None, years=('2027',)):
    vals = {y: list(values) for y in years}
    op = dict(monthly_forecasts=dict(revenue=dict(mode='reconciled_values',
                                                  values_by_fiscal_year=vals)))
    if other:
        op['monthly_forecasts']['other_operating_cash_costs'] = dict(
            mode='reconciled_values', values_by_fiscal_year={y: list(other) for y in years})
    return op


# ------------------------------------------------------------------ T6
class TestT6RevolverDrawsRepaymentsFees(unittest.TestCase):
    def setUp(self):
        rev = [0, 0, 2, 6, 4, 0, 0, 0, 0, 0, 0, 0]
        oth = [4, 3, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0]
        g = grid('2027-01-01', '2027-07-02', operating=monthly(rev, oth))
        fd = feed(g, [py(1, revenue=12.0, other=8.0)], 0.0, opening_cash=5.0, minimum_cash=5.0)
        fin = financing([revolver(commitment=50.0, spread=0.08, fee=0.005, maturity_year=3)])
        ft = {'R': fac_timing('2027-01-01', '2029-01-01', '30E/360_ISDA',
                              sched(1, '2029-01-01', 'same_day'),
                              fee=sched(1, '2029-01-01', 'same_day'))}
        self.r = run(fin, 1, ft, g, fd, conventions=ALL)

    def test_reference_table(self):
        r = self.r
        self.assertEqual(r.status, 'performing')
        cash = {x['date']: x['closing_cash'] for x in r.ledger}
        expected = {D(2027, 2, 1): 5.0, D(2027, 3, 1): 5.0, D(2027, 4, 1): 5.0,
                    D(2027, 5, 1): 5.815295, D(2027, 6, 1): 9.794462, D(2027, 7, 1): 8.773629}
        for d, v in expected.items():
            self.assertAlmostEqual(cash[d], v, places=6)
        draws = {e['date']: e['amount'] for e in r.events_of('revolver_draw')}
        self.assertAlmostEqual(draws[D(2027, 2, 1)], 4.020833, places=6)
        self.assertAlmostEqual(draws[D(2027, 3, 1)], 3.045964, places=6)
        repaid = {e['date']: e['amount'] for e in r.events_of('revolver_repayment')}
        self.assertAlmostEqual(repaid[D(2027, 4, 1)], 1.934999, places=6)
        self.assertAlmostEqual(repaid[D(2027, 5, 1)], 5.131798, places=6)
        self.assertAlmostEqual(r.total('interest_paid'), 0.108130, places=6)
        self.assertAlmostEqual(r.total('commitment_fee_paid'), 0.118242, places=6)
        self.assertEqual(r.closing_state['facilities']['R']['principal'], 0.0)

    def test_must_fail(self):
        r = self.r
        fees = [e['amount'] for e in r.events_of('commitment_fee_paid')]
        self.assertNotAlmostEqual(fees[1], 50 * 0.005 / 12, places=6)      # not on full commitment
        first_interest = [e for e in r.events_of('interest_paid') if e['date'] == D(2027, 3, 1)]
        self.assertAlmostEqual(first_interest[0]['amount'], 4.020833 * 0.08 / 12, places=6)
        for d in {e['date'] for e in r.events_of('revolver_draw')}:                # never both
            self.assertFalse([e for e in r.events_of('revolver_repayment') if e['date'] == d])
        self.assertTrue(all(x['closing_cash'] >= 5.0 - 1e-9 for x in r.ledger))  # to the minimum


# ------------------------------------------------------------------ T14a
class TestT14aDrawVersusPayment(unittest.TestCase):
    def test_draw_before_payments_and_sensitivity(self):
        g = grid('2027-03-31', '2027-07-02')
        fd = feed(g, [py(1)], 0.0, opening_cash=4.0, minimum_cash=2.0)
        fin = financing([term_loan('A', 100.0, spread=0.12, amort=0.2, maturity_year=3,
                                   repayment_priority=2),
                         revolver('R', commitment=10.0, spread=0.05, fee=0.0, maturity_year=3)])
        ft = {'A': fac_timing('2027-03-31', '2029-12-31', '30E/360_ISDA', sched(3, '2029-12-31'),
                              amortization=sched(3, '2029-12-31')),
              'R': fac_timing('2027-03-31', '2029-12-31', '30E/360_ISDA', sched(3, '2029-12-31'))}
        r = run(fin, 1, ft, g, fd, conventions=ALL, diagnostics=True)
        self.assertEqual(r.status, 'performing')
        jun = [x for x in r.ledger if x['date'] == D(2027, 6, 30)][0]
        self.assertAlmostEqual(jun['closing_cash'], 2.0)
        draws = [e for e in r.events_of('revolver_draw') if e['date'] == D(2027, 6, 30)]
        self.assertAlmostEqual(draws[0]['amount'], 6.0)
        group = [o for o in r.ordering if o['date'] == D(2027, 6, 30)
                 and o['group'] == 'draw_versus_payments'][0]
        self.assertEqual(group['result'], 'ordering_sensitive')
        self.assertEqual(group['outcomes'], dict(draw_before_payments='none',
                                                 payments_before_draw='payment_default'))


# ------------------------------------------------------------------ T7
def t7(available=True, history=True, fallback=False):
    hist = [dict(metric='ebitda', start='2026-07-01', end='2026-10-01', value=5.5,
                 availability_date='2026-11-15'),
            dict(metric='ebitda', start='2026-10-01', end='2027-01-01', value=5.5,
                 availability_date='2027-02-14')] if history else []
    fb = [dict(metric='ebitda', window_end='2027-07-01', months=12, value=21.0,
               label='pre-closing management accounts (synthetic)', accepted=True,
               kind='analyst_fallback')] if fallback else []
    g = grid('2027-01-01', '2028-01-01', operating=monthly([11 / 6] * 12), history=hist,
             history_fallbacks=fb)
    fd = feed(g, [py(1, revenue=22.0)], 0.04, opening_cash=35.0, minimum_cash=5.0)
    fin = financing([term_loan('A', 80.0, spread=0.05, maturity_year=1, lender_share=0.25)])
    ft = {'A': fac_timing('2027-01-01', '2027-09-30', 'ACT/360',
                          sched(3, '2027-09-30', first='short'))}
    market = RefinancingMarket(4.0, 2.0, 0.05, 5, available)
    return run(fin, 1, ft, g, fd, conventions=ALL, market=market, reporting=(3, 45))


class TestT7MaturityBeforeYearEnd(unittest.TestCase):
    def test_market_open_refinanced_on_released_ltm(self):
        r = t7()
        cap = r.events_of('refinancing_capacity')[0]
        self.assertEqual(cap['date'], D(2027, 9, 30))
        self.assertEqual(cap['ltm_measurement'], D(2027, 6, 30))        # released 2027-08-14
        self.assertAlmostEqual(cap['ltm_ebitda'], 22.0, places=9)
        self.assertAlmostEqual(cap['amount'], 88.0, places=9)           # min(4 x 22, 22/2/0.09)
        self.assertAlmostEqual(r.total('maturity_refinanced'), 80.0)
        self.assertEqual(r.total('maturity_principal_paid'), 0)          # cash unchanged
        rep = r.events_of('replacement_funding')[0]
        self.assertEqual((rep['facility'], rep['maturity']), ('A_r1', D(2032, 9, 30)))
        self.assertEqual(r.closing_state['facilities']['A']['lender_exit'], D(2027, 9, 30))
        self.assertEqual(r.status, 'performing')

    def test_market_closed_maturity_default_on_the_date(self):
        r = t7(available=False)
        self.assertEqual(r.status, 'maturity_default')
        self.assertEqual(r.default['date'], D(2027, 9, 30))
        cash = r.default['cash_after']
        self.assertAlmostEqual(r.default['maturity_gap'], 80.0 - (cash - 5.0), places=9)

    def test_missing_history_refused_or_labelled_fallback(self):
        with self.assertRaises(RefinancingInputRefusal):
            t7(history=False)
        r = t7(history=False, fallback=True)
        cap = r.events_of('refinancing_capacity')[0]
        self.assertEqual(cap['source'], 'analyst_fallback')
        self.assertAlmostEqual(cap['amount'], 84.0, places=9)
        self.assertAlmostEqual(r.total('maturity_refinanced'), 80.0)


# ------------------------------------------------------------------ T10
def t10(replacement_share):
    hist = [dict(metric='ebitda', start=f'2026-{m:02d}-01', end=f'2026-{m + 3:02d}-01'
                 if m < 10 else '2027-01-01', value=10.0,
                 availability_date='2027-01-01') for m in (4, 7, 10)]
    g = grid('2027-01-01', '2028-01-01', operating=monthly([0.0] * 12), history=hist)
    fd = feed(g, [py(1)], 0.04, opening_cash=0.725 + 0.75 * 8, minimum_cash=0.0)   # Jan stub: 29 days
    f1 = term_loan('F1', 100.0, spread=0.05, maturity_year=1, lender_share=0.5)
    f1['replacement'] = dict(lender_share=replacement_share)
    ft = {'F1': fac_timing('2027-01-01', '2027-06-30', '30E/360_ISDA',
                           sched(1, '2027-06-30', first='short'))}
    market = RefinancingMarket(4.0, 0.0, 0.05, 5, True)
    return run(financing([f1]), 1, ft, g, fd, conventions=ALL, market=market, reporting=(3, 0))


class TestT10LenderExitAndReplacement(unittest.TestCase):
    def test_lender_exits_at_the_maturity_date(self):
        r = t10(0.0)
        june = [x for x in r.lender_cash_flows() if x[0] == D(2027, 6, 30)]
        self.assertAlmostEqual(sum(x[3] for x in june), 50.375, places=9)
        self.assertEqual(r.closing_state['facilities']['F1']['lender_exit'], D(2027, 6, 30))
        self.assertEqual(r.status, 'payment_default')                   # on the replacement
        self.assertEqual(r.default['date'], D(2027, 10, 31))
        rep = r.default['facilities']['F1_r1']
        self.assertEqual(rep['lender_share'], 0.0)                     # no lender exposure
        self.assertIsNone(rep['lender_entry'])

    def test_lender_reinvests_in_the_replacement(self):
        r = t10(0.3)
        june = [x for x in r.lender_cash_flows() if x[0] == D(2027, 6, 30)]
        self.assertAlmostEqual(sum(x[3] for x in june), 50.375 - 30.0, places=9)
        rep = r.default['facilities']['F1_r1']
        self.assertEqual((rep['lender_share'], rep['lender_entry']), (0.3, D(2027, 6, 30)))
        self.assertAlmostEqual(rep['principal'], 100.0)
        self.assertAlmostEqual(rep['unpaid_interest'], 0.75, places=9)
        self.assertEqual(r.closing_state['facilities']['F1']['lender_exit'], D(2027, 6, 30))


# ------------------------------------------------------------------ sweeps
class TestCashSweep(unittest.TestCase):
    def sweep_case(self, opening_cash, lag=90):
        g = grid('2027-01-01', '2029-01-01', operating=monthly([5.0] * 12, years=('2027', '2028')))
        fd = feed(g, [py(1, revenue=60.0), py(2, revenue=60.0)], 0.04, opening_cash=opening_cash,
                  minimum_cash=5.0)
        fin = financing([term_loan('A', 100.0, spread=0.05, maturity_year=4)],
                        sweep=('excess_cash_flow', 0.5))
        ft = {'A': fac_timing('2027-01-01', '2030-12-31', 'ACT/360',
                              sched(3, '2030-12-31', first='short'))}
        v = version(fin, 2)
        t = timing(v, ft, sweep_timing=(12, lag))
        dc = DatedContract(v, t, g, conv(*ALL))
        return run_dated(dc, fd, g, TaxLossSettings(), CLOSED_MARKET)

    def test_sweep_on_the_contract_date_from_measured_ecf(self):
        r = self.sweep_case(10.0)
        m = r.events_of('sweep_measurement')[0]
        self.assertEqual((m['date'], m['payment_date']),
                         (D(2027, 12, 31), D(2027, 12, 31) + dt.timedelta(days=90)))
        interest_2027 = sum(e['amount'] for e in r.events_of('interest_paid')
                            if e['date'].year == 2027)
        self.assertAlmostEqual(m['amount'], 60.0 - interest_2027, places=9)
        paid = r.events_of('sweep_paid')
        self.assertEqual(paid[0]['date'], D(2028, 3, 30))
        self.assertAlmostEqual(paid[0]['amount'], 0.5 * m['amount'], places=9)
        self.assertEqual(paid[0]['sweep_kind'], 'mandatory_prepayment')

    def test_sweep_is_capped_and_never_a_default(self):
        r = self.sweep_case(-60.0)
        self.assertNotIn('payment_default', [e['kind'] for e in r.events if 'sweep' in e['kind']])
        for e in r.events_of('sweep_paid'):
            led = [x for x in r.ledger if x['date'] == e['date']][0]
            self.assertGreaterEqual(led['closing_cash'], 5.0 - 1e-9)


# ------------------------------------------------------------------ FYE-1 with a revolver
class TestFiscalYearEndDraw(unittest.TestCase):
    def test_draw_on_the_last_day_is_refused(self):
        g = grid('2027-01-01', '2028-07-01')
        fd = feed(g, [py(1, revenue=0.0, tax_rate=0.25), py(2)], 0.04, opening_cash=1.0,
                  minimum_cash=0.0)
        fin = financing([term_loan('A', 100.0, spread=0.05, maturity_year=4, repayment_priority=2),
                         revolver('R', commitment=50.0, fee=0.0, maturity_year=4)])
        ft = {'A': fac_timing('2027-01-01', '2030-12-31', 'ACT/360',
                              sched(3, '2030-12-31', first='short')),
              'R': fac_timing('2027-01-01', '2030-12-31', 'ACT/360',
                              sched(3, '2030-12-31', first='short'))}
        with self.assertRaises(FiscalYearEndTimingRefusal):
            run(fin, 2, ft, g, fd, conventions=ALL)


# ------------------------------------------------------------------ full-structure equivalence
class TestFullStructureLegacyEquivalence(unittest.TestCase):
    def run_pair(self, a, scenario, fin, years=6):
        g = grid('2027-01-01', f'{2027 + years}-01-02', ledger=12)
        v = version(fin, a['forecast_years'])
        fac = {}
        for f in fin['facilities']:
            mat = f'{2027 + f["maturity_year"]}-01-01'
            fac[f['id']] = fac_timing(
                '2027-01-01', mat, '30E/360_ISDA', sched(12, mat, 'same_day'),
                amortization=sched(12, mat, 'same_day') if f.get('amortization_pct') else None,
                pik='interest_payment_dates' if f.get('pik_rate') else None,
                fee=sched(12, mat, 'same_day') if f.get('commitment_fee') else None)
        sweep = (12, 1) if fin['cash_sweep']['method'] != 'none' else None
        t = timing(v, fac, reporting=(12, 0), sweep_timing=sweep)
        dc = DatedContract(v, t, g, conv(*ALL), phase_map='legacy_annual')
        dated = run_dated(dc, scenario_feed(a, scenario, g), g, build_company(a).tax_loss,
                          build_market(a['scenarios'][scenario]))
        legacy = forecast(a, scenario, fin)
        for t_ in range(1, years + 1):
            row = legacy.rows[t_ - 1]
            settle = D(2027 + t_, 1, 1)
            if dated.default and dated.default['date'] <= settle:
                self.assertEqual(dated.default['date'], settle)
                self.assertEqual(row['default_type'], dated.default['type'])
                return dated, legacy, t_
            self.assertFalse(row['default_proxy'])
            led = [x for x in dated.ledger if x['date'] == settle][0]
            self.assertAlmostEqual(led['closing_cash'], row['cash'], delta=1e-9)
            self.assertAlmostEqual(led['debt'], row['debt'], delta=1e-9)
            for kind, col in (('revolver_draw', 'revolver_draw'), ('sweep_paid', 'sweep_target'),
                              ('revolver_repayment', 'revolver_paydown'),
                              ('maturity_refinanced', 'refinanced_principal')):
                got = sum(e['amount'] for e in dated.events_of(kind) if e['date'] == settle)
                if kind == 'sweep_paid':
                    want = row['mandatory_prepayment'] + row['voluntary_prepayment']
                else:
                    want = row[col]
                self.assertAlmostEqual(got, want, delta=1e-9, msg=f'{kind} year {t_}')
            ty = [y for y in dated.tax_years if y.fiscal_year == 2026 + t_][0]
            self.assertAlmostEqual(ty.taxes_paid, row['cash_taxes'], delta=1e-9)
        return dated, legacy, None

    def test_shipped_structure_all_scenarios(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        for scenario in ('base', 'downside', 'severe'):
            with self.subTest(scenario=scenario):
                dated, legacy, _ = self.run_pair(a, scenario, copy.deepcopy(a['financing']))
        dated, legacy, _ = self.run_pair(a, 'base', copy.deepcopy(a['financing']))
        self.assertTrue(dated.events_of('maturity_refinanced'))       # refinancing exercised
        self.assertTrue(dated.events_of('sweep_paid'))

    def test_partial_closing_and_cash_first(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        fin = copy.deepcopy(a['financing'])
        fin['maturity_funding'] = dict(method='cash_first')
        fin['maturity_shortfall_treatment'] = 'partial_closing'
        a2 = copy.deepcopy(a)
        a2['scenarios']['downside']['market']['refinancing']['max_leverage'] = 2.0
        for scenario in ('base', 'downside'):
            with self.subTest(scenario=scenario):
                self.run_pair(a2, scenario, fin)


if __name__ == '__main__':
    unittest.main()
