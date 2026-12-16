"""Source-confirmed covenant mapping (CV11 W6): from reviewed document provisions to covenant
package drafts, with clause-level provenance.

Deterministic and offline: nothing here calls a provider. A document clause becomes a covenant
only through an explicit analyst action; the wording is never parsed into a metric definition.
A threshold and an operator can be PROPOSED from the clause text (never a numerator,
denominator, test date or any other definition), so a clause that names only a ratio level is
a PARTIAL covenant until the analyst states the definition and the dates. A partial covenant is
never shown as fully implemented and is refused by the readiness check. Changing or replacing a
document withdraws the confirmation of every covenant that cites it and marks the provenance
as no longer matching its source."""
import re

from . import covenants as cv

COVENANT_FIELDS = {
    'leverage_covenant': 'financial covenant (leverage)',
    'coverage_covenant': 'financial covenant (coverage)',
    'liquidity_requirement': 'minimum liquidity requirement',
}
CONSEQUENCE_FIELDS = {
    'cure_provision': 'cure provision',
    'conditional_lender_right': 'conditional lender right',
    'revolver_usage_restriction': 'revolver usage restriction',
}
PRESET_CHOICES = {
    'leverage_covenant': ['max_gross_leverage', 'max_net_leverage', 'springing_leverage',
                          'custom_ratio'],
    'coverage_covenant': ['min_interest_coverage', 'min_debt_service_coverage', 'custom_ratio'],
    'liquidity_requirement': ['min_liquidity', 'custom_level'],
}
_NUM = re.compile(r'(?<![\w.])(\d+(?:\.\d+)?)\s*(x|times|%|million|m\b)?', re.I)
_MAX = re.compile(r'\b(not\s+(?:to\s+)?exceed|no\s+(?:greater|more)\s+than|at\s+most|maximum|'
                  r'shall\s+not\s+be\s+greater|less\s+than\s+or\s+equal)\b', re.I)
_MIN = re.compile(r'\b(not\s+(?:to\s+)?(?:be\s+)?(?:less|lower)\s+than|at\s+least|minimum|'
                  r'no\s+less\s+than|greater\s+than\s+or\s+equal)\b', re.I)


def propose_threshold(text):
    """Threshold and operator PROPOSED from the clause wording, or the reason there is none.
    Several numbers or both directions -> ambiguous (nothing is proposed)."""
    nums = [(m.group(1), (m.group(2) or '').lower()) for m in _NUM.finditer(text or '')
            if not re.match(r'(19|20)\d\d$', m.group(1))]
    mx, mn = bool(_MAX.search(text or '')), bool(_MIN.search(text or ''))
    if len(nums) != 1:
        return dict(status='ambiguous', reason=f'{len(nums)} numbers found in the clause; the '
                                               'threshold cannot be chosen from the wording')
    if mx == mn:
        return dict(status='ambiguous', reason='the direction (maximum or minimum) is not '
                                               'stated unambiguously in the clause')
    num, unit = nums[0]
    return dict(status='proposed', value=float(num), unit=unit or 'ratio',
                direction='maximum' if mx else 'minimum')


def clauses(session, side):
    """Every covenant-relevant document provision of one side with its provenance and its
    clause-level execution state (D-WS1). No covenant is created here. The existing review of
    information-only provisions cannot confirm them, so the source confirmation of a clause IS
    the analyst's explicit adoption (or retention as unsupported) below."""
    rec = session.documents.get(side)
    if not rec:
        return []
    meta = rec['document_meta']
    cw = session.cov
    adopted = {}
    for cid, m in cw.package(side)['meta'].items():
        pv = m.get('provenance')
        if pv:
            adopted[pv['provision_index']] = (cid, pv)
    retained = {x['source']['provision_index']: x for x in cw.package(side)['info_only']
                if isinstance(x.get('source'), dict)
                and x['source'].get('document_sha256') == meta['sha256']}
    ready = cv.check(cw, side, session.deal(side)) if cw.has_covenants(side) else {}
    out = []
    for i, p in enumerate(rec['provisions']):
        f = p['field']
        if f not in COVENANT_FIELDS and f not in CONSEQUENCE_FIELDS:
            continue
        text = p.get('original_text') or str(p.get('value') or '')
        row = dict(side=side, index=i, field=f, kind=COVENANT_FIELDS.get(f) or
                   CONSEQUENCE_FIELDS[f], document=meta['name'], sha256=meta['sha256'],
                   location=p.get('location'), wording=text, covenant_id=None,
                   provenance_current=None, proposal=None)
        if f in CONSEQUENCE_FIELDS:
            row.update(state='consequence_not_executed',
                       detail='recorded as a document clause only: cures, rights and draw '
                              'restrictions are not executed')
        elif i in adopted:
            cid, pv = adopted[i]
            cur = pv.get('state') == 'current'
            full = cur and not cv.missing_fields(cw.covenant(side, cid)) and \
                cw.is_confirmed(side) and ready.get('state') in ('confirmed', 'ready', 'partial')
            row.update(covenant_id=cid, provenance_current=cur,
                       state='executed_observationally' if full else
                       ('partial' if cur and cv.missing_fields(cw.covenant(side, cid))
                        else 'unconfirmed'),
                       detail=f'adopted as covenant {cid}' + ('' if cur else
                                                             ' (its source document changed)'))
        elif i in retained:
            row.update(state='confirmed_unsupported', detail=retained[i]['reason'])
        else:
            prop = propose_threshold(text)
            row['proposal'] = prop
            if prop['status'] == 'ambiguous':
                row.update(state='ambiguous', detail=prop['reason'])
            else:
                row.update(state='unconfirmed',
                           detail='not yet reviewed: adopt it with an analyst-chosen definition '
                                  'or retain it as unsupported; nothing is inferred from the '
                                  'threshold alone')
        out.append(row)
    return out


