# V065-TIME — Implementation proposal (not approved)

**Status: PROPOSAL ONLY. No block below is authorised.** Implementation starts only after (1) ChatGPT's independent architectural review of `docs/V065_TIME_ARCHITECTURE_PROPOSAL.md` and (2) explicit owner approval of the decisions TD1–TD33 and of each tranche. Companion documents: `docs/V065_TIME_ARCHITECTURE_PROPOSAL.md` (architecture, decisions) and `docs/V065_FINANCIAL_REFERENCE_CASES.md` (T1–T14).

## 1. Recommendation: several milestones in three approval tranches

One milestone would be too large to review (the engine, paths, outcomes, risk and comparison all change). The work is therefore split into eight blocks (T0–T7, with T4 in two parts), each independently testable, grouped into **three tranches** so the owner approves a small, reviewable step at a time. Each block ends at a pushed checkpoint, and a scheduled session can resume from `TASKS.md` and the lock file without reading chat history.

| Tranche | Blocks | Outcome | Approval needed before starting |
|---|---|---|---|
| **I. Foundations** | T0, T1, T2 | Calendar, grid, contract time schema, operating allocation. Nothing yet executes debt on a subannual grid. | Owner decisions TD1–TD7, TD16, TD17, TD23, TD24, TD33 |
| **II. Stochastic and debt engine** | T3, T4a, T4b | Intra-year paths and a dated debt ledger, validated against the legacy engine in the annual-equivalent configuration | TD8–TD15, TD18, TD19, TD26–TD29 and a successful tranche I review |
| **III. Outcomes, risk, comparison, performance** | T5, T6, T7 | Dated outcomes and recovery, risk/comparison integration, benchmarks, adversarial validation | TD20–TD22, TD25, TD30–TD32 and a successful tranche II review |

Each tranche is a separate PR with its own ChatGPT review (max three correction cycles). V0.7 (covenants) must not start before tranche II is merged; V0.9 (IRR) uses the tranche III ledger.

## 2. Rules for every block

- Legacy engine, generator, contract execution, risk and comparison code are **not edited** except through the minimal registry hooks named in the block; all 436 existing tests run unchanged and must pass at every checkpoint.
- Synthetic data only; no calibration claims; no external calls; no new paid or runtime dependencies without approval.
- `docs/METHODOLOGY.md` is updated in the same block as the code it describes; decisions are recorded in `DECISIONS.md` only after owner approval.
- New functionality has tests; reference cases T1–T14 become executable tests in the block that implements them; each "must fail" case becomes a negative test (a deliberately wrong implementation or mutation the test must reject).
- Work on one block at a time; run the full test suite and update `TASKS.md` at each checkpoint; stop at a safe checkpoint when blocked.

## 3. Blocks

### T0 — Time-grid, calendar and day-count library

- **Scope:** pure, side-effect-free module: calendar dates, half-open periods, month-end ledger periods, stub first period, fiscal-year mapping (non-calendar year-end), day-count functions (30/360, ACT/360, ACT/365F), year fractions, the ledger-length validation (1/3/6/12 months), and the adequacy-gate helper (finest contract frequency vs grid).
- **Dependencies:** none. Decisions TD1, TD2, TD13 (functions only, defaults not chosen), TD23, TD24.
- **Reference cases:** T1 (day-count arithmetic), T2 (ACT/360 variant day counts), T5 (stub day counts).
- **Regression tests:** 436 unchanged; the module is not imported by any legacy path (checked by a test that imports legacy modules and asserts it is not loaded).
- **Acceptance criteria:** stub, leap-year and non-calendar fiscal-year cases pass; day counts match the hand values exactly; the adequacy helper refuses a coarser grid.
- **Exclusions:** no business-day or holiday calendar; no engine; no schema changes.

### T1 — Contract time schema, `time_grid` input, adequacy gate

