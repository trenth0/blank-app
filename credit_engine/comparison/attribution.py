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
from ..contracts.adapter import (InvalidAcknowledgementError, UnsupportedContractError,
                                 evaluation_scope, execution_problems, resolved_dependencies)
from ..economics import path_set_economic_fingerprint
from .. import MODEL_VERSION
from ..risk import evaluate_contract_outcomes
from ..risk.decisions import RISK_METHODOLOGY_VERSION
from .binding import (ATTRIBUTION_FORMAT, ATTRIBUTION_METHODOLOGY_VERSION, attribution_fingerprint,
                      attribution_settings, execution_identity_digest, outcome_vector_fingerprint)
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


def write_target(ch):
    """Typed write target of one change request, as path segments, or None for a metadata
    operation (resolve_dependency records a resolution; it writes no contract term).

    Derived from the request itself, never from applying it, so it exists for every change
    in a group, including intermediate edits that are later restored and changes in groups
    that are infeasible on their own. Missing or malformed identifiers widen the target to
    the enclosing parent (conservative: ambiguity is treated as overlap)."""
    op = ch.operation
    if op == 'resolve_dependency':
        return None
    if op in ('set_facility_term', 'set_interest_provision'):
        if not isinstance(ch.facility_id, str) or not ch.facility_id:
            return ('facilities',)
        if op == 'set_interest_provision':
            return ('facilities', ch.facility_id, 'interest')
        if not isinstance(ch.field, str) or not ch.field:
            return ('facilities', ch.facility_id)
        return ('facilities', ch.facility_id, *ch.field.split('/'))
    if op in ('add_covenant', 'remove_covenant', 'set_covenant_threshold'):
        cid = (ch.payload.get('id') if op == 'add_covenant' and isinstance(ch.payload, dict)
               else ch.covenant_id)
        if not isinstance(cid, str) or not cid:
            return ('covenants',)
        return ('covenants', cid) + (('threshold',) if op == 'set_covenant_threshold' else ())
    return ()           # replace_structure and anything unknown: the whole contract


def _overlap(p, q):
    n = min(len(p), len(q))
    return p[:n] == q[:n]          # equal, or one is a parent of the other


def _conflicts(baseline, groups):
    """Groups must write disjoint terms, so that applying them commutes (V6-D1).

    Two layers. (1) Typed write targets of EVERY change in every group (intermediate
    edits, parent and descendant targets, groups infeasible alone): any overlap between
    two groups is refused; the remedy is to combine them into one documented group.
    (2) The net before/after difference of each group that builds on its own, as a
    second guard for effects outside the typed targets."""
    reasons = []
    targets = [[t for t in (write_target(c) for c in g.changes) if t is not None] for g in groups]
    for j, k in combinations(range(len(groups)), 2):
        hits = sorted({'/' + '/'.join(p if len(p) <= len(q) else q)
                       for p in targets[j] for q in targets[k] if _overlap(p, q)})
        if hits:
            reasons.append(f'groups {groups[j].id} and {groups[k].id} change the same terms '
                           f'{hits[:3]} (write targets overlap, including intermediate edits and '
                           'parent/descendant fields): conflicting changes are order-dependent and '
                           'cannot be attributed separately; combine them into one documented group')
    changed = {}
    for k, g in enumerate(groups):
        try:
            v = _build(baseline, groups, [k])
        except (ContractChangeError, ContractValidationError):
            continue      # infeasible alone; its typed targets were checked above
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
    economic_fp = path_set_economic_fingerprint(path_set)
    cache, table, versions = {}, [], {}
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
        row['terms_fingerprint'] = version.terms_fingerprint
        row['version_fingerprint'] = version.version_fingerprint
        # R01: every subset passes the execution gate on its OWN version and the path set's
        # economic inputs, whatever any other subset did; dependencies are never acknowledged.
        try:
            problems, _, _ = execution_problems(version, acknowledge_unexecuted_covenants, False,
                                                economic_fp)
        except (ContractValidationError, InvalidAcknowledgementError) as exc:
            problems = [str(exc)]
        if problems:
            row['reason'] = _gate_reason('; '.join(problems))
            table.append(row)
            continue
        # The evaluation identity binds the complete version (terms AND dependency resolutions
        # and provenance), the economic inputs, the verified paths, all versions and settings.
        key = sha256(canonical_json(dict(
            version=version.version_fingerprint, terms=version.terms_fingerprint,
            economic=economic_fp, inputs=meta['input_fingerprint'],
            arrays=meta['path_set_fingerprint'], covenants=acknowledge_unexecuted_covenants,
            dependencies_acknowledged=False, engine=MODEL_VERSION,
            risk=RISK_METHODOLOGY_VERSION, paths=meta['methodology_version'])))
        row['evaluation_fingerprint'] = key
        if key not in cache:
            try:
                cache[key] = evaluate_contract_outcomes(
                    path_set, version, acknowledge_unexecuted_covenants=acknowledge_unexecuted_covenants,
                    acknowledge_dependencies=False)          # V6-D10: never acknowledged here
            except (UnsupportedContractError, InvalidAcknowledgementError) as exc:
                row['reason'] = _gate_reason('; '.join(getattr(exc, 'reasons', [str(exc)])))
                table.append(row)
                continue
        result = cache[key]
        _check_evaluation(result, version, economic_fp, meta)
        row['feasible'] = True
        row['outcome_set_fingerprint'] = result.set_fingerprint
        row['evaluation_scope'] = result.metadata['contract']['evaluation_scope']
        versions[_subset_key(subset)] = version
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
    full_version = versions[all_key]
    reproduces = True
    if alternative is not None:
        reasons = _alternative_problems(baseline, full_version, alternative,
                                        acknowledge_unexecuted_covenants, economic_fp)
        if reasons:
            raise AttributionError(reasons)
    else:
        reproduces = None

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
                  reproduces_alternative=reproduces,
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
    result['format'] = ATTRIBUTION_FORMAT
    result['basis'] = _basis(baseline, groups, outs, empty, all_key, full_version, alternative, meta,
                             economic_fp, acknowledge_unexecuted_covenants, s)
    result['fingerprint'] = attribution_fingerprint(result)
    return result


