"""CV7 detail sections (N4): covenant timing, stress duration, headroom distributions, cure
requirements and rights, and joint contractual x financial tables. Pure functions of verified
records and the verified outcome set. Uncertain quantities are reported as intervals or bounds
and never pooled with exact values; missing values are never zero. PD, EAD, LGD and EL are
taken only from the existing `dated_risk` report (never recomputed). Synthetic data only."""
import datetime as _dt
import math

from credit_engine.covenants.monitor import UNKNOWN_TESTS, _min_determination_offset

EXACT_HEADROOM = ('PASS', 'FAIL')
UNITS = {'gross_leverage': 'turns of EBITDA', 'net_leverage': 'turns of EBITDA',
         'interest_coverage': 'coverage multiple', 'debt_service_coverage': 'coverage multiple',
         'minimum_ebitda': 'currency', 'minimum_liquidity': 'currency',
         'defined_ratio': 'contract-defined ratio units',
         'defined_level': 'contract-defined level units'}


def _d(s):
    return _dt.date.fromisoformat(s) if isinstance(s, str) else s


def quantiles(values, probs):
    """Inverted empirical CDF (nearest rank, no interpolation) of exact observations."""
    xs = sorted(values)
    if not xs:
        return None
    n = len(xs)
    return {f'{p:g}': xs[0] if p == 0 else xs[max(0, math.ceil(p * n) - 1)] for p in probs}


def _dist(values, cfg, label):
    return dict(count=len(values), label=label, quantiles=quantiles(values, cfg['quantiles']))


def _alive_end(o):
    if o.default_date is not None:
        return _d(o.default_date)
    return _d(dict(o.binding)['horizon_end']) - _dt.timedelta(days=1)


def _fin_category(o):
    if o.status == 'refused':
        return 'refused'
    if o.status == 'performing':
        return 'performing'
    return o.default_type or 'default_type_unknown'