- **Scope:** `V065-CONTRACT-3` fields (funding and maturity dates, day count, payment, reset and amortisation frequencies, reset convention, optional `event_order`); an optional `time_grid` economic-input block (absent = legacy, not filled in, fingerprint-preserving); disposition of each time term as contractual / analyst convention / unsupported; the grid-adequacy gate; the typed change request for adding time terms. The old-schema → new-schema upgrade stays an **explicit, separately approved** operation (the known V042→V05 limitation is not silently removed).
- **Dependencies:** T0; TD3, TD7, TD13, TD18 (default order as data only).
- **Reference cases:** T1, T2, T13 (field definitions for dates).
- **Regression tests:** existing contracts load and fingerprint identically; unsupported time terms are still refused in the legacy gate; new gate refusals are reason-coded.
- **Acceptance criteria:** a contract with monthly interest on a quarterly grid is refused or labelled partial illustration; a missing day count is refused or flagged; fingerprints of untouched documents are unchanged.
- **Exclusions:** no execution of the new fields; no covenant rules; no amendments.

### T2 — Operating forecast allocation, seasonality, taxes

- **Scope:** annual→monthly allocation of flows (day-weighted default), carried stocks, seasonality weights, explicit monthly forecast reconciliation and conflict rejection, stub and non-calendar fiscal years, tax payment timing (year-end first), NOL annual reconciliation, optional YTD instalments, TTM and undefined-history rules.
- **Dependencies:** T0, T1; TD4–TD7, TD16, TD17, TD33.
- **Reference cases:** T4, T5, T9, T11.
- **Regression tests:** legacy annual forecast untouched; allocated flows re-sum to annual assumptions to 1e-9 for randomised inputs; annual-equivalent configuration reproduces annual operating results.
- **Acceptance criteria:** T4, T5, T9, T11 exact; conflicting inputs rejected with messages; no silent rescaling.
- **Exclusions:** no debt; no stochastic intra-year component; no covenant evaluation.

### T3 — Intra-year stochastic methodology and immutable subannual path set

- **Scope:** `extend_path_set()`; stream key 3 for the intra-year component; zero-aggregate construction for revenue, margin and rate; separate analyst intra-year parameters (default zero); `V065-PATHS-1` format with lineage and fingerprint; diagnostics (aggregation identities, mean-share bias, bound exceedances); pairing and refusal rules.
- **Dependencies:** T0–T2; TD8–TD11.
- **Reference cases:** T9 (seasonality × shock), T12 (identical paths).
- **Regression tests:** streams 0–2 byte-identical to V04 sets; zero intra-year volatility reproduces deterministic allocation exactly; fingerprint stable across runs and platforms.
- **Acceptance criteria:** annual aggregates exact to 1e-9 for every path; documented diagnostics; no use of annual volatility divided by √12.
- **Exclusions:** no native monthly processes; no calibration claims; no change to annual path generation.

### T4a — Dated term-loan ledger and event scheduler

- **Scope:** scheduler (order key, event catalogue for funding, accrual, interest and principal payment, maturity, payment default), actual-balance accrual with day count, floating resets and floor, amortisation, scheduled PIK accrual with capitalisation dates, cash/accrued/PIK sub-ledgers, snapshots with availability dates and the no-look-ahead read API, ordering-sensitivity diagnostic.
- **Dependencies:** T0–T3; TD12–TD15, TD18, TD19, TD29.
- **Reference cases:** T1, T2, T3, T14.
- **Regression tests:** annual-equivalent configuration reproduces the legacy engine to 1e-9 on shipped assumptions and randomised structures; look-ahead mutation fails; permuted same-date input order gives identical results.
- **Acceptance criteria:** T1, T2, T3, T14 exact; reconciliation identities hold every period; ledger roll-forwards close.
- **Exclusions:** no revolver, sweep, refinancing (T4b); no PIK policies K1–K7; no covenants.

### T4b — Revolver, fees, sweep, maturity, refinancing, replacement

