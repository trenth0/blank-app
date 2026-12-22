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
import math
from fractions import Fraction
from itertools import combinations

from ...risk.outcomes import outcome_from_record
from .baseline import AascCreditError
from .evaluate import _Adapter, adapter_metadata
from .lender import DEFINED, npv

MAX_GROUPS = 6
EFFICIENCY_TOL = 1e-9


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
    from ...comparison.uncertainty import difference_stats, paired_frequency, paired_mean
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
        ret['delta_irr'] = difference_stats(d_irr, conf, thr, det, identical)
        ret['delta_irr_median'] = sorted(d_irr)[len(d_irr) // 2] if len(d_irr) % 2 else \
            (sorted(d_irr)[len(d_irr) // 2 - 1] + sorted(d_irr)[len(d_irr) // 2]) / 2
        ret['probability_alternative_irr_higher'] = sum(1 for x in d_irr if x > 0) / len(d_irr)
    else:
        ret['delta_irr'] = dict(value=None, reason='no path with a defined IRR on both sides')
    if s['discount_rate'] is not None and both_resolved:
        d = s['discount_rate']
        d_npv = [npv(rb[i]['flows'], d) - npv(ra[i]['flows'], d) for i in both_resolved]
        ret['delta_npv'] = dict(rate=d, **difference_stats(d_npv, conf, thr, det, identical))
    else:
        ret['delta_npv'] = dict(value=None, reason='no discount rate entered or no path resolved '
                                                    'on both sides')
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
        kind='identical_terms' if identical else 'financing_terms_differ',
        contract_relation=('same_contract' if ma['contract']['contract_id'] ==
                           mb['contract']['contract_id'] else 'different_contracts'),
        credit=metrics, credit_uncertainty=unc, returns=ret)


def _table(a, b):
    from ...comparison.paired import migration_table
    return migration_table(a, b)


def compare_structures(run, ledger, baseline, contract_a, contract_b, settings,
                       labels=('baseline', 'alternative'), acknowledge_unexecuted_covenants=False):
    """Evaluate two contracts on the identical approved AASC paths and compare them."""
    from .evaluate import evaluate
    a = evaluate(run, ledger, baseline, contract_a, settings, acknowledge_unexecuted_covenants)
    b = evaluate(run, ledger, baseline, contract_b, settings, acknowledge_unexecuted_covenants)
    return a, b, compare_records(a, b, labels)


def _shapley_weights(K):
    f = math.factorial
    return {s: Fraction(f(s) * f(K - s - 1), f(K)) for s in range(K)}


def attribute_structures(run, ledger, baseline, base_contract, groups, settings,
                         acknowledge_unexecuted_covenants=False):
    """Exact Shapley attribution of the change base_contract -> base_contract + all groups over
    the identical AASC paths (see module doc). Returns a JSON-able dict; status 'complete' or
    'partial (no complete decomposition)' with every infeasible coalition and its reason."""
    from ...comparison.attribution import AttributionError, _build, _conflicts, _validate_groups
    from .evaluate import evaluate
    groups = list(groups)
    reasons = _validate_groups(groups) + _conflicts(base_contract, groups)
    if reasons:
        raise AascCreditError(['attribution refused'] + reasons)
    K = len(groups)
    if K > MAX_GROUPS:
        raise AascCreditError(f'exact Shapley needs every coalition: at most {MAX_GROUPS} groups '
                              f'({2 ** MAX_GROUPS} evaluations), got {K}')
    subsets = [tuple(c) for r in range(K + 1) for c in combinations(range(K), r)]
    recs, infeasible = {}, {}
    for sub in subsets:
        try:
            version = _build(base_contract, groups, sub)
            rec = evaluate(run, ledger, baseline, version, settings,
                           acknowledge_unexecuted_covenants)
            if rec.results['status'] != 'complete':
                infeasible[sub] = rec.results.get('reason', rec.results['status'])
            else:
                recs[sub] = rec
        except (AascCreditError, AttributionError, ValueError) as exc:
            infeasible[sub] = str(exc)
    names = [g.id for g in groups]
    full, empty = tuple(range(K)), ()
    out = dict(
        scope='financing-structure attribution only: contract change groups on the identical '
              'AASC operating paths; no operating-risk, dependence or realised-path attribution '
              '(Tranche V)',
        groups=[dict(id=g.id, label=g.label, documentation=g.documentation) for g in groups],
        coalitions_evaluated=len(recs), coalitions_total=len(subsets),
        reference=dict(run_id=run.run_id, paths=run.n,
                       baseline_contract=base_contract.version_fingerprint),
        infeasible=[dict(coalition=[names[i] for i in sub], reason=r)
                    for sub, r in infeasible.items()])
    if infeasible:
        out['status'] = 'partial (no complete decomposition)'
        out['shapley'] = None
        if empty in recs and full in recs:
            out['total'] = _values(recs[empty], recs[full], settings)
        return out
    s = recs[empty].manifest['settings']
    n = run.n
    W = _shapley_weights(K)
    metrics = _path_values(recs, s)
    res = {}
    for metric, per_sub in metrics.items():
        if per_sub is None:
            res[metric] = dict(value=None, reason='not available (no discount rate entered or a '
                                                  'path is unresolved in some coalition)')
            continue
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
            total_change=total,
            contributions={names[k]: math.fsum(phi[k]) / n for k in range(K)},
            one_at_a_time={names[k]: math.fsum(per_sub[(k,)]) / n - math.fsum(per_sub[empty]) / n
                           for k in range(K)},
            efficiency_max_relative_error=worst,
            exact=True)
    out.update(status='complete', method='exact Shapley over all 2^K coalitions, path-level '
                                         'efficiency checked', shapley=res)
    return out


def _path_values(recs, s):
    out = {}
    for metric, key in (('lender_expected_loss', 'lender_claim_loss'),
                        ('borrower_expected_loss', 'claim_loss')):
        out[metric] = {sub: [p['outcome'][key] for p in r.paths] for sub, r in recs.items()}
    d = s['discount_rate']
    if d is not None and all(p['lender']['resolved'] for r in recs.values() for p in r.paths):
        out['lender_expected_npv'] = {sub: [npv(p['lender']['flows'], d) for p in r.paths]
                                      for sub, r in recs.items()}
    else:
        out['lender_expected_npv'] = None
    return out


def _values(a, b, settings):
    ga = a.results['credit']['unconditional']
    gb = b.results['credit']['unconditional']
    return dict(lender_expected_loss=gb['lender_expected_loss'] - ga['lender_expected_loss'],
                borrower_expected_loss=gb['borrower_expected_loss'] - ga['borrower_expected_loss'])
