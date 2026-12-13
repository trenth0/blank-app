# V0.6 validation (V0.6.6)

All results are synthetic, model-implied, uncalibrated and horizon-limited.

## Reference implementation and randomized cases

- `tests/comparison_reference.py` is an independent plain-loop implementation of the migration table, ΔEL, ΔPD, the path-level decomposition with its exposure/LGD split, the paired SE, and the **closed-form** 3-factor Shapley split.
- `tests/test_comparison_validation.py` compares it with the library:
  - on **250 randomized synthetic comparison pairs** (random horizons, path counts, default years, EADs including 0, losses and lender shares; both directions);
  - on **engine pairs** for 3 anchors × 2 structures × 2 alternatives.
- Every count matches exactly, and every amount matches to a relative 1e-10.
- The same tests check antisymmetry (Δ(A,B) = −Δ(B,A), with the migration table transposed), the migration identities, and that a multi-alternative run equals independent pairwise runs.
- Hand-calculated reference cases R1–R8 of docs/V06_COMPARISON_PROPOSAL.md are in `test_comparison_core.py` (R1, R3, R5, R6, R8), `test_comparison_attribution.py` (R2, R7) and `test_comparison_core.py`/`test_review_v05.py` (R4 refusals).

## Newcombe interval (V6-D3)

- Published values reproduced:
  - CAMIS / PHUSE paired-proportion example (r, s, t, u = 20, 15, 6, 5): **0.002602 to 0.369943**;
  - R package ratesci `moverpairci(x = c(1, 1, 7, 12), type = "wilson", corc = TRUE)`: **−0.5069 to −0.0256**. The same data without the φ correction gives −0.5017 to −0.0361, which checks the non-zero φ term.
- 300 random tables match a separate implementation.
- Required cases tested: no discordant paths, one-directional migration, balanced migration, rare defaults, identical and deterministic outcomes.

## Seeded coverage experiments (`validation/coverage_v06.py`)

**Populations.** Paired populations with known truth: U ~ U(0,1); A = 1{U < pA}; B = 1{U < pB}; severity S ~ Exp(50); L_A = S·A; L_B = k·S·B. Then ΔEL = 50(k·pB − pA) and ΔPD = pB − pA.

**Settings.** 2,000 replications for the normal and Newcombe intervals; 300 for the bootstrap (200 resamples each). Seed 7. Coverage is shown ± its Monte Carlo SE (m = replications with an interval).

| Population | N | true ΔEL | true ΔPD | ΔEL normal | ΔEL paired bootstrap | ΔPD Newcombe | normal interval produced |
|---|---|---|---|---|---|---|---|
| regular | 2000 | 5.700 | 0.0600 | 93.7% ± 0.5 (m=2000) | 94.3% ± 1.3 (m=300) | 95.7% ± 0.5 (m=2000) | 100% |
| regular, small sample | 500 | 5.700 | 0.0600 | 92.0% ± 0.6 (m=2000) | 92.3% ± 1.5 (m=300) | 95.8% ± 0.4 (m=2000) | 100% |
| rare events | 2000 | 0.125 | 0.0020 | 100% (m=3) | 80.7% ± 2.3 (m=300) | 99.8% ± 0.1 (m=2000) | 0.1% |
| degenerate (identical) | 500 | 0 | 0 | no interval | 100% (zero width, flagged) | 100% (m=2000) | 0% |

**Reading.**
- In the regular population the 93–97% diagnostic is met. It is the only asserted case: `test_comparison_validation` uses another seed and 600 replications, within 3.5 MC SE.
- The normal ΔEL interval **under-covers in the small sample** (about 92%). The per-path loss differences are strongly skewed (mostly zeros plus exponential tails). A separate check shows convergence towards 95% as N grows (about 93%/94% at N = 500, 94%/95% at 2,000, 94.5%/95.2% at 8,000 for two seeds). This is reported, not tuned.
- With **rare events** the normal interval is correctly withheld (fewer than 20 changed paths) in 99.9% of replications.
  - The paired bootstrap under-covers (about 81%) and is flagged `unreliable_few_changed_paths` in exactly these cases.
  - Newcombe is conservative.
- In the **degenerate** population no normal interval is produced. The zero-width bootstrap interval is flagged `zero_width_not_certainty`. Newcombe's interval for identical outcomes is wide and covers 0.

## Mutation testing

`validation/compare_mutations.py`: **21/21** planted defects detected, including:
- wrong paired SE; the ≥ 20 rule ignored;
- no φ correction; marginal-Wilson differences in place of Newcombe; a symmetric upper bound;
- broken bootstrap pairing; Bonferroni ignored;
- floor in place of ceiling for the tail;
- a ΔPD sign error; swapped timing;
- avoided-effect and exposure-split errors; a wrong Shapley weight;
- attribution eligibility ignored; partial scope dropped;
- infeasible subsets skipped; dependencies acknowledged; reproduction check skipped; conflicting groups allowed;
- the document fingerprint check disabled.

