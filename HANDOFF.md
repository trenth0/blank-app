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

- Task ID and status: V041-INTEGRITY — Ready for Review (implementation complete; awaiting ChatGPT review and owner review/merge).
- Branch: dev/v0.4.1-path-integrity (created from main 9e6b824).
- Prior checkpoint commit: 6764231 (checkpoint 4: stress campaign tooling).
- Lock execution ID / timestamp: manual-chat-20261213T031438Z-314024ba — RELEASED in this commit (.agent/LOCK deleted). Milestone awaits review; no writer should resume except for a current FIX_REQUIRED under the PR #5 protocol.
- Completed (whole milestone): V04-I01 manifest + full load verification; V04-I02 immutable path sets, batch-boundary verification; V04-I03 coordination docs; V04-I04 environment/packaging (pyproject, .python-version 3.12, uv.lock, devcontainer, CI clean-install job, CODEOWNERS removed); stress campaign (120 configs x 1,000 paths x 2 structures = 240,000 evaluations, 12,000 reload comparisons, 500 zero-vol exact, 16/16 invalid rejected, 0 failures); check-sensitivity test (planted defects) led to strengthened absolute-priority checks; benchmarks and profiling; docs/VALIDATION_V041.md, docs/BENCHMARKS.md, METHODOLOGY §12.5/12.6/12.8, README.
- Files changed: credit_engine/paths/{pathset,generator,evaluate,__init__}.py, credit_engine/validation.py (extracted validators, no rule change), tests (new: test_paths_integrity, test_environment, test_stress_subset; updated: test_paths_cli, test_paths_generation file lists, test_randomized priority check), validation/stress_campaign.py, pyproject.toml, .python-version, uv.lock, requirements.txt, .devcontainer/devcontainer.json, .github/workflows/{tests,run-model}.yml, .github/dependabot.yml, .github/CODEOWNERS (deleted), README.md, TASKS.md, DEVELOPMENT_QUEUE.md, DECISIONS.md, HANDOFF.md, docs/*.
- Tests run and actual results (LOCAL): baseline 117/117 on main; final 140/140 on Python 3.13.18/NumPy 2.5.3, 3.12.13/NumPy 2.5.5, 3.10.20/NumPy 2.2.6; clean venv (3.12) install + CLIs + suite pass. Manual CI dispatch on 05a860f: all jobs success.
- CI (independent, GitHub Actions run 49061746628 on head 88f7fb4): success. test (3.10): Python 3.10.22, NumPy 2.2.6, 140 tests OK; test (3.12): 3.12.16, NumPy 2.5.5, 140 OK; test (3.13): 3.13.18, NumPy 2.5.5, 140 OK; clean-install: fresh venv, `pip install .`, CLIs outside repo, 140 OK.
- Outstanding risks / decisions: F1–F7 open (unchanged). Hash limitation documented. Dependabot PR #1 obsolete (targets old template lock). The scheduled task's prompt still names V04-PATHS; only the owner can update it.
- Exact next action: none until review. Follow the PR #5 protocol for the `CHATGPT REVIEW | <head SHA>` comment (FIX_REQUIRED within scope -> correct; OWNER_DECISION_REQUIRED or READY_FOR_OWNER_REVIEW -> stop).
- PR URL: https://github.com/trenth0/blank-app/pull/7
