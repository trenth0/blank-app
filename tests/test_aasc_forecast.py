"""AASC-01: forecast schema, multi-period handling, versions, approvals, scenarios."""
import copy
import json
import unittest

from credit_engine.aasc import (AascError, ForecastLedger, ForecastSnapshot, driver_ids,
                                validate_points, point_warnings)
from credit_engine.aasc import examples, scenarios
from credit_engine.aasc.drivers import DRIVERS, resolve_name
from credit_engine.aasc.schema import new_point


def ledger():
    led = ForecastLedger(examples.DEAL_ID)
    led.import_original(examples.synthetic_points(), 'analyst', 'example',
                        kind='synthetic_example')
    return led


class TestSchema(unittest.TestCase):
    def test_example_is_valid_multi_period_and_labelled_synthetic(self):
        pts = examples.synthetic_points()
        self.assertEqual(validate_points(pts, examples.DEAL_ID), [])
        self.assertEqual({p['scenario_id'] for p in pts}, {'bear', 'base', 'bull'})
        self.assertEqual(sorted({p['period_index'] for p in pts}), [-1, 0, 1, 2, 3, 4, 5])
        self.assertTrue(all(p['source']['type'] == 'synthetic_example' for p in pts))
        self.assertIn('synthetic', examples.BORROWER.lower())
        self.assertNotIn('clearwater', json.dumps(pts).lower())

    def test_canonical_drivers_equal_the_production_workspace_fields(self):
        from workspace import forecast as fc
        self.assertEqual(set(driver_ids('canonical')), {k for k, _, _ in fc.YEAR_FIELDS})
        units = {k: u for k, _, u in fc.YEAR_FIELDS}
        for k in driver_ids('canonical'):
            self.assertEqual(DRIVERS[k]['unit'] == 'decimal', units[k] == 'decimal')
            self.assertEqual(DRIVERS[k]['engine_key'], k)

    def test_extension_and_derived_drivers_are_not_production_mapped(self):
        for k in driver_ids('extension'):
            self.assertFalse(DRIVERS[k]['production_mapped'])
        for k in driver_ids('derived'):
            self.assertEqual(DRIVERS[k]['classification'], 'derived')
            self.assertTrue(DRIVERS[k]['derived_from'])

    def test_missing_is_not_zero(self):
        z = new_point('base', 'revenue_growth', 1, 0.0)
        m = new_point('base', 'revenue_growth', 2, None)
        self.assertEqual((z['status'], z['value']), ('present', 0.0))
        self.assertEqual((m['status'], m['value']), ('missing', None))
        self.assertEqual(validate_points([z, m], 'D'), [])
        bad = dict(m, value=0.0)
        self.assertTrue(any('missing value must have no number' in p
                            for p in validate_points([bad], 'D')))
        bad = dict(z, status='present', value=None)
        self.assertTrue(any('missing is not zero' in p for p in validate_points([bad], 'D')))
        ex = [p for p in examples.synthetic_points()
              if p['driver_id'] == 'growth_capex_reduction_pct']
        self.assertTrue(ex and all(p['status'] == 'present' and p['value'] == 0.0 for p in ex))

    def test_non_numbers_are_refused(self):
        for v in (float('nan'), float('inf'), '0.1', True):
            p = dict(new_point('base', 'revenue_growth', 1, 0.1), value=v, status='present')
            self.assertTrue(validate_points([p], 'D'), repr(v))

    def test_units_currency_frequency_are_checked_never_converted(self):
        p = new_point('base', 'revenue_growth', 1, 0.1)
        self.assertTrue(any('unit' in x for x in validate_points([dict(p, unit='usd_m')], 'D')))
        m = new_point('base', 'other_operating_cash_costs', 1, 2.0)
        self.assertTrue(any('currency' in x for x in validate_points([dict(m, currency='EUR')], 'D')))
        self.assertTrue(any('currency' in x for x in validate_points([dict(m, currency=None)], 'D')))
        q = dict(p, frequency='quarterly')
        self.assertTrue(any('no frequency conversion' in x for x in validate_points([q], 'D')))
        self.assertTrue(any('classification' in x for x in
                            validate_points([dict(p, classification='derived')], 'D')))

    def test_out_of_range_values_are_refused_not_clipped(self):
        self.assertTrue(validate_points([new_point('base', 'customer_retention', 1, 1.2)], 'D'))
        self.assertTrue(validate_points([new_point('base', 'revenue_growth', 1, -1.5)], 'D'))
        self.assertTrue(validate_points([new_point('base', 'ebitda_margin', 1, 1.5)], 'D'))
        self.assertEqual(validate_points([new_point('base', 'ebitda_margin', 1, -0.3)], 'D'), [])

    def test_duplicates_and_unknowns_and_period_rules(self):
        p = new_point('base', 'revenue_growth', 1, 0.1)
        self.assertTrue(any('duplicate' in x for x in validate_points([p, dict(p, value=0.2)], 'D')))
        self.assertTrue(validate_points([dict(p, scenario_id='stress')], 'D'))
        self.assertTrue(validate_points([dict(p, driver_id='nope')], 'D'))
        self.assertTrue(validate_points([dict(p, period_index=0)], 'D'))          # projected needs >=1
        self.assertTrue(validate_points([dict(p, period_index=1.5)], 'D'))
        h = dict(p, period_index=0, horizon='historical')
        self.assertEqual(validate_points([h], 'D'), [])
        self.assertTrue(validate_points([p], ''))                                  # deal id
        self.assertTrue(validate_points([dict(p, extra=1)], 'D'))

    def test_workbook_source_needs_cell_reference(self):
        p = new_point('base', 'revenue_growth', 1, 0.1,
                      source=dict(type='workbook_mapping', workbook='w.xlsx'))
        self.assertTrue(any('workbook, worksheet and cell' in x for x in validate_points([p], 'D')))

    def test_warnings_percent_typed_as_number_gaps_and_coverage(self):
        pts = [new_point('base', 'revenue_growth', 1, 18.0), new_point('base', 'revenue_growth', 3, 0.1)]
        w = ' '.join(point_warnings(pts))
        self.assertIn('percentage was not entered as a number', w)
        self.assertIn('gaps are not interpolated', w)
        self.assertIn('no bear scenario values', w)

    def test_alias_resolution_is_explicit(self):
        self.assertEqual(resolve_name('Revenue growth')[0], 'ok')
        self.assertEqual(resolve_name('CapEx')[0], 'ambiguous')
        self.assertEqual(resolve_name('opex')[0], 'ambiguous_alias')
        self.assertEqual(resolve_name('whatever')[0], 'unknown')


