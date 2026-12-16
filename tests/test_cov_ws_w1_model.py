"""CV11 W1: covenant input model of the workspace (UI-independent). Exact mapping to
covenant_package_v2, completeness, validation, readiness, notice and convention rules."""
import copy
import json
import unittest

from credit_engine.covenants.terms import CovenantPackage, CovenantPackageRefusal
from workspace import covenants as cv
from workspace.state import WorkspaceSession


def example_session():
    s = WorkspaceSession()
    s.load_covenant_example()
    return s


def stated(s, side='A', cid='ICR', first='2027-03-31', value=0.8, notice=2):
    """Fill one preset-built covenant with explicit contract terms."""
    c = s.cov.add_covenant(side, 'min_interest_coverage', cid)
    c['threshold']['schedule'] = [{'from': '2027-01-01', 'value': value}]
    c['timing']['first_measurement_date'] = first
    c['breach'] = dict(notice_days=5, grace_days=0, cure_days=0,
                       unresolved_is_event_of_default=True, cured_by_subsequent_compliance=False)
    return c


class TestPresets(unittest.TestCase):
    def test_every_preset_loads_and_is_an_incomplete_starting_point(self):
        s = WorkspaceSession()
        for i, name in enumerate(cv.PRESETS):
            c = s.cov.add_covenant('A', name, f'P{i}')
            miss = cv.missing_fields(c)
            self.assertTrue(any('threshold' in m for m in miss), name)
            self.assertTrue(any('first measurement date' in m for m in miss), name)
            self.assertTrue(any('notice period' in m for m in miss), name)
        self.assertEqual(len(s.cov.ids('A')), len(cv.PRESETS))

    def test_a_preset_never_states_a_threshold_or_a_breach_term(self):
        c = cv.new_covenant('max_gross_leverage', 'L')
        self.assertEqual(c['threshold']['schedule'], [])
        self.assertEqual(c['breach'], {})
        self.assertNotIn('first_measurement_date', c['timing'])

    def test_direction_and_operator_follow_the_metric(self):
        self.assertEqual(cv.new_covenant('max_gross_leverage', 'L')['operator'], '<=')
        self.assertEqual(cv.new_covenant('min_liquidity', 'L')['operator'], '>=')
        self.assertEqual(cv.new_covenant('custom_ratio', 'L')['operator'], '<=')   # direction default

    def test_springing_preset_adds_an_activation_without_a_threshold(self):
        c = cv.new_covenant('springing_leverage', 'S')
        self.assertEqual(c['activation']['measure'], 'revolver_utilisation')
        self.assertTrue(any('activation threshold' in m or 'activation operator' in m
                            for m in cv.missing_fields(c)))

    def test_duplicate_ids_and_unknown_presets_are_refused(self):
        s = WorkspaceSession()
        s.cov.add_covenant('A', 'min_ebitda', 'X')
        with self.assertRaises(cv.CovenantInputError):
            s.cov.add_covenant('A', 'min_ebitda', 'X')
        with self.assertRaises(cv.CovenantInputError):
            s.cov.add_covenant('A', 'no_such_preset')


