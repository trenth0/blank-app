"""OFFLINE DETERMINISTIC EXTRACTION (not AI).

Parses the supported synthetic deal-sheet layout ("Label: value" lines inside numbered
facility sections "N. Name (facility id: x)" and a "General Terms" section) from the text
actually read from the uploaded document. Every proposal records the exact location and
the original line. Rules:

* a value it cannot parse unambiguously (ranges, "depending on", several numbers) is
  'ambiguous' with no value;
* a documented "None" / "not applicable" is 'explicitly_absent' (value 0 / none), which is
  different from 'not_found' (no line at all; value missing);
* the same provision stated twice with different values is 'conflicting' (no value);
* covenants, cures, collateral, draw conditions and unrecognized labels are kept as
  'unsupported' information-only provisions (never executed);
* nothing is filled from the synthetic example.
"""
import re

from credit_engine.remedies import SPEC as REMEDY_SPEC

from .schema import FACILITY_FIELDS_BY_TYPE, STRUCTURE_FIELDS, TIMING_FIELDS, make

METHOD = 'offline_deterministic'
SECTION = re.compile(r'^\s*\d+\.\s+(.*?)\s*\(facility id:\s*([A-Za-z0-9][A-Za-z0-9_-]*)\)\s*$',
                     re.I)
GENERAL = re.compile(r'^\s*\d+\.\s+general terms\s*$', re.I)
LINE = re.compile(r'^\s*([A-Za-z][A-Za-z0-9 /&()\-]*?)\s*:\s*(.+)$')
PCT = re.compile(r'(-?\d+(?:\.\d+)?)\s*%')
USD = re.compile(r'USD\s*(\d+(?:\.\d+)?)\s*(million|m)\b', re.I)
YEARS = re.compile(r'(\d+)\s*years?', re.I)
WHOLE_YEARS = re.compile(r'(?<![\d.])(\d+)\s*years?', re.I)
FRACTIONAL_YEARS = re.compile(r'\d\.\d+\s*years?', re.I)
MONTHS = re.compile(r'\((\d+)\s*months?\)', re.I)
DAYS = re.compile(r'(\d+)\s*days', re.I)
NONE = re.compile(r'^\s*(none|not applicable|n/a|nil)\b', re.I)
RANGE = re.compile(r'\d\s*%?\s*(-|to|–)\s*\d|depending on|subject to|tbd|to be agreed', re.I)
MONTHS_ = {m: i for i, m in enumerate(['january', 'february', 'march', 'april', 'may', 'june',
                                       'july', 'august', 'september', 'october', 'november',
                                       'december'], 1)}


def _pct(v):
    m = PCT.findall(v)
    return round(float(m[0]) / 100, 10) if len(m) == 1 else None


def _usd(v):
    m = USD.findall(v)
    return float(m[0][0]) if len(m) == 1 else None


def _yes(v):
    t = v.strip().lower()
    if t.startswith('yes'):
        return True
    if t.startswith('no'):
        return False
    return None


def _months(v):
    m = MONTHS.findall(v)
    if len(m) == 1:
        return int(m[0])
    t = v.lower()
    for word, n in (('monthly', 1), ('quarterly', 3), ('semi-annual', 6), ('annual', 12)):
        if t.startswith(word):
            return n
    return None


def _int_lead(v):
    m = re.match(r'\s*(\d+)\b', v)
    return int(m.group(1)) if m else None


def _date(v):
    m = re.match(r'\s*(\d{1,2})\s+([A-Za-z]+)\s+(\d{4})', v)
    if m and m.group(2).lower() in MONTHS_:
        return f'{int(m.group(3)):04d}-{MONTHS_[m.group(2).lower()]:02d}-{int(m.group(1)):02d}'
    m = re.match(r'\s*(\d{4}-\d{2}-\d{2})', v)
    return m.group(1) if m else None


def _day_count(v):
    t = v.lower().replace(' ', '')
    if t.startswith('actual/360') or t.startswith('act/360'):
        return 'ACT/360'
    if t.startswith('actual/365') or t.startswith('act/365'):
        return 'ACT/365F'
    if t.startswith('30/360'):
        return '30/360'
    return None


