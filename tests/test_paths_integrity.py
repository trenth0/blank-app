"""V0.4.1 regression tests: V04-I01 (path and metadata integrity) and V04-I02
(path immutability). Fixed seeds; every scenario is synthetic."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

from credit_engine.paths import (MANIFEST_VERSION, PathSet, PathSetError, PathSetIntegrityError,
                                 evaluate_path, evaluate_paths, generate, load)
from credit_engine.paths.generator import canonical_json, sha256
from tests.helpers import UNITRANCHE, load as load_json
from tests.paths_helpers import assumptions, settings


def save(ps, tmp, name='set'):
    target = Path(tmp) / name
    ps.save(target)
    return target


def edit_json(path, fn):
    data = json.loads(path.read_text())
    fn(data)
    path.write_text(json.dumps(data, indent=2))


def rehash_manifest(directory):
    """Simulate a careless or partial rewrite: refresh file hashes and the binding."""
    m = json.loads((directory / 'manifest.json').read_text())
    for name in m['files']:
        m['files'][name] = hashlib.sha256((directory / name).read_bytes()).hexdigest()
    body = {k: v for k, v in m.items() if k != 'binding_fingerprint'}
    m['binding_fingerprint'] = sha256(canonical_json(body))
    (directory / 'manifest.json').write_text(json.dumps(m))


def refingerprint_inputs(directory):
    """Also recompute the input fingerprint inside metadata.json and the manifest."""
    meta = json.loads((directory / 'metadata.json').read_text())
    meta['input_fingerprint'] = sha256(canonical_json(meta['inputs']))
    (directory / 'metadata.json').write_text(json.dumps(meta))
    m = json.loads((directory / 'manifest.json').read_text())
    m['input_fingerprint'] = meta['input_fingerprint']
    (directory / 'manifest.json').write_text(json.dumps(m))
    rehash_manifest(directory)


class TestManifest(unittest.TestCase):
    def test_round_trip_and_identical_evaluation(self):
        a = assumptions()
        ps = generate(a, settings(path_count=40))
        with tempfile.TemporaryDirectory() as tmp:
            d = save(ps, tmp)
            manifest = json.loads((d / 'manifest.json').read_text())
            self.assertEqual(manifest['manifest_version'], MANIFEST_VERSION)
            self.assertEqual(manifest['input_fingerprint'], ps.metadata['input_fingerprint'])
            self.assertEqual(manifest['path_set_fingerprint'], ps.metadata['path_set_fingerprint'])
            self.assertEqual(set(manifest['files']), {'metadata.json', 'paths.npz'})
            loaded = load(d)
            for fin in (a['financing'], load_json(UNITRANCHE)['financing']):
                for pid in ps.path_ids:
                    r1, r2 = evaluate_path(ps, pid, fin), evaluate_path(loaded, pid, fin)
                    self.assertEqual(r1.rows, r2.rows)
                    self.assertEqual(r1.facility_rows, r2.facility_rows)

    def test_v04_set_without_manifest_rejected_clearly(self):
        ps = generate(assumptions(), settings(path_count=5))
        with tempfile.TemporaryDirectory() as tmp:
            d = save(ps, tmp)
            (d / 'manifest.json').unlink()
            with self.assertRaises(PathSetError) as ctx:
                load(d)
            self.assertIn('no manifest.json', str(ctx.exception))

    def test_manifest_version_and_binding(self):
        ps = generate(assumptions(), settings(path_count=5))
        with tempfile.TemporaryDirectory() as tmp:
            d = save(ps, tmp)
            edit_json(d / 'manifest.json', lambda m: m.update(path_count=6))
            with self.assertRaises(PathSetIntegrityError) as ctx:
                load(d)
            self.assertIn('binding fingerprint', str(ctx.exception))
            edit_json(d / 'manifest.json', lambda m: m.update(manifest_version='V0'))
            with self.assertRaises(PathSetIntegrityError) as ctx:
                load(d)
            self.assertIn('unsupported manifest_version', str(ctx.exception))


class TestEconomicInputTampering(unittest.TestCase):
    """Changing any stored economic input must fail loudly, never silently change results."""

    EDITS = {
        'opening cash': lambda m: m['inputs']['company'].update(opening_cash=99.0),
        'minimum cash': lambda m: m['inputs']['company'].update(minimum_cash=1.0),
        'recovery multiple': lambda m: m['inputs']['anchor_scenario']['definition']['recovery']
        .update(multiple=12.0),
        'tax rate': lambda m: m['inputs']['anchor_scenario']['definition']['operating']
        .update(cash_tax_rate=0.0),
        'refinancing spread': lambda m: m['inputs']['anchor_scenario']['definition']['market']
        ['refinancing'].update(spread=0.01),
        'volatility': lambda m: m['inputs']['settings']['volatility'].update(
            revenue=[0.3] * 7),
        'anchors': lambda m: m['inputs']['anchors']['revenue'].__setitem__(0, 120.0),
        'seed (redundant field)': lambda m: m.update(seed=1),
        'path count (redundant field)': lambda m: m.update(path_count=31),
    }

    def setUp(self):
        self.ps = generate(assumptions(), settings(path_count=30))

    def test_edit_detected_by_file_hash(self):
        for label, edit in self.EDITS.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                d = save(self.ps, tmp)
                edit_json(d / 'metadata.json', edit)
                with self.assertRaises(PathSetIntegrityError):
                    load(d)

    def test_edit_detected_by_input_fingerprint_even_after_rehashing_files(self):
        for label, edit in self.EDITS.items():
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp:
                d = save(self.ps, tmp)
                edit_json(d / 'metadata.json', edit)
                rehash_manifest(d)
                with self.assertRaises(PathSetIntegrityError) as ctx:
                    load(d)
                text = str(ctx.exception)
                self.assertTrue('input fingerprint' in text or 'differs from metadata' in text
                                or 'does not match metadata.json' in text, text)

    def test_consistent_rewrite_caught_when_it_affects_paths(self):
        """Even with every hash recomputed, inputs that shape the paths are
        re-derived from the stored innovations and must match the arrays.
        (A full rewrite of inputs that do not shape the paths, e.g. opening
        cash or the recovery multiple, together with every hash, cannot be
        detected by hashing: documented limitation.)"""
        with tempfile.TemporaryDirectory() as tmp:
            d = save(self.ps, tmp)
            edit_json(d / 'metadata.json', self.EDITS['volatility'])
            refingerprint_inputs(d)
            with self.assertRaises(PathSetIntegrityError) as ctx:
                load(d)
            self.assertIn('not consistent with the stored innovations', str(ctx.exception))
        with tempfile.TemporaryDirectory() as tmp:   # opening revenue drives anchors and growth
            d = save(self.ps, tmp)
            edit_json(d / 'metadata.json',
                      lambda m: m['inputs']['company'].update(opening_revenue=90.0))
            refingerprint_inputs(d)
            with self.assertRaises(PathSetIntegrityError) as ctx:
                load(d)
            self.assertIn('anchors do not match', str(ctx.exception))

    def test_anchor_rewrite_caught_by_rederivation(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = save(self.ps, tmp)
            edit_json(d / 'metadata.json', self.EDITS['anchors'])
            refingerprint_inputs(d)
            with self.assertRaises(PathSetIntegrityError) as ctx:
                load(d)
            self.assertIn('anchors do not match', str(ctx.exception))

    def test_invalid_stored_inputs_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = save(self.ps, tmp)
            edit_json(d / 'metadata.json', lambda m: m['inputs']['anchor_scenario']['definition']
                      ['operating'].update(cash_tax_rate=3.0))
            refingerprint_inputs(d)
            with self.assertRaises(PathSetIntegrityError) as ctx:
                load(d)
            self.assertIn('stored inputs invalid', str(ctx.exception))


class TestMixedAndMalformedSets(unittest.TestCase):
    def test_arrays_and_metadata_from_different_simulations(self):
        a = assumptions()
        one, two = generate(a, settings(path_count=20, seed=1)), generate(a, settings(path_count=20, seed=2))
        with tempfile.TemporaryDirectory() as tmp:
            d1, d2 = save(one, tmp, 'one'), save(two, tmp, 'two')
            (d1 / 'paths.npz').write_bytes((d2 / 'paths.npz').read_bytes())  # arrays from 'two'
            self.assertRaises(PathSetIntegrityError, load, d1)
            rehash_manifest(d1)
            with self.assertRaises(PathSetIntegrityError) as ctx:
                load(d1)
            self.assertIn('different simulations', str(ctx.exception))
            # whole manifest + metadata from 'two', arrays from 'one'
            d3 = save(one, tmp, 'three')
            for name in ('metadata.json', 'manifest.json'):
                (d3 / name).write_bytes((d2 / name).read_bytes())
            self.assertRaises(PathSetIntegrityError, load, d3)

    def test_invalid_dimensions_dtypes_ids_and_versions(self):
        ps = generate(assumptions(), settings(path_count=8))
        meta, arrays = ps.metadata, dict(ps.arrays)
        bad = dict(arrays, revenue=arrays['revenue'][:, :5])
        with self.assertRaises(PathSetIntegrityError) as ctx:
            PathSet(meta, bad, ps.path_ids)
        self.assertIn("'revenue' has shape", str(ctx.exception))
        with self.assertRaises(PathSetIntegrityError) as ctx:
            PathSet(meta, dict(arrays, margin_clipped=arrays['margin_clipped'].astype(np.int64)),
                    ps.path_ids)
        self.assertIn('dtype', str(ctx.exception))
        with self.assertRaises(PathSetIntegrityError) as ctx:
            PathSet(meta, arrays, ps.path_ids[::-1])
        self.assertIn('canonical sequence', str(ctx.exception))
        for key, value in (('schema_version', 'V9'), ('methodology_version', 'V9')):
            with self.assertRaises(PathSetIntegrityError):
                PathSet(dict(meta, **{key: value}), arrays, ps.path_ids)
        with self.assertRaises(PathSetIntegrityError):
            PathSet({k: v for k, v in meta.items() if k != 'inputs'}, arrays, ps.path_ids)

    def test_non_finite_and_out_of_range_values(self):
        ps = generate(assumptions(), settings(path_count=8))
        arrays = {k: np.array(v) for k, v in ps.arrays.items()}
        arrays['ebitda'][2, 3] = np.nan
        broken = PathSet(ps.metadata, arrays, ps.path_ids)   # structure fine, values not
        with self.assertRaises(PathSetIntegrityError) as ctx:
            broken.verify()
        self.assertIn('NaN or infinite', str(ctx.exception))
        arrays = {k: np.array(v) for k, v in ps.arrays.items()}
        arrays['rate_clipped'][0, 0] = 5
        with self.assertRaises(PathSetIntegrityError):
            PathSet(ps.metadata, arrays, ps.path_ids).verify()

    def test_extra_array_rejected(self):
        ps = generate(assumptions(), settings(path_count=4))
        with tempfile.TemporaryDirectory() as tmp:
            d = save(ps, tmp)
            with np.load(d / 'paths.npz', allow_pickle=False) as data:
                content = {k: np.array(data[k]) for k in data.files}
            content['surprise'] = np.zeros(3)
            np.savez_compressed(d / 'paths.npz', **content)
            rehash_manifest(d)
            with self.assertRaises(PathSetIntegrityError) as ctx:
                load(d)
            self.assertIn('unexpected arrays', str(ctx.exception))


class TestImmutability(unittest.TestCase):
    def test_metadata_is_a_copy_and_arrays_cannot_be_unlocked(self):
        ps = generate(assumptions(), settings(path_count=10))
        fp = ps.fingerprint()
        meta = ps.metadata
        meta['inputs']['company']['opening_cash'] = 1e9
        meta['inputs']['anchor_scenario']['definition']['recovery']['multiple'] = 99
        self.assertNotEqual(ps.metadata['inputs']['company']['opening_cash'], 1e9)
        for name, arr in ps.arrays.items():
            with self.assertRaises(ValueError):
                arr[0] = 0
            with self.assertRaises(ValueError):
                arr.setflags(write=True)           # immutable buffer
        with self.assertRaises(TypeError):
            ps.arrays['revenue'] = np.zeros(3)     # read-only mapping
        self.assertEqual(ps.fingerprint(), fp)
        ps.verify()

    def test_source_inputs_mutated_after_generation(self):
        a, cfg = assumptions(), settings(path_count=15)
        ps = generate(a, cfg)
        before = [evaluate_path(ps, pid, a['financing']).rows for pid in ps.path_ids]
        a['company']['opening_cash'] = 500.0
        a['scenarios']['base']['recovery']['multiple'] = 1.0
        a['scenarios']['base']['operating']['cash_tax_rate'] = 0.9
        cfg['volatility']['revenue'] = 0.9
        fin = copy.deepcopy(a['financing'])
        after = [evaluate_path(ps, pid, fin).rows for pid in ps.path_ids]
        self.assertEqual(before, after)
        ps.verify()

    def test_alternative_structures_leave_paths_and_inputs_unchanged(self):
        a = assumptions()
        ps = generate(a, settings(path_count=25))
        meta_before, fp_before = ps.metadata, ps.fingerprint()
        alt = load_json(UNITRANCHE)['financing']
        operating = {}
        for fin in (a['financing'], alt):
            for pid, result in evaluate_paths(ps, fin):
                ops = [(r['revenue'], r['ebitda'], r['reference_rate'], r['capex']) for r in result.rows]
                operating.setdefault(pid, ops)
                self.assertEqual(ops[:len(operating[pid])], operating[pid][:len(ops)])
            fin['facilities'][0]['cash_spread'] = 0.5   # caller mutates its own dict afterwards
        self.assertEqual(ps.metadata, meta_before)
        self.assertEqual(ps.fingerprint(), fp_before)

    def test_batch_verifies_at_boundaries_single_path_does_not_rehash(self):
        a = assumptions()
        ps = generate(a, settings(path_count=6))
        meta = ps.metadata
        meta['path_set_fingerprint'] = '0' * 64          # inconsistent in-memory set
        inconsistent = PathSet(meta, dict(ps.arrays), ps.path_ids)
        with self.assertRaises(PathSetIntegrityError):
            list(evaluate_paths(inconsistent, a['financing']))
        with mock.patch.object(PathSet, 'fingerprint', side_effect=AssertionError('rehashed')):
            evaluate_path(ps, 'P000002', a['financing'])   # no full-array hashing per path

    def test_save_refuses_inconsistent_set(self):
        ps = generate(assumptions(), settings(path_count=4))
        meta = ps.metadata
        meta['input_fingerprint'] = 'f' * 64
        with tempfile.TemporaryDirectory() as tmp:
            self.assertRaises(PathSetIntegrityError, PathSet(meta, dict(ps.arrays), ps.path_ids).save,
                              Path(tmp) / 'x')


if __name__ == '__main__':
    unittest.main()
