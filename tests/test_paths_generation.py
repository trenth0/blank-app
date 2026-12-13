"""V04-PATHS: generation, exactness, reproducibility, storage, IDs, bounds,
financing independence and V0.3 integration. Fixed seeds throughout."""
import copy
import json
import math
import tempfile
import unittest
from pathlib import Path

import numpy as np

from credit_engine import build_operating_path, check_result, forecast
from credit_engine.paths import (PathSetError, compute_diagnostics, evaluate_path, generate,
                                 load, operating_path, path_id, psd_factor)
from tests.helpers import UNITRANCHE, load as load_json
from tests.paths_helpers import INDEPENDENT, ZERO_VOL, assumptions, settings


class TestZeroVolatilityReproducesAnchors(unittest.TestCase):
    def test_every_scenario_exactly(self):
        a = assumptions()
        for name in a['scenarios']:
            ps = generate(a, settings(anchor_scenario=name, volatility=ZERO_VOL, path_count=3))
            deterministic = build_operating_path(a, a['scenarios'][name])
            for i in range(3):
                self.assertEqual(operating_path(ps, i), deterministic, name)  # exact equality

    def test_yearly_zero_volatility_and_financial_results(self):
        a = assumptions()
        zeros = [0.0] * a['forecast_years']
        ps = generate(a, settings(volatility={'revenue': zeros, 'ebitda_margin': zeros,
                                              'reference_rate': zeros}, path_count=2))
        stochastic = evaluate_path(ps, 'P000002', a['financing'])
        deterministic = forecast(a, 'base')
        self.assertEqual(stochastic.rows, deterministic.rows)
        self.assertEqual(stochastic.facility_rows, deterministic.facility_rows)


class TestFormulas(unittest.TestCase):
    """Recompute every stored value from stored innovations, by the documented formulas."""

    def test_recursion_and_transforms(self):
        a = assumptions()
        cfg = settings(path_count=50, persistence=0.7,
                       volatility={'revenue': [0.1, 0.2, 0.15, 0.1, 0.1, 0.1, 0.1],
                                   'ebitda_margin': 0.05, 'reference_rate': 0.02})
        ps = generate(a, cfg)
        arr, anchors = ps.arrays, ps.metadata['inputs']['anchors']
        lower = np.array(psd_factor(cfg['correlation'])[0])
        u = arr['innovations'] @ lower.T
        z = arr['latent_shocks']
        np.testing.assert_allclose(z[:, 0], u[:, 0], rtol=0, atol=1e-15)
        for t in range(1, 7):  # Z[t] depends only on Z[t-1] and year-t innovations: no look-ahead
            np.testing.assert_allclose(z[:, t], 0.7 * z[:, t - 1] + math.sqrt(1 - 0.49) * u[:, t],
                                       rtol=0, atol=1e-14)
        s_rev = np.array(cfg['volatility']['revenue'])
        expected_rev = np.array(anchors['revenue']) * np.exp(s_rev * z[:, :, 0] - s_rev ** 2 / 2)
        np.testing.assert_allclose(arr['revenue'], expected_rev, rtol=1e-15)
        raw_margin = np.array(anchors['ebitda_margin']) + 0.05 * z[:, :, 1]
        np.testing.assert_array_equal(arr['ebitda_margin'], np.clip(raw_margin, -0.5, 0.6))
        np.testing.assert_allclose(arr['ebitda'], arr['revenue'] * arr['ebitda_margin'], rtol=1e-15)
        growth_y1 = arr['revenue'][:, 0] / a['company']['opening_revenue'] - 1
        np.testing.assert_allclose(arr['revenue_growth'][:, 0], growth_y1, rtol=1e-15)
        np.testing.assert_allclose(arr['revenue_growth'][:, 3],
                                   arr['revenue'][:, 3] / arr['revenue'][:, 2] - 1, rtol=1e-15)

    def test_psd_factor_hand_calculation(self):
        """C = [[1, .6, -.2], [.6, 1, -.2], [-.2, -.2, 1]]:
        L11 = 1; L21 = .6; L22 = .8; L31 = -.2; L32 = (-.2 - (-.2)(.6)) / .8 = -.1;
        L33 = sqrt(1 - .04 - .01) = sqrt(.95)."""
        lower, rank = psd_factor([[1, .6, -.2], [.6, 1, -.2], [-.2, -.2, 1]])
        expected = [[1, 0, 0], [.6, .8, 0], [-.2, -.1, math.sqrt(.95)]]
        np.testing.assert_allclose(lower, expected, atol=1e-15)
        self.assertEqual(rank, 3)

    def test_singular_matrix_supported(self):
        """Perfectly correlated revenue and margin shocks (rank 2): latent shocks identical."""
        corr = [[1, 1, 0], [1, 1, 0], [0, 0, 1]]
        lower, rank = psd_factor(corr)
        self.assertEqual(rank, 2)
        ps = generate(assumptions(), settings(correlation=corr, path_count=200))
        z = ps.arrays['latent_shocks']
        np.testing.assert_allclose(z[:, :, 0], z[:, :, 1], atol=1e-15)
        self.assertEqual(ps.metadata['inputs']['settings']['correlation_rank'], 2)


