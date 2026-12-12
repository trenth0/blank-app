"""V0.3 input validation: impossible inputs rejected, unusual ones warned."""
import math
import unittest

from credit_engine import (AssumptionError, assumption_warnings, load_assumptions,
                           validate_assumptions)
from tests.helpers import SHIPPED_ASSUMPTIONS, load, revolver, term_loan, v3


class TestValidation(unittest.TestCase):
    def assertRejected(self, a, *fragments):
        with self.assertRaises(AssumptionError) as ctx:
            validate_assumptions(a)
        text = str(ctx.exception)
        for fragment in fragments:
            self.assertIn(fragment, text)

    def test_valid_files(self):
        validate_assumptions(load(SHIPPED_ASSUMPTIONS))
        validate_assumptions(v3())

    def test_company_and_top_level(self):
        a = v3(); a['company']['opening_cash'] = -1
        self.assertRejected(a, 'opening_cash')
        a = v3(); a['forecast_years'] = 0
        self.assertRejected(a, 'forecast_years')
        a = v3(); a['schema_version'] = '9'
        self.assertRejected(a, 'schema_version')
        a = v3(); del a['company']['minimum_cash']; a['company']['minimum_csh'] = 1
        self.assertRejected(a, 'missing required input "minimum_cash"',
                            'unknown input "minimum_csh"')

    def test_operating_inputs(self):
        self.assertRejected(v3(operating=dict(revenue_growth=-1.0)), 'revenue_growth')
        self.assertRejected(v3(operating=dict(ebitda_margin=1.2)), 'ebitda_margin')
        self.assertRejected(v3(operating=dict(cash_tax_rate=1.5)), 'cash_tax_rate')
        self.assertRejected(v3(operating=dict(growth_capex_reduction_pct=1.1)), 'reduction')
        self.assertRejected(v3(operating=dict(other_operating_cash_costs=-2)), 'other_operating')
        self.assertRejected(v3(years=3, operating=dict(revenue_growth=[0.1, 0.1])),
                            'has 2 yearly values; forecast_years is 3')
        self.assertRejected(v3(years=2, operating=dict(ebitda_margin=[0.3, math.nan])),
                            'year 2 must be finite')
        self.assertRejected(v3(operating=dict(revenue_growth='5%')), 'must be a number')

    def test_market_and_recovery(self):
        self.assertRejected(v3(refinancing=dict(min_interest_coverage=-1)), 'min_interest_coverage')
        self.assertRejected(v3(refinancing=dict(term_years=0)), 'term_years')
        self.assertRejected(v3(refinancing=dict(available='yes')), 'true or false')
        self.assertRejected(v3(recovery=dict(method='liquidation')), 'method must be one of')
        self.assertRejected(v3(recovery=dict(method='normalized_ebitda')),
                            'normalized_ebitda is required')
        self.assertRejected(v3(recovery=dict(restructuring_cost_pct=1.5)), 'restructuring')

    def test_facilities(self):
        self.assertRejected(v3(facilities=[term_loan(principal=-1)]), 'opening_principal')
        self.assertRejected(v3(facilities=[term_loan(lender_share=1.5)]), 'lender_share')
        self.assertRejected(v3(facilities=[term_loan(maturity_year=0)]), 'maturity_year')
        self.assertRejected(v3(facilities=[term_loan(type='bond')]), 'type must be one of')
        self.assertRejected(v3(facilities=[term_loan(), term_loan()]), 'duplicate facility id')
        self.assertRejected(v3(facilities=[term_loan(fid='../x')]), 'id may only use')
        self.assertRejected(v3(facilities=[term_loan(commitment_fee=0.01)]), 'revolvers only')
        self.assertRejected(v3(facilities=[term_loan(pik_rate=-0.01)]), 'pik_rate')
        self.assertRejected(v3(facilities=[]), 'at least one facility')
        bad = revolver(); del bad['commitment']
        self.assertRejected(v3(facilities=[bad]), 'revolvers need a commitment')
        self.assertRejected(v3(facilities=[revolver(commitment=10, opening_principal=15)]),
                            'exceeds commitment')
        self.assertRejected(v3(facilities=[revolver(amortization_pct=0.05)]), 'do not amortise')
        self.assertRejected(v3(sweep=('weekly', 0.5)), 'method must be one of')
        self.assertRejected(v3(sweep=('excess_cash_flow', 1.5)), 'pct')

    def test_maturity_and_replacement_inputs(self):
        a = v3(); a['financing']['maturity_funding'] = {'method': 'equity_first'}
        self.assertRejected(a, 'method must be one of')
        a = v3(); a['financing']['maturity_funding'] = {'method': 'specified_cash',
                                                        'cash_contribution': -5}
        self.assertRejected(a, 'cash_contribution')
        a = v3(); a['financing']['maturity_shortfall_treatment'] = 'some'
        self.assertRejected(a, 'maturity_shortfall_treatment')
        self.assertRejected(v3(facilities=[term_loan(replacement=dict(renew=True))]),
                            'applies to revolvers only')
        self.assertRejected(v3(facilities=[term_loan(replacement=dict(lender_share=1.5))]),
                            'lender_share')
        self.assertRejected(v3(facilities=[revolver(replacement=dict(renew='yes'))]),
                            'true or false')
        self.assertRejected(v3(facilities=[revolver(replacement=dict(term_years=0))]),
                            'term_years')
        validate_assumptions(v3(facilities=[revolver(replacement=dict(
            renew=True, commitment=30, spread=0.03, commitment_fee=0.004, term_years=3,
            lender_share=0.2))]))

    def test_all_errors_reported_together(self):
        a = v3(operating=dict(cash_tax_rate=2), facilities=[term_loan(principal=-5)])
        with self.assertRaises(AssumptionError) as ctx:
            validate_assumptions(a)
        self.assertGreaterEqual(len(ctx.exception.errors), 2)

    def test_warnings(self):
        a = v3(years=3, company=dict(opening_cash=5.0), operating=dict(ebitda_margin=[0.3, -0.1, 0.2]),
               reference_rate=-0.005, refinancing=dict(available=False),
               facilities=[term_loan(maturity_year=8)])
        validate_assumptions(a)
        text = ' '.join(assumption_warnings(a))
        for fragment in ('below minimum_cash', 'after the 3-year forecast', 'zero or negative',
                         'negative reference rate', 'market assumed closed'):
            self.assertIn(fragment, text)

    def test_shipped_file_loads(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        self.assertEqual(a['forecast_years'], 7)


if __name__ == '__main__':
    unittest.main()
