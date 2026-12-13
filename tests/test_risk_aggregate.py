"""V0.5.1: nominal risk aggregation and statistical uncertainty.

Hand-calculated cases (V05_RISK_PROPOSAL T1, T4, plus zero-EAD and zero-exposure
cases), comparison with the independent reference implementation
(tests/risk_reference.py) on synthetic and engine outcome sets, and seeded
statistical checks."""
import math
import random
import unittest

import numpy as np

from credit_engine.contracts import financing_to_contract
from credit_engine.paths import generate
from credit_engine.paths.generator import STREAM_BOOTSTRAP, STREAM_INTERVENTIONS, STREAM_PATHS
from credit_engine.risk import RiskSettingsError, aggregate, evaluate_contract_outcomes, summarize_risk
from credit_engine.risk.uncertainty import frequency, wilson, z_value
from tests.contract_helpers import synthetic
from tests.helpers import UNITRANCHE, load as load_json
from tests.paths_helpers import ZERO_VOL, assumptions, settings
from tests.risk_helpers import outcome, outcome_set
from tests.risk_reference import from_aggregate, reference

Z95 = z_value(0.95)


def t1():
    """V05_RISK_PROPOSAL T1: five paths, horizon 3."""
    return [outcome('P1', 2, 100.0, 40.0, share=0.1), outcome('P2', share=0.1),
            outcome('P3', 1, 80.0, 80.0, share=0.1), outcome('P4', 3, 120.0, 30.0, share=0.1),
            outcome('P5', share=0.1)]


def assert_matches_reference(test, os_):
    ours, ref = from_aggregate(aggregate(os_)), reference(os_)
    test.assertEqual(set(ours), set(ref))
    for k, v in ref.items():
        with test.subTest(metric=k):
            if v is None:
                test.assertIsNone(ours[k])
            else:
                test.assertAlmostEqual(ours[k], v, delta=1e-12 * max(1.0, abs(v)))


