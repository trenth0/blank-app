"""PR #21 independent re-review, AASC-I-R06 / R08 (workspace services and headless page).

R06  review / approval of the forecast grid is blocked while the displayed grid holds unsaved
     edits, and the service refuses an approval whose displayed values differ from the saved
     values of the current version (no approval of numbers the analyst did not see).
R08  import confirmation stays bound to the exact deal identifier shown: changing the deal
     input discards a first-import preview and a confirmation naming another deal is refused;
     opening a different workbook clears the mappings; the page always states which file the
     active preview or workbook comes from, also when the uploader has been cleared.
"""
import io
import unittest
from pathlib import Path

try:
    import pandas as pd
except ImportError:                     # core CI jobs have no dashboard extras
    pd = None
try:
    import openpyxl
except ImportError:
    openpyxl = None
try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from credit_engine.aasc import AascError, examples, template
from workspace.aasc_state import AascWorkspace

ROOT = Path(__file__).resolve().parent.parent


def loaded():
    a = AascWorkspace()
    a.load_example('Ana')
    return a


def shown(a, driver='revenue_growth'):
    return [r for r in a.ledger.table() if r['driver_id'] == driver]


def workbook_bytes(values=(0.04, 0.05, 0.06)):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Model'
    for i, v in enumerate(values):
        ws.cell(row=5, column=2 + i, value=v)
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def mapping(**over):
    m = dict(driver_id='revenue_growth', scenario_id='bear', sheet='Model', start_cell='B5',
             orientation='row', periods=3, first_period_index=1, unit='decimal', currency=None)
    m.update(over)
    return m


class TestR06ApprovalOfDisplayedValues(unittest.TestCase):
    def test_displayed_values_differing_from_saved_values_cannot_be_approved(self):
        a = loaded()
        rows = shown(a)
        rows[2] = dict(rows[2], bull=0.55)                # an unsaved grid edit on screen
        with self.assertRaises(AascError) as e:
            a.approve_displayed(rows, 'Ana', 'approved', version=1)
        self.assertIn('unsaved', ' '.join(e.exception.problems))
        self.assertEqual(a.ledger.approval_history(), [])  # atomic: nothing recorded

    def test_matching_displayed_values_of_the_current_version_are_approved(self):
        a = loaded()
        n = a.approve_displayed(shown(a), 'Ana', 'approved', version=1)
        self.assertGreater(n, 0)
        self.assertEqual({r['approval_status'] for r in shown(a) if r['period_index'] >= 1},
                         {'approved'})

    def test_an_older_displayed_version_cannot_be_approved(self):
        a = loaded()
        old = shown(a)
        a.ledger.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=3,
                            value=0.31)], 'Ana', 'v2')
        with self.assertRaises(AascError):
            a.approve_displayed(old, 'Ana', 'approved', version=1)

    @unittest.skipIf(pd is None or AppTest is None, 'dashboard extras not installed')
    def test_grid_control_logic_blocks_review_while_edits_are_pending(self):
        from workspace.ui import aasc_page as pg
        a = loaded()
        table = shown(a)
        df = pd.DataFrame([dict(Bear=r['bear'], Base=r['base'], Bull=r['bull']) for r in table])
        self.assertEqual(pg.grid_changes(table, df), [])
        self.assertEqual(pg.review_gate([], True), (True, None))
        df.loc[2, 'Bull'] = 0.55
        ch = pg.grid_changes(table, df)
        self.assertEqual(len(ch), 1)
        ok, why = pg.review_gate(ch, True)
        self.assertFalse(ok)
        self.assertIn('1 unsaved', why)
        self.assertFalse(pg.review_gate([], False)[0])                     # earlier version
        disp = pg.displayed_rows(table, df)
        self.assertEqual(disp[2]['bull'], 0.55)
        with self.assertRaises(AascError):
            a.approve_displayed(disp, 'Ana', 'approved', version=1)


