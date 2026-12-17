"""AASC Tranche III joint preview (credit_engine.aasc.joint): marginal gate, Gaussian-copula
and AR(1) behaviour against INDEPENDENT analytic references (quadrant probabilities
1/4 + asin(rho) / (2 pi), products under independence, rho^|t-s| autocorrelation), joint events
recounted directly from the stored paths, approval / staleness / restore and production
isolation. Monte Carlo tolerances are 4.5 sample standard errors (seeds fixed: deterministic)."""
import copy
import json
import math
import random
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from credit_engine.aasc import AascError, AnchorLedger, ForecastLedger, examples
from credit_engine.aasc import dependence as D
from credit_engine.aasc import joint as J
from credit_engine.aasc import methods as M

ROOT = Path(__file__).resolve().parent.parent
TOL = 4.5
LOW = dict(bear=0.10, base=0.50, bull=0.90)
HIGH = dict(bear=0.90, base=0.50, bull=0.10)
SPECS = dict(
    revenue_growth=(LOW, M.default_spec('bounded_piecewise_normal_quantile', support=dict(
        kind='lower', lower=-1.0, upper=None, basis='theoretical'))),
    ebitda_margin=(LOW, M.default_spec('bounded_piecewise_normal_quantile', support=dict(
        kind='upper', lower=None, upper=1.0, basis='theoretical'))),
    reference_rate=(HIGH, M.default_spec()),
    customer_retention=(LOW, M.default_spec('bounded_piecewise_normal_quantile', support=dict(
        kind='interval', lower=0.0, upper=1.0, basis='theoretical'))),
    cash_tax_rate=(None, M.default_spec('deterministic')),
    working_capital_pct_incremental_revenue=(HIGH, M.default_spec(
        'piecewise_student_t_quantile', nu=5.0, sources=dict(nu='synthetic test assumption'))),
)
PROV = dict(source='analyst_judgment', rationale='synthetic test rationale', confidence='medium')
PERS = dict(method='common_ar1', version=1, source='analyst_judgment', rationale='synthetic')


def ledger(drivers=('revenue_growth', 'ebitda_margin', 'reference_rate'), periods=(1, 2, 3)):
    led = ForecastLedger(examples.DEAL_ID)
    led.import_original(examples.synthetic_points(), 'Ana', 'synthetic',
                        kind='synthetic_example')
    a = AnchorLedger(led)
    for d in drivers:
        for p in periods:
            pct, sp = SPECS[d]
            a.set(d, p, pct, 'Ana', 'synthetic approval', 'approved', spec=sp)
    return a


def spec(a, drivers, matrix, phi, periods=(1, 2, 3), rel=True):
    s = J.build_spec(a, list(drivers), list(periods), matrix=matrix,
                     persistence=dict(PERS, phi=phi), independence_rationale='synthetic')
    if rel:
        st = s['drivers']
        s['relationships'] = {J.pair_key(st[i], st[j]): dict(PROV) for i in range(len(st))
                              for j in range(i + 1, len(st))}
    return s


def approved_run(a, s, seed=7, n=4000, ack=False):
    dl = J.DependenceLedger(a)
    dl.record(s, 'Ana', 'synthetic approval', 'approved', J.spec_fingerprint(s),
              acknowledge_singular=ack)
    return dl, J.simulate(a, s, seed, n, 'approved', dl)


def quadrant(rho):
    return 0.25 + math.asin(rho) / (2 * math.pi)


def close(test, p_hat, p, n, msg=''):
    test.assertLess(abs(p_hat - p), TOL * math.sqrt(p * (1 - p) / n), msg)


