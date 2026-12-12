"""Refinancing capacity (decision D6), partial refinancing, maturity defaults,
independent facility maturities and forecast horizon."""
import unittest

from credit_engine import RefinancingMarket, build_operating_path, prepare_assumptions
from credit_engine.refinancing import refinancing_capacity
from tests.helpers import fac, revolver, run, term_loan, v3


def market(**kw):
    m = dict(max_leverage=5.0, min_interest_coverage=2.5, spread=0.05, term_years=5,
             available=True)
    m.update(kw)
    return RefinancingMarket(**m)


class TestCapacity(unittest.TestCase):
    def test_owner_example_coverage_binds(self):
        """EBITDA 50; 5.0x -> 250; rate 4% + 5% = 9%; 2.5x coverage -> 50 / 0.225 = 222.2."""
        c = refinancing_capacity(50.0, 0.04, market())
        self.assertAlmostEqual(c['rate'], 0.09)
        self.assertAlmostEqual(c['leverage_capacity'], 250.0)
        self.assertAlmostEqual(c['coverage_capacity'], 222.2222222, places=6)
        self.assertAlmostEqual(c['total_capacity'], 222.2222222, places=6)

    def test_leverage_binds(self):
        c = refinancing_capacity(50.0, 0.04, market(min_interest_coverage=1.0))
        self.assertAlmostEqual(c['total_capacity'], 250.0)

    def test_no_coverage_test_closed_market_negative_ebitda(self):
        self.assertIsNone(refinancing_capacity(50, 0.04, market(min_interest_coverage=0))
                          ['coverage_capacity'])
        self.assertEqual(refinancing_capacity(50, 0.04, market(available=False))
                         ['total_capacity'], 0.0)
        self.assertEqual(refinancing_capacity(-10, 0.04, market())['total_capacity'], 0.0)

    def test_negative_reference_rate_floored(self):
        self.assertAlmostEqual(refinancing_capacity(50, -0.01, market())['rate'], 0.05)


def maturity_case(principal, **refi):
    """One year; EBITDA 50 (margin 50%); reference rate 4%; term loan at 4% + 6%
    maturing in year 1; refinancing 5.0x / 2.5x at 4% + 5% (capacity 222.2)."""
    refinancing = dict(max_leverage=5.0, min_interest_coverage=2.5, spread=0.05)
    refinancing.update(refi)
    return v3(reference_rate=0.04, operating=dict(ebitda_margin=0.50),
              refinancing=refinancing,
              facilities=[term_loan(principal=principal, spread=0.06, maturity_year=1)])


class TestMaturity(unittest.TestCase):
    def test_partial_refinancing_plus_cash(self):
        """Debt 240: interest 24; cash 20 + 50 - 24 = 46; excess 36.
        A new facility 'tl_r1' funds 222.2 and 17.8 comes from cash; the
        original facility is repaid in full and closed; cash 28.2."""
        res = run(self, maturity_case(240.0))
        r, tl, new = res.rows[0], fac(res, 'tl'), fac(res, 'tl_r1')
        cap = 50 / (2.5 * 0.09)
        self.assertEqual(r['status'], 'performing')
        self.assertAlmostEqual(r['refinancing_capacity'], cap)
        self.assertAlmostEqual(r['refinanced_principal'], cap)
        self.assertAlmostEqual(r['maturity_repaid_from_cash'], 240 - cap)
        self.assertAlmostEqual(r['cash'], 46 - (240 - cap))
        self.assertEqual(r['refinancing_gap'], 0.0)
        self.assertTrue(tl['closed'])
        self.assertEqual(tl['closing_principal'], 0.0)
        self.assertAlmostEqual(tl['maturity_repaid_by_refinancing'], cap)
        # replacement: new facility on market terms
        self.assertEqual((new['replaces'], new['created_year'], new['maturity_year']),
                         ('tl', 1, 6))
        self.assertAlmostEqual(new['funding'], cap)
        self.assertAlmostEqual(new['cash_spread'], 0.05)
        self.assertEqual(new['lender_share'], 0.0)

    def test_unpaid_maturity_is_a_default_with_full_claim(self):
        """Debt 260: interest 26; cash 44; excess 34. Shortfall = 260 - 222.2 - 34 = 3.8.
        No partial repayment or refinancing is booked: the full 260 is the claim,
        and the 34 of excess cash is part of the recovery value."""
        res = run(self, maturity_case(260.0))
        r, tl = res.rows[0], fac(res, 'tl')
        self.assertEqual(r['status'], 'maturity_default')
        self.assertAlmostEqual(r['refinancing_gap'], 260 - 50 / 0.225 - 34)
        self.assertEqual(r['refinanced_principal'], 0.0)
        self.assertAlmostEqual(tl['maturity_unpaid'], 260.0)
        self.assertAlmostEqual(tl['exposure_at_default'], 260.0)
        self.assertAlmostEqual(r['cash'], 44.0)
        self.assertAlmostEqual(r['distributable_value'], 50 * 5 + 34)

    def test_leverage_constrained_failure(self):
        res = run(self, maturity_case(240.0, max_leverage=3.0, min_interest_coverage=0.0))
        self.assertAlmostEqual(res.rows[0]['refinancing_capacity'], 150.0)
        self.assertAlmostEqual(res.rows[0]['refinancing_gap'], 240 - 150 - 36)

    def test_closed_market_requires_cash(self):
        res = run(self, maturity_case(20.0, available=False))
        r, tl = res.rows[0], fac(res, 'tl')
        self.assertEqual(r['status'], 'performing')
        self.assertAlmostEqual(r['maturity_repaid_from_cash'], 20.0)
        self.assertTrue(tl['closed'])
        res = run(self, maturity_case(240.0, available=False))
        self.assertEqual(res.rows[0]['status'], 'maturity_default')

    def test_non_maturing_debt_uses_capacity_first(self):
        """Revolver (drawn 20) matures in year 1; 200 term loan matures later.
        Leverage 5x x EBITDA 30 = 150 < 200 of other debt -> no new money, so the
        revolver must be repaid from cash. (Revolver paydown policy switched off
        so the maturity rule is tested on its own.)"""
        a = v3(years=1, sweep=('none', 0.0), repay_revolver=False,
               company=dict(opening_cash=10.0),
               facilities=[term_loan(principal=200.0, maturity_year=5),
                           revolver(opening_principal=20.0, maturity_year=1)])
        res = run(self, a)
        r = res.rows[0]
        # interest 200 x 5% + 20 x 5% = 11; cash 10 + 30 - 11 = 29; excess 19 < 20 due
        self.assertEqual(r['refinanced_principal'], 0.0)
        self.assertEqual(r['status'], 'maturity_default')
        self.assertAlmostEqual(r['refinancing_gap'], 1.0)
        # with more cash, the revolver is repaid from cash; no renewal assumption -> closed
        a['company']['opening_cash'] = 12.0
        res = run(self, a)
        self.assertEqual(res.rows[0]['status'], 'performing')
        rcf = fac(res, 'rcf')
        self.assertAlmostEqual(rcf['maturity_repaid_from_cash'], 20.0)
        self.assertTrue(rcf['closed'])
        self.assertFalse(any(f['facility_id'] == 'rcf_r1' for f in res.facility_rows))

    def test_undrawn_revolver_closes_if_market_closed(self):
        a = v3(years=2, refinancing=dict(available=False),
               facilities=[term_loan(), revolver(maturity_year=1)])
        res = run(self, a)
        self.assertTrue(fac(res, 'rcf', 1)['closed'])
        self.assertEqual(fac(res, 'rcf', 1)['commitment'], 0.0)
        self.assertAlmostEqual(res.rows[1]['available_liquidity'], res.rows[1]['cash'])


