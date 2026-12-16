"""CV7 - stochastic covenant population reporting (schema V07-COVENANT-RISK-1).

Consumes only `VerifiedCovenantObservations` (verified.py). Per-path classes come from the
monitor's documented classification (no reclassification here). Every frequency is
model-implied under the stated synthetic scenario assumptions and is NOT a calibrated
probability; no confidence intervals or calibration are added.

Estimands (spec §3.3; CD14, CD29), with N = all financial paths and K+ + K- + U + NAR = N:
  full population : U = 0 -> point K+/N ('complete'); else bounds [K+/N, (K+ + U)/N]
  conditional     : K+/(K+ + K-) over known at-risk outcomes; 'undefined' if 0/0
  at-risk         : [K+/(N-NAR), (K+ + U)/(N-NAR)]; 'not_applicable' if N-NAR = 0;
                    'refused' if any path's at-risk eligibility is unknown
Synthetic data only."""
from fractions import Fraction

from credit_engine.covenants.monitor import UNKNOWN_TESTS
from credit_engine.covenants.verified import VerifiedCovenantObservations

SCHEMA = 'V07-COVENANT-RISK-1'
# Path CSV layout version (RISK-R03): version 2 replaces the single `first_failed_test` and
# `first_contractual_eod` date columns by kind / earliest / latest columns.
PATH_CSV_SCHEMA = 'V07-COVENANT-PATH-CSV-2'
LEGACY_ALIASES = dict(
    at_risk='per-date legacy count N - censored: INCLUDES paths whose eligibility is unknown '
            '(absent or not tested); not a strict at-risk count - use known_at_risk',
    complete='per-date legacy alias of failure_complete (the failed count is exact); it is '
             'not population coverage - use population_complete',
    pending='timing legacy alias of `unavailable` (first contractual EoD undetermined with no '
            'known EoD); not an independent timing category and not to be summed with it')
METHODOLOGY = 'V07-COVENANT-RISK-1'
NOTE = ('Covenant frequencies are model-implied under the stated synthetic scenario '
        'assumptions; they are not calibrated probabilities, ratings or forecasts of lender '
        'behaviour. Observational covenants change no financial outcome.')
CLASSES = ('KNOWN_EVENT', 'KNOWN_NO_EVENT', 'UNKNOWN', 'NOT_AT_RISK')
UNKNOWN_ELIGIBILITY = ('path_refused', 'refused', 'not_executed')


NOT_EXECUTED_NOTE = {
    'not_executed': 'not executed (unsupported or unaccepted definition): no frequency is '
                    'computed (CD29)',
    'refused_by_monitor': 'refused by the monitor on every path: no frequency is computed',
    'financially_refused': 'supported covenant, but the dated engine completed no path: its '
                           'outcome is unknown on every path and no frequency is computed'}


class CovenantReportError(ValueError):
    """The report cannot be built from the supplied observations."""


def _frac(k, n):
    return dict(numerator=k, denominator=n, value=float(Fraction(k, n)))


def estimands(classes, eligibility_known):
    """The three approved estimands for one binary covenant output over N paths.
    `classes`: per-path class; `eligibility_known`: per-path flag (False when it is unknown
    whether the path was at risk, e.g. a financially refused path)."""
    n = len(classes)
    c = {k: sum(1 for x in classes if x == k) for k in CLASSES}
    if sum(c.values()) != n:
        raise CovenantReportError(f'unknown classes {sorted(set(classes) - set(CLASSES))}')
    kp, km, u, nar = c['KNOWN_EVENT'], c['KNOWN_NO_EVENT'], c['UNKNOWN'], c['NOT_AT_RISK']
    out = dict(N=n, known_event=kp, known_no_event=km, unknown=u, not_at_risk=nar,
               identity_holds=kp + km + u + nar == n)
    if n == 0:
        out['full_population'] = dict(status='not_applicable', reason='no paths')
    elif u == 0:
        out['full_population'] = dict(status='complete', point=_frac(kp, n),
                                      denominator_label='all financial paths (N)')
    else:
        out['full_population'] = dict(status='bounded', lower=_frac(kp, n), upper=_frac(kp + u, n),
                                      denominator_label='all financial paths (N)',
                                      reason=f'{u} path(s) with an unknown outcome; no point '
                                             'estimate')
    out['conditional_known'] = dict(status='undefined', reason='no known at-risk outcomes') \
        if kp + km == 0 else dict(status='conditional', point=_frac(kp, kp + km),
                                  denominator_label='paths with a known at-risk outcome '
                                                    '(K+ + K-)')
    unknown_elig = sum(1 for e in eligibility_known if not e)
    ar = n - nar
    if unknown_elig:
        out['at_risk'] = dict(status='refused', reason=f'at-risk eligibility unknown for '
                                                       f'{unknown_elig} path(s)')
    elif ar == 0:
        out['at_risk'] = dict(status='not_applicable', reason='no path at risk')
    elif u == 0:
        out['at_risk'] = dict(status='complete', point=_frac(kp, ar),
                              denominator_label='paths at risk (N - NAR)')
    else:
        out['at_risk'] = dict(status='bounded', lower=_frac(kp, ar), upper=_frac(kp + u, ar),
                              denominator_label='paths at risk (N - NAR)')
    return out


