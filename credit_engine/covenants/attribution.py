"""CV8 - exact Shapley attribution of eligible covenant outputs to typed covenant change groups
(N7). Uses the accepted V0.6 budget safeguards (at most 6 groups, at most 64 coalition
evaluations) and the overlap/contradiction refusal rules. Every coalition package is
validated and evaluated with the actual monitor on the SAME verified measurement sets and
financial outcome set (no engine re-run, no interpolation).

Eligible outputs (spec §4.3): full-population frequencies of test failure, contractual EoD,
uncured breach, springing activation and rights eligibility (point values, so every coalition
must have U = 0), and the median exact path-minimum absolute headroom (every path exact in every
coalition; same metric and profile). Any undefined, unknown or non-comparable coalition output
refuses that output. Test-calendar changes are refused (common test universe required).

Financial attribution is exactly zero for observational covenant changes (identical
outcome-set fingerprint), never a claim that tighter covenants lower expected loss.
Synthetic data only."""
import copy
import math
from fractions import Fraction
from itertools import combinations
from math import factorial

from credit_engine.comparison.attribution import DEFAULT_MAX_EVALUATIONS, MAX_SHAPLEY_GROUPS
from credit_engine.covenants.terms import CovenantPackage, CovenantPackageRefusal
from credit_engine.covenants.verified import (VerifiedCovenantObservations,
                                              derived_observations)
from credit_engine.covenants.compare import financial_metrics
from credit_engine.timing.identity import canonical, fingerprint, load

SCHEMA = 'V07-COVENANT-ATTRIBUTION-1'
METHODOLOGY = 'V07-COVENANT-ATTRIBUTION-1 (exact Shapley; V0.6 budget safeguards)'
OPS = {'set_threshold_schedule': 'threshold', 'set_activation_threshold': 'activation.threshold',
       'set_activation_operator': 'activation.operator', 'set_clocks': 'breach.clocks',
       'set_notice_days': 'breach.notice', 'set_profile': 'profile',
       'set_test_frequency': 'timing'}
CLOCK_KEYS = {'notice_days', 'grace_days', 'cure_days', 'cure_anchor', 'composition'}
REFUSED_OPS = {'set_test_frequency': 'test-calendar changes alter the test universe; exact '
                                     'Shapley attribution requires a common test universe'}


class CovenantAttributionError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('; '.join(self.problems))


def _validate(baseline_doc, groups, max_evaluations):
    p = []
    if not isinstance(groups, list) or not groups:
        return ['groups must be a non-empty list']
    if type(max_evaluations) is not int or max_evaluations < 1:
        return ['max_evaluations must be a positive integer']
    for g in groups:
        if not isinstance(g, dict):
            return ['each group must be an object with id and changes']
        for ch in g.get('changes') if isinstance(g.get('changes'), list) else ():
            if not isinstance(ch, dict) or set(ch) != {'op', 'covenant_id', 'value'} or \
                    not isinstance(ch.get('op'), str) or not isinstance(ch.get('covenant_id'),
                                                                        str):
                return [f'group {g.get("id")}: every change must be an object with exactly op, '
                        'covenant_id and value (strings for op and covenant_id)']
    if len(groups) > MAX_SHAPLEY_GROUPS:
        p.append(f'{len(groups)} groups exceed the maximum of {MAX_SHAPLEY_GROUPS}')
    if 2 ** len(groups) > max_evaluations:
        p.append(f'{2 ** len(groups)} coalition evaluations exceed the budget of '
                 f'{max_evaluations}')
    ids = [g.get('id') for g in groups]
    if len(set(ids)) != len(ids) or any(not isinstance(i, str) or not i for i in ids):
        p.append('group ids must be unique non-empty strings')
    covs = {c['id']: c for c in baseline_doc['covenants']}
    owner = {}
    for g in groups:
        extra = sorted(set(g) - {'id', 'changes', 'rationale'})
        if extra:
            p.append(f'group {g.get("id")}: unsupported group field(s) {extra} (covenant changes '
                     'declare no dependencies; a coalition that is invalid without another '
                     'group is refused by package validation)')
        changes = g.get('changes')
        if not isinstance(changes, list) or not changes:
            p.append(f'group {g.get("id")}: changes must be a non-empty list')
            continue
        if len(changes) > 1 and not (isinstance(g.get('rationale'), str) and g['rationale'].strip()):
            p.append(f'group {g["id"]}: grouping several changes requires a documented rationale '
                     '(V6-D1)')
        targets = set()
        for ch in changes:
            op, cid = ch.get('op'), ch.get('covenant_id')
            if op not in OPS:
                p.append(f'group {g["id"]}: unsupported change {op!r}')
                continue
            if op in REFUSED_OPS:
                p.append(f'group {g["id"]}: {op} refused ({REFUSED_OPS[op]})')
            if cid not in covs:
                p.append(f'group {g["id"]}: unknown covenant {cid!r}')
                continue
            if op.startswith('set_activation') and 'activation' not in covs[cid]:
                p.append(f'group {g["id"]}: {cid} is not a springing covenant')
            fams = [OPS[op]]
            if op == 'set_clocks':
                v = ch.get('value')
                if not isinstance(v, dict) or not v or set(v) - CLOCK_KEYS:
                    p.append(f'group {g["id"]}: set_clocks value must be a non-empty mapping of '
                             f'{sorted(CLOCK_KEYS)}')
                    continue
                fams = sorted({'breach.notice' if k == 'notice_days' else 'breach.clocks'
                               for k in v})
            for fam in fams:
                t = (cid, fam)
                if t in targets:
                    p.append(f'group {g["id"]}: contradictory changes to {t}')
                targets.add(t)
                if t in owner and owner[t] != g['id']:
                    p.append(f'groups {owner[t]} and {g["id"]} overlap on {t}')
                owner[t] = g['id']
    return p