class TestHandCalculated(unittest.TestCase):
    def test_t1_five_path_toy(self):
        g = aggregate(outcome_set(t1()))
        b = g['borrower']
        for got, want in zip(b['annual_default_frequency'], (0.2, 0.2, 0.2)):
            self.assertAlmostEqual(got, want)
        for got, want in zip(b['cumulative_default_frequency'], (0.2, 0.4, 0.6)):
            self.assertAlmostEqual(got, want)
        for got, want in zip(b['conditional_annual_default_rate'], (1 / 5, 1 / 4, 1 / 3)):
            self.assertAlmostEqual(got['value'], want)
        self.assertAlmostEqual(b['conditional_ead']['value'], 100.0)
        self.assertAlmostEqual(b['lgd_exposure_weighted']['value'], 0.5)
        self.assertAlmostEqual(b['lgd_simple_mean']['value'], 0.55)
        self.assertAlmostEqual(b['expected_loss'], 30.0)
        self.assertTrue(b['identity']['holds'])
        self.assertAlmostEqual(b['identity']['product']['value'], 0.6 * 100 * 0.5)
        self.assertAlmostEqual(b['expected_loss_pct_of_opening_exposure']['value'], 0.30)
        lender = g['lender']
        self.assertAlmostEqual(lender['expected_loss'], 3.0)            # 10% share
        self.assertEqual(lender['exposed_at_default_count'], 3)
        self.assertTrue(lender['on_lender_exposed_set']['identity']['holds'])
        self.assertTrue(lender['on_borrower_default_set']['identity']['holds'])
        self.assertIsNone(lender['hazard']['value'])                    # deferred, with reason
        self.assertIn('deferred', lender['hazard']['reason'])

    def test_zero_ead_defaults_are_in_conditional_ead_not_in_mean_lgd(self):
        outs = t1() + [outcome('P6', 1, 0.0, 0.0, share=0.1)]
        b = aggregate(outcome_set(outs))['borrower']
        self.assertEqual((b['default_count'], b['zero_exposure_defaults']), (4, 1))
        self.assertAlmostEqual(b['conditional_ead']['value'], 75.0)     # 300 / 4
        self.assertAlmostEqual(b['lgd_exposure_weighted']['value'], 0.5)
        self.assertAlmostEqual(b['lgd_simple_mean']['value'], 0.55)    # zero-EAD excluded
        self.assertAlmostEqual(b['expected_loss'], 25.0)                # 150 / 6
        self.assertTrue(b['identity']['holds'])                         # (4/6) x 75 x 0.5

    def test_zero_defaults(self):
        b = aggregate(outcome_set([outcome(f'P{i}') for i in range(1000)]))['borrower']
        self.assertEqual((b['default_count'], b['expected_loss']), (0, 0.0))
        for key in ('conditional_ead', 'lgd_exposure_weighted', 'lgd_simple_mean'):
            self.assertIsNone(b[key]['value'])
            self.assertTrue(b[key]['reason'])
        self.assertTrue(b['identity']['holds'])
        f = frequency(0, 1000, Z95, False, 20)
        self.assertAlmostEqual(f['interval']['value']['upper'], Z95 ** 2 / (1000 + Z95 ** 2))  # ~0.38%
        self.assertIn('zero_events_upper_bound_only', f['flags'])

    def test_defaults_with_zero_total_exposure(self):
        b = aggregate(outcome_set([outcome('P1', 1), outcome('P2')]))['borrower']
        self.assertEqual(b['default_count'], 1)
        self.assertEqual(b['conditional_ead']['value'], 0.0)
        self.assertEqual(b['lgd_exposure_weighted']['reason'], 'zero_total_default_exposure')
        self.assertEqual(b['lgd_simple_mean']['reason'], 'no_defaults_with_positive_exposure')
        self.assertTrue(b['identity']['holds'])
        self.assertIsNone(b['identity']['product']['value'])

    def test_lender_without_position_has_undefined_percentage(self):
        # The lender holds nothing at closing and invests only through a replacement.
        repl = [outcome('P1', 2, 100.0, 40.0, share=0.1, cohort='replacement'),
                outcome('P2', share=0.1, cohort='replacement')]
        g = aggregate(outcome_set(repl))
        self.assertGreater(g['lender']['expected_loss'], 0)
        self.assertEqual(g['lender']['expected_loss_pct_of_opening_exposure']['reason'],
                         'zero_opening_lender_exposure')
        no_pos = aggregate(outcome_set([outcome('P1', 1, 50.0, 10.0, share=0.0)], lender_opening=0.0))
        self.assertEqual(no_pos['lender']['exposed_at_default_count'], 0)
        self.assertEqual(no_pos['lender']['status_counts'], {'no_position': 1})

    def test_exit_and_replacement_cohorts(self):
        """Real engine outcomes under ONE contract: the lender holds 40% of a term loan
        that is refinanced in year 1 and takes 25% of the replacement (a new investment)."""
        from credit_engine import forecast
        from credit_engine.risk.outcomes import extract_outcome
        from tests.helpers import term_loan, v3

        def path(margins):
            a = v3(years=3, facilities=[term_loan('tl', 100.0, 0.05, maturity_year=1, lender_share=0.4,
                                                  replacement=dict(lender_share=0.25))],
                   operating=dict(ebitda_margin=margins), refinancing=dict(max_leverage=10.0))
            return extract_outcome('P', forecast(a, 'test'), 3)
        outs = [path([0.3, -0.5, -0.5]),     # exit in year 1, replacement defaults in year 2
                path([0.3, 0.3, 0.3])]       # exit in year 1, replacement outstanding, no default
        g = aggregate(outcome_set(outs))
        c = g['lender']['cohorts']
        self.assertAlmostEqual(c['replacement']['lender_expected_loss'], 27.5 / 2)   # T3: 25 + 10 x 0.25
        self.assertEqual(c['original']['lender_expected_loss'], 0.0)
        self.assertEqual(c['replacement']['paths_with_lender_investment'], 2)
        self.assertEqual(g['lender']['replacement_entry_count'], 2)
        self.assertEqual(g['lender']['exited_original_before_default_count'], 2)
        self.assertEqual(g['lender']['exposed_at_default_count'], 1)               # only via the replacement


class TestAgainstReference(unittest.TestCase):
    def test_randomized_synthetic_sets(self):
        rng = random.Random(20261213)
        for case in range(200):
            horizon = rng.randint(1, 6)
            outs = []
            share = rng.choice([0.0, rng.random()])   # one contract per set: one lender share
            for i in range(rng.randint(1, 40)):
                if rng.random() < 0.4:
                    ead = rng.choice([0.0, rng.uniform(0, 300)])
                    loss = rng.uniform(0, ead)
                    outs.append(outcome(f'P{i}', rng.randint(1, horizon), ead, loss,
                                        share=share, horizon=horizon,
                                        principal=ead * rng.uniform(0.8, 1.0)))
                else:
                    outs.append(outcome(f'P{i}', share=share, horizon=horizon))
            with self.subTest(case=case):
                os_ = outcome_set(outs, horizon=horizon)
                assert_matches_reference(self, os_)
                g = aggregate(os_)
                for level in (g['borrower'], g['lender']['on_borrower_default_set'],
                              g['lender']['on_lender_exposed_set']):
                    self.assertTrue(level['identity']['holds'])

    def test_engine_outcome_sets(self):
        a = assumptions()
        for anchor, fin in (('base', a['financing']), ('downside', a['financing']),
                            ('severe', load_json(UNITRANCHE)['financing'])):
            with self.subTest(anchor=anchor):
                ps = generate(a, settings(path_count=300, anchor_scenario=anchor))
                os_ = evaluate_contract_outcomes(ps, financing_to_contract(fin, 'ref', 7))
                assert_matches_reference(self, os_)
                self.assertTrue(aggregate(os_)['borrower']['identity']['holds'])


