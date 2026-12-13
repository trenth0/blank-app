"""V0.5.0: per-path outcome extraction and the immutable OutcomeSet."""
import copy
import json
import pickle
import tempfile
import unittest
from pathlib import Path

from credit_engine import forecast, load_assumptions
from credit_engine.contracts import UnsupportedContractError, financing_to_contract
from credit_engine.contracts.adapter import COMPLETE, PARTIAL, InvalidAcknowledgementError
from credit_engine.paths import generate
from credit_engine.risk import (OutcomeSetIntegrityError, evaluate_contract_outcomes,
                                extract_outcome, load_outcome_set)
from tests.contract_helpers import synthetic, synthetic_document
from tests.helpers import SHIPPED_ASSUMPTIONS, revolver, term_loan, v3
from tests.paths_helpers import ZERO_VOL, assumptions, settings


def refinanced_then_default(replacement_share):
    """V05_RISK_PROPOSAL T2/T3: lender holds 40% of a term loan that is refinanced
    in year 1; the borrower then defaults in year 2."""
    return v3(years=3, facilities=[term_loan('tl', 100.0, 0.05, maturity_year=1, lender_share=0.4,
                                             replacement=dict(lender_share=replacement_share))],
              operating=dict(ebitda_margin=[0.3, -0.5, -0.5]), refinancing=dict(max_leverage=10.0))