# label (lower-case) -> handler(value) -> list of (field, value or None, state, ambiguity)
def _one(field, fn, absent=None):
    def h(v):
        if absent is not None and NONE.match(v):
            return [(field, absent, 'explicitly_absent', None)]
        if RANGE.search(v):
            return [(field, None, 'ambiguous', 'a range or condition is stated; choose the '
                                               'applicable value')]
        x = fn(v)
        if x is None:
            return [(field, None, 'ambiguous', 'value could not be read unambiguously')]
        return [(field, x, 'extracted', None)]
    return h


def _type(v):
    t = v.lower()
    if 'revolv' in t:
        return [('type', 'revolver', 'extracted', None)]
    if 'term loan' in t:
        return [('type', 'term_loan', 'extracted', None)]
    return [('type', None, 'unsupported', 'facility type not supported (term loan or '
                                         'revolver only)')]


def _interest(v):
    if RANGE.search(v):
        return [('cash_spread', None, 'ambiguous', 'a pricing range or grid is stated')]
    if 'pik' in v.lower():
        return [('cash_spread', None, 'ambiguous', 'cash and PIK stated together; state PIK '
                                                   'separately')]
    if not re.search(r'sofr|reference rate|base rate', v, re.I):
        return [('cash_spread', None, 'unsupported', 'fixed or other-benchmark pricing is not '
                                                     'supported (scenario reference rate only)')]
    return _one('cash_spread', _pct)(v)


def _pik(v):
    if NONE.match(v):
        return [('pik_rate', 0.0, 'explicitly_absent', None)]
    if RANGE.search(v) or 'toggle' in v.lower() or 'option' in v.lower():
        return [('pik_rate', None, 'unsupported', 'toggle/optional PIK is not executable '
                                                  '(scheduled PIK only)')]
    x = _pct(v)
    if x is None:
        return [('pik_rate', None, 'ambiguous', 'PIK rate could not be read')]
    if not re.search(r'capitali[sz]ed on each interest payment date', v, re.I):
        return [('pik_rate', x, 'ambiguous', 'PIK capitalisation timing not stated as interest '
                                             'payment dates')]
    return [('pik_rate', x, 'extracted', None)]


def _amort(v):
    if NONE.match(v):
        return [('amortization_pct', 0.0, 'explicitly_absent', None)]
    if RANGE.search(v) or 'schedule' in v.lower():
        return [('amortization_pct', None, 'ambiguous', 'a varying schedule is stated')]
    x = _pct(v)
    if x is None or 'per annum' not in v.lower():
        return [('amortization_pct', None, 'ambiguous', 'annual percentage of original '
                                                        'principal not stated')]
    return [('amortization_pct', x, 'extracted', None)]


def _reset(v):
    if 'arrear' in v.lower():
        return [('reset_frequency_months', None, 'unsupported', 'rates set in arrears are not '
                                                                'supported (in advance only)')]
    return _one('reset_frequency_months', _months)(v)


def _renewal(v):
    t = v.lower()
    if t.startswith(('does not renew', 'no renewal', 'none')):
        return [('replacement_renew', False, 'explicitly_absent', None)]
    if not t.startswith('renews'):
        return [('replacement_renew', None, 'ambiguous', 'renewal terms unclear')]
    out = [('replacement_renew', True, 'extracted', None)]
    parts = [x.strip() for x in v.split(';')]
    for part in parts:
        pl = part.lower()
        if pl.startswith('renews'):
            y = YEARS.findall(part)
            out.append(('replacement_term_years', int(y[0]) if len(y) == 1 else None,
                        'extracted' if len(y) == 1 else 'ambiguous', None))
        elif pl.startswith('commitment fee'):
            out.append(('replacement_commitment_fee', _pct(part), 'extracted', None))
        elif pl.startswith('commitment'):
            out.append(('replacement_commitment', _usd(part), 'extracted', None))
        elif pl.startswith('margin') or pl.startswith('spread'):
            out.append(('replacement_spread', _pct(part), 'extracted', None))
    return [(f, x, s if x is not None or s != 'extracted' else 'ambiguous', a)
            for f, x, s, a in out]


