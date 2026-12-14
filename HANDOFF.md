# Development handoff

Updated: 2026-12-14 (UTC)
Repository: trenth0/blank-app
Last merged: V065-TIME tranche III (PR #14, efccba3; backend baseline 703 tests incl. 436 legacy). Earlier: tranche II (PR #13), tranche I (PR #12), V06-COMPARE (PR #10), V05-RISK (PR #9), V042-CONTRACTS (PR #8), V041-INTEGRITY (PR #7), V04-PATHS (PR #6), V0.3 (PR #4).
Current task: ANALYST-WORKSPACE-V0.1 (System B, Credit Structuring Workspace), In Progress on dev/analyst-workspace-v0.1 (DEVELOPMENT_QUEUE.md).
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

- Task: ANALYST-WORKSPACE-V0.1 on dev/analyst-workspace-v0.1 — D1–D7 implemented; Ready for Review (PR #15, not merged).
- Implemented: manual workspace (forecast, Deal A/B, conventions, dependencies, simulation, live paired results, attribution, path audit with reconciled facility balances, export/reproduction); document ingestion (PDF/DOCX/XLSX/pasted text with source locations), source-grounded extraction schema, offline deterministic extraction (not AI), provider interface with explicit-authorization live adapter (mock-tested only), analyst review and deterministic mapping, unsupported-provision acknowledgement and labelling; docs/WORKSPACE_GUIDE.md (launch, architecture, owner walkthrough, testing record, limitations); examples/workspace_demo.py (+ output).
- Tests: 752 pass (703 accepted unchanged + 49 workspace). CI: 4 existing jobs + new `workspace` job (fresh `.[dashboard]` install, workspace tests incl. AppTest, launch health check).
- Launch: `pip install ".[dashboard]"` then `streamlit run streamlit_app.py` from the repository root. App launches (local and CI health checks, AppTest).
- Not tested: live AI extraction against a real provider (no credentials; mock only); visual/browser testing.
- Owner decisions requested: D-WS1–D-WS4 (DECISIONS.md), in particular D-WS1 (document covenants kept information-only so dated attribution stays available).
- Known limitations: docs/WORKSPACE_GUIDE.md §7.
- Exact next action: wait for ChatGPT's independent review of PR #15; reply with CLAUDE RESPONSE (max 3 correction cycles). Never merge. Do not start V0.7.
- Lock: released in the final commit of this session.
