"""WS-CV-R02: verification binds the actual content; attribution binds run, B, groups, budget."""
import copy
import json
import unittest

from workspace import cov_compare as CC
from workspace import cov_export as CE
from workspace.state import WorkspaceSession

N = 24


def session():
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=N)
    for side in 'AB':
        s.cov.confirm(side, 'analyst')
    s.execute()
    return s


def groups_for(s, merge=False):
    changes, _ = CC.candidate_changes(s.cov.document('A'), s.cov.document('B'))
    assign = {c['id']: c['covenant_id'] for c in changes}
    rat = {k: 'all supported changes of this covenant' for k in set(assign.values())}
    if merge:
        assign = {k: 'ALL' for k in assign}
        rat = {'ALL': 'everything as one group'}
    return CC.build_groups(changes, assign, rat)


def attribute(s, groups, budget=None):
    kw = {} if budget is None else dict(max_evaluations=budget)
    doc, why, dt = CC.run_attribution(s.engine, s, s.cov_run, groups, **kw)
    return CC.store_attribution(s, s.cov_run, doc, why, dt, groups, **kw)


class TestContentBoundVerification(unittest.TestCase):
    def test_comparison_modified_after_verification_is_not_exported(self):
        s = session()
        CE.verify(s, s.engine)
        self.assertIsNotNone(CE.verification(s))
        cid = next(iter(s.cov_run.comparison['covenants']))
        s.cov_run.comparison['covenants'][cid] = {'tampered': True}    # fingerprint field unchanged
        self.assertIsNone(CE.verification(s))
        with self.assertRaises(CE.CovExportRefused):
            CE.files(s)
        with self.assertRaises(CE.CovExportRefused):
            CE.bundle(s)

    def test_report_content_modified_after_verification_is_not_exported(self):
        s = session()
        CE.verify(s, s.engine)
        s.cov_run.sides['A']['report'] = s.cov_run.sides['B']['report']   # a different report
        self.assertIsNone(CE.verification(s))
        with self.assertRaises(CE.CovExportRefused):
            CE.files(s)

    def test_snapshot_is_what_is_exported_and_unchanged_content_reuses_verification(self):
        s = session()
        f1 = CE.files(s)
        calls = s.engine.calls['export_verification']
        f2 = CE.files(s)
        self.assertEqual(s.engine.calls['export_verification'], calls)       # reused
        self.assertEqual(f1, f2)
        v = CE.verification(s)
        self.assertEqual(json.loads(f1['covenant_comparison.json'])['comparison'],
                         json.loads(v['snapshot']['comparison']))

    def test_manifest_binds_estimator_scope_paths_and_observations(self):
        s = session()
        m = CE.live_manifest(s)
        self.assertEqual(set(m), {'run_key', 'estimator', 'scope', 'sides', 'comparison'})
        self.assertEqual(set(m['sides']['A']), {'observation', 'package', 'report', 'paths'})
        s2 = session()
        self.assertEqual(CE.live_manifest(s2), m)                         # deterministic
        s2.cov_run.synthetic = False
        self.assertNotEqual(CE.live_manifest(s2)['scope'], m['scope'])    # scope is bound

    def test_path_audit_record_requires_current_verified_content(self):
        s = session()
        pid = str(s.cov_run.sides['A']['obs'].outcome_set.path_ids[2])
        rec = CE.audit_record(s, pid)
        self.assertIn('observation', rec['packages']['A'])
        s.cov_run.sides['B']['report'] = s.cov_run.sides['A']['report']
        with self.assertRaises(CE.CovExportRefused):
            CE.audit_record(s, pid)

    def test_package_record_carries_coverage_of_the_current_verified_report(self):
        s = session()
        rec = CE.package_record(s, 'A')
        st = {r['status'] for r in rec['execution_coverage'] if r['clause'].startswith('covenant')}
        self.assertEqual(st, {'executed_observationally'})
        s.cov.withdraw('A')
        with self.assertRaises(Exception):
            CE.package_record(s, 'A')


