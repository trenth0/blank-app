"""PR #22 independent re-review, AASC-II-R06 / R07 (engine level, every CI job).

R06  the numerical eligibility gate enforces a FINITE mean and a FINITE, NON-NEGATIVE variance
     directly; extreme but finite inputs never raise, never produce non-finite moments and never
     pass the gate; 'undefined' (does not exist) stays distinct from 'numerically unavailable'
     (exists, cannot be represented); a per-draw validity check is provided for any future
     sampler (explicit failure, no clipping, dropping or resampling).
R07  the bounded mode uses analytic candidates for the one-sided transforms (and the exact
     stationarity equation for the logit transform), or is reported unavailable; quadrature
     disclosures separate a Richardson ESTIMATE from a rigorous, integrand-dependent omitted-tail
     BOUND and the propagated mean term of the variance.
"""
import json
import math
import unittest
from statistics import NormalDist

from credit_engine.aasc import AascError, AnchorLedger, ForecastLedger
from credit_engine.aasc import methods as M
from credit_engine.aasc.calibration import preview
from credit_engine.aasc.schema import new_point

N = NormalDist()
P = dict(bear=0.1, base=0.5, bull=0.9)
Z9 = N.inv_cdf(0.9)


def spec(method='piecewise_normal_quantile', **kw):
    return M.default_spec(method, **kw)


def lower_log(lower=0.0):
    return spec('bounded_piecewise_normal_quantile', sources=dict(support='test floor'),
                support=dict(kind='lower', lower=lower, upper=None, basis='practical'))


