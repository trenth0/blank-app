# Development handoff

Updated: 2026-12-13 (UTC)
Repository: trenth0/blank-app
Last merged milestone: V042-CONTRACTS (PR #8, merge cb13a67). Earlier: V041-INTEGRITY (PR #7), V04-PATHS (PR #6), V0.3 (PR #4), coordination (PR #5).
Current task: V05-RISK (V0.5), In Progress on dev/v0.5-risk. Approved by the owner on 2026-12-13 ~05:42 UTC; full scope in DEVELOPMENT_QUEUE.md.
Product vision expanded on 2026-12-13: a two-system design (System A quantitative backend = this repo; System B AI analyst workspace = separate, not started). See PRODUCT_VISION.md.
Known issues: F1, F2, F6 approved for V0.5 (DECISIONS.md); F3, F4, F5, F7 and K1–K7 open; R1 decided (revolver PIK is a temporary supported-feature limitation). Synthetic data only.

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

- Task ID and status: V05-RISK — PR #9 ready for re-review (review correction cycle 2 of 3 complete: V05-R03b). Never merge automatically.
- Branch: dev/v0.5-risk. PR: https://github.com/trenth0/blank-app/pull/9.
- Lock: RELEASED by the manual session after a green CI run on ec17e87 (run 49134009820: 3.10, 3.12, 3.13 and clean-install succeeded; the 3.12 log shows 343 tests). The branch is free.
- Completed (V05-R03b only, per owner instruction; no other changes): risk/outcome_set.py now enforces the EXISTING recovery identities:
  - per facility: principal at default ≤ EAD, recovery ≤ EAD, principal loss = max(0, principal − recovery);
  - per path: facility recoveries = facilities.allocate(distributable value, priority, EAD), the absolute-priority / pro-rata rule of recovery.distribute;
  - opening exposure metadata finite and non-negative, borrower ≥ lender.

  Verified exactly on 1,153 random engine defaults (804 multi-tier) before enforcement. tests/risk_helpers.py: principal-first fixture formula and a set_metadata helper. New tests/test_review_v05_r03b.py: hand cases against recovery.distribute (EAD 110/principal 100/recovery 105 → claim loss 5, principal loss 0; senior/junior; pari passu), coordinated multi-field corruptions, a forged file with recomputed hashes, and engine sets unaffected. validation/risk_mutations.py adds 5 mutations. docs/V06_COMPARISON_PROPOSAL.md unchanged (awaiting owner).
- Tests run and actual results: 343/343 on Python 3.13, 3.12 and 3.10; validation/risk_mutations.py 44/44; validation/contract_mutations.py 29/29; V0.2 equivalence 3621 values / 0 mismatches.
- Exact next action: wait for `CHATGPT REVIEW | <new head SHA>`. Correction cycle 3 is the LAST allowed; after it, a further FIX_REQUIRED needs human intervention. READY_FOR_OWNER_REVIEW → owner merge (ChatGPT's temporary merge authority ends 18:30 UTC Dec 13). Do not start V0.6.