def timing(cov, rows, obs, cfg):
    closing = _d(dict(obs.outcome_set.outcomes[0].binding)['closing'])
    reach = _min_determination_offset(cov)
    first_fail, first_fail_interval = [], 0
    ff_counts = dict(exact=0, interval=0, none=0, unknown=0, not_evaluable=0)
    eod_counts = dict(exact=0, bounded=0, pending=0, none=0, not_evaluable=0)
    lead_exact, lead_lower, order = [], [], {}
    dur_exact, dur_lower, dur_uncertain, open_eps, closed_eps = [], [], 0, 0, 0
    for c, o in rows:
        if c['status'] != 'executed':
            ff_counts['not_evaluable'] += 1
            eod_counts['not_evaluable'] += 1
            continue
        tests = [t for t in c['tests'] if t['lifecycle'] != 'CENSORED']
        earliest_unknown, fail = None, None
        for t in tests:
            if t['lifecycle'] == 'FAIL':
                fail = t
                break
            if t['lifecycle'] in UNKNOWN_TESTS and earliest_unknown is None:
                earliest_unknown = t
        if fail is None:
            ff_counts['unknown' if c['outcomes']['test_failure']['cls'] == 'UNKNOWN'
                      else 'none'] += 1
        elif earliest_unknown is None:
            ff_counts['exact'] += 1
            first_fail.append((_d(fail['T']) - closing).days)
        else:
            ff_counts['interval'] += 1
            first_fail_interval += 1
        eods = sorted((_d(e['eod_date']), e) for e in c['episodes']
                      if e['eod_state'] == 'CONTRACTUAL_EVENT_OF_DEFAULT')
        exact_eod = None
        if eods:
            first = eods[0][0]
            earlier_undet = any(e['eod_state'] == 'undetermined' and _d(e['breach_date']) < first
                                for e in c['episodes'])
            earlier_unknown = any(t['lifecycle'] in UNKNOWN_TESTS and t.get('open_episode') is None
                                  and _d(t['T']) + reach < first for t in tests)
            exact_eod = not (earlier_undet or earlier_unknown)
            eod_counts['exact' if exact_eod else 'bounded'] += 1
        else:
            eod_counts['pending' if c['outcomes']['contractual_eod']['cls'] == 'UNKNOWN'
                       else 'none'] += 1
        cat = _fin_category(o)
        if eods:
            if cat in ('performing',):
                key = 'eod_without_financial_default'
            else:
                delta = (_d(o.default_date) - eods[0][0]).days
                key = 'same_day' if delta == 0 else f'eod_before_{cat}'
                (lead_exact if exact_eod else lead_lower).append(delta)
        elif cat not in ('performing', 'refused') and any(
                e['eod_state'].startswith('censored') for e in c['episodes']):
            key = 'default_before_determination'
        elif cat not in ('performing', 'refused') and \
                c['outcomes']['contractual_eod']['cls'] == 'UNKNOWN':
            key = 'uncertain_ordering'
        else:
            key = 'no_contractual_eod'
        order[key] = order.get(key, 0) + 1
        end = _alive_end(o)
        for e in c['episodes']:
            b = _d(e['breach_date'])
            if e['closed'] is not None:
                closed_eps += 1
                dur_exact.append((_d(e['closed']['date']) - b).days)
            else:
                open_eps += 1
                if e.get('compliance_cure_undetermined'):
                    dur_uncertain += 1
                else:
                    dur_lower.append((end - b).days + 1)
    return dict(
        first_failed_test=dict(counts=ff_counts, exact_days_from_closing=_dist(
            first_fail, cfg, 'exact first failed-test dates (days from closing)'),
            interval_count=first_fail_interval,
            note='an interval means earlier tests were undetermined: the first actual failure '
                 'may be earlier than the first confirmed failure'),
        first_contractual_eod=dict(counts=eod_counts),
        lead_time_to_financial_default=dict(
            ordering=dict(sorted(order.items())),
            exact_days=_dist(lead_exact, cfg, 'exact lead time (days), EoD before or on default'),
            lower_bound_days=_dist(lead_lower, cfg, 'lead-time lower bounds (an earlier EoD is '
                                                    'possible)')),
        stress_duration=dict(
            closed_episodes=closed_eps, open_episodes=open_eps,
            exact_days=_dist(dur_exact, cfg, 'closed episodes (exact days)'),
            lower_bound_days=_dist(dur_lower, cfg, 'open at path end (lower bounds, days)'),
            uncertain=dur_uncertain,
            note='uncertain: an earlier cure was possible, so no bound is asserted'))


def headroom(cov, rows, obs, cfg):
    per = {}
    exact_min, upper_min, unavailable, no_active = [], [], 0, 0
    for c, _ in rows:
        if c['status'] != 'executed':
            continue
        avail, complete = [], True
        for t in c['tests']:
            d = per.setdefault(t['seq'], dict(seq=t['seq'], M=t['M'], absolute=[], relative=[],
                                              excluded={}))
            life = t['lifecycle']
            h = t.get('headroom_abs')
            if life in EXACT_HEADROOM and h is not None:
                d['absolute'].append(h)
                if t.get('headroom_rel') is not None:
                    d['relative'].append(t['headroom_rel'])
                avail.append(h)
                continue
            if life == 'CENSORED':
                reason = 'censored'
            elif life in EXACT_HEADROOM:
                reason = 'unrepresentable' if t.get('unrepresentable') else 'domain_rule'
            else:
                reason = life.lower()
            d['excluded'][reason] = d['excluded'].get(reason, 0) + 1
            if life not in ('CENSORED', 'INACTIVE'):
                complete = False
        if not avail:
            if complete:
                no_active += 1
            else:
                unavailable += 1
        elif complete:
            exact_min.append(min(avail))
        else:
            upper_min.append(min(avail))
    dates = []
    for seq in sorted(per):
        d = per[seq]
        dates.append(dict(seq=seq, M=d['M'], excluded=dict(sorted(d['excluded'].items())),
                          absolute=_dist(d['absolute'], cfg, 'absolute headroom'),
                          relative=_dist(d['relative'], cfg, 'relative headroom (threshold > 0)')))
    return dict(units=UNITS[cov['metric']], threshold_keyed_by=cov['threshold']['keyed_by'],
                per_date=dates,
                path_minimum_exact=_dist(exact_min, cfg, 'exact path minima (all at-risk tests '
                                                         'determined)'),
                path_minimum_upper_bound=_dist(upper_min, cfg, 'upper bounds only (undetermined '
                                                               'tests could be lower); NOT pooled '
                                                               'with exact minima (CD28)'),
                paths_without_active_test=no_active, paths_unavailable=unavailable)


