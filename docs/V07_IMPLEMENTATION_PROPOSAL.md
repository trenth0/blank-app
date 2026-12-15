# V0.7 — Implementation proposal (tranches)

Status: **proposal for owner review. No tranche is approved and none is started.** Design: `docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md` (decisions CD1–CD22 in its section 15). Reference values: `docs/V07_FINANCIAL_REFERENCE_CASES.md` (C1–C14). Nothing below changes F1–F2, F6, TD1–TD40, F3/F4/F5/F7, K1–K7, V0.8 or V0.9.

## Rules for every tranche

- **One tranche at a time**, one PR each, owner approval per tranche (this proposal approves none). Lock, checkpoint and handoff protocol as established.
- **Baseline preserved**: all 703 backend and 140 workspace tests, and the V0.6.5 reference outputs, stay green and unchanged; no weakened test.
- **Identity guarantee**: with no executed covenant, every outcome, fingerprint and export is unchanged. In observational mode covenant-bearing runs are bit-identical to covenant-free runs.
- **Fail closed**: unsupported constructs are refused or disclosed, never approximated; synthetic data only; no AI or provider call from model code; no paid services; no automatic acceleration, waiver, amendment or equity contribution.
- Each tranche delivers code, tests, methodology text in `docs/METHODOLOGY.md`, updated reference results, and a short validation note.
- Module home: a new package `credit_engine/covenants/` (pure functions and immutable records; no I/O), invoked by `credit_engine/timing` through one narrow hook. The workspace imports the backend, never the reverse.

## Dependency graph

```
CV0 ─► CV1 ─► CV2 ─► CV3 ─► CV4 ─► CV5 ─► CV7 ─► CV8 ─► CV11
                         │      │             ▲
                         │      └─► CV6 (optional)
                         └────────────────────┘
CV4 ─► CV9 (needs CD11, CD22)  ─► CV10 (needs CD11 and F2 reconciliation)
```

Recommended sequence for the first approval: **CV0–CV4** (schema, snapshots, metrics, timing and states, engine hook in observational mode). That alone delivers measured compliance and breach timing with a proven zero financial effect.

## Tranches

| ID | Title | Depends on | Decisions needed | Approx. size |
|---|---|---|---|---|
| CV0 | Covenant term schema v2 and refusal gate | — | CD1, CD13, CD17, CD19, CD20 | small |
| CV1 | Extended measurement snapshots | CV0 | — | small–medium |
| CV2 | Metric evaluators and definition profiles | CV1 | CD1, CD2, CD3, CD18 | medium |
| CV3 | Covenant calendar, timing and state machine | CV2 | CD5, CD6, CD12, CD13, CD21 | medium–large |
| CV4 | Engine integration (observational) | CV3 | CD4, CD15 | medium |
| CV5 | Springing activation and liquidity | CV4 | CD7, CD8, CD9 | medium |
| CV6 | Cure rights records and analyst-scheduled cure (optional) | CV4 | CD10 | medium |
| CV7 | Stochastic covenant reporting | CV5 (CV6 optional) | CD14 | medium |
| CV8 | Comparison and attribution | CV7 | CD16 | medium |
| CV9 | Consequence: mandatory pricing step-up | CV4 (CV7 for reporting) | CD11, CD22 | medium |
| CV10 | Consequence: borrowing block | CV9 | CD11, CD9, F2 reconciliation | medium–large |
| CV11 | Workspace integration | CV7 (CV8 for comparison) | CD1, D-WS1 replacement per category | medium (separate approval) |

### CV0 — Covenant term schema v2 and refusal gate
**Scope.** Extend the covenant representation of `credit_engine/contracts` with the definition profile, test timing terms (lag source, test-date rule, notice/grace/cure rules, `first_test_date`), activation conditions with explicit equality, cure terms and consequence terms; closed registries; validation and refusal gate; schema version increment with explicit migration; fingerprint rules. **No execution.**
**Acceptance.** (1) Every new field validated against closed registries; unknown fields, expressions or code rejected. (2) Terms fingerprints of existing contracts unchanged; covenants stored today remain valid and still need `acknowledge_unexecuted_covenants`. (3) Refusals tested: business-day periods, lag < 1, missing equality rule, LC-inclusive utilisation, annualised or forward measures, unsupported adjustments. (4) Round-trip and equivalence tests (spelling, order). (5) 703 + 140 tests unchanged.

