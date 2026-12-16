"""Integrated path inspection (CV11 W5): the covenant observations of ONE verified path next to
its financial outcome. Everything is read from the verified observation records and outcome
set of the run on screen; nothing is recomputed. Dates are exact or absent (an unavailable
date is shown as unavailable, never invented), and the chronological view implies no
causality: same-date items are marked as such and ordered only where the contract orders them
(the covenant's own test-versus-determination rule)."""

CLASS_LABELS = {
    'financial_default': 'Financial default (payment or maturity)',
    'test_failure': 'Covenant test failed',
    'uncured_breach': 'Uncured breach',
    'eod': 'Contractual event of default observed (not enforced)',
    'eod_before_default': 'Contractual EoD observed before the payment default',
    'eod_no_default': 'Contractual EoD without a payment default',
    'default_no_eod': 'Payment default without a contractual EoD',
    'unknown': 'Unknown covenant outcome (not zero)',
    'compliant': 'Known compliant (no failure on any covenant)',
    'inactive': 'Springing covenant inactive on every test',
    'migration': 'Test-failure class differs between Package A and Package B',
}


def _cov(rec, cid):
    return next(c for c in rec.covenants if c['covenant_id'] == cid)


def _cls(c, name):
    o = (c.get('outcomes') or {}).get(name) or {}
    return o.get('cls')


def _eods(c):
    return sorted(ep['eod_date'] for ep in c['episodes'] if ep.get('eod_date')
                  and ep.get('eod_state') == 'CONTRACTUAL_EVENT_OF_DEFAULT')


def path_summary(obs, outcome, i):
    """One path: financial status and the per-covenant classes (for the class lists)."""
    rec = obs.records[i]
    covs = {}
    for c in rec.covenants:
        covs[c['covenant_id']] = dict(
            status=c['status'], test_failure=_cls(c, 'test_failure'),
            uncured_breach=_cls(c, 'uncured_breach'), eod=_cls(c, 'contractual_eod'),
            eod_dates=_eods(c), episodes=len(c['episodes']),
            inactive_always=bool(c['tests']) and all(t['lifecycle'] in ('INACTIVE', 'CENSORED')
                                                     for t in c['tests'])
            and any(t['lifecycle'] == 'INACTIVE' for t in c['tests']))
    return dict(path_id=str(outcome.path_id), status=outcome.status,
                defaulted=bool(outcome.defaulted),
                default_date=str(outcome.default_date) if outcome.default_date else None,
                default_type=outcome.default_type, covenants=covs)


def classes(obs_a, obs_b=None):
    """Path ids by class for the run on screen (Package A's view; migration needs B)."""
    out = {k: [] for k in CLASS_LABELS}
    outs = obs_a.outcome_set.outcomes
    for i, o in enumerate(outs):
        s = path_summary(obs_a, o, i)
        pid = s['path_id']
        cv = s['covenants']
        any_eod = [d for c in cv.values() for d in c['eod_dates']]
        if s['defaulted']:
            out['financial_default'].append(pid)
        if any(c['test_failure'] == 'KNOWN_EVENT' for c in cv.values()):
            out['test_failure'].append(pid)
        if any(c['uncured_breach'] == 'KNOWN_EVENT' for c in cv.values()):
            out['uncured_breach'].append(pid)
        if any_eod:
            out['eod'].append(pid)
            if not s['defaulted']:
                out['eod_no_default'].append(pid)
            elif s['default_date'] and min(any_eod) < s['default_date']:
                out['eod_before_default'].append(pid)
        elif s['defaulted'] and all(c['eod'] == 'KNOWN_NO_EVENT' for c in cv.values()):
            out['default_no_eod'].append(pid)
        if any('UNKNOWN' in (c['test_failure'], c['eod'], c['uncured_breach'])
               for c in cv.values()):
            out['unknown'].append(pid)
        if cv and all(c['test_failure'] == 'KNOWN_NO_EVENT' for c in cv.values()):
            out['compliant'].append(pid)
        if any(c['inactive_always'] for c in cv.values()):
            out['inactive'].append(pid)
        if obs_b is not None:
            sb = path_summary(obs_b, obs_b.outcome_set.outcomes[i], i)['covenants']
            if any(cv[k]['test_failure'] != sb[k]['test_failure'] for k in cv if k in sb):
                out['migration'].append(pid)
    return out


