"""Source-grounded extraction schema (strict).

Every proposed provision records its source (document id/name, exact location, original
text), the proposed normalized field, value, unit and facility, the extraction method, any
confidence/ambiguity information, its FIELD STATE, the analyst confirmation status and the
backend support status. Extracted data are kept separate from executable terms: only the
deterministic mapping (mapping.py) turns CONFIRMED executable provisions into deal terms.
Missing information is never zero: not_found stays missing until the analyst supplies it.
"""
import math
import re

from credit_engine.remedies import SPEC as REMEDY_SPEC

STATES = ('extracted', 'explicitly_absent', 'not_found', 'ambiguous', 'conflicting',
          'unsupported', 'analyst_supplied', 'analyst_confirmed')
CONFIRMED_STATES = ('analyst_supplied', 'analyst_confirmed')
CONFIRMATIONS = ('unconfirmed', 'confirmed', 'corrected', 'supplied', 'flagged', 'superseded')
METHODS = ('offline_deterministic', 'live_ai', 'manual', 'synthetic_example', 'mock_provider')
SUPPORT = ('executable', 'information_only')
FACILITY_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,40}$')

# field -> (scope, unit, support, applies_to)  scope: facility | structure | timing | deal | info
FIELDS = {
    'type': ('facility', 'enum:term_loan|revolver', 'executable', 'all'),
    'label': ('facility', 'text', 'executable', 'all'),
    'opening_principal': ('facility', 'USD m', 'executable', 'all'),
    'commitment': ('facility', 'USD m', 'executable', 'revolver'),
    'cash_spread': ('facility', 'decimal', 'executable', 'all'),
    'rate_floor': ('facility', 'decimal', 'executable', 'all'),
    'pik_rate': ('facility', 'decimal', 'executable', 'term_loan'),
    'amortization_pct': ('facility', 'decimal', 'executable', 'term_loan'),
    'maturity_years': ('facility', 'years', 'executable', 'all'),
    'repayment_priority': ('facility', 'rank', 'executable', 'all'),
    'recovery_priority': ('facility', 'rank', 'executable', 'all'),
    'commitment_fee': ('facility', 'decimal', 'executable', 'revolver'),
    'oid_pct': ('facility', 'decimal', 'executable', 'term_loan'),
    'upfront_fee_pct': ('facility', 'decimal', 'executable', 'all'),
    'lender_share': ('facility', 'decimal', 'executable', 'all'),
    'sweep_eligible': ('facility', 'bool', 'executable', 'all'),
    'day_count': ('facility', 'enum:ACT/360|ACT/365F|30/360', 'executable', 'all'),
    'interest_frequency_months': ('facility', 'months', 'executable', 'all'),
    'reset_frequency_months': ('facility', 'months', 'executable', 'all'),
    'replacement_renew': ('facility', 'bool', 'executable', 'revolver'),
    'replacement_commitment': ('facility', 'USD m', 'executable', 'revolver'),
    'replacement_spread': ('facility', 'decimal', 'executable', 'revolver'),
    'replacement_commitment_fee': ('facility', 'decimal', 'executable', 'revolver'),
    'replacement_term_years': ('facility', 'years', 'executable', 'revolver'),
    'replacement_lender_share': ('facility', 'decimal', 'executable', 'all'),
    'sweep_method': ('structure', 'enum:excess_cash_flow|cash_balance|none', 'executable', None),
    'sweep_pct': ('structure', 'decimal', 'executable', None),
    'repay_revolver_from_excess_cash': ('structure', 'bool', 'executable', None),
    'maturity_funding_method': ('structure', 'enum:refinancing_first|cash_first', 'executable',
                                None),
    'reporting_frequency_months': ('timing', 'months', 'executable', None),
    'reporting_lag_days': ('timing', 'days', 'executable', None),
    'sweep_measurement_frequency_months': ('timing', 'months', 'executable', None),
    'sweep_payment_lag_days': ('timing', 'days', 'executable', None),
    'borrower': ('deal', 'text', 'information_only', None),
    'closing_date': ('deal', 'date', 'information_only', None),
    # represented for information only: NOT executed by V0.6.5
    'collateral': ('info', 'text', 'information_only', None),
    'leverage_covenant': ('info', 'text', 'information_only', None),
    'coverage_covenant': ('info', 'text', 'information_only', None),
    'liquidity_requirement': ('info', 'text', 'information_only', None),
    'cure_provision': ('info', 'text', 'information_only', None),
    'conditional_lender_right': ('info', 'text', 'information_only', None),
    'revolver_usage_restriction': ('info', 'text', 'information_only', None),
    'other_provision': ('info', 'text', 'information_only', None),
}
# Default remedies (RMD-1): one field per term, for example equity_cure_max_uses -> remedy, term
REMEDY_FIELDS = {f'{kind}_{name}': (kind, name) for kind, spec in REMEDY_SPEC.items()
                 for name in spec}
_REMEDY_UNITS = {'days': 'days', 'max_months': 'months', 'years': 'years', 'max_uses': 'uses',
                 'max_amount': 'USD m', 'max_leverage': 'x'}
FIELDS.update({f: ('structure', _REMEDY_UNITS.get(name, 'decimal'), 'executable', None)
               for f, (_, name) in REMEDY_FIELDS.items()})
