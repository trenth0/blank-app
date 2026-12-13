# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged milestone: V04-PATHS (PR #6, merge 9e6b824). Earlier: V0.3 (PR #4), coordination (PR #5).
Current task: V041-INTEGRITY (V0.4.1), In Progress on dev/v0.4.1-path-integrity. Approved by the owner on 2026-12-13 (see DEVELOPMENT_QUEUE.md).
Known issues: F1–F7 in DECISIONS.md remain open and must not be resolved in this task. P1/P2 decided. Synthetic data only.

Note for scheduled runs: the scheduled task's own prompt was written for V04-PATHS, which is now Complete. The authoritative current task is the one marked In Progress in DEVELOPMENT_QUEUE.md (V041-INTEGRITY). Follow the queue and this handoff.

## Resume protocol

- Read CLAUDE.md, PRODUCT_VISION.md, DEVELOPMENT_QUEUE.md, DECISIONS.md, TASKS.md and docs/METHODOLOGY.md. Read this handoff from main and the canonical task branch if it exists. Inspect latest commits and PRs; do not trust stale status on main alone.
- Do not run if a milestone is awaiting owner review, unless an explicitly approved correction exists. If another branch/session for the same task already exists, stop and coordinate rather than fork competing work.
- Acquire the task branch's .agent/LOCK with a unique execution ID and UTC timestamp using a normal non-force push. A competing push rejection means stop. All manual and scheduled coding sessions must follow the same lock protocol. A fresh lock blocks other writers. A stale lock (>= 5 hours) is only a takeover candidate: verify current head, ownership and no known active writer; if uncertain stop. Use one canonical branch per task, not a different branch per execution.
- Before every mutation/checkpoint push or lock deletion, verify the latest remote lock still belongs to this execution. Refresh timestamp in checkpoints, preferably at least hourly; stop if ownership was lost or remote head changed unexpectedly. Never force-push or delete another owner's lock. On normal completion release your own lock. On interruption, preserve committed checkpoints. A time-based lock is advisory, not proof another process has stopped; stale takeover still requires caution.
- Push small meaningful checkpoints; record exact next action and tests in HANDOFF.md on the task branch. A resumed run starts at the latest pushed checkpoint. Do not claim unpushed work was saved.
- When acceptance criteria are met, run all tests, update documentation/queue/handoff, release own lock, open or update the PR, stop. No automatic merge, paid extra usage, credential storage, new schedules or permission escalation. Owner merges and approves next task.
- A ChatGPT reviewer may suggest corrections; review comments alone are not approval for material methodology changes.

## Latest checkpoint

- Task ID and status: V041-INTEGRITY — Ready for owner merge. ChatGPT re-review of 6a3a348 (comment 7665728068): OWNER_DECISION_REQUIRED for R1 only; R01/R02 resolved. Owner decided R1 on 2026-12-13.
- Branch: dev/v0.4.1-path-integrity.
- Prior checkpoint commit: 11961a4 (lock to record decision); before that 6a3a348 (cycle 1 complete).
- Lock execution ID / timestamp: manual-chat-20261213T042747Z-31cda1e7 — RELEASED in this commit. CI run 49066759556 on e78ab6c: all four jobs success, 149 tests each.
- Completed: DECISIONS.md R1 recorded as decided — option (a) approved only as a TEMPORARY supported-feature limitation; revolver PIK to be governed eventually by submitted contractual provisions (needs its own approved specification/task, not V0.4.1 or V0.4.2). Validation message, regression test, METHODOLOGY input table, VALIDATION_V041 §7.2 and DEVELOPMENT_QUEUE updated to match. No behaviour change: revolver PIK is still rejected; term-loan PIK unchanged.
- Tests run and actual results (LOCAL): 149/149 (Python 3.13.18, NumPy 2.5.3); targeted modules test_paths_review_v041, test_validation, test_paths_integrity pass.
- Outstanding decisions: F1–F7; V05 proposal §9 items, plus ChatGPT's V05 proposal recommendations in comment 7665728068 (for owner consideration; proposal not yet revised).
- Exact next action: none. Owner reviews/merges PR #7. Do NOT start V0.4.2 or V05-RISK without owner approval.
- PR URL: https://github.com/trenth0/blank-app/pull/7
