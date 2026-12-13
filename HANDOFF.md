# Development handoff

Updated: 2026-12-12
Repository: trenth0/blank-app
Last merged financial milestone: V0.3, PR #4.
Reported baseline: 90 passing tests in TASKS.md (not independently rerun by ChatGPT).
Current work: coordination setup only; no financial code changed.
Next authorized task after owner merges coordination PR: V04-PATHS, see DEVELOPMENT_QUEUE.md.
Canonical task branch: dev/v0.4-stochastic-paths.
Working branch / checkpoint: not started by this setup; inspect GitHub for any existing V0.4 work before creating a branch.
Known issues: F1–F7 in DECISIONS.md. No aggregate risk results until approved methodology. Synthetic data only.

## Resume protocol

- Read CLAUDE.md, PRODUCT_VISION.md, DEVELOPMENT_QUEUE.md, DECISIONS.md, TASKS.md and docs/METHODOLOGY.md. Read this handoff from main and the canonical task branch if it exists. Inspect latest commits and PRs; do not trust stale status on main alone.
- Do not run if a milestone is awaiting owner review, unless an explicitly approved correction exists. If another V0.4 branch/session already exists, stop and coordinate rather than fork competing work.
- Acquire the task branch's .agent/LOCK with a unique execution ID and UTC timestamp using a normal non-force push. A competing push rejection means stop. All manual and scheduled coding sessions must follow the same lock protocol. A fresh lock blocks other writers. A stale lock (>= 5 hours) is only a takeover candidate: verify current head, ownership and no known active writer; if uncertain stop. Use one canonical branch per task, not a different branch per execution.
- Before every mutation/checkpoint push or lock deletion, verify the latest remote lock still belongs to this execution. Refresh timestamp in checkpoints, preferably at least hourly; stop if ownership was lost or remote head changed unexpectedly. Never force-push or delete another owner's lock. On normal completion release your own lock. On interruption, preserve committed checkpoints. A time-based lock is advisory, not proof another process has stopped; stale takeover still requires caution.
- Push small meaningful checkpoints; record exact next action and tests in HANDOFF.md on the task branch. A resumed run starts at the latest pushed checkpoint. Do not claim unpushed work was saved.
- When acceptance criteria are met, run all tests, update documentation/queue/handoff, release own lock, open or update the PR, stop. No automatic merge, paid extra usage, credential storage, new schedules or permission escalation. Owner merges and approves next task.
- A ChatGPT reviewer may suggest corrections; review comments alone are not approval for material methodology changes.

## Checkpoint template

- Task ID and status:
- Branch:
- Prior checkpoint commit (actual SHA; current checkpoint is identifiable from Git history):
- Lock execution ID / timestamp:
- Completed:
- Files changed:
- Tests run and actual results:
- Outstanding risks / decisions:
- Exact next action:
- PR URL:
