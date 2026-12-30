"""Contract schema V042-CONTRACT-1 / V05-CONTRACT-2: validation and normalization.

V05-CONTRACT-2 adds the executable borrowing-availability types limit_schedule
and metric_draw_stop (decision F2, V0.5.3) and dependency resolutions
(open_dependencies[].resolution, V0.5.4). Everything else is identical, and
V042-CONTRACT-1 documents normalize exactly as before (same fingerprints).

A contract document has four parts, kept strictly separate:

  version     identity and history: contract id, version number, parent version
              fingerprint, context (origination / amendment), change log, open
              dependencies
  terms       NORMALIZED FINANCIAL TERMS used for calculation (facilities, sweep,
              maturity funding, shortfall treatment, covenants)
  documents   source documents (id, type, version, SHA-256)
  provenance  where each term came from (document, page/section, text, optional
              extraction confidence, analyst confirmation), plus issues
              (missing / ambiguous / unsupported) and analyst overrides

Three outcomes are distinguished:
  * invalid  - impossible, contradictory or malformed: ContractValidationError
  * unsupported - faithfully represented but not executable by the current
               engine: listed by unsupported_terms(); refused at execution
  * supported - executable; normalized with explicit defaults so equivalent
               documents produce identical fingerprints

Confidence scores are informational only; they never make a term valid.
Nothing in a contract is ever evaluated as code.
"""
import copy
import math
import re

from ..remedies import normalized as normalized_remedies
from ..remedies import problems as remedy_problems
from . import registry as reg

CONTRACT_SCHEMA_VERSION = 'V042-CONTRACT-1'     # default for converted V0.3 financing
CONTRACT_SCHEMA_V2 = 'V05-CONTRACT-2'
CONTRACT_SCHEMA_VERSIONS = (CONTRACT_SCHEMA_VERSION, CONTRACT_SCHEMA_V2)
ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$')
FACILITY_ID = re.compile(r'^[A-Za-z0-9_-]+$')   # must stay valid as a V0.3 facility id
SHA256 = re.compile(r'^[0-9a-f]{64}$')
TOP_KEYS = {'contract_schema_version', 'contract_id', 'version', 'terms', 'documents',
            'provenance', 'issues', 'overrides'}
RESOLUTION_METHODS = ('economic_inputs_reconciled', 'documented_assumption')
DOCUMENT_TYPES = ('credit_agreement', 'deal_sheet', 'amendment', 'term_sheet', 'other')


