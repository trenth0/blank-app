"""Hand-calculated tests for the project owner's decisions Q1, Q2, Q3, Q5 and Q6.

Common set-up (tests.helpers.v3): revenue 100, EBITDA margin 30% -> EBITDA 30,
no capex/tax/working capital, reference rate 5%, opening cash 20, minimum 10.
"""
import unittest

from credit_engine import lender_investment_status, summarize
from tests.helpers import fac, revolver, run, term_loan, v3


def facility_ids(result, year):
    return sorted(f['facility_id'] for f in result.facility_rows if f['year'] == year)


class TestQ1MaturityFundingMethods(unittest.TestCase):
    """Term loan 100 at 5% maturing in year 1. Interest 5; cash 20 + 30 - 5 = 45;
    excess cash 35. Refinancing capacity 5.0x x 30 = 150 (no coverage test)."""

    def case(self, method, contribution=0.0, leverage=5.0):
        a = v3(facilities=[term_loan(maturity_year=1)], refinancing=dict(max_leverage=leverage))
        a['financing']['maturity_funding'] = {'method': method, 'cash_contribution': contribution}
        res = run(self, a)
        return res.rows[0], res

    def test_refinancing_first_default(self):
        r, res = self.case('refinancing_first')
        self.assertEqual((r['refinanced_principal'], r['maturity_repaid_from_cash']), (100.0, 0.0))
        self.assertEqual(r['cash'], 45.0)
        self.assertEqual(fac(res, 'tl_r1')['closing_principal'], 100.0)

    def test_cash_first(self):
        r, res = self.case('cash_first')
        self.assertEqual((r['maturity_repaid_from_cash'], r['refinanced_principal']), (35.0, 65.0))
        self.assertEqual(r['cash'], 10.0)
        self.assertEqual(fac(res, 'tl_r1')['closing_principal'], 65.0)

    def test_specified_cash_contribution(self):
        r, _ = self.case('specified_cash', 20.0)
        self.assertEqual((r['maturity_repaid_from_cash'], r['refinanced_principal']), (20.0, 80.0))
        self.assertEqual(r['cash'], 25.0)
        r, _ = self.case('specified_cash', 50.0)  # capped at the 35 of excess cash
        self.assertEqual((r['maturity_repaid_from_cash'], r['refinanced_principal']), (35.0, 65.0))

    def test_capacity_limit_forces_minimum_cash_use(self):
        """Capacity 2.5x x 30 = 75 -> at least 25 must come from cash under any method."""
        for method, contribution, cash_used in (('refinancing_first', 0, 25.0),
                                                ('specified_cash', 10.0, 25.0),
                                                ('cash_first', 0, 35.0)):
            r, _ = self.case(method, contribution, leverage=2.5)
            self.assertEqual(r['status'], 'performing')
            self.assertAlmostEqual(r['maturity_repaid_from_cash'], cash_used, msg=method)
            self.assertAlmostEqual(r['refinanced_principal'], 100 - cash_used, msg=method)

    def test_default_does_not_depend_on_method(self):
        """Capacity 2.0x x 30 = 60; cash needed 40 > 35 excess -> gap 5 under every method."""
        for method in ('refinancing_first', 'cash_first', 'specified_cash'):
            r, _ = self.case(method, 20.0, leverage=2.0)
            self.assertEqual(r['status'], 'maturity_default', method)
            self.assertAlmostEqual(r['refinancing_gap'], 5.0, msg=method)


class TestQ2LenderExitAndReplacementParticipation(unittest.TestCase):
    """Our lender holds 40% of a term loan (100 at 5%) maturing in year 1. It is
    refinanced in full by a new facility 'tl_r1' (market spread 5% -> 10% all-in).
    Year 2: EBITDA -50 -> payment default of the borrower."""

    def case(self, replacement_share=None):
        loan = term_loan(maturity_year=1, lender_share=0.4)
        if replacement_share is not None:
            loan['replacement'] = {'lender_share': replacement_share}
        a = v3(years=2, operating=dict(ebitda_margin=[0.30, -0.50]), facilities=[loan])
        return run(self, a)

    def test_exited_lender_has_no_loss_on_later_default(self):
        res = self.case()
        y1, y2 = res.rows
        self.assertAlmostEqual(y1['lender_principal_received'], 40.0)   # repaid at par
        self.assertEqual(y1['lender_exposure'], 0.0)
        self.assertEqual(y2['status'], 'payment_default')                # borrower defaults
        self.assertFalse(y2['lender_affected_by_default'])               # lender already out
        self.assertEqual(y2['lender_exposure_at_default'], 0.0)
        self.assertEqual(y2['lender_loss'], 0.0)
        original = fac(res, 'tl', 2)
        self.assertTrue(original['closed'])
        self.assertIsNone(original['exposure_at_default'])               # no claim at all
        self.assertEqual(lender_investment_status(res), 'repaid')
        self.assertEqual(summarize(res)['lender_investment_status'], 'repaid')
        # the borrower-level default and loss still exist, borne by the new lenders
        self.assertGreater(y2['claim_loss'], 0)

    def test_participation_in_replacement_is_a_new_investment(self):
        """25% of the replacement: lender funds 25 in year 1 (new money) after
        receiving 40. Year 2: interest 10 unpaid (cash 45 - 50 = -5 before debt
        service) -> EAD 110, lender EAD 27.5; enterprise value 0 -> loss 27.5."""
        res = self.case(0.25)
        y1, y2 = res.rows
        self.assertAlmostEqual(y1['lender_principal_received'], 40.0)
        self.assertAlmostEqual(y1['lender_amount_funded'], 25.0)
        self.assertAlmostEqual(y1['lender_exposure'], 25.0)
        new = fac(res, 'tl_r1', 2)
        self.assertAlmostEqual(new['exposure_at_default'], 110.0)
        self.assertAlmostEqual(new['lender_exposure_at_default'], 27.5)
        self.assertAlmostEqual(y2['lender_loss'], 27.5)
        self.assertTrue(y2['lender_affected_by_default'])
        self.assertEqual(lender_investment_status(res), 'defaulted')


