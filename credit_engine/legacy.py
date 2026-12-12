"""Backward compatibility with V0.2 assumption files.

A V0.2 file (flat inputs, constant scenarios, no "schema_version") is
validated with the V0.2 rules and converted to the V0.3 structure so that it
reproduces V0.2 results exactly:

* one bullet term loan and one revolver, both with the V0.2 spread, a 0% floor,
  maturity in the last forecast year, equal recovery ranking, 100% lender share;
* the revolver may be renewed at maturity (V0.2 let any maturing debt be
  refinanced); replacement financing has 0% lender share (V0.2 did not model
  anything after maturity, so V0.2 outputs are unaffected);
* the V0.2 cash-balance sweep, applied to the revolver first, with no separate
  revolver paydown;
* all capex treated as maintenance capex; no other operating cash costs;
* refinancing constrained by leverage only (no coverage test), market open;
* recovery on default-year EBITDA with the V0.2 haircut as restructuring cost.
"""
import math

from .validation import AssumptionError

FLAT_FIELDS = {
    'opening_revenue': (0.0, False, None, False), 'opening_debt': (0.0, True, None, False),
    'opening_cash': (0.0, True, None, False), 'minimum_cash': (0.0, True, None, False),
    'revolver_limit': (0.0, True, None, False), 'spread': (0.0, True, 1.0, False),
    'capex_pct': (0.0, True, 1.0, True),
    'working_capital_pct_incremental_revenue': (-1.0, True, 1.0, True),
    'cash_tax_rate': (0.0, True, 1.0, True), 'da_pct': (0.0, True, 1.0, True),
    'cash_sweep_pct': (0.0, True, 1.0, True), 'recovery_ev_haircut': (0.0, True, 1.0, True),
}
SCENARIO_FIELDS = {
    'growth': (-1.0, False, None, False), 'margin': (None, False, 1.0, True),
    'sofr': (-1.0, False, 1.0, False), 'refinance_leverage': (0.0, True, None, False),
    'recovery_multiple': (0.0, True, None, False),
}


def is_legacy(a):
    return isinstance(a, dict) and 'schema_version' not in a and 'years' in a


def _check(label, v, bounds, errors):
    if not isinstance(v, (int, float)) or isinstance(v, bool):
        errors.append(f'{label} must be a number, got {v!r}')
    elif not math.isfinite(v):
        errors.append(f'{label} must be finite, got {v!r}')
    else:
        lo, lo_inc, hi, hi_inc = bounds
        if lo is not None and (v < lo or (v == lo and not lo_inc)):
            errors.append(f'{label} must be {">=" if lo_inc else ">"} {lo}, got {v}')
        if hi is not None and (v > hi or (v == hi and not hi_inc)):
            errors.append(f'{label} must be {"<=" if hi_inc else "<"} {hi}, got {v}')


def _keys(label, data, required, errors, optional=()):
    for k in sorted(set(required) - set(data)):
        errors.append(f'{label}missing required input "{k}"')
    for k in sorted(set(data) - set(required) - set(optional)):
        errors.append(f'{label}unknown input "{k}" (check spelling)')


def validate_legacy(a):
    errors = []
    _keys('', a, set(FLAT_FIELDS) | {'scenarios', 'years'}, errors, optional={'borrower'})
    for k, b in FLAT_FIELDS.items():
        if k in a:
            _check(k, a[k], b, errors)
    years = a.get('years')
    if not isinstance(years, int) or isinstance(years, bool) or not 1 <= years <= 50:
        errors.append(f'years must be a whole number from 1 to 50, got {years!r}')
    scenarios = a.get('scenarios')
    if not isinstance(scenarios, dict) or not scenarios:
        errors.append('scenarios must be a non-empty object of named scenarios')
    else:
        for name, s in scenarios.items():
            if not isinstance(s, dict):
                errors.append(f'scenario {name!r} must be an object')
                continue
            _keys(f'scenario {name!r}: ', s, SCENARIO_FIELDS, errors)
            for k, b in SCENARIO_FIELDS.items():
                if k in s:
                    _check(f'scenario {name!r} {k}', s[k], b, errors)
    if errors:
        raise AssumptionError(errors)


def upgrade_v02(a):
    """Validate a V0.2 assumptions dict and return the equivalent V0.3 dict."""
    validate_legacy(a)
    years = a['years']
    return {
        'schema_version': '0.3',
        'borrower': a.get('borrower', ''),
        'forecast_years': years,
        'company': {'opening_revenue': a['opening_revenue'], 'opening_cash': a['opening_cash'],
                    'minimum_cash': a['minimum_cash']},
        'financing': {
            'cash_sweep': {'method': 'cash_balance', 'pct': a['cash_sweep_pct']},
            'repay_revolver_from_excess_cash': False,
            'facilities': [
                {'id': 'revolver', 'type': 'revolver', 'opening_principal': 0.0,
                 'commitment': a['revolver_limit'], 'cash_spread': a['spread'],
                 'maturity_year': years, 'repayment_priority': 1, 'recovery_priority': 1,
                 'lender_share': 1.0, 'replacement': {'renew': True}},
                {'id': 'term_loan', 'type': 'term_loan', 'opening_principal': a['opening_debt'],
                 'cash_spread': a['spread'], 'maturity_year': years, 'repayment_priority': 2,
                 'recovery_priority': 1, 'lender_share': 1.0},
            ],
        },
        'scenarios': {
            name: {
                'operating': {
                    'revenue_growth': s['growth'], 'ebitda_margin': s['margin'],
                    'maintenance_capex_pct': a['capex_pct'], 'growth_capex_pct': 0.0,
                    'working_capital_pct_incremental_revenue':
                        a['working_capital_pct_incremental_revenue'],
                    'cash_tax_rate': a['cash_tax_rate'], 'tax_da_pct': a['da_pct']},
                'market': {
                    'reference_rate': s['sofr'],
                    'refinancing': {'max_leverage': s['refinance_leverage'],
                                    'min_interest_coverage': 0.0, 'spread': a['spread'],
                                    'term_years': 5, 'available': True}},
                'recovery': {'method': 'default_year_ebitda', 'multiple': s['recovery_multiple'],
                             'restructuring_cost_pct': a['recovery_ev_haircut'],
                             'priority_claims': 0.0},
            } for name, s in a['scenarios'].items()
        },
    }