class TestHorizonAndMaturities(unittest.TestCase):
    def test_multiple_maturities_and_life_after_refinancing(self):
        """Revolver matures year 2, term loan A year 3, term loan B (6% PIK,
        2% amortisation) year 4; 6-year forecast."""
        a = v3(years=6, sweep=('none', 0.0), refinancing=dict(max_leverage=6.0),
               facilities=[revolver(maturity_year=2, replacement=dict(renew=True)),
                           term_loan('a', 60.0, 0.03, maturity_year=3),
                           term_loan('b', 40.0, 0.04, pik_rate=0.06, amortization_pct=0.02,
                                     maturity_year=4)])
        res = run(self, a)
        maturity_years = [r['year'] for r in res.rows if r['maturity_due'] > 0]
        self.assertEqual(maturity_years, [3, 4])  # revolver undrawn: renewed with 0 due
        # originals closed; replacements are new facilities with new maturities
        self.assertTrue(all(fac(res, k, 6)['closed'] for k in ('rcf', 'a', 'b')))
        self.assertEqual([fac(res, k, 6)['maturity_year'] for k in ('rcf_r2', 'a_r3', 'b_r4')],
                         [7, 8, 9])
        b5 = fac(res, 'b_r4', 5)
        self.assertEqual(b5['pik_interest'], 0.0)              # no PIK on the replacement
        self.assertEqual(b5['scheduled_amortization'], 0.0)    # no amortisation either
        self.assertAlmostEqual(b5['all_in_cash_rate'], 0.05 + 0.05)  # market spread
        # each year: principal x 1.06 PIK - 0.8 amortisation -> 41.6, 43.296, 45.09376, 46.9993856
        self.assertAlmostEqual(fac(res, 'b', 4)['maturity_repaid_by_refinancing'], 46.9993856)
        self.assertEqual(len(res.rows), 6)

    def test_maturity_after_horizon_not_tested(self):
        a = v3(years=3, facilities=[term_loan(maturity_year=7)])
        rows = run(self, a).rows
        self.assertTrue(all(r['refinancing_gap'] is None for r in rows))
        self.assertEqual(rows[-1]['status'], 'performing')

    def test_changing_maturity_leaves_operating_forecast_unchanged(self):
        five = v3(years=7, facilities=[term_loan(maturity_year=5)])
        seven = v3(years=7, facilities=[term_loan(maturity_year=7)])
        p5 = build_operating_path(prepare_assumptions(five), five['scenarios']['test'])
        p7 = build_operating_path(prepare_assumptions(seven), seven['scenarios']['test'])
        self.assertEqual(p5, p7)
        r5, r7 = run(self, five).rows, run(self, seven).rows
        self.assertEqual(len(r5), len(r7))
        self.assertEqual([r['maturity_due'] > 0 for r in r5].index(True), 4)
        self.assertEqual([r['maturity_due'] > 0 for r in r7].index(True), 6)


if __name__ == '__main__':
    unittest.main()
