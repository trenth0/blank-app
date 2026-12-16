"""Source-confirmed covenant mapping (CV11 W6, corrected in WS-CV-R03): from reviewed document
provisions to covenant package drafts, with clause-level provenance.

Deterministic and offline: nothing here calls a provider. A document clause becomes a covenant
only through an explicit analyst action; the wording is never parsed into a metric definition.
A threshold, a unit and a direction can be PROPOSED from the clause text (never a numerator,
denominator, test date or any other definition), so a clause that names only a ratio level is a
PARTIAL covenant until the analyst states the definition and the dates. A threshold whose unit
does not match the clause type (a percentage for a ratio, a multiple for a liquidity level, no
unit at all) is NEVER converted silently: the analyst must resolve it explicitly.

Source identity: provenance cites the document SHA-256 AND the clause identity (field plus
normalised wording and location), not a list position. A clause that is no longer present in
the current document, or whose wording changed, no longer matches its provenance; the covenant
that cites it is stale and its confirmation is withdrawn. Mappings may not conflict: a clause
adopted as a covenant cannot also be retained as unsupported (and the reverse) and cannot be
adopted twice, unless the analyst explicitly replaces the earlier decision."""
import re

from credit_engine.timing.identity import fingerprint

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
_NUM = re.compile(r'(?<![\w.,])(\$?\s?)(\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)'
                  r'\s*(x\b|times\b|%|percent\b|billion\b|bn\b|million\b|mm\b|m\b|thousand\b|k\b)?',
                  re.I)
_MAX = re.compile(r'\b(not\s+(?:to\s+)?exceed|no\s+(?:greater|more)\s+than|at\s+most|maximum|'
                  r'shall\s+not\s+be\s+greater|less\s+than\s+or\s+equal)\b', re.I)
_MIN = re.compile(r'\b(not\s+(?:to\s+)?(?:be\s+)?(?:less|lower)\s+than|at\s+least|minimum|'
                  r'no\s+less\s+than|greater\s+than\s+or\s+equal)\b', re.I)
_MONEY = dict(billion=1000.0, bn=1000.0, million=1.0, mm=1.0, m=1.0, thousand=0.001, k=0.001)


def clause_id(provision):
    """Identity of a clause: its field, normalised wording and location (not its position)."""
    text = ' '.join(str(provision.get('original_text') or provision.get('value') or '').split())
    return fingerprint(dict(field=provision['field'], wording=text.lower(),
                            location=str(provision.get('location'))))


def propose_threshold(text, field=None):
    """Threshold, unit and direction PROPOSED from the clause wording, or why not.

    status: proposed | ambiguous (number or direction unclear) | unit_review (a number was
    found but its unit does not fit the clause type; the analyst must state the value in the
    right unit, nothing is converted)."""
    nums = []
    for m in _NUM.finditer(text or ''):
        raw = m.group(2).replace(',', '')
        if re.match(r'(19|20)\d\d$', raw) and not (m.group(1).strip() or m.group(3)):
            continue                                       # a year
        nums.append((m.group(1).strip(), float(raw), (m.group(3) or '').lower()))
    mx, mn = bool(_MAX.search(text or '')), bool(_MIN.search(text or ''))
    if len(nums) != 1:
        return dict(status='ambiguous', reason=f'{len(nums)} numbers found in the clause; the '
                                               'threshold cannot be chosen from the wording')
    if mx == mn:
        return dict(status='ambiguous', reason='the direction (maximum or minimum) is not '
                                               'stated unambiguously in the clause')
    cur, val, unit = nums[0]
    direction = 'maximum' if mx else 'minimum'
    stated = f'{val:g}{unit}' if unit else (f'${val:g}' if cur else f'{val:g}')
    kind = 'ratio' if field in ('leverage_covenant', 'coverage_covenant') else \
        'money' if field == 'liquidity_requirement' else None
    is_ratio = unit in ('x', 'times')
    is_money = bool(cur) or unit in _MONEY
    if unit in ('%', 'percent'):
        return dict(status='unit_review', stated=stated, direction=direction,
                    reason=f'the clause states {stated} as a percentage: whether this is a ratio '
                           'of 1.5x or 150x (or another convention) is not stated; the analyst '
                           'must give the threshold in the covenant unit')
    if kind == 'ratio' and not is_ratio:
        return dict(status='unit_review', stated=stated, direction=direction,
                    reason=f'{stated} has no ratio unit (x or times) for a ratio covenant; the '
                           'analyst must confirm the unit and give the threshold')
    if kind == 'money' and not is_money:
        return dict(status='unit_review', stated=stated, direction=direction,
                    reason=f'{stated} is not stated as an amount of money for a liquidity '
                           'requirement; the analyst must confirm the unit and give USD m')
    if kind is None and not (is_ratio or is_money):
        return dict(status='unit_review', stated=stated, direction=direction,
                    reason=f'{stated} has no stated unit; the analyst must resolve it')
    if is_ratio and kind != 'money':
        return dict(status='proposed', value=val, unit='x', stated=stated, direction=direction)
    if is_money and kind != 'ratio':
        scale = _MONEY.get(unit)
        if scale is None:                                  # a bare currency amount in dollars
            scale = 1e-6
        return dict(status='proposed', value=round(val * scale, 6), unit='USD m', stated=stated,
                    direction=direction)
    return dict(status='unit_review', stated=stated, direction=direction,
                reason=f'{stated} does not match the unit of this covenant type; the analyst '
                       'must resolve it')


