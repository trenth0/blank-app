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

- Task ID and status: V05-RISK — In Progress. V0.5.0 complete (checkpoint).
- Branch: dev/v0.5-risk. Lock: .agent/LOCK (manual session).
- Completed: credit_engine/economics.py (shared economic-input fingerprint; deterministic value unchanged); credit_engine/risk/{outcomes,outcome_set,decisions}.py: PathOutcome/FacilityOutcome extraction (borrower, lender, cohorts, exits), immutable fingerprinted OutcomeSet built only through the contract gate, with save/load tamper detection and a deterministic-sample flag; adapter.evaluation_trace; credit_engine.risk added to pyproject packages. tests/test_risk_outcomes.py.
- Observation: the shipped structure on the example settings gives about 6% defaults, mostly maturity defaults with full recovery; only about 0.35% of paths have a loss (rare events).
- Tests run and actual results: 228/228 (Python 3.13).
- Exact next action: V0.5.1 — risk/aggregate.py (nominal metrics, identity, nulls with reason codes, cohorts, exits) and risk/uncertainty.py (Wilson, SE, bootstrap on spawn key 2, convergence, rare-event flags), risk/report.py summarize_risk; independent reference implementation in tests.
