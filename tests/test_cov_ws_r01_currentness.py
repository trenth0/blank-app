"""WS-CV-R01: covenant results are bound to the complete approval state (service level)."""
import json
import unittest

from workspace import cov_export as CE
from workspace import export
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


class TestApprovalBoundCurrentness(unittest.TestCase):
    def assertStaleButFinancialCurrent(self, s, text=''):
        st, why = s.cov_result_status()
        self.assertEqual(st, 'stale', why)
        if text:
            self.assertIn(text, why)
        self.assertEqual(s.result_status()[0], 'current')       # financial analysis untouched
        with self.assertRaises(CE.CovExportRefused):
            CE.files(s)
        with self.assertRaises(CE.CovExportRefused):
            CE.bundle(s)

    def test_withdrawal_makes_the_result_stale_and_unexportable_without_a_financial_rerun(self):
        s = session()
        self.assertEqual(s.cov_result_status()[0], 'current')
        s.cov.withdraw('A')
        self.assertStaleButFinancialCurrent(s, 'Package A is not confirmed')
        self.assertFalse(s.cov.is_confirmed('A'))

    def test_reconfirmation_restores_currentness_with_no_recomputation(self):
        s = session()
        s.cov.withdraw('B')
        self.assertEqual(s.cov_result_status()[0], 'stale')
        s.cov.confirm('B', 'analyst')
        self.assertEqual(s.cov_result_status()[0], 'current')
        s.engine.calls.clear()
        s.execute()
        self.assertEqual(sum(s.engine.calls.values()), 0, dict(s.engine.calls))
        self.assertTrue(CE.files(s))

    def test_a_different_confirming_analyst_is_a_different_approval(self):
        s = session()
        s.cov.confirm('A', 'someone else')
        self.assertEqual(s.cov_result_status()[0], 'stale')
        s.engine.calls.clear()
        s.execute()                                             # numerical caches reused
        self.assertEqual(s.engine.calls['dated_engine'], 0)
        self.assertEqual(s.cov_result_status()[0], 'current')

    def test_excluding_covenants_after_a_run_makes_the_old_result_stale(self):
        s = session()
        s.cov_excluded = True
        self.assertStaleButFinancialCurrent(s, 'excluded')
        s.cov_excluded = False
        self.assertEqual(s.cov_result_status()[0], 'current')

    def test_exclusion_then_run_has_no_covenant_result_and_financial_results_unchanged(self):
        s = session()
        fin = s.run.os_a.fingerprint
        s.cov_excluded = True
        s.execute()
        self.assertIsNone(s.cov_run)
        self.assertEqual(s.cov_result_status()[0], 'none')
        self.assertEqual(s.run.os_a.fingerprint, fin)
        s.cov_excluded = False
        s.engine.calls.clear()
        s.execute()
        self.assertEqual(s.cov_result_status()[0], 'current')
        self.assertEqual(s.engine.calls['dated_engine'], 0)       # measurements still cached

    def test_terms_changed_after_confirmation_withdraw_the_approval_implicitly(self):
        s = session()
        s.cov.package('A')['covenants'][0]['threshold']['schedule'][0]['value'] += 1.0
        s.cov.touch()
        self.assertStaleButFinancialCurrent(s, 'not confirmed')

    def test_information_only_content_is_part_of_the_approval(self):
        s = session()
        s.cov.package('A')['info_only'].append(dict(id='X', label='x', metric=None,
                                                    reason='r', draft=None))
        s.cov.touch()
        self.assertEqual(s.cov_result_status()[0], 'stale')      # content changed after confirmation
        s.cov.confirm('A', 'analyst')
        self.assertEqual(s.cov_result_status()[0], 'stale')      # new approval state, new key

    def test_source_provenance_change_is_a_change_of_approval_state(self):
        from workspace import cov_engine
        s = session()
        before = cov_engine.approval_state(s.cov, ['A', 'B'])
        key_before = s.cov_run.key
        meta = s.cov.package('A')['meta']
        cid = next(iter(meta))
        meta[cid]['provenance'] = dict(state='current', document_sha256='0' * 64, clause_id='x')
        s.cov.touch()
        s.cov.confirm('A', 'analyst')
        after = cov_engine.approval_state(s.cov, ['A', 'B'])
        self.assertNotEqual(before['A']['provenance'], after['A']['provenance'])
        self.assertNotEqual(cov_engine.covenant_key(s.cov_run.financial_key, s.cov, ['A', 'B']),
                            key_before)
        # a citation to a document that is not loaded can never be current (WS-CV-R03)
        self.assertEqual(s.cov_result_status()[0], 'stale')
        self.assertTrue(any('source' in w or 'document' in w
                            for w in [s.cov_result_status()[1]]))

    def test_synthetic_assumption_not_accepted_outside_the_synthetic_example(self):
        s = session()
        from workspace import cov_engine
        self.assertEqual(cov_engine.approval_problems(s.cov, ['A', 'B'], 'synthetic_example'), [])
        why = cov_engine.approval_problems(s.cov, ['A', 'B'], 'manual')
        self.assertTrue(any('synthetic notice assumption' in w for w in why))
        s.input_mode = 'manual'
        self.assertEqual(s.cov_result_status()[0], 'stale')

    def test_copy_a_to_b_and_package_removal_stale_the_result(self):
        s = session()
        s.cov.copy_a_to_b()
        self.assertEqual(s.cov_result_status()[0], 'stale')
        s2 = session()
        s2.cov.clear('B')
        self.assertEqual(s2.cov_result_status()[0], 'stale')

    def test_restore_never_brings_a_result_back(self):
        s = session()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        t = WorkspaceSession()
        export.restore_inputs(t, b)
        self.assertEqual(t.cov_result_status()[0], 'none')

    def test_financial_only_workflow_is_untouched(self):
        s = WorkspaceSession()
        s.load_example() if hasattr(s, 'load_example') else s.load_covenant_example()
        s.cov_excluded = True
        self.assertEqual(s.cov_result_status()[0], 'none')


if __name__ == '__main__':
    unittest.main()
