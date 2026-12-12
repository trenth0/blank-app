"""Recovery valuation (decision D7) and the creditor waterfall."""
import unittest

from credit_engine import RecoveryAssumptions
from credit_engine.recovery import distributable_value, distribute, enterprise_value
from tests.helpers import fac, run, term_loan, v3


def rec(**kw):
    r = dict(method='default_year_ebitda', multiple=5.0, normalized_ebitda=0.0,
             restructuring_cost_pct=0.05, priority_claims=0.0)
    r.update(kw)
    return RecoveryAssumptions(**r)


def claim(fid, priority, principal, unpaid=0.0, share=1.0):
    return dict(id=fid, recovery_priority=priority, principal=principal, unpaid_interest=unpaid,
                lender_share=share)


class TestValuation(unittest.TestCase):
    def test_default_year_and_normalized(self):
        self.assertEqual(enterprise_value(20.0, rec()), 100.0)
        self.assertEqual(enterprise_value(-5.0, rec()), 0.0)
        r = rec(method='normalized_ebitda', normalized_ebitda=30.0)
        self.assertEqual(enterprise_value(-5.0, r), 150.0)  # ignores trough EBITDA

    def test_distributable_value(self):
        """EV 200, 5% costs -> 190; + cash 10 - priority claims 15 = 185."""
        self.assertAlmostEqual(distributable_value(200, 10, rec(priority_claims=15)), 185.0)
        self.assertAlmostEqual(distributable_value(200, -3, rec()), 190.0)   # cash below min
        self.assertEqual(distributable_value(10, 0, rec(priority_claims=50)), 0.0)


class TestWaterfall(unittest.TestCase):
    def test_owner_example(self):
        """190 distributable: first lien 150 -> 100%; second lien 75 -> 40 (53.3%);
        unsecured 50 -> 0; no residual equity."""
        res, residual = distribute(190.0, [claim('first', 1, 150), claim('second', 2, 75),
                                           claim('unsecured', 3, 50)])
        self.assertEqual(res['first']['recovery'], 1.0)
        self.assertAlmostEqual(res['second']['recovery_value'], 40.0)
        self.assertAlmostEqual(res['second']['recovery'], 40 / 75)
        self.assertAlmostEqual(res['second']['lgd'], 35 / 75)
        self.assertEqual(res['unsecured']['recovery'], 0.0)
        self.assertEqual(res['unsecured']['lgd'], 1.0)
        self.assertEqual(residual, 0.0)

    def test_equal_ranking_pro_rata(self):
        res, _ = distribute(90.0, [claim('a', 1, 100), claim('b', 1, 50)])
        self.assertAlmostEqual(res['a']['recovery_value'], 60.0)
        self.assertAlmostEqual(res['b']['recovery_value'], 30.0)
        self.assertAlmostEqual(res['a']['recovery'], res['b']['recovery'])

    def test_residual_equity_and_full_recovery(self):
        res, residual = distribute(300.0, [claim('a', 1, 100), claim('b', 2, 50)])
        self.assertEqual((res['a']['recovery'], res['b']['recovery']), (1.0, 1.0))
        self.assertAlmostEqual(residual, 150.0)

    def test_claim_vs_principal_loss_and_lender_share(self):
        """Principal 100 + unpaid interest 5.5 = EAD 105.5; recovery 60.
        Claim loss 45.5; principal loss 40 (recoveries applied to principal first).
        Lender holds 50%."""
        res, _ = distribute(60.0, [claim('tl', 1, 100.0, unpaid=5.5, share=0.5)])
        r = res['tl']
        self.assertAlmostEqual(r['exposure_at_default'], 105.5)
        self.assertAlmostEqual(r['claim_loss'], 45.5)
        self.assertAlmostEqual(r['principal_loss'], 40.0)
        self.assertAlmostEqual(r['lender_exposure_at_default'], 52.75)
        self.assertAlmostEqual(r['lender_claim_loss'], 22.75)
        self.assertAlmostEqual(r['lender_principal_loss'], 20.0)


class TestFacilityLevelRecoveryInModel(unittest.TestCase):
    def test_first_and_second_lien_in_a_maturity_default(self):
        """One year, EBITDA 30, both loans mature in year 1, market closed.
        First lien 120 at 5%, second lien 60 at 5% + 3% PIK (-> 61.8 at year-end).
        Cash 20 + 30 - 9 = 41; excess 31. EV 5 x 30 = 150; costs 10% -> 135;
        + 31 cash - 6 priority claims = 160. First lien: 120 (100%);
        second lien: 40 of 61.8 (64.7%)."""
        a = v3(refinancing=dict(available=False),
               recovery=dict(restructuring_cost_pct=0.10, priority_claims=6.0),
               facilities=[term_loan('first', 120.0, maturity_year=1, lender_share=0.25),
                           term_loan('second', 60.0, pik_rate=0.03, maturity_year=1,
                                     recovery_priority=2, repayment_priority=3,
                                     lender_share=0.0)])
        res = run(self, a)
        r = res.rows[0]
        self.assertEqual(r['status'], 'maturity_default')
        self.assertAlmostEqual(r['distributable_value'], 160.0)
        first, second = fac(res, 'first'), fac(res, 'second')
        self.assertEqual(first['recovery'], 1.0)
        self.assertAlmostEqual(second['exposure_at_default'], 61.8)
        self.assertAlmostEqual(second['recovery_value'], 40.0)
        self.assertAlmostEqual(second['principal_loss'], 21.8)  # PIK is principal
        self.assertAlmostEqual(r['exposure_at_default'], 181.8)
        self.assertAlmostEqual(r['recovery'], 160 / 181.8)
        self.assertAlmostEqual(r['lender_exposure_at_default'], 30.0)
        self.assertAlmostEqual(r['lender_loss'], 0.0)
        self.assertEqual(r['residual_equity_value'], 0.0)


if __name__ == '__main__':
    unittest.main()
