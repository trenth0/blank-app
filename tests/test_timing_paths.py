"""V065 T3: intra-year stochastic paths (V065-PATHS-1). Synthetic data only."""
import itertools
import json
import shutil
import tempfile
import unittest
from pathlib import Path

import numpy as np

from credit_engine.paths import generate
from credit_engine.paths.generator import stream
from credit_engine.timing import subannual_paths as sp
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.feed import path_feed
from credit_engine.timing.operating import allocate_operating
from credit_engine.timing.projection import (ProjectionInfeasible, project_box_aggregate,
                                             project_simplex)
from credit_engine.timing.time_grid import TimeGrid
from tests.paths_helpers import assumptions, settings
from tests.timing_helpers import time_grid_block

VOL = dict(schema_version='V065-PATHS-1',
           volatility=dict(revenue=0.04, ebitda_margin=0.03, reference_rate=0.005),
           persistence=0.6, correlation='annual_default')
EXTREME = dict(schema_version='V065-PATHS-1',
               volatility=dict(revenue=1.0, ebitda_margin=1.0, reference_rate=0.5),
               persistence=0.95, correlation=[[1, 0.9, -0.5], [0.9, 1, -0.5], [-0.5, -0.5, 1]])
_PARENTS = {}


def parent(n=40, **kw):
    key = (n, json.dumps(kw, sort_keys=True))
    if key not in _PARENTS:
        _PARENTS[key] = generate(assumptions(), settings(path_count=n, **kw))
    return _PARENTS[key]


def grid(**kw):
    return TimeGrid(time_grid_block(**kw))


# ------------------------------------------------------------------ brute-force references
def brute_simplex(v):
    best = None
    n = len(v)
    for r in range(1, n + 1):
        for S in itertools.combinations(range(n), r):
            shift = (sum(v[i] for i in S) - 1.0) / r
            x = [0.0] * n
            for i in S:
                x[i] = v[i] - shift
            if min(x) < -1e-12:
                continue
            d = sum((a - b) ** 2 for a, b in zip(x, v))
            if best is None or d < best[0] - 1e-15:
                best = (d, x)
    return best[1]


def brute_box(v, a, lo, hi, target):
    best = None
    n = len(v)
    for assign in itertools.product((-1, 0, 1), repeat=n):
        free = [i for i in range(n) if assign[i] == 0]
        fixed = sum(a[i] * (lo if assign[i] == -1 else hi) for i in range(n) if assign[i])
        x = [lo if s == -1 else hi if s == 1 else None for s in assign]
        if free:
            den = sum(a[i] ** 2 for i in free)
            if den == 0:
                continue
            lam = (sum(a[i] * v[i] for i in free) + fixed - target) / den
            for i in free:
                x[i] = v[i] - lam * a[i]
        if any(not lo - 1e-12 <= xi <= hi + 1e-12 for xi in x):
            continue
        if abs(sum(ai * xi for ai, xi in zip(a, x)) - target) > 1e-10:
            continue
        d = sum((xi - vi) ** 2 for xi, vi in zip(x, v))
        if best is None or d < best[0] - 1e-14:
            best = (d, x)
    return best[1]


