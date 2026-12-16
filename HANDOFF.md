# Development handoff

Updated: 2026-12-15 (UTC)
Repository: trenth0/blank-app
Last merged: V0.7 observational core PR #18 (main 2a7c56a; 960 backend tests + 140 workspace); V0.7 architecture PR #17 (d006da7); UI refinement PR #16 (5d829ed); analyst workspace V0.1 PR #15 (bd8031f); V065-TIME tranche III PR #14 (efccba3); earlier tranches II (#13), I (#12), V06-COMPARE (#10), V05-RISK (#9), V042 (#8), V041 (#7), V04-PATHS (#6), V0.3 (#4).
Current task: V0.7 CV5+CV7+CV8 covenant risk (PR #19, dev/v0.7-covenant-risk); independent-review corrections RISK-R01..R04 and residual R02b/R03b/R04b applied, Ready for Re-review. Main 2a7c56a (PR #18 merged).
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

- Residual corrections RISK-R02b/R03b/R04b (independent review of head 4018d8f): per-date population_complete / failure_complete / activation_complete (legacy `complete` = failure_complete; legacy at_risk and `pending` defined, not strict counts); unavailable first EoD takes precedence over a later censored episode in lead-time ordering; PD and conditional EAD read from borrower_default (defined with undetermined recovery), total EAD / EL from losses (undefined then); zero attribution only for defined metrics; Shapley values keep exact fractions with float_representable flag (no inf/NaN); only the nearest-rank quantile-method label accepted and independently supplied configurations verified; path CSV schema V07-COVENANT-PATH-CSV-2 stated in the report.
- Checkpoint bff0e95 CI green (1092 tests on 3.10/3.12/3.13/clean-install, 47 optional skips; workspace 140). New tests: tests/test_risk_residual.py (18); the 1,074 baseline is unchanged. Demo re-run (1,000 paths); no campaign rerun.
- Final commit releases the lock. Next: independent re-review; owner decision on merge and CV11 (CV11 must pass the verified Package B as `alternative`). No merge by Claude.