### CV1 — Extended measurement snapshots
**Scope.** Extend `Snapshot` (ledger P9) with TTM cash interest, accrued interest, scheduled principal, taxes paid and capex, per-facility principal, revolver commitment/drawn/available, using only existing ledger and operating-allocation data. Snapshot content is excluded from the outcome fingerprint **or** included without changing existing fingerprints (decided in CV1 and documented).
**Acceptance.** (1) All existing outcomes, ledgers, fingerprints and exports bit-identical (regression on the V065 reference and stochastic suites). (2) Added fields reconcile to the ledger (trailing sums equal the sum of ledger events; principal equals state). (3) Trailing windows respect TD36 history; missing history gives `undefined` with a reason. (4) No leakage: snapshot(M) independent of events after M (mutation test). (5) Performance: snapshot creation adds under 5% to a standard batch (reported, not optimised).

### CV2 — Metric evaluators and definition profiles
**Scope.** Pure functions computing the metric registry (section 3.1), definition-profile resolution, adjustments (analyst add-back with cap), headroom and required-cure amounts, non-positive denominator and equality rules, `knife_edge` flag, rounding when stated.
**Acceptance.** Reference cases C1, C2 (metrics), C5b, C9 (metrics), C10, C12 (thresholds by measurement date) reproduced exactly; property tests (headroom sign equals pass/fail; looser threshold never fails more; cushion identity for debt/EBITDA); undefined never becomes pass/fail/zero; mutation tests (denominator ≤ 0 passing) fail the suite.

### CV3 — Covenant calendar, timing and state machine
**Scope.** Deterministic covenant calendar (M, R, T per test; clocks), the state machine of section 5 including `NOT_TESTABLE`, notice input, `undetermined` clocks, cure eligibility record (no exercise), rights record (`exercised = false`), early-warning overlay, continuing-breach rules, concurrent covenants, path-end handling. Operates on released snapshots; no engine hook yet (replay mode over stored snapshots).
**Acceptance.** C2, C5, C6, C7, C8, C9, C12 and the T13 timing fixture reproduced to the day; transitions table fully covered (every transition and every illegal transition has a test); no look-ahead (snapshot with `availability > T` never read); cure deadlines from the right anchors (mutation: from measurement date or notice deadline fails); `undetermined` is reported, never filled; breach never produces a payment default.

### CV4 — Engine integration (observational)
**Scope.** One narrow hook in the dated engine for P0c (clocks and tests) and P9 (snapshot read); `execution_mode = observational`; scope label `covenants_observed_not_enforced`; outcome and result carry the covenant record outside the economic fingerprint; same-date measurement basis (CD4) with the sensitivity flag.
**Acceptance.** **Observational identity** (C13): with covenants on, all ledger events, balances, cash, defaults, recovery, EAD, LGD, EL and outcome fingerprints bit-identical to the covenant-free run, deterministic and stochastic, 1/2/4 workers; replay equivalence (in-engine record equals replay over stored snapshots); C11 reproduced with `ordering_sensitive` flag and `conventions_in_force`; refused/undetermined paths keep covenant records and reasons; 703 + 140 tests unchanged.

### CV5 — Springing activation and liquidity
**Scope.** Activation registry (utilisation above/at-or-above, drawn amount, optional liquidity), observation on released snapshots, deactivation and open-breach rules, `minimum_liquidity` with F2 effective limits, shadow-metric diagnostic.
**Acceptance.** C3, C4, C4b, C11 reproduced; equality statement mandatory (missing → refusal); activation never reads live balances (mutation); F2/TD27 reconciliation table of the architecture proposal verified by tests (commitment vs limit vs outstanding; no borrowing base).

### CV6 — Cure rights records and analyst-scheduled cure (optional; needs CD10)
**Scope.** Eligibility counters (uses total, consecutive, per-use cap), required cure amounts, and, if approved, an explicit dated analyst cure schedule: one equity inflow, EBITDA deeming into trailing windows per contract, effect on the state machine; effective-dated and reconciled once (TD35).
**Acceptance.** C6, C7, C7b reproduced (including the ineffective-cure case); the cure inflow appears exactly once in the cash reconciliation and never as operating cash; no cure without an explicit scheduled input; limits enforced; a cure never alters an already determined test (new record only).

### CV7 — Stochastic covenant reporting
**Scope.** Path-level `CovenantPathRecord`, aggregate outputs of section 8 (failure, uncured breach, EoD, first-breach timing, headroom distributions, stress duration, activation, rights, cure eligibility, not-testable, joint covenant × payment/maturity default tables), batch and parallel determinism, JSON/CSV export with scope and completeness labels.
**Acceptance.** Hand-checkable synthetic suites (including C13 joint timing: 139-day lead) reproduce exactly; refused paths suppress complete-population estimates (V0.5 policy); `not_testable` and `undetermined` reported separately; identical results for 1/2/4 workers; PD/EAD/LGD/EL unchanged versus the covenant-free run; wording audit: every frequency labelled model-implied, none called a PD or rating.

