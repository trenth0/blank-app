"""Financing structures (layer B): Deal A (baseline) and Deal B (alternative).

A deal is a JSON-able dict edited through facility tables and forms. This module maps it,
deterministically and without filling gaps, to the backend's own formats:

* ``financing(deal)``           V0.3 financing block (validated by credit_engine);
* ``timing_document(...)``      V065-CONTRACT-3 dated timing terms (blocks only where the
                                financial terms need them, as the backend requires);
* ``baseline_version(...)``     contract version 1 of Deal A (financing_to_contract);
* ``derive_alternative(...)``   Deal B as a CHILD version of Deal A, built with the typed
                                change requests (set_facility_term / set_interest_provision),
                                grouped by facility provision, so the accepted attribution can
                                use the same groups; a structure that cannot be expressed that
                                way becomes one replace_structure change (not attributable).

Economic dependencies (e.g. different opening debt proceeds) are raised by the backend and
are resolved only with an explicit analyst resolution; opening cash, equity or uses are
never adjusted here. Unsupported provisions (covenants, collateral, cure rights...) are kept
as information only and are never executed.
"""
import copy
import datetime as _dt
import math
import numbers
import re
from decimal import Decimal

from credit_engine.comparison.attribution import ChangeGroup, _build
from credit_engine.contracts import financing_to_contract
from credit_engine.contracts.changes import ChangeRequest, apply_change
from credit_engine.contracts.schema import flatten
from credit_engine.remedies import KINDS as REMEDY_KINDS
from credit_engine.remedies import LABELS as REMEDY_LABELS
from credit_engine.remedies import problems as remedy_problems
from credit_engine.timing.contract_time import ContractTiming
from credit_engine.timing.identity import fingerprint
from credit_engine.timing.ledger import CONVENTION_TEXT, EXECUTION_CONVENTIONS
from credit_engine.validation import AssumptionError, validate_financing

CONTRACT_ID = 'workspace_deal'
DAY_COUNTS = ('ACT/360', 'ACT/365F', '30/360')

# facility table columns: (key, label, unit, applies_to)
FACILITY_FIELDS = (
    ('id', 'Facility id', 'text', 'all'),
    ('label', 'Label', 'text', 'all'),
    ('type', 'Type', 'term_loan | revolver', 'all'),
    ('opening_principal', 'Funded principal at closing', 'USD m', 'all'),
    ('commitment', 'Revolver commitment', 'USD m', 'revolver'),
    ('cash_spread', 'Cash interest spread', 'decimal', 'all'),
    ('rate_floor', 'Reference rate floor', 'decimal', 'all'),
    ('pik_rate', 'Scheduled PIK rate', 'decimal', 'term_loan'),
    ('amortization_pct', 'Amortization (% original / year)', 'decimal', 'term_loan'),
    ('maturity_years', 'Maturity (years after closing)', 'years', 'all'),
    ('repayment_priority', 'Repayment priority', 'rank', 'all'),
    ('recovery_priority', 'Recovery priority', 'rank', 'all'),
    ('commitment_fee', 'Commitment fee (undrawn)', 'decimal', 'revolver'),
    ('oid_pct', 'Original issue discount', 'decimal', 'term_loan'),
    ('upfront_fee_pct', 'Upfront fee', 'decimal', 'all'),
    ('lender_share', 'Lender participation', 'decimal', 'all'),
    ('sweep_eligible', 'Cash sweep eligible', 'bool', 'all'),
    ('day_count', 'Day count', '|'.join(DAY_COUNTS), 'all'),
    ('interest_frequency_months', 'Interest payment frequency', 'months', 'all'),
    ('reset_frequency_months', 'Rate reset frequency', 'months', 'all'),
    ('replacement_renew', 'Revolver renews at maturity', 'bool', 'revolver'),
    ('replacement_commitment', 'Renewal commitment', 'USD m', 'revolver'),
    ('replacement_spread', 'Renewal spread', 'decimal', 'revolver'),
    ('replacement_commitment_fee', 'Renewal commitment fee', 'decimal', 'revolver'),
    ('replacement_term_years', 'Renewal term', 'years', 'revolver'),
    ('replacement_lender_share', 'Lender share of replacement', 'decimal', 'all'),
)
STRUCTURE_FIELDS = (
    ('sweep_method', 'Cash sweep method', 'excess_cash_flow | cash_balance | none'),
    ('sweep_pct', 'Cash sweep percentage', 'decimal'),
    ('repay_revolver_from_excess_cash', 'Repay revolver from excess cash', 'bool'),
    ('maturity_funding_method', 'Maturity funding', 'refinancing_first | cash_first | '
                                                     'specified_cash'),
    ('maturity_shortfall_treatment', 'Maturity shortfall treatment',
     'all_or_nothing | partial_closing'),
    ('closing_costs_paid_from', 'OID and fees paid from', 'opening_cash | sources_and_uses'),
)
# Blank means none (OID, upfront fee) or the default (paid from opening cash). They are never
# reported as missing, and a deal without them keeps its identity.
OPTIONAL_FIELDS = ('oid_pct', 'upfront_fee_pct', 'closing_costs_paid_from')
TIMING_FIELDS = (
    ('reporting_frequency_months', 'Financial statement frequency', 'months'),
    ('reporting_lag_days', 'Statement release lag', 'days'),
    ('sweep_measurement_frequency_months', 'Sweep measurement frequency', 'months'),
    ('sweep_payment_lag_days', 'Sweep payment lag', 'days'),
)


