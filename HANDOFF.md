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

- Task ID and status: V06-COMPARE — In Progress. V0.6.0–V0.6.2 complete with tests; V0.6.3–V0.6.5 library code written and smoke-tested, tests pending.
- Branch: dev/v0.6-compare. Lock: .agent/LOCK (manual session).
- Completed since b9cbc46:
  - credit_engine/comparison/uncertainty.py: paired SE and normal interval rule, Newcombe method 10 (reproduces CAMIS and ratesci), shared-index paired bootstrap with Bonferroni, incremental distribution and worst-1% tail.
  - attribution.py: ChangeGroup; subsets through apply_change and evaluate_contract_outcomes; evaluation-fingerprint cache; feasibility table; D10 dependency refusal; group-local resolve_dependency binding; OAT, residual, pairwise, sequential illustration, exact Shapley with an efficiency check.
  - output.py: V06-COMPARISON-1 compare_outcomes, save/load with fingerprint.
- Tests run and actual results: 355/355 existing (Python 3.13); new modules smoke-tested only.
- Exact next action: tests for V0.6.3–V0.6.5 (Newcombe references and cases, paired SE/bootstrap consistency with V0.5, Bonferroni, tail, deterministic and identical handling, attribution R2 math and engine cases, output save/load); then the simulate.py compare CLI and examples/compare demo; then V0.6.6 validation (reference implementation, ≥ 200 randomized, coverage experiments, mutation harness), docs (METHODOLOGY §15), PR.
