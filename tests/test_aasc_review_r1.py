"""PR #21 independent review, AASC-I-R01 / R02 / R05 (pure logic; runs in every CI job).

Each test reproduces a reported failure of head bfaa22c and pins the corrected behaviour:

R01  approvals and probability anchors are bound to the approved point's full context
     (source, period label, commentary, provenance) and to the forecast version lineage; they
     carry forward only through versions in which the point is unchanged; they never
     resurrect after a material change (A -> B -> A, re-import, replacement); history is
     append-only; historical versions show the approvals as they were then; records returned
     are defensive copies; restore validates every binding.
R02  one period index has one label (and one label one index) across all scenarios and
     drivers; absent, missing and present are distinguished; a row is 'approved' only when all
     three scenarios are present and approved.
R05  raw input is validated before coercion and before merging; malformed, duplicate and
     orphaned approval / anchor records are refused on restore, atomically.
"""
import copy
import json
import unittest

from credit_engine.aasc import AascError, AnchorLedger, ForecastLedger, examples
from credit_engine.aasc import calibration as cal
from credit_engine.aasc.schema import new_point, validate_points

P = dict(bear=0.1, base=0.5, bull=0.9)
KEY = ('base', 'revenue_growth', 1)


def ledger():
    led = ForecastLedger(examples.DEAL_ID)
    led.import_original(examples.synthetic_points(), 'Ana', 'example', kind='synthetic_example')
    return led


def wb_point(value, workbook='a.xlsx', cell='B5', scenario='base', driver='revenue_growth',
             period=1, label=None):
    return new_point(scenario, driver, period, value, period_label=label, source=dict(
        type='workbook_mapping', workbook=workbook, sheet='Model', cell=cell,
        formula_status='literal', workbook_sha256=('a' if workbook == 'a.xlsx' else 'b') * 64),
        provenance=dict(origin='analyst_imported', note='mapping'))


def state(led, version=None, key=KEY):
    snap = led.snapshot(version)
    return led.approval_status(snap.point(*key), version=snap.version)


