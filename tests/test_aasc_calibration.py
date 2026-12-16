"""AASC-04a: probability anchors, approval and the piecewise-normal quantile preview."""
import copy
import json
import math
import subprocess
import sys
import unittest
from pathlib import Path
from statistics import NormalDist

from credit_engine.aasc import (AascError, AnchorLedger, ForecastLedger, PiecewiseNormal,
                                calibration_table, preview, propose_for_snapshot,
                                propose_percentiles, validate_anchor)
from credit_engine.aasc import calibration as cal
from credit_engine.aasc import examples

ROOT = Path(__file__).resolve().parent.parent
N = NormalDist()
V = dict(bear=-0.05, base=0.10, bull=0.18)            # the specification's illustration
P = dict(bear=0.10, base=0.50, bull=0.90)


def snap():
    led = ForecastLedger(examples.DEAL_ID)
    return led, led.import_original(examples.synthetic_points(), 'a', 'e', kind='synthetic_example')


class TestQuantileMathematics(unittest.TestCase):
    def setUp(self):
        self.pv = preview('revenue_growth', V, P)
        self.d = PiecewiseNormal(0.10, self.pv['downside_scale'], self.pv['upside_scale'])

    def test_anchors_are_reconciled_exactly(self):
        self.assertEqual(self.pv['status'], 'ok')
        self.assertAlmostEqual(self.d.ppf(0.10), -0.05, places=14)
        self.assertAlmostEqual(self.d.ppf(0.50), 0.10, places=15)
        self.assertAlmostEqual(self.d.ppf(0.90), 0.18, places=14)
        self.assertAlmostEqual(self.d.cdf(-0.05), 0.10, places=13)
        self.assertAlmostEqual(self.d.cdf(0.18), 0.90, places=13)
        self.assertEqual(self.pv['median'], 0.10)

    def test_scales_follow_the_specified_formula(self):
        self.assertAlmostEqual(self.pv['downside_scale'], (-0.05 - 0.10) / N.inv_cdf(0.10), places=14)
        self.assertAlmostEqual(self.pv['upside_scale'], (0.18 - 0.10) / N.inv_cdf(0.90), places=14)
        self.assertGreater(self.pv['downside_scale'], self.pv['upside_scale'])   # asymmetric
        self.assertGreater(self.pv['downside_scale'] / self.pv['upside_scale'], 1.8)

    def test_cdf_ppf_round_trip_and_monotone(self):
        prev = -math.inf
        for i in range(1, 200):
            u = i / 200
            x = self.d.ppf(u)
            self.assertGreater(x, prev)
            prev = x
            self.assertAlmostEqual(self.d.cdf(x), u, places=12)

    def test_closed_form_mean_and_variance_match_numerical_integration(self):
        n = 200000
        us = [(i + 0.5) / n for i in range(n)]
        xs = [self.d.ppf(u) for u in us]
        mean = sum(xs) / n
        var = sum((x - mean) ** 2 for x in xs) / n
        self.assertAlmostEqual(self.d.mean, mean, places=4)
        self.assertAlmostEqual(self.d.variance, var, places=4)
        self.assertAlmostEqual(self.pv['mean'], self.d.mean, places=15)
        # mean differs from the base/median because the distribution is asymmetric
        self.assertLess(self.pv['mean'], self.pv['median'])
        self.assertAlmostEqual(self.pv['mean_minus_base'], (self.d.s_up - self.d.s_down) /
                               math.sqrt(2 * math.pi), places=14)

    def test_density_integrates_to_one_and_each_half_is_one_half(self):
        lo, hi = self.d.ppf(1e-9), self.d.ppf(1 - 1e-9)
        n = 40000
        h = (hi - lo) / n
        tot = sum(self.d.pdf(lo + (i + 0.5) * h) for i in range(n)) * h
        self.assertAlmostEqual(tot, 1.0, places=4)
        b = 0.10
        left = sum(self.d.pdf(lo + (i + 0.5) * (b - lo) / n) for i in range(n)) * (b - lo) / n
        self.assertAlmostEqual(left, 0.5, places=5)

    def test_density_is_discontinuous_at_the_median_when_scales_differ(self):
        eps = 1e-9
        self.assertNotAlmostEqual(self.d.pdf(0.10 - eps), self.d.pdf(0.10 + eps), places=3)
        self.assertAlmostEqual(self.pv['density_jump_ratio_at_median'],
                               self.d.pdf(0.10 + eps) / self.d.pdf(0.10 - eps), places=6)
        sym = preview('revenue_growth', dict(bear=0.0, base=0.10, bull=0.20), P)
        self.assertAlmostEqual(sym['asymmetry_ratio'], 1.0, places=12)
        self.assertAlmostEqual(sym['mean'], sym['median'], places=14)         # symmetric: mean = base

    def test_outcomes_beyond_the_original_anchors_are_possible(self):
        self.assertAlmostEqual(self.pv['probability_beyond_low_anchor'], 0.10)
        self.assertAlmostEqual(self.pv['probability_beyond_high_anchor'], 0.10)
        self.assertLess(self.pv['p01'], -0.05)
        self.assertGreater(self.pv['p99'], 0.18)
        for e in self.pv['excursions']:
            self.assertGreater(e['prob_below_lower'], 0.0)
            self.assertGreater(e['prob_above_upper'], 0.0)
            self.assertLess(e['prob_below_lower'], 0.10)
        self.assertEqual(sorted(self.pv['percentiles'], key=float), list(self.pv['percentiles']))

    def test_extreme_tail_behaviour(self):
        for u in (1e-12, 1e-9, 1 - 1e-9, 1 - 1e-12):
            x = self.d.ppf(u)
            self.assertTrue(math.isfinite(x))
            self.assertAlmostEqual(self.d.cdf(x), u, places=9 if u < 0.5 else 8)
        # Gaussian tails: far tails are thin, and strictly ordered by side scale
        self.assertLess(self.d.ppf(1e-12), self.d.ppf(1e-9))
        with self.assertRaises(AascError):
            self.d.ppf(0.0)
        with self.assertRaises(AascError):
            self.d.ppf(1.0)
        pv = self.pv['percentiles']
        self.assertAlmostEqual(float(pv['0.001']) - 0.10, self.d.s_down * N.inv_cdf(0.001), places=12)

    def test_bounds_probability_for_unbounded_driver_is_reported_not_clipped(self):
        b = self.pv['probability_outside_theoretical_bounds']
        self.assertEqual(b['lower_bound'], -1.0)
        self.assertAlmostEqual(b['below'], 0.5 * math.erfc(1.1 / self.d.s_down / math.sqrt(2)),
                               places=30)
        self.assertGreater(b['below'], 0.0)
        self.assertLess(b['below'], 1e-6)
        self.assertEqual(self.pv['percentiles']['0.001'], self.d.ppf(0.001))     # unclipped
        m = preview('ebitda_margin', dict(bear=0.20, base=0.30, bull=0.42), P)
        self.assertEqual(m['probability_outside_theoretical_bounds']['upper_bound'], 1.0)

    def test_reproducible_and_deterministic(self):
        a = preview('revenue_growth', V, P, forecast_version=1, forecast_fingerprint='x')
        b = preview('revenue_growth', V, P, forecast_version=1, forecast_fingerprint='x')
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))

    def test_methodology_and_limitations_are_disclosed(self):
        self.assertEqual(self.pv['method_id'], 'piecewise_normal_quantile_v1')
        text = ' '.join(self.pv['limitations']).lower()
        for w in ('illustrative', 'median', 'discontinuous', 'thin', 'bounded', 'joint',
                  'paths'):
            self.assertIn(w, text)
        self.assertEqual(self.pv['production_effect'], 'none')
        self.assertIn('ILLUSTRATIVE', self.pv['label'])


