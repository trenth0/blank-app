"""Cash flow waterfall: hand-calculated results and edge cases."""
import unittest
from dataclasses import replace

from credit_engine import (LIQUIDITY_WARNING, MATURITY_DEFAULT, PAYMENT_DEFAULT, PERFORMING,
                           build_financing_terms, build_operating_path, build_valuation_terms,
                           forecast, reconciliation_errors, run_waterfall)
from tests.helpers import simple


def assert_reconciles(test, a, rows):
    test.assertEqual(reconciliation_errors(rows, build_financing_terms(a)), [])


class TestHandCalculatedYear(unittest.TestCase):
    """One year, every figure worked out by hand.

    Revenue 100 x 1.10 = 110; EBITDA 110 x 30% = 33; D&A = capex = 3.3;
    working capital = 10 x 5% = 0.5; interest = 200 x (4% + 5%) = 18;
    taxable income = 33 - 3.3 - 18 = 11.7; taxes = 25% = 2.925;
    CFADS = 33 - 2.925 - 3.3 - 0.5 = 26.275; FCF = 26.275 - 18 = 8.275;
    cash = 10 + 8.275 = 18.275; sweep = 50% x (18.275 - 5) = 6.6375;
    ending cash 11.6375; debt 193.3625; refinancing capacity 33 x 6 = 198.
    """

    def setUp(self):
        a, s = simple()
        self.a = a
        self.rows = forecast(a, s)
        self.row = self.rows[0]

    def test_values(self):
        expected = dict(revenue=110, ebitda=33, d_and_a=3.3, capex=3.3, working_capital=0.5,
                        all_in_rate=0.09, cash_interest=18, taxable_income=11.7,
                        cash_taxes=2.925, cfads=26.275, free_cash_flow=8.275,
                        revolver_draw=0, debt_repayment=6.6375, term_repayment=6.6375,
                        cash=11.6375, term_debt=193.3625, debt=193.3625,
                        refinancing_capacity=198, refinancing_gap=0)
        for key, value in expected.items():
            self.assertAlmostEqual(self.row[key], value, places=9, msg=key)
        self.assertEqual(self.row['status'], PERFORMING)
        self.assertFalse(self.row['default_proxy'])
        self.assertIsNone(self.row['recovery'])

    def test_reconciles(self):
        assert_reconciles(self, self.a, self.rows)


class TestZeroEbitda(unittest.TestCase):
    """Zero EBITDA: losses equal interest, funded by the revolver until it runs out.

    Year 1: interest 9; cash 10 - 9 = 1; draw 4 to restore 5.
    Year 2: interest 104 x 9% = 9.36; draw 9.36.
    Year 3: interest 113.36 x 9% = 10.2024; only 6.64 of revolver left.
    """

    def setUp(self):
        self.a, s = simple({'growth': 0.0, 'margin': 0.0}, opening_debt=100.0, capex_pct=0.0,
                           years=3)
        self.rows = forecast(self.a, s)

    def test_metrics_undefined_not_crashing(self):
        r = self.rows[0]
        self.assertEqual(r['ebitda'], 0)
        self.assertEqual(r['cash_taxes'], 0)
        self.assertIsNone(r['gross_leverage'])
        self.assertEqual(r['interest_coverage'], 0)
        self.assertAlmostEqual(r['revolver_draw'], 4.0)

    def test_maturity_default_with_zero_recovery(self):
        last = self.rows[-1]
        self.assertEqual(last['year'], 3)
        self.assertAlmostEqual(last['revolver'], 20.0)  # revolver fully drawn
        self.assertEqual(last['status'], MATURITY_DEFAULT)
        self.assertAlmostEqual(last['refinancing_capacity'], 0.0)
        self.assertAlmostEqual(last['exposure_at_default'], 120.0)
        self.assertEqual(last['recovery'], 0.0)
        self.assertEqual(last['lgd'], 1.0)
        self.assertAlmostEqual(last['lender_loss'], 120.0)
        assert_reconciles(self, self.a, self.rows)


