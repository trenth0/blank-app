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
from fractions import Fraction
from itertools import combinations
from math import factorial

from credit_engine.comparison.attribution import DEFAULT_MAX_EVALUATIONS, MAX_SHAPLEY_GROUPS
from credit_engine.covenants.observe import _record
from credit_engine.covenants.terms import CovenantPackage, CovenantPackageRefusal
from credit_engine.covenants.verified import (VerifiedCovenantObservations,
                                              derived_observations)
from credit_engine.timing.identity import fingerprint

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
            mins.append(Fraction(min(hs)))          # exact rational of the stored float
        mins.sort()
        return mins[(len(mins) + 1) // 2 - 1], None              # lower median, exact value
    cls = [(c['outcomes']['rights'][name[7:]] if name.startswith('rights.')
            else c['outcomes'].get(name) or {}).get('cls') for c in rows]
    if None in cls:
        return None, 'output not defined in this coalition'
    if 'UNKNOWN' in cls:
        return None, f'{cls.count("UNKNOWN")} unknown path outcome(s)'
    return Fraction(cls.count('KNOWN_EVENT'), len(cls)), None


def attribute_covenants(base, baseline_document, contract, groups, inputs=None,
                        max_evaluations=DEFAULT_MAX_EVALUATIONS):
    """Exact Shapley attribution of covenant outputs (baseline -> all groups applied)."""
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
    groups = sorted(groups, key=lambda g: str(g.get('id')))     # order invariance
    problems = _validate(baseline_document, groups, max_evaluations)
    if problems:
        raise CovenantAttributionError(problems)
    ids = [g['id'] for g in groups]
    coalition = {}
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
            recs = []
            for o, ms in zip(base.outcome_set.outcomes, base.measurements):
                recs.append(_record(pkg, ms, o, inputs, None if ms is not None else
                                    'path refused by the dated engine', path_id=str(o.path_id)))
            coalition[_key(sub)] = derived_observations(base, pkg, recs, inputs)
    full = _key(ids)
    profile_changed = {ch['covenant_id'] for g in groups for ch in g['changes']
                       if ch['op'] == 'set_profile'}
    results = {}
    for cid, name in _outputs_for(base.package):
        if name == 'headroom_median_exact_minimum' and cid in profile_changed:
            results[f'{cid}.{name}'] = dict(status='refused', reason='a definition-profile change '
                                            'makes headroom quantities incomparable')
            continue
        vals, why = {}, None
        for k, obs in coalition.items():
            v, reason = _value(obs, cid, name)
            if v is None:
                why = f'coalition {list(k)}: {reason}'
                break
            vals[k] = v
        if why:
            results[f'{cid}.{name}'] = dict(status='refused', reason=why)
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
        exact = True
        results[f'{cid}.{name}'] = dict(
            status='attributed', baseline=_num(vals[()]), alternative=_num(vals[full]),
            total_change=_num(total), contributions={g: _num(v) for g, v in contrib.items()},
            efficiency_gap=_num(gap),
            efficiency_exact=exact and gap == 0, coalitions_evaluated=len(vals))
    fps = {o.outcome_set.fingerprint for o in coalition.values()}
    return dict(methodology=METHODOLOGY, groups=ids, coalitions_evaluated=len(coalition),
                budget=dict(max_groups=MAX_SHAPLEY_GROUPS, max_evaluations=max_evaluations),
                baseline_package=base.package.fingerprint,
                alternative_package=coalition[full].package.fingerprint,
                outputs=results,
                financial=dict(outcome_set=base.outcome_set.fingerprint,
                               identical_across_coalitions=len(fps) == 1,
                               attribution='exactly zero for every group' if len(fps) == 1
                               else 'not applicable',
                               note='observational covenant terms cannot change cash flows, '
                                    'defaults or losses; tighter covenants are not credited with '
                                    'lower expected loss. Executed consequences or interventions '
                                    '(CV9/CV10, V0.8) are outside this tranche.'),
                fingerprint=fingerprint(dict(base=base.binding, groups=groups,
                                             outputs=_plain(results))))


def _num(v):
    if isinstance(v, Fraction):
        return dict(numerator=v.numerator, denominator=v.denominator, value=float(v))
    return v


def _plain(x):
    if isinstance(x, dict):
        return {k: _plain(v) for k, v in x.items()}
    return x


__all__ = ['CovenantAttributionError', 'METHODOLOGY', 'attribute_covenants']
