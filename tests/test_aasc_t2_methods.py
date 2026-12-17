"""AASC Tranche II: statistical methodology tests against INDEPENDENT references.

References used (none of them calls the implementation to check itself):
* Student-t CDF closed forms for nu = 1, 2 and 4, and t-table quantiles cross-checked with SciPy
  (stats.t.ppf) when this file was written; an optional wide-grid SciPy comparison runs when
  SciPy is installed.
* The test's own densities (written from the textbook formulas with math.lgamma) and its own
  composite-Simpson / midpoint quadrature for moments, partial moments and normalisation.
* Exact closed forms for the one-sided bounded (log) transforms:
    E[e^Y] = e^b [e^{s_d^2/2} Phi(-s_d) + e^{s_u^2/2} Phi(s_u)] for a two-piece normal Y.
Tolerances: closed forms and quantiles 1e-10 to 1e-12 (double precision, continued fraction
1e-15); quadrature references 1e-7 to 1e-9 (their own discretisation error dominates).
"""
import json
import math
import unittest
from statistics import NormalDist

from credit_engine.aasc import methods as M
from credit_engine.aasc.calibration import preview
from credit_engine.aasc.kernels import NormalKernel, StudentTKernel

N = NormalDist()
V = dict(bear=-0.05, base=0.10, bull=0.18)
P = dict(bear=0.10, base=0.50, bull=0.90)
SCIPY_TABLE = [(0.975, 1, 12.706204736174698), (0.95, 2, 2.919985580353724),
               (0.975, 10, 2.228138851986274), (0.99, 5, 3.3649299989072174),
               (0.995, 30, 2.7499956535672254), (0.999, 10, 4.143700494046589),
               (1e-9, 5, -98.93722464836996)]


def t_pdf(t, nu):                      # textbook density, independent of the implementation
    return math.exp(math.lgamma((nu + 1) / 2) - math.lgamma(nu / 2)
                    - 0.5 * math.log(nu * math.pi) - (nu + 1) / 2 * math.log1p(t * t / nu))


def simpson(f, a, b, n=20000):
    h = (b - a) / n
    s = f(a) + f(b)
    for i in range(1, n):
        s += (4 if i % 2 else 2) * f(a + i * h)
    return s * h / 3


def spec(method='piecewise_normal_quantile', **kw):
    if method == 'piecewise_student_t_quantile' and 'sources' not in kw:
        kw['sources'] = dict(nu='test assumption')
    return M.default_spec(method, **kw)


def dist(driver='revenue_growth', values=V, pct=P, sp=None):
    r = M.calibrate(driver, values, pct, sp or spec())
    assert r['status'] == 'ok', r
    return r['dist']