class TestR01ApprovalIdentity(unittest.TestCase):
    def test_same_value_reimport_from_a_different_source_is_not_approved(self):
        led = ledger()
        led.import_merge([wb_point(0.10, 'a.xlsx', 'B5')], 'Ana', 'first workbook')
        led.approve(*KEY, 'Ana')
        self.assertEqual(state(led), 'approved')
        led.import_merge([wb_point(0.10, 'b.xlsx', 'C9')], 'Ana', 'other workbook, same number')
        self.assertEqual(led.current.point(*KEY)['value'], 0.10)
        self.assertEqual(state(led), 'stale')

    def test_new_original_with_identical_values_starts_unreviewed(self):
        led = ledger()
        led.approve_all('Ana')
        self.assertEqual(state(led), 'approved')
        led.import_original(examples.synthetic_points(), 'Ana', 'replacement',
                            kind='synthetic_example')
        self.assertEqual(led.current.points, led.snapshot(1).points)        # identical content
        self.assertEqual(state(led), 'unreviewed')                          # no resurrection
        self.assertEqual(state(led, 1), 'approved')                         # history intact

    def test_label_or_commentary_change_needs_a_new_review(self):
        led = ledger()
        led.approve(*KEY, 'Ana')
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                       value=0.10, commentary='now with a caveat')], 'Ana', 'comment')
        self.assertEqual(state(led), 'stale')

    def test_a_to_b_to_a_does_not_resurrect_the_approval(self):
        led = ledger()
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                       value=0.11)], 'Ana', 'same note')
        led.approve(*KEY, 'Ana')                                            # approved at v2 (0.11)
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                       value=0.12)], 'Ana', 'same note')
        self.assertEqual(state(led), 'stale')
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                       value=0.11)], 'Ana', 'same note')
        # v4's point is byte-identical to v2's, but it passed through a different value
        self.assertEqual(led.snapshot(4).point(*KEY), led.snapshot(2).point(*KEY))
        self.assertEqual(state(led), 'stale')

    def test_unrelated_edit_carries_unaffected_approvals_forward_by_policy(self):
        led = ledger()
        led.approve(*KEY, 'Ana')
        led.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=3,
                       value=0.31)], 'Ana', 'unrelated')
        self.assertEqual(state(led), 'approved')
        rec = led.approval_record(led.current.point(*KEY))
        self.assertEqual((rec['version'], rec['by']), (1, 'Ana'))          # where it was made

    def test_historical_versions_show_approvals_as_they_were(self):
        led = ledger()
        led.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=3,
                       value=0.31)], 'Ana', 'v2')
        led.approve(*KEY, 'Ana')                                            # made at v2
        self.assertEqual(state(led, 2), 'approved')
        self.assertEqual(state(led, 1), 'unreviewed')                       # not approved then
        row1 = next(r for r in led.table(1) if (r['driver_id'], r['period_index']) ==
                    ('revenue_growth', 1))
        self.assertEqual(row1['approval']['base'], 'unreviewed')
        with self.assertRaises(AascError):                                  # no back-dating
            led.approve('bear', 'revenue_growth', 1, 'Ana', version=1)

    def test_withdrawal_and_history_are_append_only(self):
        led = ledger()
        led.approve(*KEY, 'Ana', status='reviewed')
        led.approve(*KEY, 'Ben')
        led.withdraw_approval(*KEY, 'Ana')
        self.assertEqual(state(led), 'unreviewed')
        h = led.approval_history()
        self.assertEqual([e['action'] for e in h], ['reviewed', 'approved', 'withdrawn'])
        self.assertEqual([e['seq'] for e in h], [1, 2, 3])
        with self.assertRaises(AascError):
            led.withdraw_approval(*KEY, ' ')

    def test_records_are_defensive_copies(self):
        led = ledger()
        led.approve(*KEY, 'Ana')
        rec = led.approval_record(led.current.point(*KEY))
        rec['status'] = 'approved'
        rec['value'] = 99.0
        rec['by'] = 'Mallory'
        led.approval_history()[0]['by'] = 'Mallory'
        self.assertEqual(led.approval_record(led.current.point(*KEY))['by'], 'Ana')
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                       value=0.2)], 'Ana', 'x')
        self.assertEqual(state(led), 'stale')

    def test_point_from_another_version_is_not_judged_against_the_current_one(self):
        led = ledger()
        led.edit([dict(scenario_id='base', driver_id='revenue_growth', period_index=1,
                       value=0.2)], 'Ana', 'x')
        with self.assertRaises(AascError):
            led.approval_status(led.snapshot(1).point(*KEY))                # current is v2

    def test_approval_round_trip_and_tampered_bindings(self):
        led = ledger()
        led.approve(*KEY, 'Ana')
        led.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=3,
                       value=0.31)], 'Ana', 'v2')
        led.approve('bull', 'ebitda_margin', 3, 'Ben')
        doc = json.loads(json.dumps(led.to_document()))
        back = ForecastLedger.from_document(doc)
        self.assertEqual(state(back), 'approved')
        self.assertEqual(back.approval_history(), led.approval_history())

        def refingerprint(d):
            from credit_engine.aasc.canonical import fingerprint
            body = {k: d[k] for k in ('format', 'deal_id', 'versions', 'approval_events')}
            d['fingerprint'] = fingerprint(body)
            return d

        bad = []
        d = copy.deepcopy(doc); d['approval_events'][0]['version'] = 9; bad.append(d)        # orphan
        d = copy.deepcopy(doc); d['approval_events'][0]['point_fingerprint'] = 'f' * 64; bad.append(d)
        d = copy.deepcopy(doc); d['approval_events'][1]['seq'] = 1; bad.append(d)           # duplicate
        d = copy.deepcopy(doc); d['approval_events'][0]['driver_id'] = 'nope'; bad.append(d)
        d = copy.deepcopy(doc); d['approval_events'][0]['by'] = ''; bad.append(d)
        d = copy.deepcopy(doc); d['approval_events'].reverse()                               # out of order
        bad.append(d)
        d = copy.deepcopy(doc); d['approval_events'][1]['version'] = 1                      # point not at v1
        bad.append(d)
        d = copy.deepcopy(doc); d['approval_events'][0]['extra'] = 1; bad.append(d)
        for d in bad:
            with self.assertRaises(AascError):
                ForecastLedger.from_document(refingerprint(d))