- **Scope:** revolver draw/repay with availability, commitment fees on balance segments, sweeps on contract dates, dated maturity and refinancing (capacity on last available LTM), replacement facilities, partial funding shortfalls, funding-order semantics. F3/F4/F5/F7 conventions are used as already implemented in the annual engine; their open status is unchanged.
- **Dependencies:** T4a; TD26–TD28.
- **Reference cases:** T6, T7, T10 (mechanics), T14a.
- **Regression tests:** annual-equivalent configuration still reproduces legacy on revolver/refinancing structures; a facility-level reconciliation of the cash waterfall.
- **Acceptance criteria:** T6, T7 exact; conservation of cash; availability never negative.
- **Exclusions:** no covenant-driven restrictions; no interventions; no PIK toggles.

### T5 — Dated outcomes, recovery and lender cash-flow ledger

- **Scope:** `V065-OUTCOMES-1`: dated default events, claims including accrued interest, recovery valuation on LTM at the default date, dated recovery with F6 delay and discounting from default and analysis dates, facility-specific lender ownership, dated exit and replacement entry, sparse lender cash-flow ledger (no IRR).
- **Dependencies:** T4b; TD20–TD22, TD30.
- **Reference cases:** T3 (default date), T8, T10.
- **Regression tests:** derived default fiscal year aggregates match legacy definitions in the equivalent configuration; borrower-default / lender-EAD / lender-loss distinctions preserved.
- **Acceptance criteria:** T8, T10 exact; zero-EAD defaults retained in PD; recoveries sum to distributable value.
- **Exclusions:** no IRR; no covenant events; no interventions.

### T6 — Risk and comparison integration

- **Scope:** `V065-RISK-1` and `V065-COMPARISON-1`: same estimators on dated outcomes (annual and sub-year bucket reporting), time-resolution fingerprint in the comparison basis, refusal of cross-resolution comparisons, a separate labelled resolution reconciliation report, Shapley compatibility with schedule and economic-flow caches.
- **Dependencies:** T5; TD25.
- **Reference cases:** T12.
- **Regression tests:** V0.5 risk and V0.6 comparison tests unchanged; paired-migration arithmetic identical to V0.6 on equivalent inputs.
- **Acceptance criteria:** T12 exact; mixed-resolution comparisons refused with a reason code; reconciliation report labelled as not a contractual comparison.
- **Exclusions:** no new estimators; no covenant attribution; no dashboards.

### T7 — Performance, determinism and adversarial validation

- **Scope:** immutable economic-flow cache, schedule cache, audit-off default with single-path re-run, batch evaluation, deterministic chunked process-pool parallelism (bit-identical for 1/2/4 workers), benchmarks documented in `docs/BENCHMARKS.md` (measured vs estimated clearly separated), legacy-equivalence campaign over randomised structures, look-ahead and ordering mutation campaigns.
- **Dependencies:** T6; TD31, TD32.
- **Reference cases:** all T1–T14 re-run end to end.
- **Regression tests:** all previous.
- **Acceptance criteria:** targets of architecture §11.6 or a documented, owner-reviewed shortfall; results identical across worker counts and audit modes.
- **Exclusions:** no compiled extensions or new dependencies; no accuracy trade-offs.

## 4. Dependency graph

`T0 → T1 → T2 → T3 → T4a → T4b → T5 → T6 → T7` (T2 and T3 may proceed in parallel after T1 if the owner prefers; the recommended order is sequential to keep each review small).

## 5. Resumability

Every block begins by reading `README.md`, `TASKS.md`, `HANDOFF.md`, `CLAUDE.md`, `DEVELOPMENT_QUEUE.md` and this document; takes the `.agent/LOCK`; works on `dev/v0.65-<block>`; and ends each checkpoint by pushing (non-force), updating `TASKS.md` with the next unfinished step and the exact test count, and releasing the lock only when the block is complete or blocked. A block's acceptance criteria are checkable by command (`python -m unittest discover -s tests`), so a fresh session can verify state without chat history.

## 6. What is not proposed

V0.7 covenants, V0.8 interventions and amendments, PIK policies K1–K7, IRR, AI ingestion, dashboards, calibration, native monthly stochastic processes, holiday calendars and compiled extensions are all outside this proposal and each needs its own approval.

## 7. Next action

Await ChatGPT's independent architectural review of this proposal, then the owner's explicit decision on TD1–TD33 and on tranche I. No implementation until then.