class TestKernels(unittest.TestCase):
    def test_student_t_cdf_matches_closed_forms(self):
        def f4(x):
            a = 1 + x * x / 4
            return 0.5 + 0.375 * x / math.sqrt(a) * (1 - x * x / (12 * a))
        refs = {1: lambda x: 0.5 + math.atan(x) / math.pi,
                2: lambda x: 0.5 + x / (2 * math.sqrt(2 + x * x)), 4: f4}
        for nu, ref in refs.items():
            k = StudentTKernel(nu)
            for x in (-500, -40, -7.3, -2, -0.4, 0, 0.01, 1, 3.5, 25, 900):
                self.assertAlmostEqual(k.cdf(x), ref(x), delta=2e-14, msg=(nu, x))
                self.assertAlmostEqual(k.sf(x), 1 - ref(x), delta=2e-14, msg=(nu, x))
                self.assertAlmostEqual(k.pdf(x), t_pdf(x, nu), delta=1e-15 + 1e-13 * t_pdf(x, nu))

    def test_student_t_quantiles_match_reference_tables(self):
        for u, nu, q in SCIPY_TABLE:
            self.assertAlmostEqual(StudentTKernel(nu).ppf(u), q, delta=1e-10 * abs(q), msg=(u, nu))

    @unittest.skipUnless(__import__('importlib').util.find_spec('scipy'), 'SciPy not installed')
    def test_wide_grid_against_scipy(self):
        from scipy import stats
        for nu in (1.0, 1.5, 2.5, 3.0, 7.0, 50.0, 400.0):
            k = StudentTKernel(nu)
            for u in (1e-10, 1e-6, 0.001, 0.02, 0.3, 0.5, 0.77, 0.99, 1 - 1e-7):
                q = stats.t.ppf(u, nu)
                self.assertAlmostEqual(k.ppf(u), q, delta=1e-9 * max(1, abs(q)), msg=(nu, u))
            for x in (-80, -3, 0.2, 6, 1e3):
                self.assertAlmostEqual(k.sf(x), stats.t.sf(x, nu), delta=1e-13 + 1e-9 * stats.t.sf(x, nu))

    def test_inversion_monotonicity_and_extreme_tails(self):
        us = [1e-12, 1e-9, 1e-6, 1e-3, 0.02, 0.2, 0.49, 0.5, 0.51, 0.8, 0.98, 1 - 1e-6, 1 - 1e-9]
        for k in (NormalKernel(), StudentTKernel(1), StudentTKernel(1.5), StudentTKernel(3),
                  StudentTKernel(30), StudentTKernel(1000)):
            qs = [k.ppf(u) for u in us]
            self.assertEqual(qs, sorted(qs))
            self.assertTrue(all(math.isfinite(q) for q in qs))
            for u, q in zip(us, qs):
                back = k.cdf(q) if u < 0.5 else 1 - k.sf(q)
                self.assertAlmostEqual(back, u, delta=1e-12 + 1e-9 * min(u, 1 - u), msg=(k.nu, u))
            xs = [-1e6, -50, -1, 0, 1, 50, 1e6]
            self.assertEqual([k.cdf(x) for x in xs], sorted(k.cdf(x) for x in xs))
        self.assertAlmostEqual(StudentTKernel(1000).ppf(0.975), N.inv_cdf(0.975), delta=3e-3)

    def test_partial_moment_antiderivative_and_moments(self):
        for nu in (1.5, 3.0, 5.0):
            k = StudentTKernel(nu)
            for t in (-4.0, -0.3, 0.0, 1.2, 9.0):
                h = 1e-5
                self.assertAlmostEqual((k.G(t + h) - k.G(t - h)) / (2 * h), t * t_pdf(t, nu),
                                       delta=1e-8)
            # m1 = E[T 1{T>0}] by the test's own quadrature with t = e^w (the integrand
            # e^{2w} f(e^w) decays like e^{(1-nu) w}, so slow tails such as nu = 1.5 converge)
            m1 = simpson(lambda w: math.exp(2 * w) * t_pdf(math.exp(w), nu), -40.0, 90.0, 400000)
            self.assertAlmostEqual(k.m1, m1, delta=1e-9, msg=nu)
        self.assertIsNone(StudentTKernel(1).m1)
        self.assertIsNone(StudentTKernel(2).m2)
        self.assertAlmostEqual(StudentTKernel(5).m2, 5 / 3, places=15)
        self.assertAlmostEqual(NormalKernel().m1, 1 / math.sqrt(2 * math.pi), places=15)

    def test_nu_must_be_an_explicit_number_in_range(self):
        from credit_engine.aasc import AascError
        for bad in (None, 0.5, 0.99, 1001, float('nan'), True, '5'):
            with self.assertRaises(AascError):
                StudentTKernel(bad)