class TestExtraction(unittest.TestCase):
    def test_totals_match_engine_for_every_shipped_scenario(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        for name in a['scenarios']:
            with self.subTest(name):
                r = forecast(a, name)
                o = extract_outcome(name, r, a['forecast_years'])
                last = r.rows[-1]
                if not last['default_proxy']:
                    self.assertIsNone(o.default_year)
                    self.assertEqual((o.borrower_ead, o.claim_loss, o.lender_claim_loss), (0.0, 0.0, 0.0))
                    continue
                self.assertEqual(o.default_year, last['year'])
                self.assertEqual(o.default_type, last['default_type'])
                for mine, theirs in ((o.borrower_ead, 'exposure_at_default'), (o.claim_loss, 'claim_loss'),
                                     (o.principal_loss, 'principal_loss'),
                                     (o.recovery_value, 'recovery_value'),
                                     (o.lender_ead, 'lender_exposure_at_default'),
                                     (o.lender_claim_loss, 'lender_loss'),
                                     (o.lender_principal_loss, 'lender_principal_loss'),
                                     (o.lender_recovery_value, 'lender_recovery_value')):
                    self.assertAlmostEqual(mine, last[theirs], places=9, msg=theirs)
                for f in o.facilities:
                    self.assertAlmostEqual(f.claim_loss, f.ead - f.recovery_value, places=9)
                    self.assertLessEqual(f.principal_at_default, f.ead + 1e-12)

    def test_lender_exits_before_default(self):
        o = extract_outcome('T2', forecast(refinanced_then_default(0.0), 'test'), 3)
        self.assertEqual((o.default_year, o.default_type), (2, 'payment_default'))
        self.assertGreater(o.claim_loss, 0)
        self.assertEqual((o.lender_ead, o.lender_claim_loss), (0.0, 0.0))
        self.assertFalse(o.lender_exposed_at_default)
        self.assertEqual(o.lender_status, 'repaid')
        self.assertEqual(o.lender_original_exit_year, 1)
        self.assertEqual((o.lender_replacement_funded, o.lender_replacement_entry_year), (0.0, None))
        self.assertEqual(o.lender_opening_exposure, 40.0)

    def test_replacement_participation_is_a_new_investment(self):
        o = extract_outcome('T3', forecast(refinanced_then_default(0.25), 'test'), 3)
        self.assertAlmostEqual(o.lender_ead, 27.5)          # 25% of 100 principal + 10 unpaid interest
        self.assertAlmostEqual(o.lender_claim_loss, 27.5)
        self.assertAlmostEqual(o.lender_principal_at_default, 25.0)
        self.assertEqual((o.lender_original_exit_year, o.lender_replacement_entry_year), (1, 1))
        self.assertAlmostEqual(o.lender_replacement_funded, 25.0)
        cohorts = {f.facility_id: f.cohort for f in o.facilities}
        self.assertEqual(cohorts, {'tl': 'original', 'tl_r1': 'replacement'})
        original = next(f for f in o.facilities if f.facility_id == 'tl')
        self.assertEqual((original.lender_ead, original.closed_year, original.lender_funded), (0.0, 1, 40.0))

    def test_no_position_and_zero_exposure_default(self):
        a = v3(years=2, facilities=[term_loan('tl', 0.0, 0.05, lender_share=0.0)],
               company=dict(opening_cash=0.0, minimum_cash=5.0), operating=dict(ebitda_margin=-0.5))
        o = extract_outcome('Z', forecast(a, 'test'), 2)
        self.assertEqual(o.default_year, 1)                   # borrower runs out of cash
        self.assertEqual((o.borrower_ead, o.lender_ead), (0.0, 0.0))
        self.assertEqual(o.lender_status, 'no_position')
        self.assertFalse(o.lender_exposed_at_default)

    def test_revolver_outcome(self):
        a = v3(years=2, facilities=[revolver('rcf', 20.0, 0.04, lender_share=0.5)],
               company=dict(opening_cash=0.0, minimum_cash=5.0), operating=dict(ebitda_margin=-0.3))
        o = extract_outcome('R', forecast(a, 'test'), 2)
        self.assertTrue(o.defaulted)
        rcf = o.facilities[0]
        self.assertEqual((rcf.facility_type, rcf.cohort), ('revolver', 'original'))
        self.assertAlmostEqual(o.lender_ead, 0.5 * o.borrower_ead)


class TestOutcomeSet(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = assumptions()
        cls.ps = generate(cls.a, settings(path_count=60))
        cls.contract = financing_to_contract(cls.a['financing'], 'risk-test', 7)
        cls.os = evaluate_contract_outcomes(cls.ps, cls.contract)

    def test_matches_single_path_evaluation_and_paths_unchanged(self):
        from credit_engine.contracts import evaluate_contract_path
        fp = self.ps.metadata['path_set_fingerprint']
        for o in self.os.outcomes[:10]:
            r, _ = evaluate_contract_path(self.ps, o.path_id, self.contract)
            self.assertEqual(extract_outcome(o.path_id, r, 7), o)
        self.assertEqual(self.ps.verify(), fp)

    def test_metadata_traceability(self):
        m = self.os.metadata
        self.assertEqual(m['contract']['version_fingerprint'], self.contract.version_fingerprint)
        self.assertEqual(m['contract']['terms_fingerprint'], self.contract.terms_fingerprint)
        self.assertEqual(m['contract']['evaluation_scope'], COMPLETE)
        self.assertEqual(m['path_set']['path_set_fingerprint'], self.ps.metadata['path_set_fingerprint'])
        self.assertEqual(m['path_set']['input_fingerprint'], self.ps.metadata['input_fingerprint'])
        self.assertEqual(len(m['economic_inputs_fingerprint']), 64)
        self.assertFalse(m['deterministic_sample'])
        self.assertIn('NOT calibrated', m['label'])
        self.assertIn('F3', m['decisions_in_force']['open_conventions'])
        self.assertEqual(m['decisions_in_force']['tax_loss_mode'], 'legacy_none')
        self.assertEqual([o.path_id for o in self.os.outcomes], list(self.ps.path_ids))

    def test_reproducible_fingerprints(self):
        again = evaluate_contract_outcomes(self.ps, self.contract)
        self.assertEqual(again.outcomes_fingerprint, self.os.outcomes_fingerprint)
        self.assertEqual(again.set_fingerprint, self.os.set_fingerprint)

    def test_immutable(self):
        for name in ('outcomes', '_outcomes', 'metadata', 'anything'):
            with self.subTest(name), self.assertRaises(AttributeError):
                setattr(self.os, name, None)
        with self.assertRaises(AttributeError):
            del self.os._outcomes
        meta = self.os.metadata
        meta['path_count'] = 0
        self.assertEqual(self.os.metadata['path_count'], 60)
        self.assertIs(copy.deepcopy(self.os), self.os)
        self.assertRaises(TypeError, pickle.dumps, self.os)
        with self.assertRaises(Exception):                 # frozen dataclass
            self.os.outcomes[0].claim_loss = 0.0

    def test_save_load_and_tamper_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = self.os.save(Path(tmp) / 'outcomes.json')
            loaded = load_outcome_set(path)
            self.assertEqual(loaded.outcomes, self.os.outcomes)
            self.assertEqual(loaded.set_fingerprint, self.os.set_fingerprint)
            doc = json.loads(path.read_text())
            victim = next(r for r in doc['outcomes'] if r['default_year'] is not None)
            victim['borrower_ead'] += 1.0      # semantic checks catch it first (V05-R03)
            path.write_text(json.dumps(doc))
            with self.assertRaises(OutcomeSetIntegrityError):
                load_outcome_set(path)
            # A semantically valid change is still caught by the outcomes fingerprint.
            doc = json.loads(self.os.save(Path(tmp) / 'o1.json').read_text())
            victim = next(r for r in doc['outcomes'] if r['default_year'] is not None)
            victim['distributable_value'] += 1.0
            (Path(tmp) / 'o1.json').write_text(json.dumps(doc))
            with self.assertRaises(OutcomeSetIntegrityError) as ctx:
                load_outcome_set(Path(tmp) / 'o1.json')
            self.assertIn('outcomes fingerprint', str(ctx.exception))
            doc = json.loads(self.os.save(Path(tmp) / 'o2.json').read_text())
            doc['metadata']['contract']['evaluation_scope'] = PARTIAL
            (Path(tmp) / 'o2.json').write_text(json.dumps(doc))
            with self.assertRaises(OutcomeSetIntegrityError):
                load_outcome_set(Path(tmp) / 'o2.json')
            (Path(tmp) / 'o3.json').write_text('{"metadata": {}}')
            self.assertRaises(OutcomeSetIntegrityError, load_outcome_set, Path(tmp) / 'o3.json')

    def test_deterministic_sample_flag(self):
        ps = generate(self.a, settings(path_count=5, volatility=ZERO_VOL))
        os_ = evaluate_contract_outcomes(ps, self.contract)
        self.assertTrue(os_.metadata['deterministic_sample'])
        self.assertEqual(len({o.claim_loss for o in os_.outcomes}), 1)

    def test_contract_gate_and_partial_scope(self):
        ps = generate(self.a, settings(path_count=5))
        doc = synthetic_document()
        doc['terms']['facilities'][0]['interest'].update(policy='scheduled_pik', pik_rate=0.02)
        from credit_engine.contracts import ContractVersion
        with self.assertRaises(UnsupportedContractError):
            evaluate_contract_outcomes(ps, ContractVersion(doc), acknowledge_unexecuted_covenants=True)
        self.assertRaises(UnsupportedContractError, evaluate_contract_outcomes, ps, synthetic())
        for bad in ('true', 1, None):
            with self.assertRaises(InvalidAcknowledgementError):
                evaluate_contract_outcomes(ps, synthetic(), acknowledge_unexecuted_covenants=bad)
        partial = evaluate_contract_outcomes(ps, synthetic(), acknowledge_unexecuted_covenants=True)
        self.assertEqual(partial.metadata['contract']['evaluation_scope'], PARTIAL)
        self.assertTrue(partial.metadata['contract']['scope_limitations'])


if __name__ == '__main__':
    unittest.main()
