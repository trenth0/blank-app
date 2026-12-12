"""Layer B: facility-level interest, PIK, amortisation, fees and revolver limits.
All figures hand-calculated; every run also passes reconciliation."""
import unittest

from credit_engine.facilities import allocate
from tests.helpers import fac, revolver, run, term_loan, v3


class TestMultipleFacilitiesDifferentRates(unittest.TestCase):
    """Reference rate 5%.
    A: 100, floor 6% (binds) + 3% = 9%   -> cash interest 9
    B: 50, 5% + 7% = 12% cash + 4% PIK     -> cash 6, PIK 2 (capitalised)
    RCF: 20 undrawn x 0.5% fee              -> 0.1
    EBITDA 30, no tax: FCF = 30 - 15 - 0.1 = 14.9; cash 20 + 14.9 = 34.9."""

    def setUp(self):
        self.a = v3(facilities=[
            term_loan('a', 100.0, 0.03, rate_floor=0.06),
            term_loan('b', 50.0, 0.07, pik_rate=0.04, recovery_priority=2),
            revolver('rcf', 20.0, 0.04, commitment_fee=0.005)])
        self.res = run(self, self.a)

    def test_facility_rates(self):
        a, b, rcf = (fac(self.res, k) for k in ('a', 'b', 'rcf'))
        self.assertAlmostEqual(a['all_in_cash_rate'], 0.09)
        self.assertAlmostEqual(a['cash_interest'], 9.0)
        self.assertAlmostEqual(b['cash_interest'], 6.0)
        self.assertAlmostEqual(b['pik_interest'], 2.0)
        self.assertAlmostEqual(b['closing_principal'], 52.0)
        self.assertAlmostEqual(rcf['commitment_fee'], 0.1)
        self.assertEqual(rcf['cash_interest'], 0.0)

    def test_consolidated(self):
        r = self.res.rows[0]
        self.assertAlmostEqual(r['cash_interest'], 15.0)
        self.assertAlmostEqual(r['commitment_fees'], 0.1)
        self.assertAlmostEqual(r['pik_interest'], 2.0)
        self.assertAlmostEqual(r['free_cash_flow'], 14.9)
        self.assertAlmostEqual(r['cash'], 34.9)
        self.assertAlmostEqual(r['debt'], 152.0)
        self.assertAlmostEqual(r['net_debt'], 152.0 - 34.9)
        self.assertAlmostEqual(r['available_liquidity'], 34.9 + 20.0)
        self.assertAlmostEqual(r['interest_coverage'], 30 / 15.1)

    def test_pik_and_fees_are_tax_deductible(self):
        a = v3(facilities=self.a['financing']['facilities'], operating=dict(cash_tax_rate=0.25))
        r = run(self, a).rows[0]
        self.assertAlmostEqual(r['taxable_income'], 30 - 15 - 0.1 - 2)  # 12.9
        self.assertAlmostEqual(r['cash_taxes'], 12.9 * 0.25)


class TestPik(unittest.TestCase):
    def test_pik_compounds_and_is_not_paid_in_cash(self):
        """100 at 10% PIK, 0% cash: 110 after year 1, 121 after year 2."""
        a = v3(years=2, reference_rate=0.0, facilities=[term_loan(pik_rate=0.10)])
        res = run(self, a)
        self.assertAlmostEqual(fac(res, 'tl', 1)['closing_principal'], 110.0)
        self.assertAlmostEqual(fac(res, 'tl', 2)['pik_interest'], 11.0)
        self.assertAlmostEqual(fac(res, 'tl', 2)['closing_principal'], 121.0)
        self.assertEqual(res.rows[1]['cash_interest'], 0.0)
        self.assertAlmostEqual(res.rows[1]['cash'], 20 + 30 + 30)

    def test_cash_interest_charged_on_capitalised_pik(self):
        a = v3(years=2, facilities=[term_loan(pik_rate=0.10)])  # 5% cash, 10% PIK
        res = run(self, a)
        self.assertAlmostEqual(fac(res, 'tl', 2)['cash_interest'], 110.0 * 0.05)


