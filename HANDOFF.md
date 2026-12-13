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

- Task ID and status: V04-PATHS — Ready for Review (implementation complete; awaiting ChatGPT review and owner review/merge).
- Branch: dev/v0.4-stochastic-paths (created from main 45558f6).
- Prior checkpoint commit: 9fe6451 (checkpoint 2: CLI, tests, CI workflow).
- Lock execution ID / timestamp: manual-chat-20261213T021033Z-e2032838 — RELEASED in this commit (.agent/LOCK deleted). The branch is unlocked; the milestone is awaiting review, so no writer should resume except for a current FIX_REQUIRED under the PR #5 protocol.
- Completed since checkpoint 2: benchmarks/benchmark_paths.py and measured results (docs/BENCHMARKS.md); docs/METHODOLOGY.md §12 (method, settings, reproducibility, storage, diagnostics, evaluation, CLI); README, PRODUCT_VISION architecture row, TASKS checkpoint; DECISIONS.md P1 (illustrative example persistence/bounds) and P2 (cross-environment reproducibility); queue status Ready for Review.
- Acceptance criteria (DEVELOPMENT_QUEUE.md V04-PATHS): all prior and new tests pass; paths reproducible and reusable (fingerprints, read-only reuse, prefix-stable IDs, financing-independent); diagnostics and benchmark available; no empirical claims; deterministic CLI unchanged; open decisions documented (F1–F7, P1, P2).
- Tests run and actual results (LOCAL, this session): 117/117 pass on Python 3.13.18 + NumPy 2.5.3; 117/117 on Python 3.12.13 + NumPy 2.5.5; 117/117 on Python 3.10.20 + NumPy 2.2.6. V0.2 equivalence check 3,621 values / 0 differences. Benchmark (local, 2 cores): generation 0.023 s and evaluation 6.66 s for 10,000 paths, all reconciled. Same path_set_fingerprint across the three NumPy versions locally.
- CI (independent, GitHub Actions run 49055680383 on head 6bc9a80): success. test (3.10): Python 3.10.22, NumPy 2.2.6, 117 tests OK; test (3.12): Python 3.12.16, NumPy 2.5.5, 117 tests OK; test (3.13): Python 3.13.18, NumPy 2.5.5, 117 tests OK; deterministic and 100-path smoke runs passed in all three.
- Outstanding risks / decisions: P1, P2 (DECISIONS.md); F1–F7 unchanged; pyproject.toml/.python-version template mismatch reported, not changed; evaluation speed (~0.67 ms/path) relevant for V05/V06.
- Exact next action: none until review. Wait for a `CHATGPT REVIEW | <head SHA>` comment and follow the PR #5 protocol (FIX_REQUIRED → correct within scope; OWNER_DECISION_REQUIRED or READY_FOR_OWNER_REVIEW → stop).
- PR URL: https://github.com/trenth0/blank-app/pull/6
