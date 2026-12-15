# V0.7 — Implementation proposal (tranches)

Status: **proposal for owner review. No tranche is approved and none is started.** Design: `docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md` (decisions CD1–CD22 in its section 15). Reference values: `docs/V07_FINANCIAL_REFERENCE_CASES.md` (C1–C14, guard fixtures G1–G18). Nothing below changes F1–F2, F6, TD1–TD40, F3/F4/F5/F7, K1–K7, V0.8 or V0.9.

**Revision 1 (CV-R04).** CV0–CV4 are proposed as **one observational-core PR** with ordered, separately tested checkpoints, subject to explicit owner authorization (this document authorizes nothing). Observational cure-right *records* move into the core (CV3); cash-changing analyst-scheduled cure exercise stays a separate mode and tranche (CV6). Springing activation and liquidity are removed from the core (CV5), so the core no longer claims C3, C4 or the springing part of C11. CV9 and CV10 need later owner decisions and dedicated reference cases. The dependency graph is corrected.

## Rules for every tranche

- **No self-authorization.** Each PR starts only after an explicit owner authorization naming it; approving a tranche approves only the decisions it lists. One PR at a time; lock, checkpoint and handoff protocol as established.
- **Baseline preserved**: all 703 backend and 140 workspace tests, and the V0.6.5 reference outputs, stay green and unchanged; no weakened test.
- **Identity guarantee**: with no executed covenant, every outcome, fingerprint and export is unchanged. In `observational` mode covenant-bearing runs are bit-identical to covenant-free runs. Modes that change cash (`scheduled_cure_executed`, `consequences_executed`) never claim that identity; they keep the observational run as control.
- **Fail closed**: unsupported constructs are refused or disclosed, never approximated; synthetic data only; no AI or provider call from model code; no paid services; no automatic acceleration, waiver, amendment or equity contribution. Existing financial scope labels and the D-WS1 disclosure are preserved for everything not executed.
- Each checkpoint delivers code, **implementation tests** (the stdlib arithmetic file guards only the documents), methodology text in `docs/METHODOLOGY.md`, and a short validation note.
- Module home: a new package `credit_engine/covenants/` (pure functions and immutable records; no I/O), invoked by `credit_engine/timing` through one narrow hook. The workspace imports the backend, never the reverse.

## Dependency graph (corrected)

```
        ┌──────────── observational core (one PR, checkpoints) ───────────┐
        │ CV0 ─► CV1 ─► CV2 ─► CV3 ─► CV4                                  │
        └──────────────────────────────────────────────┬──────────────────┘
                                                        │
             ┌──────────────┬──────────────┬────────────┼──────────────┐
             ▼              ▼              ▼            ▼              ▼
           CV5            CV6            CV7          CV9 (needs     CV11 (needs CV7;
     springing and   scheduled cure   reporting    CD11, CD22 and   CV8 for comparison
       liquidity      (cash mode)        │         later approval)   views)
             │                           ▼              │
             └──────► CV7 adds CV5 outputs when present CV8          ▼
                                                      CV10 (needs CV9, CV5, CD9,
                                                      CD11 and dedicated cases)
```

CV7 depends only on the core; it reports springing outputs if CV5 is present and scheduled-cure outputs (in their own mode) if CV6 is present. No tranche claims a reference case whose mechanics belong to a later tranche.

## Proposed observational-core PR (CV0–CV4)

One branch, one PR, five ordered checkpoints. Each checkpoint is pushed with its own tests passing and CI green before the next begins; the owner may stop the PR at any checkpoint. The PR is reviewed as a whole at the end; nothing executes cash changes.

**Decisions required to authorize the core:** CD1, CD2 (a and b), CD3, CD4, CD5, CD6, CD10a, CD12, CD13, CD15, CD17, CD18, CD19 (exclusion), CD20 (exclusion); CD21 optional (if not approved, the early-warning overlay is omitted). Deferred: CD7, CD8, CD9, CD10b, CD11, CD14, CD16, CD22.

**Core scope boundary.** Non-springing maintenance covenants of the metrics gross/net leverage, interest coverage, fixed-charge coverage, debt-service coverage, minimum EBITDA and defined metrics; `minimum_liquidity` and springing activation are refused in the core (disclosed, information-only) until CV5.

