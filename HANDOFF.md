# Development handoff

Updated: 2026-12-30 (UTC), UI-PRO professional presentation
Repository: trenth0/blank-app
Last merged: AASC Phase II proposal PR #28 (main 96fe943); AASC Tranche V-B PR #27 (main e3f0d95, tree identical to the cleared head 30381d1); AASC Tranche V-A PR #26 (main e7ff2b2, tree identical to the cleared head 30bfd00); CI timeouts PR #25 (7049814); AASC Tranche IV PR #24 (db7f92f); AASC Tranche III PR #23 (6d45156); AASC Tranche II PR #22 (3b0937a); AASC Tranche I PR #21 (3023a84); V0.7 covenant workspace PR #20 (e300137); V0.7 covenant risk PR #19 (0f029ea); V0.7 observational core PR #18 (2a7c56a); V0.7 architecture PR #17 (d006da7); UI refinement PR #16; analyst workspace V0.1 PR #15
Current task: RMD-1 (dev/default-remedies), ready for review, stacked on FEE-1 (PR #30) and UI-PRO (PR #29). The owner merges #29, #30, then this one.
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

RMD-1: credit_engine/remedies.py holds the rules; both engines apply them before the default test (METHODOLOGY 30). Next action: owner review.

UI-PRO: every page draws through workspace/ui/kit.py (docs/WORKSPACE_GUIDE.md section 8). Display only. Next action: owner review and merge,
then FEE-1 and RMD-1.

Previous checkpoint (merged in PR #28):

AASC Phase II proposal, revision 2 (docs/aasc_phase2/00_EXECUTIVE_SUMMARY.md is the index; 17_REVIEW_RESPONSE.md maps each finding).
Documentation, machine-readable specifications and read-only evidence scripts only: no change to application code, financial calculations,
existing tests or CI. To check: run the scripts named check_*.py in docs/aasc_phase2/evidence. Note: files outside tests/, examples/ and
credit_engine/aasc/ may not import the joint-simulation or dependence modules (tests/test_aasc_t3_joint.py), and that includes evidence scripts.
Next action: independent re-review of PR #28, then owner decisions. P2-0 (document 14) and P2-1 (document 15) are ready to start once separately
authorized; do not start them before that.

Previous checkpoint (Tranche V-B second review corrections, merged in PR #27):

AASC Tranche V-B second review corrections (docs/AASC_TRANCHE_VB.md section 12; DECISIONS AASC-T5B-D18..D22): R06 binary-exact
power-of-two scaling (nearby large values keep their representable differences), exact reconciliation of the PUBLISHED numbers
(metric unavailable with numerical_limitation when levels cannot carry the change), exact-sum mean differences, corrected two-pass
variance when material, dashboard uses the backend criterion; R07 complete reference required before any work, status validates live
group scope and full ChangeRequest identity, shortcut token binds ledger objects and full history contents; R08 typed refusals for
oversized integers, nested calibration-spec types and ChangeRequest field types. Reproduction tests first:
tests/test_aasc_t5b_review2.py, tests/test_workspace_aasc_t5b_review2.py (docs/screenshots/aasc_t5b_review2/
tests_before_corrections.txt). Cleared at 30381d1 (comment 8095656461) and merged.

Previous checkpoint (first review corrections, reviewed at 977c988):

AASC Tranche V-B review corrections (docs/AASC_TRANCHE_VB.md section 11; DECISIONS AASC-T5B-D12..D17): R01 scale-safe uncertainty,
Shapley aggregation and CRN (IV-R09 rule; aggregate reconciliation checked before publication; non-representable metrics unavailable
with reasons); R02 private canonical copies of settings, baseline, specification and groups, authority re-checked before computation,
before each coalition (token-gated), after each counterfactual execution (IV publication guard or its tested equivalent) and
immediately before publication (complete, partial, CRN); integrity-digested artifacts, INVALID when altered; R03 typed input
validation before conversion and normalised settings on every route; R04 five-field financing scope enforced in the backend; R05
dashboard shows matching results read-only with their status, partial evidence exportable. Reproduction tests first:
tests/test_aasc_t5b_review.py, tests/test_workspace_aasc_t5b_review.py (docs/screenshots/aasc_t5b_review/
tests_before_corrections.txt). Next action: independent re-review of PR #27 at its exact final head; the owner decides on merge.

Previous checkpoint (Tranche V-B implementation, reviewed at fea520c):

AASC Tranche V-B (docs/AASC_TRANCHE_VB.md; DECISIONS AASC-T5B-D1..D22; METHODOLOGY section 28): opt-in route
credit_engine/aasc/contractual/comprehensive.py and dashboard section 9. Players: one marginal per stochastic driver (alternative
calibration specification / percentiles on the unchanged forecast values), the whole correlation matrix, common persistence, and
supported financing groups (K <= 7, 2^K x N <= 128,000 path evaluations, checked before computing). Shared innovations with the
reference factor (identity rule) or a Procrustes-aligned factor (one-sided Jacobi SVD); empty and financing-only coalitions through the
Tranche IV route (bit-for-bit reference, attribute_structures parity); full parity on every path of every coalition; infeasible
coalitions listed, no partial Shapley. Metrics: horizon default frequency, borrower and lender EL, lender NPV only when fully
resolved; IRR shown, not attributed. Per-path exact Shapley with efficiency, one-at-a-time, interactions, sampling standard errors,
empirical CRN study. Artifact AASC-ATTRIBUTION-2 bound to every input identity with CURRENT / HISTORICAL status (session-only, JSON
download). V-A corrections: earlier comparison HISTORICAL after the edits change; package-size display keyed on workspace identity and
content. Tests first: tests/test_aasc_t5b_attribution.py, tests/test_workspace_aasc_t5b.py
(docs/screenshots/aasc_t5b/tests_before_implementation.txt). Browser check examples/aasc_t5b_browser_check.py
(docs/screenshots/aasc_t5b); benchmark examples/aasc_t5b_benchmark.py. Next action: independent review of the V-B PR at its exact
final head; the owner decides on merge. Do not start another tranche.

Previous checkpoint (Tranche V-A review corrections, merged in PR #26):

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
