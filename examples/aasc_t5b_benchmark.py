"""Performance benchmark of the AASC Tranche V-B comprehensive exact Shapley attribution
(synthetic).

For each (players K, paths N) case with N * 2^K <= 128,000 path evaluations (the enforced
budget): one reference evaluation (shipped synthetic contract, 3 stochastic drivers, 5 periods,
full parity on every path), then one comprehensive attribution with FULL canonical parity on
every path of every coalition. Players (in order): marginal revenue_growth, the correlation
matrix, common persistence phi; K = 5 adds marginal ebitda_margin and one financing group;
K = 7 adds marginal reference_rate and a second financing group. Also reports the empirical
common-random-number (CRN) variance study for the full coalition.

Single process; machine-dependent; peak_rss_mib_so_far is the process peak resident set size
so far (cumulative across cases, so run one case per process for per-case memory). Results
are model-implied sensitivity estimates for a synthetic borrower, not calibrated default
probabilities.

Usage: python examples/aasc_t5b_benchmark.py [K:N ...]   (default 3:1000 5:500 7:200 7:1000)
"""
import json
import os
import resource
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

R1 = [[1.0, 0.8, -0.2], [0.8, 1.0, -0.1], [-0.2, -0.1, 1.0]]
SPREAD = dict(facility_id='first_lien_tl', field='interest/cash_spread', value=0.06)
AMORT = dict(facility_id='first_lien_tl', field='amortization/pct_of_original_per_year',
             value=0.03)


def _t(fn):
    t0 = time.perf_counter()
    out = fn()
    return out, round(time.perf_counter() - t0, 3)


def case(K, n, seed=20261223):
    from credit_engine.aasc.contractual import comprehensive as C
    from credit_engine.aasc.contractual.evaluate import evaluate
    from tests.test_aasc_t4_credit import SETTINGS, baseline, make, shipped_contract
    led, a, dl, run = make(n=n, seed=seed)
    b, cv = baseline(a), shipped_contract()
    s = dict(SETTINGS, parity_audit='all')
    ref, t_ref = _t(lambda: evaluate(run, dl, b, cv, s))
    wide = dict(bear=0.25, base=0.5, bull=0.75)
    marg = dict(revenue_growth=C.uniform_marginal(run, dl, 'revenue_growth', percentiles=wide))
    groups = []
    if K >= 5:
        marg['ebitda_margin'] = C.uniform_marginal(run, dl, 'ebitda_margin', percentiles=wide)
        groups.append(C.financing_group('f1', 'spread 6%', [SPREAD], 'bench', 'benchmark'))
    if K >= 7:
        marg['reference_rate'] = C.uniform_marginal(
            run, dl, 'reference_rate', percentiles=dict(bear=0.75, base=0.5, bull=0.25))
        groups.append(C.financing_group('f2', 'amortization 3%', [AMORT], 'bench', 'benchmark'))
    doc = C.counterfactual_spec(run, dl, 'bench', 'benchmark', marginals=marg, matrix=R1,
                                persistence_phi=0.6)
    att, t_att = _t(lambda: C.attribute_comprehensive(
        ref, run, dl, b, cv, doc, groups, s, acknowledge_sensitivity_counterfactual=True))
    assert len(att['players']) == K, att['players']
    row = dict(players=K, paths=n, coalitions=att['coalitions_total'],
               path_evaluations=att['budget']['path_evaluations'], status=att['status'],
               reference_evaluate_seconds=t_ref, attribution_seconds=t_att,
               seconds_per_path_evaluation=round(t_att / att['budget']['path_evaluations'], 5))
    row['peak_rss_mib_so_far'] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024, 1)
    if att['status'] == 'complete':
        el = att['shapley']['lender_expected_loss']
        row['lender_el_reference'] = el['reference_value']
        row['lender_el_target'] = el['target_value']
        row['lender_el_residual'] = el['residual']
        row['efficiency_max_relative_error'] = el['efficiency_max_relative_error']
        row['lender_el_contributions'] = {k: [v, el['uncertainty'][k]['standard_error']]
                                          for k, v in el['contributions'].items()}
        crn, t_crn = _t(lambda: C.crn_variance_study(
            ref, run, dl, b, cv, doc, groups, s, coalition=[p['id'] for p in att['players']],
            independent_seed=seed + 1, acknowledge_sensitivity_counterfactual=True))
        row['crn_seconds'] = t_crn
        row['crn_full_coalition'] = {
            m: dict(paired_se=v['paired_standard_error'],
                    independent_se=v['independent_standard_error'], ratio=v['ratio'])
            for m, v in crn['metrics'].items()}
    return row


def main(cases=((3, 1000), (5, 500), (7, 200), (7, 1000))):
    out = []
    for K, n in cases:
        row = case(K, n)
        out.append(row)
        print(json.dumps(row), flush=True)
    return out


if __name__ == '__main__':
    args = [tuple(int(y) for y in x.split(':')) for x in sys.argv[1:]]
    main(tuple(args) or ((3, 1000), (5, 500), (7, 200), (7, 1000)))
