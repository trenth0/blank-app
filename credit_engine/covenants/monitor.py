"""CV3 - covenant calendar, test lifecycle, breach episodes, notice/grace/cure clocks,
contractual event-of-default records, conditional-rights records and cure-right records
(CD10a). Observational only: every output is a record; nothing is exercised, no cash moves,
no acceleration, no change to payment or maturity default (CD12).

Runs over a MeasurementSet (in-engine sidecar or stored replay, CV4). Every recorded
transition is dated no earlier than the information it uses (no look-ahead): a test reads
only the snapshot of its own measurement date, released on or before its test date; a
notice delivery is used only from its own date. Synthetic data only."""
import datetime as _dt

from credit_engine.covenants.metrics import activation, evaluate, threshold_for
from credit_engine.timing.calendar import add_months

DAY = _dt.timedelta(days=1)
STATUS = {'determined': None, 'not_testable': 'NOT_TESTABLE',
          'domain_undefined': 'DOMAIN_UNDEFINED', 'not_applicable': 'NOT_APPLICABLE'}
UNKNOWN_TESTS = ('NOT_TESTABLE', 'DOMAIN_UNDEFINED', 'ACTIVATION_UNDETERMINED')
NON_FAILURES = ('PASS', 'INACTIVE', 'NO_FAILURE_ACTIVATION_UNDETERMINED', 'NOT_APPLICABLE')
SHADOW_KEYS = ('outcome', 'status', 'domain_class', 'numerator', 'denominator', 'metric',
               'compared_metric', 'headroom_abs', 'headroom_rel', 'knife_edge',
               'ebitda_cushion', 'cure_required', 'metric_not_finite', 'liquidity')


class NoticeInputError(ValueError):
    """A notice input is inconsistent with the breach it refers to."""


def _d(s):
    return _dt.date.fromisoformat(s) if isinstance(s, str) else s


def _iso(d):
    return d.isoformat() if isinstance(d, _dt.date) else d


def calendar(cov, ms):
    """Deterministic test records (seq, M, R, T) of one covenant, or a refusal reason."""
    t = cov['timing']
    lag = ms.binding['lag_days']
    if lag < 1:
        return None, f'reporting lag {lag} < 1 day: a test could read same-day state (CD5)'
    horizon = _d(ms.binding['horizon_end'])
    out, k = [], 0
    while True:
        m = add_months(t['first'], k * t['frequency_months'], roll='eom')
        if m >= horizon or (t['last'] is not None and m > t['last']):
            break
        r = m + _dt.timedelta(days=lag)
        if t['test_date']['rule'] == 'on_delivery':
            test = r
        else:
            test = m + _dt.timedelta(days=t['test_date']['days'])
            if test < r:
                return None, f'test date {test} precedes the release date {r} (T < R)'
        out.append(dict(seq=k + 1, M=m, R=r, T=test))
        k += 1
    return out, None


def _alive_end(ms):
    if ms.binding['path_end'] is not None:
        return _d(ms.binding['path_end']), 'path_ended'
    return _d(ms.binding['horizon_end']) - DAY, 'after_horizon'


