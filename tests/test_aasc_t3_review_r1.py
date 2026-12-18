"""PR #23 independent review (AASC-III-R01 .. R05), engine level. Reproduction tests written
BEFORE the corrections; each reproduces a reported failure or pins the corrected contract.

R01 restored dependence history and run records: complete exact marginal identities, forecast
    bindings, approval identities, singular acknowledgement, withdrawals and run manifests are
    validated structurally and relationally, even when every hash is recomputed (rehashed).
R02 no approval resurrection (A -> removed -> A, A -> B -> A); run authority at the engine
    boundary (deal, ledger, approval event, independence semantics); no coercion before validation.
R03 overflow-safe quantiles, qualified bivariate references, path-cluster temporal uncertainty,
    labelled unavailable diagnostics.
R04 base-only deterministic drivers, missing thresholds, equality conventions, analyst-defined
    directions, mixed deterministic / stochastic periods.
R05 immutable runs with integrity checks, current versus historical runs, matched comparisons.
"""
import copy
import json
import math
import unittest

from credit_engine.aasc import AascError, fingerprint
from credit_engine.aasc import dependence as D
from credit_engine.aasc import joint as J
from credit_engine.aasc import methods as M

from tests.test_aasc_t3_joint import LOW, SPECS, approved_run, ledger, spec

TOL = 4.5


def rehash_event(ev):
    ev['spec_fingerprint'] = J.spec_fingerprint(ev['spec'])
    body = {k: v for k, v in ev.items() if k != 'record_fingerprint'}
    ev['record_fingerprint'] = fingerprint(body)


def rehash_run(rec):
    rec['dependence_spec_fingerprint'] = J.spec_fingerprint(rec['dependence_spec'])
    body = {k: v for k, v in rec.items() if k != 'run_id'}
    rec['run_id'] = fingerprint(body)


def base_setup(drivers=('revenue_growth', 'ebitda_margin'), periods=(1, 2), matrix=None,
               phi=0.4):
    a = ledger(drivers, periods)
    m = matrix or [[1, .4], [.4, 1]]
    s = spec(a, list(drivers), m, phi, periods)
    dl = J.DependenceLedger(a)
    dl.record(s, 'Ana', 'synthetic approval', 'approved', J.spec_fingerprint(s))
    return a, s, dl