# ------------------------------------------------------------------ display units
# The backend stores rates as decimals (0.045 = 4.5%). The interface shows margins and
# fees in basis points and shares in percent, converted EXACTLY (decimal arithmetic, no
# float drift) in both directions.
DISPLAY = {
    'cash_spread': ('bps', 10000), 'rate_floor': ('bps', 10000), 'pik_rate': ('bps', 10000),
    'commitment_fee': ('bps', 10000), 'replacement_spread': ('bps', 10000),
    'replacement_commitment_fee': ('bps', 10000),
    'amortization_pct': ('% of original per year', 100), 'lender_share': ('%', 100),
    'replacement_lender_share': ('%', 100), 'sweep_pct': ('%', 100),
    'oid_pct': ('%', 100), 'upfront_fee_pct': ('%', 100),
    'pik_toggle_premium': ('bps', 10000), 'maturity_extension_margin': ('bps', 10000),
    'principal_deferral_fee_pct': ('%', 100), 'maturity_extension_fee_pct': ('%', 100),
}


def _scaled(v, factor, multiply):
    if v is None:
        return None
    if isinstance(v, str):
        v = v.strip()
        if v == '':
            return None
        try:
            v = float(v)
        except ValueError:
            raise DealError([f'{v!r} is not a number']) from None
    if not _isreal(v):
        raise DealError([f'{v!r} is not a finite number'])
    d = Decimal(str(float(v)))
    return float(d * factor if multiply else d / factor)


def bps_to_decimal(bps):
    """Basis points to the backend decimal: 450 -> 0.045 (exact)."""
    return _scaled(bps, 10000, False)


def decimal_to_bps(x):
    return _scaled(x, 10000, True)


def to_display(key, value):
    """Backend value -> displayed value in the field's display unit (identity if none)."""
    return _scaled(value, DISPLAY[key][1], True) if key in DISPLAY else value


def from_display(key, shown):
    """Displayed value -> backend value. Non-finite or non-numeric input is refused."""
    return _scaled(shown, DISPLAY[key][1], False) if key in DISPLAY else shown


def display_unit(key, default=''):
    return DISPLAY[key][0] if key in DISPLAY else default


class DealError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('financing structure is not valid:\n  - ' + '\n  - '.join(self.problems))


def synthetic_deal_a():
    """The shipped synthetic structure (assumptions.json) with illustrative dated terms."""
    fac = [
        dict(id='revolver', label='Super senior revolving credit facility', type='revolver',
             opening_principal=0.0, commitment=25.0, cash_spread=0.04, rate_floor=0.0,
             pik_rate=0.0, amortization_pct=0.0, maturity_years=5, repayment_priority=1,
             recovery_priority=1, commitment_fee=0.00375, lender_share=0.0, sweep_eligible=True,
             day_count='ACT/360', interest_frequency_months=3, reset_frequency_months=3,
             replacement_renew=True, replacement_commitment=25.0, replacement_spread=0.0425,
             replacement_commitment_fee=0.00375, replacement_term_years=5,
             replacement_lender_share=0.0),
        dict(id='first_lien_tl', label='First lien term loan', type='term_loan',
             opening_principal=200.0, commitment=None, cash_spread=0.045, rate_floor=0.005,
             pik_rate=0.0, amortization_pct=0.01, maturity_years=6, repayment_priority=2,
             recovery_priority=1, commitment_fee=0.0, lender_share=0.10, sweep_eligible=True,
             day_count='ACT/360', interest_frequency_months=3, reset_frequency_months=3,
             replacement_renew=None, replacement_commitment=None, replacement_spread=None,
             replacement_commitment_fee=None, replacement_term_years=None,
             replacement_lender_share=0.0),
        dict(id='second_lien_tl', label='Second lien term loan (cash + PIK)', type='term_loan',
             opening_principal=50.0, commitment=None, cash_spread=0.065, rate_floor=0.005,
             pik_rate=0.02, amortization_pct=0.0, maturity_years=7, repayment_priority=3,
             recovery_priority=2, commitment_fee=0.0, lender_share=0.0, sweep_eligible=False,
             day_count='ACT/360', interest_frequency_months=3, reset_frequency_months=3,
             replacement_renew=None, replacement_commitment=None, replacement_spread=None,
             replacement_commitment_fee=None, replacement_term_years=None,
             replacement_lender_share=0.0)]
    return dict(deal_id='deal_a', name='Deal A - baseline', source='synthetic_example',
                facilities=fac,
                structure=dict(sweep_method='excess_cash_flow', sweep_pct=0.5,
                               repay_revolver_from_excess_cash=True,
                               maturity_funding_method='refinancing_first',
                               maturity_shortfall_treatment='all_or_nothing'),
                timing=dict(reporting_frequency_months=3, reporting_lag_days=45,
                            sweep_measurement_frequency_months=12, sweep_payment_lag_days=90),
                information_only=[], dependency_resolutions={})


