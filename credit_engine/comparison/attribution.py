"""V0.6.4 contractual attribution (decisions V6-D1, V6-D10, V6-D11).

Attribution splits a PURE contractual change (same contract, same economic inputs,
same verified paths) into the contributions of individual changes or explicitly
documented change GROUPS. For a subset S of groups, v(S) is the per-path loss vector
of the baseline contract with exactly the groups in S applied (canonical group order)
through the EXISTING change-request machinery and execution gate, evaluated on the
same verified path set. Nothing is approximated: a subset that is not a valid,
executable contract is INFEASIBLE, and is reported, never skipped or substituted.

  one-at-a-time (OAT)   v({k}) - v(∅)
  total                 v(all) - v(∅)            (must reproduce the alternative contract)
  interaction residual  total - Σ_k OAT_k
  pairwise interaction  v({j,k}) - v({j}) - v({k}) + v(∅)
  exact Shapley         φ_k = Σ_{S ⊆ G\\{k}} |S|!(K-|S|-1)!/K! [v(S∪{k}) - v(S)]
                        (K <= 6 and every subset feasible); Σ_k φ_k = total path by path
                        (efficiency), symmetric, and 0 for a change with no effect
  sequential            increments in the given group order: ILLUSTRATION ONLY, order-dependent

Every component is a fixed linear combination of per-path losses on the same paths,
so its paired SE and (when >= 20 paths change materially) normal interval follow from
the per-path combination (V6-D2 rules). Lender losses are the primary perspective
(V6-D8); borrower losses are reported alongside.

Feasibility (V6-D10): a subset that opens an economic dependency (e.g. a larger loan
changing sources and uses) is infeasible for pure contractual attribution unless the
dependency is resolved for the evaluation's economic inputs; dependency
acknowledgements are never accepted here, and economic inputs are never changed.

Interactions (V6-D11): pairwise estimates come with paired SEs; a small or
insignificant interaction does not prove independence, and higher-order interactions
may exist. No change is labelled 'isolated'.
"""
from dataclasses import dataclass
from itertools import combinations
from math import factorial

from ..contracts.changes import ChangeRequest, ContractChangeError, apply_change
from ..contracts.hashing import canonical_json, sha256
from ..contracts.schema import ContractValidationError, flatten
from ..contracts.adapter import InvalidAcknowledgementError
from ..contracts.adapter import UnsupportedContractError
from ..risk import evaluate_contract_outcomes
from .uncertainty import difference_stats

MAX_SHAPLEY_GROUPS = 6
DEFAULT_MAX_EVALUATIONS = 64
INTERACTION_NOTE = ('A small or statistically insignificant pairwise interaction does not prove '
                    'that changes are independent; higher-order interactions among three or more '
                    'changes may exist and are not separately estimated.')
SEQUENTIAL_NOTE = ('Sequential increments depend on the order in which changes are applied. '
                   'Shown for illustration only; this is NOT an order-independent attribution.')


class AttributionError(ValueError):
    def __init__(self, reasons):
        self.reasons = list(reasons)
        super().__init__('attribution refused:\n  - ' + '\n  - '.join(self.reasons))


@dataclass(frozen=True)
class ChangeGroup:
    """One attributable unit: a single change, or several DEPENDENT changes grouped
    with an explicit documentation of why they belong together."""
    id: str
    changes: tuple
    label: str = ''
    documentation: str = ''


CHANGE_FIELDS = ('operation', 'reason', 'requested_by', 'context', 'effective_year', 'facility_id',
                 'field', 'value', 'covenant_id', 'payload', 'dependency_id')


def groups_from_json(doc):
    """ChangeGroups from a JSON list:
    [{"id", "label"?, "documentation"?, "changes": [{<ChangeRequest fields>}, ...]}, ...]"""
    if not isinstance(doc, list):
        raise AttributionError(['change groups must be a JSON list'])
    groups = []
    for g in doc:
        if not isinstance(g, dict) or not isinstance(g.get('changes'), list):
            raise AttributionError([f'malformed change group {g!r}'])
        unknown = set(g) - {'id', 'label', 'documentation', 'changes'}
        bad = [sorted(set(c) - set(CHANGE_FIELDS)) for c in g['changes'] if isinstance(c, dict)]
        if unknown or any(bad) or not all(isinstance(c, dict) for c in g['changes']):
            raise AttributionError([f'group {g.get("id")!r}: unknown keys {sorted(unknown)} {bad}'])
        try:
            changes = tuple(ChangeRequest(**c) for c in g['changes'])
        except TypeError as exc:
            raise AttributionError([f'group {g.get("id")!r}: {exc}']) from None
        groups.append(ChangeGroup(g.get('id'), changes, g.get('label', ''), g.get('documentation', '')))
    return groups


