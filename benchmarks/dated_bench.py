"""Bounded benchmark of the V065 dated credit-risk pipeline (synthetic data only).

    python benchmarks/dated_bench.py --paths 1000 --ledger 3 --workers 1 [--attribution-groups 2]

Stages timed separately: annual path generation, subannual paths, path feeds, financial
execution (dated ledger), outcome and recovery, risk aggregation, paired comparison (one
alternative), attribution (optional, K groups = 2^K executions), audit replay overhead.
Peak memory: max RSS of this process and of finished child workers (Linux ru_maxrss, KiB).
Configuration: shipped synthetic borrower, three facilities, seven-year horizon
(2027-01-01 to 2034-01-01), quarterly clocks; ledger period 1 (monthly) or 3 (quarterly).
"""
import argparse
import json
import os
import platform
import resource
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import numpy                                                              # noqa: E402

from credit_engine.comparison.attribution import ChangeGroup, _build      # noqa: E402
from credit_engine.contracts.changes import ChangeRequest                 # noqa: E402
from credit_engine.paths import generate                                  # noqa: E402
from credit_engine.timing import subannual_paths as sp                    # noqa: E402
from credit_engine.timing.batch import PathBatch, audit_path, evaluate_contract  # noqa: E402
from credit_engine.timing.compare import attribute_dated, compare_dated, rebind_timing  # noqa: E402
from credit_engine.timing.ledger import DatedContract, run_dated         # noqa: E402
from credit_engine.timing.outcomes import outcome_from_result, validate_recovery_settings  # noqa: E402
from credit_engine.timing.risk import dated_risk                         # noqa: E402
from tests.dated_helpers import ALL, conv                                 # noqa: E402
from tests.dated_risk_helpers import VOL, shipped_grid, shipped_timing   # noqa: E402
from tests.paths_helpers import assumptions, settings                     # noqa: E402
from tests.timing_helpers import base_version                             # noqa: E402


def ch(fid, field, value):
    return ChangeRequest(operation='set_facility_term', facility_id=fid, field=field, value=value,
                         reason='benchmark', requested_by='benchmark')


GROUPS = [ChangeGroup('spread2', (ch('second_lien_tl', 'interest/cash_spread', 0.085),)),
          ChangeGroup('amort1', (ch('first_lien_tl', 'amortization/pct_of_original_per_year',
                                    0.05),)),
          ChangeGroup('spread1', (ch('first_lien_tl', 'interest/cash_spread', 0.05),)),
          ChangeGroup('rcf', (ch('revolver', 'principal/commitment', 40.0),)),
          ChangeGroup('spread_rcf', (ch('revolver', 'interest/cash_spread', 0.05),)),
          ChangeGroup('lender', (ch('second_lien_tl', 'lender_participation', 0.25),))]


