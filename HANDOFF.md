# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged financial milestone: V0.3 (PR #4); coordination files (PR #5).
Current task: V04-PATHS, In Progress on dev/v0.4-stochastic-paths.
Known issues: F1–F7 in DECISIONS.md (unchanged; not approved). No aggregate risk results. Synthetic data only.

## Resume protocol

- Read CLAUDE.md, PRODUCT_VISION.md, DEVELOPMENT_QUEUE.md, DECISIONS.md, TASKS.md and docs/METHODOLOGY.md. Read this handoff from main and the canonical task branch if it exists. Inspect latest commits and PRs; do not trust stale status on main alone.
- Do not run if a milestone is awaiting owner review, unless an explicitly approved correction exists. If another V0.4 branch/session already exists, stop and coordinate rather than fork competing work.
- Acquire the task branch's .agent/LOCK with a unique execution ID and UTC timestamp using a normal non-force push. A competing push rejection means stop. All manual and scheduled coding sessions must follow the same lock protocol. A fresh lock blocks other writers. A stale lock (>= 5 hours) is only a takeover candidate: verify current head, ownership and no known active writer; if uncertain stop. Use one canonical branch per task, not a different branch per execution.
- Before every mutation/checkpoint push or lock deletion, verify the latest remote lock still belongs to this execution. Refresh timestamp in checkpoints, preferably at least hourly; stop if ownership was lost or remote head changed unexpectedly. Never force-push or delete another owner's lock. On normal completion release your own lock. On interruption, preserve committed checkpoints. A time-based lock is advisory, not proof another process has stopped; stale takeover still requires caution.
- Push small meaningful checkpoints; record exact next action and tests in HANDOFF.md on the task branch. A resumed run starts at the latest pushed checkpoint. Do not claim unpushed work was saved.
- When acceptance criteria are met, run all tests, update documentation/queue/handoff, release own lock, open or update the PR, stop. No automatic merge, paid extra usage, credential storage, new schedules or permission escalation. Owner merges and approves next task.
- A ChatGPT reviewer may suggest corrections; review comments alone are not approval for material methodology changes.

## Latest checkpoint

- Task ID and status: V04-PATHS — In Progress (checkpoint 2).
- Branch: dev/v0.4-stochastic-paths (created from main 45558f6).
- Prior checkpoint commit: c377dc5 (checkpoint 1: generator, storage, diagnostics, evaluation interface).
- Lock execution ID / timestamp: see .agent/LOCK (manual-chat-20261213T021033Z-e2032838).
- Completed since checkpoint 1:
  - requirements.txt (numpy>=1.26,<3) for credit_engine.paths and tests; deterministic engine still needs no packages.
  - simulate.py CLI: `generate` (saves npz + metadata + diagnostics; refuses non-empty output dir) and `evaluate` (one path through V0.3 under any financing file; writes CSVs; reconciliation enforced).
  - Tests: tests/test_paths_generation.py (13), tests/test_paths_statistics.py (12), tests/test_paths_cli.py (2). Fixed a defect found by tests: diagnostics produced NaN instead of an explicit "undefined" for an exactly constant factor.
  - CI: .github/workflows/tests.yml (pull_request opened/synchronize/reopened/ready_for_review + manual; contents: read; Python 3.10/3.12/3.13; installs requirements.txt; runs all tests and deterministic + 100-path smoke runs). run-model.yml now installs requirements.txt (its test step needs NumPy).
- Tests run and actual results (local, Python 3.13.18, NumPy 2.5.3): full suite 117 passed (90 prior + 27 new). CI not yet run.
- Outstanding risks / decisions: example persistence 0.5 and bounds are illustrative placeholders (queue did not specify) — owner to confirm. pyproject.toml/.python-version template mismatch reported, unchanged.
- Exact next action: write benchmarks/benchmark_paths.py; measure generation vs evaluation for 100, 1,000, 10,000 paths; add docs/METHODOLOGY.md V04-PATHS section, README, TASKS, DECISIONS notes; final test run; set queue status Ready for Review; release lock; open PR.
- PR URL: none yet.