def _notice(cov, b, inputs):
    """Notice transitions and the cure anchor it gives: (states, anchor, anchor_known_on,
    label). anchor None with anchor_known_on = date means UNDETERMINED from that date."""
    nd = cov['breach']['notice_days']
    if nd is None:
        return [], None, None, 'not_required'
    dl = b + _dt.timedelta(days=nd)
    spec = inputs.get(cov['id']) if inputs else None
    rule = (spec or {}).get('rule', 'unknown')
    late_rule = cov['breach']['late_notice_rule']
    miss_rule = cov['breach']['missing_notice_rule']
    states = [dict(date=_iso(b), state='PENDING', deadline=_iso(dl))]
    if rule == 'assumed':
        k = spec.get('days')
        if spec.get('accepted') is not True or type(k) is not int or not 0 <= k <= nd:
            raise NoticeInputError('an assumed notice needs accepted=true and days within the '
                                   f'notice window [0, {nd}] (CD6)')
        x = b + _dt.timedelta(days=k)
        states = ([] if k == 0 else states) + [dict(date=_iso(x), state='DELIVERED',
                                                    basis='assumed_within_window')]
        return states, x, x, 'assumed_within_window'
    if rule == 'dated':
        dv = spec.get('deliveries', {}).get(_iso(b))
        if dv is None:
            rule = 'unknown'
        elif dv == 'none':
            states.append(dict(date=_iso(dl + DAY), state='MISSING'))
            if miss_rule == 'clock_from_deadline':
                return states, dl, dl + DAY, 'missing_clock_from_deadline'
            return states, None, dl + DAY, 'missing_contract_silent'
        else:
            x = _d(dv)
            if x < b:
                raise NoticeInputError(f'notice delivery {x} precedes breach identification {b}')
            if x <= dl:
                states.append(dict(date=_iso(x), state='DELIVERED'))
                return states, x, x, 'delivered'
            states.append(dict(date=_iso(dl + DAY), state='NOT_DELIVERED_BY_DEADLINE'))
            states.append(dict(date=_iso(x), state='LATE'))
            if late_rule == 'clock_from_deadline':
                return states, dl, dl + DAY, 'late_clock_from_deadline'
            return states, None, dl + DAY, 'late_contract_silent'
    if rule != 'unknown':
        raise NoticeInputError(f'unknown notice rule {rule!r}')
    states.append(dict(date=_iso(dl + DAY), state='UNKNOWN'))
    return states, None, dl + DAY, 'unknown'


def _episode(cov, seq, test, inputs):
    """Analytic clock timeline of one breach episode opened by a failed test."""
    br = cov['breach']
    b = test['T']
    notice, n_anchor, n_known, n_label = _notice(cov, b, inputs)
    clocks, lasts, undetermined = [], [], None
    g, c = br['grace_days'], br['cure_days']
    grace_last = b + _dt.timedelta(days=g) if g else None
    if g:
        clocks.append(dict(date=_iso(b), clock='grace', state='RUNNING', last_day=_iso(grace_last)))
        clocks.append(dict(date=_iso(grace_last + DAY), clock='grace', state='EXPIRED'))
        lasts.append(grace_last)
    cure_last = cure_opens = None
    if c:
        a = br['cure_anchor']
        if a == 'breach':
            anchor, known = b, b
        elif a == 'grace_end':
            anchor, known = grace_last, grace_last + DAY
        else:
            anchor, known = n_anchor, n_known
        if a == 'notice':
            clocks.append(dict(date=_iso(b), clock='cure', state='NOT_STARTED'))
        if anchor is None:
            undetermined = f'cure clock anchor undetermined (notice {n_label})'
            clocks.append(dict(date=_iso(known), clock='cure', state='UNDETERMINED',
                               reason=undetermined))
        else:
            cure_last = anchor + _dt.timedelta(days=c)
            cure_opens = known                       # the day the cure clock starts running
            clocks.append(dict(date=_iso(known), clock='cure', state='RUNNING',
                               last_day=_iso(cure_last)))
            clocks.append(dict(date=_iso(cure_last + DAY), clock='cure', state='EXPIRED'))
            lasts.append(cure_last)
    clocks.sort(key=lambda c: c['date'])          # chronological (stable for equal dates)
    if undetermined:
        det = None
        lower = max([grace_last or b, b + _dt.timedelta(days=c)]) + DAY
    else:
        det = max(lasts) + DAY if lasts else b
        lower = det
    return dict(seq=seq, breach_date=b, test_seq=test['seq'], notice=notice,
                notice_basis=n_label, clocks=clocks, grace_last=grace_last,
                cure_last=cure_last, cure_opens=cure_opens, determination=det,
                determination_lower_bound=lower,
                undetermined=undetermined, failures=[], closed=None)