class TestQ3RevolverRenewal(unittest.TestCase):
    def case(self, replacement=None, available=True, opening=0.0, extra=None):
        rcf = revolver(commitment=20.0, maturity_year=1, opening_principal=opening,
                       commitment_fee=0.005, **(extra or {}))
        if replacement is not None:
            rcf['replacement'] = replacement
        a = v3(years=2, repay_revolver=False, refinancing=dict(available=available),
               facilities=[term_loan(), rcf])
        return run(self, a)

    def test_open_market_alone_does_not_renew(self):
        res = self.case()
        self.assertTrue(fac(res, 'rcf', 1)['closed'])
        self.assertNotIn('rcf_r1', facility_ids(res, 2))
        self.assertEqual(res.rows[0]['undrawn_commitments'], 0.0)

    def test_explicit_renewal_terms_tracked(self):
        """Renewal: commitment 30, spread 3%, fee 0.4%, 2 years -> matures year 3.
        Year 2 fee = 30 x 0.4% = 0.12."""
        res = self.case(dict(renew=True, commitment=30.0, spread=0.03, commitment_fee=0.004,
                             term_years=2))
        new = fac(res, 'rcf_r1', 2)
        self.assertEqual((new['commitment'], new['cash_spread'], new['maturity_year']),
                         (30.0, 0.03, 3))
        self.assertAlmostEqual(new['commitment_fee'], 0.12)
        self.assertAlmostEqual(res.rows[0]['available_liquidity'], res.rows[0]['cash'] + 30.0)

    def test_renewal_needs_open_market(self):
        res = self.case(dict(renew=True), available=False)
        self.assertNotIn('rcf_r1', facility_ids(res, 2))

    def test_drawn_balance_refinanced_up_to_new_commitment(self):
        """Revolver drawn 20, renewed at 15: 15 rolls into 'rcf_r1', 5 from cash."""
        res = self.case(dict(renew=True, commitment=15.0), opening=20.0)
        r = res.rows[0]
        self.assertAlmostEqual(r['refinanced_principal'], 15.0)
        self.assertAlmostEqual(r['maturity_repaid_from_cash'], 5.0)
        new = fac(res, 'rcf_r1', 1)
        self.assertEqual((new['funding'], new['closing_principal'], new['commitment']),
                         (15.0, 15.0, 15.0))