### CV8 — Comparison and attribution
**Scope.** Paired covenant comparisons on identical verified paths; typed change requests for covenant terms; exact Shapley attribution of covenant outputs over declared term groups; zero financial-outcome attribution unless consequences executed; explicit refusals (section 9).
**Acceptance.** Shapley efficiency (components sum to the total) on covenant outputs; interaction cases (threshold × frequency) correct; incompatible counterfactuals refused with reasons (springing without revolver, frequency finer than reporting, lag making T precede R, cure term without cure, consequence without covenant, cross-methodology); provisions not executed never attributed.

### CV9 — Consequence: mandatory pricing step-up (needs CD11, CD22; separate approval)
**Scope.** Effective-dated margin overlay at P0d applying the contract's step-up on the contractual effective date and its reversal on a compliance determination; scope `covenant_consequences_executed`; observational run of the same package kept as control.
**Acceptance.** C14 reproduced to 1e-12 (2.555556, 2.683333, 2.527778; extra 0.127778); no retroactive application; no persistence after compliance; no double counting between interest and any fee; reconciliation extended (extra interest equals margin × balance × day fraction); PD/EL differences versus the observational run attributable to this term only; a contract-silent effective date is refused; sensitivity test confirms no circularity (consequence effective strictly after the triggering measurement).

### CV10 — Consequence: borrowing block (needs CD11, CD9; separate approval)
**Scope.** An active block sets effective availability of the named revolver(s) to zero from the effective date until the contractual release; interacts with F2 as an effective limit (never repaying or cancelling outstanding debt); liquidity and utilisation use the effective limit.
**Acceptance.** Draw requests within a block are refused and counted; obligations unfunded by a blocked revolver follow the approved payment-default proxy only (TD19, TD27); no change to balances by the block itself; reference cases for block start, release and same-date draw/measurement ordering written and hand-checked before code (added to the reference document in that tranche); F2 tests unchanged.

### CV11 — Workspace integration (separate approval)
**Scope.** Mapping of confirmed covenant provisions into executable terms with definition-profile confirmation checkboxes; per-category replacement of the D-WS1 convention and coverage statement; covenant table (financing page), headroom and breach charts (risk comparison), covenant tab (path audit), package comparison; graphical inputs for conventions (CD4/CD5/CD6/CD18); export labels; all in existing pages behind a feature flag; no redesign.
**Acceptance.** Headless UI tests for every new control; coverage envelope lists executed and unsupported categories exactly; result identity binds covenant terms, profiles and conventions; stale/restore/export behaviours unchanged for covenant-free analyses; no technical JSON exposed outside Advanced; all existing workspace safeguards (confirmation, provenance, partial-coverage disclosure) preserved.

## Cross-tranche testing plan

| Test family | Tranches | Notes |
|---|---|---|
| Reference cases C1–C14 and T13/T14b | CV2–CV10 | Each case assigned to the tranche that first makes it computable |
| Observational identity | CV4 onward (every PR) | Covenant-free vs observational, stochastic and deterministic, 1/2/4 workers |
| Replay equivalence | CV3–CV7 | In-engine vs stored-snapshot replay |
| Mutation suite | CV2–CV10 | Look-ahead, anchors, denominator ≤ 0, listing order, retroactivity, breach-to-default |
| Property tests | CV2–CV8 | Monotonicity, headroom sign, cushion identity, Shapley efficiency |
| Refusal tests | CV0–CV10 | One test per refused construct |
| Regression | all | 703 backend + 140 workspace + existing reference suites |
| CI | all | five jobs (3.10, 3.12, 3.13, clean-install, workspace) green before review |

## Risks and controls

| Risk | Control |
|---|---|
| Wrong definition gives confident wrong results | CV0/CV2 explicit confirmed profiles, refusal over approximation, scope labels |
| Silent change to existing results | Identity guarantee tests in every PR |
| Consequences conflated with observation | Separate tranches, execution modes, scope labels, control runs |
| Performance | Sparse records, no per-path regeneration; no broad optimisation in V0.7 |
| Scope creep into V0.8 | Section 7.2 placement table; any election or amendment feature requires V0.8 authorization |

## What this proposal asks the owner to decide

1. Review the 22 decisions (architecture section 15); approving a tranche approves only the decisions that tranche lists.
2. Approve CV0–CV4 first (observational core), or amend the sequence.
3. Decide separately whether CV6 (analyst-scheduled cure), CV9 (pricing step-up), CV10 (borrowing block) and CV11 (workspace) are in V0.7.
