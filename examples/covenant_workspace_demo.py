"""Reproducible demonstration of the integrated covenant workspace (CV11).

Runs the SAME service layer the interface calls (`WorkspaceSession`, `cov_engine`,
`cov_compare`, `cov_path`, `cov_export`) on the labelled SYNTHETIC Covenant Comparison example,
following the recruiting-demo sequence step by step, and prints a compact record. No page is
rendered; every number comes from the verified observation of the run. Synthetic data only:
frequencies are model-implied under stated scenario assumptions, not calibrated probabilities.

Usage: python examples/covenant_workspace_demo.py [paths] [output.txt]
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from workspace import cov_compare as CC  # noqa: E402
from workspace import cov_export as CE  # noqa: E402
from workspace import cov_path as CP  # noqa: E402
from workspace import cov_views as V  # noqa: E402
from workspace import covenants as cv  # noqa: E402
from workspace import export  # noqa: E402
from workspace.state import WorkspaceSession  # noqa: E402

OUT = []


def say(*a):
    line = ' '.join(str(x) for x in a)
    OUT.append(line)
    print(line)


def step(n, title):
    say(f'\n[{n:>2}] {title}')


def main(paths=200):
    t0 = time.perf_counter()
    s = WorkspaceSession()
    step(1, 'Load the synthetic Covenant Comparison example (one shared financing structure)')
    s.load_covenant_example()
    s.settings.update(path_count=paths)
    say(f'  input mode: {s.input_mode}; paths: {paths}; seed: {s.settings["seed"]}')
    step(2, 'Operating forecast and financing (shared by A and B)')
    say(f'  forecast: {len(s.forecast.get("years", s.forecast.get("rows", [])) or [])} yearly '
        'rows (synthetic); financing facilities:',
        [f['id'] for f in s.deal_a['facilities']])
    step(3, 'Covenant packages as entered (A baseline, B negotiated alternative)')
    for side in 'AB':
        for c in s.cov.package(side)['covenants']:
            say(f'  {side} {c["id"]:<4} {c["metric"]:<22} {V.threshold_text(c)}')
    step(4, 'Readiness and explicit confirmation (an analyst action)')
    for side in 'AB':
        say(f'  {side}: {cv.check(s.cov, side, s.deal_a, input_mode=s.input_mode)["state"]} -> confirm as "demo analyst"')
        s.cov.confirm(side, 'demo analyst')
    step(5, 'Run: verified financial and covenant observation')
    s.execute()
    r = s.cov_run
    say(f'  mode: {r.mode}; run {r.key[:12]}; '
        'phases (s): ' + ', '.join(f'{k} {v:.1f}' for k, v in r.phases.items()))
    say('  backend calls:', dict(s.engine.calls))
    step(6, 'Financial risk (identical for A and B: covenants observe, they do not act)')
    fa, fb = (V.financial_summary(r.sides[x]['obs'].outcome_set) for x in 'AB')
    for k in fa:
        say(f'  {k:<28} A {fa[k]["status"]}:{fa[k]["value"]}  B {fb[k]["status"]}:{fb[k]["value"]}')
    say('  outcome-set fingerprints equal:',
        r.sides['A']['obs'].outcome_set.fingerprint == r.sides['B']['obs'].outcome_set.fingerprint)
    step(7, 'Covenant risk: test-failure and contractual-EoD frequencies (ranges when unknown)')
    for side in 'AB':
        rep = r.sides[side]['report'].content
        for row in V.summary_rows(rep, r.sides[side]['package']):
            if row['output'] in (V.OUTPUT_LABEL['test_failure'],
                                 V.OUTPUT_LABEL['contractual_eod']):
                say(f'  {side} {row["covenant"]:<4} {row["output"][:48]:<48} events {row["events"]}, '
                    f'unknown {row["unknown"]}, population: {row["full_population"]}')
    step(8, 'Comparison eligibility and paired comparison (B minus A)')
    el = CC.eligibility(s, r)
    say(f'  eligible: {el["eligible"]}; basis: { {k: v['kind'] for k, v in CC.comparison_basis(r).items()} }')
    say(f'  comparison fingerprint: {(r.comparison or {}).get("fingerprint", "none")[:16]}')
    step(9, 'Attribution of the A -> B covenant differences (3 typed groups, exact Shapley)')
    changes, _ = CC.candidate_changes(s.cov.document('A'), s.cov.document('B'))
    assign = {c['id']: c['covenant_id'] for c in changes}
    rat = {k: 'all supported changes of this covenant' for k in set(assign.values())}
    groups = CC.build_groups(changes, assign, rat)
    doc, why, dt = CC.run_attribution(s.engine, s, r, groups)
    s.cov_attribution = dict(doc=doc, problems=why, seconds=dt, groups=groups, run_key=r.key)
    say(f'  {len(changes)} typed changes in {len(groups)} groups; {2 ** len(groups)} coalitions; '
        f'{dt:.1f} s; refusal reasons: {why or "none"}')
    for row in CC.attribution_rows(doc):
        if row['status'] == 'attributed':
            say(f'  {row["covenant"]}.{row["output"]}: baseline {row["baseline"]:.4g} -> '
                f'alternative {row["alternative"]:.4g}; contributions '
                + ', '.join(f'{g} {v:+.4g}' for g, v in row['contributions'].items())
                + f'; efficient: {row["efficiency_exact"]}')
        else:
            say(f'  {row["covenant"]}.{row["output"]}: REFUSED - {row["reason"]}')
    step(10, 'Individual path inspection (same verified path id in every panel)')
    cl = CP.classes(r.sides['A']['obs'], r.sides['B']['obs'])
    say('  classes (paths):', {k: len(v) for k, v in cl.items() if v})
    pool = cl['eod'] or cl['test_failure'] or list(r.sides['A']['obs'].outcome_set.path_ids)
    pid = pool[0]
    i = list(r.sides['A']['obs'].outcome_set.path_ids).index(pid)
    o = r.sides['A']['obs'].outcome_set.outcomes[i]
    say(f'  path {pid}: financial status {o.status}; timeline (Package A):')
    for e in CP.timeline(r.sides['A']['obs'], o, i, r.sides['A']['package'])[:8]:
        say(f'    {e["date"] or "unavailable"}  {e["covenant"] or "financial":<5} {e["event"]}')
    for row in CP.ab_rows(r.sides['A']['obs'], r.sides['B']['obs'], i):
        say(f'    {row["covenant"]}: first failed test A {row["A_first_failed_test"]} / '
            f'B {row["B_first_failed_test"]}; earlier in {row["earlier_in"]}')
    step(11, 'Verification before download')
    CE.verify(s, s.engine)
    CE.verify_attribution_now(s, s.engine)
    files = CE.files(s)
    say('  verified; files:', ', '.join(sorted(files)))
    say(f'  verification calls: {dict((k, v) for k, v in s.engine.calls.items() if "verif" in k)}')
    step(12, 'Save analysis, restore into a fresh session, reproduce')
    b = json.loads(json.dumps(export.analysis_bundle(s)))
    t = WorkspaceSession()
    export.restore_inputs(t, b)
    say(f'  restored; confirmed A/B: {t.cov.is_confirmed("A")}/{t.cov.is_confirmed("B")}; '
        f'results loaded: {t.cov_run is not None}')
    t.settings.update(path_count=paths)
    t.execute()
    say('  reproduction:', CE.reproduction(t)['status'])
    step(13, 'A covenant-only edit invalidates the covenant result, not the financial one')
    s.engine.calls.clear()
    s.cov.set_notice('A', 'SPR', 'unknown')
    say(f'  covenant result status: {s.cov_result_status()[0]}; '
        f'financial result status: {s.result_status()[0]}')
    try:
        CE.files(s)
    except CE.CovExportRefused as e:
        say('  export refused:', str(e)[:90])
    step(14, 'Scope reminder')
    say('  ' + CE.scope_block(t)['execution_scope'])
    say(f'\nElapsed {time.perf_counter() - t0:.0f} s (machine-dependent). Synthetic data only.')


if __name__ == '__main__':
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 200)
    if len(sys.argv) > 2:
        with open(sys.argv[2], 'w') as fh:
            fh.write('\n'.join(OUT) + '\n')
