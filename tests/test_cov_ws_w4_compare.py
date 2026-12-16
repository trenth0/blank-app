"""CV11 W4: eligible A/B covenant comparison and actual-endpoint attribution through the
workspace services (real backend, small path count)."""
import copy
import unittest

from workspace import cov_compare as CC
from workspace.state import WorkspaceSession

N = 24


def session(paths=N, different=False):
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=paths)
    if different:
        s.deal_b['facilities'][0]['commitment'] = 40.0
    for side in 'AB':
        s.cov.confirm(side, 'analyst')
    s.execute()
    return s


def by_covenant(changes):
    return {c['id']: c['covenant_id'] for c in changes}


class TestEligibility(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()

    def test_same_financing_is_eligible_and_every_output_is_listed(self):
        el = CC.eligibility(self.s, self.s.cov_run)
        self.assertTrue(el['eligible'])
        self.assertTrue(all(c['ok'] for c in el['checks'] if 'notice' not in c['check']))
        outs = {(o['covenant'], o['output']): o['status'] for o in el['outputs']}
        self.assertIn(('SPR', 'test_failure'), outs)
        self.assertIn(('LIQ', 'headroom (path minimum, exact)'), outs)
        self.assertEqual(set(outs.values()) <= {'complete', 'bounded', 'compared', 'refused',
                                               'undefined', 'not_applicable'}, True)

    def test_orientation_is_b_minus_a(self):
        cmpd = self.s.cov_run.comparison
        self.assertEqual(cmpd['orientation'], 'B minus A')
        ra = self.s.cov_run.sides['A']['report'].content['covenants']['SPR']['outputs']
        rb = self.s.cov_run.sides['B']['report'].content['covenants']['SPR']['outputs']
        a = ra['test_failure']['known_event']
        b = rb['test_failure']['known_event']
        out = cmpd['covenants']['SPR']['outputs']['test_failure']
        self.assertEqual(out['paired_difference']['status'], 'complete')
        self.assertAlmostEqual(out['paired_difference']['point']['value'], (b - a) / N, places=12)
        self.assertEqual(out['migration']['event_creation'] - out['migration']['event_avoidance'],
                         b - a)
        # a bounded output stays a range (ICR has paths with an unknown outcome)
        icr = cmpd['covenants']['ICR']['outputs']['test_failure']['paired_difference']
        self.assertEqual(icr['status'], 'bounded')
        self.assertNotIn('point', icr)

    def test_different_financing_is_ineligible_and_attribution_is_unavailable(self):
        t = session(different=True)
        el = CC.eligibility(t, t.cov_run)
        self.assertFalse(el['eligible'])
        self.assertTrue(any('different financial outcome sets' in r for r in el['reasons']))
        doc, problems, _ = CC.run_attribution(t.engine, t, t.cov_run, [])
        self.assertIsNone(doc)
        self.assertTrue(any('unavailable' in p for p in problems))

    def test_one_side_only_has_no_comparison(self):
        t = WorkspaceSession()
        t.load_covenant_example()
        t.settings.update(path_count=N)
        t.cov.clear('B')
        t.cov.confirm('A', 'analyst')
        t.execute()
        el = CC.eligibility(t, t.cov_run)
        self.assertFalse(el['available'])
        self.assertTrue(any('both Package A and Package B' in r for r in el['reasons']))

    def test_comparison_basis_is_labelled_per_covenant(self):
        basis = CC.comparison_basis(self.s.cov_run)
        self.assertEqual(set(basis), {'SPR', 'ICR', 'LIQ'})
        self.assertEqual(basis['ICR']['kind'], 'identical_test_universe')


class TestCandidateChanges(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()
        cls.a, cls.b = cls.s.cov.document('A'), cls.s.cov.document('B')
        cls.changes, cls.unresolved = CC.candidate_changes(cls.a, cls.b)

    def test_differences_map_to_typed_supported_changes(self):
        ids = {c['id']: c for c in self.changes}
        self.assertEqual(set(ids), {
            'SPR.threshold', 'SPR.activation_threshold', 'SPR.activation_operator',
            'SPR.notice', 'SPR.clocks', 'ICR.threshold', 'ICR.notice', 'ICR.clocks',
            'LIQ.threshold', 'LIQ.profile', 'LIQ.notice', 'LIQ.clocks'})
        self.assertEqual(self.unresolved, [])
        self.assertEqual(ids['SPR.activation_operator']['value'], '>=')
        self.assertEqual(ids['SPR.clocks']['value'], {'cure_days': 15})
        self.assertEqual(ids['ICR.notice']['value'], 3)
        self.assertEqual(ids['SPR.threshold']['value'][0]['value'], 11.0)

    def test_twelve_changes_need_grouping_within_the_six_group_limit(self):
        groups = CC.build_groups(self.changes)
        self.assertEqual(len(groups), 12)
        problems, _ = CC.endpoint_problems(self.a, self.b, groups,
                                           self.s.cov_run.sides['A']['contract'])
        self.assertTrue(any('exceed the maximum of 6' in p for p in problems))

    def test_grouped_changes_need_a_rationale(self):
        assign = {c['id']: c['covenant_id'] for c in self.changes}
        groups = CC.build_groups(self.changes, assign)
        problems, _ = CC.endpoint_problems(self.a, self.b, groups,
                                           self.s.cov_run.sides['A']['contract'])
        self.assertTrue(any('rationale' in p for p in problems))

    def test_unsupported_differences_are_unresolved_and_block_the_endpoint(self):
        b = copy.deepcopy(self.b)
        b['covenants'][1]['rights'] = []                  # not expressible as a typed change
        b['covenants'][2]['breach']['same_day_order'] = 'determination_before_test'
        _, unresolved = CC.candidate_changes(self.a, b)
        fields = {(u['covenant'], u['field']) for u in unresolved}
        self.assertIn(('ICR', 'rights'), fields)
        self.assertIn(('LIQ', 'breach.same_day_order'), fields)

    def test_incomplete_selection_does_not_reproduce_b(self):
        assign = {c['id']: c['covenant_id'] for c in self.changes}
        rat = {k: 'covenant-level group' for k in set(assign.values())}
        chosen = [c for c in self.changes if c['id'] != 'LIQ.profile']
        groups = CC.build_groups(chosen, assign, rat)
        problems, _ = CC.endpoint_problems(self.a, self.b, groups,
                                           self.s.cov_run.sides['A']['contract'])
        self.assertTrue(any('do not reproduce the actual Package B' in p for p in problems))
        self.assertTrue(any('LIQ' in p for p in problems))


class TestAttribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()
        changes, _ = CC.candidate_changes(cls.s.cov.document('A'), cls.s.cov.document('B'))
        assign = {c['id']: c['covenant_id'] for c in changes}
        rat = {k: 'all supported changes of this covenant' for k in set(assign.values())}
        cls.groups = CC.build_groups(changes, assign, rat)
        cls.doc, cls.problems, cls.secs = CC.run_attribution(cls.s.engine, cls.s, cls.s.cov_run,
                                                             cls.groups)

    def test_runs_against_the_actual_verified_package_b(self):
        self.assertEqual(self.problems, [])
        self.assertEqual(len(self.groups), 3)
        self.assertEqual(self.doc['coalitions_evaluated'], 8)
        self.assertIn('independently verified alternative',
                      self.doc['alternative_endpoint']['status'])
        self.assertEqual(self.doc['alternative_package'],
                         self.s.cov_run.sides['B']['package'].fingerprint)

    def test_contributions_sum_exactly_and_financial_invariance_is_stated(self):
        rows = CC.attribution_rows(self.doc)
        att = [r for r in rows if r['status'] == 'attributed']
        self.assertTrue(att)
        for r in att:
            self.assertTrue(r['efficiency_exact'])
            self.assertTrue(r['representable'])
            self.assertAlmostEqual(sum(r['contributions'].values()), r['total'], places=9)
            self.assertAlmostEqual(r['alternative'] - r['baseline'], r['total'], places=9)
        self.assertIn('zero', self.doc['financial']['attribution'])
        self.assertTrue(self.doc['financial']['identical_across_coalitions'])

    def test_total_equals_the_paired_comparison_difference(self):
        rows = {(r['covenant'], r['output']): r for r in CC.attribution_rows(self.doc)}
        r = rows[('SPR', 'test_failure')]
        d = self.s.cov_run.comparison['covenants']['SPR']['outputs']['test_failure'][
            'paired_difference']['point']['value']
        self.assertAlmostEqual(r['total'], d, places=12)
        icr = rows[('ICR', 'test_failure')]                   # unknown outcomes: refused, not zero
        self.assertEqual(icr['status'], 'refused')
        self.assertIn('unknown', icr['reason'])

    def test_result_is_cached_by_identity_and_recomputed_after_a_covenant_edit(self):
        self.s = session()
        changes, _ = CC.candidate_changes(self.s.cov.document('A'), self.s.cov.document('B'))
        assign = {c['id']: c['covenant_id'] for c in changes}
        rat = {k: 'all supported changes of this covenant' for k in set(assign.values())}
        self.groups = CC.build_groups(changes, assign, rat)
        self.doc, _, _ = CC.run_attribution(self.s.engine, self.s, self.s.cov_run, self.groups)
        calls0 = self.s.engine.calls['attribution']
        doc2, _, secs = CC.run_attribution(self.s.engine, self.s, self.s.cov_run, self.groups)
        self.assertIs(doc2, self.doc)
        self.assertEqual(self.s.engine.calls['attribution'], calls0)
        self.assertEqual(secs, 0.0)
        self.s.cov.covenant('B', 'ICR')['threshold']['schedule'][0]['value'] = 0.95
        self.s.cov.confirm('B', 'analyst')
        self.s.execute()
        changes, _ = CC.candidate_changes(self.s.cov.document('A'), self.s.cov.document('B'))
        assign = {c['id']: c['covenant_id'] for c in changes}
        rat = {k: 'all supported changes of this covenant' for k in set(assign.values())}
        groups = CC.build_groups(changes, assign, rat)
        doc3, problems, _ = CC.run_attribution(self.s.engine, self.s, self.s.cov_run, groups)
        self.assertEqual(problems, [])
        self.assertIsNot(doc3, self.doc)
        self.assertNotEqual(doc3['fingerprint'], self.doc['fingerprint'])
        self.assertEqual(self.s.engine.calls['attribution'], calls0 + 1)

    def test_wrong_groups_are_refused_before_any_coalition_is_evaluated(self):
        s = session()
        n0 = s.engine.calls['derived_observations']
        changes, _ = CC.candidate_changes(s.cov.document('A'), s.cov.document('B'))
        partial = CC.build_groups([c for c in changes if c['covenant_id'] == 'ICR'])
        doc, problems, _ = CC.run_attribution(s.engine, s, s.cov_run, partial)
        self.assertIsNone(doc)
        self.assertTrue(any('do not reproduce' in p for p in problems))
        self.assertEqual(s.engine.calls['derived_observations'], n0)
        self.assertEqual(s.engine.calls['attribution'], 0)

    def test_unrepresentable_values_are_never_plotted_as_numbers(self):
        doc = copy.deepcopy(self.doc)
        key = next(k for k, v in doc['outputs'].items() if v['status'] == 'attributed')
        o = doc['outputs'][key]
        o['alternative'] = dict(numerator=10 ** 400, denominator=1, value=float('inf'),
                                float_representable=False)
        row = [r for r in CC.attribution_rows(doc) if r['status'] == 'attributed'][0]
        self.assertFalse(row['representable'])
        self.assertIsNone(row['alternative'])


if __name__ == '__main__':
    unittest.main()
