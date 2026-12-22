"""Same-path term-sheet comparison and contract change-group attribution (AASC-08, 12-13).

Comparison. Two evaluation records are paired only if EVERYTHING except the financing terms is
identical: deal, complete baseline (fingerprint), source run (id, path digest, seed, marginals,
dependence, persistence), mapping version, mapped path-set fingerprint, every path's input
fingerprint in the same order, engine / risk / lender versions and settings (terminal treatment,
rates, risk settings). Both must be complete (no refused path). The paired estimators are the
UNCHANGED V0.6 functions (comparison.paired.paired_metrics, comparison.uncertainty.paired_mean /
paired_frequency / difference_stats) run on outcome adapters; lender-return differences are
paired per path (delta NPV on paths resolved on both sides; delta IRR on paths with a defined
IRR on both sides, with counts). Differences isolate the financing structure on identical
operating paths; they do NOT imply identical contractual outcomes path by path.

Attribution. Financing-structure attribution only: exact Shapley over at most six contract
change groups (the existing change machinery, comparison.attribution._build), every coalition
evaluated in full (gate, reconciliation, parity) on the SAME AASC paths, value function = the
path-level loss (or NPV at the entered rate) averaged over the same N paths. This needs no
correlated counterfactual of the operating side (the operating paths are held fixed), the
reference population is the run's paths, and efficiency (sum of contributions = total change)
is checked path by path. Attribution of operating-risk assumptions, dependence or realised path
outcomes is NOT provided (Tranche V).
"""
import importlib
import math
from fractions import Fraction
from itertools import combinations

from ...risk.outcomes import outcome_from_record
from .baseline import AascCreditError
from .evaluate import _Adapter, adapter_metadata
from .lender import DEFINED, npv

MAX_GROUPS = 6
EFFICIENCY_TOL = 1e-9
# explicit execution budget for exact attribution: 2^K coalitions x N paths engine path runs
# (each also parity-audited by default); raise it explicitly to run larger problems
DEFAULT_MAX_PATH_EVALUATIONS = 128_000


def _basis(rec):
    m = rec.manifest
    return dict(deal_id=m['deal_id'], baseline_fingerprint=m['baseline_fingerprint'],
                source_run=m['source_run'], mapping=m['mapping'], versions=m['versions'],
                settings=m['settings'],
                mapped_path_set_fingerprint=rec.validation['mapped_path_set_fingerprint'],
                paths=[(x['path_id'], x['run_path_index'], x['inputs_fingerprint'])
                       for x in rec.paths])


def authority(a, b):
    """Comparison authority policy (AASC-IV-R01): both records must be genuine
    EvaluationRecords (created by evaluate or by a validated restore). Two records produced by
    evaluate in this session give a LIVE comparison whose currency is checked with
    comparison_status; any restored record makes the comparison HISTORICAL (validated replay of
    recorded inputs, not current authority; reproduce both to obtain a current comparison)."""
    from .record import EvaluationRecord
    for side, r in (('baseline', a), ('alternative', b)):
        if not isinstance(r, EvaluationRecord):
            raise AascCreditError(f'the {side} is not an evaluation record created by evaluate() '
                                  'or restore_record(); unverified content is never compared')
    from .record import _is_issued
    if _is_issued(a) and _is_issued(b):
        return dict(status='live', text='both records produced by evaluate(); check currency '
                                         'with comparison_status')
    return dict(status='historical',
                text='at least one record was restored (or not issued by evaluate() in this '
                     'process): a validated historical comparison of recorded inputs, not current; '
                     'reproduce both records for a current comparison')


