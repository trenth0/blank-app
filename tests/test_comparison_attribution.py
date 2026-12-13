"""V0.6.4 contractual attribution (V6-D1, V6-D10, V6-D11). Reference case R2 and R7."""
import copy
import unittest

from credit_engine.comparison import AttributionError, ChangeGroup, attribute, compare_outcomes
from credit_engine.comparison.attribution import _build, _shapley
from credit_engine.comparison.uncertainty import difference_stats
from credit_engine.contracts import ChangeRequest, financing_to_contract
from credit_engine.economics import path_set_economic_fingerprint
from credit_engine.paths import generate
from credit_engine.risk import evaluate_contract_outcomes
from tests.paths_helpers import assumptions, settings


def ch(fid, field, value):
    return ChangeRequest(operation='set_facility_term', facility_id=fid, field=field, value=value,
                         reason='test', requested_by='analyst')


def stub_shapley(values):
    """_shapley on one path with v(S) given by `values` {subset tuple: loss}."""
    K = max(len(k) for k in values)
    groups = [ChangeGroup(f'c{i}', (ch('x', 'y', 1),)) for i in range(K)]
    rows = {k: dict(groups=list(k), feasible=True) for k in values}
    vec = lambda key, level: [values[key]]  # noqa: E731
    stats = lambda d: difference_stats(d, 0.95, 20)  # noqa: E731
    total = [values[tuple(range(K))] - values[()]]
    return _shapley(list(range(K)), groups, values, rows, vec, 'lender', stats, total)['value']['components']


class TestShapleyMath(unittest.TestCase):
    def test_r2_two_changes_with_interaction(self):
        phi = stub_shapley({(): 10.0, (0,): 12.0, (1,): 11.0, (0, 1): 16.0})
        self.assertAlmostEqual(phi['c0']['estimate'], 3.5)
        self.assertAlmostEqual(phi['c1']['estimate'], 2.5)

    def test_symmetry_and_null_change(self):
        sym = stub_shapley({(): 0.0, (0,): 3.0, (1,): 3.0, (0, 1): 10.0})
        self.assertEqual(sym['c0']['estimate'], sym['c1']['estimate'])
        null = stub_shapley({(): 1.0, (0,): 4.0, (1,): 1.0, (0, 1): 4.0, })
        self.assertEqual(null['c1']['estimate'], 0.0)
        three = stub_shapley({(): 0, (0,): 1, (1,): 2, (2,): 3, (0, 1): 5, (0, 2): 4, (1, 2): 9, (0, 1, 2): 12})
        self.assertAlmostEqual(sum(v['estimate'] for v in three.values()), 12.0)


class TestEngineAttribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = assumptions()
        cls.ps = generate(cls.a, settings(path_count=300, anchor_scenario='downside'))
        cls.v1 = financing_to_contract(cls.a['financing'], 'attr', 7)
        cls.fp = path_set_economic_fingerprint(cls.ps)

    def resolution(self):
        return ChangeRequest(operation='resolve_dependency', reason='documented', requested_by='analyst',
                             payload=dict(method='documented_assumption', economic_inputs_fingerprint=self.fp,
                                          analyst='analyst', reason='synthetic test',
                                          assumption='The extra principal is paid to the sponsor; opening cash unchanged.'))

    def groups(self):
        return [ChangeGroup('spread', (ch('second_lien_tl', 'interest/cash_spread', 0.085),)),
                ChangeGroup('amort', (ch('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05),)),
                ChangeGroup('upsize', (ch('first_lien_tl', 'principal/opening_funded', 220.0), self.resolution()),
                            documentation='upsize grouped with its documented sources-and-uses resolution')]

    def test_shapley_oat_residual_pairwise_and_reproduction(self):
        groups = self.groups()
        alt = _build(self.v1, groups, [0, 1, 2])
        calls = []
        r = attribute(self.v1, groups, self.ps, alternative=alt,
                      progress=lambda i, n, g: calls.append((i, n)))
        self.assertEqual((r['method'], r['evaluations'], r['reproduces_alternative']), ('exact_shapley', 8, True))
        self.assertEqual(calls[-1], (8, 8))
        self.assertTrue(all(row['feasible'] for row in r['feasibility']))
        for level in ('lender', 'borrower'):
            L = r[level]
            comps = L['shapley']['value']['components']
            total = L['total']['estimate']
            self.assertAlmostEqual(sum(c['estimate'] for c in comps.values()), total, places=10)
            oat = sum(v['estimate'] for v in L['one_at_a_time'].values())
            self.assertAlmostEqual(L['interaction_residual']['estimate'], total - oat, places=10)
            self.assertEqual(set(L['pairwise_interactions']), {'spread|amort', 'spread|upsize', 'amort|upsize'})
            self.assertIn('NOT an order-independent', L['sequential_illustration']['note'])
        # the total equals the plain V0.5 EL difference of the two contracts
        A, B = evaluate_contract_outcomes(self.ps, self.v1), evaluate_contract_outcomes(self.ps, alt)
        doc = compare_outcomes(A, [B], ['all'], dict(bootstrap_resamples=100), {'all': r})
        self.assertAlmostEqual(doc['alternatives'][0]['metrics']['lender']['expected_loss']['delta'],
                               r['lender']['total']['estimate'], places=10)
        self.assertIn('higher-order', r['interaction_note'])

    def test_null_change_gets_zero(self):
        groups = [ChangeGroup('label_only', (ch('first_lien_tl', 'label', 'renamed'),)),
                  ChangeGroup('spread', (ch('second_lien_tl', 'interest/cash_spread', 0.085),))]
        r = attribute(self.v1, groups, self.ps)
        self.assertEqual(r['lender']['shapley']['value']['components']['label_only']['estimate'], 0.0)

    def test_unresolved_dependency_is_infeasible(self):
        groups = [ChangeGroup('upsize', (ch('first_lien_tl', 'principal/opening_funded', 220.0),))]
        with self.assertRaises(AttributionError) as ctx:
            attribute(self.v1, groups, self.ps)
        self.assertIn('V6-D10', str(ctx.exception))

    def test_r7_infeasible_subset_reported_not_skipped(self):
        fin = copy.deepcopy(self.a['financing'])
        rcf = next(f for f in fin['facilities'] if f['type'] == 'revolver')
        rcf['availability'] = dict(type='limit_schedule', limit=rcf['commitment'],
                                   deficiency_treatment='no_new_draws_only')
        rcf['replacement']['renew'] = False
        v1 = financing_to_contract(fin, 'feas', 7)
        groups = [ChangeGroup('full_commitment', (ch('revolver', 'borrowing_availability', {'type': 'full_commitment'}),)),
                  ChangeGroup('renew', (ch('revolver', 'replacement/renew', True),))]
        r = attribute(v1, groups, self.ps)
        rows = {tuple(x['groups']): x for x in r['feasibility']}
        self.assertFalse(rows[('renew',)]['feasible'])
        self.assertIn('renewal of a revolver with restricted availability', rows[('renew',)]['reason'])
        self.assertTrue(rows[('full_commitment', 'renew')]['feasible'])
        self.assertIsNone(r['lender']['shapley']['value'])
        self.assertIn('infeasible subsets', r['lender']['shapley']['reason'])
        self.assertIsNone(r['lender']['one_at_a_time']['renew']['estimate'])
        self.assertIsNotNone(r['lender']['total']['estimate'])

    def test_refusals(self):
        spread = ChangeGroup('spread', (ch('second_lien_tl', 'interest/cash_spread', 0.085),))
        cases = [
            ([spread, ChangeGroup('spread2', (ch('second_lien_tl', 'interest/cash_spread', 0.09),))], 'same terms'),
            ([ChangeGroup('two', (ch('second_lien_tl', 'interest/cash_spread', 0.085),
                                  ch('first_lien_tl', 'maturity_year', 7)))], 'documentation'),
            ([spread, spread], 'unique'),
            ([], 'at least one'),
        ]
        for groups, fragment in cases:
            with self.subTest(fragment), self.assertRaises(AttributionError) as ctx:
                attribute(self.v1, groups, self.ps)
            self.assertIn(fragment, str(ctx.exception))
        other = _build(self.v1, [spread], [0])
        with self.assertRaises(AttributionError) as ctx:
            attribute(self.v1, [ChangeGroup('amort', (ch('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05),))],
                      self.ps, alternative=other)
        self.assertIn('does not reproduce', str(ctx.exception))

    def test_more_than_six_groups_uses_oat_and_cap(self):
        from credit_engine.contracts import resolve
        t = self.v1.terms
        def bump(fid, field, delta):
            return (fid, field, resolve(t, f'/terms/facilities/{fid}/{field}')[1] + delta)
        fields = [bump('second_lien_tl', 'interest/cash_spread', 0.01),
                  bump('first_lien_tl', 'interest/cash_spread', 0.01),
                  bump('revolver', 'interest/cash_spread', 0.01),
                  bump('first_lien_tl', 'amortization/pct_of_original_per_year', 0.01),
                  bump('first_lien_tl', 'maturity_year', -1), bump('second_lien_tl', 'maturity_year', -1),
                  bump('revolver', 'fees/commitment_fee', 0.001)]
        groups = [ChangeGroup(f'g{i}', (ch(*f),)) for i, f in enumerate(fields)]
        r = attribute(self.v1, groups, self.ps)
        self.assertEqual(r['method'], 'one_at_a_time_with_interaction_residual')
        self.assertIsNone(r['lender']['shapley']['value'])
        self.assertEqual(r['evaluations'], 1 + 7 + 1 + 21)
        with self.assertRaises(AttributionError) as ctx:
            attribute(self.v1, groups[:6], self.ps, max_evaluations=32)
        self.assertIn('max_evaluations', str(ctx.exception))

    def test_attribution_only_for_eligible_alternatives(self):
        A = evaluate_contract_outcomes(self.ps, self.v1)
        other = evaluate_contract_outcomes(self.ps, financing_to_contract(self.a['financing'], 'other', 7))
        with self.assertRaises(ValueError):
            compare_outcomes(A, [other], ['other'], dict(bootstrap_resamples=100), {'other': {}})


if __name__ == '__main__':
    unittest.main()
