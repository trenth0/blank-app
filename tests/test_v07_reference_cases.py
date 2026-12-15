"""V0.7 reference cases (docs/V07_FINANCIAL_REFERENCE_CASES.md): independent arithmetic check.

This file implements NO covenant logic and imports NO engine code. It recomputes the numbers
and dates printed in the proposal document with the standard library only, so that the
reference values the future implementation must reproduce are themselves verified.
Synthetic data only."""
import unittest
from datetime import date, timedelta

D = date.fromisoformat
LAG = timedelta(days=45)


def near(a, b, tol=1e-9):
    return abs(a - b) <= tol


class TestV07ReferenceArithmetic(unittest.TestCase):
    def test_c1_compliant_leverage_and_cushion_identity(self):
        ttm, debt = 6.0 + 6.5 + 7.0 + 7.5, 100.0 + 10.0
        lev = debt / ttm
        self.assertEqual(ttm, 27.0)
        self.assertTrue(near(lev, 4.074074074074074))
        self.assertTrue(lev <= 4.50)
        head, cushion = 1 - lev / 4.5, 1 - (debt / 4.5) / ttm
        self.assertTrue(near(head, 0.0946502057613) and near(head, cushion, 1e-12))
        self.assertEqual(D('2027-06-30') + LAG, D('2027-08-14'))

    def test_c2_failed_leverage_amounts(self):
        ttm, debt = 6.0 + 6.0 + 5.5 + 5.0, 110.0
        self.assertEqual(ttm, 22.5)
        self.assertTrue(near(debt / ttm, 4.888888888889, 1e-9) and debt / ttm > 4.5)
        self.assertTrue(near(1 - (debt / ttm) / 4.5, -0.0864197530864, 1e-9))
        self.assertTrue(near(debt / 4.5 - ttm, 1.944444444444, 1e-9))
        self.assertTrue(near(4.5 * ttm, 101.25) and near(debt - 4.5 * ttm, 8.75))

    def test_c3_c4_springing(self):
        self.assertTrue(near(20.0 / 50.0, 0.40) and 20.0 / 50.0 > 0.35)
        self.assertTrue(near(120.0 / 25.0, 4.80) and near(1 - 4.80 / 5.0, 0.04))
        self.assertTrue(near(15.0 / 50.0, 0.30) and 15.0 / 50.0 <= 0.35)
        self.assertTrue(near(115.0 / 20.0, 5.75) and 115.0 / 20.0 > 5.0)     # shadow only
        self.assertTrue(near(17.5 / 50.0, 0.35))                              # equality case
        self.assertTrue(near(117.5 / 20.0, 5.875))

    def test_c5_lag_and_fallback(self):
        self.assertEqual(D('2027-06-30') + LAG, D('2027-08-14'))
        self.assertEqual(D('2027-09-30') + LAG, D('2027-11-14'))             # not visible 08-14
        self.assertTrue(D('2027-11-14') > D('2027-08-14') > D('2027-08-10'))
        self.assertTrue(near(110.0 / 26.0, 4.230769230769))

    def test_c6_c7_dates_and_cure(self):
        ident = D('2027-08-14')
        self.assertEqual(ident + timedelta(days=6), D('2027-08-20'))
        notice = D('2027-08-18')
        self.assertEqual(notice + timedelta(days=30), D('2027-09-17'))
        self.assertEqual(notice + timedelta(days=31), D('2027-09-18'))        # rights date
        self.assertEqual(D('2027-06-30') + timedelta(days=30), D('2027-07-30'))   # wrong anchor
        self.assertEqual(D('2027-08-20') + timedelta(days=30), D('2027-09-19'))   # wrong anchor
        need = 110.0 / 4.5 - 22.5
        self.assertTrue(near(need, 1.944444444444) and need <= 3.0)
        self.assertTrue(near(110.0 / 24.5, 4.489795918367) and 110.0 / 24.5 <= 4.5)
        self.assertTrue(near(110.0 / 24.0, 4.583333333333) and 110.0 / 24.0 > 4.5)

    def test_c9_multiple_failures(self):
        self.assertTrue(near(22.5 / 11.0, 2.045454545455) and 22.5 / 11.0 < 2.5)
        self.assertTrue(near(2.5 * 11.0 - 22.5, 5.0) and 5.0 > 3.0)
        liq = 12.0 + (25.0 - 10.0)
        self.assertEqual(liq, 27.0)
        self.assertTrue(near(1 - 15.0 / liq, 0.444444444444) and near(1 - 20.0 / 22.5, 0.111111111111))

    def test_c10_non_positive_ebitda(self):
        self.assertTrue(near(110.0 / -3.0, -36.666666666667))
        self.assertTrue(110.0 / -3.0 <= 4.5)          # the numeric trap a naive test would pass
        self.assertTrue(near(110.0 / 4.5 - (-3.0), 27.444444444444))
        self.assertTrue(near(-3.0 / 11.0, -0.272727272727))

    def test_c11_same_date_ordering(self):
        draw = 3.0 + 5.0 + 2.0 - 4.0
        self.assertEqual(draw, 6.0)
        after = (100.0 - 5.0 + draw) / 25.0
        before = 100.0 / 25.0
        self.assertTrue(near(after, 4.04) and near(before, 4.0))
        self.assertTrue(after > 4.02 >= before)
        self.assertTrue(near(draw / 20.0, 0.30) and draw / 20.0 > 0.25)

    def test_c12_threshold_by_measurement_date(self):
        lev = 110.0 / 25.0
        self.assertTrue(near(lev, 4.40) and lev <= 4.50 and lev > 4.25)
        self.assertTrue(near(1 - lev / 4.5, 0.022222222222) and near(1 - lev / 4.25, -0.035294117647))
        self.assertEqual(D('2027-09-30') + LAG, D('2027-11-14'))
        self.assertEqual(D('2027-12-31') + LAG, D('2028-02-14'))

    def test_c13_ledger_and_joint_timing(self):
        c = 12.0 + 2.5 - 3.0 - 1.0
        self.assertEqual(c, 10.5)
        self.assertEqual(c + 2.0 - 4.0, 8.5)
        cash = 10.5 - 8.0
        self.assertEqual(cash, 2.5)
        self.assertTrue(near(3.0 - cash, 0.5))
        self.assertEqual((D('2027-12-31') - D('2027-08-14')).days, 139)
        self.assertEqual(17 + 30 + 31 + 30 + 31, 139)

    def test_c14_pricing_step_up(self):
        d1, d2 = (D('2027-12-31') - D('2027-09-30')).days, (D('2028-03-31') - D('2027-12-31')).days
        self.assertEqual((d1, d2), (92, 91))                                   # 2028 is a leap year
        base, up = 100.0 * 0.10 * 92 / 360, 100.0 * 0.105 * 92 / 360
        self.assertTrue(near(base, 2.555555555556) and near(up, 2.683333333333))
        self.assertTrue(near(up - base, 0.127777777778))
        self.assertTrue(near(100.0 * 0.10 * 91 / 360, 2.527777777778))
        self.assertTrue(D('2027-09-30') >= D('2027-08-14') > D('2027-06-30'))   # period starts
        self.assertTrue(D('2027-12-31') >= D('2027-11-14'))                     # reverts


if __name__ == '__main__':
    unittest.main()
