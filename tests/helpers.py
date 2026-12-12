"""Shared test inputs.

`simple()` is a small synthetic borrower whose one-year results are worked
out by hand in test_waterfall.TestHandCalculatedYear.
"""
import copy
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
SHIPPED_ASSUMPTIONS = REPO_ROOT / 'assumptions.json'

SIMPLE = {
    'borrower': 'Test Co. (synthetic)',
    'opening_revenue': 100.0,
    'opening_debt': 200.0,
    'opening_cash': 10.0,
    'minimum_cash': 5.0,
    'revolver_limit': 20.0,
    'spread': 0.05,
    'capex_pct': 0.03,
    'working_capital_pct_incremental_revenue': 0.05,
    'cash_tax_rate': 0.25,
    'da_pct': 0.03,
    'cash_sweep_pct': 0.5,
    'recovery_ev_haircut': 0.05,
    'years': 1,
    'scenarios': {
        'test': {'growth': 0.10, 'margin': 0.30, 'sofr': 0.04,
                 'refinance_leverage': 6.0, 'recovery_multiple': 6.0},
    },
}


def simple(scenario_overrides=None, **overrides):
    """Return (assumptions, scenario) with optional overrides."""
    a = copy.deepcopy(SIMPLE)
    a.update(overrides)
    a['scenarios']['test'].update(scenario_overrides or {})
    return a, a['scenarios']['test']


def shipped():
    return json.loads(SHIPPED_ASSUMPTIONS.read_text())