class TestGate(unittest.TestCase):
    def test_proposed_missing_and_ineligible_marginals_block_without_substitution(self):
        a = ledger(('revenue_growth',), (1,))
        a.set('ebitda_margin', 1, LOW, 'Ana', '', 'proposed', spec=SPECS['ebitda_margin'][1])
        g = J.gate(a, ['revenue_growth', 'ebitda_margin', 'reference_rate'], [1])
        self.assertFalse(g['ok'])
        txt = ' '.join(g['problems'])
        self.assertIn('ebitda_margin, period 1: NOT eligible (no substitute is used)', txt)
        self.assertIn('reference_rate, period 1', txt)
        self.assertNotIn(('ebitda_margin', 1), g['cells'])
        a.set('ebitda_margin', 1, LOW, 'Ana', 'x', 'approved', spec=M.default_spec())
        g = J.gate(a, ['ebitda_margin'], [1])                      # unbounded on bounded
        self.assertIn('hard economic domain', ' '.join(g['problems']))
        with self.assertRaises(AascError):
            J.build_spec(a, ['ebitda_margin'], [1])

    def test_periods_must_be_consecutive(self):
        a = ledger(('reference_rate',), (1, 2, 3))
        self.assertIn('consecutive', ' '.join(J.gate(a, ['reference_rate'], [1, 3])['problems']))
        self.assertTrue(J.gate(a, ['reference_rate'], [3, 2])['problems'])

    def test_deterministic_driver_is_fixed_not_a_dimension(self):
        a = ledger(('reference_rate', 'cash_tax_rate'), (1, 2))
        s = spec(a, ['reference_rate', 'cash_tax_rate'], None, 0.3, periods=(1, 2))
        self.assertEqual(s['drivers'], ['reference_rate'])
        self.assertEqual(s['fixed_drivers'], ['cash_tax_rate'])
        self.assertEqual(s['matrix'], [[1.0]])
        dl, run = approved_run(a, s, n=200)
        self.assertEqual({run.value(k, 'cash_tax_rate', 2) for k in range(run.n)}, {0.21})
        self.assertEqual(run.N, 1)


