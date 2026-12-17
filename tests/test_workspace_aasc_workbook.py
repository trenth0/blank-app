"""AASC-02: Excel template and explicit workbook mapping (needs openpyxl, as the workspace)."""
import io
import re
import unittest
import zipfile

try:
    import openpyxl
except ImportError:                                   # core CI jobs have no dashboard extras
    openpyxl = None

from credit_engine.aasc import AascError, ForecastLedger, examples, template as T, workbook as W
from credit_engine.aasc.schema import point_key


def book(fn):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Model'
    fn(wb, ws)
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def with_cached(data, sheet_xml_path, cells):
    """Inject cached <v> values for formula cells (a file saved by Excel has them)."""
    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
        for i in zin.infolist():
            b = zin.read(i.filename)
            if i.filename == sheet_xml_path:
                s = b.decode()
                for ref, val in cells.items():
                    s, n = re.subn(rf'(<c r="{ref}"[^>]*>)(<f>[^<]*</f>)<v\s*/>|(<c r="{ref}"[^>]*>)(<f>[^<]*</f>)<v></v>',
                                   lambda m: (m.group(1) or m.group(3)) + (m.group(2) or m.group(4)) + f'<v>{val}</v>', s)
                    assert n == 1, (ref, s[:400])
                b = s.encode()
            zout.writestr(i, b)
    return out.getvalue()


def rewrite(data, fn):
    zin = zipfile.ZipFile(io.BytesIO(data))
    out = io.BytesIO()
    with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as zout:
        for i in zin.infolist():
            zout.writestr(i, zin.read(i.filename))
        fn(zout)
    return out.getvalue()


def mapping(**over):
    m = dict(driver_id='revenue_growth', scenario_id='base', sheet='Model', start_cell='B5',
             orientation='row', periods=3, first_period_index=1, unit='decimal', currency=None)
    m.update(over)
    return m


def basic(wb, ws):
    ws['A5'] = 'Revenue growth'
    for i, v in enumerate((0.10, 0.11, 0.09)):
        ws.cell(row=5, column=2 + i, value=v)
        ws.cell(row=5, column=2 + i).number_format = '0.0%'
    ws['A6'] = 'Opex'
    for i, v in enumerate((2.0, 2.1, 2.2)):
        ws.cell(row=6, column=2 + i, value=v)


@unittest.skipIf(openpyxl is None, 'openpyxl not installed')
class TestXlsxTemplate(unittest.TestCase):
    def test_round_trip_and_source_cell_references(self):
        pts = examples.synthetic_points()
        data = T.to_xlsx(pts, examples.DEAL_ID)
        r = T.parse_xlsx(data, 'tmpl.xlsx')
        self.assertEqual(r['status'], 'ready', r['problems'])
        a = {point_key(p): p for p in pts}
        b = {point_key(p): p for p in r['points']}
        self.assertEqual(set(a), set(b))
        for k in a:
            self.assertEqual((a[k]['value'], a[k]['status'], a[k]['unit'], a[k]['currency']),
                             (b[k]['value'], b[k]['status'], b[k]['unit'], b[k]['currency']), k)
        s = r['points'][0]['source']
        self.assertEqual((s['type'], s['workbook'], s['sheet']), ('template_xlsx', 'tmpl.xlsx', 'Forecast'))
        self.assertRegex(s['cell'], r'^I\d+$')
        self.assertEqual(len(s['workbook_sha256']), 64)

    def test_blank_xlsx_template_is_missing_not_zero(self):
        r = T.parse_xlsx(T.to_xlsx(T.blank_points('D', 2), 'D'), 'blank.xlsx')
        self.assertEqual(r['status'], 'ready')
        self.assertTrue(all(p['value'] is None and p['status'] == 'missing' for p in r['points']))

    def test_formula_text_and_error_cells_in_the_template(self):
        data = T.to_xlsx([__import__('credit_engine.aasc.schema', fromlist=['x']).new_point(
            'base', 'revenue_growth', 1, 0.1)], 'D')
        wb = openpyxl.load_workbook(io.BytesIO(data))
        ws = wb['Forecast']
        ws['I2'] = '10%'
        bio = io.BytesIO(); wb.save(bio)
        r = T.parse_xlsx(bio.getvalue(), 't.xlsx')
        self.assertEqual(r['status'], 'blocked')
        self.assertIn('never parsed', ' '.join(r['problems']))
        ws['I2'] = '=1+1'
        bio = io.BytesIO(); wb.save(bio)
        r = T.parse_xlsx(bio.getvalue(), 't.xlsx')
        self.assertEqual(r['status'], 'ready')
        self.assertEqual(r['points'][0]['status'], 'missing')            # no cached value
        self.assertEqual(r['points'][0]['source']['formula_status'], 'formula_no_cached_value')
        self.assertIn('MISSING, not zero', ' '.join(r['warnings']))

    def test_wrong_sheet_or_header(self):
        data = book(basic)
        self.assertIn('not found', ' '.join(T.parse_xlsx(data, 'x.xlsx')['problems']))


