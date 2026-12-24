"""AASC Tranche V-B dashboard (AppTest) and the two non-blocking V-A presentation corrections
(review comment 7996745711). Written BEFORE the implementation.

V17 the opt-in comprehensive attribution section: nothing runs without the opt-in; the result
    shows the SENSITIVITY COUNTERFACTUAL label, status, waterfall, uncertainty, coalition
    feasibility and reconciliation; changing an alternative makes it HISTORICAL.
V18a after the term-sheet edits change, the earlier same-path comparison is shown HISTORICAL
    with the reason (the records keep their own authority).
V18b the package-size display is keyed on workspace identity and content, so a same-count
    replacement refreshes it.
"""
import json
import unittest

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from tests.test_workspace_aasc_t3 import workspace_with_run


@unittest.skipIf(AppTest is None, 'streamlit testing unavailable')
class _Dash(unittest.TestCase):
    def app(self):
        from tests import test_workspace_aasc_t4 as W
        return W.TestCreditTab.app(self)

    @staticmethod
    def text(at):
        from tests import test_workspace_aasc_t4 as W
        return W.TestCreditTab.text(at)

    def ok(self, at):
        self.assertFalse(at.exception, [e.value for e in at.exception])

    def evaluate(self, at):
        at.radio(key='aasc_t4_terminal').set_value('book_value_at_horizon')
        at.checkbox(key='aasc_t4_use_d').check()
        at.checkbox(key='aasc_t4_use_h').check().run()
        at.button(key='aasc_t4_go').click().run()
        self.ok(at)
        return at.session_state['aasc_t4_rec']

    def add_edit(self, at, value):
        at.selectbox(key='aasc_t5_edit_facility').set_value('first_lien_tl')
        at.selectbox(key='aasc_t5_edit_field').set_value('interest/cash_spread')
        at.number_input(key='aasc_t5_edit_value').set_value(value)
        at.run()
        at.button(key='aasc_t5_edit_add').click().run()


class TestComparisonAfterEditChange(_Dash):
    def test_earlier_comparison_is_historical_after_the_edits_change(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.add_edit(at, 0.06)
        at.button(key='aasc_t5_compare').click().run()
        self.ok(at)
        self.assertIn('CURRENT comparison', self.text(at))
        self.add_edit(at, 0.07)
        self.ok(at)
        txt = self.text(at)
        self.assertIn('HISTORICAL comparison', txt)
        self.assertIn('term-sheet edits changed', txt)
        self.assertNotIn('CURRENT comparison', txt)


@unittest.skipIf(AppTest is None, 'streamlit / dashboard stack unavailable (the dashboard module '
                 'imports altair); run in the CI workspace job')
class TestPackageSizeKey(unittest.TestCase):
    def test_key_follows_workspace_identity_and_content(self):
        from workspace.ui.aasc_dashboard_page import package_size_key
        w1, _, _ = workspace_with_run()
        w2, _, _ = workspace_with_run(seed=123456789)
        self.assertEqual((len(w1.run_records), len(w1.evaluations)),
                         (len(w2.run_records), len(w2.evaluations)))
        self.assertNotEqual(package_size_key(w1), package_size_key(w2))
        self.assertEqual(package_size_key(w1), package_size_key(w1))


@unittest.skipIf(AppTest is None, 'streamlit testing unavailable')
class TestPackageSizeDisplay(_Dash):
    def test_same_count_replacement_refreshes_the_display(self):
        from workspace.aasc_state import _mib
        at, w, run = self.app()
        self.evaluate(at)
        self.assertIn(f'current package {_mib(w.package_bytes())}', self.text(at))
        w2, _, _ = workspace_with_run(seed=123456789)      # same counts, different content
        self.assertEqual((len(w.run_records), len(w.evaluations)),
                         (len(w2.run_records), len(w2.evaluations)))
        self.assertNotEqual(w.package_bytes(), w2.package_bytes())   # observable refresh
        # the latest evaluation stays selected, so section 7 (the display under test) is drawn
        # for the replaced workspace
        at.session_state['ws'].aasc = w2
        at.run()
        self.ok(at)
        txt = self.text(at)
        self.assertIn(f'current package {_mib(w2.package_bytes())}', txt)


class TestComprehensiveSection(_Dash):
    def test_opt_in_run_status_and_staleness(self):
        at, w, run = self.app()
        self.evaluate(at)
        txt = self.text(at)
        self.assertIn('9. Comprehensive attribution', txt)
        self.assertEqual(at.button(key='aasc_t5b_run').disabled, True)   # no opt-in yet
        at.checkbox(key='aasc_t5b_optin').check().run()
        at.checkbox(key='aasc_t5b_use_phi').check()
        at.number_input(key='aasc_t5b_phi').set_value(0.7)
        at.checkbox(key='aasc_t5b_m_revenue_growth').check().run()
        at.button(key='aasc_t5b_run').click().run()
        self.ok(at)
        txt = self.text(at)
        for needle in ('SENSITIVITY COUNTERFACTUAL', 'Comprehensive attribution status: CURRENT',
                       'Coalition feasibility', 'Reconciliation passed', 'standard error',
                       'one-at-a-time', 'not causal'):
            self.assertIn(needle, txt)
        at.number_input(key='aasc_t5b_phi').set_value(0.6).run()
        self.ok(at)
        txt = self.text(at)
        self.assertIn('Comprehensive attribution status: HISTORICAL', txt)
        self.assertIn('counterfactual specification', txt)


if __name__ == '__main__':
    unittest.main()
