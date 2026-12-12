"""Shared test inputs.

* simple() - a small V0.2-format borrower (used to prove V0.2 compatibility).
* v3()     - a small V0.3-format borrower with round numbers for hand
             calculations: revenue 100, EBITDA margin 30%, no capex, no
             working capital, no tax, reference rate 5%, cash 20, minimum 10.
* term_loan() / revolver() - facility dictionaries with simple defaults.
* run()    - runs a scenario AND asserts that cash and debt reconcile, so
             every test also checks reconciliation across all periods.
"""
import copy
import json
from pathlib import Path

from credit_engine import check_result, forecast

REPO_ROOT = Path(__file__).resolve().parent.parent
SHIPPED_ASSUMPTIONS = REPO_ROOT / 'assumptions.json'
V02_ASSUMPTIONS = REPO_ROOT / 'examples' / 'v0_2_assumptions.json'
UNITRANCHE = REPO_ROOT / 'examples' / 'financing_unitranche.json'

SIMPLE_V02 = {
    'borrower': 'Test Co. (synthetic)',
    'opening_revenue': 100.0, 'opening_debt': 200.0, 'opening_cash': 10.0,
    'minimum_cash': 5.0, 'revolver_limit': 20.0, 'spread': 0.05, 'capex_pct': 0.03,
    'working_capital_pct_incremental_revenue': 0.05, 'cash_tax_rate': 0.25,
    'da_pct': 0.03, 'cash_sweep_pct': 0.5, 'recovery_ev_haircut': 0.05, 'years': 1,
    'scenarios': {'test': {'growth': 0.10, 'margin': 0.30, 'sofr': 0.04,
                           'refinance_leverage': 6.0, 'recovery_multiple': 6.0}},
}


def simple(scenario_overrides=None, **overrides):
    """V0.2-format (assumptions, scenario name)."""
    a = copy.deepcopy(SIMPLE_V02)
    a.update(overrides)
    a['scenarios']['test'].update(scenario_overrides or {})
    return a, 'test'


def term_loan(fid='tl', principal=100.0, spread=0.0, **kw):
    f = dict(id=fid, type='term_loan', opening_principal=principal, cash_spread=spread,
             maturity_year=10, repayment_priority=2, recovery_priority=1, lender_share=1.0)
    f.update(kw)
    return f


def revolver(fid='rcf', commitment=20.0, spread=0.0, **kw):
    f = dict(id=fid, type='revolver', opening_principal=0.0, commitment=commitment,
             cash_spread=spread, maturity_year=10, repayment_priority=1, recovery_priority=1,
             lender_share=1.0)
    f.update(kw)
    return f


def v3(years=1, facilities=None, sweep=('none', 0.0), repay_revolver=True, company=None,
       operating=None, reference_rate=0.05, refinancing=None, recovery=None):
    """V0.3-format assumptions with a single scenario called 'test'."""
    op = dict(revenue_growth=0.0, ebitda_margin=0.30, maintenance_capex_pct=0.0,
              growth_capex_pct=0.0, working_capital_pct_incremental_revenue=0.0,
              cash_tax_rate=0.0, tax_da_pct=0.0)
    op.update(operating or {})
    refi = dict(max_leverage=5.0, min_interest_coverage=0.0, spread=0.05, term_years=5,
                available=True)
    refi.update(refinancing or {})
    rec = dict(method='default_year_ebitda', multiple=5.0, restructuring_cost_pct=0.0,
               priority_claims=0.0)
    rec.update(recovery or {})
    comp = dict(opening_revenue=100.0, opening_cash=20.0, minimum_cash=10.0)
    comp.update(company or {})
    return {
        'schema_version': '0.3', 'borrower': 'Test Co. (synthetic)', 'forecast_years': years,
        'company': comp,
        'financing': {'cash_sweep': {'method': sweep[0], 'pct': sweep[1]},
                      'repay_revolver_from_excess_cash': repay_revolver,
                      'facilities': facilities if facilities is not None else [term_loan()]},
        'scenarios': {'test': {'operating': op,
                               'market': {'reference_rate': reference_rate, 'refinancing': refi},
                               'recovery': rec}},
    }


def run(test, a, name='test', financing=None):
    """Run a scenario and assert it reconciles. Returns ModelResult."""
    result = forecast(a, name, financing=financing)
    test.assertEqual(check_result(a, result, financing=financing), [])
    return result


def fac(result, fid, year=None):
    """Facility row for `fid` in `year` (default: last modeled year)."""
    year = year or result.rows[-1]['year']
    return next(f for f in result.facility_rows if f['facility_id'] == fid and f['year'] == year)


def load(path):
    return json.loads(Path(path).read_text())
