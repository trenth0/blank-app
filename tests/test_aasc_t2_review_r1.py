"""PR #22 independent review (AASC-II-R01, R02, R03, R05; engine level, every CI job).

R01  one event convention: 'below' = X <= x (inclusive), 'above' = X > x (strict), used for
     probabilities, partial moments and conditional means alike; a point mass has no probability
     in a strict tail at its own value; conditional means lie inside the conditioned event.
R02  bounded method: no silent exponent clipping, no exact-boundary quantiles, analytic moments
     and partial moments for the one-sided (log) transforms, tail expectations beyond any finite
     integration range, an explicit numerical envelope; 'undefined' (does not exist) is distinct
     from 'numerically unavailable' (exists, cannot be computed reliably here).
R03  legitimate Tranche I histories (fixtures produced by the predecessor code, main 3023a84)
     restore without losing approvals; approvals of now-uncalibratable combinations are kept as
     historical evidence and are not eligible.
R05  approval is separate from economic and numerical eligibility for future joint simulation.
"""
import json
import math
import unittest
from pathlib import Path
from statistics import NormalDist

from credit_engine.aasc import AascError, AnchorLedger, ForecastLedger, examples
from credit_engine.aasc import methods as M
from credit_engine.aasc.calibration import preview

N = NormalDist()
FIX = Path(__file__).resolve().parent / 'fixtures'
P = dict(bear=0.1, base=0.5, bull=0.9)


def spec(method='piecewise_normal_quantile', **kw):
    if method == 'piecewise_student_t_quantile' and 'sources' not in kw:
        kw['sources'] = dict(nu='test')
    return M.default_spec(method, **kw)


def lower_log(lower=0.0, basis='practical'):
    return spec('bounded_piecewise_normal_quantile', sources=dict(support='test practical floor'),
                support=dict(kind='lower', lower=lower, upper=None, basis=basis))


class TestR01DeterministicTails(unittest.TestCase):
    def test_point_mass_at_threshold_equality(self):
        for b in (0.25, -0.03, 0.0):
            d = M.calibrate('reference_rate', dict(bear=None, base=b, bull=None), None,
                            spec('deterministic'))['dist']
            self.assertEqual(M.beyond(d, b, 'below'), 1.0)          # X <= b
            self.assertEqual(M.beyond(d, b, 'above'), 0.0)          # X > b: strict, no mass
            self.assertEqual(M.conditional_mean(d, b, 'below')[0], b)
            self.assertIsNone(M.conditional_mean(d, b, 'above')[0])
            self.assertEqual(M.beyond(d, b - 0.01, 'above'), 1.0)
            self.assertEqual(M.conditional_mean(d, b - 0.01, 'above')[0], b)
            self.assertEqual(M.beyond(d, b - 0.01, 'below'), 0.0)
            self.assertIsNone(M.conditional_mean(d, b - 0.01, 'below')[0])
            self.assertEqual(M.probability_at(d, b), 1.0)

    def test_conditional_means_lie_inside_the_conditioned_event(self):
        dists = [M.calibrate('revenue_growth', dict(bear=-0.05, base=0.1, bull=0.18), P, s)['dist']
                 for s in (spec(), spec('piecewise_student_t_quantile', nu=3.0),
                           spec('bounded_piecewise_normal_quantile', support=dict(
                               kind='lower', lower=-1.0, upper=None, basis='theoretical')))]
        for d in dists:
            for x in (-0.9, -0.3, -0.05, 0.1, 0.18, 0.5, 2.0):
                lo, k = M.conditional_mean(d, x, 'below')
                hi, k2 = M.conditional_mean(d, x, 'above')
                if lo is not None:
                    self.assertLessEqual(lo, x)
                if hi is not None:
                    self.assertGreater(hi, x)

    def test_scenario_tables_use_the_same_convention(self):
        pv = preview('reference_rate', dict(bear=0.05, base=0.05, bull=0.05), None,
                     spec=spec('deterministic', stress=[dict(label='at the value', value=0.05)]))
        base_row = [r for r in pv['tail']['scenarios'] if r['scenario'] == 'base'][0]
        self.assertEqual((base_row['probability_below'], base_row['probability_above']), (1.0, 0.0))
        self.assertEqual(pv['tail']['stress'][0]['probability_above'], 0.0)
        self.assertEqual(pv['tail']['convention'], 'below: X <= x (inclusive); above: X > x (strict)')


