"""PR #21 independent review, AASC-I-R03 / R04 (workspace services and headless page).

R03  a saved approved calibration and an unsaved on-screen draft are distinguished: the
     preview shown always matches the percentiles on screen; a draft is labelled UNSAVED DRAFT
     (never approved); the approved record is kept unchanged until a new approval with a new
     rationale.
R04  an import preview is bound to the exact file (SHA-256), mapping, target deal and working
     version; any change invalidates it; confirmation needs that preview's identifier and an
     acknowledgement of that preview's warnings; every warning is shown; merge is described as
     a new version (not a new original).
"""
import io
import unittest
from pathlib import Path

try:
    import openpyxl
except ImportError:
    openpyxl = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from credit_engine.aasc import AascError, examples, template
from credit_engine.aasc.schema import new_point
from workspace.aasc_state import AascWorkspace

ROOT = Path(__file__).resolve().parent.parent
P = dict(bear=0.1, base=0.5, bull=0.9)


def loaded():
    a = AascWorkspace()
    a.load_example('Ana')
    return a


def workbook_bytes(values=(0.04, 0.05, 0.06), empty_c=False):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Model'
    for i, v in enumerate(values):
        if not (empty_c and i == 1):
            ws.cell(row=5, column=2 + i, value=v)
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def mapping(**over):
    m = dict(driver_id='revenue_growth', scenario_id='bear', sheet='Model', start_cell='B5',
             orientation='row', periods=3, first_period_index=1, unit='decimal', currency=None)
    m.update(over)
    return m


class TestR03CalibrationDraft(unittest.TestCase):
    def test_draft_differing_from_the_saved_approval_is_shown_as_draft(self):
        a = loaded()
        a.anchors.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        v = a.calibration_view('revenue_growth', 1, P, 'one in ten')
        self.assertEqual((v['mode'], v['preview']['calibration']), ('saved_approved', 'approved'))
        draft = dict(P, bear=0.2)
        v = a.calibration_view('revenue_growth', 1, draft, 'one in ten')
        self.assertEqual(v['mode'], 'draft')
        self.assertTrue(v['draft_differs'])
        self.assertEqual(v['preview']['calibration'], 'draft')
        self.assertNotIn('Approved', v['preview']['label'])
        self.assertEqual([x['percentile'] for x in v['preview']['anchors']
                          if x['scenario'] == 'bear'], [0.2])                  # matches screen
        self.assertEqual(v['saved']['percentiles']['bear'], 0.1)
        self.assertEqual(v['saved_status'], 'approved')
        # a changed rationale alone is also an unsaved change
        v = a.calibration_view('revenue_growth', 1, P, 'different words')
        self.assertEqual(v['mode'], 'draft')
        self.assertEqual(a.anchors.status('revenue_growth', 1), 'approved')

    def test_stale_or_proposed_saved_records_are_never_shown_as_approved(self):
        a = loaded()
        a.anchors.set('revenue_growth', 1, P, 'Ana', 'why', 'approved')
        a.ledger.edit([dict(scenario_id='bull', driver_id='revenue_growth', period_index=1,
                            value=0.2)], 'Ana', 'n')
        v = a.calibration_view('revenue_growth', 1, P, 'why')
        self.assertEqual(v['saved_status'], 'stale')
        self.assertNotEqual(v['preview'].get('calibration'), 'approved')
        a.anchors.set('ebitda_margin', 1, P, 'Ana', '', 'proposed')
        v = a.calibration_view('ebitda_margin', 1, P, '')
        self.assertEqual(v['preview']['calibration'], 'illustrative')