def _subset_key(subset):
    return tuple(sorted(subset))


def _build(baseline, groups, subset):
    """Contract version for `subset` (indices), applying groups in canonical order.

    Group-local dependency binding: inside a group, a resolve_dependency change with no
    dependency_id resolves the dependency raised by the change immediately before it in
    the same group (dependency ids carry the version number, which differs between
    subsets). Anything else is applied exactly as given."""
    import dataclasses
    version = baseline
    for k in sorted(subset):
        raised = ()
        for ch in groups[k].changes:
            if ch.operation == 'resolve_dependency' and ch.dependency_id is None:
                if len(raised) != 1:
                    raise ContractChangeError(
                        f'group {groups[k].id}: a resolve_dependency without dependency_id must '
                        'directly follow the one change that raised the dependency')
                ch = dataclasses.replace(ch, dependency_id=raised[0]['id'])
            res = apply_change(version, ch)
            version, raised = res.after, res.dependencies
    return version


def _validate_groups(groups):
    reasons = []
    if not groups:
        reasons.append('at least one change group is required')
    ids = [getattr(g, 'id', None) for g in groups]
    if len(set(ids)) != len(ids) or any(not isinstance(i, str) or not i.strip() for i in ids):
        reasons.append('change group ids must be unique non-empty strings')
    for g in groups:
        if not isinstance(g, ChangeGroup):
            reasons.append(f'{g!r} is not a ChangeGroup')
            continue
        if not g.changes or not all(isinstance(c, ChangeRequest) for c in g.changes):
            reasons.append(f'group {g.id}: changes must be a non-empty tuple of ChangeRequests')
        if len(g.changes) > 1 and not (isinstance(g.documentation, str) and g.documentation.strip()):
            reasons.append(f'group {g.id}: grouping several changes requires explicit documentation '
                           '(V6-D1: dependent changes are grouped only when documented)')
        if any(c.operation == 'replace_structure' for c in g.changes) and len(groups) > 1:
            reasons.append(f'group {g.id}: replace_structure changes every term and cannot be '
                           'attributed alongside other groups')
        if any(c.context != 'origination' for c in g.changes):
            reasons.append(f'group {g.id}: only origination (pre-closing) changes are attributable; '
                           'amendments are not executable before V0.8')
    if len(groups) > 1 and not reasons:
        pass
    return reasons


def _conflicts(baseline, groups):
    """Groups must change disjoint terms, so that applying them commutes."""
    changed, reasons = {}, []
    for k, g in enumerate(groups):
        try:
            v = _build(baseline, groups, [k])
        except (ContractChangeError, ContractValidationError):
            continue      # infeasible alone; reported by the subset table
        before, after = flatten(baseline.terms), flatten(v.terms)
        changed[k] = {p for p in set(before) | set(after) if before.get(p) != after.get(p)}
    for j, k in combinations(sorted(changed), 2):
        overlap = changed[j] & changed[k]
        if overlap:
            reasons.append(f'groups {groups[j].id} and {groups[k].id} change the same terms '
                           f'{sorted(overlap)[:3]}: conflicting changes cannot be attributed separately; '
                           'combine them into one documented group')
    return reasons


