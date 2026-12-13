# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged milestone: V042-CONTRACTS (PR #8, merge cb13a67). Earlier: V041-INTEGRITY (PR #7), V04-PATHS (PR #6), V0.3 (PR #4), coordination (PR #5).
Current task: V05-RISK (V0.5), In Progress on dev/v0.5-risk. Approved by the owner on 2026-12-13 ~05:42 UTC; full scope in DEVELOPMENT_QUEUE.md.
Product vision expanded on 2026-12-13: a two-system design (System A quantitative backend = this repo; System B AI analyst workspace = separate, not started). See PRODUCT_VISION.md.
Known issues: F1, F2, F6 approved for V0.5 (DECISIONS.md); F3, F4, F5, F7 and K1–K7 open; R1 decided (revolver PIK is a temporary supported-feature limitation). Synthetic data only.

Note for scheduled runs: the scheduled task's prompt was written for V04-PATHS (Complete). The authoritative current task is the one marked In Progress in DEVELOPMENT_QUEUE.md. Follow the queue and this handoff.

## Resume protocol

- Read CLAUDE.md, PRODUCT_VISION.md, DEVELOPMENT_QUEUE.md, DECISIONS.md, TASKS.md and docs/METHODOLOGY.md. Read this handoff from main and the canonical task branch if it exists. Inspect latest commits and PRs; do not trust stale status on main alone.
- Do not run if a milestone is awaiting owner review, unless an explicitly approved correction exists. If another branch/session for the same task already exists, stop and coordinate rather than fork competing work.
- Acquire the task branch's .agent/LOCK with a unique execution ID and UTC timestamp using a normal non-force push. A competing push rejection means stop. All manual and scheduled coding sessions must follow the same lock protocol. A fresh lock blocks other writers. A stale lock (>= 5 hours) is only a takeover candidate: verify current head, ownership and no known active writer; if uncertain stop. Use one canonical branch per task, not a different branch per execution.
- Before every mutation/checkpoint push or lock deletion, verify the latest remote lock still belongs to this execution. Refresh timestamp in checkpoints, preferably at least hourly; stop if ownership was lost or remote head changed unexpectedly. Never force-push or delete another owner's lock. On normal completion release your own lock. On interruption, preserve committed checkpoints. A time-based lock is advisory, not proof another process has stopped; stale takeover still requires caution.
- Push small meaningful checkpoints; record exact next action and tests in HANDOFF.md on the task branch. A resumed run starts at the latest pushed checkpoint. Do not claim unpushed work was saved.
- When acceptance criteria are met, run all tests, update documentation/queue/handoff, release own lock, open or update the PR, stop. No automatic merge, paid extra usage, credential storage, new schedules or permission escalation. Owner merges and approves next task.
- A ChatGPT reviewer may suggest corrections; review comments alone are not approval for material methodology changes.

## Latest checkpoint