def copy_deal(deal, deal_id='deal_b', name='Deal B - alternative'):
    d = copy.deepcopy(deal)
    d.update(deal_id=deal_id, name=name, source='copied from ' + deal.get('deal_id', 'deal'))
    d['dependency_resolutions'] = {}
    return d


def blank_facility(fid, ftype='term_loan'):
    """A new facility row: every value missing (None) except id and type."""
    row = {k: None for k, _, _, _ in FACILITY_FIELDS if k not in OPTIONAL_FIELDS}
    row.update(id=fid, type=ftype)
    return row


_FACILITY_ID = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_-]{0,40}$')


def add_facility(deal, fid, ftype):
    """Append an EMPTY facility row (every value missing): nothing is defaulted."""
    fid = (fid or '').strip()
    if not _FACILITY_ID.match(fid):
        raise DealError(['facility id: letters, digits, "_" or "-" (1-41 characters, no '
                         'spaces)'])
    if ftype not in ('term_loan', 'revolver'):
        raise DealError(['facility type must be term_loan or revolver'])
    if any(f['id'] == fid for f in deal['facilities']):
        raise DealError([f'a facility with id {fid!r} already exists'])
    deal['facilities'].append(blank_facility(fid, ftype))
    return fid


def remove_facility(deal, fid):
    n = len(deal['facilities'])
    deal['facilities'] = [f for f in deal['facilities'] if f['id'] != fid]
    if len(deal['facilities']) == n:
        raise DealError([f'no facility {fid!r}'])


def duplicate_facility(deal, fid, new_id=None):
    """Copy one facility row (all its values) under a new unique id."""
    src = next((f for f in deal['facilities'] if f['id'] == fid), None)
    if src is None:
        raise DealError([f'no facility {fid!r}'])
    ids = {f['id'] for f in deal['facilities']}
    if not new_id:
        n = 2
        while f'{fid}_copy{n if n > 2 else ""}' in ids:
            n += 1
        new_id = f'{fid}_copy{n if n > 2 else ""}'
    new_id = new_id.strip()
    if not _FACILITY_ID.match(new_id) or new_id in ids:
        raise DealError([f'{new_id!r} is not a valid unused facility id'])
    row = copy.deepcopy(src)
    row.update(id=new_id, label=f'{src.get("label") or fid} (copy)')
    deal['facilities'].insert(deal['facilities'].index(src) + 1, row)
    return new_id


def table_header(key):
    """Column header of the facility table: label and DISPLAY unit (bps, %, USD m...)."""
    for k, label, unit, _ in FACILITY_FIELDS:
        if k == key:
            return f'{label} [{display_unit(k, unit)}]'
    raise KeyError(key)


def to_table(deal):
    """Facility rows as table records (display units, bps/percent converted exactly)."""
    out = []
    for f in deal['facilities']:
        out.append({table_header(k): (to_display(k, f.get(k)) if f.get(k) is not None else None)
                    for k, _, _, _ in FACILITY_FIELDS})
    return out


def from_table(records):
    """Table records -> facility rows (backend units). Cleared cells become None (missing);
    nothing is truncated or coerced: whole-number columns keep a non-integral entry so the
    strict validators refuse it with a message."""
    inv = {table_header(k): k for k, _, _, _ in FACILITY_FIELDS}
    units = {k: u for k, _, u, _ in FACILITY_FIELDS}
    rows = []
    for rec in records:
        row = {}
        for h, v in rec.items():
            k = inv[h]
            if v is None or (not isinstance(v, str) and not _isbool(v) and
                             isinstance(v, float) and math.isnan(v)) or type(v).__name__ == 'NAType':
                row[k] = None
            elif k in DISPLAY:
                row[k] = from_display(k, v)
            elif units[k] in ('years', 'months', 'rank'):
                row[k] = int(v) if _isreal(v) and float(v).is_integer() else v
            elif units[k] == 'bool':
                row[k] = bool(v) if _isbool(v) else v
            elif units[k] == 'USD m':
                row[k] = float(v) if _isreal(v) else v
            else:
                row[k] = v if isinstance(v, str) else str(v)
        for k in OPTIONAL_FIELDS:
            if row.get(k, 0) is None:
                del row[k]
        rows.append(row)
    return rows


def missing_fields(deal):
    out = []
    if not deal['facilities']:
        out.append('at least one facility')
    ids = [f.get('id') for f in deal['facilities']]
    if len(set(ids)) != len(ids):
        out.append('facility ids must be unique')
    for f in deal['facilities']:
        for k, label, _, applies in FACILITY_FIELDS:
            if applies not in ('all', f.get('type')):
                continue
            if k.startswith('replacement_') and k != 'replacement_lender_share':
                if not f.get('replacement_renew') and k != 'replacement_renew':
                    continue
            if k == 'label' or k in OPTIONAL_FIELDS:
                continue
            if f.get(k) is None or f.get(k) == '':
                out.append(f'{f.get("id")}: {label}')
    for k, label, _ in STRUCTURE_FIELDS:
        if k not in OPTIONAL_FIELDS and deal['structure'].get(k) is None:
            out.append(f'structure: {label}')
    for k, label, _ in TIMING_FIELDS:
        if deal['timing'].get(k) is None:
            out.append(f'timing: {label}')
    return out