class TestPlantedDefectGaps(unittest.TestCase):
    """Added after a planted-defect run showed these checks were untested."""

    def test_identity_check_detects_inconsistency(self):
        from credit_engine.risk.aggregate import _identity, value
        self.assertTrue(_identity(2.5, 0.5, value(10.0), value(0.5), 10.0)['holds'])
        self.assertFalse(_identity(3.0, 0.5, value(10.0), value(0.5), 10.0)['holds'])

    def test_reliability_flags_follow_loss_events_not_defaults(self):
        outs = [outcome(f'D{i}', 1, 100.0, 0.0, share=0.5) for i in range(40)]      # 40 defaults, no loss
        outs += [outcome(f'L{i}', 2, 100.0, 30.0, share=0.5) for i in range(3)]     # 3 loss events
        outs += [outcome(f'N{i}', share=0.5) for i in range(57)]
        b = summarize_risk(outcome_set(outs), dict(bootstrap_resamples=200))['uncertainty']['bootstrap']
        iv = b['intervals']
        self.assertEqual(b['events_underlying']['borrower_el'], 3)
        self.assertEqual(b['events_underlying']['lender_lgd'], 3)
        for k in ('borrower_el', 'borrower_lgd', 'lender_el', 'lender_lgd'):
            self.assertIn('unreliable_few_events', iv[k]['value']['flags'], k)
        for k in ('borrower_cead', 'pd'):
            self.assertNotIn('unreliable_few_events', iv[k]['value']['flags'], k)

    def test_zero_width_interval_is_flagged(self):
        outs = [outcome(f'D{i}', 1, 100.0, 0.0) for i in range(30)] + [outcome('N')]
        iv = summarize_risk(outcome_set(outs), dict(bootstrap_resamples=100))['uncertainty'][
            'bootstrap']['intervals']['borrower_el']['value']
        self.assertEqual((iv['lower'], iv['upper']), (0.0, 0.0))
        self.assertIn('zero_width_not_certainty', iv['flags'])

    def test_bootstrap_uses_spawn_key_2_exactly(self):
        outs = [outcome(f'P{i}', 1 if i % 3 == 0 else None, 100.0 if i % 3 == 0 else 0.0,
                        float(i % 7) if i % 3 == 0 else 0.0) for i in range(60)]
        os_ = outcome_set(outs, seed=4242)
        got = summarize_risk(os_, dict(bootstrap_resamples=100))['uncertainty']['bootstrap']
        rng = np.random.Generator(np.random.PCG64(np.random.SeedSequence(4242, spawn_key=(2,))))
        idx = rng.integers(0, 60, size=(100, 60))
        loss = np.array([o.claim_loss for o in outs])
        el = loss[idx].sum(1) / 60
        lo, hi = np.quantile(el, [0.025, 0.975])
        self.assertAlmostEqual(got['intervals']['borrower_el']['value']['lower'], float(lo))
        self.assertAlmostEqual(got['intervals']['borrower_el']['value']['upper'], float(hi))