def _covenant_views(obs):
    """Per covenant: list of (record-covenant dict, outcome) in path order."""
    ids = [c['id'] for c in obs.package.covenants]
    views = {k: [] for k in ids}
    for r, o in zip(obs.records, obs.outcome_set.outcomes):
        cs = {c['covenant_id']: c for c in r.covenants}
        if set(cs) != set(ids):
            raise CovenantReportError('a record does not cover exactly the package covenants')
        for k in ids:
            views[k].append((cs[k], o))
    return views


def _scope(rows):
    """Execution scope of one covenant over the whole financial population. Distinguishes a
    covenant the package/monitor cannot execute (`not_executed`, `refused_by_monitor`) from a
    supported covenant none of whose paths the dated engine completed
    (`financially_refused`, no frequency can be known) and from partial execution."""
    counts = {}
    for c, _ in rows:
        counts[c['status']] = counts.get(c['status'], 0) + 1
    n, ex = len(rows), counts.get('executed', 0)
    if ex == n:
        label = 'executed'
    elif ex == 0:
        if counts.get('not_executed'):
            label = 'not_executed'              # unsupported or unaccepted definition (CD29)
        elif counts.get('refused'):
            label = 'refused_by_monitor'
        else:
            label = 'financially_refused'       # supported, but no path was completed
    elif ex + counts.get('path_refused', 0) == n:
        label = 'executed (financially refused paths unknown)'
    else:
        label = 'partially_executed'
    reasons = sorted({c['reason'] for c, _ in rows if c['status'] != 'executed' and c['reason']})
    return dict(label=label, status_counts=dict(sorted(counts.items())), reasons=reasons[:10],
                population=dict(N=n, executed=ex, not_executed_or_refused=n - ex))


def _outputs(cov, rows):
    names = ['test_failure', 'contractual_eod', 'uncured_breach']
    if cov.get('activation') is not None:
        names.append('activation')
    elig = [c['status'] not in UNKNOWN_ELIGIBILITY for c, _ in rows]
    out = {}
    for name in names:
        classes = [c['outcomes'][name]['cls'] for c, _ in rows]
        e = estimands(classes, elig)
        e['censored'] = sum(1 for c, _ in rows if c['outcomes'][name].get('censored'))
        out[name] = e
    for r in cov['rights']:
        classes = [c['outcomes']['rights'][r['id']]['cls'] for c, _ in rows]
        e = estimands(classes, elig)
        e['trigger'] = r['trigger']
        out[f'rights.{r["id"]}'] = e
    return out


