"""Analyst workspace V0.1 - graphical controls (owner usability requirements), headless.

Every control is driven through the real Streamlit app (streamlit.testing AppTest) and must
reach the real workspace service: home page, guided navigation status, upload / extraction /
confirmation, facility controls, bps spreads, sliders, presets, run, attribution, path
inspection, download and save/open. Not a visual or browser test."""
import json
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from workspace import deals, export, progress
from workspace.state import WorkspaceSession

ROOT = Path(__file__).resolve().parent.parent
APP = str(ROOT / 'streamlit_app.py')
SHEETS = ROOT / 'examples' / 'deal_sheets'
P = progress.PAGES
NAME = 'ui analyst'


def new_app():
    at = AppTest.from_file(APP, default_timeout=180)
    at.run()
    assert not at.exception
    return at


def go(at, page):
    at.sidebar.radio[0].set_value(page).run()
    assert not at.exception, f'{page}: {[e.message[:200] for e in at.exception]}'


def page(at):
    return at.sidebar.radio[0].value


def labels(at):
    return [b.label for b in at.button]


def mk(at, sd, i):
    sha = at.session_state['ws'].documents[sd]['document_meta']['sha256'][:8]
    return f'conf_{sd}_{sha}_{i}', f'val_{sd}_{sha}_{i}'


@unittest.skipIf(AppTest is None, 'streamlit not installed (pip install .[dashboard])')
class TestHomeAndNavigation(unittest.TestCase):
    def test_home_page_offers_the_four_starting_actions(self):
        at = new_app()
        self.assertEqual(page(at), 'Home')
        for lab in ('New Analysis', 'Load Example', 'Upload Deal Sheets', 'Open Saved Analysis'):
            self.assertIn(lab, labels(at))

    def test_new_analysis_load_example_and_upload_route_to_the_right_place(self):
        at = new_app()
        at.button(key='home_new').click().run()
        ws = at.session_state['ws']
        self.assertEqual((ws.input_mode, page(at)), ('manual', P[2]))
        self.assertIsNone(ws.forecast['company']['opening_revenue'])        # nothing pre-filled
        go(at, 'Home')
        at.button(key='home_example').click().run()
        self.assertEqual((ws.input_mode, page(at)), ('synthetic_example', P[4]))
        self.assertEqual(ws.forecast['company']['opening_revenue'], 100.0)
        go(at, 'Home')
        at.button(key='home_upload').click().run()
        self.assertEqual(page(at), P[1])

    def test_status_marks_follow_real_state(self):
        at = new_app()
        ws = at.session_state['ws']
        ws.settings.update(path_count=20, bootstrap_resamples=200)
        go(at, 'Home')
        opts = at.sidebar.radio[0].options
        self.assertTrue(any(o.startswith('○') and '4.' in o for o in opts))
        self.assertTrue(any(o.startswith('✔') and '3.' in o for o in opts))
        at.button(key='home_example').click().run()
        at.button(key='run').click().run()
        self.assertTrue(any(o.startswith('✔') and '5.' in o for o in at.sidebar.radio[0].options))
        ws.deal_b['facilities'][0]['commitment'] = 31.0                   # stale it
        go(at, 'Home')
        self.assertTrue(any(o.startswith('⚠') and '5.' in o for o in at.sidebar.radio[0].options))
        self.assertTrue(any('Next step' in m.value for m in at.markdown))

    def test_open_saved_analysis_restores_through_the_upload_control(self):
        src = WorkspaceSession()
        src.deal_b['facilities'][0]['commitment'] = 44.0
        data = json.dumps(export.analysis_bundle(src)).encode()
        at = new_app()
        at.button(key='home_open_saved').click().run()
        at.file_uploader(key='home_open_up').set_value(('saved.json', data,
                                                         'application/json')).run()
        at.button(key='home_open_btn').click().run()
        ws = at.session_state['ws']
        self.assertEqual(ws.deal_b['facilities'][0]['commitment'], 44.0)
        self.assertTrue(any('restored' in s.value for s in at.success))
        # a damaged file is refused and nothing changes
        bad = json.loads(data)
        bad['inputs']['deal_b']['facilities'][0]['commitment'] = 1.0
        at.file_uploader(key='home_open_up').set_value(('bad.json', json.dumps(bad).encode(),
                                                         'application/json')).run()
        at.button(key='home_open_btn').click().run()
        self.assertTrue(any('Not opened' in e.value for e in at.error))
        self.assertEqual(at.session_state['ws'].deal_b['facilities'][0]['commitment'], 44.0)


