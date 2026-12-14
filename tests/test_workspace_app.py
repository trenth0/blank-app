"""Analyst workspace V0.1 - Streamlit interaction (streamlit.testing AppTest, headless).
Skipped when Streamlit is not installed (backend-only environments). This is an
application-level test of the real app script; it is NOT a visual or browser test."""
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:                                   # backend-only install
    AppTest = None

APP = str(Path(__file__).resolve().parent.parent / 'streamlit_app.py')


@unittest.skipIf(AppTest is None, 'streamlit not installed (pip install .[dashboard])')
class TestWorkspaceApp(unittest.TestCase):
    def test_every_page_renders_and_the_live_workflow_runs(self):
        at = AppTest.from_file(APP, default_timeout=180)
        at.run()
        self.assertFalse(at.exception)
        ws = at.session_state['ws']
        ws.settings.update(path_count=30, bootstrap_resamples=200)
        pages = at.sidebar.radio[0].options
        self.assertEqual(len(pages), 8)
        for p in pages:
            at.sidebar.radio[0].set_value(p).run()
            self.assertFalse(at.exception, f'{p}: {at.exception}')
            if p.startswith('4'):
                [b for b in at.button if b.key == 'run'][0].click().run()
                self.assertFalse(at.exception)
                self.assertIsNotNone(ws.run)
        self.assertEqual(ws.result_status()[0], 'current')       # editors do not drift
        at.sidebar.radio[0].set_value(pages[4]).run()
        self.assertTrue(any('Summary' in h.value for h in at.subheader))
        at.sidebar.radio[0].set_value(pages[5]).run()
        [b for b in at.button if 'attribution' in b.label.lower()][0].click().run()
        self.assertFalse(at.exception)
        self.assertEqual(ws.attribution['status'], 'exact_shapley')
        at.sidebar.radio[0].set_value(pages[6]).run()
        [b for b in at.button if 'Replay' in b.label][0].click().run()
        self.assertFalse(at.exception)
        self.assertTrue(any(m.value.startswith('- Deal A') for m in at.markdown))

    def test_stale_label_after_a_financing_edit(self):
        at = AppTest.from_file(APP, default_timeout=180)
        at.run()
        ws = at.session_state['ws']
        ws.settings.update(path_count=20, bootstrap_resamples=200)
        ws.execute()
        ws.deal_b['facilities'][0]['commitment'] = 33.0
        at.sidebar.radio[0].set_value(at.sidebar.radio[0].options[4]).run()
        self.assertTrue(any('STALE' in m.value for m in at.markdown))

    def test_blank_deal_renders_and_blocks_without_filling(self):
        at = AppTest.from_file(APP, default_timeout=180)
        at.run()
        at.sidebar.radio[0].set_value(at.sidebar.radio[0].options[1]).run()
        at.button(key='blank_deal').click().run()
        ws = at.session_state['ws']
        for p in at.sidebar.radio[0].options:
            at.sidebar.radio[0].set_value(p).run()
            self.assertFalse(at.exception, p)
        self.assertEqual(ws.input_mode, 'manual')
        self.assertTrue(all(v is None for v in ws.forecast['years'][0].values()))
        self.assertIsNone(ws.forecast['company']['opening_revenue'])
        self.assertIsNone(ws.run)

    def test_document_upload_extraction_and_mapping_through_the_ui(self):
        at = AppTest.from_file(APP, default_timeout=180)
        at.run()
        ws = at.session_state['ws']
        for sd in 'AB':
            at.checkbox(key=f'sample{sd}').check().run()
            at.button(key=f'extract{sd}').click().run()
            self.assertFalse(at.exception)
            self.assertIsNone(ws.documents[sd]['error'])
            self.assertEqual(ws.documents[sd]['method'], 'offline_deterministic')
        at.text_input(key='bulk_who').input('ui analyst').run()
        for sd in 'AB':
            at.button(key=f'bulk{sd}').click().run()
        p = [x for x in ws.documents['B']['provisions'] if x['state'] == 'ambiguous'][0]
        at.selectbox(key='rv_side').set_value('B').run()
        at.selectbox(key='rv_key').set_value((p['facility'], p['field'])).run()
        at.selectbox(key='rv_action').set_value('supply value').run()
        at.text_input(key='rv_value').input('0.00375').run()
        at.text_input(key='rv_analyst').input('ui analyst').run()
        at.button(key='rv_go').click().run()
        self.assertEqual(p['state'], 'analyst_supplied')
        at.checkbox(key='ack_info').check().run()
        at.button(key='apply_docs').click().run()
        self.assertFalse(at.exception)
        self.assertEqual(ws.input_mode, 'document')
        self.assertEqual(ws.deal_b['facilities'][0]['commitment'], 40.0)
        self.assertTrue(ws.acknowledgements['unexecuted_provisions'])


if __name__ == '__main__':
    unittest.main()
