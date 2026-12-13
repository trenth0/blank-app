# V065-TIME — Implementation proposal (not approved)

**Status: PROPOSAL ONLY — revision 1 (review cycle 1). No block is authorised.** Implementation starts only after ChatGPT's re-review and explicit owner approval. The owner is asked now to consider **tranche I only** (T0–T2) together with the decisions in architecture §13.1. Tranches II and III, and their decisions (§13.2, §13.3), stay unapproved until separately reviewed. Companion documents: `docs/V065_TIME_ARCHITECTURE_PROPOSAL.md` and `docs/V065_FINANCIAL_REFERENCE_CASES.md`.

## 1. Three tranches, one canonical branch each

| Tranche | Blocks | Outcome | Canonical branch | Approval needed |
|---|---|---|---|---|
| **I. Foundations** | T0, T1, T2 | Calendar, day counts and accrual-interval semantics; contract time schema and fail-closed adequacy gate; operating allocation, stubs, annual taxes with supplied financing deductions, trailing-measure history rules. **No debt executes on a subannual grid.** | `dev/v0.65-tranche-1` | Architecture §13.1 (TD1–TD7, TD13, TD16, TD17, TD23, TD24, TD33, TD34, TD36, TD38) |
| **II. Stochastic and debt engine** | T3, T4a, T4b | Intra-year paths; dated debt ledger and phase DAG; legacy-equivalence on term-only, then full debt structures | `dev/v0.65-tranche-2` | §13.2 (incl. flagged TD11) and tranche I merged |
| **III. Outcomes, risk, comparison, performance** | T5, T6, T7 | Dated outcomes and recovery, risk/comparison integration, measured benchmarks, adversarial validation | `dev/v0.65-tranche-3` | §13.3 and tranche II merged |

Each tranche uses **one canonical branch** with pushed checkpoints per block (not competing per-block branches) and one PR with its own ChatGPT review (maximum three correction cycles). Blocks are **sequential**: T0 → T1 → T2 → T3 → T4a → T4b → T5 → T6 → T7 (T3 needs T2's seasonality and owned-weight rules; revision 0's suggestion that T2 and T3 could run in parallel is withdrawn).

**V0.7 (covenants) dependency:** V0.7 should wait for **tranche III acceptance**, or for an explicit, separate owner decision about which subset it may depend on. Tranche II alone is not a sufficient basis by default. V0.9 (IRR) uses the tranche III lender cash-flow ledger.

## 2. Rules for every block

- Legacy engine, generator, contract execution, risk and comparison code are **not edited** except through the minimal registry hooks named in the block. All 436 existing tests run unchanged and pass at every checkpoint.
- Synthetic data only; no calibration claims; no external calls; no new paid or runtime dependencies without approval.
- `docs/METHODOLOGY.md` is updated in the same block as the code it describes; decisions enter `DECISIONS.md` only after owner approval.
- Every unstated timing convention used by a block is named and must be explicitly accepted at run time (recorded in the acknowledgements and fingerprint); missing terms otherwise refuse.
- Reference cases become executable tests in the block named in the reference-case index; each must-fail item becomes a negative test (a deliberately wrong implementation or mutation the test must reject).
- One block at a time; full test suite and `TASKS.md` update at each checkpoint; stop at a safe checkpoint when blocked.

## 3. Tranche I blocks (proposed for approval now)

### T0 — Time grid, calendar, day counts, accrual semantics

- **Scope:** pure module with ISO dates; half-open periods; calendar-month ledger periods with first and last stubs; fiscal-year and investment-year mapping (non-calendar year-ends); schedule generation from an anchor with the EOM roll rule and explicit stub rules; day-count functions ACT/360, ACT/365F, 30E/360 (ISDA), 30/360 Bond Basis; ACT/365F discount year fraction (function only; used in T5); the `[S, E)` accrual-interval convention and its alternative as an explicit option; the adequacy-gate helper comparing a grid with a declared set of material clocks and operating-input granularity.
- **Dependencies:** none. Decisions TD1, TD2, TD13, TD23, TD24, TD34.
- **Reference cases:** day counts of T1 (30E/360 periods all 30 days) and T2 (90/91/92/92); T5 owned days (289; 13-day first period); T8d year fractions (366 and 577 days).
- **Regression tests:** 436 unchanged; a test asserts the module is not imported by any legacy path.
- **Acceptance:** day coverage invariant (each owned day exactly once) over randomised schedules including leap years, EOM anchors and stubs; day counts match hand values exactly; the adequacy helper refuses a grid coarser than any declared clock or operating granularity.
- **Exclusions:** no business-day or holiday calendar; no engine; no schema changes.

### T1 — Contract time schema, `time_grid` input, fail-closed adequacy gate

- **Scope:** `V065-CONTRACT-3` fields (funding and maturity dates; day-count variant; payment, reset, fee, amortisation and PIK-capitalisation frequencies and anchors; roll and stub rules; reset convention and lookback; reporting lag; optional `event_order`); optional `time_grid` economic-input block (absent = legacy, not filled in, fingerprints unchanged); per-term disposition contractual / explicitly accepted convention / unsupported; acceptance of conventions through the existing acknowledgement mechanism; the gate over all material clocks (architecture §3.4). The old-schema → new-schema upgrade remains a separately approved operation; it is not part of T1.
- **Dependencies:** T0. Decisions TD3, TD13, TD34 (fields only for TD12/TD18, whose semantics are tranche II).
- **Reference cases:** field definitions for T1, T2, T5, T13.
- **Regression tests:** existing contracts load and fingerprint identically; the legacy gate behaves as before.
- **Acceptance:** monthly interest on a quarterly grid is refused unless an explicitly accepted partial illustration; a "30/360" without variant is a missing term; business-day terms refused or partial; fingerprints of untouched documents unchanged.
- **Exclusions:** no execution of the new terms; no covenant rules; no amendments.