class TestR02BoundedNumerics(unittest.TestCase):
    def lognormal_case(self, s=0.1):
        z = N.inv_cdf(0.9)
        vals = dict(bear=math.exp(-s * z), base=1.0, bull=math.exp(s * z))
        r = M.calibrate('reference_rate', vals, P, lower_log())
        self.assertEqual(r['status'], 'ok', r)
        return r['dist'], s

    def test_tail_expectation_beyond_any_integration_range(self):
        d, s = self.lognormal_case()
        x = math.exp(1.3)                               # z = 13 in the transformed space
        p = M.beyond(d, x, 'above')
        self.assertAlmostEqual(p, N.cdf(-13.0) if N.cdf(-13.0) > 0 else 0.5 * math.erfc(13 / math.sqrt(2)),
                               delta=1e-50)
        self.assertGreater(p, 0.0)
        cm, kind = M.conditional_mean(d, x, 'above')
        self.assertIsNotNone(cm)
        self.assertGreater(cm, x)                       # inside the event, never 0
        # independent analytic reference: E[e^Y | Y > 1.3], Y ~ N(0, 0.1^2) on this side
        ref = math.exp(s * s / 2) * (0.5 * math.erfc((13 - s) / math.sqrt(2))) / \
            (0.5 * math.erfc(13 / math.sqrt(2)))
        self.assertAlmostEqual(cm / ref, 1.0, delta=1e-10)

    def test_one_sided_moments_and_partials_are_analytic(self):
        d, s = self.lognormal_case(0.3)
        self.assertAlmostEqual(d.mean, math.exp(s * s / 2), delta=1e-14)
        self.assertAlmostEqual(d.variance, math.exp(2 * s * s) - math.exp(s * s), delta=1e-13)
        self.assertEqual(M.summarize(d)['moment_status']['mean'][:8], 'analytic')
        for x in (0.2, 0.9, 1.0, 1.4, 30.0):
            lo = d.lower_partial(x)
            y = math.log(x)
            ref = math.exp(s * s / 2) * N.cdf(y / s - s)
            self.assertAlmostEqual(lo, ref, delta=1e-13, msg=x)

    def test_no_silent_exponent_capping_or_boundary_quantiles(self):
        # huge transformed scale: anchors far apart on a log scale (legal entries)
        vals = dict(bear=1e-300, base=1.0, bull=1e300)
        r = M.calibrate('reference_rate', vals, P, lower_log())
        self.assertNotEqual(r['status'], 'ok')
        self.assertIn('numerical envelope', ' '.join(r['problems']))
        # percentiles near 0.5 blow up the transformed scale
        vals = dict(bear=0.9, base=1.0, bull=1.1)
        r = M.calibrate('reference_rate', vals, dict(bear=0.4999999, base=0.5, bull=0.5000001),
                        lower_log())
        self.assertNotEqual(r['status'], 'ok')
        self.assertIn('numerical envelope', ' '.join(r['problems']))
        self.assertIn('numerically_unsupported', preview('reference_rate', vals, dict(
            bear=0.4999999, base=0.5, bull=0.5000001), spec=lower_log())['status'])

    def test_near_boundary_values_are_inverted_or_refused_explicitly(self):
        sup = dict(kind='interval', lower=0.0, upper=1.0, basis='theoretical')
        for bull in (0.999, 0.999999, 1 - 1e-12):
            vals = dict(bear=0.9, base=0.95, bull=bull)
            r = M.calibrate('customer_retention', vals, P,
                            spec('bounded_piecewise_normal_quantile', support=sup))
            if r['status'] != 'ok':
                self.assertIn('numerical envelope', ' '.join(r['problems']))
                continue
            d = r['dist']
            for u in (1e-9, 1e-3, 0.1, 0.5, 0.9, 0.999, 1 - 1e-9):
                q = d.ppf(u)
                self.assertTrue(0.0 < q < 1.0, (bull, u, q))
                tail = d.cdf(q) if u < 0.5 else d.sf(q)
                # the documented envelope: tail probability reproduced to 1e-6 relative
                self.assertAlmostEqual(tail, min(u, 1 - u), delta=1e-6 * min(u, 1 - u),
                                       msg=(bull, u))

    def test_interval_tail_expectation_beyond_the_old_truncation(self):
        sup = dict(kind='interval', lower=0.0, upper=1.0, basis='theoretical')
        vals = dict(bear=0.85, base=0.92, bull=0.95)
        d = M.calibrate('customer_retention', vals, P,
                        spec('bounded_piecewise_normal_quantile', support=sup))['dist']
        lg = {k: math.log(v / (1 - v)) for k, v in vals.items()}
        su = (lg['bull'] - lg['base']) / N.inv_cdf(0.9)
        y = lg['base'] + 14.0 * su                       # z = 14 on the upper side
        x = 1 / (1 + math.exp(-y))
        cm, kind = M.conditional_mean(d, x, 'above')
        self.assertIsNotNone(cm)
        self.assertTrue(x < cm < 1.0, (x, cm))
        # independent reference: the test's own Simpson rule in z over (14, 40) for
        # E[X | Z > 14] with the weight exp(-(z^2 - 196)/2) (checked against SciPy quad, which
        # agrees with the implementation to 2.4e-14 when this test was written)
        def simpson(f, a, b, n=40000):
            h = (b - a) / n
            return (f(a) + f(b) + sum((4 if i % 2 else 2) * f(a + i * h)
                                      for i in range(1, n))) * h / 3
        wgt = lambda z: math.exp(-(z * z - 196.0) / 2)
        num = simpson(lambda z: wgt(z) / (1 + math.exp(-(lg['base'] + su * z))), 14.0, 40.0)
        den = simpson(wgt, 14.0, 40.0)
        self.assertAlmostEqual(cm, num / den, delta=1e-12)

    def test_undefined_and_unavailable_are_distinct(self):
        d = M.calibrate('revenue_growth', dict(bear=-0.05, base=0.1, bull=0.18), P,
                        spec('piecewise_student_t_quantile', nu=1.0))['dist']
        self.assertIn('UNDEFINED', M.summarize(d)['moment_status']['mean'])
        # a large but supported transformed scale whose variance overflows double precision
        vals = dict(bear=math.exp(-20 * 1.2815515655446004), base=1.0,
                    bull=math.exp(20 * 1.2815515655446004))
        r = M.calibrate('reference_rate', vals, P, lower_log())
        if r['status'] == 'ok':
            s = M.summarize(r['dist'])
            self.assertIn('NUMERICALLY UNAVAILABLE', s['moment_status']['variance'])
            self.assertIsNone(s['variance'])
            self.assertNotIn('UNDEFINED', s['moment_status']['variance'])

    def test_plotted_segments_stay_inside_their_side(self):
        for sp in (spec(), lower_log(-1.0, 'theoretical')):
            vals = dict(bear=-0.05, base=0.1, bull=0.18)
            drv = 'revenue_growth' if sp['method'] != 'bounded_piecewise_normal_quantile' else 'revenue_growth'
            pv = preview(drv, vals, P, spec=sp)
            left, right = pv['segments']
            self.assertTrue(all(x < 0.1 for x in left['x']))
            self.assertTrue(all(x >= 0.1 for x in right['x']))
            self.assertEqual(left['x'], sorted(left['x']))


