"""Recovery calculation in isolation."""
import unittest

from credit_engine import ValuationTerms, recovery_at_default

VAL = ValuationTerms(refinance_leverage=5.0, recovery_multiple=6.0, recovery_ev_haircut=0.05)


class TestRecovery(unittest.TestCase):
    def test_partial_recovery(self):
        # EV = 10 x 6 x 95% = 57; + cash 3 = 60 against claim 100
        r = recovery_at_default(10.0, 3.0, 100.0, VAL)
        self.assertAlmostEqual(r['enterprise_value'], 57.0)
        self.assertAlmostEqual(r['recovery'], 0.60)
        self.assertAlmostEqual(r['lgd'], 0.40)
        self.assertAlmostEqual(r['lender_loss'], 40.0)

    def test_zero_recovery(self):
        r = recovery_at_default(0.0, 0.0, 100.0, VAL)
        self.assertEqual((r['recovery'], r['lgd'], r['lender_loss']), (0.0, 1.0, 100.0))

    def test_full_recovery_is_capped(self):
        r = recovery_at_default(100.0, 50.0, 100.0, VAL)
        self.assertEqual((r['recovery'], r['lgd'], r['lender_loss']), (1.0, 0.0, 0.0))
        self.assertEqual(r['recovery_value'], 100.0)

    def test_negative_ebitda_and_cash_below_minimum(self):
        r = recovery_at_default(-20.0, 30.0, 100.0, VAL)
        self.assertEqual(r['enterprise_value'], 0.0)
        self.assertAlmostEqual(r['recovery'], 0.30)
        r = recovery_at_default(10.0, -5.0, 100.0, VAL)  # cash below minimum adds nothing
        self.assertAlmostEqual(r['recovery'], 0.57)

    def test_no_exposure(self):
        r = recovery_at_default(10.0, 0.0, 0.0, VAL)
        self.assertIsNone(r['recovery'])
        self.assertIsNone(r['lender_loss'])


if __name__ == '__main__':
    unittest.main()