def maxrss():
    return dict(self_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                children_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--paths', type=int, default=100)
    ap.add_argument('--ledger', type=int, choices=(1, 3), default=3)
    ap.add_argument('--workers', type=int, default=1)
    ap.add_argument('--anchor', default='downside')
    ap.add_argument('--attribution-groups', type=int, default=0)
    ap.add_argument('--out')
    ap.add_argument('--large', action='store_true',
                    help='no feed cache; skip the separate ledger/outcome split, the '
                         'alternative, comparison and audit (bounded time and memory)')
    a = ap.parse_args(argv)
    t = {}
    clock = time.perf_counter
    s = clock()
    g = shipped_grid('2034-01-01', True, a.ledger)
    ps = generate(assumptions(), settings(path_count=a.paths, anchor_scenario=a.anchor))
    t['annual_paths'] = clock() - s
    s = clock()
    sub = sp.generate_subannual(ps, g, VOL)
    t['subannual_paths'] = clock() - s
    s = clock()
    b = PathBatch(ps, sub, g, cache_feeds=not a.large)
    if not a.large:
        for i in range(a.paths):
            b.feed(i)
        t['path_feeds'] = clock() - s
    # benchmark contract: shipped structure with a non-renewing revolver, so the first-lien
    # maturity inside the 7-year horizon does not meet the approved fail-closed refusal
    # (maturity gap with undrawn availability on a renewed revolver) on every path
    v = _build(base_version(), [ChangeGroup('no_renew', (ch('revolver', 'replacement/renew',
                                                             False),))], [0])
    lag = 1 if a.ledger == 3 else None
    dc = DatedContract(v, shipped_timing(v, lag), g, conv(*ALL))
    rs = validate_recovery_settings(dict(valuation=ps.recovery, recovery_delay_months=12,
                                         discount_rate=0.10))
    tax, mkt = b.tax_settings(), b.market()
    if a.large:
        s = clock()
        os_ = evaluate_contract(dc, b, rs, workers=a.workers)
        t[f'feeds_plus_batch_evaluate_workers_{a.workers}'] = clock() - s
        s = clock()
        rep = dated_risk(os_, dict(bootstrap_resamples=1000))
        t['risk_aggregation'] = clock() - s
        out = dict(configuration=dict(paths=a.paths, ledger_period_months=a.ledger,
                                      workers=a.workers, anchor=a.anchor, mode='large',
                                      horizon='2027-01-01..2034-01-01 (7 years)', facilities=3,
                                      contract='shipped three-facility structure, revolver '
                                               'not renewed'),
                   environment=dict(python=sys.version.split()[0], numpy=numpy.__version__,
                                    platform=platform.platform(), cpu_count=os.cpu_count()),
                   seconds={k: round(x, 3) for k, x in t.items()},
                   status_counts=rep['status_counts'], peak_memory=maxrss())
        text = json.dumps(out, indent=1)
        print(text)
        if a.out:
            Path(a.out).write_text(text)
        return
    # separate ledger and outcome timing (single process, audit off)
    s = clock()
    results = []
    from credit_engine.timing.errors import TimingRefusal
    for i in range(a.paths):
        try:
            results.append(run_dated(dc, b.feed(i), g, tax, mkt))
        except TimingRefusal:
            results.append(None)
    t['financial_execution_ledger_1_process'] = clock() - s
    s = clock()
    for i, r in enumerate(results):
        if r is not None:
            outcome_from_result(r, dc, b.feed(i), g, tax, mkt, rs, _fresh=True)
    t['outcome_and_recovery_1_process'] = clock() - s
    del results
    s = clock()
    os_ = evaluate_contract(dc, b, rs, workers=a.workers)
    t[f'batch_evaluate_contract_workers_{a.workers}'] = clock() - s
    s = clock()
    rep = dated_risk(os_, dict(bootstrap_resamples=1000))
    t['risk_aggregation'] = clock() - s
    alt_v = _build(v, GROUPS[:1], [0])
    alt_dc = DatedContract(alt_v, rebind_timing(shipped_timing(v, lag), alt_v), g, conv(*ALL))
    s = clock()
    alt = evaluate_contract(alt_dc, b, rs, workers=a.workers)
    t[f'alternative_evaluate_workers_{a.workers}'] = clock() - s
    s = clock()
    cmp_ok = True
    try:
        compare_dated(os_, [alt], ['spread2'], dict(bootstrap_resamples=1000))
    except ValueError:
        cmp_ok = False
    t['paired_comparison'] = clock() - s
    s = clock()
    k = min(len(os_.outcomes), 10)
    for o in os_.outcomes[:k]:
        audit_path(dc, b, rs, o.path_id, expected=o)
    per_audit = (clock() - s) / k
    per_batch = t[f'batch_evaluate_contract_workers_{a.workers}'] / a.paths
    t['audit_replay_per_path'] = per_audit
    if a.attribution_groups:
        s = clock()
        att = attribute_dated(v, shipped_timing(v, lag), GROUPS[:a.attribution_groups], b, rs,
                              conv(*ALL), settings=dict(bootstrap_resamples=200),
                              workers=a.workers)
        t[f'attribution_{a.attribution_groups}_groups'] = clock() - s
        t['attribution_status'] = att['status']
    out = dict(
        configuration=dict(paths=a.paths, horizon='2027-01-01..2034-01-01 (7 years)',
                           facilities=3, ledger_period_months=a.ledger, workers=a.workers,
                           anchor=a.anchor, repetitions=1,
                           contract='shipped three-facility structure, revolver not renewed'),
        environment=dict(python=sys.version.split()[0], numpy=numpy.__version__,
                         platform=platform.platform(), cpu_count=os.cpu_count(),
                         processor=platform.processor() or platform.machine()),
        seconds={k: (round(x, 4) if isinstance(x, float) else x) for k, x in t.items()},
        audit_overhead_ratio=round(per_audit / per_batch, 2) if per_batch else None,
        status_counts=rep['status_counts'], comparison_completed=cmp_ok,
        peak_memory=maxrss())
    text = json.dumps(out, indent=1)
    print(text)
    if a.out:
        Path(a.out).write_text(text)


if __name__ == '__main__':
    main()