class TestMappingToPackage(unittest.TestCase):
    def test_document_is_exactly_what_the_backend_validates(self):
        s = example_session()
        prep = s.prepare()
        for side, dc in (('A', prep.dc_a), ('B', prep.dc_b)):
            doc = s.cov.document(side)
            self.assertEqual(doc['schema'], 'covenant_package_v2')
            pkg = CovenantPackage(json.loads(json.dumps(doc)), dc)
            self.assertEqual(pkg.contract_fingerprint, dc.fingerprint)
            self.assertEqual(s.covenant_check(side, prep)['state'], 'validated')
            self.assertEqual(s.covenant_check(side, prep)['binding'], 'bound to the dated contract')

    def test_values_map_without_loss_or_defaulting(self):
        s = example_session()
        a = {c['id']: c for c in s.cov.document('A')['covenants']}
        b = {c['id']: c for c in s.cov.document('B')['covenants']}
        self.assertEqual(a['SPR']['threshold']['schedule'][0]['value'], 12.0)
        self.assertEqual(b['SPR']['threshold']['schedule'][0]['value'], 11.0)
        self.assertEqual(a['SPR']['activation']['operator'], '>')
        self.assertEqual(b['SPR']['activation']['operator'], '>=')
        self.assertEqual(a['LIQ']['profile']['undrawn_permitted_use'], 'unrestricted')
        self.assertEqual(b['LIQ']['profile']['undrawn_permitted_use'], 'restricted')
        self.assertEqual(a['ICR']['breach']['notice_days'], 5)
        self.assertEqual(b['ICR']['breach']['cure_days'], 15)
        self.assertEqual(a['ICR']['breach']['cure_anchor'], 'notice')

    def test_blank_optional_values_are_dropped_not_zeroed(self):
        c = cv.new_covenant('max_gross_leverage', 'L')
        c.update(threshold={'schedule': [{'from': '2027-01-01', 'value': 5.0}]})
        c['breach'] = dict(notice_days=None, grace_days=0, cure_days=0,
                           unresolved_is_event_of_default=False,
                           cured_by_subsequent_compliance=False)
        doc = cv.covenant_document(c)
        self.assertNotIn('rounding', doc)
        self.assertNotIn('rights', doc)
        self.assertNotIn('cure_anchor', doc['breach'])
        self.assertIsNone(doc['breach']['notice_days'])        # "no notice provision" survives

    def test_no_notice_provision_differs_from_not_stated(self):
        c = cv.new_covenant('max_gross_leverage', 'L')
        self.assertTrue(any('notice period' in m for m in cv.missing_fields(c)))
        c['breach'] = dict(notice_days=None)
        self.assertFalse(any('notice period' in m for m in cv.missing_fields(c)))

    def test_covenants_never_enter_the_financing_contract(self):
        s = example_session()
        before = s.prepare().dc_a.fingerprint
        s.cov.add_covenant('A', 'min_ebitda', 'EXTRA')
        s.cov.remove_covenant('A', 'SPR')
        self.assertEqual(s.prepare().dc_a.fingerprint, before)
        self.assertEqual(s.deal_a.get('covenants'), s.deal_a.get('covenants'))
        self.assertNotIn('covenant_package_v2', json.dumps(s.deal_a))

    def test_manual_construction_validates_and_confirms(self):
        s = WorkspaceSession()
        s.load_synthetic_example()
        stated(s)
        s.cov.set_notice('A', 'ICR', 'unknown')
        r = s.covenant_check('A')
        self.assertEqual(r['state'], 'validated', r)
        self.assertEqual(s.covenant_check('A', s.prepare())['state'], 'validated')
        s.cov.confirm('A', 'analyst')
        self.assertEqual(s.covenant_check('A', s.prepare())['state'], 'ready')