class TestR06FiniteMomentGate(unittest.TestCase):
    def test_reviewer_example_overflowing_scale_squares(self):
        vals = dict(bear=-1e155, base=0.0, bull=1e155)                 # scales 7.8e154
        r = M.calibrate('reference_rate', vals, P, spec())              # must not raise
        if r['status'] == 'ok':
            sm = M.summarize(r['dist'])                                  # must not raise
            self.assertIsNone(sm['variance'])
            self.assertIn('NUMERICALLY UNAVAILABLE', sm['moment_status']['variance'])
            self.assertNotIn('UNDEFINED', sm['moment_status']['variance'])
        e = M.eligibility('reference_rate', vals, P, spec(), 'approved')
        self.assertFalse(e['numerical']['eligible'])
        self.assertFalse(e['joint_simulation_eligible'])
        pv = preview('reference_rate', vals, P)
        self.assertTrue(pv['sd'] is None or math.isfinite(pv['sd']))

    def test_reviewer_example_finite_squares_infinite_sum(self):
        s = 1e154
        vals = dict(bear=-s * Z9, base=0.0, bull=s * Z9)               # scales exactly ~1e154
        self.assertTrue(math.isinf(0.5 * (s * s + s * s)))             # the naive form overflows
        r = M.calibrate('reference_rate', vals, P, spec())
        self.assertEqual(r['status'], 'ok')
        v = r['dist'].variance
        # the scaled form returns the true, representable variance s^2 = 1e308 (never inf / nan)
        self.assertAlmostEqual(v / (r['dist'].s_up ** 2), 1.0, delta=1e-12)
        self.assertTrue(math.isfinite(v))
        e = M.eligibility('reference_rate', vals, P, spec(), 'approved')
        self.assertFalse(any('variance' in x for x in e['numerical']['reasons']), e)
        # one step further the TRUE variance (4e308) exceeds the double range: unavailable,
        # explicitly, and the gate refuses
        vals2 = {k: 2 * x for k, x in vals.items()}
        r2 = M.calibrate('reference_rate', vals2, P, spec())
        self.assertEqual(r2['status'], 'ok')
        self.assertIsNone(r2['dist'].variance)
        sm = M.summarize(r2['dist'])
        self.assertIsNone(sm['sd'])
        self.assertIn('NUMERICALLY UNAVAILABLE', sm['moment_status']['variance'])
        e2 = M.eligibility('reference_rate', vals2, P, spec(), 'approved')
        self.assertFalse(e2['joint_simulation_eligible'])
        self.assertTrue(any('no finite variance' in x for x in e2['numerical']['reasons']))

    def test_ordinary_values_are_unaffected(self):
        vals = dict(bear=0.055, base=0.045, bull=0.04)
        pct = dict(bear=0.9, base=0.5, bull=0.1)
        d = M.calibrate('reference_rate', vals, pct, spec())['dist']
        sd = (0.045 - 0.04) / Z9
        su = (0.055 - 0.045) / Z9
        ref = 0.5 * (sd * sd + su * su) - (su - sd) ** 2 / (2 * math.pi)
        self.assertAlmostEqual(d.variance, ref, delta=1e-18)
        self.assertTrue(M.eligibility('reference_rate', vals, pct, spec(),
                                      'approved')['joint_simulation_eligible'])

    def test_gate_checks_finiteness_directly(self):
        class Fake:                                        # a distribution reporting inf / nan
            def __init__(self, m, v):
                self.mean, self.variance = m, v
        for m, v in ((0.0, math.inf), (0.0, math.nan), (math.inf, 1.0), (0.0, -1e-30)):
            probs = M.moment_problems(Fake(m, v))
            self.assertTrue(probs, (m, v))
        self.assertEqual(M.moment_problems(Fake(0.0, 1.0)), [])

    def test_extreme_anchor_values_and_widths_never_raise(self):
        cases = [('reference_rate', dict(bear=-1.7e308, base=0.0, bull=1.7e308), spec()),
                 ('reference_rate', dict(bear=-1e300, base=1e300, bull=1.5e300), spec()),
                 ('reference_rate', dict(bear=1e-300, base=1.0, bull=1e300), lower_log()),
                 ('reference_rate', dict(bear=-1e307, base=0.0, bull=1e307),
                  spec('bounded_piecewise_normal_quantile', sources=dict(support='wide'),
                       support=dict(kind='interval', lower=-1.7e308, upper=1.7e308,
                                    basis='practical'))),
                 ('reference_rate', dict(bear=0.9, base=1.0, bull=1.1),
                  spec('piecewise_student_t_quantile', nu=2.0000001, sources=dict(nu='x')))]
        for drv, vals, sp in cases:
            r = M.calibrate(drv, vals, P, sp)
            pv = preview(drv, vals, P, spec=sp, thresholds=[('t', 0.5)])
            e = M.eligibility(drv, vals, P, sp, 'approved')
            if r['status'] == 'ok':
                sm = M.summarize(r['dist'])
                for k in ('mean', 'variance', 'sd'):
                    self.assertTrue(sm[k] is None or math.isfinite(sm[k]), (vals, k, sm[k]))
                if sm['variance'] is None or sm['mean'] is None:
                    self.assertFalse(e['numerical']['eligible'])
            else:
                self.assertIn(r['status'], ('numerically_unsupported', 'invalid', 'refused'))
                self.assertFalse(e['joint_simulation_eligible'])
            self.assertIn(pv['status'], ('ok', 'numerically_unsupported', 'invalid', 'refused'))

    def test_approval_and_restore_round_trip_with_extreme_values(self):
        led = ForecastLedger('D')
        led.enter_manual([new_point(s, 'reference_rate', 1, v) for s, v in
                          (('bear', 1e155), ('base', 0.0), ('bull', -1e155))], 'Ana')
        a = AnchorLedger(led)
        pct = dict(bear=0.9, base=0.5, bull=0.1)
        res = M.calibrate('reference_rate', dict(bear=1e155, base=0.0, bull=-1e155), pct, spec())
        if res['status'] == 'ok':
            a.set('reference_rate', 1, pct, 'Ana', 'extreme test', 'approved')
            self.assertFalse(a.eligibility('reference_rate', 1)['joint_simulation_eligible'])
            with self.assertRaises(AascError):
                a.require_eligible('reference_rate', 1)
        else:
            with self.assertRaises(AascError):
                a.set('reference_rate', 1, pct, 'Ana', 'extreme test', 'approved')
            a.set('reference_rate', 1, pct, 'Ana', 'extreme test', 'proposed')
        b = AnchorLedger.from_document(json.loads(json.dumps(a.to_document())), led)
        self.assertEqual(b.history(), a.history())
        self.assertFalse(b.eligibility('reference_rate', 1)['joint_simulation_eligible'])

    def test_per_draw_validity_check_fails_explicitly(self):
        d = M.calibrate('customer_retention', dict(bear=0.85, base=0.92, bull=0.95), P,
                        spec('bounded_piecewise_normal_quantile', support=dict(
                            kind='interval', lower=0.0, upper=1.0, basis='theoretical')))['dist']
        M.validate_draws(d, [0.5, 0.9, 0.999])
        for bad in ([0.5, 1.0], [0.5, math.nan], [0.0], [math.inf], [1.2]):
            with self.assertRaises(AascError) as e:
                M.validate_draws(d, bad)
            self.assertIn('never clipped, dropped or resampled', ' '.join(e.exception.problems))

    def test_validation_grid_is_documented_as_finite(self):
        doc = M.envelope_problems.__doc__
        self.assertIn('finite validation grid', ' '.join(doc.split()))
        self.assertIn('not a proof', ' '.join(doc.split()))


