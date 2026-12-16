"""CV11 W7: Load Example offers both examples; the covenant example is labelled synthetic."""
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from workspace import progress

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestLoadExamples(unittest.TestCase):
    def test_both_examples_are_offered_and_the_covenant_one_opens_the_covenants_page(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        self.assertEqual(at.button(key='home_example').label, 'Load Example')
        at.button(key='home_cov_example').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        s = at.session_state['ws']
        self.assertTrue(s.cov.has_covenants('A') and s.cov.has_covenants('B'))
        self.assertFalse(s.cov.is_confirmed('A'))              # confirming is the analyst's act
        self.assertEqual(s.settings['path_count'], 200)        # Quick mode
        self.assertEqual(at.sidebar.radio[0].value, progress.PAGE['covenants'])
        text = ' '.join(m.value for m in at.markdown) + ' '.join(c.value for c in at.caption)
        self.assertIn('synthetic', text.lower())

    def test_plain_load_example_stays_financing_only(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        at.button(key='home_example').click().run()
        s = at.session_state['ws']
        self.assertFalse(s.cov.has_covenants('A'))
        self.assertEqual(at.sidebar.radio[0].value, progress.PAGE['run'])


if __name__ == '__main__':
    unittest.main()
