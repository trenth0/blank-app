"""CV11 W1: the Covenants page and its navigation (headless Streamlit; not a browser test)."""
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from workspace import covenants as cv, progress

ROOT = Path(__file__).resolve().parent.parent
P = progress.PAGES


def app():
    at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=180)
    at.run()
    assert not at.exception
    return at


def go(at, page):
    at.sidebar.radio[0].set_value(page).run()
    assert not at.exception, [e.value for e in at.exception]


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestCovenantsPage(unittest.TestCase):
    def test_step_follows_financing_and_is_optional_without_covenants(self):
        self.assertEqual(P[4], '4. Covenants')
        self.assertEqual(P[3], '3. Financing structure')
        at = app()
        s = at.session_state['ws']
        self.assertEqual(progress.workflow(s)[3]['state'], 'optional')
        go(at, P[3])
        self.assertEqual(at.button(key='nav_next').label, f'Next: {P[4]} →')
        at.button(key='nav_next').click().run()
        self.assertEqual(at.sidebar.radio[0].value, P[4])

    def test_empty_page_renders_and_a_preset_can_be_added(self):
        at = app()
        go(at, P[4])
        self.assertTrue(any('Covenants (observational)' in h.value for h in at.header))
        at.session_state['ws'].cov.add_covenant('A', 'min_liquidity', 'L1')
        go(at, P[4])
        s = at.session_state['ws']
        self.assertEqual(s.covenant_check('A')['state'], 'missing')
        self.assertTrue(any('Missing' in w.value for w in at.warning))
        self.assertEqual(progress.workflow(s)[3]['state'], 'todo')

    def test_example_page_renders_with_both_packages_and_comparison(self):
        at = app()
        at.session_state['ws'].load_covenant_example()
        at.session_state['ver'] = 1
        go(at, P[4])
        s = at.session_state['ws']
        self.assertEqual(s.cov.ids('A'), ['SPR', 'ICR', 'LIQ'])
        text = ' '.join(m.value for m in at.markdown)
        self.assertIn('Package A', text)
        self.assertIn('Covenant comparison (identical financing economics)', text)
        self.assertTrue(any('Synthetic' in c.value or 'synthetic' in c.value
                            for c in at.caption))
        self.assertTrue(any(i.value.startswith('**Formula executed:**') for i in at.info))

    def test_confirm_button_requires_a_name_and_confirms(self):
        at = app()
        at.session_state['ws'].load_covenant_example()
        at.session_state['ver'] = 1
        go(at, P[4])
        key = 'A_confirm_1'
        self.assertTrue(at.button(key=key).disabled)
        at.session_state['analyst'] = 'J. Analyst'
        at.run()
        at.button(key=key).click().run()
        self.assertTrue(at.session_state['ws'].cov.is_confirmed('A'))
        self.assertFalse(at.session_state['ws'].cov.is_confirmed('B'))

    def test_stepper_marks_the_covenant_step_after_confirmation(self):
        at = app()
        s = at.session_state['ws']
        s.load_covenant_example()
        self.assertEqual(progress.workflow(s)[3]['state'], 'attention')
        for side in 'AB':
            s.cov.confirm(side, 'x')
        self.assertEqual(progress.workflow(s)[3]['state'], 'done')


if __name__ == '__main__':
    unittest.main()
