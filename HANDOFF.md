# Development handoff

Updated: 2026-12-16 (UTC)
Repository: trenth0/blank-app
Last merged: V0.7 covenant risk PR #19 (main 0f029ea); V0.7 observational core PR #18 (2a7c56a); V0.7 architecture PR #17 (d006da7); UI refinement PR #16; analyst workspace V0.1 PR #15
Current task: V0.7 CV11 integrated covenant workspace (PR #20, dev/v0.7-covenant-workspace); targeted corrections WS-CV-R01..R04 applied, Ready for Re-review. Main 0f029ea (unchanged). Nothing merged.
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

CV11 corrections WS-CV-R01..R04 complete on dev/v0.7-covenant-workspace; lock released in the final commit. Next action: independent re-review of PR #20 (reviewer's own CI/source review; the browser flow was exercised by examples/covenant_workspace_browser_corrections.py). Owner decides on merge. Open items disclosed in the PR response: data-editor grouping was driven through the canvas in the browser test; accessibility / mobile / cross-browser untested; the 2,000-path covenant limit is a prototype ceiling, not a memory-safety guarantee (Standard 1,000 paths is the practical maximum on 2 cores).
