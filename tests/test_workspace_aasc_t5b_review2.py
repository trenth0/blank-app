"""AASC Tranche V-B second review in the dashboard (written BEFORE the corrections, review comment
8048956974): AASC-VB-R08 a matrix JSON with an oversized integer (valid JSON, 401 digits) gets a
typed refusal and no exception; AASC-VB-R06 the dashboard uses the backend reconciliation
criterion and shows uncertainty reasons (TestR06Dashboard, moved here unchanged from
tests/test_aasc_t5b_review2.py so that the CI workspace job, the only one with the dashboard
stack, runs it)."""
import unittest

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from tests.test_aasc_t5b_attribution import C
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


@unittest.skipIf(AppTest is None,
                 'streamlit / dashboard stack unavailable (altair); run in the CI workspace job')
class TestR06Dashboard(unittest.TestCase):
    """The dashboard uses the backend reconciliation criterion and shows uncertainty reasons."""

    def test_dashboard_reconciliation_uses_the_backend_total_change_criterion(self):
        from workspace.ui import aasc_dashboard_page as P
        r = dict(reference_value=1000.0, target_value=1000.001, total_change=0.001,
                 contributions=dict(p=0.0005), residual=-0.0005,
                 efficiency_max_relative_error=0.0)
        ok, residual = P.reconciliation_check(r)
        self.assertFalse(ok)               # 5e-4 > 1e-9 x max(1, 1e-3), though < 1e-9 x 1000
        self.assertEqual(residual, C().published_residual(r))
        r2 = dict(r, contributions=dict(p=0.001), residual=0.0)
        self.assertEqual(P.reconciliation_check(r2)[0],
                         C().reconciliation_passes(r2))

    def test_uncertainty_reason_is_displayed(self):
        from workspace.ui import aasc_dashboard_page as P
        cell = P.uncertainty_note(dict(standard_error=None, reason='numerical_failure: x'))
        self.assertIn('numerical_failure', cell)


if __name__ == '__main__':
    unittest.main()
