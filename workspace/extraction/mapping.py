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
from .. import deals
from .schema import CONFIRMED_STATES, FIELDS, NOT_EXECUTED_NOTE, ExtractionSchemaError, value_ok


def _who(analyst):
    if not isinstance(analyst, str) or not analyst.strip():
        raise ExtractionSchemaError(['an analyst name is required for every review action'])
    return analyst.strip()


def confirm(p, analyst):
    if p['state'] in ('not_found', 'ambiguous', 'conflicting'):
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


def confirm_unambiguous(provisions, analyst):
    """Explicit bulk action: confirm every 'extracted' / 'explicitly_absent' EXECUTABLE
    proposal exactly as shown. Ambiguous, conflicting, not-found and information-only
    provisions are untouched. Returns the number confirmed."""
    n = 0
    for p in provisions:
        if p['support'] == 'executable' and p['state'] in ('extracted', 'explicitly_absent'):
            confirm(p, analyst)
            n += 1
    return n


def _blank_row(fid):
    return deals.blank_facility(fid, None)


def to_deal(provisions, deal_id, name, source):
    """Deal dict from CONFIRMED executable provisions. Returns (deal, report)."""
    facs, structure, timing = {}, {k: None for k, _, _ in deals.STRUCTURE_FIELDS}, \
        {k: None for k, _, _ in deals.TIMING_FIELDS}
    order, info, report = [], [], []
    for p in provisions:
        fid = p['facility']
        if FIELDS[p['field']][0] == 'facility' and fid not in facs:
            facs[fid] = _blank_row(fid)
            order.append(fid)
    for p in provisions:
        field, scope = p['field'], FIELDS[p['field']][0]
        if p['support'] == 'information_only' or p['state'] == 'unsupported':
            if scope != 'deal':
                info.append(dict(provision=field, facility=p['facility'], value=p['value'],
                                 source=f'{p["document_name"]} {p["location"]}',
                                 text=p['original_text'], state=p['state'],
                                 confirmation=p['confirmation'], executed=False,
                                 note=NOT_EXECUTED_NOTE))
            continue
        if scope == 'deal':
            continue
        ok = p['state'] in CONFIRMED_STATES
        report.append(dict(facility=p['facility'], field=field, state=p['state'],
                           mapped=ok, value=p['value'] if ok else None,
                           reason=None if ok else f'{p["state"]}: needs analyst confirmation '
                                                  'or a supplied value'))
        if not ok:
            continue
        if scope == 'facility':
            facs[p['facility']][field] = p['value']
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


def compatibility(provisions_a, provisions_b, forecast):
    """Same borrower and closing date in both documents and the analysis? A difference
    means the comparison is NOT a pure contractual effect: reported, and blocks pairing."""
    def get(ps, f):
        x = [p for p in ps if p['field'] == f and p['value'] is not None]
        return x[0]['value'] if x else None
    out = []
    for f, label in (('borrower', 'borrower'), ('closing_date', 'closing date')):
        a, b = get(provisions_a, f), get(provisions_b, f)
        if a is None or b is None:
            out.append(dict(check=f'same {label}', status='warning',
                            detail=f'not stated in both documents (A: {a}, B: {b}); confirm '
                                   'manually'))
        elif a != b:
            out.append(dict(check=f'same {label}', status='blocked',
                            detail=f'A: {a}; B: {b}: different {label}s are not alternative '
                                   'structures for one borrower; no paired contractual '
                                   'comparison'))
        else:
            out.append(dict(check=f'same {label}', status='ok', detail=str(a)))
    c = get(provisions_a, 'closing_date')
    if c and forecast.get('closing_date') and c != forecast['closing_date']:
        out.append(dict(check='document closing date = analysis closing date', status='blocked',
                        detail=f'documents {c}; analysis {forecast["closing_date"]}'))
    return out