class TestR01RestoreIdentity(unittest.TestCase):
    def setUp(self):
        self.a, self.s, self.dl = base_setup()
        self.doc = json.loads(json.dumps(self.dl.to_document()))

    def refused(self, mutate, word=None):
        bad = copy.deepcopy(self.doc)
        mutate(bad['events'][0])
        rehash_event(bad['events'][0])
        with self.assertRaises(AascError) as e:
            J.DependenceLedger.from_document(bad, self.a)
        if word:
            self.assertIn(word, str(e.exception))

    def test_missing_and_empty_marginal_identities(self):
        self.refused(lambda ev: ev['spec']['marginals'].pop(), 'marginal')
        self.refused(lambda ev: ev['spec'].__setitem__('marginals', []), 'marginal')

    def test_wrong_driver_period_association(self):
        def swap(ev):
            m = ev['spec']['marginals']
            m[0]['calibration_fingerprint'], m[1]['calibration_fingerprint'] = \
                m[1]['calibration_fingerprint'], m[0]['calibration_fingerprint']
        self.refused(swap)

    def test_wrong_forecast_binding(self):
        self.refused(lambda ev: ev.__setitem__('forecast_fingerprint', 'f' * 64), 'forecast')
        self.refused(lambda ev: ev.__setitem__('forecast_version', 99), 'forecast')

    def test_tampered_matrix_summary_and_singular_acknowledgement(self):
        self.refused(lambda ev: ev['matrix_summary'].__setitem__('rank', 1))
        self.refused(lambda ev: ev.__setitem__('acknowledged_singular', True), 'singular')
        a2 = ledger(('revenue_growth', 'ebitda_margin'), (1, 2))
        s2 = spec(a2, ['revenue_growth', 'ebitda_margin'], [[1, 1.0], [1.0, 1]], 0.0, (1, 2))
        dl2 = J.DependenceLedger(a2)
        dl2.record(s2, 'Ana', 'x', 'approved', J.spec_fingerprint(s2), acknowledge_singular=True)
        doc = json.loads(json.dumps(dl2.to_document()))
        doc['events'][0]['acknowledged_singular'] = False
        rehash_event(doc['events'][0])
        with self.assertRaises(AascError) as e:
            J.DependenceLedger.from_document(doc, a2)
        self.assertIn('singular', str(e.exception))

    def test_unknown_keys_bad_analyst_and_missing_rationale(self):
        self.refused(lambda ev: ev.__setitem__('extra', 1))
        self.refused(lambda ev: ev.__setitem__('by', ''))
        self.refused(lambda ev: ev.__setitem__('rationale', ''))

    def test_withdrawal_must_match_the_withdrawn_event(self):
        self.dl.withdraw('Ana')
        doc = json.loads(json.dumps(self.dl.to_document()))
        self.assertEqual(J.DependenceLedger.from_document(doc, self.a).status()['status'],
                         'not_set')
        bad = copy.deepcopy(doc)
        bad['events'][1]['spec']['matrix'] = [[1, .9], [.9, 1]]
        rehash_event(bad['events'][1])
        with self.assertRaises(AascError):
            J.DependenceLedger.from_document(bad, self.a)
        bad = copy.deepcopy(doc)
        bad['events'] = [dict(bad['events'][1], seq=1)]
        rehash_event(bad['events'][0])
        with self.assertRaises(AascError):
            J.DependenceLedger.from_document(bad, self.a)

    def test_marginal_superseded_before_the_approval_version_is_refused(self):
        # approval recorded at version 2 while the referenced record had been replaced at
        # version 1 (which certainly precedes it): not governing at approval time
        a = ledger(('revenue_growth', 'ebitda_margin'), (1,))
        s = spec(a, ['revenue_growth', 'ebitda_margin'], [[1, .4], [.4, 1]], 0.4, (1,))
        a.set('revenue_growth', 1, dict(bear=0.05, base=0.5, bull=0.95), 'Ana', 'wider',
              'approved', spec=SPECS['revenue_growth'][1])
        a.forecast.edit([dict(scenario_id='base', driver_id='cash_tax_rate', period_index=1,
                              value=0.22)], 'Ana', 'unrelated')
        dl = J.DependenceLedger(a)
        with self.assertRaises(AascError):             # stale at recording time
            dl.record(s, 'Ana', 'x', 'approved', J.spec_fingerprint(s))
        good = spec(a, ['revenue_growth', 'ebitda_margin'], [[1, .4], [.4, 1]], 0.4, (1,))
        dl.record(good, 'Ana', 'x', 'approved', J.spec_fingerprint(good))
        doc = json.loads(json.dumps(dl.to_document()))
        doc['events'][0]['spec']['marginals'] = s['marginals']          # the superseded one
        rehash_event(doc['events'][0])
        with self.assertRaises(AascError) as e:
            J.DependenceLedger.from_document(doc, a)
        # AASC-III-R07: the governing event is reconstructed exactly from the recorded anchor
        # prefix, so the superseded record is named as not governing
        self.assertIn('the governing calibration event at that point was', str(e.exception))


class TestR01RunManifest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a, cls.s, cls.dl = base_setup()
        cls.jr = J.simulate(cls.a, cls.s, 3, 50, 'approved', cls.dl)
        cls.ind = J.simulate(cls.a, cls.s, 3, 50, 'independence')
        cls.ill = J.simulate(cls.a, cls.s, 3, 50, 'illustrative')

    def test_valid_records_pass(self):
        for r in (self.jr, self.ind, self.ill):
            self.assertEqual(J.validate_run_record(r.record, self.dl), r.record)

    def test_inconsistent_rehashed_manifests_are_refused(self):
        muts = {
            'driver order': lambda r: r.__setitem__('driver_order', r['driver_order'][::-1]),
            'matrix': lambda r: r.__setitem__('matrix', [[1, .9], [.9, 1]]),
            'persistence': lambda r: r['persistence'].__setitem__('phi', 0.9),
            'seed': lambda r: r.__setitem__('seed', True),
            'paths': lambda r: r.__setitem__('n_paths', D.MAX_PATHS + 1),
            'kind': lambda r: r.__setitem__('kind', 'production'),
            'approval': lambda r: r.__setitem__('approved_record_fingerprint', 'a' * 64),
            'forecast': lambda r: r.__setitem__('forecast_fingerprint', 'b' * 64),
            'digest': lambda r: r.__setitem__('path_digest', 'xyz'),
            'designation': lambda r: r.__setitem__('designation', 'production run'),
            'marginals': lambda r: r['marginal_calibrations'].pop(),
            'rank': lambda r: r.__setitem__('factor_rank', 1),
            'rng': lambda r: r.__setitem__('rng_implementation', 'other'),
            'extra key': lambda r: r.__setitem__('note', 'x'),
            'deal': lambda r: r.__setitem__('deal_id', 'OTHER'),
        }
        for name, mut in muts.items():
            rec = copy.deepcopy(self.jr.record)
            mut(rec)
            rehash_run(rec)
            with self.assertRaises(AascError, msg=name):
                J.validate_run_record(rec, self.dl)

    def test_independence_and_illustrative_semantics(self):
        rec = copy.deepcopy(self.ind.record)
        rec['dependence_spec']['matrix'] = [[1, .5], [.5, 1]]
        rec['matrix'] = [[1, .5], [.5, 1]]
        rehash_run(rec)
        with self.assertRaises(AascError):
            J.validate_run_record(rec, self.dl)
        rec = copy.deepcopy(self.ill.record)
        rec['approved_record_fingerprint'] = self.dl.current()['record_fingerprint']
        rehash_run(rec)
        with self.assertRaises(AascError):
            J.validate_run_record(rec, self.dl)


