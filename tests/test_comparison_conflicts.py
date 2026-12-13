"""V06-R04: change-group conflict detection uses the typed write targets of every change."""
import copy
import unittest

from credit_engine.comparison import AttributionError, ChangeGroup, attribute
from credit_engine.comparison.attribution import _build, _conflicts, write_target
from credit_engine.contracts import ChangeRequest, financing_to_contract
from credit_engine.economics import path_set_economic_fingerprint
from credit_engine.paths import generate
from tests.paths_helpers import assumptions, settings
from tests.test_comparison_review1 import ch, resolve


def cov(op, cid=None, payload=None, value=None):
    return ChangeRequest(operation=op, covenant_id=cid, payload=payload, value=value, reason='t',
                         requested_by='a')


class TestWriteTargets(unittest.TestCase):
    def test_typed_targets(self):
        self.assertEqual(write_target(ch('f', 'interest/cash_spread', 1)), ('facilities', 'f', 'interest', 'cash_spread'))
        self.assertEqual(write_target(ChangeRequest(operation='set_interest_provision', facility_id='f',
                                                    payload={}, reason='t', requested_by='a')),
                         ('facilities', 'f', 'interest'))
        self.assertEqual(write_target(cov('add_covenant', payload={'id': 'c1'})), ('covenants', 'c1'))
        self.assertEqual(write_target(cov('set_covenant_threshold', 'c1', value=1)), ('covenants', 'c1', 'threshold'))
        self.assertEqual(write_target(cov('remove_covenant', 'c1')), ('covenants', 'c1'))
        self.assertEqual(write_target(ChangeRequest(operation='replace_structure', payload={}, reason='t',
                                                    requested_by='a')), ())
        self.assertIsNone(write_target(resolve('a' * 64)))
        self.assertEqual(write_target(cov('add_covenant', payload=None)), ('covenants',))   # ambiguous: widened
        self.assertEqual(write_target(ChangeRequest(operation='set_facility_term', facility_id='f', reason='t',
                                                    requested_by='a')), ('facilities', 'f'))
        self.assertEqual(write_target(ChangeRequest(operation='set_facility_term', field='x', reason='t',
                                                    requested_by='a')), ('facilities',))