def _isbool(x):
    return isinstance(x, bool) or type(x).__name__ == 'bool_'


def _isreal(x):
    return isinstance(x, numbers.Real) and not _isbool(x) and math.isfinite(float(x))


def _isint(x):
    return _isreal(x) and float(x).is_integer()


def type_problem(unit, v):
    """None if `v` is a valid raw value for the field unit (no coercion of any kind:
    'false' is not False, 1.9 is not 1, NaN/inf are not numbers), else a message."""
    if v is None:
        return None
    if unit in ('bool',):
        return None if _isbool(v) else 'must be true or false'
    if unit in ('years', 'months', 'rank'):
        return None if _isint(v) and v >= 1 else 'must be a whole number >= 1'
    if unit == 'days':
        return None if _isint(v) and v >= 0 else 'must be a whole number >= 0'
    if unit in ('USD m', 'decimal'):
        if not _isreal(v):
            return 'must be a finite number'
        return None if v >= 0 else 'must not be negative'
    if unit == 'text':
        return None if isinstance(v, str) else 'must be text'
    if unit in ('term_loan | revolver',):
        return None if v in ('term_loan', 'revolver') else 'must be term_loan or revolver'
    if '|' in unit:                                   # enumerations written 'a|b|c'
        opts = [o.strip() for o in unit.split('|')]
        return None if v in opts else f'must be one of {", ".join(opts)}'
    return None


def check_deal_shape(d):
    """Strict structural and type validation of a deal dict (imports, restores): known
    keys only, every value of its unit's exact raw type. Raises DealError."""
    probs = []
    keys = {'deal_id', 'name', 'source', 'facilities', 'structure', 'timing',
            'information_only', 'dependency_resolutions'}
    if not isinstance(d, dict):
        raise DealError(['the deal must be an object'])
    extra, miss = sorted(set(d) - keys - {'timing_notes'}), sorted(keys - set(d))
    if extra or miss:
        probs.append(f'deal keys: unexpected {extra}, missing {miss}')
    fk = {k: u for k, _, u, _ in FACILITY_FIELDS}
    if not isinstance(d.get('facilities'), list):
        probs.append('facilities must be a list')
    for f in d.get('facilities') or []:
        if not isinstance(f, dict):
            probs.append('every facility must be an object')
            continue
        if set(f) - set(fk):
            probs.append(f'{f.get("id")}: unknown facility fields {sorted(set(f) - set(fk))}')
        for k, v in f.items():
            if k in fk and (m := type_problem(fk[k], v)):
                probs.append(f'{f.get("id")}: {k} {m} (got {v!r})')
    for part, spec in (('structure', STRUCTURE_FIELDS), ('timing', TIMING_FIELDS)):
        sub = d.get(part)
        if not isinstance(sub, dict):
            probs.append(f'{part} must be an object')
            continue
        known = {k: u for k, _, u in spec}
        if part == 'structure' and 'default_remedies' in sub:         # RMD-1, its own rules
            probs += remedy_problems(sub['default_remedies'], 'default remedies')
            sub = {k: v for k, v in sub.items() if k != 'default_remedies'}
        if set(sub) - set(known):
            probs.append(f'{part}: unknown fields {sorted(set(sub) - set(known))}')
        for k, v in sub.items():
            if k in known and (m := type_problem(known[k], v)):
                probs.append(f'{part}: {k} {m} (got {v!r})')
    if not isinstance(d.get('information_only', []), list):
        probs.append('information_only must be a list')
    if probs:
        raise DealError(probs)
    return d


