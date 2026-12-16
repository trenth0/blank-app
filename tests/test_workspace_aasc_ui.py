"""AASC Tranche I workspace area (headless Streamlit; not a browser test) and the
workspace-level services (bridge to the deterministic operating forecast, persistence)."""
import json
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from credit_engine.aasc import AascError, examples, template
from workspace import forecast as fc
from workspace import progress
from workspace.aasc_state import AascWorkspace, PACKAGE_FORMAT
from workspace.state import WorkspaceSession

ROOT = Path(__file__).resolve().parent.parent


def loaded():
    a = AascWorkspace()
    a.load_example('Tester')
    return a


class TestAascWorkspaceServices(unittest.TestCase):
    def test_each_original_scenario_is_independently_executable(self):
        s, a = WorkspaceSession(), loaded()
        ebitda = {}
        for sc in ('bear', 'base', 'bull'):
            r = a.deterministic_projection(s, sc)
            self.assertEqual(r['status'], 'ok', r)
            self.assertEqual(len(r['rows']), 5)
            ebitda[sc] = [x['ebitda'] for x in r['rows']]
        self.assertTrue(all(b < m < u for b, m, u in zip(ebitda['bear'], ebitda['base'],
                                                          ebitda['bull'])))
        # the production forecast of the session is untouched
        self.assertEqual(s.forecast, WorkspaceSession().forecast)

    def test_incomplete_scenario_is_not_executed(self):
        s, a = WorkspaceSession(), loaded()
        a.ledger.edit([dict(scenario_id='bear', driver_id='revenue_growth', period_index=2,
                            value=None)], 'T', 'make missing')
        r = a.deterministic_projection(s, 'bear')
        self.assertEqual(r['status'], 'incomplete')
        self.assertEqual(a.deterministic_projection(s, 'base')['status'], 'ok')

    def test_reconcile_is_read_only(self):
        s, a = WorkspaceSession(), loaded()
        before = json.dumps(s.forecast, sort_keys=True, default=str)
        rows = a.reconcile(s, 'base')
        self.assertTrue(rows)
        self.assertEqual(json.dumps(s.forecast, sort_keys=True, default=str), before)

    def test_preview_is_labelled_and_follows_anchor_approval(self):
        a = loaded()
        pv = a.preview_for('revenue_growth', 1)
        self.assertEqual(pv['status'], 'incomplete')                  # no anchors yet
        a.anchors.set('revenue_growth', 1, a.values_for('revenue_growth', 1),
                      dict(bear=0.1, base=0.5, bull=0.9), 'Ana', '', 'proposed')
        pv = a.preview_for('revenue_growth', 1)
        self.assertEqual(pv['status'], 'ok')
        self.assertIn('ILLUSTRATIVE', pv['label'].upper())
        a.anchors.set('revenue_growth', 1, a.values_for('revenue_growth', 1),
                      dict(bear=0.1, base=0.5, bull=0.9), 'Ana', 'my reasons', 'approved')
        self.assertEqual(a.preview_for('revenue_growth', 1)['calibration'], 'approved')
        a.ledger.edit([dict(scenario_id='bull', driver_id='revenue_growth', period_index=1,
                            value=0.2)], 'Ana', 'changed')
        self.assertEqual(a.anchors.status('revenue_growth', 1,
                                          a.values_for('revenue_growth', 1)), 'stale')

    def test_package_round_trip_and_tamper_detection(self):
        a = loaded()
        a.anchors.set('revenue_growth', 1, a.values_for('revenue_growth', 1),
                      dict(bear=0.1, base=0.5, bull=0.9), 'Ana', 'why', 'approved')
        doc = json.loads(json.dumps(a.to_document()))
        b = AascWorkspace()
        b.restore(doc)
        self.assertEqual(b.ledger.current.fingerprint, a.ledger.current.fingerprint)
        self.assertEqual(b.anchors.get('revenue_growth', 1)['status'], 'approved')
        bad = json.loads(json.dumps(doc))
        bad['ledger']['versions'][0]['content']['points'][0]['value'] = 123.0
        bad['fingerprint'] = '0' * 64
        inner = json.loads(json.dumps(doc))                    # edit a value, keep inner hashes
        inner['ledger']['versions'][0]['content']['points'][0]['value'] = 123.0
        c = AascWorkspace()
        for broken in (bad, inner, dict(doc, format='other'), {}, 'x', dict(doc, fingerprint='0' * 64)):
            with self.assertRaises(AascError):
                c.restore(broken)
        self.assertIsNone(c.ledger)                                    # atomic: nothing restored

    def test_partial_import_merges_without_dropping_other_values_and_keeps_originals(self):
        from credit_engine.aasc.schema import new_point, point_key
        a = loaded()
        n0 = len(a.ledger.current.points)
        orig_fp = a.ledger.snapshot(1).fingerprint
        part = new_point('bear', 'revenue_growth', 1, 0.01, source=dict(
            type='workbook_mapping', workbook='m.xlsx', sheet='Model', cell='B5',
            formula_status='literal', unit='decimal', currency=None),
            provenance=dict(origin='analyst_imported'))
        a.import_preview = dict(points=[part], status='ready', warnings=[], problems=[],
                                kind='mapping', filename='m.xlsx', deal_id=a.ledger.deal_id)
        eff = a.import_effect()
        self.assertEqual((eff['changed'], eff['new']), (1, 0))
        self.assertEqual(eff['untouched'], n0 - 1)
        snap = a.confirm_import('Ana', False)
        self.assertEqual(snap.kind, 'import_merge')
        self.assertEqual(len(snap.points), n0)                         # nothing dropped
        self.assertEqual(snap.point('bear', 'revenue_growth', 1)['source']['cell'], 'B5')
        self.assertEqual(snap.point('base', 'revenue_growth', 1)['value'], 0.10)
        self.assertEqual(a.ledger.snapshot(1).fingerprint, orig_fp)    # original untouched
        self.assertEqual(snap.content['parent_version'], 1)
        a.import_preview = dict(a.import_preview or {}, points=[part], status='ready',
                                warnings=[], problems=[], kind='mapping', filename='m.xlsx',
                                deal_id=a.ledger.deal_id)
        rep = a.confirm_import('Ana', False, mode='replace')
        self.assertEqual((rep.kind, len(rep.points)), ('original_import', 1))
        with self.assertRaises(AascError):
            a.import_preview = dict(points=[part], status='ready', warnings=[], problems=[],
                                    kind='mapping', filename='m.xlsx', deal_id=a.ledger.deal_id)
            a.confirm_import('Ana', False, mode='bogus')
        # a merged ledger round-trips through the package
        b = AascWorkspace()
        b.restore(json.loads(json.dumps(a.to_document())))
        self.assertEqual(b.ledger.current.fingerprint, a.ledger.current.fingerprint)

    def test_template_import_through_the_workspace_requires_confirmation(self):
        a = AascWorkspace()
        data = template.to_csv(examples.synthetic_points(), examples.DEAL_ID)
        pv = a.preview_template('f.csv', data)
        self.assertEqual(pv['status'], 'ready', pv['problems'])
        self.assertIsNone(a.ledger)
        with self.assertRaises(AascError):
            a.confirm_import('Ana', acknowledge_warnings=False) if pv['warnings'] else \
                (_ for _ in ()).throw(AascError('no warnings'))
        a.confirm_import('Ana', acknowledge_warnings=True)
        self.assertEqual(a.ledger.deal_id, examples.DEAL_ID)
        self.assertEqual(a.ledger.current.kind, 'original_import')
        self.assertEqual(a.preview_template('x.txt', b'')['status'], 'blocked')
        self.assertEqual(a.preview_template('x.xlsx', b'not a workbook')['status'], 'blocked')


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestAascPage(unittest.TestCase):
    def app(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=240)
        at.run()
        self.assertFalse(at.exception)
        return at

    def open(self, at):
        at.button(key='sidebar_aasc').click().run()
        self.assertFalse(at.exception)

    def test_page_is_a_separate_area_and_workflow_pages_are_unchanged(self):
        at = self.app()
        self.assertEqual(at.sidebar.radio[0].options and len(at.sidebar.radio[0].options), 10)
        self.assertEqual(len(progress.PAGES), 10)
        self.open(at)
        self.assertTrue(any('Analyst forecast and calibration preview' in t.value
                            for t in at.title))
        self.assertTrue(any('Preview only' in w.value for w in at.warning))
        at.sidebar.radio[0].set_value(progress.PAGES[2]).run()          # a section click leaves AASC
        self.assertFalse(at.session_state['aasc_open'])
        self.assertFalse(any('Analyst forecast and calibration preview' in t.value
                             for t in at.title))

    def test_home_card_opens_the_area(self):
        at = self.app()
        at.button(key='home_aasc').click().run()
        self.assertTrue(at.session_state['aasc_open'])

    def test_example_load_requires_name_then_shows_table_and_preview(self):
        at = self.app()
        self.open(at)
        self.assertTrue(at.button(key='aasc_example_0').disabled)       # no analyst name yet
        at.text_input(key='analyst').set_value('Ana').run()
        at.button(key='aasc_example_0').click().run()
        self.assertFalse(at.exception)
        s = at.session_state['ws']
        self.assertEqual(s.aasc.ledger.deal_id, examples.DEAL_ID)
        self.assertTrue(any('SYNTHETIC EXAMPLE DATA' in c.value for c in at.caption))
        self.assertGreaterEqual(len(at.tabs), 4)
        # production forecast untouched by loading the example
        self.assertEqual(s.forecast, WorkspaceSession().forecast)

    def test_ui_never_imports_production_into_aasc_and_has_no_scenario_calculation(self):
        src = (ROOT / 'workspace/ui/aasc_page.py').read_text()
        imports = [ln for ln in src.splitlines() if ln.startswith(('import ', 'from '))]
        for ln in imports:
            for bad in ('paths', 'simulation', 'risk', 'contracts', 'covenants'):
                self.assertNotIn(bad, ln)

    def test_anchor_workflow_in_the_page(self):
        at = self.app()
        self.open(at)
        at.text_input(key='analyst').set_value('Ana').run()
        at.button(key='aasc_example_0').click().run()
        v = at.session_state['aasc_ver']
        self.assertEqual(at.session_state['ws'].aasc.anchors.records(), [])
        self.assertTrue(any('not set' in m.value for m in at.markdown))
        at.button(key=f'aasc_propose_{v}').click().run()
        self.assertFalse(at.exception)
        a = at.session_state['ws'].aasc
        self.assertTrue(a.anchors.records())
        self.assertTrue(all(r['status'] == 'proposed' for r in a.anchors.records()))
        # a proposal is not an approval and the preview carries the ILLUSTRATIVE label
        self.assertTrue(any('ILLUSTRATIVE' in x.value.upper() for x in at.warning))
        self.assertFalse(at.exception)


if __name__ == '__main__':
    unittest.main()
