"""Eligible A/B covenant comparison and actual-endpoint attribution services (CV11 W4).

Nothing here computes a covenant or financial number. The module (1) reads the backend's own
eligibility verdict, (2) derives candidate typed changes between the two CONFIRMED packages so
the analyst can confirm or regroup them, (3) checks BEFORE the expensive run that the chosen
groups reproduce the actual verified Package B (the endpoint is never a derived stand-in), and
(4) runs the backend attribution with the actual verified Package B as `alternative`.
"""
import copy
import time

from credit_engine.comparison.attribution import DEFAULT_MAX_EVALUATIONS, MAX_SHAPLEY_GROUPS
from credit_engine.covenants import attribution as battr
from credit_engine.covenants.attribution import CovenantAttributionError, attribute_covenants
from credit_engine.covenants.compare import eligibility_problems
from credit_engine.covenants.terms import CovenantPackage, CovenantPackageRefusal
from credit_engine.timing.identity import fingerprint

from . import cov_engine
from . import covenants as cv

TEMPLATES = {
    'set_threshold_schedule': 'Threshold (maximum leverage or minimum coverage, level or ratio)',
    'set_activation_threshold': 'Springing activation threshold',
    'set_activation_operator': 'Springing activation operator',
    'set_notice_days': 'Notice period',
    'set_clocks': 'Grace / cure terms',
    'set_profile': 'Metric definition (supported profile change)',
}
CLOCKS = ('grace_days', 'cure_days', 'cure_anchor', 'composition')
ATTRIBUTABLE_OUTPUTS = ('test_failure', 'contractual_eod', 'uncured_breach', 'activation',
                        'headroom_median_exact_minimum')


# ------------------------------------------------------------------ eligibility card
def eligibility(session, cov_run):
    """What the paired comparison requires, with the backend's verdict. Never hides a refusal."""
    out = dict(available=False, reasons=[], checks=[], eligible=False, outputs=[])
    if cov_run is None or 'A' not in cov_run.sides or 'B' not in cov_run.sides:
        out['reasons'].append('both Package A and Package B must be analysed in the current run')
        return out
    a, b = cov_run.sides['A']['obs'], cov_run.sides['B']['obs']
    out['available'] = True
    same_os = a.outcome_set.fingerprint == b.outcome_set.fingerprint
    out['checks'] = [
        dict(check='Identical financial outcome sets', ok=same_os,
             detail='same financing economics, paths, horizon and methodology' if same_os else
             'the financing differs, so each deal has its own financial outcomes'),
        dict(check='Same path identities', ok=a.binding['path_ids'] == b.binding['path_ids'],
             detail=f'{a.binding["path_count"]} paths'),
        dict(check='Same dated contract', ok=a.binding['contract'] == b.binding['contract'],
             detail=''),
        dict(check='Same time grid and measurement schema',
             ok=a.binding['time_grid'] == b.binding['time_grid'] and
             a.binding['measurement_schema'] == b.binding['measurement_schema'], detail=''),
        dict(check='Same notice inputs (informational; the comparison binds each side\'s own)',
             ok=a.binding['inputs'] == b.binding['inputs'],
             detail='a difference in notice inputs is part of what is being compared'),
        dict(check='Same accepted measurement conventions',
             ok=a.binding['conventions'] == b.binding['conventions'], detail=''),
    ]
    problems = eligibility_problems(a, b)
    out['reasons'] = problems
    out['eligible'] = not problems
    if out['eligible'] and cov_run.comparison:
        for cid, e in cov_run.comparison['covenants'].items():
            if e['status'] != 'compared':
                out['outputs'].append(dict(covenant=cid, output='(all)', status=e['status'],
                                           reason=e.get('reason', '')))
                continue
            for name, o in e['outputs'].items():
                pd_ = o['paired_difference']
                out['outputs'].append(dict(covenant=cid, output=name, status=pd_['status'],
                                           reason=pd_.get('reason', '')))
            out['outputs'].append(dict(covenant=cid, output='headroom (path minimum, exact)',
                                       status=e['headroom']['status'],
                                       reason=e['headroom'].get('reason', '')))
        for side in ('only_A', 'only_B'):
            for cid in cov_run.comparison['unmatched'][side]:
                out['outputs'].append(dict(covenant=cid, output='(all)', status='refused',
                                           reason=f'present only in {side[-1]}'))
    return out


