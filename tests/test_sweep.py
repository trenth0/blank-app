"""Cash sweep methods (decision D1) and revolver repayment."""
import unittest

from tests.helpers import fac, revolver, run, term_loan, v3


def sweep_case(method, years=2):
    """The project owner's example: cash 50, minimum 10, 50% sweep, annual
    excess cash flow of 10 (EBITDA 10, no interest, tax, capex or amortisation)."""
    return v3(years=years, sweep=(method, 0.5), reference_rate=0.0,
              company=dict(opening_cash=50.0, minimum_cash=10.0),
              operating=dict(ebitda_margin=0.10), facilities=[term_loan(principal=200.0)])


class TestSweepMethods(unittest.TestCase):
    def test_cash_balance_sweep(self):
        """Year 1: 60 cash -> sweep 50% x 50 = 25 -> cash 35.
        Year 2: 45 cash -> sweep 50% x 35 = 17.5 -> cash 27.5."""
        rows = run(self, sweep_case('cash_balance')).rows
        self.assertEqual([r['voluntary_prepayment'] for r in rows], [25.0, 17.5])
        self.assertEqual([r['cash'] for r in rows], [35.0, 27.5])
        self.assertEqual([r['mandatory_prepayment'] for r in rows], [0.0, 0.0])

    def test_excess_cash_flow_sweep(self):
        """50% x annual excess cash flow of 10 = 5 each year; cash builds 55, 60."""
        rows = run(self, sweep_case('excess_cash_flow')).rows
        self.assertEqual([r['excess_cash_flow'] for r in rows], [10.0, 10.0])
        self.assertEqual([r['mandatory_prepayment'] for r in rows], [5.0, 5.0])
        self.assertEqual([r['cash'] for r in rows], [55.0, 60.0])

    def test_no_sweep(self):
        rows = run(self, sweep_case('none')).rows
        self.assertEqual([r['debt_repayment'] for r in rows], [0.0, 0.0])
        self.assertEqual([r['cash'] for r in rows], [60.0, 70.0])

    def test_ecf_is_after_mandatory_debt_service(self):
        """EBITDA 30; interest 200 x 5% = 10; amortisation 2% = 4.
        ECF = 30 - 10 - 4 = 16; sweep 50% = 8; cash 20 + 16 - 8 = 28."""
        a = v3(sweep=('excess_cash_flow', 0.5),
               facilities=[term_loan(principal=200.0, amortization_pct=0.02)])
        r = run(self, a).rows[0]
        self.assertAlmostEqual(r['excess_cash_flow'], 16.0)
        self.assertAlmostEqual(r['mandatory_prepayment'], 8.0)
        self.assertAlmostEqual(r['cash'], 28.0)
        self.assertAlmostEqual(r['debt_repayment'], 12.0)  # 4 scheduled + 8 sweep

    def test_sweep_never_uses_borrowed_money_or_breaches_minimum(self):
        """Opening cash 0, minimum 30, ECF 25: cash 25 -> revolver draw 5 to reach 30.
        The sweep target is 12.5 but nothing above minimum cash -> sweep 0."""
        a = v3(sweep=('excess_cash_flow', 0.5), company=dict(opening_cash=0.0, minimum_cash=30.0),
               facilities=[term_loan(), revolver()])
        r = run(self, a).rows[0]
        self.assertAlmostEqual(r['revolver_draw'], 5.0)
        self.assertAlmostEqual(r['sweep_target'], 12.5)
        self.assertEqual(r['mandatory_prepayment'], 0.0)
        self.assertAlmostEqual(r['cash'], 30.0)

    def test_sweep_ineligible_facility_not_swept(self):
        a = v3(sweep=('cash_balance', 1.0), company=dict(opening_cash=50.0),
               facilities=[term_loan('senior', 20.0), term_loan('junior', 50.0,
                                                                  sweep_eligible=False)])
        res = run(self, a)
        self.assertAlmostEqual(fac(res, 'senior')['sweep_repayment'], 20.0)
        self.assertEqual(fac(res, 'junior')['sweep_repayment'], 0.0)

    def test_sweep_order_follows_repayment_priority(self):
        a = v3(sweep=('cash_balance', 1.0), company=dict(opening_cash=10.0),
               facilities=[term_loan('later', 50.0, repayment_priority=3),
                           term_loan('first', 20.0, repayment_priority=2)])
        res = run(self, a)
        # cash 10 + 30 - interest 3.5 = 36.5; excess 26.5: 20 to 'first', 6.5 to 'later'
        self.assertAlmostEqual(fac(res, 'first')['sweep_repayment'], 20.0)
        self.assertAlmostEqual(fac(res, 'later')['sweep_repayment'], 6.5)


class TestRevolverRepayment(unittest.TestCase):
    """Year 1 zero EBITDA -> revolver draw; year 2 EBITDA 30 -> revolver repaid
    from cash above minimum before any sweep."""

    def setup(self, repay_revolver):
        a = v3(years=2, sweep=('excess_cash_flow', 0.5), repay_revolver=repay_revolver,
               company=dict(opening_cash=10.0), operating=dict(ebitda_margin=[0.0, 0.30]),
               facilities=[term_loan(), revolver()])
        return run(self, a)

    def test_revolver_paid_down_first(self):
        res = self.setup(True)
        self.assertAlmostEqual(fac(res, 'rcf', 1)['draw'], 5.0)       # interest 5 drawn
        y2 = res.rows[1]
        # Y2: interest 5 + 0.25 = 5.25; cash 10 + 24.75 = 34.75; excess 24.75;
        # revolver paydown 5; ECF sweep 50% x 24.75 = 12.375 (<= remaining 19.75)
        self.assertAlmostEqual(y2['revolver_paydown'], 5.0)
        self.assertAlmostEqual(y2['mandatory_prepayment'], 12.375)
        self.assertAlmostEqual(y2['cash'], 34.75 - 5 - 12.375)
        self.assertEqual(fac(res, 'rcf', 2)['closing_principal'], 0.0)

    def test_without_paydown_revolver_only_swept(self):
        res = self.setup(False)
        self.assertEqual(res.rows[1]['revolver_paydown'], 0.0)
        self.assertAlmostEqual(fac(res, 'rcf', 2)['sweep_repayment'], 5.0)  # priority 1
        self.assertAlmostEqual(fac(res, 'tl', 2)['sweep_repayment'], 12.375 - 5.0)


if __name__ == '__main__':
    unittest.main()
