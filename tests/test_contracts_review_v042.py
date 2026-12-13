"""Regression, adversarial-input and planted-defect tests for the ChatGPT review of
V042-CONTRACTS (PR #8, review of b4f606d):

  V042-R01  unsupported borrowing provisions must never pass the execution gate;
  V042-R02  facility order (revolver draw order, Q7) must appear in diffs, change
            history and validation;
  V042-R03  acknowledgements must be literal booleans, and reduced-scope runs must be
            labelled as partial-contract illustrations.
Synthetic data only. No financial calculation is changed by these fixes.
"""
import copy
import unittest
from unittest import mock

from credit_engine import forecast, load_assumptions
from credit_engine.contracts import (ChangeRequest, ContractChangeError, ContractValidationError,
                                     ContractVersion, UnsupportedContractError, apply_change,
                                     contract_to_financing, evaluate_contract_path, execution_problems,
                                     financing_to_contract, flatten, forecast_contract, resolve)
from credit_engine.contracts import adapter as adapter_module
from credit_engine.contracts.adapter import (COMPLETE, PARTIAL, InvalidAcknowledgementError,
                                             execution_coverage_problems)
from tests.contract_helpers import minimal, synthetic, synthetic_document
from tests.helpers import SHIPPED_ASSUMPTIONS, UNITRANCHE, load as load_json, revolver, v3
from validation.stress_campaign import random_structure

ACK = dict(acknowledge_unexecuted_covenants=True)


def revolver_doc(availability):
    doc = synthetic_document()
    doc['terms']['facilities'][0]['borrowing_availability'] = availability
    return doc


