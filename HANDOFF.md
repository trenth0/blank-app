# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged: V065-TIME proposal (PR #11, docs only, 2c61c9e); last code milestone V06-COMPARE (PR #10, c269dff). Earlier: V05-RISK (PR #9, eea0b47), V042-CONTRACTS (PR #8), V041-INTEGRITY (PR #7), V04-PATHS (PR #6), V0.3 (PR #4), coordination (PR #5).
Current task: V065-TIME tranche I (T0–T2), Ready for Review on dev/v0.65-tranche-1. Tranches II–III NOT approved.
Product vision expanded on 2026-12-13: a two-system design (System A quantitative backend = this repo; System B AI analyst workspace = separate, not started). See PRODUCT_VISION.md.
Known issues: F1, F2, F6 implemented (V0.5); V6-D1–D11 approved and implemented (V0.6); F3, F4, F5, F7 and K1–K7 open; V065 tranche I decisions approved (DECISIONS.md); tranche II–III decisions open; R1 decided. Test baseline 436. Synthetic data only.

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

- Task ID and status: V065-TIME tranche I (T0–T2) — Ready for Review on dev/v0.65-tranche-1, PR #12, correction cycles 1-2 of 3 applied (TI-R01, TI-R02, TI-R03, TI-R02b). Tranches II–III NOT approved.
- Owner decision (2026-12-13 ~23:43 UTC): retain the separate contract timing document and time_grid input, subject to the identity and binding corrections of the review (now applied).
- Cycle 1 summary: canonical immutable storage and verify() for TimeGrid, ContractTiming (combined fingerprint with base version and terms), OperatingAllocation (full-content fingerprint incl. tax rates, stocks, fiscal mapping), TimingAssessment and TaxResult; aggregation refuses other grids; tax cache removed, strict deduction/settings validation on every call, provisional horizon NOL separated from finalized NOL; adequacy covers reporting release dates, reset observation dates, cash-sweep timing, restricted availability (refused) and resolved PIK schedules. METHODOLOGY §16 updated.
- Tests: 545 (436 legacy unchanged + 109 timing; 5 existing timing tests updated where behaviour deliberately changed). Python 3.10 and 3.13 locally; CI on the PR head.
- Exact next action: wait for `CHATGPT REVIEW | <head SHA>`. FIX_REQUIRED → correct only documented in-scope defects (cycles used: 1 of 3). No merge, no tranche II/III, no schema migration. Claude never merges.
