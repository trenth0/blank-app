"""V0.6.0-V0.6.2: comparison basis, paired estimators, migration and decompositions.
Reference cases from docs/V06_COMPARISON_PROPOSAL.md section 10 (R1, R3-R6, R8)."""
import unittest

from credit_engine.comparison import ComparisonRefused, comparison_basis, paired_metrics
from credit_engine.comparison.paired import path_level_decomposition, portfolio_shapley
from credit_engine.contracts import ChangeRequest, apply_change, financing_to_contract
from credit_engine.paths import generate
from credit_engine.paths.derive import derive_path_set
from credit_engine.risk import evaluate_contract_outcomes
from tests.comparison_helpers import R1_A, R1_B, synthetic_set
from tests.contract_helpers import synthetic
from tests.paths_helpers import assumptions, settings


def spread_change(version, delta=0.02, idx=-1):
    f = version.terms['facilities'][idx]
    return apply_change(version, ChangeRequest(
        operation='set_facility_term', facility_id=f['id'], field='interest/cash_spread',
        value=f['interest']['cash_spread'] + delta, reason='test', requested_by='analyst')).after


class TestR1HandCalculated(unittest.TestCase):
    def setUp(self):
        self.a, self.b = synthetic_set(R1_A, '0'), synthetic_set(R1_B, '1')
        self.m, self.va, self.vb, self.ga, self.gb = paired_metrics(self.a, self.b)

    def test_paired_deltas_and_migration(self):
        b = self.m['borrower']
        self.assertAlmostEqual(b['expected_loss']['delta'], 14 / 6)
        self.assertAlmostEqual(b['expected_loss']['baseline'], 70 / 6)
        self.assertEqual(b['default_frequency']['delta'], 0.0)                 # ΔPD = 0 while ΔEL > 0
        mig = self.m['borrower_migration']
        self.assertEqual(mig['table'], dict(n00=2, n01=1, n10=1, n11=2))
        self.assertEqual(mig['common_default_timing'], dict(earlier=1, same_year=1, later=0))
        self.assertEqual(mig['common_default_year_shift'], {'-1': 1, '0': 1})
        self.assertEqual(mig['new_defaults_by_year'], [0, 0, 1])
        self.assertEqual(mig['avoided_defaults_by_year'], [1, 0, 0])
        self.assertAlmostEqual(self.m['lender']['expected_loss']['delta'], 0.1 * 14 / 6)
        self.assertAlmostEqual(b['conditional_ead_on_borrower_defaults']['delta']['value'],
                               280 / 3 - 310 / 3)

    def test_path_level_decomposition(self):
        d = path_level_decomposition(self.va, self.vb, 'borrower')
        self.assertAlmostEqual(d['common_default_severity_effect'], 4.0)
        self.assertAlmostEqual(d['common_default_exposure_effect'], 0.75)
        self.assertAlmostEqual(d['common_default_lgd_effect'], 3.25)
        self.assertAlmostEqual(d['new_default_effect'], 20 / 6)
        self.assertAlmostEqual(d['avoided_default_effect'], -5.0)
        self.assertAlmostEqual(d['total_delta_expected_loss'], 14 / 6)
        self.assertEqual(d['common_defaults_with_zero_exposure_on_a_side'], 0)

    def test_portfolio_shapley_and_opposite_sign(self):
        s = portfolio_shapley(self.ga, self.gb, 'borrower')['value']
        self.assertAlmostEqual(s['pd_effect'], 0.0)
        self.assertAlmostEqual(s['conditional_ead_effect'], -1.314516129032258)
        self.assertAlmostEqual(s['lgd_effect'], 3.6478494623655906)
        path_exposure = path_level_decomposition(self.va, self.vb, 'borrower')['common_default_exposure_effect']
        self.assertGreater(path_exposure, 0)
        self.assertLess(s['conditional_ead_effect'], 0)                       # the two views differ in sign

    def test_antisymmetry(self):
        r, *_ = paired_metrics(self.b, self.a)
        self.assertAlmostEqual(r['borrower']['expected_loss']['delta'], -14 / 6)
        t, u = self.m['borrower_migration']['table'], r['borrower_migration']['table']
        self.assertEqual((t['n01'], t['n10'], t['n11'], t['n00']), (u['n10'], u['n01'], u['n11'], u['n00']))


