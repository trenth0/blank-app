# Development handoff

Updated: 2026-12-17 (UTC)
Repository: trenth0/blank-app
Last merged: AASC Tranche I PR #21 (main 3023a84); V0.7 covenant workspace PR #20 (e300137); V0.7 covenant risk PR #19 (0f029ea); V0.7 observational core PR #18 (2a7c56a); V0.7 architecture PR #17 (d006da7); UI refinement PR #16; analyst workspace V0.1 PR #15
Current task: AASC Tranche II (statistical calibration and extreme-tail methodology, AASC-04b / AASC-05) on dev/aasc-tranche-2; Ready for Review. Tranche I merged (PR #21, main 3023a84). Tranches III and IV NOT authorized. Preview only: nothing feeds production results.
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

AASC Tranche II on dev/aasc-tranche-2 (docs/AASC_TRANCHE_II.md): versioned methodology registry — piecewise normal (Tranche I), piecewise Student-t with an explicit sourced nu (no default; undefined moments reported), bounded log / logit piecewise normal (anchors and median exact, no clipping, boundary anchors refused with alternatives, numerical moments and mode with error estimates), deterministic point mass (equal scenarios never get invented volatility); economic support review per driver (theoretical vs registry validation vs practical); extreme-tail measures P0.1–P99.9, probabilities beyond scenarios and thresholds, conditional averages, unweighted stress scenarios; calibration sensitivity panel (forecast fixed, alternatives never recorded, approved or weighted); specifications, forecast fingerprints and calibration fingerprints in the extended anchor ledger (format 3; Tranche I files upgraded explicitly with a visible notice); any specification change needs a new rationale. Tests against independent references (closed forms, SciPy-checked tables, the tests' own quadrature). Browser evidence in docs/screenshots/aasc_t2. Next action: independent review of the Tranche II PR; the owner decides on merge. Do not start Tranche III. Open questions in DECISIONS (heavy tails with bounds, boundary masses, capex validation bound, percentile presets, median vs mean for production paths). Not tested in a browser: accessibility, mobile, other browsers.
