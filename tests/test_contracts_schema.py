"""V042-CONTRACTS: schema validation, unsupported-term refusal, immutability,
fingerprints and provenance. Synthetic documents only."""
import copy
import pickle
import tempfile
import unittest
from pathlib import Path

from credit_engine.contracts import (ContractValidationError, ContractVersion,
                                     UnsupportedContractError, contract_to_financing,
                                     document_hash_problems, execution_problems)
from tests.contract_helpers import (DOCUMENT_FILES, minimal, synthetic, synthetic_document,
                                    with_terms)

FAC = lambda d: d['terms']['facilities'][0]  # noqa: E731


def rejected(test, doc, *fragments):
    with test.assertRaises(ContractValidationError) as ctx:
        ContractVersion(doc)
    text = str(ctx.exception)
    for f in fragments:
        test.assertIn(f, text)
    return ctx.exception


class TestSchemaValidation(unittest.TestCase):
    def test_synthetic_contract_is_valid_and_supported(self):
        c = synthetic()
        self.assertEqual(c.unsupported_terms(), [])
        self.assertEqual(c.version_number, 1)
        self.assertEqual(document_hash_problems(c, DOCUMENT_FILES), [])

    def test_invalid_and_contradictory_terms(self):
        cases = [
            (lambda d: FAC(d)['interest'].pop('policy'), 'missing required field "policy"'),
            (lambda d: FAC(d).update(lender_participaton=0.5), 'unknown field "lender_participaton"'),
            (lambda d: FAC(d)['principal'].update(commitment=200.0), 'applies to revolvers only'),
            (lambda d: FAC(d).update(fees=dict(commitment_fee=0.01)), 'commitment_fee applies to revolvers only'),
            (lambda d: FAC(d)['interest'].update(pik_rate=0.02), 'does not apply to policy cash_pay_only (only 0'),
            (lambda d: FAC(d)['interest'].update(pik_rate=False), 'does not apply to policy cash_pay_only'),
            (lambda d: FAC(d)['interest'].update(policy='scheduled_pik'), 'needs pik_rate'),
            (lambda d: FAC(d)['interest'].update(policy='pik_capitalized_within_commitment', pik_rate=0.02,
                                                 when_capacity_exhausted='cash_pay_fallback'),
             'needs a facility with a commitment'),
            (lambda d: FAC(d)['interest'].update(cash_spread=-0.01), 'cash_spread'),
            (lambda d: FAC(d)['interest'].update(policy='pik_toggle_magic'), 'policy must be one of'),
            (lambda d: FAC(d).update(lender_participation=1.5), 'lender_participation'),
            (lambda d: FAC(d).update(maturity_year=0), 'maturity_year'),
            (lambda d: d['terms']['facilities'].append(copy.deepcopy(FAC(d))), 'duplicate facility id'),
            (lambda d: d.update(contract_schema_version='V0'), 'contract_schema_version'),
            (lambda d: d['version'].update(number=2), 'must name their parent'),
            (lambda d: d['version'].update(context='amendment'), 'effective_year (required for amendments)'),
        ]
        for edit, fragment in cases:
            with self.subTest(fragment):
                rejected(self, with_terms(minimal(), edit), fragment)

    def test_revolver_rules(self):
        rev = dict(id='rcf', type='revolver', principal=dict(opening_funded=30.0, commitment=20.0),
                   ranking=dict(repayment_priority=1, recovery_priority=1), lender_participation=0.0,
                   interest=dict(reference_rate='scenario_reference_rate', cash_spread=0.04,
                                 policy='cash_pay_only'),
                   maturity_year=3, amortization=dict(pct_of_original_per_year=0.1))
        e = rejected(self, with_terms(minimal(), lambda d: d['terms']['facilities'].append(rev)),
                     'opening_funded exceeds commitment', 'revolvers do not amortise')
        self.assertGreaterEqual(len(e.errors), 2)          # all problems reported together

    def test_covenant_rules_and_no_expressions(self):
        base = dict(id='lev', category='maintenance_covenant', metric='gross_leverage',
                    operator='<=', threshold=5.0, test_frequency='annual',
                    consequences=[dict(action='event_of_default')])
        add = lambda cov: with_terms(minimal(), lambda d: d['terms'].update(covenants=[cov]))  # noqa: E731
        ContractVersion(add(base))
        cases = [
            (dict(base, metric='debt_to_ebitda_custom'), 'metric must be one of'),
            (dict(base, threshold='debt / ebitda < 5'), 'no formulas or expressions'),
            (dict(base, operator='=='), 'operator must be one of'),
            (dict(base, category='early_warning'), 'early_warning is internal'),
            (dict(base, consequences=[]), 'must state its consequences'),
            (dict(base, consequences=[dict(action='notify_only')]), 'reserved for internal early warnings'),
            (dict(base, category='event_of_default', consequences=[dict(action='pricing_step_up', bps=50)]),
             'must include the event_of_default consequence'),
            (dict(base, threshold=dict(schedule=[dict(from_year=2, value=5.0)])), 'start at year 1'),
            (dict(base, consequences=[dict(action='pricing_step_up')]), 'needs "bps"'),
            (dict(base, consequences=[dict(action='run_python', code='x')]), 'action must be one of'),
            (dict(base, activation_condition=dict(condition='always', expression='x>1')), 'unknown parameter'),
            (dict(base, equity_cure=dict(allowed=False, max_uses_total=2)), 'allowed is false'),
            (dict(base, metric_definition=dict(registry_definition='net_leverage')), 'must equal metric'),
        ]
        for cov, fragment in cases:
            with self.subTest(fragment):
                rejected(self, add(cov), fragment)

    def test_provenance_issue_override_rules(self):
        doc = synthetic_document()
        cases = [
            (lambda d: d['provenance'][0].update(term_path='/terms/facilities/nope/x'), 'does not resolve'),
            (lambda d: d['provenance'][0].update(document_id='unknown-doc'), 'unknown document_id'),
            (lambda d: d['provenance'][0].update(extraction_confidence=1.2), 'extraction_confidence'),
            (lambda d: d['documents'][0].update(sha256='ABC'), 'sha256'),
            (lambda d: d['issues'][1].pop('resolution'), 'resolution (required when resolved)'),
            (lambda d: d['overrides'][0].update(value=0.01), 'does not equal the override value'),
            (lambda d: d['overrides'][0].update(reason=' '), 'reason must be non-empty'),
        ]
        for edit, fragment in cases:
            with self.subTest(fragment):
                rejected(self, with_terms(doc, edit), fragment)


