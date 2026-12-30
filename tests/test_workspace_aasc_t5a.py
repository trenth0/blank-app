"""AASC Tranche V-A workspace package integration (format 5) and the underwriting dashboard.
Written BEFORE the implementation.

Package: saved contractual evaluations are written into the workspace package, restored ONLY
through restore_record (full replay validation) as HISTORICAL records; a format-4 package
(fixture written by the Tranche IV code) upgrades explicitly with no evaluations; a tampered or
foreign evaluation refuses the whole package atomically; saving an evaluation of a run that is
not in the workspace is refused.
Dashboard (AppTest): the opt-in Underwriting dashboard tab renders the integrated workflow,
path inspection, credit / return visualizations with denominators, the hurdle curve, the
term-sheet editor with a same-path comparison, the attribution waterfall and saved evaluations
with CURRENT / HISTORICAL status."""
import copy
import json
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from credit_engine.aasc.contractual import baseline_from_assumptions, evaluate
from credit_engine.contracts.adapter import financing_to_contract
from tests.test_workspace_aasc_t3 import FIX, workspace_with_run
from workspace.aasc_state import AascError, AascWorkspace

ROOT = Path(__file__).resolve().parent.parent
ASM = json.loads((ROOT / 'assumptions.json').read_text())
SET = dict(terminal_claims='book_value_at_horizon', discount_rate=0.08, hurdle_rate=0.09)


def evaluated_workspace():
    w, spec, run = workspace_with_run()
    b = baseline_from_assumptions(ASM, 'base', w.anchors.forecast.snapshot(),
                                  horizon=len(run.periods))
    cv = financing_to_contract(copy.deepcopy(ASM['financing']), 'PKG', len(run.periods))
    rec = evaluate(run, w.dependence, b, cv, SET)
    return w, run, b, cv, rec


class TestPackageFormat5(unittest.TestCase):
    def test_round_trip_restores_evaluations_as_historical(self):
        from workspace.aasc_state import PACKAGE_FORMAT
        w, run, b, cv, rec = evaluated_workspace()
        w.save_evaluation(rec)
        doc = json.loads(json.dumps(w.to_document()))
        self.assertEqual(doc['format'], PACKAGE_FORMAT)
        self.assertEqual(PACKAGE_FORMAT, 'AASC-WORKSPACE-PACKAGE-5')
        self.assertEqual(len(doc['contractual_evaluations']), 1)
        w2 = AascWorkspace()
        w2.restore(doc)
        self.assertEqual(len(w2.evaluations), 1)
        r = w2.evaluations[0]
        self.assertEqual(r.evaluation_id, rec.evaluation_id)
        self.assertEqual(r.origin, 'restored')
        self.assertEqual(r.provenance['live_source_run'], 'unverified')
        # a second save of the same record is idempotent
        w.save_evaluation(rec)
        self.assertEqual(len(w.evaluations), 1)

    def test_format_4_package_upgrades_explicitly(self):
        doc = json.loads((FIX / 'aasc_v4_tranche4_package.json').read_text())
        self.assertEqual(doc['format'], 'AASC-WORKSPACE-PACKAGE-4')
        w = AascWorkspace()
        w.restore(doc)
        self.assertEqual(w.evaluations, [])
        self.assertTrue(any('UPGRADED' in n and 'format 4' in n for n in w.restore_notes))
        self.assertEqual(w.to_document()['format'], 'AASC-WORKSPACE-PACKAGE-5')

    def test_newer_format_is_refused_not_down_converted(self):
        w, run, b, cv, rec = evaluated_workspace()
        doc = json.loads(json.dumps(w.to_document()))
        doc['format'] = 'AASC-WORKSPACE-PACKAGE-6'
        with self.assertRaises(AascError) as cm:
            AascWorkspace().restore(doc)
        self.assertIn('newer', str(cm.exception))

    def test_tampered_or_foreign_evaluations_refuse_the_package(self):
        w, run, b, cv, rec = evaluated_workspace()
        w.save_evaluation(rec)
        doc = json.loads(json.dumps(w.to_document()))
        bad = copy.deepcopy(doc)
        bad['contractual_evaluations'][0]['results']['credit']['unconditional'][
            'lender_expected_loss'] = 0.0
        from workspace.aasc_state import fingerprint
        body = {k: bad[k] for k in bad if k not in ('fingerprint', 'note')}
        bad['fingerprint'] = fingerprint(body)
        w2 = AascWorkspace()
        with self.assertRaises(AascError):
            w2.restore(bad)
        self.assertIsNone(w2.ledger)                         # atomic: nothing changed
        foreign = copy.deepcopy(doc)
        foreign['joint_runs'] = [r for r in foreign['joint_runs']
                                 if r['run_id'] != run.run_id]
        body = {k: foreign[k] for k in foreign if k not in ('fingerprint', 'note')}
        foreign['fingerprint'] = fingerprint(body)
        with self.assertRaises(AascError):
            AascWorkspace().restore(foreign)

    def test_saving_an_evaluation_of_another_workspace_is_refused(self):
        w, run, b, cv, rec = evaluated_workspace()
        w_other, _, _ = workspace_with_run()
        w_other.run_records = []
        with self.assertRaises(AascError):
            w_other.save_evaluation(rec)


