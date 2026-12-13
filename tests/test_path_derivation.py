"""V0.5.4: derived verified path sets (lineage) and comparison classification."""
import copy
import tempfile
import unittest

import numpy as np

from credit_engine.contracts.adapter import financing_to_contract
from credit_engine.contracts.changes import ChangeRequest, apply_change
from credit_engine.economics import path_set_economic_fingerprint
from credit_engine.paths import (DerivationError, PathSet, PathSetIntegrityError,
                                 derive_path_set, evaluate_path, generate, load)
from credit_engine.risk.compare import PairingError, classify_comparison
from credit_engine.risk.outcome_set import evaluate_contract_outcomes
from tests.paths_helpers import assumptions, settings

NOL = {'mode': 'carryforward', 'opening_balance': 5.0, 'utilization_cap_pct': 0.8,
       'expiry_years': None}


def base(n=12, seed=3):
    a = assumptions()
    return a, generate(a, settings(path_count=n, seed=seed))


class TestDerive(unittest.TestCase):
    def test_same_arrays_new_inputs_and_lineage(self):
        a, ps = base()
        parent_meta = ps.metadata
        d = derive_path_set(ps, {'company.opening_cash': 40.0,
                                 'company.tax_loss_carryforward': NOL}, 'reconciled S&U', 'an-1')
        meta = d.metadata
        self.assertEqual(meta['path_set_fingerprint'], parent_meta['path_set_fingerprint'])
        self.assertNotEqual(meta['input_fingerprint'], parent_meta['input_fingerprint'])
        for name in ps.arrays:
            self.assertTrue(np.array_equal(ps.arrays[name], d.arrays[name]), name)
        self.assertEqual(meta['inputs']['company']['opening_cash'], 40.0)
        self.assertEqual(meta['lineage']['parent_input_fingerprint'],
                         parent_meta['input_fingerprint'])
        self.assertEqual(meta['lineage']['analyst'], 'an-1')
        self.assertIsNone(meta['lineage']['parent_lineage'])
        self.assertEqual(ps.metadata, parent_meta)           # parent untouched
        self.assertEqual(d.company.opening_cash, 40.0)
        self.assertEqual(d.company.tax_loss.mode, 'carryforward')
        # Evaluation reads the new inputs on the old paths.
        r0 = evaluate_path(ps, 'P000001', a['financing'])
        r1 = evaluate_path(d, 'P000001', a['financing'])
        self.assertEqual(r0.rows[0]['revenue'], r1.rows[0]['revenue'])
        self.assertEqual(r1.rows[0]['opening_cash'], 40.0)

    def test_chain_and_round_trip(self):
        _, ps = base()
        d1 = derive_path_set(ps, {'company.minimum_cash': 5.0}, 'r1', 'an-1')
        rec = copy.deepcopy(d1.metadata['inputs']['anchor_scenario']['definition']['recovery'])
        rec['multiple'] = rec['multiple'] - 0.5
        d2 = derive_path_set(d1, {'scenario.recovery': rec}, 'r2', 'an-2')
        self.assertEqual(d2.metadata['lineage']['parent_lineage'], d1.metadata['lineage'])
        with tempfile.TemporaryDirectory() as tmp:
            d2.save(tmp)
            again = load(tmp)
        for key in ('lineage', 'inputs', 'input_fingerprint', 'path_set_fingerprint'):
            self.assertEqual(again.metadata[key], d2.metadata[key], key)

    def test_refused_changes(self):
        _, ps = base()
        cases = [({'company.opening_revenue': 120.0}, 'cannot change without regenerating'),
                 ({'scenario.operating': {}}, 'cannot change without regenerating'),
                 ({'scenario.market.reference_rate': 0.03}, 'cannot change without regenerating'),
                 ({}, 'non-empty'),
                 ({'company.opening_cash': ps.metadata['inputs']['company']['opening_cash']},
                  'unchanged')]
        for changes, fragment in cases:
            with self.subTest(changes=changes):
                with self.assertRaises(DerivationError) as ctx:
                    derive_path_set(ps, changes, 'why', 'an-1')
                self.assertIn(fragment, str(ctx.exception))
        self.assertRaises(DerivationError, derive_path_set, ps, {'company.minimum_cash': 1.0},
                          ' ', 'an-1')
        with self.assertRaises(PathSetIntegrityError):     # invalid values still rejected
            derive_path_set(ps, {'company.minimum_cash': -1.0}, 'why', 'an-1')

    def test_forged_lineage_detected(self):
        _, ps = base()
        d = derive_path_set(ps, {'company.minimum_cash': 5.0}, 'why', 'an-1')
        meta = d.metadata
        meta['lineage']['parent_path_set_fingerprint'] = '0' * 64
        with self.assertRaises(PathSetIntegrityError) as ctx:
            PathSet(meta, d.arrays, d.path_ids)
        self.assertIn('reuse its parent', str(ctx.exception))
        meta = d.metadata
        meta['lineage']['changes'] = {'company.opening_revenue': 1.0}
        self.assertRaises(PathSetIntegrityError, PathSet, meta, d.arrays, d.path_ids)
        # Arrays from another simulation cannot be attached to the derived metadata.
        _, other = base(seed=4)
        self.assertRaises(PathSetIntegrityError, PathSet, d.metadata, other.arrays,
                          other.path_ids)


class TestComparison(unittest.TestCase):
    def test_classification(self):
        a, ps = base(n=10)
        v1 = financing_to_contract(a['financing'], 'cmp-001', a['forecast_years'])
        fid = v1.terms['facilities'][0]['id']
        spread = v1.terms['facilities'][0]['interest']['cash_spread']
        v2 = apply_change(v1, ChangeRequest('set_facility_term', 'wider', 'an-1', facility_id=fid,
                                            field='interest/cash_spread',
                                            value=spread + 0.01)).after
        d = derive_path_set(ps, {'company.tax_loss_carryforward': NOL}, 'F1 inputs', 'an-1')
        o11 = evaluate_contract_outcomes(ps, v1)
        o12 = evaluate_contract_outcomes(ps, v2)
        o21 = evaluate_contract_outcomes(d, v1)
        o22 = evaluate_contract_outcomes(d, v2)
        self.assertEqual(classify_comparison(o11, o12)['kind'], 'pure_contract')
        self.assertEqual(classify_comparison(o11, o21)['kind'], 'economic_input')
        self.assertEqual(classify_comparison(o11, o22)['kind'], 'contract_and_economic_input')
        self.assertEqual(classify_comparison(o11, o11)['kind'], 'identical')
        self.assertEqual(o21.metadata['path_set']['lineage']['reason'], 'F1 inputs')
        self.assertNotEqual(o11.metadata['economic_inputs_fingerprint'],
                            path_set_economic_fingerprint(d))
        _, other = base(n=10, seed=99)
        with self.assertRaises(PairingError):
            classify_comparison(o11, evaluate_contract_outcomes(other, v1))


if __name__ == '__main__':
    unittest.main()