def _rights(cov, ep, alive_end):
    out = []
    for r in cov['rights']:
        trig = r['trigger']
        if trig == 'on_failed_test':
            when = ep['breach_date']
        elif trig == 'on_grace_expiry':
            when = ep['grace_last'] + DAY if ep['grace_last'] else ep['breach_date']
        else:
            when = ep['eod_date']
        rec = dict(id=r['id'], trigger=trig, eligible_since=None, exercisable=None,
                   exercised=False, terminated_on=None, status=None)
        closed = ep['closed']
        if trig == 'on_eod_determination' and ep['eod_state'] == 'undetermined':
            rec['status'] = 'undetermined'
        elif trig == 'on_eod_determination' and ep['eod_state'].startswith('censored'):
            rec['status'] = 'censored'
        elif when is None or when > alive_end:
            rec['status'] = 'not_eligible_while_alive' if when is None else 'censored'
        elif closed and closed['date'] <= when and not (trig == 'on_failed_test'):
            rec['status'] = 'not_eligible (episode cured first)'
        elif trig == 'on_grace_expiry' and ep.get('compliance_cure_undetermined') and \
                _d(ep['compliance_cure_undetermined']) <= when:
            rec['status'] = 'undetermined'          # a possible earlier cure may have prevented it
        else:
            rec.update(eligible_since=_iso(when), status='eligible',
                       exercisable=True if r['preconditions'] == 'none' else None)
            if closed and r['termination'] == 'on_episode_cure':
                rec['terminated_on'] = _iso(closed['date'])
        out.append(rec)
    return out


def _cure_right(cov, ep, fail_eval):
    """CD10a record (no cash, no exercise). Eligibility arises on breach identification; the
    exercise window is derived from the actual contractual cure anchor: it opens on the day
    the cure clock starts running (breach date, notice delivery, day after grace expiry, or
    day after the notice deadline under a stated deadline rule) and closes on the period's
    last day ("within k days after A" ends on A + k). No cure period means no window; an
    undetermined anchor means the window is undetermined (never asserted open)."""
    ec = cov['equity_cure']
    if not ec.get('allowed'):
        return None
    if cov['breach']['cure_days'] == 0:
        window = dict(state='no_cure_period', opens=None, last=None, reason='no cure period stated')
    elif ep['cure_last'] is None:
        window = dict(state='undetermined', opens=None, last=None, reason=ep['undetermined'])
    else:
        window = dict(state='determined', opens=_iso(ep['cure_opens']), last=_iso(ep['cure_last']),
                      reason=None)
    return dict(eligible_at=_iso(ep['breach_date']), uses_so_far=0, consecutive_so_far=0,
                within_use_limits=ec['max_uses_total'] > 0 and ec['max_consecutive'] > 0,
                window=window, window_open_while_alive=None,
                required=fail_eval.get('cure_required'), exercised=False,
                note='record only (CD10a): no equity contribution is assumed or modelled')


def _window_alive(cr, ep, alive_end):
    """Whether the exercise window opened while the path was alive and the episode open."""
    w = cr['window']
    end = alive_end if ep['closed'] is None else min(alive_end, ep['closed']['date'])
    if w['state'] == 'no_cure_period':
        return False
    if w['state'] == 'undetermined':
        return None if ep['breach_date'] <= end else False
    return _d(w['opens']) <= end