def comparison_basis(cov_run):
    """Whole-horizon versus identical-date labelling per covenant (never mixed)."""
    out = {}
    for cid, e in (cov_run.comparison or {}).get('covenants', {}).items():
        out[cid] = dict(kind=e.get('comparison_kind'), schedule_difference=e.get('schedule_difference'),
                        basis=e.get('resolved_basis'))
    return out


# ------------------------------------------------------------------ candidate changes
def _threshold_schedule(c):
    return [dict(s) for s in c['threshold']['schedule']]


def candidate_changes(doc_a, doc_b):
    """Typed backend changes that turn Package A's covenant document into Package B's, plus the
    differences no supported change can express (those make B unreproducible and block the
    attribution). Only covenants present in both documents are attributable."""
    ca = {c['id']: c for c in doc_a['covenants']}
    cb = {c['id']: c for c in doc_b['covenants']}
    changes, unresolved = [], []
    for cid in sorted(set(ca) | set(cb)):
        if cid not in ca or cid not in cb:
            unresolved.append(dict(covenant=cid, field='(covenant)',
                                   reason='present in only one package: a covenant cannot be '
                                          'added or removed by an attribution change'))
            continue
        a, b = ca[cid], cb[cid]
        if _threshold_schedule(a) != _threshold_schedule(b):
            changes.append(dict(id=f'{cid}.threshold', op='set_threshold_schedule',
                                covenant_id=cid, value=_threshold_schedule(b)))
        if a.get('profile') != b.get('profile'):
            changes.append(dict(id=f'{cid}.profile', op='set_profile', covenant_id=cid,
                                value=copy.deepcopy(b['profile'])))
        aa, ab = a.get('activation'), b.get('activation')
        if (aa is None) != (ab is None):
            unresolved.append(dict(covenant=cid, field='activation',
                                   reason='a springing activation cannot be added or removed'))
        elif aa is not None:
            if aa.get('threshold') != ab.get('threshold'):
                changes.append(dict(id=f'{cid}.activation_threshold',
                                    op='set_activation_threshold', covenant_id=cid,
                                    value=ab.get('threshold')))
            if aa.get('operator') != ab.get('operator'):
                changes.append(dict(id=f'{cid}.activation_operator',
                                    op='set_activation_operator', covenant_id=cid,
                                    value=ab.get('operator')))
            for k in sorted(set(aa) | set(ab)):
                if k not in ('threshold', 'operator') and aa.get(k) != ab.get(k):
                    unresolved.append(dict(covenant=cid, field=f'activation.{k}',
                                           reason='no supported attribution change for this '
                                                  'activation term'))
        ba, bb = a.get('breach') or {}, b.get('breach') or {}
        if ba.get('notice_days') != bb.get('notice_days'):
            changes.append(dict(id=f'{cid}.notice', op='set_notice_days', covenant_id=cid,
                                value=bb.get('notice_days')))
        clk = {k: bb.get(k) for k in CLOCKS if ba.get(k) != bb.get(k)}
        if clk:
            changes.append(dict(id=f'{cid}.clocks', op='set_clocks', covenant_id=cid,
                                value=clk))
        for k in sorted((set(ba) | set(bb)) - {'notice_days'} - set(CLOCKS)):
            if ba.get(k) != bb.get(k):
                unresolved.append(dict(covenant=cid, field=f'breach.{k}',
                                       reason='no supported attribution change for this '
                                              'breach term'))
        if a.get('timing') != b.get('timing'):
            unresolved.append(dict(covenant=cid, field='timing',
                                   reason='test-calendar changes alter the test universe; exact '
                                          'Shapley attribution requires a common universe'))
        for k in ('operator', 'metric', 'kind', 'rights', 'equity_cure', 'rounding', 'domain',
                  'label'):
            if a.get(k) != b.get(k):
                unresolved.append(dict(covenant=cid, field=k,
                                       reason='no supported attribution change for this term'))
    return changes, unresolved


