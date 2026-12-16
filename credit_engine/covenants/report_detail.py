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


def validate_quantiles(qs):
    """Validated quantile probabilities (finite numbers in [0, 1], at least one, distinct
    after formatting); raises ValueError otherwise."""
    if not isinstance(qs, (list, tuple)) or not qs:
        raise ValueError('quantiles must be a non-empty list of probabilities')
    keys = set()
    for q in qs:
        if type(q) not in (int, float) or q != q or q in (math.inf, -math.inf) \
                or not 0 <= q <= 1:
            raise ValueError(f'quantile probabilities must be finite numbers in [0, 1], got {q!r}')
        keys.add(f'{q:g}')
    if len(keys) != len(qs):
        raise ValueError('quantile probabilities must be distinct')
    return [float(q) for q in qs]


QUANTILE_METHOD = 'inverted_cdf (nearest rank, no interpolation)'
DEFAULT_QUANTILES = (0.0, 0.05, 0.25, 0.5, 0.75, 0.95, 1.0)


def normalise_estimator_config(config):
    """The one estimator configuration both reports and comparisons support: validated
    quantile probabilities and the single implemented quantile method label (nearest rank).
    Any other method label is refused rather than silently computed as nearest rank; unknown
    keys are refused. Raises ValueError."""
    if config is not None and not isinstance(config, dict):
        raise ValueError('the estimator configuration must be an object')
    cfg = dict(quantiles=list(DEFAULT_QUANTILES), quantile_method=QUANTILE_METHOD)
    cfg.update(config or {})
    extra = sorted(set(cfg) - {'quantiles', 'quantile_method'})
    if extra:
        raise ValueError(f'unknown estimator configuration keys {extra}')
    if cfg['quantile_method'] != QUANTILE_METHOD:
        raise ValueError(f'unsupported quantile_method {cfg["quantile_method"]!r}: only '
                         f'{QUANTILE_METHOD!r} is implemented')
    cfg['quantiles'] = validate_quantiles(cfg['quantiles'])
    return cfg


def excluded_population(rows):
    """Population disclosure for a detail section: paths without an executed record are not
    evaluated and are listed by status, never silently dropped."""
    cnt = {}
    for c, _ in rows:
        if c['status'] != 'executed':
            cnt[c['status']] = cnt.get(c['status'], 0) + 1
    n = len(rows)
    return dict(total=n, evaluated=n - sum(cnt.values()), excluded_by_status=dict(sorted(cnt.items())),
                note='paths that were not executed (financially refused, monitor-refused or '
                     'unexecuted) are excluded from this section, not counted as compliant')


def path_timing(c, reach):
    """First failed test and first contractual EoD of one EXECUTED covenant path with their
    uncertainty (single source for the report and the exports). Kinds: first failed test
    exact | interval | unknown | none; first EoD exact | bounded | unavailable | none.
    `earliest`/`latest` are ISO test/determination dates; an interval or bound means an
    undetermined earlier test or episode could have produced an earlier event; `latest` is
    None where no confirmed event bounds it (unavailable / unknown)."""
    tests = [t for t in c['tests'] if t['lifecycle'] != 'CENSORED']
    earliest_unknown, fail = None, None
    for t in tests:
        if t['lifecycle'] == 'FAIL':
            fail = t
            break
        if t['lifecycle'] in UNKNOWN_TESTS and earliest_unknown is None:
            earliest_unknown = t
    if fail is None:
        if c['outcomes']['test_failure']['cls'] == 'UNKNOWN' and earliest_unknown is not None:
            ff = dict(kind='unknown', earliest=earliest_unknown['T'], latest=None)
        else:
            ff = dict(kind='unknown' if c['outcomes']['test_failure']['cls'] == 'UNKNOWN'
                      else 'none', earliest=None, latest=None)
    elif earliest_unknown is None:
        ff = dict(kind='exact', earliest=fail['T'], latest=fail['T'])
    else:
        ff = dict(kind='interval', earliest=earliest_unknown['T'], latest=fail['T'])
    eods = sorted(_d(e['eod_date']) for e in c['episodes']
                  if e['eod_state'] == 'CONTRACTUAL_EVENT_OF_DEFAULT')
    first = eods[0] if eods else None
    cand = [_d(e['breach_date']) + reach for e in c['episodes']
            if e['eod_state'] == 'undetermined' and (first is None or _d(e['breach_date']) < first)]
    cand += [_d(t['T']) + reach for t in tests
             if t['lifecycle'] in UNKNOWN_TESTS and t.get('open_episode') is None]
    if first is not None:
        earlier = [x for x in cand if x < first]
        eod = dict(kind='bounded', earliest=min(earlier).isoformat(), latest=first.isoformat()) \
            if earlier else dict(kind='exact', earliest=first.isoformat(), latest=first.isoformat())
    elif c['outcomes']['contractual_eod']['cls'] == 'UNKNOWN':
        eod = dict(kind='unavailable', earliest=min(cand).isoformat() if cand else None,
                   latest=None)
    else:
        eod = dict(kind='none', earliest=None, latest=None)
    return dict(first_failed_test=ff, first_contractual_eod=eod)


