# Covenant workspace performance (CV11)

All figures are **measured** on the development container (2 CPU cores, no GPU, Python 3.13) with `examples/covenant_workspace_benchmark.py [paths] [workers] [out.json]` on the synthetic Covenant Comparison example, through the same service entry point as the interface (`WorkspaceSession.execute`). Raw results: `docs/benchmarks/covenant_workspace_quick.json` and `..._standard.json`. Timings are machine-dependent; memory is the Python-traced peak (separate pass, because tracing slows the timed pass) and the process maximum RSS. Detailed mode (10,000 paths) was **not** benchmarked for covenants: the measured memory footprint makes it impractical, so covenant analysis refuses more than 2,000 paths (disclosed limit) while the financial analysis is unchanged.

## Cold and warm runs

| Scenario | Quick: 200 paths, 1 worker | Standard: 1,000 paths, 2 workers |
|---|---|---|
| Financial analysis only, cold | 3.4 s | 11.0 s |
| Integrated (financial + covenants), cold | 14.0 s | 65.4 s |
| Warm re-run, nothing changed (identity-bound caches) | 0.13 s | 0.65 s |
| Covenant-only edit (new package terms) | 4.15 s | 20.4 s |
| Notice-input edit | 4.67 s | 18.8 s |
| New seed (new paths, everything downstream) | 15.1 s | 68.5 s |
| Financing change in Deal B (second dated-engine pass) | 10.9 s | 42.6 s |

Memory (traced): Quick peak 186 MB with 200 retained measurement sets; Standard current 652 MB, peak 927 MB, maximum RSS 1,153 MB (about 0.65 MB per path per contract).

## Actual backend service calls (from the engine counters)

| Scenario | dated_engine | measurement_derivation | derived_observations | report | comparison |
|---|---|---|---|---|---|
| Integrated cold, identical financing | 1 | 1 | 1 | 2 | 1 |
| Warm re-run | 0 | 0 | 0 | 0 | 0 |
| Covenant-only edit (Package B) | 0 | 0 | 1 | 1 | 1 |
| Notice-input edit (Package B) | 0 | 0 | 1 | 1 | 1 |
| New seed | 1 | 1 | 1 | 2 | 1 |
| Different financing (cold, test-asserted) | 2 | 2 | 0 | 2 | 0 (refused) |

The covenant-only and notice edits reuse the verified paths, outcomes and measurement sets (no dated-engine call); only the derived observation, one report and the comparison are recomputed (counters from the benchmark JSON). `tests/test_cov_ws_w7_validation.py` asserts the identical-financing, warm and different-financing counts.

## Attribution

Eight coalitions (3 groups) on 200 paths took 27.6 s in the demonstration run (`examples/covenant_workspace_demo.py`). On 1,000 paths the earlier backend demonstration took 700 s for 64 coalitions including verification (about 10 s per coalition). Attribution verification re-derives every coalition and costs about as much as the attribution itself.

## Export verification

Verification re-derives each report and path CSV and the comparison from the verified observations and is reused while the run identity is unchanged (`export_verification` counter 1 across repeated downloads). It is small next to the run (see the counters in the demonstration output).

## Memory retention (WS-CV-R04)

The verified measurement sets are the large objects. Before the correction the measurement cache was limited to 2 contexts but the observation cache (8 entries) kept references to the measurement sets of contexts the measurement layer had already evicted, so the real retained population count was larger than the disclosed limit. Now an evicted measurement context also evicts every observation derived from it, the previous covenant run is released before a new one is built, and `CovEngine.disclosure()` counts the unique measurement populations reachable from the caches and the current run.

Measured with `examples/covenant_workspace_retention_benchmark.py 40` (40 paths, three runs, traced Python memory, `docs/benchmarks/covenant_workspace_retention_40paths.json`; absolute times are inflated by tracing and are not performance figures):

| Scenario | Runs | Retained populations, with the correction | Without it (earlier behaviour) | Traced memory after run 3 (MB) with / without |
|---|---|---|---|---|
| Repeated seed (identical financing) | 3 | 1, 2, 2 | 1, 2, 3 | 52.3 / 70.5 |
| Two contracts, Deal B financing changed | 3 | 2, 2, 2 | 2, 3, 4 | 46.1 / 88.0 |

Without the correction the retained populations grow with every change; with it they are capped at the limit of 2. The process peak RSS is a high-water mark across the whole benchmark process and is not informative per scenario. A population is about 0.65 MB per path (measured earlier at 200 and 1,000 paths); the figure shown in the app is that estimate times the unique retained measurement sets, not a measurement. The 2,000-path limit is unchanged and is a disclosed prototype ceiling, not a guarantee of memory safety: up to 2 populations stay retained (about 2.6 GB at 2,000 paths by the same estimate) and a third is transiently held while a new population is being built before the oldest is evicted (about 3.9 GB), which is more than this 2-core reference machine is intended to hold, so the Standard preset (1,000 paths, measured RSS about 1.2 GB for one population) is the practical maximum here and a lower ceiling or an explicit memory budget is a candidate follow-up. 10,000-path covenant execution remains disabled.

## Not measured

Browser rendering time and memory of the Streamlit process were not benchmarked; the browser smoke test (`examples/covenant_workspace_browser_smoke.py`) checks that pages render, nothing more. No claim is made for more than two workers, other machines, or 10,000-path covenant analysis.