def _gate_reason(msg):
    if 'open dependencies' in msg:
        return ('opens an economic dependency that is not resolved for these economic inputs '
                '(V6-D10: infeasible for pure contractual attribution): ' + msg)
    return msg


def _check_evaluation(result, version, economic_fp, meta):
    """An evaluation (possibly reused from the cache) must be of exactly this version."""
    c = result.metadata['contract']
    got = (c['version_fingerprint'], c['terms_fingerprint'], result.metadata['economic_inputs_fingerprint'],
           result.metadata['path_set']['path_set_fingerprint'], c['acknowledgements']['dependencies'])
    want = (version.version_fingerprint, version.terms_fingerprint, economic_fp,
            meta['path_set_fingerprint'], False)
    if got != want:
        raise AttributionError(['internal consistency failure: an evaluation does not belong to the '
                                'contract version it was attributed to; refusing to continue'])


def _alternative_problems(baseline, full_version, alternative, ack_cov, economic_fp):
    """The full change set must reproduce the intended alternative: same contract, same
    terms, executable on its own, same evaluation scope and resolved-dependency basis."""
    p = []
    if alternative.contract_id != baseline.contract_id or full_version.contract_id != baseline.contract_id:
        p.append('the alternative belongs to a different contract id than the baseline; attribution '
                 'is only defined within one contract')
    if full_version.terms_fingerprint != alternative.terms_fingerprint:
        p.append('applying every change group to the baseline does not reproduce the alternative '
                 'contract terms (terms fingerprints differ)')
    try:
        problems, notes, deps = execution_problems(alternative, ack_cov, False, economic_fp)
    except (ContractValidationError, InvalidAcknowledgementError) as exc:
        problems, notes, deps = [str(exc)], [], []
    if problems:
        p.append('the alternative is not executable for these economic inputs without '
                 'acknowledgements: ' + '; '.join(problems))
    else:
        _, fnotes, fdeps = execution_problems(full_version, ack_cov, False, economic_fp)
        if evaluation_scope(notes, deps) != evaluation_scope(fnotes, fdeps):
            p.append('the alternative and the full change set differ in evaluation scope')
        ident = lambda v: sorted((r['kind'], r['method'], r.get('assumption') or '')
                                 for r in resolved_dependencies(v, economic_fp))
        if ident(alternative) != ident(full_version):
            p.append('the alternative and the full change set differ in resolved economic '
                     'dependencies (kind, method or documented assumption)')
    return p


def _basis(baseline, groups, outs, empty, all_key, full_version, alternative, meta, economic_fp,
           ack_cov, s):
    import dataclasses
    b0, b1 = outs[empty], outs[all_key]
    m0 = b0.metadata
    return dict(
        methodology_version=ATTRIBUTION_METHODOLOGY_VERSION,
        versions=dict(outcome_format=m0['format_version'], risk_methodology=m0['risk_methodology_version'],
                      engine_model=m0['engine_model_version'],
                      paths_methodology=meta['methodology_version']),
        path_set=dict(path_set_fingerprint=meta['path_set_fingerprint'],
                      input_fingerprint=meta['input_fingerprint'], seed=meta['seed'],
                      path_count=meta['path_count']),
        economic_inputs_fingerprint=economic_fp,
        acknowledgements=dict(unexecuted_covenants=ack_cov, dependencies=False),
        settings=attribution_settings(s),
        groups_fingerprint=sha256(canonical_json([
            dict(id=g.id, documentation=g.documentation,
                 changes=[dataclasses.asdict(c) for c in g.changes]) for g in groups])),
        baseline=dict(contract_id=baseline.contract_id, contract_version=baseline.version_number,
                      version_fingerprint=baseline.version_fingerprint,
                      terms_fingerprint=baseline.terms_fingerprint,
                      outcome_set_fingerprint=b0.set_fingerprint,
                      execution_identity_digest=execution_identity_digest(m0['contract']),
                      outcome_vector_fingerprint=outcome_vector_fingerprint(b0)),
        alternative=dict(contract_id=full_version.contract_id,
                         terms_fingerprint=full_version.terms_fingerprint,
                         evaluation_scope=b1.metadata['contract']['evaluation_scope'],
                         full_set_version_fingerprint=full_version.version_fingerprint,
                         supplied_alternative_version_fingerprint=(
                             alternative.version_fingerprint if alternative is not None else None),
                         full_set_outcome_set_fingerprint=b1.set_fingerprint,
                         execution_identity_digest=execution_identity_digest(b1.metadata['contract']),
                         outcome_vector_fingerprint=outcome_vector_fingerprint(b1)))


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
