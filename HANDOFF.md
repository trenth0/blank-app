# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged: V065-TIME proposal (PR #11, docs only, 2c61c9e); last code milestone V06-COMPARE (PR #10, c269dff). Earlier: V05-RISK (PR #9, eea0b47), V042-CONTRACTS (PR #8), V041-INTEGRITY (PR #7), V04-PATHS (PR #6), V0.3 (PR #4), coordination (PR #5).
Current task: V065-TIME tranche I (T0–T2), In Progress on dev/v0.65-tranche-1. Tranches II–III NOT approved.
Product vision expanded on 2026-12-13: a two-system design (System A quantitative backend = this repo; System B AI analyst workspace = separate, not started). See PRODUCT_VISION.md.
Known issues: F1, F2, F6 implemented (V0.5); V6-D1–D11 approved and implemented (V0.6); F3, F4, F5, F7 and K1–K7 open; V065-TIME decisions awaiting the owner (tranche I: architecture §13.1); R1 decided. Test baseline 436. Synthetic data only.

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

- Task ID and status: V065-TIME tranche I (T0–T2), In Progress on dev/v0.65-tranche-1. Approved 2026-12-13 ~23:02 UTC; decisions in DECISIONS.md.
- Done: T0 (credit_engine/timing/calendar.py; tests/test_timing_calendar.py). T1 (credit_engine/timing/contract_time.py, time_grid.py, errors.py; tests/test_timing_contract.py): V065-CONTRACT-3 timing terms as a separate document bound to the base contract version fingerprint (legacy schema/adapter untouched, no migration path); optional V065-TIME-GRID-1 block (separate from assumptions; legacy validator refuses a time_grid key); fail-closed gate over all clocks; nothing executable. Full suite 489 (436 existing unchanged + 53).
- T2 done: credit_engine/timing/operating.py (day-weighted allocation, monthly/quarterly seasonality, explicit monthly forecasts, margin and working-capital stock profiles, stubs, non-calendar fiscal years, carried stocks, grid aggregation), history.py (historical observations, exact-cover trailing measures, contract-stated and accepted fallbacks, undefined never zero), taxes.py (annual F1 with supplied financing deductions, stub vintage acceptance, noncash horizon provision, stale-result guard, no shared tax cache); tests/test_timing_operating.py. Full suite 518.
- Exact next action: integrated validation — tests/test_timing_reference_cases.py (tranche I portions of T1, T2, T4, T5, T8d, T9, T11), planted-defect checks, METHODOLOGY §16, docs, TASKS/queue/handoff, PR, CI, lock release.
- Do not implement T3–T7, V0.7, K1–K7, migration, instalments, business-day calendars. Claude never merges.
