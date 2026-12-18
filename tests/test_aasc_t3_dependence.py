"""AASC Tranche III, mathematical layer (credit_engine.aasc.dependence), against INDEPENDENT
references written in this file: closed-form eigenvalues, the Gaussian quadrant formula
1/4 + asin(rho) / (2 pi), Simpson integration of the bivariate normal in a different form, direct
inverse-CDF composition and sample-size based Monte Carlo tolerances (4.5 standard errors;
the seeds are fixed, so every check is deterministic)."""
import math
import random
import unittest
from statistics import NormalDist
from unittest import mock

from credit_engine.aasc import AascError
from credit_engine.aasc import dependence as D
from credit_engine.aasc import methods as M
from credit_engine.aasc.kernels import NormalKernel, StudentTKernel

N = NormalDist()
TOL_SE = 4.5


def phi2_reference(h, k, rho, n=4000):
    """Independent bivariate normal CDF: integral over z1 <= h of phi(z1) Phi((k - rho z1) /
    sqrt(1 - rho^2)), Simpson on [-10, h]."""
    lo = -10.0
    if h <= lo:
        return 0.0
    s = math.sqrt(1 - rho * rho)
    step = (h - lo) / n
    f = [N.pdf(lo + i * step) * N.cdf((k - rho * (lo + i * step)) / s) for i in range(n + 1)]
    return step / 3 * (f[0] + f[-1] + 4 * sum(f[1:-1:2]) + 2 * sum(f[2:-1:2]))


class TestMatrixValidation(unittest.TestCase):
    def test_valid_matrix_and_closed_form_eigenvalues(self):
        for n, rho in ((3, 0.4), (5, -0.2), (6, 0.9)):
            r = [[1.0 if i == j else rho for j in range(n)] for i in range(n)]
            rep = D.matrix_report([f'd{i}' for i in range(n)], r)
            self.assertEqual(rep['status'], 'ok')
            ref = sorted([1 + (n - 1) * rho] + [1 - rho] * (n - 1))
            for a, b in zip(rep['eigenvalues'], ref):
                self.assertAlmostEqual(a, b, delta=1e-13)
            c = rep['factor']
            for i in range(n):
                for j in range(n):
                    self.assertAlmostEqual(sum(c[i][q] * c[j][q] for q in range(rep['rank'])),
                                           r[i][j], delta=1e-14)

    def test_invalid_inputs_are_refused_not_repaired(self):
        names = ['a', 'b', 'c']
        cases = {
            '3 x 3': [[1, 0], [0, 1]],
            'not a finite number': [[1, math.nan, 0], [math.nan, 1, 0], [0, 0, 1]],
            'not symmetric': [[1, 0.3, 0], [0.3 + 1e-16 * 2, 1, 0], [0, 0, 1]],
            'exactly 1': [[1, 0.3, 0], [0.3, 0.999999, 0], [0, 0, 1]],
            'outside [-1, 1]': [[1, 1.2, 0], [1.2, 1, 0], [0, 0, 1]],
            'positive semidefinite': [[1, .9, .9], [.9, 1, -.5], [.9, -.5, 1]],
        }
        for word, r in cases.items():
            before = [list(row) for row in r]
            rep = D.matrix_report(names, r)
            self.assertEqual(rep['status'], 'invalid', word)
            self.assertTrue(any(word in p for p in rep['problems']), (word, rep['problems']))
            self.assertIsNone(rep['factor'])
            if word != 'not a finite number':
                self.assertEqual([list(row) for row in r], before)    # input untouched
        rep = D.matrix_report(['a', 'a'], [[1, 0], [0, 1]])
        self.assertTrue(any('unique' in p for p in rep['problems']))
        self.assertIn('repaired', D.matrix_report(names, cases['positive semidefinite'])
                      ['problems'][0])

    def test_indefinite_matrix_names_the_incompatible_relationship(self):
        rep = D.matrix_report(['g', 'm', 'r'], [[1, .9, .9], [.9, 1, -.5], [.9, -.5, 1]])
        txt = rep['incompatible'][0]['text']
        # independent: given 0.9 and 0.9 the third correlation lies in 0.81 -+ 0.19
        self.assertIn('[0.6200, 1.0000]', txt)
        self.assertIn('-0.5', txt)
        self.assertLess(rep['eigenvalues'][0], -0.5)

    def test_singular_matrices_supported_with_disclosure(self):
        for r in ([[1, 1.0], [1.0, 1]], [[1, -1.0], [-1.0, 1]],
                  [[1, .5, .5], [.5, 1, -.5], [.5, -.5, 1]]):         # det = 0 exactly
            n = len(r)
            rep = D.matrix_report([f'd{i}' for i in range(n)], r)
            self.assertEqual(rep['status'], 'ok', rep['problems'])
            self.assertTrue(rep['singular'])
            self.assertEqual(rep['rank'], n - 1)
            self.assertLessEqual(rep['reconstruction_error'], D.RECON_TOL)
            self.assertTrue(rep['null_vectors'])
            self.assertIn('acknowledgement', rep['warnings'][0])

    def test_near_singular_warning_and_tolerance_boundary(self):
        e = 1e-8
        r = [[1, 1 - e], [1 - e, 1]]                                 # eigenvalue e = 1e-8
        rep = D.matrix_report(['a', 'b'], r)
        self.assertEqual(rep['status'], 'ok')
        self.assertFalse(rep['singular'])
        self.assertTrue(rep['near_singular'])
        r = [[1, 1 - 1e-12], [1 - 1e-12, 1]]                         # below EIG_TOL: singular
        self.assertTrue(D.matrix_report(['a', 'b'], r)['singular'])

    def test_driver_specific_persistence_incompatibility(self):
        r = [[1, 0.9], [0.9, 1]]
        bad = D.driver_specific_persistence_check(r, [0.9, 0.0])
        # independent: Q = [[0.19, 0.9], [0.9, 1]] has determinant 0.19 - 0.81 < 0
        self.assertFalse(bad['feasible'])
        self.assertAlmostEqual(bad['q'][0][1], 0.9)
        self.assertTrue(D.driver_specific_persistence_check(r, [0.5, 0.5])['feasible'])


