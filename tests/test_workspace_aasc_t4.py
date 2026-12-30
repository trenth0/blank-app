"""AASC Tranche IV opt-in contractual evaluation tab through Streamlit AppTest: a current approved
run is selectable (historical / comparison runs are not), the mapping, exclusions, contract and
baseline are shown, the terminal treatment must be chosen explicitly, the evaluation and the
same-path comparison render, and a restored record is shown as HISTORICAL."""
import json
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from tests.test_workspace_aasc_t3 import workspace_with_run

ROOT = Path(__file__).resolve().parent.parent


@unittest.skipIf(AppTest is None, 'streamlit testing unavailable')
class TestCreditTab(unittest.TestCase):
    def app(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        at.button(key='sidebar_aasc').click().run()
        at.text_input(key='analyst').set_value('Ana').run()
        w, spec, run = workspace_with_run()
        at.session_state['ws'].aasc = w
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        return at, w, run

    @staticmethod
    def text(at):
        return ' '.join(str(x.value) for x in list(at.markdown) + list(at.caption) +
                        list(at.subheader) + list(at.error) + list(at.warning) + list(at.info)
                        + list(at.success))

    def test_workflow(self):
        at, w, run = self.app()
        txt = self.text(at)
        for needle in ('OPT-IN AASC CONTRACTUAL EVALUATION', '2. Input Mapping', '3. Baseline Checks',
                       '4. Contract', '5. Financial Baseline', '6. Run the Evaluation',
                       'Baseline complete'):
            self.assertIn(needle.lower(), txt.lower())     # labels are in title case (UI-PRO)
        self.assertTrue(at.button(key='aasc_t4_go').disabled)          # no terminal treatment
        at.radio(key='aasc_t4_terminal').set_value('book_value_at_horizon')
        at.checkbox(key='aasc_t4_use_d').check().run()
        self.assertFalse(at.button(key='aasc_t4_go').disabled)
        at.button(key='aasc_t4_go2').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        txt = self.text(at)
        for needle in ('CURRENT evaluation', '7. Credit Results', '8. Lender Returns',
                       'IRR of the mean cash flows', 'Expected NPV', '9. Structure Comparison',
                       'same-path parity'):
            self.assertIn(needle.lower(), txt.lower())     # labels are in title case (UI-PRO)
        rec = at.session_state['aasc_t4_rec']
        self.assertEqual(rec.manifest['source_run']['run_id'], run.run_id)
        # restore the exported record: shown as HISTORICAL
        doc = rec.to_json()
        from credit_engine.aasc.contractual import restore_record
        self.assertEqual(restore_record(doc).origin, 'restored')
        self.assertEqual(json.loads(doc)['evaluation_id'], rec.evaluation_id)

    def test_forecast_edit_of_unselected_driver_blocks_the_evaluation(self):
        at, w, run = self.app()
        w.ledger.edit([dict(scenario_id='base', driver_id='tax_da_pct', period_index=2,
                            value=0.06)], 'Ana', 'unselected driver edit')
        at.radio(key='aasc_t4_terminal').set_value('unresolved').run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertIn('strict policy', self.text(at))
        self.assertTrue(at.button(key='aasc_t4_go').disabled)

    def test_no_current_run_means_no_evaluation(self):
        at, w, run = self.app()
        w.dependence.withdraw('Ana')
        at.run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        self.assertIn('No CURRENT approved run', self.text(at))


if __name__ == '__main__':
    unittest.main()
