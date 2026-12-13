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

- Task ID and status: V041-INTEGRITY — In Progress (checkpoint 2: V04-I01, V04-I02).
- Branch: dev/v0.4.1-path-integrity (created from main 9e6b824).
- Prior checkpoint commit: 8a86df4 (checkpoint 1: coordination docs, P1/P2).
- Lock execution ID / timestamp: see .agent/LOCK.
- Completed since checkpoint 1:
  - V04-I01: credit_engine/paths/pathset.py rewritten. A versioned manifest.json (V041-MANIFEST-1) binds the input fingerprint, path-set fingerprint, array shapes/dtypes and SHA-256 of metadata.json/paths.npz (+ diagnostics.json); a binding fingerprint covers the manifest. load() fails closed listing every problem: manifest version/binding, file hashes, methodology/schema versions, redundant metadata (path_count, seed, horizon, factor order), recomputed input fingerprint, stored company/scenario re-validated with V0.3 rules and settings with V0.4 rules, anchors re-derived, array names/dtypes/shapes/finite values/clip flags, canonical path IDs, path-set fingerprint, and every array re-derived from stored innovations + inputs (rtol 1e-12). V0.4 sets without a manifest are rejected with a regenerate message.
  - V04-I02: PathSet keeps a private canonical-JSON snapshot (metadata property returns copies); arrays live on immutable byte buffers (cannot be made writeable) behind a read-only mapping; evaluation uses the private snapshot; generate() copies inputs. Full verification at load, save and evaluate_paths() batch start/end; single-path evaluate_path() does not re-hash.
  - generator.py refactored: paths_from_innovations() shared by generation and verification (generation unchanged: example fingerprint 488ee440ecd7... identical to V0.4).
  - validation.py: validate_company() and validate_scenario() extracted (no rule changes).
  - tests/test_paths_integrity.py (17 tests). Two existing tests updated only for the new manifest.json file in the expected file list.
- Tests run and actual results: 134/134 pass locally (Python 3.13.18, NumPy 2.5.3).
- Outstanding risks / decisions: hashes cannot detect a deliberate full rewrite of inputs that do not shape the paths (e.g. opening cash, recovery multiple) with every hash recomputed — documented limitation, as noted by the reviewer.
- Exact next action: V04-I04 — rewrite pyproject.toml (credit-workflow-backend, requires-python >=3.10, numpy dependency, optional [dashboard] extra with streamlit), .python-version -> 3.12, regenerate/handle uv.lock, CI clean-install job (pip install . in a fresh venv), dependabot config check; verify clean install locally in a fresh venv.
- PR URL: none yet.