class TestR02Resurrection(unittest.TestCase):
    def setUp(self):
        self.a, self.s, self.dl = base_setup(periods=(1,), matrix=[[1, .4], [.4, 1]])

    def reapprove_a(self):
        pct, sp = SPECS['revenue_growth']
        self.a.set('revenue_growth', 1, pct, 'Ana', 'synthetic approval', 'approved', spec=sp)

    def test_a_removed_a_same_version(self):
        self.a.remove('revenue_growth', 1, 'Ana')
        self.reapprove_a()
        self.assertEqual(self.a.get('revenue_growth', 1)['calibration_fingerprint'],
                         self.s['marginals'][0]['calibration_fingerprint'])   # content repeats
        self.assertEqual(self.dl.status()['status'], 'stale')
        with self.assertRaises(AascError):
            J.simulate(self.a, self.s, 1, 10, 'approved', self.dl)
        doc = json.loads(json.dumps(self.dl.to_document()))
        self.assertEqual(J.DependenceLedger.from_document(doc, self.a).status()['status'], 'stale')

    def test_a_b_a_same_version(self):
        self.a.set('revenue_growth', 1, dict(bear=0.05, base=0.5, bull=0.95), 'Ana', 'B view',
                   'approved', spec=SPECS['revenue_growth'][1])
        self.reapprove_a()
        self.assertEqual(self.dl.status()['status'], 'stale')

    def test_unrelated_edit_still_carries_forward(self):
        self.a.forecast.edit([dict(scenario_id='base', driver_id='cash_tax_rate', period_index=1,
                                   value=0.22)], 'Ana', 'unrelated')
        self.assertEqual(self.dl.status()['status'], 'approved')
        J.simulate(self.a, self.s, 1, 10, 'approved', self.dl)


class TestR02RunAuthority(unittest.TestCase):
    def setUp(self):
        self.a, self.s, self.dl = base_setup(periods=(1,))

    def test_independence_kind_cannot_carry_a_correlated_matrix(self):
        run = J.simulate(self.a, self.s, 1, 20, 'independence')
        self.assertEqual(run.record['matrix'], D.identity(2))
        self.assertEqual(run.record['persistence']['phi'], 0.0)
        self.assertEqual(run.record['source_spec_fingerprint'], J.spec_fingerprint(self.s))

    def test_deal_and_ledger_binding(self):
        other = J.DependenceLedger(ledger(('revenue_growth', 'ebitda_margin'), (1,)))
        with self.assertRaises(AascError):
            J.simulate(self.a, self.s, 1, 10, 'approved', other)       # ledger of other anchors
        bad = copy.deepcopy(self.s)
        bad['deal_id'] = 'ANOTHER-DEAL'
        for kind in ('illustrative', 'independence'):
            with self.assertRaises(AascError):
                J.simulate(self.a, bad, 1, 10, kind)
        bad = copy.deepcopy(self.s)
        bad['marginals'] = bad['marginals'][:1]
        with self.assertRaises(AascError):
            J.simulate(self.a, bad, 1, 10, 'illustrative')

    def test_approved_run_names_the_exact_approval_event(self):
        run = J.simulate(self.a, self.s, 1, 10, 'approved', self.dl)
        cur = self.dl.current()
        self.assertEqual(run.record['approved_record_fingerprint'], cur['record_fingerprint'])
        self.assertEqual(run.record['approval_seq'], cur['seq'])

    def test_no_coercion_before_validation(self):
        for bad in ([[True, 0.4], [0.4, 1]], [[1, '0.4'], ['0.4', 1]]):
            with self.assertRaises(AascError):
                J.build_spec(self.a, ['revenue_growth', 'ebitda_margin'], [1], matrix=bad)


