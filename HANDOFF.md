# Development handoff

Updated: 2026-12-15 (UTC)
Repository: trenth0/blank-app
Last merged: V0.7 observational core PR #18 (main 2a7c56a; 960 backend tests + 140 workspace); V0.7 architecture PR #17 (d006da7); UI refinement PR #16 (5d829ed); analyst workspace V0.1 PR #15 (bd8031f); V065-TIME tranche III PR #14 (efccba3); earlier tranches II (#13), I (#12), V06-COMPARE (#10), V05-RISK (#9), V042 (#8), V041 (#7), V04-PATHS (#6), V0.3 (#4).
Current task: V0.7 CV11 integrated covenant workspace (dev/v0.7-covenant-workspace; W1 complete, W2 next). Main 0f029ea (PR #19 merged).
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

- CV11 W1 (covenant inputs and structured mapping): new workflow step "4. Covenants" (pages 5-9 renumbered; named lookups `progress.PAGE`), `workspace/covenants.py` (UI-independent covenant drafts, presets as editable starting points, missing-field detection, exact `covenant_package_v2` mapping, backend validation via the dated contract, readiness states, notice/convention labelling, confirmation digest, A/B difference and comparison-mode detection, clause-level execution coverage, synthetic Covenant Comparison packages), `workspace/ui/covenants_page.py`. 1,130 tests pass locally (1,092 baseline + 38 new). Covenants are observational only; nothing enters the financing contract.
- Next: W2 (verified orchestration, identity-bound caches, invalidation, benchmarks). Branch dev/v0.7-covenant-workspace, lock held by this execution.
