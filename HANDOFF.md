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

- Task ID and status: V041-INTEGRITY — correction cycle 1 complete; Ready for Review (awaiting ChatGPT re-review and owner merge).
- Branch: dev/v0.4.1-path-integrity.
- Prior checkpoint commit: c72f869 (proposal documents). Reviewed head: 5bb1efb.
- Lock execution ID / timestamp: manual-chat-20261213T035905Z-95cfd895 — RELEASED in this commit (.agent/LOCK deleted).
- Completed in cycle 1: V041-R01 (full verification in PathSet.__init__; token required before evaluation; copy/pickle guards); V041-R02 (frozen attributes, read-only path_ids, fresh array headers over immutable bytes); finding R1 (revolver PIK) rejected at validation, owner decision recorded; edge stress profile; 4 campaigns = 760,848 evaluations, 0 failures (seed-41 repeat: 120/120 identical fingerprints); planted defects A–G detected, control 0; benchmarks; docs/V05_RISK_PROPOSAL.md and docs/VALIDATION_STRATEGY.md (proposals only); METHODOLOGY §12.6, VALIDATION_V041 §7, BENCHMARKS, queue, TASKS.
- Files changed in cycle 1: credit_engine/paths/{pathset,evaluate}.py, credit_engine/validation.py (revolver PIK rule), tests/test_paths_review_v041.py (new), tests/test_paths_integrity.py (3 tests updated to the stronger behaviour), validation/stress_campaign.py (edge profile, robustness), DECISIONS.md (R1), DEVELOPMENT_QUEUE.md, HANDOFF.md, TASKS.md, docs/{METHODOLOGY,VALIDATION_V041,BENCHMARKS,V05_RISK_PROPOSAL,VALIDATION_STRATEGY}.md.
- Tests run and actual results (LOCAL): 149/149 on Python 3.13.18/NumPy 2.5.3, 3.12.13/2.5.5, 3.10.20/2.2.6.
- CI (independent, run 49065150914 on 08609bd): success — test (3.10) Python 3.10.22/NumPy 2.2.6 149 OK; test (3.12) 3.12.16/2.5.5 149 OK; test (3.13) 3.13.18/2.5.5 149 OK; clean-install 149 OK.
- Outstanding decisions: R1 (revolver PIK), F1–F7, V05 proposal §9 items. V05-RISK remains Draft (not started).
- Exact next action: none until review. Wait for `CHATGPT REVIEW | <new head SHA>`; follow the PR #5 protocol (correction cycles used: 1 of 3).
- PR URL: https://github.com/trenth0/blank-app/pull/7