class TestExtremeLegalInputs(unittest.TestCase):
    def test_seeded_sweep_never_crashes_and_keeps_the_invariants(self):
        import random
        rng = random.Random(20261217)
        sups = {'customer_retention': dict(kind='interval', lower=0.0, upper=1.0,
                                           basis='theoretical'),
                'revenue_growth': dict(kind='lower', lower=-1.0, upper=None, basis='theoretical'),
                'ebitda_margin': dict(kind='upper', lower=None, upper=1.0, basis='theoretical')}
        checked = refused = 0
        for _ in range(400):
            drv = rng.choice(list(sups))
            lo, hi = {'customer_retention': (1e-9, 1 - 1e-9), 'revenue_growth': (-1 + 1e-9, 50.0),
                      'ebitda_margin': (-5.0, 1 - 1e-9)}[drv]
            vals = sorted(rng.uniform(lo, hi) for _ in range(3))
            values = dict(bear=vals[0], base=vals[1], bull=vals[2])
            p_lo = rng.choice([1e-6, 0.01, 0.1, 0.3, 0.49, 0.4999999])
            p_hi = rng.choice([1 - 1e-6, 0.99, 0.9, 0.7, 0.51, 0.5000001])
            pct = dict(bear=p_lo, base=0.5, bull=p_hi)
            for sp in (spec('bounded_piecewise_normal_quantile', support=sups[drv]),
                       spec('piecewise_student_t_quantile', nu=rng.choice([1.0, 2.5, 30.0])),
                       spec()):
                r = M.calibrate(drv, values, pct, sp)          # must not raise
                pv = preview(drv, values, pct, spec=sp, thresholds=[('t', vals[0] - 0.01)])
                if r['status'] != 'ok':
                    refused += 1
                    self.assertNotEqual(pv['status'], 'ok')
                    continue
                checked += 1
                d = r['dist']
                q = [d.ppf(u) for u in (1e-9, 0.001, 0.5, 0.999, 1 - 1e-9)]
                self.assertEqual(q, sorted(q))
                self.assertTrue(all(d.support[0] < x < d.support[1] for x in q))
                for x in (vals[0], vals[1], vals[2]):
                    for direction in ('below', 'above'):
                        cm, kind = M.conditional_mean(d, x, direction)
                        if cm is not None:
                            self.assertTrue(cm <= x if direction == 'below' else cm > x,
                                            (drv, sp['method'], x, direction, cm))
                e = M.eligibility(drv, values, pct, sp, 'approved')
                if sp['method'] != 'bounded_piecewise_normal_quantile' and \
                        M.SUPPORT_REVIEW[drv]['kind'] != 'unbounded':
                    self.assertFalse(e['economic']['eligible'])
        self.assertGreater(checked, 200)
        self.assertGreater(refused, 10)