class TestR08DealAndFileBinding(unittest.TestCase):
    def setUp(self):
        if openpyxl is None:
            self.skipTest('openpyxl not installed')

    def first_import(self, deal='D1'):
        a = AascWorkspace()
        a.open_workbook('m.xlsx', workbook_bytes())
        a.add_mapping(mapping())
        a.set_import_deal(deal)
        return a, a.preview_mapping(deal)

    def test_changing_the_deal_after_a_first_import_preview_discards_it(self):
        a, pv = self.first_import('D1')
        self.assertEqual(pv['status'], 'ready', pv['problems'])
        a.set_import_deal('D1')                                            # unchanged: kept
        self.assertIsNotNone(a.import_preview)
        a.set_import_deal('D2')
        self.assertIsNone(a.import_preview)
        self.assertIn('deal', a.preview_note)
        with self.assertRaises(AascError):
            a.confirm_import('Ana', pv['preview_id'], True, expected_deal='D1')
        self.assertIsNone(a.ledger)

    def test_confirmation_must_name_the_previewed_deal(self):
        a, pv = self.first_import('D1')
        with self.assertRaises(AascError) as e:
            a.confirm_import('Ana', pv['preview_id'], True, expected_deal='D2')
        self.assertIn('D1', ' '.join(e.exception.problems))
        with self.assertRaises(AascError):
            a.confirm_import('Ana', pv['preview_id'], True)                 # deal not stated
        snap = a.confirm_import('Ana', pv['preview_id'], True, expected_deal='D1')
        self.assertEqual((a.ledger.deal_id, snap.kind), ('D1', 'original_import'))

    def test_opening_a_different_workbook_clears_the_mappings(self):
        a, pv = self.first_import('D1')
        a.open_workbook('other.xlsx', workbook_bytes((0.1, 0.2, 0.3)))
        self.assertEqual(a.mapping_rows, [])
        self.assertIsNone(a.import_preview)
        pv2 = a.preview_mapping('D1')                                      # nothing mapped
        self.assertEqual(pv2['status'], 'blocked')
        self.assertIn('no rows', ' '.join(pv2['problems']))


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestR06Page(unittest.TestCase):
    """The data-editor grid is drawn on a canvas; here a pending edit is injected through the
    widget state (as the browser front end sends it) and the real page logic is exercised."""

    def app(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=240)
        at.run()
        at.button(key='sidebar_aasc').click().run()
        at.text_input(key='analyst').set_value('Ana').run()
        at.button(key='aasc_example_0').click().run()
        at.selectbox(key='aasc_s_driver_filter').set_value('revenue_growth').run()
        self.assertFalse(at.exception)
        return at

    def edit_grid(self, at, row=2, col='Bull', value=0.55):
        v = at.session_state['aasc_ver']
        at.session_state[f'aasc_grid_1_revenue_growth_{v}'] = dict(
            edited_rows={row: {col: value}}, added_rows=[], deleted_rows=[])
        at.run()
        self.assertFalse(at.exception)
        return v

    def test_pending_grid_edit_blocks_review_and_approval(self):
        at = self.app()
        v = self.edit_grid(at)
        self.assertTrue(any('1 UNSAVED grid edit' in w.value for w in at.warning))
        for b in ('approved', 'reviewed'):
            self.assertTrue(at.button(key=f'aasc_ap_{b}_{v}').disabled)
        self.assertTrue(any('Review and approval disabled' in c.value for c in at.caption))
        self.assertFalse(at.button(key=f'aasc_save_edits_{v}').disabled)
        self.assertEqual(at.session_state['ws'].aasc.ledger.approval_history(), [])

    def test_discarding_the_edit_re_enables_approval_of_the_saved_values(self):
        at = self.app()
        v = self.edit_grid(at)
        at.button(key=f'aasc_discard_edits_{v}').click().run()
        v = at.session_state['aasc_ver']
        self.assertFalse(any('UNSAVED grid edit' in w.value for w in at.warning))
        at.button(key=f'aasc_ap_approved_{v}').click().run()
        a = at.session_state['ws'].aasc
        ev = [e for e in a.ledger.approval_history()
              if (e['scenario_id'], e['driver_id'], e['period_index']) ==
              ('bull', 'revenue_growth', 1)]
        self.assertEqual([e['value'] for e in ev], [0.18])                 # the saved value

    def test_filter_change_never_approves_old_values_under_a_pending_edit(self):
        at = self.app()
        self.edit_grid(at)
        at.selectbox(key='aasc_s_driver_filter').set_value('ebitda_margin').run()
        v = at.session_state['aasc_ver']
        self.assertFalse(any('UNSAVED grid edit' in w.value for w in at.warning))
        at.button(key=f'aasc_ap_approved_{v}').click().run()           # ebitda rows as shown
        a = at.session_state['ws'].aasc
        self.assertEqual({e['driver_id'] for e in a.ledger.approval_history()}, {'ebitda_margin'})
        at.selectbox(key='aasc_s_driver_filter').set_value('revenue_growth').run()
        self.assertFalse(any(e['driver_id'] == 'revenue_growth'
                             for e in a.ledger.approval_history()))

    def test_earlier_version_cannot_be_reviewed(self):
        at = self.app()
        a = at.session_state['ws'].aasc
        a.ledger.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=3,
                            value=0.31)], 'Ana', 'v2')
        at.run()
        v = at.session_state['aasc_ver']
        at.selectbox(key=f'aasc_version_{v}').set_value(1).run()
        self.assertFalse(any(b.key == f'aasc_ap_approved_{v}' for b in at.button))


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestR08Page(unittest.TestCase):
    def app(self):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=240)
        at.run()
        at.button(key='sidebar_aasc').click().run()
        at.text_input(key='analyst').set_value('Ana').run()
        self.assertFalse(at.exception)
        return at

    def test_active_file_identity_is_shown_when_the_uploader_is_empty(self):
        at = self.app()
        at.button(key='aasc_example_0').click().run()
        a = at.session_state['ws'].aasc
        pv = a.preview_template('kept.csv', template.to_csv(examples.synthetic_points(),
                                                           a.ledger.deal_id))
        at.run()
        txt = ' '.join(x.value for x in at.info)
        self.assertIn('kept.csv', txt)
        self.assertIn(pv['file_sha256'][:16], txt)

    @unittest.skipIf(openpyxl is None, 'openpyxl not installed')
    def test_first_import_deal_change_in_the_page_discards_the_preview(self):
        at = self.app()
        a = at.session_state['ws'].aasc
        a.open_workbook('m.xlsx', workbook_bytes())
        a.add_mapping(mapping())
        at.run()
        v = at.session_state['aasc_ver'] if 'aasc_ver' in at.session_state else 0
        at.text_input(key=f'aasc_m_deal_{v}').set_value('D1').run()
        a.preview_mapping('D1')
        at.run()
        self.assertIsNotNone(a.import_preview)
        self.assertTrue(any('deal D1' in c.value for c in at.caption))       # target shown
        txt = ' '.join(x.value for x in at.info)
        self.assertIn('m.xlsx', txt)                                        # workbook identity
        at.text_input(key=f'aasc_m_deal_{v}').set_value('D2').run()
        self.assertFalse(at.exception)
        self.assertIsNone(a.import_preview)
        self.assertIsNone(a.ledger)


if __name__ == '__main__':
    unittest.main()