def _principal(v):
    if RANGE.search(v):
        return [('opening_principal', None, 'ambiguous', 'a range is stated')]
    x = _usd(v)
    if x is None:
        return [('opening_principal', None, 'ambiguous', 'amount not stated in USD million')]
    if 'fully funded' not in v.lower() and 'drawn' not in v.lower() and x != 0:
        return [('opening_principal', x, 'ambiguous', 'funding at closing not stated')]
    return [('opening_principal', x, 'extracted', None)]


def _sweep(v):
    if NONE.match(v):
        return [('sweep_method', 'none', 'explicitly_absent', None),
                ('sweep_pct', 0.0, 'explicitly_absent', None)]
    if RANGE.search(v) or 'step' in v.lower():
        return [('sweep_pct', None, 'unsupported', 'leverage-based sweep step-downs are not '
                                                   'executable')]
    method = 'excess_cash_flow' if 'excess cash flow' in v.lower() else \
        'cash_balance' if 'cash balance' in v.lower() else None
    return [('sweep_method', method, 'extracted' if method else 'ambiguous', None),
            ('sweep_pct', _pct(v), 'extracted' if _pct(v) is not None else 'ambiguous', None)]


def _sweep_timing(v):
    m, d = _months(v), DAYS.findall(v)
    return [('sweep_measurement_frequency_months', m, 'extracted' if m else 'ambiguous', None),
            ('sweep_payment_lag_days', int(d[0]) if len(d) == 1 else None,
             'extracted' if len(d) == 1 else 'ambiguous', None)]


def _reporting(v):
    m, d = _months(v), DAYS.findall(v)
    return [('reporting_frequency_months', m, 'extracted' if m else 'ambiguous', None),
            ('reporting_lag_days', int(d[0]) if len(d) == 1 else None,
             'extracted' if len(d) == 1 else 'ambiguous', None)]


def _maturity_funding(v):
    t = v.lower()
    if t.startswith('refinancing first'):
        return [('maturity_funding_method', 'refinancing_first', 'extracted', None)]
    if t.startswith('cash first'):
        return [('maturity_funding_method', 'cash_first', 'extracted', None)]
    return [('maturity_funding_method', None, 'unsupported', 'maturity funding method not '
                                                             'supported')]


def _oid(v):
    """OID as a discount ("2.00%") or as an issue price ("98.00% of par", "98.0"): 0.02 either way."""
    if NONE.match(v) or re.match(r'\s*(at )?par\b', v, re.I):
        return [('oid_pct', 0.0, 'explicitly_absent', None)]
    if RANGE.search(v):
        return [('oid_pct', None, 'ambiguous', 'a range or condition is stated')]
    x = _pct(v)
    if x is None:
        m = re.match(r'\s*(\d{2,3}(?:\.\d+)?)\s*$', v)
        x = float(m.group(1)) / 100 if m else None
    if x is None:
        return [('oid_pct', None, 'ambiguous', 'the discount or issue price could not be read')]
    if x > 0.5:                                    # an issue price, not a discount
        x = round(1 - x, 10)
        if x < 0:
            return [('oid_pct', None, 'unsupported', 'an issue price above par is not supported')]
    return [('oid_pct', x, 'extracted', None)]


# ---- default remedies (RMD-1). "Label: clause" -> one provision per term of the remedy
CONDITION = re.compile(r'leverage|\d\s*x\b|subject to|provided|consent|discretion|so long as|if ', re.I)
_WORD = {'once': 1, 'one': 1, 'twice': 2, 'two': 2, 'three': 3, 'four': 4, 'five': 5}
_N = r'(\d+|once|twice|one|two|three|four|five)'
_RATE = r'(\d+(?:\.\d+)?)\s*(%|bps|basis points)'


def _count(m):
    return None if m is None else int(m) if m.isdigit() else _WORD[m.lower()]


def _find(pattern, v):
    """The single match of `pattern`; None when it is absent or stated more than once."""
    m = re.findall(pattern, v, re.I)
    return m[0] if len(m) == 1 else None


def _rate_near(words, v):
    m = _find(rf'(?:{words})[^;,\d]*{_RATE}', v) or _find(rf'{_RATE}\s*(?:{words})', v)
    return None if m is None else round(float(m[0]) / (100 if m[1] == '%' else 10000), 10)