class TestQ5ShortfallTreatment(unittest.TestCase):
    """Senior 'a' 100 (repayment 2, recovery 1) and junior 'b' 60 (repayment 3,
    recovery 2, our lender holds 100%) both mature in year 1. Interest 8;
    cash 20 + 30 - 8 = 42; excess 32. Capacity 3.0x x 30 = 90.
    Gap = 160 - 90 - 32 = 38 -> maturity default under both treatments.
    Recovery: EV = 3 x 30 = 90, no costs."""

    def case(self, treatment):
        a = v3(refinancing=dict(max_leverage=3.0), recovery=dict(multiple=3.0),
               facilities=[term_loan('a', 100.0, maturity_year=1, lender_share=0.0),
                           term_loan('b', 60.0, maturity_year=1, repayment_priority=3,
                                     recovery_priority=2, lender_share=1.0)])
        a['financing']['maturity_shortfall_treatment'] = treatment
        return run(self, a)

    def test_all_or_nothing_default(self):
        """Nothing booked. Value 90 + 32 cash = 122: a 100 (100%), b 22 (36.7%).
        Lender (b): claim 60, loss 38."""
        res = self.case('all_or_nothing')
        r = res.rows[0]
        self.assertEqual(r['status'], 'maturity_default')
        self.assertAlmostEqual(r['refinancing_gap'], 38.0)
        self.assertEqual((r['refinanced_principal'], r['maturity_repaid_from_cash']), (0.0, 0.0))
        self.assertEqual(facility_ids(res, 1), ['a', 'b'])
        self.assertAlmostEqual(r['distributable_value'], 122.0)
        self.assertAlmostEqual(fac(res, 'b')['recovery_value'], 22.0)
        self.assertAlmostEqual(r['lender_loss'], 38.0)

    def test_partial_closing(self):
        """Cash 32 repays 'a' first (repayment priority); replacement funding 90
        repays a's other 68 and 22 of b. 'a' is fully repaid and exits; b's
        remaining 38 is unpaid. New facilities a_r1 (68, senior) and b_r1 (22,
        junior). Value: EV 90 + 0 excess cash = 90: a_r1 68; the other 22 is
        shared pro rata by b (38) and b_r1 (22): 13.933 and 8.067."""
        res = self.case('partial_closing')
        r = res.rows[0]
        self.assertEqual(r['status'], 'maturity_default')
        self.assertAlmostEqual(r['refinancing_gap'], 38.0)
        self.assertAlmostEqual(r['maturity_repaid_from_cash'], 32.0)
        self.assertAlmostEqual(r['refinanced_principal'], 90.0)
        self.assertAlmostEqual(r['replacement_funding'], 90.0)
        self.assertAlmostEqual(r['maturity_unpaid'], 38.0)
        self.assertAlmostEqual(r['cash'], 10.0)
        self.assertAlmostEqual(r['debt'], 128.0)               # 160 - 32 cash
        a, b = fac(res, 'a'), fac(res, 'b')
        self.assertTrue(a['closed'])
        self.assertIsNone(a['exposure_at_default'])
        self.assertAlmostEqual(b['maturity_repaid_by_refinancing'], 22.0)
        self.assertAlmostEqual(b['exposure_at_default'], 38.0)
        self.assertAlmostEqual(fac(res, 'a_r1')['recovery_value'], 68.0)
        self.assertAlmostEqual(b['recovery_value'], 22 * 38 / 60)
        self.assertAlmostEqual(fac(res, 'b_r1')['recovery_value'], 22 * 22 / 60)
        self.assertAlmostEqual(r['distributable_value'], 90.0)
        # our lender: 22 received at closing; 38 claim recovers 13.93
        self.assertAlmostEqual(r['lender_principal_received'], 22.0)
        self.assertAlmostEqual(r['lender_loss'], 38 - 22 * 38 / 60)


class TestQ6PaymentAllocation(unittest.TestCase):
    def test_interest_before_scheduled_principal(self):
        """Senior (repayment 1, 10% amortisation) and junior (repayment 2), 100
        each at 5%. Cash 0, EBITDA 8: interest 5 senior + 3 junior; junior 2
        interest unpaid; senior amortisation 10 entirely unpaid."""
        a = v3(company=dict(opening_cash=0.0, minimum_cash=0.0), operating=dict(ebitda_margin=0.08),
               facilities=[term_loan('senior', repayment_priority=1, amortization_pct=0.10),
                           term_loan('junior', repayment_priority=2, recovery_priority=2)])
        res = run(self, a)
        r = res.rows[0]
        self.assertEqual(r['status'], 'payment_default')
        self.assertEqual(fac(res, 'senior')['unpaid_interest'], 0.0)
        self.assertAlmostEqual(fac(res, 'junior')['unpaid_interest'], 2.0)
        self.assertEqual(fac(res, 'senior')['amortization_paid'], 0.0)
        self.assertAlmostEqual(r['funding_gap'], 12.0)

    def test_operating_priority_separate_from_recovery_priority(self):
        """'x' is paid first while performing (repayment 1) but ranks second in a
        default (recovery 2); 'y' the reverse. EBITDA 6: x interest 5 paid, y 1
        paid, 4 unpaid. Recovery value 6 x 5 = 30 goes to y first."""
        a = v3(company=dict(opening_cash=0.0, minimum_cash=0.0), operating=dict(ebitda_margin=0.06),
               facilities=[term_loan('x', repayment_priority=1, recovery_priority=2),
                           term_loan('y', repayment_priority=2, recovery_priority=1)])
        res = run(self, a)
        x, y = fac(res, 'x'), fac(res, 'y')
        self.assertEqual(x['unpaid_interest'], 0.0)
        self.assertAlmostEqual(y['unpaid_interest'], 4.0)
        self.assertAlmostEqual(y['recovery_value'], 30.0)
        self.assertEqual(x['recovery_value'], 0.0)


if __name__ == '__main__':
    unittest.main()