class TestAdverseDirection(unittest.TestCase):
    def test_bear_may_be_numerically_higher_than_base(self):
        led = ledger()
        rows = {(r['driver_id'], r['period_index']): r for r in led.table()}
        for k in ('other_operating_cash_costs', 'reference_rate',
                  'working_capital_pct_incremental_revenue'):
            r = rows[(k, 1)]
            self.assertGreater(r['bear'], r['base'], k)             # adverse is HIGHER
            self.assertEqual(DRIVERS[k]['adverse_direction'], 'higher')
        r = rows[('revenue_growth', 1)]
        self.assertLess(r['bear'], r['base'])
        self.assertEqual(validate_points(led.current.points, examples.DEAL_ID), [])


class TestVersions(unittest.TestCase):
    def test_original_snapshot_is_immutable_and_preserved_across_edits(self):
        led = ledger()
        orig = led.snapshot(1)
        fp = orig.fingerprint
        c = orig.content
        c['points'][0]['value'] = 999.0                          # a copy, not the snapshot
        orig.points[0]['value'] = 999.0
        self.assertEqual(orig.fingerprint, fp)
        self.assertTrue(orig.verify())
        with self.assertRaises(AttributeError):
            orig._text = 'x'
        v2 = led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                            value=0.12)], 'analyst', 'raise base growth')
        self.assertEqual(v2.version, 2)
        self.assertEqual(led.snapshot(1).fingerprint, fp)            # original untouched
        self.assertEqual(led.snapshot(1).point('base', 'revenue_growth', 1)['value'], 0.10)
        self.assertEqual(led.snapshot(2).point('base', 'revenue_growth', 1)['value'], 0.12)
        self.assertEqual(led.snapshot(2).content['parent_version'], 1)

    def test_edited_imported_point_keeps_original_source_and_value(self):
        led = ledger()
        led.edit([dict(scenario_id='bear', driver_id='ebitda_margin', period_index=2,
                       value=0.18)], 'analyst', 'harsher bear margin')
        p = led.current.point('bear', 'ebitda_margin', 2)
        self.assertEqual(p['source']['type'], 'manual_edit')
        self.assertEqual(p['source']['imported_value'], 0.20)
        self.assertEqual(p['source']['original_source']['type'], 'synthetic_example')
        self.assertEqual(p['provenance']['origin'], 'analyst_edited')
        untouched = led.current.point('bear', 'ebitda_margin', 3)
        self.assertEqual(untouched['source']['type'], 'synthetic_example')   # distinct

    def test_edit_validation_and_no_op(self):
        led = ledger()
        with self.assertRaises(AascError):
            led.edit([dict(scenario_id='base', driver_id='customer_retention', period_index=1,
                           value=1.4)], 'a', 'out of range')
        self.assertEqual(len(led.versions), 1)
        with self.assertRaises(AascError):
            led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                           value=0.10)], 'a')                    # identical
        with self.assertRaises(AascError):
            led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                           value=0.2)], '')                      # analyst name required

    def test_editing_a_value_to_missing_is_explicit_and_not_zero(self):
        led = ledger()
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=2,
                       value=None)], 'a', 'withdrawn')
        p = led.current.point('base', 'revenue_growth', 2)
        self.assertEqual((p['status'], p['value']), ('missing', None))

    def test_manual_entry_new_point_and_distinction(self):
        led = ForecastLedger('D')
        pts = [new_point(s, 'revenue_growth', 1, v) for s, v in
               (('bear', -0.05), ('base', 0.1), ('bull', 0.18))]
        led.enter_manual(pts, 'a', 'manual')
        self.assertEqual(led.current.kind, 'manual_entry')
        self.assertEqual({r['source']['base'] for r in [led.table()[0]]}, {'manual'})
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=2, value=0.09)],
                 'a', 'add y2')
        self.assertEqual(led.current.point('base', 'revenue_growth', 2)['source']['type'], 'manual')

    def test_diff_between_versions(self):
        led = ledger()
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1, value=0.12),
                  dict(scenario_id='bull', driver_id='revenue_growth', period_index=1, value=0.2)],
                 'a', 'n')
        d = led.diff(1, 2)
        self.assertEqual(len(d), 2)
        self.assertEqual({(x['scenario_id'], x['a'], x['b']) for x in d},
                         {('base', 0.10, 0.12), ('bull', 0.18, 0.2)})

    def test_unknown_version_and_empty_ledger(self):
        with self.assertRaises(AascError):
            ForecastLedger('D').snapshot()
        with self.assertRaises(AascError):
            ledger().snapshot(9)

    def test_deterministic_fingerprint(self):
        a, b = ledger(), ledger()
        self.assertEqual(a.snapshot(1).fingerprint, b.snapshot(1).fingerprint)
        self.assertEqual(a.to_document()['fingerprint'], b.to_document()['fingerprint'])