def _doc(session, side):
    rec = session.documents.get(side)
    return (rec, rec['document_meta']['sha256']) if rec else (None, None)


def _located(session, side, pv):
    """Current index of the clause a provenance cites, or None (document hash AND clause
    identity must match the current document)."""
    rec, sha = _doc(session, side)
    if rec is None or sha != pv.get('document_sha256'):
        return None
    for i, p in enumerate(rec['provisions']):
        if p['field'] in COVENANT_FIELDS and clause_id(p) == pv.get('clause_id'):
            return i
    return None


def source_problems(session, sides):
    """Covenants whose provenance no longer matches the current document (WS-CV-R03): they are
    stale, whatever the stored provenance state says."""
    out = []
    for side in sides:
        for cid, m in session.cov.package(side)['meta'].items():
            pv = m.get('provenance')
            if pv and (pv.get('state') != 'current' or _located(session, side, pv) is None):
                out.append(f'covenant {cid} of Package {side} cites a document clause that is '
                           'no longer in the current document')
    return out


def _adopted(session, side):
    out = {}
    for cid, m in session.cov.package(side)['meta'].items():
        pv = m.get('provenance')
        if pv:
            out.setdefault(pv.get('clause_id'), []).append((cid, pv))
    return out


def clauses(session, side):
    """Every covenant-relevant document provision of one side with its provenance and its
    clause-level execution state (D-WS1). No covenant is created here. 'Executed' is only ever
    taken from the current verified covenant report; confirmation alone gives 'confirmed and
    ready'. The existing review of information-only provisions cannot confirm them, so the
    source confirmation of a clause IS the analyst's explicit adoption (or retention)."""
    rec, sha = _doc(session, side)
    if not rec:
        return []
    meta = rec['document_meta']
    cw = session.cov
    adopted = _adopted(session, side)
    retained = {x['source'].get('clause_id'): x for x in cw.package(side)['info_only']
                if isinstance(x.get('source'), dict)
                and x['source'].get('document_sha256') == sha}
    cov_rows = {}
    for r in cv.execution_coverage(cw, side, *session.coverage_report(side)):
        cov_rows.setdefault(r['covenant'], r)
    out = []
    for i, p in enumerate(rec['provisions']):
        f = p['field']
        if f not in COVENANT_FIELDS and f not in CONSEQUENCE_FIELDS:
            continue
        text = p.get('original_text') or str(p.get('value') or '')
        cl = clause_id(p)
        row = dict(side=side, index=i, clause_id=cl, field=f,
                   kind=COVENANT_FIELDS.get(f) or CONSEQUENCE_FIELDS[f], document=meta['name'],
                   sha256=sha, location=p.get('location'), wording=text, covenant_id=None,
                   provenance_current=None, proposal=None, conflicts=[])
        if f in CONSEQUENCE_FIELDS:
            row.update(state='consequence_not_executed',
                       detail='recorded as a document clause only: cures, rights and draw '
                              'restrictions are not executed')
            out.append(row)
            continue
        mine = adopted.get(cl, [])
        if mine:
            cid, pv = mine[0]
            cur = pv.get('state') == 'current' and pv.get('document_sha256') == sha
            row.update(covenant_id=cid, provenance_current=cur)
            if len(mine) > 1:
                row['conflicts'].append('adopted more than once: ' + ', '.join(c for c, _ in mine))
            if cl in retained:
                row['conflicts'].append('also retained as unsupported')
            c = cw.covenant(side, cid)
            gaps = cv.missing_fields(c)
            if not cur:
                state, detail = 'stale', f'covenant {cid}: its source document or clause changed'
            elif gaps:
                state, detail = 'partial', f'covenant {cid} is partially defined; missing: ' + \
                    '; '.join(gaps[:3])
            else:
                base = cov_rows.get(cid, {})
                state = base.get('status', 'confirmed_ready')
                detail = f'adopted as covenant {cid}; ' + base.get('detail', '')
            if row['conflicts']:
                state, detail = 'conflict', detail + ' CONFLICT: ' + '; '.join(row['conflicts'])
            row.update(state=state, detail=detail)
        elif cl in retained:
            row.update(state='confirmed_unsupported', detail=retained[cl]['reason'])
        else:
            prop = propose_threshold(text, f)
            row['proposal'] = prop
            if prop['status'] == 'ambiguous':
                row.update(state='ambiguous', detail=prop['reason'])
            elif prop['status'] == 'unit_review':
                row.update(state='ambiguous', detail='UNIT REVIEW: ' + prop['reason'])
            else:
                row.update(state='unconfirmed',
                           detail='not yet reviewed: adopt it with an analyst-chosen definition '
                                  'or retain it as unsupported; nothing is inferred from the '
                                  'threshold alone')
        out.append(row)
    present = {r['clause_id'] for r in out}
    for cl, mine in adopted.items():          # covenants citing a clause no longer present
        if cl not in present:
            for cid, pv in mine:
                out.append(dict(side=side, index=pv.get('provision_index'), clause_id=cl,
                                field=pv['field'], kind=COVENANT_FIELDS.get(pv['field'], ''),
                                document=pv.get('document_name'), sha256=pv.get('document_sha256'),
                                location=pv.get('location'), wording=pv.get('wording'),
                                covenant_id=cid, provenance_current=False, proposal=None,
                                conflicts=[], state='stale',
                                detail=f'covenant {cid} cites a clause that is no longer in '
                                       'the current document: reconfirm or remove it'))
    return out


