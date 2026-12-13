"""Benchmark V04-PATHS: path generation vs deterministic V0.3 evaluation.

    python benchmarks/benchmark_paths.py [--sizes 100 1000 10000] [--output FILE]

Times (wall clock, time.perf_counter):
  generate  - generating the path set (draws, shocks, transforms, fingerprints)
  diagnose  - computing diagnostics
  save_load - saving to a temporary directory and loading with verification
  evaluate  - running every path through the V0.3 engine under the shipped
              financing structure, with reconciliation checks

Reports runtimes and the environment only. It deliberately does not count
defaults or compute any risk statistic (not approved before V05-RISK).
"""
import argparse
import json
import platform
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from credit_engine import load_assumptions  # noqa: E402
from credit_engine.paths import compute_diagnostics, evaluate_path, generate, load  # noqa: E402


def timed(fn):
    start = time.perf_counter()
    value = fn()
    return value, time.perf_counter() - start


def run(sizes):
    a = load_assumptions(ROOT / 'assumptions.json')
    settings = json.loads((ROOT / 'examples' / 'simulation_example.json').read_text())
    results = []
    for n in sizes:
        cfg = dict(settings, path_count=n)
        path_set, t_gen = timed(lambda: generate(a, cfg))
        diagnostics, t_diag = timed(lambda: compute_diagnostics(path_set))
        with tempfile.TemporaryDirectory() as tmp:
            _, t_save = timed(lambda: path_set.save(tmp, diagnostics=diagnostics))
            loaded, t_load = timed(lambda: load(tmp))
            size = sum(p.stat().st_size for p in Path(tmp).iterdir())

        def evaluate_all():
            for pid in loaded.path_ids:
                evaluate_path(loaded, pid, a['financing'])  # raises if not reconciled
            return len(loaded)

        evaluated, t_eval = timed(evaluate_all)
        results.append(dict(paths=n, forecast_years=a['forecast_years'],
                            generate_seconds=round(t_gen, 4), diagnose_seconds=round(t_diag, 4),
                            save_seconds=round(t_save, 4), load_verify_seconds=round(t_load, 4),
                            saved_bytes=size, evaluate_seconds=round(t_eval, 3),
                            evaluate_ms_per_path=round(1000 * t_eval / evaluated, 3),
                            all_paths_reconciled=True))
        print(json.dumps(results[-1]), flush=True)
    return dict(environment=dict(python=sys.version.split()[0], numpy=np.__version__,
                                 platform=platform.platform(), processor=platform.machine()),
                note='Wall-clock timings on the environment above; single run each.',
                results=results)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sizes', type=int, nargs='+', default=[100, 1000, 10000])
    parser.add_argument('--output')
    args = parser.parse_args()
    report = run(args.sizes)
    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report['environment']))


if __name__ == '__main__':
    main()
