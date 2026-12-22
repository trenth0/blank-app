"""Performance and memory benchmark of the AASC Tranche IV contractual evaluation (synthetic).

For each path count: generate an approved AASC run (3 stochastic drivers + 1 fixed, 5 periods),
evaluate it under the shipped synthetic financing with full same-path parity (every path re-run
through forecast_contract) and with parity on the first 10 paths, and report wall time (default
risk settings: 1000 bootstrap resamples), peak Python allocation (tracemalloc, separate pass) and
the exported record size. Single process; machine-dependent.

Usage: python examples/aasc_t4_benchmark.py [path counts, default 500 1000 2000]
       python examples/aasc_t4_benchmark.py --attribution
"""
import copy
import json
import os
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))


def main(counts=(500, 1000, 2000)):
    from credit_engine.aasc.contractual import baseline_from_assumptions, evaluate
    from credit_engine.contracts.adapter import financing_to_contract
    from tests.test_aasc_t4_credit import ASSUMPTIONS, TRIO, make
    out = []
    for n in counts:
        t0 = time.perf_counter()
        led, a, dl, run = make(drivers=TRIO + ('cash_tax_rate',), n=n, seed=20261221)
        t_run = time.perf_counter() - t0
        b = baseline_from_assumptions(ASSUMPTIONS, 'base', a.forecast.snapshot())
        cv = financing_to_contract(copy.deepcopy(ASSUMPTIONS['financing']), 'BENCH', 5)
        row = dict(paths=n, aasc_run_seconds=round(t_run, 2))
        settings = dict(terminal_claims='book_value_at_horizon', discount_rate=0.08,
                        hurdle_rate=0.09)
        for label, audit in (('full_parity', 'all'), ('parity_10', 10)):
            t0 = time.perf_counter()
            rec = evaluate(run, dl, b, cv, dict(settings, parity_audit=audit))
            row[f'{label}_seconds'] = round(time.perf_counter() - t0, 2)
        tracemalloc.start()                # separate pass: tracing slows execution
        evaluate(run, dl, b, cv, dict(settings, parity_audit=10))
        row['peak_python_mib'] = round(tracemalloc.get_traced_memory()[1] / 2 ** 20, 1)
        tracemalloc.stop()
        text = rec.to_json()
        row['record_mib'] = round(len(text) / 2 ** 20, 2)
        from credit_engine.aasc.contractual import restore_record
        t0 = time.perf_counter()
        restore_record(text)                # full validation + replay through the engine
        row['restore_replay_seconds'] = round(time.perf_counter() - t0, 2)
        row['status'] = rec.results['status']
        out.append(row)
        print(json.dumps(row), flush=True)
    return out


def attribution(cases=((2, 500), (3, 500), (3, 1000))):
    """Exact financing-structure Shapley: wall time and peak Python allocation (separate traced
    pass) for K change groups on N paths; full records are released per coalition."""
    from credit_engine.aasc.contractual import attribute_structures
    from credit_engine.comparison.attribution import ChangeGroup
    from credit_engine.contracts.changes import ChangeRequest
    from tests.test_aasc_t4_credit import TRIO, baseline, contract, make, tl

    def ch(field, v):
        return ChangeRequest(operation='set_facility_term', facility_id='tl', field=field,
                             value=v, reason='benchmark', requested_by='bench')
    pool = [ChangeGroup('spread', (ch('interest/cash_spread', 0.07),)),
            ChangeGroup('amort', (ch('amortization/pct_of_original_per_year', 0.05),)),
            ChangeGroup('floor', (ch('interest/rate_floor', 0.01),))]
    out = []
    for K, n in cases:
        led, a, dl, run = make(drivers=TRIO, n=n, seed=7)
        b = baseline(a)
        base = contract(tl(P=180.0, spread=0.04))
        settings = dict(terminal_claims='book_value_at_horizon', discount_rate=0.08)
        t0 = time.perf_counter()
        att = attribute_structures(run, dl, b, base, pool[:K], settings,
                                   max_path_evaluations=10 ** 7)
        dt = time.perf_counter() - t0
        tracemalloc.start()
        attribute_structures(run, dl, b, base, pool[:K], settings, max_path_evaluations=10 ** 7)
        peak = tracemalloc.get_traced_memory()[1]
        tracemalloc.stop()
        row = dict(groups=K, coalitions=2 ** K, paths=n, path_evaluations=2 ** K * n,
                   seconds=round(dt, 2), seconds_per_path_evaluation=round(dt / (2 ** K * n), 5),
                   peak_python_mib=round(peak / 2 ** 20, 1), status=att['status'],
                   max_efficiency_error=max(v['efficiency_max_relative_error']
                                            for v in att['shapley'].values() if 'exact' in v))
        out.append(row)
        print(json.dumps(row), flush=True)
    return out


if __name__ == '__main__':
    if sys.argv[1:2] == ['--attribution']:
        attribution()
    else:
        main(tuple(int(x) for x in sys.argv[1:]) or (500, 1000, 2000))
