"""V065-COMPARISON-1 (tranche III, T6b): dated paired comparison and incremental attribution.

Paired comparison (TD25). A baseline and alternatives are compared path by path only when
every side is a DatedOutcomeSet with the SAME verified annual and subannual path sets,
path ids and order, per-path feed fingerprints (identical economic inputs path by path),
time grid and horizon, engine, phase map, execution conventions, outcome methodology,
recovery and discount settings, tax settings, refinancing market and deterministic flag.
Anything else is refused: annual vs dated (cross-resolution), different grids or path sets,
different recovery settings. A combined economic and contractual change cannot be paired
here (economic inputs must be identical; refused with that label). Every side must be a
complete population; with undetermined recoveries only default migration and ΔPD are
reported (loss deltas null with a reason).

The approved V0.6 estimators are applied unchanged (credit_engine.comparison: paired
metrics, migration, path-level and portfolio decompositions, paired SEs, paired Newcombe
intervals, incremental loss distribution, shared-index paired bootstrap) to the V0.5
adapters of each side; dated timing migration (default DATE shift for common defaults) and
lender exposure and loss-positive migration are added.

Attribution. Change groups are applied to the baseline contract with the existing change
machinery; each subset is re-bound to the same timing terms, re-prepared as a DatedContract
(full executability gate, no dependency acknowledgement, economic inputs never changed) and
executed in full on the same batch. A subset that cannot be built, prepared or completely
evaluated (refused paths or undetermined recoveries) is INFEASIBLE and reported; exact
Shapley needs every subset feasible and K <= 6, otherwise only one-at-a-time effects, the
total and the residual are reported (never presented as a complete decomposition). Shapley
contributions must sum to the total incremental EL path by path. Nothing is cached across
subsets except the verified financing-independent path feeds.
"""
import itertools
import math

from ..comparison.paired import (LEVELS, migration_table,
                                 path_level_decomposition, portfolio_shapley, paired_metrics,
                                 vectors)
from ..comparison.uncertainty import (difference_stats, incremental_distribution, paired_bootstrap,
                                      paired_frequency, paired_mean, validate_comparison_settings)
from ..contracts.changes import ContractChangeError
from ..contracts.schema import ContractValidationError
from ..comparison.attribution import MAX_SHAPLEY_GROUPS, _build, _conflicts, _validate_groups
from ..economics import path_set_economic_fingerprint
from ..risk.aggregate import undefined, value
from .contract_time import ContractTiming
from .errors import IdentityMismatchError, TimingRefusal
from .identity import fingerprint
from .ledger import DatedContract
from .outcomes import validate_recovery_settings
from .risk import DatedOutcomeSet

COMPARISON_VERSION = 'V065-COMPARISON-1'
SAME_KEYS = ('parent_path_set', 'subannual_path_set', 'time_grid', 'closing', 'horizon_end',
             'engine', 'phase_map', 'execution_conventions', 'outcome_methodology',
             'recovery_settings', 'tax_settings', 'market', 'feed_kind')


class DatedComparisonRefused(ValueError):
    def __init__(self, reasons, basis=None):
        self.reasons = list(reasons)
        self.basis = basis                  # identities/settings of the refused request, if known
        super().__init__('dated comparison refused:\n  - ' + '\n  - '.join(self.reasons))


