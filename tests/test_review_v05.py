"""Review cycle 1 for PR #9 (ChatGPT review of 1b32c50): V05-R01, V05-R02, V05-R03."""
import copy
import dataclasses
import json
import math
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from credit_engine.contracts.adapter import financing_to_contract
from credit_engine.paths import PathSet, derive_path_set, generate
from credit_engine.paths.generator import canonical_json, sha256
from credit_engine.risk import summarize_risk
from credit_engine.risk.compare import PairingError, classify_comparison
from credit_engine.risk.outcome_set import (OutcomeSet, OutcomeSetIntegrityError,
                                            evaluate_contract_outcomes, load_outcome_set)
from tests.paths_helpers import ZERO_VOL, assumptions, settings
from tests.risk_helpers import outcome, outcome_set

SETTINGS = dict(bootstrap_resamples=100)


def evaluated(n=8, seed=3, **overrides):
    a = assumptions()
    ps = generate(a, settings(path_count=n, seed=seed, **overrides))
    v = financing_to_contract(a['financing'], 'rev-001', a['forecast_years'])
    return a, ps, v, evaluate_contract_outcomes(ps, v)


class TestR01Determinism(unittest.TestCase):
    def test_single_stochastic_path_is_not_deterministic(self):
        _, _, _, os1 = evaluated(n=1)
        self.assertFalse(os1.metadata['deterministic_sample'])
        u = summarize_risk(os1, SETTINGS)['uncertainty']
        self.assertIsNotNone(u['borrower_horizon_default_frequency']['interval']['value'])
        self.assertEqual(u['borrower_expected_loss_se']['reason'], 'fewer_than_two_paths')
        self.assertNotEqual(u['bootstrap'].get('reason'), 'deterministic_sample')

    def test_zero_volatility_is_deterministic_for_one_or_many_paths(self):
        for n in (1, 5):
            with self.subTest(n=n):
                _, _, _, os_ = evaluated(n=n, volatility=ZERO_VOL)
                self.assertTrue(os_.metadata['deterministic_sample'])
                u = summarize_risk(os_, SETTINGS)['uncertainty']
                self.assertEqual(u['borrower_horizon_default_frequency']['interval']['reason'],
                                 'deterministic_sample')

    def test_one_stochastic_factor_is_enough(self):
        vol = dict(ZERO_VOL, ebitda_margin=0.02)
        _, _, _, os_ = evaluated(n=3, volatility=vol)
        self.assertFalse(os_.metadata['deterministic_sample'])

    def test_coincident_outcomes_do_not_make_a_sample_deterministic(self):
        # Identical outcomes on every path (e.g. no defaults anywhere) remain a sample.
        os_ = outcome_set([outcome('x') for _ in range(4)])
        u = summarize_risk(os_, SETTINGS)['uncertainty']
        freq = u['borrower_horizon_default_frequency']
        self.assertIsNotNone(freq['interval']['value'])
        self.assertIn('zero_events_upper_bound_only', freq['flags'])

    def test_deterministic_flag_with_differing_outcomes_refused(self):
        with self.assertRaises(OutcomeSetIntegrityError) as ctx:
            outcome_set([outcome('a'), outcome('b', 1, 10.0, 5.0)], deterministic=True)
        self.assertIn('deterministic_sample is true', str(ctx.exception))


def stub(os_, meta_changes=None, ids=None):
    meta = os_.metadata
    for k, v in (meta_changes or {}).items():
        meta[k] = v
    outs = os_.outcomes if ids is None else tuple(
        dataclasses.replace(o, path_id=i) for o, i in zip(os_.outcomes, ids))
    return SimpleNamespace(metadata=meta, outcomes=outs)


def same_arrays_other_inputs(ps):
    """A valid PathSet with the same arrays but different generation-input metadata
    (settings description changed, fingerprints recomputed, no lineage)."""
    meta = ps.metadata
    meta['inputs']['settings']['description'] = 'a different recorded description'
    meta['input_fingerprint'] = sha256(canonical_json(meta['inputs']))
    return PathSet(meta, ps.arrays, ps.path_ids)


