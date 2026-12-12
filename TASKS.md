# Development checkpoint

Long-term direction: PRODUCT_VISION.md. Formulas, assumptions and open questions: docs/METHODOLOGY.md.

## Completed

### V0.1: starter (PR #2)
- Deterministic annual forecast, debt, interest, liquidity and recovery proxy; three synthetic scenarios; manual cloud workflow.

### V0.2: validation and financial reconciliation (PR #3)
- Fixed cash reconciliation, negative-EBITDA recovery, unpaid interest in claims, and the mixing of warnings with defaults.
- Input validation; automatic reconciliation; yearly status labels; `credit_engine` package; full methodology documentation.

### V0.3: modular financing and recovery engine
- [x] Three separate layers: operating forecast and market (A), financing terms (B), interventions (C, not built).
- [x] Year-by-year analyst forecasts: growth, margin, maintenance and growth capex, discretionary capex reduction, working capital, other cash costs, tax rate, tax D&A, and reference rates (kept separate as market inputs).
- [x] Multiple facilities (term loans and revolvers), each with its own principal, commitment, spread, floor, PIK, amortisation, maturity, commitment fee, repayment priority, recovery priority, lender share and sweep eligibility.
- [x] Facility maturities independent of the forecast horizon; refinanced debt continues with market pricing.
- [x] D1: excess-cash-flow sweep by default; cash-balance and no-sweep options; separate revolver paydown; mandatory and voluntary prepayments reported separately.
- [x] D6: refinancing capacity = min(leverage, interest coverage); partial refinancing plus cash; analyst-controlled market access.
- [x] D7: default-year or normalized EBITDA valuation; restructuring costs and priority claims; absolute-priority creditor waterfall; facility- and lender-level EAD, recovery, LGD, claim loss and principal loss.
- [x] D8: maintenance and growth capex split; no automatic capex cuts.
- [x] Consolidated and facility-level reconciliation on every run.
- [x] V0.2 files are converted automatically and reproduce V0.2 results exactly.
- [x] `--financing` option: compare structures on identical operating inputs.
- [x] 74 tests: hand-calculated examples for every V0.3 feature, retained V0.2 tests, and 300 seeded randomized cases checking reconciliation, absolute priority and value conservation.

## Open questions for the project owner

These are choices V0.3 had to make. Details and alternatives are in docs/METHODOLOGY.md §11.
- [ ] Q1 At maturity, refinance first and then use cash (current), or cash first?
- [ ] Q2 Refinanced debt stays with the same lenders and facility, repriced to market (current), or our lender exits at par?
- [ ] Q3 Revolver renewal whenever the market is open (current), or subject to the capacity test?
- [ ] Q5 A maturity default books no partial refinancing (current), or can senior tranches be refinanced on their own?
- [ ] Q6 Order of payment in a cash shortfall: interest before amortisation, by repayment priority (current)?
- [ ] Still open from V0.2: D3 interest timing, D4 tax losses and interest deductibility limits, D11 revolver availability in distress, D13 working-capital release.
- Lower priority: Q4, Q7–Q11.

## Roadmap

Simulated outputs must always be labelled as model-implied estimates, never as calibrated PDs or ratings.

| Version | Milestone | Status |
|---|---|---|
| V0.1 | Initial deterministic model | Complete |
| V0.2 | Validation and financial reconciliation | Complete |
| V0.3 | Modular financing and recovery engine | **PR pending review** |
| V0.4 | Analyst-anchored stochastic forecasts (Engine 1 paths) | Next, after the methodology decisions below |
| V0.5 | Path-level PD, EAD, LGD and expected loss | Planned |
| V0.6 | Comparative deal structuring on common random numbers (Engine 2) | Planned |
| V0.7 | Covenants and early-warning triggers | Planned |
| V0.8 | Conditional lender intervention (Engine 3) | Planned |
| V0.9 | Comparative risk-adjusted returns, including lender IRR | Planned |
| V1.0 | Analyst-facing application | Planned |

### Methodology decisions to make before V0.4 (project owner)
- [ ] How analysts anchor annual forecasts: what the stochastic paths are centred on (mean, median or mode).
- [ ] How volatility is estimated or assigned manually.
- [ ] Which probability distributions to use (for example normal or lognormal growth, bounded margins).
- [ ] Correlations between revenue, margins and interest rates.
- [ ] How shocks persist across years (independent, autoregressive, regime-based).
- [ ] How operating paths are saved and reused (file format, seed records).
- [ ] How default timing and conditional recovery feed PD, LGD, EAD and EL aggregation.

## Session checkpoint format
- Last completed task:
- Tests run and result:
- Files changed:
- Known limitations:
- Next task:

## Checkpoint: 2026-12-12 (repository setup)
- Last completed task: Imported starter files; no model logic changed.
- Tests run and result: 3 passed.
- Next task: Validate inputs and add edge-case tests.

## Checkpoint: 2026-12-12 (V0.2 model validation)
- Last completed task: V0.2 review, fixes, validation, reconciliation, documentation, product vision.
- Tests run and result: 38 passed.
- Next task: Methodology decisions D1–D10, then V0.3.

## Checkpoint: 2026-12-12 (V0.3 modular financing)
- Last completed task: V0.3 implementation per the project owner's decisions D1, D6, D7 and D8.
- Tests run and result: `python -m unittest -v`: 74 passed on Python 3.10, 3.11, 3.12 and 3.13. Separately, 2,000 extra randomized cases passed. The V0.2 equivalence check (3,621 values, 8 input sets) showed 0 differences.
- Results (synthetic): base performing through year 7, with the first and second lien refinanced in years 6 and 7. Downside: maturity default in year 5, because the revolver can't be refinanced while the term loans use up all refinancing capacity; first-lien recovery 83.7%, second lien 0%. Severe: payment default in year 3; first-lien recovery 22.2%, second lien 0%.
- Files changed: credit_engine (new: facilities.py, refinancing.py, legacy.py; rewritten: inputs, validation, waterfall, recovery, reconciliation, __init__), model.py, assumptions.json (V0.3 format), examples/, tests/ (rewritten and extended), docs/METHODOLOGY.md, PRODUCT_VISION.md (architecture section), README.md, TASKS.md.
- Known limitations: docs/METHODOLOGY.md §7 waterfall limitations and §11 open questions. Growth capex cuts don't affect later operations. No lender IRR yet. The Streamlit template files are unused.
- Next task: Project owner reviews the PR and answers Q1–Q6; then decide the V0.4 stochastic methodology.

Commit verified work after each small milestone. Do not save credentials in Git. No external AI calls or paid jobs without explicit approval.
