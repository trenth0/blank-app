# Development handoff

Updated: 2026-12-14 (UTC)
Repository: trenth0/blank-app
Last merged: UI refinement PR #16 (main 5d829ed; 843 tests: 703 backend + 140 workspace); analyst workspace V0.1 PR #15 (bd8031f); V065-TIME tranche III PR #14 (efccba3); earlier tranches II (#13), I (#12), V06-COMPARE (#10), V05-RISK (#9), V042 (#8), V041 (#7), V04-PATHS (#6), V0.3 (#4).
Current task: V0.7 CV5+CV7+CV8 covenant risk (owner-authorized 2026-12-15) on dev/v0.7-covenant-risk; one PR, checkpoints N1-N7. Main 2a7c56a (PR #18 merged).
Known issues: F3, F4, F5, F7 and K1–K7 open; revolver funding of maturity principal refused (owner decision); performance shortfalls accepted as a temporary exception. Synthetic data only.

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

- N1 CI green at 16caf85 (971 tests on 3.10/3.12/3.13/clean-install, 47 optional skips; workspace 140).
- Checkpoint N2 (this commit): springing activation and minimum liquidity. `metrics.py`: `activation()` on the bound snapshot and stated basis, decimal drawn vs threshold × commitment, zero-commitment undefined unless stated, missing/unsupported selected revolver → UNDETERMINED; `liquidity()` cash + eligible unrestricted undrawn (restricted excluded, CD26). `monitor.py`: lifecycles INACTIVE / NO_FAILURE_ACTIVATION_UNDETERMINED / ACTIVATION_UNDETERMINED with shadow diagnostics; cure by deactivation only when stated, before determination, same-day order; unknown activation never cures; outcome classes add uncured_breach, activation and rights. Monitor `V07-OBS-CORE-2`; older records refused by verify_observation. Tests: `tests/test_cov_n2_springing.py` (18, incl. actual-engine reconciliation and identity).
- Next: N3 verified observations + population reporting.
- Lock: held by this session.
