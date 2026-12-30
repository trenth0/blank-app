"""Validation of V0.3 assumption files.

Rejects invalid or economically impossible inputs (negative balances, tax
rates above 100%, revenue falling more than 100%, a revolver drawn above its
commitment...). Unusual but possible inputs (negative margins, negative
working capital intensity, cash below minimum) only produce warnings.
Every problem is reported at once.

Each rule is (kind, low, low_inclusive, high, high_inclusive, required, default):
    kind: 'num' number; 'num_or_years' number or one number per forecast year;
          'int' whole number; 'bool'; 'str'; one of a tuple of allowed strings.
"""
import math
import re

from .inputs import (FUND_CASH_FIRST, FUND_REFINANCING_FIRST, FUND_SPECIFIED_CASH,
                     RECOVERY_DEFAULT_YEAR_EBITDA, RECOVERY_NORMALIZED_EBITDA, REVOLVER,
                     SHORTFALL_ALL_OR_NOTHING, SHORTFALL_PARTIAL_CLOSING, SWEEP_CASH_BALANCE,
                     SWEEP_EXCESS_CASH_FLOW, SWEEP_NONE, TERM_LOAN)
from .remedies import problems as remedy_problems

SCHEMA_VERSION = '0.3'
MAX_YEARS = 50
NAME = re.compile(r'^[A-Za-z0-9_-]+$')  # scenario names and facility ids become file names

R = lambda kind, lo=None, lo_inc=True, hi=None, hi_inc=True, required=True, default=None: (  # noqa: E731
    kind, lo, lo_inc, hi, hi_inc, required, default)

TOP = {
    'schema_version': R('str'),
    'borrower': R('str', required=False),
    'forecast_years': R('int', 1, True, MAX_YEARS),
    'company': R('dict'), 'financing': R('dict'), 'scenarios': R('dict'),
}
COMPANY = {
    'opening_revenue': R('num', 0, False),
    'opening_cash': R('num', 0),
    'minimum_cash': R('num', 0),
    'tax_loss_carryforward': R('dict', required=False),   # F1, credit_engine/taxes.py
}
TAX_LOSS_MODES = ('legacy_none', 'carryforward')
TAX_LOSS = {
    'mode': R(TAX_LOSS_MODES),
    'opening_balance': R('num', 0, required=False),
    'utilization_cap_pct': R('num', 0, False, 1, True, required=False),
    'expiry_years': R('any', required=False),          # null or whole number >= 1
    'opening_vintages': R('list', required=False),
    'utilization_order': R(('oldest_first',), required=False),
}
VINTAGE = {
    'generated_year': R('int', -100, True, 0, True),
    'amount': R('num', 0),
}
CASH_SWEEP = {
    'method': R((SWEEP_EXCESS_CASH_FLOW, SWEEP_CASH_BALANCE, SWEEP_NONE)),
    'pct': R('num', 0, True, 1, True, required=False, default=0.0),
}
MATURITY_FUNDING = {
    'method': R((FUND_REFINANCING_FIRST, FUND_CASH_FIRST, FUND_SPECIFIED_CASH)),
    'cash_contribution': R('num_or_years', 0, required=False, default=0.0),
}
FINANCING = {
    'cash_sweep': R('dict'),
    'repay_revolver_from_excess_cash': R('bool', required=False, default=True),
    'maturity_funding': R('dict', required=False),
    'maturity_shortfall_treatment': R((SHORTFALL_ALL_OR_NOTHING, SHORTFALL_PARTIAL_CLOSING),
                                      required=False, default=SHORTFALL_ALL_OR_NOTHING),
    'closing_costs_paid_from': R(('opening_cash', 'sources_and_uses'), required=False,
                                 default='opening_cash'),
    'default_remedies': R('dict', required=False),              # RMD-1, remedies.py
    'facilities': R('list'),
}
REPLACEMENT = {
    'lender_share': R('num', 0, True, 1, True, required=False, default=0.0),
    'renew': R('bool', required=False, default=False),                # revolvers only
    'commitment': R('num', 0, required=False),                        # revolvers only
    'spread': R('num', 0, True, 1, False, required=False),            # revolvers only
    'commitment_fee': R('num', 0, True, 1, False, required=False),    # revolvers only
    'term_years': R('int', 1, True, 30, required=False),              # revolvers only
}
FACILITY = {
    'id': R('str'), 'type': R((TERM_LOAN, REVOLVER)), 'label': R('str', required=False),
    'opening_principal': R('num', 0),
    'commitment': R('num', 0, required=False),            # revolvers only, required there
    'cash_spread': R('num', 0, True, 1, False),
    'rate_floor': R('num', 0, True, 1, False, required=False, default=0.0),
    'pik_rate': R('num', 0, True, 1, False, required=False, default=0.0),
    'amortization_pct': R('num_or_years', 0, True, 1, True, required=False, default=0.0),
    'maturity_year': R('int', 1, True, 100),
    'commitment_fee': R('num', 0, True, 1, False, required=False, default=0.0),
    'repayment_priority': R('int', 1, True, 100),
    'recovery_priority': R('int', 1, True, 100),
    'lender_share': R('num', 0, True, 1, True),
    'sweep_eligible': R('bool', required=False, default=True),
    'replacement': R('dict', required=False),
    'availability': R('dict', required=False),            # revolvers only (F2)
    'oid_pct': R('num', 0, True, 1, False, required=False, default=0.0),   # term loans (FEE-1)
    'upfront_fee_pct': R('num', 0, True, 1, False, required=False, default=0.0),
}
AVAILABILITY_TYPES = ('full_commitment', 'limit_schedule', 'draw_stop')
AVAILABILITY = {
    'full_commitment': {'type': R(AVAILABILITY_TYPES)},
    'limit_schedule': {'type': R(AVAILABILITY_TYPES), 'limit': R('num_or_years', 0),
                       'deficiency_treatment': R(('no_new_draws_only',))},
    'draw_stop': {'type': R(AVAILABILITY_TYPES), 'condition': R('dict'),
                  'observation': R(('prior_year_end',)), 'first_year': R('dict'),
                  'undefined_metric_treatment': R(('block_new_draws', 'permit_new_draws'))},
}
DRAW_STOP_METRICS = ('gross_leverage', 'net_leverage', 'interest_coverage', 'minimum_cash',
                     'minimum_ebitda')   # minimum_liquidity excluded: circular with availability