class TestApprovals(unittest.TestCase):
    def test_approval_is_bound_to_the_value_and_goes_stale_on_change(self):
        led = ledger()
        p = led.current.point('base', 'revenue_growth', 1)
        self.assertEqual(led.approval_status(p), 'unreviewed')
        led.approve('base', 'revenue_growth', 1, 'Ana')
        self.assertEqual(led.approval_status(led.current.point('base', 'revenue_growth', 1)),
                         'approved')
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1, value=0.12)],
                 'a', 'n')
        self.assertEqual(led.approval_status(led.current.point('base', 'revenue_growth', 1)), 'stale')
        # history: version 1 still shows the approval it had (the version must be named)
        self.assertEqual(led.approval_status(led.snapshot(1).point('base', 'revenue_growth', 1),
                                             version=1), 'approved')
        led.approve('base', 'revenue_growth', 1, 'Ana')
        self.assertEqual(led.approval_status(led.current.point('base', 'revenue_growth', 1)),
                         'approved')

    def test_missing_cannot_be_approved_and_name_required(self):
        led = ledger()
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=2, value=None)],
                 'a', 'n')
        with self.assertRaises(AascError):
            led.approve('base', 'revenue_growth', 2, 'Ana')
        with self.assertRaises(AascError):
            led.approve('base', 'revenue_growth', 1, ' ')
        with self.assertRaises(AascError):
            led.approve('base', 'revenue_growth', 1, 'Ana', status='certified')

    def test_table_aggregates_approval_status(self):
        led = ledger()
        led.approve('bear', 'ebitda_margin', 1, 'Ana')
        row = next(r for r in led.table() if (r['driver_id'], r['period_index']) == ('ebitda_margin', 1))
        self.assertEqual(row['approval_status'], 'partial')
        led.approve('base', 'ebitda_margin', 1, 'Ana')
        led.approve('bull', 'ebitda_margin', 1, 'Ana')
        row = next(r for r in led.table() if (r['driver_id'], r['period_index']) == ('ebitda_margin', 1))
        self.assertEqual(row['approval_status'], 'approved')