def cure_and_rights(cov, rows, obs, cfg):
    req = dict(not_allowed=0, sufficient=0, infimum=0, undefined={})
    cap = dict(within=0, outside=0, unknown=0)
    amounts = []
    windows = dict(determined=0, undetermined=0, no_cure_period=0)
    open_alive = {'true': 0, 'false': 0, 'unknown': 0}
    rights = {r['id']: dict(eligible=0, exercisable_true=0, exercisable_undetermined=0,
                            exercised=0, status={}) for r in cov['rights']}
    for c, _ in rows:
        if c['status'] != 'executed':
            continue
        for t in c['tests']:
            if t['lifecycle'] != 'FAIL':
                continue
            cr = t.get('cure_required')
            if cr is None:
                req['not_allowed'] += 1
                continue
            if cr['boundary_amount'] is None:
                req['undefined'][cr['reason']] = req['undefined'].get(cr['reason'], 0) + 1
                continue
            req['sufficient' if cr['boundary_sufficient'] else 'infimum'] += 1
            amounts.append(cr['boundary_amount'])
            cap['within' if cr['amount_within_cap'] is True else 'outside'
                if cr['amount_within_cap'] is False else 'unknown'] += 1
        for e in c['episodes']:
            w = e.get('cure_right')
            if w:
                windows[w['window']['state']] += 1
                k = w['window_open_while_alive']
                open_alive['true' if k is True else 'false' if k is False else 'unknown'] += 1
            for x in e['rights']:
                r = rights[x['id']]
                r['status'][x['status']] = r['status'].get(x['status'], 0) + 1
                if x['status'] == 'eligible':
                    r['eligible'] += 1
                    r['exercisable_true' if x['exercisable'] is True
                      else 'exercisable_undetermined'] += 1
                r['exercised'] += 1 if x['exercised'] else 0
    for r in rights.values():
        r['status'] = dict(sorted(r['status'].items()))
    return dict(cure_requirements=dict(req, undefined=dict(sorted(req['undefined'].items())),
                                       cap=cap, boundary_amounts=_dist(
                                           amounts, cfg, 'boundary amounts (sufficient or '
                                                         'infimum); record only, never exercised')),
                cure_windows=dict(states=windows, open_while_alive=open_alive),
                rights=rights,
                note='rights are recorded, never exercised; undetermined preconditions stay '
                     'undetermined; no cure is assumed')


FIN = ('performing', 'payment_default', 'maturity_default', 'refused')


def joint(cov, rows, obs, cfg):
    outs = obs.outcome_set.outcomes
    margins = {k: 0 for k in FIN}
    for o in outs:
        cat = _fin_category(o)
        if cat not in margins:
            raise ValueError(f'unexpected financial category {cat}')
        margins[cat] += 1
    tables = {}
    for name in ('contractual_eod', 'test_failure', 'uncured_breach'):
        t = {k: {f: 0 for f in FIN} for k in ('KNOWN_EVENT', 'KNOWN_NO_EVENT', 'UNKNOWN',
                                              'NOT_AT_RISK', 'NOT_EXECUTED')}
        for c, o in rows:
            k = 'NOT_EXECUTED' if c['status'] == 'not_executed' else c['outcomes'][name]['cls']
            t[k][_fin_category(o)] += 1
        cols = {f: sum(t[k][f] for k in t) for f in FIN}
        if cols != margins:
            raise ValueError('joint table margins do not reconcile to the outcome set')
        tables[name] = t
    return dict(financial_margins=margins, tables=tables,
                note='margins equal the verified outcome-set status counts; PD/EAD/LGD/EL come '
                     'only from the existing dated_risk report of the same outcome set')


SECTIONS = [('timing', timing), ('headroom', headroom), ('cure_and_rights', cure_and_rights),
            ('joint', joint)]

__all__ = ['SECTIONS', 'quantiles']
