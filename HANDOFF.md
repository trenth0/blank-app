# Development handoff

Updated: 2026-12-14 (UTC)
Repository: trenth0/blank-app
Last merged: UI refinement PR #16 (main 5d829ed; 843 tests: 703 backend + 140 workspace); analyst workspace V0.1 PR #15 (bd8031f); V065-TIME tranche III PR #14 (efccba3); earlier tranches II (#13), I (#12), V06-COMPARE (#10), V05-RISK (#9), V042 (#8), V041 (#7), V04-PATHS (#6), V0.3 (#4).
Current task: V07-COVENANTS observational core CV0–CV4 (owner-authorized 2026-12-14) on dev/v0.7-observational-core; one implementation PR, five checkpoints. PR #18. Main d006da7 (PR #17 merged) merged into the branch 2026-12-15.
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

- Task: targeted corrections CORE-R01 to CORE-R03 (CHATGPT REVIEW | 42509fc) on PR #18; CV-DELIVERY already accepted; no broad campaign re-run.
- CORE-R01: `replay` is verified-only (requires `trusted_measurements` fingerprint from a verified derivation or manifest; expected path/result/feed/grid from the verified outcome); `observe_result` / `observe_path` / `verify_observation` check path id, contract, grid, result and feed against the outcome binding, incl. refused paths.
- CORE-R02: cure window opens when the cure clock starts running (breach, notice delivery, day after grace, day after deadline under a stated rule) and closes on its last day; eligibility separate; no-period and undetermined windows never "open"; earliest possible determination after path end → censored known-no-EoD (earlier unknowns kept visible).
- CORE-R03: finiteness guards on sums/caps/components (NOT_TESTABLE with reason), exact high-precision decimal comparison/rounding/headroom, unrepresentable diagnostics → None + `unrepresentable`, determination kept, final sanitizer.
- Docs: METHODOLOGY §20, guide, validation report §9, C6 reference text, CV7 invariant correction in the next-tranche proposal; demo output regenerated.
- Tests: local 960 OK (944 + 16 new regressions). Remote CI for the final head recorded in the PR #18 CLAUDE RESPONSE.
- Next: independent review. No CV5+; never merge from Claude.
- Lock: released in the next commit by this session.