def monitor_covenant(cov, package, ms, inputs=None):
    """Observational record of one covenant on one measurement set."""
    rec = dict(covenant_id=cov['id'], metric=cov['metric'], status='executed', reason=None,
               basis=None, tests=[], episodes=[], outcomes=None)
    basis = package.basis_of(cov)
    if basis is None:
        rec.update(status='not_executed', reason='contract-silent measurement basis without an '
                                                 'accepted analyst convention (T14, CD4)')
        rec['outcomes'] = _not_run('not executed', cov)
        return rec
    rec['basis'] = basis
    cal, why = calendar(cov, ms)
    if cal is None:
        rec.update(status='refused', reason=why, outcomes=_not_run(why, cov))
        return rec
    alive_end, end_reason = _alive_end(ms)
    horizon = _d(ms.binding['horizon_end'])
    open_ep = None
    try:
        for t in cal:
            row = dict(seq=t['seq'], M=_iso(t['M']), R=_iso(t['R']), T=_iso(t['T']))
            th = threshold_for(cov, t['M'], t['T'])
            if t['T'] > alive_end:
                row.update(lifecycle='CENSORED', reason='after_horizon' if t['T'] >= horizon
                           and end_reason == 'after_horizon' else end_reason, threshold=th)
                rec['tests'].append(row)
                continue
            snap, miss = ms.snapshot_for(t['M'], t['T'])
            if snap is None:
                row.update(lifecycle='NOT_TESTABLE', reason=miss, threshold=th,
                           open_episode=open_ep['seq'] if open_ep is not None else None)
                rec['tests'].append(row)
                if open_ep is not None:
                    _during_episode(cov, open_ep, t, row)
                continue
            ev = evaluate(cov, snap, basis, th)
            row.update(ev, snapshot_hash=snap.content_hash, stock_source_date=snap.stock(basis)[
                'stock_source_date'], lifecycle=ev['outcome'] or STATUS[ev['status']])
            if cov.get('activation') is not None:
                _apply_activation(cov, snap, basis, row)
            row['open_episode'] = open_ep['seq'] if open_ep is not None else None
            rec['tests'].append(row)
            if open_ep is not None:
                _during_episode(cov, open_ep, t, row)
                if open_ep['closed'] is not None:
                    rec['episodes'].append(open_ep)
                    open_ep = None
                    continue
            if row['lifecycle'] == 'FAIL' and open_ep is None:
                open_ep = _episode(cov, len(rec['episodes']) + 1, t, inputs)
                open_ep['cure_right'] = _cure_right(cov, open_ep, row)
        if open_ep is not None:
            rec['episodes'].append(open_ep)
    except NoticeInputError as e:
        rec.update(status='refused', reason=f'notice input: {e}', tests=[], episodes=[],
                   outcomes=_not_run(str(e), cov))
        return rec
    for ep in rec['episodes']:
        _finish_episode(cov, ep, alive_end)
    rec['episodes'] = [_plain_episode(ep) for ep in rec['episodes']]
    rec['outcomes'] = _outcomes(cov, rec, alive_end, end_reason)
    return rec


def _apply_activation(cov, snap, basis, row):
    """CV5: springing activation is separate from compliance. ACTIVE: the metric outcome
    stands. INACTIVE: a determined non-compliance status (the metric is kept only as a
    shadow diagnostic, never as an executed test). UNDETERMINED: a passing metric is a
    known non-failure (whether active or not); otherwise the test is unknown."""
    act = activation(cov, snap, basis)
    row['activation'] = act
    if act['state'] == 'ACTIVE':
        return
    row['shadow'] = {k: row.pop(k) for k in SHADOW_KEYS if k in row}
    for k in ('outcome', 'headroom_abs', 'headroom_rel', 'metric', 'compared_metric',
              'cure_required'):
        row[k] = None
    if act['state'] == 'INACTIVE':
        row['lifecycle'] = 'INACTIVE'
    elif row['shadow'].get('outcome') == 'PASS':
        row['lifecycle'] = 'NO_FAILURE_ACTIVATION_UNDETERMINED'
    else:
        row['lifecycle'] = 'ACTIVATION_UNDETERMINED'


def _cure_effect(cov, row):
    """Whether a later test during an open episode cures it: 'cures', 'maybe' or 'no'.
    Cure by compliance (CD8 analogue) and cure by deactivation apply only where stated;
    unknown activation or an unknown test can only make the outcome undetermined."""
    cbc = cov['breach']['cured_by_compliance']
    act = cov.get('activation')
    cod = act is not None and act['on_deactivation'] == 'cure_on_deactivation'
    life = row['lifecycle']
    if life == 'PASS':
        return 'cures' if cbc else 'no'
    if life == 'INACTIVE':
        return 'cures' if cod else 'no'
    if life == 'NO_FAILURE_ACTIVATION_UNDETERMINED':
        return 'cures' if (cbc and cod) else ('maybe' if (cbc or cod) else 'no')
    if life == 'ACTIVATION_UNDETERMINED':
        shadow = (row.get('shadow') or {}).get('outcome')
        return 'maybe' if cod or (cbc and shadow != 'FAIL') else 'no'
    if life in ('NOT_TESTABLE', 'DOMAIN_UNDEFINED'):
        return 'maybe' if (cbc or cod) else 'no'
    return 'no'