| Checkpoint | Content | Acceptance (implementation tests) |
|---|---|---|
| **CV0** Schema and refusal gate | Covenant schema v2: definition profiles (§3.2–3.6), timing terms (lag source, test-date rule, notice, grace/cure with composition, `first_test_date`), rights with explicit triggers and terminations, cure terms and cure mechanic; closed registries; refusal gate; explicit schema migration | Unknown fields, expressions or code rejected; refusals tested: business days, lag < 1, `T < R`, missing equality or composition, rounding without method, non-positive ratio threshold, LC utilisation, annualised or pro forma measures, intermediate measurement basis, right without trigger, springing/liquidity in core; existing terms fingerprints unchanged; stored covenants still valid and still need `acknowledge_unexecuted_covenants`; 703 + 140 unchanged |
| **CV1** Extended snapshots and exact binding | Frozen, versioned snapshot content (`snapshot_schema = 2`) with the stock and flow items of §3.1 (exact half-open windows, TD36 history), plus the exact accessor `snapshot_for(M, as_of)`; snapshot content hash | All existing outcomes, ledgers, economic fingerprints and exports bit-identical; flow items reconcile to ledger entries exactly; stock items equal ledger state; incomplete windows `undefined` with reason; G9, G10, G11 accessor behaviour; mutation: latest-snapshot accessor fails G9; leakage: snapshot(`M`) independent of events after `M` |
| **CV2** Metric evaluators | Signed capped sums, ratio/level metrics, domain classifier (§3.3), operators, stated rounding (decimal), knife-edge flag, absolute/relative headroom, EBITDA cushion, required cure amounts (records) | C1, C2, C5b, C9 (L1, L2, L4), C10, C12 metrics; G1–G7 exactly; properties: headroom sign rule incl. strict equality, looser threshold never fails more on identical data, cushion identity for leverage with `N, D > 0`; mutations (negative-EBITDA pass, zero-interest fail, metric as divisor, strict-equality pass) fail the suite |
| **CV3** Calendar, lifecycle, episodes, clocks, records (replay mode) | Covenant calendar and test-record keys; lifecycle (`SCHEDULED`, `AWAITING_REPORT`, determinations); compliance status; episodes; grace/cure clocks with composition; causal notice states; contractual EoD on `D_e`; rights eligibility/exercisability records; **CD10a cure-right records** (eligibility, window, required amount; no cash); optional early-warning overlay; outcome classes (`KNOWN_EVENT`/`KNOWN_NO_EVENT`/`UNKNOWN`/`CENSORED`/`NOT_AT_RISK`) per path in the records; runs over stored snapshots only | C1 lifecycle, C2, C5, C6 (incl. rights triggers), C7 (no exercise), C8, C9, C12 and the T13 fixture to the day; G12, G13, G15 and the window part of G14; every legal and illegal transition tested; nothing overwritten (later PASS/INACTIVE/NOT_TESTABLE keeps an open episode); `UNDETERMINED` never filled; breach never produces payment default |
| **CV4** Engine integration (observational) | One narrow hook (P0c, P9); mode `observational`; additive scope label `covenants_observed_not_enforced`; covenant integrity fingerprint bound to path set/feed, path id, contract, grid, calendar, profiles, notices, conventions, mode and monitor version (§11), stored with the result and verified on load; CD4 basis handling (contract-silent → not executed until convention accepted) | **Observational identity** on actual engine paths: ledger, balances, cash, defaults, recovery, EAD, LGD, EL and economic fingerprints bit-identical, deterministic and stochastic, 1/2/4 workers; replay equivalence (in-engine = CV3 replay); parallel equivalence; tamper/substitution fixtures (G18) detected; C11-core (bases A, B; C refused; silent contract not executed); C13 pattern on engine paths; 703 + 140 unchanged |

**Core deliverable:** dated covenant records per path (tests, episodes, clocks, rights and cure-right records) with proven zero financial effect. Aggregate reporting is CV7.

## Later tranches (each needs its own owner authorization)