class TestR04ImportBinding(unittest.TestCase):
    def setUp(self):
        if openpyxl is None:
            self.skipTest('openpyxl not installed')

    def test_mapping_change_invalidates_the_preview(self):
        a = loaded()
        a.open_workbook('m.xlsx', workbook_bytes())
        a.add_mapping(mapping())
        pv = a.preview_mapping(a.ledger.deal_id)
        self.assertEqual(pv['status'], 'ready', pv['problems'])
        a.add_mapping(mapping(scenario_id='bull'))
        self.assertIsNone(a.import_preview)
        with self.assertRaises(AascError):
            a.confirm_import('Ana', pv['preview_id'], True)
        pv2 = a.preview_mapping(a.ledger.deal_id)
        a.remove_last_mapping()
        self.assertIsNone(a.import_preview)
        with self.assertRaises(AascError):
            a.confirm_import('Ana', pv2['preview_id'], True)

    def test_stale_preview_is_refused_at_service_level(self):
        a = loaded()
        a.open_workbook('m.xlsx', workbook_bytes())
        a.add_mapping(mapping())
        pv = a.preview_mapping(a.ledger.deal_id)
        a.mapping_rows[0]['start_cell'] = 'C5'            # direct mutation, bypassing the UI
        with self.assertRaises(AascError) as e:
            a.confirm_import('Ana', pv['preview_id'], True)
        self.assertIn('stale', ' '.join(e.exception.problems))
        a.mapping_rows[0]['start_cell'] = 'B5'
        pv = a.preview_mapping(a.ledger.deal_id)
        a.ledger.edit([dict(scenario_id='base', driver_id='ebitda_margin', period_index=1,
                            value=0.31)], 'Ana', 'edit after preview')
        with self.assertRaises(AascError):                # working version moved on
            a.confirm_import('Ana', pv['preview_id'], True)
        pv = a.preview_mapping(a.ledger.deal_id)
        with self.assertRaises(AascError):
            a.confirm_import('Ana', 'not-this-preview', True)
        snap = a.confirm_import('Ana', pv['preview_id'], True)
        self.assertEqual(snap.kind, 'import_merge')
        self.assertIsNone(a.import_preview)

    def test_failed_workbook_open_clears_the_previous_workbook_and_preview(self):
        a = loaded()
        a.open_workbook('m.xlsx', workbook_bytes())
        a.add_mapping(mapping())
        a.preview_mapping(a.ledger.deal_id)
        with self.assertRaises(AascError):
            a.open_workbook('bad.xlsx', b'not a workbook')
        self.assertIsNone(a.workbook)
        self.assertIsNone(a.import_preview)
        a.open_workbook('m2.xlsx', workbook_bytes((0.1, 0.2, 0.3)))
        self.assertIsNone(a.import_preview)
        with self.assertRaises(AascError):
            a.confirm_import('Ana', 'anything', True)

    def test_warning_acknowledgement_is_bound_to_the_preview(self):
        a = loaded()
        a.open_workbook('m.xlsx', workbook_bytes(empty_c=True))
        a.add_mapping(mapping())
        pv = a.preview_mapping(a.ledger.deal_id)
        self.assertTrue(pv['warnings'])
        with self.assertRaises(AascError):
            a.confirm_import('Ana', pv['preview_id'], False)
        self.assertEqual(len(a.ledger.versions), 1)
        snap = a.confirm_import('Ana', pv['preview_id'], True)
        self.assertEqual(snap.point('bear', 'revenue_growth', 2)['status'], 'missing')

    def test_partial_merge_effect_and_period_label_conflicts_are_shown_before_confirming(self):
        a = loaded()
        a.open_workbook('m.xlsx', workbook_bytes())
        a.add_mapping(mapping())
        pv = a.preview_mapping(a.ledger.deal_id)
        self.assertEqual(pv['target_version'], 1)
        self.assertEqual(pv['merge_problems'], [])
        # the mapped points take the working forecast's period labels (Y1..Y3)
        self.assertEqual({p['period_label'] for p in pv['points']}, {'Y1', 'Y2', 'Y3'})
        eff = a.import_effect()
        self.assertEqual(eff['changed'] + eff['unchanged'], 3)
        # a template whose labels differ cannot be merged, only replace is possible
        pts = [new_point('base', 'revenue_growth', 1, 0.1, period_label='FY2027')]
        pvt = a.preview_template('t.csv', template.to_csv(pts, a.ledger.deal_id))
        self.assertEqual(pvt['status'], 'ready', pvt['problems'])
        self.assertTrue(pvt['merge_problems'])
        with self.assertRaises(AascError):
            a.confirm_import('Ana', pvt['preview_id'], True, mode='merge')
        snap = a.confirm_import('Ana', pvt['preview_id'], True, mode='replace')
        self.assertEqual(snap.kind, 'original_import')

    def test_template_preview_is_bound_to_the_file(self):
        a = loaded()
        d1 = template.to_csv(examples.synthetic_points(), a.ledger.deal_id)
        pv = a.preview_template('f.csv', d1)
        self.assertEqual(pv['file_sha256'], __import__('hashlib').sha256(
            d1 if isinstance(d1, bytes) else d1.encode()).hexdigest())
        a.discard_preview()
        with self.assertRaises(AascError):
            a.confirm_import('Ana', pv['preview_id'], True)