def _during_episode(cov, ep, t, row):
    """A later test while an episode is open never overwrites it. It closes the episode only
    by a contract-stated cure (subsequent compliance or deactivation) before the
    determination date (or on it, under test_before_determination)."""
    if row['lifecycle'] == 'FAIL':
        ep['failures'].append(_iso(t['T']))
        return
    effect = _cure_effect(cov, row)
    if effect == 'no':
        return
    x, det = t['T'], ep['determination']
    before = det is None or x < det or (
        x == det and cov['breach']['same_day_order'] == 'test_before_determination')
    if effect == 'maybe':
        # could have cured before its determination: the outcome is undetermined, never a
        # silent non-cure
        if before and ep.get('compliance_cure_undetermined') is None:
            ep['compliance_cure_undetermined'] = _iso(x)
        return
    reason = 'cured_by_deactivation' if row['lifecycle'] == 'INACTIVE' else \
        'cured_by_subsequent_compliance'
    if det is None:                                   # clock undetermined
        if x < ep['determination_lower_bound']:
            ep['closed'] = dict(date=x, reason=reason)
        else:
            ep['compliance_cure_undetermined'] = _iso(x)
        return
    if before:
        ep['closed'] = dict(date=x, reason=reason)


def _finish_episode(cov, ep, alive_end):
    det = ep['determination']
    closed = ep['closed']
    state = 'CONTRACTUAL_EVENT_OF_DEFAULT' if cov['breach']['eod'] else 'UNRESOLVED_BREACH'
    ep['eod_date'] = None
    if closed is not None and (det is None or closed['date'] < det or (
            closed['date'] == det and cov['breach']['same_day_order']
            == 'test_before_determination')):
        ep['eod_state'] = 'not_reached (cured)'
    elif (det if det is not None else ep['determination_lower_bound']) > alive_end:
        # even the earliest possible determination falls after the path ends: known not to
        # occur while alive (censored), whatever the undetermined clock or possible cure
        ep['eod_state'] = 'censored (determination after path end)' if det is not None else \
            'censored (earliest possible determination after path end)'
    elif det is None or ep.get('compliance_cure_undetermined'):
        ep['eod_state'] = 'undetermined'
    else:
        ep['eod_state'] = state
        ep['eod_date'] = det
    if closed is None and ep['eod_state'] != state:
        cut = alive_end
        ep['clocks'] = [c for c in ep['clocks'] if _d(c['date']) <= cut]
        ep['notice'] = [n for n in ep['notice'] if _d(n['date']) <= cut]
    elif closed is not None:
        ep['clocks'] = [c for c in ep['clocks'] if _d(c['date']) <= closed['date']]
        ep['notice'] = [n for n in ep['notice'] if _d(n['date']) <= closed['date']]
    else:
        ep['clocks'] = [c for c in ep['clocks'] if _d(c['date']) <= alive_end]
        ep['notice'] = [n for n in ep['notice'] if _d(n['date']) <= alive_end]
    ep['rights'] = _rights(cov, ep, alive_end)
    if ep['cure_right'] is not None:
        ep['cure_right']['window_open_while_alive'] = _window_alive(ep['cure_right'], ep, alive_end)