class TestR01AnchorIdentity(unittest.TestCase):
    def test_anchor_values_come_from_the_forecast_not_from_the_caller(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'why', 'approved')
        rec = a.get('revenue_growth', 1)
        self.assertEqual(rec['bound_values'], {s: led.current.point(s, 'revenue_growth', 1)['value']
                                               for s in ('bear', 'base', 'bull')})
        self.assertEqual(rec['version'], 1)
        self.assertEqual(a.status('revenue_growth', 1), 'approved')

    def test_anchor_goes_stale_on_source_change_with_equal_values(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'why', 'approved')
        led.import_merge([wb_point(0.10, 'b.xlsx', 'C9')], 'Ana', 'same number, new source')
        self.assertEqual(a.status('revenue_growth', 1), 'stale')

    def test_anchor_does_not_resurrect_after_a_to_b_to_a_or_replacement(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'why', 'approved')
        for v in (0.2, led.current.point('bull', 'revenue_growth', 1)['value']):
            led.edit([dict(scenario_id='bull', driver_id='revenue_growth', period_index=1,
                           value=v)], 'Ana', 'n')
        self.assertEqual(a.status('revenue_growth', 1), 'stale')
        led.import_original(examples.synthetic_points(), 'Ana', 'again', kind='synthetic_example')
        self.assertEqual(a.status('revenue_growth', 1), 'not_set')
        self.assertEqual(a.status('revenue_growth', 1, version=1), 'approved')

    def test_unrelated_edit_keeps_the_anchor_and_history_is_reconstructed(self):
        led = ledger()
        a = AnchorLedger(led)
        led.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=3,
                       value=0.31)], 'Ana', 'v2')
        a.set('revenue_growth', 1, P, 'Ana', 'why', 'approved')            # at v2
        led.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=4,
                       value=0.31)], 'Ana', 'v3')
        self.assertEqual(a.status('revenue_growth', 1), 'approved')
        self.assertEqual(a.status('revenue_growth', 1, version=1), 'not_set')
        self.assertEqual(a.records(version=1), [])

    def test_changed_approved_assumption_needs_a_new_rationale_and_keeps_history(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'why', 'approved')
        with self.assertRaises(AascError):
            a.set('revenue_growth', 1, dict(bear=0.2, base=0.5, bull=0.9), 'Ana', 'why',
                  'approved')
        a.set('revenue_growth', 1, dict(bear=0.2, base=0.5, bull=0.9), 'Ana', 'milder bear',
              'approved')
        h = a.history()
        self.assertEqual([e['percentiles']['bear'] for e in h], [0.1, 0.2])
        a.remove('revenue_growth', 1, 'Ana')
        self.assertEqual(a.status('revenue_growth', 1), 'not_set')
        self.assertEqual(len(a.history()), 3)

    def test_anchor_records_are_defensive_copies(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'why', 'approved')
        r = a.get('revenue_growth', 1)
        r['percentiles']['bear'] = 0.4
        r['status'] = 'approved'
        a.history()[0]['rationale'] = 'x'
        self.assertEqual(a.get('revenue_growth', 1)['percentiles']['bear'], 0.1)
        self.assertEqual(a.history()[0]['rationale'], 'why')

    def test_anchor_restore_validates_bindings_and_rejects_duplicates(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'why', 'approved')
        a.set('ebitda_margin', 2, P, 'Ana', 'why', 'proposed')
        doc = json.loads(json.dumps(a.to_document()))
        b = AnchorLedger.from_document(doc, led)
        self.assertEqual(b.history(), a.history())
        bad = []
        d = copy.deepcopy(doc); d['events'][1]['seq'] = 1; bad.append(d)                 # duplicate
        d = copy.deepcopy(doc); d['events'][0]['version'] = 5; bad.append(d)             # orphan
        d = copy.deepcopy(doc); d['events'][0]['bound_values']['bull'] = 0.5; bad.append(d)
        d = copy.deepcopy(doc); d['events'][0]['point_fingerprints']['base'] = '0' * 64; bad.append(d)
        d = copy.deepcopy(doc); d['events'][0]['rationale'] = ''; bad.append(d)          # approved, no why
        d = copy.deepcopy(doc); d['events'][0]['percentiles']['bear'] = 0.6; bad.append(d)
        d = copy.deepcopy(doc); d['events'].append(copy.deepcopy(d['events'][0])); bad.append(d)
        d = copy.deepcopy(doc); d['events'][0]['action'] = 'certified'; bad.append(d)
        for d in bad:
            with self.assertRaises(AascError):
                AnchorLedger.from_document(d, led)
        other = ForecastLedger('OTHER')
        other.enter_manual([new_point('base', 'revenue_growth', 1, 0.1)], 'Ana')
        with self.assertRaises(AascError):
            AnchorLedger.from_document(doc, other)