- Task ID and status: V05-RISK — In Progress. V0.5.0, V0.5.1, V0.5.2 and V0.5.3 COMPLETE. Next: V0.5.4.
- Branch: dev/v0.5-risk. PR: none yet (open one when V0.5.6 is complete).
- Prior checkpoint SHA: c65b7a0 (V0.5.3 part 1); before that 79c9938 (V0.5.2).
- Lock: HELD by execution sched-20261213T0748Z-8712410b (scheduled task, session-bound), see .agent/LOCK.
- Owner coordination note (2026-12-13 06:30 UTC, manual session): "ChatGPT has temporary owner authorization to merge completed, fully reviewed V0.5 work with no unresolved issues and successful independent CI, until 12:30 PM Central on December 13" (= 18:30 UTC). Claude agents never merge. Scheduled agent: work in small, independently tested blocks; push a checkpoint after each; don't repeat completed work or large stress campaigns unnecessarily; no new methodology, paid usage or unapproved features.
- Completed:
  - V0.5.0: credit_engine/risk/{outcomes,outcome_set,decisions}.py and credit_engine/economics.py; tests/test_risk_outcomes.py.
  - V0.5.1: credit_engine/risk/{aggregate,uncertainty,report}.py (nominal metrics, reason-coded nulls, EL identity checks, Wilson/SE/bootstrap on spawn key 2, convergence, rare-event flags, summarize_risk). tests/test_risk_aggregate.py, tests/risk_helpers.py, tests/risk_reference.py; validation/risk_mutations.py 10/10.
  - V0.5.2 (F1): credit_engine/taxes.py (legacy_none / carryforward, indefinite or vintage expiry, oldest-first, annual utilization cap, no refunds or carryback). CompanyStart.tax_loss (built by inputs.company_from_block, also used by PathSet; absent block = legacy and is NOT inserted into stored inputs, so fingerprints are unchanged). Waterfall step 2 applies it with per-path state carried by run_structure; rows add tax_loss_mode, nol_opening/generated/used/expired/closing, taxable_income_after_nol. Validation: nested company.tax_loss_carryforward rules (explicit fields, no silent defaults). Reconciliation: NOL roll-forward, opening = prior closing, used ≤ min(opening, cap × positive TI). outcome_set reads the mode via taxes.tax_loss_mode. METHODOLOGY §3.1.
  - V0.5.3 part 1 (F2 engine): credit_engine/availability.py (full_commitment / limit_schedule with no_new_draws_only / draw_stop on the PRIOR year-end row with explicit first-year and undefined-metric treatments; metrics gross/net leverage, interest_coverage, minimum_cash, minimum_ebitda; minimum_liquidity excluded). FacilityTerms.availability (default FULL; absent block not inserted). Waterfall step 4 uses draw capacity; run_structure passes the prior row. Rows: draw_capacity, draws_stopped; facility rows: availability_type, borrowing_limit, draw_capacity, draws_stopped. Validation: revolvers only, explicit fields, borrowing bases/mandatory prepayment refused, renewal of a restricted revolver refused. Reconciliation: draw ≤ capacity ≤ limit − opening; no draw when stopped; limit ≤ commitment. METHODOLOGY §3.2. tests/test_availability.py (15).
  - V0.5.3 part 2 (F2 contract layer): schema V05-CONTRACT-2 (schema.CONTRACT_SCHEMA_V2; V042-CONTRACT-1 still accepted, normalized output keeps the document's own version, golden fingerprints unchanged). Registry: limit_schedule and metric_draw_stop (supported, min_schema -2), DEFICIENCY_TREATMENTS (only no_new_draws_only executable), DRAW_STOP_METRICS (minimum_liquidity refused), first-year/undefined/observation registries. schema._availability_reasons refuses unsupported variants and renewal of restricted revolvers. Adapter maps limit_schedule -> engine limit_schedule and metric_draw_stop -> engine draw_stop (and back in financing_to_contract, which emits -2 only when a restriction exists); coverage tables extended; traces report the version's own schema version. risk/decisions.RESULT_STATUS now the V0.5 status (F1/F2 integrated). tests/test_contracts_availability.py (8). validation/contract_mutations.py: 2 patterns updated, 7 F2 mutations added (29 total), new test module included.
- Files changed (V0.5.3 part 2): credit_engine/contracts/{registry.py, schema.py, adapter.py}, credit_engine/risk/decisions.py, tests/test_contracts_availability.py (new), tests/test_contracts_schema.py (refusal message fragment: F2 is no longer "open"; refusal still asserted), tests/test_risk_aggregate.py (status label), validation/contract_mutations.py, docs/{CONTRACT_SCHEMA.md, METHODOLOGY.md}, HANDOFF.md, DEVELOPMENT_QUEUE.md, TASKS.md.
- Files changed (V0.5.3 part 1): credit_engine/{availability.py (new), inputs.py, waterfall.py, validation.py, reconciliation.py}, tests/test_availability.py (new), docs/METHODOLOGY.md, HANDOFF.md, DEVELOPMENT_QUEUE.md, TASKS.md.
- Files changed (V0.5.2): credit_engine/{taxes.py (new), inputs.py, waterfall.py, validation.py, reconciliation.py, paths/pathset.py, risk/outcome_set.py}, tests/test_tax_loss.py (new, 14 tests), docs/METHODOLOGY.md, HANDOFF.md, DEVELOPMENT_QUEUE.md, TASKS.md.
- Tests run and actual results (Python 3.13.18): after V0.5.3 part 2, full suite 287/287 OK; validation/contract_mutations.py 29/29; validation/risk_mutations.py 10/10. After V0.5.3 part 1, full suite 279/279 OK; legacy identity re-run (312 cases, 0 differences excluding the new availability/NOL keys); validation/risk_mutations.py 10/10; validation/contract_mutations.py 22/22; python model.py OK. After V0.5.2: 264/264 OK. Legacy identity: every row and facility value for all scenarios of assumptions.json and the V0.2 example under the shipped and unitranche structures, plus 300 stochastic paths (seed 7), compared before/after: 312 cases, 0 differences (only the new NOL/mode keys added). python model.py runs.
- Risks/decisions: none new. Routine choices within the F2 approval, recorded for review: (1) renewal of a restricted revolver is refused rather than specified (the notes allowed refusal); (2) available_liquidity/undrawn_commitments remain commitment-based and the year's capacity is reported separately as draw_capacity; (3) the commitment fee base is unchanged (commitment - principal), disclosed in METHODOLOGY §3.2.
- Exact next action: V0.5.4 (economic dependency resolution via resolve_dependency in schema -2, and derive_path_set with lineage), following the notes below. Then V0.5.5 → V0.5.6.

### Implementation notes for V0.5.2–V0.5.6 (routine choices consistent with the approvals; follow unless a genuinely new methodology question appears)

**V0.5.2 F1.** Optional `company.tax_loss_carryforward` block (economic input):
- `{"mode": "legacy_none"}`, or `{"mode": "carryforward", "opening_balance": x ≥ 0, "utilization_cap_pct": 0 < c ≤ 1, "expiry_years": null}`.
- Expiry, only if explicit: `expiry_years` integer ≥ 1 plus `opening_vintages: [{generated_year ≤ 0, amount ≥ 0}]` and `utilization_order: "oldest_first"`; then `opening_balance` is not allowed. A loss from year v is usable in years v+1..v+n and expires at the end of year v+n after that year's use.
- Each year: taxable income as today, then use min(available, cap × positive taxable income) oldest first; a negative taxable income adds a vintage for that year; no refunds.
- If the block is absent, treat it as legacy_none and disclose that. **Do not insert defaults into stored company records**, which would change existing path-set input fingerprints.
- Code: add the field to validation COMPANY (nested validation), to CompanyStart (default None) and to the PathSet constructor (build from the stored company). Carry per-path state in run_structure/step_year.
- Add row fields nol_opening, nol_generated, nol_used, nol_expired, nol_closing, taxable_income_after_nol, plus a reconciliation roll-forward check.
- Legacy results must be bit-identical (equivalence script and full suite). decisions_in_force tax_loss_mode is read from the company block.
- Tests: hand-calculated loss→profit, cap binding (50% cap: offset min(30, 25)), expiry, opening balance, per-path reset, legacy identity.

**V0.5.3 F2.** Engine revolver `availability` block (V0.3 financing dict):
- `{"type": "full_commitment"}` (default).
- `{"type": "limit_schedule", "limit": number or per-year list, "deficiency_treatment": "no_new_draws_only"}`: incremental availability = max(0, min(commitment, limit_t) − outstanding).
- `{"type": "draw_stop", "condition": {metric, operator, threshold}, "observation": "prior_year_end", "first_year": {"treatment": "opening_value", "value": x} | {"treatment": "block_new_draws"} | {"treatment": "permit_new_draws"}, "undefined_metric_treatment": "block_new_draws" | "permit_new_draws"}`: new draws are stopped for year t when the condition is TRUE on the prior year-end metric.
- Metrics from the prior row, per the contract registry definitions: gross/net leverage (undefined if EBITDA ≤ 0), interest_coverage (undefined if cash interest + fees = 0), minimum_cash, minimum_ebitda. minimum_liquidity is excluded (circular with availability).
- Outstanding debt is never repaid by these rules; the commitment-fee base is unchanged (disclose). Renewal of a restricted revolver is refused (unsupported) unless the replacement's availability is specified.
- Row fields: borrowing_limit, draw_capacity, draws_stopped; reconciliation check draws ≤ capacity.
- Contract schema: new version string `V05-CONTRACT-2` with new types `limit_schedule` and `metric_draw_stop`. V042-CONTRACT-1 documents stay valid and their golden fingerprints unchanged. Old `borrowing_base` / `draw_stop_conditions` stay refused; mandatory_prepayment and not_specified deficiency are refused. Update the adapter coverage tables and validation/contract_mutations.py patterns.
- Tests: two-revolver limit, deficiency, draw stop with undefined metric both ways, year-1 treatments, a no-look-ahead planted defect (current-year metric must be detected), bit-identity under full_commitment.
- After V0.5.3, change risk/decisions.RESULT_STATUS from "development result" to the V0.5 status.

**V0.5.4.**
- Schema -2: `open_dependencies[].resolution = {method: "economic_inputs_reconciled" | "documented_assumption", economic_inputs_fingerprint, analyst, reason, assumption?}`, set via a new change operation `resolve_dependency`.
- A dependency is resolved only if the resolution's economic fingerprint equals the evaluation's (credit_engine.economics). Pass that fingerprint through the adapter; the evaluation scope is complete only when every dependency is resolved.
- `derive_path_set(path_set, changes, reason, analyst)`: only company opening_cash, minimum_cash, tax_loss_carryforward, scenario recovery and market.refinancing may change. Prove the generation inputs (anchors, opening_revenue, settings) are unchanged, keep the arrays, recompute the input fingerprint, and record metadata `lineage` {parent input and path-set fingerprints, changes, reason, analyst}. PathSet checks that the lineage parent path_set_fingerprint equals its own.
- A comparison helper classifies pure_contract vs contract_and_economic_input vs economic_input, and refuses pairing across different arrays.

**V0.5.5 F6.** Create credit_engine/risk/discount.py with validate_economic_loss_settings({recovery_delay_years ≥ 0, discount_rate fixed ≥ 0}) and economic_loss(outcome_set, s) (report.py already calls these). Per path: R_PV = R/(1+r)^δ; economic loss at default = EAD − R_PV; PV at the analysis date = that /(1+r)^τ. Report borrower and lender levels, economic LGD_EW and EL. Use the hand example in V05_RISK_PROPOSAL §4 (EAD 100, R 60, δ 2, r 10% → 50.413; τ 3 → 37.88).

**V0.5.6.**
- Integrated validation (reference tests per the owner list, targeted randomized and mutation runs: extend validation/risk_mutations.py).
- `simulate.py risk` CLI.
- Demo in examples/risk/: synthetic contract plus economic inputs with NOL and a restricted revolver, 10,000 paths (~7 s per structure); second contract version with altered supported terms on the SAME verified path set, showing pure-contract differences.
- Docs: METHODOLOGY §14, README, TASKS, queue, CONTRACT_SCHEMA.
- Full tests on 3.10/3.12/3.13, CI, PR, release the lock.