class TestMissingAndInvalid(unittest.TestCase):
    def test_missing_fields_block_validation(self):
        s = WorkspaceSession()
        s.cov.add_covenant('A', 'max_gross_leverage', 'L')
        r = s.covenant_check('A')
        self.assertEqual(r['state'], 'missing')
        self.assertTrue(r['missing'])

    def test_notice_input_must_be_stated_unknown_is_valid(self):
        s = WorkspaceSession()
        s.load_synthetic_example()
        stated(s)
        r = s.covenant_check('A')
        self.assertEqual(r['state'], 'missing')
        self.assertTrue(any('notice input' in m for m in r['notice_issues']))
        s.cov.set_notice('A', 'ICR', 'unknown')
        self.assertEqual(s.covenant_check('A')['state'], 'validated')
        self.assertEqual(s.cov.inputs('A')['ICR'], {'rule': 'unknown'})

    def test_assumed_notice_must_fit_the_notice_window(self):
        s = WorkspaceSession()
        s.load_synthetic_example()
        stated(s)
        s.cov.set_notice('A', 'ICR', 'assumed', 9)
        self.assertTrue(any('outside' in m for m in s.covenant_check('A')['notice_issues']))
        with self.assertRaises(cv.CovenantInputError):
            s.cov.set_notice('A', 'ICR', 'assumed', -1)
        with self.assertRaises(cv.CovenantInputError):
            s.cov.set_notice('A', 'ICR', 'assumed', 1.5)

    def test_synthetic_notice_assumption_is_labelled_and_blocked_outside_the_example(self):
        s = example_session()
        meta = s.cov.package('A')['notice_meta']['ICR']
        self.assertEqual(meta['source'], 'synthetic_assumption')
        self.assertIn('Synthetic', meta['label'])
        self.assertEqual(s.covenant_check('A')['state'], 'validated')
        s.input_mode = 'manual'
        r = s.covenant_check('A')
        self.assertEqual(r['state'], 'missing')
        self.assertTrue(any('synthetic notice assumption' in m for m in r['notice_issues']))

    def test_a_manual_analysis_does_not_inherit_synthetic_covenants(self):
        s = example_session()
        s.new_blank_deal()
        self.assertEqual(s.cov.ids('A'), [])
        self.assertIsNone(s.cov.example)

    def test_dated_notice_inputs_validate_dates(self):
        s = WorkspaceSession()
        s.load_synthetic_example()
        stated(s)
        s.cov.set_dated_notice('A', 'ICR', {'2027-03-31': '2027-04-02', '2027-06-30': 'none'})
        self.assertEqual(s.cov.package('A')['notice_meta']['ICR']['source'], 'dated_input')
        with self.assertRaises(ValueError):
            s.cov.set_dated_notice('A', 'ICR', {'2027-13-31': '2027-04-02'})
        with self.assertRaises(ValueError):
            s.cov.set_dated_notice('A', 'ICR', {'2027-03-31': 'tomorrow'})

    def test_invalid_dates_and_units_are_refused_by_the_backend(self):
        s = WorkspaceSession()
        s.load_synthetic_example()
        c = stated(s, first='2027-02-30')
        s.cov.set_notice('A', 'ICR', 'unknown')
        r = s.covenant_check('A')
        self.assertEqual(r['state'], 'refused')
        self.assertTrue(r['by_covenant']['ICR'])
        c['timing']['first_measurement_date'] = '2027-03-31'
        c['threshold']['schedule'][0]['value'] = -1.0       # ratio thresholds must be > 0
        self.assertEqual(s.covenant_check('A')['state'], 'refused')
        c['threshold']['schedule'][0]['value'] = 0.8
        self.assertEqual(s.covenant_check('A')['state'], 'validated')

    def test_percentage_units_for_activation_are_refused(self):
        s = example_session()
        s.cov.covenant('A', 'SPR')['activation']['threshold'] = 35        # "35" is not 35 %
        r = s.covenant_check('A')
        self.assertEqual(r['state'], 'refused')
        self.assertTrue(any('SPR' in p for p in r['problems']))

    def test_unsupported_definitions_are_refused_and_can_be_kept_information_only(self):
        s = example_session()
        c = s.cov.covenant('A', 'ICR')
        c['profile']['window_months'] = 6               # not a supported coverage window
        r = s.covenant_check('A')
        self.assertEqual(r['state'], 'refused')
        s.cov.retain_information_only('A', 'ICR', '; '.join(r['by_covenant']['ICR']))
        self.assertEqual(s.cov.ids('A'), ['SPR', 'LIQ'])
        self.assertEqual(s.cov.package('A')['info_only'][0]['id'], 'ICR')
        r = s.covenant_check('A')
        self.assertEqual(r['information_only'][0]['id'], 'ICR')
        cov = cv.execution_coverage(s.cov, 'A')
        self.assertTrue(any(x['status'] == 'information_only' for x in cov))

    def test_contract_silent_basis_without_convention_is_not_executed(self):
        s = example_session()
        s.cov.covenant('A', 'ICR')['timing']['measurement_basis'] = 'contract_silent'
        r = s.covenant_check('A')
        self.assertEqual([x['id'] for x in r['not_executed']], ['ICR'])
        s.cov.accept_convention('A', 'ICR', 'end_of_day', 'analyst')
        self.assertEqual(s.cov.document('A')['conventions']['measurement_basis'],
                         {'ICR': 'end_of_day'})
        self.assertEqual(s.covenant_check('A')['not_executed'], [])
        with self.assertRaises(cv.CovenantInputError):
            s.cov.accept_convention('A', 'ICR', 'contract_silent')


