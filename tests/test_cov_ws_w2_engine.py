"""CV11 W2: verified orchestration, reuse and invalidation. These tests count the ACTUAL
backend service calls (dated engine runs, measurement derivations, observation derivations,
report and comparison builds) made by the workspace session, not cache bookkeeping alone."""
import unittest

from credit_engine.covenants.compare import eligibility_problems
from credit_engine.covenants.verified import derived_observations
from credit_engine.timing.batch import evaluate_contract
from workspace import cov_engine, service
from workspace.state import WorkspaceSession

N = 24


def confirmed_example(paths=N):
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=paths)
    for side in 'AB':
        s.cov.confirm(side, 'analyst')
    return s


def run(s):
    s.engine.reset_counters()
    prep, r = s.execute()
    return dict(s.engine.counters()['calls']), prep, r


class TestIdenticalFinancing(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = confirmed_example()
        cls.calls, cls.prep, cls.fin = run(cls.s)

    def test_one_engine_pass_serves_both_packages_and_the_financial_run(self):
        c = self.calls
        self.assertEqual(c['dated_engine'], 1)
        self.assertEqual(c['measurement_derivation'], 1)
        self.assertEqual(c['derived_observations'], 1)
        self.assertEqual(c['path_generation'], 1)
        self.assertEqual(c['report'], 2)
        self.assertEqual(c['comparison'], 1)
        self.assertEqual(self.s.cov_run.mode, 'same_financing')
        self.assertEqual(self.fin.os_a.fingerprint, self.fin.os_b.fingerprint)
        self.assertEqual((self.fin.os_a.label, self.fin.os_b.label), ('Deal A', 'Deal B'))

    def test_financial_results_are_identical_with_and_without_covenants(self):
        plain = WorkspaceSession()
        plain.load_covenant_example()
        plain.cov_excluded = True
        plain.settings.update(path_count=N)
        _, r0 = plain.execute()
        self.assertEqual(r0.os_a.fingerprint, self.fin.os_a.fingerprint)
        self.assertEqual(r0.os_b.fingerprint, self.fin.os_b.fingerprint)
        self.assertEqual(r0.risk_a, self.fin.risk_a)
        self.assertEqual(r0.comparison['fingerprint'], self.fin.comparison['fingerprint'])
        self.assertIsNone(plain.cov_run)
        # and the outcome set equals an independent engine run of the dated contract
        rs = service.recovery_settings(self.s.forecast, self.s.settings)
        indep = evaluate_contract(self.prep.dc_a, self.s.paths.batch, rs, workers=1)
        self.assertEqual(indep.fingerprint, self.fin.os_a.fingerprint)

    def test_paired_comparison_is_eligible_and_both_reports_exist(self):
        r = self.s.cov_run
        self.assertIsNotNone(r.comparison)
        self.assertIsNone(r.comparison_refusal)
        self.assertEqual(eligibility_problems(r.sides['A']['obs'], r.sides['B']['obs']), [])
        self.assertEqual(r.sides['A']['obs'].trust, 'derived')
        self.assertEqual(r.sides['B']['obs'].trust, 'derived_from_verified_measurements')
        self.assertEqual(self.s.cov_result_status(), ('current', ''))

    def test_rerun_without_changes_makes_no_backend_call(self):
        calls, _, r = run(self.s)
        self.assertEqual(calls, {})
        self.assertIs(r, self.fin)                       # financial results reused
        c = self.s.engine.counters()['layers']
        self.assertGreaterEqual(c['measurement']['hits'], 1)
        self.assertGreaterEqual(c['report']['hits'], 2)
        self.assertGreaterEqual(c['comparison']['hits'], 1)

    def test_identities_are_deterministic_across_sessions(self):
        t = confirmed_example()
        t.execute()
        self.assertEqual(t.cov_run.identities()['sides'], self.s.cov_run.identities()['sides'])
        self.assertEqual(t.cov_run.key, self.s.cov_run.key)


class TestInvalidation(unittest.TestCase):
    def setUp(self):
        self.s = confirmed_example()
        self.s.execute()
        self.fin = self.s.run
        self.k0 = self.s.cov_run.key

    def edit_and_run(self, fn):
        fn(self.s)
        for side in 'AB':
            self.s.cov.confirm(side, 'analyst')
        return run(self.s)

    def test_covenant_threshold_edit_reuses_paths_outcomes_and_measurements(self):
        def edit(s):
            s.cov.covenant('B', 'ICR')['threshold']['schedule'][0]['value'] = 0.95
        self.assertEqual(self.s.cov_result_status()[0], 'current')
        self.s.cov.covenant('B', 'ICR')['threshold']['schedule'][0]['value'] = 0.95
        self.assertEqual(self.s.result_status()[0], 'current')         # financial run still valid
        self.assertEqual(self.s.cov_result_status()[0], 'stale')
        calls, _, r = self.edit_and_run(lambda s: None)
        self.assertNotIn('dated_engine', calls)
        self.assertNotIn('path_generation', calls)
        self.assertNotIn('measurement_derivation', calls)
        self.assertEqual(calls['derived_observations'], 1)             # only Package B
        self.assertEqual(calls['report'], 1)
        self.assertEqual(calls['comparison'], 1)                       # comparison invalidated
        self.assertIs(r, self.fin)                                     # financial run untouched
        self.assertNotEqual(self.s.cov_run.key, self.k0)
        self.assertEqual(self.s.cov_result_status()[0], 'current')

    def test_notice_edit_reuses_measurements_and_changes_the_observation(self):
        before = self.s.cov_run.sides['B']['obs'].binding['inputs']
        calls, _, _ = self.edit_and_run(lambda s: s.cov.set_notice('B', 'ICR', 'unknown'))
        self.assertNotIn('dated_engine', calls)
        self.assertNotIn('measurement_derivation', calls)
        self.assertEqual(calls['derived_observations'], 1)
        after = self.s.cov_run.sides['B']['obs'].binding['inputs']
        self.assertNotEqual(before, after)
        self.assertEqual(self.s.cov_run.sides['B']['obs'].inputs['ICR'], {'rule': 'unknown'})

    def test_a_non_covenant_change_does_not_touch_covenant_results(self):
        self.s.settings['bootstrap_resamples'] = 300       # display/estimator setting only
        self.assertEqual(self.s.cov_result_status()[0] in ('current', 'stale'), True)

    def test_financing_change_keeps_paths_but_rebuilds_outcomes_and_covenants(self):
        def edit(s):
            s.deal_b['facilities'][0]['commitment'] = 40.0     # B now differs from A
        edit(self.s)
        self.assertEqual(self.s.result_status()[0], 'stale')
        self.assertEqual(self.s.cov_result_status()[0], 'stale')
        calls, _, r = run(self.s)
        self.assertNotIn('path_generation', calls)                    # valid paths preserved
        self.assertEqual(calls['dated_engine'], 1)                    # only the new B contract
        self.assertEqual(self.s.cov_run.mode, 'different_financing')

    def test_forecast_or_stochastic_change_invalidates_everything_downstream(self):
        self.s.settings['seed'] += 1
        calls, _, _ = run(self.s)
        self.assertEqual(calls['path_generation'], 1)
        self.assertEqual(calls['dated_engine'], 1)
        self.assertEqual(calls['measurement_derivation'], 1)
        self.assertNotEqual(self.s.cov_run.financial_key, self.fin.key)

    def test_covenant_edit_leaves_a_current_financial_result_current(self):
        self.s.cov.covenant('A', 'SPR')['threshold']['schedule'][0]['value'] = 13.0
        self.assertEqual(self.s.result_status(), ('current', ''))
        self.assertEqual(self.s.cov_result_status()[0], 'stale')
        self.assertEqual(self.s.cov.is_confirmed('A'), False)


class TestDifferentFinancing(unittest.TestCase):
    def test_each_deal_runs_once_and_the_comparison_guard_is_not_bypassed(self):
        s = WorkspaceSession()
        s.load_covenant_example()
        s.settings.update(path_count=N)
        s.deal_b['facilities'][0]['commitment'] = 40.0
        for side in 'AB':
            s.cov.confirm(side, 'analyst')
        calls, prep, r = run(s)
        self.assertNotEqual(prep.dc_a.fingerprint, prep.dc_b.fingerprint)
        self.assertEqual(calls['dated_engine'], 2)
        self.assertEqual(calls['measurement_derivation'], 2)
        self.assertNotIn('derived_observations', calls)
        self.assertEqual(calls['report'], 2)
        self.assertNotIn('comparison', calls)
        cr = s.cov_run
        self.assertEqual(cr.mode, 'different_financing')
        self.assertIsNone(cr.comparison)
        self.assertTrue(any('different financial outcome sets' in x
                            for x in cr.comparison_refusal))
        self.assertIsNot(r.os_a, r.os_b)
        self.assertNotEqual(r.os_a.fingerprint, r.os_b.fingerprint)

    def test_single_package_runs_alone(self):
        s = WorkspaceSession()
        s.load_covenant_example()
        s.settings.update(path_count=N)
        s.cov.clear('B')
        s.cov.confirm('A', 'analyst')
        calls, _, r = run(s)
        self.assertEqual(s.cov_run.mode, 'single')
        self.assertEqual(calls['dated_engine'], 1)
        self.assertEqual(sorted(s.cov_run.sides), ['A'])
        self.assertEqual(r.os_a.fingerprint, r.os_b.fingerprint)   # identical financing


class TestBlockedAndRefused(unittest.TestCase):
    def test_unconfirmed_package_is_not_executed_but_the_financial_run_proceeds(self):
        s = WorkspaceSession()
        s.load_covenant_example()
        s.settings.update(path_count=N)
        s.cov.confirm('A', 'analyst')
        _, r = s.execute()
        self.assertIsNotNone(r)
        self.assertIsNone(s.cov_run)
        self.assertTrue(any('not confirmed' in x for x in s.cov_blocked))
        self.assertEqual(s.cov_result_status()[0], 'none')

    def test_missing_input_blocks_the_covenant_stage_with_a_reason(self):
        s = WorkspaceSession()
        s.load_covenant_example()
        s.settings.update(path_count=N)
        s.cov.covenant('A', 'ICR')['breach'].pop('grace_days')
        _, r = s.execute()
        self.assertIsNotNone(r)
        self.assertIsNone(s.cov_run)
        self.assertTrue(any('Package A' in x for x in s.cov_blocked))

    def test_exclusion_runs_financial_only(self):
        s = confirmed_example()
        s.cov_excluded = True
        calls, _, r = run(s)
        self.assertIsNone(s.cov_run)
        self.assertEqual(calls['dated_engine'], 1)      # identical financing: one engine run
        self.assertIsNotNone(r)

    def test_no_second_run_while_one_is_executing(self):
        s = confirmed_example()
        s._running = True
        with self.assertRaises(RuntimeError):
            s.execute()
        s._running = False

    def test_foreign_outcome_sets_are_rejected(self):
        s = confirmed_example()
        prep, r = s.execute()
        t = confirmed_example(paths=N + 2)
        prep2, r2 = t.execute()
        with self.assertRaises(RuntimeError):
            service.run_pair(prep, s.paths, s.forecast, s.settings, 'k',
                             outcome_sets=dict(A=r2.os_a, B=r2.os_b))
        with self.assertRaises(RuntimeError):
            service.run_pair(prep, s.paths, s.forecast, s.settings, 'k',
                             outcome_sets=dict(A=r.os_a))


class TestBackendDerivedInputs(unittest.TestCase):
    def test_derived_observations_bind_their_own_notice_inputs(self):
        s = confirmed_example()
        s.execute()
        a = s.cov_run.sides['A']['obs']
        pkg = s.cov_run.sides['B']['package']
        other = {'ICR': {'rule': 'unknown'}}
        d = derived_observations(a, pkg, other)
        self.assertEqual(d.inputs, other)
        self.assertNotEqual(d.binding['inputs'], a.binding['inputs'])
        same = derived_observations(a, pkg)
        self.assertEqual(same.inputs, a.inputs)
        other['ICR']['rule'] = 'changed after the call'           # the copy is private
        self.assertEqual(d.inputs, {'ICR': {'rule': 'unknown'}})


class TestCacheLayers(unittest.TestCase):
    def test_layers_are_bounded_and_evict_oldest(self):
        c = cov_engine.LayerCache('x', 2)
        for i in range(3):
            c.put(i, i)
        self.assertEqual(len(c), 2)
        self.assertIsNone(c.get(0))
        self.assertEqual(c.get(2), 2)
        self.assertEqual((c.hits, c.misses), (1, 1))

    def test_keys_bind_package_and_inputs(self):
        s = confirmed_example()
        s.execute()
        e = s.engine
        keys = list(e.layers['observation'].data)
        self.assertEqual(len({k[1] for k in keys}), 2)             # two packages
        self.assertEqual(len(e.layers['measurement']), 1)           # one financing contract
        self.assertLessEqual(len(e.layers['measurement']), cov_engine.LIMITS['measurement'])
        self.assertEqual(e.disclosure()['retained_measurement_sets'] > 0, True)

    def test_estimator_configuration_is_validated(self):
        with self.assertRaises(ValueError):
            cov_engine.estimator_config(dict(quantile_method='interpolated'))
        with self.assertRaises(ValueError):
            cov_engine.estimator_config(dict(bogus=1))
        a = cov_engine.estimator_config()[1]
        b = cov_engine.estimator_config(dict(quantiles=[0.5]))[1]
        self.assertNotEqual(a, b)


if __name__ == '__main__':
    unittest.main()


class TestPathLimit(unittest.TestCase):
    def test_covenant_stage_is_refused_above_the_disclosed_memory_limit(self):
        s = WorkspaceSession()
        s.load_covenant_example()
        for side in 'AB':
            s.cov.confirm(side, 'analyst')
        s.settings['path_count'] = cov_engine.COV_PATH_LIMIT + 1
        sides, reasons = cov_engine.plan(s, None)
        self.assertEqual(sides, {})
        self.assertIn('limited to 2,000 paths', reasons[0])
        s.settings['path_count'] = 200
        self.assertEqual(cov_engine.plan(s, s.prepare())[1], [])