### T2 — Operating allocation, stubs, annual taxes, trailing-measure history

- **Scope:** day-weighted allocation of flows; carried stocks; seasonality weights and explicit monthly forecasts (anchor vs fixed declaration); reconciliation and conflict rejection; first and last stub fiscal years with owned monthly weights (partial-month share, no extra day fraction); annual F1 taxes **paid at fiscal year-end only**, computed from pre-financing taxable-income components **minus supplied financing deductions** (fixed inputs in T2); stub-year F1 without second proration; vintage counting and horizon tax provision per TD38; TTM construction from post-closing periods and supplied history; the missing-history hierarchy (history → contract rule → accepted labelled fallback → refusal) as a reusable service; separation of cacheable pre-financing components from structure-dependent tax results.
- **Dependencies:** T0, T1. Decisions TD4–TD7, TD16, TD17, TD33, TD36, TD38.
- **Reference cases:** T4, T5a–c, T9 (deterministic), T11 (and T11b as a test that instalments are not offered).
- **Regression tests:** legacy annual forecast and tax untouched; allocated flows re-sum to annual assumptions to 1e-9 on randomised inputs; with the annual-equivalent configuration and the same supplied deductions, annual operating results and F1 taxes equal the legacy values.
- **Acceptance:** T4, T5a–c, T9, T11 exact; conflicting inputs rejected; undefined trailing measures never 0; a cached tax result reused with different supplied deductions is detected.
- **Exclusions:** no debt execution; no intra-year stochastic component; no tax instalments; no covenant evaluation.

## 4. Tranche II blocks (outline; not proposed for approval now)

### T3 — Intra-year stochastic methodology and subannual path set
Scope per architecture §5.3–5.6: stream key 3; revenue-share construction chosen under TD8 (R-B constrained projection recommended); margin re-projection; rate aggregate (TD39); hard bounds by constrained projection (TD11 flagged); latent vs realised diagnostics; `V065-PATHS-1` with lineage; pairing on saved arrays. Cases: T9 (with shocks), T12. Exclusions: native monthly processes; calibration claims; any change to annual generation; no promise of cross-platform regeneration.

### T4a — Dated term-loan ledger and phase DAG
Scheduler and schedule cache (key: contract fingerprint, calendar/grid, closing, horizon, conventions); phases P0–P9; actual-balance accrual; resets in advance and causally in arrears; floors; amortisation; scheduled-PIK accrual and capitalisation; taxes with **actual** financing deductions; live vs reported channels and snapshots; feasible-order sensitivity; operating cash deficits (TD35); no-grace payment-default proxy. **Legacy equivalence limited to term-loan-only structures** with the legacy phase map and legacy semantics. Cases: T1, T2, T3, T5 (interest), T14, T13 (timing fixture). Exclusions: revolver, sweep, refinancing (T4b); K1–K7.

### T4b — Revolver, fees, sweep, maturity, refinancing, replacement
Revolver draws on obligation dates within released availability and the month-end minimum-cash policy; fees; sweeps on stated dates; dated maturity; refinancing on released LTM with the missing-history service; replacement; partial funding. **Legacy equivalence extended to full debt mechanics.** Cases: T6, T7a–c, T10 (mechanics), T14a. Exclusions: covenant restrictions, interventions, PIK toggles.

## 5. Tranche III blocks (outline; not proposed for approval now)

### T5 — Dated outcomes, claims, recovery, lender ledger
`V065-OUTCOMES-1`; claim basis TD20 (no PIK double count); all-facility timing TD40; released-LTM valuation with refusal/fallback (T8c); nominal recovery capped at claims; dated recovery with F6 delay; ACT/365F discounting (T8d); post-horizon receipts retained; sparse lender cash-flow ledger (no IRR). **Legacy equivalence of outcomes and recovery.** Cases: T3 (dated), T8, T10.

### T6 — Risk and comparison integration
`V065-RISK-1`, `V065-COMPARISON-1`; resolution fingerprint in the basis; cross-resolution paired comparison refused; labelled resolution reconciliation report; Shapley on cached pre-financing flows and schedules (never cached taxes). **Legacy equivalence of risk aggregation.** Case: T12.

### T7 — Performance, determinism, adversarial validation
Caches, audit-off default with deterministic single-path re-run, batch evaluation, deterministic chunked parallelism (bit-identical for 1/2/4 workers within one environment), measured benchmarks with environment and run-to-run spread (no "+0 %" claims), measured peak memory including up to 64 cached subset evaluations, legacy-equivalence campaign over randomised structures, look-ahead, leakage, ordering and cache-misuse mutation campaigns. Targets of architecture §11.6 or a documented, owner-reviewed shortfall.

## 6. Resumability

Each session reads `README.md`, `TASKS.md`, `HANDOFF.md`, `CLAUDE.md`, `DEVELOPMENT_QUEUE.md` and this document; takes `.agent/LOCK` on the tranche's canonical branch with a normal push; works on one block; at each checkpoint pushes (non-force), records the next unfinished step and the exact test count in `TASKS.md`/`HANDOFF.md`, and releases the lock when the block is complete or blocked. Acceptance criteria are checkable by `python -m unittest discover -s tests`, so a fresh session can verify state without chat history.

## 7. Not proposed

V0.7 covenants, V0.8 interventions and amendments, PIK policies K1–K7, tax instalments, IRR, AI ingestion, dashboards, calibration, native monthly stochastic processes, business-day calendars, the contract schema-upgrade operation and compiled extensions all need their own approval.

## 8. Next action

ChatGPT re-review of revision 1; then the owner's explicit decision on architecture §13.1 and tranche I (T0–T2) only. No implementation until then.