class TestTwoPiece(unittest.TestCase):
    NUS = (None, 1.0, 2.0, 3.0, 5.0, 30.0)

    def make(self, nu, values=V, pct=P, driver='revenue_growth'):
        sp = spec() if nu is None else spec('piecewise_student_t_quantile', nu=nu)
        return dist(driver, values, pct, sp)

    def test_exact_anchor_reconciliation_for_every_tail_shape(self):
        for nu in self.NUS:
            d = self.make(nu)
            for s in ('bear', 'base', 'bull'):
                self.assertAlmostEqual(d.ppf(P[s]), V[s], delta=1e-14, msg=(nu, s))
                self.assertAlmostEqual(d.cdf(V[s]), P[s], delta=1e-14, msg=(nu, s))
        # higher-is-adverse driver: bear is the HIGH anchor
        vals, pct = dict(bear=0.06, base=0.045, bull=0.035), dict(bear=0.9, base=0.5, bull=0.1)
        d = self.make(5.0, vals, pct, 'reference_rate')
        for s in vals:
            self.assertAlmostEqual(d.ppf(pct[s]), vals[s], delta=1e-15)

    def test_cdf_quantile_inversion_and_monotonicity(self):
        us = [1e-9, 1e-4, 0.01, 0.1, 0.3, 0.5, 0.7, 0.9, 0.99, 1 - 1e-6]
        for nu in self.NUS:
            d = self.make(nu)
            qs = [d.ppf(u) for u in us]
            self.assertEqual(qs, sorted(qs))
            for u, q in zip(us, qs):
                self.assertAlmostEqual(d.cdf(q), u, delta=1e-12 + 1e-9 * min(u, 1 - u))

    def test_density_normalisation_each_half_carries_one_half(self):
        for nu in (None, 3.0, 30.0):
            d = self.make(nu)
            k = NormalKernel() if nu is None else StudentTKernel(nu)
            ref = (lambda z: math.exp(-z * z / 2) / math.sqrt(2 * math.pi)) if nu is None else \
                (lambda z, nu=nu: t_pdf(z, nu))
            for s, sign in ((d.s_down, -1), (d.s_up, 1)):
                # the test's own density on one side, integrated over z in (0, inf) mapped to (0,1)
                half = simpson(lambda x: ref(sign * x / (1 - x)) / (1 - x) ** 2 if x < 1 else 0.0,
                               0.0, 1.0, 100000)
                self.assertAlmostEqual(half, 0.5, delta=1e-7)
            for x in (-0.3, 0.05, 0.2):
                s = d.s_down if x < 0.1 else d.s_up
                self.assertAlmostEqual(d.pdf(x), ref((x - 0.1) / s) / s, delta=1e-12)
            del k

    def test_means_and_variances_against_independent_quadrature(self):
        for nu in (None, 3.0, 5.0, 30.0):
            d = self.make(nu)
            ref = (lambda z: math.exp(-z * z / 2) / math.sqrt(2 * math.pi)) if nu is None else \
                (lambda z, nu=nu: t_pdf(z, nu))

            def moment(power, center):
                tot = 0.0
                for s, sign in ((d.s_down, -1), (d.s_up, 1)):
                    tot += simpson(lambda x: ((0.1 + sign * s * x / (1 - x)) - center) ** power *
                                   ref(x / (1 - x)) / (1 - x) ** 2 if x < 1 else 0.0,
                                   0.0, 1.0, 200000)
                return tot
            mean = moment(1, 0.0)
            self.assertAlmostEqual(d.mean, mean, delta=1e-8, msg=nu)
            if nu is None or nu > 4:
                self.assertAlmostEqual(d.variance, moment(2, d.mean), delta=1e-7, msg=nu)
        n = self.make(None)
        self.assertAlmostEqual(n.mean, 0.1 + (n.s_up - n.s_down) / math.sqrt(2 * math.pi), places=15)

    def test_undefined_moments_are_reported_not_invented(self):
        d1, d2 = self.make(1.0), self.make(2.0)
        self.assertIsNone(d1.mean)
        self.assertIsNone(d1.variance)
        self.assertIsNotNone(d2.mean)
        self.assertIsNone(d2.variance)
        s = M.summarize(d1)
        self.assertIn('UNDEFINED', s['moment_status']['mean'])
        self.assertIsNone(s['sd'])
        self.assertEqual(M.conditional_mean(d1, -0.2, 'below')[0], None)
        self.assertIn('no finite mean', M.conditional_mean(d1, -0.2, 'below')[1])
        pv = preview('revenue_growth', V, P, spec=spec('piecewise_student_t_quantile', nu=1.0))
        self.assertIsNone(pv['mean'])
        self.assertIn('UNDEFINED', pv['moment_status']['variance'])

    def test_conditional_tail_expectations_against_independent_quadrature(self):
        for nu in (None, 4.0):
            d = self.make(nu)
            ref = (lambda z: math.exp(-z * z / 2) / math.sqrt(2 * math.pi)) if nu is None else \
                (lambda z, nu=nu: t_pdf(z, nu))
            def kint(g, a, c):
                # integral of g(t) ref(t) over [a, c] on the kernel scale, infinite ends allowed:
                # |t| > 1 pieces use t = +-e^w so polynomial tails are integrated to the end
                tot = 0.0
                for lo, hi, sign in ((a, min(c, -1.0), -1), (max(a, -1.0), min(c, 1.0), 0),
                                     (max(a, 1.0), c, 1)):
                    if hi <= lo:
                        continue
                    if sign == 0:
                        tot += simpson(lambda t: g(t) * ref(t), lo, hi, 20000)
                    else:
                        wa = math.log(abs(hi if sign < 0 else lo))
                        wb = 90.0 if math.isinf(lo if sign < 0 else hi) else \
                            math.log(abs(lo if sign < 0 else hi))
                        tot += simpson(lambda w: g(sign * math.exp(w)) * ref(sign * math.exp(w))
                                       * math.exp(w), wa, wb, 200000)
                return tot
            inf = math.inf
            for x, direction in ((-0.15, 'below'), (0.15, 'below'), (0.25, 'above'),
                                 (0.0, 'above')):
                b, sd, su = 0.1, d.s_down, d.s_up
                pieces = []          # (scale, kernel interval) pieces of {X beyond x}
                if direction == 'below':
                    pieces = [(sd, -inf, (x - b) / sd)] if x <= b else \
                        [(sd, -inf, 0.0), (su, 0.0, (x - b) / su)]
                else:
                    pieces = [(su, (x - b) / su, inf)] if x >= b else \
                        [(sd, (x - b) / sd, 0.0), (su, 0.0, inf)]
                den = sum(kint(lambda t: 1.0, a, c) for _, a, c in pieces)
                num = sum(b * kint(lambda t: 1.0, a, c) + sc * kint(lambda t: t, a, c)
                          for sc, a, c in pieces)
                cm, kind = M.conditional_mean(d, x, direction)
                self.assertEqual(kind, 'analytic')
                self.assertAlmostEqual(cm, num / den, delta=1e-9, msg=(nu, x, direction))
                self.assertAlmostEqual(M.beyond(d, x, direction), den, delta=1e-10)

    def test_asymmetry_and_tail_sensitivity_keep_the_anchors(self):
        rows = [M.summarize(self.make(nu))['quantiles'] for nu in (None, 30.0, 10.0, 5.0, 3.0)]
        for q in rows:
            self.assertAlmostEqual(q['P10'], -0.05, delta=1e-14)
            self.assertAlmostEqual(q['P50'], 0.10, delta=1e-14)
            self.assertAlmostEqual(q['P90'], 0.18, delta=1e-14)
        p1 = [q['P1'] for q in rows]
        p999 = [q['P99.9'] for q in rows]
        self.assertEqual(p1, sorted(p1, reverse=True))          # heavier tails: more extreme
        self.assertEqual(p999, sorted(p999))
        d = self.make(None)
        self.assertGreater(d.s_down, d.s_up)
        self.assertLess(d.mean, 0.10)                            # downside asymmetry
        self.assertEqual(M.summarize(d)['median'], d.ppf(0.5))
        self.assertNotEqual(M.summarize(d)['mean'], M.summarize(d)['median'])

    def test_beyond_the_original_scenarios_is_exact_and_never_a_hard_bound(self):
        d = self.make(5.0)
        self.assertAlmostEqual(d.cdf(V['bear']), 0.10, delta=1e-14)
        self.assertAlmostEqual(d.sf(V['bull']), 0.10, delta=1e-14)
        self.assertGreater(d.cdf(-0.5), 0.0)
        self.assertGreater(d.sf(0.8), 0.0)


