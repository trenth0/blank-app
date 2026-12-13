"""A small, fixed-seed slice of the V0.4.1 stress campaign, run in regular CI.

The full campaign (validation/stress_campaign.py: 120 configurations x 1,000
paths x 2 structures) runs outside CI; results are in docs/VALIDATION_V041.md.
This slice uses the same configuration generator and invariant checks.
"""
import unittest

from validation.stress_campaign import run


class TestStressSubset(unittest.TestCase):
    def test_subset_has_no_failures(self):
        report = run(n_configs=15, n_paths=20, reload_sample=5, seed=41)
        self.assertEqual(report['failures'], [])
        counts = report['counts']
        self.assertEqual(counts['configurations'], 15)
        self.assertEqual(counts['path_evaluations'], 15 * 20 * 2)
        self.assertEqual(counts['zero_vol_paths_exact'], counts['zero_vol_configurations'] * 50)
        self.assertEqual(counts['invalid_rejected'], counts['invalid_cases'])
        self.assertGreater(counts['structure_pairs_compared'], 0)


if __name__ == '__main__':
    unittest.main()
