# V0.7 covenant risk (CV5, CV7, CV8) — validation report

Software and financial validation only. Not empirical calibration; synthetic data only. All
frequencies are model-implied on synthetic scenario paths, not calibrated probabilities.

## 1. Checkpoints and CI (branch dev/v0.7-covenant-risk, GitHub Actions on the exact head)

| Checkpoint | Commit | Tests added | Suite on CI (3.10 / 3.12 / 3.13 / clean install; 47 optional skips) | Workspace |
|---|---|---|---|---|
| N1 revolver measurement v3, package v2, migration | 16caf85 | 11 | 971 | 140 |
| N2 springing activation, minimum liquidity | 8bf275d | 18 | 989 | 140 |
| N3 aggregate report and estimands | ca0c77b | 9 | 998 | 140 |
| N4 timing, headroom, cure/rights, joint tables | 83f2ffe | 9 | 1007 | 140 |
| N5 immutable reports and exports | 61ae699 | 6 | 1013 | 140 |
| N6 paired comparison | 143cf03 | 9 | 1022 | 140 |
| N7 exact Shapley attribution | 093676b | 9 | 1031 | 140 |

Baseline before the tranche: 960 tests (main 2a7c56a). Final-head CI is recorded in the PR.

## 2. What the unit tests establish

- **Revolver measurement (N1):** ordinary commitment, draws and repayments; closure and maturity
  (commitment zero afterwards); supported replacement (commitment from the closing state) and
  unsupported reconstruction (never inferred); zero commitment with zero and positive drawn;
  unknown revolver selection; missing inputs; same-date draws and repayments; a draw above the
  commitment refuses the measurement set; F2 limits refused; old-schema (`-2`) migration and
  restore; tampered measurement documents refused; v1 package fingerprints unchanged.
- **Springing and liquidity (N2):** exact threshold, strict vs inclusive operator (decimal
  comparison), bound snapshot vs later live balances, deactivation with an open breach (persists),
  cure by deactivation only when stated and before determination, same-day ordering, unknown
  activation (undetermined EoD), restricted liquidity excluded, unsupported limits refused, zero
  commitment; financial identity bit-for-bit.
- **Report (N3):** twelve reference cases of K+/K−/U/NAR with an independent reference
  calculation of all three estimands; G16 (all unknown); 30/50/20 mix; undefined conditional,
  not-applicable and refused at-risk estimands; scope labels.
- **Detail (N4):** timing exact/interval/bounded/unavailable, lead-time ordering, censoring, stress
  durations; exact vs upper-bound headroom never pooled; no cross-metric pooling; joint tables
  reconcile to the outcome set; PD/EAD/LGD/EL embedded unchanged.
- **Exports (N5):** round trip; self-rehashed altered report fails re-derivation; cross-package
  substitution; missing and duplicate records; CSV reconciliation; completeness labels.
- **Comparison (N6):** refusals for different path sets, financing economics, horizons,
  unverified records, unsupported metric comparisons and unexecuted covenants; whole-horizon
  label for different calendars; paired vs marginal bounds; migration tables reconcile; no point
  difference with unknowns; financial identity without a manufactured zero.
- **Attribution (N7):** one group; independent groups with genuine zeros; interacting springing
  terms; exact efficiency; group-order invariance and reproducibility (identical fingerprints);
  no-effect group; unknown coalition refuses only the affected output; invalid coalition package;
  test-frequency change refused; profile change refuses headroom for that covenant only;
  budget exhaustion; overlapping (including notice set by two operations), contradictory,
  undocumented multi-change and unsupported groups; wrong baseline package; financial attribution
  exactly zero.

## 3. Focused seeded campaign

`python validation/covenant_risk_campaign.py` (defaults: 24 configurations × 200 paths, seed 75,
2 workers). Local run 2026-12-15, Python 3.13.18, Linux, 2 CPUs: **24/24 configurations, 0
problems, 717.8 s.** Output: `outputs/validation/covenant_risk_campaign.json` (not committed).

Each configuration varies scenario (base/downside/severe), horizon (2030/2032/2034), volatility
(3 deterministic configurations), opening EBITDA history, structure (base, fast amortization,
large revolver, expensive debt), reporting lag (30/45/60), and a pair of v2 packages A/B with a
springing leverage covenant (trigger 10–50%, `>` or `>=`), plain leverage, interest coverage,
minimum liquidity (restricted or unrestricted undrawn), three breach-clause variants and random
accepted notice inputs.

