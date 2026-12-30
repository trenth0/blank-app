"""Analyst review of proposed provisions and DETERMINISTIC mapping to a workspace deal.

Review actions (each recorded on the provision, with the analyst name):
  confirm(p)            accept the proposed value            -> analyst_confirmed
  correct(p, value)     replace the proposed value           -> analyst_confirmed (corrected)
  supply(p, value)      value for a not_found/ambiguous item -> analyst_supplied
  flag(p, note)         mark an unresolved ambiguity         -> ambiguous (blocks mapping)

Mapping uses ONLY provisions in a confirmed state. Anything unconfirmed, ambiguous,
conflicting or not found stays MISSING (None) in the deal, which blocks execution until
resolved; nothing is invented or defaulted. Information-only provisions (covenants, cures,
collateral, draw conditions, unrecognized terms) go to deal['information_only'] and are
never executed. The LLM (if used) never edits a deal: only this module writes deal fields,
and the backend validates the result.
"""
import datetime as _dt
import re

from credit_engine.timing.identity import fingerprint

from .. import deals, redaction
from .schema import (CONFIRMED_STATES, FIELDS, NOT_EXECUTED_NOTE, OPTIONAL_FIELDS,
                     REMEDY_FIELDS, ExtractionSchemaError, value_ok)

DIGEST_KEYS = ('field', 'facility', 'value', 'state', 'confirmation', 'analyst', 'location',
               'document_id', 'document_name', 'method', 'support')


def provisions_digest(provisions):
    """Identity of the REVIEWED records (every field that can change what is mapped). The
    quoted source text is excluded: the document hash and exact location identify it, and a
    redacted export therefore reproduces the same digest."""
    rows = []
    for p in provisions:
        r = {k: p[k] for k in DIGEST_KEYS}
        if p['support'] == 'information_only' and FIELDS[p['field']][0] != 'deal':
            r['value'] = redaction.ref(p['value'])       # clause text enters by hash only
        rows.append(r)
    return fingerprint(rows)


def live(provisions):
    """Provisions still in force (not superseded by an analyst reconciliation)."""
    return [p for p in provisions if p['confirmation'] != 'superseded']


def source_ref(p):
    return f'{p["document_name"]} {p["location"] or "(not found)"}'


def _who(analyst):
    if not isinstance(analyst, str) or not analyst.strip():
        raise ExtractionSchemaError(['an analyst name is required for every review action'])
    return analyst.strip()


def confirm(p, analyst):
    if p['state'] in ('not_found', 'ambiguous', 'conflicting', 'unsupported'):
        raise ExtractionSchemaError([f'{p["field"]}: a {p["state"]} provision cannot be '
                                     'confirmed as is; supply or correct the value'])
    p.update(state='analyst_confirmed', confirmation='confirmed', analyst=_who(analyst))
    return p


def correct(p, value, analyst, note=None):
    if not value_ok(p['unit'], value) or value is None:
        raise ExtractionSchemaError([f'{p["field"]}: {value!r} is not a valid {p["unit"]}'])
    p.update(value=value, state='analyst_confirmed', confirmation='corrected',
             analyst=_who(analyst), note=note)
    return p


def supply(p, value, analyst, note=None):
    if not value_ok(p['unit'], value) or value is None:
        raise ExtractionSchemaError([f'{p["field"]}: {value!r} is not a valid {p["unit"]}'])
    p.update(value=value, state='analyst_supplied', confirmation='supplied',
             analyst=_who(analyst), note=note)
    return p


def flag(p, analyst, note):
    p.update(state='ambiguous', confirmation='flagged', analyst=_who(analyst), note=note)
    return p


def revoke(p, analyst):
    """Withdraw a confirmation: the provision returns to its proposed value and state
    (extracted, or not_found if it never had a value)."""
    _who(analyst)
    if p['state'] not in CONFIRMED_STATES:
        return p
    if p['proposed_value'] is None:
        p.update(state='not_found', value=None)
    else:
        p.update(state='extracted', value=p['proposed_value'])
    p.update(confirmation='unconfirmed', analyst=None)
    return p