_READ = {
    'days': lambda v: None if re.search(r'business day', v, re.I) else
    _count(_find(r'(\d+)\s*(?:calendar\s*)?days?\b', v)),
    'max_months': lambda v: _count(_find(r'(\d+)\s*months?\b', v)),
    'years': lambda v: _count(_find(rf'\b{_N}[\s-]*years?\b', v)),
    'max_uses': lambda v: _count(_find(rf'\b{_N}\s*(?:times|uses|cures|extensions)\b', v) or
                                 _find(r'\b(once|twice)\b', v)),
    'max_amount': _usd,
    'max_leverage': lambda v: None if (m := _find(r'(\d+(?:\.\d+)?)\s*x\b', v)) is None
    else float(m),
    'premium': lambda v: _rate_near('premium|additional margin', v),
    'fee_pct': lambda v: _rate_near('fee', v),
    'margin': lambda v: _rate_near('margin|spread', v),
}


def _remedy(kind):
    """Terms of one default remedy. A term the clause does not state clearly is 'ambiguous' with
    no value, so the analyst must supply it: nothing is assumed about what lenders would accept."""
    def h(v):
        if NONE.match(v):
            return [('other_provision', v.strip(), 'unsupported', 'stated as none')]
        out = []
        for name, (_, _, _, required) in REMEDY_SPEC[kind].items():
            x = _READ[name](v)
            if x is None and not required and not CONDITION.search(v):
                continue                                   # an unconditional contractual right
            why = None if x is not None else (
                'business days are not modelled: enter calendar days' if name == 'days' else
                'not stated, or not clear, in this clause: the analyst must supply it')
            out.append((f'{kind}_{name}', x, 'extracted' if x is not None else 'ambiguous', why))
        return out
    return h


def _info(field):
    return lambda v: [(field, v.strip(), 'unsupported', None)]


FACILITY_LABELS = {
    'facility type': _type,
    'commitment': _one('commitment', _usd),
    'drawn at closing': _principal,
    'principal amount': _principal,
    'interest rate': _interest,
    'reference rate floor': _one('rate_floor', _pct, absent=0.0),
    'pik interest': _pik,
    'commitment fee': _one('commitment_fee', _pct, absent=0.0),
    'original issue discount': _oid,
    'oid': _oid,
    'issue price': _oid,
    'upfront fee': _one('upfront_fee_pct', _pct, absent=0.0),
    'closing fee': _one('upfront_fee_pct', _pct, absent=0.0),
    'amortization': _amort,
    'maturity': _one('maturity_years', lambda v: int(WHOLE_YEARS.findall(v)[0])
                     if len(WHOLE_YEARS.findall(v)) == 1 and 'closing' in v.lower()
                     and not FRACTIONAL_YEARS.search(v) else None),
    'repayment priority': _one('repayment_priority', _int_lead),
    'recovery ranking': _one('recovery_priority', _int_lead),
    'interest periods': _one('interest_frequency_months', _months),
    'rate reset': _reset,
    'day count': _one('day_count', _day_count),
    'excess cash flow sweep eligible': _one('sweep_eligible', _yes),
    'renewal at maturity': _renewal,
    'fund participation': _one('lender_share', _pct, absent=0.0),
    'fund participation in replacement facility': _one('replacement_lender_share', _pct,
                                                       absent=0.0),
    'collateral': _info('collateral'),
}
GENERAL_LABELS = {
    'excess cash flow sweep': _sweep,
    'sweep measurement': _sweep_timing,
    'revolver repayment from excess cash': _one('repay_revolver_from_excess_cash', _yes),
    'maturity funding': _maturity_funding,
    'financial reporting': _reporting,
    # what may happen between a missed payment and a default (executed, RMD-1)
    'payment grace period': _remedy('payment_grace'),
    'interest grace period': _remedy('payment_grace'),
    'pik toggle': _remedy('pik_toggle'),
    'pik election': _remedy('pik_toggle'),
    'principal deferral': _remedy('principal_deferral'),
    'amortization holiday': _remedy('principal_deferral'),
    'sponsor equity contribution': _remedy('equity_cure'),
    'payment equity cure': _remedy('equity_cure'),
    'maturity extension': _remedy('maturity_extension'),
    'extension option': _remedy('maturity_extension'),
    # a covenant cure is a different right: it cures a failed test, not a missed payment
    'financial covenant': lambda v: [('coverage_covenant' if 'coverage' in v.lower() else
                                      'liquidity_requirement' if 'liquidity' in v.lower() else
                                      'leverage_covenant', v.strip(), 'unsupported', None)],
    'equity cure': _info('cure_provision'),
    'cure provision': _info('cure_provision'),
    'revolver draw condition': _info('revolver_usage_restriction'),
    'lender rights': _info('conditional_lender_right'),
    'collateral': _info('collateral'),
}
PREAMBLE_LABELS = {
    'borrower': lambda v: [('borrower', v.strip(), 'extracted', None)],
    'closing date': lambda v: [('closing_date', _date(v), 'extracted' if _date(v) else
                                'ambiguous', None)],
}


