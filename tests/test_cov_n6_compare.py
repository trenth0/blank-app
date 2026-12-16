"""N6 (CV8): verified paired covenant package comparisons - B minus A, per-path interval
bounds, migration tables, eligibility refusals, calendar labelling, financial identity
(synthetic data only)."""
import unittest
from fractions import Fraction

from credit_engine.covenants.compare import (CovenantComparisonError, compare_packages,
                                             migration, paired)
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import observe_verified
from tests.covenant_helpers import cov
from tests.dated_risk_helpers import batch, recovery, shipped_contract

E, N, U, R = 'KNOWN_EVENT', 'KNOWN_NO_EVENT', 'UNKNOWN', 'NOT_AT_RISK'
TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)


def v(block):
    return Fraction(block['numerator'], block['denominator'])


class TestPairedUnits(unittest.TestCase):
    def test_bounds_b_minus_a(self):
        p = paired([E, N, U, R], [E, E, N, U])
        self.assertEqual(p['orientation'], 'B minus A')
        self.assertEqual((v(p['lower']), v(p['upper'])), (Fraction(0), Fraction(1, 2)))
        m = p['marginal_difference_bounds']
        self.assertTrue(v(m['lower']) <= v(p['lower']) <= v(p['upper']) <= v(m['upper']))

    def test_unknowns_never_cancel_and_complete_point(self):
        p = paired([U, U], [U, U])
        self.assertEqual((p['status'], v(p['lower']), v(p['upper'])),
                         ('bounded', Fraction(-1), Fraction(1)))
        p = paired([E, N, N, R], [E, E, N, R])
        self.assertEqual((p['status'], v(p['point'])), ('complete', Fraction(1, 4)))

    def test_migration_table(self):
        m = migration([E, N, U, R, N], [E, E, N, U, R])
        self.assertEqual((m['event_creation'], m['event_avoidance'], m['event_persistence'],
                          m['undetermined']), (1, 0, 1, 2))
        self.assertEqual(m['rows_A_columns_B'][R][U], 1)          # not-at-risk kept distinct
        self.assertEqual(sum(m['marginal_A'].values()), 5)


class TestEngineComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(20, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.rs = recovery(cls.b)

    def obs(self, *covs, b=None, dc=None, inputs=None):
        b, dc = b or self.b, dc or self.dc
        pk = CovenantPackage(dict(schema='covenant_package_v2', covenants=list(covs)), dc)
        return observe_verified(dc, b, recovery(b), pk, inputs)

    def test_threshold_change_same_universe(self):
        a = self.obs(cov(threshold=TH(10.0), breach=NO_CLOCKS))
        b = self.obs(cov(threshold=TH(8.0), breach=NO_CLOCKS))
        c = compare_packages(a, b)
        l1 = c['covenants']['L1']
        self.assertEqual(l1['comparison_kind'], 'identical_test_universe')
        tf = l1['outputs']['test_failure']
        self.assertGreaterEqual(tf['migration']['event_creation'], 1)
        self.assertEqual(tf['migration']['event_avoidance'], 0)     # tighter never avoids
        self.assertEqual(l1['per_date']['status'], 'compared')
        self.assertEqual(l1['headroom']['status'], 'compared')
        self.assertTrue(c['financial']['structural_invariance'])
        self.assertEqual(c['financial']['incremental_expected_loss_B_minus_A'], 0.0)
        self.assertEqual(c['orientation'], 'B minus A')

    def test_calendar_difference_is_whole_horizon_only(self):
        a = self.obs(cov(threshold=TH(8.0), breach=NO_CLOCKS))
        b = self.obs(cov(threshold=TH(8.0), breach=NO_CLOCKS,
                         timing=dict(frequency_months=6)))
        l1 = compare_packages(a, b)['covenants']['L1']
        self.assertEqual(l1['comparison_kind'], 'whole_horizon_package_effect')
        self.assertIsNotNone(l1['schedule_difference'])
        self.assertEqual((l1['per_date']['status'], l1['headroom']['status']),
                         ('refused', 'refused'))

    def test_incompatible_headroom_refused_events_compared(self):
        a = self.obs(cov(threshold=TH(8.0), breach=NO_CLOCKS))
        b = self.obs(cov(threshold=TH(8.0), breach=NO_CLOCKS, metric='net_leverage',
                         profile=dict(debt_facilities='all', ebitda_window_months=12)))
        l1 = compare_packages(a, b)['covenants']['L1']
        self.assertEqual(l1['headroom']['status'], 'refused')
        self.assertIn('test_failure', l1['outputs'])

    def test_ineligible_comparisons_refused(self):
        a = self.obs(cov(threshold=TH(8.0)))
        other = batch(20, anchor_scenario='downside', seed=99)
        with self.assertRaises(CovenantComparisonError) as e:
            compare_packages(a, self.obs(cov(threshold=TH(8.0)), b=other,
                                         dc=shipped_contract(other.grid)))
        self.assertIn('different financial outcome sets', str(e.exception))
        dc2 = shipped_contract(self.b.grid, lag_days=1)
        with self.assertRaises(CovenantComparisonError):
            compare_packages(a, self.obs(cov(threshold=TH(8.0)), dc=dc2))
        with self.assertRaises(CovenantComparisonError):
            compare_packages(a, dict(records=a.records))
        short = batch(20, horizon='2030-01-01', anchor_scenario='downside')   # other horizon
        with self.assertRaises(CovenantComparisonError) as e:
            compare_packages(a, self.obs(cov(threshold=TH(8.0)), b=short,
                                         dc=shipped_contract(short.grid)))
        self.assertIn('different financial outcome sets', str(e.exception))

    def test_unexecuted_and_unmatched(self):
        a = self.obs(cov(threshold=TH(8.0)), cov(id='Z9', timing=dict(
            measurement_basis='contract_silent')))
        b = self.obs(cov(threshold=TH(8.0)), cov(id='Z9', timing=dict(
            measurement_basis='contract_silent')), cov(id='Q2', threshold=TH(9.0)))
        c = compare_packages(a, b)
        self.assertEqual(c['covenants']['Z9']['status'], 'not_compared')
        self.assertEqual(c['unmatched'], dict(only_A=[], only_B=['Q2']))

    def test_undefined_el_not_manufactured(self):
        bb = batch(30, horizon='2034-01-01')                     # contains a refused path
        dc = shipped_contract(bb.grid)
        a = self.obs(cov(threshold=TH(8.0)), b=bb, dc=dc)
        b = self.obs(cov(threshold=TH(7.0)), b=bb, dc=dc)
        f = compare_packages(a, b)['financial']
        self.assertTrue(f['structural_invariance'])
        self.assertIsNone(f['incremental_expected_loss_B_minus_A'])
        self.assertIn('no numerical zero', f['expected_loss_note'])


if __name__ == '__main__':
    unittest.main()