@unittest.skipIf(AppTest is None, 'streamlit testing unavailable')
class TestUnderwritingDashboard(unittest.TestCase):
    def app(self):
        from tests import test_workspace_aasc_t4 as W
        return W.TestCreditTab.app(self)

    @staticmethod
    def text(at):
        from tests import test_workspace_aasc_t4 as W
        return W.TestCreditTab.text(at)

    def test_dashboard_workflow(self):
        at, w, run = self.app()
        txt = self.text(at)
        self.assertIn('Underwriting dashboard', txt)
        self.assertIn('Run a contractual evaluation', txt)        # nothing evaluated yet
        at.radio(key='aasc_t4_terminal').set_value('book_value_at_horizon')
        at.checkbox(key='aasc_t4_use_d').check()
        at.checkbox(key='aasc_t4_use_h').check().run()
        at.button(key='aasc_t4_go').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        txt += ' '.join(str(v) for d in at.dataframe for v in d.value.to_numpy().ravel())
        for needle in ('4. Model Inputs', 'Correlation matrix', 'Temporal persistence',
                       'Operating scenarios', '3. Path Inspection', '1. Credit Risk',
                       'Cumulative default frequency', 'CONDITIONAL on', '2. Lender Economics',
                       'Hurdle achievement', '5. Term Sheet Editor', '7. Saved Evaluations',
                       '8. Volatility-Route Comparison', 'synthetic'):
            self.assertIn(needle.lower(), txt.lower())     # labels are in title case (UI-PRO)
        at.button(key='aasc_t5_save').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertEqual(len(w.evaluations), 1)
        self.assertIn('CURRENT', self.text(at))

    def test_term_edit_comparison_and_waterfall(self):
        at, w, run = self.app()
        at.radio(key='aasc_t4_terminal').set_value('book_value_at_horizon')
        at.checkbox(key='aasc_t4_use_d').check().run()
        at.button(key='aasc_t4_go').click().run()
        at.selectbox(key='aasc_t5_edit_facility').set_value('first_lien_tl')
        at.selectbox(key='aasc_t5_edit_field').set_value('interest/cash_spread')
        at.number_input(key='aasc_t5_edit_value').set_value(0.06)
        at.run()
        at.button(key='aasc_t5_edit_add').click().run()
        at.button(key='aasc_t5_compare').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        self.assertIn('identical operating paths', txt)
        at.button(key='aasc_t5_attribute').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        self.assertIn('6. Financing Attribution', txt)
        self.assertIn('Reconciliation', txt)

    def test_legacy_comparison_and_path_inspection(self):
        at, w, run = self.app()
        at.radio(key='aasc_t4_terminal').set_value('unresolved').run()
        at.button(key='aasc_t4_go').click().run()
        at.radio(key='aasc_t5_path_filter').set_value('defaulted').run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        self.assertIn('replay verified = True', txt)
        at.number_input(key='aasc_t5_legacy_n').set_value(50)
        at.button(key='aasc_t5_legacy').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        self.assertIn('independent samples, not paired', txt)
        self.assertIn('Newcombe', txt)
        self.assertIn('NPV unavailable', txt)        # no discount rate entered

    def test_restored_package_evaluation_is_historical_and_read_only(self):
        at, w, run = self.app()
        w2, run2, b, cv, rec = evaluated_workspace()
        w2.save_evaluation(rec)
        w3 = AascWorkspace()
        w3.restore(json.loads(json.dumps(w2.to_document())))
        at.session_state['ws'].aasc = w3
        at.session_state['aasc_t4_rec'] = None
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        self.assertIn('HISTORICAL: restored record', txt)
        self.assertIn('restored evaluations are read-only', txt)
        self.assertIn('restored', txt)


if __name__ == '__main__':
    unittest.main()