def confirm_unambiguous(provisions, analyst):
    """Explicit bulk action: confirm every 'extracted' / 'explicitly_absent' EXECUTABLE
    proposal (and the borrower / closing-date identity) exactly as shown. Ambiguous, conflicting, not-found and information-only
    provisions are untouched. Returns the number confirmed."""
    n = 0
    for p in provisions:
        if p['confirmation'] == 'superseded':
            continue
        if (p['support'] == 'executable' or p['scope'] == 'deal') and \
                p['state'] in ('extracted', 'explicitly_absent'):
            confirm(p, analyst)
            n += 1
    return n


# ------------------------------------------------------------------ reconciliation
def groups(provisions):
    """Executable provisions grouped by (facility, field); superseded ones excluded."""
    g = {}
    for i, p in enumerate(provisions):
        if p['confirmation'] != 'superseded' and FIELDS[p['field']][0] in (
                'facility', 'structure', 'timing'):
            g.setdefault((p['facility'], p['field']), []).append(i)
    return g


def duplicates(provisions):
    """Groups with more than one live provision: every citation is kept. A group whose
    values all agree (and are present) is 'agreed'; otherwise it is 'unresolved' and needs
    an explicit analyst resolution (``resolve``)."""
    out = []
    for (fac, field), idx in groups(provisions).items():
        if len(idx) < 2:
            continue
        vals = [provisions[i]['value'] for i in idx]
        agreed = all(v is not None for v in vals) and len({repr(v) for v in vals}) == 1
        out.append(dict(facility=fac, field=field, indices=idx, agreed=agreed,
                        values=vals, sources=[source_ref(provisions[i]) for i in idx],
                        states=[provisions[i]['state'] for i in idx]))
    return out


def unresolved(provisions):
    """Everything that blocks mapping for a reason other than a missing value: duplicate
    or conflicting sources."""
    out = [dict(kind='duplicate', facility=d['facility'], field=d['field'],
                detail='stated more than once (' + '; '.join(d['sources']) + ')')
           for d in duplicates(provisions) if not d['agreed']]
    out += [dict(kind=p['state'], facility=p['facility'], field=p['field'],
                 detail=f'{p["state"]}: {source_ref(p)}')
            for p in live(provisions)
            if p['state'] == 'conflicting' and p['support'] == 'executable']
    return out


def unconfirmed_optional(provisions):
    """Optional terms (OID, fees, default remedies) that a document STATES but no analyst has confirmed. A missing
    required term blocks the run by itself; a missing optional term would just count as none, so
    a stated one must be confirmed, corrected or supplied before the document is applied."""
    return [dict(facility=p['facility'], field=p['field'], source=source_ref(p))
            for p in live(provisions)
            if p['field'] in OPTIONAL_FIELDS and p['state'] not in CONFIRMED_STATES + ('not_found',)]


def resolve(provisions, field, facility, keep_index, analyst, value=None, note=None):
    """Explicit resolution of duplicate/conflicting sources: keep ONE provision, supersede
    the others (they stay listed with their citations, never mapped). A kept provision
    without a value needs ``value`` (analyst-supplied)."""
    who = _who(analyst)
    idx = groups(provisions).get((facility, field), [])
    if keep_index not in idx:
        raise ExtractionSchemaError([f'{field}: the chosen provision is not one of the '
                                     'live sources for this field'])
    keep = provisions[keep_index]
    if value is not None or keep['value'] is None or keep['state'] in (
            'not_found', 'ambiguous', 'conflicting'):
        if value is None:
            raise ExtractionSchemaError([f'{field}: the chosen source has no usable value; '
                                         'enter the value to use'])
        supply(keep, value, who, note or 'chosen among duplicate sources')
    else:
        confirm(keep, who)
    for i in idx:
        if i != keep_index:
            provisions[i].update(confirmation='superseded', analyst=who,
                                 note=f'superseded by {source_ref(keep)}')
    return keep


def _blank_row(fid):
    return deals.blank_facility(fid, None)


MONTH_NAMES = ('january february march april may june july august september october '
               'november december').split()
