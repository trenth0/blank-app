"""V0.2 tests, retained. V0.2-format inputs are converted automatically and
must reproduce every V0.2 hand-calculated result."""
import unittest

from credit_engine import (LIQUIDITY_WARNING, MATURITY_DEFAULT, PAYMENT_DEFAULT, PERFORMING,
                           AssumptionError, load_assumptions, prepare_assumptions)
from tests.helpers import V02_ASSUMPTIONS, fac, run, simple


class TestHandCalculatedYear(unittest.TestCase):
    """Revenue 110; EBITDA 33; D&A = capex = 3.3; working capital 0.5;
    interest 200 x 9% = 18; taxes 25% x 11.7 = 2.925; CFADS 26.275; FCF 8.275;
    cash 18.275; sweep 50% x 13.275 = 6.6375; cash 11.6375; debt 193.3625."""

    def test_values(self):
        r = run(self, *simple()).rows[0]
        expected = dict(revenue=110, ebitda=33, tax_d_and_a=3.3, capex=3.3, working_capital=0.5,
                        cash_interest=18, taxable_income=11.7, cash_taxes=2.925, cfads=26.275,
                        free_cash_flow=8.275, revolver_draw=0, debt_repayment=6.6375,
                        voluntary_prepayment=6.6375, cash=11.6375, debt=193.3625,
                        refinancing_capacity=198, refinancing_gap=0)
        for key, value in expected.items():
            self.assertAlmostEqual(r[key], value, places=9, msg=key)
        self.assertEqual(r['status'], PERFORMING)
        self.assertIsNone(r['recovery'])


class TestEdgeCasesV02(unittest.TestCase):
    def zero_ebitda(self, years, **kw):
        a, n = simple({'growth': 0.0, 'margin': 0.0}, opening_debt=100.0, capex_pct=0.0,
                      years=years, **kw)
        return run(self, a, n)

    def test_zero_ebitda_maturity_default_zero_recovery(self):
        res = self.zero_ebitda(3)
        first, last = res.rows[0], res.rows[-1]
        self.assertEqual(first['cash_taxes'], 0)
        self.assertIsNone(first['gross_leverage'])
        self.assertEqual(first['interest_coverage'], 0)
        self.assertAlmostEqual(first['revolver_draw'], 4.0)
        self.assertAlmostEqual(fac(res, 'revolver')['closing_principal'], 20.0)
        self.assertEqual(last['status'], MATURITY_DEFAULT)
        self.assertAlmostEqual(last['exposure_at_default'], 120.0)
        self.assertEqual((last['recovery'], last['lgd']), (0.0, 1.0))
        self.assertAlmostEqual(last['lender_loss'], 120.0)

    def test_exhausted_revolver(self):
        res = self.zero_ebitda(4)
        y3, y4 = res.rows[2], res.rows[3]
        self.assertEqual(y3['status'], LIQUIDITY_WARNING)
        self.assertAlmostEqual(y3['revolver_draw'], 6.64)
        self.assertAlmostEqual(y3['cash'], 1.4376)
        self.assertAlmostEqual(y3['minimum_cash_shortfall'], 3.5624)
        self.assertEqual(y4['status'], PAYMENT_DEFAULT)
        self.assertAlmostEqual(y4['funding_gap'], 9.3624)
        self.assertAlmostEqual(y4['unpaid_interest'], 9.3624)
        self.assertIsNone(y4['refinancing_gap'])
        self.assertAlmostEqual(y4['exposure_at_default'], 129.3624)
        self.assertEqual(len(self.zero_ebitda(8).rows), 4)  # path stops at default

    def test_no_revolver_warning_then_default(self):
        a, n = simple({'growth': 0.0, 'margin': 0.0}, opening_debt=50.0, capex_pct=0.0,
                      revolver_limit=0.0, cash_sweep_pct=0.0, years=3)
        rows = run(self, a, n).rows
        self.assertEqual([r['status'] for r in rows],
                         [PERFORMING, LIQUIDITY_WARNING, PAYMENT_DEFAULT])
        self.assertAlmostEqual(rows[2]['funding_gap'], 3.5)

    def test_negative_ebitda_cash_recovery(self):
        a, n = simple({'growth': 0.0, 'margin': -0.05}, opening_debt=50.0, opening_cash=60.0,
                      minimum_cash=10.0, cash_sweep_pct=0.0, capex_pct=0.0)
        r = run(self, a, n).rows[0]
        self.assertAlmostEqual(r['free_cash_flow'], -9.5)
        self.assertEqual(r['status'], MATURITY_DEFAULT)
        self.assertAlmostEqual(r['refinancing_gap'], 9.5)
        self.assertEqual(r['enterprise_value'], 0)
        self.assertAlmostEqual(r['recovery'], 0.81)

    def test_full_repayment(self):
        a, n = simple(opening_debt=20.0, cash_sweep_pct=1.0, years=4)
        rows = run(self, a, n).rows
        self.assertEqual(rows[-1]['debt'], 0)
        self.assertEqual(rows[-1]['status'], PERFORMING)
        self.assertIsNone(rows[-1]['interest_coverage'])

    def test_refinancing_failure_full_recovery(self):
        a, n = simple({'refinance_leverage': 5.0})
        r = run(self, a, n).rows[0]
        self.assertEqual(r['status'], MATURITY_DEFAULT)
        self.assertAlmostEqual(r['refinancing_gap'], 21.725)
        self.assertAlmostEqual(r['enterprise_value'], 198.0)    # gross EV (V0.3 definition)
        self.assertAlmostEqual(r['distributable_value'], 194.7375)  # 188.1 + 6.6375 cash
        self.assertEqual((r['recovery'], r['lgd'], r['lender_loss']), (1.0, 0.0, 0.0))

    def test_revolver_swept_before_term_loan(self):
        # V0.2 scenarios are constant, so use the upgraded file with yearly margins:
        # year 1 zero EBITDA (revolver draw 4), year 2 EBITDA 60 (sweep hits revolver first).
        a, _ = simple({'growth': 0.0, 'margin': 0.0}, opening_debt=100.0, capex_pct=0.0, years=2)
        a = prepare_assumptions(a)
        a['scenarios']['test']['operating']['ebitda_margin'] = [0.0, 0.6]
        res = run(self, a)
        self.assertAlmostEqual(fac(res, 'revolver', 1)['draw'], 4.0)
        self.assertAlmostEqual(fac(res, 'revolver', 2)['sweep_repayment'], 4.0)
        self.assertGreater(fac(res, 'term_loan', 2)['sweep_repayment'], 0)
        self.assertEqual(fac(res, 'revolver', 2)['closing_principal'], 0)