class TestAnchorValidation(unittest.TestCase):
    def test_valid_and_adverse_higher_driver(self):
        self.assertEqual(validate_anchor('revenue_growth', V, P), [])
        # reference rate: adverse (bear) is HIGHER, so bear carries the HIGH percentile
        v = dict(bear=0.055, base=0.045, bull=0.040)
        self.assertEqual(validate_anchor('reference_rate', v, dict(bear=0.9, base=0.5, bull=0.1)), [])
        bad = validate_anchor('reference_rate', v, dict(bear=0.1, base=0.5, bull=0.9))
        self.assertTrue(any('not in the same order' in p for p in bad))

    def test_invalid_probability_ordering_and_values(self):
        cases = [
            (dict(bear=0.6, base=0.5, bull=0.9), 'below 0.5'),
            (dict(bear=0.1, base=0.5, bull=0.4), 'below 0.5'),
            (dict(bear=0.1, base=0.4, bull=0.9), 'exactly 0.5'),
            (dict(bear=0.1, base=0.5, bull=0.5), 'distinct'),
            (dict(bear=0.0, base=0.5, bull=0.9), 'strictly between'),
            (dict(bear=0.1, base=0.5, bull=1.0), 'strictly between'),
            (dict(bear=-0.2, base=0.5, bull=0.9), 'strictly between'),
        ]
        for pct, text in cases:
            self.assertTrue(any(text in p for p in validate_anchor('revenue_growth', V, pct)), pct)

    def test_invalid_numerical_anchor_ordering(self):
        for v in (dict(bear=0.2, base=0.10, bull=0.18), dict(bear=-0.05, base=0.20, bull=0.18),
                  dict(bear=-0.05, base=-0.06, bull=0.18)):
            self.assertTrue(any('same order as their percentiles' in p for p in
                                validate_anchor('revenue_growth', v, P)), v)
        deg = validate_anchor('revenue_growth', dict(bear=0.10, base=0.10, bull=0.18), P)
        self.assertTrue(any('degenerate' in p for p in deg))
        self.assertEqual(preview('revenue_growth', dict(bear=0.1, base=0.1, bull=0.18), P)['status'],
                         'invalid')

    def test_base_mean_interpretation_unsupported(self):
        p = validate_anchor('revenue_growth', V, P, interpretation='mean')
        self.assertTrue(any('never silently treated as the mean' in x for x in p))

    def test_missing_values_or_percentiles_mean_incomplete(self):
        self.assertEqual(preview('revenue_growth', None, P)['status'], 'incomplete')
        self.assertEqual(preview('revenue_growth', V, None)['status'], 'incomplete')
        self.assertEqual(preview('revenue_growth', dict(bear=None, base=.1, bull=.2), P)['status'],
                         'incomplete')
        self.assertTrue(validate_anchor('revenue_growth', dict(bear=None, base=.1, bull=.2), P))
        self.assertTrue(validate_anchor('revenue_growth', dict(bear=True, base=.1, bull=.2), P))
        self.assertTrue(validate_anchor('revenue_growth', V, dict(bear=.1, base=.5)))