def _apply(doc, change):
    c = next(x for x in doc['covenants'] if x['id'] == change['covenant_id'])
    op, v = change['op'], change['value']
    if op == 'set_threshold_schedule':
        c['threshold'] = dict(c['threshold'], schedule=copy.deepcopy(v))
    elif op == 'set_activation_threshold':
        c['activation'] = dict(c['activation'], threshold=v)
    elif op == 'set_activation_operator':
        c['activation'] = dict(c['activation'], operator=v)
    elif op == 'set_clocks':
        b = dict(c['breach'])
        for k, x in v.items():
            if x is None:
                b.pop(k, None)
            else:
                b[k] = x
        c['breach'] = b
    elif op == 'set_notice_days':
        c['breach'] = dict(c['breach'], notice_days=v)
    elif op == 'set_profile':
        c['profile'] = copy.deepcopy(v)


def _key(subset):
    return tuple(sorted(subset))


def _outputs_for(pkg):
    out = []
    for c in pkg.covenants:
        names = ['test_failure', 'contractual_eod', 'uncured_breach']
        if c.get('activation') is not None:
            names.append('activation')
        names += [f'rights.{r["id"]}' for r in c['rights']]
        out += [(c['id'], n) for n in names] + [(c['id'], 'headroom_median_exact_minimum')]
    return out