class TestPersistence(unittest.TestCase):
    def test_round_trip_and_tamper_detection(self):
        led = ledger()
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1, value=0.12)],
                 'a', 'n')
        led.approve('bull', 'revenue_growth', 1, 'Ana')
        doc = json.loads(json.dumps(led.to_document()))
        back = ForecastLedger.from_document(doc)
        self.assertEqual(back.to_document()['fingerprint'], led.to_document()['fingerprint'])
        self.assertEqual([s.fingerprint for s in back.versions], [s.fingerprint for s in led.versions])
        t = copy.deepcopy(doc)
        t['versions'][0]['content']['points'][0]['value'] = 0.99
        with self.assertRaises(AascError):
            ForecastLedger.from_document(t)
        t = copy.deepcopy(doc)
        t['approval_events'][0]['by'] = ''
        with self.assertRaises(AascError):
            ForecastLedger.from_document(t)                 # fingerprint also changes
        for mut in (lambda d: d.__setitem__('format', 'x'), lambda d: d.pop('versions'),
                    lambda d: d.__setitem__('approval_events', {}),
                    lambda d: d.__setitem__('format', 'AASC-FORECAST-LEDGER-1')):
            t = copy.deepcopy(doc)
            mut(t)
            with self.assertRaises(AascError):
                ForecastLedger.from_document(t)


class TestScenarios(unittest.TestCase):
    def test_each_scenario_is_independently_inspectable_and_complete(self):
        led = ledger()
        for s in ('bear', 'base', 'bull'):
            years, missing = scenarios.operating_years(led.snapshot(1), s)
            self.assertEqual(missing, [])
            self.assertEqual(len(years), 5)
            self.assertEqual(set(years[0]), set(driver_ids('canonical')))
        b, c = (scenarios.operating_years(led.snapshot(1), x)[0][0]['revenue_growth']
                for x in ('bear', 'bull'))
        self.assertLess(b, c)

    def test_incomplete_scenario_is_refused_with_the_missing_list(self):
        led = ledger()
        led.edit([dict(scenario_id='bear', driver_id='reference_rate', period_index=3, value=None)],
                 'a', 'n')
        years, missing = scenarios.operating_years(led.current, 'bear')
        self.assertIsNone(years)
        self.assertEqual(missing, ['reference_rate period 3'])
        self.assertIsNotNone(scenarios.operating_years(led.current, 'base')[0])     # others intact

    def test_reconcile_reports_without_modifying(self):
        led = ledger()
        years, _ = scenarios.operating_years(led.snapshot(1), 'base')
        rows = copy.deepcopy(years)
        rows[1]['ebitda_margin'] += 0.01
        before = led.snapshot(1).fingerprint
        rec = scenarios.reconcile_operating(led.snapshot(1), 'base', rows)
        bad = [r for r in rec if r['status'] != 'equal']
        self.assertEqual([(r['driver_id'], r['period_index']) for r in bad], [('ebitda_margin', 2)])
        self.assertAlmostEqual(bad[0]['difference'], -0.01)
        self.assertEqual(led.snapshot(1).fingerprint, before)
        self.assertEqual(rows[1]['ebitda_margin'], years[1]['ebitda_margin'] + 0.01)
        short = scenarios.reconcile_operating(led.snapshot(1), 'base', rows[:3])
        self.assertTrue(any(r['status'] == 'missing_in_workspace' for r in short))


if __name__ == '__main__':
    unittest.main()