def build_groups(changes, assignment=None, rationales=None):
    """Typed groups from the confirmed changes. `assignment` maps a change id to a group id
    (default: every change is its own group); groups of several changes need a rationale."""
    assignment = assignment or {}
    rationales = rationales or {}
    groups = {}
    for ch in changes:
        gid = (assignment.get(ch['id']) or ch['id']).strip()
        g = groups.setdefault(gid, dict(id=gid, changes=[]))
        g['changes'].append(dict(op=ch['op'], covenant_id=ch['covenant_id'],
                                 value=copy.deepcopy(ch['value'])))
    for gid, g in groups.items():
        if len(g['changes']) > 1 and (rationales.get(gid) or '').strip():
            g['rationale'] = rationales[gid].strip()
    return [groups[k] for k in sorted(groups)]


def endpoint_problems(doc_a, doc_b, groups, contract):
    """Does applying ALL groups to Package A reproduce the actual Package B? (Checked before
    any coalition is evaluated; a discrepancy is explained, never papered over.)"""
    problems = battr._validate(doc_a, groups, max_evaluations=2 ** max(len(groups), 1))
    if len(groups) > MAX_SHAPLEY_GROUPS:
        problems = problems  # already reported by _validate
    if problems:
        return problems, None
    doc = copy.deepcopy(doc_a)
    for g in groups:
        for ch in g['changes']:
            battr._apply(doc, ch)
    try:
        end = CovenantPackage(doc, contract).fingerprint
        actual = CovenantPackage(doc_b, contract).fingerprint
    except CovenantPackageRefusal as e:
        return [f'the selected changes produce an invalid package: {e}'], None
    if end != actual:
        rows = cv_difference(doc, doc_b)
        return ['the selected changes do not reproduce the actual Package B; remaining '
                'differences: ' + ('; '.join(f'{r["covenant"]}.{r["field"]}' for r in rows[:6])
                                   or 'identity only')], None
    return [], end


def cv_difference(doc1, doc2):
    """Readable differences between two covenant package documents."""
    w = cv.CovenantWorkspace()
    w.packages['A']['covenants'] = copy.deepcopy(doc1['covenants'])
    w.packages['B']['covenants'] = copy.deepcopy(doc2['covenants'])
    return cv.difference(w)


# ------------------------------------------------------------------ the run
def plan_text(cov_run, groups):
    n = len(groups)
    return dict(paths=cov_run.sides['A']['obs'].binding['path_count'], groups=n,
                coalitions=2 ** n, maximum_groups=MAX_SHAPLEY_GROUPS,
                budget=DEFAULT_MAX_EVALUATIONS)


def attribution_key(cov_run, groups, max_evaluations):
    a, b = cov_run.sides['A']['obs'], cov_run.sides['B']['obs']
    return (cov_engine._obs_identity(a), cov_engine._obs_identity(b),
            fingerprint(dict(groups=sorted(groups, key=lambda g: g['id']))), max_evaluations)


def run_attribution(engine, session, cov_run, groups, max_evaluations=DEFAULT_MAX_EVALUATIONS):
    """Exact Shapley attribution of A -> the ACTUAL verified Package B. Cached by identity.
    Returns (document | None, problems, seconds)."""
    el = eligibility(session, cov_run)
    if not el['eligible']:
        return None, ['isolated covenant attribution is unavailable: ' + '; '.join(
            el['reasons'] or ['the packages are not comparable'])], 0.0
    a, b = cov_run.sides['A'], cov_run.sides['B']
    doc_a, doc_b = session.cov.document('A'), session.cov.document('B')
    contract = a['contract']
    problems, _ = endpoint_problems(doc_a, doc_b, groups, contract)
    if problems:
        return None, problems, 0.0
    key = attribution_key(cov_run, groups, max_evaluations)
    got = engine.layers['attribution'].get(key)
    if got is not None:
        return got, [], 0.0
    engine.calls['attribution'] += 1
    t = time.perf_counter()
    try:
        doc = attribute_covenants(a['obs'], doc_a, contract, groups,
                                  inputs=None, max_evaluations=max_evaluations,
                                  alternative=b['obs'])
    except CovenantAttributionError as e:
        return None, list(e.problems), time.perf_counter() - t
    dt = time.perf_counter() - t
    engine.timings['attribution_seconds'] = dt
    engine.timings['attribution_coalitions'] = 2 ** len(groups)
    engine.layers['attribution'].put(key, doc)
    return doc, [], dt