class TestR03Numerics(unittest.TestCase):
    def test_empirical_quantile_extreme_finite(self):
        xs = [-1.7e308, 1.7e308]
        self.assertEqual(D.empirical_quantile(xs, 0.5), 0.0)
        self.assertEqual(D.empirical_quantile(xs, 0.0), -1.7e308)
        self.assertEqual(D.empirical_quantile(xs, 1.0), 1.7e308)
        q = [D.empirical_quantile(xs, p) for p in (0.1, 0.25, 0.75, 0.9)]
        self.assertTrue(all(math.isfinite(v) for v in q))
        self.assertEqual(q, sorted(q))
        self.assertEqual(D.empirical_quantile([1e308, 1.5e308, 1.7e308], 0.75), 1.6e308)
        with self.assertRaises(AascError):
            D.empirical_quantile([1.0, math.inf], 0.5)

    def test_bivariate_reference_is_qualified(self):
        from tests.test_aasc_t3_dependence import phi2_reference
        for h, k, rho in ((-1.0, 0.5, 0.999999), (0.3, 0.2, -0.999999), (-1.5, -1.5, 0.9999),
                          (-2.0, -2.0, -0.99), (-8.0, -8.0, 0.5), (2.0, -1.0, 0.7)):
            r = D.bivariate_reference(h, k, rho)
            self.assertIn(r['status'], ('ok', 'unavailable'))
            if r['status'] == 'ok':
                p = r['value']
                lo = max(0.0, D.normal_cdf(h) - D.normal_sf(k))
                hi = min(D.normal_cdf(h), D.normal_cdf(k))
                self.assertTrue(lo - r['tolerance'] <= p <= hi + r['tolerance'], (h, k, rho, p))
                if abs(rho) < 0.9999:
                    self.assertAlmostEqual(p, phi2_reference(h, k, rho, n=20000),
                                           delta=max(1e-9, 1e-6 * p))
                self.assertLessEqual(r['error_estimate'], r['tolerance'])
            else:
                self.assertIn('reason', r)
        self.assertEqual(D.bivariate_reference(0.0, 0.0, 0.5)['status'], 'ok')

    def test_temporal_uncertainty_uses_independent_paths(self):
        a, s, dl = base_setup(periods=(1, 2, 3), phi=0.6)
        run = J.simulate(a, s, 5, 4000, 'approved', dl)
        for row in J.temporal_diagnostics(run):
            self.assertNotIn('se', row)                                 # no naive pooled SE
            self.assertEqual(len(row['per_transition']), 2)
            for tr in row['per_transition']:
                self.assertAlmostEqual(tr['se'], (1 - 0.36) / math.sqrt(4000), delta=1e-15)
                self.assertLess(abs(tr['estimate'] - 0.6), TOL * tr['se'])
            self.assertIn('jackknife', row['pooled_se_method'])
            # the jackknife over path groups, recomputed here
            g = row['pooled_groups']
            ests = []
            for i in range(g):
                keep = [k for k in range(run.n) if k % g != i]
                x, y = [], []
                for t in range(run.T - 1):
                    x += [run.latent[run.idx(k, t, run.drivers.index(row['driver_id']))]
                          for k in keep]
                    y += [run.latent[run.idx(k, t + 1, run.drivers.index(row['driver_id']))]
                          for k in keep]
                ests.append(D.pearson(x, y))
            mean = sum(ests) / g
            se = math.sqrt((g - 1) / g * sum((e - mean) ** 2 for e in ests))
            self.assertAlmostEqual(row['pooled_se'], se, delta=1e-12)

    def test_reconciliation_rows_are_labelled(self):
        a, s, dl = base_setup(periods=(1,))
        run = J.simulate(a, s, 1, 200, 'approved', dl)
        for r in J.marginal_reconciliation(run):
            self.assertEqual(r['status'], 'ok')
            self.assertTrue(math.isfinite(r['analytic']) and math.isfinite(r['empirical']))