class TestProjection(unittest.TestCase):
    def test_simplex_against_brute_force(self):
        rng = np.random.default_rng(7)
        for _ in range(300):
            n = int(rng.integers(1, 6))
            v = rng.normal(0.2, 0.6, n)
            got = project_simplex(v[None, :])[0]
            self.assertTrue(np.allclose(got, brute_simplex(list(v)), atol=1e-12))
            self.assertAlmostEqual(got.sum(), 1.0, places=14)
            self.assertTrue(np.all(got >= 0))

    def test_simplex_identity_on_the_simplex(self):
        w = np.array([[0.1, 0.2, 0.3, 0.4]])
        self.assertTrue(np.allclose(project_simplex(w), w, atol=1e-16))

    def test_box_aggregate_hand_cases(self):
        x, lam, b = project_box_aggregate([[0.3, 0.3]], [[0.5, 0.5]], 0.0, 0.25, [0.2])
        self.assertTrue(np.allclose(x, [[0.2, 0.2]]))
        self.assertAlmostEqual(lam[0], 0.2)
        x, _, b = project_box_aggregate([[0.1, 0.5]], [[0.5, 0.5]], 0.0, 0.3, [0.2])
        self.assertTrue(np.allclose(x, [[0.1, 0.3]], atol=1e-12))
        self.assertEqual(b.tolist(), [[0, 1]])

    def test_box_aggregate_against_brute_force(self):
        rng = np.random.default_rng(11)
        for _ in range(300):
            n = int(rng.integers(1, 5))
            v = rng.normal(0.1, 0.3, n)
            a = rng.random(n) + 0.05
            a = a / a.sum()
            lo, hi = -0.2, 0.35
            target = float(rng.uniform(lo, hi))
            x, _, _ = project_box_aggregate(v[None], a[None], lo, hi, [target])
            ref = brute_box(list(v), list(a), lo, hi, target)
            self.assertTrue(np.allclose(x[0], ref, atol=1e-9), (v, a, target, x, ref))
            self.assertLessEqual(abs(float(a @ x[0]) - target), 1e-12)

    def test_infeasible_and_zero_weight(self):
        with self.assertRaises(ProjectionInfeasible):
            project_box_aggregate([[0.1, 0.2]], [[0.5, 0.5]], 0.0, 0.3, [0.31])
        with self.assertRaises(ProjectionInfeasible):
            project_box_aggregate([[0.1, 0.2]], [[0.0, 0.0]], 0.0, 0.3, [0.1])
        x, _, b = project_box_aggregate([[0.1, 0.2, 9.0]], [[0.5, 0.5, 0.0]], 0.0, 0.3, [0.15])
        self.assertTrue(np.isnan(x[0, 2]))
        self.assertEqual(int(b[0, 2]), 0)
        self.assertTrue(np.allclose(x[0, :2], [0.1, 0.2]))

    def test_target_exactly_at_a_bound(self):
        x, _, b = project_box_aggregate([[0.9, -0.4, 0.2]], [[0.2, 0.3, 0.5]], -0.1, 0.3, [0.3])
        self.assertTrue(np.allclose(x, 0.3))
        self.assertTrue(np.all(b == 1))


class TestZeroVolatilityReproducesT2(unittest.TestCase):
    def test_every_path_matches_deterministic_allocation(self):
        for g in (grid(), grid(closing_date='2027-03-18', horizon_end_date='2031-07-01'),
                  grid(closing_date='2027-08-15', horizon_end_date='2030-02-11',
                       fiscal_year_end_month=6)):
            ps = parent(6)
            sub = sp.generate_subannual(ps, g, None)
            arr = sub.arrays
            for i in range(6):
                feed = path_feed(sub, ps, g, i)
                comp = ps.metadata['inputs']['company']
                ref = allocate_operating(ps.operating_path(i), g, comp['opening_cash'],
                                         comp['minimum_cash'])
                for a, b in zip(feed.allocation.months, ref.months):
                    for name in ('revenue', 'ebitda'):
                        self.assertAlmostEqual(a.value(name), b.value(name),
                                               delta=1e-12 * max(1, abs(b.value(name))))
                    self.assertEqual([v for k, v in a.values if k not in ('revenue', 'ebitda')],
                                     [v for k, v in b.values if k not in ('revenue', 'ebitda')])
                annual_rates = ps.arrays['reference_rate'][i]
                for y in range(len(sub.fiscal_years)):
                    self.assertTrue(np.all(arr['reference_rate'][i, y] == annual_rates[y]))
                    self.assertTrue(np.all(arr['ebitda_margin'][i, y]
                                           == ps.arrays['ebitda_margin'][i, y]))
            d = sp.diagnostics(sub)
            self.assertEqual(d['projection']['active_month_share_at_zero'], 0.0)
            self.assertEqual(d['projection']['mean_share_bias_max_abs'], 0.0)


