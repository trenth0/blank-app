"""AASC Tranche V-B review corrections in the dashboard (AppTest): AASC-VB-R03 malformed matrix
input gets a typed refusal (no exception), AASC-VB-R05 a held attribution stays visible, read-only
and HISTORICAL under its own basis when its reference stops being current, is never shown under an
unrelated evaluation, and partial (infeasible) evidence is shown and exportable without Shapley
values. Written BEFORE the corrections (review comment 8017470168)."""
import unittest

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from tests.test_workspace_aasc_t3 import workspace_with_run
from tests.test_workspace_aasc_t5b import _Dash


@unittest.skipIf(AppTest is None, 'streamlit testing unavailable')
class _Comp(_Dash):
    def attribute(self, at, phi=0.7):
        at.checkbox(key='aasc_t5b_optin').check().run()
        at.checkbox(key='aasc_t5b_use_phi').check()
        at.number_input(key='aasc_t5b_phi').set_value(phi).run()
        at.button(key='aasc_t5b_run').click().run()
        self.ok(at)
        self.assertIn('Comprehensive attribution status: CURRENT', self.text(at))

    def shown_historical(self, at, *reason_parts):
        self.ok(at)
        txt = self.text(at)
        self.assertIn('Comprehensive attribution status: HISTORICAL', txt)
        self.assertNotIn('Comprehensive attribution status: CURRENT', txt)
        self.assertIn('Reconciliation passed', txt)             # the result is still shown
        for r in reason_parts:
            self.assertIn(r, txt)
        return txt

    def run_disabled(self, at):
        b = [x for x in at.button if x.key == 'aasc_t5b_run']
        self.assertTrue(not b or b[0].disabled, 'new calculations must be disabled')


class TestR03DashboardMalformedMatrix(_Comp):
    def test_malformed_matrix_text_is_refused_without_an_exception(self):
        at, w, run = self.app()
        self.evaluate(at)
        at.checkbox(key='aasc_t5b_optin').check().run()
        for text, needle in (('1', 'matrix'), ('"x"', 'matrix'), ('{"a": 1}', 'matrix'),
                             ('[[1, "0.5", -0.2], [0.5, 1, 0], [-0.2, 0, 1]]', 'real number'),
                             ('[[true, 0.5, -0.2], [0.5, 1, 0], [-0.2, 0, 1]]', 'matrix'),
                             ('null', 'null'), ('[1, 2', 'not valid JSON')):
            with self.subTest(text=text):
                at.text_area(key='aasc_t5b_matrix').input(text).run()
                self.ok(at)
                txt = self.text(at)
                self.assertIn('refused', txt)
                self.assertIn(needle, txt)
                self.assertTrue(at.button(key='aasc_t5b_run').disabled)


class TestR05HistoricalDisplay(_Comp):
    def test_withdrawal_keeps_the_result_visible_and_historical(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.attribute(at)
        at.session_state['ws'].aasc.dependence.withdraw('Ana')
        at.run()
        self.shown_historical(at)
        self.run_disabled(at)

    def test_settings_change_keeps_the_result_visible_and_historical(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.attribute(at)
        at.checkbox(key='aasc_t4_use_h').uncheck().run()
        self.shown_historical(at, 'settings')
        self.run_disabled(at)

    def test_never_shown_under_another_evaluation_and_shown_again_when_selected(self):
        at, w, run = self.app()
        rec1 = self.evaluate(at)
        self.attribute(at)
        at.button(key='aasc_t5_save').click().run()            # keep the first evaluation
        self.ok(at)
        at.checkbox(key='aasc_t4_use_h').uncheck().run()
        at.button(key='aasc_t4_go').click().run()               # a different latest evaluation
        self.ok(at)
        rec2 = at.session_state['aasc_t4_rec']
        self.assertNotEqual(rec1.evaluation_id, rec2.evaluation_id)
        txt = self.text(at)
        self.assertNotIn('Reconciliation passed', txt)
        self.assertNotIn('Comprehensive attribution status', txt)
        at.selectbox(key='aasc_t5_view').set_value(rec1.evaluation_id).run()
        self.shown_historical(at)
        self.run_disabled(at)

    def test_workspace_replacement_and_switching_back(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.attribute(at)
        w2, _, _ = workspace_with_run(seed=123456789)
        at.session_state['ws'].aasc = w2
        at.run()
        self.shown_historical(at)
        self.run_disabled(at)
        at.session_state['ws'].aasc = w
        at.run()
        # the section 9 inputs were not drawn while the reference was historical, so Streamlit
        # dropped their state: the held result is shown again, HISTORICAL against the (reset)
        # live inputs, and becomes CURRENT only when the same inputs are entered again
        self.shown_historical(at, 'counterfactual specification')
        at.checkbox(key='aasc_t5b_optin').check().run()
        at.checkbox(key='aasc_t5b_use_phi').check()
        at.number_input(key='aasc_t5b_phi').set_value(0.7).run()
        self.ok(at)
        self.assertIn('Comprehensive attribution status: CURRENT', self.text(at))

    def test_partial_evidence_is_shown_and_exportable_without_shapley_values(self):
        at, w, run = self.app()
        self.evaluate(at)
        at.checkbox(key='aasc_t5b_optin').check().run()
        at.checkbox(key='aasc_t5b_m_reference_rate').check().run()
        for sc, v in (('bear', 0.9), ('base', 0.5), ('bull', 0.499)):
            at.number_input(key=f'aasc_t5b_p_reference_rate_{sc}').set_value(v)
        at.run()
        at.button(key='aasc_t5b_run').click().run()
        self.ok(at)
        txt = self.text(at)
        self.assertIn('Coalition feasibility', txt)
        self.assertIn('No exact Shapley attribution', txt)
        self.assertNotIn('Reconciliation passed', txt)
        self.assertIn('aasc_t5b_download', [d.key for d in at.get('download_button')])


if __name__ == '__main__':
    unittest.main()
