"""WS-CV-R04 retention benchmark (synthetic data only).

Runs repeated-seed and two-contract (changing Deal B financing) covenant analyses at a small
path count and reports the unique verified measurement populations actually retained, the
traced Python memory and the process RSS after each run, with and without the dependent
eviction, so the effect of the correction is measured, not assumed.

    python examples/covenant_workspace_retention_benchmark.py [paths] [out.json]
"""
import gc
import json
import resource
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workspace import cov_engine                       # noqa: E402
from workspace.state import WorkspaceSession           # noqa: E402


def rss_mb():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def scenario(kind, n, dependent_eviction):
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=n)
    if kind == 'two_contract':
        s.deal_b['facilities'][0]['commitment'] = 40.0
    for side in 'AB':
        s.cov.confirm(side, 'benchmark')
    if not dependent_eviction:
        s.engine.layers['measurement'].on_evict = None      # the pre-correction behaviour
    rows = []
    tracemalloc.start()
    for i in range(3):
        if kind == 'repeated_seed':
            s.settings['seed'] = 5000 + i
        else:
            s.deal_b['facilities'][0]['commitment'] = 40.0 + 5 * i
        t = time.perf_counter()
        s.execute()
        sec = time.perf_counter() - t
        gc.collect()
        d = s.engine.disclosure([x['obs'] for x in s.cov_run.sides.values()])
        cur, peak = tracemalloc.get_traced_memory()
        rows.append(dict(run=i + 1, seconds=round(sec, 1), mode=s.cov_run.mode,
                         retained_populations=d['retained_populations'],
                         retained_measurement_sets=d['retained_measurement_sets'],
                         estimated_mb=d['estimated_mb'], traced_current_mb=round(cur / 2**20, 1),
                         traced_peak_mb=round(peak / 2**20, 1), max_rss_mb=round(rss_mb(), 0),
                         observation_entries=d['observation_entries']))
    tracemalloc.stop()
    return rows


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 100
    out = dict(paths=n, limit=cov_engine.LIMITS['measurement'],
               prototype_path_ceiling=cov_engine.COV_PATH_LIMIT, results={})
    for kind in ('repeated_seed', 'two_contract'):
        for dep in (True, False):
            name = f'{kind}/{"with" if dep else "without"}_dependent_eviction'
            out['results'][name] = scenario(kind, n, dep)
            print(name, [(r['retained_populations'], r['traced_current_mb'])
                         for r in out['results'][name]], flush=True)
    path = sys.argv[2] if len(sys.argv) > 2 else None
    if path:
        Path(path).write_text(json.dumps(out, indent=2))


if __name__ == '__main__':
    main()
