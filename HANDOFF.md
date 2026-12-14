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

- Task: ANALYST-WORKSPACE-V0.1 on dev/analyst-workspace-v0.1 (draft PR #15). Checkpoints D1–D3 (manual workspace) and D4–D5 (documents, extraction, confirmation, mapping) pushed.
- Implemented: `workspace/` service layer and `workspace/ui/` (8 sections). D4/D5: `workspace/extraction/` — readers with exact source locations (PDF page/line, DOCX paragraph/table, XLSX sheet!cell, pasted-text line; no OCR, disclosed), strict source-grounded schema (8 field states; location and quoted text must exist in the document), offline deterministic parser (labelled NOT AI), provider interface with a live LLM adapter (env/secrets credentials, explicit per-document authorization, untrusted-data prompt, no tools, strict validation, no fallback), analyst review actions and deterministic mapping (confirmed provisions only; information-only provisions never executed and must be acknowledged; results labelled). Synthetic deal sheets: examples/deal_sheets (A.pdf, A.txt, B.docx, B.xlsx).
- Tests: 751 pass (703 accepted + 48 workspace). Live AI extraction NOT tested against a real provider (no credentials); automated tests use a labelled mock transport.
- Launch: `pip install ".[dashboard]"` then `streamlit run streamlit_app.py` from the repository root.
- Known limitations: per-year amortization, availability restrictions and specified-cash maturity funding not editable in V0.1 tables (imports refuse); covenants/cures/draw conditions represented as information only (not in contract terms, so dated attribution stays available; see DECISIONS D-WS1); structure-level or timing differences make attribution unavailable (explained).
- Unfinished acceptance items: D6 refinements (path audit facility balances), D7 documentation (owner walkthrough, interface doc, README), CI verification of the workspace job, final review request.
- Exact next action: D6/D7 — refine audit/export, write docs/WORKSPACE_GUIDE.md and owner walkthrough, update README/DECISIONS/METHODOLOGY pointer, verify CI, mark PR ready, release lock, request review.
- Lock: held by this session (.agent/LOCK).
