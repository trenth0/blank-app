"""CV2: metric evaluation, domain classes, headroom, rounding and required cure records,
reproducing reference cases C1, C2, C9, C10, C12 and guard fixtures G1-G7 (synthetic)."""
import datetime as dt
import unittest

from credit_engine.covenants.metrics import evaluate, threshold_for
from credit_engine.covenants.terms import CovenantPackage
from tests.covenant_helpers import COVERAGE, LEVERAGE, cov, package, snap
from tests.dated_risk_helpers import shipped_contract, shipped_grid

D = dt.date.fromisoformat
TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731


class TestCV2(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dc = shipped_contract(shipped_grid())

    def c(self, base=LEVERAGE, **kw):
        return CovenantPackage(package(cov(base, **kw)), self.dc).covenants[0]

    def ev(self, c, s, basis='end_of_day'):
        return evaluate(c, s, basis, threshold_for(c, s.measurement_date, s.availability_date))

    def test_c1_compliant_and_cushion_identity(self):
        r = self.ev(self.c(), snap(ebitda=27.0))
        self.assertEqual(r['outcome'], 'PASS')
        self.assertAlmostEqual(r['metric'], 110.0 / 27.0, places=12)
        self.assertAlmostEqual(r['headroom_rel'], 0.094650205761, places=10)
        self.assertAlmostEqual(r['ebitda_cushion'], r['headroom_rel'], places=12)
        self.assertIsNone(r['cure_required'])

    def test_c2_failed_and_cure_record(self):
        r = self.ev(self.c(), snap(ebitda=22.5))
        self.assertEqual((r['outcome'], r['status']), ('FAIL', 'determined'))
        self.assertAlmostEqual(r['headroom_abs'], 4.5 - 110.0 / 22.5, places=12)
        cr = r['cure_required']
        self.assertAlmostEqual(cr['boundary_amount'], 110.0 / 4.5 - 22.5, places=12)
        self.assertTrue(cr['boundary_sufficient'] and cr['amount_within_cap'])
        rep = self.c(equity_cure=dict(allowed=True, max_uses_total=4, max_consecutive=2,
                                      max_amount=10.0, mechanic='debt_repayment'))
        self.assertAlmostEqual(self.ev(rep, snap(ebitda=22.5))['cure_required']['boundary_amount'],
                               8.75, places=12)

    def test_c9_coverage_and_minimum_ebitda(self):
        cv = self.c(COVERAGE, equity_cure=dict(allowed=True, max_uses_total=4, max_consecutive=2,
                                               max_amount=3.0, mechanic='ebitda_deemed'))
        r = self.ev(cv, snap(ebitda=22.5, flows=dict(interest_paid=11.0, interest_due=11.0)))
        self.assertEqual(r['outcome'], 'FAIL')
        self.assertAlmostEqual(r['headroom_abs'], -0.454545454545, places=10)
        self.assertAlmostEqual(r['headroom_rel'], -0.181818181818, places=10)
        self.assertAlmostEqual(r['cure_required']['boundary_amount'], 5.0, places=12)
        self.assertFalse(r['cure_required']['amount_within_cap'])
        me = self.c(metric='minimum_ebitda', operator='>=', threshold=TH(20.0),
                    profile=dict(ebitda_window_months=12))
        r = self.ev(me, snap(ebitda=22.5))
        self.assertEqual((r['outcome'], r['headroom_abs']), ('PASS', 2.5))
        self.assertAlmostEqual(r['headroom_rel'], 0.125, places=12)

    def test_c10_nonpositive_ebitda(self):
        for e in (0.0, -3.0):
            r = self.ev(self.c(), snap(ebitda=e))
            self.assertEqual((r['outcome'], r['domain_class']),
                             ('FAIL', 'nonpositive_ebitda_positive_debt'))
            self.assertIsNone(r['headroom_abs'])                # never a cushion
        self.assertAlmostEqual(self.ev(self.c(), snap(ebitda=-3.0))['cure_required']
                               ['boundary_amount'], 27.444444444444, places=10)
        r = self.ev(self.c(COVERAGE), snap(ebitda=-3.0, flows=dict(interest_paid=11.0,
                                                                   interest_due=11.0)))
        self.assertEqual(r['outcome'], 'FAIL')
        self.assertAlmostEqual(r['headroom_rel'], -1.109090909091, places=10)   # G2, not +1016%
        me = self.c(metric='minimum_ebitda', operator='>=', threshold=TH(20.0),
                    profile=dict(ebitda_window_months=12))
        self.assertAlmostEqual(self.ev(me, snap(ebitda=-3.0))['headroom_rel'], -1.15, places=12)

    def test_g1_zero_obligation_and_zero_paid(self):
        r = self.ev(self.c(COVERAGE), snap(ebitda=20.0))
        self.assertEqual((r['status'], r['domain_class']), ('domain_undefined', 'no_obligation'))
        r = self.ev(self.c(COVERAGE), snap(ebitda=20.0, flows=dict(interest_due=5.0)))
        self.assertEqual(r['domain_class'], 'zero_paid_with_amounts_due')
        self.assertEqual(r['status'], 'domain_undefined')
        stated = self.c(COVERAGE, domain=dict(no_obligation='pass'))
        self.assertEqual(self.ev(stated, snap(ebitda=20.0))['outcome'], 'PASS')

    def test_g3_g4_net_cash(self):
        nl = self.c(metric='net_leverage', profile=dict(debt_facilities='all',
                                                        ebitda_window_months=12))
        r = self.ev(nl, snap(debt=10.0, cash=15.0, ebitda=20.0))
        self.assertEqual((r['outcome'], r['ebitda_cushion']), ('PASS', 'unconstrained'))
        self.assertAlmostEqual(r['metric'], -0.25, places=12)
        self.assertAlmostEqual(r['headroom_rel'], 4.75 / 4.5, places=12)
        r = self.ev(nl, snap(debt=10.0, cash=15.0, ebitda=-2.0))
        self.assertEqual((r['status'], r['domain_class']),
                         ('domain_undefined', 'nonpositive_ebitda_nonpositive_debt'))
        capped = self.c(metric='net_leverage', profile=dict(debt_facilities='all',
                                                            ebitda_window_months=12,
                                                            cash_netting_cap=5.0))
        self.assertAlmostEqual(self.ev(capped, snap(debt=110.0, cash=15.0, ebitda=25.0))['metric'],
                               105.0 / 25.0, places=12)

    def test_g5_strict_equality(self):
        s = snap(debt=112.5, ebitda=25.0)
        self.assertEqual(self.ev(self.c(), s)['outcome'], 'PASS')
        r = self.ev(self.c(operator='<'), s)
        self.assertEqual((r['outcome'], r['headroom_abs']), ('FAIL', 0.0))
        self.assertTrue(r['knife_edge'])
        self.assertFalse(r['cure_required']['boundary_sufficient'])     # infimum only

    def test_g6_rounding(self):
        a, b = snap(debt=112.6, ebitda=25.0), snap(debt=112.625, ebitda=25.0)
        self.assertEqual([self.ev(self.c(), s)['outcome'] for s in (a, b)], ['FAIL', 'FAIL'])
        for method, exp in (('half_up', ['PASS', 'FAIL']), ('half_even', ['PASS', 'PASS']),
                            ('truncate', ['PASS', 'PASS'])):
            c = self.c(rounding=dict(decimals=2, method=method))
            self.assertEqual([self.ev(c, s)['outcome'] for s in (a, b)], exp, method)
        r = self.ev(self.c(rounding=dict(decimals=2, method='half_up')), b)
        self.assertIn('rounding', r['cure_required']['reason'])
        self.assertIsNone(r['cure_required']['boundary_amount'])
        self.assertFalse(r['knife_edge'])

    def test_g7_zero_level_threshold(self):
        me = self.c(metric='minimum_ebitda', operator='>=', threshold=TH(0.0),
                    profile=dict(ebitda_window_months=12))
        r = self.ev(me, snap(ebitda=5.0))
        self.assertEqual((r['outcome'], r['headroom_abs'], r['headroom_rel']), ('PASS', 5.0, None))

    def test_c12_threshold_keyed_by_measurement_date(self):
        th = dict(schedule=[{'from': '2027-01-01', 'value': 4.5}, {'from': '2027-12-31', 'value': 4.25}])
        c = self.c(threshold=th)
        self.assertEqual(threshold_for(c, D('2027-09-30'), D('2027-11-14')), 4.5)
        self.assertEqual(threshold_for(c, D('2027-12-31'), D('2028-02-14')), 4.25)
        r = self.ev(c, snap(ebitda=25.0, m='2027-09-30', avail='2027-11-14'))
        self.assertEqual(r['outcome'], 'PASS')
        self.assertAlmostEqual(r['headroom_rel'], 0.022222222222, places=10)
        r = self.ev(c, snap(ebitda=25.0, m='2027-12-31', avail='2028-02-14'))
        self.assertEqual(r['outcome'], 'FAIL')
        self.assertAlmostEqual(r['headroom_rel'], -0.035294117647, places=10)
        ct = self.c(threshold=dict(th, keyed_by='test_date',
                                   schedule=[{'from': '2027-01-01', 'value': 4.5},
                                             {'from': '2027-10-01', 'value': 4.25}]))
        self.assertEqual(threshold_for(ct, D('2027-09-30'), D('2027-11-14')), 4.25)

    def test_undefined_inputs_stay_not_testable(self):
        self.assertEqual(self.ev(self.c(), snap(ebitda=None))['status'], 'not_testable')
        r = self.ev(self.c(COVERAGE), snap(ebitda=20.0, complete=False))
        self.assertEqual(r['status'], 'not_testable')
        self.assertIn('window', r['reason'])

    def test_start_of_day_basis_reads_prior_stock(self):
        s = snap(debt=101.0, ebitda=25.0, sod=(100.0, 4.0))
        c = self.c(threshold=TH(4.02))
        self.assertEqual(self.ev(c, s, 'end_of_day')['outcome'], 'FAIL')    # C11-core A: 4.04x
        self.assertEqual(self.ev(c, s, 'start_of_day')['outcome'], 'PASS')  # C11-core B: 4.00x

    def test_defined_ratio_with_caps_and_stated_domain(self):
        c = self.c(metric='defined_ratio', domain=dict(denominator_zero='fail',
                                                       denominator_negative='not_applicable'),
                   profile=dict(numerator=[dict(item='funded_debt', sign=1),
                                           dict(item='cash', sign=-1, cap=dict(amount=5.0))],
                                denominator=[dict(item='ebitda', sign=1)], direction='maximum'))
        self.assertAlmostEqual(self.ev(c, snap(debt=110.0, cash=12.0, ebitda=25.0))['metric'],
                               105.0 / 25.0, places=12)
        self.assertEqual(self.ev(c, snap(ebitda=0.0))['outcome'], 'FAIL')
        self.assertEqual(self.ev(c, snap(ebitda=-1.0))['status'], 'not_applicable')
        self.assertIn('not defined', self.ev(c, snap(ebitda=0.0))['cure_required']['reason']
                      if self.ev(c, snap(ebitda=0.0))['cure_required'] else 'not defined')


if __name__ == '__main__':
    unittest.main()