def attribution_binding(cov_run, groups, max_evaluations):
    """Identity an attribution result is valid for: the current covenant run (its key carries
    the approval state), the actual verified observations of A and B, the current group
    definitions (assignments, rationales) and the evaluation budget."""
    return fingerprint(dict(run=cov_run.key,
                            key=list(attribution_key(cov_run, groups, max_evaluations))))


def store_attribution(session, cov_run, doc, problems, seconds, groups,
                      max_evaluations=DEFAULT_MAX_EVALUATIONS):
    """Record an attribution result bound to its run, groups and budget."""
    rec = dict(doc=doc, problems=list(problems or []), seconds=seconds, groups=groups,
               run_key=cov_run.key, max_evaluations=max_evaluations,
               binding=attribution_binding(cov_run, groups, max_evaluations),
               content=fingerprint(doc) if doc is not None else None)
    session.cov_attribution = rec
    return rec


def current_attribution(session):
    """The stored attribution only while it is bound to the CURRENT covenant run (current,
    approved), its actual verified observations, its own groups and budget, and its content
    is unchanged; otherwise None (never displayed, verified or exported as current)."""
    rec = getattr(session, 'cov_attribution', None)
    run = session.cov_run
    if not rec or run is None or session.cov_result_status()[0] != 'current':
        return None
    if 'A' not in run.sides or 'B' not in run.sides:
        return None
    if rec.get('run_key') != run.key:
        return None
    if rec['binding'] != attribution_binding(run, rec['groups'], rec['max_evaluations']):
        return None
    if rec.get('doc') is not None and rec['content'] != fingerprint(rec['doc']):
        return None
    return rec


def sync_attribution(session, groups, max_evaluations=DEFAULT_MAX_EVALUATIONS):
    """Called with the groups currently defined in the interface: an attribution calculated
    for other groups, assignments, rationales or budget is discarded (together with its
    verification) without touching the financial or covenant results."""
    rec = getattr(session, 'cov_attribution', None)
    if not rec:
        return False
    run = session.cov_run
    if run is None or 'B' not in run.sides or \
            rec.get('binding') != attribution_binding(run, groups, max_evaluations):
        session.cov_attribution = None
        v = getattr(session, 'cov_verified', None)
        if v:
            v['attribution'] = None
        return True
    return False


# ------------------------------------------------------------------ display rows
def attribution_rows(doc):
    """One row per output from the verified attribution document (exact rationals carry a
    float_representable flag: an unrepresentable value is never shown as 0 or infinity)."""
    def f(x):
        if x is None:
            return None
        return x['value'] if x.get('float_representable', True) else None
    rows = []
    for key, o in doc['outputs'].items():
        cid, _, name = key.partition('.')
        row = dict(covenant=cid, output=name, status=o['status'], reason=o.get('reason'))
        if o['status'] == 'attributed':
            row.update(baseline=f(o['baseline']), alternative=f(o['alternative']),
                       total=f(o['total_change']), efficiency_exact=o['efficiency_exact'],
                       contributions={g: f(v) for g, v in o['contributions'].items()},
                       representable=all(x.get('float_representable', True) for x in
                                         [o['baseline'], o['alternative'], o['total_change'],
                                          *o['contributions'].values()]))
        rows.append(row)
    return rows


__all__ = ['ATTRIBUTABLE_OUTPUTS', 'attribution_binding', 'current_attribution',
           'store_attribution', 'sync_attribution', 'TEMPLATES', 'attribution_key', 'attribution_rows',
           'build_groups', 'candidate_changes', 'comparison_basis', 'eligibility',
           'endpoint_problems', 'plan_text', 'run_attribution', 'cv_difference']
