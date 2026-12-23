"""Resource benchmark for the AASC Tranche V-A review corrections (synthetic, single process).

For each path count N: a workspace with an approved 5-period run (3 stochastic drivers), one
evaluation of the shipped synthetic financing (all-path parity), then the wall time of saving it
to the workspace (package membership with the in-memory run + serialised size check), the
serialised package size (package_text, the download form) and bytes per path, the time to
regenerate the source run alone (joint.verify_run), and the time to restore the package
(fingerprint, record replay through the canonical engine, run regeneration, path-by-path input
comparison). The last line estimates the largest single-evaluation package under the upload limit.

Usage: python examples/aasc_t5a_review_benchmark.py [path counts, default 500 1000 2000]
"""
import copy
import json
import os
import sys
import time

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))


def _t(fn):
    t0 = time.perf_counter()
    out = fn()
    return out, round(time.perf_counter() - t0, 3)


def workspace(n, periods=(1, 2, 3, 4, 5)):
    from credit_engine.aasc import joint as J
    from tests.test_workspace_aasc_t3 import PROV, approve_marginals
    from workspace.aasc_state import AascWorkspace
    w = AascWorkspace()
    w.load_example('Ana')
    approve_marginals(w.anchors, periods)
    spec = w.dependence_draft(['revenue_growth', 'ebitda_margin', 'reference_rate'], list(periods))
    spec['matrix'] = [[1, .5, -.2], [.5, 1, 0.0], [-.2, 0.0, 1]]
    spec['relationships'] = {'revenue_growth|ebitda_margin': PROV,
                             'revenue_growth|reference_rate': PROV}
    spec['independence_rationale'] = 'no observed linkage between margin and rates (synthetic)'
    spec['persistence'] = dict(method='common_ar1', version=1, phi=0.4,
                               source='analyst_judgment', rationale='synthetic')
    w.record_dependence(spec, 'Ana', 'synthetic approval', 'approved', J.spec_fingerprint(spec))
    return w, w.joint_run(spec, 9, n, 'approved')


def main(counts=(500, 1000, 2000)):
    from credit_engine.aasc import joint as J
    from credit_engine.aasc.contractual import baseline_from_assumptions, evaluate
    from credit_engine.contracts.adapter import financing_to_contract
    from workspace.aasc_state import UPLOAD_LIMIT_BYTES, AascWorkspace
    asm = json.load(open(os.path.join(os.path.dirname(__file__), '..', 'assumptions.json')))
    s = dict(terminal_claims='book_value_at_horizon', discount_rate=0.08, hurdle_rate=0.09)
    rows = []
    for n in counts:
        w, run = workspace(n)
        H = len(run.periods)
        b = baseline_from_assumptions(asm, 'base', w.anchors.forecast.snapshot(), horizon=H)
        cv = financing_to_contract(copy.deepcopy(asm['financing']), 'BENCH', H)
        row = dict(paths=n, periods=H)
        empty = w.package_bytes()
        rec, row['evaluate_seconds'] = _t(lambda: evaluate(run, w.dependence, b, cv, s))
        _, row['save_membership_and_size_seconds'] = _t(lambda: w.save_evaluation(rec))
        size = w.package_bytes()
        row['package_mib'] = round(size / 2 ** 20, 3)
        row['bytes_per_path'] = round((size - empty) / n)
        (ok, _), row['regenerate_run_seconds'] = _t(
            lambda: J.verify_run(w.anchors, w.run_records[-1], w.dependence))
        row['regenerated_digest_matches'] = ok
        doc = json.loads(json.dumps(w.to_document()))
        _, row['restore_replay_regenerate_seconds'] = _t(lambda: AascWorkspace().restore(doc))
        rows.append(row)
        print(json.dumps(row), flush=True)
    per = max(r['bytes_per_path'] for r in rows)
    base = round(empty)
    print(json.dumps(dict(upload_limit_bytes=UPLOAD_LIMIT_BYTES, package_without_evaluations=base,
                          max_bytes_per_path_measured=per,
                          estimated_max_paths_single_5_period_evaluation=(UPLOAD_LIMIT_BYTES - base)
                          // per)), flush=True)
    return rows


if __name__ == '__main__':
    main(tuple(int(x) for x in sys.argv[1:]) or (500, 1000, 2000))
