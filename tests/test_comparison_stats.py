"""V0.6.3 paired uncertainty: Newcombe (V6-D3) against published values and required
cases, paired SE (V6-D2), shared-index bootstrap consistency with V0.5 (V6-D5),
Bonferroni (V6-D7), the descriptive worst-1% tail (V6-D9), deterministic and
identical comparisons."""
import math
import unittest

import numpy as np

from credit_engine.comparison import compare_outcomes, newcombe_paired
from credit_engine.comparison.paired import vectors
from credit_engine.comparison.uncertainty import (ComparisonSettingsError, incremental_distribution,
                                                  paired_bootstrap, paired_frequency, paired_mean,
                                                  validate_comparison_settings)
from credit_engine.contracts import ChangeRequest, apply_change, financing_to_contract
from credit_engine.paths import generate
from credit_engine.risk import evaluate_contract_outcomes, summarize_risk
from tests.paths_helpers import ZERO_VOL, assumptions, settings


def iv(r):
    return r['value']['lower'], r['value']['upper']


class TestNewcombeReferenceValues(unittest.TestCase):
    def test_published_camis_example(self):
        # CAMIS (PHUSE) "Confidence intervals for paired proportions": r,s,t,u = 20,15,6,5
        lo, hi = iv(newcombe_paired(20, 15, 6, 5, 0.95))
        self.assertAlmostEqual(lo, 0.002602, places=6)
        self.assertAlmostEqual(hi, 0.369943, places=6)

    def test_published_ratesci_example(self):
        # ratesci moverpairci(x = c(1, 1, 7, 12), contrast = "RD", type = "wilson", corc = TRUE)
        lo, hi = iv(newcombe_paired(1, 1, 7, 12, 0.95))
        self.assertAlmostEqual(lo, -0.5069, places=4)
        self.assertAlmostEqual(hi, -0.0256, places=4)

    def test_not_the_difference_of_marginal_wilson_bounds(self):
        from credit_engine.risk.uncertainty import wilson, z_value
        z = z_value(0.95)
        w1, w2 = wilson(35, 46, z)['value'], wilson(26, 46, z)['value']
        naive = (w1['lower'] - w2['upper'], w1['upper'] - w2['lower'])
        self.assertNotAlmostEqual(iv(newcombe_paired(20, 15, 6, 5, 0.95))[0], naive[0], places=3)