class TestR07BoundedModeAndErrors(unittest.TestCase):
    def test_reviewer_mode_example_far_below_the_search_range(self):
        vals = dict(bear=math.exp(-10 * Z9), base=1.0, bull=math.exp(0.1 * Z9))
        r = M.calibrate('reference_rate', vals, P, lower_log())
        self.assertEqual(r['status'], 'ok', r)
        d = r['dist']
        # analytic reference: lower side log-density -(y-b)^2/(2 sd^2) - log(sd) - y is maximal
        # at y = b - sd^2 = -100; compare with the right limit at the median
        sd, su = 10.0, 0.1
        cand = 0.5 * sd * sd - math.log(sd)                # log f at y* (b = 0), up to a constant
        right = -math.log(su)                              # right limit at the median
        self.assertGreater(cand, right)
        self.assertAlmostEqual(d.mode / math.exp(-100.0), 1.0, delta=1e-12)
        self.assertIn('analytic', M.summarize(d)['moment_status']['mode'])
        self.assertTrue(M.summarize(d)['mean'] is not None)

    def test_mode_at_the_median_limit_when_the_interior_candidate_is_lower(self):
        vals = dict(bear=math.exp(-0.1 * Z9), base=1.0, bull=math.exp(0.05 * Z9))
        d = M.calibrate('reference_rate', vals, P, lower_log())['dist']
        # cand = 0.005 - log(0.1) = 2.3076 < right = -log(0.05) = 2.9957: mode is the median
        self.assertAlmostEqual(d.mode, 1.0, delta=1e-15)

    def test_upper_transform_mode_analytic(self):
        vals = dict(bear=0.20, base=0.30, bull=0.36)
        d = M.calibrate('ebitda_margin', vals, P, spec(
            'bounded_piecewise_normal_quantile', support=dict(kind='upper', lower=None, upper=1.0,
                                                              basis='theoretical')))['dist']
        yb = -math.log(0.7)
        sd = (-math.log(0.8) - yb) / N.inv_cdf(0.1)
        su = (-math.log(0.64) - yb) / Z9
        # upper side log f = -(y-b)^2/(2 su^2) - log su + y, maximal at y = b + su^2
        cand = 0.5 * su * su - math.log(su)
        left = -math.log(sd)
        ref = 1 - math.exp(-(yb + su * su)) if cand > left else 0.30
        self.assertAlmostEqual(d.mode, ref, delta=1e-13)

    def test_logit_mode_solves_the_stationarity_equation(self):
        sup = dict(kind='interval', lower=0.0, upper=1.0, basis='theoretical')
        vals = dict(bear=0.85, base=0.92, bull=0.95)
        d = M.calibrate('customer_retention', vals, P, spec(
            'bounded_piecewise_normal_quantile', support=sup))['dist']
        lg = {k: math.log(v / (1 - v)) for k, v in vals.items()}
        sd = (lg['bear'] - lg['base']) / N.inv_cdf(0.1)
        su = (lg['bull'] - lg['base']) / Z9

        def logf(x):                                       # the test's own log-density
            y = math.log(x / (1 - x))
            s = sd if y < lg['base'] else su
            return -0.5 * ((y - lg['base']) / s) ** 2 - math.log(s) - math.log(x * (1 - x))
        grid = [1e-6 + (1 - 2e-6) * i / 400000 for i in range(400001)]
        ref = max(grid, key=logf)
        self.assertAlmostEqual(d.mode, ref, delta=5e-6)
        # the stationarity residual tanh(y/2) - (y - b)/s^2 vanishes at the reported mode
        y = math.log(d.mode / (1 - d.mode))
        s = sd if y < lg['base'] else su
        if abs(d.mode - 0.92) > 1e-12:
            self.assertAlmostEqual(math.tanh(y / 2) - (y - lg['base']) / s ** 2, 0.0, delta=1e-9)

    def test_mode_below_representable_precision_is_reported_unavailable(self):
        # lower bound 0, base 1, sd = 28: the analytic mode exp(-784) exists but underflows
        # double precision (it would round onto the bound 0), while every envelope quantile is
        # representable (the 1e-9 quantile is exp(-28 * 5.998) ~ 5e-74)
        vals = dict(bear=math.exp(-28 * Z9), base=1.0, bull=math.exp(0.1 * Z9))
        r = M.calibrate('reference_rate', vals, P, lower_log())
        self.assertEqual(r['status'], 'ok', r)
        sm = M.summarize(r['dist'])
        self.assertIsNone(sm['mode'])                      # never the bound itself
        self.assertIn('NUMERICALLY UNAVAILABLE', sm['moment_status']['mode'])
        # (the variance exp(2 * 28^2)-scale is also unrepresentable: the gate refuses on the
        # variance; the mode is a diagnostic, not a gate criterion)
        e = M.eligibility('reference_rate', vals, P, lower_log(), 'approved')
        self.assertFalse(e['numerical']['eligible'])
        self.assertTrue(any('no finite variance' in x for x in e['numerical']['reasons']))
        self.assertFalse(any('mode' in x for x in e['numerical']['reasons']))

    def test_quadrature_disclosure_separates_estimate_and_bounds(self):
        sup = dict(kind='interval', lower=0.0, upper=100.0, basis='practical')
        vals = dict(bear=40.0, base=55.0, bull=62.0)
        d = M.calibrate('reference_rate', vals, P, spec(
            'bounded_piecewise_normal_quantile', support=sup,
            sources=dict(support='x')))['dist']
        ne = d.numerical_error
        for k in ('mean', 'variance'):
            self.assertIn('estimate', ne[k])
            self.assertIn('omitted_tail_bound', ne[k])
            self.assertIn('not a rigorous bound', ne[k]['estimate_kind'])
        # the omitted-tail bounds scale with the integrand's own range: |x| <= 100 for the mean,
        # (x - m)^2 <= max(m, 100 - m)^2 for the variance (units of X^2), same omitted weight
        m = d.mean
        self.assertAlmostEqual(ne['variance']['omitted_tail_bound'] /
                               ne['mean']['omitted_tail_bound'],
                               max(m, 100.0 - m) ** 2 / 100.0, delta=1e-9)
        # the omitted weight itself is rigorously bounded (Mills ratio, t_max = sqrt(83)):
        # 2 * phi(t_max) / t_max / (1 - ...) per side, relative to the half-mass 1/2
        tmax = math.sqrt(83.0)
        w = math.exp(-0.5 * tmax * tmax) / tmax
        self.assertAlmostEqual(ne['mean']['omitted_tail_bound'],
                               100.0 * 2 * w / (1.0 - w), delta=1e-30)
        self.assertIn('propagated_mean_term', ne['variance'])
        self.assertLessEqual(ne['variance']['propagated_mean_term'],
                             (ne['mean']['estimate'] + ne['mean']['omitted_tail_bound']) ** 2 + 1e-300)
        # one-sided transforms are exact: no numerical error is claimed
        e = M.calibrate('reference_rate', dict(bear=0.9, base=1.0, bull=1.1), P, lower_log())
        self.assertIsNone(e['dist'].numerical_error)


if __name__ == '__main__':
    unittest.main()