class TestConflicts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = assumptions()
        cls.ps = generate(cls.a, settings(path_count=120, anchor_scenario='downside'))
        cls.v1 = financing_to_contract(cls.a['financing'], 'conf', 7)
        cls.fp = path_set_economic_fingerprint(cls.ps)
        cls.spread0 = next(f for f in cls.v1.terms['facilities'] if f['id'] == 'first_lien_tl')['interest']['cash_spread']

    def reset_group(self):
        return ChangeGroup('reset', (ch('first_lien_tl', 'interest/cash_spread', 0.06),
                                     ch('first_lien_tl', 'interest/cash_spread', self.spread0)),
                           documentation='moves the spread and restores it (net no change)')

    def refused(self, groups, fragment='same terms'):
        with self.assertRaises(AttributionError) as ctx:
            attribute(self.v1, groups, self.ps)
        self.assertIn(fragment, str(ctx.exception))

    def test_spread_reset_example_both_orders(self):
        reset, seven = self.reset_group(), ChangeGroup('seven', (ch('first_lien_tl', 'interest/cash_spread', 0.07),))
        # the review's example: net difference of the reset group is empty, yet the orders disagree
        self.assertEqual(_build(self.v1, [reset, seven], [0, 1]).terms['facilities'][1]['interest']['cash_spread'], 0.07)
        self.assertEqual(_build(self.v1, [seven, reset], [0, 1]).terms['facilities'][1]['interest']['cash_spread'],
                         self.spread0)
        self.assertEqual(_build(self.v1, [reset], [0]).terms_fingerprint, self.v1.terms_fingerprint)
        for groups in ([reset, seven], [seven, reset]):
            with self.subTest(order=[g.id for g in groups]):
                self.refused(groups)
                self.assertEqual(len(_conflicts(self.v1, groups)), 1)

    def test_parent_replacement_overlaps_child_both_orders(self):
        block = copy.deepcopy(next(f for f in self.v1.terms['facilities'] if f['id'] == 'second_lien_tl')['interest'])
        block['rate_floor'] = (block.get('rate_floor') or 0.0) + 0.005     # spread itself is unchanged
        parent = ChangeGroup('whole_interest', (ChangeRequest(
            operation='set_interest_provision', facility_id='second_lien_tl', payload=block,
            reason='t', requested_by='a'),))
        child = ChangeGroup('spread', (ch('second_lien_tl', 'interest/cash_spread', 0.09),))
        spread = lambda v: next(f for f in v.terms['facilities'] if f['id'] == 'second_lien_tl')['interest']['cash_spread']  # noqa: E731
        self.assertEqual(spread(_build(self.v1, [parent, child], [0, 1])), 0.09)       # orders disagree
        self.assertNotEqual(spread(_build(self.v1, [child, parent], [0, 1])), 0.09)
        for groups in ([parent, child], [child, parent]):
            with self.subTest(order=[g.id for g in groups]):
                self.refused(groups)

    def test_group_infeasible_alone_still_conflicts(self):
        broken = ChangeGroup('broken', (ch('first_lien_tl', 'interest/cash_spread', 0.06),
                                        ch('first_lien_tl', 'principal/no_such_term', 1)),
                             documentation='spread change followed by an invalid term')
        other = ChangeGroup('seven', (ch('first_lien_tl', 'interest/cash_spread', 0.07),))
        for groups in ([broken, other], [other, broken]):
            with self.subTest(order=[g.id for g in groups]):
                self.refused(groups)

    def test_covenant_targets_overlap(self):
        g1 = ChangeGroup('add', (cov('add_covenant', payload={'id': 'c9'}),))
        g2 = ChangeGroup('thr', (cov('set_covenant_threshold', 'c9', value=2.0),))
        g3 = ChangeGroup('other', (cov('remove_covenant', 'c8'),))
        self.assertEqual(len(_conflicts(self.v1, [g1, g2])), 1)
        self.assertEqual(len(_conflicts(self.v1, [g2, g1])), 1)
        self.assertEqual(_conflicts(self.v1, [g1, g3]), [])

    def test_replace_structure_overlaps_everything(self):
        whole = ChangeGroup('whole', (ChangeRequest(operation='replace_structure', payload={}, reason='t',
                                                    requested_by='a'),))
        self.assertTrue(_conflicts(self.v1, [whole, ChangeGroup('s', (ch('first_lien_tl', 'maturity_year', 6),))]))

    def test_disjoint_groups_remain_valid_in_both_orders(self):
        spread = ChangeGroup('spread', (ch('second_lien_tl', 'interest/cash_spread', 0.085),))
        amort = ChangeGroup('amort', (ch('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05),))
        same_facility = ChangeGroup('fee', (ch('first_lien_tl', 'interest/rate_floor', 0.01),))
        totals = []
        for groups in ([spread, amort, same_facility], [same_facility, amort, spread]):
            self.assertEqual(_conflicts(self.v1, groups), [])
            r = attribute(self.v1, groups, self.ps)
            totals.append(r['lender']['total']['estimate'])
        self.assertAlmostEqual(totals[0], totals[1], places=12)       # order-independent

    def test_dependency_resolution_is_not_a_blanket_write(self):
        up1 = ChangeGroup('up1', (ch('first_lien_tl', 'principal/opening_funded', 210.0), resolve(self.fp)),
                          documentation='upsize with its documented resolution')
        up2 = ChangeGroup('up2', (ch('second_lien_tl', 'principal/opening_funded', 55.0), resolve(self.fp)),
                          documentation='upsize with its documented resolution')
        spread = ChangeGroup('spread', (ch('revolver', 'interest/cash_spread', 0.05),))
        for groups in ([up1, up2, spread], [spread, up2, up1]):
            self.assertEqual(_conflicts(self.v1, groups), [])
        r = attribute(self.v1, [up1, up2, spread], self.ps)
        self.assertTrue(all(row['feasible'] for row in r['feasibility']))

    def test_overlapping_changes_combined_into_one_documented_group(self):
        merged = ChangeGroup('spread_package', (ch('first_lien_tl', 'interest/cash_spread', 0.06),
                                                ch('first_lien_tl', 'interest/cash_spread', 0.07)),
                             documentation='two edits of the same spread, ordered explicitly')
        amort = ChangeGroup('amort', (ch('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05),))
        r = attribute(self.v1, [merged, amort], self.ps)
        self.assertEqual(r['method'], 'exact_shapley')
        undocumented = ChangeGroup('x', (ch('first_lien_tl', 'interest/cash_spread', 0.06),
                                         ch('first_lien_tl', 'interest/cash_spread', 0.07)))
        self.refused([undocumented], 'documentation')

    def test_r7_disjoint_infeasible_subset_still_reported(self):
        fin = copy.deepcopy(self.a['financing'])
        rcf = next(f for f in fin['facilities'] if f['type'] == 'revolver')
        rcf['availability'] = dict(type='limit_schedule', limit=rcf['commitment'],
                                   deficiency_treatment='no_new_draws_only')
        rcf['replacement']['renew'] = False
        v = financing_to_contract(fin, 'feas', 7)
        groups = [ChangeGroup('full', (ch('revolver', 'borrowing_availability', {'type': 'full_commitment'}),)),
                  ChangeGroup('renew', (ch('revolver', 'replacement/renew', True),))]
        self.assertEqual(_conflicts(v, groups), [])
        rows = {tuple(x['groups']): x for x in attribute(v, groups, self.ps)['feasibility']}
        self.assertFalse(rows[('renew',)]['feasible'])


if __name__ == '__main__':
    unittest.main()