class TestPersistenceSpec(unittest.TestCase):
    def test_phi_must_be_explicit_and_in_range(self):
        base = dict(method='common_ar1', version=1, source='analyst_judgment', rationale='x')
        self.assertTrue(any('not been set' in p for p in D.persistence_problems(dict(base,
                                                                                     phi=None))))
        for bad in (1.0, -0.1, math.nan, True, '0.5'):
            self.assertTrue(D.persistence_problems(dict(base, phi=bad)), bad)
        self.assertEqual(D.persistence_problems(dict(base, phi=0.0), True), [])
        self.assertTrue(D.persistence_problems(dict(base, phi=0.5, rationale=''), True))
        self.assertTrue(D.persistence_problems(dict(base, method='diagonal_ar1', phi=0.5)))


class TestRngAndEndpoints(unittest.TestCase):
    def test_private_seeded_stream_ignores_global_random_state(self):
        a = D.LatentRng(11)
        random.seed(999)
        xs = [a.normal() for _ in range(5)]
        random.seed(1)
        b = D.LatentRng(11)
        self.assertEqual(xs, [b.normal() for _ in range(5)])
        self.assertNotEqual(xs, [D.LatentRng(12).normal() for _ in range(5)])
        for bad in (-1, 1.5, True, 2 ** 63):
            with self.assertRaises(AascError):
                D.LatentRng(bad)

    def test_extreme_bit_patterns_never_form_a_probability_endpoint(self):
        g = D.LatentRng(1)
        for bits, sign in ((0, -1), (1, 1), (2 ** 53 - 1, 1), (2 ** 53 - 2, -1)):
            with mock.patch.object(g._r, 'getrandbits', return_value=bits):
                z = g.normal()
            self.assertTrue(math.isfinite(z))
            self.assertEqual(math.copysign(1, z), sign)
        with mock.patch.object(g._r, 'getrandbits', return_value=0):
            self.assertAlmostEqual(g.normal(), N.inv_cdf(0.5 / 2 ** 53), delta=1e-12)
        with mock.patch.object(g._r, 'getrandbits', return_value=2 ** 53 - 2):
            self.assertAlmostEqual(g.normal(), N.inv_cdf(0.5 - 0.5 / 2 ** 53), delta=1e-12)

    def test_standard_normal_moments(self):
        g = D.LatentRng(3)
        n = 100000
        xs = [g.normal() for _ in range(n)]
        m = D.robust_moments(xs)
        self.assertLess(abs(m['mean']), TOL_SE / math.sqrt(n))
        self.assertLess(abs(m['variance'] - 1), TOL_SE * math.sqrt(2 / n))
        below = sum(1 for x in xs if x <= -1.2815515655446004) / n
        self.assertLess(abs(below - 0.1), TOL_SE * math.sqrt(0.09 / n))