def extract(document):
    """Proposed provisions (schema records) for one Document. Deterministic."""
    return extract_with_report(document)[0]


def extract_with_report(document):
    """(provisions, unrecognized): the second list holds every non-empty line the parser did
    NOT interpret (free text, unknown preamble labels). The parser understands only the
    supported synthetic layout; whatever it skips is shown, never silently dropped."""
    out, unrec = [], []
    section, fid, ftype = 'preamble', None, {}
    labels = {}
    for seg in document.segments:
        m = SECTION.match(seg.text)
        if m:
            section, fid = 'facility', m.group(2)
            labels[fid] = m.group(1).strip()
            out.append(make('label', fid, m.group(1).strip(), 'extracted', document,
                            seg.location, seg.text, METHOD))
            continue
        if GENERAL.match(seg.text):
            section, fid = 'general', None
            continue
        lm = LINE.match(seg.text)
        if not lm:
            if seg.text.strip():
                unrec.append(dict(location=seg.location, text=seg.text.strip()))
            continue
        label, value = lm.group(1).strip().lower(), lm.group(2).strip()
        table = dict(facility=FACILITY_LABELS, general=GENERAL_LABELS,
                     preamble=PREAMBLE_LABELS).get(section, {})
        handler = table.get(label)
        if handler is None:
            if section in ('facility', 'general'):
                out.append(make('other_provision', fid, seg.text, 'unsupported', document,
                                seg.location, seg.text, METHOD,
                                ambiguity='unrecognized term: kept for information, not '
                                          'executed'))
            else:
                unrec.append(dict(location=seg.location, text=seg.text.strip()))
            continue
        for field, val, state, amb in handler(value):
            p = make(field, fid if section == 'facility' else None, val, state, document,
                     seg.location, seg.text, METHOD, ambiguity=amb)
            if field == 'type' and val:
                ftype[fid] = val
            out.append(p)
    out = _conflicts(out)
    out += _not_found(out, ftype, document)
    return out, unrec


def _conflicts(props):
    seen = {}
    for p in props:
        if p['state'] in ('extracted', 'explicitly_absent') and p['support'] == 'executable':
            seen.setdefault((p['facility'], p['field']), []).append(p)
    for (fac, field), ps in seen.items():
        if len({repr(p['value']) for p in ps}) > 1:
            for p in ps:
                p.update(state='conflicting', value=None, proposed_value=None,
                         ambiguity='stated more than once with different values')
    return props


def _not_found(props, ftype, document):
    have = {(p['facility'], p['field']) for p in props}
    out = []
    for fid, t in ftype.items():
        for f in FACILITY_FIELDS_BY_TYPE[t]:
            if f.startswith('replacement_') and f not in ('replacement_renew',
                                                          'replacement_lender_share'):
                renew = next((p for p in props if p['facility'] == fid and
                              p['field'] == 'replacement_renew'), None)
                if not renew or renew['value'] is not True:
                    continue
            if (fid, f) not in have:
                out.append(make(f, fid, None, 'not_found', document, None, None, METHOD,
                                ambiguity='not stated in the document: analyst must supply'))
    for f in ('borrower', 'closing_date') + tuple(STRUCTURE_FIELDS) + tuple(TIMING_FIELDS):
        if (None, f) not in have:
            out.append(make(f, None, None, 'not_found', document, None, None, METHOD,
                            ambiguity='not stated in the document: analyst must supply'))
    return out
