# V0.6 proposal: paired contract comparisons on identical stochastic paths

**Status: PROPOSAL FOR OWNER REVIEW — documentation and design only. Nothing here is implemented or approved.** V06-COMPARE stays **Draft** in DEVELOPMENT_QUEUE.md until the owner approves this proposal and decides the items in §11.

**Builds on:**
- V0.5 (PR #9, including the V05-R02 compatibility checks and the Block 4 outcome-boundary checks): OutcomeSet, the risk aggregation and uncertainty of METHODOLOGY §14, and `risk/compare.py` classification, as corrected for review finding V05-R02.
- The contract schema: ContractVersion, change requests and lineage.

**What it adds:** statistics on the *difference* between financing structures evaluated on the **same verified operating and market paths**.

All outputs remain **model-implied, uncalibrated and horizon-limited**. A paired difference is the model's response to a change in terms under stated synthetic assumptions. It is not a forecast of real-world risk reduction.

---

## 1. What V0.6 answers

1. **Original vs revised deal version:** how a negotiated change (spread, opening loan amount, amortisation, sweep, borrowing restriction, covenant representation…) changes default, exposure, loss and lender loss.
2. **Competing structures:** a baseline plus K alternatives, all evaluated on one verified path set. Every alternative is compared with the same baseline, on the same paths.
3. **Attribution:** how much of a total change comes from each individual contractual change, and how much from their **interaction**.

Out of scope: optimisation or search over terms (V1.2), negotiation advice, executing unsupported terms (PIK K1–K7, covenants before V0.7), new financial methodology inside the engine, and dashboard or agent implementation (V1.0/V1.1). V0.6 defines only the interface they will read.

## 2. Comparison basis and admissibility (prerequisite: V05-R02 correction)

A comparison is admissible only when every check below passes. Otherwise it is **refused** with every reason listed, never silently relabelled.

| Check | Pure contract comparison | Contract + economic input | Economic input only |
|---|---|---|---|
| Operating path arrays (`path_set_fingerprint`) | equal | equal (derived set) | equal (derived set) |
| Full path-generation inputs (`input_fingerprint`) | **equal** | may differ only via recorded derived lineage | same as left |
| Economic-input fingerprint | **equal** | differs, lineage explains how | differs |
| Ordered path ids (P000001…, same order, same N, same horizon) | equal | equal | equal |
| Engine model version, path methodology, risk methodology, outcome format | equal (else **refused**) | equal | equal |
| Contract id / terms fingerprint | terms differ | terms differ | terms equal |
| Derived-path lineage | none or identical | **required**: a verified chain links both sets to a common parent with identical arrays | required |
| Evaluation scope | reported per side | reported per side | reported per side |

**Scope rule:** if either side is a `partial_contract_illustration`, the comparison is labelled partial. The output lists each side's limitations, including when the two sides are partial for *different* reasons. A comparison where only one side executes a covenant is not possible before V0.7, so asymmetric coverage can arise only from acknowledged dependencies.

**Different contracts (contract ids differ):** allowed as "competing structures", but there is no version lineage between them, so no change-by-change attribution (§7) is possible. Only the total difference is reported.

## 3. Paired estimators

Notation: on path i, A is the baseline and B the alternative. L_i is the nominal claim loss (borrower or lender level; zero for non-default paths), D_i is the default indicator by the horizon, and N is the number of paths.

| Quantity | Estimator | Exact property |
|---|---|---|
| ΔEL | mean_i (L_i^B − L_i^A) | = EL_B − EL_A exactly (V0.5 identity per side) |
| ΔPD | (n01 − n10) / N | = PD_B − PD_A exactly |
| Δ conditional EAD, Δ LGD_EW | difference of the V0.5 ratio estimators | not paired path-by-path, because the default sets differ; see §5 |
| ΔEL by year of default, by default type | the same per-path differences restricted to cells | sums to ΔEL |
| Economic loss (F6), when enabled | the same with L_D or L_0 | both sides must use identical F6 settings, otherwise **refused** |

**Why pairing matters.** Both structures see the same shocks, so the difference has variance Var(L^A) + Var(L^B) − 2 Cov(L^A, L^B). The positive covariance removes most of the sampling noise. The output reports the paired SE, the SE that would apply to independent samples, and their ratio, so the benefit is visible and nobody mistakes an unpaired difference for a paired one.

## 4. Path-level default migration

Each path is classified by its default state under A and under B:

| | B: no default | B: default |
|---|---|---|
| **A: no default** | n00 (unchanged survivors) | n01 (**new defaults**) |
| **A: default** | n10 (**avoided defaults**) | n11 (common defaults) |

Common defaults are further split by **timing** (earlier, same year, later) and by **type** (payment ↔ maturity). Lender migration uses the same table on lender-exposed default and loss-positive events. A structure can raise one and lower the other. For example, a larger replacement participation raises lender exposure without changing borrower defaults.

**ΔPD interval (proposal):** a Newcombe hybrid-score interval for a paired difference of proportions, built from the Wilson intervals already approved for V0.5. Both n01 and n10 are always reported. If n01 + n10 < the rare-event threshold (V0.5: 20), the interval is flagged `unreliable_few_discordant_paths`. If n01 = n10 = 0, then ΔPD = 0 **exactly on this sample**, which is stated together with the limitation, not as certainty.

## 5. Decomposing ΔEL (two complementary views)

**5.1 Path-level decomposition (primary, exact and interpretable):**

ΔEL = (1/N)[ Σ_{11}(L^B − L^A) + Σ_{01} L^B − Σ_{10} L^A ]
- Σ_{11} is the **severity change on common defaults**.
- Σ_{01} L^B is the **new-default effect**.
- −Σ_{10} L^A is the **avoided-default effect**.

The common-default severity term is split exactly into exposure and LGD effects with a symmetric two-factor rule. With L = EAD × ℓ, where ℓ = 0 when EAD = 0:

  L^B − L^A = (EAD^B − EAD^A)(ℓ^A + ℓ^B)/2 + (ℓ^B − ℓ^A)(EAD^A + EAD^B)/2.

**5.2 Portfolio-level 3-factor decomposition (supplementary):**

EL = PD × conditional EAD × LGD_EW is split into PD, EAD and LGD effects by the **Shapley rule**: the average of marginal contributions over all 6 orderings. It is exact, and symmetric in the factors. It is undefined (null with reason) if either side has no defaults or zero total default exposure.

**These two views answer different questions and can have opposite signs.** In the reference example R1, the path-level exposure effect on common defaults is +0.75. The portfolio conditional-EAD effect is −1.31, because the new default has a *smaller* exposure than the average. Both are reported and labelled. Neither is called "the" EAD effect.

## 6. Distribution of incremental lender losses

The output gives the per-path ΔL_i (lender, and borrower) with:
- counts: increased, decreased, unchanged (|Δ| ≤ tolerance);
- mean and median;
- quantiles 1, 5, 25, 50, 75, 95, 99%;
- the mean of ΔL over increased paths, and over decreased paths;
- P(ΔL > 0) with a Wilson interval;
- a histogram on fixed edges;
- a tail statistic, the mean ΔL over the worst 1% of paths. It is labelled **descriptive only — not an approved risk or capital measure** (decision V6-D9).

Rare-event flags follow V0.5. When fewer than 20 paths change, quantiles and the tail statistic are flagged unreliable.

## 7. Attribution to individual contractual changes

Between two versions of the **same contract**, the change log lists the typed changes c_1…c_K (V0.4.2 change requests). For any subset S of changes, EL(S) is the EL of the baseline with exactly the changes in S applied. Every subset is built as a contract version through the same change-request machinery and evaluated on the same verified paths.

| Method | Definition | Properties | Cost |
|---|---|---|---|
| One-at-a-time (OAT) | EL({k}) − EL(∅) | simple; ignores interactions | K + 1 evaluations |
| Interaction residual | Δ_total − Σ_k OAT_k; pairwise I_jk = EL({j,k}) − EL({j}) − EL({k}) + EL(∅) | shows how much is joint | + K(K−1)/2 for the pairwise terms |
| Sequential | in change-log order | **order-dependent**: shown only to illustrate, never as attribution | K + 1 |
| **Shapley** (proposed headline for K ≤ 6) | average marginal contribution of c_k over all orderings | exact (sums to Δ_total), symmetric; a change with no effect gets 0 | 2^K evaluations (64 at K = 6, about 5–6 minutes at 10,000 paths) |

- **Isolated vs interacting changes:** a change is reported as *isolated* when all its pairwise interactions are within sampling error (paired SE). Otherwise it is *interacting*, and the output names the partners.
- **Infeasible subsets:** some subsets are not valid or supported contracts. Examples: a covenant-threshold change without the covenant addition it depends on, or an upsize that opens a sources-and-uses dependency that isn't resolved. Shapley attribution is then **undefined** (null with reason), and only OAT and the total are shown for the feasible parts. The engine never substitutes a nearby contract.
- **Uncertainty:** every attribution component is a fixed linear combination of per-path losses on the same paths. Its paired SE therefore follows from the per-path combination, at no extra resampling cost.

## 8. Uncertainty for paired statistics

- **ΔEL:** paired SE = sd(ΔL)/√N, and a normal interval when the discordant or changed-path count ≥ 20. In every case there is also a **paired bootstrap**: one set of resampled path indices is applied to A, B and all K alternatives, so comparisons stay paired inside each resample. **Proposal:** reuse the V0.5 bootstrap stream (spawn key 2) and its index draws, so each side's marginal interval equals its V0.5 single-set interval exactly. That is a testable consistency property (decision V6-D5).
- **ΔPD:** Newcombe hybrid-score interval (§4).
- **Multiple alternatives:** intervals are **marginal**, one per comparison. With K alternatives they are not simultaneous. The output states this, and an optional Bonferroni adjustment can be offered (decision V6-D7).
- **Deterministic or identical cases:** a comparison of identical terms on identical inputs is `identical`; Δ ≡ 0 by construction and is reported as such. Zero-volatility samples follow the corrected V05-R01 rule: determinism comes from the generation assumptions, never from coincident realised paths.

## 9. Standardised output interface (for the future dashboard and AI agent)

The format is `V06-COMPARISON-1` JSON, read-only for consumers. The future agent **displays and explains** these numbers. It never computes them.

```
{
 "format": "V06-COMPARISON-1", "label": "<model-implied, uncalibrated, horizon-limited>",
 "comparison": {"kind": "pure_contract | contract_and_economic_input | economic_input | competing_structures | identical",
                "scope": "complete | partial_contract_illustration", "disclosures": [ ... ]},
 "basis": {"path_set_fingerprint", "path_set_input_fingerprints": {...}, "economic_inputs": {...},
           "lineage": {...}, "path_count", "horizon_years", "versions": {engine, paths, risk, outcome_format}},
 "baseline": {"role": "baseline", "contract_id", "version", "terms_fingerprint", "version_fingerprint",
              "outcome_set_fingerprint", "scope", "scope_limitations", "summary_ref"},
 "alternatives": [ { ...same keys..., "role": "alternative",
     "deltas": {"borrower": {"expected_loss": M, "pd": M, "conditional_ead": M, "lgd_exposure_weighted": M, ...},
                "lender":   {...}},
     "migration": {"n00","n01","n10","n11","timing": {...}, "type": {...}},
     "decomposition": {"path_level": {...}, "portfolio_shapley": {...}},
     "incremental_loss_distribution": {...},
     "attribution": {"method", "components": [{"change_id","operation","target","value": M, "isolated": bool}],
                     "interaction_residual": M, "feasible": bool, "reason"} } ],
 "settings": {...}, "fingerprints": {"comparison", "risk_settings"}, "decisions_in_force": {...}
}
M = {"value": number|null, "reason": code|null, "standard_error"?, "interval"?: {"lower","upper","method","flags"}}
```

Rules: stable keys; every number is an `M` record; units in USD millions or fractions are stated in the schema document; undefined values are null with reason codes; the comparison has its own fingerprint over all inputs and outputs. The schema version changes on any breaking change.

## 10. Financial reference tests and acceptance criteria

**Reference cases (hand-calculated; numbers verified by an independent script):**

**R1, six-path paired toy** (losses in USD m; A/B default year, EAD, loss):

| Path | A | B |
|---|---|---|
| 1 | — | — |
| 2 | y2, 100, 40 | y2, 110, 55 |
| 3 | — | y3, 80, 20 |
| 4 | y1, 120, 30 | — |
| 5 | y3, 90, 0 | y2, 90, 9 |
| 6 | — | — |

- EL_A = 11.6667 and EL_B = 14.0000, so **ΔEL = 2.3333**.
- Paired SE = 7.2419; the independent-sample SE would be 11.5662; corr = 0.616.
- Migration n00 = 2, n01 = 1, n10 = 1, n11 = 2, so **ΔPD = 0** while ΔEL > 0.
- Path-level split: common-default severity +4.0000 (exposure +0.75, LGD +3.25), new defaults +3.3333, avoided defaults −5.0000. These sum to 2.3333.
- Portfolio Shapley split: PD 0.0000, conditional EAD −1.3145, LGD_EW +3.6478. These also sum to 2.3333.
- Timing on common defaults: path 2 same year; path 5 one year earlier.

**R2, attribution with interaction:** EL(∅) = 10, EL({1}) = 12, EL({2}) = 11, EL({1,2}) = 16.
- OAT gives +2 and +1; total +6; interaction +3.
- Shapley gives +3.5 and +2.5.
- Sequential 1→2 gives 2 then 4; sequential 2→1 gives 5 then 1, showing the order dependence.

**Further cases:**
- **R3, identical versions:** Δ ≡ 0, kind `identical`, no interval claimed as certainty.
- **R4, admissibility refusals:**
  - same arrays with different generation inputs;
  - different engine, risk or path methodology versions;
  - permuted or missing path ids;
  - different N or horizon;
  - different F6 settings.

  Each must be refused, with every reason listed.
- **R5, derived economic change:** a contract change plus reconciled opening cash on a derived path set is labelled `contract_and_economic_input`, never `pure_contract`.
- **R6, zero defaults on both sides:** ΔPD = 0, ΔEL = 0, decompositions null with reason, the zero-event limitation stated.
- **R7, infeasible subset:** Shapley undefined with reason; OAT and the total still reported.
- **R8, lender migration differs from borrower migration:** for example, a replacement participation added.

**Acceptance criteria:**
1. ΔEL equals EL_B − EL_A from the two V0.5 summaries exactly (relative 1e-12). Each side's marginal summary is bit-identical to its V0.5 summary.
2. The path-level and Shapley decompositions each sum to ΔEL (relative 1e-10). Shapley efficiency, symmetry and null-change properties hold on randomized cases.
3. Antisymmetry: Δ(A, B) = −Δ(B, A); the migration table transposes.
4. An independent reference implementation (plain loops) matches every reported number on 200 randomized synthetic outcome-set pairs and on engine pairs.
5. Seeded coverage check: the paired ΔEL and ΔPD intervals cover the true difference at 93–97% (nominal 95%) on a synthetic population with known difference.
6. Every R4 refusal is enforced. Planted defects must all be detected, including: unpaired SE used, path ids misaligned, lineage ignored, ΔPD from marginal Wilson intervals, sequential labelled as attribution, and infeasible subsets silently skipped.
7. Performance: baseline + 5 alternatives at N = 10,000 within about 1 minute; Shapley at K = 6 within about 10 minutes, with progress reporting.
8. The existing tests (332 at proposal time) and all V0.5 protections are unchanged.

## 11. Methodology decisions for the owner (none decided here)

| ID | Decision | Proposal |
|---|---|---|
| V6-D1 | Headline attribution method and size limit | Shapley for K ≤ 6; above that OAT with an explicit interaction residual; sequential never presented as attribution |
| V6-D2 | Headline ΔEL interval and rare-event rule | Paired SE with a normal interval when ≥ 20 changed paths, otherwise only the bootstrap, flagged; both always available |
| V6-D3 | ΔPD interval method | Newcombe hybrid score (based on Wilson) |
| V6-D4 | Cross-version comparisons (different engine, risk or path methodology) | Refuse; re-evaluate both on the current versions |
| V6-D5 | Bootstrap stream for comparisons | Reuse spawn key 2 with shared indices across all versions |
| V6-D6 | Economic-input comparisons (derived path sets) in V0.6 scope | Include, labelled as combined or economic, never pure contract |
| V6-D7 | Multiple alternatives | Marginal intervals with disclosure; optional Bonferroni |
| V6-D8 | Perspective for "incremental lender loss" | Lender share as primary, borrower always alongside |
| V6-D9 | Tail statistic of the incremental-loss distribution | Mean of the worst 1%, labelled descriptive only |
| V6-D10 | Changes that open an economic dependency (e.g. an upsize) inside an attribution | Infeasible unless the dependency is resolved for the evaluation's economic inputs |
| V6-D11 | Threshold for calling a change "isolated" | Pairwise interaction within 2 × its paired SE; descriptive label only |

## 12. Proposed implementation sequence (after approval)

V0.6.0 admissibility and basis record (reusing the corrected V0.5 compare) → V0.6.1 paired estimators and migration → V0.6.2 decompositions → V0.6.3 paired uncertainty → V0.6.4 attribution (OAT, interaction, Shapley) → V0.6.5 `V06-COMPARISON-1` output, CLI and demo → V0.6.6 integrated validation (reference R1–R8, randomized, mutation, coverage).