class TestExhaustedRevolver(unittest.TestCase):
    """Same zero-EBITDA borrower over 4 years.

    Year 3: revolver exhausted, cash 1.4376 (>= 0, < minimum) -> liquidity warning only.
    Year 4: interest 120 x 9% = 10.8 against cash 1.4376 -> 9.3624 unpaid -> payment default.
    """

    def setUp(self):
        self.a, s = simple({'growth': 0.0, 'margin': 0.0}, opening_debt=100.0, capex_pct=0.0,
                           years=4)
        self.rows = forecast(self.a, s)

    def test_liquidity_warning_is_not_a_default(self):
        y3 = self.rows[2]
        self.assertEqual(y3['status'], LIQUIDITY_WARNING)
        self.assertFalse(y3['default_proxy'])
        self.assertAlmostEqual(y3['revolver_draw'], 6.64)
        self.assertAlmostEqual(y3['cash'], 1.4376)
        self.assertAlmostEqual(y3['minimum_cash_shortfall'], 3.5624)
        self.assertEqual(y3['funding_gap'], 0)
        self.assertEqual(y3['debt_repayment'], 0)  # no sweep while below minimum

    def test_payment_default_when_cash_runs_out(self):
        y4 = self.rows[3]
        self.assertEqual(len(self.rows), 4)
        self.assertEqual(y4['status'], PAYMENT_DEFAULT)
        self.assertEqual(y4['revolver_draw'], 0)
        self.assertAlmostEqual(y4['funding_gap'], 9.3624)
        self.assertAlmostEqual(y4['unpaid_interest'], 9.3624)
        self.assertEqual(y4['cash'], 0)
        self.assertIsNone(y4['refinancing_gap'])  # payment default takes precedence
        self.assertAlmostEqual(y4['exposure_at_default'], 129.3624)
        assert_reconciles(self, self.a, self.rows)

    def test_path_stops_after_default(self):
        a, s = simple({'growth': 0.0, 'margin': 0.0}, opening_debt=100.0, capex_pct=0.0,
                      years=8)
        rows = forecast(a, s)
        self.assertEqual(rows[-1]['year'], 4)
        self.assertEqual(rows[-1]['status'], PAYMENT_DEFAULT)

    def test_no_revolver_liquidity_warning(self):
        # No revolver, no sweep. Interest 4.5 a year on debt 50, cash 10, minimum 5:
        # year 1 cash 5.5 (performing), year 2 cash 1.0 (warning), year 3 -3.5 (default).
        a, s = simple({'growth': 0.0, 'margin': 0.0}, opening_debt=50.0, capex_pct=0.0,
                      revolver_limit=0.0, cash_sweep_pct=0.0, years=3)
        rows = forecast(a, s)
        self.assertEqual([r['status'] for r in rows],
                         [PERFORMING, LIQUIDITY_WARNING, PAYMENT_DEFAULT])
        self.assertAlmostEqual(rows[1]['minimum_cash_shortfall'], 4.0)
        self.assertAlmostEqual(rows[2]['funding_gap'], 3.5)
        assert_reconciles(self, a, rows)


class TestNegativeEbitda(unittest.TestCase):
    """EBITDA -5, debt 50, cash 60 (sweep off).

    Interest 4.5; taxes 0; FCF -9.5; cash 50.5; excess cash 40.5; refinancing
    capacity 0 -> gap 9.5 -> maturity default. Enterprise value is floored at
    zero, so recovery = 40.5 / 50 = 81% (v0.1 wrongly netted negative EV
    against cash and showed 18.5%).
    """

    def test_negative_ev_does_not_reduce_cash_recovery(self):
        a, s = simple({'growth': 0.0, 'margin': -0.05}, opening_debt=50.0, opening_cash=60.0,
                      minimum_cash=10.0, cash_sweep_pct=0.0, capex_pct=0.0)
        r = forecast(a, s)[0]
        self.assertAlmostEqual(r['ebitda'], -5.0)
        self.assertEqual(r['cash_taxes'], 0)
        self.assertAlmostEqual(r['free_cash_flow'], -9.5)
        self.assertIsNone(r['gross_leverage'])
        self.assertLess(r['interest_coverage'], 0)
        self.assertEqual(r['status'], MATURITY_DEFAULT)
        self.assertAlmostEqual(r['refinancing_gap'], 9.5)
        self.assertEqual(r['enterprise_value'], 0)
        self.assertAlmostEqual(r['recovery'], 0.81)