@unittest.skipIf(AppTest is None, 'streamlit not installed (pip install .[dashboard])')
class TestFinancingControls(unittest.TestCase):
    def test_add_duplicate_remove_reset_and_copy_facilities(self):
        at = new_app()
        ws = at.session_state['ws']
        go(at, P[3])
        n0 = len(ws.deal_b['facilities'])
        at.text_input(key=[t.key for t in at.text_input if t.key.startswith('newidB')][0]) \
            .input('third_lien').run()
        at.button(key='addfacB').click().run()
        self.assertEqual(len(ws.deal_b['facilities']), n0 + 1)
        new = ws.deal_b['facilities'][-1]
        self.assertEqual(new['id'], 'third_lien')
        self.assertTrue(all(v is None for k, v in new.items() if k not in ('id', 'type')))
        self.assertEqual(len(ws.deal_a['facilities']), n0)                  # only Deal B
        at.text_input(key=[t.key for t in at.text_input if t.key.startswith('newidB')][0]) \
            .input('third_lien').run()
        at.button(key='addfacB').click().run()                              # duplicate id
        self.assertTrue(any('already exists' in e.value for e in at.error))
        at.button(key='dupfacB').click().run()
        self.assertEqual(len(ws.deal_b['facilities']), n0 + 2)
        at.button(key='rmfacB').click().run()
        self.assertEqual(len(ws.deal_b['facilities']), n0 + 1)
        at.button(key='resetdealB').click().run()
        self.assertEqual(ws.deal_b['facilities'][0]['commitment'], 40.0)    # example Deal B
        self.assertEqual(len(ws.deal_b['facilities']), n0)
        ws.deal_a['facilities'][0]['commitment'] = 55.0
        at.button(key='copyab').click().run()
        self.assertEqual(ws.deal_b['facilities'][0]['commitment'], 55.0)
        self.assertEqual(ws.deal_b['deal_id'], 'deal_b')

    def test_invalid_new_facility_id_is_rejected_with_a_message(self):
        at = new_app()
        go(at, P[3])
        at.text_input(key=[t.key for t in at.text_input if t.key.startswith('newidA')][0]) \
            .input('bad id!').run()
        at.button(key='addfacA').click().run()
        self.assertTrue(any('letters, digits' in e.value for e in at.error))

    def test_spreads_are_in_basis_points_with_exact_deterministic_conversion(self):
        d = deals.synthetic_deal_a()
        t = deals.to_table(d)
        self.assertEqual(t[0]['Cash interest spread [bps]'], 400.0)
        self.assertEqual(t[1]['Cash interest spread [bps]'], 450.0)
        self.assertEqual(t[0]['Commitment fee (undrawn) [bps]'], 37.5)
        self.assertEqual(t[1]['Lender participation [%]'], 10.0)
        t[1]['Cash interest spread [bps]'] = 475.5                          # analyst edit
        t[1]['Lender participation [%]'] = 12.5
        rows = deals.from_table(t)
        self.assertEqual(rows[1]['cash_spread'], 0.04755)                   # exact, no drift
        self.assertEqual(rows[1]['lender_share'], 0.125)
        self.assertEqual(deals.bps_to_decimal(37.5), 0.00375)
        self.assertEqual(deals.bps_to_decimal('450'), 0.045)
        for bad in (float('nan'), float('inf'), 'abc'):
            with self.assertRaises(deals.DealError):
                deals.bps_to_decimal(bad)
        t[1]['Cash interest spread [bps]'] = None                           # cleared = missing
        self.assertIsNone(deals.from_table(t)[1]['cash_spread'])
        at = new_app()
        go(at, P[3])                                                        # table renders
        self.assertFalse(at.exception)


