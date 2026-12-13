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
- Prior checkpoint commit: cbfbb2c (R01/R02 implementation). Reviewed head: 5bb1efb.
- Lock execution ID / timestamp: see .agent/LOCK.
- Completed since cbfbb2c:
  - validation/stress_campaign.py: new `--profile edge` (previously untested combinations: horizons 1/2/12/20/30, yearly and extreme revenue volatility up to 1.0, near-singular and rank-1 correlations, persistence 0.95/0.99, tight clipping bounds, 1-path sets, 3-8 facility structures with zero commitments, zero principal, 100% amortisation, maturity year 1, 1-year refinancing terms, huge cash contributions, zero/very large minimum cash, extreme recovery settings, closed or strict refinancing markets).
  - FINDING R1 (edge campaign, seed 7): V0.3 validation accepted `pik_rate` on revolvers; capitalised PIK took a fully drawn revolver above its commitment, so the engine's reconciliation refused the result (no wrong number produced). Minimal reproduction recorded. Fail-closed fix: validation now rejects revolver PIK with a clear message; owner decision R1 (alternatives a/b/c) recorded in DECISIONS.md; regression test added; METHODOLOGY input table updated. Edge structures no longer generate revolver PIK; invalid-input list gains this case (17 cases).
- Tests run and actual results: 149/149 pass locally.
- In progress: full campaigns running locally (standard seed 41 repeat, standard seed 4242, edge seed 7; 120 configs x 1,000 paths each) — results land in outputs/validation/ (git-ignored).
- Also done: docs/V05_RISK_PROPOSAL.md and docs/VALIDATION_STRATEGY.md (documentation only); planted-defect checks A–G all detected (control 0); standard campaigns seed 41 (repeat: 120/120 identical path-set fingerprints vs first run) and seed 4242: 240,000 evaluations each, 0 failures.
- Exact next action: wait for edge campaign seed 7 (outputs/validation/campaign_edge_seed7.json); record; benchmarks; update VALIDATION_V041.md, queue, PR; CLAUDE RESPONSE; release lock.
- PR URL: https://github.com/trenth0/blank-app/pull/7