# ------------------------------------------------------------------ V042-R01
class TestBorrowingAvailabilityFailsClosed(unittest.TestCase):
    def test_full_commitment_with_any_restriction_parameter_is_invalid(self):
        for extra in (dict(draw_stop_condition='leverage_above'), dict(value=5.0),
                      dict(advance_rate=0.8), dict(base_metric='eligible_receivables'),
                      dict(cap=10.0), dict(draw_stop_condition='covenant_breach', value=1),
                      dict(condition='x > 1'), dict(notes='lender may refuse draws')):
            with self.subTest(extra=extra):
                with self.assertRaises(ContractValidationError) as ctx:
                    ContractVersion(revolver_doc(dict(type='full_commitment', **extra)))
                self.assertIn('not allowed for type full_commitment', str(ctx.exception))
                self.assertIn('full_commitment takes no parameters', str(ctx.exception))

    def test_plain_full_commitment_valid_and_executes(self):
        for ba in (dict(type='full_commitment'), None):
            doc = synthetic_document()
            if ba is None:
                doc['terms']['facilities'][0].pop('borrowing_availability', None)   # default
            else:
                doc['terms']['facilities'][0]['borrowing_availability'] = ba
            c = ContractVersion(doc)
            self.assertEqual(c.terms['facilities'][0]['borrowing_availability'],
                             {'type': 'full_commitment'})
            contract_to_financing(c, 7, **ACK)

    def test_valid_restrictions_are_represented_but_refused(self):
        for ba in (dict(type='borrowing_base', advance_rate=0.85, base_metric='eligible_receivables'),
                   dict(type='borrowing_base', advance_rate=0.5, base_metric='ebitda', cap=20.0),
                   dict(type='draw_stop_conditions', draw_stop_condition='leverage_above', value=6.0),
                   dict(type='draw_stop_conditions', draw_stop_condition='liquidity_below', value=5.0),
                   dict(type='draw_stop_conditions', draw_stop_condition='event_of_default')):
            with self.subTest(ba=ba):
                c = ContractVersion(revolver_doc(ba))
                self.assertEqual(c.terms['facilities'][0]['borrowing_availability'], ba)
                with self.assertRaises(UnsupportedContractError) as ctx:
                    contract_to_financing(c, 7, **ACK)
                self.assertIn('F2', str(ctx.exception))

    def test_malformed_availability_is_invalid(self):
        cases = [
            (dict(type='borrowing_base', advance_rate=0.8), "needs 'base_metric'"),
            (dict(type='borrowing_base', base_metric='revenue'), "needs 'advance_rate'"),
            (dict(type='borrowing_base', advance_rate=0.0, base_metric='revenue'), 'advance_rate'),
            (dict(type='borrowing_base', advance_rate=1.5, base_metric='revenue'), 'advance_rate'),
            (dict(type='borrowing_base', advance_rate='80%', base_metric='revenue'), 'advance_rate'),
            (dict(type='borrowing_base', advance_rate=0.8, base_metric='ebitda * 3'), 'base_metric must be'),
            (dict(type='borrowing_base', advance_rate=0.8, base_metric='revenue',
                  draw_stop_condition='leverage_above'), 'not allowed for type borrowing_base'),
            (dict(type='draw_stop_conditions'), "needs 'draw_stop_condition'"),
            (dict(type='draw_stop_conditions', draw_stop_condition='leverage_above'), 'needs "value"'),
            (dict(type='draw_stop_conditions', draw_stop_condition='covenant_breach', value=1.0),
             'takes no "value"'),
            (dict(type='draw_stop_conditions', draw_stop_condition='leverage > 6'),
             'draw_stop_condition must be'),
            (dict(type='draw_stop_conditions', draw_stop_condition='leverage_above', value=True), 'value'),
            (dict(type='unlimited'), 'type must be one of'),
            (dict(), 'type must be one of'),
            ('full_commitment', 'must be an object'),
            ([dict(type='full_commitment')], 'must be an object'),
        ]
        for ba, fragment in cases:
            with self.subTest(ba=ba):
                with self.assertRaises(ContractValidationError) as ctx:
                    ContractVersion(revolver_doc(ba))
                self.assertIn(fragment, str(ctx.exception))

    def test_term_loans_cannot_carry_restrictions(self):
        doc = minimal(borrowing_availability=dict(type='draw_stop_conditions',
                                                  draw_stop_condition='event_of_default'))
        with self.assertRaises(ContractValidationError) as ctx:
            ContractVersion(doc)
        self.assertIn('apply to revolvers only', str(ctx.exception))

    def test_coverage_guard_refuses_even_if_unsupported_terms_misses_it(self):
        """Defence in depth: disable the primary unsupported-term check; the coverage
        guard must still refuse every non-neutral restriction."""
        c = ContractVersion(revolver_doc(dict(type='draw_stop_conditions',
                                              draw_stop_condition='leverage_above', value=6.0)))
        with mock.patch.object(ContractVersion, 'unsupported_terms', return_value=[]):
            with self.assertRaises(UnsupportedContractError) as ctx:
                contract_to_financing(c, 7, **ACK)
        text = str(ctx.exception)
        self.assertIn('borrowing_availability/type', text)
        self.assertIn('draw_stop_condition', text)      # parameter leaf itself is not covered
        self.assertIn('refused rather than ignored', text)

    def test_unknown_future_term_fails_closed(self):
        terms = synthetic().terms
        terms['facilities'][0]['borrowing_availability']['lender_discretion'] = True
        terms['facilities'][1]['interest']['step_down_grid'] = [0.0025]
        terms['make_whole'] = dict(years=2)
        problems = execution_coverage_problems(terms)
        for path in ('/terms/facilities/revolver/borrowing_availability/lender_discretion',
                     '/terms/facilities/first_lien_tl/interest/step_down_grid',
                     '/terms/make_whole/years'):
            self.assertTrue(any(p.startswith(path) for p in problems), path)

    def test_supported_structures_are_fully_covered(self):
        import random
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        structures = [a['financing'], load_json(UNITRANCHE)['financing']]
        rng = random.Random(42)
        structures += [random_structure(rng, rng.randint(1, 8)) for _ in range(60)]
        for n, fin in enumerate(structures):
            c = financing_to_contract(fin, f'cover-{n}', 10)
            self.assertEqual(execution_coverage_problems(c.terms), [], n)
        self.assertEqual(execution_coverage_problems(synthetic().terms), [])


