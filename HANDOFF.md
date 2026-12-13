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

- Task ID and status: V04-PATHS — In Progress (checkpoint 1 of ~4).
- Branch: dev/v0.4-stochastic-paths (created from main 45558f6).
- Prior checkpoint commit: f14bf81 (lock acquisition).
- Lock execution ID / timestamp: see .agent/LOCK (manual-chat-20261213T021033Z-e2032838, owner-initiated manual chat session).
- Completed:
  - Audit of main 45558f6: 90/90 tests pass (Python 3.13.18, local); deterministic CLI and V0.2 example run. Inconsistency found: pyproject.toml/.python-version are Streamlit-template leftovers (Python >=3.14, streamlit) that do not match the engine (Python 3.10+, no deps) or run-model.yml (3.12). Not changed; reported for owner.
  - Refactor (no numeric change, verified bit-identical for all scenarios and V0.2 equivalence 3,621 values/0 diffs): credit_engine/inputs.py split into anchor_series() and build_path_from_levels().
  - New package credit_engine/paths/: config.py (validation, plain-Python PSD Cholesky with singular support), generator.py (seeded PCG64 stream, correlated AR(1) shocks, lognormal revenue, clipped additive margin/rate, stable IDs P000001...), pathset.py (npz + JSON save/load, fingerprint verification, read-only arrays), diagnostics.py, evaluate.py (single-path V0.3 evaluation with reconciliation). examples/simulation_example.json.
- Files changed: credit_engine/inputs.py, credit_engine/paths/*, examples/simulation_example.json, DEVELOPMENT_QUEUE.md (status), HANDOFF.md, .agent/LOCK.
- Tests run and actual results: existing suite 90/90 pass locally after refactor. Paths smoke run: 1,000 paths generated in 0.025 s locally; save/load fingerprint verified; zero volatility reproduces deterministic path exactly. No path tests committed yet.
- Outstanding risks / decisions: example persistence (0.5) and bounds are illustrative placeholders (not given in queue) — flag in PR. NumPy dependency file and CI workflow not yet added.
- Exact next action: add requirements.txt (numpy), tests/test_paths_*.py (zero vol, reproducibility, save/load, bounds/negative margin, invalid matrices/inputs, large-sample statistics, stable IDs, financing independence, reconciliation), then CI workflow on pull_request.
- PR URL: none yet.