class TestEditingAndConfirmation(unittest.TestCase):
    def test_copy_a_to_b_then_independent_edits(self):
        s = example_session()
        s.cov.copy_a_to_b()
        self.assertEqual(cv.difference(s.cov), [])
        s.cov.covenant('B', 'ICR')['threshold']['schedule'][0]['value'] = 1.2
        diff = cv.difference(s.cov)
        self.assertEqual([(d['covenant'], d['field']) for d in diff],
                         [('ICR', 'threshold.schedule.0.value')])
        self.assertEqual(s.cov.covenant('A', 'ICR')['threshold']['schedule'][0]['value'], 0.8)

    def test_copy_does_not_copy_confirmation_or_source_provenance(self):
        s = example_session()
        s.cov.package('A')['meta']['ICR'] = dict(source='document', excerpt='x')
        s.cov.confirm('A', 'analyst')
        s.cov.copy_a_to_b()
        self.assertFalse(s.cov.is_confirmed('B'))
        self.assertEqual(s.cov.package('B')['meta']['ICR'], dict(source='analyst',
                                                                  copied_from='A'))

    def test_any_edit_withdraws_confirmation(self):
        s = example_session()
        s.cov.confirm('A', 'analyst')
        self.assertTrue(s.cov.is_confirmed('A'))
        s.cov.covenant('A', 'ICR')['threshold']['schedule'][0]['value'] = 0.81
        self.assertFalse(s.cov.is_confirmed('A'))
        s.cov.confirm('A', 'analyst')
        s.cov.set_notice('A', 'ICR', 'unknown')
        self.assertFalse(s.cov.is_confirmed('A'))

    def test_confirmation_needs_a_named_analyst_and_covenants(self):
        s = example_session()
        with self.assertRaises(cv.CovenantInputError):
            s.cov.confirm('A', '  ')
        with self.assertRaises(cv.CovenantInputError):
            WorkspaceSession().cov.confirm('A', 'me')

    def test_duplicate_and_remove_keep_related_records_consistent(self):
        s = example_session()
        new = s.cov.duplicate_covenant('A', 'ICR')
        self.assertIn(new['id'], s.cov.inputs('A'))
        s.cov.remove_covenant('A', new['id'])
        self.assertNotIn(new['id'], s.cov.inputs('A'))
        s.cov.set_covenant('A', 'ICR', dict(s.cov.covenant('A', 'ICR'), id='ICR2'))
        self.assertIn('ICR2', s.cov.inputs('A'))
        self.assertNotIn('ICR', s.cov.inputs('A'))

    def test_import_and_export_round_trip(self):
        s = example_session()
        s.cov.confirm('A', 'analyst')
        exp = s.cov.export_package('A')
        self.assertEqual(exp['notice_sources']['ICR'], 'synthetic_assumption')
        t = WorkspaceSession()
        t.load_synthetic_example()
        t.cov.import_package('A', json.loads(json.dumps(exp['document'])))
        self.assertEqual(t.cov.document('A')['covenants'], s.cov.document('A')['covenants'])
        self.assertFalse(t.cov.is_confirmed('A'))              # imports are unconfirmed
        self.assertEqual(t.cov.inputs('A'), {})                # notice is never imported
        with self.assertRaises(cv.CovenantInputError):
            WorkspaceSession().cov.export_package('A')
        with self.assertRaises(cv.CovenantInputError):
            t.cov.import_package('A', {'schema': 'something_else'})
        with self.assertRaises(cv.CovenantInputError):
            t.cov.import_package('A', {'schema': 'covenant_package_v2', 'covenants': []})

    def test_financing_change_after_confirmation_is_caught_by_the_binding(self):
        s = example_session()
        s.cov.covenant('A', 'ICR')['profile']['interest_facilities'] = ['second_lien_tl']
        s.cov.confirm('A', 'analyst')
        prep = s.prepare()
        old = prep.dc_a.fingerprint
        self.assertEqual(s.covenant_check('A', prep)['state'], 'ready')
        s.deal_a['facilities'] = [f for f in s.deal_a['facilities']
                                  if f['id'] != 'second_lien_tl']
        s.deal_b['facilities'] = [f for f in s.deal_b['facilities']
                                  if f['id'] != 'second_lien_tl']
        prep = s.prepare()
        self.assertNotEqual(prep.dc_a.fingerprint, old)      # the covenant is no longer bound
        r = s.covenant_check('A', prep)
        self.assertEqual(r['state'], 'refused')
        self.assertTrue(r['by_covenant']['ICR'] or r['problems'])


