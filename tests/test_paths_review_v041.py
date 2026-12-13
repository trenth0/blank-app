"""Regression tests for the CHATGPT REVIEW of PR #7 (head 5bb1efb):
V041-R01 (integrity verification boundary) and V041-R02 (public immutability)."""
import copy
import pickle
import unittest
import warnings
from unittest import mock

import numpy as np

from credit_engine.paths import (PathSet, PathSetError, PathSetIntegrityError, evaluate_path,
                                 evaluate_paths, generate)
from tests.helpers import UNITRANCHE, load as load_json
from tests.paths_helpers import assumptions, settings


def rows(ps, financing, pid='P000003'):
    r = evaluate_path(ps, pid, financing)
    return r.rows, r.facility_rows


class TestR01VerificationBoundary(unittest.TestCase):
    def setUp(self):
        self.a = assumptions()
        self.ps = generate(self.a, settings(path_count=12))

    def test_every_creation_route_is_verified(self):
        self.assertTrue(self.ps.is_verified)
        rebuilt = PathSet(self.ps.metadata, dict(self.ps.arrays), self.ps.path_ids)
        self.assertTrue(rebuilt.is_verified)
        self.assertEqual(rows(rebuilt, self.a['financing']), rows(self.ps, self.a['financing']))

    def test_changed_economic_inputs_with_original_fingerprint_give_no_result(self):
        edits = {
            'recovery multiple': lambda m: m['inputs']['anchor_scenario']['definition']['recovery']
            .update(multiple=20.0),
            'opening cash': lambda m: m['inputs']['company'].update(opening_cash=500.0),
            'minimum cash': lambda m: m['inputs']['company'].update(minimum_cash=0.0),
            'tax rate': lambda m: m['inputs']['anchor_scenario']['definition']['operating']
            .update(cash_tax_rate=0.0),
            'refinancing market closed': lambda m: m['inputs']['anchor_scenario']['definition']
            ['market']['refinancing'].update(available=False),
            'path fingerprint swapped': lambda m: m.update(path_set_fingerprint='0' * 64),
        }
        for label, edit in edits.items():
            with self.subTest(label):
                meta = self.ps.metadata
                edit(meta)
                with self.assertRaises(PathSetIntegrityError):
                    tampered = PathSet(meta, dict(self.ps.arrays), self.ps.path_ids)
                    evaluate_path(tampered, 'P000001', self.a['financing'])  # never reached

    def test_objects_bypassing_the_constructor_are_refused(self):
        raw = PathSet.__new__(PathSet)
        self.assertFalse(raw.is_verified)
        with self.assertRaises(PathSetError):
            evaluate_path(raw, 'P000001', self.a['financing'])
        with self.assertRaises(Exception):
            list(evaluate_paths(raw, self.a['financing']))

    def test_copies_and_pickling(self):
        self.assertIs(copy.copy(self.ps), self.ps)
        self.assertIs(copy.deepcopy(self.ps), self.ps)
        with self.assertRaises(TypeError):
            pickle.dumps(self.ps)

    def test_no_rehash_per_path_but_batch_boundaries_verify(self):
        calls = []
        original = PathSet.integrity_problems

        def counting(self_):
            calls.append(1)
            return original(self_)
        with mock.patch.object(PathSet, 'integrity_problems', counting):
            for pid, _ in evaluate_paths(self.ps, self.a['financing']):
                pass
            self.assertEqual(len(calls), 2)                    # batch start and end only
            for pid in self.ps.path_ids:
                evaluate_path(self.ps, pid, self.a['financing'])
            self.assertEqual(len(calls), 2)                    # single paths: none


