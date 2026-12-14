"""V065 T1: the optional `time_grid` economic-input block (schema V065-TIME-GRID-1).

The block is SEPARATE from the V0.3 assumptions object: the legacy economic inputs,
their validation and their fingerprints are untouched (an absent block means the
legacy annual mode; nothing is filled in). The legacy validator rejects an
assumptions object that contains a `time_grid` key, so a subannual input can never be
silently run through the annual engine.

Only approved tranche I conventions are accepted:
  * accrual_convention 'start_inclusive_end_exclusive' (TD34) - others are refused;
  * tax_payment_timing 'fiscal_year_end' (TD16) - instalments are refused;
  * no business-day or holiday calendar (TD23).
"""
import copy
import datetime as _dt
import math

from ..contracts.hashing import canonical_json, sha256
from .identity import canonical, fingerprint, load
from .calendar import GRID_MONTHS, Period, TimingError, fiscal_year_label, parse_date
from .errors import IdentityMismatchError, TimingValidationError

TIME_GRID_SCHEMA = 'V065-TIME-GRID-1'
ACCRUAL_CONVENTIONS = ('start_inclusive_end_exclusive',)
TAX_PAYMENT_TIMINGS = ('fiscal_year_end',)
REFUSED_TAX_TIMINGS = ('installments', 'instalments', 'ytd_true_up', 'quarterly_estimates')
TOP_KEYS = {'time_grid_schema_version', 'closing_date', 'horizon_end_date',
            'fiscal_year_end_month', 'ledger_period_months', 'accrual_convention',
            'tax_payment_timing', 'operating', 'history', 'history_fallbacks',
            'accepted_conventions', 'description'}
REQUIRED = {'time_grid_schema_version', 'closing_date', 'horizon_end_date',
            'fiscal_year_end_month', 'ledger_period_months', 'accrual_convention',
            'tax_payment_timing'}
ACCEPTED_CONVENTIONS = {
    # TD38: synthetic modelling convention, disclosed; never a tax-law claim
    'stub_year_counts_as_vintage_year': (True,),
}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


class TimeGrid:
    """Validated, immutable time_grid block. The normalized block is stored as canonical
    JSON text; every accessor returns a fresh copy. The fingerprint covers every field
    (dates, fiscal-year mapping, ledger, conventions, operating inputs, history)."""

    def __init__(self, block):
        normalized = normalize_time_grid(block)
        object.__setattr__(self, '_text', canonical(normalized))
        object.__setattr__(self, 'fingerprint', fingerprint(normalized))

    def __setattr__(self, name, value):
        raise AttributeError('TimeGrid is immutable')

    def __delattr__(self, name):
        raise AttributeError('TimeGrid is immutable')

    @property
    def _block(self):
        return load(self._text)

    def block(self):
        return self._block

    def verify(self):
        if fingerprint(self._block) != self.fingerprint:
            raise IdentityMismatchError('time grid content does not match its fingerprint')
        return self

    @property
    def closing(self):
        return parse_date(self._block['closing_date'])

    @property
    def horizon_end(self):
        return parse_date(self._block['horizon_end_date'])

    @property
    def span(self):
        return Period(self.closing, self.horizon_end)

    @property
    def fiscal_year_end_month(self):
        return self._block['fiscal_year_end_month']

    @property
    def ledger_period_months(self):
        return self._block['ledger_period_months']

    @property
    def operating(self):
        return copy.deepcopy(self._block.get('operating', {}))

    @property
    def history(self):
        return copy.deepcopy(self._block.get('history', []))

    @property
    def history_fallbacks(self):
        return copy.deepcopy(self._block.get('history_fallbacks', []))

    @property
    def accepted_conventions(self):
        return copy.deepcopy(self._block.get('accepted_conventions', {}))

    def owned_fiscal_years(self):
        first = fiscal_year_label(self.closing, self.fiscal_year_end_month)
        last = fiscal_year_label(self.horizon_end - _dt.timedelta(days=1),
                                 self.fiscal_year_end_month)
        return list(range(first, last + 1))


