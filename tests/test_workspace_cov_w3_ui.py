"""CV11 W3: covenant results section of the Risk comparison page (headless Streamlit)."""
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from workspace import progress

ROOT = Path(__file__).resolve().parent.parent
P = progress.PAGES
N = 24


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestResultsPage(unittest.TestCase):
    def test_covenant_section_renders_after_a_run(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        s = at.session_state['ws']
        s.load_covenant_example()
        s.settings.update(path_count=N)
        for side in 'AB':
            s.cov.confirm(side, 'analyst')
        s.execute()
        at.sidebar.radio[0].set_value(P[6]).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        heads = [h.value for h in at.subheader]
        self.assertIn('Covenant risk (observational)', heads)
        text = ' '.join(m.value for m in at.markdown)
        self.assertIn('Package A: executive summary', text)
        self.assertIn('Reading the statuses', ' '.join(c.value for c in at.caption))
        self.assertTrue(any('SYNTHETIC notice assumption' in w.value for w in at.warning))

    def test_stale_covenant_results_are_flagged(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        s = at.session_state['ws']
        s.load_covenant_example()
        s.settings.update(path_count=N)
        for side in 'AB':
            s.cov.confirm(side, 'analyst')
        s.execute()
        s.cov.covenant('B', 'ICR')['threshold']['schedule'][0]['value'] = 0.99
        at.sidebar.radio[0].set_value(P[6]).run()
        self.assertFalse(at.exception)
        self.assertTrue(any('STALE COVENANT RESULTS' in m.value for m in at.markdown))


if __name__ == '__main__':
    unittest.main()
