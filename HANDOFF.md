# Development handoff

Updated: 2026-12-22 (UTC), AASC Tranche V-A
Repository: trenth0/blank-app
Last merged: CI timeouts PR #25 (main 7049814); AASC Tranche IV PR #24 (db7f92f); AASC Tranche III PR #23 (6d45156); AASC Tranche II PR #22 (3b0937a); AASC Tranche I PR #21 (3023a84); V0.7 covenant workspace PR #20 (e300137); V0.7 covenant risk PR #19 (0f029ea); V0.7 observational core PR #18 (2a7c56a); V0.7 architecture PR #17 (d006da7); UI refinement PR #16; analyst workspace V0.1 PR #15
Current task: AASC Tranche V-A review corrections AASC-VA-R01..R05 (PR #26, review comment 7967994722 on 4812c9e) on dev/aasc-tranche-5a, owner-authorized 2026-12-22; corrections complete, awaiting independent re-review; do not merge. Tranche V-B and the expanded attribution NOT authorized.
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

AASC Tranche V-A review corrections (docs/AASC_TRANCHE_VA.md section 14; DECISIONS AASC-T5A-D11..D15): R01 dashboard attribution,
comparison and cache bound to the selected evaluation with their own status; R02 package membership checked against the recorded
run, approvals, forecast snapshot and regenerated paths; R03 package size bounded by the 20 MiB upload limit; R04 legacy comparison
bound to its actual path set, contract scope and controls; R05 canonical populations, NPV hurdle counts without defined IRRs,
unavailable reasons, loss distribution over all paths. Reproduction tests first (tests/test_aasc_t5a_review_r1.py,
tests/test_workspace_aasc_t5a_review_r1.py; docs/screenshots/aasc_t5a_r1). Next action: independent re-review of PR #26; the owner
decides on merge.

Previous checkpoint (Tranche V-A implementation):

AASC Tranche V-A (docs/AASC_TRANCHE_VA.md; DECISIONS AASC-T5A-D1..D10; METHODOLOGY section 27): path inspection by canonical replay;
credit and lender-economics chart data with populations, Wilson intervals, CONDITIONAL labels, IRR status counts and unavailable
reasons; hurdle curve; editable supported term sheets (canonical change requests) on identical paths; financing-only Shapley waterfall
with reconciliation; workspace package format 5 with saved evaluations (replay restore, historical only, formats 2–4 upgraded, newer
refused); population-level legacy V0.4 comparison; Underwriting dashboard tab with text alternatives; expanded-attribution proposal
(docs/AASC_TRANCHE_VA_SHAPLEY_PROPOSAL.md, not implemented). Tests first: tests/test_aasc_t5a_analytics.py,
tests/test_workspace_aasc_t5a.py (all failed before implementation: docs/screenshots/aasc_t5a/tests_before_implementation.txt).
Browser and accessibility check: examples/aasc_t5a_browser_check.py (docs/screenshots/aasc_t5a). Benchmark: examples/aasc_t5a_benchmark.py.
Stale wording from the PR #25 review corrected (docs/CI_TIMEOUT_NOTE.md; Last merged line above).
Next action: independent review of the Tranche V-A PR; the owner decides on merge. Do not start Tranche V-B or implement the
expanded attribution without separate authorization.

Previous checkpoints (Tranche IV, merged):

AASC Tranche IV re-review corrections (docs/AASC_TRANCHE_IV.md section 20; DECISIONS AASC-T4-D19..D22; METHODOLOGY section 26): R07 internal-only record issuer with issued-id registry and restore provenance validation (approved current-format run, limits, layout, calibrations, approvals, contract trace; restored provenance marked unverified); R08 guaranteed non-root root-isolation splits with bounded steps and typed numerical_failure, explicit threshold boundary policy (AT counted separately); R09 overflow-safe summaries and guarded paired deltas with reasons; R10 gross-component complete_loss / no_position classification, netted-pattern statuses, funded-and-resolved terminal-mark denominator. Reproduction tests: tests/test_aasc_t4_review_r2.py, tests/test_workspace_aasc_t4_review_r2.py (15 of 17 failed on 2ca713e). CI timeout margin: docs/CI_TIMEOUT_NOTE.md.

AASC Tranche IV review corrections (docs/AASC_TRANCHE_IV.md section 19; DECISIONS AASC-T4-D13..D18; METHODOLOGY section 26): R01 private record constructor, restore = structural / manifest validation + full deterministic replay through the canonical engine (identical content required), comparison authority (live / historical) and comparison_status; R02 owned deep copies during evaluation and publication re-validation; R03 log-space residual-validated IRR with exact Sturm classification and numerical_failure status; R04 gross cash multiples from component totals; R05 dashboard conditional labels, unavailable statistics, settings-bound status, comparison status, historical retention; R06 attribution budget preflight, per-coalition record release, honest parity coverage. Reproduction tests: tests/test_aasc_t4_review_r1.py, tests/test_workspace_aasc_t4_review_r1.py (18 failures + 12 errors of 36 on the reviewed head; all pass after the corrections). Record format AASC-EVAL-RECORD-2, lender AASC-LENDER-2.
Next action: independent review of the Tranche IV PR; the owner decides on merge. Do not start Tranche V. Open questions: docs/AASC_TRANCHE_IV.md section 17. Not tested in a browser: accessibility, mobile, other browsers.

Previous: AASC Tranche III merged (PR #23, main 6d45156), see docs/AASC_TRANCHE_III.md.