def financing(deal):
    """V0.3 financing block of the deal (validated by credit_engine). Values are converted
    only if they are already of the exact type (no truncation, no truthiness): anything
    else is refused before the backend sees it."""
    miss = missing_fields(deal)
    if miss:
        raise DealError([f'missing: {m}' for m in miss])
    check_deal_shape(deal)
    s = deal['structure']
    probs = []

    def num(v, where):
        if _isreal(v):
            return float(v)
        probs.append(f'{where}: {v!r} is not a finite number')
        return 0.0

    def whole(v, where):
        if _isint(v):
            return int(v)
        probs.append(f'{where}: {v!r} is not a whole number')
        return 0

    def flag(v, where):
        if _isbool(v):
            return bool(v)
        probs.append(f'{where}: {v!r} is not true/false')
        return False

    facs = []
    for f in deal['facilities']:
        w = str(f['id'])
        rev = f['type'] == 'revolver'
        d = dict(id=w, label=str(f.get('label') or f['id']), type=f['type'],
                 opening_principal=num(f['opening_principal'], f'{w} principal'),
                 cash_spread=num(f['cash_spread'], f'{w} spread'),
                 rate_floor=num(f['rate_floor'], f'{w} floor'),
                 maturity_year=whole(f['maturity_years'], f'{w} maturity'),
                 repayment_priority=whole(f['repayment_priority'], f'{w} repayment priority'),
                 recovery_priority=whole(f['recovery_priority'], f'{w} recovery priority'),
                 lender_share=num(f['lender_share'], f'{w} lender share'),
                 sweep_eligible=flag(f['sweep_eligible'], f'{w} sweep eligible'))
        for k in ('oid_pct', 'upfront_fee_pct'):
            if f.get(k):
                d[k] = num(f[k], f'{w} {k}')
        if rev:
            d['commitment'] = num(f['commitment'], f'{w} commitment')
            d['commitment_fee'] = num(f['commitment_fee'], f'{w} commitment fee')
            rep = dict(lender_share=num(f['replacement_lender_share'], f'{w} replacement share'),
                       renew=flag(f['replacement_renew'], f'{w} renewal'))
            if rep['renew']:
                rep.update(commitment=num(f['replacement_commitment'], f'{w} renewal commitment'),
                           spread=num(f['replacement_spread'], f'{w} renewal spread'),
                           commitment_fee=num(f['replacement_commitment_fee'],
                                              f'{w} renewal fee'),
                           term_years=whole(f['replacement_term_years'], f'{w} renewal term'))
            d['replacement'] = rep
        else:
            d['amortization_pct'] = num(f['amortization_pct'], f'{w} amortization')
            pik = num(f['pik_rate'], f'{w} PIK')
            if pik > 0:
                d['pik_rate'] = pik
            d['replacement'] = dict(lender_share=num(f['replacement_lender_share'],
                                                     f'{w} replacement share'))
        facs.append(d)
    fin = dict(cash_sweep=dict(method=s['sweep_method'], pct=num(s['sweep_pct'], 'sweep pct')),
               repay_revolver_from_excess_cash=flag(s['repay_revolver_from_excess_cash'],
                                                    'repay revolver'),
               maturity_funding=dict(method=s['maturity_funding_method']),
               maturity_shortfall_treatment=s['maturity_shortfall_treatment'],
               facilities=facs)
    if s.get('closing_costs_paid_from') not in (None, 'opening_cash'):
        fin['closing_costs_paid_from'] = s['closing_costs_paid_from']
    if s.get('default_remedies'):
        fin['default_remedies'] = {k: dict(v) for k, v in s['default_remedies'].items()}
    if probs:
        raise DealError(probs)
    return fin


def validate(deal, horizon_years):
    fin = financing(deal)
    try:
        validate_financing(fin, horizon_years)
    except AssumptionError as e:
        raise DealError(e.errors) from None
    return fin


def maturity_date(closing, years):
    """Closing-date anniversary after a WHOLE number of years (D-WS4). A 29 February
    closing is refused: its anniversary in a common year is ambiguous and is never guessed."""
    if not _isint(years) or years < 1:
        raise DealError([f'maturity must be a whole number of years >= 1 (got {years!r})'])
    try:
        c = _dt.date.fromisoformat(closing)
    except (TypeError, ValueError):
        raise DealError([f'closing date {closing!r} is not a valid ISO date']) from None
    if (c.month, c.day) == (2, 29):
        raise DealError(['closing date 29 February: the anniversary maturity date in a '
                         'non-leap year is ambiguous (28 February or 1 March); choose a '
                         'different convention explicitly - refused rather than guessed'])
    return c.replace(year=c.year + int(years)).isoformat()


def _sched(freq, anchor):
    return dict(frequency_months=int(freq), anchor=anchor, roll='same_day', first_stub='none',
                final_stub='none')


def identity_view(deal):
    """The deal as it enters identities: clause text of information-only provisions is
    replaced by its SHA-256 (so redacted and unredacted exports share one identity)."""
    from . import redaction
    d = copy.deepcopy(deal)
    for x in d.get('information_only') or []:
        for k in ('text', 'value'):
            if isinstance(x.get(k), str):
                x[k] = redaction.ref(x[k])
    return d


def derived_timing_terms(deal, closing):
    """The dated-timing assumptions the workspace DERIVES from the deal's tenor and
    frequencies (they are not separate inputs and are not stated by a document unless the
    document says so). Shown to the analyst; for any non-synthetic deal they must be
    accepted explicitly before a run (see WorkspaceSession.accept_timing)."""
    rows = []

    def add(fac, term, value, basis):
        rows.append(dict(facility=fac, term=term, value=value, basis=basis))

    add('(all)', 'Funding date', closing, 'equals the closing date')
    add('(all)', 'Business-day adjustment', 'unadjusted; no holiday calendar',
        'payment dates fall on calendar dates, weekends and holidays are not adjusted')
    for f in deal.get('facilities', []):
        fid = f.get('id')
        try:
            mat = maturity_date(closing, f.get('maturity_years'))
        except DealError as e:
            add(fid, 'Maturity date', 'REFUSED: ' + '; '.join(e.problems), 'anniversary rule')
            continue
        fm = f.get('interest_frequency_months')
        add(fid, 'Maturity date', mat, f'closing-date anniversary after {f.get("maturity_years")} '
            'whole years (not a separately stated calendar date)')
        add(fid, 'Interest payment dates', f'every {fm} months, same day of month as the '
            f'maturity date ({mat})', 'anchored on the maturity date, no stub periods')
        add(fid, 'Rate reset', f'in advance, no lookback, every '
            f'{f.get("reset_frequency_months")} months', 'reset at the start of each period')
        if (f.get('commitment_fee') or 0) > 0:
            add(fid, 'Commitment-fee payment dates', f'same as interest ({fm} months)',
                'fee payment frequency equals interest payment frequency')
        if (f.get('amortization_pct') or 0) > 0:
            add(fid, 'Amortization payment dates', f'same as interest ({fm} months)',
                'amortization payment frequency equals interest payment frequency')
        if (f.get('pik_rate') or 0) > 0:
            add(fid, 'PIK capitalization', 'on interest payment dates',
                'scheduled PIK interest is capitalized when cash interest is paid')
    return rows