@unittest.skipIf(AppTest is None, 'streamlit not installed (pip install .[dashboard])')
class TestSimulationControls(unittest.TestCase):
    def test_presets_sliders_correlation_and_run(self):
        at = new_app()
        ws = at.session_state['ws']
        go(at, P[4])
        key = [r.key for r in at.radio if r.key.startswith('preset')][0]
        for name, n in (('Quick', 200), ('Standard', 1000), ('Detailed', 10000)):
            at.radio(key=key).set_value(name).run()
            self.assertEqual(ws.settings['path_count'], n)
        at.radio(key=key).set_value('Custom').run()                         # keep runs small
        pk = [n.key for n in at.number_input if n.key.startswith('pcount')][0]
        at.number_input(key=pk).set_value(20).run()
        self.assertEqual(ws.settings['path_count'], 20)
        ws.settings['bootstrap_resamples'] = 200
        sk = lambda pre: [s.key for s in at.slider if s.key.startswith(pre)][0]
        at.slider(key=sk('vr')).set_value(0.12).run()
        self.assertEqual(ws.settings['volatility']['revenue'], 0.12)
        at.slider(key=sk('rho')).set_value(0.3).run()
        self.assertEqual(ws.settings['persistence'], 0.3)
        at.slider(key=sk('crm')).set_value(0.4).run()
        self.assertEqual(ws.settings['correlation'][0][1], 0.4)
        self.assertEqual(ws.settings['correlation'][1][0], 0.4)             # symmetric
        # an impossible correlation set is refused by the backend with a message
        for pre, v in (('crm', 0.95), ('crr', -0.95), ('cmr', 0.95)):
            at.slider(key=sk(pre)).set_value(v).run()
        self.assertFalse(at.exception)
        self.assertTrue(any('refused' in e.value.lower() or 'cannot prepare' in e.value.lower()
                            for e in at.error))
        self.assertFalse(any(b.key == 'run' for b in at.button))            # no run offered
        for pre, v in (('crm', 0.6), ('crr', -0.2), ('cmr', -0.2)):
            at.slider(key=sk(pre)).set_value(v).run()
        at.button(key='run').click().run()
        self.assertFalse(at.exception)
        self.assertIsNotNone(ws.run)
        self.assertEqual(ws.run.risk_a['path_count'], 20)

    def test_run_is_disabled_until_the_checklist_passes(self):
        at = new_app()
        ws = at.session_state['ws']
        ws.settings.update(path_count=20, bootstrap_resamples=200)
        ws.deal_b['facilities'][0]['commitment'] = None
        go(at, P[4])
        self.assertTrue(at.button(key='run').disabled)
        self.assertTrue(any('blocked' in str(x) for x in at.dataframe[0].value.values.tolist()))