def _plain_episode(ep):
    return dict(seq=ep['seq'], breach_date=_iso(ep['breach_date']), test_seq=ep['test_seq'],
                notice_basis=ep['notice_basis'], notice=ep['notice'], clocks=ep['clocks'],
                determination_date=_iso(ep['determination']),
                eod_state=ep['eod_state'], eod_date=_iso(ep['eod_date']),
                continuing_failures=ep['failures'],
                closed=None if ep['closed'] is None else dict(
                    date=_iso(ep['closed']['date']), reason=ep['closed']['reason']),
                compliance_cure_undetermined=ep.get('compliance_cure_undetermined'),
                undetermined_reason=ep['undetermined'], cure_right=ep['cure_right'],
                rights=ep['rights'])


def _not_run(reason, cov=None):
    u = dict(cls='UNKNOWN', censored=None, reason=reason)
    out = dict(test_failure=dict(u), contractual_eod=dict(u), uncured_breach=dict(u))
    if cov is not None:
        if cov.get('activation') is not None:
            out['activation'] = dict(u)
        out['rights'] = {r['id']: dict(u, trigger=r['trigger']) for r in cov['rights']}
    return out


def _outcomes(cov, rec, alive_end, end_reason):
    """While-alive outcome classes. A determined event wins; otherwise any unknown at-risk
    test or undetermined clock keeps the outcome UNKNOWN even if the path later ended;
    only fully determined histories are KNOWN_NO_EVENT."""
    at_risk = [t for t in rec['tests'] if t['lifecycle'] != 'CENSORED']
    censored = end_reason if len(at_risk) < len(rec['tests']) else None
    unknown = [t for t in at_risk if t['lifecycle'] in UNKNOWN_TESTS]
    if not at_risk:
        tf = dict(cls='NOT_AT_RISK', censored=censored, reason='no test while the path is alive')
    elif any(t['lifecycle'] == 'FAIL' for t in at_risk):
        tf = dict(cls='KNOWN_EVENT', censored=censored, reason=None)
    elif unknown:
        tf = dict(cls='UNKNOWN', censored=censored,
                  reason=f'{len(unknown)} at-risk test(s) not determined')
    else:
        tf = dict(cls='KNOWN_NO_EVENT', censored=censored, reason=None)
    eods = [e for e in rec['episodes'] if e['eod_state'] == 'CONTRACTUAL_EVENT_OF_DEFAULT']
    pending = [e for e in rec['episodes'] if e['eod_state'] == 'undetermined']
    # an unknown test matters for the EoD outcome only if no episode was open (it could have
    # opened one) and the earliest possible determination of that episode falls while alive
    reach = _min_determination_offset(cov)
    unknown_eod = [t for t in unknown if t.get('open_episode') is None
                   and _d(t['T']) + reach <= alive_end]
    if not cov['breach']['eod']:
        eod = dict(cls='NOT_AT_RISK', censored=censored,
                   reason='an unresolved breach is not an event of default under the contract')
    elif not at_risk:
        eod = dict(cls='NOT_AT_RISK', censored=censored, reason='no test while the path is alive')
    elif eods:
        eod = dict(cls='KNOWN_EVENT', censored=censored, reason=None)
    elif unknown_eod or pending:
        eod = dict(cls='UNKNOWN', censored=censored,
                   reason=f'{len(unknown_eod)} undetermined test(s) that could open an episode, '
                          f'{len(pending)} undetermined episode outcome(s)')
    else:
        late = [e for e in rec['episodes'] if e['eod_state'].startswith('censored')]
        eod = dict(cls='KNOWN_NO_EVENT', censored=censored or ('pending_determination'
                                                               if late else None), reason=None)
    unres = [e for e in rec['episodes'] if e['eod_state'] in ('CONTRACTUAL_EVENT_OF_DEFAULT',
                                                               'UNRESOLVED_BREACH')]
    late = [e for e in rec['episodes'] if e['eod_state'].startswith('censored')]
    if not at_risk:
        unc = dict(cls='NOT_AT_RISK', censored=censored, reason='no test while the path is alive')
    elif unres:
        unc = dict(cls='KNOWN_EVENT', censored=censored, reason=None)
    elif unknown_eod or pending:
        unc = dict(cls='UNKNOWN', censored=censored,
                   reason=f'{len(unknown_eod)} undetermined test(s) that could open an episode, '
                          f'{len(pending)} undetermined episode outcome(s)')
    else:
        unc = dict(cls='KNOWN_NO_EVENT', censored=censored or ('pending_determination'
                                                               if late else None), reason=None)
    out = dict(test_failure=tf, contractual_eod=eod, uncured_breach=unc)
    if cov.get('activation') is not None:
        states = [(t.get('activation') or {}).get('state') for t in at_risk]
        if not at_risk:
            out['activation'] = dict(cls='NOT_AT_RISK', censored=censored,
                                     reason='no test while the path is alive')
        elif 'ACTIVE' in states:
            out['activation'] = dict(cls='KNOWN_EVENT', censored=censored, reason=None)
        elif any(s in (None, 'UNDETERMINED') for s in states):
            n = sum(s in (None, 'UNDETERMINED') for s in states)
            out['activation'] = dict(cls='UNKNOWN', censored=censored,
                                     reason=f'{n} at-risk test(s) with undetermined activation')
        else:
            out['activation'] = dict(cls='KNOWN_NO_EVENT', censored=censored, reason=None)
    rights = {}
    for r in cov['rights']:
        eligible = any(x['id'] == r['id'] and x['status'] == 'eligible'
                       for e in rec['episodes'] for x in e['rights'])
        undetermined = any(x['id'] == r['id'] and x['status'] == 'undetermined'
                           for e in rec['episodes'] for x in e['rights'])
        if r['trigger'] == 'on_grace_expiry':
            # right-specific relevance: a known failure elsewhere must not hide an earlier
            # unknown test whose grace could have expired while the path was alive
            g = cov['breach']['grace_days']
            span = _dt.timedelta(days=g + 1) if g else _dt.timedelta(0)
            could = [t for t in unknown if t.get('open_episode') is None
                     and _d(t['T']) + span <= alive_end]
            basis_cls = 'UNKNOWN' if could else 'KNOWN'
        elif r['trigger'] == 'on_failed_test':
            basis_cls = tf['cls']
        else:
            basis_cls = eod['cls']
        if not at_risk:
            cls = 'NOT_AT_RISK'
        elif eligible:
            cls = 'KNOWN_EVENT'
        elif undetermined or basis_cls == 'UNKNOWN':
            cls = 'UNKNOWN'
        else:
            cls = 'KNOWN_NO_EVENT'
        rights[r['id']] = dict(cls=cls, censored=censored, trigger=r['trigger'])
    out['rights'] = rights
    return out