Two gaps were found and closed with new tests: the sign of the lender-frequency Δ, and a recomputation of the paired bootstrap from shared indices. The first bootstrap mutation was harmless (rolling indices within a resample leaves its sum unchanged) and was replaced. The V0.5 harnesses still detect 44/44 (risk) and 29/29 (contracts).

## Demonstration (`examples/compare/demo.py`, 10,000 paths, downside anchor, seed 20261212)

| Alternative | Kind | Lender ΔEL (paired SE; independent SE) | 95% normal | Borrower ΔPD (Newcombe 95%) | Shows |
|---|---|---|---|---|---|
| second lien pari passu in recovery | pure_contract | +3.7320 (0.0044; 0.0161) | 3.7234 to 3.7405 | 0.0000 (−0.0004 to 0.0004); 0 new, 0 avoided | identical PD by construction, different EL: all an LGD effect |
| first-lien amortization 5% | pure_contract | −0.1788 (0.0060; 0.0149) | −0.1905 to −0.1671 | +0.0005 (−0.0001 to 0.0012); 6 new, 1 avoided | lender loss down while borrower PD does not fall |
| package (spread + amortization + no sweep) | pure_contract | −0.0083 (0.0061; 0.0147) | −0.0203 to 0.0036 | +0.0008 (0.0002 to 0.0016) | offsetting provisions. Shapley: spread +0.188, amortization −0.217, no sweep +0.021 (sum = total). Pairwise interactions: −0.036 (spread×amortization), −0.004 (spread×no sweep), −0.043 (amortization×no sweep) |
| first-lien upsize +20 with reconciled opening cash | contract_and_economic_input | +1.0729 (0.0066; 0.0185) | 1.0599 to 1.0859 | +0.0004 (−0.0002 to 0.0011) | combined effect, never attributed to the contract alone |

Refusals demonstrated:
- the upsize without a resolved sources-and-uses dependency cannot be attributed (V6-D10);
- a path set with another seed cannot be paired (V6-D4).

On this stressed anchor nearly every path defaults, so default-incidence effects are small and the comparisons are dominated by severity. Run time is about 73 seconds, including 8 attribution evaluations.

## Correction cycle 1 (review of 43b62f5: V06-R01, V06-R02, V06-R03)

Targeted validation only; the large coverage campaign and demo numbers are unaffected (no estimator, interval or decomposition changed; the shared-index bootstrap and Newcombe code paths are untouched for non-identical stochastic comparisons).
- `tests/test_comparison_review1.py` (35 tests): same-terms subsets with valid, absent and wrong-fingerprint dependency resolutions (both group orders); a cached evaluation refused for another version; the full alternative required to be executable, same contract id, same scope and same documented dependency basis; attribution attachment refused for an unrelated attribution, swapped baseline/alternative, other path set, other economic inputs, same-id other contract, other settings, other acknowledgement, edited or non-reconciling results, and CLI mismatched groups; deterministic nonzero change, identical configuration on stochastic paths (alone and next to a changed alternative), zero observed stochastic differences, rare increases with many decreases, and N = 1. Independent plain-Python references re-compute the attribution totals, the Shapley sum, the increase/decrease counts and the mean.
- `validation/compare_mutations.py new`: 21 planted defects for these findings (terms-only cache identity, evaluation check disabled, alternative-executability/identity/dependency checks disabled, attachment check disabled, each binding element removed, reconciliation disabled, each special-case state and flag disabled) are all detected. A mutation of the economic-input element of the cache key was removed as an equivalent mutant: the cache is local to one call on one path set, and the economic inputs are bound by the gate, the evaluation check and the attachment check, each separately tested. The first run left one binding survivor (baseline economic-input check, masked by the alternative check); the test now asserts both messages.
- Tests: 391 -> 426 (Python 3.10, 3.12, 3.13).

## Correction cycle 2 (review of f3a8096: V06-R04)

`tests/test_comparison_conflicts.py` (10 tests): the review's spread-reset example in both group orders (the reset group has an empty net difference, yet the orders give 7% and the original), a whole-interest replacement against a child spread edit in both orders, a group infeasible on its own that overlaps another group, covenant add/threshold/remove targets, `replace_structure`, a disjoint control in both orders with order-independent totals, dependency resolutions not treated as writes, overlapping edits combined into one documented group, and the disjoint-but-infeasible subset (R7) still reported. `compare_mutations.py new`: 6 further planted defects (typed layer disabled, only the last change inspected, equality instead of parent/descendant overlap, resolutions as blanket writes, replace_structure ignored, missing field not widened) all detected; one survivor on the first run (widening of a missing field) closed by a test. Tests: 426 -> 436. No coverage or demo rerun: no estimator changed.