def adopt(session, side, index, preset, covenant_id, who, first_test_date=None):
    """Create a covenant draft from a CONFIRMED document clause. The threshold and operator
    come from the wording only when unambiguous; the definition is the analyst's chosen
    preset (a labelled convention, not read from the document). Without ``first_test_date``
    the covenant stays partial (the threshold schedule has no start date)."""
    rec = session.documents.get(side)
    if not rec:
        raise cv.CovenantInputError([f'no document is loaded for side {side}'])
    p = rec['provisions'][index]
    if p['field'] not in COVENANT_FIELDS:
        raise cv.CovenantInputError([f'a {p["field"]} clause is not adoptable as a covenant'])
    if preset not in PRESET_CHOICES[p['field']]:
        raise cv.CovenantInputError([f'preset {preset!r} does not fit a {p["field"]} clause'])
    if not isinstance(who, str) or not who.strip():
        raise cv.CovenantInputError(['an analyst name is required'])
    text = p.get('original_text') or str(p.get('value') or '')
    prop = propose_threshold(text)
    cw = session.cov
    probe = cv.new_covenant(preset, covenant_id)
    if probe['operator'] and prop['status'] == 'proposed':
        want = 'maximum' if probe['operator'] in ('<=', '<') else 'minimum'
        if want != prop['direction']:
            raise cv.CovenantInputError([f'the clause states a {prop["direction"]} but preset '
                                         f'{preset} is a {want}: choose another definition'])
    cov = cw.add_covenant(side, preset, covenant_id)
    if prop['status'] == 'proposed' and first_test_date:
        cov['threshold'] = dict(schedule=[{'from': first_test_date, 'value': prop['value']}])
    cw.package(side)['meta'][covenant_id] = dict(
        source='document', provenance=dict(
            document_name=rec['document_meta']['name'],
            document_sha256=rec['document_meta']['sha256'], provision_index=index,
            field=p['field'], location=p.get('location'), wording=text,
            normalized_value=prop.get('value'), unit=prop.get('unit'),
            direction=prop.get('direction'), proposal_status=prop['status'],
            definition=f'analyst-selected preset {preset} (not read from the document)',
            convention='analyst-stated first test date' if first_test_date else
            'first test date not stated: partial', adopted_by=who.strip(), state='current'))
    cw.touch()
    return covenant_id


def retain_unsupported(session, side, index, reason, who):
    """The analyst has read the clause and records that it cannot be executed here: it is kept
    information-only with its source (state: confirmed but not executed)."""
    rec = session.documents.get(side)
    if not rec or index >= len(rec['provisions']):
        raise cv.CovenantInputError(['no such document clause'])
    p = rec['provisions'][index]
    if p['field'] not in COVENANT_FIELDS:
        raise cv.CovenantInputError([f'a {p["field"]} clause is not a covenant clause'])
    if not (isinstance(who, str) and who.strip()) or not (reason or '').strip():
        raise cv.CovenantInputError(['an analyst name and a reason are required'])
    cw = session.cov
    cw.package(side)['info_only'].append(dict(
        id=f'doc{index}', label=p['field'], metric=None, reason=reason.strip(), draft=None,
        source=dict(provision_index=index, document_sha256=rec['document_meta']['sha256'],
                    location=p.get('location'), reviewed_by=who.strip())))
    cw.touch()


def source_changed(session, side):
    """A document for ``side`` was replaced, changed or detached: every covenant citing it has
    its confirmation withdrawn and its provenance marked as no longer matching its source;
    clauses retained as unsupported from the old document are dropped."""
    cw = session.cov
    sha = ((session.documents.get(side) or {}).get('document_meta') or {}).get('sha256')
    hit = False
    for cid, m in cw.package(side)['meta'].items():
        pv = m.get('provenance')
        if pv and pv.get('state') == 'current' and sha != pv['document_sha256']:
            pv['state'] = 'source_changed'
            hit = True
    keep = [x for x in cw.package(side)['info_only']
            if not (isinstance(x.get('source'), dict)
                    and x['source'].get('document_sha256') != sha)]
    if len(keep) != len(cw.package(side)['info_only']):
        cw.package(side)['info_only'] = keep
        hit = True
    if hit:
        cw.packages[side]['confirmation'] = None
        cw.touch()
    return hit


def coverage_rows(session, side):
    """Clause-level coverage including the document clauses (D-WS1)."""
    docs = clauses(session, side)
    shown = {f'doc{c["index"]}' for c in docs}
    rows = [r for r in cv.execution_coverage(session.cov, side) if r['covenant'] not in shown]
    for c in docs:
        if c['covenant_id'] is None or c['state'] != 'executed_observationally':
            rows.append(dict(side=side, covenant=c['field'], clause=f'{c["kind"]} ({c["location"]})',
                             status=c['state'], detail=c['detail']))
    return rows


__all__ = ['COVENANT_FIELDS', 'CONSEQUENCE_FIELDS', 'PRESET_CHOICES', 'adopt', 'clauses',
           'retain_unsupported',
           'coverage_rows', 'propose_threshold', 'source_changed']