class TestR03LegacyHistories(unittest.TestCase):
    def restore(self, name):
        from workspace.aasc_state import AascWorkspace
        w = AascWorkspace()
        w.restore(json.load(open(FIX / name)))
        return w

    def test_predecessor_histories_restore_without_losing_approvals(self):
        for name in ('aasc_v2_bounded_and_normal.json', 'aasc_v2_removed_and_stale.json',
                     'aasc_v2_derived_attempt.json'):
            doc = json.load(open(FIX / name))
            w = self.restore(name)
            self.assertTrue(any('UPGRADED' in n for n in w.restore_notes), name)
            hist = w.anchors.history()
            self.assertEqual([(e['action'], e['by'], e['rationale'], e['percentiles'])
                              for e in hist],
                             [(e['action'], e['by'], e['rationale'], e['percentiles'])
                              for e in doc['anchors']['events']], name)
            self.assertTrue(all(e['origin'] == 'upgraded_from_format_2' for e in hist))
            # export and re-restore keep the same history
            from workspace.aasc_state import AascWorkspace
            x = AascWorkspace()
            x.restore(json.loads(json.dumps(w.to_document())))
            self.assertEqual(x.anchors.history(), hist)

    def test_legacy_approval_of_an_uncalibratable_combination_is_evidence_not_eligibility(self):
        w = self.restore('aasc_v2_bounded_and_normal.json')
        self.assertEqual(w.anchors.status('customer_retention', 1), 'approved')   # history kept
        e = w.anchors.eligibility('customer_retention', 1)
        self.assertFalse(e['joint_simulation_eligible'])
        self.assertIn('Tranche I', ' '.join(e['reasons']))
        self.assertIn('fresh', ' '.join(e['reasons']))
        ok = w.anchors.eligibility('revenue_growth', 1)
        self.assertEqual(ok['approval'], 'approved')
        w2 = self.restore('aasc_v2_derived_attempt.json')
        self.assertFalse(w2.anchors.eligibility('revenue', 1)['joint_simulation_eligible'])
        w3 = self.restore('aasc_v2_removed_and_stale.json')
        self.assertEqual(w3.anchors.status('ebitda_margin', 2), 'stale')
        self.assertEqual(w3.anchors.status('customer_retention', 2), 'not_set')
        self.assertEqual(w3.ledger.approval_state('base', 'revenue_growth', 1), 'approved')

    def test_a_fresh_approval_is_required_and_changes_nothing_in_the_history(self):
        w = self.restore('aasc_v2_bounded_and_normal.json')
        n = len(w.anchors.history())
        w.anchors.set('customer_retention', 1, P, 'Ana', 'recalibrated with bounds', 'approved',
                      spec=M.default_spec('bounded_piecewise_normal_quantile', support=dict(
                          kind='interval', lower=0.0, upper=1.0, basis='theoretical')))
        self.assertEqual(len(w.anchors.history()), n + 1)
        self.assertTrue(w.anchors.eligibility('customer_retention', 1)['joint_simulation_eligible'])