@unittest.skipIf(openpyxl is None, 'openpyxl not installed')
class TestMapping(unittest.TestCase):
    def preview(self, data, rows, deal='D'):
        wb = W.Workbook(data, 'underwriting.xlsx')
        return wb, W.preview_mapping(wb, rows, deal)

    def test_literal_cells_keep_workbook_sheet_cell_provenance(self):
        wb, pv = self.preview(book(basic), [mapping(), mapping(driver_id='other_operating_cash_costs',
                                                               start_cell='B6', unit='usd_m', currency='USD')])
        self.assertEqual(pv['status'], 'ready', pv['problems'])
        self.assertEqual(len(pv['points']), 6)
        p = next(p for p in pv['points'] if (p['driver_id'], p['period_index']) == ('revenue_growth', 2))
        self.assertEqual((p['value'], p['source']['workbook'], p['source']['sheet'], p['source']['cell'],
                          p['source']['formula_status']), (0.11, 'underwriting.xlsx', 'Model', 'C5', 'literal'))
        self.assertEqual(p['provenance']['origin'], 'analyst_imported')
        self.assertEqual(len(p['source']['workbook_sha256']), 64)
        self.assertTrue(all(c['status'] == 'literal' for c in pv['cells']))

    def test_column_orientation_and_period_mapping(self):
        def f(wb, ws):
            for i, v in enumerate((0.1, 0.2, 0.3)):
                ws.cell(row=2 + i, column=3, value=v)
        _, pv = self.preview(book(f), [mapping(start_cell='C2', orientation='column', first_period_index=2)])
        self.assertEqual([(p['period_index'], p['source']['cell']) for p in pv['points']],
                         [(2, 'C2'), (3, 'C3'), (4, 'C4')])

    def test_empty_cell_is_missing_with_warning_and_never_zero(self):
        def f(wb, ws):
            ws['B5'] = 0.1
            ws['D5'] = 0.0                                              # real zero
        _, pv = self.preview(book(f), [mapping()])
        by = {p['period_index']: p for p in pv['points']}
        self.assertEqual((by[1]['status'], by[2]['status'], by[2]['value']), ('present', 'missing', None))
        self.assertEqual((by[3]['status'], by[3]['value']), ('present', 0.0))
        self.assertTrue(any('empty cell' in w for w in pv['warnings']))

    def test_formula_without_cached_value_is_flagged_potentially_stale(self):
        def f(wb, ws):
            ws['B5'] = '=1+1'
            ws['C5'] = '=B5*2'
            ws['D5'] = '=C5*2'
        _, pv = self.preview(book(f), [mapping()])
        self.assertEqual(pv['status'], 'ready')
        self.assertTrue(all(p['status'] == 'missing' for p in pv['points']))
        w = ' '.join(pv['warnings'])
        self.assertIn('no cached result', w)
        self.assertIn('never calculated', w)
        self.assertEqual({c['status'] for c in pv['cells']}, {'formula_no_cached_value'})

    def test_cached_formula_result_is_labelled_as_cached_not_calculated(self):
        def f(wb, ws):
            ws['B5'] = '=0.05*2'
            ws['C5'] = 0.11
            ws['D5'] = 0.09
        data = with_cached(book(f), 'xl/worksheets/sheet1.xml', {'B5': 0.1})
        _, pv = self.preview(data, [mapping()])
        p = next(p for p in pv['points'] if p['period_index'] == 1)
        self.assertEqual((p['value'], p['source']['formula_status'], p['source']['cached_value']),
                         (0.1, 'formula_cached', 0.1))
        self.assertIn('CACHED value', ' '.join(pv['warnings']))

    def test_error_and_text_cells_block_the_import(self):
        def f(wb, ws):
            ws['B5'] = '#DIV/0!'
            ws['C5'] = '10%'
            ws['D5'] = 0.09
        _, pv = self.preview(book(f), [mapping()])
        self.assertEqual(pv['status'], 'blocked')
        t = ' '.join(pv['problems'])
        self.assertIn('error value', t)
        self.assertIn('never parsed or converted', t)
        self.assertEqual([p['period_index'] for p in pv['points']], [3])

    def test_unit_currency_confirmation_and_duplicate_mappings(self):
        data = book(basic)
        _, pv = self.preview(data, [mapping(unit='usd_m')])
        self.assertEqual(pv['status'], 'blocked')
        self.assertIn('no unit conversion', ' '.join(pv['problems']))
        _, pv = self.preview(data, [mapping(currency='USD')])
        self.assertIn('no currency conversion', ' '.join(pv['problems']))
        _, pv = self.preview(data, [mapping(), mapping(start_cell='B6')])
        self.assertIn('already mapped', ' '.join(pv['problems']))
        for bad in (mapping(start_cell='ZZZZ1'), mapping(periods=0), mapping(periods=500),
                    mapping(scenario_id='stress'), mapping(driver_id='nope'),
                    mapping(orientation='diagonal'), mapping(sheet='Nowhere')):
            _, pv = self.preview(data, [bad])
            self.assertEqual(pv['status'], 'blocked', bad)
        _, pv = self.preview(data, [])
        self.assertEqual(pv['status'], 'blocked')

    def test_ambiguous_labels_and_overlapping_ranges_warn(self):
        _, pv = self.preview(book(basic), [mapping(label_cell='A6')])      # 'Opex' label on growth row
        self.assertIn('may mean', ' '.join(pv['warnings']))
        _, pv = self.preview(book(basic), [mapping(label_cell='A5')])
        self.assertNotIn('label', ' '.join(pv['warnings']))
        _, pv = self.preview(book(basic), [mapping(), mapping(scenario_id='bear')])
        self.assertIn('ambiguous mapping', ' '.join(pv['warnings']))

    def test_hidden_sheet_and_decimal_magnitude_warnings(self):
        def f(wb, ws):
            ws['B5'] = 18.0
            ws['C5'] = 0.1
            ws['D5'] = 0.1
            wb.create_sheet('Hidden').sheet_state = 'hidden'
        _, pv = self.preview(book(f), [mapping()])
        self.assertIn('large for a decimal fraction', ' '.join(pv['warnings']))
        def g(wb, ws):
            h = wb.create_sheet('Hid')
            h['B5'] = 0.1
            h.sheet_state = 'hidden'
        _, pv = self.preview(book(g), [mapping(sheet='Hid', periods=1)])
        self.assertIn('hidden worksheet', ' '.join(pv['warnings']))

    def test_confirmation_needs_acknowledged_warnings_and_creates_an_immutable_original(self):
        def f(wb, ws):
            ws['B5'] = 0.1
        _, pv = self.preview(book(f), [mapping()])
        led = ForecastLedger('D')
        with self.assertRaises(AascError):
            W.confirm_import(led, pv, 'Ana')                      # warnings (empty cells) unacknowledged
        snap = W.confirm_import(led, pv, 'Ana', acknowledge_warnings=True)
        self.assertEqual(snap.kind, 'original_import')
        self.assertEqual(led.current.points[0]['source']['workbook'], 'underwriting.xlsx')
        _, blocked = self.preview(book(basic), [mapping(unit='usd_m')])
        with self.assertRaises(AascError):
            W.confirm_import(ForecastLedger('D'), blocked, 'Ana', True)


