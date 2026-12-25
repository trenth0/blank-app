"""AASC Tranche V-B second review (AASC-VB-R08) in the dashboard: a matrix JSON with an
oversized integer (valid JSON, 401 digits) gets a typed refusal and no exception. Written BEFORE
the corrections (review comment 8048956974)."""
import unittest

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from tests.test_workspace_aasc_t5b_review import _Comp

HUGE = '1' + '0' * 400


@unittest.skipIf(AppTest is None, 'streamlit testing unavailable')
class TestR08DashboardOversizedMatrix(_Comp):
    def test_oversized_integer_matrix_is_refused_without_an_exception(self):
        at, w, run = self.app()
        self.evaluate(at)
        at.checkbox(key='aasc_t5b_optin').check().run()
        for text in (f'[[1, {HUGE}, 0], [{HUGE}, 1, 0], [0, 0, 1]]',
                     f'[[1, 0, 0], [0, 1, 0], [0, 0, -{HUGE}]]'):
            with self.subTest(text=text[:20]):
                at.text_area(key='aasc_t5b_matrix').input(text).run()
                self.ok(at)
                txt = self.text(at)
                self.assertIn('refused', txt)
                self.assertIn('float range', txt)
                self.assertTrue(at.button(key='aasc_t5b_run').disabled)


if __name__ == '__main__':
    unittest.main()
