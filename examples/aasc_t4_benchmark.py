"""Performance and memory benchmark of the AASC Tranche IV contractual evaluation (synthetic).

For each path count: generate an approved AASC run (3 stochastic drivers + 1 fixed, 5 periods),
evaluate it under the shipped synthetic financing with full same-path parity (every path re-run
through forecast_contract) and with parity on the first 10 paths, and report wall time (default
risk settings: 1000 bootstrap resamples), peak Python allocation (tracemalloc, separate pass) and
the exported record size. Single process; machine-dependent.

Usage: python examples/aasc_t4_benchmark.py [path counts, default 500 1000 2000]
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
        row['record_mib'] = round(len(rec.to_json()) / 2 ** 20, 2)
        row['status'] = rec.results['status']
        out.append(row)
        print(json.dumps(row), flush=True)
    return out


if __name__ == '__main__':
    main(tuple(int(x) for x in sys.argv[1:]) or (500, 1000, 2000))