class TestAggregationAndBounds(unittest.TestCase):
    def check_exact(self, sub, ps):
        arr = sub.arrays
        years = len(sub.fiscal_years)
        R = ps.arrays['revenue'][:, :years]
        M = ps.arrays['ebitda_margin'][:, :years]
        r = ps.arrays['reference_rate'][:, :years]
        days = np.array([[m['days'] for m in y['months']] for y in sub.metadata['layout']], float)
        share = days / days.sum(axis=1, keepdims=True)
        np.testing.assert_allclose(arr['revenue'].sum(axis=2), R, rtol=1e-12)
        np.testing.assert_allclose(arr['ebitda'].sum(axis=2), R * M, rtol=1e-12, atol=1e-12)
        np.testing.assert_allclose((arr['reference_rate'] * share).sum(axis=2), r, atol=1e-12)
        self.assertTrue(np.all(arr['revenue_share'] >= 0))
        (mlo, mhi), (rlo, rhi) = (ps.metadata['inputs']['settings']['bounds'][f]
                                  for f in ('ebitda_margin', 'reference_rate'))
        m = arr['ebitda_margin'][~np.isnan(arr['ebitda_margin'])]
        self.assertTrue(np.all((m >= mlo) & (m <= mhi)))
        self.assertTrue(np.all((arr['reference_rate'] >= rlo) & (arr['reference_rate'] <= rhi)))
        # the parent's annual arrays are untouched by construction
        self.assertEqual(ps.fingerprint(), ps.metadata['path_set_fingerprint'])

    def test_high_volatility_leap_year_stubs_and_fiscal_year_end(self):
        ps = parent(60)
        for g in (grid(closing_date='2027-03-18', horizon_end_date='2032-07-01'),
                  grid(closing_date='2027-11-30', horizon_end_date='2029-03-01',
                       fiscal_year_end_month=2)):
            sub = sp.generate_subannual(ps, g, EXTREME)
            self.check_exact(sub, ps)
            d = sp.diagnostics(sub)
            self.assertGreater(d['projection']['active_month_share_at_zero'], 0.0)
            self.assertGreater(d['projection']['rate_at_lower'], 0.0)
        leap = [y for y in sub.metadata['layout'] if y['fiscal_year'] == 2028][0]
        self.assertEqual(leap['days'], 366)            # Mar 2027 - Feb 2028 contains 29 Feb

    def test_zero_weight_months_stay_zero(self):
        w = [0.0, 0.0, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1]
        g = grid(horizon_end_date='2030-01-01',
                 operating=dict(seasonality=dict(revenue=dict(granularity='monthly', weights=w))))
        ps = parent(50)
        sub = sp.generate_subannual(ps, g, EXTREME)
        self.check_exact(sub, ps)
        arr = sub.arrays
        self.assertTrue(np.all(arr['revenue'][:, :, :2] == 0))
        self.assertTrue(np.all(arr['ebitda'][:, :, :2] == 0))
        self.assertTrue(np.all(np.isnan(arr['ebitda_margin'][:, :, :2])))

    def test_extreme_anchors_at_the_hard_bounds_and_zero_revenue(self):
        n, years = 30, 2
        rng = stream(5, 3)
        eps = rng.standard_normal((n, years, 12, 3))
        layout = sp.layout_for(grid(horizon_end_date='2029-01-01'))
        cfg = sp.validate_intra_settings(EXTREME, settings())
        annual = dict(revenue=np.tile([100.0, 0.0], (n, 1)),
                      ebitda_margin=np.tile([0.6, -0.5], (n, 1)),
                      reference_rate=np.tile([0.0, 0.2], (n, 1)))
        bounds = {'ebitda_margin': (-0.5, 0.6), 'reference_rate': (0.0, 0.2)}
        out = sp.derive_arrays(eps, annual, cfg, layout, bounds)
        m0 = out['ebitda_margin'][:, 0]
        self.assertTrue(np.all(np.isnan(m0) | np.isclose(m0, 0.6, rtol=0, atol=1e-12)))
        self.assertTrue(np.allclose(out['ebitda'][:, 0].sum(axis=1), 60.0, rtol=1e-12))
        self.assertTrue(np.all(out['revenue'][:, 1] == 0))                  # zero revenue year
        self.assertTrue(np.all(out['ebitda'][:, 1] == 0))
        self.assertTrue(np.all(np.isnan(out['ebitda_margin'][:, 1])))
        self.assertTrue(np.all(out['reference_rate'][:, 0] == 0.0))
        self.assertTrue(np.all(out['reference_rate'][:, 1] == 0.2))
        with self.assertRaises(ProjectionInfeasible):                       # outside the bounds
            sp.derive_arrays(eps, dict(annual, ebitda_margin=np.tile([0.61, 0.1], (n, 1))),
                             cfg, layout, bounds)


