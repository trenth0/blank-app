# Development handoff

Updated: 2026-12-15 (UTC)
Repository: trenth0/blank-app
Last merged: V0.7 observational core PR #18 (main 2a7c56a; 960 backend tests + 140 workspace); V0.7 architecture PR #17 (d006da7); UI refinement PR #16 (5d829ed); analyst workspace V0.1 PR #15 (bd8031f); V065-TIME tranche III PR #14 (efccba3); earlier tranches II (#13), I (#12), V06-COMPARE (#10), V05-RISK (#9), V042 (#8), V041 (#7), V04-PATHS (#6), V0.3 (#4).
Current task: V0.7 CV5+CV7+CV8 covenant risk (owner-authorized 2026-12-15) on dev/v0.7-covenant-risk — all seven checkpoints N1–N7, validation campaign, demo and docs complete; Ready for Review in one PR; lock released; not merged. CV11 is a docs-only proposal awaiting an owner decision.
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

- N7 CI green at 093676b (1031 tests on 3.10/3.12/3.13/clean-install, 47 optional skips; workspace 140).
- Final commit (this commit): focused seeded campaign `validation/covenant_risk_campaign.py` (24 × 200 paths, 0 problems, 717.8 s local) and `docs/V07_COVENANT_RISK_VALIDATION.md`; demo `examples/covenant_risk_demo.py` with committed 1,000-path output and `docs/V07_COVENANT_RISK_GUIDE.md`; CV11 docs-only proposal `docs/V07_WORKSPACE_INTEGRATION_PROPOSAL.md`; attribution hardening (set_clocks keys share the notice target; headroom refusal scoped to the covenant whose profile changes; N6 horizon refusal test); DECISIONS (CD7–CD9, CD14, CD16, CD23–CD31 approved with clarifications), DEVELOPMENT_QUEUE, TASKS, METHODOLOGY §21, spec, README.
- Unsupported provisions (refused, recorded): F2 or other stated effective limits; replacement-revolver commitments not in the closing state; minimum cash; test-frequency changes in attribution; cure exercise, step-ups, borrowing blocks, acceleration, default interest, interventions, amendments/waivers.
- Next action: independent review of the PR; owner decides merge and CV11. Do not start CV6/CV9/CV10/CV11 without authorization.
- Lock: released in this commit.