class TestShippedV02File(unittest.TestCase):
    def test_v02_results_unchanged(self):
        a = load_assumptions(V02_ASSUMPTIONS)
        base, down, severe = (run(self, a, n).rows[-1] for n in ('base', 'downside', 'severe'))
        self.assertEqual((base['year'], base['status']), (5, PERFORMING))
        self.assertAlmostEqual(base['debt'], 193.58641525505553, places=9)
        self.assertAlmostEqual(base['cash'], 27.333818949367963, places=9)
        self.assertEqual((down['year'], down['status']), (5, MATURITY_DEFAULT))
        self.assertAlmostEqual(down['refinancing_gap'], 136.49574030806488, places=9)
        self.assertAlmostEqual(down['recovery'], 0.6376469523090547, places=9)
        self.assertEqual((severe['year'], severe['status']), (3, PAYMENT_DEFAULT))
        self.assertAlmostEqual(severe['exposure_at_default'], 277.40987625, places=9)
        self.assertAlmostEqual(severe['recovery'], 53.2622592 / 277.40987625, places=6)

    def test_invalid_v02_input_still_rejected(self):
        a, _ = simple(cash_tax_rate=1.5, spred=0.05)
        with self.assertRaises(AssumptionError) as ctx:
            prepare_assumptions(a)
        text = str(ctx.exception)
        self.assertIn('cash_tax_rate', text)
        self.assertIn('unknown input "spred"', text)
        a, _ = simple({'growth': -1.5})
        self.assertRaises(AssumptionError, prepare_assumptions, a)


if __name__ == '__main__':
    unittest.main()