class TestR05Eligibility(unittest.TestCase):
    def ledger(self):
        led = ForecastLedger(examples.DEAL_ID)
        led.import_original(examples.synthetic_points(), 'Ana', 'x', kind='synthetic_example')
        return led

    def test_approval_is_not_eligibility(self):
        a = AnchorLedger(self.ledger())
        a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')     # unbounded growth
        e = a.eligibility('revenue_growth', 1)
        self.assertEqual(e['approval'], 'approved')
        self.assertFalse(e['economic']['eligible'])
        self.assertIn('outside the hard economic domain', ' '.join(e['economic']['reasons']))
        self.assertFalse(e['joint_simulation_eligible'])
        with self.assertRaises(AascError):
            a.require_eligible('revenue_growth', 1)
        a.set('revenue_growth', 1, P, 'Ana', 'bounded at -100%', 'approved', spec=M.default_spec(
            'bounded_piecewise_normal_quantile', support=dict(kind='lower', lower=-1.0, upper=None,
                                                             basis='theoretical')))
        self.assertTrue(a.eligibility('revenue_growth', 1)['joint_simulation_eligible'])
        a.require_eligible('revenue_growth', 1)

    def test_unbounded_domain_heavy_tails_and_proposals(self):
        a = AnchorLedger(self.ledger())
        vals_ok = a.forecast.current
        a.set('reference_rate', 1, dict(bear=0.9, base=0.5, bull=0.1), 'Ana', 'rates',
              'approved') if vals_ok.point('bear', 'reference_rate', 1) else None
        e = a.eligibility('reference_rate', 1)
        self.assertTrue(e['economic']['eligible'])
        self.assertTrue(e['joint_simulation_eligible'])
        a.set('reference_rate', 1, dict(bear=0.9, base=0.5, bull=0.1), 'Ana', 'fat tails',
              'approved', spec=spec('piecewise_student_t_quantile', nu=1.5))
        e = a.eligibility('reference_rate', 1)
        self.assertFalse(e['numerical']['eligible'])                       # infinite variance
        a.set('reference_rate', 1, dict(bear=0.9, base=0.5, bull=0.1), 'Ana', 'x', 'proposed')
        self.assertFalse(a.eligibility('reference_rate', 1)['joint_simulation_eligible'])

    def test_deterministic_and_stress_values_against_hard_bounds(self):
        pv = preview('customer_retention', dict(bear=0.85, base=0.92, bull=0.95), P,
                     spec=M.default_spec('bounded_piecewise_normal_quantile', support=dict(
                         kind='interval', lower=0.0, upper=1.0, basis='theoretical'),
                         stress=[dict(label='impossible', value=1.2),
                                 dict(label='severe', value=0.5)]))
        rows = {r['label']: r for r in pv['tail']['stress']}
        self.assertFalse(rows['impossible']['feasible'])
        self.assertIn('outside the hard economic domain', rows['impossible']['note'])
        self.assertTrue(rows['severe']['feasible'])
        e = M.eligibility('customer_retention', dict(bear=None, base=1.3, bull=None), None,
                          spec('deterministic'), 'approved')
        self.assertFalse(e['economic']['eligible'])

    def test_bounds_are_reported_separately(self):
        b = M.domain_report('maintenance_capex_pct', spec())
        self.assertEqual(b['hard'], dict(lower=0.0, upper=None))
        self.assertEqual(b['schema'], dict(lower=0.0, upper=1.0))
        self.assertIsNone(b['practical'])
        self.assertIn('coordinated', b['note'])

    def test_nu_changes_interior_quantiles_too(self):
        vals = dict(bear=-0.05, base=0.1, bull=0.18)
        q = [M.summarize(M.calibrate('revenue_growth', vals, P, s)['dist'])['quantiles']['P25']
             for s in (spec(), spec('piecewise_student_t_quantile', nu=3.0))]
        self.assertNotAlmostEqual(q[0], q[1], places=6)
        self.assertNotIn('only changes how fast', json.dumps(M.METHODS))


if __name__ == '__main__':
    unittest.main()