def _days(iso, closing):
    return None if iso is None else (_d(iso) - closing).days


def timing(cov, rows, obs, cfg):
    closing = _d(dict(obs.outcome_set.outcomes[0].binding)['closing'])
    reach = _min_determination_offset(cov)
    ff_counts = dict(exact=0, interval=0, none=0, unknown=0, not_evaluable=0)
    eod_counts = dict(exact=0, bounded=0, unavailable=0, none=0, not_evaluable=0)
    ff = dict(exact=[], interval_earliest=[], interval_latest=[], unknown_earliest=[])
    eo = dict(exact=[], bounded_earliest=[], bounded_latest=[], unavailable_earliest=[])
    lead_exact, lead_lower, order = [], [], {}
    dur = dict(exact=[], closed_lo=[], closed_hi=[], open_lower=[])
    open_eps = closed_eps = closed_uncertain = open_uncertain = 0
    for c, o in rows:
        if c['status'] != 'executed':
            ff_counts['not_evaluable'] += 1
            eod_counts['not_evaluable'] += 1
            continue
        pt = path_timing(c, reach)
        f, e = pt['first_failed_test'], pt['first_contractual_eod']
        ff_counts[f['kind']] += 1
        eod_counts[e['kind']] += 1
        if f['kind'] == 'exact':
            ff['exact'].append(_days(f['earliest'], closing))
        elif f['kind'] == 'interval':
            ff['interval_earliest'].append(_days(f['earliest'], closing))
            ff['interval_latest'].append(_days(f['latest'], closing))
        elif f['kind'] == 'unknown' and f['earliest']:
            ff['unknown_earliest'].append(_days(f['earliest'], closing))
        if e['kind'] == 'exact':
            eo['exact'].append(_days(e['earliest'], closing))
        elif e['kind'] == 'bounded':
            eo['bounded_earliest'].append(_days(e['earliest'], closing))
            eo['bounded_latest'].append(_days(e['latest'], closing))
        elif e['kind'] == 'unavailable' and e['earliest']:
            eo['unavailable_earliest'].append(_days(e['earliest'], closing))
        cat = _fin_category(o)
        if e['kind'] in ('exact', 'bounded'):
            first = _d(e['latest'])
            if cat == 'performing':
                key = 'eod_without_financial_default'
            else:
                delta = (_d(o.default_date) - first).days
                if delta == 0:
                    key = 'same_day' if e['kind'] == 'exact' else 'same_day_or_earlier'
                else:
                    key = f'eod_before_{cat}'
                (lead_exact if e['kind'] == 'exact' else lead_lower).append(delta)
        elif cat not in ('performing', 'refused') and e['kind'] == 'unavailable':
            # an earlier contractual EoD remains possible: the ordering is uncertain whatever
            # later (censored) episode there is (RISK-R03b)
            key = 'uncertain_ordering'
        elif cat not in ('performing', 'refused') and any(
                x['eod_state'].startswith('censored') for x in c['episodes']):
            key = 'default_before_determination'
        else:
            key = 'no_contractual_eod'
        order[key] = order.get(key, 0) + 1
        end = _alive_end(o)
        for x in c['episodes']:
            b = _d(x['breach_date'])
            if x['closed'] is not None:
                closed_eps += 1
                if x.get('compliance_cure_undetermined'):
                    # an earlier test could also have cured it: the duration is only bracketed
                    closed_uncertain += 1
                    dur['closed_lo'].append((_d(x['compliance_cure_undetermined']) - b).days)
                    dur['closed_hi'].append((_d(x['closed']['date']) - b).days)
                else:
                    dur['exact'].append((_d(x['closed']['date']) - b).days)
            else:
                open_eps += 1
                if x.get('compliance_cure_undetermined'):
                    open_uncertain += 1
                else:
                    dur['open_lower'].append((end - b).days + 1)
    return dict(
        population=excluded_population(rows),
        first_failed_test=dict(
            counts=ff_counts,
            exact_days_from_closing=_dist(
                ff['exact'], cfg, 'exact first failed-test dates (days from closing)'),
            interval_count=ff_counts['interval'],
            interval_earliest_days=_dist(
                ff['interval_earliest'], cfg, 'earliest possible first failure (an undetermined '
                                              'earlier test), days from closing'),
            interval_latest_days=_dist(
                ff['interval_latest'], cfg, 'first confirmed failure (latest possible first '
                                            'failure), days from closing'),
            unknown_earliest_days=_dist(
                ff['unknown_earliest'], cfg, 'no confirmed failure: earliest possible failure '
                                             '(lower bound only), days from closing'),
            note='interval: earlier tests were undetermined, so the first actual failure lies '
                 'between the earliest undetermined test and the first confirmed failure; its '
                 'confirmed date is never reported as exact'),
        first_contractual_eod=dict(
            counts=dict(eod_counts, pending=eod_counts['unavailable']),
            exact_days_from_closing=_dist(
                eo['exact'], cfg, 'exact first contractual EoD (days from closing)'),
            bounded_earliest_days=_dist(
                eo['bounded_earliest'], cfg, 'earliest possible first EoD (an undetermined '
                                             'earlier episode or test), days from closing'),
            bounded_latest_days=_dist(
                eo['bounded_latest'], cfg, 'first confirmed EoD (latest possible first EoD), '
                                           'days from closing'),
            unavailable_earliest_days=_dist(
                eo['unavailable_earliest'], cfg, 'no confirmed EoD but one is possible: earliest '
                                                 'possible date (lower bound only)'),
            note='exact: nothing undetermined could have produced an earlier EoD; bounded: an '
                 'earlier EoD is possible; unavailable (legacy key "pending"): an EoD is '
                 'possible but no confirmed date or latest bound exists'),
        lead_time_to_financial_default=dict(
            ordering=dict(sorted(order.items())),
            exact_days=_dist(lead_exact, cfg, 'exact lead time (days), EoD before or on default'),
            lower_bound_days=_dist(lead_lower, cfg, 'lead-time lower bounds (an earlier EoD is '
                                                    'possible)')),
        stress_duration=dict(
            closed_episodes=closed_eps, open_episodes=open_eps,
            exact_days=_dist(dur['exact'], cfg, 'closed episodes (exact days; no earlier cure '
                                                'was possible)'),
            closed_uncertain=dict(
                count=closed_uncertain,
                earliest_possible_days=_dist(dur['closed_lo'], cfg, 'closed episodes whose cure '
                                                                    'may have come earlier: '
                                                                    'shortest possible days'),
                latest_days=_dist(dur['closed_hi'], cfg, 'the same episodes: confirmed '
                                                         '(longest possible) days')),
            lower_bound_days=_dist(dur['open_lower'], cfg, 'open at path end (lower bounds, '
                                                           'days)'),
            uncertain=open_uncertain,
            note='uncertain: an earlier cure was possible, so no bound is asserted for open '
                 'episodes; a closed episode whose cure may have come earlier is bracketed, '
                 'never reported as exact'))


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
                population=excluded_population(rows), per_date=dates,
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
                rights=rights, population=excluded_population(rows),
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

__all__ = ['SECTIONS', 'excluded_population', 'path_timing', 'quantiles',
           'validate_quantiles', 'normalise_estimator_config', 'QUANTILE_METHOD']