class TestR02PeriodIdentity(unittest.TestCase):
    def test_conflicting_labels_for_one_period_index_are_refused(self):
        pts = [new_point('base', 'revenue_growth', 1, 0.1, period_label='FY2027'),
               new_point('bear', 'revenue_growth', 1, 0.0, period_label='FY2026')]
        probs = ' '.join(validate_points(pts, 'D'))
        self.assertIn('period 1', probs)
        self.assertIn('FY2026', probs)
        pts = [new_point('base', 'revenue_growth', 1, 0.1, period_label='FY2027'),
               new_point('base', 'ebitda_margin', 1, 0.3, period_label='FY2028')]
        self.assertTrue(validate_points(pts, 'D'))                          # across drivers
        pts = [new_point('base', 'revenue_growth', 1, 0.1, period_label='FY2027'),
               new_point('base', 'revenue_growth', 2, 0.1, period_label='FY2027')]
        self.assertTrue(validate_points(pts, 'D'))                          # one label, two years

    def test_merge_with_a_conflicting_label_is_refused_and_restore_checks_it(self):
        led = ledger()
        with self.assertRaises(AascError) as e:
            led.import_merge([wb_point(0.1, label='FY2027')], 'Ana', 'labelled differently')
        self.assertIn('Y1', ' '.join(e.exception.problems))
        self.assertEqual(len(led.versions), 1)
        doc = led.to_document()
        doc['versions'][0]['content']['points'][0]['period_label'] = 'ZZ'
        with self.assertRaises(AascError):
            ForecastLedger.from_document(doc)

    def test_absent_missing_and_present_are_distinct_and_approval_is_complete_only_with_all(self):
        led = ForecastLedger('D')
        led.enter_manual([new_point('base', 'revenue_growth', 1, 0.1),
                          new_point('bear', 'revenue_growth', 1, None)], 'Ana')
        led.approve('base', 'revenue_growth', 1, 'Ana')
        row = led.table()[0]
        self.assertEqual(row['presence'], dict(bear='missing', base='present', bull='absent'))
        self.assertEqual(row['approval'], dict(bear='missing', base='approved', bull='absent'))
        self.assertEqual(row['approval_status'], 'incomplete')
        led2 = ForecastLedger('D')
        led2.enter_manual([new_point('base', 'revenue_growth', 1, 0.1)], 'Ana')
        led2.approve('base', 'revenue_growth', 1, 'Ana')
        self.assertEqual(led2.table()[0]['approval_status'], 'incomplete')    # single scenario
        led2.import_merge([new_point(s, 'revenue_growth', 1, v, source=dict(
            type='template_csv'), provenance=dict(origin='analyst_imported'))
            for s, v in (('bear', 0.0), ('bull', 0.2))], 'Ana', 'add bear and bull')
        self.assertEqual(led2.table()[0]['approval_status'], 'partial')
        for s in ('bear', 'bull'):
            led2.approve(s, 'revenue_growth', 1, 'Ana')
        self.assertEqual(led2.table()[0]['approval_status'], 'approved')
        back = ForecastLedger.from_document(json.loads(json.dumps(led2.to_document())))
        self.assertEqual(back.table()[0]['approval_status'], 'approved')

    def test_operating_years_use_the_consistent_period_identity(self):
        from credit_engine.aasc import scenarios
        led = ledger()
        years, missing = scenarios.operating_years(led.current, 'base')
        self.assertEqual(len(years), 5)
        self.assertEqual(missing, [])