class TestSettingsAndRefusals(unittest.TestCase):
    def test_invalid_settings_refused(self):
        ps_settings = settings()
        bad = [
            dict(VOL, volatility=dict(revenue=-0.1)),
            dict(VOL, volatility=dict(revenue=1.5)),
            dict(VOL, volatility=dict(sales=0.1)),
            dict(VOL, persistence=1.0),
            {k: v for k, v in VOL.items() if k != 'persistence'},
            {k: v for k, v in VOL.items() if k != 'correlation'},
            dict(VOL, correlation=[[1, 2, 0], [2, 1, 0], [0, 0, 1]]),
            dict(VOL, correlation=[[1, 0.99, 0.99], [0.99, 1, -0.99], [0.99, -0.99, 1]]),
            dict(VOL, schema_version='V04-PATHS-1'),
            dict(VOL, extra=1),
            dict(VOL, diagnostic_bands=dict(ebitda_margin=[-0.9, 0.3])),
            dict(VOL, margin_seasonal_deviation=[0.1] * 11),
            dict(VOL, volatility=dict(revenue=True)),
        ]
        for s in bad:
            with self.subTest(s=s), self.assertRaises(sp.SubannualPathError):
                sp.validate_intra_settings(s, ps_settings)
        rec = sp.validate_intra_settings(None, ps_settings)
        self.assertEqual(rec['volatility'], dict(revenue=0.0, ebitda_margin=0.0,
                                                 reference_rate=0.0))
        self.assertEqual(rec['factor_modes']['revenue'],
                         'shape_anchor_without_intra_year_perturbation')

    def test_refused_operating_inputs_and_horizon(self):
        vals = {str(y): [1.0] * 12 for y in range(2027, 2030)}
        recon = dict(monthly_forecasts=dict(revenue=dict(mode='reconciled_values',
                                                         values_by_fiscal_year=vals)))
        with self.assertRaises(sp.SubannualPathError):
            sp.generate_subannual(parent(5), grid(horizon_end_date='2030-01-01', operating=recon),
                                  None)
        prof = dict(margin_profile=dict(by_fiscal_year={str(y): [0.2] * 12
                                                        for y in range(2027, 2030)}))
        with self.assertRaises(sp.SubannualPathError):
            sp.generate_subannual(parent(5), grid(horizon_end_date='2030-01-01', operating=prof),
                                  None)
        with self.assertRaises(sp.SubannualPathError):                     # 8 > 7 years
            sp.generate_subannual(parent(5), grid(horizon_end_date='2035-01-01'), None)
        shape = dict(monthly_forecasts=dict(revenue=dict(mode='shape_anchor',
                                                         values_by_fiscal_year=vals)))
        sub = sp.generate_subannual(parent(5), grid(horizon_end_date='2030-01-01',
                                                    operating=shape), VOL)
        self.assertIn('revenue: explicit monthly forecast used as shape anchor',
                      sub.metadata['layout'][0]['weight_source'])


