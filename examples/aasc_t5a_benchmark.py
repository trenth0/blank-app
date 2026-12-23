"""Performance benchmark of the AASC Tranche V-A analytics (synthetic).

For each path count: one evaluation (shipped synthetic financing, 3 stochastic drivers + 1 fixed,
5 periods, parity on the first 10 paths to isolate the analytics cost), then the wall time of
path inspection (one full replay), the credit and return chart data, the 21-point hurdle curve,
an edited-term-sheet evaluation plus same-path comparison, a legacy comparison against a V0.4
path set of the same size, and a workspace-package style save / restore of the evaluation (full
replay). Single process; machine-dependent.

Usage: python examples/aasc_t5a_benchmark.py [path counts, default 500 1000 2000]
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


def main(counts=(500, 1000, 2000)):
    from credit_engine.aasc.contractual import baseline_from_assumptions, evaluate, restore_record
    from credit_engine.aasc.contractual.analytics import (credit_chart_data, hurdle_curve,
                                                          inspect_path, return_chart_data)
    from credit_engine.aasc.contractual.compare import compare_records
    from credit_engine.aasc.contractual.legacy import legacy_comparison
    from credit_engine.aasc.contractual.terms import edit_contract
    from credit_engine.contracts.adapter import financing_to_contract
    from credit_engine.paths import generate
    from credit_engine.risk.outcome_set import evaluate_contract_outcomes
    from tests.paths_helpers import assumptions, settings as legacy_settings
    from tests.test_aasc_t4_credit import ASSUMPTIONS, TRIO, make
    out = []
    for n in counts:
        led, a, dl, run = make(drivers=TRIO + ('cash_tax_rate',), n=n, seed=20261221)
        b = baseline_from_assumptions(ASSUMPTIONS, 'base', a.forecast.snapshot())
        cv = financing_to_contract(copy.deepcopy(ASSUMPTIONS['financing']), 'BENCH', 5)
        s = dict(terminal_claims='book_value_at_horizon', discount_rate=0.08, hurdle_rate=0.09,
                 parity_audit=10)
        row = dict(paths=n)
        rec, row['evaluate_seconds'] = _t(lambda: evaluate(run, dl, b, cv, s))
        _, row['inspect_path_seconds'] = _t(lambda: inspect_path(rec, 'AP000001'))
        _, row['credit_chart_seconds'] = _t(lambda: credit_chart_data(rec))
        _, row['return_chart_seconds'] = _t(lambda: return_chart_data(rec))
        _, row['hurdle_curve_21_seconds'] = _t(
            lambda: hurdle_curve(rec, [0.01 * i for i in range(21)]))
        alt_cv, _ = edit_contract(cv, [dict(facility_id='first_lien_tl',
                                            field='interest/cash_spread', value=0.06)],
                                  'bench', 'benchmark')
        _, row['edit_evaluate_compare_seconds'] = _t(
            lambda: compare_records(rec, evaluate(run, dl, b, alt_cv, s)))

        def legacy():
            ps = generate(assumptions(), legacy_settings(path_count=n, seed=5))
            return legacy_comparison(rec, evaluate_contract_outcomes(ps, cv), ps)
        _, row['legacy_generate_evaluate_compare_seconds'] = _t(legacy)
        text = rec.to_json()
        row['record_mib'] = round(len(text) / 2 ** 20, 2)
        _, row['package_restore_replay_seconds'] = _t(
            lambda: restore_record(json.dumps(json.loads(text))))
        out.append(row)
        print(json.dumps(row), flush=True)
    return out


if __name__ == '__main__':
    main(tuple(int(x) for x in sys.argv[1:]) or (500, 1000, 2000))