class TestReadabilityAndCoverage(unittest.TestCase):
    def test_formulas_come_from_the_selected_profile(self):
        s = example_session()
        f = cv.formula(s.cov.covenant('A', 'ICR'))
        self.assertIn('cash interest paid', f)
        self.assertIn('NOT part of this definition', f)
        c = copy.deepcopy(s.cov.covenant('A', 'ICR'))
        c['profile']['interest_basis'] = 'due'
        c['profile']['include_commitment_fees'] = True
        self.assertIn('interest due', cv.formula(c))
        self.assertIn('including commitment fees', cv.formula(c))
        c['metric'], c['profile'] = 'debt_service_coverage', dict(c['profile'], principal_basis='due')
        self.assertIn('scheduled principal due', cv.formula(c))
        self.assertIn('no undrawn', cv.formula(
            dict(metric='minimum_liquidity', operator='>=',
                 profile=dict(include_undrawn='none'))))

    def test_resolved_calendar_uses_backend_rules(self):
        s = example_session()
        c = s.cov.covenant('A', 'ICR')
        rows, why = cv.resolved_calendar(c, 45, s.forecast['closing_date'],
                                         '2031-12-31')
        self.assertIsNone(why)
        self.assertEqual(rows[0]['measurement_date'], '2027-03-31')
        self.assertEqual(rows[0]['release_date'], '2027-05-15')
        self.assertGreaterEqual(rows[0]['test_date'], rows[0]['release_date'])
        rows, why = cv.resolved_calendar(c, None, s.forecast['closing_date'], '2031-12-31')
        self.assertIsNone(rows)
        self.assertIn('lag', why)

    def test_coverage_marks_consequences_as_not_executed(self):
        s = example_session()
        s.cov.confirm('A', 'analyst')
        rows = cv.execution_coverage(s.cov, 'A')
        by = {(r['covenant'], r['clause']): r['status'] for r in rows}
        self.assertEqual(by[('SPR', 'covenant test and breach episodes')],
                         'executed_observationally')
        self.assertTrue(any(v == 'consequence_not_executed' for v in by.values()))
        s.cov.withdraw('A')
        self.assertEqual({r['status'] for r in cv.execution_coverage(s.cov, 'A')
                          if r['clause'] == 'covenant test and breach episodes'},
                         {'unconfirmed'})
        self.assertIn('acceleration', cv.DISCLOSURE)

    def test_comparison_mode_identical_vs_different_financing(self):
        s = example_session()
        m = cv.comparison_mode(s.cov, s.prepare())
        self.assertEqual(m['mode'], 'covenant_comparison')
        self.assertTrue(m['isolated_covenant_comparison'])
        t = WorkspaceSession()                      # the financing example: B differs from A
        t.load_synthetic_example()
        t.cov.add_covenant('A', 'min_ebitda', 'E')
        t.cov.add_covenant('B', 'min_ebitda', 'E')
        m = cv.comparison_mode(t.cov, t.prepare())
        self.assertEqual(m['mode'], 'financing_comparison')
        self.assertFalse(m['isolated_covenant_comparison'])
        self.assertIn('financing structures differ', m['explanation'])
        t.cov.covenant('B', 'E')['operator'] = '>'
        self.assertIn('no combined', cv.comparison_mode(t.cov, t.prepare())['explanation'])
        self.assertEqual(cv.comparison_mode(t.cov, None)['mode'], 'unavailable')

    def test_no_covenants_means_financing_only(self):
        s = WorkspaceSession()
        self.assertEqual(s.covenant_check('A')['state'], 'empty')
        self.assertEqual(cv.comparison_mode(s.cov, s.prepare())['mode'], 'financing_comparison')
        from workspace import progress
        self.assertEqual(progress.workflow(s)[3]['state'], 'optional')


if __name__ == '__main__':
    unittest.main()
