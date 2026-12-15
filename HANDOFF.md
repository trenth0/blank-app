# Development handoff

Updated: 2026-12-14 (UTC)
Repository: trenth0/blank-app
Last merged: UI refinement PR #16 (main 5d829ed; 843 tests: 703 backend + 140 workspace); analyst workspace V0.1 PR #15 (bd8031f); V065-TIME tranche III PR #14 (efccba3); earlier tranches II (#13), I (#12), V06-COMPARE (#10), V05-RISK (#9), V042 (#8), V041 (#7), V04-PATHS (#6), V0.3 (#4).
Current task: V07-COVENANTS architecture proposal revision 1 (docs only) on dev/v0.7-covenant-architecture (PR #17), awaiting independent re-review and owner decisions. No covenant implementation is authorized.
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

- Task: revision 1 of the V0.7 covenant architecture proposal on dev/v0.7-covenant-architecture (PR #17), resolving CHATGPT REVIEW | b4788fc items CV-R01 to CV-R04 only. Docs and stdlib arithmetic tests only.
- Changes: architecture §0 revision log; per-metric domain classes (CD2a/CD2b), headroom as signed margin divided only by a positive threshold, stated rounding with method, stock/flow windows and signed capped sums, liquidity max(0, effective limit − drawn), utilisation over commitment; exact snapshot binding (new accessor proposed, latest-snapshot accessor not used), AWAITING_REPORT vs NOT_TESTABLE, independent episodes/clocks/notice states/rights triggers, EoD only on D_e, contract-silent basis not executed without an accepted convention; outcome classes, bounds, unknown rows, paired/attribution eligibility, separate covenant integrity fingerprint; implementation proposal: one observational-core PR (CV0–CV4) with checkpoints subject to explicit authorization, cure records (core) vs scheduled cure exercise (CV6, cash mode), springing/liquidity in CV5, CV9/CV10 need later decisions and dedicated cases; reference cases C1, C5, C6, C7b, C8, C9, C10, C11, C13, C14 revised; guard fixtures G1–G18; CD1–CD22 all still proposed, 14 core / 8 deferred.
- Tests: 863 expected (843 baseline + 20 arithmetic). CI for the final head must be verified.
- Not tested: live AI extraction; mobile, cross-browser, accessibility. No engine or workspace code changed.
- Exact next action: independent re-review of PR #17 and owner decisions (authorize or not the observational-core PR and its 14 decisions). Do not start implementation, V0.8 or V0.9; never merge from Claude.
- Lock: released in the final commit of this session.
