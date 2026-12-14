# V065-TIME tranche III benchmarks (T7b)

Measured with `benchmarks/dated_bench.py`; raw JSON in `benchmarks/results/`. **One repetition each** (no averaging): treat as indicative. Synthetic data only.

**Environment:** Linux x86_64 cloud workspace, 2 CPUs, Python 3.13.18, NumPy 2.5.3. **Configuration:** shipped three-facility structure (revolver set not to renew, so the 7-year horizon does not trigger the approved maturity-funding refusal on every path), downside anchor, horizon 2027-01-01 to 2034-01-01 (7 fiscal years), quarterly contract clocks, ledger period 3 months (quarterly) or 1 month (monthly), 12-month recovery delay, 10% discount view, 1,000 bootstrap resamples.

## Measured

| Paths | Ledger | Workers | Annual paths | Subannual | Feeds | Ledger (1 proc) | Outcome+recovery | Batch evaluate | Risk aggregation | Comparison | Audit replay / path | Peak RSS |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 100 | quarterly | 1 | 0.01 s | 0.06 s | 0.54 s | 1.06 s | 0.04 s | 1.25 s | 0.03 s | 0.01 s | 14 ms (1.1x batch) | 68 MB |
| 1,000 | quarterly | 1 | 0.01 s | 0.33 s | 6.58 s | 12.93 s | 0.42 s | 11.92 s | 0.12 s | 0.13 s | 14 ms | 293 MB |
| 1,000 | quarterly | 2 | 0.01 s | 0.35 s | 6.38 s | 12.57 s | 0.44 s | 6.63 s | 0.14 s | 0.16 s | 18 ms | 302 MB |
| 1,000 | monthly | 1 | 0.01 s | 0.28 s | 5.72 s | 15.78 s | 0.46 s | 15.48 s | 0.08 s | 0.14 s | 20 ms | 320 MB |
| 10,000 | quarterly | 1 | 0.05 s | 4.26 s | feeds + batch evaluate: **178.5 s** (no feed cache) | | | | 0.97 s | – | – | 425 MB |
| 10,000 | monthly | 2 | 0.05 s | 3.98 s | feeds + batch evaluate: **104.6 s** (no feed cache) | | | | 0.96 s | – | – | 521 MB |

"Batch evaluate" = ledger + outcome + recovery for every path (feeds already cached), audit off. The 10,000-path runs use `--large` (no feed cache: bounded memory; comparison and audit not repeated).

**Attribution.** Exact Shapley, 2 groups (4 executed contracts), 100 paths quarterly, 1 worker: 4.2 s. **Six groups (64 executed contracts), 100 paths, monthly, 2 workers: 51.9 s, peak RSS 156 MB** (status exact_shapley).

## Against the architecture targets

| Target | Measured / estimate | Status |
|---|---|---|
| Quarterly, 10,000 paths, 7 years, 3 facilities, ≈60 s on one process | **measured 182.8 s** (4.3 s paths + 178.5 s feeds and execution + 1.0 s risk) | **not met (about 3x)** |
| Monthly, same, ≈180 s on one process | **estimate ≈210 s** (from 1,000 paths: 21.2 s); measured 108.5 s with 2 workers | **not met on one process (estimate)**; met with 2 workers |
| Deterministic agreement across worker counts | identical fingerprints for 1, 2 and 4 workers (tests) | met |
| Six-group monthly Shapley ≤ ≈100 min on two workers (10,000 paths) | **estimate ≈112 min** = 64 × 104.6 s (measured 10,000-path monthly 2-worker evaluation); measured 51.9 s at 100 paths | **not measured at 10,000 paths; estimate slightly above target** |
| Peak memory incl. the 64-subset case | 156 MB at 100 paths (measured); 10,000-path 64-subset not measured (each subset is evaluated and reduced to loss vectors; feed cache off keeps ≈0.5 GB per evaluation; vectors ≈ 64 × 2 × 10,000 floats) | partially measured |

## Outstanding measurements (not claimed)

- 10,000-path single-process monthly run (estimated above, not measured).
- 10,000-path six-group Shapley (estimated, not measured; about two hours on this workspace).
- Repetitions and variance of timings; other hardware.

## Where the time goes (profile, 50 paths)

The dated ledger itself (event processing, taxes, LTM snapshots) dominates; feeds (monthly allocation with exact fractions and its fingerprint) are about a third of the total in no-cache mode. Identity-preserving improvements already made are listed in METHODOLOGY §18.5. Further speed-ups (for example vectorizing feed construction or reducing per-event bookkeeping) were not attempted in this tranche to avoid changing verified financial code close to the deadline.


## Owner decision and correction cycle 1

The owner accepted the documented performance shortfalls and outstanding measurements as a temporary exception for V0.6.5 (DECISIONS.md); further optimization is deferred until after the 2026-12-16 deliverable. Correction cycle 1 (TIII-R01 to R03) adds 25 regression tests (tests/test_dated_tiii_fixes.py: population immutability and batch binding, substituted feeds, stale recovery settings, wrong-grid tax allocation, overlapping attribution groups, strict alternative identity, comparison label and population checks). These are source-level tests and independent CI, not institutional validation.
