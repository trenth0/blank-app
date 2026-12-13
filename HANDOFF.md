# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged milestone: V041-INTEGRITY (PR #7, merge 885b4fa). Earlier: V04-PATHS (PR #6), V0.3 (PR #4), coordination (PR #5).
Current task: V042-CONTRACTS (V0.4.2), In Progress on dev/v0.4.2-contract-schema. Approved by the owner on 2026-12-13 (see DEVELOPMENT_QUEUE.md).
Product vision expanded on 2026-12-13: a two-system design (System A quantitative backend = this repo; System B AI analyst workspace = separate, not started). See PRODUCT_VISION.md.
Known issues: F1–F7 open; R1 decided (revolver PIK is a temporary supported-feature limitation). Synthetic data only.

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

- Task ID and status: V042-CONTRACTS — In Progress (checkpoint 3: examples and tests).
- Branch: dev/v0.4.2-contract-schema. Prior checkpoint commit: 514a38a.
- Lock execution ID / timestamp: see .agent/LOCK.
- Completed since 514a38a: synthetic credit agreement + deal sheet + contract JSON (examples/contracts/, document hashes recorded); contract layer made NumPy-free (contracts/hashing.py, same canonical JSON definition, test asserts equality); normalization made idempotent (cash_pay_only accepts an explicit pik_rate of 0 — found by tests); issues on changed/removed terms are marked superseded and kept, and an open material issue still blocks until explicitly resolved; document_hash_problems helper. New tests: tests/test_contracts_schema.py, tests/test_contracts_behaviour.py (+38).
- Tests run and actual results: 187/187 pass on Python 3.13 and 3.12 (149 baseline unchanged + 38 new). Exact equivalence: shipped, unitranche and V0.2 example under every scenario; 25 stochastic paths x 2 structures; 150 randomized round trips; 5 planted adapter defects detected, identity not flagged.
- Exact next action: docs/CONTRACT_SCHEMA.md, docs/PIK_POLICIES_SPEC.md (specs + hand-calculated reference cases, not implemented), docs/CONTRACT_EXECUTION_ARCHITECTURE.md; METHODOLOGY contract-layer section; README; DECISIONS (new items for owner); Python 3.10 run; PR.
- PR URL: none yet.