def comparison_problems(a, b):
    """TD25 basis checks; returns a list of reasons (empty = comparable)."""
    if not isinstance(a, DatedOutcomeSet) or not isinstance(b, DatedOutcomeSet):
        return ['cross-resolution comparison refused: both sides must be dated outcome sets on '
                'the same grid (use the resolution reconciliation report for annual vs dated)']
    p = []
    for side, x in (('baseline', a), ('alternative', b)):
        try:
            x.verify()
        except (IdentityMismatchError, AssertionError) as e:
            p.append(f'{side} outcome set failed verification: {e}')
    if p:
        return p
    if dict(a.population) != dict(b.population):
        p.append('different path populations (a verified batch and a custom reference '
                 'population, or different batches, are never comparable)')
    for k in SAME_KEYS:
        if a.shared_basis.get(k) != b.shared_basis.get(k):
            p.append(f'different {k}: paired comparison needs an identical {k}')
    if a.path_ids != b.path_ids:
        p.append('different path ids or order')
    elif [dict(o.binding).get('feed') for o in a.outcomes] != \
            [dict(o.binding).get('feed') for o in b.outcomes]:
        p.append('economic inputs differ path by path (feed fingerprints): a combined economic '
                 'and contractual change is not a paired contractual comparison')
    if a.deterministic_sample != b.deterministic_sample or a.seed != b.seed:
        p.append('different estimator basis (deterministic flag or seed)')
    for side, s in (('baseline', a), ('alternative', b)):
        if s.counts()['refused']:
            p.append(f'{side} has refused paths: no complete-population comparison')
    return p