def _find(session, side, index):
    rec, sha = _doc(session, side)
    if not rec or not (0 <= index < len(rec['provisions'])):
        raise cv.CovenantInputError(['no such document clause'])
    return rec, sha, rec['provisions'][index]


def adopt(session, side, index, preset, covenant_id, who, first_test_date=None,
          resolved_value=None, resolution_note=None, replace=False):
    """Create a covenant draft from a document clause (the analyst's source confirmation).

    The threshold and direction come from the wording only when unambiguous AND its unit fits
    the clause type; with a unit review the analyst must pass ``resolved_value`` (in the
    covenant unit) and a note. The definition is the analyst's chosen preset (a labelled
    convention, not read from the document). Without ``first_test_date`` the covenant stays
    partial. A clause already adopted or retained is refused unless ``replace`` is true."""
    rec, sha, p = _find(session, side, index)
    if p['field'] not in COVENANT_FIELDS:
        raise cv.CovenantInputError([f'a {p["field"]} clause is not adoptable as a covenant'])
    if preset not in PRESET_CHOICES[p['field']]:
        raise cv.CovenantInputError([f'preset {preset!r} does not fit a {p["field"]} clause'])
    if not isinstance(who, str) or not who.strip():
        raise cv.CovenantInputError(['an analyst name is required'])
    cl = clause_id(p)
    cw = session.cov
    existing = _adopted(session, side).get(cl, [])
    retained = [x for x in cw.package(side)['info_only']
                if isinstance(x.get('source'), dict) and x['source'].get('clause_id') == cl]
    if (existing or retained) and not replace:
        raise cv.CovenantInputError([
            'this clause is already ' + ('adopted as covenant ' + existing[0][0] if existing
                                         else 'retained as unsupported') +
            ': replace the earlier decision explicitly (replace=True) or remove it first'])
    if covenant_id in cw.ids(side) and not (replace and existing and existing[0][0] == covenant_id):
        raise cv.CovenantInputError([f'covenant id {covenant_id!r} already exists in Package '
                                     f'{side}'])
    text = p.get('original_text') or str(p.get('value') or '')
    prop = propose_threshold(text, p['field'])
    value, unit = prop.get('value'), prop.get('unit')
    note = None
    if prop['status'] == 'unit_review':
        if resolved_value is None or not (resolution_note or '').strip():
            raise cv.CovenantInputError([prop['reason'], 'give the threshold in the covenant '
                                                         'unit (resolved_value) and a note '
                                                         '(resolution_note)'])
        value, note = float(resolved_value), resolution_note.strip()
        unit = 'x' if p['field'] != 'liquidity_requirement' else 'USD m'
    elif resolved_value is not None and prop['status'] == 'proposed' and \
            abs(float(resolved_value) - prop['value']) > 1e-12:
        value, note = float(resolved_value), (resolution_note or '').strip() or \
            'analyst override of the proposed value'
    probe = cv.new_covenant(preset, covenant_id)
    if probe['operator'] and prop.get('direction'):
        want = 'maximum' if probe['operator'] in ('<=', '<') else 'minimum'
        if want != prop['direction']:
            raise cv.CovenantInputError([f'the clause states a {prop["direction"]} but preset '
                                         f'{preset} is a {want}: choose another definition'])
    if replace:
        for cid_old, _ in existing:
            cw.remove_covenant(side, cid_old)
        cw.package(side)['info_only'] = [x for x in cw.package(side)['info_only']
                                         if x not in retained]
    cov = cw.add_covenant(side, preset, covenant_id)
    if value is not None and first_test_date:
        cov['threshold'] = dict(schedule=[{'from': first_test_date, 'value': value}])
    cw.package(side)['meta'][covenant_id] = dict(
        source='document', provenance=dict(
            document_name=rec['document_meta']['name'], document_sha256=sha,
            clause_id=cl, provision_index=index, field=p['field'], location=p.get('location'),
            wording=text, stated=prop.get('stated'), normalized_value=value, unit=unit,
            direction=prop.get('direction'), proposal_status=prop['status'],
            unit_resolution=note,
            definition=f'analyst-selected preset {preset} (not read from the document)',
            convention='analyst-stated first test date' if first_test_date else
            'first test date not stated: partial', adopted_by=who.strip(), state='current'))
    cw.touch()
    return covenant_id