_ISO = re.compile(r'\b(\d{4})-(\d{2})-(\d{2})\b')
_DMY = re.compile(r'\b(\d{1,2})\s+(' + '|'.join(MONTH_NAMES) + r')\s+(\d{4})\b', re.I)
_MDY = re.compile(r'\b(' + '|'.join(MONTH_NAMES) + r')\s+(\d{1,2}),?\s+(\d{4})\b', re.I)


def explicit_dates(text):
    """Calendar dates written in a source text (ISO, '1 January 2027', 'January 1, 2027')."""
    out = []
    t = text or ''
    for y, m, d in _ISO.findall(t):
        out.append((int(y), int(m), int(d)))
    for d, m, y in _DMY.findall(t):
        out.append((int(y), MONTH_NAMES.index(m.lower()) + 1, int(d)))
    for m, d, y in _MDY.findall(t):
        out.append((int(y), MONTH_NAMES.index(m.lower()) + 1, int(d)))
    res = []
    for y, m, d in out:
        try:
            res.append(_dt.date(y, m, d).isoformat())
        except ValueError:
            pass
    return res


def _closing(provisions):
    c = [p for p in live(provisions) if p['field'] == 'closing_date' and
         p['state'] in CONFIRMED_STATES and isinstance(p['value'], str)]
    return c[0]['value'] if c else None


def _maturity_conflict(p, closing):
    """Refuse a document that states an explicit maturity date different from the
    anniversary the workspace derives (D-WS4): the date is never silently replaced."""
    if p['field'] != 'maturity_years' or p['confirmation'] in ('corrected', 'supplied'):
        return None
    dates = explicit_dates(p['original_text'])
    if not dates:
        return None
    if closing is None:
        return ('the source states a calendar date but the closing date is not confirmed: '
                'cannot check it against the derived anniversary')
    try:
        derived = deals.maturity_date(closing, p['value'])
    except deals.DealError as e:
        return '; '.join(e.problems)
    if derived not in dates:
        return (f'the source states {", ".join(dates)} but closing + {p["value"]} whole '
                f'years gives {derived}: incompatible; correct or supply the tenor, or '
                'resolve the date explicitly')
    return None


def to_deal(provisions, deal_id, name, source):
    """Deal dict from CONFIRMED executable provisions. Returns (deal, report). Duplicate or
    disagreeing sources and incompatible maturity dates are never mapped."""
    facs, structure, timing = {}, {k: None for k, _, _ in deals.STRUCTURE_FIELDS}, \
        {k: None for k, _, _ in deals.TIMING_FIELDS}
    order, info, report = [], [], []
    lv = live(provisions)
    for p in lv:
        fid = p['facility']
        if FIELDS[p['field']][0] == 'facility' and fid not in facs:
            facs[fid] = _blank_row(fid)
            order.append(fid)
    for p in lv:
        field, scope = p['field'], FIELDS[p['field']][0]
        if (p['support'] == 'information_only' or p['state'] == 'unsupported') and \
                scope not in ('deal',):
            info.append(dict(provision=field, facility=p['facility'], value=p['value'],
                             source=source_ref(p), text=p['original_text'], state=p['state'],
                             confirmation=p['confirmation'], executed=False,
                             note=NOT_EXECUTED_NOTE))
    closing = _closing(provisions)
    dup = {(d['facility'], d['field']): d for d in duplicates(provisions)}
    for (fac, field), idx in groups(provisions).items():
        scope = FIELDS[field][0]
        d = dup.get((fac, field))
        if d is not None and not d['agreed']:
            report.append(dict(facility=fac, field=field, state='duplicate', mapped=False,
                               value=None, sources=d['sources'],
                               reason=f'stated {len(idx)} times with different or missing '
                                      f'values ({"; ".join(d["sources"])}): choose one '
                                      'source explicitly'))
            continue
        cand = [provisions[i] for i in idx]
        p = next((c for c in cand if c['state'] in CONFIRMED_STATES), cand[0])
        ok = p['state'] in CONFIRMED_STATES
        reason = None if ok else (f'{p["state"]}: needs analyst confirmation or a supplied '
                                  'value')
        if ok:
            bad = _maturity_conflict(p, closing)
            if bad:
                ok, reason = False, bad
        report.append(dict(facility=fac, field=field, state=p['state'], mapped=ok,
                           value=p['value'] if ok else None, reason=reason,
                           sources=[source_ref(c) for c in cand]))
        if not ok:
            continue
        if scope == 'facility':
            facs[fac][field] = p['value']
        elif field in REMEDY_FIELDS:
            kind, name = REMEDY_FIELDS[field]
            structure.setdefault('default_remedies', {}).setdefault(kind, {})[name] = p['value']
        elif scope == 'structure':
            structure[field] = p['value']
        elif scope == 'timing':
            timing[field] = p['value']
    rows = []
    for fid in order:
        r = facs[fid]
        if r.get('type') == 'term_loan':
            r['commitment'] = None
            for k in ('replacement_renew', 'replacement_commitment', 'replacement_spread',
                      'replacement_commitment_fee', 'replacement_term_years'):
                r[k] = None
        if r.get('label') is None:
            r['label'] = fid
        rows.append(r)
    deal = dict(deal_id=deal_id, name=name, source=source, facilities=rows, structure=structure,
                timing=timing, information_only=info, dependency_resolutions={})
    return deal, report


