"""V0.7 reference cases (docs/V07_FINANCIAL_REFERENCE_CASES.md): independent arithmetic check.

This file imports NO engine code and implements no covenant logic beyond a literal mirror of the documented domain table (guard fixtures). It recomputes the numbers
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
        liq = 12.0 + max(0.0, 25.0 - 10.0)
        self.assertEqual(liq, 27.0)
        # revised headroom: (metric - threshold) / threshold for minimum tests
        self.assertTrue(near((liq - 15.0) / 15.0, 0.8) and near((22.5 - 20.0) / 20.0, 0.125))
        self.assertTrue(near(22.5 / 11.0 - 2.5, -0.454545454545) and near((22.5 / 11.0 - 2.5) / 2.5, -0.181818181818))
        self.assertTrue(near(4.5 - 110.0 / 22.5, -0.388888888889))

    def test_c10_non_positive_ebitda(self):
        self.assertTrue(near(110.0 / -3.0, -36.666666666667))
        self.assertTrue(110.0 / -3.0 <= 4.5)          # the numeric trap a naive test would pass
        self.assertTrue(near(110.0 / 4.5 - (-3.0), 27.444444444444))
        self.assertTrue(near(-3.0 / 11.0, -0.272727272727))
        self.assertTrue(near((-23.0) / 20.0, -1.15))

    def test_c11_same_date_ordering(self):
        draw = 3.0 + 5.0 + 2.0 - 4.0
        self.assertEqual(draw, 6.0)
        end_of_day = (100.0 - 5.0 + draw) / 25.0
        start_of_day = 100.0 / 25.0
        intermediate = (100.0 + draw) / 25.0          # unsupported basis: refused, never produced
        self.assertTrue(near(end_of_day, 4.04) and near(start_of_day, 4.0) and near(intermediate, 4.24))
        self.assertTrue(end_of_day > 4.02 >= start_of_day)
        self.assertTrue(near(draw / 20.0, 0.30) and draw / 20.0 > 0.25)   # utilisation over commitment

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


class TestV07GuardFixtures(unittest.TestCase):
    """Guard fixtures G1-G18 (revision 1). Arithmetic and date checks only; no covenant logic."""

    @staticmethod
    def classify(n, d, family):
        """Mirror of the documented domain table (architecture 3.3), for the fixtures only."""
        if family == 'leverage':
            if d <= 0:
                return 'fail' if n > 0 else 'domain_undefined'
            return 'compare'
        if d == 0:
            return 'domain_undefined'
        if d < 0:
            return 'refused'
        return 'fail' if n <= 0 else 'compare'

    def test_g1_g4_domain_classes(self):
        self.assertEqual(self.classify(20.0, 0.0, 'coverage'), 'domain_undefined')       # G1
        self.assertEqual(self.classify(-3.0, 11.0, 'coverage'), 'fail')                  # G2
        self.assertEqual(self.classify(110.0, -3.0, 'leverage'), 'fail')                 # C10
        self.assertEqual(self.classify(110.0, 0.0, 'leverage'), 'fail')                  # C10
        self.assertEqual(self.classify(-5.0, -2.0, 'leverage'), 'domain_undefined')      # G4
        self.assertTrue(-5.0 / -2.0 <= 4.5)                                               # the trap G4 avoids

    def test_g2_g3_headroom(self):
        m = -3.0 / 11.0
        self.assertTrue(near(m - 2.5, -2.772727272727) and near((m - 2.5) / 2.5, -1.109090909091))
        self.assertTrue(near(1 - 2.5 / m, 10.166666666667))                               # withdrawn formula: false cushion
        net = (10.0 - 15.0) / 20.0
        self.assertTrue(near(net, -0.25) and near(4.5 - net, 4.75) and near((4.5 - net) / 4.5, 1.055555555556))

    def test_g5_strict_equality(self):
        m = 112.5 / 25.0
        self.assertEqual(m, 4.5)
        self.assertTrue(m <= 4.5 and not m < 4.5 and 4.5 - m == 0.0)

    def test_g6_rounding(self):
        from decimal import Decimal, ROUND_HALF_UP, ROUND_HALF_EVEN, ROUND_DOWN
        q = Decimal('0.01')
        a, b = Decimal('112.6') / Decimal('25'), Decimal('112.625') / Decimal('25')
        self.assertEqual((a, b), (Decimal('4.504'), Decimal('4.505')))
        t = Decimal('4.50')
        self.assertTrue(a > t and b > t)                                                  # unrounded: both fail
        self.assertEqual([x.quantize(q, ROUND_HALF_UP) for x in (a, b)], [Decimal('4.50'), Decimal('4.51')])
        self.assertEqual([x.quantize(q, ROUND_HALF_EVEN) for x in (a, b)], [Decimal('4.50'), Decimal('4.50')])
        self.assertEqual([x.quantize(q, ROUND_DOWN) for x in (a, b)], [Decimal('4.50'), Decimal('4.50')])
        self.assertTrue(abs(float(a) - 4.5) > 1e-9 * 4.5)                                 # not knife-edge

    def test_g8_liquidity_and_utilisation(self):
        self.assertEqual(max(0.0, 18.0 - 10.0), 8.0)
        self.assertEqual(4.0 + max(0.0, 18.0 - 10.0), 12.0)
        self.assertTrue(near(10.0 / 25.0, 0.40) and not near(10.0 / 25.0, 10.0 / 18.0))
        self.assertEqual(max(0.0, 18.0 - 20.0), 0.0)
        self.assertTrue(near(20.0 / 25.0, 0.80))

    def test_g9_g11_binding_dates(self):
        m, t = D('2027-06-30'), D('2027-11-20')
        self.assertEqual((t - m).days, 143)
        self.assertTrue(m + LAG <= t and D('2027-09-30') + LAG <= t)                      # both released on 11-20
        self.assertEqual(D('2027-12-31') + LAG, D('2028-02-14'))
        self.assertTrue(D('2028-02-14') > D('2027-12-31') >= D('2027-11-14'))             # G11 censoring

    def test_g12_g15_clocks(self):
        b = D('2027-08-14')
        day = timedelta(days=1)
        grace_last = b + timedelta(days=10)
        self.assertEqual(grace_last, D('2027-08-24'))
        self.assertEqual(grace_last + timedelta(days=30) + day, D('2027-09-24'))          # serial D_e
        self.assertEqual(max(grace_last, b + timedelta(days=30)) + day, D('2027-09-14'))  # concurrent D_e
        self.assertEqual(b + timedelta(days=5) + day, D('2027-08-20'))                    # grace-only D_e
        last = D('2027-08-18') + timedelta(days=30)
        self.assertEqual(last, D('2027-09-17'))                                           # G14 window
        self.assertEqual(last + day, D('2027-09-18'))
        nd = b + timedelta(days=6)
        self.assertEqual(nd, D('2027-08-20'))
        lo, hi = b + timedelta(days=30) + day, nd + timedelta(days=30) + day
        self.assertEqual((lo, hi), (D('2027-09-14'), D('2027-09-20')))
        self.assertEqual((hi - lo).days, 6)

    def test_g16_g17_population_bounds(self):
        n, kp, km, u = 10, 3, 5, 2
        self.assertEqual(kp + km + u, n)
        self.assertTrue(near(kp / n, 0.30) and near((kp + u) / n, 0.50) and near(kp / (kp + km), 0.375))
        e_kp, e_km, e_u = 1, 6, 3
        self.assertEqual(e_kp + e_km + e_u, n)
        self.assertTrue(near(e_kp / n, 0.10) and near((e_kp + e_u) / n, 0.40) and near(e_kp / 7, 0.142857142857))
        lo, hi = 0.30 - 0.20, 0.50 - 0.20
        self.assertTrue(near(lo, 0.10) and near(hi, 0.30))

    def test_g18_integrity_fingerprint_sensitivity(self):
        import hashlib
        import json

        def fp(records):
            return hashlib.sha256(json.dumps(records, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
        base = [{'test': 1, 'M': '2027-06-30', 'snap': 'h0630p1', 'thr': 4.5, 'notice': '2027-08-18'},
                {'test': 2, 'M': '2027-09-30', 'snap': 'h0930p1', 'thr': 4.5, 'notice': None}]
        variants = [
            [dict(base[0], snap='h0930p1'), base[1]],       # snapshot of another date
            [dict(base[0], snap='h0630p2'), base[1]],       # snapshot of another path
            [dict(base[0], thr=4.25), base[1]],             # threshold swapped
            [dict(base[0], notice='2027-08-20'), base[1]],  # notice input swapped
            [base[1], base[0]],                             # records reordered
        ]
        self.assertEqual(len({fp(base)} | {fp(v) for v in variants}), 1 + len(variants))



class TestV07NextTrancheSpringingCases(unittest.TestCase):
    """CV5 proposal cases S1-S10 (docs/V07_NEXT_TRANCHE_IMPLEMENTATION_PROPOSAL.md 1.3).
    Arithmetic and dates only; no covenant logic or engine code."""

    def test_s1_s4_activation_and_leverage(self):
        from decimal import Decimal
        c = Decimal('50.0')
        t = Decimal('0.35') * c
        self.assertEqual(t, Decimal('17.500'))
        self.assertTrue(Decimal('20.0') > t and near(120.0 / 25.0, 4.8) and near(5.0 - 4.8, 0.2))
        self.assertTrue(Decimal('10.0') <= t and near(110.0 / 25.0, 4.4))
        self.assertTrue(not Decimal('17.5') > t and Decimal('17.5') >= t)      # S3
        self.assertTrue(near(117.5 / 25.0, 4.7))
        self.assertTrue(near(130.0 / 25.0, 5.2) and near(130.0 / 5.0 - 25.0, 1.0))

    def test_s5_s6_deactivation_dates(self):
        b = D('2027-08-14')
        self.assertEqual(b + timedelta(days=30) + timedelta(days=1), D('2027-09-14'))
        last = b + timedelta(days=120)
        self.assertEqual((last, last + timedelta(days=1)), (D('2027-12-12'), D('2027-12-13')))
        self.assertTrue(D('2027-11-14') < last)                 # deactivation test precedes D_e
        self.assertTrue(near(5.0 / 50.0, 0.10))

    def test_s7_s10_liquidity_and_utilisation(self):
        self.assertEqual(4.0 + max(0.0, 30.0 - 10.0), 24.0)
        self.assertTrue(near(10.0 / 50.0, 0.20) and not near(10.0 / 50.0, 10.0 / 30.0))
        self.assertEqual(4.0 + max(0.0, 8.0 - 10.0), 4.0)
        self.assertEqual(4.0 + 40.0, 44.0)
        draw = 3.0 + 5.0 + 2.0 - 4.0
        self.assertEqual(draw, 6.0)
        self.assertTrue(near(draw / 20.0, 0.30) and draw / 20.0 > 0.25)
        self.assertEqual(2.0 + (20.0 - draw), 16.0)
        self.assertEqual(4.0 + 20.0, 24.0)


if __name__ == '__main__':
    unittest.main()