class TestLatentToValue(unittest.TestCase):
    def dists(self):
        tp_n = M.TwoPiece(NormalKernel(), 0.10, 0.04, 0.06)
        tp_t = M.TwoPiece(StudentTKernel(4.0), 0.10, 0.04, 0.06)
        logit = M.Bounded(M.Transform('interval', 0.0, 1.0), M.TwoPiece(NormalKernel(), 2.4,
                                                                        0.5, 0.4))
        lower = M.Bounded(M.Transform('lower', -1.0, None), M.TwoPiece(NormalKernel(), 0.1,
                                                                       0.08, 0.05))
        return tp_n, tp_t, logit, lower

    def test_composition_equals_ppf_of_phi(self):
        for dist in self.dists():
            for z in (-4.0, -1.3, -0.2, 0.0, 0.7, 2.5, 4.0):
                ref = dist.ppf(N.cdf(z))                       # independent route
                self.assertAlmostEqual(D.latent_value(dist, z), ref,
                                       delta=1e-10 * max(1, abs(ref)), msg=(dist, z))

    def test_normal_kernel_is_exactly_affine(self):
        d = M.TwoPiece(NormalKernel(), 0.1, 0.04, 0.06)
        self.assertEqual(D.latent_value(d, -2.0), 0.1 + 0.04 * -2.0)
        self.assertEqual(D.latent_value(d, 3.0), 0.1 + 0.06 * 3.0)
        self.assertEqual(D.latent_value(d, 0.0), 0.1)            # the base is the median

    def test_deep_tails_use_tail_probabilities_and_fail_explicitly_beyond(self):
        tp_t = M.TwoPiece(StudentTKernel(4.0), 0.10, 0.04, 0.06)
        x = D.latent_value(tp_t, 30.0)                            # Phi(30) rounds to 1.0
        self.assertTrue(math.isfinite(x) and x > 0.10)
        self.assertEqual(N.cdf(30.0), 1.0)
        self.assertTrue(D.latent_value(tp_t, -30.0) < 0.10)
        with self.assertRaises(AascError) as e:
            D.latent_value(tp_t, 40.0)                            # tail probability underflows
        self.assertIn('not clipped', str(e.exception))

    def test_deterministic_is_constant(self):
        self.assertEqual(D.latent_value(M.Deterministic(0.21), 3.0), 0.21)


