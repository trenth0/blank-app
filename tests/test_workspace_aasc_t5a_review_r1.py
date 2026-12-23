"""Reproduction tests for the independent review of AASC Tranche V-A (PR #26, comment 7967994722,
reviewed head 4812c9e), dashboard part (Streamlit AppTest). Written BEFORE the corrections.

R01 attribution and cached views are bound to the SELECTED record, its basis and its own status:
    switching to another evaluation hides the attribution; changing settings, withdrawing the
    approval or changing the edits marks it HISTORICAL; a restored copy of the same evaluation id
    is never shown with the live copy's authority from a warm cache.
R03 saving refuses (with sizes) when the package would exceed the upload limit.
R04 a legacy comparison shows its actual basis and is marked HISTORICAL once its controls,
    context or record status change; new comparisons need a CURRENT latest evaluation of the
    selected contract; a failed regeneration never relabels the previous result.
R05 dashboard presentation: CONDITIONAL NPV populations, NPV hurdle counts without any defined
    IRR, explicit unavailable reasons, a loss distribution over all N paths.
"""
import json
import unittest

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from tests.test_workspace_aasc_t5a import evaluated_workspace
from workspace.aasc_state import AascWorkspace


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

    def evaluate(self, at, discount=True):
        at.radio(key='aasc_t4_terminal').set_value('book_value_at_horizon')
        if discount:
            at.checkbox(key='aasc_t4_use_d').check()
        at.checkbox(key='aasc_t4_use_h').check().run()
        at.button(key='aasc_t4_go').click().run()
        self.ok(at)
        return at.session_state['aasc_t4_rec']

    def attribute(self, at):
        at.selectbox(key='aasc_t5_edit_facility').set_value('first_lien_tl')
        at.selectbox(key='aasc_t5_edit_field').set_value('interest/cash_spread')
        at.number_input(key='aasc_t5_edit_value').set_value(0.06)
        at.run()
        at.button(key='aasc_t5_edit_add').click().run()
        at.button(key='aasc_t5_attribute').click().run()
        self.ok(at)