class TestUnsupportedExecutionRefused(unittest.TestCase):
    def assertRefused(self, doc, fragment, **acks):
        c = ContractVersion(doc)                      # representable...
        with self.assertRaises(UnsupportedContractError) as ctx:
            contract_to_financing(c, 10, **acks)      # ...but never executed or approximated
        self.assertIn(fragment, str(ctx.exception))

    def test_unsupported_interest_policies(self):
        policies = {
            'conditional_pik_toggle': dict(pik_rate=0.03, toggle_condition='borrower_election',
                                           max_toggle_periods=2),
            'pik_capitalized_outside_commitment': dict(pik_rate=0.03),
            'pik_with_cash_fallback': dict(pik_rate=0.03, capitalization_restriction='leverage_above'),
        }
        for policy, params in policies.items():
            with self.subTest(policy):
                self.assertRefused(with_terms(minimal(), lambda d: FAC(d)['interest'].update(
                    policy=policy, **params)), f'interest policy {policy}')

    def test_revolver_pik_refused_under_decision_r1_term_loan_pik_supported(self):
        doc = synthetic_document()
        rev = doc['terms']['facilities'][0]
        rev['interest'].update(policy='scheduled_pik', pik_rate=0.02)
        self.assertRefused(doc, 'owner decision R1')
        within = synthetic_document()
        within['terms']['facilities'][0]['interest'].update(
            policy='pik_capitalized_within_commitment', pik_rate=0.02,
            when_capacity_exhausted='cash_pay_fallback')
        self.assertRefused(within, 'pik_capitalized_within_commitment', acknowledge_unexecuted_covenants=True)
        fin = contract_to_financing(synthetic(), 7, acknowledge_unexecuted_covenants=True)
        self.assertEqual([f['pik_rate'] for f in fin['facilities']], [0.0, 0.0, 0.02])

    def test_other_unsupported_provisions(self):
        cases = [
            (lambda d: FAC(d).update(fees=dict(origination_fee_pct=0.02)), 'origination fees'),
            (lambda d: FAC(d).update(fees=dict(amendment_fee_pct=0.01)), 'amendment fees'),
            (lambda d: FAC(d)['interest'].update(reference_rate='other_benchmark'), 'reference rate'),
            (lambda d: d['terms']['cash_sweep'].update(
                leverage_step_downs=[dict(leverage_at_or_below=3.0, pct=0.25)]), 'step-downs'),
            (lambda d: d['version'].update(context='amendment', effective_year=3), 'mid-investment amendments'),
        ]
        for edit, fragment in cases:
            with self.subTest(fragment):
                self.assertRefused(with_terms(minimal(), edit), fragment)
        rev = synthetic_document()
        rev['terms']['facilities'][0]['borrowing_availability'] = dict(type='borrowing_base', base_metric='eligible_receivables',
                                                                       advance_rate=0.8)
        self.assertRefused(rev, 'outside the approved F2 scope', acknowledge_unexecuted_covenants=True)

    def test_covenants_need_explicit_acknowledgement_and_timing_is_flagged(self):
        c = synthetic()
        problems, notes, _ = execution_problems(c)
        self.assertTrue(any('covenant(s) cannot be executed' in p for p in problems))
        by_id = {n['covenant_id']: n['reasons'] for n in notes}
        self.assertTrue(any('quarterly testing' in r for r in by_id['net_leverage_maintenance']))
        self.assertTrue(any('cure_period_days of 30 days' in r for r in by_id['net_leverage_maintenance']))
        self.assertEqual(len(by_id['min_ebitda_eod']), 1)          # annual: only "not implemented"
        self.assertRaises(UnsupportedContractError, contract_to_financing, c, 7)
        contract_to_financing(c, 7, acknowledge_unexecuted_covenants=True)

    def test_material_ambiguity_rejected_non_material_allowed(self):
        doc = synthetic_document()
        doc['issues'][0]['material'] = True                       # open + material
        self.assertRefused(doc, 'open material ambiguous issue i01', acknowledge_unexecuted_covenants=True)
        contract_to_financing(synthetic(), 7, acknowledge_unexecuted_covenants=True)  # i01 non-material
        missing = synthetic_document()
        missing['issues'].append(dict(id='i03', term_path='/terms/facilities/first_lien_tl/call_premium',
                                      kind='missing', material=True, status='open',
                                      description='Call protection schedule not found in the excerpt.'))
        self.assertRefused(missing, 'open material missing issue i03', acknowledge_unexecuted_covenants=True)