def retain_unsupported(session, side, index, reason, who, replace=False):
    """The analyst has read the clause and records that it cannot be executed here: it is kept
    information-only with its source (confirmed but not executed). Refused when the clause is
    already adopted as a covenant (unless ``replace``)."""
    rec, sha, p = _find(session, side, index)
    if p['field'] not in COVENANT_FIELDS:
        raise cv.CovenantInputError([f'a {p["field"]} clause is not a covenant clause'])
    if not (isinstance(who, str) and who.strip()) or not (reason or '').strip():
        raise cv.CovenantInputError(['an analyst name and a reason are required'])
    cl = clause_id(p)
    cw = session.cov
    existing = _adopted(session, side).get(cl, [])
    already = [x for x in cw.package(side)['info_only']
               if isinstance(x.get('source'), dict) and x['source'].get('clause_id') == cl]
    if existing and not replace:
        raise cv.CovenantInputError([f'this clause is adopted as covenant {existing[0][0]}: it '
                                     'cannot also be information-only (replace explicitly)'])
    if already:
        return
    for cid_old, _ in existing:
        cw.remove_covenant(side, cid_old)
    cw.package(side)['info_only'].append(dict(
        id=f'doc{index}', label=p['field'], metric=None, reason=reason.strip(), draft=None,
        source=dict(provision_index=index, clause_id=cl, document_sha256=sha,
                    location=p.get('location'), reviewed_by=who.strip())))
    cw.touch()


def source_changed(session, side):
    """A document for ``side`` was replaced, changed or detached: every covenant citing a clause
    that is no longer present has its confirmation withdrawn and its provenance marked as no
    longer matching its source; clauses retained as unsupported from the old document are
    dropped."""
    cw = session.cov
    hit = False
    for cid, m in cw.package(side)['meta'].items():
        pv = m.get('provenance')
        if pv and pv.get('state') == 'current' and _located(session, side, pv) is None:
            pv['state'] = 'source_changed'
            hit = True
    rec, sha = _doc(session, side)
    present = {clause_id(p) for p in (rec['provisions'] if rec else [])
               if p['field'] in COVENANT_FIELDS}
    keep = [x for x in cw.package(side)['info_only']
            if not (isinstance(x.get('source'), dict)
                    and (x['source'].get('document_sha256') != sha
                         or x['source'].get('clause_id') not in present))]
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
    rows = [r for r in cv.execution_coverage(session.cov, side, *session.coverage_report(side))
            if r['covenant'] not in shown]
    for c in docs:
        rows.append(dict(side=side, covenant=c['covenant_id'] or c['field'],
                         clause=f'{c["kind"]} ({c["location"]})', status=c['state'],
                         detail=c['detail']))
    return rows


__all__ = ['COVENANT_FIELDS', 'CONSEQUENCE_FIELDS', 'PRESET_CHOICES', 'adopt', 'clause_id',
           'clauses', 'coverage_rows', 'propose_threshold', 'retain_unsupported',
           'source_changed', 'source_problems']
