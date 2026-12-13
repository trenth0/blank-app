"""V0.5.4: economic dependency resolution (contract schema V05-CONTRACT-2).

A change to funded debt raises a sources-and-uses dependency. A complete
evaluation requires the dependency to be RESOLVED for exactly the economic inputs
used (reconciled inputs, or a documented analyst assumption); an acknowledgement
only allows a labelled partial-contract illustration.
"""
import copy
import unittest

from credit_engine import prepare_assumptions
from credit_engine.contracts import ContractVersion
from credit_engine.contracts.adapter import (UnsupportedContractError, financing_to_contract,
                                             forecast_contract)
from credit_engine.contracts.changes import ChangeRequest, ContractChangeError, apply_change
from credit_engine.economics import assumptions_economic_fingerprint
from tests.paths_helpers import assumptions

SCENARIO = 'base'


def funded_change():
    a = assumptions()
    v1 = financing_to_contract(a['financing'], 'dep-001', a['forecast_years'])
    fid = v1.terms['facilities'][0]['id']
    old = v1.terms['facilities'][0]['principal']['opening_funded']
    r = apply_change(v1, ChangeRequest('set_facility_term', 'larger first lien', 'analyst-a',
                                       facility_id=fid, field='principal/opening_funded',
                                       value=old + 10.0))
    return a, r.after


def resolution(fp, method='economic_inputs_reconciled', **extra):
    return dict(method=method, economic_inputs_fingerprint=fp, analyst='analyst-a',
                reason='sources and uses reviewed', **extra)


def resolve(version, payload, dep='v2-sources-and-uses'):
    return apply_change(version, ChangeRequest('resolve_dependency', 'resolve S&U', 'analyst-a',
                                               dependency_id=dep, payload=payload))


class TestResolution(unittest.TestCase):
    def test_unresolved_needs_acknowledgement(self):
        a, v2 = funded_change()
        with self.assertRaises(UnsupportedContractError) as ctx:
            forecast_contract(a, SCENARIO, v2)
        self.assertIn('not resolved for these economic inputs', str(ctx.exception))
        _, trace = forecast_contract(a, SCENARIO, v2, acknowledge_dependencies=True)
        self.assertEqual(trace['evaluation_scope'], 'partial_contract_illustration')

    def test_resolved_for_these_inputs_is_complete(self):
        a, v2 = funded_change()
        fp = assumptions_economic_fingerprint(prepare_assumptions(a), SCENARIO)
        r = resolve(v2, resolution(fp))
        v3 = r.after
        self.assertEqual(r.diff, ())
        self.assertEqual(v3.terms_fingerprint, v2.terms_fingerprint)
        self.assertEqual(v3.version_number, 3)
        self.assertEqual(v3.parent_version_fingerprint, v2.version_fingerprint)
        self.assertEqual(v3.document()['contract_schema_version'], 'V05-CONTRACT-2')
        self.assertEqual(v3.document()['version']['change_log'][-1]['operation'],
                         'resolve_dependency')
        result, trace = forecast_contract(a, SCENARIO, v3)           # no acknowledgement
        self.assertEqual(trace['evaluation_scope'], 'all_contract_terms_executed')
        self.assertEqual(trace['acknowledged_dependencies'], [])
        self.assertEqual([d['id'] for d in trace['resolved_dependencies']],
                         ['v2-sources-and-uses'])
        partial, _ = forecast_contract(a, SCENARIO, v2, acknowledge_dependencies=True)
        self.assertEqual(result.rows, partial.rows)    # resolution changes labels, not numbers

    def test_resolution_does_not_carry_to_other_inputs(self):
        a, v2 = funded_change()
        fp = assumptions_economic_fingerprint(prepare_assumptions(a), SCENARIO)
        v3 = resolve(v2, resolution(fp)).after
        other = copy.deepcopy(a)
        other['company']['opening_cash'] += 10.0      # reconciled sources and uses differ
        with self.assertRaises(UnsupportedContractError):
            forecast_contract(other, SCENARIO, v3)
        _, trace = forecast_contract(other, SCENARIO, v3, acknowledge_dependencies=True)
        self.assertEqual(trace['evaluation_scope'], 'partial_contract_illustration')
        self.assertEqual(trace['resolved_dependencies'], [])

    def test_documented_assumption(self):
        a, v2 = funded_change()
        fp = assumptions_economic_fingerprint(prepare_assumptions(a), SCENARIO)
        v3 = resolve(v2, resolution(fp, 'documented_assumption',
                                    assumption='extra debt funds a dividend; cash unchanged')).after
        _, trace = forecast_contract(a, SCENARIO, v3)
        self.assertEqual(trace['resolved_dependencies'][0]['assumption'],
                         'extra debt funds a dividend; cash unchanged')

    def test_invalid_resolutions(self):
        a, v2 = funded_change()
        fp = assumptions_economic_fingerprint(prepare_assumptions(a), SCENARIO)
        cases = [
            (resolution(fp, 'documented_assumption'), 'assumption'),
            (resolution(fp, assumption='x'), 'applies only to documented_assumption'),
            (resolution('abc'), 'SHA-256'),
            (resolution(fp, method='waived'), 'must be one of'),
            ({**resolution(fp), 'analyst': ' '}, 'analyst'),
            ({**resolution(fp), 'approved': True}, 'unknown field'),
        ]
        for payload, fragment in cases:
            with self.subTest(fragment=fragment):
                with self.assertRaises(ContractChangeError) as ctx:
                    resolve(v2, payload)
                self.assertIn(fragment, str(ctx.exception))
        with self.assertRaises(ContractChangeError):
            resolve(v2, resolution(fp), dep='no-such-dependency')
        v3 = resolve(v2, resolution(fp)).after
        with self.assertRaises(ContractChangeError) as ctx:
            resolve(v3, resolution(fp))
        self.assertIn('already resolved', str(ctx.exception))

    def test_v1_document_cannot_carry_a_resolution(self):
        a, v2 = funded_change()
        fp = assumptions_economic_fingerprint(prepare_assumptions(a), SCENARIO)
        doc = resolve(v2, resolution(fp)).after.document()
        doc['contract_schema_version'] = 'V042-CONTRACT-1'
        with self.assertRaises(Exception) as ctx:
            ContractVersion(doc)
        self.assertIn('require contract_schema_version', str(ctx.exception))


class TestStochastic(unittest.TestCase):
    def test_path_set_resolution(self):
        from credit_engine.economics import path_set_economic_fingerprint
        from credit_engine.paths.generator import generate
        from credit_engine.risk.outcome_set import evaluate_contract_outcomes
        from tests.paths_helpers import settings
        a, v2 = funded_change()
        ps = generate(a, settings(path_count=10))
        v3 = resolve(v2, resolution(path_set_economic_fingerprint(ps))).after
        outcomes = evaluate_contract_outcomes(ps, v3)
        self.assertEqual(outcomes.metadata['contract']['evaluation_scope'],
                         'all_contract_terms_executed')
        self.assertRaises(UnsupportedContractError, evaluate_contract_outcomes, ps, v2)


if __name__ == '__main__':
    unittest.main()