class TestR05WorkbookResourcePolicy(unittest.TestCase):
    def setUp(self):
        if openpyxl is None:
            self.skipTest('openpyxl not installed')

    @staticmethod
    def add_part(data, name, payload, compress=True):
        import zipfile
        zin = zipfile.ZipFile(io.BytesIO(data))
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
            for i in zin.infolist():
                z.writestr(i, zin.read(i.filename))
            z.writestr(name, payload, zipfile.ZIP_DEFLATED if compress else zipfile.ZIP_STORED)
        return out.getvalue()

    def test_high_compression_ratio_is_refused(self):
        from credit_engine.aasc import workbook as W
        bomb = self.add_part(workbook_bytes(), 'xl/bomb.xml', b'<x>' + b' ' * (3 * 1024 * 1024)
                             + b'</x>')
        with self.assertRaises(W.AascImportError) as e:
            W.Workbook(bomb, 'b.xlsx')
        self.assertIn('compression ratio', ' '.join(e.exception.problems))

    def test_doctype_beyond_the_first_16kb_is_found(self):
        from credit_engine.aasc import workbook as W
        late = self.add_part(workbook_bytes(), 'xl/late.xml',
                             b'<x>' + b'a' * 40000 + b'<!DOCTYPE y [<!ENTITY e "z">]></x>',
                             compress=False)
        with self.assertRaises(W.AascImportError):
            W.Workbook(late, 'l.xlsx')

    def test_requested_area_and_template_rows_are_bounded(self):
        from credit_engine.aasc import workbook as W
        wb = W.Workbook(workbook_bytes(), 'm.xlsx')
        pv = W.preview_mapping(wb, [mapping(), mapping(scenario_id='bull', start_cell='B9000',
                                                       orientation='column', periods=1),
                                    mapping(scenario_id='base', start_cell='ZZ5', periods=1)], 'D')
        self.assertEqual(pv['status'], 'blocked')
        self.assertIn('250,000', ' '.join(pv['problems']))
        old = W.MAX_TEMPLATE_ROWS
        try:
            W.MAX_TEMPLATE_ROWS = 3
            data = template.to_xlsx(examples.synthetic_points()[:10], 'D')
            self.assertEqual(template.parse_xlsx(data, 't.xlsx')['status'], 'blocked')
        finally:
            W.MAX_TEMPLATE_ROWS = old

    def test_template_rows_are_not_lost_when_the_declared_dimension_is_wrong(self):
        import re
        import zipfile
        pts = examples.synthetic_points()[:12]
        data = template.to_xlsx(pts, 'D')
        zin = zipfile.ZipFile(io.BytesIO(data))
        out = io.BytesIO()
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
            for i in zin.infolist():
                b = zin.read(i.filename)
                if i.filename.startswith('xl/worksheets/'):
                    b = re.sub(rb'<dimension ref="[^"]*"/>', b'<dimension ref="A1:L2"/>', b)
                z.writestr(i, b)
        r = template.parse_xlsx(out.getvalue(), 't.xlsx')
        self.assertEqual(r['status'], 'ready', r['problems'])
        self.assertEqual(len(r['points']), len(pts))

    def test_streaming_read_returns_the_same_cells(self):
        from credit_engine.aasc import workbook as W
        wb = W.Workbook(workbook_bytes(), 'm.xlsx')
        self.assertEqual([wb.cell('Model', r)[:2] for r in ('B5', 'C5', 'D5', 'E5')],
                         [(0.04, 'literal'), (0.05, 'literal'), (0.06, 'literal'),
                          (None, 'empty')])


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestPageReviewFlows(unittest.TestCase):
    def app(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=240)
        at.run()
        at.button(key='sidebar_aasc').click().run()
        at.text_input(key='analyst').set_value('Ana').run()
        at.button(key='aasc_example_0').click().run()
        self.assertFalse(at.exception)
        return at

    def test_r03_unsaved_percentile_change_is_not_displayed_as_approved(self):
        at = self.app()
        at.selectbox(key='aasc_s_c_driver').set_value('revenue_growth').run()
        at.selectbox(key='aasc_s_c_period').set_value(1).run()
        v = at.session_state['aasc_ver']
        at.text_area(key=f'aasc_why_revenue_growth_1_{v}').set_value('one in ten').run()
        at.button(key=f'aasc_save_approved_{v}').click().run()
        self.assertFalse(at.exception)
        a = at.session_state['ws'].aasc
        self.assertEqual(a.anchors.status('revenue_growth', 1), 'approved')
        self.assertTrue(any('Approved anchors' in s.value for s in at.success))
        v = at.session_state['aasc_ver']
        at.number_input(key=f'aasc_pct_bear_revenue_growth_1_{v}').set_value(0.2).run()
        self.assertFalse(at.exception)
        self.assertFalse(any('Approved anchors' in s.value for s in at.success))
        self.assertTrue(any('UNSAVED DRAFT' in w.value for w in at.warning))
        rec = a.anchors.get('revenue_growth', 1)
        self.assertEqual((rec['status'], rec['percentiles']['bear']), ('approved', 0.1))

    def test_r04_every_warning_is_listed_and_merge_is_described_as_a_new_version(self):
        at = self.app()
        a = at.session_state['ws'].aasc
        pts = [dict(p, value=None, status='missing') for p in examples.synthetic_points()
               if p['scenario_id'] == 'base']                     # > 40 warnings
        a.preview_template('base_missing.csv', template.to_csv(pts, a.ledger.deal_id))
        at.run()
        n = len(a.import_preview['warnings'])
        self.assertGreater(n, 40)
        self.assertTrue(any(f'All {n} warnings' in c.value for c in at.caption))
        self.assertTrue(any(len(df.value) == n for df in at.dataframe))
        text = ' '.join(c.value for c in at.caption) + ' '.join(
            r.value for r in at.radio if r.value) + ' '.join(str(o) for r in at.radio
                                                            for o in r.options)
        self.assertIn('merge: a new version of the working forecast', text.lower())
        self.assertNotIn('immutable original version', text.lower())


if __name__ == '__main__':
    unittest.main()
