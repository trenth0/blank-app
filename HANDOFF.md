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

- Task ID and status: V06-COMPARE — In Progress. V0.6.0–V0.6.5 complete with tests (checkpoint). Next: V0.6.6.
- Branch: dev/v0.6-compare. Lock: .agent/LOCK (manual session).
- Completed since c15363e:
  - Tests: tests/test_comparison_stats.py (Newcombe published references CAMIS and ratesci, the V6-D3 required cases, 300 random tables vs a plain implementation, paired SE, Bonferroni, tail convention, bootstrap marginals equal to V0.5, deterministic and N = 1), tests/test_comparison_attribution.py (R2 Shapley math, symmetry and null change, engine Shapley/OAT/residual/pairwise/reproduction, R7 infeasible subset reported, V6-D10 refusal, > 6 groups → OAT and cap, refusals), tests/test_comparison_output.py (document layout, save/load tamper, groups JSON, demo six checks, CLI).
  - attribution.groups_from_json; simulate.py compare; examples/compare/demo.py + README (all six demonstrations hold at 400 and 2000 paths).
- Known limitation found: a change request cannot upgrade a V042-CONTRACT-1 document to V05-CONTRACT-2, so V0.5 availability types can only be introduced into a contract that is already V2. Contract-layer behaviour, unchanged; to be documented.
- Tests run and actual results: 387/387 (Python 3.13).
- Exact next action: V0.6.6:
  - tests/comparison_reference.py (independent plain implementation) and ≥ 200 randomized synthetic pairs, plus engine pairs;
  - validation/coverage_v06.py (seeded coverage experiments for paired ΔEL normal/bootstrap and Newcombe ΔPD in regular, rare and degenerate populations; report actual coverage with MC SE; no tuning) → docs/V06_VALIDATION.md;
  - validation/compare_mutations.py;
  - METHODOLOGY §15, CONTRACT_SCHEMA note, README, TASKS, queue;
  - full suites on 3.10/3.12/3.13, CI, PR, release the lock.