DRAW_STOP_CONDITION = {'metric': R(DRAW_STOP_METRICS), 'operator': R(('<=', '<', '>=', '>')),
                       'threshold': R('num')}
FIRST_YEAR = {'treatment': R(('opening_value', 'block_new_draws', 'permit_new_draws')),
              'value': R('num', required=False)}
OPERATING = {
    'revenue_growth': R('num_or_years', -1, False),
    'ebitda_margin': R('num_or_years', None, True, 1, True),
    'maintenance_capex_pct': R('num_or_years', 0, True, 1, True),
    'growth_capex_pct': R('num_or_years', 0, True, 1, True),
    'growth_capex_reduction_pct': R('num_or_years', 0, True, 1, True, required=False, default=0.0),
    'working_capital_pct_incremental_revenue': R('num_or_years', -1, True, 1, True),
    'other_operating_cash_costs': R('num_or_years', 0, required=False, default=0.0),
    'cash_tax_rate': R('num_or_years', 0, True, 1, True),
    'tax_da_pct': R('num_or_years', 0, True, 1, True),
}
MARKET = {
    'reference_rate': R('num_or_years', -1, False, 1, False),
    'refinancing': R('dict'),
}
REFINANCING = {
    'max_leverage': R('num', 0),
    'min_interest_coverage': R('num', 0),
    'spread': R('num', 0, True, 1, False),
    'term_years': R('int', 1, True, 30),
    'available': R('bool'),
}
RECOVERY = {
    'method': R((RECOVERY_DEFAULT_YEAR_EBITDA, RECOVERY_NORMALIZED_EBITDA)),
    'multiple': R('num', 0),
    'normalized_ebitda': R('num', 0, required=False),
    'restructuring_cost_pct': R('num', 0, True, 1, True),
    'priority_claims': R('num', 0, required=False, default=0.0),
}
SCENARIO = {'operating': R('dict'), 'market': R('dict'), 'recovery': R('dict')}


