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

- Task ID and status: V05-RISK — PR #9 review follow-up (owner Blocks 4–5; ChatGPT cycle-1 fixes R01–R03 were made by the scheduled agent in 9929703 and reviewed by this manual session).
- Branch: dev/v0.5-risk. PR: https://github.com/trenth0/blank-app/pull/9. Lock: manual session (see .agent/LOCK).
- Completed this checkpoint (Block 4, adversarial validation):
  - Probes found no defect in: whole-engine look-ahead (prefix invariance with F1/F2 active), the NOL independent reference, draw capacity vs an independent reference, discounting, or aggregation under permutation, duplication and scale.
  - A corruption fuzz with recomputed hashes found outcome-boundary gaps. Fixed in risk/outcome_set.py:
    - recovery ≤ distributable value, and recovery = distributable value when there is a claim loss;
    - lender exit year, replacement entry year and replacement funding derived exactly from the facilities;
    - facility cohort, created year and closed year consistent; a closed facility has no exposure; recovery_priority ≥ 1;
    - set level: lender opening exposure equals the metadata, and a facility's contractual attributes are identical on every path.
  - All checks were confirmed on 600 random engine cases before being enforced.
  - Four synthetic fixtures were corrected (one lender share per set; a realistic exit in the fixture builder; the cohort test now uses real engine outcomes).
- Tests run and actual results: 332/332 (Python 3.13); validation/risk_mutations.py 39/39.
- Exact next action: docs/V05_ADVERSARIAL_VALIDATION.md and docs/V06_COMPARISON_PROPOSAL.md (drafted), METHODOLOGY note, queue/TASKS; full suite on 3.10/3.12/3.13; contract mutations; legacy equivalence; push; CI; CLAUDE RESPONSE on PR #9; release lock.
