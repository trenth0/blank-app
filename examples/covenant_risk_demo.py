"""V0.7 covenant risk (CV5 springing + liquidity, CV7 aggregate reporting, CV8 comparison and
attribution) - analyst demonstration on synthetic data only.

    python examples/covenant_risk_demo.py [--paths 1000] [--workers 2] [--out FILE]

Synthetic borrower: the shipped illustrative structure with a larger revolver (first-lien term
loan 200.0, revolver 40.0 commitment, second-lien term loan 50.0), correlated stochastic
"downside" paths, accepted dated engine (V0.6.5). Two covenant packages are monitored
OBSERVATIONALLY on the same verified paths; neither can change a cash flow, default or loss.

  Package A: springing gross leverage <= 12.00x, tested only when revolver utilisation > 35%;
             interest coverage >= 0.80x; minimum liquidity >= 10.0 (cash + eligible undrawn
             revolver, undrawn use unrestricted); notice 5 days, cure 30 days from notice.
  Package B: springing gross leverage <= 11.00x when utilisation >= 25%; interest coverage
             >= 0.90x; minimum liquidity >= 8.0 (undrawn revolver restricted, so cash only);
             notice 3 days, cure 15 days from notice.

Both: quarterly tests on delivery (45-day reporting lag in the dated contract); an unresolved
breach is an event of default (EoD); rights recorded only (draw stop on a failed test,
acceleration on EoD; lender instructions unmodelled, never exercised); equity cure allowed
(cap 5.0, EBITDA deeming) but never assumed. Accepted, labelled input: notice of a springing
leverage breach is delivered 2 days after identification. No notice input exists for coverage
or liquidity, so their notice/cure clocks stay undetermined and their EoD results are bounds.

All frequencies are model-implied frequencies on synthetic scenario paths, not calibrated
probabilities, credit ratings or investment advice.
"""
import argparse
import copy
import io
import json
import sys
import time
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from credit_engine.covenants.attribution import (CovenantAttributionError,  # noqa: E402
                                                 attribute_covenants, verify_attribution)
from credit_engine.covenants.compare import (CovenantComparisonError, compare_packages,  # noqa: E402
                                             verify_comparison)
from credit_engine.covenants.report_export import (build_report, summary_rows,  # noqa: E402
                                                   verify_report_document)
from credit_engine.covenants.terms import CovenantPackage  # noqa: E402
from credit_engine.covenants.verified import observe_verified  # noqa: E402
from credit_engine.timing.batch import evaluate_contract  # noqa: E402
from tests.covenant_helpers import structure  # noqa: E402
from tests.dated_risk_helpers import batch, recovery  # noqa: E402

SEED = 20261215
TIMING = dict(first_measurement_date='2027-03-31', frequency_months=3,
              test_date=dict(rule='on_delivery'), measurement_basis='end_of_day')
RIGHTS = [dict(id='draw_stop', trigger='on_failed_test', termination='on_episode_cure',
               preconditions='unmodelled'),
          dict(id='acceleration', trigger='on_eod_determination', termination='none',
               preconditions='unmodelled')]
CURE = dict(allowed=True, max_uses_total=4, max_consecutive=2, max_amount=5.0,
            mechanic='ebitda_deemed')
INPUTS = {'SPR': dict(rule='assumed', days=2, accepted=True)}


def th(v):
    return dict(schedule=[{'from': '2027-01-01', 'value': v}])


def breach(notice, cure):
    return dict(notice_days=notice, grace_days=0, cure_days=cure, cure_anchor='notice',
                unresolved_is_event_of_default=True, cured_by_subsequent_compliance=False,
                late_notice_rule='silent', missing_notice_rule='silent')


def package(lev, op, util, icr, liq, undrawn, notice, cure):
    br = breach(notice, cure)
    return dict(schema='covenant_package_v2', covenants=[
        dict(id='SPR', label='springing maximum gross leverage', kind='maintenance',
             metric='gross_leverage', profile=dict(debt_facilities='all', ebitda_window_months=12),
             operator='<=', threshold=th(lev), timing=TIMING, breach=br, rights=RIGHTS,
             equity_cure=CURE,
             activation=dict(measure='revolver_utilisation', operator=op, threshold=util,
                             revolvers='all', on_deactivation='breach_persists')),
        dict(id='ICR', label='minimum interest coverage', kind='maintenance',
             metric='interest_coverage',
             profile=dict(interest_basis='cash_paid', interest_facilities='all',
                          include_commitment_fees=False, window_months=12),
             operator='>=', threshold=th(icr), timing=TIMING, breach=br, rights=RIGHTS),
        dict(id='LIQ', label='minimum liquidity', kind='maintenance', metric='minimum_liquidity',
             profile=dict(include_undrawn='eligible_available', revolvers='all',
                          undrawn_permitted_use=undrawn, effective_limit='commitment'),
             operator='>=', threshold=th(liq), timing=TIMING, breach=br, rights=RIGHTS)])