def normalize_time_grid(block):
    """Validate a time_grid block; return a normalized deep copy or raise."""
    from .history import validate_fallbacks, validate_history          # local: avoid cycles
    from .operating import validate_operating_block
    errors = []
    if not isinstance(block, dict):
        raise TimingValidationError(['time_grid must be an object'], 'time_grid')
    for k in sorted(set(block) - TOP_KEYS):
        errors.append(f'time_grid: unknown field "{k}" (check spelling)')
    for k in sorted(REQUIRED - set(block)):
        errors.append(f'time_grid: missing required field "{k}"')
    if errors:
        raise TimingValidationError(errors, 'time_grid')
    out = copy.deepcopy(block)
    if block['time_grid_schema_version'] != TIME_GRID_SCHEMA:
        errors.append(f'time_grid_schema_version must be "{TIME_GRID_SCHEMA}"')
    closing = horizon_end = None
    try:
        closing = parse_date(block['closing_date'], 'closing_date')
        horizon_end = parse_date(block['horizon_end_date'], 'horizon_end_date')
        out['closing_date'], out['horizon_end_date'] = closing.isoformat(), horizon_end.isoformat()
        if not closing < horizon_end:
            errors.append('horizon_end_date (exclusive) must be after closing_date')
    except TimingError as e:
        errors.append(str(e))
    fye = block['fiscal_year_end_month']
    if not (isinstance(fye, int) and not isinstance(fye, bool) and 1 <= fye <= 12):
        errors.append(f'fiscal_year_end_month must be a whole number 1..12, got {fye!r}')
    grid = block['ledger_period_months']
    if grid not in GRID_MONTHS or isinstance(grid, bool):
        errors.append(f'ledger_period_months must be one of {GRID_MONTHS}, got {grid!r}')
    if block['accrual_convention'] not in ACCRUAL_CONVENTIONS:
        errors.append(f'accrual_convention {block["accrual_convention"]!r} is not supported; the '
                      'approved first-release convention is "start_inclusive_end_exclusive" '
                      '(TD34)')
    tax = block['tax_payment_timing']
    if tax in REFUSED_TAX_TIMINGS:
        errors.append(f'tax_payment_timing {tax!r}: tax instalment schemes are not approved '
                      '(TD16); taxes are paid once at fiscal year-end')
    elif tax not in TAX_PAYMENT_TIMINGS:
        errors.append(f'tax_payment_timing must be "fiscal_year_end", got {tax!r}')
    if 'description' in block and not isinstance(block['description'], str):
        errors.append('description must be text')
    conv = block.get('accepted_conventions', {})
    if not isinstance(conv, dict):
        errors.append('accepted_conventions must be an object')
    else:
        for k, v in conv.items():
            if k not in ACCEPTED_CONVENTIONS:
                errors.append(f'accepted_conventions: unknown convention "{k}"')
            elif type(v) is not bool or v not in ACCEPTED_CONVENTIONS[k]:
                errors.append(f'accepted_conventions {k} must be the boolean true, got {v!r}')
    if errors:
        raise TimingValidationError(errors, 'time_grid')
    years = None
    if closing and horizon_end:
        first = fiscal_year_label(closing, fye)
        last = fiscal_year_label(horizon_end - _dt.timedelta(days=1), fye)
        years = list(range(first, last + 1))
    errors += validate_operating_block(block.get('operating', {}), years)
    errors += validate_history(block.get('history', []), closing)
    errors += validate_fallbacks(block.get('history_fallbacks', []))
    if errors:
        raise TimingValidationError(errors, 'time_grid')
    return out


def combined_economic_fingerprint(economic_inputs_fingerprint, time_grid):
    """Fingerprint binding the (unchanged) legacy economic-input fingerprint and a
    time grid. The legacy fingerprint itself is never altered."""
    return sha256(canonical_json(dict(economic_inputs=economic_inputs_fingerprint,
                                      time_grid=time_grid.fingerprint)))


__all__ = ['TIME_GRID_SCHEMA', 'TimeGrid', 'normalize_time_grid', 'combined_economic_fingerprint']