class AssumptionError(ValueError):
    """Raised when assumptions are invalid. `.errors` lists every problem."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__('Invalid assumptions:\n  - ' + '\n  - '.join(self.errors))


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _check_value(label, v, rule, years, errors):
    kind, lo, lo_inc, hi, hi_inc, _, _ = rule
    if isinstance(kind, tuple):
        if v not in kind:
            errors.append(f'{label} must be one of {", ".join(kind)}, got {v!r}')
        return
    if kind == 'any':
        return
    if kind in ('dict', 'list', 'str', 'bool'):
        expected = {'dict': dict, 'list': list, 'str': str, 'bool': bool}[kind]
        if not isinstance(v, expected):
            errors.append(f'{label} must be {"an object" if kind == "dict" else "a " + {"list": "list", "str": "text value", "bool": "true or false"}[kind]}')
        return
    if kind == 'num_or_years' and isinstance(v, list):
        if len(v) != years:
            errors.append(f'{label} has {len(v)} yearly values; forecast_years is {years}')
        for i, item in enumerate(v):
            _check_value(f'{label} year {i + 1}', item, ('num',) + rule[1:], years, errors)
        return
    if kind == 'int' and (not isinstance(v, int) or isinstance(v, bool)):
        errors.append(f'{label} must be a whole number, got {v!r}')
        return
    if not _is_number(v):
        errors.append(f'{label} must be a number{" or a list of yearly numbers" if kind == "num_or_years" else ""}, got {v!r}')
        return
    if not math.isfinite(v):
        errors.append(f'{label} must be finite, got {v!r}')
        return
    if lo is not None and (v < lo or (v == lo and not lo_inc)):
        errors.append(f'{label} must be {">=" if lo_inc else ">"} {lo}, got {v}')
    if hi is not None and (v > hi or (v == hi and not hi_inc)):
        errors.append(f'{label} must be {"<=" if hi_inc else "<"} {hi}, got {v}')


def _check_block(label, data, spec, years, errors):
    """Check required/unknown keys and each value. Returns False if not an object."""
    if not isinstance(data, dict):
        errors.append(f'{label} must be an object')
        return False
    prefix = f'{label}: ' if label else ''
    for key in sorted(set(data) - set(spec)):
        errors.append(f'{prefix}unknown input "{key}" (check spelling)')
    for key, rule in spec.items():
        if key not in data:
            if rule[5]:
                errors.append(f'{prefix}missing required input "{key}"')
            continue
        _check_value(f'{prefix}{key}', data[key], rule, years, errors)
    return True


def validate_assumptions(a):
    """Raise AssumptionError if `a` is not a valid V0.3 assumptions object."""
    errors = []
    if not _check_block('', a, TOP, None, errors):
        raise AssumptionError(errors)
    if a.get('schema_version') not in (None, SCHEMA_VERSION):
        errors.append(f'schema_version must be "{SCHEMA_VERSION}"')
    years = a.get('forecast_years') if isinstance(a.get('forecast_years'), int) else 0
    if isinstance(a.get('company'), dict):
        validate_company(a['company'], years, errors)
    if isinstance(a.get('financing'), dict):
        validate_financing(a['financing'], years, errors)
    scenarios = a.get('scenarios')
    if isinstance(scenarios, dict):
        if not scenarios:
            errors.append('scenarios must contain at least one scenario')
        for name, s in scenarios.items():
            validate_scenario(name, s, years, errors)
    if errors:
        raise AssumptionError(errors)


def validate_company(company, years, errors=None):
    """Validate a company block. Appends to `errors`, or raises if none given."""
    raise_now = errors is None
    errors = [] if raise_now else errors
    if _check_block('company', company, COMPANY, years, errors) \
            and 'tax_loss_carryforward' in company:
        _validate_tax_loss(company['tax_loss_carryforward'], errors)
    if raise_now and errors:
        raise AssumptionError(errors)


def _validate_tax_loss(block, errors):
    """F1 tax-loss settings: every element explicit, nothing defaulted silently."""
    label = 'company tax_loss_carryforward'
    if not _check_block(label, block, TAX_LOSS, None, errors) or 'mode' not in block:
        return
    present = set(block) - {'mode'}
    if block['mode'] == 'legacy_none':
        for key in sorted(present):
            errors.append(f'{label}: "{key}" does not apply to mode legacy_none')
        return
    if block['mode'] != 'carryforward':
        return
    if 'utilization_cap_pct' not in block:
        errors.append(f'{label}: carryforward needs utilization_cap_pct (0 < cap <= 1)')
    if 'expiry_years' not in block:
        errors.append(f'{label}: carryforward needs expiry_years (null = indefinite, '
                      'or a whole number of years)')
        return
    n = block['expiry_years']
    if n is None:
        if 'opening_balance' not in block:
            errors.append(f'{label}: indefinite carryforward needs opening_balance (>= 0)')
        for key in ('opening_vintages', 'utilization_order'):
            if key in block:
                errors.append(f'{label}: "{key}" applies only when expiry_years is set; '
                              'use opening_balance for an indefinite carryforward')
        return
    if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 100:
        errors.append(f'{label}: expiry_years must be null or a whole number from 1 to 100, '
                      f'got {n!r}')
        return
    if 'opening_balance' in block:
        errors.append(f'{label}: with expiry_years, give opening_vintages instead of '
                      'opening_balance (expiry needs the year each loss was generated)')
    if 'utilization_order' not in block:
        errors.append(f'{label}: with expiry_years, utilization_order "oldest_first" is required')
    vintages = block.get('opening_vintages')
    if vintages is None:
        errors.append(f'{label}: with expiry_years, opening_vintages is required '
                      '(an empty list if there are no opening losses)')
        return
    if not isinstance(vintages, list):
        return
    seen = set()
    for i, v in enumerate(vintages):
        vlabel = f'{label} opening_vintages #{i + 1}'
        if not _check_block(vlabel, v, VINTAGE, None, errors):
            continue
        g = v.get('generated_year')
        if not isinstance(g, int) or isinstance(g, bool):
            continue
        if g in seen:
            errors.append(f'{vlabel}: duplicate generated_year {g}')
        seen.add(g)
        if g + n < 1:
            errors.append(f'{vlabel}: a loss generated in year {g} expired at the end of '
                          f'year {g + n}, before the forecast starts')


def validate_scenario(name, s, years, errors=None):
    """Validate one named scenario (operating, market, recovery). Appends to
    `errors`, or raises if none given. Also used to re-validate scenario
    inputs stored with saved stochastic path sets."""
    raise_now = errors is None
    errors = [] if raise_now else errors
    label = f'scenario {name!r}'
    if not isinstance(name, str) or not NAME.match(name):
        errors.append(f'{label}: name may only use letters, digits, "_" and "-"')
    if _check_block(label, s, SCENARIO, years, errors):
        if isinstance(s.get('operating'), dict):
            _check_block(f'{label} operating', s['operating'], OPERATING, years, errors)
        if isinstance(s.get('market'), dict):
            _check_block(f'{label} market', s['market'], MARKET, years, errors)
            if isinstance(s['market'].get('refinancing'), dict):
                _check_block(f'{label} market refinancing', s['market']['refinancing'],
                             REFINANCING, years, errors)
        rec = s.get('recovery')
        if isinstance(rec, dict):
            _check_block(f'{label} recovery', rec, RECOVERY, years, errors)
            if rec.get('method') == RECOVERY_NORMALIZED_EBITDA and 'normalized_ebitda' not in rec:
                errors.append(f'{label} recovery: normalized_ebitda is required '
                              'for the normalized_ebitda method')
    if raise_now and errors:
        raise AssumptionError(errors)


def validate_financing(fin, years, errors=None):
    """Validate a financing block. Appends to `errors`, or raises if none given."""
    raise_now = errors is None
    errors = [] if raise_now else errors
    if _check_block('financing', fin, FINANCING, years, errors):
        if isinstance(fin.get('cash_sweep'), dict):
            _check_block('financing cash_sweep', fin['cash_sweep'], CASH_SWEEP, years, errors)
        if isinstance(fin.get('maturity_funding'), dict):
            _check_block('financing maturity_funding', fin['maturity_funding'],
                         MATURITY_FUNDING, years, errors)
        if isinstance(fin.get('default_remedies'), dict):
            errors.extend(remedy_problems(fin['default_remedies'], 'financing default_remedies'))
        facilities = fin.get('facilities')
        if isinstance(facilities, list):
            if not facilities:
                errors.append('financing: facilities must list at least one facility')
            seen = set()
            for i, f in enumerate(facilities):
                fid = f.get('id') if isinstance(f, dict) else None
                label = f'facility {fid!r}' if isinstance(fid, str) else f'facility #{i + 1}'
                if not _check_block(label, f, FACILITY, years, errors):
                    continue
                if isinstance(fid, str):
                    if not NAME.match(fid):
                        errors.append(f'{label}: id may only use letters, digits, "_" and "-"')
                    if fid in seen:
                        errors.append(f'{label}: duplicate facility id')
                    seen.add(fid)
                rep_block = f.get('replacement')
                if isinstance(rep_block, dict):
                    _check_block(f'{label} replacement', rep_block, REPLACEMENT, years, errors)
                    if f.get('type') == TERM_LOAN:
                        for key in sorted(set(rep_block) - {'lender_share'}):
                            errors.append(f'{label} replacement: "{key}" applies to revolvers '
                                          'only (term loan replacements use market terms)')
                if 'availability' in f:
                    _validate_availability(label, f, years, errors)
                if _is_number(f.get('oid_pct', 0)) and _is_number(f.get('upfront_fee_pct', 0)) \
                        and f.get('oid_pct', 0) + f.get('upfront_fee_pct', 0) >= 1:
                    errors.append(f'{label}: OID and upfront fee together must be below 100%')
                if f.get('type') == REVOLVER:
                    if _is_number(f.get('oid_pct', 0)) and f.get('oid_pct', 0) > 0:
                        errors.append(f'{label}: OID applies to term loans; use upfront_fee_pct '
                                      '(% of the commitment) for a revolver')
                    if 'commitment' not in f:
                        errors.append(f'{label}: revolvers need a commitment')
                    elif _is_number(f['commitment']) and _is_number(f.get('opening_principal')) \
                            and f['opening_principal'] > f['commitment']:
                        errors.append(f'{label}: opening_principal exceeds commitment')
                    amort = f.get('amortization_pct', 0)
                    if amort != 0 and amort != [0] * years:
                        errors.append(f'{label}: revolvers do not amortise; remove amortization_pct')
                    pik = f.get('pik_rate', 0)
                    if _is_number(pik) and pik > 0:
                        errors.append(f'{label}: PIK on revolvers is not supported yet '
                                      '(temporary supported-feature limitation, DECISIONS.md R1: '
                                      'capitalised PIK could take a fully drawn revolver above its '
                                      'commitment; future support will follow the contractual '
                                      'provisions); use cash interest')
                elif f.get('type') == TERM_LOAN:
                    for key in ('commitment', 'commitment_fee'):
                        if key in f:
                            errors.append(f'{label}: "{key}" applies to revolvers only')
    if raise_now and errors:
        raise AssumptionError(errors)


def _validate_availability(label, f, years, errors):
    """F2 revolver availability: every element explicit; unsupported forms refused."""
    block, label = f['availability'], f'{label} availability'
    if f.get('type') != REVOLVER:
        errors.append(f'{label}: borrowing availability applies to revolvers only')
        return
    if not isinstance(block, dict):
        return                                   # reported by the facility block check
    btype = block.get('type')
    if btype not in AVAILABILITY:
        errors.append(f'{label}: type must be one of {", ".join(AVAILABILITY_TYPES)} '
                      '(borrowing bases, collateral eligibility, covenant-linked draw stops and '
                      f'mandatory prepayments are not supported), got {btype!r}')
        return
    _check_block(label, block, AVAILABILITY[btype], years, errors)
    if btype == 'draw_stop':
        if isinstance(block.get('condition'), dict):
            _check_block(f'{label} condition', block['condition'], DRAW_STOP_CONDITION, years,
                         errors)
        first = block.get('first_year')
        if isinstance(first, dict) and _check_block(f'{label} first_year', first, FIRST_YEAR,
                                                    years, errors):
            if first.get('treatment') == 'opening_value' and 'value' not in first:
                errors.append(f'{label} first_year: opening_value needs "value" (the metric '
                              'at the opening balance sheet)')
            elif first.get('treatment') != 'opening_value' and 'value' in first:
                errors.append(f'{label} first_year: "value" applies only to opening_value')
    if btype != 'full_commitment' and (f.get('replacement') or {}).get('renew') is True:
        errors.append(f'{label}: renewal of a revolver with restricted availability is not '
                      'supported (the replacement\'s availability would be unspecified); '
                      'set replacement.renew to false or use full_commitment')


def assumption_warnings(a):
    """Valid but notable inputs. Call only after validate_assumptions passes."""
    warnings = []
    years = a['forecast_years']
    if a['company']['opening_cash'] < a['company']['minimum_cash']:
        warnings.append('opening_cash is below minimum_cash; revolvers will be drawn in year 1 if available')
    for f in a['financing']['facilities']:
        if f['maturity_year'] > years:
            warnings.append(f'facility {f["id"]!r} matures in year {f["maturity_year"]}, after the '
                            f'{years}-year forecast; its maturity is not tested')
    for name, s in a['scenarios'].items():
        margins = s['operating']['ebitda_margin']
        rates = s['market']['reference_rate']
        if min(margins if isinstance(margins, list) else [margins]) <= 0:
            warnings.append(f'scenario {name!r}: EBITDA margin is zero or negative in at least one year')
        if min(rates if isinstance(rates, list) else [rates]) < 0:
            warnings.append(f'scenario {name!r}: negative reference rate; facility floors apply')
        if not s['market']['refinancing']['available']:
            warnings.append(f'scenario {name!r}: refinancing market assumed closed; maturities '
                            'must be repaid from cash')
    return warnings