def base_only_tax(a, periods=(1, 2)):
    """Make cash tax rate a BASE-ONLY deterministic forecast and approve it."""
    a.forecast.edit([dict(scenario_id=sc, driver_id='cash_tax_rate', period_index=p, value=None)
                     for p in periods for sc in ('bear', 'bull')], 'Ana', 'base only')
    for p in periods:
        a.set('cash_tax_rate', p, None, 'Ana', 'statutory', 'approved',
              spec=M.default_spec('deterministic'))


class TestR04Deterministic(unittest.TestCase):
    def test_base_only_fixed_driver_and_missing_thresholds(self):
        a = ledger(('reference_rate',), (1, 2))
        base_only_tax(a)
        s = spec(a, ['reference_rate', 'cash_tax_rate'], None, 0.2, (1, 2))
        self.assertEqual(s['fixed_drivers'], ['cash_tax_rate'])
        _, run = approved_run(a, s, n=100)
        ev = dict(kind='all', conditions=[dict(driver_id='cash_tax_rate', period_index=1,
                                               side='above', threshold=dict(scenario='bear'))])
        probs = J.event_problems(ev, run)
        self.assertTrue(any('bear value is missing' in p for p in probs), probs)
        with self.assertRaises(AascError):
            J.evaluate_event(run, ev)
        for row in J.persistence_diagnostics(run) + J.scenario_breaches(run):
            self.assertIn('status', row)
        for p in J.preset_events(run):
            if p['event'] is not None:
                self.assertEqual(J.event_problems(p['event'], run), [])

    def test_equality_conventions(self):
        a = ledger(('reference_rate', 'cash_tax_rate'), (1,))
        s = spec(a, ['reference_rate', 'cash_tax_rate'], None, 0.0, (1,))
        _, run = approved_run(a, s, n=20)
        below = J.evaluate_event(run, dict(kind='all', conditions=[dict(
            driver_id='cash_tax_rate', period_index=1, side='below', threshold=0.21)]))
        self.assertEqual(below['count'], 20)
        self.assertIn('EQUALITY only', below['deterministic_equality'][0])
        above = J.evaluate_event(run, dict(kind='all', conditions=[dict(
            driver_id='cash_tax_rate', period_index=1, side='above', threshold=0.21)]))
        self.assertEqual(above['count'], 0)
        self.assertNotIn('holds by EQUALITY', ' '.join(above.get('deterministic_equality', [])))
        self.assertIn('does not satisfy', ' '.join(above.get('deterministic_equality', [])))

    def test_mixed_periods_diagnostics(self):
        a = ledger(('reference_rate', 'ebitda_margin'), (2, 3))
        a.set('ebitda_margin', 1, None, 'Ana', 'contracted', 'approved',
              spec=M.default_spec('deterministic'))
        pct, sp = SPECS['reference_rate']
        a.set('reference_rate', 1, pct, 'Ana', 'x', 'approved', spec=sp)
        s = spec(a, ['reference_rate', 'ebitda_margin'], [[1, .5], [.5, 1]], 0.5, (1, 2, 3))
        self.assertEqual(s['drivers'], ['reference_rate', 'ebitda_margin'])
        _, run = approved_run(a, s, n=400)
        rows = [r for r in J.correlation_diagnostics(run) if r['period_index'] == 1]
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertIsNotNone(r['realised_latent'])
        self.assertIsNone(r['realised_spearman_values'])
        self.assertIsNone(r['spearman_reference'])
        self.assertIn('not applicable', r['operating_status'])
        for row in J.persistence_diagnostics(run):
            self.assertIn('status', row)
        self.assertEqual({run.value(k, 'ebitda_margin', 1) for k in range(run.n)},
                         {run.cells[('ebitda_margin', 1)]['dist'].base})
        self.assertTrue(any('deterministic' in x for x in J.layout_notes(run)))

    def test_analyst_defined_direction_and_single_period_presets(self):
        a = ledger(('reference_rate',), (1,))
        a.forecast.edit([dict(scenario_id=sc, driver_id='tax_da_pct', period_index=1, value=v)
                         for sc, v in (('bear', 0.02), ('base', 0.03), ('bull', 0.04))], 'Ana',
                        'synthetic spread for an analyst-defined driver')
        a.set('tax_da_pct', 1, LOW, 'Ana', 'x', 'approved', spec=M.default_spec(
            'bounded_piecewise_normal_quantile', support=dict(kind='interval', lower=0.0,
                                                              upper=1.0, basis='theoretical')))
        s = spec(a, ['tax_da_pct', 'reference_rate'], [[1, 0.2], [0.2, 1]], 0.0, (1,))
        _, run = approved_run(a, s, n=50)
        pres = {p['key']: p for p in J.preset_events(run)}
        self.assertIsNone(pres['consecutive']['event'])
        self.assertIn('at least two periods', pres['consecutive']['unavailable'])
        for p in pres.values():
            if p['event']:
                self.assertNotIn('tax_da_pct', [c['driver_id'] for c in p['event']['conditions']])
        rows = {r['driver_id']: r for r in J.scenario_breaches(run)}
        self.assertIn('defined by the analyst', rows['tax_da_pct']['status'])


