# Development checkpoint

Long-term direction: PRODUCT_VISION.md. Formulas and assumptions: docs/METHODOLOGY.md.

## Completed

### V0.1: starter (merged in PR #2)
- Deterministic annual forecast, debt, interest, liquidity and recovery proxy.
- Three synthetic scenarios, basic tests and a manual cloud workflow.

### V0.2: financial model validation and architecture
- [x] Reviewed every calculation against v0.1 runs (docs/MODEL_REVIEW_V0.2.md).
- [x] Fixed cash reconciliation in payment-default years (F1), negative-EBITDA recovery (F2), unpaid interest missing from the lender claim (F3), and liquidity shortfall mixed with the funding gap (F4).
- [x] Explicit yearly status: performing / liquidity_warning / payment_default / maturity_default, plus default type and year.
- [x] Input validation (types, ranges, missing and misspelled inputs, scenario names) with warnings for unusual-but-possible inputs.
- [x] Automatic cash and debt reconciliation on every run.
- [x] Split into the `credit_engine` package: operating path, financing terms and valuation terms are separate inputs.
- [x] 38 tests: hand-calculated year, zero and negative EBITDA, exhausted revolver, full repayment, refinancing failure, zero and full recovery, validation, command line.
- [x] Documented every assumption and limitation (docs/METHODOLOGY.md) and the product vision (PRODUCT_VISION.md).

## Outstanding issues: methodology decisions needed from the project owner

Details and alternatives are in docs/METHODOLOGY.md §7. No change has been made to any of these.
- [ ] D1 Cash sweep: % of cash balance (current) or % of annual excess cash flow.
- [ ] D2 Revolver repayment: same sweep % (current) or 100% of excess cash first.
- [ ] D4 Taxes: add loss carryforwards? An interest deductibility cap?
- [ ] D5 Maturity: separate per-facility maturity input, and what happens after a successful refinancing.
- [ ] D6 Refinancing test: EBITDA multiple only (current), or rate-aware and partial refinancing.
- [ ] D7 Recovery: trough or normalised EBITDA; how much cash is available; creditor priority.
- [ ] D8 Funding gap: interest unpaid first (current), or capex cut first.
- [ ] D10 SOFR floor as an input (currently fixed at 0%).
- Lower priority: D3 interest timing, D11 revolver availability in distress, D13 working-capital release.

## Roadmap

Each milestone stays deterministic until its own tests and documentation are complete. Simulated outputs must always be labelled as model-implied, never as calibrated PDs or ratings.

- **V0.3: deterministic financing structure (recommended next).** Resolve the D-decisions above. Then add:
  - year-by-year assumption paths (lists of `PathYear`);
  - a facility list with each facility's own spread, floor, maturity, amortisation, PIK and fees;
  - seniority and a priority recovery waterfall;
  - hand-calculated tests for each.
- **V0.4: Engine 1 core.** Seeded stochastic operating paths around the analyst anchor, with configurable volatilities and correlations. Paths are stored and reusable, and every path must reconcile.
- **V0.5: Engine 1 aggregation.** Simulated PD (overall and by year), conditional EAD and LGD, expected loss, and lender return distributions, plus run metadata and repeatable result archives.
- **V0.6: Engine 2.** Compare financing structures on identical stored paths (common random numbers); report the marginal effect of each term.
- **V0.7: Engine 3.** Covenant definitions, early-warning triggers, credit-migration states, and conditional interventions with negotiation-outcome assumptions. Paths continue after an intervention.
- **V0.8: analyst interface**, only after the calculations above are validated.

## Session checkpoint format
- Last completed task:
- Tests run and result:
- Files changed:
- Known limitations:
- Next task:

## Checkpoint: 2026-12-12 (repository setup)
- Last completed task: Imported starter files from credit-workflow-starter.zip; no model logic changed.
- Tests run and result: `python -m unittest -v` - 3 passed (Python 3.13). `python model.py` produced base, downside and severe CSVs plus summary.json.
- Files changed: Added starter files; replaced the Streamlit template README with the project README; added starter ignore rules to .gitignore.
- Known limitations: As listed in README.md. Streamlit template files (streamlit_app.py, pyproject.toml, uv.lock, .devcontainer/, .github/dependabot.yml, .github/CODEOWNERS) remain from the original repository and are unused by the model.
- Next task: Validate inputs and add edge-case tests.

## Checkpoint: 2026-12-12 (V0.2 model validation)
- Last completed task: V0.2 review, fixes, validation, reconciliation, edge-case tests, documentation, product vision.
- Tests run and result: `python -m unittest -v` - 38 passed (Python 3.13). `python model.py` - base performing; downside maturity default in year 5 (recovery 63.8%); severe payment default in year 3 (recovery 19.2%). Base and downside are identical to v0.1; severe changed only through fixes F3 and F4.
- Files changed: model.py (now a thin runner), assumptions.json (added recovery_ev_haircut), new credit_engine/ package, tests/ replaces test_model.py, docs/METHODOLOGY.md, docs/MODEL_REVIEW_V0.2.md, PRODUCT_VISION.md, README.md, TASKS.md, CLAUDE.md.
- Known limitations: docs/METHODOLOGY.md §7 (D1–D13). The Streamlit template files are still unused.
- Next task: Project owner decides D1–D10; then start V0.3.

Commit verified work after each small milestone. Do not save credentials in Git. No external AI calls or paid jobs without explicit approval.
