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
METHODOLOGY = 'V07-COVENANT-RISK-1'
NOTE = ('Covenant frequencies are model-implied under the stated synthetic scenario '
        'assumptions; they are not calibrated probabilities, ratings or forecasts of lender '
        'behaviour. Observational covenants change no financial outcome.')
CLASSES = ('KNOWN_EVENT', 'KNOWN_NO_EVENT', 'UNKNOWN', 'NOT_AT_RISK')
UNKNOWN_ELIGIBILITY = ('path_refused', 'refused', 'not_executed')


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
    counts = {}
    for c, _ in rows:
        counts[c['status']] = counts.get(c['status'], 0) + 1
    n = len(rows)
    if counts.get('not_executed') and not counts.get('executed'):
        label = 'not_executed'                  # package-level; refused paths are irrelevant
    elif counts.get('executed', 0) == n:
        label = 'executed'
    elif counts.get('executed', 0) + counts.get('path_refused', 0) == n:
        label = 'executed (financially refused paths unknown)'
    else:
        label = 'partially_executed'
    reasons = sorted({c['reason'] for c, _ in rows if c['status'] != 'executed' and c['reason']})
    return dict(label=label, status_counts=dict(sorted(counts.items())), reasons=reasons[:10])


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


def _per_date(rows):
    """Per test sequence: population, lifecycle counts, at-risk and censored counts."""
    table = {}
    for c, _ in rows:
        for t in c['tests']:
            d = table.setdefault(t['seq'], dict(seq=t['seq'], M=t['M'], T=t['T'], population=0,
                                                lifecycle={}))
            if (d['M'], d['T']) != (t['M'], t['T']):
                raise CovenantReportError('test calendars differ across paths of one covenant')
            d['population'] += 1
            d['lifecycle'][t['lifecycle']] = d['lifecycle'].get(t['lifecycle'], 0) + 1
    out = []
    for seq in sorted(table):
        d = table[seq]
        d['censored'] = d['lifecycle'].get('CENSORED', 0)
        d['at_risk'] = d['population'] - d['censored']
        d['unknown'] = sum(v for k, v in d['lifecycle'].items() if k in UNKNOWN_TESTS)
        d['failed'] = d['lifecycle'].get('FAIL', 0)
        d['lifecycle'] = dict(sorted(d['lifecycle'].items()))
        if sum(d['lifecycle'].values()) != d['population']:
            raise CovenantReportError('per-date counts do not reconcile')
        out.append(d)
    return out


from credit_engine.covenants.report_detail import SECTIONS  # noqa: E402  (N4 detail sections)
from credit_engine.timing.risk import dated_risk  # noqa: E402


def build_content(obs, config=None):
    """Plain, deterministic report content (re-derivable from verified observations)."""
    if not isinstance(obs, VerifiedCovenantObservations):
        raise CovenantReportError('reports accept only VerifiedCovenantObservations')
    cfg = dict(quantiles=[0.0, 0.05, 0.25, 0.5, 0.75, 0.95, 1.0],
               quantile_method='inverted_cdf (nearest rank, no interpolation)')
    cfg.update(config or {})
    views = _covenant_views(obs)
    covs = {}
    for cov in obs.package.covenants:
        rows = views[cov['id']]
        scope = _scope(rows)
        entry = dict(metric=cov['metric'], springing=cov.get('activation') is not None,
                     scope=scope)
        if scope['label'] == 'not_executed':
            entry['outputs'] = None
            entry['note'] = 'not executed: no frequency is computed (CD29)'
        else:
            entry['outputs'] = _outputs(cov, rows)
            entry['per_date'] = _per_date(rows)
            for name, fn in SECTIONS:
                entry[name] = fn(cov, rows, obs, cfg)
        covs[cov['id']] = entry
    os_ = obs.outcome_set
    return dict(schema=SCHEMA, methodology=METHODOLOGY, note=NOTE,
                binding=dict(obs.binding, trust=obs.trust, config=cfg),
                financial=dict(outcome_set=os_.fingerprint, status_counts=os_.counts(),
                               dated_risk=dated_risk(os_),
                               note='existing V0.6.5 financial risk report of the same verified '
                                    'outcome set, embedded unchanged (not recomputed)'),
                covenants=covs)


__all__ = ['CovenantReportError', 'METHODOLOGY', 'NOTE', 'SCHEMA', 'build_content',
           'estimands']