# Terms many documents do not mention. Silence means none, so they never block a deal; when a
# document states one it is extracted, cited and confirmed like every other term.
OPTIONAL_FIELDS = ('oid_pct', 'upfront_fee_pct') + tuple(REMEDY_FIELDS)
FACILITY_FIELDS_BY_TYPE = {
    t: [f for f, (scope, _, sup, app) in FIELDS.items()
        if scope == 'facility' and app in ('all', t) and f not in ('label',) + OPTIONAL_FIELDS]
    for t in ('term_loan', 'revolver')}
STRUCTURE_FIELDS = [f for f, v in FIELDS.items() if v[0] == 'structure' and
                    f not in OPTIONAL_FIELDS]
TIMING_FIELDS = [f for f, v in FIELDS.items() if v[0] == 'timing']
NOT_EXECUTED_NOTE = ('Represented for information only: NOT executed by the V0.6.5 backend '
                     '(no covenant tests, cures, lender rights or draw conditions are '
                     'simulated). Results cover the executed financing terms only.')


class ExtractionSchemaError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('extraction record invalid:\n  - ' + '\n  - '.join(self.problems))


def value_ok(unit, value):
    if value is None:
        return True
    if unit.startswith('enum:'):
        return value in unit[5:].split('|')
    if unit in ('text', 'date'):
        return isinstance(value, str)
    if unit == 'bool':
        return isinstance(value, bool)
    if unit in ('years', 'months', 'days', 'rank', 'uses'):
        return type(value) is int and value >= (1 if unit != 'days' else 0)
    if unit in ('USD m', 'x'):
        return isinstance(value, (int, float)) and not isinstance(value, bool) and \
            math.isfinite(value) and value >= 0
    if unit == 'decimal':
        return isinstance(value, (int, float)) and not isinstance(value, bool) and \
            math.isfinite(value) and 0 <= value <= 1
    return False


def make(field, facility, value, state, document=None, location=None, original_text=None,
         method='offline_deterministic', confidence=None, ambiguity=None):
    if field not in FIELDS:
        raise ExtractionSchemaError([f'unknown field {field!r}'])
    scope, unit, support, _ = FIELDS[field]
    return dict(field=field, facility=facility, scope=scope, value=value, unit=unit,
                state=state, support=support, method=method, confidence=confidence,
                ambiguity=ambiguity, document_id=document.document_id if document else None,
                document_name=document.name if document else None, location=location,
                original_text=original_text, confirmation='unconfirmed', analyst=None,
                proposed_value=value, note=None)


def _norm(t):
    return ' '.join(str(t).split()).lower()


def validate(provision, document=None):
    """Strict validation; with `document`, the source location must exist in it and the
    original text must occur at that location (no invented sources)."""
    p = []
    req = {'field', 'facility', 'scope', 'value', 'unit', 'state', 'support', 'method',
           'confidence', 'ambiguity', 'document_id', 'document_name', 'location',
           'original_text', 'confirmation', 'analyst', 'proposed_value', 'note'}
    if not isinstance(provision, dict) or set(provision) != req:
        return [f'provision must have exactly the fields {sorted(req)}']
    f = provision['field']
    if f not in FIELDS:
        return [f'unknown field {f!r}']
    scope, unit, support, _ = FIELDS[f]
    if provision['state'] not in STATES:
        p.append(f'{f}: unknown state {provision["state"]!r}')
    if provision['method'] not in METHODS:
        p.append(f'{f}: unknown method {provision["method"]!r}')
    if provision['unit'] != unit or provision['scope'] != scope or provision['support'] != support:
        p.append(f'{f}: unit/scope/support must be {unit}/{scope}/{support}')
    if scope == 'facility' and not (isinstance(provision['facility'], str) and
                                    FACILITY_ID.match(provision['facility'])):
        p.append(f'{f}: a facility-level provision needs a valid facility id')
    if not value_ok(unit, provision['value']):
        p.append(f'{f}: value {provision["value"]!r} is not a valid {unit}')
    if provision['confirmation'] not in CONFIRMATIONS:
        p.append(f'{f}: unknown confirmation {provision["confirmation"]!r}')
    if scope in ('structure', 'timing', 'deal') and provision['facility'] is not None:
        p.append(f'{f}: a deal-level provision carries no facility id')
    c = provision['confidence']
    if c is not None and not (isinstance(c, (int, float)) and not isinstance(c, bool) and
                              math.isfinite(c) and 0 <= c <= 1):
        p.append(f'{f}: confidence must be null or in [0, 1]')
    if provision['state'] in ('extracted', 'explicitly_absent', 'ambiguous', 'conflicting',
                              'unsupported'):
        if not provision['location'] or not provision['original_text']:
            p.append(f'{f}: state {provision["state"]} needs a source location and the '
                     'original text')
        elif document is not None:
            seg = next((s for s in document.segments if s.location == provision['location']),
                       None)
            if seg is None:
                p.append(f'{f}: source location {provision["location"]!r} does not exist in '
                         f'{document.name}')
            elif _norm(provision['original_text']) not in _norm(seg.text):
                p.append(f'{f}: original text is not found at {provision["location"]}')
    if provision['state'] == 'not_found' and provision['value'] is not None:
        p.append(f'{f}: not_found carries no value (missing is not zero)')
    if provision['state'] in ('extracted', 'explicitly_absent') and provision['value'] is None \
            and support == 'executable':
        p.append(f'{f}: an extracted executable provision needs a value')
    return p