class TestNewcombeRequiredCases(unittest.TestCase):
    def table(self, n11, n01, n10, n00):
        return dict(n11=n11, n01=n01, n10=n10, n00=n00)

    def test_no_discordant_paths(self):
        f = paired_frequency(self.table(30, 0, 0, 970), 0.95, 20)
        self.assertEqual(f['estimate'], 0.0)
        lo, hi = iv(f['interval'])
        self.assertLess(lo, 0)
        self.assertGreater(hi, 0)                  # sampling uncertainty remains
        self.assertIn('no_discordant_paths', f['flags'])

    def test_one_directional_migration(self):
        f = paired_frequency(self.table(50, 40, 0, 910), 0.95, 20)
        lo, hi = iv(f['interval'])
        self.assertAlmostEqual(f['estimate'], 0.04)
        self.assertTrue(0 < lo < 0.04 < hi)

    def test_balanced_migration(self):
        f = paired_frequency(self.table(50, 25, 25, 900), 0.95, 20)
        lo, hi = iv(f['interval'])
        self.assertEqual(f['estimate'], 0.0)
        self.assertAlmostEqual(lo, -hi, places=3)    # nearly symmetric

    def test_rare_defaults(self):
        f = paired_frequency(self.table(0, 2, 0, 9998), 0.95, 20)
        lo, hi = iv(f['interval'])
        self.assertTrue(lo <= 0.0002 <= hi)
        self.assertIn('unreliable_few_discordant_paths', f['flags'])
        z = paired_frequency(self.table(0, 0, 0, 1000), 0.95, 20)
        self.assertIn('zero_events_on_both_sides', z['flags'])

    def test_identical_and_deterministic(self):
        t = self.table(10, 0, 0, 90)
        self.assertEqual(paired_frequency(t, 0.95, 20, identical=True)['interval']['reason'],
                         'identical_comparison')
        self.assertEqual(paired_frequency(t, 0.95, 20, deterministic=True)['interval']['reason'],
                         'deterministic_sample')

    def test_independent_reference_on_random_tables(self):
        """Plain re-implementation of the published formula (no shared code)."""
        z = 1.959963984540054
        rng = np.random.default_rng(3)
        for _ in range(300):
            r, s, t, u = (int(x) for x in rng.integers(0, 60, size=4))
            if r + s + t + u == 0:
                continue
            n = r + s + t + u
            def w(k):
                p = k / n
                den = 1 + z * z / n
                c = (p + z * z / (2 * n)) / den
                h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
                return c - h, c + h
            p1, p2 = (r + s) / n, (r + t) / n
            (l1, u1), (l2, u2) = w(r + s), w(r + t)
            if 0 in (r + s, t + u, r + t, s + u):
                phi = 0.0
            else:
                b = r * u - s * t
                c = b - n / 2 if b > n / 2 else (0.0 if b >= 0 else b)
                phi = c / math.sqrt((r + s) * (t + u) * (r + t) * (s + u))
            want_lo = (p1 - p2) - math.sqrt((p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2)
            want_hi = (p1 - p2) + math.sqrt((p2 - l2) ** 2 - 2 * phi * (p2 - l2) * (u1 - p1) + (u1 - p1) ** 2)
            lo, hi = iv(newcombe_paired(r, s, t, u, 0.95))
            self.assertAlmostEqual(lo, max(-1.0, want_lo), places=12)
            self.assertAlmostEqual(hi, min(1.0, want_hi), places=12)


class TestPairedMean(unittest.TestCase):
    def test_paired_se_formula_and_independent_se(self):
        a = [0, 40, 0, 30, 0, 0] * 5
        b = [0, 55, 20, 0, 9, 0] * 5
        m = paired_mean(a, b, 0.95, 20)
        d = np.array(b) - np.array(a)
        self.assertAlmostEqual(m['standard_error']['value'], d.std(ddof=1) / math.sqrt(len(d)))
        self.assertAlmostEqual(m['independent_standard_error']['value'],
                               math.sqrt(np.var(a, ddof=1) / 30 + np.var(b, ddof=1) / 30))
        self.assertEqual(m['paths_with_material_difference'], 20)
        lo, hi = iv(m['interval'])
        self.assertAlmostEqual((lo + hi) / 2, d.mean())

    def test_fewer_than_20_changed_paths(self):
        m = paired_mean([0.0] * 100, [0.0] * 95 + [1.0] * 5, 0.95, 20)
        self.assertIsNone(m['interval']['value'])
        self.assertIn('unreliable_few_changed_paths', m['flags'])
        z = paired_mean([1.0] * 50, [1.0] * 50, 0.95, 20)
        self.assertIn('zero_observed_differences_not_proof_of_zero_effect', z['flags'])

    def test_bonferroni_widens(self):
        a, b = list(range(100)), [x + (x % 3) for x in range(100)]
        one = paired_mean(a, b, 0.95, 20)
        fam = paired_mean(a, b, 0.95, 20, family_size=3, bonferroni=True)
        w1 = iv(one['interval'])[1] - iv(one['interval'])[0]
        lo, hi = iv(fam['bonferroni_interval'])
        self.assertGreater(hi - lo, w1)
        self.assertAlmostEqual(fam['bonferroni_interval']['value']['confidence'], 1 - 0.05 / 3)

    def test_settings(self):
        for bad in (dict(bonferroni='yes'), dict(bonferroni=1), dict(confidence=2.0),
                    dict(economic_loss=dict(discount_rate=0.1))):
            with self.subTest(bad=bad), self.assertRaises((ComparisonSettingsError, ValueError)):
                validate_comparison_settings(bad)


class TestTail(unittest.TestCase):
    def test_worst_one_percent_convention(self):
        a = [0.0] * 1000
        b = [0.0] * 990 + [5.0] * 5 + [10.0] * 5         # k = ceil(10) = 10
        t = incremental_distribution(a, b, 0.95, 20)['worst_1pct_mean_increase']
        self.assertEqual((t['paths_in_tail'], t['value']), (10, 7.5))
        self.assertIn('unreliable_insufficient_loss_increases', t['flags'])
        self.assertIn('NOT regulatory capital', t['label'])
        ties = incremental_distribution([0.0] * 150, [3.0] * 150, 0.95, 20)['worst_1pct_mean_increase']
        self.assertEqual((ties['paths_in_tail'], ties['value']), (2, 3.0))   # ceil(1.5) = 2; ties irrelevant


class TestEngineComparisons(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = assumptions()
        cls.ps = generate(cls.a, settings(path_count=600, anchor_scenario='downside'))
        cls.v1 = financing_to_contract(cls.a['financing'], 'stats', 7)
        f = cls.v1.terms['facilities'][1]
        cls.v2 = apply_change(cls.v1, ChangeRequest(
            operation='set_facility_term', facility_id=f['id'], field='interest/cash_spread',
            value=f['interest']['cash_spread'] + 0.03, reason='t', requested_by='a')).after
        cls.A = evaluate_contract_outcomes(cls.ps, cls.v1)
        cls.B = evaluate_contract_outcomes(cls.ps, cls.v2)

    def test_bootstrap_marginals_equal_v05(self):
        s = validate_comparison_settings(dict(bootstrap_resamples=400))
        b = paired_bootstrap(vectors(self.A), [vectors(self.B)], self.ps.metadata['seed'], s, ['alt'])
        for os_, marg in ((self.A, b['marginal_resample_means']['baseline']),
                          (self.B, b['marginal_resample_means']['alternatives']['alt'])):
            v05 = summarize_risk(os_, dict(bootstrap_resamples=400))['uncertainty']['bootstrap']
            lo, hi = np.quantile(marg['lender'], [0.025, 0.975])
            self.assertAlmostEqual(lo, v05['intervals']['lender_el']['value']['lower'], places=12)
            self.assertAlmostEqual(hi, v05['intervals']['lender_el']['value']['upper'], places=12)

    def test_paired_bootstrap_uses_the_same_indices_for_both_sides(self):
        from credit_engine.risk.uncertainty import bootstrap_index_chunks
        s = validate_comparison_settings(dict(bootstrap_resamples=300))
        seed = self.ps.metadata['seed']
        b = paired_bootstrap(vectors(self.A), [vectors(self.B)], seed, s, ['alt'])
        la = np.array([o.lender_claim_loss for o in self.A.outcomes])
        lb = np.array([o.lender_claim_loss for o in self.B.outcomes])
        n = len(la)
        diffs = np.concatenate([(lb[idx].sum(1) - la[idx].sum(1)) / n
                                for _, idx in bootstrap_index_chunks(seed, n, 300)])
        lo, hi = np.quantile(diffs, [0.025, 0.975])
        got = b['intervals']['alt']['lender_expected_loss']['value']
        self.assertAlmostEqual(got['lower'], lo, places=12)
        self.assertAlmostEqual(got['upper'], hi, places=12)

    def test_comparison_document_uncertainty(self):
        doc = compare_outcomes(self.A, [self.B, self.A], ['wider', 'same'],
                               dict(bootstrap_resamples=300, bonferroni=True))
        wider, same = doc['alternatives']
        el = wider['uncertainty']['expected_loss']['lender']
        self.assertLess(el['standard_error']['value'], el['independent_standard_error']['value'])
        self.assertIn('bonferroni_interval', el)
        self.assertEqual(same['kind'], 'identical')
        self.assertEqual(same['uncertainty']['expected_loss']['lender']['interval']['reason'],
                         'identical_comparison')
        self.assertIn('not simultaneous', doc['multiple_comparison_note'])
        self.assertIn('bonferroni', doc['bootstrap']['value']['intervals']['wider']['lender_expected_loss']['value'])

    def test_deterministic_comparison(self):
        ps = generate(self.a, settings(path_count=30, volatility=ZERO_VOL, anchor_scenario='downside'))
        A, B = evaluate_contract_outcomes(ps, self.v1), evaluate_contract_outcomes(ps, self.v2)
        doc = compare_outcomes(A, [B], ['wider'], dict(bootstrap_resamples=100))
        e = doc['alternatives'][0]
        self.assertEqual(e['uncertainty']['expected_loss']['lender']['interval']['reason'], 'deterministic_sample')
        self.assertEqual(e['uncertainty']['frequencies']['borrower_default']['interval']['reason'], 'deterministic_sample')
        self.assertEqual(doc['bootstrap']['reason'], 'deterministic_sample')

    def test_single_path_is_not_deterministic(self):
        ps = generate(self.a, settings(path_count=1, anchor_scenario='downside'))
        A, B = evaluate_contract_outcomes(ps, self.v1), evaluate_contract_outcomes(ps, self.v2)
        e = compare_outcomes(A, [B], ['wider'], dict(bootstrap_resamples=100))['alternatives'][0]
        self.assertEqual(e['uncertainty']['expected_loss']['lender']['standard_error']['reason'],
                         'fewer_than_two_paths')
        self.assertIsNotNone(e['uncertainty']['frequencies']['borrower_default']['interval']['value'])


if __name__ == '__main__':
    unittest.main()