class TestDriverRestrictions(unittest.TestCase):
    def test_bounded_drivers_are_refused_with_the_exact_mass_outside(self):
        r = preview('customer_retention', dict(bear=0.80, base=0.92, bull=0.97), dict(bear=.1, base=.5, bull=.9))
        self.assertEqual(r['status'], 'refused_bounded')
        self.assertIn('Refused', r['problems'][0])
        pw = PiecewiseNormal.from_anchors(0.92, (0.1, 0.80), (0.9, 0.97))
        self.assertAlmostEqual(r['probability_outside_domain']['above'], 1 - pw.cdf(1.0), places=14)
        self.assertGreater(r['probability_outside_domain']['above'], 0.0)
        self.assertNotIn('percentiles', r)                              # no distribution shown
        for drv, v in (('other_operating_cash_costs', dict(bear=2.6, base=2.0, bull=1.9)),
                       ('cash_tax_rate', dict(bear=.25, base=.21, bull=.18)),
                       ('maintenance_capex_pct', dict(bear=.04, base=.03, bull=.025))):
            pc = cal.propose_percentiles(drv)
            self.assertEqual(preview(drv, v, pc)['status'], 'refused_bounded', drv)

    def test_derived_variables_are_not_calibrated_independently(self):
        r = preview('revenue', dict(bear=90., base=110., bull=130.), P)
        self.assertEqual(r['status'], 'refused_derived')
        self.assertIn('double-count', r['problems'][0])

    def test_proposals_follow_adverse_direction_and_are_not_approvals(self):
        self.assertEqual(propose_percentiles('revenue_growth'), dict(bear=.1, base=.5, bull=.9))
        self.assertEqual(propose_percentiles('reference_rate'), dict(bear=.9, base=.5, bull=.1))
        self.assertIsNone(propose_percentiles('tax_da_pct'))            # analyst defined
        led, sn = snap()
        a = AnchorLedger()
        done = propose_for_snapshot(a, sn, 'synthetic')
        self.assertTrue(done)
        self.assertTrue(all(r['status'] == 'proposed' for r in a.records()))
        self.assertIsNone(a.get('tax_da_pct', 1))
        self.assertIsNone(a.get('cash_tax_rate', 1))                    # identical values: no proposal
        rows = calibration_table(sn, a)
        self.assertFalse(any(r['calibration'] == 'approved' for r in rows))
        self.assertTrue(any(r['calibration'] == 'incomplete' for r in rows))
        self.assertTrue(any(r['calibration'] == 'refused' for r in rows))
        self.assertTrue(any(r['calibration'] == 'illustrative' for r in rows))