class TestFullRepayment(unittest.TestCase):
    def setUp(self):
        self.a, s = simple(opening_debt=20.0, cash_sweep_pct=1.0, years=4)
        self.rows = forecast(self.a, s)

    def test_debt_repaid_and_never_negative(self):
        self.assertEqual(self.rows[-1]['debt'], 0)
        repaid_year = next(r['year'] for r in self.rows if r['debt'] == 0)
        for r in self.rows:
            self.assertGreaterEqual(r['debt'], 0)
            self.assertGreaterEqual(r['term_debt'], 0)
            if r['year'] > repaid_year:
                self.assertEqual(r['cash_interest'], 0)
                self.assertIsNone(r['interest_coverage'])
                self.assertEqual(r['debt_repayment'], 0)
        self.assertEqual(self.rows[-1]['status'], PERFORMING)
        self.assertEqual(self.rows[-1]['refinancing_gap'], 0)
        assert_reconciles(self, self.a, self.rows)

    def test_cash_accumulates_after_repayment(self):
        self.assertGreater(self.rows[-1]['cash'], self.rows[-2]['cash'])


class TestRefinancingFailure(unittest.TestCase):
    """Hand-calculated year with refinancing leverage 5x instead of 6x.

    Capacity 33 x 5 = 165; excess cash 11.6375 - 5 = 6.6375;
    gap = 193.3625 - 165 - 6.6375 = 21.725 -> maturity default.
    Enterprise value 33 x 6 x 95% = 188.1, plus 6.6375 cash = 194.7375 > claim
    of 193.3625 -> full recovery (capped at 100%).
    """

    def test_refinancing_gap_and_full_recovery(self):
        a, s = simple({'refinance_leverage': 5.0})
        r = forecast(a, s)[0]
        self.assertEqual(r['status'], MATURITY_DEFAULT)
        self.assertAlmostEqual(r['refinancing_capacity'], 165.0)
        self.assertAlmostEqual(r['refinancing_gap'], 21.725)
        self.assertAlmostEqual(r['enterprise_value'], 188.1)
        self.assertEqual(r['recovery'], 1.0)
        self.assertEqual(r['lgd'], 0.0)
        self.assertEqual(r['lender_loss'], 0.0)

    def test_refinancing_only_tested_at_maturity(self):
        a, s = simple({'refinance_leverage': 0.5}, years=3)
        rows = forecast(a, s)
        self.assertEqual([r['refinancing_gap'] is None for r in rows], [True, True, False])
        self.assertEqual(rows[-1]['status'], MATURITY_DEFAULT)


class TestRevolverMechanics(unittest.TestCase):
    def test_revolver_repaid_before_term_loan(self):
        # Year 1: zero EBITDA, revolver draw of 4. Year 2: 60% margin, sweep
        # repays the revolver first, then the term loan.
        a, s = simple({'growth': 0.0, 'margin': 0.0}, opening_debt=100.0, capex_pct=0.0,
                      years=2)
        fin = build_financing_terms(a)
        val = build_valuation_terms(a, s)
        bad_year = build_operating_path(a, s)[0]
        good_year = replace(bad_year, year=2, ebitda=60.0)
        rows = run_waterfall([bad_year, good_year], fin, val)
        y2 = rows[1]
        self.assertAlmostEqual(rows[0]['revolver'], 4.0)
        self.assertAlmostEqual(y2['revolver_repayment'], 4.0)
        self.assertGreater(y2['term_repayment'], 0)
        self.assertEqual(y2['revolver'], 0)
        self.assertEqual(reconciliation_errors(rows, fin), [])

    def test_negative_sofr_is_floored(self):
        a, s = simple({'sofr': -0.01})
        self.assertAlmostEqual(forecast(a, s)[0]['all_in_rate'], 0.05)


class TestStructureIndependence(unittest.TestCase):
    """Changing financing terms must not change the operating path (Engine 2 groundwork)."""

    def test_same_path_different_structures(self):
        a, s = simple(years=3)
        path = build_operating_path(a, s)
        val = build_valuation_terms(a, s)
        light = build_financing_terms({**a, 'opening_debt': 50.0})
        heavy = build_financing_terms({**a, 'opening_debt': 250.0})
        rows_light = run_waterfall(path, light, val)
        rows_heavy = run_waterfall(path, heavy, val)
        for x, y in zip(rows_light, rows_heavy):
            self.assertEqual(x['ebitda'], y['ebitda'])
        self.assertLess(rows_light[0]['cash_interest'], rows_heavy[0]['cash_interest'])

    def test_deterministic(self):
        a, s = simple(years=5)
        self.assertEqual(forecast(a, s), forecast(a, s))


if __name__ == '__main__':
    unittest.main()
