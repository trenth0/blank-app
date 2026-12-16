"""WS-CV-R01..R04 at widget level (headless Streamlit): approval-bound currentness, exports,
attribution invalidation and restore notes. Data-editor cell edits are not drivable by the
headless test harness; the group-change case is exercised through the same session state the
editor writes."""
import json
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from workspace import cov_compare as CC
from workspace import cov_export as CE
from workspace import export, progress
from workspace.state import WorkspaceSession

ROOT = Path(__file__).resolve().parent.parent
P = progress.PAGES
N = 8


def ran():
    at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
    at.run()
    s = at.session_state['ws']
    s.load_covenant_example()
    s.settings.update(path_count=N)
    at.session_state['analyst'] = 'analyst'
    at.sidebar.radio[0].set_value(P[4]).run()          # the page normalises widget inputs first
    for b in buttons(at, 'Confirm package'):             # then the analyst confirms in the UI
        b.click().run()
    assert s.cov.is_confirmed('A') and s.cov.is_confirmed('B')
    s.execute()
    return at, s


def go(at, page):
    at.sidebar.radio[0].set_value(P[page]).run()
    assert not at.exception, [e.value for e in at.exception]


def buttons(at, label):
    return [b for b in at.button if b.label == label]


def dl_keys(at):
    return {getattr(d, 'key', None) for d in at.get('download_button')}


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestApprovalBoundResults(unittest.TestCase):
    def test_withdrawal_makes_results_stale_and_hides_downloads_then_reconfirmation_restores(self):
        at, s = ran()
        go(at, 9)
        at.button(key='cov_verify').click().run()
        self.assertIsNotNone(CE.verification(s))
        n_before = len(at.get('download_button'))
        self.assertGreater(n_before, 1)
        calls = dict(s.engine.calls)
        go(at, 4)
        buttons(at, 'Withdraw confirmation')[0].click().run()
        self.assertFalse(s.cov.is_confirmed('A'))
        self.assertEqual(s.cov_result_status()[0], 'stale')
        self.assertEqual(s.result_status()[0], 'current')            # financial result untouched
        go(at, 9)
        self.assertTrue(any('STALE' in w.value for w in at.warning))
        self.assertIsNone(CE.verification(s))                        # no export under old approval
        self.assertEqual(len(at.get('download_button')) < n_before, True)
        go(at, 4)
        buttons(at, 'Confirm package')[0].click().run()               # same content, same analyst
        self.assertTrue(s.cov.is_confirmed('A'))
        self.assertEqual(s.cov_result_status(), ('current', ''))
        self.assertEqual(dict(s.engine.calls).get('dated_engine'), calls.get('dated_engine'))
        self.assertEqual(dict(s.engine.calls).get('measurement_derivation'),
                         calls.get('measurement_derivation'))

    def test_exclusion_removes_current_covenant_results_but_not_the_financial_result(self):
        at, s = ran()
        go(at, 5)
        at.checkbox(key='cov_excluded_box').check().run()
        self.assertTrue(s.cov_excluded)
        self.assertEqual(s.cov_result_status()[0], 'stale')
        self.assertEqual(s.result_status()[0], 'current')
        go(at, 9)
        self.assertTrue(any('STALE' in w.value for w in at.warning))
        go(at, 5)
        at.checkbox(key='cov_excluded_box').uncheck().run()
        self.assertFalse(s.cov_excluded)
        self.assertEqual(s.cov_result_status()[0], 'current')       # numerical caches reused

    def test_changed_attribution_groups_discard_the_old_attribution_on_the_page(self):
        at, s = ran()
        changes, _ = CC.candidate_changes(s.cov.document('A'), s.cov.document('B'))
        assign = {c['id']: c['covenant_id'] for c in changes}
        rat = {k: 'all supported changes of this covenant' for k in set(assign.values())}
        groups = CC.build_groups(changes, assign, rat)
        doc, why, dt = CC.run_attribution(s.engine, s, s.cov_run, groups)
        CC.store_attribution(s, s.cov_run, doc, why, dt, groups)
        self.assertIsNotNone(CC.current_attribution(s))
        go(at, 7)                                  # the editor shows ungrouped (default) changes
        self.assertTrue(any('previous attribution no longer applies' in i.value for i in at.info))
        self.assertIsNone(CC.current_attribution(s))
        self.assertEqual(s.cov_result_status()[0], 'current')
        self.assertEqual(s.result_status()[0], 'current')


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestRestoreNotesOnPage(unittest.TestCase):
    def test_restored_confirmation_is_disclosed_as_not_authenticated(self):
        at, s = ran()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        t = WorkspaceSession()
        export.restore_inputs(t, b)
        self.assertTrue(any('NOT independently authenticated' in n
                            for n in t.restore_notes['notes']))


if __name__ == '__main__':
    unittest.main()