class TestStreamsIdentityAndPersistence(unittest.TestCase):
    def test_streams_independent_and_annual_unchanged(self):
        a, s = assumptions(), settings(path_count=20)
        ps = generate(a, s)
        before = ps.fingerprint()
        g = grid()
        sub = sp.generate_subannual(ps, g, VOL)
        self.assertEqual(ps.fingerprint(), before)
        self.assertEqual(generate(a, s).fingerprint(), before)              # stream 0 unchanged
        expect = stream(s['seed'], 3).standard_normal((20, 7, 12, 3))
        self.assertTrue(np.array_equal(sub.arrays['intra_innovations'], expect))
        s0 = stream(s['seed'], 0).standard_normal((20, 7, 12, 3))
        self.assertFalse(np.allclose(expect, s0))
        self.assertEqual(sp.generate_subannual(ps, g, VOL).fingerprint, sub.fingerprint)
        self.assertNotEqual(sp.generate_subannual(ps, g, dict(VOL, persistence=0.5)).fingerprint,
                            sub.fingerprint)

    def test_independent_years_and_latent_vs_realized(self):
        ps = parent(400)
        sub = sp.generate_subannual(ps, grid(), dict(VOL, persistence=0.8))
        z = sub.arrays['intra_latent']
        dec, jan = z[:, :-1, 11, 0].ravel(), z[:, 1:, 0, 0].ravel()
        self.assertLess(abs(np.corrcoef(dec, jan)[0, 1]), 0.08)
        within = np.corrcoef(z[:, :, :-1, 0].ravel(), z[:, :, 1:, 0].ravel())[0, 1]
        self.assertAlmostEqual(within, 0.8, delta=0.05)
        d = sp.diagnostics(sub)
        self.assertEqual(d['latent_parameters']['persistence'], 0.8)
        realized = d['realized']['within_year_lag1_autocorrelation']['revenue_share']
        self.assertLess(realized, 0.8)            # projection removes the year mean

    def test_immutability_and_constructor_verification(self):
        ps, g = parent(8), grid()
        sub = sp.generate_subannual(ps, g, VOL)
        with self.assertRaises(AttributeError):
            sub.fingerprint = 'x'
        with self.assertRaises(ValueError):
            sub.arrays['revenue'][0, 0, 0] = 1.0
        meta = sub.metadata
        meta['settings']['persistence'] = 0.1
        self.assertEqual(sub.metadata['settings']['persistence'], 0.6)
        arrays = {k: np.array(v) for k, v in sub.arrays.items()}
        arrays['revenue'][0, 0, 0] += 1.0
        with self.assertRaises(sp.SubannualPathError):
            sp.SubannualPathSet(sub.metadata, arrays, ps, g)
        with self.assertRaises(sp.SubannualPathError):
            sp.SubannualPathSet(sub.metadata, dict(sub.arrays), parent(8, seed=99), g)
        with self.assertRaises(sp.SubannualPathError):
            sp.SubannualPathSet(sub.metadata, dict(sub.arrays), ps,
                                grid(horizon_end_date='2033-01-01'))
        with self.assertRaises(IdentityMismatchError):
            path_feed(sub, parent(8, seed=99), g, 0)

    def test_save_load_and_tampering(self):
        ps, g = parent(8), grid()
        sub = sp.generate_subannual(ps, g, VOL)
        tmp = Path(tempfile.mkdtemp())
        try:
            sub.save(tmp / 'a')
            again = sp.load(tmp / 'a', ps, g)
            self.assertEqual(again.fingerprint, sub.fingerprint)
            # tamper: arrays changed (file hash no longer matches)
            shutil.copytree(tmp / 'a', tmp / 'b')
            arrays = {k: np.array(v) for k, v in sub.arrays.items()}
            arrays['ebitda'][1, 1, 1] *= 1.01
            np.savez_compressed(tmp / 'b' / 'paths.npz', **arrays)
            with self.assertRaises(sp.SubannualPathError):
                sp.load(tmp / 'b', ps, g)
            # tamper consistently (manifest hash rewritten): re-derivation still catches it
            man = json.loads((tmp / 'b' / 'manifest.json').read_text())
            import hashlib
            man['files']['paths.npz'] = hashlib.sha256(
                (tmp / 'b' / 'paths.npz').read_bytes()).hexdigest()
            (tmp / 'b' / 'manifest.json').write_text(json.dumps(man))
            with self.assertRaises(sp.SubannualPathError):
                sp.load(tmp / 'b', ps, g)
            with self.assertRaises(sp.SubannualPathError):
                sp.load(tmp / 'a', parent(8, seed=99), g)
        finally:
            shutil.rmtree(tmp)


class TestSeasonalShocksT9(unittest.TestCase):
    def test_quarterly_seasonality_with_shocks_keeps_annual_totals(self):
        g = grid(horizon_end_date='2029-01-01', operating=dict(seasonality=dict(
            revenue=dict(granularity='quarterly', weights=[0.125, 0.125, 0.25, 0.5]))))
        ps = parent(300)
        sub = sp.generate_subannual(ps, g, VOL)
        rev = sub.arrays['revenue']
        q1 = rev[:, 0, :3].sum(axis=1) / rev[:, 0].sum(axis=1)
        self.assertAlmostEqual(float(q1.mean()), 0.125, delta=0.01)        # anchored shape
        self.assertGreater(float(q1.std()), 0.02)                          # intra-year risk
        np.testing.assert_allclose(rev.sum(axis=2), ps.arrays['revenue'][:, :2], rtol=1e-12)


if __name__ == '__main__':
    unittest.main()
