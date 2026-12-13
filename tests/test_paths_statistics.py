"""V04-PATHS: seeded large-sample statistical tests, invalid inputs, diagnostics.

Tolerances are 5 standard errors of each estimator (derivations inline). With
a fixed seed every test is deterministic; 5 SE keeps a correct implementation
far from the threshold while still detecting real errors of the size of the
effects being tested (e.g. the 0.5% gap between expected and median revenue).
"""
import json
import math
import unittest

import numpy as np

from credit_engine import AssumptionError
from credit_engine.paths import compute_diagnostics, generate, validate_config
from tests.paths_helpers import INDEPENDENT, ZERO_VOL, assumptions, settings

N = 20_000


class TestLargeSampleProperties(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = assumptions()
        cls.cfg = settings(path_count=N, seed=7)
        cls.ps = generate(cls.a, cls.cfg)
        cls.anchors = cls.ps.metadata['inputs']['anchors']

    def test_revenue_mean_equals_anchor(self):
        """E[R] = anchor. SE of mean(R)/anchor = sqrt(exp(s^2)-1)/sqrt(N) = 0.1003/141.4 = 0.00071."""
        se = math.sqrt(math.exp(0.01) - 1) / math.sqrt(N)
        for t in range(7):
            ratio = self.ps.arrays['revenue'][:, t].mean() / self.anchors['revenue'][t]
            self.assertLess(abs(ratio - 1), 5 * se, f'year {t + 1}')

    def test_anchor_is_mean_not_median(self):
        """With log-volatility 0.4 the median is anchor x exp(-0.08) = 0.9231 x anchor.
        SE of the sample median of a lognormal ~ 1.2533 x 0.4 x 0.9231 / sqrt(N) = 0.0033."""
        ps = generate(self.a, settings(path_count=N, seed=11,
                                       volatility={'revenue': 0.4, 'ebitda_margin': 0.04,
                                                   'reference_rate': 0.01}))
        rev, anchor = ps.arrays['revenue'][:, 0], ps.metadata['inputs']['anchors']['revenue'][0]
        se_median = 1.2533 * 0.4 * math.exp(-0.08) / math.sqrt(N)
        self.assertLess(abs(np.median(rev) / anchor - math.exp(-0.08)), 5 * se_median)
        self.assertLess(abs(rev.mean() / anchor - 1), 5 * math.sqrt(math.exp(0.16) - 1) / math.sqrt(N))

    def test_margin_and_rate_means(self):
        """No clipping at these bounds in practice; mean margin = anchor. SE = 0.04/sqrt(N)."""
        for factor, vol in (('ebitda_margin', 0.04), ('reference_rate', 0.01)):
            values = self.ps.arrays[factor]
            for t in range(7):
                self.assertLess(abs(values[:, t].mean() - self.anchors[factor][t]),
                                5 * vol / math.sqrt(N), f'{factor} year {t + 1}')

    def test_latent_unit_variance_every_year(self):
        """Stationary AR(1): Var(Z[t]) = 1 in every year. SE of a sample std ~ 1/sqrt(2N) = 0.005."""
        std = self.ps.arrays['latent_shocks'].std(axis=0, ddof=1)
        np.testing.assert_array_less(np.abs(std - 1), 5 / math.sqrt(2 * N))

    def test_latent_correlation_every_year(self):
        """SE of a sample correlation ~ (1 - rho^2)/sqrt(N) <= 0.0071."""
        target = np.array(self.cfg['correlation'])
        z = self.ps.arrays['latent_shocks']
        for t in range(7):
            sample = np.corrcoef(z[:, t, :], rowvar=False)
            np.testing.assert_array_less(np.abs(sample - target),
                                         5 * (1 - target ** 2) / math.sqrt(N) + 1e-12)

    def test_persistence(self):
        """Pooled lag-1 slope through the origin, N(T-1) = 120,000 pairs per factor.
        SE ~ sqrt((1 - rho^2) / (N (T-1))) = sqrt(0.75 / 120000) = 0.0025 (ignoring the
        mild dependence between pairs on the same path, hence the 5 SE margin)."""
        d = compute_diagnostics(self.ps)
        se = math.sqrt((1 - 0.25) / (N * 6))
        for factor, rho in d['pooled']['persistence'].items():
            self.assertLess(abs(rho - 0.5), 5 * se, factor)

    def test_zero_persistence_independent_years(self):
        ps = generate(self.a, settings(path_count=N, seed=3, persistence=0.0))
        z = ps.arrays['latent_shocks'][:, :, 0]
        self.assertLess(abs(np.corrcoef(z[:, 0], z[:, 1])[0, 1]), 5 / math.sqrt(N))


class TestInvalidSettings(unittest.TestCase):
    def assertRejected(self, fragment, **overrides):
        with self.assertRaises(AssumptionError) as ctx:
            validate_config(settings(**overrides), assumptions())
        self.assertIn(fragment, str(ctx.exception))

    def test_correlation_matrices(self):
        self.assertRejected('symmetric', correlation=[[1, .5, 0], [.4, 1, 0], [0, 0, 1]])
        self.assertRejected('diagonal must be 1', correlation=[[1, 0, 0], [0, .9, 0], [0, 0, 1]])
        self.assertRejected('between -1 and 1', correlation=[[1, 1.2, 0], [1.2, 1, 0], [0, 0, 1]])
        self.assertRejected('not positive semidefinite',
                            correlation=[[1, .9, .9], [.9, 1, -.9], [.9, -.9, 1]])
        self.assertRejected('not positive semidefinite',
                            correlation=[[1, 1, .5], [1, 1, .4], [.5, .4, 1]])
        self.assertRejected('3x3 matrix', correlation=[[1, 0], [0, 1]])
        self.assertRejected('3x3 matrix', correlation=[[1, 0, 0], [0, 1, 0], [0, 0, float('nan')]])

    def test_other_settings(self):
        self.assertRejected('persistence', persistence=1.0)
        self.assertRejected('persistence', persistence=-0.1)
        self.assertRejected('volatility revenue', volatility=dict(ZERO_VOL, revenue=-0.1))
        self.assertRejected('has 2 yearly values', volatility=dict(ZERO_VOL, revenue=[0.1, 0.1]))
        self.assertRejected('missing "reference_rate"',
                            volatility={'revenue': 0.1, 'ebitda_margin': 0.04})
        self.assertRejected('path_count', path_count=0)
        self.assertRejected('path_count', path_count=100_001)
        self.assertRejected('seed', seed=-1)
        self.assertRejected('seed', seed=True)
        self.assertRejected('unknown setting "sead"', sead=1)
        self.assertRejected('anchor_scenario', anchor_scenario='stress')
        self.assertRejected('schema_version', schema_version='0.3')
        self.assertRejected('lower must be below upper',
                            bounds={'ebitda_margin': [0.6, -0.5], 'reference_rate': [0, 0.2]})
        self.assertRejected('within', bounds={'ebitda_margin': [-0.5, 1.5],
                                              'reference_rate': [0, 0.2]})
        self.assertRejected('revenue is never clipped',
                            bounds={'ebitda_margin': [-0.5, 0.6], 'reference_rate': [0, 0.2],
                                    'revenue': [0, 1]})
        # anchors outside bounds would break exact zero-volatility reproduction
        self.assertRejected('outside bounds', bounds={'ebitda_margin': [-0.5, 0.30],
                                                      'reference_rate': [0, 0.2]})

    def test_all_problems_reported_together(self):
        with self.assertRaises(AssumptionError) as ctx:
            validate_config(settings(persistence=2, path_count=0, seed=-5), assumptions())
        self.assertGreaterEqual(len(ctx.exception.errors), 3)


class TestDiagnostics(unittest.TestCase):
    def test_contents_and_json(self):
        ps = generate(assumptions(), settings(path_count=500))
        d = compute_diagnostics(ps)
        json.dumps(d, allow_nan=False)  # strictly valid JSON
        self.assertEqual((d['path_count'], d['forecast_years'], len(d['by_year'])), (500, 7, 7))
        y = d['by_year'][2]
        for key in ('mean', 'median', 'p05', 'p25', 'p75', 'p95', 'anchor', 'mean_minus_anchor_pct'):
            self.assertIn(key, y['revenue'])
        for key in ('clipped_low_share', 'clipped_high_share', 'mean_minus_anchor'):
            self.assertIn(key, y['ebitda_margin'])
        self.assertIn('No default', d['note'])
        self.assertNotIn('default_rate', json.dumps(d))

    def test_undefined_values_are_explicit(self):
        a = assumptions()
        d = compute_diagnostics(generate(a, settings(path_count=300, volatility=dict(
            ZERO_VOL, revenue=0.1, reference_rate=0.01), correlation=INDEPENDENT)))
        self.assertIsNone(d['by_year'][0]['value_correlation'][0][1])   # margin constant
        self.assertTrue(any('ebitda_margin is constant' in u for u in d['undefined']))
        single = compute_diagnostics(generate(a, settings(path_count=1)))
        self.assertIsNone(single['by_year'][0]['latent_correlation'])
        self.assertTrue(any('at least 2 paths' in u for u in single['undefined']))


if __name__ == '__main__':
    unittest.main()