A = package(12.0, '>', 0.35, 0.80, 10.0, 'unrestricted', 5, 30)
B = package(11.0, '>=', 0.25, 0.90, 8.0, 'restricted', 3, 15)


def pct(d):
    return '-' if d is None else f'{100 * d["value"]:.1f}%'


def est(e):
    f = e['full_population']
    if 'point' in f:
        return pct(f['point'])
    if f['status'] == 'bounded':
        return f'[{pct(f["lower"])}, {pct(f["upper"])}] ({e["unknown"]} unknown)'
    return f['status']


def q(d, nd=2):
    if not d or not d.get('quantiles'):
        return 'none'
    v = d['quantiles']
    return (f'n={d["count"]}: p5 {v["0.05"]:.{nd}f}, median {v["0.5"]:.{nd}f}, '
            f'p95 {v["0.95"]:.{nd}f}')


def contr(x):
    return f'{100 * x["value"]:+.2f} pts' if isinstance(x, dict) else str(x)


def show_attribution(att, names):
    for name in names:
        r = att['outputs'][name]
        if r['status'] != 'attributed':
            print(f'  {name}: REFUSED ({r["reason"]})')
            continue
        unit = name.endswith('headroom_median_exact_minimum')
        fmt = (lambda x: f'{x["value"]:+.3f}x') if unit else contr
        base = (f'{r["baseline"]["value"]:.3f}x' if unit else pct(r['baseline']))
        alt = (f'{r["alternative"]["value"]:.3f}x' if unit else pct(r['alternative']))
        print(f'  {name}: {base} -> {alt}, total {fmt(r["total_change"])}; ' +
              ', '.join(f'{g} {fmt(v)}' for g, v in r['contributions'].items()) +
              f'; efficiency exact: {r["efficiency_exact"]}')