class TestEdgeCases(unittest.TestCase):
    def test_r3_identical(self):
        a = synthetic_set(R1_A, '0')
        m, va, vb, ga, gb = paired_metrics(a, a)
        self.assertEqual(m['borrower']['expected_loss']['delta'], 0.0)
        self.assertEqual(m['borrower_migration']['table']['n01'] + m['borrower_migration']['table']['n10'], 0)

    def test_r6_zero_defaults_both_sides(self):
        a, b = synthetic_set([None] * 5, '0'), synthetic_set([None] * 5, '1')
        m, va, vb, ga, gb = paired_metrics(a, b)
        self.assertEqual(m['lender']['expected_loss']['delta'], 0.0)
        self.assertIn('no_defaults', m['borrower']['conditional_ead_on_borrower_defaults']['delta']['reason'])
        d = path_level_decomposition(va, vb, 'lender')
        self.assertEqual(d['total_delta_expected_loss'], 0.0)
        s = portfolio_shapley(ga, gb, 'lender')
        self.assertIsNone(s['value'])
        self.assertIn('no_defaults', s['reason'])

    def test_r8_lender_migration_differs_from_borrower(self):
        """A larger replacement participation: same borrower defaults, new lender exposure."""
        spec = [(2, 100.0, 50.0), None, (3, 80.0, 0.0)]
        a = synthetic_set(spec, '0', share=0.0, cohort='replacement')
        b = synthetic_set(spec, '1', share=0.25, cohort='replacement')
        m, *_ = paired_metrics(a, b)
        self.assertEqual(m['borrower_migration']['table'], dict(n00=1, n01=0, n10=0, n11=2))
        self.assertEqual(m['lender']['exposed_at_default_frequency']['migration'], dict(n00=1, n01=2, n10=0, n11=0))
        self.assertEqual(m['lender']['loss_positive_frequency']['migration'], dict(n00=2, n01=1, n10=0, n11=0))
        self.assertAlmostEqual(m['lender']['exposed_at_default_frequency']['delta'], 2 / 3)
        self.assertAlmostEqual(m['lender']['loss_positive_frequency']['delta'], 1 / 3)
        self.assertEqual((m['lender']['exposed_at_default_frequency']['baseline'],
                          m['lender']['exposed_at_default_frequency']['alternative']), (0.0, 2 / 3))
        self.assertAlmostEqual(m['lender']['expected_loss']['delta'], 0.25 * 50 / 3)
        self.assertEqual(m['borrower']['expected_loss']['delta'], 0.0)

    def test_zero_exposure_common_default_is_disclosed(self):
        a = synthetic_set([(1, 0.0, 0.0), (2, 50.0, 10.0)], '0')
        b = synthetic_set([(1, 40.0, 10.0), (2, 50.0, 10.0)], '1')
        m, va, vb, *_ = paired_metrics(a, b)
        d = path_level_decomposition(va, vb, 'borrower')
        self.assertEqual(d['common_defaults_with_zero_exposure_on_a_side'], 1)
        self.assertIn('not an observed or defined LGD', d['note'])
        self.assertAlmostEqual(d['common_default_exposure_effect'] + d['common_default_lgd_effect'], 5.0)


class TestBasisOnEnginePaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = assumptions()
        cls.ps = generate(cls.a, settings(path_count=120, anchor_scenario='downside'))
        cls.v1 = financing_to_contract(cls.a['financing'], 'basis', 7)
        cls.base = evaluate_contract_outcomes(cls.ps, cls.v1)

    def test_multi_alternative_classification(self):
        v2 = spread_change(self.v1)
        alt = evaluate_contract_outcomes(self.ps, v2)
        derived = derive_path_set(self.ps, {'company.opening_cash': self.ps.metadata['inputs']['company']['opening_cash'] + 15.0},
                                  reason='sources and uses reconciled', analyst='analyst')
        combined = evaluate_contract_outcomes(derived, v2)
        econ = evaluate_contract_outcomes(derived, self.v1)
        b = comparison_basis(self.base, [alt, combined, econ, self.base],
                             ['spread', 'spread_and_cash', 'cash_only', 'same'])
        kinds = [s.get('kind') for s in b['sides'][1:]]
        self.assertEqual(kinds, ['pure_contract', 'contract_and_economic_input', 'economic_input', 'identical'])
        self.assertEqual([s['attribution_eligible'] for s in b['sides'][1:]], [True, False, False, False])
        self.assertIn('NOT attributed', b['sides'][2]['attribution_note'])
        self.assertEqual(b['scope']['evaluation_scope'], 'complete')

    def test_refusals_collect_every_reason(self):
        other = evaluate_contract_outcomes(generate(self.a, settings(path_count=120, seed=99,
                                                                     anchor_scenario='downside')), self.v1)
        fewer = evaluate_contract_outcomes(generate(self.a, settings(path_count=60, anchor_scenario='downside')), self.v1)
        with self.assertRaises(ComparisonRefused) as ctx:
            comparison_basis(self.base, [other, fewer], ['other_seed', 'fewer_paths'])
        self.assertEqual(len(ctx.exception.reasons), 2)
        self.assertTrue(ctx.exception.reasons[0].startswith('other_seed: '))
        for bad in (dict(alternatives=[]), dict(alternatives=[self.base], labels=['a', 'b']),
                    dict(alternatives=[self.base, self.base], labels=['x', 'x'])):
            with self.subTest(bad=bad), self.assertRaises(ComparisonRefused):
                comparison_basis(self.base, **bad)

    def test_partial_scope_is_retained(self):
        part = evaluate_contract_outcomes(self.ps, synthetic(), acknowledge_unexecuted_covenants=True)
        b = comparison_basis(self.base, [part], ['synthetic_with_covenants'])
        self.assertEqual(b['scope']['evaluation_scope'], 'partial_contract_illustration')
        self.assertTrue(b['scope']['notice'].startswith('PARTIAL-CONTRACT COMPARISON'))
        self.assertTrue(any(x.startswith('synthetic_with_covenants: contractual covenants')
                            for x in b['scope']['limitations']), b['scope']['limitations'])
        self.assertEqual(b['sides'][1]['contract_relation'], 'different_contracts')
        self.assertFalse(b['sides'][1]['attribution_eligible'])

    def test_competing_contract_ids(self):
        other = evaluate_contract_outcomes(self.ps, financing_to_contract(self.a['financing'], 'other-deal', 7))
        b = comparison_basis(self.base, [other])
        self.assertEqual(b['sides'][1]['kind'], 'identical')         # same terms
        self.assertEqual(b['sides'][1]['contract_relation'], 'different_contracts')


if __name__ == '__main__':
    unittest.main()
