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

- Task ID and status: V041-INTEGRITY — In Progress (checkpoint 3: V04-I04).
- Branch: dev/v0.4.1-path-integrity (created from main 9e6b824).
- Prior checkpoint commit: 46af0fc (checkpoint 2: manifest, full load verification, immutable path sets).
- Lock execution ID / timestamp: see .agent/LOCK.
- Completed since checkpoint 2 (V04-I04):
  - pyproject.toml replaced: name credit-workflow-backend 0.4.1, requires-python >=3.10, core dependency numpy>=1.26,<3, optional extra [dashboard] = streamlit (Streamlit files kept), setuptools>=77 build with SPDX license "Apache-2.0" (no deprecation warnings), packages credit_engine + credit_engine.paths, modules model + simulate.
  - .python-version 3.12; uv.lock regenerated (requires-python >=3.10); devcontainer image Python 3.12 and `uv sync --extra dashboard`; dependabot comment updated (ecosystem uv unchanged); .github/CODEOWNERS removed (it assigned the external team @streamlit/community-cloud).
  - requirements.txt mirrors the core dependency (tests/test_environment.py enforces agreement, supported versions, Streamlit only as extra).
  - CI: tests.yml installs `pip install .`; new clean-install job (fresh venv, install package, run both CLIs outside the repo, run the suite); run-model.yml installs `pip install .`.
  - Local clean-environment check: fresh Python 3.12.13 venv, `pip install .` (NumPy 2.5.5 only), imports and both CLIs work from /tmp, full suite passes; `[dashboard]` extra resolves (dry run).
- Tests run and actual results: 139/139 pass locally (Python 3.13.18, NumPy 2.5.3); 139/139 in the clean 3.12 venv.
- Outstanding risks / decisions: dependabot PR #1 targets the old template lock and is now obsolete (owner may close it). CODEOWNERS removal reported for owner awareness.
- Exact next action: stress-test campaign — write validation/stress_campaign.py (seeded configs: horizons, revenue vol low/med/high, persistence, +/0/- correlations, singular matrices, negative margins, extreme valid rates, several financing structures incl. multiple facilities/maturities/priorities/recovery settings, zero-vol equivalence; plus invalid-input cases); run >=100 configs x 1,000 paths; record results in docs/VALIDATION_V041.md; minimal reproductions + regression tests for any defects.
- PR URL: none yet.
