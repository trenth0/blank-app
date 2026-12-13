# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged milestone: V05-RISK (PR #9, merge eea0b47). Earlier: V042-CONTRACTS (PR #8), V041-INTEGRITY (PR #7), V04-PATHS (PR #6), V0.3 (PR #4), coordination (PR #5).
Current task: V06-COMPARE (V0.6), In Progress on dev/v0.6-compare. Approved by the owner on 2026-12-13 ~16:33 UTC; full scope in DEVELOPMENT_QUEUE.md, decisions V6-D1–D11 in DECISIONS.md.
Product vision expanded on 2026-12-13: a two-system design (System A quantitative backend = this repo; System B AI analyst workspace = separate, not started). See PRODUCT_VISION.md.
Known issues: F1, F2, F6 implemented (V0.5); V6-D1–D11 approved for V0.6; F3, F4, F5, F7 and K1–K7 open; R1 decided (revolver PIK is a temporary supported-feature limitation). Synthetic data only.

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

- Task ID and status: V06-COMPARE — In Progress. V0.6.0–V0.6.5 complete; V0.6.6 validation code complete (checkpoint). Remaining: docs, full checks, PR.
- Branch: dev/v0.6-compare. Lock: .agent/LOCK (manual session).
- Completed since 92c8698:
  - tests/comparison_reference.py (independent plain implementation incl. the closed-form 3-factor Shapley) and tests/test_comparison_validation.py (250 random synthetic pairs + engine pairs on 3 anchors and 2 structures, antisymmetry, migration identities, multi-alternative = independent pairs, regular-population coverage diagnostic).
  - validation/coverage_v06.py: seeded coverage. N=2000 regular: normal 93.7%, bootstrap 94.3%, Newcombe 95.7%. N=500: normal 92.0% (finite-sample skew, converges with N; not tuned). Rare: normal interval withheld in 99.9% of runs, bootstrap 80.7% (flagged unreliable), Newcombe 99.8%. Degenerate: no normal interval; bootstrap zero width (flagged).
  - validation/compare_mutations.py: 21/21. Two gaps found and closed: a lender-frequency Δ sign test, and a shared-index bootstrap recomputation test (the first pairing mutation was harmless and was replaced).
- Tests run and actual results: 390/390 (Python 3.13).
- Exact next action: docs (METHODOLOGY §15, docs/V06_VALIDATION.md, README, TASKS, queue Ready for Review; note the contract schema-upgrade limitation and the group-local dependency binding); full suites 3.10/3.12/3.13; risk 44/44 and contract 29/29 harnesses; V0.2 equivalence; demo at 10,000 paths; push; PR; CI; release lock.
