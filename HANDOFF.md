# Development handoff

Updated: 2026-12-16 (UTC)
Repository: trenth0/blank-app
Last merged: V0.7 covenant workspace PR #20 (main e300137); V0.7 covenant risk PR #19 (0f029ea); V0.7 observational core PR #18 (2a7c56a); V0.7 architecture PR #17 (d006da7); UI refinement PR #16; analyst workspace V0.1 PR #15
Current task: AASC Tranche I (analyst-anchored stochastic calibration: forecast schema, import, manual editor, quantile-anchor preview) on dev/aasc-tranche-1, PR #21; independent review (bfaa22c, AASC-I-R01..R05) and re-review (0173220, AASC-I-R06..R08) corrected; awaiting independent re-review. Tranches II–VI NOT authorized. Preview only: nothing feeds production results.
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

AASC Tranche I review corrections on dev/aasc-tranche-1 (PR #21), after the CHATGPT INDEPENDENT REVIEW of bfaa22c (CHANGES_REQUESTED):
R01 approvals and probability anchors are append-only events bound to the full point content (value, source, label, commentary, provenance) and to the forecast version lineage, carried forward only while unchanged on the parent path, never resurrected by equal values, history reconstructed per version, defensive copies, validated restore;
R02 one label per period index (and one index per label) per version, absent / missing / present distinguished, row approval complete only with all three scenarios approved;
R03 calibration page distinguishes the saved record from the on-screen draft, preview always matches the screen, drafts labelled UNSAVED DRAFT and never approved, a changed approved anchor needs a new rationale;
R04 import previews bound to file hash, mapping, deal and working version, stale confirmations refused at service level, mapping or file changes and refused workbooks discard the preview, every warning listed, merge described as a new version;
R05 raw input validated before coercion and before merging, duplicate / orphaned / back-dated records refused on restore, workbook resource policy enforced and documented (streaming read-only, 50 MB expanded, ratio 100:1, full XML scan, 250k cells per read, 20k template rows; not a guarantee against malicious workbooks).
Package and ledger file formats moved to version 2 (earlier files refused). Reproduction: tests/test_aasc_review_r1.py, tests/test_workspace_aasc_review_r1.py (36 of 37 failed on bfaa22c); browser re-validation in docs/screenshots/aasc (all checks True). Docs: docs/AASC_TRANCHE_I.md, METHODOLOGY §23, DECISIONS AASC-D9/D11–D14.
Re-review corrections (CHATGPT INDEPENDENT RE-REVIEW of 0173220): R06 forecast-grid review and approval blocked while unsaved grid edits are displayed (with a discard button) and refused by the service unless the displayed values equal the saved values of the current version; R07 new-rationale rule compared with the last applicable approved anchor through intermediate proposals or removals (also on restore), and linear working revisions (edits and merges only from the current version; restored files must be linear); R08 first-import deal identifier bound to the preview and named at confirmation, confirmation line shows preview / deal / mode / file, opening another workbook clears mappings, cleared uploaders state the active file. The accepted carry-forward policy for unchanged points is preserved. Reproduction: tests/test_aasc_review_r2.py, tests/test_workspace_aasc_review_r2.py (15 of 17 failed on 0173220). Browser: canvas grid edit, discard, first-import deal change and uploader clearing exercised (docs/screenshots/aasc).
Next action: independent re-review of PR #21; the owner decides on merge. Do not start Tranche II. Not tested in a browser: accessibility, mobile, other browsers.