class TestR02Pairing(unittest.TestCase):
    def test_same_arrays_different_generation_inputs_refused(self):
        _, ps, v, base = evaluated()
        other = same_arrays_other_inputs(ps)
        o2 = evaluate_contract_outcomes(other, v)
        self.assertEqual(o2.metadata['economic_inputs_fingerprint'],
                         base.metadata['economic_inputs_fingerprint'])
        with self.assertRaises(PairingError) as ctx:
            classify_comparison(base, o2)
        self.assertIn('path-set input fingerprints', str(ctx.exception))

    def test_unlinked_economic_change_refused(self):
        _, ps, v, base = evaluated()
        unrelated = derive_path_set(same_arrays_other_inputs(ps), {'company.minimum_cash': 5.0},
                                    'why', 'an-1')
        with self.assertRaises(PairingError) as ctx:
            classify_comparison(base, evaluate_contract_outcomes(unrelated, v))
        self.assertIn('lineage', str(ctx.exception))

    def test_linked_economic_changes_allowed(self):
        _, ps, v, base = evaluated()
        d1 = derive_path_set(ps, {'company.minimum_cash': 5.0}, 'r1', 'an-1')
        d2 = derive_path_set(ps, {'company.opening_cash': 30.0}, 'r2', 'an-1')
        o1, o2 = evaluate_contract_outcomes(d1, v), evaluate_contract_outcomes(d2, v)
        self.assertEqual(classify_comparison(base, o1)['kind'], 'economic_input')
        self.assertEqual(classify_comparison(o1, o2)['kind'], 'economic_input')  # siblings
        self.assertEqual(classify_comparison(base, base)['kind'], 'identical')

    def test_version_and_order_mismatch_refused(self):
        _, _, _, base = evaluated()
        for change in ({'risk_methodology_version': 'V05-RISK-0'},
                       {'engine_model_version': '0.2'}, {'format_version': 'V05-OUTCOMES-0'}):
            with self.subTest(change=change), self.assertRaises(PairingError):
                classify_comparison(base, stub(base, change))
        meta = base.metadata
        meta['path_set'] = dict(meta['path_set'], methodology_version='V04-PATHS-0')
        with self.assertRaises(PairingError):
            classify_comparison(base, SimpleNamespace(metadata=meta, outcomes=base.outcomes))
        meta = base.metadata
        meta['path_set'] = dict(meta['path_set'], path_set_fingerprint='0' * 64)
        with self.assertRaises(PairingError) as ctx:
            classify_comparison(base, SimpleNamespace(metadata=meta, outcomes=base.outcomes))
        self.assertIn('different path arrays', str(ctx.exception))
        ids = [o.path_id for o in base.outcomes][::-1]
        with self.assertRaises(PairingError) as ctx:
            classify_comparison(base, stub(base, ids=ids))
        self.assertIn('ordered path ids', str(ctx.exception))


class TestR03Validation(unittest.TestCase):
    def assertRefused(self, outs, fragment, **kw):
        with self.assertRaises(OutcomeSetIntegrityError) as ctx:
            outcome_set(outs, **kw)
        self.assertIn(fragment, str(ctx.exception))

    def test_empty_set_refused(self):
        self.assertRefused([], 'at least one path')

    def test_invalid_paths_refused(self):
        good = outcome('x', 2, 100.0, 40.0, share=0.5)
        cases = [
            (dataclasses.replace(good, default_year=3), 'default_year'),
            (dataclasses.replace(good, last_year=9, default_year=9), 'last_year'),
            (dataclasses.replace(good, default_type='covenant_default'), 'default_type'),
            (dataclasses.replace(good, claim_loss=10.0), 'claim loss != EAD - recovery'),
            (dataclasses.replace(good, borrower_ead=-1.0), 'finite non-negative'),
            (dataclasses.replace(good, recovery_value=math.nan), 'finite non-negative'),
            (dataclasses.replace(good, lender_ead=200.0), 'lender EAD exceeds'),
            (dataclasses.replace(outcome('y'), last_year=1), 'run to the horizon'),
            (dataclasses.replace(outcome('y'), claim_loss=5.0), 'non-zero on a path without'),
            (dataclasses.replace(good, facilities=()), 'facilities must be non-empty'),
            (dataclasses.replace(good, facilities=(dataclasses.replace(
                good.facilities[0], lender_share=1.5),)), 'lender_share'),
            (dataclasses.replace(good, facilities=(dataclasses.replace(
                good.facilities[0], ead=90.0, claim_loss=30.0, lender_ead=45.0,
                lender_claim_loss=15.0),)), 'sum of facility'),
            (dataclasses.replace(good, facilities=(dataclasses.replace(
                good.facilities[0], lender_ead=10.0),)), 'lender_ead != lender_share'),
        ]
        for bad, fragment in cases:
            with self.subTest(fragment=fragment):
                self.assertRefused([outcome('ok'), bad], fragment)

    def test_non_canonical_ids_and_versions_refused(self):
        os_ = outcome_set([outcome('a'), outcome('b')])
        outs = [dataclasses.replace(o, path_id=i) for o, i in zip(os_.outcomes, ('P1', 'P2'))]
        with self.assertRaises(OutcomeSetIntegrityError) as ctx:
            OutcomeSet(os_.metadata, outs)
        self.assertIn('canonical ordered sequence', str(ctx.exception))
        for key, val in (('risk_methodology_version', 'V05-RISK-0'),
                         ('engine_model_version', 'x'), ('horizon_years', 0)):
            meta = os_.metadata
            meta[key] = val
            with self.subTest(key=key), self.assertRaises(OutcomeSetIntegrityError):
                OutcomeSet(meta, os_.outcomes)

    def test_tampered_file_with_recomputed_hashes_refused(self):
        _, _, _, base = evaluated(n=20, seed=11)
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / 'o.json'
            base.save(f)
            doc = json.loads(f.read_text())
            rec = next(r for r in doc['outcomes'] if r['default_year'] is None)
            rec['claim_loss'] = 7.0                       # loss on a path without a default
            # recompute both hashes so only semantic validation can catch it
            outs = copy.deepcopy(doc['outcomes'])
            doc['outcomes_fingerprint'] = sha256(canonical_json(outs))
            doc['set_fingerprint'] = sha256(canonical_json(dict(
                metadata=doc['metadata'], outcomes_fingerprint=doc['outcomes_fingerprint'])))
            f.write_text(json.dumps(doc))
            with self.assertRaises(OutcomeSetIntegrityError) as ctx:
                load_outcome_set(f)
        self.assertIn('non-zero on a path without', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
