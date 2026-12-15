# Development handoff

Updated: 2026-12-14 (UTC)
Repository: trenth0/blank-app
Last merged: UI refinement PR #16 (main 5d829ed; 843 tests: 703 backend + 140 workspace); analyst workspace V0.1 PR #15 (bd8031f); V065-TIME tranche III PR #14 (efccba3); earlier tranches II (#13), I (#12), V06-COMPARE (#10), V05-RISK (#9), V042 (#8), V041 (#7), V04-PATHS (#6), V0.3 (#4).
Current task: V07-COVENANTS observational core CV0–CV4 (owner-authorized 2026-12-14) on dev/v0.7-observational-core; one implementation PR, five checkpoints. Base: accepted proposal head 604cd37 (PR #17 was still open at start).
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

- Checkpoint CV3 (dev/v0.7-observational-core): `credit_engine/covenants/monitor.py` — covenant calendar (lag ≥ 1, T ≥ R), tests bound to their own measurement snapshot, lifecycle (`SCHEDULED`/`AWAITING_REPORT` derived by `status_on`; determinations PASS/FAIL/NOT_TESTABLE/DOMAIN_UNDEFINED/NOT_APPLICABLE/CENSORED), independent breach episodes never overwritten by later tests, causal notice states (PENDING/DELIVERED/NOT_DELIVERED_BY_DEADLINE/LATE/MISSING/UNKNOWN; assumed delivery only within the window and accepted), grace and cure clocks (serial/concurrent, zero-duration, undetermined), contractual EoD only on D_e, cure by subsequent compliance only before D_e with the stated same-day order, rights with explicit triggers (eligible/exercisable/never exercised), cure-right records (CD10a), while-alive outcome classes with censoring that never erases unknowns. Measurement binding now carries the contract reporting lag. Tests: `tests/test_cov_cv3_monitor.py` (17: C1, C2, C6, C7, C8, C9, C12, G9–G15). CV2 CI green.
- Next: CV4 observational integration (batch/single path), covenant integrity fingerprint and verification, replay and worker equivalence, identity tests, methodology and docs.
- Lock: held by this session.