class TestAttributionBinding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()
        cls.g3 = groups_for(cls.s)
        cls.rec = attribute(cls.s, cls.g3)

    def test_current_attribution_is_returned_and_verified_once_then_reused(self):
        s = session()
        attribute(s, self.g3)
        self.assertIsNotNone(CC.current_attribution(s))
        CE.verify_attribution_now(s, s.engine)
        CE.verify_attribution_now(s, s.engine)
        self.assertEqual(s.engine.calls['attribution_verification'], 1)
        self.assertIn('covenant_attribution.json', CE.files(s))
        self.assertEqual(s.engine.calls['attribution_verification'], 1)

    def test_group_edit_discards_the_attribution_and_its_verification_only(self):
        s = session()
        attribute(s, self.g3)
        CE.verify_attribution_now(s, s.engine)
        other = groups_for(s, merge=True)
        self.assertTrue(CC.sync_attribution(s, other))
        self.assertIsNone(CC.current_attribution(s))
        self.assertIsNone(CE.attribution_verified(s))
        self.assertEqual(s.cov_result_status()[0], 'current')          # covenant result kept
        self.assertEqual(s.result_status()[0], 'current')              # financial result kept
        self.assertIsNotNone(CE.verification(s))                       # report verification kept
        self.assertNotIn('covenant_attribution.json', CE.files(s))
        with self.assertRaises(CE.CovExportRefused):
            CE.verify_attribution_now(s)

    def test_rationale_edit_invalidates(self):
        s = session()
        attribute(s, self.g3)
        edited = copy.deepcopy(self.g3)
        edited[0]['rationale'] = (edited[0].get('rationale') or '') + ' (edited)'
        self.assertTrue(CC.sync_attribution(s, edited))
        self.assertIsNone(CC.current_attribution(s))

    def test_unchanged_groups_keep_the_attribution(self):
        s = session()
        attribute(s, self.g3)
        self.assertFalse(CC.sync_attribution(s, copy.deepcopy(self.g3)))
        self.assertIsNotNone(CC.current_attribution(s))

    def test_stale_attribution_injected_from_another_run_is_not_current_or_exported(self):
        s = session()
        s.cov_attribution = copy.deepcopy(self.rec)
        s.cov_attribution['run_key'] = 'old-run'
        self.assertIsNone(CC.current_attribution(s))
        with self.assertRaises(CE.CovExportRefused):
            CE.verify_attribution_now(s)
        s.cov_attribution = copy.deepcopy(self.rec)
        s.cov_attribution['binding'] = '0' * 64                       # claimed binding is wrong
        self.assertIsNone(CC.current_attribution(s))
        s.cov_attribution = copy.deepcopy(self.rec)
        key = next(k for k, o in s.cov_attribution['doc']['outputs'].items()
                   if o['status'] == 'attributed')
        s.cov_attribution['doc']['outputs'][key]['total_change']['value'] += 1   # content edited
        self.assertIsNone(CC.current_attribution(s))

    def test_attribution_becomes_not_current_when_the_run_goes_stale(self):
        s = session()
        attribute(s, self.g3)
        s.cov.withdraw('B')
        self.assertIsNone(CC.current_attribution(s))
        s.cov.confirm('B', 'analyst')
        self.assertIsNotNone(CC.current_attribution(s))               # same approval state again

    def test_nondefault_budget_is_bound_and_passed_to_verification(self):
        s = session()
        rec = attribute(s, self.g3, budget=16)
        self.assertEqual(rec['max_evaluations'], 16)
        self.assertNotEqual(rec['binding'], self.rec['binding'])
        CE.verify_attribution_now(s, s.engine)                        # uses the stored budget 16
        self.assertEqual(s.engine.calls['attribution_verification'], 1)
        self.assertEqual(json.loads(CE.files(s)['covenant_attribution.json'])['max_evaluations'],
                         16)
        # the same attribution claimed for another budget is not bound to it
        self.assertNotEqual(CC.attribution_binding(s.cov_run, self.g3, 16),
                            CC.attribution_binding(s.cov_run, self.g3, 64))

    def test_new_run_after_a_covenant_edit_drops_the_attribution(self):
        s = session()
        attribute(s, self.g3)
        s.cov.set_notice('B', 'SPR', 'unknown')
        s.cov.confirm('B', 'analyst')
        s.execute()
        self.assertIsNone(CC.current_attribution(s))


if __name__ == '__main__':
    unittest.main()