Checks per configuration: financial identity (plain engine = A = B); report build and
byte-identical re-derivation; path CSV re-derivation; K identity of every estimand; joint-table and
paired-bound reconciliation (assertions inside the code); structural invariance; exact Shapley of
a two-group change (efficiency exact or explicit refusal; coalitions keep the outcome set);
worker determinism (1 vs 2 workers, 6 configurations); adversarial cross-path record swap and
cross-package report (48 attacks, all refused).

Coverage reached (counts over all paths and tests):

| Situation | Count |
|---|---|
| paths performing / defaulted / refused by the engine | 2346 / 2406 / 48 |
| tests PASS / FAIL / NOT_TESTABLE / INACTIVE / CENSORED | 111044 / 69899 / 12256 / 47249 / 110976 |
| springing tests active / inactive | 12863 / 47249 |
| contractual EoD with financial default / without | 5733 / 3725 |
| financial default before the EoD determination | 45 |
| episodes with unknown notice | 2851 |
| estimands complete / bounded | 803 / 205 |
| attribution outputs attributed / refused | 450 / 150 |
| comparisons on identical test universes | 96 |

## 4. Demonstration

`examples/covenant_risk_demo.py` — 1,000 paths by default. Re-run after the RISK-R01..R04
corrections (2026-12-15, 2 workers, 2 CPUs): engine 18.7 s, observing A and B 95.5 s, reports
and comparison 16.1 s, attribution (32 + 16 coalitions, now also re-derived and verified against
the verified alternative observations) 700.4 s, total 2,047 s (re-run again after the residual
corrections; only report fingerprints and timings changed). The demonstration verifies the
report, the comparison and the attribution by re-derivation. Output:
`examples/covenant_risk_demo_output.txt` (from a single run; determinism is covered by the
regression tests, not re-measured here).

## 4a. Review corrections (RISK-R01..R04)

Targeted regression tests (the broad 4,800-path campaign was not repeated; a 2-configuration, 30-path smoke run of the campaign and a 40-path run of the demonstration confirmed the changed APIs):

- **R01** `tests/test_risk_r01_trust.py`: forged-but-rehashed records (direct, trusted manifest), public derived-observation escalation, refused-path reconstruction, private copies of inputs/bindings, missing/extra/reordered measurements, schema and content identities, genuine manifest restoration and coalition derivation.
- **R02** `tests/test_risk_r02_population.py`: reference per-date reconciliation with absent, inactive, undetermined and censored paths; scope labels; engine-level financially refused paths; per-date comparison bounds; resolved-basis comparison; right-specific counterexample (fails on the previous monitor).
- **R03** `tests/test_risk_r03_timing.py`: exact / interval / bounded / unavailable endpoints, bracketed closed-episode duration, uncertain ordering, export columns, overflow-safe paired deltas, quantile validation.
- **R04** `tests/test_risk_r04_attribution.py`: baseline notice inputs, empty-coalition identity, alternative-endpoint identity, forged envelopes, comparison re-derivation, incompatible definitions, refused populations without manufactured zeros, shape and budget validation.

## 4b. Residual corrections (RISK-R02b/R03b/R04b)

`tests/test_risk_residual.py` (18 tests, no campaign rerun): coverage versus outcome completeness (all rows present but unknown failure; known non-failure with unknown activation; absent paths); unknown-EoD precedence with a later censored episode and its control; a real undetermined-recovery fixture (`default_recovery_undetermined`, test helper `with_undetermined_recovery`) with defined PD and conditional EAD, undefined total EAD and EL, zero attribution only for defined metrics; positive defined-metric assertions on a complete population; Shapley overflow (exact values kept, `float_representable` false, no NaN/infinity, re-derivation still verifies); unsupported quantile-method labels refused and independently supplied configurations verified.

## 5. Limitations

- Undetermined springing activation and refused or not-applicable at-risk estimands did not
  arise in the stochastic campaign; they are covered by unit tests only.
- The campaign attributes only threshold and springing-trigger groups; clock and profile groups
  are covered by unit tests and the demonstration.
- Paired aggregate bounds equal the marginal bounds by construction (independent per-path
  intervals); per-path information appears in the migration tables.
- The median exact path-minimum headroom is refused whenever any path lacks an active,
  determined test (common for springing covenants).
- Notice, cure and rights preconditions are not modelled beyond stated inputs; no cure is
  exercised, no consequence executed.
- 200 paths per configuration and 1,000 in the demo are software-validation sizes; nothing here
  estimates real-world frequencies.