class TestImmutabilityAndFingerprints(unittest.TestCase):
    def test_immutable(self):
        c = synthetic()
        fp = c.version_fingerprint
        for name in ('terms', 'contract_id', '_doc', 'anything'):
            with self.subTest(name), self.assertRaises(AttributeError):
                setattr(c, name, None)
        with self.assertRaises(AttributeError):
            del c.terms
        doc = c.document()
        doc['terms']['facilities'][0]['interest']['cash_spread'] = 0.5
        terms = c.terms
        terms['facilities'].clear()
        self.assertEqual(c.terms['facilities'][0]['interest']['cash_spread'], 0.04)
        self.assertIs(copy.copy(c), c)
        self.assertIs(copy.deepcopy(c), c)
        self.assertRaises(TypeError, pickle.dumps, c)
        self.assertEqual(c.version_fingerprint, fp)
        self.assertFalse(ContractVersion.__new__(ContractVersion).is_valid)

    def test_stable_golden_fingerprints(self):
        """Pure canonical JSON + SHA-256: identical on every platform and run."""
        c = synthetic()
        self.assertEqual(c.terms_fingerprint,
                         '365e0b28efa24836e13aefba661fd1eb8d62dd7e5153caee5f6e676a7449267f')
        self.assertEqual(c.version_fingerprint,
                         '2a85a2e045d8d3091ba925b25cbd02e3fe0969aa5a87eac19209c04b27e45482')

    def test_normalization_is_idempotent(self):
        for c in (synthetic(), ContractVersion(minimal())):
            again = ContractVersion(c.document())
            self.assertEqual(again.document(), c.document())
            self.assertEqual(again.version_fingerprint, c.version_fingerprint)

    def test_normalization_makes_equivalent_documents_identical(self):
        a = ContractVersion(minimal())
        explicit = with_terms(minimal(), lambda d: (
            FAC(d)['interest'].update(rate_floor=0.0),
            FAC(d).update(fees=dict(origination_fee_pct=0), sweep_eligible=True),
            FAC(d)['principal'].update(opening_funded=100),            # int vs float
            d['terms'].update(covenants=[])))
        self.assertEqual(ContractVersion(explicit).terms_fingerprint, a.terms_fingerprint)

    def test_what_changes_which_fingerprint(self):
        base = synthetic()
        prov = synthetic_document()
        prov['provenance'][0]['extraction_confidence'] = 0.10     # informational only
        low = ContractVersion(prov)
        self.assertEqual(low.terms_fingerprint, base.terms_fingerprint)
        self.assertNotEqual(low.provenance_fingerprint, base.provenance_fingerprint)
        self.assertNotEqual(low.version_fingerprint, base.version_fingerprint)
        contract_to_financing(low, 7, acknowledge_unexecuted_covenants=True)  # confidence never blocks
        order = synthetic_document()
        order['terms']['facilities'].reverse()                    # draw order is economic
        self.assertNotEqual(ContractVersion(order).terms_fingerprint, base.terms_fingerprint)
        cov = synthetic_document()
        cov['terms']['covenants'].reverse()                       # covenant order is not
        self.assertEqual(ContractVersion(cov).terms_fingerprint, base.terms_fingerprint)


class TestProvenance(unittest.TestCase):
    def test_provenance_separate_from_terms(self):
        c = synthetic()
        recs = c.provenance_for('/terms/facilities/second_lien_tl/interest/policy')
        self.assertEqual(recs[0]['section'], '2.08(c)')
        self.assertIn('payable in kind', recs[0]['text'])
        self.assertNotIn('provenance', c.terms)
        fin = contract_to_financing(c, 7, acknowledge_unexecuted_covenants=True)
        self.assertNotIn('provenance', str(fin))

    def test_document_hash_verification(self):
        c = synthetic()
        with tempfile.TemporaryDirectory() as tmp:
            altered = Path(tmp) / 'ca.md'
            altered.write_text(DOCUMENT_FILES['ca-2026-001'].read_text().replace('4.50%', '4.75%'))
            problems = document_hash_problems(c, dict(DOCUMENT_FILES, **{'ca-2026-001': altered}))
            self.assertEqual(len(problems), 1)
            self.assertIn('does not match', problems[0])


if __name__ == '__main__':
    unittest.main()