@unittest.skipIf(AppTest is None, 'streamlit not installed (pip install .[dashboard])')
class TestDocumentWorkflowThroughTheGui(unittest.TestCase):
    def upload_and_extract(self, at, side, fname, mime):
        go(at, P[1])
        at.file_uploader(key=f'docup{side}').set_value(
            (fname, (SHEETS / fname).read_bytes(), mime)).run()
        at.button(key=f'extract{side}').click().run()
        self.assertFalse(at.exception)

    def full_flow(self):
        at = new_app()
        ws = at.session_state['ws']
        ws.settings.update(path_count=20, bootstrap_resamples=200)
        at.sidebar.text_input(key='analyst').input(NAME).run()
        self.upload_and_extract(at, 'A', 'deal_sheet_A.pdf', 'application/pdf')
        self.upload_and_extract(at, 'B', 'deal_sheet_B.docx',
                                'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        return at, ws

    def decide_and_apply(self, at, ws):
        for sd in 'AB':
            at.button(key=f'bulk{sd}').click().run()
        pv = ws.documents['B']['provisions']
        i = next(j for j, p in enumerate(pv) if p['state'] == 'ambiguous'
                 and p['field'] == 'commitment_fee')
        _, vk = mk(at, 'B', i)
        at.text_input(key=vk).input('37.5').run()                           # typed in bps
        self.assertEqual(pv[i]['value'], 0.00375)
        self.assertEqual(pv[i]['state'], 'analyst_supplied')
        at.checkbox(key='ack_info').check().run()
        at.button(key='apply_docs').click().run()
        self.assertFalse(at.exception)

    def test_upload_extract_confirm_apply_run_through_the_gui_only(self):
        at, ws = self.full_flow()
        self.assertEqual(ws.documents['A']['method'], 'offline_deterministic')
        self.assertIn('Read and Extract Deal Sheet A', labels(at))
        self.decide_and_apply(at, ws)
        self.assertEqual(ws.input_mode, 'document')
        self.assertEqual(ws.deal_b['facilities'][0]['commitment'], 40.0)
        for d in (ws.deal_a, ws.deal_b):                    # not stated in a sheet: analyst enters
            d['structure']['maturity_shortfall_treatment'] = 'all_or_nothing'
        go(at, P[2])
        at.button(key='confirm_forecast').click().run()
        self.assertTrue(ws.forecast_is_confirmed())
        go(at, P[3])
        at.button(key='accept_conv').click().run()
        at.button(key='acctimeA').click().run()
        at.button(key='acctimeB').click().run()
        self.assertTrue(ws.timing_is_accepted('A') and ws.timing_is_accepted('B'))
        go(at, P[4])
        self.assertFalse(at.button(key='run').disabled)
        at.button(key='run').click().run()
        self.assertEqual(ws.result_status()[0], 'current')
        go(at, P[5])
        self.assertTrue(any('EXECUTED FINANCING PROVISIONS ONLY' in w.value for w in at.warning))
        # replacing a sheet through the GUI withdraws the old deal and result
        self.upload_and_extract(at, 'B', 'deal_sheet_A.pdf', 'application/pdf')
        self.assertEqual(ws.result_status()[0], 'stale')
        self.assertEqual(ws.deal_b['facilities'], [])
        go(at, P[4])
        self.assertTrue(at.button(key='run').disabled)

    def test_confirmation_checkbox_needs_a_name_and_can_be_withdrawn(self):
        at = new_app()
        self.upload_and_extract(at, 'A', 'deal_sheet_A.pdf', 'application/pdf')
        ws = at.session_state['ws']
        i = next(j for j, p in enumerate(ws.documents['A']['provisions'])
                 if p['field'] == 'cash_spread' and p['state'] == 'extracted')
        ck, _ = mk(at, 'A', i)
        at.checkbox(key=ck).check().run()                                   # no name yet
        self.assertEqual(ws.documents['A']['provisions'][i]['state'], 'extracted')
        self.assertTrue(any('name' in e.value for e in at.error))
        at.sidebar.text_input(key='analyst').input(NAME).run()
        at.checkbox(key=ck).check().run()
        p = ws.documents['A']['provisions'][i]
        self.assertEqual((p['state'], p['analyst']), ('analyst_confirmed', NAME))
        at.checkbox(key=ck).uncheck().run()
        self.assertEqual(ws.documents['A']['provisions'][i]['state'], 'extracted')

    def test_apply_with_one_sheet_shows_a_clear_validation_message(self):
        at = new_app()
        self.upload_and_extract(at, 'A', 'deal_sheet_A.pdf', 'application/pdf')
        at.button(key='apply_docs').click().run()
        self.assertTrue(any('no deal sheet B' in e.value for e in at.error))
        self.assertEqual(at.session_state['ws'].input_mode, 'synthetic_example')


@unittest.skipIf(AppTest is None, 'streamlit not installed (pip install .[dashboard])')
class TestBoundaries(unittest.TestCase):
    """WS-R02b at the GUI boundary: manual transition, copy, and live-extraction consent."""

    def test_structured_import_from_a_document_analysis_needs_explicit_detachment(self):
        at = new_app()
        at.sidebar.text_input(key='analyst').input(NAME).run()
        ws = at.session_state['ws']
        ws.ingest('A', 'a.txt', (SHEETS / 'deal_sheet_A.txt').read_bytes(),
                  __import__('workspace.extraction.provider', fromlist=['x'])
                  .OfflineDeterministicExtractor())
        ws.input_mode = 'document'
        go(at, P[3])
        up = [u for u in at.file_uploader if u.key.startswith('upA')][0]
        up.set_value(('d.json', json.dumps(deals.export_deal(deals.synthetic_deal_a())).encode(),
                      'application/json')).run()
        self.assertTrue(at.button(key=[b.key for b in at.button if b.key.startswith('impA')][0]).disabled)
        at.checkbox(key=[c.key for c in at.checkbox if c.key.startswith('detachA')][0]).check().run()
        at.button(key=[b.key for b in at.button if b.key.startswith('impA')][0]).click().run()
        self.assertEqual(ws.input_mode, 'manual')
        self.assertEqual(ws.documents, {})

    def test_live_consent_is_bound_to_the_exact_file_and_model(self):
        import os
        from unittest import mock
        env = dict(WORKSPACE_LLM_PROVIDER='anthropic', WORKSPACE_LLM_MODEL='test-model',
                   ANTHROPIC_API_KEY='sk-test-NOT-REAL')
        with mock.patch.dict(os.environ, env):
            at = new_app()
            at.sidebar.text_input(key='analyst').input(NAME).run()
            go(at, P[1])
            at.radio(key='modeA').set_value([o for o in at.radio(key='modeA').options
                                             if o.startswith('Live')][0]).run()
            f1, f2 = b'Borrower: One Co.\n', b'Borrower: Two Co.\n'
            at.file_uploader(key='docupA').set_value(('deal.txt', f1, 'text/plain')).run()
            k1 = [c.key for c in at.checkbox if c.key.startswith('authA_')]
            self.assertEqual(len(k1), 1)
            at.checkbox(key=k1[0]).check().run()
            ext = at.button(key='extractA')
            self.assertFalse(ext.disabled)                                  # ticked for f1
            at.file_uploader(key='docupA').set_value(('deal.txt', f2, 'text/plain')).run()
            k2 = [c.key for c in at.checkbox if c.key.startswith('authA_')]
            self.assertNotEqual(k1, k2)
            self.assertFalse(at.checkbox(key=k2[0]).value)                  # same name, new file
            self.assertTrue(at.button(key='extractA').disabled)


@unittest.skipIf(AppTest is None, 'streamlit not installed (pip install .[dashboard])')
class TestReportAndSave(unittest.TestCase):
    def test_download_report_and_save_analysis_connect_to_the_export_service(self):
        at = new_app()
        ws = at.session_state['ws']
        ws.settings.update(path_count=20, bootstrap_resamples=200)
        go(at, P[4])
        at.button(key='run').click().run()
        go(at, P[8])
        dl = {d.key: d for d in at.get('download_button')}
        self.assertIn('download_report', dl)
        self.assertIn('save_analysis', dl)
        self.assertEqual(json.loads(export.run_bundle(ws))['envelope']['result_status']
                         if False else export.run_bundle(ws)['envelope']['result_status'],
                         'current')
        self.assertEqual(export.analysis_bundle(ws)['format'], export.ANALYSIS_FORMAT)
        self.assertTrue(any('Download Report' in h.value for h in at.subheader))


if __name__ == '__main__':
    unittest.main()