def timing_digest(deal, closing):
    return fingerprint(derived_timing_terms(deal, closing))


def timing_document(deal, version, closing):
    """Dated timing terms bound to `version` (blocks only where the terms need them)."""
    fac = {}
    terms = {f['id']: f for f in version.terms['facilities']}
    for f in deal['facilities']:
        fid = f['id']
        t = terms[fid]
        mat = maturity_date(closing, f['maturity_years'])
        d = dict(funding_date=closing, maturity_date=mat, day_count=f['day_count'],
                 interest_payment=_sched(f['interest_frequency_months'], mat),
                 rate_reset=dict(frequency_months=int(f['reset_frequency_months']),
                                 convention='in_advance', lookback_days=0))
        if t['fees'].get('commitment_fee', 0) > 0:
            d['fee_payment'] = _sched(f['interest_frequency_months'], mat)
        am = t['amortization']['pct_of_original_per_year']
        if (any(x > 0 for x in am) if isinstance(am, list) else am > 0):
            d['amortization'] = _sched(f['interest_frequency_months'], mat)
        if t['interest']['policy'] == 'scheduled_pik' and t['interest'].get('pik_rate', 0) > 0:
            d['pik_capitalization'] = dict(rule='interest_payment_dates')
        fac[fid] = d
    tm = deal['timing']
    doc = dict(timing_schema_version='V065-CONTRACT-3', contract_id=version.contract_id,
               base_version_fingerprint=version.version_fingerprint,
               calendar=dict(business_day_adjustment='unadjusted', holiday_calendar=None),
               facilities=fac,
               reporting=dict(measurement_frequency_months=int(tm['reporting_frequency_months']),
                              lag_days=int(tm['reporting_lag_days'])))
    sw = version.terms.get('cash_sweep', {})
    if sw.get('method', 'none') != 'none' and sw.get('pct', 0) > 0:
        doc['cash_sweep'] = dict(
            measurement_frequency_months=int(tm['sweep_measurement_frequency_months']),
            payment_lag_days=int(tm['sweep_payment_lag_days']))
    return doc


def timing(deal, version, closing):
    return ContractTiming(timing_document(deal, version, closing), version)


def baseline_version(deal_a, horizon_years):
    fin = validate(deal_a, horizon_years)
    return financing_to_contract(fin, CONTRACT_ID, horizon_years,
                                 description='Deal A (baseline), analyst workspace')


# ------------------------------------------------------------------ Deal B as typed changes
def _req(**kw):
    kw.setdefault('reason', 'Deal B term (analyst workspace)')
    kw.setdefault('requested_by', 'analyst workspace')
    return ChangeRequest(**kw)