def run(paths, workers):
    t0 = time.perf_counter()
    b = batch(paths, anchor_scenario='downside', seed=SEED)
    dc = structure(b.grid, 'large_revolver')
    rs = recovery(b)
    plain = evaluate_contract(dc, b, rs)
    t1 = time.perf_counter()
    pa, pb = CovenantPackage(A, dc), CovenantPackage(B, dc)
    oa = observe_verified(dc, b, rs, pa, INPUTS, workers=workers)
    ob = observe_verified(dc, b, rs, pb, INPUTS, workers=workers)
    t2 = time.perf_counter()
    ra, rb = build_report(oa), build_report(ob)
    verify_report_document(json.loads(json.dumps(ra.to_document())), oa)
    cmp = compare_packages(oa, ob)
    verify_comparison(json.loads(json.dumps(cmp)), oa, ob)
    t3 = time.perf_counter()

    print('V0.7 COVENANT RISK DEMONSTRATION (synthetic data only)')
    print(f'{paths} correlated downside paths, seed {SEED}; structure: first-lien TL 200.0, '
          'revolver 40.0, second-lien TL 50.0')
    print('Model-implied frequencies on synthetic scenario paths; NOT calibrated probabilities.')
    fin = ra.content['financial']['dated_risk']
    el = (((fin.get('losses') or {}).get('value') or {}).get('borrower') or {}).get(
        'expected_loss', 'undefined (refused paths)')
    print('\n1. Financial metrics (unchanged by either package)')
    print(f'  outcome set {plain.fingerprint[:12]} = A {oa.outcome_set.fingerprint[:12]} = B '
          f'{ob.outcome_set.fingerprint[:12]}: '
          f'{plain.fingerprint == oa.outcome_set.fingerprint == ob.outcome_set.fingerprint}')
    st = {}
    for o in plain.outcomes:
        st[o.status] = st.get(o.status, 0) + 1
    print(f'  path statuses {st}; borrower-level expected loss (PV) {el}')
    print(f'  comparison: structural invariance {cmp["financial"]["structural_invariance"]}; '
          f'incremental EL (B minus A) {cmp["financial"]["incremental_expected_loss_B_minus_A"]}'
          f'{" - " + cmp["financial"]["expected_loss_note"] if "expected_loss_note" in cmp["financial"] else ""}')

    for label, rep in (('A', ra), ('B', rb)):
        cv = rep.content['covenants']
        s, i, li = cv['SPR'], cv['ICR'], cv['LIQ']
        print(f'\n== Package {label} (report {rep.fingerprint[:12]}) ==')
        print(f'2. springing activation frequency (SPR ever active): {est(s["outputs"]["activation"])}')
        for cid in ('SPR', 'ICR', 'LIQ'):
            o = cv[cid]['outputs']
            print(f'3-5. {cid}: test failure {est(o["test_failure"])}; contractual EoD '
                  f'{est(o["contractual_eod"])}; uncured breach {est(o["uncured_breach"])}')
        for cid in ('SPR', 'ICR', 'LIQ'):
            h = cv[cid]['headroom']
            print(f'6. {cid} path-minimum headroom ({h["units"]}): exact {q(h["path_minimum_exact"])}'
                  f'; upper bounds {q(h["path_minimum_upper_bound"])}; paths with no active test '
                  f'{h["paths_without_active_test"]}')
        t = s['timing']
        print(f'7. SPR first failed test (days from closing): {t["first_failed_test"]["counts"]}; '
              f'exact {q(t["first_failed_test"].get("exact_days_from_closing"), 0)}')
        print(f'   SPR first contractual EoD: {t["first_contractual_eod"]["counts"]}; '
              f'lead-time ordering {t["lead_time_to_financial_default"]["ordering"]}')
        sd = t['stress_duration']
        print(f'8. SPR stress duration: closed {q(sd["exact_days"], 0)}; open at path end (lower '
              f'bounds) {q(sd["lower_bound_days"], 0)}')
        cr = s['cure_and_rights']['cure_requirements']
        print(f'9. SPR equity-cure requirement (record only, never exercised): '
              f'{q(cr["boundary_amounts"])}; within cap 5.0: {cr["cap"]}')
        print(f'10. rights eligibility (recorded, never exercised): SPR draw stop '
              f'{est(s["outputs"]["rights.draw_stop"])}; SPR acceleration '
              f'{est(s["outputs"]["rights.acceleration"])}; LIQ acceleration '
              f'{est(li["outputs"]["rights.acceleration"])}')
        jt = s['joint']['tables']['contractual_eod']
        print('11. SPR contractual EoD x financial outcome (paths):')
        for k, row in jt.items():
            if any(row.values()):
                print(f'      {k:15s} {row}')
        print(f'15. unknowns: ICR EoD unknown paths {i["outputs"]["contractual_eod"]["unknown"]} '
              f'(no notice input; conditional-on-known shown separately: '
              f'{pct(i["outputs"]["contractual_eod"]["conditional_known"].get("point"))})')
        print(f'16. execution coverage: ' + ', '.join(f'{c} {cv[c]["scope"]["label"]}'
                                                       for c in cv))

    print('\n== Paired comparison, B minus A (same verified paths) ==')
    for cid in ('SPR', 'ICR', 'LIQ'):
        c = cmp['covenants'][cid]
        print(f'  {cid}: {c.get("comparison_kind", c["status"])}')
        for name in ('test_failure', 'contractual_eod'):
            o = c['outputs'][name]
            pdf, m = o['paired_difference'], o['migration']
            val = (f'{100 * pdf["point"]["value"]:+.1f} pts' if 'point' in pdf else
                   f'[{100 * pdf["lower"]["value"]:+.1f}, {100 * pdf["upper"]["value"]:+.1f}] pts')
            print(f'13. {cid} {name} difference {val}; 12. migrations: created '
                  f'{m["event_creation"]}, avoided {m["event_avoidance"]}, persisted '
                  f'{m["event_persistence"]}, undetermined {m["undetermined"]}')

    print('\n14. Exact Shapley attribution of A -> B differences (stochastic paths)')
    groups = [
        dict(id='spr_level', changes=[dict(op='set_threshold_schedule', covenant_id='SPR',
                                           value=th(11.0)['schedule'])]),
        dict(id='spr_trigger', rationale='the springing trigger level and operator are one '
                                         'negotiated term',
             changes=[dict(op='set_activation_threshold', covenant_id='SPR', value=0.25),
                      dict(op='set_activation_operator', covenant_id='SPR', value='>=')]),
        dict(id='icr_level', changes=[dict(op='set_threshold_schedule', covenant_id='ICR',
                                           value=th(0.90)['schedule'])]),
        dict(id='liq_terms', rationale='the liquidity level and the restriction on undrawn '
                                       'revolver use were negotiated together',
             changes=[dict(op='set_threshold_schedule', covenant_id='LIQ',
                           value=th(8.0)['schedule']),
                      dict(op='set_profile', covenant_id='LIQ',
                           value=B['covenants'][2]['profile'])]),
        dict(id='clocks', rationale='one notice/cure clause governs every covenant',
             changes=[dict(op='set_clocks', covenant_id=c, value=dict(notice_days=3,
                                                                     cure_days=15))
                      for c in ('SPR', 'ICR', 'LIQ')])]
    t4 = time.perf_counter()
    att = attribute_covenants(oa, copy.deepcopy(A), dc, groups, inputs=INPUTS, alternative=ob)
    t5 = time.perf_counter()
    print(f'  {att["coalitions_evaluated"]} coalitions (budget {att["estimator"]["max_evaluations"]}); '
          f'endpoint: {att["alternative_endpoint"]["status"]}; financial '
          f'attribution: {att["financial"]["attribution"]}')
    verify_attribution(att, oa, copy.deepcopy(A), dc, groups, INPUTS, alternative=ob)
    names = ['SPR.activation', 'SPR.test_failure', 'SPR.contractual_eod',
             'SPR.headroom_median_exact_minimum', 'ICR.test_failure', 'ICR.contractual_eod',
             'LIQ.test_failure', 'LIQ.contractual_eod', 'LIQ.headroom_median_exact_minimum']
    show_attribution(att, names)
    print('  Completely determined fixture (same paths; a separate, labelled fixture package, '
          'not an assumption about package A): no notice/cure clocks (EoD determined on the '
          'test date) and coverage first tested on 2028-03-31, once 12 months of cash interest '
          'history exist; the clock group is therefore omitted')
    det = copy.deepcopy(A)
    for c in det['covenants']:
        c['breach'] = dict(c['breach'], notice_days=None, cure_days=0, cure_anchor=None)
    det['covenants'][1]['timing'] = dict(TIMING, first_measurement_date='2028-03-31')
    od = observe_verified(dc, b, rs, CovenantPackage(det, dc), {}, workers=workers)
    attd = attribute_covenants(od, copy.deepcopy(det), dc, groups[:4], inputs={})
    print(f'  {attd["coalitions_evaluated"]} coalitions')
    show_attribution(attd, ['SPR.contractual_eod', 'ICR.test_failure', 'ICR.contractual_eod',
                            'LIQ.contractual_eod'])

    print('\nRefusals (shown deliberately)')
    try:
        attribute_covenants(oa, copy.deepcopy(A), dc, [dict(id='monthly', changes=[dict(
            op='set_test_frequency', covenant_id='SPR', value=1)])])
    except CovenantAttributionError as e:
        print(f'  attribution refused: {e}')
    dc60 = structure(b.grid, 'large_revolver', lag_days=60)
    o60 = observe_verified(dc60, b, rs, CovenantPackage(B, dc60), INPUTS, workers=workers)
    try:
        compare_packages(oa, o60)
        print('  UNEXPECTED: lag comparison accepted')
    except CovenantComparisonError as e:
        print('  B with a 60-day reporting lag (a dated-contract term) vs A (45 days) refused: '
              + '; '.join(e.problems))
    print(f'  summary CSV rows for A: {len(summary_rows(ra))}')
    print(f'\nRuntime (s): engine {t1 - t0:.1f}; observe A+B {t2 - t1:.1f}; reports+comparison '
          f'{t3 - t2:.1f}; attribution {t5 - t4:.1f}; total {time.perf_counter() - t0:.1f} '
          f'(workers={workers}).')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--paths', type=int, default=1000)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--out')
    a = ap.parse_args(argv)
    buf = io.StringIO()
    with redirect_stdout(buf):
        run(a.paths, a.workers)
    text = buf.getvalue()
    print(text, end='')
    if a.out:
        Path(a.out).write_text(text)


if __name__ == '__main__':
    main()