class TestR01AttributionBinding(_Dash):
    def test_switching_to_another_saved_evaluation_hides_the_attribution(self):
        at, w, run = self.app()
        # B: another evaluation (other structure), saved
        at.selectbox(key='aasc_t4_contract').set_value(
            'Synthetic unitranche (examples/financing_unitranche.json)')
        b = self.evaluate(at)
        w.save_evaluation(b)
        # A: the latest evaluation, attributed
        at.selectbox(key='aasc_t4_contract').set_value(
            'Shipped synthetic financing (assumptions.json)').run()
        at.button(key='aasc_t4_go').click().run()
        a = at.session_state['aasc_t4_rec']
        self.assertNotEqual(a.evaluation_id, b.evaluation_id)
        self.attribute(at)
        txt = self.text(at)
        self.assertIn('Reconciliation passed', txt)
        self.assertIn('Attribution status: CURRENT', txt)
        # show saved B while A is still the latest evaluation
        at.selectbox(key='aasc_t5_view').set_value(b.evaluation_id).run()
        self.ok(at)
        txt = self.text(at)
        self.assertNotIn('Reconciliation passed', txt)
        self.assertNotIn('contribution waterfall', txt)
        self.assertIn('belongs to evaluation', txt)

    def test_settings_change_marks_the_attribution_historical(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.attribute(at)
        at.number_input(key='aasc_t4_d').set_value(0.11).run()
        self.ok(at)
        txt = self.text(at)
        self.assertIn('Attribution status: HISTORICAL', txt)
        self.assertIn('settings', txt)
        self.assertIn('Reconciliation passed', txt)          # kept under its original basis

    def test_withdrawn_approval_marks_the_attribution_historical(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.attribute(at)
        w.dependence.withdraw('Ana')
        at.run()
        self.ok(at)
        self.assertIn('Attribution status: HISTORICAL', self.text(at))

    def test_changed_edits_mark_the_attribution_historical(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.attribute(at)
        at.number_input(key='aasc_t5_edit_value').set_value(0.07)
        at.run()
        at.button(key='aasc_t5_edit_add').click().run()
        self.ok(at)
        txt = self.text(at)
        self.assertIn('Attribution status: HISTORICAL', txt)
        self.assertIn('edits', txt)

    def test_restored_copy_with_same_id_is_not_shown_with_live_authority(self):
        at, w, run = self.app()
        a = self.evaluate(at)
        self.assertIn('authority LIVE', self.text(at))       # warm cache for the latest path
        w.save_evaluation(a)
        w2 = AascWorkspace()
        w2.restore(json.loads(json.dumps(w.to_document())))
        at.session_state['ws'].aasc = w2
        at.run()
        at.selectbox(key='aasc_t5_view').set_value(a.evaluation_id).run()
        self.ok(at)
        txt = self.text(at)
        self.assertIn('authority HISTORICAL', txt)
        self.assertNotIn('authority LIVE', txt)


class TestR03SaveRefusal(_Dash):
    def test_save_refused_with_sizes_when_over_the_package_limit(self):
        at, w, run = self.app()
        self.evaluate(at)
        w.max_package_bytes = w.package_bytes() + 1000           # far too small for a record
        at.button(key='aasc_t5_save').click().run()
        self.ok(at)
        txt = self.text(at)
        self.assertEqual(w.evaluations, [])
        self.assertIn('upload limit', txt)
        self.assertIn('fewer paths', txt)


class TestR04LegacyBinding(_Dash):
    def compare(self, at):
        at.number_input(key='aasc_t5_legacy_n').set_value(50)
        at.button(key='aasc_t5_legacy').click().run()
        self.ok(at)
        self.assertIn('Legacy comparison status: CURRENT', self.text(at))

    def test_changed_seed_marks_the_comparison_historical_with_its_basis(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.compare(at)
        at.number_input(key='aasc_t5_legacy_seed').set_value(7).run()
        self.ok(at)
        txt = self.text(at)
        self.assertIn('Legacy comparison status: HISTORICAL', txt)
        self.assertIn('seed 20261212', txt)
        self.assertIn('50 legacy paths', txt)

    def test_historical_record_cannot_start_a_live_comparison(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.compare(at)
        at.number_input(key='aasc_t4_d').set_value(0.12).run()      # record now HISTORICAL
        self.ok(at)
        txt = self.text(at)
        self.assertIn('Legacy comparison status: HISTORICAL', txt)
        self.assertTrue(at.button(key='aasc_t5_legacy').disabled)
        self.assertIn('needs the CURRENT latest evaluation', txt)

    def test_failed_regeneration_keeps_the_previous_result_historical(self):
        at, w, run = self.app()
        self.evaluate(at)
        self.compare(at)
        from unittest import mock
        with mock.patch('credit_engine.paths.generate',
                        side_effect=ValueError('synthetic generation failure')):
            at.button(key='aasc_t5_legacy').click().run()
        self.ok(at)
        txt = self.text(at)
        self.assertIn('Legacy comparison request failed', txt)
        self.assertIn('Legacy comparison status: HISTORICAL', txt)


def _returns_script():
    """AppTest script: render the dashboard sections 3-4 for stand-in records."""
    import json as _json
    import streamlit as _st
    from tests.test_aasc_t5a_review_r1 import no_root, variant
    from tests.test_workspace_aasc_t5a import evaluated_workspace as _ew
    from workspace.ui import aasc_dashboard_page as P
    from credit_engine.aasc.contractual import evaluate as _ev
    from tests.test_aasc_t4_credit import contract, tl
    w, run, b, cv, rec = _ew()
    which = _st.session_state.get('case', 'no_irr')
    s = dict(terminal_claims='book_value_at_horizon', discount_rate=0.08, hurdle_rate=0.09)
    if which == 'no_irr':
        r = variant(rec, change_paths=no_root)
    elif which == 'unresolved':
        r = _ev(run, w.dependence, b, cv, dict(s, terminal_claims='unresolved'))
    elif which == 'zero_default_det':
        r = variant(_ev(run, w.dependence, b, contract(tl(P=5.0)), s), mapping_stochastic=[])
    else:
        r = rec
    _ = _json
    P._credit(r)
    P._returns(r)


@unittest.skipIf(AppTest is None, 'streamlit testing unavailable')
class TestR05Presentation(_Dash):
    def render(self, case):
        at = AppTest.from_function(_returns_script, default_timeout=300)
        at.session_state['case'] = case
        at.run()
        self.ok(at)
        return self.text(at)

    def test_zero_defined_irr_shows_npv_hurdle_counts(self):
        txt = self.render('no_irr')
        self.assertIn('IRR hurdle curve unavailable: no path has a defined IRR', txt)
        self.assertIn('no_root', txt)
        self.assertIn('NPV at each hurdle', txt)

    def test_conditional_npv_population_is_labelled(self):
        txt = self.render('unresolved')
        self.assertIn('Lender NPV at 8.00% (CONDITIONAL on', txt)

    def test_loss_distribution_over_all_paths(self):
        txt = self.render('plain')
        self.assertIn('Loss per path over ALL', txt)
        self.assertIn('zero-loss', txt)

    def test_deterministic_zero_default_note(self):
        txt = self.render('zero_default_det')
        self.assertIn('deterministic', txt)
        self.assertNotIn('see the interval upper bound', txt)
        self.assertIn('no defaulted path', txt)


if __name__ == '__main__':
    unittest.main()