# ------------------------------------------------------------------ one path
def test_rows(c):
    """Per test: dates, lifecycle, the measured quantities and the activation / liquidity
    components that decided it. Unavailable is not failed."""
    rows = []
    for t in c['tests']:
        a = t.get('activation') or {}
        sh = t.get('shadow') or {}
        liq = t.get('liquidity') or {}
        rows.append(dict(
            test=t['seq'], measured=t['M'], released=t.get('R'), tested=t['T'],
            lifecycle=t['lifecycle'], metric=t.get('metric'), threshold=t.get('threshold'),
            headroom=t.get('headroom_abs'),
            numerator=t.get('numerator') if t.get('numerator') is not None
            else sh.get('numerator'),
            denominator=t.get('denominator') if t.get('denominator') is not None
            else sh.get('denominator'),
            activation=a.get('state'), utilisation=a.get('utilisation'),
            drawn=a.get('drawn'), commitment=a.get('commitment'),
            cash=liq.get('cash'), counted_undrawn=liq.get('counted_undrawn'),
            excluded_undrawn=liq.get('excluded_undrawn'),
            excluded_reason=liq.get('excluded_reason'),
            reason=t.get('reason') or a.get('reason'),
            source_snapshot=(t.get('snapshot_hash') or '')[:10],
            source_date=t.get('stock_source_date')))
    return rows


def episode_rows(c):
    out = []
    for ep in c['episodes']:
        cure = ep.get('cure_right') or {}
        req = (cure.get('required') or {})
        out.append(dict(
            breach=ep['breach_date'], determination=ep.get('determination_date'),
            eod_state=ep.get('eod_state'), eod_date=ep.get('eod_date'),
            notice='; '.join(f'{n["state"]}' + (f' {n["date"]}' if n.get('date') else '')
                             for n in ep.get('notice', [])),
            notice_basis=ep.get('notice_basis'),
            cure_window=(cure.get('window') or {}).get('state'),
            cure_boundary=req.get('boundary_amount'),
            cure_sufficient=req.get('boundary_sufficient'),
            cure_exercised=cure.get('exercised', False),
            closed=str(ep.get('closed')) if ep.get('closed') else None,
            rights='; '.join(f'{r["id"]}: {r["status"]}' for r in ep.get('rights', []))))
    return out


def clock_rows(c):
    rows = []
    for ep in c['episodes']:
        for k in ep.get('clocks', []):
            rows.append(dict(breach=ep['breach_date'], clock=k.get('clock'), state=k.get('state'),
                             date=k.get('date'), last_day=k.get('last_day')))
    return rows


