"""Layer A: year-by-year analyst operating forecasts."""
import unittest

from credit_engine import build_operating_path, prepare_assumptions
from tests.helpers import run, term_loan, v3


class TestYearByYearForecast(unittest.TestCase):
    def test_yearly_values(self):
        """Revenue 100 -> 110 -> 104.5 -> 114.95; margins 30%, 20%, 25%."""
        a = v3(years=3, operating=dict(revenue_growth=[0.10, -0.05, 0.10],
                                       ebitda_margin=[0.30, 0.20, 0.25]))
        rows = run(self, a).rows
        for row, rev, ebitda in zip(rows, (110, 104.5, 114.95), (33, 20.9, 28.7375)):
            self.assertAlmostEqual(row['revenue'], rev)
            self.assertAlmostEqual(row['ebitda'], ebitda)

    def test_constant_equals_repeated_list(self):
        const = v3(years=3, operating=dict(revenue_growth=0.05))
        listed = v3(years=3, operating=dict(revenue_growth=[0.05, 0.05, 0.05]))
        p1 = build_operating_path(prepare_assumptions(const), const['scenarios']['test'])
        p2 = build_operating_path(prepare_assumptions(listed), listed['scenarios']['test'])
        self.assertEqual(p1, p2)

    def test_capex_split_and_discretionary_reduction(self):
        """Revenue 100: maintenance 3; planned growth capex 4, 50% deferred -> 2.
        CFADS = 30 - 3 - 2 = 25. Maintenance capex is never reduced."""
        a = v3(operating=dict(maintenance_capex_pct=0.03, growth_capex_pct=0.04,
                              growth_capex_reduction_pct=0.5))
        r = run(self, a).rows[0]
        self.assertAlmostEqual(r['maintenance_capex'], 3.0)
        self.assertAlmostEqual(r['growth_capex_planned'], 4.0)
        self.assertAlmostEqual(r['growth_capex'], 2.0)
        self.assertAlmostEqual(r['capex'], 5.0)
        self.assertAlmostEqual(r['cfads'], 25.0)

    def test_no_automatic_capex_cut_to_avoid_default(self):
        """A borrower short of cash still spends its planned capex: the model
        records a payment default rather than cutting spending by itself."""
        a = v3(company=dict(opening_cash=0.0, minimum_cash=0.0),
               operating=dict(growth_capex_pct=0.30),
               facilities=[term_loan()])
        r = run(self, a).rows[0]
        self.assertAlmostEqual(r['growth_capex'], 30.0)
        self.assertEqual(r['status'], 'payment_default')

    def test_other_costs_taxes_and_working_capital(self):
        """Revenue 110 (growth 10%): EBITDA 33; other costs 2; tax D&A 2.2;
        interest 100 x 5% = 5; taxable = 33 - 2 - 2.2 - 5 = 23.8; tax 25% = 5.95;
        working capital = 10 x 10% = 1; CFADS = 33 - 2 - 5.95 - 1 = 24.05."""
        a = v3(operating=dict(revenue_growth=0.10, other_operating_cash_costs=2.0,
                              tax_da_pct=0.02, cash_tax_rate=0.25,
                              working_capital_pct_incremental_revenue=0.10))
        r = run(self, a).rows[0]
        self.assertAlmostEqual(r['taxable_income'], 23.8)
        self.assertAlmostEqual(r['cash_taxes'], 5.95)
        self.assertAlmostEqual(r['working_capital'], 1.0)
        self.assertAlmostEqual(r['cfads'], 24.05)

    def test_reference_rate_path_is_separate_market_input(self):
        a = v3(years=2, reference_rate=[0.05, 0.08])
        rows = run(self, a).rows
        self.assertAlmostEqual(rows[0]['cash_interest'], 5.0)
        self.assertAlmostEqual(rows[1]['cash_interest'], 8.0)
        self.assertEqual(rows[0]['ebitda'], rows[1]['ebitda'])


if __name__ == '__main__':
    unittest.main()
