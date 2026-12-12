"""Input validation for assumptions.json.

Validation rejects inputs that are invalid or economically impossible (for
example a negative debt balance, a tax rate above 100% or revenue falling by
more than 100%). It deliberately does NOT reject inputs that are unusual but
possible (negative EBITDA margins, negative working-capital intensity, cash
starting below the minimum); those produce warnings instead.

All errors are collected and reported together so an analyst can fix a file
in one pass.
"""
import math
import re

# Top-level inputs: name -> (lower bound, lower inclusive, upper bound, upper inclusive)
# None means unbounded on that side. All are decimals or USD millions.
COMPANY_FIELDS = {
    'opening_revenue': (0.0, False, None, False),   # > 0
    'opening_debt': (0.0, True, None, False),       # term loan principal, >= 0
    'opening_cash': (0.0, True, None, False),
    'minimum_cash': (0.0, True, None, False),
    'revolver_limit': (0.0, True, None, False),
    'spread': (0.0, True, 1.0, False),              # 0% <= spread < 100%
    'capex_pct': (0.0, True, 1.0, True),
    'working_capital_pct_incremental_revenue': (-1.0, True, 1.0, True),
    'cash_tax_rate': (0.0, True, 1.0, True),
    'da_pct': (0.0, True, 1.0, True),
    'cash_sweep_pct': (0.0, True, 1.0, True),
    'recovery_ev_haircut': (0.0, True, 1.0, True),
}

SCENARIO_FIELDS = {
    'growth': (-1.0, False, None, False),           # revenue cannot fall more than 100%
    'margin': (None, False, 1.0, True),             # EBITDA cannot exceed revenue
    'sofr': (-1.0, False, 1.0, False),              # negative allowed; model floors at 0%
    'refinance_leverage': (0.0, True, None, False),
    'recovery_multiple': (0.0, True, None, False),
}

OTHER_TOP_LEVEL = {'borrower', 'scenarios', 'years'}
MAX_YEARS = 50
SCENARIO_NAME = re.compile(r'^[A-Za-z0-9_-]+$')  # used as an output file name


class AssumptionError(ValueError):
    """Raised when assumptions are invalid. `.errors` lists every problem."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__('Invalid assumptions:\n  - ' + '\n  - '.join(self.errors))


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _check_number(label, value, bounds, errors):
    if not _is_number(value):
        errors.append(f'{label} must be a number, got {value!r}')
        return
    if not math.isfinite(value):
        errors.append(f'{label} must be finite, got {value!r}')
        return
    low, low_inc, high, high_inc = bounds
    if low is not None and (value < low or (value == low and not low_inc)):
        errors.append(f'{label} must be {">=" if low_inc else ">"} {low}, got {value}')
    if high is not None and (value > high or (value == high and not high_inc)):
        errors.append(f'{label} must be {"<=" if high_inc else "<"} {high}, got {value}')


def _check_keys(label, data, required, errors, optional=()):
    missing = sorted(set(required) - set(data))
    unknown = sorted(set(data) - set(required) - set(optional))
    for key in missing:
        errors.append(f'{label}missing required input "{key}"')
    for key in unknown:
        errors.append(f'{label}unknown input "{key}" (check spelling)')


def validate_assumptions(a):
    """Raise AssumptionError if `a` is not a valid assumptions dictionary."""
    if not isinstance(a, dict):
        raise AssumptionError(['assumptions must be a JSON object'])
    errors = []
    _check_keys('', a, set(COMPANY_FIELDS) | {'scenarios', 'years'}, errors,
                optional={'borrower'})

    for key, bounds in COMPANY_FIELDS.items():
        if key in a:
            _check_number(key, a[key], bounds, errors)

    if 'borrower' in a and not isinstance(a['borrower'], str):
        errors.append('borrower must be text')

    years = a.get('years')
    if 'years' in a and (not isinstance(years, int) or isinstance(years, bool)
                         or not 1 <= years <= MAX_YEARS):
        errors.append(f'years must be a whole number from 1 to {MAX_YEARS}, got {years!r}')

    scenarios = a.get('scenarios')
    if 'scenarios' in a:
        if not isinstance(scenarios, dict) or not scenarios:
            errors.append('scenarios must be a non-empty object of named scenarios')
        else:
            for name, s in scenarios.items():
                if not SCENARIO_NAME.match(name):
                    errors.append(f'scenario name {name!r} may only use letters, digits, "_" and "-"')
                if not isinstance(s, dict):
                    errors.append(f'scenario {name!r} must be an object')
                    continue
                _check_keys(f'scenario {name!r}: ', s, SCENARIO_FIELDS, errors)
                for key, bounds in SCENARIO_FIELDS.items():
                    if key in s:
                        _check_number(f'scenario {name!r} {key}', s[key], bounds, errors)

    if errors:
        raise AssumptionError(errors)


def assumption_warnings(a):
    """Return messages for inputs that are valid but worth an analyst's attention.

    Call only after validate_assumptions has passed.
    """
    warnings = []
    if a['opening_cash'] < a['minimum_cash']:
        warnings.append('opening_cash is below minimum_cash; the revolver will be drawn in year 1 if available')
    for name, s in a['scenarios'].items():
        if s['sofr'] < 0:
            warnings.append(f'scenario {name!r}: negative SOFR is floored at 0% in interest calculations')
        if s['margin'] <= 0:
            warnings.append(f'scenario {name!r}: EBITDA margin is zero or negative; '
                            'enterprise value and refinancing capacity will be zero')
    return warnings
