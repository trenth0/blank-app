# Benchmarks

## V04-PATHS: path generation vs deterministic evaluation

These are measured locally by running `python benchmarks/benchmark_paths.py` in the development environment below, once per size. They are wall-clock times and will vary by machine; they are not CI results.

- **Environment:** Python 3.13.18, NumPy 2.5.3, Linux-6.18.44-fc-v1607-x86_64-with-glibc2.39 (x86_64), 2 CPU cores.
- **Inputs:** `assumptions.json` (7-year horizon); `examples/simulation_example.json` (anchor scenario `base`, seed 20261212).
- **Evaluation:** every path through the V0.3 engine under the shipped financing structure, with reconciliation checks. Every path reconciled.

| Paths | Generate (s) | Diagnostics (s) | Save (s) | Load + verify (s) | Files on disk | Evaluate all paths (s) | Evaluate per path (ms) |
|---|---|---|---|---|---|---|---|
| 100 | 0.0063 | 0.0151 | 0.0095 | 0.0021 | 0.08 MB | 0.069 | 0.686 |
| 1,000 | 0.0026 | 0.0130 | 0.0164 | 0.0056 | 0.61 MB | 0.662 | 0.662 |
| 10,000 | 0.0232 | 0.0339 | 0.1384 | 0.0464 | 5.89 MB | 6.657 | 0.666 |

**Observations.**
- Generation is vectorised and takes a small fraction of a second even for 10,000 paths. The 100-path time is dominated by one-off start-up costs.
- Evaluating paths through the deterministic V0.3 engine, which is pure Python, one path at a time, takes about 0.67 ms per path, so 10,000 paths take about 6.7 seconds.
- Evaluation is therefore the cost to watch when V05-RISK and V06-COMPARE run several financing structures over the same saved paths. No optimisation was made in V04-PATHS.

**Not measured:** any risk aggregation, which isn't implemented. The benchmark deliberately reports no default counts.

**Independent CI.** The `Tests` workflow runs the full suite and a 100-path smoke run on GitHub-hosted runners; it does not run this benchmark. CI results, when available, are recorded separately in the pull request.