def _min_determination_offset(cov):
    """Earliest possible distance between breach identification and determination."""
    b = cov['breach']
    g, c = b['grace_days'], b['cure_days']
    if not g and not c:
        return _dt.timedelta(0)
    if c and b['cure_anchor'] == 'grace_end':
        return _dt.timedelta(days=g + c + 1)
    return _dt.timedelta(days=max(g, c) + 1)


def status_on(record, day):
    """Lifecycle of each test and compliance status on `day` (derived, read-only)."""
    day = _d(day)
    tests, status = [], None
    for t in record['tests']:
        if day < _d(t['M']):
            life = 'SCHEDULED'
        elif day < _d(t['T']):
            life = 'AWAITING_REPORT'
        else:
            life = t['lifecycle']
            if life in ('PASS', 'FAIL'):
                status = 'COMPLIANT' if life == 'PASS' else 'FAILED_TEST'
        tests.append((t['seq'], life))
    open_eps = [e for e in record['episodes'] if _d(e['breach_date']) <= day and (
        e['closed'] is None or _d(e['closed']['date']) > day)]
    return dict(tests=tests, compliance_status=status, open_episodes=[e['seq'] for e in open_eps])


def monitor_path(package, ms, inputs=None):
    """Observational records of every covenant of the package on one measurement set,
    in covenant-id order (never input order)."""
    return [monitor_covenant(c, package, ms, inputs) for c in package.covenants]


__all__ = ['NoticeInputError', 'calendar', 'monitor_covenant', 'monitor_path', 'status_on']
