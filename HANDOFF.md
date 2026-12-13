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

- Task ID and status: V041-INTEGRITY — In Progress (checkpoint 4: stress campaign tooling).
- Branch: dev/v0.4.1-path-integrity (created from main 9e6b824).
- Prior checkpoint commit: 05a860f (checkpoint 3: environment and packaging, V04-I04).
- Lock execution ID / timestamp: see .agent/LOCK.
- Completed since checkpoint 3:
  - validation/stress_campaign.py: seeded campaign. Balanced, independently shuffled levels per dimension (horizons 1/3/5/7/10; revenue vol 0.03/0.10/0.35; persistence 0/0.5/0.9; correlations positive/zero/negative/singular(+1)/singular(-1); margins healthy/thin/negative anchors; rates normal/zero-floor/high 18%/negative; four recovery settings; three fixed structures + one seeded random multi-facility structure per config). Checks per evaluated path: reconciliation, finite values, path stops at default, non-negative balances, revolver <= commitment, exited facilities never regain exposure, recovery 0-100% and <= exposure, absolute priority, value conservation, lender loss only with lender exposure; operating paths identical across structures; save/reload identical results (sample); zero-vol equivalence configs; 16 invalid-input cases.
  - tests/test_stress_subset.py: 15 configs x 20 paths slice in regular CI.
  - Manual workflow_dispatch of Tests on 05a860f (run 49061114238): all jobs success, including the new clean-install job.
  - Profiling (1,000 paths, base structure): time is spread across waterfall bookkeeping (~60%: repeated sums over facility flows, facility row construction) and reconciliation (~10%); integrity verification is negligible (twice per batch). Engine left unchanged to preserve exact V0.2/V0.3 equivalence.
- Tests run and actual results: 140/140 pass locally (Python 3.13.18, NumPy 2.5.3).
- Full campaign: running locally (120 configs x 1,000 paths x 2 structures) — results not yet recorded.
- Exact next action: when the full campaign finishes (outputs/validation/campaign.json, git-ignored), record counts/timing/failures in docs/VALIDATION_V041.md; if any failure, reproduce minimally, fix, add regression test; then docs (METHODOLOGY §12 integrity/immutability, README install, BENCHMARKS), final test run, PR.
- PR URL: none yet.