class TestUncertainty(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a = assumptions()
        cls.ps = generate(a, settings(path_count=400, anchor_scenario='downside'))
        cls.os = evaluate_contract_outcomes(cls.ps, financing_to_contract(a['financing'], 'u', 7))

    def test_streams_are_distinct(self):
        self.assertEqual(len({STREAM_PATHS, STREAM_INTERVENTIONS, STREAM_BOOTSTRAP}), 3)

    def test_bootstrap_is_reproducible_and_seeded_on_reserved_stream(self):
        s1 = summarize_risk(self.os, dict(bootstrap_resamples=200))
        s2 = summarize_risk(self.os, dict(bootstrap_resamples=200))
        self.assertEqual(s1['uncertainty']['bootstrap'], s2['uncertainty']['bootstrap'])
        self.assertEqual(s1['uncertainty']['bootstrap']['random_stream']['spawn_key'], [STREAM_BOOTSTRAP])
        s3 = summarize_risk(self.os, dict(bootstrap_resamples=200, bootstrap_seed=99))
        self.assertNotEqual(s1['uncertainty']['bootstrap']['intervals'],
                            s3['uncertainty']['bootstrap']['intervals'])
        self.assertEqual(self.ps.verify(), self.ps.metadata['path_set_fingerprint'])   # paths untouched
        self.assertNotEqual(s1['fingerprints']['risk_settings'], s3['fingerprints']['risk_settings'])

    def test_bootstrap_interval_contains_point_estimate(self):
        s = summarize_risk(self.os, dict(bootstrap_resamples=300))
        el = s['nominal']['borrower']['expected_loss']
        iv = s['uncertainty']['bootstrap']['intervals']['borrower_el']['value']
        self.assertLessEqual(iv['lower'], el)
        self.assertGreaterEqual(iv['upper'], el)

    def test_wilson_coverage_on_known_bernoulli(self):
        rng = np.random.default_rng(12345)
        p, n, reps = 0.05, 400, 2000
        ks = rng.binomial(n, p, size=reps)
        covered = sum(1 for k in ks if wilson(int(k), n, Z95)['value']['lower'] <= p
                      <= wilson(int(k), n, Z95)['value']['upper'])
        self.assertTrue(0.93 <= covered / reps <= 0.97, covered / reps)

    def test_standard_error_scales_with_root_n(self):
        rng = np.random.default_rng(7)
        losses = rng.exponential(1.0, size=40000) * (rng.random(40000) < 0.1)
        se = lambda x: np.std(x, ddof=1) / math.sqrt(len(x))  # noqa: E731
        ratio = se(losses[:10000]) / se(losses)
        self.assertAlmostEqual(ratio, 2.0, delta=0.15)

    def test_deterministic_sample_suppresses_intervals(self):
        a = assumptions()
        ps = generate(a, settings(path_count=20, volatility=ZERO_VOL, anchor_scenario='severe'))
        s = summarize_risk(evaluate_contract_outcomes(ps, financing_to_contract(a['financing'], 'd', 7)))
        u = s['uncertainty']
        self.assertTrue(u['deterministic_sample'])
        self.assertEqual(u['borrower_horizon_default_frequency']['interval']['reason'], 'deterministic_sample')
        self.assertEqual(u['bootstrap']['reason'], 'deterministic_sample')
        self.assertIn(s['nominal']['borrower']['horizon_default_frequency'], (0.0, 1.0))

    def test_all_events_and_rare_event_flags(self):
        f = frequency(50, 50, Z95, False, 20)
        self.assertEqual(f['standard_error'], 0.0)
        self.assertIn('all_paths_events', f['flags'])
        self.assertLess(f['interval']['value']['lower'], 1.0)          # not presented as certainty
        self.assertIn('rare_event_few_observations', frequency(3, 1000, Z95, False, 20)['flags'])

    def test_convergence_and_batch_means(self):
        s = summarize_risk(self.os, dict(bootstrap_resamples=100, convergence_points=4, batches=10))
        c = s['uncertainty']['convergence']
        self.assertEqual([r['paths'] for r in c['running']], [100, 200, 300, 400])
        self.assertAlmostEqual(c['running'][-1]['expected_loss'], s['nominal']['borrower']['expected_loss'])
        self.assertEqual(c['batch_means']['value']['batches'], 10)

    def test_settings_validation(self):
        for bad in (dict(confidence=95), dict(confidence='0.95'), dict(bootstrap_resamples=10),
                    dict(bootstrap_resamples=True), dict(bootstrap_seed=-1), dict(unknown=1),
                    dict(batches=1.5), dict(economic_loss=dict(recovery_delay_years=1))):
            with self.subTest(bad=bad), self.assertRaises(RiskSettingsError):
                summarize_risk(self.os, bad)


class TestSummaryLabelling(unittest.TestCase):
    def test_labels_fingerprints_and_partial_notice(self):
        a = assumptions()
        ps = generate(a, settings(path_count=30))
        complete = summarize_risk(evaluate_contract_outcomes(
            ps, financing_to_contract(a['financing'], 'c', 7)), dict(bootstrap_resamples=100))
        self.assertIn('NOT calibrated', complete['label'])
        self.assertIn('F1 tax-loss settings and F2 borrowing availability integrated',
                      complete['result_status'])
        self.assertNotIn('development result', complete['result_status'])
        self.assertIsNone(complete['scope']['notice'])
        for k in ('contract_version', 'contract_terms', 'economic_inputs', 'path_set_inputs',
                  'path_set_arrays', 'outcomes', 'outcome_set', 'risk_settings'):
            self.assertEqual(len(complete['fingerprints'][k]), 64, k)
        partial = summarize_risk(evaluate_contract_outcomes(
            ps, synthetic(), acknowledge_unexecuted_covenants=True), dict(bootstrap_resamples=100))
        self.assertTrue(partial['scope']['notice'].startswith('PARTIAL-CONTRACT ILLUSTRATION'))
        self.assertIn('net_leverage_maintenance', partial['scope']['notice'])


if __name__ == '__main__':
    unittest.main()