class TestReproducibilityAndIds(unittest.TestCase):
    def test_same_seed_identical_different_seed_different(self):
        a = assumptions()
        p1, p2 = generate(a, settings(path_count=100)), generate(a, settings(path_count=100))
        self.assertEqual(p1.metadata['path_set_fingerprint'], p2.metadata['path_set_fingerprint'])
        for name in p1.arrays:
            np.testing.assert_array_equal(p1.arrays[name], p2.arrays[name])
        p3 = generate(a, settings(path_count=100, seed=1))
        self.assertNotEqual(p1.metadata['path_set_fingerprint'], p3.metadata['path_set_fingerprint'])

    def test_stable_ids_prefix_property(self):
        """Path P000037 is the same path whether 100 or 1,000 paths are generated."""
        a = assumptions()
        small, large = generate(a, settings(path_count=100)), generate(a, settings(path_count=1000))
        self.assertEqual(small.path_ids, large.path_ids[:100])
        for name in small.arrays:
            np.testing.assert_array_equal(small.arrays[name], large.arrays[name][:100])
        self.assertEqual((path_id(0), path_id(999)), ('P000001', 'P001000'))
        self.assertEqual(large.index_of('P000037'), 36)
        self.assertRaises(PathSetError, large.index_of, 'P999999')

    def test_input_fingerprint_tracks_inputs_not_financing(self):
        a = assumptions()
        other = copy.deepcopy(a)
        other['financing'] = load_json(UNITRANCHE)['financing']
        p1, p2 = generate(a, settings(path_count=10)), generate(other, settings(path_count=10))
        self.assertEqual(p1.metadata['input_fingerprint'], p2.metadata['input_fingerprint'])
        self.assertEqual(p1.metadata['path_set_fingerprint'], p2.metadata['path_set_fingerprint'])
        p3 = generate(a, settings(path_count=10, persistence=0.4))
        self.assertNotEqual(p1.metadata['input_fingerprint'], p3.metadata['input_fingerprint'])


class TestSaveLoad(unittest.TestCase):
    def test_round_trip_read_only_and_tamper_detection(self):
        a = assumptions()
        ps = generate(a, settings(path_count=50))
        with tempfile.TemporaryDirectory() as tmp:
            ps.save(tmp, diagnostics=compute_diagnostics(ps))
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()),
                             ['diagnostics.json', 'manifest.json', 'metadata.json', 'paths.npz'])
            loaded = load(tmp)
            self.assertEqual(loaded.path_ids, ps.path_ids)
            for name in ps.arrays:
                np.testing.assert_array_equal(loaded.arrays[name], ps.arrays[name])
                with self.assertRaises(ValueError):
                    loaded.arrays[name][0, 0] = 1  # read-only
            meta = json.loads((Path(tmp) / 'metadata.json').read_text())
            for key in ('seed', 'input_fingerprint', 'path_set_fingerprint', 'methodology_version',
                        'schema_version', 'forecast_years', 'saved_with', 'random_stream'):
                self.assertIn(key, meta)
            for key in ('anchors', 'settings', 'company', 'anchor_scenario'):
                self.assertIn(key, meta['inputs'])
            with np.load(Path(tmp) / 'paths.npz', allow_pickle=False) as data:
                self.assertTrue(all(data[k].dtype != object for k in data.files))
            self.assertRaises(PathSetError, ps.save, tmp)  # no accidental overwrite
            # tamper with one stored value -> fingerprint check fails on load
            with np.load(Path(tmp) / 'paths.npz', allow_pickle=False) as data:
                content = {k: np.array(data[k]) for k in data.files}
            content['revenue'][3, 2] += 1e-9
            np.savez_compressed(Path(tmp) / 'paths.npz', **content)
            self.assertRaises(PathSetError, load, tmp)

    def test_missing_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertRaises(PathSetError, load, tmp)


