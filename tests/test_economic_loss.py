"""V0.5.5 / F6: optional discounted economic loss, hand-calculated."""
import unittest

from credit_engine.risk import summarize_risk
from credit_engine.risk.discount import (economic_loss, path_economic_loss,
                                         validate_economic_loss_settings)
from credit_engine.risk.uncertainty import RiskSettingsError
from tests.risk_helpers import outcome, outcome_set

S = dict(recovery_delay_years=2, discount_rate=0.10)


class TestHandExample(unittest.TestCase):
    def test_proposal_example(self):
        # EAD 100, R 60, δ 2, r 10%: R_PV = 60/1.21 = 49.587; L_D = 50.413; τ 3: 37.88.
        pv, l_d, l_0 = path_economic_loss(100.0, 60.0, 3, 2.0, 0.10)
        self.assertAlmostEqual(pv, 60 / 1.21, places=12)
        self.assertAlmostEqual(l_d, 100 - 60 / 1.21, places=12)
        self.assertAlmostEqual(l_d, 50.413, places=3)
        self.assertAlmostEqual(l_0, 37.876, places=3)

    def test_zero_delay_zero_rate_is_nominal(self):
        pv, l_d, l_0 = path_economic_loss(100.0, 60.0, 3, 0.0, 0.0)
        self.assertEqual((pv, l_d, l_0), (60.0, 40.0, 40.0))


class TestAggregate(unittest.TestCase):
    def setUp(self):
        # 4 paths: default year 3 (EAD 100, loss 40), default year 1 (EAD 50, loss 50,
        # zero recovery), no default, default year 2 with zero exposure. Lender share 50%.
        self.os = outcome_set([outcome('P1', 3, 100.0, 40.0, share=0.5),
                               outcome('P2', 1, 50.0, 50.0, share=0.5),
                               outcome('P3', share=0.5),
                               outcome('P4', 2, 0.0, 0.0, share=0.5)])

    def test_borrower_metrics(self):
        b = economic_loss(self.os, validate_economic_loss_settings(S))['borrower']
        l1 = 100 - 60 / 1.21                  # 50.413
        l2 = 50.0                             # nothing recovered: discounting changes nothing
        self.assertEqual(b['default_count'], 3)
        self.assertAlmostEqual(b['total_economic_loss_at_default'], l1 + l2, places=12)
        self.assertAlmostEqual(b['economic_lgd_exposure_weighted']['value'], (l1 + l2) / 150,
                               places=12)
        self.assertAlmostEqual(b['expected_economic_loss_at_default'], (l1 + l2) / 4, places=12)
        self.assertAlmostEqual(b['expected_pv_economic_loss'],
                               (l1 / 1.1 ** 3 + l2 / 1.1) / 4, places=12)
        self.assertAlmostEqual(b['nominal_expected_loss'], 90.0 / 4, places=12)
        self.assertTrue(b['identity']['holds'])
        self.assertGreaterEqual(b['expected_economic_loss_at_default'], b['nominal_expected_loss'])

    def test_lender_share(self):
        e = economic_loss(self.os, validate_economic_loss_settings(S))
        self.assertAlmostEqual(e['lender']['expected_economic_loss_at_default'],
                               0.5 * e['borrower']['expected_economic_loss_at_default'], places=12)

    def test_no_defaults(self):
        os = outcome_set([outcome('P1'), outcome('P2')])
        b = economic_loss(os, validate_economic_loss_settings(S))['borrower']
        self.assertEqual(b['economic_lgd_exposure_weighted']['reason'], 'no_defaults')
        self.assertEqual(b['expected_economic_loss_at_default'], 0.0)
        self.assertTrue(b['identity']['holds'])

    def test_summary_includes_economic_view_and_keeps_nominal(self):
        plain = summarize_risk(self.os, dict(bootstrap_resamples=100))
        with_econ = summarize_risk(self.os, dict(bootstrap_resamples=100, economic_loss=S))
        self.assertNotIn('economic_loss', plain)
        self.assertEqual(plain['nominal'], with_econ['nominal'])
        self.assertEqual(with_econ['settings']['economic_loss'],
                         dict(recovery_delay_years=2.0, discount_rate=0.1))
        self.assertNotEqual(plain['fingerprints']['risk_settings'],
                            with_econ['fingerprints']['risk_settings'])
        self.assertIn('nominal expected loss remains the primary measure',
                      with_econ['economic_loss']['notes'][0])


class TestSettings(unittest.TestCase):
    def test_invalid(self):
        for bad in (None, [], dict(recovery_delay_years=1), dict(discount_rate=0.1),
                    dict(recovery_delay_years=-1, discount_rate=0.1),
                    dict(recovery_delay_years=1, discount_rate=-0.01),
                    dict(recovery_delay_years=1, discount_rate=10),
                    dict(recovery_delay_years=True, discount_rate=0.1),
                    dict(recovery_delay_years=float('nan'), discount_rate=0.1),
                    dict(recovery_delay_years=1, discount_rate=0.1, curve='sofr')):
            with self.subTest(bad=bad), self.assertRaises(RiskSettingsError):
                validate_economic_loss_settings(bad)


if __name__ == '__main__':
    unittest.main()