def _per_date(rows, springing=False):
    """Per test sequence over the COMMON population N (every financial path): lifecycle counts
    of paths that have a test row, `ABSENT:<status>` counts of paths with none (financially
    refused, monitor-refused or not executed: their eligibility is unknown), and the
    reconciliation  N = known_at_risk + censored + unknown_eligibility.  `at_risk` keeps its
    historical meaning (N - censored: not known to be censored, so it includes paths whose
    eligibility is unknown). Inactive and activation-undetermined tests are never compliance;
    `compliant` counts PASS only. Failure counts are bounds when anything is unknown. `population_complete` (all N paths have a
    test row), `failure_complete` (and no failure outcome is undetermined: the failed count is
    exact) and `activation_complete` (no undetermined activation) are separate; the legacy
    `complete` equals `failure_complete`, never mere coverage. For a springing covenant a
    NOT_TESTABLE row (no usable balance snapshot) carries no activation determination at all, so
    it is counted in `activation_undetermined_not_testable` and the date is not activation-
    complete; for a covenant without an activation, activation is `not applicable`
    (`activation_applicable` false) and `activation_complete` is vacuously true."""
    n = len(rows)
    calendar, by_path = {}, []
    for c, _ in rows:
        m = {}
        for t in c['tests']:
            d = calendar.setdefault(t['seq'], dict(seq=t['seq'], M=t['M'], T=t['T']))
            if (d['M'], d['T']) != (t['M'], t['T']):
                raise CovenantReportError('test calendars differ across paths of one covenant')
            m[t['seq']] = t
        by_path.append((c, m))
    out = []
    for seq in sorted(calendar):
        d = dict(calendar[seq], population=n)
        life, absent = {}, {}
        for c, m in by_path:
            t = m.get(seq)
            if t is None:
                k = c['status'] if c['status'] != 'executed' else 'missing_test_row'
                absent[k] = absent.get(k, 0) + 1
                life[f'ABSENT:{k}'] = life.get(f'ABSENT:{k}', 0) + 1
            else:
                life[t['lifecycle']] = life.get(t['lifecycle'], 0) + 1
        n_abs = sum(absent.values())
        observed = n - n_abs
        d['censored'] = life.get('CENSORED', 0)
        d['known_at_risk'] = observed - d['censored']
        d['unknown_eligibility'] = n_abs
        d['at_risk'] = n - d['censored']
        d['unknown'] = sum(life.get(k, 0) for k in UNKNOWN_TESTS)
        d['failed'] = life.get('FAIL', 0)
        d['compliant'] = life.get('PASS', 0)
        d['inactive'] = life.get('INACTIVE', 0)
        d['activation_undetermined_no_failure'] = life.get('NO_FAILURE_ACTIVATION_UNDETERMINED', 0)
        d['activation_applicable'] = bool(springing)
        d['activation_undetermined_not_testable'] = life.get('NOT_TESTABLE', 0) if springing else 0
        d['absent'] = dict(sorted(absent.items()))
        d['failed_count_bounds'] = dict(lower=d['failed'], upper=d['failed'] + d['unknown'] + n_abs,
                                        of=n)
        # coverage and outcome completeness are different things: every path having a test row
        # (population_complete) does not mean every failure outcome is determined
        d['population_complete'] = n_abs == 0
        d['failure_complete'] = n_abs == 0 and d['unknown'] == 0
        d['activation_complete'] = n_abs == 0 and not d['activation_undetermined_no_failure'] \
            and not life.get('ACTIVATION_UNDETERMINED', 0) \
            and not d['activation_undetermined_not_testable']
        d['complete'] = d['failure_complete']      # legacy alias of failure_complete ONLY
        d['lifecycle'] = dict(sorted(life.items()))
        if sum(life.values()) != n or d['known_at_risk'] + d['censored'] + n_abs != n:
            raise CovenantReportError('per-date counts do not reconcile to the financial '
                                      'population')
        out.append(d)
    return out


from credit_engine.covenants.report_detail import (SECTIONS,  # noqa: E402  (N4 detail sections)
                                                   normalise_estimator_config)
from credit_engine.timing.risk import dated_risk  # noqa: E402


def build_content(obs, config=None):
    """Plain, deterministic report content (re-derivable from verified observations)."""
    if not isinstance(obs, VerifiedCovenantObservations):
        raise CovenantReportError('reports accept only VerifiedCovenantObservations')
    try:
        cfg = normalise_estimator_config(config)
    except ValueError as e:
        raise CovenantReportError(f'invalid estimator configuration: {e}') from e
    views = _covenant_views(obs)
    covs = {}
    for cov in obs.package.covenants:
        rows = views[cov['id']]
        scope = _scope(rows)
        entry = dict(metric=cov['metric'], springing=cov.get('activation') is not None,
                     scope=scope)
        if scope['population']['executed'] == 0:
            entry['outputs'] = None
            entry['note'] = NOT_EXECUTED_NOTE[scope['label']]
        else:
            entry['outputs'] = _outputs(cov, rows)
            entry['per_date'] = _per_date(rows, cov.get('activation') is not None)
            for name, fn in SECTIONS:
                entry[name] = fn(cov, rows, obs, cfg)
        covs[cov['id']] = entry
    os_ = obs.outcome_set
    return dict(schema=SCHEMA, methodology=METHODOLOGY, note=NOTE,
                exports=dict(path_csv_schema=PATH_CSV_SCHEMA,
                             path_csv_supersedes='V07-COVENANT-PATH-CSV-1 (single first_failed_'
                                                 'test and first_contractual_eod date columns)'),
                legacy_aliases=LEGACY_ALIASES,
                binding=dict(obs.binding, trust=obs.trust, config=cfg),
                financial=dict(outcome_set=os_.fingerprint, status_counts=os_.counts(),
                               dated_risk=dated_risk(os_),
                               note='existing V0.6.5 financial risk report of the same verified '
                                    'outcome set, embedded unchanged (not recomputed)'),
                covenants=covs)


__all__ = ['CovenantReportError', 'LEGACY_ALIASES', 'METHODOLOGY', 'NOTE', 'PATH_CSV_SCHEMA',
           'SCHEMA', 'build_content',
           'estimands']