class TestCopula(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = ledger()

    def run_(self, matrix, phi, n=20000, seed=11, drivers=('revenue_growth', 'ebitda_margin',
                                                           'reference_rate'), ack=False):
        s = spec(self.a, drivers, matrix, phi)
        return approved_run(self.a, s, seed, n, ack)[1]

    def test_identity_is_independence_and_medians_are_the_base(self):
        run = self.run_(D.identity(3), 0.0)
        for (d1, d2) in (('revenue_growth', 'ebitda_margin'), ('ebitda_margin',
                                                                'reference_rate')):
            b1, b2 = run.cells[(d1, 2)]['values']['base'], run.cells[(d2, 2)]['values']['base']
            x1, x2 = run.column('values', d1, 2), run.column('values', d2, 2)
            close(self, sum(1 for u in x1 if u <= b1) / run.n, 0.5, run.n)
            close(self, sum(1 for u, v in zip(x1, x2) if u <= b1 and v <= b2) / run.n, 0.25,
                  run.n)

    def test_positive_and_negative_correlation_quadrants(self):
        for rho in (0.6, -0.6):
            m = [[1, rho, 0], [rho, 1, 0], [0, 0, 1]]
            run = self.run_(m, 0.0)
            for p in (1, 3):
                b1 = run.cells[('revenue_growth', p)]['values']['base']
                b2 = run.cells[('ebitda_margin', p)]['values']['base']
                x1, x2 = run.column('values', 'revenue_growth', p), run.column(
                    'values', 'ebitda_margin', p)
                close(self, sum(1 for u, v in zip(x1, x2) if u <= b1 and v <= b2) / run.n,
                      quadrant(rho), run.n, (rho, p))

    def test_perfect_correlation(self):
        for rho in (1.0, -1.0):
            m = [[1, rho, 0], [rho, 1, 0], [0, 0, 1]]
            with self.assertRaises(AascError) as e:
                self.run_(m, 0.2, n=100)
            self.assertIn('acknowledgement', str(e.exception))
            run = self.run_(m, 0.2, n=500, ack=True)
            z1, z2 = run.column('latent', 'revenue_growth', 2), run.column('latent',
                                                                         'ebitda_margin', 2)
            for u, v in zip(z1, z2):
                self.assertAlmostEqual(v, rho * u, delta=1e-12)
            self.assertAlmostEqual(D.spearman(run.column('values', 'revenue_growth', 2),
                                              run.column('values', 'ebitda_margin', 2)), rho,
                                   delta=1e-12)

    def test_driver_order_consistency(self):
        m = [[1, .7, 0], [.7, 1, -.5], [0, -.5, 1]]           # order g, m, r
        perm = ['reference_rate', 'revenue_growth', 'ebitda_margin']
        pm = [[1, 0, -.5], [0, 1, .7], [-.5, .7, 1]]           # same relationships, order r, g, m
        r1 = self.run_(m, 0.0, n=8000)
        r2 = self.run_(pm, 0.0, n=8000, drivers=perm)
        self.assertEqual(r2.drivers, perm)
        for run in (r1, r2):
            for (x, y), rho in ((('revenue_growth', 'ebitda_margin'), .7),
                                (('ebitda_margin', 'reference_rate'), -.5),
                                (('revenue_growth', 'reference_rate'), 0.0)):
                est = D.pearson(run.column('latent', x, 1), run.column('latent', y, 1))
                self.assertLess(abs(est - rho), TOL * (1 - rho * rho) / math.sqrt(run.n),
                                (run.drivers, x, y))

    def test_marginal_reconciliation_and_identity(self):
        m = [[1, .5, -.3], [.5, 1, -.2], [-.3, -.2, 1]]
        run = self.run_(m, 0.6)
        rows = J.marginal_reconciliation(run)
        self.assertEqual(len(rows), 3 * 3 * 5)
        for r in rows:
            self.assertLess(abs(r['z']), TOL, r)
        ids = {(m_['driver_id'], m_['period_index']): m_['calibration_fingerprint']
               for m_ in run.record['marginal_calibrations']}
        for (d, p), fp in ids.items():
            self.assertEqual(fp, self.a.get(d, p)['calibration_fingerprint'])
        # an independent check of the transformation for the unbounded normal marginal
        cell = run.cells[('reference_rate', 2)]['dist']
        z = run.latent[run.idx(17, 1, 2)]
        ref = cell.base + (cell.s_down if z < 0 else cell.s_up) * z
        self.assertEqual(run.values[run.idx(17, 1, 2)], ref)

    def test_latent_and_operating_correlation_disclosure(self):
        m = [[1, .5, -.3], [.5, 1, -.2], [-.3, -.2, 1]]
        run = self.run_(m, 0.0)
        for row in J.correlation_diagnostics(run):
            rho = row['input_latent']
            self.assertLess(abs(row['realised_latent'] - rho), TOL * row['latent_se'], row)
            # ranks are invariant under the increasing marginal maps: value Spearman equals the
            # latent Spearman exactly; its reference is (6 / pi) asin(rho / 2)
            zi = run.column('latent', row['pair'][0], row['period_index'])
            zj = run.column('latent', row['pair'][1], row['period_index'])
            self.assertAlmostEqual(row['realised_spearman_values'], D.spearman(zi, zj),
                                   delta=1e-12)
            self.assertLess(abs(row['realised_spearman_values'] - 6 / math.pi * math.asin(
                rho / 2)), TOL * 1.1 / math.sqrt(run.n))
            self.assertIn('realised_pearson_values', row)

    def test_stationary_ar1(self):
        phi = 0.7
        m = [[1, .5, -.3], [.5, 1, -.2], [-.3, -.2, 1]]
        run = self.run_(m, phi)
        n = run.n
        for d in run.drivers:
            for p in run.periods:
                mm = D.robust_moments(run.column('latent', d, p))
                self.assertLess(abs(mm['mean']), TOL / math.sqrt(n))
                self.assertLess(abs(mm['variance'] - 1), TOL * math.sqrt(2 / n))
            z1, z2, z3 = (run.column('latent', d, p) for p in (1, 2, 3))
            self.assertLess(abs(D.pearson(z1, z2) - phi), TOL * (1 - phi ** 2) / math.sqrt(n))
            self.assertLess(abs(D.pearson(z1, z3) - phi ** 2),
                            TOL * (1 - phi ** 4) / math.sqrt(n))
            # quadrant across periods: corr(Z_1, Z_3) = phi^2
            close(self, sum(1 for u, v in zip(z1, z3) if u <= 0 and v <= 0) / n,
                  quadrant(phi ** 2), n)
        for p in (1, 2, 3):                                     # R preserved in every period
            est = D.pearson(run.column('latent', 'revenue_growth', p),
                            run.column('latent', 'ebitda_margin', p))
            self.assertLess(abs(est - 0.5), TOL * 0.75 / math.sqrt(n), p)
        # cross-driver, cross-period: R_ij phi^|t-s|
        est = D.pearson(run.column('latent', 'revenue_growth', 1),
                        run.column('latent', 'ebitda_margin', 3))
        self.assertLess(abs(est - 0.5 * phi ** 2), TOL / math.sqrt(n))
        for row in J.temporal_diagnostics(run):
            # AASC-III-R03: each transition over independent paths, and the pooled estimate with
            # its path-group jackknife standard error (no naive pooled SE)
            for tr in row['per_transition']:
                self.assertLess(abs(tr['estimate'] - phi), TOL * tr['se'])
            self.assertLess(abs(row['realised_lag1'] - phi), TOL * row['pooled_se'])

    def test_independent_periods(self):
        run = self.run_(D.identity(3), 0.0, n=8000)
        est = D.pearson(run.column('latent', 'ebitda_margin', 1),
                        run.column('latent', 'ebitda_margin', 2))
        self.assertLess(abs(est), TOL / math.sqrt(run.n))


class TestEvents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = ledger()
        m = [[1, .5, -.3], [.5, 1, -.2], [-.3, -.2, 1]]
        cls.s = spec(cls.a, ['revenue_growth', 'ebitda_margin', 'reference_rate'], m, 0.5)
        cls.dl, cls.jr = approved_run(cls.a, cls.s, 3, 20000)

    def cond(self, d, p, side, th=None):
        return dict(driver_id=d, period_index=p, side=side,
                    threshold=th if th is not None else dict(scenario='bear'))

    def recount(self, conds, rule):
        n = 0
        for k in range(self.jr.n):
            h = []
            for c in conds:
                cell = self.jr.cells[(c['driver_id'], c['period_index'])]
                x = cell['values'][c['threshold']['scenario']] if isinstance(
                    c['threshold'], dict) else c['threshold']
                v = self.jr.value(k, c['driver_id'], c['period_index'])
                h.append(v <= x if c['side'] == 'below' else v > x)
            n += rule(h)
        return n

    def test_two_adverse_drivers_against_the_copula_and_independence(self):
        conds = [self.cond('revenue_growth', 1, 'below'), self.cond('ebitda_margin', 1, 'below')]
        r = J.evaluate_event(self.jr, dict(name='x', kind='all', conditions=conds))
        self.assertEqual(r['count'], self.recount(conds, all))
        self.assertAlmostEqual(r['independence_reference'], 0.01, delta=1e-12)
        self.assertAlmostEqual(r['copula_reference'],
                               _phi2_independent(-1.2815515655446004, -1.2815515655446004, 0.5),
                               delta=1e-7)
        close(self, r['frequency'], r['copula_reference'], self.jr.n)
        self.assertIn('X <= -0.05 (bear value) [adverse direction]', r['inequalities'][0])
        # rate ABOVE its bear value is the adverse direction for rates
        conds = [self.cond('revenue_growth', 2, 'below'), self.cond('reference_rate', 3, 'above')]
        r = J.evaluate_event(self.jr, dict(name='y', kind='all', conditions=conds))
        self.assertAlmostEqual(r['copula_reference_latent_correlation'], -0.3 * 0.5, delta=1e-15)  # R phi^|2-3|
        close(self, r['frequency'], r['copula_reference'], self.jr.n)

    def test_any_at_least_and_consecutive_recounted(self):
        conds = [self.cond('revenue_growth', p, 'below') for p in (1, 2, 3)]
        for kind, k, rule in (('any', None, any), ('at_least', 2, lambda h: sum(h) >= 2),
                              ('consecutive', 2, lambda h: (h[0] and h[1]) or (h[1] and h[2]))):
            ev = dict(name=kind, kind=kind, k=k, conditions=conds)
            r = J.evaluate_event(self.jr, ev)
            self.assertEqual(r['count'], self.recount(conds, rule), kind)
        bad = dict(kind='consecutive', k=2, conditions=[conds[0], conds[2]])
        self.assertTrue(J.event_problems(bad, self.jr))
        mixed = dict(kind='consecutive', k=2, conditions=[conds[0], self.cond(
            'ebitda_margin', 2, 'below')])
        self.assertTrue(J.event_problems(mixed, self.jr))

    def test_independence_run_matches_the_product_and_pairs_paths(self):
        ind = J.simulate(self.a, J.independence_spec(self.s), 3, 20000, 'independence')
        conds = [self.cond('revenue_growth', 1, 'below'), self.cond('ebitda_margin', 1, 'below')]
        ev = dict(name='x', kind='all', conditions=conds)
        rows = J.compare_event({'approved': self.jr, 'independence': ind}, ev)
        close(self, rows[1]['frequency'], 0.01, ind.n)
        self.assertTrue(rows[1]['paired_with_first'])
        self.assertAlmostEqual(rows[1]['difference_vs_first'],
                               rows[1]['frequency'] - rows[0]['frequency'], delta=1e-15)
        self.assertGreater(rows[1]['paired_se'], 0)
        # common random numbers: identical innovations, different transformed paths
        self.assertNotEqual(ind.values[ind.idx(0, 1, 0)], self.jr.values[self.jr.idx(0, 1, 0)])
        self.assertEqual(ind.latent[ind.idx(0, 0, 0)],
                         J.simulate(self.a, J.independence_spec(self.s), 3, 2,
                                    'independence').latent[0])

    def test_region_zero_frequency_and_deterministic_equality(self):
        conds = [self.cond('revenue_growth', 1, 'below', -0.9),
                 self.cond('ebitda_margin', 1, 'below', -5.0)]
        r = J.evaluate_event(self.jr, dict(name='z', kind='all', conditions=conds))
        self.assertEqual(r['count'], 0)
        self.assertIn('NOT proof', r['note'])
        a = ledger(('reference_rate', 'cash_tax_rate'), (1,))
        s = spec(a, ['reference_rate', 'cash_tax_rate'], None, 0.0, periods=(1,))
        _, run = approved_run(a, s, n=50)
        r = J.evaluate_event(run, dict(name='tax', kind='all', conditions=[
            self.cond('cash_tax_rate', 1, 'below', dict(scenario='bear'))]))
        self.assertEqual(r['count'], 50)
        self.assertIn('EQUALITY only', r['deterministic_equality'][0])
        r = J.evaluate_event(run, dict(name='tax', kind='all', conditions=[
            self.cond('cash_tax_rate', 1, 'above', dict(scenario='bear'))]))
        self.assertEqual(r['count'], 0)                       # strict: equality is not above

    def test_breach_frequencies_and_persistence(self):
        for row in J.scenario_breaches(self.jr):
            close(self, row['frequency'], row['approved_probability'], self.jr.n, row)
        for row in J.persistence_diagnostics(self.jr):
            self.assertGreater(row['conditional'], row['unconditional'])


class TestReproducibilityAndValidity(unittest.TestCase):
    def test_reproducible_and_seed_sensitive(self):
        a = ledger(('revenue_growth', 'reference_rate'), (1, 2))
        s = spec(a, ['revenue_growth', 'reference_rate'], [[1, .3], [.3, 1]], 0.4, (1, 2))
        dl, r1 = approved_run(a, s, 5, 300)
        random.seed(123)
        r2 = J.simulate(a, s, 5, 300, 'approved', dl)
        self.assertEqual(r1.record, r2.record)
        self.assertEqual(r1.values, r2.values)
        self.assertNotEqual(J.simulate(a, s, 6, 300, 'approved', dl).record['path_digest'],
                            r1.record['path_digest'])
        ok, _ = J.verify_run(a, r1.record, dl)
        self.assertTrue(ok)
        rec = r1.record
        for key in ('deal_id', 'forecast_version', 'forecast_fingerprint', 'marginal_calibrations',
                    'dependence_spec_fingerprint', 'driver_order', 'periods', 'copula', 'matrix',
                    'persistence', 'rng', 'rng_implementation', 'seed', 'n_paths', 'run_id',
                    'validation', 'preview_only'):
            self.assertIn(key, rec)
        self.assertTrue(rec['preview_only'])
        self.assertEqual(J.path_table(r1, 0)[0]['latent'], r1.latent[0])

    def test_invalid_draws_fail_the_run_explicitly(self):
        a = ledger(('customer_retention',), (1,))
        s = spec(a, ['customer_retention'], None, 0.0, periods=(1,))
        dl = J.DependenceLedger(a)
        dl.record(s, 'Ana', 'x', 'approved', J.spec_fingerprint(s))
        for bad in (1.0, math.nan, 1.5):
            with mock.patch.object(D, 'latent_value', return_value=bad):
                with self.assertRaises(AascError) as e:
                    J.simulate(a, s, 1, 10, 'approved', dl)
            self.assertIn('never clipped, dropped or resampled', str(e.exception))
            self.assertIn('the run fails', str(e.exception))

    def test_aggregation_with_extreme_but_eligible_marginals(self):
        a = ledger(('revenue_growth',), (1,))
        z9 = 1.2815515655446004
        a.forecast.edit([dict(scenario_id=sc, driver_id='reference_rate', period_index=1, value=v)
                         for sc, v in (('bear', 1e154 * z9), ('base', 0.0),
                                       ('bull', -1e154 * z9))], 'Ana', 'extreme synthetic')
        a.set('reference_rate', 1, HIGH, 'Ana', 'extreme', 'approved', spec=M.default_spec())
        self.assertTrue(a.eligibility('reference_rate', 1)['joint_simulation_eligible'])
        s = spec(a, ['revenue_growth', 'reference_rate'], [[1, .4], [.4, 1]], 0.0, (1,))
        _, run = approved_run(a, s, 2, 2000)
        row = J.correlation_diagnostics(run)[0]
        self.assertTrue(math.isfinite(row['realised_pearson_values']))
        mm = D.robust_moments(run.column('values', 'reference_rate', 1))
        self.assertTrue(math.isfinite(mm['mean']))
        self.assertTrue(mm['variance'] is None or math.isfinite(mm['variance']))
        self.assertTrue(all(math.isfinite(r['P90']) for r in J.percentile_trajectories(run)))

    def test_size_limits(self):
        a = ledger(('reference_rate',), (1,))
        s = spec(a, ['reference_rate'], None, 0.0, periods=(1,))
        dl = J.DependenceLedger(a)
        dl.record(s, 'Ana', 'x', 'approved', J.spec_fingerprint(s))
        for n in (1, D.MAX_PATHS + 1, True):
            with self.assertRaises(AascError):
                J.simulate(a, s, 1, n, 'approved', dl)


class TestApprovalAndProvenance(unittest.TestCase):
    def setUp(self):
        self.a = ledger(('revenue_growth', 'ebitda_margin'), (1, 2))
        self.s = spec(self.a, ['revenue_growth', 'ebitda_margin'], [[1, .4], [.4, 1]], 0.5,
                      (1, 2))
        self.dl = J.DependenceLedger(self.a)

    def test_provenance_rationale_and_displayed_identity(self):
        bare = copy.deepcopy(self.s)
        bare['relationships'] = {}
        with self.assertRaises(AascError) as e:
            self.dl.record(bare, 'Ana', 'x', 'approved', J.spec_fingerprint(bare))
        self.assertIn('source must be one of', str(e.exception))
        self.dl.record(bare, 'Ana', '', 'proposed', J.spec_fingerprint(bare))   # proposals ok
        with self.assertRaises(AascError) as e:
            self.dl.record(self.s, 'Ana', 'x', 'approved', 'f' * 64)
        self.assertIn('differs from the one displayed', str(e.exception))
        with self.assertRaises(AascError):
            self.dl.record(self.s, 'Ana', '', 'approved', J.spec_fingerprint(self.s))
        zero = spec(self.a, ['revenue_growth', 'ebitda_margin'], [[1, 0.0], [0.0, 1]], 0.5,
                    (1, 2), rel=False)
        zero['independence_rationale'] = ''
        self.assertTrue(any('independence is also an assumption' in p for p in
                            J.spec_problems(zero, for_approval=True)))
        nophi = spec(self.a, ['revenue_growth', 'ebitda_margin'], [[1, .4], [.4, 1]], None,
                     (1, 2))
        self.assertTrue(any('not been set' in p for p in J.spec_problems(nophi)))
        with self.assertRaises(AascError):
            J.simulate(self.a, nophi, 1, 10, 'illustrative')
        self.assertEqual(self.dl.status()['status'], 'proposed')

    def test_unsaved_values_never_used_by_an_approved_run(self):
        self.dl.record(self.s, 'Ana', 'x', 'approved', J.spec_fingerprint(self.s))
        edited = copy.deepcopy(self.s)
        edited['matrix'] = [[1, .6], [.6, 1]]
        with self.assertRaises(AascError) as e:
            J.simulate(self.a, edited, 1, 10, 'approved', self.dl)
        self.assertIn('unsaved values are never used', str(e.exception))
        run = J.simulate(self.a, edited, 1, 10, 'illustrative')
        self.assertEqual(run.record['kind'], 'illustrative')
        self.assertIsNone(run.record['approved_record_fingerprint'])

    def test_staleness_and_verified_carry_forward(self):
        self.dl.record(self.s, 'Ana', 'x', 'approved', J.spec_fingerprint(self.s))
        led = self.a.forecast
        led.edit([dict(scenario_id='base', driver_id='cash_tax_rate', period_index=1,
                       value=0.22)], 'Ana', 'unrelated edit')
        self.assertEqual(self.dl.status()['status'], 'approved')          # carried forward
        run = J.simulate(self.a, self.s, 1, 10, 'approved', self.dl)
        self.assertEqual(run.record['forecast_version'], led.snapshot().version)
        led.edit([dict(scenario_id='bear', driver_id='ebitda_margin', period_index=2,
                       value=0.19)], 'Ana', 'margin bear revised')
        st = self.dl.status()
        self.assertEqual(st['status'], 'stale')
        self.assertTrue(any('ebitda_margin, period 2' in r for r in st['reasons']))
        with self.assertRaises(AascError):
            J.simulate(self.a, self.s, 1, 10, 'approved', self.dl)
        with self.assertRaises(AascError) as e:                     # stale displayed config
            self.dl.record(self.s, 'Ana', 'again', 'approved', J.spec_fingerprint(self.s))
        self.assertIn('NOT eligible', str(e.exception))
        self.assertEqual(self.dl.history()[0]['action'], 'approved')      # history preserved

    def test_recalibration_stales_and_withdrawal(self):
        self.dl.record(self.s, 'Ana', 'x', 'approved', J.spec_fingerprint(self.s))
        self.a.set('revenue_growth', 1, dict(bear=0.05, base=0.5, bull=0.95), 'Ana',
                   'wider tails', 'approved', spec=SPECS['revenue_growth'][1])
        self.assertEqual(self.dl.status()['status'], 'stale')
        self.dl.withdraw('Ana')
        self.assertEqual(self.dl.status()['status'], 'not_set')
        self.assertEqual([e['action'] for e in self.dl.history()], ['approved', 'withdrawn'])

    def test_export_and_restore(self):
        self.dl.record(self.s, 'Ana', 'x', 'approved', J.spec_fingerprint(self.s))
        doc = json.loads(json.dumps(self.dl.to_document()))
        back = J.DependenceLedger.from_document(doc, self.a)
        self.assertEqual(back.history(), self.dl.history())
        self.assertEqual(back.status()['status'], 'approved')
        bad = copy.deepcopy(doc)
        bad['events'][0]['spec']['matrix'][0][1] = 0.5
        with self.assertRaises(AascError):
            J.DependenceLedger.from_document(bad, self.a)
        bad = copy.deepcopy(doc)
        bad['events'][0]['seq'] = 2
        with self.assertRaises(AascError):
            J.DependenceLedger.from_document(bad, self.a)
        other = ledger(('revenue_growth', 'ebitda_margin'), (1,))    # different anchor history
        with self.assertRaises(AascError) as e:
            J.DependenceLedger.from_document(doc, other)
        self.assertIn('calibration event', str(e.exception))      # exact event identities


class TestProductionIsolation(unittest.TestCase):
    def test_production_entry_points_never_load_the_joint_preview(self):
        code = ('import sys, model, simulate\n'
                'import credit_engine, credit_engine.paths\n'
                'bad = [m for m in sys.modules if m.startswith("credit_engine.aasc")]\n'
                'print("LOADED", bad)\n')
        out = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True,
                             text=True, timeout=120)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn('LOADED []', out.stdout)

    def test_no_production_module_imports_the_tranche_iii_modules(self):
        for f in ROOT.rglob('*.py'):
            rel = f.relative_to(ROOT).as_posix()
            if rel.startswith(('tests/', 'credit_engine/aasc/', 'examples/', '.')) or \
                    rel in ('workspace/aasc_state.py',) or rel.startswith('workspace/ui/aasc'):
                continue
            txt = f.read_text(encoding='utf-8', errors='replace')
            self.assertNotIn('aasc.joint', txt, rel)
            self.assertNotIn('aasc.dependence', txt, rel)
            self.assertNotIn('aasc import joint', txt, rel)
            self.assertNotIn('aasc import dependence', txt, rel)


def _phi2_independent(h, k, rho, n=4000):
    from statistics import NormalDist
    nd = NormalDist()
    lo = -10.0
    s = math.sqrt(1 - rho * rho)
    step = (h - lo) / n
    f = [nd.pdf(lo + i * step) * nd.cdf((k - rho * (lo + i * step)) / s) for i in range(n + 1)]
    return step / 3 * (f[0] + f[-1] + 4 * sum(f[1:-1:2]) + 2 * sum(f[2:-1:2]))


if __name__ == '__main__':
    unittest.main()
