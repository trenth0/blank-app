"""Measured cold/warm timings of the integrated workspace analysis (CV11 W2).

Drives the SAME service API as the interface (`WorkspaceSession.execute`) on the synthetic
Covenant Comparison example and records wall time plus the ACTUAL backend service calls of
every scenario. Seeds are fixed, so paths and results are reproducible; timings are
machine-dependent (see the environment block of the output).

Usage: python examples/covenant_workspace_benchmark.py [paths] [workers] [output.json]
"""
import json
import os
import platform
import resource
import sys
import time
import tracemalloc

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from workspace.state import WorkspaceSession  # noqa: E402


def timed(s, label, fn=None):
    s.engine.reset_counters()
    t = time.perf_counter()
    (fn or s.execute)()
    dt = time.perf_counter() - t
    c = s.engine.counters()
    return dict(scenario=label, seconds=round(dt, 2), calls=c['calls'],
                hits={k: v['hits'] for k, v in c['layers'].items() if v['hits']},
                misses={k: v['misses'] for k, v in c['layers'].items() if v['misses']})


def fresh(paths, workers, exclude=False):
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=paths, workers=workers)
    s.cov_excluded = exclude
    for side in 'AB':
        s.cov.confirm(side, 'benchmark')
    return s


def main(paths=200, workers=1, out=None):
    rows = []
    # financial only (identical financing: one dated-engine run)
    s = fresh(paths, workers, exclude=True)
    rows.append(timed(s, 'financial only, cold (paths + engine + risk + comparison)'))
    rows.append(timed(s, 'financial only, warm re-run (nothing changed)'))
    # integrated (timed WITHOUT memory tracing, which slows the run several-fold)
    s = fresh(paths, workers)
    rows.append(timed(s, 'integrated, cold (paths + engine + measurements + 2 packages + '
                         'reports + comparison)'))
    rss = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1e3, 1)
    # memory: a separate traced pass on an identical session
    tracemalloc.start()
    m = fresh(paths, workers)
    m.execute()
    cur, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    mem = dict(traced_current_mb=round(cur / 1e6, 1), traced_peak_mb=round(peak / 1e6, 1),
               max_rss_mb_after_timed_cold_run=rss,
               retained_measurement_sets=m.engine.disclosure()['retained_measurement_sets'])
    del m
    rows.append(timed(s, 'integrated, warm re-run (nothing changed)'))
    s.cov.covenant('B', 'ICR')['threshold']['schedule'][0]['value'] = 0.95
    s.cov.confirm('B', 'benchmark')
    rows.append(timed(s, 'covenant-only edit (Package B threshold)'))
    s.cov.set_notice('B', 'ICR', 'unknown')
    s.cov.confirm('B', 'benchmark')
    rows.append(timed(s, 'notice-input edit (Package B)'))
    s.settings['seed'] += 1
    rows.append(timed(s, 'stochastic change (new seed): everything recomputed'))
    s.deal_b['facilities'][0]['commitment'] = 40.0
    rows.append(timed(s, 'financing change in B (paths preserved; both contracts differ)'))
    result = dict(
        paths=paths, workers=workers, memory=mem, scenarios=rows,
        environment=dict(python=platform.python_version(), machine=platform.machine(),
                         cpus=os.cpu_count()),
        note='Wall-clock seconds on this machine; service-call counts are exact. Memory is '
             'measured in a separate traced pass (tracemalloc: current and peak traced Python '
             'allocations) plus the process max RSS of the timed run.')
    text = json.dumps(result, indent=1)
    if out:
        with open(out, 'w') as f:
            f.write(text)
    print(text)


if __name__ == '__main__':
    a = sys.argv[1:]
    main(int(a[0]) if a else 200, int(a[1]) if len(a) > 1 else 1, a[2] if len(a) > 2 else None)