# ------------------------------------------------------------------ V042-R02
def two_revolver_contract(order=('rcf_cheap', 'rcf_dear')):
    """Two competing revolvers with different costs; the borrower needs draws."""
    a = v3(years=3, company=dict(opening_cash=0.0, minimum_cash=10.0),
           operating=dict(ebitda_margin=0.0), facilities=[
               revolver('rcf_cheap', 8.0, 0.01, maturity_year=5),
               revolver('rcf_dear', 30.0, 0.06, maturity_year=5)])
    by_id = {f['id']: f for f in a['financing']['facilities']}
    a['financing']['facilities'] = [by_id[i] for i in order]
    return a, financing_to_contract(a['financing'], 'two-revolvers', 3)


class TestFacilityOrderIsAudited(unittest.TestCase):
    def reorder(self, version, extra_changes=None):
        terms = version.terms
        terms['facilities'].reverse()
        for (fid, field), value in (extra_changes or {}).items():
            node = next(f for f in terms['facilities'] if f['id'] == fid)
            for part in field.split('/')[:-1]:
                node = node[part]
            node[field.split('/')[-1]] = value
        return apply_change(version, ChangeRequest(
            operation='replace_structure', payload=terms, reason='Change revolver draw order',
            requested_by='synthetic-analyst-1'))

    def test_order_is_economic_under_existing_methodology(self):
        a1, c1 = two_revolver_contract()
        a2, c2 = two_revolver_contract(('rcf_dear', 'rcf_cheap'))
        r1, _ = forecast_contract(a1, 'test', c1)
        r2, _ = forecast_contract(a2, 'test', c2)
        draws = lambda r: {f['facility_id']: f['draw'] for f in r.facility_rows if f['year'] == 1}  # noqa: E731
        self.assertGreater(draws(r1)['rcf_cheap'], 0)        # listed first, drawn first (Q7)
        self.assertEqual(draws(r2)['rcf_cheap'], 0.0)
        self.assertNotEqual(r1.rows, r2.rows)                 # costs differ
        self.assertEqual(resolve(c1.terms, '/terms/facility_order'), (True, ['rcf_cheap', 'rcf_dear']))

    def test_reorder_only_is_disclosed_not_rejected(self):
        a, c1 = two_revolver_contract()
        r = self.reorder(c1)
        self.assertEqual(r.diff, (('/terms/facility_order', ['rcf_cheap', 'rcf_dear'],
                                   ['rcf_dear', 'rcf_cheap']),))
        entry = r.after.document()['version']['change_log'][-1]
        self.assertEqual(entry['changed_paths'], ['/terms/facility_order'])
        self.assertEqual(entry['facility_order_change'],
                         dict(before=['rcf_cheap', 'rcf_dear'], after=['rcf_dear', 'rcf_cheap']))
        self.assertNotEqual(r.after.terms_fingerprint, c1.terms_fingerprint)
        # Executes exactly like the reordered V0.3 financing (methodology unchanged).
        reordered = copy.deepcopy(a)
        reordered['financing']['facilities'].reverse()
        via, _ = forecast_contract(a, 'test', r.after)
        direct = forecast(reordered, 'test', financing=reordered['financing'])
        self.assertEqual(via.rows, direct.rows)
        self.assertEqual(via.facility_rows, direct.facility_rows)

    def test_reorder_plus_term_change_discloses_both(self):
        _, c1 = two_revolver_contract()
        r = self.reorder(c1, {('rcf_dear', 'interest/cash_spread'): 0.05})
        paths = [p for p, _, _ in r.diff]
        self.assertEqual(paths, ['/terms/facilities/rcf_dear/interest/cash_spread',
                                 '/terms/facility_order'])
        self.assertIn('facility_order_change', r.after.document()['version']['change_log'][-1])

    def test_targeted_edit_keeps_order_and_reports_no_order_change(self):
        _, c1 = two_revolver_contract()
        r = apply_change(c1, ChangeRequest(
            operation='set_facility_term', facility_id='rcf_dear', field='interest/cash_spread',
            value=0.05, reason='Reprice', requested_by='synthetic-analyst-1'))
        self.assertEqual([p for p, _, _ in r.diff], ['/terms/facilities/rcf_dear/interest/cash_spread'])
        self.assertEqual(resolve(r.after.terms, '/terms/facility_order')[1], ['rcf_cheap', 'rcf_dear'])
        self.assertNotIn('facility_order_change', r.after.document()['version']['change_log'][-1])

    def test_unintended_reorder_in_targeted_edit_is_rejected(self):
        import credit_engine.contracts.changes as changes
        _, c1 = two_revolver_contract()
        original = changes._apply

        def reorders(terms, ch):
            prefix = original(terms, ch)
            terms['facilities'].reverse()                # silent side effect
            return prefix
        with mock.patch.object(changes, '_apply', reorders):
            with self.assertRaises(ContractChangeError) as ctx:
                apply_change(c1, ChangeRequest(
                    operation='set_facility_term', facility_id='rcf_dear',
                    field='interest/cash_spread', value=0.05, reason='Reprice',
                    requested_by='synthetic-analyst-1'))
        self.assertIn('/terms/facility_order', str(ctx.exception))

    def test_order_provenance_is_kept_and_superseded(self):
        doc = synthetic_document()
        doc['provenance'].append(dict(
            id='p13', term_path='/terms/facility_order', document_id='ca-2026-001',
            section='2.11', text='prepay the First Lien Term Loan and revolving loans, in that order',
            analyst_confirmed=True))
        c1 = ContractVersion(doc)
        self.assertEqual(c1.provenance_for('/terms/facility_order')[0]['id'], 'p13')
        terms = c1.terms
        terms['facilities'][0], terms['facilities'][1] = terms['facilities'][1], terms['facilities'][0]
        r = apply_change(c1, ChangeRequest(operation='replace_structure', payload=terms,
                                           reason='Reorder', requested_by='synthetic-analyst-1'))
        recs = {p['id']: p for p in r.after.document()['provenance']}
        self.assertEqual(recs['p13']['superseded_in_version'], 2)
        self.assertIsNone(recs['p02'].get('superseded_in_version'))   # facility terms unchanged

    def test_flatten_exposes_order(self):
        self.assertEqual(flatten(synthetic().terms)['/terms/facility_order'],
                         ['revolver', 'first_lien_tl', 'second_lien_tl'])