class TestAmortization(unittest.TestCase):
    def test_constant_amortization(self):
        """5% of 100 = 5 a year; interest on opening principal."""
        a = v3(years=3, facilities=[term_loan(amortization_pct=0.05)])
        res = run(self, a)
        self.assertEqual([fac(res, 'tl', y)['closing_principal'] for y in (1, 2, 3)],
                         [95.0, 90.0, 85.0])
        self.assertAlmostEqual(fac(res, 'tl', 2)['cash_interest'], 95 * 0.05)
        self.assertAlmostEqual(res.rows[0]['scheduled_amortization'], 5.0)
        self.assertAlmostEqual(res.rows[0]['debt_repayment'], 5.0)

    def test_yearly_schedule_capped_at_principal(self):
        a = v3(years=3, company=dict(opening_cash=100.0),
               facilities=[term_loan(amortization_pct=[0.10, 0.60, 0.60])])
        res = run(self, a)
        self.assertEqual([fac(res, 'tl', y)['amortization_paid'] for y in (1, 2, 3)],
                         [10.0, 60.0, 30.0])
        self.assertEqual(fac(res, 'tl', 3)['closing_principal'], 0.0)

    def test_unpaid_amortization_stays_owed(self):
        """Cash 0, EBITDA 12: interest 5 paid, 7 of the 10 amortisation paid,
        3 unpaid -> payment default; the 3 remains in principal (93)."""
        a = v3(company=dict(opening_cash=0.0, minimum_cash=0.0),
               operating=dict(ebitda_margin=0.12),
               facilities=[term_loan(amortization_pct=0.10)])
        r = run(self, a)
        row, tl = r.rows[0], fac(r, 'tl')
        self.assertEqual(row['status'], 'payment_default')
        self.assertAlmostEqual(row['funding_gap'], 3.0)
        self.assertAlmostEqual(row['unpaid_amortization'], 3.0)
        self.assertEqual(row['unpaid_interest'], 0.0)
        self.assertAlmostEqual(tl['amortization_paid'], 7.0)
        self.assertAlmostEqual(tl['closing_principal'], 93.0)
        self.assertAlmostEqual(tl['exposure_at_default'], 93.0)


class TestRevolverLimits(unittest.TestCase):
    """Zero EBITDA. Term loan 100 at 10% (interest 10). Revolver commitment 5 at 10%.
    Y1: cash 20 - 10 = 10, no draw. Y2: 10 - 10 = 0 -> draw capped at 5 -> warning.
    Y3: interest 10 + 0.5 = 10.5 vs cash 5 -> 5.5 unpaid -> payment default.
    The 5 available pays the revolver (priority 1) 0.5 first, then 4.5 to the term loan."""

    def setUp(self):
        self.a = v3(years=4, operating=dict(ebitda_margin=0.0),
                    facilities=[term_loan(spread=0.05, lender_share=0.5),
                                revolver(commitment=5.0, spread=0.05)])
        self.res = run(self, self.a)

    def test_draw_capped_and_warning(self):
        y2 = self.res.rows[1]
        self.assertAlmostEqual(y2['revolver_draw'], 5.0)
        self.assertEqual(y2['status'], 'liquidity_warning')
        self.assertAlmostEqual(y2['minimum_cash_shortfall'], 5.0)
        self.assertEqual(fac(self.res, 'rcf', 2)['closing_principal'], 5.0)

    def test_payment_default_and_facility_unpaid_interest(self):
        y3 = self.res.rows[2]
        self.assertEqual(len(self.res.rows), 3)
        self.assertEqual(y3['status'], 'payment_default')
        self.assertAlmostEqual(y3['funding_gap'], 5.5)
        self.assertEqual(fac(self.res, 'rcf')['unpaid_interest'], 0.0)
        self.assertAlmostEqual(fac(self.res, 'tl')['unpaid_interest'], 5.5)
        self.assertAlmostEqual(fac(self.res, 'tl')['exposure_at_default'], 105.5)
        self.assertAlmostEqual(fac(self.res, 'rcf')['exposure_at_default'], 5.0)
        self.assertAlmostEqual(fac(self.res, 'tl')['lender_exposure_at_default'], 52.75)

    def test_revolver_not_drawn_after_closing(self):
        a = v3(years=2, operating=dict(ebitda_margin=[0.3, -0.5]),
               refinancing=dict(available=False),
               facilities=[term_loan(), revolver(maturity_year=1)])
        res = run(self, a)
        self.assertTrue(fac(res, 'rcf', 1)['closed'])
        self.assertEqual(res.rows[1]['revolver_draw'], 0.0)
        self.assertEqual(res.rows[1]['status'], 'payment_default')


class TestAllocate(unittest.TestCase):
    def test_priority_then_pro_rata(self):
        paid = allocate(90, [('a', 1, 50), ('b', 2, 30), ('c', 2, 90)])
        self.assertEqual(paid['a'], 50)
        self.assertAlmostEqual(paid['b'], 10)
        self.assertAlmostEqual(paid['c'], 30)
        self.assertEqual(allocate(500, [('a', 1, 50)])['a'], 50)
        self.assertEqual(allocate(-5, [('a', 1, 50)])['a'], 0)


if __name__ == '__main__':
    unittest.main()
