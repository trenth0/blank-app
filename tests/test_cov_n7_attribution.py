"""N7 (CV8): exact Shapley attribution of covenant outputs - efficiency, interaction,
order invariance, genuine zeros, refusals (unknown/invalid coalitions, calendar changes,
incompatible headroom, budget, overlap, unsupported counterfactuals) and zero financial
attribution (synthetic data only)."""
import copy
import unittest
from fractions import Fraction

from credit_engine.covenants.attribution import CovenantAttributionError, attribute_covenants
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import observe_verified
from tests.covenant_helpers import cov
from tests.dated_risk_helpers import batch, recovery, shipped_contract

TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
ACT = dict(measure='revolver_utilisation', operator='>', threshold=0.3, revolvers='all')


def F(d):
    return Fraction(d['numerator'], d['denominator'])


class TestAttribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(20, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.doc = dict(schema='covenant_package_v2', covenants=[
            cov(id='L1', threshold=TH(10.0), breach=NO_CLOCKS),
            cov(id='L2', threshold=TH(10.0), breach=NO_CLOCKS),
            cov(id='S1', threshold=TH(9.0), breach=NO_CLOCKS, activation=ACT)])
        cls.pk = CovenantPackage(cls.doc, cls.dc)
        cls.obs = observe_verified(cls.dc, cls.b, recovery(cls.b), cls.pk)

    def run_groups(self, groups, **kw):
        return attribute_covenants(self.obs, copy.deepcopy(self.doc), self.dc, groups, **kw)

    def g(self, gid, *changes):
        return dict(id=gid, changes=[dict(op=o, covenant_id=c, value=v) for o, c, v in changes])

    def check_efficiency(self, out):
        for name, r in out['outputs'].items():
            if r['status'] == 'attributed' and isinstance(r['total_change'], dict):
                self.assertTrue(r['efficiency_exact'], name)
                self.assertEqual(sum(F(v) for v in r['contributions'].values()),
                                 F(r['total_change']), name)

    def test_one_group(self):
        out = self.run_groups([self.g('tight', ('set_threshold_schedule', 'L1', TH(8.0)['schedule']))])
        r = out['outputs']['L1.test_failure']
        self.assertEqual(r['status'], 'attributed')
        self.assertGreater(F(r['total_change']), 0)
        self.assertEqual(r['contributions']['tight'], r['total_change'])
        self.assertEqual(out['coalitions_evaluated'], 2)
        self.check_efficiency(out)

    def test_independent_groups_genuine_zero_and_order_invariance(self):
        g1 = self.g('a_l1', ('set_threshold_schedule', 'L1', TH(8.0)['schedule']))
        g2 = self.g('b_l2', ('set_threshold_schedule', 'L2', TH(7.5)['schedule']))
        out = self.run_groups([g1, g2])
        r = out['outputs']['L1.test_failure']
        self.assertEqual(F(r['contributions']['b_l2']), 0)                # genuine zero
        self.assertEqual(out['outputs']['L2.test_failure']['contributions']['a_l1']['value'], 0.0)
        self.check_efficiency(out)
        self.assertEqual(self.run_groups([g2, g1])['fingerprint'], out['fingerprint'])
        self.assertEqual(self.run_groups([g1, g2])['fingerprint'], out['fingerprint'])

    def test_interacting_springing_terms(self):
        out = self.run_groups([
            self.g('act_thr', ('set_activation_threshold', 'S1', 0.15)),
            self.g('act_op', ('set_activation_operator', 'S1', '>=')),
            self.g('lev', ('set_threshold_schedule', 'S1', TH(8.0)['schedule']))])
        self.assertEqual(out['coalitions_evaluated'], 8)
        for name in ('S1.activation', 'S1.test_failure'):
            self.assertEqual(out['outputs'][name]['status'], 'attributed', out['outputs'][name])
        self.check_efficiency(out)

    def test_no_effect_group(self):
        out = self.run_groups([self.g('notice', ('set_notice_days', 'L1', 10))])
        for k, r in out['outputs'].items():
            if r['status'] == 'attributed' and isinstance(r['total_change'], dict):
                self.assertEqual(F(r['contributions']['notice']), 0, k)

    def test_unknown_coalition_refuses_only_affected_outputs(self):
        out = self.run_groups([self.g('clocks', ('set_clocks', 'L1', dict(
            notice_days=6, cure_days=30, cure_anchor='notice')))])
        self.assertEqual(out['outputs']['L1.contractual_eod']['status'], 'refused')
        self.assertIn('unknown', out['outputs']['L1.contractual_eod']['reason'])
        self.assertEqual(out['outputs']['L1.test_failure']['status'], 'attributed')

    def test_refusals(self):
        bad = [
            ([self.g('f', ('set_test_frequency', 'L1', 6))], 'common test universe'),
            ([self.g('x', ('set_threshold_schedule', 'L1', TH(8.0)['schedule'])),
              self.g('y', ('set_threshold_schedule', 'L1', TH(7.0)['schedule']))], 'overlap'),
            ([dict(self.g('x', ('set_threshold_schedule', 'L1', TH(8.0)['schedule']),
                          ('set_threshold_schedule', 'L1', TH(7.0)['schedule'])),
                   rationale='r')], 'contradictory'),
            ([self.g('n', ('set_notice_days', 'L1', 5)),
              self.g('c', ('set_clocks', 'L1', dict(notice_days=3, cure_days=10)))], 'overlap'),
            ([self.g('c', ('set_clocks', 'L1', dict(threshold=3)))], 'set_clocks value'),
            ([self.g('x', ('set_notice_days', 'L1', 5), ('set_notice_days', 'L2', 5))],
             'documented rationale'),
            ([dict(self.g('x', ('set_notice_days', 'L1', 5)), requires=['y'])],
             'unsupported group field'),
            ([self.g('x', ('set_activation_threshold', 'L1', 0.2))], 'not a springing'),
            ([self.g('x', ('waive', 'L1', None))], 'unsupported change'),
            ([self.g(f'g{i}', ('set_notice_days', f'L{i}', 5)) for i in range(7)], 'exceed'),
            ([self.g('bad', ('set_clocks', 'L1', dict(grace_days=10, cure_days=30,
                                                      cure_anchor='breach')))], 'invalid package'),
        ]
        for groups, match in bad:
            with self.subTest(match=match):
                with self.assertRaises(CovenantAttributionError) as e:
                    self.run_groups(groups)
                self.assertIn(match, str(e.exception))
        with self.assertRaises(CovenantAttributionError) as e:
            self.run_groups([self.g('a', ('set_notice_days', 'L1', 5)),
                             self.g('b', ('set_notice_days', 'L2', 5)),
                             self.g('c', ('set_notice_days', 'S1', 5))], max_evaluations=4)
        self.assertIn('budget', str(e.exception))

    def test_incompatible_headroom_refused(self):
        out = self.run_groups([self.g('prof', ('set_profile', 'L1', dict(
            debt_facilities=['first_lien_tl'], ebitda_window_months=12)))])
        self.assertEqual(out['outputs']['L1.headroom_median_exact_minimum']['status'], 'refused')
        self.assertEqual(out['outputs']['L2.headroom_median_exact_minimum']['status'],
                         'attributed')                  # other covenants stay comparable
        self.assertEqual(out['outputs']['L1.test_failure']['status'], 'attributed')

    def test_financial_identity_and_wrong_baseline(self):
        out = self.run_groups([self.g('tight', ('set_threshold_schedule', 'L1', TH(8.0)['schedule']))])
        self.assertTrue(out['financial']['identical_across_coalitions'])
        self.assertEqual(out['financial']['attribution'], 'exactly zero for every group')
        other = copy.deepcopy(self.doc)
        other['covenants'][0]['threshold'] = TH(9.5)
        with self.assertRaises(CovenantAttributionError):
            attribute_covenants(self.obs, other, self.dc, [self.g('t', (
                'set_threshold_schedule', 'L1', TH(8.0)['schedule']))])

    def test_headroom_attribution_exact(self):
        out = self.run_groups([self.g('tight', ('set_threshold_schedule', 'L1',
                                                TH(8.0)['schedule']))])
        r = out['outputs']['L1.headroom_median_exact_minimum']
        self.assertEqual(r['status'], 'attributed', r)
        self.assertAlmostEqual(r['total_change']['value'], -2.0, places=9)
        self.check_efficiency(out)


if __name__ == '__main__':
    unittest.main()
