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

- Task: V065-TIME tranche III (T5, T6, T7) on dev/v0.65-tranche-3 — scope implemented; Ready for Review (one PR, not merged). Tranche II merged (PR #13, f3dce9d).
- Implemented: T5 outcomes/claims/recovery/discounting/lender ledger (credit_engine/timing/outcomes.py, METHODOLOGY §18.1–18.2); T6a dated risk (batch.py, risk.py, §18.3); T6b comparison, attribution, resolution reconciliation (compare.py, §18.4); T7a performance architecture (§18.5); T7b validation (tests/test_dated_validation.py, docs/V065_VALIDATION.md) and benchmarks (benchmarks/dated_bench.py, docs/V065_BENCHMARKS.md); T7c demo (examples/dated_risk_demo.py, docs/V065_DATED_RISK_GUIDE.md, README).
- Tests: 675 pass (`python -m unittest discover -s tests`); 436 legacy unchanged; no known failing tests.
- Unfinished acceptance items (documented, not claimed): quarterly 10k single-process target (≈60 s) not met (measured 182.8 s); monthly single-process 10k not measured (estimate ≈210 s vs ≈180 s); six-group 10k Shapley not measured (estimate ≈112 min vs ≈100 min). Owner decision: accept the shortfall or authorize further optimization.
- Open financial questions: revolver funding of maturity principal remains unapproved (shipped structure over 7 years produces refused paths; demo uses 5 years).
- Lock: released at the end of this session (see git log).
- Correction cycle 1 (TIII-R01 to R03) implemented and tested (700 tests); performance shortfalls recorded as an owner-approved temporary exception (DECISIONS.md); optimization deferred until after Wednesday.
- Correction cycle 2 (TIII-R01b): exact per-path feed identity in cached and uncached execution (canonical fingerprints only, workers return feed identities, public DatedOutcomeSet(batch=) derives expected identities, cold cache entries rejected); 703 tests.
- Exact next action: wait for the ChatGPT re-review of PR #14 (cycle 3 of 3 max); reply with CLAUDE RESPONSE. Never merge. Do not start V0.7.
- Safe for review.