def pairing_problems(a, b):
    ma, mb = a.manifest, b.manifest
    p = []
    for k in ('deal_id', 'baseline_fingerprint', 'source_run', 'mapping', 'versions', 'settings'):
        if ma[k] != mb[k]:
            p.append(f'{k} differs: the two evaluations are not on the same basis')
    va, vb = a.validation, b.validation
    if va['mapped_path_set_fingerprint'] != vb['mapped_path_set_fingerprint']:
        p.append('mapped path-set fingerprints differ (different operating paths)')
    pa, pb = a.paths, b.paths
    if [(x['path_id'], x['run_path_index'], x['inputs_fingerprint']) for x in pa] != \
            [(x['path_id'], x['run_path_index'], x['inputs_fingerprint']) for x in pb]:
        p.append('path ids, order or per-path mapped inputs differ')
    for side, r in (('baseline', a), ('alternative', b)):
        if r.results['status'] != 'complete':
            p.append(f'{side} evaluation is not complete ({r.results["status"]}); no comparison')
    return p


def _adapter(rec):
    m = rec.manifest
    outs = [outcome_from_record(p['outcome']) for p in rec.paths]
    return _Adapter(outs, adapter_metadata(m, not m['mapping']['stochastic']))


def compare_records(a, b, labels=('baseline', 'alternative')):
    """Paired same-path comparison of two evaluation records (b relative to a)."""
    from ...comparison.paired import paired_metrics
    from ...comparison.uncertainty import paired_frequency, paired_mean
    auth = authority(a, b)
    probs = pairing_problems(a, b)
    if probs:
        raise AascCreditError(probs)
    ma, mb = a.manifest, b.manifest
    s = ma['settings']
    conf, thr = s['risk']['confidence'], s['risk']['rare_event_threshold']
    det = not ma['mapping']['stochastic']
    identical = ma['contract']['terms_fingerprint'] == mb['contract']['terms_fingerprint']
    A, B = _adapter(a), _adapter(b)
    metrics, va, vb, ga, gb = paired_metrics(A, B)
    unc = {}
    for lvl in ('borrower', 'lender'):
        unc[lvl] = dict(expected_loss=paired_mean(va[f'{lvl}_loss'], vb[f'{lvl}_loss'], conf, thr,
                                                  det, identical),
                        expected_principal_loss=paired_mean(va[f'{lvl}_ploss'],
                                                            vb[f'{lvl}_ploss'], conf, thr, det,
                                                            identical))
    unc['borrower_default'] = paired_frequency(_table(va['default'], vb['default']), conf, thr,
                                               det, identical)
    ra = [p['lender'] for p in a.paths]
    rb = [p['lender'] for p in b.paths]
    both_resolved = [i for i in range(len(ra)) if ra[i]['resolved'] and rb[i]['resolved']]
    both_irr = [i for i in both_resolved if ra[i]['irr']['status'] in DEFINED and
                rb[i]['irr']['status'] in DEFINED]
    ret = dict(paths=len(ra), resolved_on_both=len(both_resolved),
               irr_defined_on_both=len(both_irr),
               terminal_treatment=s['terminal_claims'])
    if both_irr:
        d_irr = [rb[i]['irr']['irr'] - ra[i]['irr']['irr'] for i in both_irr]
        ret['delta_irr'] = _guarded_stats(d_irr, conf, thr, det, identical, 'IRR differences')
        if ret['delta_irr'].get('value', True) is not None:
            ret['delta_irr_median'] = sorted(d_irr)[len(d_irr) // 2] if len(d_irr) % 2 else \
                (sorted(d_irr)[len(d_irr) // 2 - 1] + sorted(d_irr)[len(d_irr) // 2]) / 2
        sides = dict(higher=0, equal=0, lower=0)
        for i in both_irr:
            sides[_irr_order(ra[i], rb[i])] += 1
        ret['alternative_irr_order_counts'] = sides
        ret['probability_alternative_irr_higher'] = sides['higher'] / len(both_irr)
        ret['irr_order_policy'] = ('equal when the alternative path IRR is AT the baseline path '
                                   'IRR under the boundary policy (lender.BOUNDARY_POLICY); '
                                   'higher / lower otherwise; denominator irr_defined_on_both')
    else:
        ret['delta_irr'] = dict(value=None, reason='no path with a defined IRR on both sides')
    if s['discount_rate'] is not None and both_resolved:
        d = s['discount_rate']
        d_npv, failed = [], 0
        for i in both_resolved:
            try:
                x = npv(rb[i]['flows'], d) - npv(ra[i]['flows'], d)
            except ValueError:
                failed += 1
                continue
            d_npv.append(x)
        if failed:
            ret['delta_npv'] = dict(value=None, rate=d,
                                    reason=f'numerical_failure: {failed} of {len(both_resolved)} '
                                           'path NPVs not representable at this rate')
        else:
            ret['delta_npv'] = dict(rate=d, **_guarded_stats(d_npv, conf, thr, det, identical,
                                                             'NPV differences'))
    else:
        ret['delta_npv'] = dict(value=None, reason='no discount rate entered or no path resolved '
                                                    'on both sides')
    for k in ('delta_irr', 'delta_npv'):
        ret[k]['denominator'] = len(both_irr) if k == 'delta_irr' else len(both_resolved)
        ret[k]['conditional'] = ret[k]['denominator'] < len(ra)
    return dict(
        label='Paired same-path comparison: model-implied, synthetic. Differences isolate the '
              'financing structure on identical operating paths; they do not imply identical '
              'contractual outcomes path by path.',
        labels=list(labels),
        basis=dict(run_id=ma['source_run']['run_id'], baseline_fingerprint=ma['baseline_fingerprint'],
                   mapped_path_set_fingerprint=a.validation['mapped_path_set_fingerprint'],
                   paths=len(ra), deterministic_sample=det),
        contracts=[dict(label=l, contract_id=m['contract']['contract_id'],
                        version=m['contract']['contract_version'],
                        terms_fingerprint=m['contract']['terms_fingerprint'],
                        evaluation_scope=m['contract']['evaluation_scope'],
                        evaluation_id=r.evaluation_id)
                   for l, m, r in ((labels[0], ma, a), (labels[1], mb, b))],
        authority=auth,
        evaluation_ids=[a.evaluation_id, b.evaluation_id],
        kind='identical_terms' if identical else 'financing_terms_differ',
        contract_relation=('same_contract' if ma['contract']['contract_id'] ==
                           mb['contract']['contract_id'] else 'different_contracts'),
        credit=metrics, credit_uncertainty=unc, returns=ret)


def comparison_status(comparison, a, b, run, ledger, baseline, contract_a, contract_b,
                      settings=None):
    """'current' only if the comparison was built from exactly these two records, it is a live
    comparison, and BOTH records are current for the supplied run, ledger, baseline, contracts
    and displayed settings; otherwise 'historical' with every reason."""
    reasons = []
    if comparison.get('evaluation_ids') != [a.evaluation_id, b.evaluation_id]:
        reasons.append('the comparison was not built from these two records')
    if comparison.get('authority', {}).get('status') != 'live':
        reasons.append('historical comparison (at least one restored record)')
    for side, r, c in (('baseline', a, contract_a), ('alternative', b, contract_b)):
        st = r.status(run, ledger, baseline, c, settings)
        reasons += [f'{side}: {x}' for x in st['reasons']]
    return dict(status='historical' if reasons else 'current', reasons=reasons)


def _guarded_stats(diffs, conf, thr, det, identical, what):
    """V0.6 difference_stats unchanged, applied only inside the numerical envelope: every
    difference finite and at most 1e150 in magnitude (so no square or sum can overflow);
    otherwise, or on any arithmetic failure, the statistic is unavailable with the reason."""
    from ...comparison.uncertainty import difference_stats
    from .lender import SAFE_DIRECT
    bad = sum(1 for x in diffs if not math.isfinite(x) or abs(x) > SAFE_DIRECT)
    if bad:
        return dict(value=None, reason=f'numerical_failure: {bad} of {len(diffs)} {what} are not '
                                       'finite or exceed the 1e150 summary envelope')
    try:
        out = difference_stats(diffs, conf, thr, det, identical)
    except (OverflowError, ValueError, ZeroDivisionError) as exc:
        return dict(value=None, reason=f'numerical_failure: {what} summary not representable '
                                       f'({exc})')
    return out


def _irr_order(la, lb):
    """'higher' / 'equal' / 'lower' of the alternative path IRR versus the baseline path IRR."""
    from .lender import threshold_side
    a_cl = la['irr']['status'] == 'complete_loss'
    b_cl = lb['irr']['status'] == 'complete_loss'
    if a_cl or b_cl:
        return 'equal' if a_cl and b_cl else ('lower' if b_cl else 'higher')
    side = threshold_side(lb['flows'], lb['irr'], la['irr']['irr'])
    return dict(above='higher', at='equal', below='lower')[side]


def _table(a, b):
    from ...comparison.paired import migration_table
    return migration_table(a, b)


def compare_structures(run, ledger, baseline, contract_a, contract_b, settings,
                       labels=('baseline', 'alternative'), acknowledge_unexecuted_covenants=False):
    """Evaluate two contracts on the identical approved AASC paths and compare them."""
    E = importlib.import_module(__package__ + '.evaluate')
    a = E.evaluate(run, ledger, baseline, contract_a, settings, acknowledge_unexecuted_covenants)
    b = E.evaluate(run, ledger, baseline, contract_b, settings, acknowledge_unexecuted_covenants)
    return a, b, compare_records(a, b, labels)


def _shapley_weights(K):
    f = math.factorial
    return {s: Fraction(f(s) * f(K - s - 1), f(K)) for s in range(K)}


def attribute_structures(run, ledger, baseline, base_contract, groups, settings,
                         acknowledge_unexecuted_covenants=False,
                         max_path_evaluations=DEFAULT_MAX_PATH_EVALUATIONS):
    """Exact Shapley attribution of the change base_contract -> base_contract + all groups over
    the identical AASC paths (see module doc). Returns a JSON-able dict; status 'complete' or
    'partial (no complete decomposition)' with every infeasible coalition and its reason.

    Resources (AASC-IV-R06): the 2^K x N path-evaluation budget is checked BEFORE any evaluation
    (raise max_path_evaluations explicitly for larger problems); each coalition's full record is
    released after its per-path value vectors and identities are extracted, so at most one full
    record is alive at a time; every coalition must share the bound basis of the first one."""
    from ...comparison.attribution import AttributionError, _build, _conflicts, _validate_groups
    E = importlib.import_module(__package__ + '.evaluate')
    groups = list(groups)
    reasons = _validate_groups(groups) + _conflicts(base_contract, groups)
    if reasons:
        raise AascCreditError(['attribution refused'] + reasons)
    K = len(groups)
    if K > MAX_GROUPS:
        raise AascCreditError(f'exact Shapley needs every coalition: at most {MAX_GROUPS} groups '
                              f'({2 ** MAX_GROUPS} evaluations), got {K}')
    if type(max_path_evaluations) is not int or max_path_evaluations < 1:
        raise AascCreditError('max_path_evaluations must be a whole number >= 1')
    need = 2 ** K * run.n
    if need > max_path_evaluations:
        raise AascCreditError(
            f'attribution budget exceeded: {2 ** K} coalitions x {run.n} paths = {need} path '
            f'evaluations (each parity-audited by default) > max_path_evaluations '
            f'{max_path_evaluations}; reduce the groups or raise the budget explicitly')
    subsets = [tuple(c) for r in range(K + 1) for c in combinations(range(K), r)]
    vecs, idents, infeasible, basis = {}, [], {}, None
    names = [g.id for g in groups]
    for sub in subsets:
        try:
            version = _build(base_contract, groups, sub)
            rec = E.evaluate(run, ledger, baseline, version, settings,
                             acknowledge_unexecuted_covenants)
        except (AascCreditError, AttributionError, ValueError) as exc:
            infeasible[sub] = str(exc)
            continue
        b = _basis(rec)
        if basis is None:
            basis = b
        elif b != basis:
            raise AascCreditError(f'coalition {[names[i] for i in sub]} is not on the bound '
                                  'basis of the first coalition (baseline, run, mapping, '
                                  'settings or paths differ)')
        idents.append(dict(coalition=[names[i] for i in sub], evaluation_id=rec.evaluation_id,
                           contract_version_fingerprint=rec.manifest['contract'][
                               'version_fingerprint'],
                           parity=rec.validation['same_path_parity'],
                           status=rec.results['status']))
        if rec.results['status'] != 'complete':
            infeasible[sub] = rec.results.get('reason', rec.results['status'])
        else:
            vecs[sub] = _vectors(rec)
        del rec                                   # release the full record (R06)
    full, empty = tuple(range(K)), ()
    out = dict(
        scope='financing-structure attribution only: contract change groups on the identical '
              'AASC operating paths; no operating-risk, dependence or realised-path attribution '
              '(Tranche V)',
        groups=[dict(id=g.id, label=g.label, documentation=g.documentation) for g in groups],
        coalitions_evaluated=len(vecs), coalitions_total=len(subsets),
        coalitions=idents,
        budget=dict(path_evaluations=need, max_path_evaluations=max_path_evaluations),
        reference=dict(run_id=run.run_id, paths=run.n,
                       baseline_contract=base_contract.version_fingerprint,
                       basis_baseline_fingerprint=basis['baseline_fingerprint'] if basis else None,
                       mapped_path_set_fingerprint=(basis['mapped_path_set_fingerprint']
                                                    if basis else None)),
        infeasible=[dict(coalition=[names[i] for i in sub], reason=r)
                    for sub, r in infeasible.items()])
    if infeasible:
        out['status'] = 'partial (no complete decomposition)'
        out['shapley'] = None
        if empty in vecs and full in vecs:
            n = run.n
            out['total'] = {m: math.fsum(vecs[full][m]) / n - math.fsum(vecs[empty][m]) / n
                            for m in ('lender_expected_loss', 'borrower_expected_loss')}
        return out
    n = run.n
    W = _shapley_weights(K)
    res = {}
    for metric in ('lender_expected_loss', 'borrower_expected_loss', 'lender_expected_npv'):
        if any(vecs[sub][metric] is None for sub in subsets):
            res[metric] = dict(value=None, reason='not available (no discount rate entered, or a '
                                                  'path is unresolved or not representable in '
                                                  'some coalition)')
            continue
        per_sub = {sub: vecs[sub][metric] for sub in subsets}
        phi = [[0.0] * n for _ in range(K)]
        for k in range(K):
            for sub in subsets:
                if k in sub:
                    continue
                w = float(W[len(sub)])
                with_k = tuple(sorted(sub + (k,)))
                for i in range(n):
                    phi[k][i] += w * (per_sub[with_k][i] - per_sub[sub][i])
        worst = 0.0
        for i in range(n):
            tot = per_sub[full][i] - per_sub[empty][i]
            got = math.fsum(phi[k][i] for k in range(K))
            worst = max(worst, abs(got - tot) / max(1.0, abs(tot)))
        if worst > EFFICIENCY_TOL:
            raise AascCreditError(f'{metric}: Shapley efficiency fails (relative error {worst})')
        total = math.fsum(per_sub[full]) / n - math.fsum(per_sub[empty]) / n
        res[metric] = dict(
            reference_value=math.fsum(per_sub[empty]) / n,
            target_value=math.fsum(per_sub[full]) / n,
            total_change=total,
            contributions={names[k]: math.fsum(phi[k]) / n for k in range(K)},
            one_at_a_time={names[k]: math.fsum(per_sub[(k,)]) / n - math.fsum(per_sub[empty]) / n
                           for k in range(K)},
            efficiency_max_relative_error=worst, efficiency_paths_checked=n,
            exact=True)
    out.update(status='complete', method='exact Shapley over all 2^K coalitions, path-level '
                                         'efficiency checked on every path', shapley=res)
    return out


def _vectors(rec):
    paths = rec.paths
    s = rec.manifest['settings']
    out = dict(lender_expected_loss=[p['outcome']['lender_claim_loss'] for p in paths],
               borrower_expected_loss=[p['outcome']['claim_loss'] for p in paths],
               lender_expected_npv=None)
    d = s['discount_rate']
    if d is not None and all(p['lender']['resolved'] for p in paths):
        try:
            out['lender_expected_npv'] = [npv(p['lender']['flows'], d) for p in paths]
        except ValueError:
            out['lender_expected_npv'] = None
    return out