class TestApprovalBinding(unittest.TestCase):
    def test_deterministic_scenarios_are_not_anchors_until_approved(self):
        led, sn = snap()
        a = AnchorLedger()
        row = next(r for r in calibration_table(sn, a) if r['driver_id'] == 'revenue_growth')
        self.assertEqual((row['anchor_status'], row['calibration']), ('not_set', 'incomplete'))
        vals = {s: sn.point(s, 'revenue_growth', 1)['value'] for s in ('bear', 'base', 'bull')}
        a.set('revenue_growth', 1, vals, P, 'Ana', status='proposed')
        self.assertEqual(a.status('revenue_growth', 1, vals), 'proposed')
        with self.assertRaises(AascError):
            a.set('revenue_growth', 1, vals, P, 'Ana', status='approved')       # rationale needed
        a.set('revenue_growth', 1, vals, P, 'Ana', 'bear = severe but plausible', 'approved')
        self.assertEqual(a.status('revenue_growth', 1, vals), 'approved')
        row = next(r for r in calibration_table(sn, a)
                   if (r['driver_id'], r['period_index']) == ('revenue_growth', 1))
        self.assertEqual(row['calibration'], 'approved')
        pv = preview('revenue_growth', vals, a.get('revenue_growth', 1)['percentiles'],
                     status='approved', approved_by='Ana')
        self.assertIn('Approved anchors (analyst Ana)', pv['label'])
        self.assertEqual(pv['calibration'], 'approved')

    def test_forecast_edit_makes_the_approval_stale_and_does_not_rewrite_it(self):
        led, sn = snap()
        a = AnchorLedger()
        vals = {s: sn.point(s, 'revenue_growth', 1)['value'] for s in ('bear', 'base', 'bull')}
        a.set('revenue_growth', 1, vals, P, 'Ana', 'why', 'approved')
        before = json.dumps(a.get('revenue_growth', 1), sort_keys=True)
        led.edit([dict(scenario_id='bull', driver_id='revenue_growth', period_index=1, value=0.2)],
                 'Ana', 'n')
        sn2 = led.current
        vals2 = {s: sn2.point(s, 'revenue_growth', 1)['value'] for s in ('bear', 'base', 'bull')}
        self.assertEqual(a.status('revenue_growth', 1, vals2), 'stale')
        self.assertEqual(json.dumps(a.get('revenue_growth', 1), sort_keys=True), before)
        row = next(r for r in calibration_table(sn2, a)
                   if (r['driver_id'], r['period_index']) == ('revenue_growth', 1))
        self.assertEqual(row['calibration'], 'stale')
        # and a calibration change never rewrites the forecast
        fp = led.current.fingerprint
        a.set('revenue_growth', 1, vals2, dict(bear=0.05, base=0.5, bull=0.95), 'Ana', 'r', 'approved')
        self.assertEqual(led.current.fingerprint, fp)

    def test_anchor_ledger_round_trip_and_malformed(self):
        a = AnchorLedger()
        a.set('revenue_growth', 1, V, P, 'Ana', 'r', 'approved')
        b = AnchorLedger.from_document(json.loads(json.dumps(a.to_document())))
        self.assertEqual(a.fingerprint(), b.fingerprint())
        for mut in (lambda d: d.__setitem__('format', 'x'), lambda d: d['records'][0].pop('by'),
                    lambda d: d['records'][0]['percentiles'].__setitem__('bear', 0.6),
                    lambda d: d.__setitem__('records', 'x')):
            d = copy.deepcopy(a.to_document())
            mut(d)
            with self.assertRaises(AascError):
                AnchorLedger.from_document(d)

    def test_unsupported_scenario_treatments_are_documented_not_recordable(self):
        self.assertNotIn('probability_weighted', cal.SUPPORTED_TREATMENTS)
        self.assertIn('probability_weighted', cal.SCENARIO_TREATMENTS)


class TestProductionIsolation(unittest.TestCase):
    def test_importing_and_running_production_code_never_loads_aasc(self):
        code = ("import sys, json; import credit_engine, model; import credit_engine.covenants; "
                "from credit_engine import inputs, paths; "
                "print('credit_engine.aasc' in sys.modules)")
        out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True)
        self.assertEqual(out.stdout.strip(), 'False', out.stderr)

    def test_no_production_module_imports_aasc(self):
        bad = []
        for path in list((ROOT / 'credit_engine').rglob('*.py')) + list((ROOT / 'workspace').rglob('*.py')) \
                + [ROOT / 'model.py', ROOT / 'simulate.py']:
            rel = path.relative_to(ROOT).as_posix()
            if rel.startswith('credit_engine/aasc/') or 'aasc' in path.name:
                continue
            if rel == 'workspace/ui/app.py' or rel == 'workspace/ui/home.py':
                continue                                           # navigation entry points only
            if 'aasc' in path.read_text().lower().replace('analyst-anchored', ''):
                bad.append(rel)
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