def _timing_migration(a, b):
    earlier = same = later = 0
    shifts = []
    for x, y in zip(a.outcomes, b.outcomes):
        if x.defaulted and y.defaulted:
            dd = (y.default_date - x.default_date).days
            shifts.append(dd)
            earlier += dd < 0
            same += dd == 0
            later += dd > 0
    shifts.sort()
    return dict(common_defaults=len(shifts), earlier=earlier, same_date=same, later=later,
                default_date_shift_days=(value(dict(min=shifts[0], median=shifts[len(shifts) // 2],
                                                    max=shifts[-1])) if shifts else
                                         undefined('no_common_defaults')))


def compare_dated(baseline, alternatives, labels=None, settings=None):
    """V065-COMPARISON-1 document (JSON-able)."""
    s = validate_comparison_settings(settings)
    alternatives = list(alternatives)
    if not alternatives:
        raise DatedComparisonRefused(['at least one alternative outcome set is required'])
    labels = list(labels) if labels is not None else \
        [f'alternative_{i + 1}' for i in range(len(alternatives))]
    if len(labels) != len(alternatives):
        raise DatedComparisonRefused([f'{len(labels)} labels for {len(alternatives)} '
                                      'alternatives: labels must match one to one'])
    if any(not isinstance(x, str) or not x.strip() for x in labels) or \
            len(set(labels)) != len(labels):
        raise DatedComparisonRefused(['alternative labels must be unique non-empty strings'])
    problems = []
    for lab, alt in zip(labels, alternatives):
        problems += [f'{lab}: {x}' for x in comparison_problems(baseline, alt)]
    if problems:
        raise DatedComparisonRefused(problems)
    conf, thr, bonf = s['confidence'], s['rare_event_threshold'], s['bonferroni']
    det = baseline.deterministic_sample
    k = len(alternatives)
    complete = baseline.counts()['default_recovery_undetermined'] == 0 and all(
        x.counts()['default_recovery_undetermined'] == 0 for x in alternatives)
    entries, vecs_b = [], []
    a_ad = baseline.adapter() if complete else None
    for lab, alt in zip(labels, alternatives):
        identical = alt.fingerprint == baseline.fingerprint
        entry = dict(label=lab, identical=identical,
                     contract=dict(dated_contract=alt.contract.fingerprint,
                                   version=alt.shared_basis['base_contract_version']),
                     scope=dict(kind=alt.scope[0], limitations=list(alt.scope[1])),
                     timing_migration=_timing_migration(baseline, alt))
        da = [o.defaulted for o in baseline.outcomes]
        db = [o.defaulted for o in alt.outcomes]
        t = migration_table(da, db)
        entry['borrower_default_migration'] = paired_frequency(t, conf, thr, det, identical, k, bonf)
        if not complete:
            entry['losses'] = undefined('recovery_undetermined_on_a_side')
            entries.append(entry)
            continue
        b_ad = alt.adapter()
        metrics, va, vb, ga, gb = paired_metrics(a_ad, b_ad)
        vecs_b.append(vb)
        unc = {}
        for lvl in LEVELS:
            unc[f'{lvl}_expected_loss'] = paired_mean(va[f'{lvl}_loss'], vb[f'{lvl}_loss'], conf,
                                                      thr, det, identical, k, bonf)
            unc[f'{lvl}_expected_principal_loss'] = paired_mean(
                va[f'{lvl}_ploss'], vb[f'{lvl}_ploss'], conf, thr, det, identical, k, bonf)
        unc['lender_exposed_at_default'] = paired_frequency(
            metrics['lender']['exposed_at_default_frequency']['migration'], conf, thr, det,
            identical, k, bonf)
        unc['lender_loss_positive'] = paired_frequency(
            metrics['lender']['loss_positive_frequency']['migration'], conf, thr, det, identical,
            k, bonf)
        entry.update(
            losses=value(dict(metrics=metrics, migration=metrics['borrower_migration'],
                              decomposition={lvl: dict(
                                  path_level=path_level_decomposition(va, vb, lvl),
                                  portfolio_shapley=portfolio_shapley(ga, gb, lvl))
                                  for lvl in LEVELS},
                              uncertainty=unc,
                              incremental_loss_distribution={lvl: incremental_distribution(
                                  va[f'{lvl}_loss'], vb[f'{lvl}_loss'], conf, thr, det,
                                  identical) for lvl in LEVELS},
                              bucket_note='year indices are fiscal-year buckets of the dated '
                                          'default date')))
        entries.append(entry)
    boot = undefined('deterministic_sample' if det else 'recovery_undetermined_on_a_side')
    if complete and not det:
        seed = s['bootstrap_seed'] if s['bootstrap_seed'] is not None else baseline.seed
        b = paired_bootstrap(vectors(a_ad), vecs_b, seed, s, labels,
                             identical=[e['identical'] for e in entries])
        b.pop('marginal_resample_means', None)
        boot = value(b)
    doc = dict(methodology=COMPARISON_VERSION, settings={k: v for k, v in s.items()},
               baseline=dict(outcome_set=baseline.fingerprint, label=baseline.label,
                             dated_contract=baseline.contract.fingerprint,
                             scope=dict(kind=baseline.scope[0])),
               basis={k: baseline.shared_basis.get(k) for k in SAME_KEYS},
               path_count=len(baseline.outcomes), deterministic_sample=det,
               alternatives=entries, bootstrap=boot,
               notes=['Paired on identical verified paths (common random numbers). Intervals '
                      'are sampling uncertainty given the assumptions; not calibrated.'])
    doc['fingerprint'] = fingerprint(doc)
    return doc


# ------------------------------------------------------------------ attribution
def _alternative_problems(alternative, full_set, full_vec):
    """The supplied alternative must BE the full change set's evaluation: same verified
    comparison basis, same dated contract (terms, timing, scope, dependency resolution,
    conventions), same population, full-length vectors - and only then equal numbers."""
    p = [f'alternative: {x}' for x in comparison_problems(full_set, alternative)]
    if p:
        return p
    if alternative.contract.fingerprint != full_set.contract.fingerprint:
        p.append('the alternative was produced by a different dated contract (terms, timing, '
                 'scope, dependency resolution or conventions differ) than the full change set')
    if alternative.fingerprint != full_set.fingerprint:
        p.append('the alternative outcome set is not identical to the full change set '
                 'evaluation (outcome-set fingerprints differ)')
    alt_v = _loss_vectors(alternative)
    if any(len(alt_v[lvl]) != len(full_vec[lvl]) for lvl in LEVELS) or \
            alternative.path_ids != full_set.path_ids:
        p.append('the alternative loss vectors are not the full length of the path population')
    elif any(abs(x - y) > 1e-9 * max(1.0, abs(x)) for lvl in LEVELS
             for x, y in zip(alt_v[lvl], full_vec[lvl])):
        p.append('the alternative loss vectors differ numerically from the full change set')
    return p


def rebind_timing(timing, version):
    """The baseline timing terms bound to another version of the same contract (the dated
    terms are unchanged; the timing gate re-checks adequacy)."""
    doc = timing.document()
    doc['base_version_fingerprint'] = version.version_fingerprint
    doc['contract_id'] = version.contract_id
    return ContractTiming(doc, version)


def _loss_vectors(os_):
    ad = os_.adapter()
    return dict(lender=[o.lender_claim_loss for o in ad.outcomes],
                borrower=[o.claim_loss for o in ad.outcomes])


def attribute_dated(baseline_version, timing, groups, batch, recovery_settings, conventions,
                    alternative=None, settings=None, workers=1, max_evaluations=64):
    """Dated attribution of the change from `baseline_version` to the version with every
    group applied. Returns a JSON-able document."""
    from .batch import evaluate_contract
    s = validate_comparison_settings(settings)
    groups = list(groups)
    # V0.6 eligibility guards, reused unchanged (V6-D1, PR10 R04): documented grouping,
    # origination-only changes, replace_structure alone, and disjoint write targets
    # (typed parent/child overlaps) - overlapping groups are order-dependent and are refused
    reasons = _validate_groups(groups)
    if type(max_evaluations) is not int or max_evaluations < 2:
        reasons.append('max_evaluations must be an integer >= 2')
    if reasons:
        raise DatedComparisonRefused(reasons)
    reasons = _conflicts(baseline_version, groups)
    if reasons:
        raise DatedComparisonRefused(reasons)
    rs = validate_recovery_settings(recovery_settings)         # unconditional (TIII-R02)
    batch.verify()
    K = len(groups)
    ids = [g.id for g in groups]
    # never enumerate 2^K subsets above the supported limit
    if K <= MAX_SHAPLEY_GROUPS:
        wanted = [c for r in range(K + 1) for c in itertools.combinations(range(K), r)]
    else:
        wanted = [(), tuple(range(K))] + [(i,) for i in range(K)]
    econ_fp = path_set_economic_fingerprint(batch.parent)
    basis = dict(
        methodology=COMPARISON_VERSION + ' attribution',
        groups_fingerprint=fingerprint([dict(id=g.id, documentation=g.documentation,
                                             changes=[repr(c) for c in g.changes])
                                        for g in groups]),
        baseline_version=baseline_version.version_fingerprint,
        baseline_terms=baseline_version.terms_fingerprint,
        timing=fingerprint(timing.document()),
        path_batch=list(batch.key), economic_inputs=econ_fp,
        recovery_settings=rs['fingerprint'], conventions=fingerprint(conventions),
        settings=fingerprint({k: v for k, v in s.items()}),
        max_evaluations=max_evaluations, evaluations=len(wanted), groups=ids,
        supplied_alternative=None if alternative is None else alternative.fingerprint
        if isinstance(alternative, DatedOutcomeSet) else 'not an outcome set')
    if len(wanted) > max_evaluations:
        raise DatedComparisonRefused([f'{len(wanted)} contract evaluations would be needed '
                                      f'(> max_evaluations = {max_evaluations}); reduce or '
                                      'group changes'], basis)
    if alternative is not None and not isinstance(alternative, DatedOutcomeSet):
        raise DatedComparisonRefused(['the supplied alternative must be a DatedOutcomeSet'],
                                     basis)
    rows, vec, sets = [], {}, {}
    for sub in wanted:
        row = dict(groups=[ids[i] for i in sub], feasible=False, reason=None)
        try:
            v = _build(baseline_version, groups, sub)
            dc = DatedContract(v, rebind_timing(timing, v), batch.grid, conventions,
                               economic_inputs_fingerprint=econ_fp)
        except (ContractChangeError, ContractValidationError, TimingRefusal, ValueError) as e:
            row['reason'] = f'not executable: {str(e)[:500]}'
            rows.append(row)
            continue
        os_ = evaluate_contract(dc, batch, rs, workers=workers)
        c = os_.counts()
        if c['refused'] or c['default_recovery_undetermined']:
            row['reason'] = (f'incomplete evaluation: {c["refused"]} refused paths, '
                             f'{c["default_recovery_undetermined"]} undetermined recoveries')
            rows.append(row)
            continue
        row.update(feasible=True, outcome_set=os_.fingerprint, dated_contract=dc.fingerprint)
        rows.append(row)
        vec[sub] = _loss_vectors(os_)
        sets[sub] = os_
    full, empty = tuple(range(K)), ()
    conf, thr = s['confidence'], s['rare_event_threshold']
    det = batch.deterministic_sample
    doc = dict(methodology=COMPARISON_VERSION + ' attribution', basis=basis, groups=[
        dict(id=g.id, label=g.label, documentation=g.documentation, changes=len(g.changes))
        for g in groups], evaluations=len(wanted), feasibility=rows,
        notes=['Every subset is a separately executed dated contract on the same verified '
               'paths; infeasible subsets are reported, never skipped or substituted.',
               'A small pairwise interaction does not prove independence; higher-order '
               'interactions may exist.'])
    if empty not in vec or full not in vec:
        doc['status'] = 'refused'
        doc['reason'] = 'baseline or full alternative not completely evaluable'
        return doc
    if alternative is not None:
        probs = _alternative_problems(alternative, sets[full], vec[full])
        doc['reproduces_alternative'] = not probs
        if probs:
            raise DatedComparisonRefused(
                ['the full change set does not reproduce the supplied alternative'] + probs,
                basis)
    n = len(vec[empty]['lender'])
    shapley_ok = K <= MAX_SHAPLEY_GROUPS and all(c in vec for c in wanted)
    for lvl in LEVELS:
        base = vec[empty][lvl]

        def diff(x, y, lvl=lvl):
            return [b - a for a, b in zip(vec[x][lvl], vec[y][lvl])]
        total = diff(empty, full)
        L = dict(total=difference_stats(total, conf, thr, det))
        oat = {}
        for i in range(K):
            if (i,) in vec:
                oat[ids[i]] = difference_stats(diff(empty, (i,)), conf, thr, det)
            else:
                oat[ids[i]] = undefined('subset_infeasible')
        L['one_at_a_time'] = oat
        if all('estimate' in x for x in oat.values()):
            resid = [t - sum(diff(empty, (i,))[p] for i in range(K)) for p, t in enumerate(total)]
            L['interaction_residual'] = difference_stats(resid, conf, thr, det)
        else:
            L['interaction_residual'] = undefined('one_at_a_time_incomplete')
        pw = {}
        for i, j in itertools.combinations(range(K), 2):
            if all(x in vec for x in ((i,), (j,), (i, j))):
                d = [vec[(i, j)][lvl][p] - vec[(i,)][lvl][p] - vec[(j,)][lvl][p] + base[p]
                     for p in range(n)]
                pw[f'{ids[i]}|{ids[j]}'] = difference_stats(d, conf, thr, det)
        L['pairwise_interactions'] = pw
        if shapley_ok:
            comps = {}
            per_path_sum = [0.0] * n
            for i in range(K):
                phi = [0.0] * n
                others = [x for x in range(K) if x != i]
                for r in range(K):
                    w = math.factorial(r) * math.factorial(K - r - 1) / math.factorial(K)
                    for S in itertools.combinations(others, r):
                        with_i = tuple(sorted(S + (i,)))
                        for p in range(n):
                            phi[p] += w * (vec[with_i][lvl][p] - vec[S][lvl][p])
                comps[ids[i]] = difference_stats(phi, conf, thr, det)
                per_path_sum = [a + b for a, b in zip(per_path_sum, phi)]
            if any(abs(a - b) > 1e-9 * max(1.0, abs(b)) for a, b in zip(per_path_sum, total)):
                raise AssertionError('Shapley contributions do not sum to the total path by path')
            L['shapley'] = value(dict(components=comps, efficiency_checked=True,
                                      method='exact Shapley over all 2^K subsets'))
        else:
            reasons = [r['reason'] for r in rows if not r['feasible']]
            L['shapley'] = undefined('incomplete: ' + ('; '.join(reasons) if reasons else
                                                       f'{K} groups exceed the exact limit or '
                                                       'evaluation budget'))
        doc[lvl] = L
    doc['status'] = 'exact_shapley' if shapley_ok else 'partial (no complete decomposition)'
    doc['fingerprint'] = fingerprint(doc)
    return doc


# ------------------------------------------------------------------ resolution reconciliation
RESOLUTION_SOURCES = (
    'intra-year liquidity timing (cash recognized by owned days; payments on contract dates)',
    'actual-balance interest accrual with contractual day counts and reset dates',
    'tax timing (FYE-1 next-day settlement) and structure-specific financing deductions',
    'dated amortization instalments instead of year-end amortization',
    'refinancing on the last RELEASED LTM at the exact maturity date',
    'default timing (first missed dated obligation, no-grace proxy)',
    'recovery valuation on released LTM EBITDA instead of default-year EBITDA')


def resolution_reconciliation(annual_report, dated_report):
    """Side-by-side report of an annual (V0.5) risk report and a dated (V065-RISK-1) report
    of the same structure and economic assumptions. NOT a paired comparison and NOT a
    contractual effect: the differences are labelled as resolution effects."""
    a_b = annual_report['borrower']
    d_ok = dated_report.get('losses', {}).get('value') if dated_report.get('complete_population') \
        else None
    out = dict(
        label='RESOLUTION RECONCILIATION (annual vs dated) - UNVERIFIED side-by-side '
              'diagnostic: not a paired comparison, not a contractual effect, no attribution',
        verification=dict(
            status='unverified_side_by_side',
            note='This function does not verify that the annual and dated reports describe the '
                 'same contract, economic inputs, path set or horizon; the caller asserts it. '
                 'If any of these differ, the differences below include those differences, '
                 'not only timing resolution.',
            dated_identities=dict(
                outcome_set=dated_report.get('outcome_set'),
                dated_contract=(dated_report.get('basis') or {}).get('dated_contract'),
                parent_path_set=(dated_report.get('basis') or {}).get('parent_path_set'),
                time_grid=(dated_report.get('basis') or {}).get('time_grid')),
            annual_identities=dict(path_set=(annual_report.get('basis') or {}).get(
                'path_set_arrays'), report=annual_report.get('fingerprint'))),
        annual=dict(default_frequency=a_b['horizon_default_frequency'],
                    expected_loss=a_b['expected_loss'],
                    annual_default_count=a_b['annual_default_count']),
        dated=dict(status_counts=dated_report['status_counts'],
                   default_frequency=dated_report.get('borrower_default', {}).get(
                       'default_frequency'),
                   expected_loss=d_ok['borrower']['expected_loss'] if d_ok else None,
                   default_count_by_fiscal_year=dated_report.get('default_timing', {}).get(
                       'default_count_by_fiscal_year')),
        possible_sources_of_difference=list(RESOLUTION_SOURCES),
        note='IF the caller\'s assertion of an identical contract, economics and horizon holds, '
             'differences reflect timing resolution and the dated mechanics listed; they are '
             'not attributable to any contract provision. Paths are generated by the same annual '
             'stream, but the dated run adds intra-year allocation, so path-level pairing '
             'across resolutions is not performed (TD25).')
    if out['dated']['default_frequency'] is not None:
        out['difference_default_frequency'] = out['dated']['default_frequency'] - \
            out['annual']['default_frequency']
    if out['dated']['expected_loss'] is not None:
        out['difference_expected_loss'] = out['dated']['expected_loss'] - \
            out['annual']['expected_loss']
    return out


__all__ = ['COMPARISON_VERSION', 'DatedComparisonRefused', 'attribute_dated', 'compare_dated',
           'comparison_problems', 'rebind_timing', 'resolution_reconciliation']
