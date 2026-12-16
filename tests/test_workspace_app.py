"""Analyst workspace V0.1 - Streamlit interaction (streamlit.testing AppTest, headless).
Skipped when Streamlit is not installed (backend-only environments). These are
application-level tests of the real app script, driven through its controls; they are NOT
visual or browser tests."""
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:                                   # backend-only install
    AppTest = None

from workspace import progress

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / 'streamlit_app.py')
SHEETS = ROOT / 'examples' / 'deal_sheets'
P = progress.PAGES


def new_app():
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    assert not at.exception, at.exception
    return at


def go(at, page):
    at.sidebar.radio[0].set_value(page).run()
    assert not at.exception, f'{page}: {[e.message[:200] for e in at.exception]}'
    return at


def button(at, key):
    return at.button(key=key)


@unittest.skipIf(AppTest is None, 'streamlit not installed (pip install .[dashboard])')
class TestWorkspaceApp(unittest.TestCase):
    def test_every_page_renders_and_the_live_workflow_runs(self):
        at = new_app()
        ws = at.session_state['ws']
        ws.settings.update(path_count=30, bootstrap_resamples=200)
        self.assertEqual(len(at.sidebar.radio[0].options), 10)
        for p in P:
            go(at, p)
            if p == P[5]:
                button(at, 'run').click().run()
                self.assertFalse(at.exception)
                self.assertIsNotNone(ws.run)
        self.assertEqual(ws.result_status()[0], 'current')       # editors do not drift
        go(at, P[6])
        self.assertTrue(any('Summary' in h.value for h in at.subheader))
        self.assertTrue(any('EXECUTED FINANCING PROVISIONS ONLY' in m.value for m in at.warning))
        go(at, P[7])
        self.assertTrue(any('EXECUTED FINANCING PROVISIONS ONLY' in m.value for m in at.warning))
        button(at, 'calc_attr').click().run()
        self.assertFalse(at.exception)
        self.assertEqual(ws.attribution['status'], 'exact_shapley')
        go(at, P[8])
        button(at, 'inspect_path').click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any(m.value.startswith('- Deal A') for m in at.markdown))
        go(at, P[9])
        self.assertIn('download_report', {d.key for d in at.get('download_button')})
        self.assertIn('save_analysis', {d.key for d in at.get('download_button')})

    def test_stale_label_after_a_financing_edit(self):
        at = new_app()
        ws = at.session_state['ws']
        ws.settings.update(path_count=20, bootstrap_resamples=200)
        ws.execute()
        ws.deal_b['facilities'][0]['commitment'] = 33.0
        go(at, P[6])
        self.assertTrue(any('STALE' in m.value for m in at.markdown))
        go(at, P[9])                                  # a stale run is not offered as a report
        self.assertNotIn('download_report', {d.key for d in at.get('download_button')})
        self.assertIn('save_analysis', {d.key for d in at.get('download_button')})
        self.assertTrue(any('STALE' in w.value for w in at.warning))

    def test_blank_deal_renders_and_blocks_without_filling(self):
        at = new_app()
        go(at, P[2])
        button(at, 'blank_deal').click().run()
        ws = at.session_state['ws']
        for p in P:
            go(at, p)
        self.assertEqual(ws.input_mode, 'manual')
        self.assertTrue(all(v is None for v in ws.forecast['years'][0].values()))
        self.assertIsNone(ws.forecast['company']['opening_revenue'])
        self.assertIsNone(ws.run)


if __name__ == '__main__':
    unittest.main()