def _norm(t):
    return ' '.join(str(t).split()).casefold()


def _identity(provisions, field):
    """(status, value, detail) of a deal-level identity field in ONE document."""
    ps = [p for p in live(provisions) if p['field'] == field]
    if not ps:
        return 'missing', None, 'not found in the document'
    ok = [p for p in ps if p['state'] in CONFIRMED_STATES and isinstance(p['value'], str)
          and p['value'].strip()]
    if len({_norm(p['value']) for p in ok}) > 1:
        return 'conflict', None, 'confirmed with different values'
    if ok:
        return 'confirmed', ok[0]['value'].strip(), source_ref(ok[0])
    return 'unconfirmed', None, 'proposed but not confirmed: confirm, correct or supply it'


def compatibility(provisions_a, provisions_b, forecast):
    """Both documents and the analysis must refer to the same borrower and closing date,
    CONFIRMED by the analyst (confirmation or supplied value). Unconfirmed, missing or
    different identities block pairing: a difference is not an alternative structure for
    one borrower. The forecast must name the same borrower (analyst-entered) and closing."""
    out = []
    ident = {}
    for f, label in (('borrower', 'borrower'), ('closing_date', 'closing date')):
        a = _identity(provisions_a, f)
        b = _identity(provisions_b, f)
        ident[f] = (a, b)
        if a[0] != 'confirmed' or b[0] != 'confirmed':
            why = '; '.join(f'document {sd}: {x[0]} ({x[2]})' for sd, x in (('A', a), ('B', b))
                            if x[0] != 'confirmed')
            out.append(dict(check=f'same {label}', status='blocked',
                            detail=f'{label} must be confirmed in both documents: {why}'))
        elif _norm(a[1]) != _norm(b[1]):
            out.append(dict(check=f'same {label}', status='blocked',
                            detail=f'A: {a[1]}; B: {b[1]}: different {label}s are not '
                                   'alternative structures for one borrower; no paired '
                                   'contractual comparison'))
        else:
            out.append(dict(check=f'same {label}', status='ok', detail=a[1]))
    ba, bb = ident['borrower']
    ca, cb = ident['closing_date']
    fb = (forecast.get('borrower') or '').strip()
    if ba[0] == 'confirmed' and bb[0] == 'confirmed':
        if not fb:
            out.append(dict(check='forecast borrower = document borrower', status='blocked',
                            detail='enter the borrower the forecast describes on the '
                                   'Operating forecast page (the forecast is never assumed '
                                   'to belong to the documents\' borrower)'))
        elif _norm(fb) != _norm(ba[1]):
            out.append(dict(check='forecast borrower = document borrower', status='blocked',
                            detail=f'forecast: {fb}; documents: {ba[1]}'))
        else:
            out.append(dict(check='forecast borrower = document borrower', status='ok',
                            detail=fb))
    if ca[0] == 'confirmed':
        fc = forecast.get('closing_date')
        out.append(dict(check='document closing date = analysis closing date',
                        status='ok' if fc == ca[1] else 'blocked',
                        detail=f'documents {ca[1]}; analysis {fc}'))
    return out