class TestBounded(unittest.TestCase):
    def bounded(self, driver, values, pct, support):
        return M.calibrate(driver, values, pct, spec('bounded_piecewise_normal_quantile',
                                                     support=support,
                                                     sources=dict(support='test practical')))

    def test_lower_bound_log_transform_reproduces_anchors_and_matches_closed_form_moments(self):
        sup = dict(kind='lower', lower=-1.0, upper=None, basis='theoretical')
        r = self.bounded('revenue_growth', V, P, sup)
        d = r['dist']
        for s in V:
            self.assertAlmostEqual(d.ppf(P[s]), V[s], delta=1e-14)
            self.assertAlmostEqual(d.cdf(V[s]), P[s], delta=1e-13)
        self.assertEqual(d.cdf(-1.0), 0.0)
        self.assertEqual(d.cdf(-1.5), 0.0)
        self.assertGreater(d.ppf(1e-12), -1.0)
        yb = math.log(1.1)
        sd = (math.log(0.95) - yb) / N.inv_cdf(0.1)
        su = (math.log(1.18) - yb) / N.inv_cdf(0.9)
        ey = math.exp(yb) * (math.exp(sd * sd / 2) * N.cdf(-sd) + math.exp(su * su / 2) * N.cdf(su))
        ey2 = math.exp(2 * yb) * (math.exp(2 * sd * sd) * N.cdf(-2 * sd) +
                                  math.exp(2 * su * su) * N.cdf(2 * su))
        self.assertAlmostEqual(d.mean, -1 + ey, delta=1e-10)
        self.assertAlmostEqual(d.variance, ey2 - ey * ey, delta=1e-10)
        self.assertIsNone(d.numerical_error)      # exact formulas: no quadrature error claimed
        self.assertEqual(M.summarize(d)['moment_status']['mean'][:8], 'analytic')   # exact formulas

    def test_upper_bound_transform_matches_closed_form(self):
        vals, pct = dict(bear=0.20, base=0.30, bull=0.36), P
        sup = dict(kind='upper', lower=None, upper=1.0, basis='theoretical')
        d = self.bounded('ebitda_margin', vals, pct, sup)['dist']
        for s in vals:
            self.assertAlmostEqual(d.ppf(pct[s]), vals[s], delta=1e-14)
        self.assertEqual(d.sf(1.0), 0.0)
        yb = -math.log(0.7)
        sd = (-math.log(0.8) - yb) / N.inv_cdf(0.1)
        su = (-math.log(0.64) - yb) / N.inv_cdf(0.9)
        e = math.exp(-yb) * (math.exp(sd * sd / 2) * N.cdf(sd) + math.exp(su * su / 2) * N.cdf(-su))
        self.assertAlmostEqual(d.mean, 1 - e, delta=1e-10)

    def test_interval_logit_transform_against_independent_quantile_quadrature(self):
        vals, pct = dict(bear=0.85, base=0.92, bull=0.95), P
        sup = dict(kind='interval', lower=0.0, upper=1.0, basis='theoretical')
        r = self.bounded('customer_retention', vals, pct, sup)
        d = r['dist']
        for s in vals:
            self.assertAlmostEqual(d.ppf(pct[s]), vals[s], delta=1e-14)
        lg = {s: math.log(v / (1 - v)) for s, v in vals.items()}
        sd = (lg['bear'] - lg['base']) / N.inv_cdf(0.1)
        su = (lg['bull'] - lg['base']) / N.inv_cdf(0.9)

        def q(u):                               # the test's own quantile function
            z = N.inv_cdf(u)
            y = lg['base'] + (sd if u < 0.5 else su) * z
            return 1 / (1 + math.exp(-y))
        n = 400000
        mean = sum(q((i + 0.5) / n) for i in range(n)) / n
        self.assertAlmostEqual(d.mean, mean, delta=2e-7)
        self.assertEqual(M.summarize(d)['moment_status']['mean'][:9], 'numerical')
        self.assertTrue(0 < d.ppf(1e-12) < d.ppf(1 - 1e-12) < 1)
        # mode: the test's own density on a fine grid (both sides of the median)
        def dens(x):
            y = math.log(x / (1 - x))
            s = sd if y < lg['base'] else su
            return N.pdf((y - lg['base']) / s) / s / (x * (1 - x))
        grid = [0.5 + 0.4999 * i / 200000 for i in range(200001)]
        ref = max(grid, key=dens)
        self.assertAlmostEqual(d.mode, ref, delta=5e-6)
        self.assertNotAlmostEqual(d.mode, 0.92, delta=1e-4)
        self.assertIn('numerical', M.summarize(d)['moment_status']['mode'])
        self.assertEqual((d.cdf(0.0), d.sf(1.0)), (0.0, 0.0))
        # density integrates to one over the open support (test quadrature in x)
        # split at the median: the density jumps there and must not be integrated across
        tot = (simpson(d.pdf, 1e-9, 0.92 - 1e-15, 400000) +
               simpson(d.pdf, 0.92, 1 - 1e-9, 400000))
        self.assertAlmostEqual(tot, 1.0, delta=1e-9)

    def test_boundary_anchors_are_refused_with_the_alternatives_explained(self):
        sup = dict(kind='interval', lower=0.0, upper=1.0, basis='theoretical')
        r = self.bounded('cash_tax_rate', dict(bear=0.30, base=0.25, bull=0.0),
                         dict(bear=0.9, base=0.5, bull=0.1), sup)
        self.assertEqual(r['status'], 'refused')
        t = ' '.join(r['problems'])
        for w in ('ON or outside', 'deterministic', 'probability mass', 'NOT supported',
                  'Nothing is clipped'):
            self.assertIn(w, t)

    def test_practical_bounds_rules(self):
        vals = dict(bear=0.30, base=0.25, bull=0.0)
        pct = dict(bear=0.9, base=0.5, bull=0.1)
        ok = dict(kind='interval', lower=-0.01, upper=1.0, basis='practical')
        self.assertTrue(M.calibrate('cash_tax_rate', vals, pct, spec(
            'bounded_piecewise_normal_quantile', support=ok))['status'] == 'invalid')
        enclosing = dict(kind='interval', lower=0.0, upper=0.6, basis='practical')
        r = M.calibrate('cash_tax_rate', dict(bear=0.30, base=0.25, bull=0.05), pct, spec(
            'bounded_piecewise_normal_quantile', support=enclosing,
            sources=dict(support='statutory maximum well below 60%')))
        self.assertEqual(r['status'], 'ok')
        self.assertEqual(r['dist'].sf(0.6), 0.0)
        no_src = M.calibrate('cash_tax_rate', vals, pct, spec(
            'bounded_piecewise_normal_quantile', support=enclosing))
        self.assertIn('source', ' '.join(no_src['problems']))
        wrong = dict(kind='interval', lower=0.0, upper=0.6, basis='theoretical')
        self.assertIn('theoretical support', ' '.join(M.calibrate(
            'cash_tax_rate', vals, pct, spec('bounded_piecewise_normal_quantile',
                                             support=wrong))['problems']))

    def test_unbounded_methods_are_refused_for_bounded_drivers_and_never_clip(self):
        for drv in ('customer_retention', 'cash_tax_rate', 'other_operating_cash_costs',
                    'maintenance_capex_pct'):
            r = M.calibrate(drv, dict(bear=0.3, base=0.4, bull=0.5), P, spec())
            self.assertEqual(r['status'], 'refused', drv)
        pv = preview('revenue_growth', dict(bear=-0.6, base=0.1, bull=0.3), P)
        self.assertGreater(pv['probability_outside_theoretical_bounds']['below'], 0.0)
        self.assertLess(pv['quantile_table']['P0.1'], -1.0)        # reported, not clipped


