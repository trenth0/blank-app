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

- Task ID and status: V041-INTEGRITY — FIX_REQUIRED correction cycle 1 (review comment 7665270610 on 5bb1efb), In Progress.
- Branch: dev/v0.4.1-path-integrity.
- Prior checkpoint commit: 5cec48c (lock for correction cycle 1). Reviewed head: 5bb1efb.
- Lock execution ID / timestamp: see .agent/LOCK.
- Completed:
  - V041-R01: PathSet.__init__ now runs the full integrity verification (everything load checks except file hashes) for every route — generate(), load(), direct constructor; construction fails on any problem. A private verification token (set only by a successful __init__) is required by evaluate_path/evaluate_paths before anything is read; objects created without __init__ are refused. copy/deepcopy return the same immutable object; pickling refused (use save/load). Single-path evaluation still does not re-hash; batch start/end re-verify.
  - V041-R02: path_ids is a read-only property (tuple); all attributes frozen after construction (set/delete raise AttributeError). Arrays stored as immutable bytes; internal ndarray headers never exposed; `arrays` returns NEW headers over the bytes on every access (their .base is the bytes object), so caller shape/dtype changes or setflags cannot affect the set.
  - Defect found while testing: evaluate_path read path-set attributes before checking the token (unclear AttributeError for unverified objects) — fixed (token checked first).
  - Tests: new tests/test_paths_review_v041.py (8). Three earlier tests updated to the stronger behaviour (inconsistent sets are now rejected at construction rather than at batch/save time).
- Tests run and actual results: 148/148 pass locally (Python 3.13.18, NumPy 2.5.3).
- Exact next action: Phase 2 validation — full suite on 3.10/3.12; repeat 120-config campaign (seed 41) + additional seeds with new coverage dimensions toward >=500,000 evaluations; planted-defect checks including R01/R02 mutations; benchmarks. Then docs/V05_RISK_PROPOSAL.md and docs/VALIDATION_STRATEGY.md (documentation only), PR update, CLAUDE RESPONSE, release lock.
- PR URL: https://github.com/trenth0/blank-app/pull/7
