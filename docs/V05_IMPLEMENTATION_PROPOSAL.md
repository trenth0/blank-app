# V0.5 implementation proposal: contract-sensitive PD, LGD, EAD and expected loss

**Status: PROPOSAL FOR OWNER REVIEW. Nothing here is implemented or approved.** V05-RISK stays **Draft** in DEVELOPMENT_QUEUE.md until the owner approves this proposal and decides the items in §12. It builds on docs/V05_RISK_PROPOSAL.md (formulas, data structures, reference tests T1–T8). It also brings in ChatGPT's recommendations from the PR #7 review (2026-12-13T04:14Z) and the PR #8 review, and shows how each feature connects to the V0.4.2 contract schema.

Every output would be a **model-implied simulated frequency or loss** for a synthetic borrower under stated assumptions. None of it is a calibrated probability of default, a rating or a forecast.

**Guiding rule.** Contract-specific treatment is **configured per contract or per facility**, never imposed as a universal assumption. Where a contract is silent on something the calculation needs, the term is `not_specified`, and execution is refused until an analyst records the treatment. That is the same fail-closed pattern as V0.4.2.

---

## 1. Where V0.5 sits

```
ContractVersion ──gate──► financing ─┐
 (terms, provenance,                 │
  version fingerprint)               ├─► engine (per path) ─► PathOutcome ─► OutcomeSet ─► RiskSummary
Economic inputs ─────────────────────┤        (V0.3 + F1/F2               (immutable,     (frequencies, EAD,
 (company, tax settings F1,          │         if approved)                fingerprinted)   LGD, EL, intervals)
  recovery F6, anchor scenario)      │
Verified PathSet ────────────────────┘
 (input + path-set fingerprints)
```

- **System A only.** No agent, dashboard or extraction. The risk layer is a pure aggregation over per-path engine results. It never changes a per-path result.
- **One outcome set = one triple:** a contract version, the economic inputs and a verified path set (§10). Changing any of the three gives a different outcome set.
- **Scope rule (owner clarification of C1–C6).** Risk outputs are produced as **complete contract-sensitive results** only when the evaluation scope is `all_contract_terms_executed` and there are no open dependencies. Otherwise every output, file and summary is labelled `partial_contract_illustration`, with the trace's `scope_limitations` copied into the summary. Before V0.7, any contract with contractual covenants is partial. Recommendation: allow partial runs, labelled, rather than refuse them, because they are useful for illustration. **Owner decision V5-S1.**
- **Dependencies must be resolved, not just acknowledged, for complete results** (ChatGPT, PR #8). Proposed contract-schema minor version `V042-CONTRACT-2` adds a resolution record to `open_dependencies`. It has two forms:
  - `economic_inputs_reconciled`: carries the fingerprint of the reconciled economic inputs, for example opening cash after an upsize;
  - `documented_assumption`: carries text, analyst and reason, for example "the upsize funds a dividend, so opening cash is unchanged".

  A plain boolean acknowledgement keeps producing only labelled partial illustrations. **Owner decision V5-S2.**

## 2. F1: tax losses (net operating losses), with an explicit legacy mode

The decision is the owner's. This is the recommended option from the earlier proposal, refined by ChatGPT's review.

| Setting (economic inputs, `tax.loss_carryforward`) | Meaning | Default proposal |
|---|---|---|
| `mode` | `legacy_none` (today: no loss carryforward) or `carryforward` | **No silent default.** Existing files run as `legacy_none` and outputs say so. New files must choose |
| `opening_balance` | Opening loss carryforward | 0 |
| `utilization_cap_pct` | Maximum share of positive taxable income that can be offset in a year | 100% (synthetic example, **not a jurisdiction rule**) |
| `expiry_years` | null = indefinite; otherwise losses expire after n years (FIFO vintages) | null |
| refunds / carryback | Not modelled. Taxes are floored at 0 | — |
| interest-deductibility cap | **Deferred** (off) unless separately approved | off |

- The loss balance is **per-path state**. It starts at `opening_balance` on every path and in every deterministic scenario, and never leaks between paths. There is a test that resets it.
- `legacy_none` must reproduce today's results bit for bit on every shipped input and on stored path sets.
- PIK stays deductible when accrued. That timing interacts with K7 and is listed, not changed.
- **Where it connects to contracts:** nowhere directly. Tax is borrower economics (Layer A), not a lender contract term. It enters the **economic-input fingerprint** (§10). A contract version is unaffected by changing F1 settings.
- **Hand-calculated tests (proposed).**
  - Loss then profit: year 1 taxable −30 builds a balance of 30. Year 2 taxable +50 at 25% tax pays tax on 20, which is 5.0 (legacy mode: 12.5).
  - Cap binding: with a 50% cap and +50 taxable, the offset is min(30, 25) = 25, so tax is 25 × 25% = 6.25 and 5 carries forward.
  - Expiry with FIFO vintages.
  - Opening balance.
  - Reset per path.
  - Legacy bit-identity.

## 3. F2: contract-sensitive borrowing availability, draw restrictions and outstanding balances

This is the most material open item for payment-default timing (V05_RISK_PROPOSAL H6). V0.4.2 already **represents** availability in the contract (`borrowing_availability`: `full_commitment`, `borrowing_base`, `draw_stop_conditions`), and refuses execution of anything except `full_commitment` (V042-R01). F2 would make chosen types executable.

**Three quantities kept distinct** (ChatGPT, PR #7):

| Quantity | Source | Role |
|---|---|---|
| Contractual commitment | contract `principal.commitment` | Upper limit; unchanged by distress |
| Usable availability at a draw date | contract availability rule, evaluated on information known at that date | Limits **new** draws only |
| Outstanding drawn balance | engine state | Exposure and EAD. **Never cancelled or force-repaid merely because availability falls** |

- **No retrospective knowledge.** Availability is computed from state known when the draw is made. In the annual engine that means prior year-end metrics, matching proposal K5 for PIK. The eventual default must never influence earlier availability.
- **Borrowing-base deficiency** (outstanding above a reduced base) is **contract-specific**: `deficiency_treatment` ∈ `no_new_draws_only` | `mandatory_prepayment` | `not_specified` (refused). A mandatory prepayment would rank as a scheduled payment, with the Q6 ordering, and missing it would be a payment default only if the contract says so. This needs its own reference tests.
- **Which availability types could run in V0.5:**
  - `availability_schedule` is a new type: an analyst-specified per-year cap on usable availability. It is the simplest and fully auditable.
  - `borrowing_base` on `revenue` or `ebitda` can run.
  - `draw_stop_conditions` on `leverage_above`, `interest_coverage_below` and `liquidity_below` can run.
  - Draw stops on `covenant_breach` or `event_of_default` need covenant execution, so they stay refused until V0.7.
  - A base on `eligible_receivables` or `eligible_inventory` stays refused until working-capital balances are modelled.
- **Facility order (Q7) is unchanged.** Draws go to the first listed revolver that has usable availability.
- **EAD:** drawn balance plus unpaid interest and fees, as today. Undrawn availability is not exposure (H2).
- **Tests (proposed):**
  - a two-revolver structure where the cheaper revolver's base shrinks;
  - a deficiency handled under each treatment;
  - a no-look-ahead mutation (feeding end-of-year metrics must be detected);
  - bit-identity under `full_commitment`.

**Owner decision F2:** which types run in V0.5, the time-basis rule, and whether `availability_schedule` is added.

## 4. F6: nominal loss first, optional discounted economic loss

- **Primary measure: nominal** claim loss and principal loss at the default year (today's waterfall), always reported.
- **Optional second measure:** economic loss with analyst inputs δ (recovery delay in years) and r (discount rate).
  - The basis of r is configurable. It can be a single analyst rate, or each **facility's contract cash rate** taken from the contract version. That is contract-specific, so it is not a universal rule.
  - Both the PV at the default date and the PV to the analysis date are reported (formulas and hand example in V05_RISK_PROPOSAL §4).
- **No double counting:** when r is the contract rate, no post-default interest is added to the claim. The trace records which basis was used.
- Dated recovery cash flows and IRR are deferred to V0.9.
- **Where it connects to contracts:** the discount-rate basis can reference contract terms. δ and the recovery method are Layer A recovery assumptions in the economic inputs.

## 5. Borrower default vs lender-investment default (ChatGPT, PR #7)

Three distinct events per path. All are **proxy** defaults: payment or maturity rules, no covenants before V0.7.

| Event | Definition |
|---|---|
| Borrower proxy default | τ_i ≤ T (first payment or maturity default) |
| Lender exposed at borrower default | τ_i ≤ T **and** lender EAD at τ_i > 0 |
| Loss-positive lender event | the above **and** lender claim loss > 0 |

- **Unconditional cumulative frequencies** use **all N paths** as the denominator.
- **Lender hazard conditional on exposure** uses a beginning-of-period at-risk set: paths where the lender holds exposure at the start of year t, has not exited and has not defaulted. Exit is a **competing event**, not a default. Re-entry through a replacement facility starts a new exposure spell.
- **Cohorts by facility inception:** original facilities and each replacement facility (`<id>_r<year>`) are reported separately, with their created year.

## 6. Exposure-weighted LGD and loss identities

- **Headline:** LGD_EW = Σ loss / Σ EAD over defaulted paths with EAD > 0. The simple mean LGD is shown for transparency.
- **Zero-EAD default:** LGD is **undefined (not 0)**. The path counts as a borrower default, with a separate "zero-exposure defaults" count.
- **Identity:** EL = PD_T × E[EAD | D] × LGD_EW holds exactly **when total EAD > 0**, and is checked on every run.
- **Claim loss and principal loss** are separate measures, each with its own denominator (EAD vs principal at default).
- **EL as a percentage of opening exposure is undefined when opening exposure is 0**, for example a lender with no original position who participates only in a replacement. In that case it is reported in currency and as a share of peak or first exposure, labelled.

## 7. Lender exits and replacement investments

- **Exit** (every lender position closed before τ, by repayment or refinancing) gives no EAD and no loss for that path. The engine already enforces this, and it is tested.
- **Participation in a replacement facility is a new investment.** It has its own created year, funding cash flow and cohort. The contract term `replacement.lender_share` sets it, so a contract change to the replacement share produces a new contract version and a different outcome set.
- **Outputs:** exit frequency by year, the share of paths where the lender exits before borrower default, and exposure-years. These matter for V0.9 IRR.

## 8. Zero-exposure, zero-default and degenerate cases

| Case | Output |
|---|---|
| No defaults (N paths) | PD = 0 with Wilson upper bound ≈ 3.84/(N + 3.84). E[EAD \| D], LGD: **undefined**. EL = 0 |
| Defaults but total EAD = 0 | Borrower PD counted. LGD undefined. EL = 0. Flagged |
| Lender never exposed | Lender PD = 0 by definition. Lender EL% undefined. Flagged `no_position` |
| Zero-volatility path set | Flagged `deterministic`: all paths identical, so PD ∈ {0, 1} is a **known deterministic result**, not a sample estimate. Intervals are suppressed with an explanation |
| PD_T = 1 | Wilson lower bound reported. The SE formula gives 0 and is **not** presented as certainty |

No divide-by-zero anywhere. Undefined values are explicit `null` with a reason code. Tests cover every row.

## 9. Monte Carlo uncertainty and rare-event limitations

- Wilson intervals for frequencies. A seeded bootstrap by path, on reserved stream **spawn key 2**, for ratios and EL. Batch means and convergence tables.
- **Rare events:**
  - always report the **number of default and loss events observed**, not only rates;
  - when events are few (proposed threshold: fewer than 20), bootstrap intervals are flagged **unreliable**;
  - a zero-width bootstrap interval is **never** shown as certainty;
  - the zero-default upper bound is reported instead.
- **What V0.5 does not do:** importance sampling and other variance reduction (they need separate approval). The limitation is stated on every summary: tail estimates are only as good as N.
- **Owner decision V5-N:** default N (proposed 10,000) and the stopping rule, for example relative SE(EL) ≤ 5% or the observed-event minimum.
- All intervals are **sampling uncertainty given the assumptions**. They do not cover model or parameter uncertainty.

## 10. Fingerprints, pairing and traceability

Every outcome set records:

| Fingerprint | Covers | Source |
|---|---|---|
| `contract.version_fingerprint`, `contract.terms_fingerprint` | Contract terms, lineage, provenance digest | V0.4.2 `ContractVersion` |
| `evaluation_scope` + `scope_limitations` | complete vs partial | V0.4.2 trace |
| `economic_inputs_fingerprint` | company (opening cash, minimum cash), tax settings (F1), recovery settings (F6), anchor scenario | new canonical record |
| `path_set.input_fingerprint`, `path_set.path_set_fingerprint`, manifest | Generation inputs and the arrays | V0.4.1 |
| `engine_model_version`, `paths_methodology_version`, `risk_methodology_version`, **decisions in force** (F1–F7, R1, K1–K7, C1–C6) | Methodology | constants + decision flags |
| `risk_settings_fingerprint` | N, bootstrap seed and resamples, thresholds | new |

**Pairing rule** (ChatGPT, PR #7):
- A paired comparison between two contract versions requires the **same `path_set_fingerprint` and the same economic-input and path-set input fingerprints**. Matching arrays alone is not enough, because the same arrays can accompany different cash, recovery or tax assumptions.
- If the economic inputs differ, for example after reconciling sources and uses, the comparison is labelled a **contract + economic-input change**. It is still paired on path IDs, but it is not presented as a pure contract effect.
- A proposed helper, `derive_path_set(path_set, economic_changes)`, would create a new verified set: identical arrays, new input fingerprint, and a recorded parent. That lets reconciled opening cash be evaluated on the same simulated paths. **Owner decision V5-P1.**

## 11. How each feature connects to the contract schema

| Feature | Configured in | Schema change |
|---|---|---|
| F1 tax losses | economic inputs | none |
| F2 availability | **contract** `borrowing_availability` (per revolver) + `deficiency_treatment` | V042-CONTRACT-2: `availability_schedule` type; `deficiency_treatment`; executable flags flip only for implemented types |
| F6 discounting | risk settings; rate basis may reference contract rates | none (rate basis named in settings) |
| Default and exposure definitions | risk layer | none |
| Lender exits and replacements | contract `lender_participation`, `replacement.lender_share` | none |
| Dependencies | contract `open_dependencies` + resolution | V042-CONTRACT-2: resolution records (§1) |
| Fingerprints | outcome-set metadata | none |

Unsupported contractual provisions stay refused under V0.5. The execution-coverage guard (V042-R01) guarantees that a new schema field is refused until the adapter executes it.

## 12. Decisions needed before any V0.5 code

| ID | Decision | Recommendation |
|---|---|---|
| F1 | Tax losses: option (b) with the settings in §2, explicit legacy mode, interest cap deferred | Approve (b) |
| F2 | Which availability types run in V0.5; prior year-end basis; deficiency treatment configurable; `availability_schedule` | Approve, at minimum `availability_schedule` + metric draw stops |
| F6 | Nominal primary; optional economic loss with configurable rate basis | Approve nominal + optional (b) |
| V5-S1 | Partial-contract runs allowed but labelled | Approve |
| V5-S2 | Dependency resolution records required for complete results | Approve |
| V5-N | Default N and stopping rule | N = 10,000; relative SE(EL) ≤ 5%; event-count flag < 20 |
| V5-P1 | `derive_path_set` for economic-input changes on identical arrays | Approve |
| H1–H9 | Edge-case conventions in V05_RISK_PROPOSAL §9 | Approve as listed |

F3, F4, F5 and F7 can stay open for V0.5 and are shown as "in force" on reports.

## 13. Proposed implementation sequence (each step a checkpoint with tests; none started)

1. **V0.5.0 Outcome extraction:** `PathOutcome` and an immutable `OutcomeSet` (PathSet integrity pattern), keyed by the §10 fingerprints. Nominal metrics only on today's engine. Tests T1–T6, T8 and the §8 cases. *No methodology change; needs only V5-S1/N.*
2. **V0.5.1 Uncertainty:** Wilson, bootstrap (key 2), convergence, rare-event flags.
3. **V0.5.2 F1** (if approved): per-path loss state; legacy bit-identity.
4. **V0.5.3 F2** (if approved): availability execution for the approved types; schema minor version; refusal tests for the rest.
5. **V0.5.4 Dependency resolution** (V5-S2) and `derive_path_set` (V5-P1).
6. **V0.5.5 F6 optional economic loss** (if approved).
7. **V0.5.6 Validation campaign:** independent plain-Python reference aggregation, planted defects (V05_RISK_PROPOSAL §10), re-run of the V0.4.1 campaigns, and contract-gate mutation checks.

Steps 1–2 can start as soon as V0.5 itself is approved, because they change no per-path calculation. Steps 3–6 each wait for their decision.

## 14. Proposed sequence for the unsupported contractual PIK policies

Details and reference cases are in docs/PIK_POLICIES_SPEC.md. **This needs its own approved milestone**, which was proposed in DEVELOPMENT_QUEUE.md for after V0.5 core. Each policy flips to supported only for the facility types implemented.

| Priority | Step | Why this order | Needs |
|---|---|---|---|
| 0 | **Shared infrastructure:** per-facility `interest_policy` in engine terms (default reproduces today bit for bit); PIK conservation identity (accrued = capitalised + paid in cash) added to reconciliation; prior year-end metric access | Every policy below needs it; it can be proven harmless on its own | K5 |
| 1 | **`conditional_pik_toggle`, term loans, elections from an analyst schedule** | Common in private-credit unitranche and holdco deals. Deterministic, with no new balance state | K3 (schema: toggle treatment and premium), K4 = schedule |
| 2 | **`pik_with_cash_fallback`, term loans, `leverage_above`** | Reuses step 1's condition machinery; small state change | K5, K6 |
| 3 | **Metric-conditioned toggles** (`leverage_above`, `liquidity_below`) | Same machinery; no behavioural assumption | K5 |
| 4 | **`pik_capitalized_within_commitment`, revolvers** (lifts the R1 limitation for contracts that specify it) | Interacts with F2 availability and the draw-vs-PIK priority, so it comes after F2 | F2, K1, K6 |
| 5 | **`pik_capitalized_outside_commitment`** (revolvers and term loans) | Needs a second balance in facility state, recovery claims and reconciliation: the largest change | K2 (per-contract parameter recommended) |
| 6 | **`borrower_election` by behavioural rule or stochastic intervention** | A behavioural assumption; belongs with interventions | V0.8, intervention stream (key 1) |

Throughout, `when_capacity_exhausted` or `capitalization_restriction` = `not_specified` stays refused. The analyst must record the contract's treatment, and nothing defaults silently.