| ID | Title | Depends on | Decisions | Mode | Key acceptance |
|---|---|---|---|---|---|
| CV5 | Springing activation and liquidity (observational) | core | CD7, CD8, CD9 | observational | C3, C4, C4b, C11-springing, G8; utilisation over commitment; equality stated or refused; activation never on live balances; deactivation keeps open episodes; F2/TD27 table verified; identity preserved |
| CV6 | Analyst-scheduled cure exercise | core | CD10b | `scheduled_cure_executed` (changes cash) | C7b (2.0 effective; 1.5 ineffective), G14 exercise; one equity inflow reconciled once (TD35), never operating cash; EBITDA deeming per contract into later windows; a cure never alters a determined test; observational run kept as control; **never** presented as observational |
| CV7 | Stochastic covenant reporting | core (+CV5/CV6 outputs if present) | CD14 | reporting only | G16 classes, bounds and conditional estimates; no full-population figure when `U > 0`; per-date at-risk denominators; joint table with unknown row; censoring counts; C13 joint timing (139 days) on engine paths; 1/2/4-worker identity; wording audit (model-implied, not PD) |
| CV8 | Comparison and attribution | CV7 | CD16 | reporting only | G17 paired bounds and refusals; Shapley efficiency where eligible; refusal when any coalition has `U > 0`, differing test universes or headroom profiles; existing group budget and dependency guards; financial zero effect holding other terms constant; refused counterfactual list (§9) |
| CV9 | Consequence: contract-stated pricing step-up | core, CV7 | CD11, CD22 (later) | `consequences_executed` | C14 (isolated fixture; reversal only with a reversal clause; reversal is not a cure) plus **new dedicated cases** written and reviewed before code (amortising balance, step-up across a compounding PIK facility, consecutive failures); `F > M` static check; no retroactivity; observational control |
| CV10 | Consequence: contract-stated borrowing block | CV9, CV5 | CD11, CD9 (later) and an F2 reconciliation decision | `consequences_executed` | **Dedicated reference cases first** (block start, release, same-date draw and measurement, unfunded obligation → TD19 default only); block lowers effective limit, never balances; utilisation denominator stays the commitment; F2 tests unchanged |
| CV11 | Workspace integration | CV7 (+CV8 for comparison views) | CD1 confirmations, D-WS1 replacement per category | display | Headless UI tests; coverage envelope lists executed vs unexecuted categories exactly; D-WS1 kept for unexecuted consequences; result identity binds covenant terms, profiles, notices and conventions; no dashboard redesign; existing safeguards unchanged |

Consequences are executed only where the contract text makes them automatic; executing them models the mechanic and does not assert enforceability or real-world causation.

## Reference-case allocation (no tranche claims a later tranche's case)

| Tranche | Cases and fixtures |
|---|---|
| CV1 | G9, G10, G11 (accessor) |
| CV2 | C1, C2, C5b, C9 (L1, L2, L4), C10, C12 (metrics); G1–G7 |
| CV3 | C1 (lifecycle), C2, C5, C6, C7, C8, C9 (states), C12 (states), T13; G12, G13, G14 (window), G15 |
| CV4 | C11-core, C13 (engine paths), G18 |
| CV5 | C3, C4, C4b, C9 (L3), C11-springing, G8 |
| CV6 | C7b, G14 (exercise) |
| CV7 | C13 (joint timing), G16 |
| CV8 | G17 |
| CV9 | C14 and new dedicated cases |
| CV10 | new dedicated cases |

## Cross-tranche testing plan

| Test family | Tranches | Notes |
|---|---|---|
| Reference cases and guard fixtures | per allocation table | exact rationals to 1e-12; dates to the day |
| Observational identity | CV4 and every later observational PR | actual engine paths; deterministic and stochastic; 1/2/4 workers |
| Replay, parallel, tamper | CV3–CV8 | integrity fingerprint verification |
| Mutation suite | CV1–CV10 | bound snapshot, anchors, domain, headroom divisor, strict equality, unknown-as-no-event, listing order, retroactivity, breach-to-default |
| Property tests (corrected scope) | CV2–CV8 | identical paths/dates/definitions only |
| Refusal tests | CV0 onward | one test per refused construct |
| Regression and CI | all | 703 backend + 140 workspace + existing reference suites; five CI jobs green before review |

## Risks and controls

| Risk | Control |
|---|---|
| Wrong definition gives confident wrong results | confirmed profiles, domain statements, refusal over approximation |
| Silent change to existing results | identity tests at every checkpoint; legacy fingerprint untouched |
| Cash-changing work mixed with observation | separate modes, tranches, approvals and control runs (CV6, CV9, CV10) |
| Unknown outcomes hidden | outcome classes in core records; bounds in CV7 |
| A large single core PR | ordered checkpoints, each tested and CI-green, stoppable by the owner |
| Scope creep into V0.8 | placement table (architecture §7.2); elections and amendments need V0.8 authorization |

## What this proposal asks the owner to decide

1. Whether to authorize the **observational-core PR (CV0–CV4)** as one PR with ordered checkpoints, or to keep a separate PR per tranche.
2. The 14 core decisions (CD1–CD6, CD10a, CD12, CD13, CD15, CD17–CD20) and whether CD21 is included.
3. Separately, later: CV5, CV6, CV7, CV8 (observational or reporting), and CV9, CV10, CV11 (each with its deferred decisions).