class TestAggregationAndReferences(unittest.TestCase):
    def test_aggregation_overflow(self):
        xs = [1.7e308, -1.7e308, 1.7e308, 1.0]
        m = D.robust_moments(xs)
        self.assertTrue(math.isfinite(m['mean']))
        self.assertIsNone(m['variance'])                          # beyond double range
        self.assertTrue(m['sd'] is None or math.isfinite(m['sd']))
        big = [1e300 * x for x in (1.0, 2.0, 3.0, 4.0)]
        self.assertAlmostEqual(D.pearson(big, [2.0, 4.0, 6.0, 8.0]), 1.0, delta=1e-15)
        self.assertIsNone(D.pearson([1.0, 1.0, 1.0], [1.0, 2.0, 3.0]))
        with self.assertRaises(AascError):
            D.robust_moments([1.0, math.inf])
        with self.assertRaises(AascError):
            D.pearson([1.0, math.nan], [1.0, 2.0])

    def test_spearman_and_reference(self):
        self.assertEqual(D.spearman([1, 2, 3, 4], [10, 20, 30, 1000]), 1.0)
        self.assertEqual(D.ranks([3.0, 1.0, 3.0]), [2.5, 1.0, 2.5])
        self.assertAlmostEqual(D.spearman_reference(1.0), 1.0, delta=1e-15)
        self.assertAlmostEqual(D.spearman_reference(0.5), 6 / math.pi * math.asin(0.25))

    def test_bivariate_normal_against_independent_references(self):
        for rho in (-0.95, -0.5, 0.0, 0.3, 0.8, 0.999):
            self.assertAlmostEqual(D.bivariate_normal_cdf(0, 0, rho),
                                   0.25 + math.asin(rho) / (2 * math.pi), delta=1e-12)
        for h, k, rho in ((-1.28, -1.28, 0.5), (0.4, -0.7, -0.6), (1.5, 2.0, 0.9)):
            self.assertAlmostEqual(D.bivariate_normal_cdf(h, k, rho), phi2_reference(h, k, rho),
                                   delta=1e-9)
        self.assertAlmostEqual(D.bivariate_normal_cdf(-1.0, 0.5, 0.0), N.cdf(-1) * N.cdf(0.5),
                               delta=1e-15)
        self.assertEqual(D.bivariate_normal_cdf(-1.0, 0.5, 1.0), N.cdf(-1.0))
        self.assertAlmostEqual(D.bivariate_normal_cdf(0.5, 0.5, -1.0),
                               N.cdf(0.5) - N.cdf(-0.5), delta=1e-15)

    def test_wilson_interval_and_zero_count(self):
        lo, hi = D.wilson(0, 1000)
        self.assertEqual(lo, 0.0)
        self.assertAlmostEqual(hi, 3.8269e-3, delta=1e-6)        # independent: z^2/(n+z^2)
        p = D.proportion(0, 1000)
        self.assertIn('NOT proof', p['note'])
        lo, hi = D.wilson(50, 100)
        self.assertAlmostEqual(lo, 0.40383, delta=1e-5)
        self.assertAlmostEqual(hi, 0.59617, delta=1e-5)


class TestDriverCompatibility(unittest.TestCase):
    def test_refusals(self):
        self.assertTrue(any('twice' in p for p in D.selection_problems(
            ['revenue_growth', 'customer_retention'])))
        self.assertTrue(any('derived output' in p for p in D.selection_problems(
            ['ebitda', 'ebitda_margin'])))
        self.assertTrue(any('selected twice' in p for p in D.selection_problems(
            ['ebitda_margin', 'ebitda_margin'])))
        self.assertTrue(D.selection_problems(['nope']))
        self.assertEqual(D.selection_problems(['customer_retention', 'new_bookings',
                                               'pricing_change', 'ebitda_margin']), [])
        self.assertEqual(D.driver_role('customer_retention'), 'extension_primitive')
        self.assertEqual(D.driver_role('revenue'), 'derived_output')
        self.assertEqual(D.driver_role('reference_rate'), 'production_primitive')


class TestResidualCalculator(unittest.TestCase):
    def test_complete_cases_minimum_and_kind(self):
        g = random.Random(5)
        obs = []
        for i in range(40):
            a = g.gauss(0, 1)
            b = 0.6 * a + 0.8 * g.gauss(0, 1)
            obs.append(dict(key=f'q{i}', values=dict(x=a, y=b if i % 10 else None)))
        out = D.residual_correlations(obs, ['x', 'y'], 'forecast_error')
        self.assertEqual(out['n_complete'], 36)
        xs = [o['values']['x'] for o in obs if o['values']['y'] is not None]
        ys = [o['values']['y'] for o in obs if o['values']['y'] is not None]
        mx, my = sum(xs) / 36, sum(ys) / 36
        ref = sum((a - mx) * (b - my) for a, b in zip(xs, ys)) / math.sqrt(
            sum((a - mx) ** 2 for a in xs) * sum((b - my) ** 2 for b in ys))
        self.assertAlmostEqual(out['matrix'][0][1], ref, delta=1e-12)
        self.assertIn('never approved automatically', out['status'])
        with self.assertRaises(AascError):
            D.residual_correlations(obs, ['x', 'y'], 'level')
        with self.assertRaises(AascError):
            D.residual_correlations(obs[:8], ['x', 'y'], 'innovation')
        with self.assertRaises(AascError):
            D.residual_correlations(obs + [dict(key='q0', values={})], ['x', 'y'], 'innovation')


if __name__ == '__main__':
    unittest.main()
