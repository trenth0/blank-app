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

## V0.4.1: full verification on load, and profiling

Measured with `python benchmarks/benchmark_paths.py` on the same local environment (Python 3.13.18, NumPy 2.5.3, 2 cores), after the V0.4.1 integrity changes.

| Paths | Generate (s) | Load + full verification (s) | Evaluate all (s) | Per path (ms) |
|---|---|---|---|---|
| 100 | 0.0063 | 0.0032 | 0.071 | 0.706 |
| 1,000 | 0.0032 | 0.0083 | 0.696 | 0.696 |
| 10,000 | 0.0270 | 0.0691 | 6.741 | 0.674 |

**Verification cost.** Loading now re-validates inputs and re-derives every array, yet still takes under 0.1 s for 10,000 paths (0.046 s in V0.4 with fingerprint-only checks). `evaluate_paths()` runs full verification only at the start and end of a batch.

**Campaign throughput.** 240,000 path evaluations took 65.68 s, about 0.27 ms per path. That's faster than the 7-year shipped structure because the campaign mixes shorter horizons, fewer facilities and early defaults.

**Profile** (cProfile, 1,000 paths, shipped three-facility structure):
- about 60% of time is bookkeeping in `step_year`: repeated sums over facility cash-flow dictionaries, and building the per-facility output rows;
- about 10% is the reconciliation checks run after every path;
- generation and verification are negligible.

**Options, not implemented** (each preserves the results exactly):
1. Paths are independent, so evaluation can run in parallel across paths, for example with `multiprocessing`. This scales with cores and leaves the calculations untouched.
2. Compute totals once per year instead of re-summing.
3. Build per-facility rows only when they are exported.

Options 2–3 touch the financial engine and would need re-proving the exact V0.2/V0.3 equivalence. Recommended order: option 1 first, when V05-RISK/V06-COMPARE need many structures × 10,000 paths.

## V0.4.1 correction cycle 1: verification on construction

The same local environment and benchmark script:

| Paths | Generate, including full verification (s) | Load + verify (s) | Evaluate all (s) | Per path (ms) |
|---|---|---|---|---|
| 100 | 0.0074 | 0.0032 | 0.065 | 0.648 |
| 1,000 | 0.0052 | 0.0110 | 0.665 | 0.665 |
| 10,000 | 0.0435 | 0.0643 | 6.422 | 0.642 |

- **Constructor verification of 10,000 paths:** 0.0165 s (timeit, best of 3). This is the full re-derivation of every array plus re-validation of the inputs.
- **Each access to `arrays`** (9 new read-only headers over immutable bytes): about 4 microseconds.
- **Evaluation speed is unchanged**, because single-path evaluation still does no verification.
- **Campaign throughput** (4 campaigns, 760,848 evaluations): 287 s in total. The edge profile is slower per path because of its 12–30-year horizons and 3–8 facilities.

