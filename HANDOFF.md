# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged milestone: V05-RISK (PR #9, merge eea0b47). Earlier: V042-CONTRACTS (PR #8), V041-INTEGRITY (PR #7), V04-PATHS (PR #6), V0.3 (PR #4), coordination (PR #5).
Current task: V06-COMPARE (V0.6), In Progress on dev/v0.6-compare. Approved by the owner on 2026-12-13 ~16:33 UTC; full scope in DEVELOPMENT_QUEUE.md, decisions V6-D1–D11 in DECISIONS.md.
Product vision expanded on 2026-12-13: a two-system design (System A quantitative backend = this repo; System B AI analyst workspace = separate, not started). See PRODUCT_VISION.md.
Known issues: F1, F2, F6 implemented (V0.5); V6-D1–D11 approved for V0.6; F3, F4, F5, F7 and K1–K7 open; R1 decided (revolver PIK is a temporary supported-feature limitation). Synthetic data only.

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

- Task ID and status: V06-COMPARE — Ready for Review, correction cycles 1 and 2 of 3 applied (V06-R01..R03 on 43b62f5; V06-R04 on f3a8096). PR #10 awaits re-review and owner merge; never merge automatically. Three-correction-cycle limit applies (cycles used: 2).
- Branch: dev/v0.6-compare. PR: https://github.com/trenth0/blank-app/pull/10
- Lock: RELEASED after green CI on the cycle-2 code commit (see PR comment for SHAs). The branch is free.
- Cycle 1 changes (no new financial assumption; no schema-upgrade feature):
  - R01: each attribution subset passes the execution gate on its own version; cache identity uses the full version fingerprint, economic inputs, paths, versions and acknowledgements; reused evaluations are checked; the full change set must reproduce the alternative's contract id, terms, executability, scope and documented dependency basis; dependencies never acknowledged.
  - R02: `V06-ATTRIBUTION-1` with basis + fingerprint (credit_engine/comparison/binding.py); compare_outcomes refuses unbound, mismatched, swapped, edited or non-reconciling attributions (library and CLI).
  - R03: identical (structural zero), deterministic (known difference) and stochastic coincident states handled consistently in paired means, frequencies, incremental distribution and bootstrap; rare-increase, few-changed-path, single-path and zero-width flags.
- Cycle 2 (V06-R04): change-group conflicts are detected from the typed write targets of every change (intermediate edits, parent/descendant fields, groups infeasible alone); overlapping groups must be combined into one documented group; resolve_dependency is not a write; 10 new tests, 6 new planted defects detected; METHODOLOGY §15 updated.
- Tests run and actual results (cycle 2: 436/436 on Python 3.13, 3.12, 3.10). Cycle 1: 426/426 on Python 3.13, 3.12 and 3.10 (391 earlier tests unchanged + 35 new in tests/test_comparison_review1.py); compare_mutations new entries 21/21; full original 21 were not re-run (their patterns and tests are unchanged except one updated pattern, which is detected); model.py runs. Coverage campaign and demo numbers not repeated: no estimator or interval changed.
- Known limitations: a change request cannot upgrade a V042-CONTRACT-1 contract to V05-CONTRACT-2; the normal ΔEL interval under-covers in small skewed samples (disclosed); rare-event bootstrap under-covers (flagged); attribution binding prevents accidental mismatches and edits, it is not authentication.
- Exact next action: wait for `CHATGPT REVIEW | <head SHA>`. FIX_REQUIRED → correct only documented in-scope defects (cycle 3 of 3, the last). READY_FOR_OWNER_REVIEW → owner merge. Do not start V0.7 or later.