def _value(obs, cid, name):
    """Point value of one output for one coalition, or (None, reason)."""
    rows = [next(c for c in r.covenants if c['covenant_id'] == cid) for r in obs.records]
    if any(c['status'] != 'executed' for c in rows):
        return None, 'covenant not executed (or refused) on some path'
    if name == 'headroom_median_exact_minimum':
        mins = []
        for c in rows:
            hs, complete = [], True
            for t in c['tests']:
                if t['lifecycle'] in ('PASS', 'FAIL') and t.get('headroom_abs') is not None:
                    hs.append(t['headroom_abs'])
                elif t['lifecycle'] not in ('CENSORED', 'INACTIVE'):
                    complete = False
            if not hs or not complete:
                return None, 'a path has no exact minimum headroom'
            m = min(hs)
            if not isinstance(m, (int, float)) or not math.isfinite(m):
                return None, 'a path has a non-finite headroom'
            mins.append(Fraction(m))                 # exact rational of the stored float
        mins.sort()
        return mins[(len(mins) + 1) // 2 - 1], None              # lower median, exact value
    cls = [(c['outcomes']['rights'][name[7:]] if name.startswith('rights.')
            else c['outcomes'].get(name) or {}).get('cls') for c in rows]
    if None in cls:
        return None, 'output not defined in this coalition'
    if 'UNKNOWN' in cls:
        return None, f'{cls.count("UNKNOWN")} unknown path outcome(s)'
    return Fraction(cls.count('KNOWN_EVENT'), len(cls)), None


def _label(sub):
    return '+'.join(sub) if sub else '(baseline)'


def attribute_covenants(base, baseline_document, contract, groups, inputs=None,
                        max_evaluations=DEFAULT_MAX_EVALUATIONS, alternative=None):
    """Exact Shapley attribution of covenant outputs (baseline -> all groups applied).

    Identity rules (RISK-R04): the notice/convention inputs are those of the verified
    baseline (an explicit different `inputs` is refused); every coalition, the empty one
    included, is re-monitored on the baseline's verified measurement sets, and the empty
    coalition must reproduce the verified baseline records exactly. If the independently
    verified observations of the actual alternative package are supplied (`alternative`),
    the all-groups coalition must be bound to exactly that package and those records;
    otherwise the endpoint is labelled as derived, not independently observed. The returned
    content (methodology, estimator budget, ordered coalition identities, every coalition
    value, outputs, financial block) is deterministic and carries its own fingerprint;
    `verify_attribution` re-derives it."""
    if not isinstance(base, VerifiedCovenantObservations) or base.measurements is None:
        raise CovenantAttributionError(['attribution needs verified observations with their '
                                        'measurement sets (observe_verified)'])
    try:
        check = CovenantPackage(baseline_document, contract)
    except CovenantPackageRefusal as e:
        raise CovenantAttributionError([f'baseline package refused: {e}']) from e
    if check.fingerprint != base.package.fingerprint:
        raise CovenantAttributionError(['baseline document is not the package of the verified '
                                        'observations'])
    if inputs is not None and fingerprint(inputs or {}) != base.binding['inputs']:
        raise CovenantAttributionError(['the notice/convention inputs differ from those of the '
                                        'verified observations; attribution always uses the '
                                        'verified baseline inputs'])
    if not isinstance(groups, list):
        raise CovenantAttributionError(['groups must be a non-empty list'])
    problems = _validate(baseline_document, groups, max_evaluations)
    if problems:
        raise CovenantAttributionError(problems)
    groups = sorted(groups, key=lambda g: g['id'])              # order invariance
    ids = [g['id'] for g in groups]
    coalition, identities = {}, []
    for r in range(len(ids) + 1):
        for sub in combinations(ids, r):
            doc = copy.deepcopy(baseline_document)
            for g in groups:
                if g['id'] in sub:
                    for ch in g['changes']:
                        _apply(doc, ch)
            try:
                pkg = CovenantPackage(doc, contract)
            except CovenantPackageRefusal as e:
                raise CovenantAttributionError([f'coalition {list(sub)} produces an invalid '
                                                f'package: {e}']) from e
            obs = derived_observations(base, pkg)
            coalition[_key(sub)] = obs
            identities.append(dict(members=list(_key(sub)), package=pkg.fingerprint,
                                   records=obs.binding['records'],
                                   inputs=obs.binding['inputs']))
    full = _key(ids)
    if coalition[()].binding['records'] != base.binding['records'] or \
            coalition[()].package.fingerprint != base.package.fingerprint:
        raise CovenantAttributionError(['the empty coalition does not reproduce the verified '
                                        'baseline observations'])
    if alternative is not None:
        alt = alternative
        if not isinstance(alt, VerifiedCovenantObservations):
            raise CovenantAttributionError(['the alternative must be verified observations'])
        endpoint = coalition[full]
        bad = [k for k, ok in (
            ('outcome set', alt.outcome_set.fingerprint == base.outcome_set.fingerprint),
            ('inputs', alt.binding['inputs'] == base.binding['inputs']),
            ('package', alt.package.fingerprint == endpoint.package.fingerprint),
            ('records', alt.binding['records'] == endpoint.binding['records'])) if not ok]
        if bad:
            raise CovenantAttributionError([f'the all-groups coalition is not the verified '
                                            f'alternative observations: {bad} differ'])
        endpoint_binding = dict(status='bound to independently verified alternative observations',
                                alternative_trust=alt.trust,
                                alternative_records=alt.binding['records'])
    else:
        endpoint_binding = dict(status='derived from the verified baseline measurement sets; '
                                       'not bound to independently observed alternative '
                                       'observations')
    profile_changed = {ch['covenant_id'] for g in groups for ch in g['changes']
                       if ch['op'] == 'set_profile'}
    activation_changed = {ch['covenant_id'] for g in groups for ch in g['changes']
                          if ch['op'].startswith('set_activation')}
    results = {}
    for cid, name in _outputs_for(base.package):
        key = f'{cid}.{name}'
        if name == 'headroom_median_exact_minimum' and cid in profile_changed:
            results[key] = dict(status='refused', reason='a definition-profile change makes '
                                                         'headroom quantities incomparable')
            continue
        if name == 'headroom_median_exact_minimum' and cid in activation_changed:
            results[key] = dict(status='refused', reason='an activation change alters the set '
                                                         'of tests the minimum is taken over: '
                                                         'the headroom statistic is not '
                                                         'comparable across coalitions')
            continue
        vals, why = {}, None
        for k, obs in coalition.items():
            v, reason = _value(obs, cid, name)
            if v is None:
                why = f'coalition {_label(k)}: {reason}'
                break
            vals[k] = v
        if why:
            results[key] = dict(status='refused', reason=why)
            continue
        n = len(ids)
        contrib = {}
        for g in ids:
            others = [x for x in ids if x != g]
            phi = 0
            for r in range(n):
                w = Fraction(factorial(r) * factorial(n - r - 1), factorial(n))
                for sub in combinations(others, r):
                    phi += w * (vals[_key(list(sub) + [g])] - vals[_key(sub)])
            contrib[g] = phi
        total = vals[full] - vals[()]
        gap = sum(contrib.values()) - total
        results[key] = dict(
            status='attributed', baseline=_num(vals[()]), alternative=_num(vals[full]),
            total_change=_num(total), contributions={g: _num(v) for g, v in contrib.items()},
            efficiency_gap=_num(gap), efficiency_exact=gap == 0, coalitions_evaluated=len(vals),
            coalition_values={_label(k): _num(v) for k, v in vals.items()})
    fps = {o.outcome_set.fingerprint for o in coalition.values()}
    metrics = financial_metrics(base.outcome_set)
    fin = dict(outcome_set=base.outcome_set.fingerprint, identical_across_coalitions=len(fps) == 1,
               structural_invariance=len(fps) == 1, metrics={})
    for k, m in metrics.items():
        if len(fps) == 1 and m['status'] == 'defined':
            fin['metrics'][k] = dict(status='defined', value=m['value'],
                                     contribution_per_group={g: 0.0 for g in ids})
        else:
            fin['metrics'][k] = dict(status='undefined', contribution_per_group=None,
                                     reason=m.get('reason', 'outcome sets differ'))
    n_def = sum(1 for m in fin['metrics'].values() if m['status'] == 'defined')
    all_defined = len(fps) == 1 and n_def == len(fin['metrics'])
    if len(fps) != 1:
        fin['attribution'] = 'not applicable'
    elif all_defined:
        fin['attribution'] = 'exactly zero for every group'
    elif n_def:
        fin['attribution'] = ('exactly zero for the defined metrics; structural invariance only '
                              'for the undefined metrics (no numerical zero is manufactured)')
    else:
        fin['attribution'] = ('structural invariance only: no numerical zero for an undefined '
                              'metric')
    fin['note'] = ('observational covenant terms cannot change cash flows, defaults or losses: '
                   'the financial outcome set is identical in every coalition (structural '
                   'invariance). A numerical change of exactly zero is reported only for a '
                   'metric that is defined for this outcome set; for an undefined metric no '
                   'number is manufactured. Tighter covenants are not credited with lower '
                   'expected loss; executed consequences or interventions (CV9/CV10, V0.8) are '
                   'outside this tranche.')
    content = dict(
        schema=SCHEMA, methodology=METHODOLOGY, groups=ids, group_definitions=_plain_groups(groups),
        coalitions_evaluated=len(coalition), coalitions=identities,
        estimator=dict(arithmetic='exact rational (Fraction); Shapley weights |S|!(n-|S|-1)!/n!',
                       max_groups=MAX_SHAPLEY_GROUPS, max_evaluations=max_evaluations,
                       headroom_statistic='lower median of exact path-minimum absolute headroom'),
        binding=dict(base.binding, trust=base.trust), baseline_package=base.package.fingerprint,
        alternative_package=coalition[full].package.fingerprint,
        alternative_endpoint=endpoint_binding, outputs=results, financial=fin)
    content['fingerprint'] = fingerprint(content)
    return content


def verify_attribution(document, base, baseline_document, contract, groups, inputs=None,
                       max_evaluations=DEFAULT_MAX_EVALUATIONS, alternative=None):
    """Accept a stored attribution only if it equals the deterministic re-derivation from the
    independently verified observations (a self-rehashed altered envelope fails)."""
    fresh = attribute_covenants(base, baseline_document, contract, groups, inputs,
                                max_evaluations, alternative)
    if not isinstance(document, dict) or canonical(document) != canonical(load(canonical(fresh))):
        raise CovenantAttributionError(['attribution does not equal its re-derivation from the '
                                        'verified observations (altered, stale or bound to '
                                        'other observations)'])
    return fresh


def _plain_groups(groups):
    return load(canonical(groups))


def _num(v):
    """Exact rational with a finite float view. A value whose float conversion overflows keeps
    its exact numerator/denominator, reports `value` None and is labelled unrepresentable;
    NaN and infinity are never emitted."""
    if isinstance(v, Fraction):
        try:
            f = float(v)
        except OverflowError:
            f = None
        if f is not None and (f != f or f in (float('inf'), float('-inf'))):
            f = None
        return dict(numerator=v.numerator, denominator=v.denominator, value=f,
                    float_representable=f is not None)
    return v


def _plain(x):
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    return x


__all__ = ['CovenantAttributionError', 'METHODOLOGY', 'SCHEMA', 'attribute_covenants',
           'verify_attribution']