def change_groups(version_a, version_b_terms, resolutions):
    """Typed change groups turning Deal A's terms into Deal B's: one group per changed
    facility provision (interest provision as a whole; every other changed leaf on its
    own). A funded-principal change is grouped with the analyst's explicit dependency
    resolution (documented). Returns (groups, reasons_not_expressible)."""
    ta, tb = version_a.terms, version_b_terms
    reasons = []
    ids_a = [f['id'] for f in ta['facilities']]
    ids_b = [f['id'] for f in tb['facilities']]
    if ids_a != ids_b:
        reasons.append('facility set or order differs (facilities added, removed or '
                       'reordered): only replace_structure can express it')
    else:
        for fa, fb in zip(ta['facilities'], tb['facilities']):
            if fa['type'] != fb['type']:
                reasons.append(f'{fa["id"]}: facility type differs')
    sa = {k: v for k, v in ta.items() if k not in ('facilities', 'default_remedies')}
    sb = {k: v for k, v in tb.items() if k not in ('facilities', 'default_remedies')}
    if flatten(sa) != flatten(sb):
        diff = sorted(p for p in set(flatten(sa)) | set(flatten(sb))
                      if flatten(sa).get(p) != flatten(sb).get(p))
        reasons.append(f'structure-level terms differ ({", ".join(diff[:4])}): typed change '
                       'requests cannot change them; only replace_structure can')
    if reasons:
        return None, reasons
    groups = []
    for fa, fb in zip(ta['facilities'], tb['facilities']):
        fid = fa['id']
        if fa['interest'] != fb['interest']:
            # spread and floor are separate provisions; the PIK provision moves as a whole
            for leaf in ('cash_spread', 'rate_floor'):
                if fa['interest'].get(leaf) != fb['interest'].get(leaf):
                    groups.append(ChangeGroup(
                        f'{fid}.{leaf}', (_req(operation='set_facility_term', facility_id=fid,
                                                field=f'interest/{leaf}',
                                                value=fb['interest'][leaf]),),
                        label=f'{fid} {leaf.replace("_", " ")}'))
            pa = {k: v for k, v in fa['interest'].items() if k not in ('cash_spread', 'rate_floor')}
            pb = {k: v for k, v in fb['interest'].items() if k not in ('cash_spread', 'rate_floor')}
            if pa != pb:
                payload = dict(fb['interest'])
                payload['cash_spread'] = fa['interest']['cash_spread']
                payload['rate_floor'] = fa['interest']['rate_floor']
                groups.append(ChangeGroup(
                    f'{fid}.interest_policy',
                    (_req(operation='set_interest_provision', facility_id=fid,
                          payload=payload),), label=f'{fid} PIK / interest policy'))
        fla = flatten({k: v for k, v in fa.items() if k != 'interest'}, '')
        flb = flatten({k: v for k, v in fb.items() if k != 'interest'}, '')
        for p in sorted(set(fla) | set(flb)):
            if fla.get(p) == flb.get(p):
                continue
            if p.lstrip('/').split('/')[0] in ('id', 'type'):
                continue
            field = p.lstrip('/')
            if field == 'fees/oid_pct':             # absent from a contract means no discount
                fla.setdefault(p, 0.0)
                flb.setdefault(p, 0.0)
            if p not in fla or p not in flb:
                return None, [f'{fid}: term {field} is present on only one side (typed change '
                              'requests change existing terms only)']
            chs = [_req(operation='set_facility_term', facility_id=fid, field=field,
                        value=flb[p])]
            doc = None
            if field == 'principal/opening_funded':
                res = resolutions.get(fid)
                if res:
                    chs.append(_req(operation='resolve_dependency', payload=dict(res),
                                    reason=res['reason'], requested_by=res['analyst']))
                    doc = ('Funded principal change grouped with the analyst\'s explicit '
                           'sources-and-uses resolution (dependent changes, V6-D1).')
            groups.append(ChangeGroup(f'{fid}.{field.replace("/", ".")}', tuple(chs),
                                      label=f'{fid} {field}', documentation=doc))
    ra, rb = ta.get('default_remedies') or {}, tb.get('default_remedies') or {}
    for kind in REMEDY_KINDS:                       # one attributable group per remedy (RMD-1)
        if ra.get(kind) != rb.get(kind):
            groups.append(ChangeGroup(
                f'default_remedies.{kind}', (_req(operation='set_default_remedy', field=kind,
                                                  payload=rb.get(kind)),),
                label=REMEDY_LABELS[kind]))
    return groups, []


def derive_alternative(version_a, deal_b, horizon_years, resolutions_by_facility=None):
    """Deal B as a child version of Deal A. Returns dict(version, groups, attributable,
    reasons, open_dependencies)."""
    fin_b = validate(deal_b, horizon_years)
    target = financing_to_contract(fin_b, CONTRACT_ID, horizon_years).terms
    res = dict(resolutions_by_facility or {})
    groups, reasons = change_groups(version_a, target, res)
    if groups is not None:
        if not groups:
            return dict(version=version_a, groups=[], attributable=False,
                        reasons=['Deal B has the same contract terms as Deal A'],
                        open_dependencies=[])
        v = _build(version_a, groups, list(range(len(groups))))
        if v.terms_fingerprint != financing_to_contract(fin_b, CONTRACT_ID,
                                                        horizon_years).terms_fingerprint:
            raise DealError(['internal: typed changes do not reproduce Deal B terms'])
        return dict(version=v, groups=groups, attributable=True, reasons=[],
                    open_dependencies=[d for d in v.document()['version']['open_dependencies']
                                       if not d.get('resolution')])
    r = apply_change(version_a, _req(operation='replace_structure', payload=target))
    v = r.after
    for d in r.dependencies:
        rs = res.get('__structure__')
        if rs:
            v = apply_change(v, _req(operation='resolve_dependency', dependency_id=d['id'],
                                     payload=dict(rs), reason=rs['reason'],
                                     requested_by=rs['analyst'])).after
    return dict(version=v, groups=[ChangeGroup(
        'replace_structure', (_req(operation='replace_structure', payload=target),),
        label='complete structure replacement')],
                attributable=False, reasons=reasons,
                open_dependencies=[d for d in v.document()['version']['open_dependencies']
                                   if not d.get('resolution')])


def term_differences(version_a, version_b):
    """Side-by-side differences of the normalized contract terms (leaf paths)."""
    fa, fb = flatten(version_a.terms), flatten(version_b.terms)
    rows = []
    for p in sorted(set(fa) | set(fb)):
        if fa.get(p) != fb.get(p):
            rows.append(dict(term=p, deal_a=fa.get(p, '(absent)'), deal_b=fb.get(p, '(absent)')))
    return rows


def convention_catalogue():
    """Backend execution conventions an analyst must explicitly accept (text from the
    backend)."""
    return [dict(key=k, value=v[0], text=CONVENTION_TEXT.get(k, ''))
            for k, v in EXECUTION_CONVENTIONS.items()]