# ------------------------------------------------------------------ V042-R03
BAD_ACKS = ('false', 'true', 'False', 1, 0, 1.0, None, [], [True], {}, {'value': True},
            object(), b'1')


class TestAcknowledgementsAreStrict(unittest.TestCase):
    def test_invalid_values_rejected_at_every_public_boundary(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        c = financing_to_contract(a['financing'], 'ack-check', 7)   # no covenants, no deps
        for name in ('acknowledge_unexecuted_covenants', 'acknowledge_dependencies'):
            for bad in BAD_ACKS:
                with self.subTest(param=name, value=repr(bad)):
                    for call in (lambda kw: execution_problems(c, **kw),
                                 lambda kw: contract_to_financing(c, 7, **kw),
                                 lambda kw: forecast_contract(a, 'base', c, **kw)):
                        with self.assertRaises(InvalidAcknowledgementError) as ctx:
                            call({name: bad})
                        self.assertIn('must be the boolean True or False', str(ctx.exception))

    def test_numpy_bool_and_stochastic_boundary(self):
        import numpy as np
        from credit_engine.paths import generate
        from tests.paths_helpers import assumptions, settings
        ps = generate(assumptions(), settings(path_count=2))
        c = synthetic()
        for bad in (np.bool_(True), 'true', 1):
            with self.subTest(value=repr(bad)), self.assertRaises(InvalidAcknowledgementError):
                evaluate_contract_path(ps, ps.path_ids[0], c, acknowledge_unexecuted_covenants=bad)

    def test_truthy_strings_never_open_the_gate(self):
        c = synthetic()                                   # has covenants
        for bad in ('false', 'true', 'yes', 1):
            with self.subTest(value=bad), self.assertRaises(InvalidAcknowledgementError):
                contract_to_financing(c, 7, acknowledge_unexecuted_covenants=bad)
        self.assertRaises(UnsupportedContractError, contract_to_financing, c, 7,
                          acknowledge_unexecuted_covenants=False)
        contract_to_financing(c, 7, acknowledge_unexecuted_covenants=True)

    def test_literal_booleans_accepted(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        c = financing_to_contract(a['financing'], 'ack-ok', 7)
        for v1 in (True, False):
            for v2 in (True, False):
                _, trace = forecast_contract(a, 'base', c, acknowledge_unexecuted_covenants=v1,
                                             acknowledge_dependencies=v2)
                self.assertEqual(trace['acknowledgements'],
                                 dict(unexecuted_covenants=v1, dependencies=v2))


class TestPartialContractLabelling(unittest.TestCase):
    def scope(self, version, **acks):
        a = v3(years=3)
        _, trace = forecast_contract(a, 'test', version, **acks)
        return trace

    def test_complete_when_every_term_executed(self):
        t = self.scope(financing_to_contract(v3()['financing'], 'complete', 3))
        self.assertEqual((t['evaluation_scope'], t['scope_limitations']), (COMPLETE, []))

    def test_contractual_covenants_make_it_partial(self):
        t = self.scope(synthetic(), **ACK)
        self.assertEqual(t['evaluation_scope'], PARTIAL)
        self.assertIn('contractual covenants and events of default NOT executed: '
                      'min_ebitda_eod, net_leverage_maintenance', t['scope_limitations'])
        self.assertIn('internal early-warning thresholds not evaluated: internal_leverage_watch',
                      t['scope_limitations'])

    def test_early_warning_only_is_not_partial_but_is_disclosed(self):
        doc = minimal()
        doc['terms']['covenants'] = [dict(id='watch', category='early_warning', metric='gross_leverage',
                                          operator='<=', threshold=6.0, test_frequency='annual')]
        t = self.scope(ContractVersion(doc), **ACK)
        self.assertEqual(t['evaluation_scope'], COMPLETE)
        self.assertEqual(t['scope_limitations'],
                         ['internal early-warning thresholds not evaluated: watch'])

    def test_acknowledged_dependency_makes_it_partial(self):
        v1 = ContractVersion(minimal())
        v2 = apply_change(v1, ChangeRequest(
            operation='set_facility_term', facility_id='tl', field='principal/opening_funded',
            value=120.0, reason='Upsize', requested_by='synthetic-analyst-1')).after
        t = self.scope(v2, acknowledge_dependencies=True)
        self.assertEqual(t['evaluation_scope'], PARTIAL)
        self.assertEqual(t['acknowledged_dependencies'], ['v2-sources-and-uses'])
        self.assertTrue(any('NOT reconciled' in x for x in t['scope_limitations']))

    def test_scope_in_stochastic_trace(self):
        from credit_engine.paths import generate
        from tests.paths_helpers import assumptions, settings
        ps = generate(assumptions(), settings(path_count=2))
        _, t = evaluate_contract_path(ps, ps.path_ids[0], synthetic(), **ACK)
        self.assertEqual(t['evaluation_scope'], PARTIAL)


class TestLegacyEquivalencePreserved(unittest.TestCase):
    def test_shipped_and_unitranche_identical(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        for fin in (a['financing'], load_json(UNITRANCHE)['financing']):
            c = financing_to_contract(fin, 'legacy', 7)
            for scenario in a['scenarios']:
                via, trace = adapter_module.forecast_contract(a, scenario, c)
                direct = forecast(a, scenario, financing=fin)
                self.assertEqual(via.rows, direct.rows)
                self.assertEqual(via.facility_rows, direct.facility_rows)
                self.assertEqual(trace['evaluation_scope'], COMPLETE)


if __name__ == '__main__':
    unittest.main()