@unittest.skipIf(openpyxl is None, 'openpyxl not installed')
class TestUnsupportedAndUnsafeContent(unittest.TestCase):
    def test_macro_workbooks_are_refused(self):
        data = rewrite(book(basic), lambda z: z.writestr('xl/vbaProject.bin', b'\x00macro'))
        with self.assertRaises(W.AascImportError):
            W.Workbook(data, 'm.xlsx')
        with self.assertRaises(W.AascImportError):
            W.Workbook(book(basic), 'm.xlsm')
        with self.assertRaises(W.AascImportError):
            W.Workbook(book(basic), 'old.xls')

    def test_external_links_are_flagged_not_followed(self):
        data = rewrite(book(basic), lambda z: z.writestr('xl/externalLinks/externalLink1.xml', '<externalLink/>'))
        wb = W.Workbook(data, 'x.xlsx')
        self.assertTrue(wb.flags['external_links'])
        pv = W.preview_mapping(wb, [mapping()], 'D')
        self.assertIn('external links', ' '.join(pv['warnings']))

    def test_external_reference_formula_is_flagged(self):
        def f(wb, ws):
            ws['B5'] = "='[other.xlsx]Sheet1'!A1"
        data = with_cached(book(f), 'xl/worksheets/sheet1.xml', {'B5': 0.1})
        pv = W.preview_mapping(W.Workbook(data, 'x.xlsx'), [mapping(periods=1)], 'D')
        self.assertIn('references another workbook', ' '.join(pv['warnings']))

    def test_doctype_entities_corrupt_and_oversized_files_are_refused(self):
        evil = rewrite(book(basic), lambda z: z.writestr('xl/evil.xml', '<!DOCTYPE x [<!ENTITY a "b">]><x/>'))
        with self.assertRaises(W.AascImportError):
            W.Workbook(evil, 'x.xlsx')
        for data in (b'not a zip', b'PK\x03\x04garbage'):
            with self.assertRaises(W.AascImportError):
                W.Workbook(data, 'x.xlsx')
        with self.assertRaises(W.AascImportError):
            W.Workbook(b'0' * (W.MAX_BYTES + 1), 'x.xlsx')
        old = W.MAX_UNCOMPRESSED
        try:
            W.MAX_UNCOMPRESSED = 100
            with self.assertRaises(W.AascImportError):
                W.Workbook(book(basic), 'x.xlsx')
        finally:
            W.MAX_UNCOMPRESSED = old
        zipslip = rewrite(book(basic), lambda z: z.writestr('../evil.txt', 'x'))
        with self.assertRaises(W.AascImportError):
            W.Workbook(zipslip, 'x.xlsx')

    def test_non_xlsx_zip_is_refused(self):
        bio = io.BytesIO()
        with zipfile.ZipFile(bio, 'w') as z:
            z.writestr('a.txt', 'x')
        with self.assertRaises(W.AascImportError):
            W.Workbook(bio.getvalue(), 'x.xlsx')

    def test_unsupported_capabilities_are_documented(self):
        doc = W.__doc__
        for w in ('macros', 'external links', 'arbitrary formulas', 'unit or currency conversion',
                  'quarterly-to-annual', 'never parsed'):
            self.assertIn(w, doc.replace('\n', ' ').replace('  ', ' ') if False else doc.replace('\n', ' '))


if __name__ == '__main__':
    unittest.main()