class TestBoundsAndNegativeMargins(unittest.TestCase):
    def test_clipping_flags_and_negative_ebitda(self):
        """Severe anchors (margin 15-20%) with 12-point margin volatility produce
        negative margins (allowed) and clipping at an upper bound of 25%."""
        a = assumptions()
        ps = generate(a, settings(anchor_scenario='severe', path_count=2000,
                                  volatility={'revenue': 0.1, 'ebitda_margin': 0.12,
                                              'reference_rate': 0.02},
                                  bounds={'ebitda_margin': [-0.3, 0.25],
                                          'reference_rate': [0.04, 0.2]}))
        m, flags = ps.arrays['ebitda_margin'], ps.arrays['margin_clipped']
        self.assertTrue((m < 0).any())
        self.assertTrue((ps.arrays['ebitda'] < 0).any())
        self.assertTrue((m >= -0.3).all() and (m <= 0.25).all())
        np.testing.assert_array_equal(m[flags == 1], 0.25)
        np.testing.assert_array_equal(m[flags == -1], -0.3)
        self.assertTrue((flags == 1).any() and (ps.arrays['rate_clipped'] == -1).any())
        d = compute_diagnostics(ps)
        y1 = d['by_year'][0]['ebitda_margin']
        self.assertAlmostEqual(y1['clipped_high_share'], float((flags[:, 0] == 1).mean()))
        self.assertLess(y1['mean_minus_anchor'], 0)  # clipping at 25% pulls the mean down
        # negative-EBITDA paths still run through V0.3 and reconcile
        neg = [pid for i, pid in enumerate(ps.path_ids) if (m[i] < 0).any()][:20]
        for pid in neg:
            evaluate_path(ps, pid, a['financing'])


class TestFinancingIndependenceAndIntegration(unittest.TestCase):
    def test_reuse_under_two_structures(self):
        a = assumptions()
        ps = generate(a, settings(path_count=200))
        before = ps.fingerprint()
        alt = load_json(UNITRANCHE)['financing']
        for pid in ps.path_ids:
            r1 = evaluate_path(ps, pid, a['financing'])       # raises if it fails to reconcile
            r2 = evaluate_path(ps, pid, alt)
            for x, y in zip(r1.rows, r2.rows):
                for k in ('revenue', 'ebitda', 'reference_rate', 'capex', 'working_capital'):
                    self.assertEqual(x[k], y[k])
        self.assertEqual(ps.fingerprint(), before)            # path set unchanged
        self.assertEqual(generate(a, settings(path_count=200)).fingerprint(), before)

    def test_evaluation_matches_engine_and_checks(self):
        a = assumptions()
        ps = generate(a, settings(path_count=5))
        result = evaluate_path(ps, 'P000003', a['financing'])
        self.assertEqual(result.scenario, 'P000003')
        self.assertEqual(len(result.rows), result.rows[-1]['year'])
        self.assertEqual(check_result(a, forecast(a, 'base')), [])
        bad = copy.deepcopy(a['financing'])
        bad['facilities'][0]['commitment'] = -1
        self.assertRaises(Exception, evaluate_path, ps, 'P000003', bad)


if __name__ == '__main__':
    unittest.main()
