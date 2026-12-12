"""Input validation: impossible inputs are rejected, unusual ones only warned."""
import math
import unittest

from credit_engine import (AssumptionError, assumption_warnings, forecast,
                           validate_assumptions)
from tests.helpers import shipped, simple


class TestValidation(unittest.TestCase):
    def assertRejected(self, fragment, scenario_overrides=None, **overrides):
        a, _ = simple(scenario_overrides, **overrides)
        with self.assertRaises(AssumptionError) as ctx:
            validate_assumptions(a)
        self.assertTrue(any(fragment in e for e in ctx.exception.errors),
                        f'{fragment!r} not in {ctx.exception.errors}')

    def test_shipped_and_simple_assumptions_are_valid(self):
        validate_assumptions(shipped())
        validate_assumptions(simple()[0])

    def test_impossible_company_inputs(self):
        self.assertRejected('opening_debt', opening_debt=-1)
        self.assertRejected('opening_cash', opening_cash=-0.01)
        self.assertRejected('minimum_cash', minimum_cash=-5)
        self.assertRejected('revolver_limit', revolver_limit=-10)
        self.assertRejected('opening_revenue', opening_revenue=0)
        self.assertRejected('cash_tax_rate', cash_tax_rate=1.5)
        self.assertRejected('cash_tax_rate', cash_tax_rate=-0.1)
        self.assertRejected('cash_sweep_pct', cash_sweep_pct=1.2)
        self.assertRejected('spread', spread=-0.01)
        self.assertRejected('capex_pct', capex_pct=-0.01)
        self.assertRejected('recovery_ev_haircut', recovery_ev_haircut=1.1)

    def test_impossible_scenario_inputs(self):
        self.assertRejected('growth', {'growth': -1.0})
        self.assertRejected('growth', {'growth': -1.5})
        self.assertRejected('margin', {'margin': 1.2})
        self.assertRejected('refinance_leverage', {'refinance_leverage': -1})
        self.assertRejected('recovery_multiple', {'recovery_multiple': -2})

    def test_types_and_non_finite_numbers(self):
        self.assertRejected('must be a number', opening_debt='250')
        self.assertRejected('must be a number', opening_debt=True)
        self.assertRejected('finite', opening_debt=math.inf)
        self.assertRejected('finite', {'sofr': math.nan})
        self.assertRejected('years', years=0)
        self.assertRejected('years', years=2.5)
        self.assertRejected('years', years=51)

    def test_missing_and_misspelled_keys(self):
        a, _ = simple()
        del a['spread']
        a['spred'] = 0.05
        with self.assertRaises(AssumptionError) as ctx:
            validate_assumptions(a)
        text = str(ctx.exception)
        self.assertIn('missing required input "spread"', text)
        self.assertIn('unknown input "spred"', text)

    def test_scenarios(self):
        a, _ = simple()
        a['scenarios'] = {}
        self.assertRaises(AssumptionError, validate_assumptions, a)
        a, _ = simple()
        a['scenarios']['../evil'] = dict(a['scenarios']['test'])
        self.assertRaises(AssumptionError, validate_assumptions, a)
        a, _ = simple()
        del a['scenarios']['test']['sofr']
        self.assertRaises(AssumptionError, validate_assumptions, a)

    def test_all_errors_reported_together(self):
        a, _ = simple(opening_debt=-1, cash_tax_rate=2)
        with self.assertRaises(AssumptionError) as ctx:
            validate_assumptions(a)
        self.assertGreaterEqual(len(ctx.exception.errors), 2)

    def test_forecast_validates(self):
        a, s = simple(cash_tax_rate=1.5)
        self.assertRaises(AssumptionError, forecast, a, s)

    def test_unusual_but_possible_inputs_allowed_with_warnings(self):
        a, _ = simple({'margin': -0.2, 'sofr': -0.005},
                      opening_cash=1.0, working_capital_pct_incremental_revenue=-0.1)
        validate_assumptions(a)
        warnings = ' '.join(assumption_warnings(a))
        self.assertIn('below minimum_cash', warnings)
        self.assertIn('negative SOFR', warnings)
        self.assertIn('zero or negative', warnings)
        self.assertEqual(assumption_warnings(shipped()), [])


if __name__ == '__main__':
    unittest.main()