class TestR05RunsAndComparisons(unittest.TestCase):
    def test_immutability_and_integrity(self):
        a, s, dl = base_setup(periods=(1,))
        run = J.simulate(a, s, 1, 30, 'approved', dl)
        rec = run.record
        rec['seed'] = 999
        self.assertEqual(run.record['seed'], 1)
        with self.assertRaises(TypeError):
            run.values[0] = 1.0
        sp = run.spec
        sp['matrix'][0][1] = 0.9
        self.assertEqual(run.spec['matrix'][0][1], 0.4)
        self.assertEqual(J.integrity_problems(run), [])
        run._values[0] += 1.0                                       # simulated corruption
        self.assertTrue(any('digest' in p for p in J.integrity_problems(run)))

    def test_current_versus_historical_runs(self):
        a, s, dl = base_setup(periods=(1,))
        run = J.simulate(a, s, 1, 30, 'approved', dl)
        self.assertEqual(J.run_status(run, dl)['status'], 'current')
        J.require_current(run, dl)
        a.forecast.edit([dict(scenario_id='bear', driver_id='ebitda_margin', period_index=1,
                              value=0.19)], 'Ana', 'revised')
        st = J.run_status(run, dl)
        self.assertEqual(st['status'], 'historical')
        self.assertTrue(st['reasons'])
        with self.assertRaises(AascError):
            J.require_current(run, dl)

    def test_comparisons_require_matched_layout_identities_and_thresholds(self):
        a = ledger(('revenue_growth', 'ebitda_margin', 'reference_rate'), (1,))
        s1 = spec(a, ['revenue_growth', 'ebitda_margin'], [[1, .4], [.4, 1]], 0.0, (1,))
        s2 = spec(a, ['ebitda_margin', 'revenue_growth'], [[1, .4], [.4, 1]], 0.0, (1,))
        r1 = J.simulate(a, s1, 7, 500, 'illustrative')
        r2 = J.simulate(a, s2, 7, 500, 'illustrative')
        ev = dict(kind='all', conditions=[dict(driver_id='revenue_growth', period_index=1,
                                               side='below', threshold=dict(scenario='bear'))])
        rows = J.compare_event([r1, r2], ev)
        self.assertNotEqual(rows[0]['run_id'], rows[1]['run_id'])
        self.assertFalse(rows[1]['paired_with_first'])
        self.assertIn('driver order', rows[1]['pairing_reason'])
        self.assertNotIn('difference_vs_first', rows[1])
        # same layout, different thresholds after a forecast edit of the bear value
        ind = J.simulate(a, s1, 7, 500, 'independence')
        self.assertTrue(J.compare_event([r1, ind], ev)[1]['paired_with_first'])
        a.forecast.edit([dict(scenario_id='bear', driver_id='revenue_growth', period_index=1,
                              value=-0.06)], 'Ana', 'bear revised')
        pct, sp = SPECS['revenue_growth']
        a.set('revenue_growth', 1, pct, 'Ana', 'recalibrated', 'approved', spec=sp)
        s3 = spec(a, ['revenue_growth', 'ebitda_margin'], [[1, .4], [.4, 1]], 0.0, (1,))
        r3 = J.simulate(a, s3, 7, 500, 'illustrative')
        rows = J.compare_event([r1, r3], ev)
        self.assertFalse(rows[1]['paired_with_first'])
        self.assertFalse(rows[1]['matched_event'])
        self.assertIn('threshold', rows[1]['pairing_reason'])


if __name__ == '__main__':
    unittest.main()