def attribute(baseline, groups, path_set, alternative=None, settings=None,
              acknowledge_unexecuted_covenants=False, progress=None,
              max_evaluations=DEFAULT_MAX_EVALUATIONS):
    """Attribution of the change baseline -> baseline + all groups (see module doc)."""
    from .uncertainty import validate_comparison_settings
    s = validate_comparison_settings(settings)
    if type(max_evaluations) is not int or max_evaluations < 2:
        raise AttributionError(['max_evaluations must be an integer >= 2'])
    groups = list(groups)
    reasons = _validate_groups(groups)
    if reasons:
        raise AttributionError(reasons)
    reasons = _conflicts(baseline, groups)
    if reasons:
        raise AttributionError(reasons)
    K = len(groups)
    full = list(range(K))
    shapley_mode = K <= MAX_SHAPLEY_GROUPS
    if shapley_mode:
        subsets = [list(c) for r in range(K + 1) for c in combinations(full, r)]
    else:
        subsets = [[]] + [[k] for k in full] + [full]
        pairs = [list(c) for c in combinations(full, 2)]
        if len(subsets) + len(pairs) <= max_evaluations:
            subsets += pairs
    if len(subsets) > max_evaluations:
        raise AttributionError([f'{len(subsets)} contract evaluations would be needed '
                                f'(> max_evaluations = {max_evaluations}); reduce or group changes'])
    meta = path_set.metadata
    cache, table = {}, []
    for i, subset in enumerate(subsets):
        names = [groups[k].id for k in subset]
        if progress:
            progress(i, len(subsets), names)
        row = dict(groups=names, feasible=False)
        try:
            version = _build(baseline, groups, subset)
        except (ContractChangeError, ContractValidationError) as exc:
            row['reason'] = f'not a valid contract version: {exc}'
            table.append(row)
            continue
        key = sha256(canonical_json(dict(
            terms=version.terms_fingerprint, inputs=meta['input_fingerprint'],
            arrays=meta['path_set_fingerprint'],
            covenants=acknowledge_unexecuted_covenants)))
        row['terms_fingerprint'] = version.terms_fingerprint
        row['evaluation_fingerprint'] = key
        if key not in cache:
            try:
                cache[key] = evaluate_contract_outcomes(
                    path_set, version, acknowledge_unexecuted_covenants=acknowledge_unexecuted_covenants,
                    acknowledge_dependencies=False)          # V6-D10: never acknowledged here
            except (UnsupportedContractError, InvalidAcknowledgementError) as exc:
                cache[key] = exc
        result = cache[key]
        if isinstance(result, Exception):
            msg = '; '.join(getattr(result, 'reasons', [str(result)]))
            if 'open dependencies' in msg:
                msg = ('opens an economic dependency that is not resolved for these economic inputs '
                       '(V6-D10: infeasible for pure contractual attribution): ' + msg)
            row['reason'] = msg
        else:
            row['feasible'] = True
            row['outcome_set_fingerprint'] = result.set_fingerprint
            row['evaluation_scope'] = result.metadata['contract']['evaluation_scope']
        table.append(row)
    if progress:
        progress(len(subsets), len(subsets), None)
    rows = {_subset_key(sub): row for sub, row in zip(subsets, table)}
    outs = {}
    for sub, row in zip(subsets, table):
        if row['feasible']:
            outs[_subset_key(sub)] = cache[row['evaluation_fingerprint']]
    empty, all_key = (), _subset_key(full)
    for need, what in ((empty, 'the baseline'), (all_key, 'the full change set')):
        if need not in outs:
            raise AttributionError([f'{what} is not feasible: {rows[need].get("reason")}'])
    full_version = _build(baseline, groups, full)
    reproduces = alternative is None or full_version.terms_fingerprint == alternative.terms_fingerprint
    if not reproduces:
        raise AttributionError(['applying every change group to the baseline does not reproduce the '
                                'alternative contract terms (terms fingerprints differ)'])

    conf, thr = s['confidence'], s['rare_event_threshold']
    det = outs[empty].metadata['deterministic_sample']

    def vec(key, level):
        attr = 'lender_claim_loss' if level == 'lender' else 'claim_loss'
        return [getattr(o, attr) for o in outs[key].outcomes]

    def stats(d):
        return difference_stats(d, conf, thr, deterministic=det)

    def diff(x, y):
        return [b - a for a, b in zip(x, y)]

    result = dict(groups=[dict(id=g.id, label=g.label, documentation=g.documentation,
                               operations=[c.operation for c in g.changes]) for g in groups],
                  method=('exact_shapley' if shapley_mode else 'one_at_a_time_with_interaction_residual'),
                  evaluations=len(subsets), feasibility=table,
                  reproduces_alternative=reproduces if alternative is not None else None,
                  interaction_note=INTERACTION_NOTE)
    for level in ('lender', 'borrower'):
        v0, vall = vec(empty, level), vec(all_key, level)
        total = diff(v0, vall)
        lvl = dict(total=stats(total))
        oat, oat_sum = {}, [0.0] * len(total)
        for k in full:
            key = (k,)
            if key in outs:
                d = diff(v0, vec(key, level))
                oat[groups[k].id] = stats(d)
                oat_sum = [a + b for a, b in zip(oat_sum, d)]
            else:
                oat[groups[k].id] = dict(estimate=None, reason=rows[key].get('reason'))
        lvl['one_at_a_time'] = oat
        lvl['interaction_residual'] = (
            stats([t - o for t, o in zip(total, oat_sum)]) if all((k,) in outs for k in full)
            else dict(estimate=None, reason='one-at-a-time effect undefined for an infeasible change'))
        pairwise = {}
        for j, k in combinations(full, 2):
            pk = _subset_key([j, k])
            name = f'{groups[j].id}|{groups[k].id}'
            if pk not in rows:
                pairwise[name] = dict(estimate=None, reason='not evaluated (evaluation limit)')
            elif all(x in outs for x in (pk, (j,), (k,))):
                vj, vk, vjk = vec((j,), level), vec((k,), level), vec(pk, level)
                pairwise[name] = stats([c - a - b + z for z, a, b, c in zip(v0, vj, vk, vjk)])
            else:
                pairwise[name] = dict(estimate=None, reason='a required subset is infeasible')
        lvl['pairwise_interactions'] = pairwise
        lvl['sequential_illustration'] = _sequential(full, groups, outs, rows, vec, level, stats)
        lvl['shapley'] = _shapley(full, groups, outs, rows, vec, level, stats, total) if shapley_mode \
            else dict(value=None, reason=f'more than {MAX_SHAPLEY_GROUPS} change groups: exact Shapley not '
                                         'computed (V6-D1); see one-at-a-time effects and interaction residual')
        result[level] = lvl
    return result