class TestR05UntrustedInput(unittest.TestCase):
    def test_values_are_validated_before_coercion(self):
        for bad in (True, '0.1', 'abc', float('nan'), float('inf'), [0.1]):
            with self.assertRaises(AascError, msg=repr(bad)):
                new_point('base', 'revenue_growth', 1, bad)
        for bad in ('1', 1.0, True, None):
            with self.assertRaises(AascError, msg=repr(bad)):
                new_point('base', 'revenue_growth', bad, 0.1)

    def test_edit_rejects_malformed_changes_before_applying_any(self):
        led = ledger()
        good = dict(scenario_id='base', driver_id='revenue_growth', period_index=1, value=0.2)
        for bad in (dict(good, value=True), dict(good, value='0.2'), dict(good, period_index='1'),
                    dict(good, scenario_id='stress'), dict(good, extra=1),
                    dict(good, commentary=3), {'value': 0.2}, 'x'):
            with self.assertRaises(AascError, msg=repr(bad)):
                led.edit([good, bad], 'Ana', 'n')
        self.assertEqual(len(led.versions), 1)

    def test_merge_input_is_validated_before_duplicates_collapse(self):
        led = ledger()
        with self.assertRaises(AascError) as e:
            led.import_merge([wb_point(0.10), wb_point(0.12)], 'Ana', 'dup')
        self.assertIn('duplicate', ' '.join(e.exception.problems))
        bad = wb_point(0.1)
        bad['value'] = True
        with self.assertRaises(AascError):
            led.import_merge([bad], 'Ana', 'bool')
        self.assertEqual(len(led.versions), 1)

    def test_failed_restores_are_atomic(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'why', 'approved')
        doc = a.to_document()
        doc['events'].append(dict(doc['events'][0], seq=2, version=99))
        with self.assertRaises(AascError):
            AnchorLedger.from_document(doc, led)
        self.assertEqual(len(a.history()), 1)

    def test_workbook_resource_policy_is_explicit(self):
        from credit_engine.aasc import workbook as W
        self.assertLessEqual(W.MAX_UNCOMPRESSED, 64 * 1024 * 1024)
        self.assertLessEqual(W.MAX_COMPRESSION_RATIO, 200)
        self.assertLessEqual(W.MAX_READ_CELLS, 1_000_000)
        self.assertIn('RESOURCE POLICY', W.__doc__)
        self.assertIn('not safe against all malicious workbooks', ' '.join(W.__doc__.split()))


class TestPreviewLabels(unittest.TestCase):
    def test_draft_preview_is_never_labelled_approved(self):
        led = ledger()
        vals = {s: led.current.point(s, 'revenue_growth', 1)['value'] for s in ('bear', 'base', 'bull')}
        pv = cal.preview('revenue_growth', vals, P, status='draft')
        self.assertEqual(pv['calibration'], 'draft')
        self.assertIn('UNSAVED DRAFT', pv['label'])
        self.assertIsNone(pv['approved_by'])


if __name__ == '__main__':
    unittest.main()