def synthetic_conventions():
    """Conventions accepted for the SYNTHETIC demonstration only (labelled)."""
    return {c['key']: dict(value=c['value'], accepted_by='synthetic demonstration',
                           reason='synthetic example (owner walkthrough)')
            for c in convention_catalogue()}


# ------------------------------------------------------------------ structured imports
TIMING_ROW_KEYS = ('day_count', 'interest_frequency_months', 'reset_frequency_months')


def deal_from_financing(fin, deal_id, name, source):
    """Deal rows from a V0.3 financing block. Dated timing fields are NOT in that format:
    they are left missing (None) for the analyst to supply - never defaulted."""
    rows = []
    for f in fin['facilities']:
        rep = f.get('replacement') or {}
        rev = f['type'] == 'revolver'
        amort = f.get('amortization_pct', 0.0)
        if isinstance(amort, list):
            raise DealError([f'{f["id"]}: a per-year amortization schedule is not editable in '
                             'the workspace table (V0.1); import refused rather than altered'])
        rows.append(dict(
            id=f['id'], label=f.get('label', f['id']), type=f['type'],
            opening_principal=f['opening_principal'],
            commitment=f.get('commitment') if rev else None,
            cash_spread=f['cash_spread'], rate_floor=f.get('rate_floor', 0.0),
            pik_rate=f.get('pik_rate', 0.0), amortization_pct=amort,
            maturity_years=f['maturity_year'], repayment_priority=f['repayment_priority'],
            recovery_priority=f['recovery_priority'],
            commitment_fee=f.get('commitment_fee', 0.0), lender_share=f['lender_share'],
            sweep_eligible=f.get('sweep_eligible', True),
            day_count=None, interest_frequency_months=None, reset_frequency_months=None,
            replacement_renew=rep.get('renew', False) if rev else None,
            replacement_commitment=rep.get('commitment'), replacement_spread=rep.get('spread'),
            replacement_commitment_fee=rep.get('commitment_fee'),
            replacement_term_years=rep.get('term_years'),
            replacement_lender_share=rep.get('lender_share', 0.0),
            **{k: f[k] for k in ('oid_pct', 'upfront_fee_pct') if f.get(k)}))
    if any((f.get('availability') or {'type': 'full_commitment'}).get('type') != 'full_commitment'
           for f in fin['facilities']):
        raise DealError(['revolver borrowing-availability restrictions are not editable in '
                         'the workspace V0.1; import refused rather than dropped'])
    mf = fin.get('maturity_funding') or {}
    if mf.get('method') == 'specified_cash':
        raise DealError(['specified_cash maturity funding is not editable in the workspace '
                         'V0.1; import refused rather than altered'])
    return dict(deal_id=deal_id, name=name, source=source, facilities=rows,
                structure=dict(sweep_method=fin['cash_sweep']['method'],
                               sweep_pct=fin['cash_sweep'].get('pct', 0.0),
                               repay_revolver_from_excess_cash=fin.get(
                                   'repay_revolver_from_excess_cash', True),
                               maturity_funding_method=mf.get('method', 'refinancing_first'),
                               maturity_shortfall_treatment=fin.get(
                                   'maturity_shortfall_treatment', 'all_or_nothing'),
                               **({'closing_costs_paid_from': fin['closing_costs_paid_from']}
                                  if 'closing_costs_paid_from' in fin else {}),
                               **({'default_remedies': fin['default_remedies']}
                                  if fin.get('default_remedies') else {})),
                timing={k: None for k, _, _ in TIMING_FIELDS},
                information_only=[], dependency_resolutions={})


def deal_from_json(doc, deal_id, name, horizon_years):
    """Import route for structured files: a workspace deal export, a V0.3 financing block,
    or a contract schema document (V042-CONTRACT-1 / V05-CONTRACT-2)."""
    from credit_engine.contracts import ContractVersion, contract_to_financing
    if not isinstance(doc, dict):
        raise DealError(['the file must contain a JSON object'])
    if isinstance(doc.get('financing'), dict) and 'facilities' not in doc:
        doc = doc['financing']                       # {"description", "financing": {...}}
    if doc.get('workspace_deal_format') == 1:
        d = copy.deepcopy(doc['deal'])
        d.update(deal_id=deal_id, name=name, source='imported workspace deal')
        return check_deal_shape(d)
    if 'contract_schema_version' in doc:
        try:
            v = ContractVersion(doc)
            fin = contract_to_financing(v, horizon_years)
        except Exception as e:                       # backend refusal, shown verbatim
            raise DealError([f'contract document refused by the backend: {e}']) from None
        return deal_from_financing(fin, deal_id, name, 'imported contract document')
    if 'facilities' in doc and 'cash_sweep' in doc:
        try:
            validate_financing(doc, horizon_years)
        except AssumptionError as e:
            raise DealError(e.errors) from None
        return deal_from_financing(doc, deal_id, name, 'imported financing block')
    raise DealError(['unrecognized structured file: expected a workspace deal export, a '
                     'financing block or a contract schema document'])


def export_deal(deal):
    return dict(workspace_deal_format=1, deal=copy.deepcopy(deal))
