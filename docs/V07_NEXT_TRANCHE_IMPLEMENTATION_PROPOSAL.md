# V0.7 — next-tranche implementation proposal (CV5, CV7, CV8)

Status: **documentation and design only. Nothing here is implemented or authorized.** It builds on the delivered observational core (CV0–CV4, PR #18) and on `docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md`. Decisions CD7, CD8, CD9, CD14 and CD16 remain proposed. New proposed decisions are numbered **CD23–CD31**. CV6, CV9, CV10 and CV11 stay separate and are not proposed here.

## 0. Lessons from the CV0–CV4 implementation

1. **The read-only sidecar works and must stay.** Legacy `Snapshot`s are inside the result fingerprint, so any new measurement (revolver commitment, availability) belongs in the derived measurement snapshot (`V07-MEASUREMENT-2` → `-3`), reconstructed from dated events and reconciled to the ledger. Engine state is never extended.
2. **Reconstruction must be reconciled.** CV1 rebuilds per-facility principal from events and fails closed if it does not equal the ledger. CV5 must do the same for revolver commitments: reconstruct from contract terms, `facility_closed` and `replacement_funding`, then reconcile with the draws the engine actually made.
3. **Unknowns spread.** The D1/D2 fixes showed that "unknown" must be tracked per output and per episode, with a relevance rule. CV7 has to start from the per-path classes and must not recompute them.
4. **Floating point at thresholds.** Exact-threshold cases (G5, S3) must be compared in exact decimal arithmetic on the contractual quantities, never on derived binary ratios.
5. **Bind to independent identities.** Each new output must carry the identities it depends on and be verifiable by re-derivation (as `verify_observation` is).

## 1. CV5 — springing covenants and liquidity

### 1.1 What the accepted dated engine provides

| Quantity | Source today | Status |
|---|---|---|
| Revolver drawn principal | `revolver_draw`, `revolver_repayment`, `funding` events (already reconstructed per facility in CV1) | available |
| Revolver commitment by date | contract `principal/commitment`; set to 0 on `facility_closed`; replacement revolvers from `replacement_funding` / replacement terms | reconstructible, **not yet reconciled** |
| Effective borrowing limit (F2) | the dated engine draws within `commitment − principal` and executes **no** F2 metric-based limit | effective limit = commitment in the dated engine today |
| Permitted use | TD27: draws only on obligation dates to fund obligations and the minimum cash target | a contract fact; the engine has no general-purpose draw |

### 1.2 Required changes

- **Measurement sidecar (`V07-MEASUREMENT-3`):** per-revolver `commitment`, `drawn` and `effective_limit` at the stock date for both bases, plus `eligible_available = max(0, effective_limit − drawn)`. Reconciliation: drawn equals the CV1 principal reconstruction; commitment history is consistent with every draw (`drawn ≤ commitment` after each draw event, otherwise refused).
- **Schema (`covenant_package_v1` → `v2`, explicit migration; v1 packages remain valid):**
  - an `activation` block, required for springing covenants, with:
    - `measure` ∈ {`revolver_utilisation`, `revolver_drawn`};
    - `operator` ∈ {`>`, `>=`}, **required** (CD7);
    - `threshold`;
    - `revolvers` (ids or "all");
    - `on_deactivation` ∈ {`breach_persists`, `cure_on_deactivation`}, default `breach_persists` (CD8);
  - a `minimum_liquidity` metric profile with `include_undrawn` ∈ {`none`, `eligible_available`} and `undrawn_permitted_use` ∈ {`unrestricted`, `restricted`}. A restricted undrawn amount is never counted (CD26).
- **Evaluation:** activation is evaluated on the bound snapshot of `M`, never on live balances. Utilisation compares `drawn` with `threshold × commitment` in **decimal** arithmetic (CD23). `INACTIVE` is a determined, non-compliance outcome; a shadow metric is a labelled diagnostic only.
- **Effective limit:** because the dated engine executes no F2 limit, a contract that states one which the engine does not execute is **refused** for liquidity and springing purposes (CD25). Utilisation always uses the commitment, never the effective limit.

### 1.3 Hand-calculated reference cases (S1–S10)

Common synthetic data unless stated: term loan 100.0; revolver commitment 50.0; LTM EBITDA 25.0; cash 4.0; a springing maximum gross leverage of 5.00x active when revolver utilisation is **> 35%** of commitments; a minimum liquidity of 15.0 where noted. Measurement 2027-06-30, test 2027-08-14 (lag 45).

| Case | Data | Activation | Metric | Expected |
|---|---|---|---|---|
| S1 active | drawn 20.0 | 20.0 / 50.0 = 40.0% > 35% → active | (100 + 20) / 25 = **4.80x** ≤ 5.00 | PASS, headroom 0.20x |
| S2 inactive | drawn 10.0 | 20.0% → `INACTIVE` | shadow 110 / 25 = 4.40x (diagnostic) | INACTIVE (not compliance) |
| S3 exact threshold | drawn 17.5 | 17.5 vs 0.35 × 50.0 = 17.5 (decimal): `>` → INACTIVE; `>=` → active | 117.5 / 25 = 4.70x | strict: INACTIVE; inclusive: PASS (headroom 0.30x); operator unstated: refused |
| S4 utilisation above threshold, failing | drawn 30.0 | 60.0% → active | 130 / 25 = **5.20x** | FAIL, headroom −0.20x; EBITDA boundary 130 / 5 − 25 = **1.0** |
| S5 repayment deactivates | Q2: drawn 30.0 (S4, FAIL, `B` 2027-08-14); Q3 (M 09-30, T 11-14): drawn 5.0 | Q3: 10% → INACTIVE | — | episode stays open (`breach_persists`); with `cure_on_deactivation` it closes on 11-14 |
| S6 breach survives deactivation | S5 with cure 120 days after `B` (last day 2027-12-12, `D_e` 2027-12-13) | Q3 inactive on 11-14 | — | `breach_persists`: EoD on 2027-12-13; `cure_on_deactivation`: closed 11-14, no EoD |
| S7 effective limit below commitment | commitment 50.0, contract-stated and engine-executed limit 30.0, drawn 10.0 | utilisation 10 / 50 = **20.0%** (not 10 / 30 = 33.3%) | liquidity 4.0 + max(0, 30 − 10) = **24.0** ≥ 15.0 | PASS (absolute headroom 9.0) |
| S8 effective limit below drawn | limit 8.0, drawn 10.0 | 20.0% | liquidity 4.0 + max(0, 8 − 10) = **4.0** | FAIL (−11.0); outstanding stays 10.0 (nothing repaid) |
| S9 restricted undrawn | drawn 10.0, undrawn 40.0 usable only for scheduled obligations (TD27) | — | `restricted` → liquidity **4.0** (FAIL); if the definition counts it as `unrestricted` → 4.0 + 40.0 = **44.0** (PASS) | the profile decides; never assumed |
| S10 same-date financing and measurement | C11 data: commitment 20.0, draw 6.0 on 06-30 for 3.0 interest + 5.0 principal + minimum-cash top-up 2.0 − 4.0 cash; springing threshold 25% | end of day: 6 / 20 = **30%** → active; start of day: 0% → INACTIVE | liquidity end of day 2.0 + (20 − 6) = **16.0**; start of day 4.0 + 20.0 = **24.0** | basis per CD4; contract-silent → not executed until a convention is accepted |

Arithmetic for S1–S10 is checked in `tests/test_v07_reference_cases.py` (stdlib only).

### 1.4 Owner decisions for CV5

| ID | Decision | Recommended treatment | Alternative | Implication |
|---|---|---|---|---|
| CD7 | Activation observation and equality | bound snapshot of `M`; operator required; letters of credit refused | default strict `>` | activation at the threshold (S3) |
| CD8 | Deactivation with an open episode | `breach_persists` unless the contract states `cure_on_deactivation` | deactivation cures | S5/S6: EoD or none |
| CD9 | Liquidity | cash + `max(0, effective limit − drawn)` only if counted and unrestricted | full undrawn commitment | S8/S9: up to 40.0 of liquidity |
| CD23 | Threshold arithmetic | compare `drawn` with `pct × commitment` in decimal | binary ratio | avoids knife-edge artefacts |
| CD24 | Commitment history | reconstruct from terms, `facility_closed` and replacement revolvers; reconcile; refuse on mismatch | read from contract only | correct utilisation after maturity or replacement |
| CD25 | Effective-limit source | commitment unless the engine executes a stated F2 limit; otherwise refuse | use the stated limit without executing it | consistency between liquidity and what the engine could draw |
| CD26 | Permitted use | restricted undrawn availability is never counted | count all undrawn | S9 |

## 2. CV7 — stochastic covenant risk reporting

### 2.1 Inputs and data contract

The inputs are a verified `DatedOutcomeSet` and the `CovenantRecord`s of the same paths, with every record verified against identities supplied independently: the outcome fingerprint, path id, package, contract, feed and path set. CV7 never re-evaluates covenants or financial outcomes. Output: `CovenantRiskReport` (schema `V07-COVENANT-RISK-1`), fingerprinted and bound to the outcome-set fingerprint, the package fingerprint, the inputs fingerprint and the ordered list of record fingerprints.

### 2.2 Outcome classes per path, covenant and output

| Class | Definition | In N | In bounds |
|---|---|---|---|
| `KNOWN_EVENT` | event determined while the path is alive | yes | lower and upper |
| `KNOWN_NO_EVENT` | every at-risk test or clock determined, no event (incl. censored without event) | yes | neither |
| `UNKNOWN` | at least one relevant undetermined test or clock (as in CV3) | yes | upper only |
| `CENSORED` (flag, not a class) | the at-risk period ended (path end or horizon); recorded on top of the class | — | — |
| `NOT_AT_RISK` | no test scheduled while alive | yes | neither (counted separately) |
| `NOT_APPLICABLE` | covenant not executed (contract-silent basis without convention, or refused package) | **no**: the covenant has no frequency | — |
| refused financial path | the engine refused the path | yes, as `UNKNOWN` | upper only |

Identity: `K+ + K− + U + NAR = N` per covenant and output, where N counts all paths.

### 2.3 Estimates

- **Bounds:** `[K+/N, (K+ + U)/N]`. When `U = 0` the point estimate `K+/N` is shown with the label `complete`; otherwise the label is `bounded` and **no point estimate is shown**. The reviewer's example applies: 30% known breaches, 50% known non-breaches and 20% unknown give the range [30%, 50%], not 30%.
- **Conditional over known paths:** `K+ / (K+ + K−)`, labelled conditional. When `K+ + K− = 0` it is `undefined` with the reason `no known outcomes`, never 0.
- **Per test date** (same calendar only): at risk = paths alive with a scheduled test on that date. Counts are given for PASS, FAIL, INACTIVE (CV5), NOT_TESTABLE, DOMAIN_UNDEFINED and NOT_APPLICABLE, and the identity is `sum = at risk`.
- **First-breach timing:** the distribution of the first `FAIL` date over `KNOWN_EVENT` paths. A path with an undetermined test before its first FAIL has **uncertain timing**: the record holds the interval [earliest undetermined test, first FAIL], and those paths are counted and shown separately.
- **Stress duration** (days in an open episode): closed episodes give exact durations; episodes open at path end or horizon give lower bounds (flagged); an undetermined determination yields a duration that is at least the open period.
- **Headroom:** quantiles per test date and of each path's minimum headroom over the horizon, over determined tests with finite headroom of one profile and threshold basis. A path with undetermined tests contributes its minimum as an **upper bound** and is flagged; excluded tests are counted.
- **Cure requirements:** distribution of `boundary_amount` over failing tests where it is defined; counts of `boundary_sufficient = false` and of `required = undefined` (by reason); counts within and outside the cap. No cure is ever assumed.
- **Rights eligibility:** per right, `KNOWN_EVENT` = eligible while alive; `UNKNOWN` = the right is `undetermined`; reported with the same bounds.
- **Joint tables:** covenant EoD class (known event / known none / unknown / not at risk) × financial outcome (performing / payment default / maturity default / refused). Margins must reconcile exactly to the existing `dated_risk` default counts.
- **Lead times:** for paths with a known EoD and a default, `default_date − first EoD date` in days, with ordering classes `eod_before_default` and `same_day`. Censored determinations are shown as `default_before_determination`.
- **Springing activation (with CV5):** frequency of at least one active test, and per-date activation counts.

### 2.4 Reconciliation identities (tests)

1. Class counts sum to N.
2. Per-date counts sum to the at-risk population.
3. Joint-table margins equal the outcome-set status counts.
4. Known EoD ≤ known test failure, path by path.
5. Over the **at-risk population** `N − NAR`, the bounds `[K+/(N − NAR), (K+ + U)/(N − NAR)]` contain the conditional estimate whenever it is defined. Over all N paths this does not hold, because NOT_AT_RISK paths are in N but not in the conditional denominator (e.g. K+ = 1, NAR = 9, U = 0 gives 0.1 unconditional and 1.0 conditional). *(Corrected after review of 42509fc; the remaining next-tranche points stay for its own review.)*
6. Every reported quantity equals a recomputation from records in a second, independent code path (a small reference implementation in the tests).
7. PD, EAD, LGD and EL in any accompanying report are byte-identical to `dated_risk` of the same outcome set.

### 2.5 Exports and labels

JSON (full report) and CSV (one row per path and covenant with classes, first FAIL, EoD date, default date, minimum headroom). Completeness labels are `complete`, `bounded` or `not_executed`, plus the scope label `covenants_observed_not_enforced` and the sentence "model-implied under synthetic scenario assumptions; not calibrated probabilities". No PD/LGD/EAD/EL definition changes.

### 2.6 Owner decisions for CV7

| ID | Decision | Recommended | Alternative |
|---|---|---|---|
| CD14 | Population, bounds, labels | as §2.2–2.3 | exclude unknowns |
| CD27 | First-breach timing with earlier unknowns | interval timing; separate count | ignore earlier unknowns |
| CD28 | Minimum headroom with undetermined tests | upper-bound flag | exclude the path |
| CD29 | Not-applicable covenants | no frequency at all, status shown | treat as no event |

## 3. CV8 — covenant comparison and attribution

### 3.1 Eligibility

A comparison of packages A and B is eligible only if all of the following hold:

1. Both are observational and the outcome-set fingerprints are **identical**. This proves the financial identity; it is not assumed.
2. Path ids and order are identical, and each path's record binds the same result and measurement set fingerprints.
3. Both packages are bound to the same contract.

Per output:

- **Path-level outputs** (event while alive) are comparable whenever (1)–(3) hold, because the at-risk windows are identical.
- **Per-date and headroom outputs** additionally require identical test calendars, definition profiles and threshold basis (the paired test universe). Otherwise the output is refused with its reason.

### 3.2 Paired differences (B − A)

Orientation is always **B minus A**. For each path, `d_i = b_i − a_i` with `b_i, a_i ∈ {0, 1}`. An unknown side ranges over {0, 1}, so `d_i` lies in a known interval. The **paired bounds** `[Σ min d_i, Σ max d_i] / N` are reported. They are never wider than the marginal bounds `[low_B − high_A, high_B − low_A]`. A point difference is shown only when no path has an unknown side. *(This restates G17, which used marginal bounds.)*

### 3.3 Migration tables

3×3 (or 4×4 with not-at-risk) counts of (A class, B class) per covenant and output. The diagonal and off-diagonal totals reconcile to both marginal class counts.

### 3.4 Attribution of covenant outcomes (exact Shapley)

- Groups are declared covenant term changes: threshold schedule, test frequency, clocks, definition-profile item, and activation (CV5).
- The V0.6 limits apply unchanged: `MAX_SHAPLEY_GROUPS = 6`, `DEFAULT_MAX_EVALUATIONS = 64`, the group-conflict and dependency validation (`_validate_groups`, `_conflicts`) and path-by-path efficiency checks.
- **Eligibility per output:**
  - every coalition package must validate (a refused coalition means no Shapley, with the reason);
  - every coalition must have `U = 0` for that output, otherwise it is refused (unknowns cannot be attributed);
  - per-date and headroom outputs need an identical test universe across coalitions.
- **Missing coalitions** are refused, never interpolated. **Incompatible counterfactuals** are refused per architecture §9.

### 3.5 Three kinds of attribution, kept apart

1. **Covenant-outcome attribution** (failure, EoD and rights frequencies, headroom): CV8.
2. **Financial-loss attribution** (PD, EL): for observational covenant changes it is **exactly zero by construction**. CV8 asserts identical outcome sets and reports the zero with the label "observational covenant terms cannot change financial losses". An observational threshold change is never credited with reducing expected loss.
3. **Effects of executed consequences** (CV9/CV10, V0.8): only those milestones may attribute financial effects, through the existing V0.6 `attribute_dated` machinery on outcome sets that actually differ.

### 3.6 Integration with the V0.6 framework

CV8 reuses `credit_engine/timing/compare.py` guards for path identity, grid, recovery settings and estimator settings. Covenant outputs are added as a separate metric family; the financial metric family is unchanged. Comparison identity includes both package fingerprints, both input fingerprints and the record-list fingerprints. Exports carry the execution-coverage disclosure: which covenant categories executed, which are information-only, and which provisions were refused.

### 3.7 Owner decisions for CV8

| ID | Decision | Recommended |
|---|---|---|
| CD16 | Eligibility and attribution | as §3.1–3.4 |
| CD30 | Paired bounds | per-path interval bounds (§3.2) instead of marginal bounds |
| CD31 | Orientation | B − A everywhere, stated in every export |

## 4. Consolidated implementation plan (one PR, sequential checkpoints)

Each checkpoint is pushed with implementation tests and verified exact-head CI (test counts read from logs) before the next starts.

| Checkpoint | Content | Depends on | Key acceptance | Complexity |
|---|---|---|---|---|
| N1 | `V07-MEASUREMENT-3` revolver stocks, commitment reconstruction and reconciliation; package schema v2 + migration | core | S7, S8, S10 stocks; legacy fingerprints and v1 packages unchanged; refusal on reconciliation mismatch | medium |
| N2 | CV5 activation, `INACTIVE`, deactivation rules, minimum liquidity, permitted use | N1 | S1–S10; decimal threshold comparison; observational identity; no live-balance reads (mutation) | medium |
| N3 | CV7 population classes, bounds, conditional estimates, per-date at risk | core (+N2 for activation outputs) | identities 1, 2, 5; G16; reviewer's 30/50/20 example | medium |
| N4 | CV7 timing, duration, headroom, cure, rights, joint tables, lead times | N3 | identities 3, 4, 6, 7; C13 lead time on engine paths | medium–large |
| N5 | CV7 export (JSON/CSV), labels, integrity binding, verification | N4 | round trip; tamper detection; wording audit | small |
| N6 | CV8 eligibility, paired B − A bounds, migration tables | N5 | G17 restated with paired bounds; refusal list | medium |
| N7 | CV8 exact Shapley of covenant outputs; zero financial attribution | N6 | efficiency; V0.6 budget and guards; refusal on `U > 0` or missing coalitions | medium |

**Proposed modules:** `credit_engine/covenants/liquidity.py` (N1–N2), `credit_engine/covenants/report.py` (N3–N5), `credit_engine/covenants/compare.py` (N6–N7), and extensions to `measurement.py`, `terms.py` and `monitor.py`.

**Integrity requirements:** every new output is bound to verified records and outcome sets, re-derivable, and refused on any identity mismatch. Bounds never collapse to points when anything is unknown.

**Major technical risks:**
- Commitment reconstruction across replacements and closures (N1). Mitigation: reconcile and refuse.
- Unknown handling in timing and headroom (N4). Mitigation: interval and flag semantics.
- Shapley runtime (N7). Mitigation: the existing 6-group / 64-evaluation budget.
- Readers mistaking frequencies for probabilities. Mitigation: labels and the wording audit.

**Explicit exclusions:**
- CV6 cure exercise; CV9 pricing step-up; CV10 borrowing block; CV11 workspace mapping.
- V0.8 interventions and waivers; V0.9 lender returns.
- Any change to PD, EAD, LGD or EL definitions.
- PIK and refinancing methodology (K1–K7, F3/F4/F5/F7).
- Paid services; dashboard changes.

**Owner decisions needed before authorization:**
- CV5: CD7, CD8, CD9, CD23–CD26.
- CV7: CD14, CD27–CD29.
- CV8: CD16, CD30, CD31.

**Nothing in this document authorizes implementation.**