class ContractValidationError(ValueError):
    """The contract document is invalid. `.errors` lists every problem."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__('invalid contract:\n  - ' + '\n  - '.join(self.errors))


# ------------------------------------------------------------------ helpers
def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _int(v):
    return isinstance(v, int) and not isinstance(v, bool)


class _V:
    """Collects errors while reading a nested JSON object."""

    def __init__(self, schema=CONTRACT_SCHEMA_VERSION):
        self.errors = []
        self.schema = schema

    def keys(self, label, obj, required, optional=()):
        if not isinstance(obj, dict):
            self.errors.append(f'{label} must be an object')
            return False
        for k in sorted(set(obj) - set(required) - set(optional)):
            self.errors.append(f'{label}: unknown field "{k}" (check spelling)')
        for k in sorted(set(required) - set(obj)):
            self.errors.append(f'{label}: missing required field "{k}"')
        return True

    def number(self, label, v, lo=None, hi=None, lo_open=False, hi_open=False):
        if not _num(v):
            self.errors.append(f'{label} must be a finite number, got {v!r}')
            return None
        if lo is not None and (v < lo or (lo_open and v == lo)):
            self.errors.append(f'{label} must be {">" if lo_open else ">="} {lo}, got {v}')
        if hi is not None and (v > hi or (hi_open and v == hi)):
            self.errors.append(f'{label} must be {"<" if hi_open else "<="} {hi}, got {v}')
        return float(v)

    def integer(self, label, v, lo=None, hi=None):
        if not _int(v):
            self.errors.append(f'{label} must be a whole number, got {v!r}')
            return None
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            self.errors.append(f'{label} must be between {lo} and {hi}, got {v}')
        return v

    def choice(self, label, v, options):
        if v not in options:
            self.errors.append(f'{label} must be one of {", ".join(map(str, options))}, got {v!r}')
            return None
        return v

    def boolean(self, label, v):
        if not isinstance(v, bool):
            self.errors.append(f'{label} must be true or false, got {v!r}')
        return v

    def text(self, label, v, allow_empty=True):
        if not isinstance(v, str) or (not allow_empty and not v.strip()):
            self.errors.append(f'{label} must be {"non-empty " if not allow_empty else ""}text')
        return v


# ------------------------------------------------------------------ facilities
FACILITY_KEYS = {'id', 'type', 'principal', 'ranking', 'lender_participation', 'interest',
                 'maturity_year'}
FACILITY_OPTIONAL = {'label', 'amortization', 'fees', 'sweep_eligible',
                     'borrowing_availability', 'replacement'}


def _facility(v, f, label):
    if not v.keys(label, f, FACILITY_KEYS, FACILITY_OPTIONAL):
        return None
    out = {}
    fid = f.get('id')
    if not (isinstance(fid, str) and FACILITY_ID.match(fid)):
        v.errors.append(f'{label}: id must use letters, digits, "_" or "-", got {fid!r}')
    out['id'] = fid
    ftype = v.choice(f'{label} type', f.get('type'), ('term_loan', 'revolver'))
    out['type'] = ftype
    out['label'] = v.text(f'{label} label', f.get('label', ''))

    p = f.get('principal', {})
    if v.keys(f'{label} principal', p, {'opening_funded'}, {'commitment'}):
        funded = v.number(f'{label} principal opening_funded', p.get('opening_funded'), lo=0)
        commitment = p.get('commitment')
        if ftype == 'revolver':
            if commitment is None:
                v.errors.append(f'{label}: a revolver needs principal.commitment')
            else:
                commitment = v.number(f'{label} principal commitment', commitment, lo=0)
                if funded is not None and commitment is not None and funded > commitment:
                    v.errors.append(f'{label}: opening_funded exceeds commitment')
        elif commitment is not None:
            v.errors.append(f'{label}: principal.commitment applies to revolvers only '
                            '(term loans are fully funded at origination)')
        out['principal'] = dict(opening_funded=funded,
                                commitment=commitment if ftype == 'revolver' else None)

    r = f.get('ranking', {})
    if v.keys(f'{label} ranking', r, {'repayment_priority', 'recovery_priority'},
              {'seniority_label'}):
        out['ranking'] = dict(
            repayment_priority=v.integer(f'{label} repayment_priority', r.get('repayment_priority'), 1, 100),
            recovery_priority=v.integer(f'{label} recovery_priority', r.get('recovery_priority'), 1, 100),
            seniority_label=v.text(f'{label} seniority_label', r.get('seniority_label', '')))
    out['lender_participation'] = v.number(f'{label} lender_participation',
                                           f.get('lender_participation'), 0, 1)
    out['interest'] = _interest(v, f.get('interest', {}), ftype, f'{label} interest')
    out['maturity_year'] = v.integer(f'{label} maturity_year', f.get('maturity_year'), 1, 100)

    am = f.get('amortization', {'pct_of_original_per_year': 0.0})
    if v.keys(f'{label} amortization', am, {'pct_of_original_per_year'}):
        val = am.get('pct_of_original_per_year')
        if isinstance(val, list):
            for i, x in enumerate(val):
                v.number(f'{label} amortization year {i + 1}', x, 0, 1)
            val = [float(x) if _num(x) else x for x in val]
        else:
            val = v.number(f'{label} amortization pct_of_original_per_year', val, 0, 1)
        if ftype == 'revolver' and val not in (0, 0.0) and not (
                isinstance(val, list) and all(x == 0 for x in val)):
            v.errors.append(f'{label}: revolvers do not amortise')
        out['amortization'] = dict(pct_of_original_per_year=val)

    fees = f.get('fees', {})
    if v.keys(f'{label} fees', fees, set(),
              {'commitment_fee', 'origination_fee_pct', 'amendment_fee_pct', 'oid_pct'}):
        cf = fees.get('commitment_fee', 0.0)
        if ftype == 'term_loan' and cf not in (0, 0.0):
            v.errors.append(f'{label}: commitment_fee applies to revolvers only')
        out['fees'] = dict(
            commitment_fee=v.number(f'{label} commitment_fee', cf, 0, 1, hi_open=True),
            origination_fee_pct=v.number(f'{label} origination_fee_pct',
                                         fees.get('origination_fee_pct', 0.0), 0, 1, hi_open=True),
            amendment_fee_pct=v.number(f'{label} amendment_fee_pct',
                                       fees.get('amendment_fee_pct', 0.0), 0, 1, hi_open=True))
        # OID (FEE-1) is stored only when it is not zero, so that contracts without it keep their
        # normalized terms and fingerprints
        oid = v.number(f'{label} oid_pct', fees.get('oid_pct', 0.0), 0, 1, hi_open=True)
        if oid:
            if ftype == 'revolver':
                v.errors.append(f'{label}: oid_pct applies to term loans; use origination_fee_pct '
                                '(% of the commitment) for a revolver')
            if v.schema != CONTRACT_SCHEMA_V2:
                v.errors.append(f'{label}: oid_pct requires contract_schema_version '
                                f'"{CONTRACT_SCHEMA_V2}"')
            if oid + (out['fees']['origination_fee_pct'] or 0.0) >= 1:
                v.errors.append(f'{label}: OID and origination fee together must be below 100%')
            out['fees']['oid_pct'] = oid
    out['sweep_eligible'] = v.boolean(f'{label} sweep_eligible', f.get('sweep_eligible', True))

    out['borrowing_availability'] = _availability(
        v, f.get('borrowing_availability', {'type': 'full_commitment'}), ftype,
        f'{label} borrowing_availability')

    rp = f.get('replacement', {})
    if v.keys(f'{label} replacement', rp, set(),
              {'lender_share', 'renew', 'commitment', 'spread', 'commitment_fee', 'term_years'}):
        if ftype == 'term_loan':
            for k in sorted(set(rp) - {'lender_share'}):
                v.errors.append(f'{label} replacement: "{k}" applies to revolvers only')
        norm = dict(lender_share=v.number(f'{label} replacement lender_share',
                                          rp.get('lender_share', 0.0), 0, 1))
        if ftype == 'revolver':
            norm['renew'] = v.boolean(f'{label} replacement renew', rp.get('renew', False))
            for k, lo, hi, kind in (('commitment', 0, None, 'n'), ('spread', 0, 1, 'n'),
                                    ('commitment_fee', 0, 1, 'n'), ('term_years', 1, 30, 'i')):
                val = rp.get(k)
                if val is not None:
                    val = (v.integer(f'{label} replacement {k}', val, lo, hi) if kind == 'i'
                           else v.number(f'{label} replacement {k}', val, lo, hi,
                                         hi_open=k != 'commitment'))
                norm[k] = val
        out['replacement'] = norm
    return out


def _availability(v, ba, ftype, label):
    """Type-specific parameters only (V042-R01). Returns the normalized block."""
    if not isinstance(ba, dict):
        v.errors.append(f'{label} must be an object')
        return None
    btype = v.choice(f'{label} type', ba.get('type'), tuple(reg.BORROWING_AVAILABILITY))
    if btype is None:
        return None
    spec = reg.BORROWING_AVAILABILITY[btype]
    if CONTRACT_SCHEMA_VERSIONS.index(v.schema) < CONTRACT_SCHEMA_VERSIONS.index(spec['min_schema']):
        v.errors.append(f'{label}: type {btype} requires contract_schema_version '
                        f'"{spec["min_schema"]}"')
        return None
    extra = sorted(set(ba) - {'type'} - set(spec['required']) - set(spec['optional']))
    if extra:
        hint = (' (full_commitment takes no parameters: a draw stop or borrowing base must be '
                'submitted as its own availability type, which is unsupported until F2)'
                if btype == 'full_commitment' else '')
        v.errors.append(f'{label}: {", ".join(repr(k) for k in extra)} not allowed for type '
                        f'{btype}{hint}')
    for k in spec['required']:
        if k not in ba:
            v.errors.append(f'{label}: type {btype} needs {k!r}')
    if btype != 'full_commitment' and ftype != 'revolver':
        v.errors.append(f'{label}: borrowing availability rules apply to revolvers only')
    out = dict(type=btype)
    if btype == 'borrowing_base':
        out['advance_rate'] = v.number(f'{label} advance_rate', ba.get('advance_rate'), 0, 1,
                                       lo_open=True)
        out['base_metric'] = v.choice(f'{label} base_metric', ba.get('base_metric'),
                                      reg.BASE_METRICS)
        if 'cap' in ba:
            out['cap'] = v.number(f'{label} cap', ba['cap'], 0, 1e12)
    elif btype == 'draw_stop_conditions':
        cond = v.choice(f'{label} draw_stop_condition', ba.get('draw_stop_condition'),
                        tuple(reg.DRAW_STOP_CONDITIONS))
        out['draw_stop_condition'] = cond
        if cond is not None:
            needs_value = 'value' in reg.DRAW_STOP_CONDITIONS[cond]
            if needs_value and 'value' not in ba:
                v.errors.append(f'{label}: draw_stop_condition {cond} needs "value"')
            elif not needs_value and 'value' in ba:
                v.errors.append(f'{label}: draw_stop_condition {cond} takes no "value"')
            if needs_value and 'value' in ba:
                out['value'] = v.number(f'{label} value', ba['value'], 0, 1e6)
    elif btype == 'limit_schedule':
        out['limit'] = _limit(v, f'{label} limit', ba.get('limit'))
        out['deficiency_treatment'] = v.choice(f'{label} deficiency_treatment',
                                               ba.get('deficiency_treatment'),
                                               tuple(reg.DEFICIENCY_TREATMENTS))
    elif btype == 'metric_draw_stop':
        cond = ba.get('condition')
        if v.keys(f'{label} condition', cond, {'metric', 'operator', 'threshold'}):
            out['condition'] = dict(
                metric=v.choice(f'{label} condition metric', cond.get('metric'),
                                tuple(reg.DRAW_STOP_METRICS)),
                operator=v.choice(f'{label} condition operator', cond.get('operator'),
                                  reg.OPERATORS),
                threshold=v.number(f'{label} condition threshold', cond.get('threshold'),
                                   -1e9, 1e9))
        out['observation'] = v.choice(f'{label} observation', ba.get('observation'),
                                      reg.DRAW_STOP_OBSERVATIONS)
        first = ba.get('first_year')
        if v.keys(f'{label} first_year', first, {'treatment'}, {'value'}):
            treatment = v.choice(f'{label} first_year treatment', first.get('treatment'),
                                 reg.FIRST_YEAR_TREATMENTS)
            out['first_year'] = dict(treatment=treatment)
            if treatment == 'opening_value':
                if 'value' not in first:
                    v.errors.append(f'{label} first_year: opening_value needs "value"')
                else:
                    out['first_year']['value'] = v.number(f'{label} first_year value',
                                                          first['value'], -1e9, 1e9)
            elif 'value' in first:
                v.errors.append(f'{label} first_year: "value" applies only to opening_value')
        out['undefined_metric_treatment'] = v.choice(
            f'{label} undefined_metric_treatment', ba.get('undefined_metric_treatment'),
            reg.UNDEFINED_METRIC_TREATMENTS)
    return out


def _resolution(v, label, r):
    """A dependency resolution (V0.5.4): how the economic inputs were reconciled with
    the contract, tied to the economic-input fingerprint it was made for."""
    if v.schema != CONTRACT_SCHEMA_V2:
        v.errors.append(f'{label}: dependency resolutions require contract_schema_version '
                        f'"{CONTRACT_SCHEMA_V2}"')
        return
    if not v.keys(label, r, {'method', 'economic_inputs_fingerprint', 'analyst', 'reason'},
                  {'assumption'}):
        return
    method = v.choice(f'{label} method', r.get('method'), RESOLUTION_METHODS)
    fp = r.get('economic_inputs_fingerprint')
    if not (isinstance(fp, str) and SHA256.match(fp)):
        v.errors.append(f'{label}: economic_inputs_fingerprint must be a SHA-256 hex digest')
    v.text(f'{label} analyst', r.get('analyst'), allow_empty=False)
    v.text(f'{label} reason', r.get('reason'), allow_empty=False)
    if method == 'documented_assumption':
        v.text(f'{label} assumption (required for documented_assumption)',
               r.get('assumption'), allow_empty=False)
    elif 'assumption' in r:
        v.errors.append(f'{label}: "assumption" applies only to documented_assumption')


def dependency_resolved(dep, economic_inputs_fingerprint):
    """True only if the dependency carries a resolution made for EXACTLY these
    economic inputs (a resolution for other inputs does not carry over)."""
    r = dep.get('resolution')
    return (r is not None and economic_inputs_fingerprint is not None
            and r['economic_inputs_fingerprint'] == economic_inputs_fingerprint)


def _limit(v, label, x):
    """A borrowing limit: one number, or a list of yearly numbers (all >= 0)."""
    if isinstance(x, list):
        if not x:
            v.errors.append(f'{label} must not be an empty list')
        return [v.number(f'{label} year {i + 1}', item, 0, 1e12) for i, item in enumerate(x)]
    return v.number(label, x, 0, 1e12)


def _interest(v, i, ftype, label):
    if not v.keys(label, i, {'reference_rate', 'cash_spread', 'policy'},
                  {'rate_floor', 'pik_rate', 'toggle_condition', 'max_toggle_periods',
                   'when_capacity_exhausted', 'capitalization_restriction'}):
        return None
    policy = v.choice(f'{label} policy', i.get('policy'), tuple(reg.INTEREST_POLICIES))
    out = dict(reference_rate=v.choice(f'{label} reference_rate', i.get('reference_rate'),
                                       tuple(reg.REFERENCE_RATES) + ('other_benchmark',)),
               cash_spread=v.number(f'{label} cash_spread', i.get('cash_spread'), 0, 1, hi_open=True),
               rate_floor=v.number(f'{label} rate_floor', i.get('rate_floor', 0.0), 0, 1, hi_open=True),
               policy=policy)
    if policy is None:
        return out
    params = reg.INTEREST_POLICIES[policy]['parameters']
    for k in ('pik_rate', 'toggle_condition', 'max_toggle_periods', 'when_capacity_exhausted',
              'capitalization_restriction'):
        if k in i and k not in params:
            if k == 'pik_rate' and policy == 'cash_pay_only' and i[k] == 0 and \
                    not isinstance(i[k], bool):
                continue   # explicit zero PIK is consistent (and is the normalized form)
            v.errors.append(f'{label}: "{k}" does not apply to policy {policy}'
                            + (' (only 0 is accepted)' if k == 'pik_rate' else ''))
    if policy == 'cash_pay_only':
        out['pik_rate'] = 0.0
    else:
        if 'pik_rate' not in i:
            v.errors.append(f'{label}: policy {policy} needs pik_rate')
        out['pik_rate'] = v.number(f'{label} pik_rate', i.get('pik_rate', 0.0), 0, 1,
                                   lo_open=True, hi_open=True)
    if 'toggle_condition' in params:
        out['toggle_condition'] = v.choice(f'{label} toggle_condition', i.get('toggle_condition'),
                                           reg.TOGGLE_CONDITIONS)
        out['max_toggle_periods'] = v.integer(f'{label} max_toggle_periods',
                                              i.get('max_toggle_periods'), 1, 100)
    if 'when_capacity_exhausted' in params:
        out['when_capacity_exhausted'] = v.choice(
            f'{label} when_capacity_exhausted', i.get('when_capacity_exhausted'),
            reg.WHEN_CAPACITY_EXHAUSTED)
    if 'capitalization_restriction' in params:
        out['capitalization_restriction'] = v.choice(
            f'{label} capitalization_restriction', i.get('capitalization_restriction'),
            reg.CAPITALIZATION_RESTRICTIONS)
    if policy in ('pik_capitalized_within_commitment',) and ftype != 'revolver':
        v.errors.append(f'{label}: {policy} needs a facility with a commitment (revolver)')
    return out


# ------------------------------------------------------------------ covenants
COVENANT_KEYS = {'id', 'category', 'metric', 'operator', 'threshold', 'test_frequency'}
COVENANT_OPTIONAL = {'metric_definition', 'effective', 'activation_condition',
                     'grace_period_days', 'cure_period_days', 'equity_cure', 'consequences',
                     'negotiated_remedies', 'label'}


def _named_items(v, label, items, registry_map, key):
    out = []
    if not isinstance(items, list):
        v.errors.append(f'{label} must be a list')
        return out
    for n, item in enumerate(items):
        where = f'{label}[{n}]'
        if not isinstance(item, dict) or key not in item:
            v.errors.append(f'{where} must be an object with "{key}"')
            continue
        name = v.choice(f'{where} {key}', item[key], tuple(registry_map))
        if name is None:
            continue
        params = registry_map[name]
        for k in sorted(set(item) - {key} - set(params)):
            v.errors.append(f'{where}: unknown parameter "{k}" for {name}')
        for k in params:
            if k not in item:
                v.errors.append(f'{where}: {name} needs "{k}"')
            else:
                v.number(f'{where} {k}', item[k], lo=0)
        out.append({k: (float(x) if _num(x) and k != key else x) for k, x in item.items()})
    return out


def _covenant(v, c, label, years_hint=100):
    if not v.keys(label, c, COVENANT_KEYS, COVENANT_OPTIONAL):
        return None
    cid = c.get('id')
    if not (isinstance(cid, str) and ID.match(cid)):
        v.errors.append(f'{label}: id must be a short identifier, got {cid!r}')
    category = v.choice(f'{label} category', c.get('category'), reg.COVENANT_CATEGORIES)
    metric = v.choice(f'{label} metric', c.get('metric'), tuple(reg.METRICS))
    out = dict(id=cid, label=v.text(f'{label} label', c.get('label', '')), category=category,
               metric=metric,
               operator=v.choice(f'{label} operator', c.get('operator'), reg.OPERATORS),
               test_frequency=v.choice(f'{label} test_frequency', c.get('test_frequency'),
                                       tuple(reg.TEST_FREQUENCIES)))
    md = c.get('metric_definition', {'registry_definition': metric})
    if v.keys(f'{label} metric_definition', md, {'registry_definition'}, {'contract_text_ref'}):
        if md.get('registry_definition') != metric:
            v.errors.append(f'{label}: metric_definition.registry_definition must equal metric '
                            '(contract definitions that differ from the registry are unsupported '
                            'and must be raised as an issue)')
        out['metric_definition'] = dict(md)
    th = c.get('threshold')
    if _num(th):
        schedule = [dict(from_year=1, value=float(th))]
    elif isinstance(th, dict) and set(th) == {'schedule'} and isinstance(th['schedule'], list) \
            and th['schedule']:
        schedule = []
        for n, step in enumerate(th['schedule']):
            if v.keys(f'{label} threshold schedule[{n}]', step, {'from_year', 'value'}):
                schedule.append(dict(
                    from_year=v.integer(f'{label} threshold from_year', step.get('from_year'), 1, 100),
                    value=v.number(f'{label} threshold value', step.get('value'))))
        years = [s['from_year'] for s in schedule]
        if years != sorted(set(y for y in years if y is not None)) or (years and years[0] != 1):
            v.errors.append(f'{label}: threshold schedule must start at year 1 with strictly '
                            'increasing from_year')
    else:
        v.errors.append(f'{label}: threshold must be a number or {{"schedule": [...]}} '
                        '(no formulas or expressions)')
        schedule = []
    out['threshold'] = dict(schedule=schedule)
    eff = c.get('effective', {})
    if v.keys(f'{label} effective', eff, set(), {'first_test_year', 'last_test_year'}):
        first = v.integer(f'{label} first_test_year', eff.get('first_test_year', 1), 1, 100)
        last = eff.get('last_test_year')
        if last is not None:
            last = v.integer(f'{label} last_test_year', last, 1, 100)
            if first is not None and last is not None and last < first:
                v.errors.append(f'{label}: last_test_year is before first_test_year')
        out['effective'] = dict(first_test_year=first, last_test_year=last)
    act = c.get('activation_condition', {'condition': 'always'})
    if isinstance(act, dict) and 'condition' in act:
        cond = v.choice(f'{label} activation condition', act['condition'],
                        tuple(reg.ACTIVATION_CONDITIONS))
        if cond:
            for k in sorted(set(act) - {'condition'} - set(reg.ACTIVATION_CONDITIONS[cond])):
                v.errors.append(f'{label} activation_condition: unknown parameter "{k}"')
            for k in reg.ACTIVATION_CONDITIONS[cond]:
                v.number(f'{label} activation {k}', act.get(k), 0, 1)
        out['activation_condition'] = dict(act)
    else:
        v.errors.append(f'{label}: activation_condition must be {{"condition": ...}}')
    out['grace_period_days'] = v.integer(f'{label} grace_period_days', c.get('grace_period_days', 0), 0, 3650)
    out['cure_period_days'] = v.integer(f'{label} cure_period_days', c.get('cure_period_days', 0), 0, 3650)
    ec = c.get('equity_cure', {'allowed': False})
    if v.keys(f'{label} equity_cure', ec, {'allowed'},
              {'max_uses_total', 'max_consecutive', 'max_amount'}):
        v.boolean(f'{label} equity_cure allowed', ec.get('allowed'))
        if not ec.get('allowed') and set(ec) - {'allowed'}:
            v.errors.append(f'{label}: equity cure limits given but allowed is false')
        for k in ('max_uses_total', 'max_consecutive'):
            if k in ec:
                v.integer(f'{label} equity_cure {k}', ec[k], 1, 100)
        if 'max_amount' in ec:
            v.number(f'{label} equity_cure max_amount', ec['max_amount'], lo=0)
        out['equity_cure'] = dict(ec)
    cons = _named_items(v, f'{label} consequences', c.get('consequences', []), reg.CONSEQUENCES,
                        'action')
    rems = _named_items(v, f'{label} negotiated_remedies', c.get('negotiated_remedies', []),
                        reg.REMEDIES, 'remedy')
    actions = [x['action'] for x in cons]
    # Keep internal warnings, contractual covenants and events of default distinct.
    if category == 'early_warning':
        if any(a != 'notify_only' for a in actions) or rems:
            v.errors.append(f'{label}: an early_warning is internal; it may only notify '
                            '(no contractual consequences or remedies)')
        cons = cons or [dict(action='notify_only')]
    else:
        if 'notify_only' in actions:
            v.errors.append(f'{label}: notify_only is reserved for internal early warnings')
        if not cons:
            v.errors.append(f'{label}: a contractual {category} must state its consequences')
    if category == 'event_of_default' and 'event_of_default' not in actions:
        v.errors.append(f'{label}: an event_of_default rule must include the event_of_default consequence')
    if out.get('grace_period_days') and category == 'early_warning':
        v.errors.append(f'{label}: grace periods do not apply to internal early warnings')
    out['consequences'] = cons
    out['negotiated_remedies'] = rems
    return out


# ------------------------------------------------------------------ terms
TERMS_KEYS = {'facilities', 'cash_sweep', 'maturity_funding', 'maturity_shortfall_treatment'}
TERMS_OPTIONAL = {'revolver_cash_management', 'covenants', 'closing_costs_paid_from',
                  'default_remedies'}
CLOSING_SOURCES = ('opening_cash', 'sources_and_uses')          # who pays OID and fees (FEE-1)


def normalize_terms(t, v=None):
    """Validate and normalize the financial terms. Returns (terms, errors)."""
    v = v or _V()
    if not v.keys('terms', t, TERMS_KEYS, TERMS_OPTIONAL):
        return None, v.errors
    out = {}
    facilities = t.get('facilities')
    if not isinstance(facilities, list) or not facilities:
        v.errors.append('terms: facilities must be a non-empty list')
        facilities = []
    norm = [_facility(v, f, f'facility #{n + 1} ({f.get("id") if isinstance(f, dict) else "?"})')
            for n, f in enumerate(facilities)]
    ids = [f['id'] for f in norm if f]
    for dup in sorted({i for i in ids if ids.count(i) > 1}):
        v.errors.append(f'terms: duplicate facility id {dup!r}')
    # Facility ORDER is financially meaningful (revolvers are drawn in listed order,
    # METHODOLOGY Q7), so it is preserved, never sorted.
    out['facilities'] = [f for f in norm if f]
    paid = v.choice('terms closing_costs_paid_from',
                    t.get('closing_costs_paid_from', CLOSING_SOURCES[0]), CLOSING_SOURCES)
    if paid != CLOSING_SOURCES[0]:               # stored only when it is not the default
        out['closing_costs_paid_from'] = paid
    if 'default_remedies' in t:                  # RMD-1; stored only when the terms contain any
        bad = remedy_problems(t['default_remedies'], 'terms default_remedies')
        v.errors.extend(bad)
        if v.schema != CONTRACT_SCHEMA_V2:
            v.errors.append('terms default_remedies require contract_schema_version '
                            f'"{CONTRACT_SCHEMA_V2}"')
        if not bad:
            out['default_remedies'] = normalized_remedies(t['default_remedies'])
    sw = t.get('cash_sweep', {})
    if v.keys('terms cash_sweep', sw, {'method'}, {'pct', 'leverage_step_downs'}):
        method = v.choice('cash_sweep method', sw.get('method'), reg.SWEEP_METHODS)
        steps = sw.get('leverage_step_downs', [])
        if not isinstance(steps, list):
            v.errors.append('cash_sweep leverage_step_downs must be a list')
            steps = []
        for n, s in enumerate(steps):
            if v.keys(f'cash_sweep leverage_step_downs[{n}]', s, {'leverage_at_or_below', 'pct'}):
                v.number('step-down leverage_at_or_below', s.get('leverage_at_or_below'), lo=0)
                v.number('step-down pct', s.get('pct'), 0, 1)
        out['cash_sweep'] = dict(method=method,
                                 pct=v.number('cash_sweep pct', sw.get('pct', 0.0), 0, 1),
                                 leverage_step_downs=copy.deepcopy(steps))
    rcm = t.get('revolver_cash_management', {'repay_from_excess_cash': True})
    if v.keys('terms revolver_cash_management', rcm, {'repay_from_excess_cash'}):
        out['revolver_cash_management'] = dict(
            repay_from_excess_cash=v.boolean('repay_from_excess_cash', rcm.get('repay_from_excess_cash')))
    mf = t.get('maturity_funding', {})
    if v.keys('terms maturity_funding', mf, {'method'}, {'cash_contribution'}):
        cc = mf.get('cash_contribution', 0.0)
        if isinstance(cc, list):
            for x in cc:
                v.number('maturity_funding cash_contribution', x, lo=0)
            cc = [float(x) if _num(x) else x for x in cc]
        else:
            cc = v.number('maturity_funding cash_contribution', cc, lo=0)
        out['maturity_funding'] = dict(
            method=v.choice('maturity_funding method', mf.get('method'), reg.MATURITY_FUNDING_METHODS),
            cash_contribution=cc)
    out['maturity_shortfall_treatment'] = v.choice(
        'terms maturity_shortfall_treatment', t.get('maturity_shortfall_treatment'),
        reg.SHORTFALL_TREATMENTS)
    covenants = t.get('covenants', [])
    if not isinstance(covenants, list):
        v.errors.append('terms: covenants must be a list')
        covenants = []
    cnorm = [_covenant(v, c, f'covenant #{n + 1} ({c.get("id") if isinstance(c, dict) else "?"})')
             for n, c in enumerate(covenants)]
    cids = [c['id'] for c in cnorm if c]
    for dup in sorted({i for i in cids if cids.count(i) > 1}):
        v.errors.append(f'terms: duplicate covenant id {dup!r}')
    out['covenants'] = sorted([c for c in cnorm if c], key=lambda c: str(c['id']))
    return out, v.errors


# ------------------------------------------------------------------ term paths
def resolve(terms, path):
    """Resolve '/terms/facilities/<id>/interest/cash_spread' style paths.
    Facilities and covenants are addressed by id. Returns (found, value)."""
    if not isinstance(path, str) or not path.startswith('/terms/'):
        return False, None
    if path == FACILITY_ORDER_PATH:
        facilities = terms.get('facilities') if isinstance(terms, dict) else None
        if not isinstance(facilities, list):
            return False, None
        return True, [f.get('id') for f in facilities if isinstance(f, dict)]
    node = terms
    parts = path[len('/terms/'):].split('/')
    i = 0
    while i < len(parts):
        part = parts[i]
        if isinstance(node, dict) and part in ('facilities', 'covenants') and \
                isinstance(node.get(part), list) and i + 1 < len(parts):
            match = [x for x in node[part] if isinstance(x, dict) and x.get('id') == parts[i + 1]]
            if not match:
                return False, None
            node, i = match[0], i + 2
            continue
        if isinstance(node, dict) and part in node:
            node, i = node[part], i + 1
            continue
        return False, None
    return True, node


FACILITY_ORDER_PATH = '/terms/facility_order'


def flatten(obj, prefix='/terms'):
    """{path: leaf value} with facilities and covenants keyed by id (for diffs).

    Facility ORDER is financially meaningful (revolvers are drawn in listed order,
    Q7), so the terms level also gets an explicit '/terms/facility_order' leaf: the
    list of facility ids in order. A reorder therefore shows in every diff, change log
    and stray-change check (V042-R02). Covenant order has no economic meaning."""
    out = {}
    if isinstance(obj, dict):
        if prefix == '/terms' and isinstance(obj.get('facilities'), list):
            out[FACILITY_ORDER_PATH] = [f.get('id') for f in obj['facilities']
                                        if isinstance(f, dict)]
        for k, val in obj.items():
            if k in ('facilities', 'covenants') and isinstance(val, list):
                for item in val:
                    out.update(flatten(item, f'{prefix}/{k}/{item.get("id")}'))
            else:
                out.update(flatten(val, f'{prefix}/{k}'))
    else:
        out[prefix] = obj
    return out


# ------------------------------------------------------------------ document
def normalize_document(doc):
    """Validate a full contract document; return the normalized copy or raise."""
    v = _V(doc.get('contract_schema_version') if isinstance(doc, dict) and
           doc.get('contract_schema_version') in CONTRACT_SCHEMA_VERSIONS
           else CONTRACT_SCHEMA_VERSION)
    if not v.keys('contract', doc, {'contract_schema_version', 'contract_id', 'version', 'terms'},
                  TOP_KEYS - {'contract_schema_version', 'contract_id', 'version', 'terms'}):
        raise ContractValidationError(v.errors)
    if doc.get('contract_schema_version') not in CONTRACT_SCHEMA_VERSIONS:
        v.errors.append('contract_schema_version must be one of '
                        + ', '.join(f'"{x}"' for x in CONTRACT_SCHEMA_VERSIONS))
    cid = doc.get('contract_id')
    if not (isinstance(cid, str) and ID.match(cid)):
        v.errors.append(f'contract_id must be a short identifier, got {cid!r}')
    ver = doc.get('version', {})
    version = {}
    if v.keys('version', ver, {'number', 'context'},
              {'parent_version_fingerprint', 'effective_year', 'description', 'change_log',
               'open_dependencies'}):
        version['number'] = v.integer('version number', ver.get('number'), 1, 10**6)
        parent = ver.get('parent_version_fingerprint')
        if parent is not None and not (isinstance(parent, str) and SHA256.match(parent)):
            v.errors.append('version parent_version_fingerprint must be a SHA-256 hex digest or null')
        if version['number'] == 1 and parent is not None:
            v.errors.append('version 1 cannot have a parent')
        if version['number'] and version['number'] > 1 and parent is None:
            v.errors.append('versions after 1 must name their parent_version_fingerprint')
        version['parent_version_fingerprint'] = parent
        context = v.choice('version context', ver.get('context'), ('origination', 'amendment'))
        version['context'] = context
        eff = ver.get('effective_year')
        if context == 'amendment':
            eff = v.integer('version effective_year (required for amendments)', eff, 1, 100)
        elif eff is not None:
            v.errors.append('effective_year applies to amendments only')
        version['effective_year'] = eff
        version['description'] = v.text('version description', ver.get('description', ''))
        version['change_log'] = copy.deepcopy(ver.get('change_log', []))
        version['open_dependencies'] = copy.deepcopy(ver.get('open_dependencies', []))
        for n, dep in enumerate(version['open_dependencies']):
            if v.keys(f'open_dependencies[{n}]', dep, {'id', 'kind', 'description'},
                      {'change', 'resolution'}) and 'resolution' in dep:
                _resolution(v, f'open_dependencies[{n}] resolution', dep['resolution'])
    terms, _ = normalize_terms(doc.get('terms', {}), v)

    documents = doc.get('documents', [])
    doc_ids = set()
    if not isinstance(documents, list):
        v.errors.append('documents must be a list')
        documents = []
    for n, d in enumerate(documents):
        if v.keys(f'documents[{n}]', d, {'document_id', 'document_type', 'version', 'sha256'},
                  {'title'}):
            if d.get('document_id') in doc_ids:
                v.errors.append(f'documents: duplicate document_id {d.get("document_id")!r}')
            doc_ids.add(d.get('document_id'))
            v.choice(f'documents[{n}] document_type', d.get('document_type'), DOCUMENT_TYPES)
            v.text(f'documents[{n}] version', d.get('version'), allow_empty=False)
            if not (isinstance(d.get('sha256'), str) and SHA256.match(d['sha256'])):
                v.errors.append(f'documents[{n}] sha256 must be a lowercase SHA-256 hex digest')

    def path_ok(label, path, allow_missing=False):
        if terms is None:
            return
        found, _ = resolve(terms, path)
        if not found and not allow_missing:
            v.errors.append(f'{label}: term_path {path!r} does not resolve to a contract term')

    provenance = doc.get('provenance', [])
    prov_ids = set()
    for n, p in enumerate(provenance if isinstance(provenance, list) else []):
        label = f'provenance[{n}]'
        if v.keys(label, p, {'id', 'term_path', 'document_id', 'text', 'analyst_confirmed'},
                  {'page', 'section', 'extraction_confidence', 'interpretation', 'confirmed_by',
                   'superseded_in_version'}):
            if p.get('id') in prov_ids:
                v.errors.append(f'{label}: duplicate id {p.get("id")!r}')
            prov_ids.add(p.get('id'))
            if p.get('superseded_in_version') is None:
                path_ok(label, p.get('term_path'))
            else:
                v.integer(f'{label} superseded_in_version', p['superseded_in_version'], 2, 10 ** 6)
            if p.get('document_id') not in doc_ids:
                v.errors.append(f'{label}: unknown document_id {p.get("document_id")!r}')
            v.text(f'{label} text', p.get('text'), allow_empty=False)
            v.boolean(f'{label} analyst_confirmed', p.get('analyst_confirmed'))
            if 'page' in p:
                v.integer(f'{label} page', p['page'], 1, 100000)
            if 'extraction_confidence' in p:
                v.number(f'{label} extraction_confidence', p['extraction_confidence'], 0, 1)
    if not isinstance(provenance, list):
        v.errors.append('provenance must be a list')

    issues = doc.get('issues', [])
    for n, i in enumerate(issues if isinstance(issues, list) else []):
        label = f'issues[{n}]'
        if v.keys(label, i, {'id', 'term_path', 'kind', 'material', 'status', 'description'},
                  {'resolution', 'superseded_in_version'}):
            kind = v.choice(f'{label} kind', i.get('kind'), ('missing', 'ambiguous', 'unsupported'))
            if i.get('superseded_in_version') is None:
                path_ok(label, i.get('term_path'), allow_missing=kind == 'missing')
            else:
                # The term was changed or removed by a later version. The issue is kept;
                # an open material issue still blocks execution until explicitly resolved.
                v.integer(f'{label} superseded_in_version', i['superseded_in_version'], 2, 10 ** 6)
            v.boolean(f'{label} material', i.get('material'))
            status = v.choice(f'{label} status', i.get('status'), ('open', 'resolved'))
            v.text(f'{label} description', i.get('description'), allow_empty=False)
            if status == 'resolved':
                v.text(f'{label} resolution (required when resolved)', i.get('resolution'),
                       allow_empty=False)
    overrides = doc.get('overrides', [])
    for n, o in enumerate(overrides if isinstance(overrides, list) else []):
        label = f'overrides[{n}]'
        if v.keys(label, o, {'term_path', 'original_value', 'value', 'reason', 'analyst'}):
            v.text(f'{label} reason', o.get('reason'), allow_empty=False)
            v.text(f'{label} analyst', o.get('analyst'), allow_empty=False)
            if terms is not None:
                found, current = resolve(terms, o.get('term_path'))
                if not found:
                    v.errors.append(f'{label}: term_path does not resolve')
                elif current != o.get('value'):
                    v.errors.append(f'{label}: the normalized term value {current!r} does not '
                                    f'equal the override value {o.get("value")!r}')
    if v.errors:
        raise ContractValidationError(v.errors)
    return dict(contract_schema_version=v.schema, contract_id=cid,
                version=version, terms=terms,
                documents=sorted(copy.deepcopy(documents), key=lambda d: d['document_id']),
                provenance=sorted(copy.deepcopy(provenance), key=lambda p: p['id']),
                issues=sorted(copy.deepcopy(issues), key=lambda i: i['id']),
                overrides=copy.deepcopy(overrides))


# ------------------------------------------------------------------ execution support
def unsupported_terms(normalized):
    """Reasons why the CURRENT engine cannot execute this contract (empty = executable,
    apart from covenants and dependencies, which are reported separately)."""
    reasons = []
    terms = normalized['terms']
    for f in terms['facilities']:
        fid, i = f['id'], f['interest']
        if not reg.policy_supported(i['policy'], f['type']):
            why = ('owner decision R1: revolver PIK is a temporary supported-feature limitation'
                   if f['type'] == 'revolver' and i['policy'] == 'scheduled_pik'
                   else 'policy specified (docs/PIK_POLICIES_SPEC.md) but not implemented')
            reasons.append(f'facility {fid}: interest policy {i["policy"]} on a {f["type"]} '
                           f'is not supported ({why})')
        if not reg.REFERENCE_RATES.get(i['reference_rate'], False):
            reasons.append(f'facility {fid}: reference rate {i["reference_rate"]} is not supported '
                           '(only the scenario reference rate path)')
        if f['fees']['amendment_fee_pct'] > 0:
            reasons.append(f'facility {fid}: amendment fees are not modeled (V0.8)')
        reasons.extend(_availability_reasons(f))
    if terms['cash_sweep']['leverage_step_downs']:
        reasons.append('cash sweep leverage step-downs are not supported')
    if normalized['version']['context'] == 'amendment':
        reasons.append(f'version is a contractual amendment effective in year '
                       f'{normalized["version"]["effective_year"]}: mid-investment amendments '
                       'cannot be executed yet (V0.8)')
    for issue in normalized['issues']:
        if issue['status'] == 'open' and issue['material']:
            reasons.append(f'open material {issue["kind"]} issue {issue["id"]} at '
                           f'{issue["term_path"]}: {issue["description"]}')
    return reasons


def _availability_reasons(f):
    """Why a facility's borrowing availability cannot be executed (empty = executable)."""
    fid, ba = f['id'], f['borrowing_availability']
    btype = ba['type']
    if not reg.BORROWING_AVAILABILITY[btype]['supported']:
        return [f'facility {fid}: borrowing availability {btype} is not supported (borrowing '
                'bases, collateral eligibility and covenant-linked draw stops are outside the '
                'approved F2 scope)']
    reasons = []
    if btype == 'limit_schedule' and not reg.DEFICIENCY_TREATMENTS[ba['deficiency_treatment']]:
        reasons.append(f'facility {fid}: deficiency treatment {ba["deficiency_treatment"]} is '
                       'not supported (only no_new_draws_only; mandatory prepayments are not '
                       'modelled)')
    if btype == 'metric_draw_stop' and not reg.DRAW_STOP_METRICS[ba['condition']['metric']]:
        reasons.append(f'facility {fid}: draw-stop metric {ba["condition"]["metric"]} is not '
                       'supported (liquidity includes availability itself: circular)')
    if btype != 'full_commitment' and f['replacement'].get('renew'):
        reasons.append(f'facility {fid}: renewal of a revolver with restricted availability is '
                       'not supported (the replacement\'s availability would be unspecified)')
    return reasons


def covenant_execution_notes(normalized):
    """Why each covenant cannot be executed now (all of them, until V0.7), including
    explicit timing mismatches with the annual engine."""
    notes = []
    for c in normalized['terms']['covenants']:
        why = [f'covenant execution is not implemented before {reg.COVENANT_EXECUTION_MILESTONE}']
        if reg.TEST_FREQUENCIES[c['test_frequency']] > 1:
            why.append(f'{c["test_frequency"]} testing cannot be represented by the '
                       f'{reg.ENGINE_TIME_RESOLUTION} engine (not approximated)')
        for k in ('grace_period_days', 'cure_period_days'):
            if 0 < c[k] < 365:
                why.append(f'{k} of {c[k]} days is shorter than the {reg.ENGINE_TIME_RESOLUTION} '
                           'engine period (not approximated)')
        notes.append(dict(covenant_id=c['id'], category=c['category'], reasons=why))
    return notes
