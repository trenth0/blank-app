"""AASC-02: the standardized CSV template (round trip, strict parsing, provenance)."""
import csv
import io
import unittest

from credit_engine.aasc import ForecastLedger, examples, template as T
from credit_engine.aasc.schema import new_point, point_key


def keyed(points):
    return {point_key(p): p for p in points}


class TestCsvRoundTrip(unittest.TestCase):
    def test_example_round_trips_exactly(self):
        pts = examples.synthetic_points()
        text = T.to_csv(pts, examples.DEAL_ID)
        r = T.parse_csv(text, 'example.csv')
        self.assertEqual(r['status'], 'ready', r['problems'])
        self.assertEqual(r['deal_id'], examples.DEAL_ID)
        a, b = keyed(pts), keyed(r['points'])
        self.assertEqual(set(a), set(b))
        for k in a:
            for f in ('value', 'status', 'unit', 'currency', 'frequency', 'horizon',
                      'classification', 'period_label', 'commentary'):
                self.assertEqual(a[k][f], b[k][f], (k, f))
        # second pass is byte-identical (stable representation)
        self.assertEqual(T.to_csv(r['points'], examples.DEAL_ID), text)

    def test_zero_and_missing_survive_and_stay_distinct(self):
        pts = [new_point('base', 'revenue_growth', 1, 0.0), new_point('base', 'revenue_growth', 2, None),
               new_point('bear', 'revenue_growth', 1, -0.0)]
        r = T.parse_csv(T.to_csv(pts, 'D'))
        k = keyed(r['points'])
        self.assertEqual((k[('base', 'revenue_growth', 1)]['status'], k[('base', 'revenue_growth', 1)]['value']),
                         ('present', 0.0))
        self.assertEqual((k[('base', 'revenue_growth', 2)]['status'], k[('base', 'revenue_growth', 2)]['value']),
                         ('missing', None))
        self.assertTrue(any('MISSING, not zero' in w for w in r['warnings']))

    def test_source_row_provenance_and_import_into_ledger(self):
        text = T.to_csv(examples.synthetic_points()[:6], 'D1')
        r = T.parse_csv(text, 'my_forecast.csv')
        p = r['points'][0]
        self.assertEqual(p['source']['type'], 'template_csv')
        self.assertEqual(p['source']['workbook'], 'my_forecast.csv')
        self.assertTrue(p['source']['cell'].startswith('row '))
        self.assertEqual(p['provenance']['origin'], 'analyst_imported')
        led = ForecastLedger('D1')
        led.import_original(r['points'], 'Ana', 'csv')
        self.assertEqual(led.current.kind, 'original_import')

    def test_comment_formula_injection_guard_round_trips(self):
        p = new_point('base', 'revenue_growth', 1, 0.1, commentary='=HYPERLINK("x")')
        text = T.to_csv([p], 'D')
        self.assertIn("'=HYPERLINK", text)
        self.assertEqual(T.parse_csv(text)['points'][0]['commentary'], '=HYPERLINK("x")')
        q = new_point('base', 'revenue_growth', 1, 0.1, commentary="it's fine")
        self.assertEqual(T.parse_csv(T.to_csv([q], 'D'))['points'][0]['commentary'], "it's fine")

    def test_blank_template_is_all_missing(self):
        pts = T.blank_points('D', periods=3)
        self.assertTrue(all(p['status'] == 'missing' for p in pts))
        r = T.parse_csv(T.to_csv(pts, 'D'))
        self.assertEqual(r['status'], 'ready')
        self.assertTrue(all(p['value'] is None for p in r['points']))


class TestCsvStrictness(unittest.TestCase):
    def rows(self, **over):
        base = dict(schema=T.TEMPLATE_SCHEMA, deal_id='D', scenario_id='base', driver_id='revenue_growth',
                    period_index='1', period_label='Y1', frequency='annual', horizon='projected',
                    value='0.1', unit='decimal', currency='', commentary='')
        base.update(over)
        buf = io.StringIO()
        w = csv.writer(buf, lineterminator='\n')
        w.writerow(T.COLUMNS)
        w.writerow([base[c] for c in T.COLUMNS])
        return buf.getvalue()

    def test_text_percent_and_separators_are_refused_never_converted(self):
        for v in ('10%', '1,000', '$5', 'n/a', 'nan', 'inf', 'abc', '1 000'):
            r = T.parse_csv(self.rows(value=v))
            self.assertEqual(r['status'], 'blocked', v)
            self.assertEqual(r['points'], [])
        self.assertEqual(T.parse_csv(self.rows(value='-0.05'))['status'], 'ready')
        self.assertEqual(T.parse_csv(self.rows(value='1e-3'))['status'], 'ready')

    def test_unit_currency_frequency_mismatch_refused(self):
        self.assertEqual(T.parse_csv(self.rows(unit='usd_m'))['status'], 'blocked')
        self.assertEqual(T.parse_csv(self.rows(unit='percent'))['status'], 'blocked')
        self.assertEqual(T.parse_csv(self.rows(currency='USD'))['status'], 'blocked')
        m = self.rows(driver_id='other_operating_cash_costs', unit='usd_m', currency='EUR', value='2')
        self.assertEqual(T.parse_csv(m)['status'], 'blocked')
        self.assertEqual(T.parse_csv(self.rows(frequency='quarterly'))['status'], 'blocked')
        self.assertEqual(T.parse_csv(self.rows(horizon='forecast'))['status'], 'blocked')

    def test_unknown_and_ambiguous_drivers_scenarios_periods(self):
        r = T.parse_csv(self.rows(driver_id='capex'))
        self.assertIn('ambiguous', ' '.join(r['problems']))
        self.assertEqual(T.parse_csv(self.rows(driver_id='Revenue growth'))['status'], 'blocked')
        self.assertEqual(T.parse_csv(self.rows(driver_id='zzz'))['status'], 'blocked')
        self.assertEqual(T.parse_csv(self.rows(scenario_id='stress'))['status'], 'blocked')
        self.assertEqual(T.parse_csv(self.rows(period_index='1.5'))['status'], 'blocked')
        self.assertEqual(T.parse_csv(self.rows(period_index='0'))['status'], 'blocked')

    def test_structure_errors(self):
        self.assertEqual(T.parse_csv('')['status'], 'blocked')
        self.assertEqual(T.parse_csv('a,b\n1,2\n')['status'], 'blocked')
        self.assertEqual(T.parse_csv(self.rows(schema='OTHER'))['status'], 'blocked')
        short = ','.join(T.COLUMNS) + '\nx,y\n'
        self.assertEqual(T.parse_csv(short)['status'], 'blocked')
        self.assertEqual(T.parse_csv(b'\xff\xfe\x00')['status'], 'blocked')
        dup = self.rows() + self.rows().split('\n')[1] + '\n'
        self.assertIn('duplicate', ' '.join(T.parse_csv(dup)['problems']))
        two = self.rows() + self.rows(deal_id='E').split('\n')[1] + '\n'
        self.assertIn('several deal identifiers', ' '.join(T.parse_csv(two)['problems']))
        self.assertEqual(T.parse_csv(self.rows(), deal_id='OTHER')['status'], 'blocked')

    def test_size_limits(self):
        old = T.MAX_ROWS
        try:
            T.MAX_ROWS = 2
            text = T.to_csv(examples.synthetic_points()[:5], 'D')
            self.assertEqual(T.parse_csv(text)['status'], 'blocked')
        finally:
            T.MAX_ROWS = old
        self.assertEqual(T.parse_csv('x' * (T.MAX_CSV_BYTES + 1))['status'], 'blocked')


if __name__ == '__main__':
    unittest.main()