def timeline(obs, outcome, i, package):
    """Chronological covenant and financial dates of one path. Each entry says what it is and
    whether its date is exact; the order within one date is stated, never assumed."""
    rec = obs.records[i]
    docs = {c['id']: c for c in package.covenants}
    ev = []

    def add(date, source, covenant, what, detail='', exact=True, rank=5):
        ev.append(dict(date=date, source=source, covenant=covenant, event=what, detail=detail,
                       exact=exact, rank=rank))

    if outcome.defaulted:
        add(str(outcome.default_date), 'financial', '', 'Financial default',
            f'{outcome.default_type}' + (f' ({outcome.status})' if outcome.status else ''),
            rank=3)
    for c in rec.covenants:
        cid = c['covenant_id']
        order = (docs.get(cid, {}).get('breach') or {}).get('same_day_order')
        t_rank = 2 if order != 'determination_before_test' else 4
        d_rank = 4 if order != 'determination_before_test' else 2
        for t in c['tests']:
            if t['lifecycle'] in ('FAIL', 'NOT_TESTABLE', 'DOMAIN_UNDEFINED',
                                  'ACTIVATION_UNDETERMINED'):
                add(t['T'], 'covenant', cid, f'Test {t["seq"]}: {t["lifecycle"]}',
                    f'measured {t["M"]}, released {t.get("R")}; ' + (t.get('reason') or ''),
                    rank=t_rank)
        for ep in c['episodes']:
            add(ep['breach_date'], 'covenant', cid, 'Breach (failed test)',
                'episode opened', rank=t_rank + 0.5)
            for n in ep.get('notice', []):
                add(n['date'], 'covenant', cid, f'Notice {n["state"].lower()}',
                    n.get('basis', '') or (f'deadline {n["deadline"]}' if n.get('deadline')
                                           else ''), exact=bool(n.get('date')), rank=6)
            for k in ep.get('clocks', []):
                add(k['date'], 'covenant', cid, f'{k["clock"].capitalize()} clock {k["state"]}',
                    f'last day {k["last_day"]}' if k.get('last_day') else '', rank=6)
            if ep.get('determination_date'):
                add(ep['determination_date'], 'covenant', cid, 'Determination', '', rank=d_rank)
            if ep.get('eod_date'):
                add(ep['eod_date'], 'covenant', cid, 'Contractual event of default observed',
                    'observed only: no acceleration or other consequence is executed',
                    rank=d_rank + 0.5)
            elif ep.get('eod_state') not in (None, 'NONE', 'NO_EVENT_OF_DEFAULT'):
                add(None, 'covenant', cid, f'Event-of-default state {ep["eod_state"]}',
                    'date unavailable', exact=False, rank=9)
            for r in ep.get('rights', []):
                if r.get('eligible_since'):
                    add(r['eligible_since'], 'covenant', cid,
                        f'Right "{r["id"]}" eligible', 'record only: never exercised', rank=7)
    ev.sort(key=lambda e: (e['date'] is None, e['date'] or '', e['rank'], e['covenant'],
                           e['event']))
    prev = None
    for e in ev:
        e['same_date_as_previous'] = e['date'] is not None and e['date'] == prev
        prev = e['date']
        del e['rank']
    return ev


def financial_context(outcome):
    return dict(path_id=str(outcome.path_id), status=outcome.status,
                defaulted=bool(outcome.defaulted),
                default_date=str(outcome.default_date) if outcome.default_date else None,
                default_type=outcome.default_type,
                refusal=getattr(outcome, 'refusal_reason', None))


def ab_rows(obs_a, obs_b, i):
    """Path-level A vs B: per covenant, the failure class, first failed-test date and first
    contractual EoD date of each package (earlier protection is a fact about dates, not a
    claim about lower losses)."""
    out = []
    for c in obs_a.records[i].covenants:
        cb = _cov(obs_b.records[i], c['covenant_id'])
        row = dict(covenant=c['covenant_id'])
        for lab, x in (('A', c), ('B', cb)):
            fails = [t['T'] for t in x['tests'] if t['lifecycle'] == 'FAIL']
            row[f'{lab}_test_failure'] = _cls(x, 'test_failure')
            row[f'{lab}_first_failed_test'] = fails[0] if fails else None
            row[f'{lab}_first_eod'] = (_eods(x) or [None])[0]
            row[f'{lab}_eod_class'] = _cls(x, 'contractual_eod')
        a, b = row['A_first_failed_test'], row['B_first_failed_test']
        row['earlier_in'] = ('B' if a and b and b < a else 'A' if a and b and a < b else
                             'same date' if a and b else 'n/a')
        out.append(row)
    return out


__all__ = ['CLASS_LABELS', 'ab_rows', 'classes', 'clock_rows', 'episode_rows',
           'financial_context', 'path_summary', 'test_rows', 'timeline']
