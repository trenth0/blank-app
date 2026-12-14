# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged: V065-TIME proposal (PR #11, docs only, 2c61c9e); last code milestone V06-COMPARE (PR #10, c269dff). Earlier: V05-RISK (PR #9, eea0b47), V042-CONTRACTS (PR #8), V041-INTEGRITY (PR #7), V04-PATHS (PR #6), V0.3 (PR #4), coordination (PR #5).
Current task: V065-TIME tranche II (T3, T4a, T4b), In Progress on dev/v0.65-tranche-2. Tranche I merged (PR #12, 40683ec). Tranche III NOT approved.
Product vision expanded on 2026-12-13: a two-system design (System A quantitative backend = this repo; System B AI analyst workspace = separate, not started). See PRODUCT_VISION.md.
Known issues: F1, F2, F6 implemented (V0.5); V6-D1–D11 approved and implemented (V0.6); F3, F4, F5, F7 and K1–K7 open; V065 tranche I decisions approved (DECISIONS.md); tranche II decisions approved (DECISIONS.md, incl. FYE-1); tranche III decisions open; R1 decided. Test baseline 436. Synthetic data only.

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

- Task: V065-TIME tranche III (T5, T6, T7), In Progress on dev/v0.65-tranche-3 (owner authorization 2026-12-14; owner asleep; decisions in DECISIONS.md). Tranche II merged (PR #13, f3dce9d).
- Current block: T5 done (outcomes.py, §18.1–18.2); T6a done (batch.py, risk.py, §18.3); T6b done (compare.py, §18.4); T7a done (batch tests, speed-ups, §18.5); T7b validation done (tests/test_dated_validation.py, docs/V065_VALIDATION.md); benchmarks measured (benchmarks/dated_bench.py, benchmarks/results/); T7c demo script and output done (examples/dated_risk_demo.py). Next: guides, benchmark doc, README, finalize.
- Tests: 675 pass (`python -m unittest discover -s tests`); 436 legacy unchanged. No known failing tests.
- Lock: held by the execution id in .agent/LOCK on the branch.
- Open financial questions: none.
- Remaining acceptance: T7a, T7b, T7c; one PR; CI; release lock; ChatGPT review request. Never merge.
- Exact next action: write docs/V065_BENCHMARKS.md from benchmarks/results/*.json, docs/V065_DATED_RISK_GUIDE.md (analyst guide + owner walkthrough + Q&A), update README, DEVELOPMENT_QUEUE, DECISIONS/METHODOLOGY pointers; push; open the tranche III PR; check CI; release lock; post CHATGPT REVIEW REQUEST.
- Safe for further development; not ready for review.
