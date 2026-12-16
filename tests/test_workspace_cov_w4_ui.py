"""CV11 W4: comparison and attribution page, covenant comparison mode (headless Streamlit)."""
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


def ran(different=False):
    at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
    at.run()
    s = at.session_state['ws']
    s.load_covenant_example()
    s.settings.update(path_count=N)
    if different:
        s.deal_b['facilities'][0]['commitment'] = 40.0
    for side in 'AB':
        s.cov.confirm(side, 'analyst')
    s.execute()
    return at, s


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestComparisonPage(unittest.TestCase):
    def test_covenant_mode_shows_eligibility_comparison_and_attribution_controls(self):
        at, s = ran()
        at.sidebar.radio[0].set_value(P[7]).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertEqual(at.radio(key='cmp_mode').value, 'Covenant comparison')
        text = ' '.join(m.value for m in at.markdown)
        self.assertIn('Eligibility for a paired covenant comparison', text)
        self.assertIn('Paired comparison (Package B minus Package A', text)
        self.assertIn('Attribution of the A -> B covenant differences', text)
        self.assertTrue(any('Cannot start' in e.value and 'exceed the maximum of 6' in e.value
                            for e in at.error))                      # 12 changes: must be grouped
        self.assertTrue(at.button(key='run_cov_attr').disabled)

    def test_different_financing_offers_only_the_financing_mode(self):
        at, s = ran(different=True)
        at.sidebar.radio[0].set_value(P[7]).run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertEqual(at.radio(key='cmp_mode').value, 'Financing comparison')
        self.assertTrue(any('financing structures differ' in c.value for c in at.caption))
        at.radio(key='cmp_mode').set_value('Covenant comparison').run()
        self.assertFalse(at.exception)
        self.assertTrue(any('Covenant comparison is unavailable' in e.value for e in at.error))


if __name__ == '__main__':
    unittest.main()