class TestDeterministicAndValidation(unittest.TestCase):
    def test_equal_values_never_get_invented_volatility(self):
        eq = dict(bear=0.25, base=0.25, bull=0.25)
        r = M.calibrate('reference_rate', eq, P, spec())
        self.assertEqual(r['status'], 'invalid')
        self.assertIn('deterministic method', ' '.join(r['problems']))
        r = M.calibrate('reference_rate', eq, None, spec('deterministic'))
        d = r['dist']
        self.assertEqual((r['status'], d.mean, d.variance), ('ok', 0.25, 0.0))
        self.assertEqual({M.summarize(d)['quantiles'][k] for k in ('P0.1', 'P50', 'P99.9')}, {0.25})
        pv = preview('reference_rate', eq, None, spec=spec('deterministic'))
        self.assertEqual(pv['point_masses'], [dict(value=0.25, mass=1.0)])
        self.assertEqual(pv['status'], 'ok')

    def test_deterministic_is_not_incomplete_but_needs_the_base(self):
        self.assertEqual(M.calibrate('cash_tax_rate', dict(bear=None, base=0.25, bull=None),
                                     None, spec('deterministic'))['status'], 'ok')
        self.assertEqual(M.calibrate('cash_tax_rate', dict(bear=0.3, base=None, bull=0.2),
                                     None, spec('deterministic'))['status'], 'incomplete')
        self.assertEqual(M.calibrate('revenue_growth', dict(bear=None, base=0.1, bull=0.2), P,
                                     spec())['status'], 'incomplete')

    def test_invalid_anchors_and_specifications(self):
        bad_pct = [dict(bear=0.5, base=0.5, bull=0.9), dict(bear=0.9, base=0.5, bull=0.1),
                   dict(bear=0.1, base=0.4, bull=0.9), dict(bear=0.0, base=0.5, bull=0.9)]
        for pc in bad_pct:
            self.assertEqual(M.calibrate('revenue_growth', V, pc, spec())['status'], 'invalid', pc)
        cases = [dict(spec(), method='lognormal'), dict(spec(), method_version=2),
                 spec('piecewise_student_t_quantile', nu=None),
                 dict(spec('piecewise_student_t_quantile', nu=5), parameter_sources={}),
                 spec('piecewise_student_t_quantile', nu=0.5), dict(spec(), nu=5.0),
                 dict(spec(), interpretation='mean'), dict(spec(), stress=[dict(label='', value=1)]),
                 dict(spec(), stress=[dict(label='a', value=1), dict(label='a', value=2)]),
                 spec('bounded_piecewise_normal_quantile'), {'method': 'piecewise_normal_quantile'}]
        cases += [dict(spec('piecewise_student_t_quantile', nu=5), parameter_sources='x'),
                  dict(spec('piecewise_student_t_quantile'), nu='5'), dict(spec(), support=None),
                  dict(spec(), stress='x'), 'not a dict']
        for sp in cases:
            if isinstance(sp, dict):
                self.assertNotEqual(M.calibrate('revenue_growth', V, P, sp)['status'], 'ok', sp)
            pv = preview('revenue_growth', V, P, spec=sp)       # never raises on bad input
            self.assertNotEqual(pv['status'], 'ok', sp)
        self.assertEqual(M.calibrate('revenue', dict(bear=90, base=100, bull=110), P,
                                     spec())['status'], 'refused')

    def test_unweighted_stress_scenarios_get_no_probability(self):
        sp = spec(stress=[dict(label='covid-type shock', value=-0.35)])
        pv = preview('revenue_growth', V, P, spec=sp, thresholds=[('severe', -0.2)])
        st = pv['tail']['stress'][0]
        self.assertEqual((st['label'], st['value']), ('covid-type shock', -0.35))
        self.assertIn('no probability is assigned', st['note'])
        th = [r for r in pv['tail']['thresholds'] if r['direction'] == 'below'][0]
        self.assertTrue(th['adverse'])
        self.assertLess(th['conditional_mean'], -0.2)

    def test_reproducible(self):
        for sp in (spec(), spec('piecewise_student_t_quantile', nu=4.0),
                   spec('bounded_piecewise_normal_quantile',
                        support=dict(kind='lower', lower=-1.0, upper=None, basis='theoretical'))):
            a = json.dumps(preview('revenue_growth', V, P, spec=sp), sort_keys=True, default=str)
            b = json.dumps(preview('revenue_growth', V, P, spec=sp), sort_keys=True, default=str)
            self.assertEqual(a, b)
            self.assertEqual(M.spec_fingerprint(sp), M.spec_fingerprint(json.loads(json.dumps(sp))))

    def test_registry_documents_every_method(self):
        for mid, m in M.METHODS.items():
            for k in ('definition', 'support', 'moments', 'tails', 'interpretation', 'refuse_when',
                      'version'):
                self.assertTrue(m[k], (mid, k))
        for drv in M.SUPPORT_REVIEW:
            self.assertIn(M.SUPPORT_REVIEW[drv]['kind'], M.SUPPORT_KINDS)
        self.assertIn('practical', M.SUPPORT_REVIEW['maintenance_capex_pct']['note'])
        self.assertTrue(M.unbounded_allowed('reference_rate'))
        self.assertFalse(M.unbounded_allowed('customer_retention'))

    def test_segments_show_the_discontinuity_and_are_not_smoothed(self):
        pv = preview('revenue_growth', V, P)
        left, right = pv['segments']
        self.assertLess(left['x'][-1], 0.10)
        self.assertEqual(right['x'][0], 0.10)
        jump = right['pdf'][0] / left['pdf'][-1]
        self.assertAlmostEqual(jump, pv['downside_scale'] / pv['upside_scale'], delta=1e-6)


if __name__ == '__main__':
    unittest.main()