class TestR02PublicImmutability(unittest.TestCase):
    def setUp(self):
        self.a = assumptions()
        self.ps = generate(self.a, settings(path_count=12))
        self.fp = self.ps.fingerprint()
        self.meta = self.ps.metadata
        self.alt = load_json(UNITRANCHE)['financing']
        self.base_result = rows(self.ps, self.a['financing'])
        self.alt_result = rows(self.ps, self.alt)

    def assertUnchanged(self):
        self.assertEqual(self.ps.fingerprint(), self.fp)
        self.assertEqual(self.ps.metadata, self.meta)
        self.assertEqual(self.ps.path_ids[0], 'P000001')
        self.assertEqual(len(self.ps.path_ids), 12)
        self.assertEqual(rows(self.ps, self.a['financing']), self.base_result)
        self.assertEqual(rows(self.ps, self.alt), self.alt_result)
        self.ps.verify()

    def test_attribute_reassignment_rejected(self):
        for name, value in (('path_ids', ('X',)), ('arrays', {}), ('metadata', {}),
                            ('_path_ids', ('X',)), ('_scenario', {}), ('new_attr', 1)):
            with self.subTest(name), self.assertRaises(AttributeError):
                setattr(self.ps, name, value)
        with self.assertRaises(AttributeError):
            del self.ps.path_ids
        with self.assertRaises(TypeError):
            self.ps.arrays['revenue'] = np.zeros((12, 7))
        self.assertIsInstance(self.ps.path_ids, tuple)
        self.assertUnchanged()

    def test_array_header_mutation_cannot_reach_internal_arrays(self):
        for name in ('revenue', 'ebitda_margin', 'reference_rate', 'margin_clipped'):
            arr = self.ps.arrays[name]
            self.assertIsInstance(arr.base, bytes)           # no route to internal headers
            with warnings.catch_warnings():
                warnings.simplefilter('ignore', DeprecationWarning)
                for change in (lambda a: setattr(a, 'shape', (a.size,)),
                               lambda a: setattr(a, 'dtype', np.uint8)):
                    try:
                        change(arr)                          # allowed on the caller's header...
                    except (AttributeError, ValueError, TypeError):
                        pass                                 # ...or rejected by NumPy
            with self.assertRaises(ValueError):
                arr.setflags(write=True)
            with self.assertRaises(ValueError):
                arr.reshape(-1)[0] = 0
            fresh = self.ps.arrays[name]
            self.assertEqual(fresh.ndim, 2)
            self.assertNotEqual(fresh.dtype, np.uint8)
        self.assertUnchanged()

    def test_economic_metadata_changes_on_copies_and_alternative_financing(self):
        meta = self.ps.metadata
        meta['inputs']['company']['opening_cash'] = 1e6
        meta['inputs']['anchor_scenario']['definition']['recovery']['multiple'] = 0.0
        meta['path_set_fingerprint'] = 'x'
        for _ in range(2):
            for fin in (self.a['financing'], self.alt):
                for pid, _r in evaluate_paths(self.ps, fin):
                    pass
        self.alt['facilities'][0]['cash_spread'] = 0.9        # caller edits its own dict
        self.alt = load_json(UNITRANCHE)['financing']
        self.assertUnchanged()


class TestEdgeCampaignFindingRevolverPik(unittest.TestCase):
    """V0.4.1 edge campaign: PIK on a fully drawn revolver exceeded its commitment and
    failed reconciliation. Owner decision R1 (2026-12-13): option (a), rejected at input
    validation as a TEMPORARY supported-feature limitation; future support is to follow
    the submitted contractual provisions (DECISIONS.md R1)."""

    def test_revolver_pik_rejected_with_clear_message(self):
        from credit_engine import AssumptionError, validate_assumptions
        from tests.helpers import revolver, term_loan, v3
        a = v3(years=2, repay_revolver=False,
               facilities=[term_loan(), revolver(commitment=20.0, opening_principal=20.0,
                                                 pik_rate=0.03)])
        with self.assertRaises(AssumptionError) as ctx:
            validate_assumptions(a)
        self.assertIn('PIK on revolvers is not supported', str(ctx.exception))
        self.assertIn('temporary supported-feature limitation', str(ctx.exception))
        validate_assumptions(v3(facilities=[term_loan(pik_rate=0.03), revolver()]))  # term loans OK


if __name__ == '__main__':
    unittest.main()