def _sequential(full, groups, outs, rows, vec, level, stats):
    out, prev = [], ()
    for k in full:
        cur = _subset_key(list(prev) + [k])
        if prev in outs and cur in outs:
            d = [b - a for a, b in zip(vec(prev, level), vec(cur, level))]
            out.append(dict(group=groups[k].id, increment=stats(d)))
        else:
            out.append(dict(group=groups[k].id, increment=None,
                            reason=rows.get(cur, {}).get('reason', 'not evaluated')))
        prev = cur
    return dict(order=[groups[k].id for k in full], steps=out, note=SEQUENTIAL_NOTE)


def _shapley(full, groups, outs, rows, vec, level, stats, total):
    K = len(full)
    infeasible = [rows[k]['groups'] for k in rows if not rows[k]['feasible']]
    if infeasible:
        return dict(value=None, reason='exact Shapley needs every subset to be a feasible contract; '
                                       f'infeasible subsets: {infeasible}')
    n = len(total)
    comps = {}
    per_path_sum = [0.0] * n
    for k in full:
        phi = [0.0] * n
        others = [j for j in full if j != k]
        for r in range(K):
            w = factorial(r) * factorial(K - r - 1) / factorial(K)
            for sub in combinations(others, r):
                a = vec(_subset_key(sub), level)
                b = vec(_subset_key(list(sub) + [k]), level)
                for i in range(n):
                    phi[i] += w * (b[i] - a[i])
        comps[groups[k].id] = stats(phi)
        per_path_sum = [x + y for x, y in zip(per_path_sum, phi)]
    gap = max(abs(a - b) for a, b in zip(per_path_sum, total))
    scale = max(1.0, max(abs(t) for t in total))
    if gap > 1e-9 * scale:
        from .paired import ComparisonInternalError
        raise ComparisonInternalError(f'Shapley efficiency failed (max per-path gap {gap})')
    return dict(value=dict(components=comps, efficiency_max_path_gap=gap,
                           properties='efficiency (components sum to the total on every path), '
                                      'symmetry, null-change'), reason=None)
