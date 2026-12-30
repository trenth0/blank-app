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
- [x] Owner decisions Q1, Q2, Q3, Q5, Q6: maturity funding methods; the original lender exits at refinancing and the replacement is a new facility, with participation an explicit new investment; explicit revolver renewal; all-or-nothing or partial closing; interest before principal.
- [x] Lender cash flows and `lender_investment_status`, kept separate from borrower status.
- [x] 90 tests: hand-calculated examples for every V0.3 feature and decision, retained V0.2 tests, and 300 seeded randomized cases checking reconciliation, absolute priority, value conservation, and that an exited investment never shows a loss.

## Methodology decisions

Decided by the project owner (implemented in V0.3): D1, D6, D7, D8, Q1, Q2, Q3, Q5, Q6. See docs/METHODOLOGY.md §11.

### Flagged material issues needing an owner decision (docs/METHODOLOGY.md §11)
- [ ] F1 Tax loss carryforwards and interest deductibility limits (D4). Recommended before V0.4, because stochastic paths will often hit loss years.
- [ ] F2 Revolver availability in distress: borrowing base, springing covenant, draw stops (D11). Links to V0.7.
- [ ] F3 Whether a non-renewed drawn revolver can be termed out into replacement term debt.
- [ ] F4 Whether revolver renewal should vary by scenario (it is currently a deal input).
- [ ] F5 Rank and pricing of new money in a partial closing.
- [ ] F6 Recovery timing and discounting. Needed before expected loss is reported in present-value terms, and for lender IRR.
- [ ] F7 Coverage test rate on debt that isn't maturing (low impact).
- Lower priority, documented: D3, D13, Q7–Q10.

## Roadmap

Simulated outputs must always be labelled as model-implied estimates, never as calibrated PDs or ratings.

| Version | Milestone | Status |
|---|---|---|
| V0.1 | Initial deterministic model | Complete (PR #2) |
| V0.2 | Validation and financial reconciliation | Complete (PR #3) |
| V0.3 | Modular financing and recovery engine, with Q1–Q6 decisions | Complete (PR #4) |
| V0.4 | Analyst-anchored stochastic forecasts (V04-PATHS) | Complete (PR #6) |
| V0.4.1 | Backend integrity, validation and reliability (V041-INTEGRITY) | Complete (PR #7) |
| V0.4.2 | Contract schema and rule architecture (V042-CONTRACTS) | Complete (PR #8) |
| V0.5 | Contract-sensitive PD, LGD, EAD and expected loss | Complete (PR #9) |
| V0.6 | Paired contract comparisons and attribution | **Ready for review** |
| V0.7 | Executable covenant rules and conditional contractual rights | Draft |
| V0.8 | Conditional lender interventions and negotiated amendments | Draft |
| V0.9 | Lender IRR and comparative risk-adjusted economics | Draft |
| V0.10 | Stable backend API and agent integration interface | Draft |
| V1.0 | Interactive analyst dashboard | Draft |
| V1.1 | AI document ingestion, source-grounded extraction, conversational modification | Draft |
| V1.2 | Advanced negotiation assistance and constrained optimization | Draft |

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

## Checkpoint: 2026-12-12 (V0.3 methodology decisions Q1–Q6)
- Last completed task: Implemented owner decisions Q1 (maturity funding methods), Q2 (lender exit at refinancing; replacement facilities; explicit participation), Q3 (explicit revolver renewal), Q5 (all-or-nothing default, optional partial closing), Q6 (interest before principal; operating vs recovery priority). Reviewed §11 and flagged F1–F7.
- Tests run and result: `python -m unittest -v`: 90 passed. 3,000 extra randomized cases with the new options passed. V0.2 equivalence: 3,621 values, 0 differences.
- Results (synthetic): base performing through year 7; our lender's first-lien position is repaid at par in year 6 and exits (status `repaid`); the revolver is renewed in year 5 under an explicit assumption. Downside and severe are unchanged (maturity default in year 5, payment default in year 3; lender status `defaulted`).
- Files changed: credit_engine (inputs, facilities, waterfall, validation, reconciliation, legacy, __init__), assumptions.json, tests (new test_maturity_decisions.py; updated refinancing, validation, randomized), docs/METHODOLOGY.md, PRODUCT_VISION.md (architecture rows), README.md, TASKS.md.
- Known limitations: F1–F7 above.
- Next task: Owner review of PR #4 and decisions on F1–F7 (at least F1 and F6 before V0.4); then the V0.4 methodology decisions.


## Checkpoint: 2026-12-13 (V04-PATHS)
- Last completed task: V04-PATHS per DEVELOPMENT_QUEUE.md. Stochastic revenue, margin and rate paths (lognormal revenue around expected anchors; clipped additive margin and rate; correlated AR(1) latent shocks; seeded streams; stable IDs; npz + JSON storage with fingerprints; diagnostics; single-path V0.3 evaluation); simulate.py CLI; benchmark; PR test workflow.
- Tests run and result: see HANDOFF.md (local) and the PR (CI).
- Next task: Owner review of the V04-PATHS PR, including P1 and P2 in DECISIONS.md. V05-RISK needs approval and F1/F6 decisions first.

## Checkpoint: 2026-12-13 (V041-INTEGRITY)
- Last completed task: V0.4.1. Path-set manifest and full verification on load (V04-I01); immutable path sets with batch-boundary verification (V04-I02); coordination documents reconciled (V04-I03); Python environment and packaging aligned, with Streamlit as an optional extra (V04-I04); stress campaign of 120 configurations x 1,000 paths x 2 structures with 0 failures; check-sensitivity test (strengthened the absolute-priority checks).
- Tests: 117 -> 140 (local); details in docs/VALIDATION_V041.md and the PR.
- Next task: owner review. V05-RISK remains Draft and needs owner approval plus F1/F6 decisions.

## Checkpoint: 2026-12-13 (V041-INTEGRITY correction cycle 1)
- ChatGPT FIX_REQUIRED on 5bb1efb: V041-R01 (verify every PathSet on construction; evaluation requires the verification token) and V041-R02 (frozen attributes, read-only IDs, fresh array headers over immutable bytes) corrected. Finding R1 (revolver PIK exceeded its commitment) is now rejected at validation, pending an owner decision.
- Validation: 760,848 path evaluations across 4 campaigns (2 standard seeds, 2 edge seeds), 0 failures; planted defects A–G all detected.
- Docs: docs/V05_RISK_PROPOSAL.md and docs/VALIDATION_STRATEGY.md (proposals only).
- Tests: 140 -> 149.

## Checkpoint: 2026-12-13 (V042-CONTRACTS)
- Product vision restated as a two-system design (System A, the quantitative backend; System B, a future analyst workspace) with contract-driven execution categories. Revised roadmap V0.5–V1.2 is a proposal only.
- Contract schema V042-CONTRACT-1 (`credit_engine/contracts/`): registries; validation with three outcomes (invalid, unsupported, supported); provenance kept separate from terms; immutable versions with fingerprints and lineage; typed change requests with diffs, a stray-change guard and dependency flags; an adapter with an execution gate and trace records. Standard library only.
- Exact equivalence with V0.3, deterministic and stochastic. Path generation is unaffected.
- Docs: CONTRACT_SCHEMA.md, PIK_POLICIES_SPEC.md (K1–K7 open), CONTRACT_EXECUTION_ARCHITECTURE.md, ARCHITECTURE_AUDIT_V042.md, METHODOLOGY §13, DECISIONS C1–C6.
- Tests: 149 -> 191 (baseline unchanged). Packaging: credit_engine.contracts added to pyproject (a guard test now checks every subpackage is packaged); version 0.4.2.

## Checkpoint: 2026-12-13 (V042-CONTRACTS review correction cycle 1)
- ChatGPT FIX_REQUIRED on b4f606d. V042-R01: borrowing-availability parameters are now type-specific, and the adapter fails closed on any term it does not execute. V042-R02: facility order is an explicit audited term. V042-R03: acknowledgements must be literal booleans, and traces carry an evaluation scope (complete vs partial-contract illustration, owner clarification C7).
- The owner accepted C1–C6 as provisional; C7 and C8 recorded.
- docs/V05_IMPLEMENTATION_PROPOSAL.md (proposal only), including the PIK policy sequence.
- validation/contract_mutations.py: 22/22 planted defects detected.
- Tests: 191 -> 216.

## Checkpoint: 2026-12-13 (V05-RISK V0.5.0–V0.5.1)
- V0.5.0: per-path outcome extraction (borrower, lender, cohorts, exits) and an immutable, fingerprinted OutcomeSet built through the contract gate.
- V0.5.1: nominal aggregation with reason-coded nulls and EL identity checks; Wilson intervals, standard errors, bootstrap on stream key 2, convergence, rare-event flags; risk summary with scope notice and fingerprints. Results are labelled development results until F1/F2 are integrated.
- Independent reference implementation; validation/risk_mutations.py 10/10.
- Tests: 216 -> 250.

## Checkpoint: 2026-12-13 (V05-RISK V0.5.2)
- V0.5.2 (F1): configurable tax-loss carryforward (credit_engine/taxes.py): legacy_none (bit-identical to V0.3), indefinite carryforward with opening balance, or vintage expiry (oldest first); annual utilization cap; no refunds or carryback; NOL roll-forward reconciled every year. METHODOLOGY §3.1.
- Tests: 250 -> 264. Legacy identity: 312 cases, 0 differences.

## Checkpoint: 2026-12-13 (V05-RISK V0.5.3 part 1)
- F2 engine: revolver availability (full commitment, borrowing-limit schedules with no-new-draws-only deficiency, metric draw stops on the prior year-end with explicit first-year and undefined-metric treatments). Outstanding debt is never cancelled or repaid by these rules. METHODOLOGY §3.2.
- Tests: 264 -> 279. Legacy identity unchanged.

## Checkpoint: 2026-12-13 (V05-RISK V0.5.3 part 2)
- Contract schema V05-CONTRACT-2: executable limit_schedule and metric_draw_stop availability; V042-CONTRACT-1 documents and fingerprints unchanged; unsupported variants refused. Risk results now carry the V0.5 status (F1 and F2 integrated).
- Tests: 279 -> 287. Contract mutations 29/29; risk mutations 10/10.

## Checkpoint: 2026-12-13 (V05-RISK V0.5.4)
- Dependency resolution (schema -2 `resolve_dependency`), bound to the economic-input fingerprint; complete evaluations need every dependency resolved for the inputs used.
- Derived verified path sets with lineage (same arrays, non-generating economic changes only) and comparison classification (pure contract vs economic changes; no pairing across different arrays).
- Tests: 287 -> 299. Contract mutations 29/29.

## Checkpoint: 2026-12-13 (V05-RISK V0.5.5)
- F6: optional discounted economic loss (analyst recovery delay, fixed discount rate); nominal EL remains primary. METHODOLOGY §14.1.
- Tests: 299 -> 306.

## Checkpoint: 2026-12-13 (V05-RISK V0.5.6, milestone ready for review)
- Integrated validation: 27 risk/F1/F2/F6/derivation mutations and 29 contract mutations all detected; 300 seeded randomized V0.5 cases; hand-calculated references.
- `simulate.py risk` CLI; examples/risk demo (10,000 paths; two contract versions on one verified path set; pure-contract comparison).
- Docs: METHODOLOGY §3.1, §3.2, §12.10, §14; CONTRACT_SCHEMA (V05-CONTRACT-2); README.
- Tests: 306 -> 309, passing on Python 3.10, 3.12 and 3.13.

## Checkpoint: 2026-12-13 (V05-RISK review follow-up, Blocks 4–5)
- ChatGPT FIX_REQUIRED on 1b32c50 (V05-R01..R03): fixed by the scheduled agent (9929703), and the corrections reviewed by the manual session.
- Block 4 adversarial validation: no defects in look-ahead, NOL, availability, discounting or aggregation. The corruption fuzz found outcome-boundary gaps, now closed with checks validated on 600 engine cases; 4 impossible synthetic fixtures corrected. validation/risk_mutations.py 39/39.
- Block 5: docs/V06_COMPARISON_PROPOSAL.md (design only; decisions V6-D1–D11 for the owner).
- Tests: 322 -> 332.

## Checkpoint: 2026-12-13 (V05-RISK review correction cycle 2: V05-R03b)
- The outcome boundary enforces the existing recovery identities: principal-first loss, per-facility principal and recovery bounds, and absolute-priority / pro-rata allocation recomputed from the recorded EAD, priority and distributable value. Opening exposure metadata must be finite and non-negative, with borrower >= lender.
- Verified exact on 1,153 random engine defaults before enforcement. The fixture builder now uses the principal-first formula.
- Tests: 332 -> 343; validation/risk_mutations.py 44/44.

## Checkpoint: 2026-12-13 (V06-COMPARE complete, ready for review)
- V0.6.0–V0.6.6 implemented in credit_engine/comparison/:
  - admissibility and basis; lender-first paired estimators and migration; path-level and portfolio-Shapley decompositions;
  - paired SE, Newcombe, shared-index bootstrap, Bonferroni, worst-1% tail;
  - attribution (OAT, residual, pairwise, exact Shapley ≤ 6, feasibility table, V6-D10);
  - V06-COMPARISON-1 output; simulate.py compare; examples/compare demo (all six demonstrations hold at 10,000 paths).
- Validation: an independent reference on 250 random pairs and engine pairs; Newcombe published values reproduced; coverage experiments (docs/V06_VALIDATION.md); compare_mutations 21/21.
- Tests: 343 -> 391.

## Checkpoint: 2026-12-13 (V06-COMPARE correction cycle 1 of 3)
- ChatGPT review of 43b62f5: V06-R01 (attribution cache could bypass the execution gate), V06-R02 (attribution not bound to its comparison), V06-R03 (special-case and rare-event disclosure). All three fixed within the approved methodology (no new financial assumption; no schema-upgrade feature).
- R01: every subset passes the gate on its own version; evaluation identity includes the full version fingerprint, economic inputs, paths, versions and acknowledgements; reused evaluations are checked; the full change set must reproduce the alternative's contract id, terms, scope and resolved dependencies.
- R02: `V06-ATTRIBUTION-1` with a basis and fingerprint; `compare_outcomes` refuses unbound, mismatched, swapped, edited or non-reconciling attributions.
- R03: identical (structural zero) / deterministic (known difference) / stochastic coincident states separated across paired means, frequencies, incremental distribution and bootstrap; rare-increase, few-changed-path, single-path and zero-width flags.
- Cycle 2 (V06-R04): typed write-target conflict detection; tests 426 -> 436.
- Tests: 391 -> 426; compare mutation harness extended with 22 planted defects for these findings.


## Checkpoint: 2026-12-13 (V065-TIME proposal, review cycle 1)

- Documentation only (PR #11, dev/v0.65-time-proposal): architecture, reference cases T1–T14 and implementation proposal revised for ChatGPT review comment 7679343102 (six findings; mapping in architecture §15).
- Tests: 436/436 unchanged (no code changed).
- Next: ChatGPT re-review; owner decision on tranche I (architecture §13.1) only. No implementation.

## Checkpoint: 2026-12-13 (V065-TIME tranche I, T0–T2)

- Approved by the owner after PR #11 (2c61c9e); branch dev/v0.65-tranche-1. Decisions TD1–TD7, TD13, TD16, TD17, TD23, TD24, TD33, TD34, TD36, TD38 recorded in DECISIONS.md.
- T0 credit_engine/timing/calendar.py: half-open periods, exact named day counts (ACT/360, ACT/365F, 30E/360 ISDA with explicit termination date, 30/360 Bond Basis), anchor-based schedules with declared stubs, 1/3/6/12-month grids with stubs, fiscal and investment years, adequacy helper.
- T1 contract_time.py, time_grid.py: V065-CONTRACT-3 timing terms bound to the base contract fingerprint (legacy untouched, no migration); V065-TIME-GRID-1 block (separate from assumptions); fail-closed gate; never executable.
- T2 operating.py, history.py, taxes.py: day-weighted allocation, seasonality and explicit monthly forecasts with reconciliation, stubs, history and exact-cover trailing measures, annual F1 taxes with supplied financing deductions, horizon provisions, no shared tax results.
- Tests: 436 -> 521 (436 existing unchanged; +85 in tests/test_timing_*.py, including reference cases T1, T2, T4, T5, T8d, T9, T11, randomized references and 11 planted defects). Python 3.10, 3.12, 3.13 locally.
- Next: tranche I PR and ChatGPT review. Tranches II–III not approved.

## Checkpoint: 2026-12-13 (V065-TIME tranche I, review correction cycle 1)

- ChatGPT FIX_REQUIRED (PR #12 comment 7682800568): TI-R01 identity/immutability, TI-R02 tax validation and horizon provision state, TI-R03 adequacy clocks. Owner approved retaining the separate timing document and time_grid input subject to these binding corrections.
- TI-R01: canonical-text storage for TimeGrid/ContractTiming (fresh copies on read), combined fingerprint bound to the base version and terms, full-content allocation fingerprint (tax rates, stocks, fiscal mapping, conventions), read-only views and verify(), aggregation refuses other grids and requires exact coverage, immutable assessments.
- TI-R02: tax cache removed; strict validation of deductions and settings on every call (including verify_for); provisional horizon NOL fields separate from finalized movements; roll-forward checks.
- TI-R03: reporting release dates, reset observation dates with look-back, cash-sweep timing (deferred, data only), restricted availability refused, resolved PIK schedule requirements.
- Tests: 521 -> 545 (+24 in tests/test_timing_review1.py, 8 planted defects); 436 legacy tests unchanged; 5 existing timing tests updated where behaviour deliberately changed (tax cache removed; quarterly grids with 45-day releases now inadequate - aligned control fixture added).

Commit verified work after each small milestone. Do not save credentials in Git. No external AI calls or paid jobs without explicit approval.

## Checkpoint: 2026-12-13 (V065-TIME tranche I, correction cycle 2 of 3, TI-R02b)

- TI-R02b: `timing.taxes.validate_settings` now enforces the F1 opening-vintage contract (expired, future, out-of-range, duplicate, unsorted, expiry > 100, indefinite shape). No new methodology; legacy files unchanged.
- Tests: 545 -> 551 (+6 in tests/test_timing_review1.py). One earlier test fixture reordered to oldest-first.

## Checkpoint: 2026-12-14 (V065-TIME tranche II, T3 intra-year paths)

- Baseline on merged main 40683ec: 551 tests OK. Branch dev/v0.65-tranche-2, lock taken.
- Decisions TD8–TD12, TD14, TD15, TD18, TD19, TD26–TD29, TD35, TD39 recorded in DECISIONS.md.
- T3: `credit_engine/timing/projection.py` (simplex and bounded-aggregate projections), `subannual_paths.py` (V065-PATHS-1: stream 3, latent AR(1) within year, R-B revenue shares, projected margins and day-weighted rates, verified-in-constructor immutable set, save/load with manifest, diagnostics), `feed.py` (per-path operating and rate feed for the dated engine). METHODOLOGY §17.1.
- Tests: 551 -> 568 (+17 in tests/test_timing_paths.py: brute-force projection references, zero-volatility equality with T2, exact aggregation under extreme volatility, leap years, stubs, non-December fiscal years, zero weights, zero revenue, anchors at bounds, infeasible inputs, refused settings and operating inputs, stream independence, latent vs realized, immutability, save/load tampering, T9 with shocks).
- Next: T4a dated term-loan engine.

## Checkpoint: 2026-12-14 (V065-TIME tranche II, T4a dated term-loan ledger)

- `credit_engine/timing/ledger.py`: DatedContract (fail-closed preparation, explicit execution conventions, schedules) and run_dated (P0-P9 phases, actual-balance accrual, causal resets and floors, amortization, scheduled PIK, taxes with actual deductions via the unchanged T2 function, released snapshots, dated payment/maturity default proxy, operating cash deficits, ordering diagnostics, reconciliations; legacy_annual validation phase map). METHODOLOGY §17.2.
- FYE-1 (open owner decision, documented): taxes stay on the fiscal year's last day; a balance change on that day that the P4 tax could not know is refused.
- Tests: 568 -> 594 (+26 in tests/test_dated_term_loans.py: T1, T2 incl. in-arrears causality, T3, T5 stub interest, taxes with actual deductions and PIK, horizon provision, FYE-1 consistency and refusal, T13 release dates, T14 ordering, input-order invariance, no look-ahead, refusals, legacy equivalence on base/downside/severe, two structures on identical subannual paths).
- Next: T4b revolver, fees, sweeps, maturity, refinancing.

## Checkpoint: 2026-12-14 (V065-TIME tranche II, T4b full debt structures)

- `ledger.py` extended: revolver draws (obligations + accepted minimum-cash policy), repayments at ledger-period ends, commitment fees, sweeps on contract dates (lag >= 1, capped at cash above minimum, never a default), maturity with refinancing on the last released LTM (refused without one), funding methods and shortfall treatments unchanged, replacement facilities with inherited dated terms (accepted convention), lender exit/entry dates and lender cash-flow ledger; legacy_annual map extended to full structures. METHODOLOGY §17.3.
- Tests: 594 -> 607 (+13 in tests/test_dated_full_structures.py: T6 table, T14a draw vs payment, T7a/b/c, T10a/b, sweeps, FYE-1 draw refusal, full-structure legacy equivalence on base/downside/severe and with cash_first + partial_closing).
- Next: demonstration documentation, PR, review request.

## Checkpoint: 2026-12-14 (V065-TIME tranche II, FYE-1 resolved)

- FYE-1 (owner-approved): taxes settle on the first day after the fiscal year under the accepted convention `tax_settlement_timing`; deductions are the actual accruals through the last day; `finalized_tax_liabilities` (due on or after the horizon end), `tax_settlements` and the noncash `horizon_tax_provision` are separate; `FiscalYearEndTimingRefusal` removed. Legacy engine and `legacy_annual` map unchanged.
- Tests: 607 -> 621 (the two refusal tests replaced; +16 in tests/test_dated_fye1.py: convention, settlement date, year-end draws, principal, sweeps, PIK, insufficient cash, stub years, horizon boundaries, no circularity, no look-ahead, no double counting). 436 legacy unchanged.
- Next: demonstration guide and script, then PR review request.

## Checkpoint: 2026-12-14 (V065-TIME tranche II, demonstration deliverable)

- `docs/V065_DATED_ENGINE_GUIDE.md`: economic interpretation, reproducible synthetic example, supported/unsupported terms, assumptions and limitations, how to compare structures on common paths, how to defend the results. `examples/dated_demo.py` (deterministic, ~3 s) prints every number from the engine; output saved in `examples/dated_demo_output.txt`. No dated PD/LGD/EAD/EL is claimed (tranche III).
- Tests: 621 -> 622 (+1 in tests/test_dated_demo.py: reproducible output, exact stress case). 436 legacy unchanged.
- Next: owner review via ChatGPT on PR #13; do not merge; tranche III not started.



## Checkpoint: 2026-12-14 (V065-TIME tranche II, correction cycle 1)

- TII-R01 (immutable feed/result, finite inputs, full fingerprint, `verify()`) and TII-R02 (maturity funding refusal with available revolver, no discretionary paydown after unpaid maturity, no post-default snapshot) resolved; METHODOLOGY 17.4.
- Tests: 622 -> 631 (+9 in tests/test_dated_review_fixes.py). 436 legacy unchanged. Demonstration output unchanged.

## V065-TIME tranche III (In Progress, dev/v0.65-tranche-3)

Owner authorization 2026-12-14; decisions TD20, TD21, TD22, TD25, TD30, TD31, TD32, TD37, TD40 recorded in DECISIONS.md.

### Checkpoint: T5a + T5b dated outcomes, claims, recovery, discounting, lender ledger

- `credit_engine/timing/outcomes.py` (V065-OUTCOMES-1); METHODOLOGY §18.1–18.2.
- Tests: 631 -> 644 (+13 in tests/test_dated_outcomes.py: T3, T8, T8c, T8d, T10a, T10b, settings, date roll, identity). 436 legacy unchanged.
- Next: T6a dated risk aggregation.

### Checkpoint: T6a dated risk aggregation

- `credit_engine/timing/batch.py` (PathBatch, evaluate_contract with deterministic workers, audit_path) and `credit_engine/timing/risk.py` (DatedOutcomeSet, dated_risk); METHODOLOGY §18.3.
- Tests: 644 -> 650 (+6 in tests/test_dated_risk.py: refused-path policy, undetermined recovery, identities on stochastic paths, workers 1/2/4 and audit replay, set identity, deterministic sample). 436 legacy unchanged.
- Next: T6b dated comparison and attribution.

### Checkpoint: T6b dated comparison and attribution

- `credit_engine/timing/compare.py`: compare_dated (TD25 basis, V0.6 estimators on adapters, timing migration), attribute_dated (exact Shapley / partial with infeasible subsets), resolution_reconciliation; METHODOLOGY §18.4.
- Tests: 650 -> 657 (+7 in tests/test_dated_compare.py: T12, paired identities, identical comparison, path-set/recovery/cross-resolution refusals, exact Shapley reproducing the alternative, infeasible subset, resolution report). 436 legacy unchanged.
- The complete dated workflow (paths -> ledger -> outcomes -> risk -> comparison -> attribution) is demonstrable from here.
- Next: T7a performance architecture (batch/caching/workers exist; add cache-invalidation tests, timing measurements), T7b validation and benchmarks, T7c demo.

### Checkpoint: T7a performance architecture

- Batch/caching/audit/workers (batch.py) plus identity-preserving speed-ups (ledger hashing fast paths, LTM inputs per run, single allocation verify per run, memoized calendar weights); METHODOLOGY §18.5. Measured on 50 paths, 7-year horizon, 3 facilities: execution about 13 ms/path (quarterly ledger) and 20 ms/path (monthly) on one process, feeds about 5-7 ms/path.
- Tests: 657 -> 665 (+8 in tests/test_dated_batch.py). 436 legacy unchanged.
- Next: T7b validation (legacy equivalence through outcomes and risk, randomized invariants, planted defects) and benchmarks.

### Checkpoint: T7b financial validation (tests)

- tests/test_dated_validation.py (+9): legacy annual-equivalent validation through outcomes and recoveries (deterministic downside/severe, facility EAD, recovery, claim, principal and lender losses to 1e-9) and through stochastic risk (base and downside anchors, 30 paths each: default years, EAD, losses, EL); seeded randomized structures (8 cases x 12 paths: spreads, amortization, equal/unequal recovery ranks, revolver size, lender participation, history present/absent, delays 0-18 months, discounting on/off) with all invariants re-verified; planted defects (double-counted PIK, principal-only EAD, future/post-default snapshot, pro rata across ranks, 30/360 discounting, silently dropped path, simple-mean LGD) each caught.
- Tests: 665 -> 674. 436 legacy unchanged.
- Next: benchmarks (benchmarks/dated_bench.py, docs/V065_BENCHMARKS.md), then T7c.

### Checkpoint: T7b benchmarks and T7c demonstration (tranche III complete for review)

- benchmarks/dated_bench.py and benchmarks/results/*.json; docs/V065_BENCHMARKS.md (measured 100/1,000/10,000 paths; quarterly 10k single process 182.8 s vs ≈60 s target - not met; monthly 10k 2 workers 108.5 s, single process estimated ≈210 s vs ≈180 s; six-group Shapley 51.9 s at 100 paths, 10k estimated ≈112 min vs ≈100 min; outstanding measurements listed).
- docs/V065_VALIDATION.md (actual testing record); examples/dated_risk_demo.py with saved text and JSON output; docs/V065_DATED_RISK_GUIDE.md (analyst guide, owner walkthrough, reference cases, Q&A); README pointers.
- Tests: 675 (436 legacy unchanged).
- Open owner items: accept or reject the benchmark shortfall; whether revolver funding of maturity principal should ever be approved (the 7-year shipped-structure refusals).


### Checkpoint: tranche III correction cycle 1 (TIII-R01, R02, R03)

- R01 immutable, self-verifying outcome populations bound to the verified path batch; read-only PathBatch with feed-identity check; lock around the process-global worker state. R02 unconditional recovery-settings validation (stale or forged fingerprints refused, non-finite outcomes refused) and no public tax allocation bypass. R03 V0.6 attribution eligibility reused (grouping, write-target overlaps, budget), no 2^K enumeration above the limit, strict alternative identity, full basis in outputs and refusals, comparison label/collection/population checks, reconciliation labelled unverified.
- Tests: 675 -> 700 (+25 in tests/test_dated_tiii_fixes.py); 436 legacy unchanged; no existing test modified. Demo numbers unchanged (title clarified as borrower EL; JSON gains the attribution basis).
- Owner-approved temporary exception recorded (DECISIONS.md): documented performance shortfalls accepted; optimization deferred until after the Wednesday deliverable.

### Checkpoint: correction cycle 2 (TIII-R01b)

- Exact per-path feed identity in cached and uncached execution, cold-cache entries rejected, public DatedOutcomeSet(batch=) derives expected identities; uncached memory mode and worker determinism preserved. Tests 700 -> 703 (+3, tests/test_dated_tiii_fixes.py); no existing test modified.

## ANALYST-WORKSPACE-V0.1 (In Progress, dev/analyst-workspace-v0.1)

### Checkpoint: D1–D3 manual underwriting workspace

- Service boundary `workspace/` (System B) calling the accepted backend; Streamlit UI in `workspace/ui/`, entry `streamlit_app.py`.
- Shared forecast validated by the backend validator; operating projection read from `build_scenario`; blank deals start empty (missing is never zero or example data).
- Deal A = contract v1 (financing_to_contract); Deal B = child version via typed change requests grouped by provision (attribution groups); funded changes raise backend dependencies that need an explicit analyst resolution; structure-level changes use replace_structure (attribution unavailable, explained).
- One verified annual + subannual path context per economic key; financing edits never regenerate paths; economic edits invalidate paths and results; stale results are labelled.
- Live results: summary (borrower and lender levels, populations, units), EL reconciliation, default timing, payment vs maturity, paired migration, incremental loss distribution, facility table, intervals; refused paths suppress population PD/EL; undetermined recoveries keep default information.
- Tests: 703 -> 730.

### Checkpoint: D4–D5 documents, extraction, confirmation and mapping

- Readers with exact source locations (PDF/DOCX/XLSX/pasted text; no OCR, disclosed); strict schema with 8 field states and source verification; offline deterministic parser (not AI); provider interface with explicit-authorization live adapter and labelled mock; analyst confirm/correct/supply/flag; deterministic mapping of confirmed provisions only; unsupported provisions acknowledged and labelled; borrower/closing-date compatibility checks.
- Synthetic deal sheets A (PDF, text) and B (DOCX, XLSX) differ in revolver commitment and renewal commitment, first-lien amortization, second-lien spread and covenant level; B states an ambiguous commitment fee range.
- Tests: 730 -> 751.

### Checkpoint: D6–D7 audit, export, documentation (Ready for Review)

- Path audit facility balances (running sums of dated balance events, shown only when they reconcile to the ledger debt at every date); export bundle restores inputs and reproduces identical outcome-set fingerprints; docs/WORKSPACE_GUIDE.md with owner walkthrough and testing record; examples/workspace_demo.py; README, DECISIONS (D-WS1–D-WS4), METHODOLOGY §19, queue.
- Tests: 751 -> 752. Live AI extraction not tested against a real provider (mock only).

### Correction cycle 1 (WS-R01, WS-R02, WS-R03) and no-code usability

- WS-R01: result identity binds document hashes, reviewed provisions, mapping, overrides, forecast confirmation, timing acceptance; replacing or withdrawing anything marks results stale with the reason; stale runs are not exportable; immutable run snapshot.
- WS-R02: coverage envelope (executed financing provisions only) in header, comparison, attribution, audit and every export; omitted provisions portable by hash; privacy-safe redacted exports with identity-preserving atomic restore; CSV formula-injection protection.
- WS-R03: provision reconciliation (duplicates, supersession, conflicts), strict normalized-value validation, borrower/closing-date compatibility, maturity conflict refusal, explicit acceptance of derived timing terms, stricter live-provider response checks.
- Usability: Home page, guided sections with completion marks, upload/extract/confirm checkboxes, spreadsheet-style facility tables in bps and %, add/remove/duplicate/reset facility, Copy A to B, presets and sliders, Run Analysis, Calculate Attribution, Inspect Path, Download Report, Save Analysis, Open Saved Analysis; technical detail only under Advanced expanders.
- Tests: 752 -> 798 (703 backend unchanged; tests/test_workspace_review1.py, tests/test_workspace_ui.py). Headless AppTest and a launch health check; no visual or browser testing; live AI extraction not tested.

### Correction cycle 2 (WS-R02b)

- Coverage: in document mode each side's omitted provisions come from its applied document mapping (authoritative; Copy A to B keeps B's own, copied terms appear as labelled overrides); all distinct source clauses are kept and compared as multisets; coverage envelope reports `document_overrides`. A structured import from a document analysis requires an explicit transition (`import_structured`/`detach_documents`: documents, mappings and approvals discarded). Restore verifies the applied mapping against its document and reviewed provisions.
- Privacy: unrecognized source lines, live rejection reasons and live ambiguity notes are redacted in default exports (location, length, SHA-256 and numeric-line flag kept; same identity and coverage after restore); excerpts remain opt-in.
- Live consent: the consent box is keyed to the exact document SHA-256, provider and model, is voided when the file or model changes and consumed by the extraction; no paid calls.
- Tests: 798 -> 818 (`tests/test_workspace_review2.py`, `tests/test_workspace_ui.py`).

### Workspace UI refinement (follow-up to merged PR #15; branch dev/workspace-ui-refinement)

- Dark institutional theme (purple/blue accents) via `.streamlit/config.toml` and `workspace/ui/theme.py`; top step indicator (Inputs / Run / Outputs); Back/Next footer on every section; redesigned Home (hero, four action cards, single progress bar, Continue button; per-step progress list removed as duplicate navigation).
- Run page: readiness banner, progress bar, success/failure banner, compact post-run summary with buttons to Risk Comparison, Attribution, Path Audit and Download Report; stale results hide the summary and the download. Partial-coverage statement kept in the summary.
- No backend, methodology, validation or disclosure change. Tests: 818 -> 834 (`tests/test_workspace_ui_v2.py`). Layout was also viewed in a headless Chromium screenshot (Home, run page, results); no cross-browser or mobile testing.

### UI-R01 (PR #16 review)

- Run summary now distinguishes a failed attempt, a completed evaluation with INCOMPLETE risk results (refused paths with counts and reasons, undetermined recovery, refused paired comparison, partial scope and acknowledged dependency limitations; unavailable metrics say 'Not available' with the backend reason) and a complete-population result. Borrower-claim expected loss is labelled as such.
- A failed rerun shows the failure and labels any retained earlier run; the error is bound to the input identity, stored on the session (cleared by success, reset, restore) and HTML-escaped. `report.completeness` (labelling only) also labels exports (`result_completeness` in the envelope; button reads 'Download Report (incomplete results)').
- Tests: 834 -> 842. Startup performance of progress.workflow remains a deferred, separate item.

### UI-R01b (PR #16 review)

- The headline key difference is suppressed whenever the backend refused the paired comparison ("not available"); standalone metrics, diagnostic navigation and the labelled export stay. A valid backend-supplied difference is still shown when recovery alone is unavailable. Tests: 842 -> 843.

## V0.7 covenant architecture proposal (docs only; in review)

- [x] Verify repository state, lock and canonical branch dev/v0.7-covenant-architecture
- [x] docs/V07_FINANCIAL_REFERENCE_CASES.md (C1–C14) and independent arithmetic test tests/test_v07_reference_cases.py (11 tests)
- [x] docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md with consolidated owner decisions CD1–CD22 (proposed, not approved)
- [x] docs/V07_IMPLEMENTATION_PROPOSAL.md (tranches CV0–CV11)
- [x] Queue, decisions and handoff updated
- [x] Revision 1 for review CV-R01 to CV-R04: domain rules and headroom, exact snapshot binding, lifecycle/episodes/clocks/notices/rights, population classes and bounds, integrity fingerprint, observational-core PR (CV0–CV4) with checkpoints, cure records vs exercise split, guard fixtures G1–G18 (arithmetic tests 11 -> 20)
- [ ] Independent re-review and owner decisions; no implementation until explicitly authorized

## V0.7 observational core (CV0–CV4; owner-authorized 2026-12-14)

- [x] Clarifications documented before code (docs/V07_OBSERVATIONAL_CORE_SPEC.md)
- [x] CV0 covenant package schema, definition profiles, refusal gate
- [x] CV1 derived immutable measurement snapshots, exact-date binding
- [x] CV2 metric evaluators, domain classes, headroom, required cure records
- [x] CV3 calendar, lifecycle, episodes, notice/grace/cure clocks, rights and cure-right records
- [x] CV4 observational integration, integrity records, replay, worker determinism, identity tests
- [x] CV4 delivery discrepancy resolved (files recovered and pushed at 9249fd6; remote tree and exact-head CI verified)
- [x] Self-review and validation: defects D1–D5 fixed with regressions; adversarial, lifecycle and multi-structure identity tests
- [x] Seeded stress campaign (100 configurations × 100 paths, 0 problems) and validation report
- [x] Underwriting demonstration and analyst guide
- [x] Next-tranche proposal for CV5, CV7, CV8 (docs only)
- [x] Independent review of PR #18 (CORE-R01..R03 corrected); merged by the owner (main 2a7c56a)

## V0.7 covenant risk: CV5 + CV7 + CV8 (owner-authorized 2026-12-15; dev/v0.7-covenant-risk, one PR)

- [x] Clarifications documented before code (docs/V07_COVENANT_RISK_SPEC.md); CD7–CD9, CD14, CD16, CD23–CD31 recorded as approved (DECISIONS.md)
- [x] N1 revolver measurement V07-MEASUREMENT-3, covenant_package_v2 and explicit v1→v2 migration (16caf85; CI 971)
- [x] N2 CV5 springing activation and minimum liquidity; inactive never compliant; cure by deactivation only if stated (8bf275d; CI 989)
- [x] N3 aggregate report V07-COVENANT-RISK-1 and estimands with independent reference calculation (ca0c77b; CI 998)
- [x] N4 timing, headroom, cure/rights and joint tables (83f2ffe; CI 1007)
- [x] N5 immutable reports, JSON/CSV exports, re-derivation verification (61ae699; CI 1013)
- [x] N6 verified paired B − A comparisons and migration tables (143cf03; CI 1022)
- [x] N7 exact Shapley attribution of covenant outputs, V0.6 safeguards (093676b)
- [x] Focused seeded validation campaign (validation/covenant_risk_campaign.py; docs/V07_COVENANT_RISK_VALIDATION.md)
- [x] Demonstration (examples/covenant_risk_demo.py and output) and analyst guide (docs/V07_COVENANT_RISK_GUIDE.md)
- [x] CV11 workspace integration proposal (docs only; docs/V07_WORKSPACE_INTEGRATION_PROPOSAL.md)
- [x] Independent-review corrections RISK-R01..R04 (trust boundary, population and rights, timing/numerics, attribution identity); 1,074 tests (1,031 + 43 regression tests); no new financial methodology
- [x] Residual corrections RISK-R02b/R03b/R04b (coverage vs outcome completeness, unknown-EoD precedence, PD/conditional-EAD definedness, Shapley overflow, estimator configuration); 18 regression tests; no new financial methodology
- [ ] Independent re-review of the corrected PR; owner decision on merge and on CV11

## V0.7 CV11 integrated covenant workspace (owner-authorized 2026-12-15; dev/v0.7-covenant-workspace, one PR)

- [x] W1 covenant inputs and structured mapping (new "4. Covenants" step; workspace/covenants.py, workspace/ui/covenants_page.py; 38 new tests; 1,130 pass)
- [x] W2 verified orchestration, identity-bound caches, invalidation, measured benchmarks (workspace/cov_engine.py; docs/benchmarks/covenant_workspace_*.json)
- [x] W3 covenant risk results dashboard (workspace/cov_views.py, workspace/ui/cov_results_page.py) and the springing NOT_TESTABLE activation-completeness fix
- [x] W4 eligible A/B comparison and actual-endpoint attribution (workspace/cov_compare.py, workspace/ui/cov_compare_page.py)
- [x] W5 integrated path inspection (workspace/cov_path.py, ui/cov_path_page.py; covenant path classes on the Path audit page, covenant context, liquidity components, chronological timeline, A vs B path rows)
- [x] W6 source-confirmed covenant mapping, verified covenant exports, saved-analysis extension (workspace/cov_doc.py, workspace/cov_export.py, UI panels)
- [x] W7 Load Example wiring, demonstration script and output, guide / validation / performance docs, real-interface smoke test, integrated validation tests, decisions and queue
- [x] Targeted corrections WS-CV-R01..R04 (independent review of 36cc1ed): R01 approval-bound result currentness (cov_engine.approval_state / covenant_key; numerical caches unchanged); R02 verified immutable export snapshots and attribution bound to run, groups, rationales, budget and content; R03 accurate execution coverage, clause-identity provenance, explicit unit review, duplicate / contradictory adoption refused; R04 observation eviction with the measurement context, actual retained-population disclosure, atomic validated restore, reproduction over saved and current packages. 62 new tests (R01 12, R02 14, R03 17, R04 15, widget 4); real-browser verification of the ten-step flow (docs/V07_COVENANT_WORKSPACE_VALIDATION.md); retention benchmark (docs/V07_COVENANT_WORKSPACE_PERFORMANCE.md)
- [ ] Independent re-review of the corrected PR #20; owner decision on merge

## AASC Tranche I (Ready for Review, dev/aasc-tranche-1)

- [x] Preflight: PR #20 reviewed and merged by the owner; main e300137; no open PRs; no lock.
- [x] AASC-01 forecast schema, driver registry, immutable versions, value-bound approvals, package persistence (credit_engine/aasc).
- [x] AASC-02 CSV / Excel template and explicit workbook-cell mapping with safe parsing and cached-value labelling.
- [x] AASC-03 forecast editor page (Driver | Period | Bear | Base | Bull | Units | Source | Approval), versions, diff, merge / replace import.
- [x] AASC-04a probability anchors and piecewise-normal preview (illustrative, approval-gated, no production effect).
- [x] Tests: tests/test_aasc_*.py, tests/test_workspace_aasc_*.py; browser check examples/aasc_workspace_browser_check.py (docs/screenshots/aasc).
- [x] Docs: docs/AASC_TRANCHE_I.md, METHODOLOGY §23, DECISIONS.md, DEVELOPMENT_QUEUE.md, HANDOFF.md.
- [x] PR #21 independent review (CHANGES_REQUESTED on bfaa22c): AASC-I-R01..R05 corrected with reproduction tests (tests/test_aasc_review_r1.py, tests/test_workspace_aasc_review_r1.py) and browser re-validation.
- [x] PR #21 re-review (CHANGES_REQUESTED on 0173220): AASC-I-R06..R08 corrected with reproduction tests (tests/test_aasc_review_r2.py, tests/test_workspace_aasc_review_r2.py) and browser checks.
- [ ] Independent re-review; owner decides on merge. Tranches II–VI are NOT started.

## AASC Tranche II (Complete: PR #22 merged, main 3b0937a)

- [x] Preflight: PR #21 cleared READY_FOR_OWNER_REVIEW at e074070 and merged by the owner (main 3023a84); no open PRs or locks.
- [x] Methodology registry and kernels (credit_engine/aasc/kernels.py, methods.py): piecewise normal, Student-t, bounded log / logit, deterministic.
- [x] Extreme-tail measures, economic support review, calibration sensitivity comparisons.
- [x] Approval and provenance: specifications in the anchor ledger (format 3), calibration fingerprints, explicit Tranche I upgrade.
- [x] Calibration workspace: method, tail, support, stress and threshold controls; segmented charts; comparisons.
- [x] Tests against independent references (tests/test_aasc_t2_*.py, tests/test_workspace_aasc_t2.py); browser check examples/aasc_t2_browser_check.py.
- [x] Docs: docs/AASC_TRANCHE_II.md, METHODOLOGY section 24, DECISIONS, DEVELOPMENT_QUEUE, HANDOFF.
- [x] PR #22 independent review (CHANGES_REQUESTED on 2c4d11c): AASC-II-R01..R05 corrected with reproduction tests (tests/test_aasc_t2_review_r1.py, tests/test_workspace_aasc_t2_review_r1.py), predecessor-produced Tranche I fixtures and browser checks.
- [x] PR #22 independent re-review (a19575c; R01, R03, R04 closed): AASC-II-R06 finite-moment gate, overflow-safe moments, finite-grid and per-draw documentation; AASC-II-R07 analytic bounded mode and separated quadrature error disclosure. Reproduction tests tests/test_aasc_t2_review_r2.py (14), tests/test_workspace_aasc_t2_review_r2.py (3); DECISIONS AASC-T2-D18..D20.
- [ ] Independent re-review; owner decides on merge. Tranche III NOT started.

## AASC Tranche III (Complete: PR #23 merged, main 6d45156; cleared READY_FOR_OWNER_REVIEW at 8d6ca4c)

- [x] Preflight: PR #22 cleared READY_FOR_OWNER_REVIEW at 95ac477 and merged by the owner (main 3b0937a, identical tree); no lock or conflicting branch.
- [x] Engine: credit_engine/aasc/dependence.py (driver roles and compatibility, matrix validation, pivoted Cholesky, Jacobi eigenvalues, seeded latent normals, latent-to-value map, robust aggregation, references, residual calculator) and credit_engine/aasc/joint.py (marginal gate, specification, DependenceLedger, sampler with per-draw validation, diagnostics, joint events, CRN comparisons).
- [x] Workspace package format 4 (dependence history, run records); formats 3 and 2 upgraded explicitly (format-3 fixture from main 3b0937a).
- [x] Dashboard: Joint dependence preview tab (selection and exclusions, pair editor, heatmap, persistence, review, approval, runs, diagnostics, events, paths, limitations).
- [x] Tests: tests/test_aasc_t3_dependence.py (20), tests/test_aasc_t3_joint.py (27), tests/test_workspace_aasc_t3.py (9); benchmark examples/aasc_t3_benchmark.py; browser check examples/aasc_t3_browser_check.py.
- [x] Docs: docs/AASC_TRANCHE_III.md, METHODOLOGY section 25, DECISIONS AASC-T3-D1..D8, DEVELOPMENT_QUEUE, HANDOFF.
- [x] PR #23 independent review (CHANGES_REQUESTED on 21b0743): AASC-III-R01..R05 corrected with reproduction tests written first (tests/test_aasc_t3_review_r1.py, tests/test_workspace_aasc_t3_review_r1.py); DECISIONS AASC-T3-D9..D13.
- [x] PR #23 independent re-review (CHANGES_REQUESTED on c1b8e07; R02-R04 accepted): AASC-III-R06 run integrity contract and R07 ledger high-water marks corrected with reproduction tests (tests/test_aasc_t3_review_r2.py); DECISIONS AASC-T3-D14..D16.
- [x] Independent re-review cleared READY_FOR_OWNER_REVIEW at 8d6ca4c; merged by the owner (main 6d45156).

## AASC Tranche IV (Complete: PR #24 merged, main db7f92f; cleared READY_FOR_OWNER_REVIEW at f4c7383): contractual credit engine integration (AASC-08)

- [x] Preflight: PR #23 merged by the owner at cleared head 8d6ca4c (main 6d45156, identical tree); no lock, no open PR, no Tranche IV branch; handoff, queue, methodology, decisions and review comments read.
- [x] Capability inventory and integration boundaries (docs/AASC_TRANCHE_IV.md section 2).
- [x] Baseline binding and immutable evaluation manifest (strict same-snapshot policy, complete baseline, contract gate).
- [x] Versioned identity mapping AASC-MAP-1; extension drivers excluded; derived outputs refused.
- [x] Deterministic reconciliation, input echo, engine reconciliation and same-path parity gates.
- [x] Credit outputs through the unchanged V0.5 functions (unconditional / conditional, uncertainty, liquidity, trajectories).
- [x] Lender cash-flow ledger (three perspectives, identities), explicit terminal treatment, IRR with exact root classification, NPV, hurdle, IRR of mean flows.
- [x] Same-path term-sheet comparison and financing-structure Shapley attribution (operating / dependence attribution deferred to Tranche V).
- [x] Immutable evaluation records, export / historical restore with semantic re-checks, reproduce, trace.
- [x] Workspace tab "Contractual evaluation (opt-in)" (nine-step minimal workflow).
- [x] Tests: tests/test_aasc_t4_credit.py, tests/test_aasc_t4_returns.py, tests/test_aasc_t4_compare.py, tests/test_workspace_aasc_t4.py; browser check examples/aasc_t4_browser_check.py (docs/screenshots/aasc_t4); benchmark examples/aasc_t4_benchmark.py.
- [x] Docs: docs/AASC_TRANCHE_IV.md, METHODOLOGY section 26, DECISIONS AASC-T4-D1..D12, DEVELOPMENT_QUEUE, HANDOFF.
- [x] Independent review (comment 7938727766, CHANGES_REQUESTED on d1381ae): AASC-IV-R01..R06 corrected with reproduction tests first (docs/AASC_TRANCHE_IV.md section 19; DECISIONS AASC-T4-D13..D18).
- [x] Independent re-review (comment 7954325484, CHANGES_REQUESTED on 2ca713e): AASC-IV-R07..R10 corrected with reproduction tests first (docs/AASC_TRANCHE_IV.md section 20; DECISIONS AASC-T4-D19..D22); CI timeout margin documented (docs/CI_TIMEOUT_NOTE.md, owner decision).
- [x] Targeted independent re-review: cleared READY_FOR_OWNER_REVIEW (comment 7958291785); merged by the owner (PR #24, main db7f92f). CI timeouts raised 15 -> 25 min in the separate infrastructure PR #25 (cleared at 93b73dc, comment 7960624826; merged, main 7049814).

## AASC Tranche V-A (merged, PR #26, main e7ff2b2): integrated analytics, underwriting dashboard and explainability

- [x] Preflight: PR #25 cleared READY_FOR_OWNER_REVIEW at exact head 93b73dc (comment 7960624826) and merged by the owner (main 7049814); main contains Tranches I–IV and the CI update; no lock, no open PR, no Tranche V branch; methodology, queue, handoff and review findings read; lock acquired (2923e59).
- [x] Tests written first and shown failing before implementation (docs/screenshots/aasc_t5a/tests_before_implementation.txt): tests/test_aasc_t5a_analytics.py, tests/test_workspace_aasc_t5a.py.
- [x] Path inspection with full canonical replay (analytics.inspect_path).
- [x] Credit and return chart data with populations, CONDITIONAL labels, Wilson intervals, status counts and unavailable reasons; hurdle curve (analytics).
- [x] Editable term sheets through canonical change requests and same-path comparison (terms.py).
- [x] Financing-only Shapley waterfall with reconciliation (analytics.waterfall; levels added to attribute_structures output).
- [x] Workspace package format 5 with saved contractual evaluations (replay restore, historical only, migration from formats 2–4, newer refused).
- [x] Population-level legacy V0.4 comparison (legacy.py).
- [x] Underwriting dashboard tab (workspace/ui/aasc_dashboard_page.py) with text alternatives for every chart.
- [x] Expanded Shapley methodology proposal (docs/AASC_TRANCHE_VA_SHAPLEY_PROPOSAL.md; not implemented).
- [x] Stale wording from the PR #25 review corrected (docs/CI_TIMEOUT_NOTE.md title / status / observation heading; HANDOFF Last merged line).
- [x] Browser and accessibility check examples/aasc_t5a_browser_check.py (docs/screenshots/aasc_t5a); benchmark examples/aasc_t5a_benchmark.py.
- [x] Docs: docs/AASC_TRANCHE_VA.md, METHODOLOGY section 27, DECISIONS AASC-T5A-D1..D10, DEVELOPMENT_QUEUE, HANDOFF.
- [x] Independent review (PR #26, comment 7967994722, CHANGES_REQUESTED on 4812c9e): findings AASC-VA-R01..R05.

### AASC Tranche V-A review corrections (owner-authorized 2026-12-22)
- [x] Preflight: reviewed head 4812c9e, PR #26 open and unmerged, main 7049814, no lock; lock acquired (d7c9377).
- [x] Reproduction tests first (tests/test_aasc_t5a_review_r1.py, tests/test_workspace_aasc_t5a_review_r1.py); failures on the reviewed code recorded (docs/screenshots/aasc_t5a_r1/reproduction_before_corrections.txt).
- [x] R01 attribution / comparison / cache binding to the selected evaluation with own status.
- [x] R02 package membership against the recorded run, approvals, snapshot binding and regenerated paths.
- [x] R03 package size bounded by the 20 MiB upload limit (save, restore, download; no truncation).
- [x] R04 legacy comparison bound to the actual path set, contract scope and controls; stale and failed requests labelled.
- [x] R05 canonical populations, NPV hurdle counts without defined IRRs, unavailable reasons, loss distribution over all paths, zero-default notes.
- [x] Proposal: persistence domain corrected to [0, 1); reviewer's V-B notes recorded (not implemented).
- [x] Full regression, real-browser review check (examples/aasc_t5a_review_browser_check.py), resource benchmark (examples/aasc_t5a_review_benchmark.py), docs.
- [x] Independent re-review: cleared READY_FOR_OWNER_REVIEW at 30bfd00 (comment 7996745711, two non-blocking presentation notes); merged by the owner (PR #26, main e7ff2b2).

## AASC Tranche V-B (Complete: PR #27 merged, main e3f0d95; cleared READY_FOR_OWNER_REVIEW at 30381d1): comprehensive operating, dependence and financing attribution

- [x] Preflight: PR #26 cleared at 30bfd00 (comment 7996745711) and merged by the owner (main e7ff2b2, tree identical); main contains Tranches I–IV, the CI update and V-A; no lock, no open PR, no V-B branch; proposal (incl. section 10), methodology and review findings read; lock acquired (f76484f).
- [x] Methodology and validation plan written before any code (docs/AASC_TRANCHE_VB.md, b95084d); no material conflict found.
- [x] Tests written first and shown failing (docs/screenshots/aasc_t5b/tests_before_implementation.txt): tests/test_aasc_t5b_attribution.py, tests/test_workspace_aasc_t5b.py.
- [x] Comprehensive exact Shapley route (credit_engine/aasc/contractual/comprehensive.py): counterfactual specification, Procrustes-aligned factor, shared-innovation generation, coalition evaluation with full parity, budget, infeasibility, uncertainty, binding, status, CRN study.
- [x] Dashboard section 9 (opt-in) with status, players, coalition feasibility, waterfalls, uncertainty, one-at-a-time / interactions, reconciliation, IRR shown not attributed, JSON download.
- [x] V-A presentation corrections (comment 7996745711): HISTORICAL comparison after edit changes; package-size display keyed on workspace identity and content.
- [x] Docs: docs/AASC_TRANCHE_VB.md, METHODOLOGY section 28, DECISIONS AASC-T5B-D1..D22, DEVELOPMENT_QUEUE, HANDOFF, README.
- [x] Full regression (1847 tests OK), Python 3.10 compile, real-browser check (examples/aasc_t5b_browser_check.py), benchmark with empirical CRN study (examples/aasc_t5b_benchmark.py); evidence in docs/AASC_TRANCHE_VB.md section 10 and docs/screenshots/aasc_t5b.
- [x] Exact-head CI on fea520c: all five jobs passed.
- [x] Independent review: CHANGES_REQUESTED at fea520c (comment 8017470168, AASC-VB-R01..R05).

### V-B review corrections (owner-authorized 2026-12-24)

- [x] Preflight: PR #27 open and unmerged at fea520c; main unchanged (e7ff2b2) with Tranches I-IV and V-A; no lock; lock acquired (a19d253).
- [x] Reproduction tests first (tests/test_aasc_t5b_review.py, tests/test_workspace_aasc_t5b_review.py); every defect test fails at fea520c (docs/screenshots/aasc_t5b_review/tests_before_corrections.txt).
- [x] R01 scale-safe numerics and aggregate reconciliation; R02 private copies, authority guards, artifact integrity; R03 typed input validation and normalised settings; R04 five-field financing scope; R05 historical display and partial export.
- [x] Docs: docs/AASC_TRANCHE_VB.md section 11, METHODOLOGY section 28, DECISIONS AASC-T5B-D12..D17, HANDOFF, DEVELOPMENT_QUEUE.
- [x] Full regression (1888 tests OK; V-B files re-run after the last changes, also on Python 3.10), real Chrome validation (malformed inputs, extreme inputs, historical transitions), representative and maximum-budget benchmarks with the reviewed head in the same session (docs/AASC_TRANCHE_VB.md section 11).
- [x] Exact-head CI on 977c988: all five jobs passed.
- [x] Independent re-review: CHANGES_REQUESTED at 977c988 (comment 8048956974, AASC-VB-R06..R08).

### V-B second review corrections (owner-authorized 2026-12-24)

- [x] Preflight: PR #27 open and unmerged at 977c988; main unchanged (e7ff2b2); no lock; lock acquired (b68152b).
- [x] Reproduction tests first (tests/test_aasc_t5b_review2.py, tests/test_workspace_aasc_t5b_review2.py); every defect test fails at 977c988 (docs/screenshots/aasc_t5b_review2/tests_before_corrections.txt).
- [x] R06 binary-exact scaling, published-number reconciliation, exact-sum mean differences, corrected variance, dashboard criterion; R07 complete reference, full group identity and scope in status, ledger-object and history binding; R08 typed boundaries.
- [x] Docs: docs/AASC_TRANCHE_VB.md section 12, METHODOLOGY section 28, DECISIONS AASC-T5B-D18..D22, HANDOFF, DEVELOPMENT_QUEUE.
- [x] Full regression (1922 tests OK; new files re-run after the last test changes, also on Python 3.10), real Chrome (oversized-integer matrix, published-number reconciliation, financing status, extreme discount), benchmarks with the reviewed head in the same session (docs/AASC_TRANCHE_VB.md section 12).
- [x] Exact-head CI on 30381d1: all five jobs passed.
- [x] Independent re-review: READY_FOR_OWNER_REVIEW at 30381d1 (comment 8095656461). Merged by the owner 2026-12-28 UTC (main e3f0d95).

## AASC Phase II (proposal only, Ready for Re-review, PR #28): real-transaction underwriting architecture

- [x] Preflight: PR #27 merged by the owner (main e3f0d95, tree identical to 30381d1); Tranches I to V-B present; no lock; no open PR; lock acquired (76d7cc0).
- [x] Capability audit by execution: docs/aasc_phase2/evidence (40 probe calls, scaling measurements, hand reference cases); dated-risk and covenant demonstrations run.
- [x] Nine documents and an executive summary (docs/aasc_phase2).
- [x] Decisions AASC-P2-P1..P12 recorded as PROPOSED; deferred issues D-1 to D-9 recorded (09_ROADMAP.md section 9.4).
- [x] No change to application code, tests, examples or CI against main.
- [x] Exact-head CI on 97d3f16: all five jobs passed (slowest 22.8 minutes).
- [x] Independent review: CHANGES_REQUESTED at 97d3f16 (comment 8160910176, P2-R01..P2-R05).

### Phase II review corrections and readiness (owner-authorized 2026-12-28; documentation only)

- [x] Preflight: PR #28 open and unmerged at 97d3f16; main unchanged (e3f0d95); no lock on any live branch; lock acquired (6cfd700).
- [x] P2-R01 workflow and authority; P2-R02 paid and due identities; P2-R03 no waivers, withheld results; P2-R04 anchors, 141-field inventory, refusals; P2-R05 exact anniversaries, horizon, data boundary.
- [x] 15 hand-worked cases, 15 refusal and 20 discrepancy fixtures, 22 workflow cases, 7 future-feature fixtures; checked by script against the unchanged engine.
- [x] Specifications for P2-0 and P2-1; lender economics; decision support; model risk; Clearwater workstreams.
- [x] Decisions AASC-P2-P1..P14 reviewed or added, all PROPOSED.
- [x] No change to application code, existing tests, examples or CI against main.
- [ ] Exact-head CI on the final head.
- [ ] Independent re-review; owner decisions. No implementation tranche started.

### UI-PRO professional presentation (owner request 2026-12-30; branch dev/ui-professional)
- [x] One presentation layer (`workspace/ui/kit.py`) for wording, number formats, notes and charts.
- [x] Title case labels, two-decimal numbers, collapsed notes, headline figures, a one-row step bar and a new header.
- [x] Display only: no formula, stored value, identity or widget key changed. Tests: tests/test_workspace_kit.py and updated label assertions.

### FEE-1 / FEE-2 OID, upfront fees and lender IRR (owner request 2026-12-30; branch dev/oid-upfront-fees)
- [x] OID and upfront fees in the annual and dated engines, contracts, change requests, attribution and deal forms.
- [x] Lender IRR, NPV and multiples include them (AASC-LENDER-3); Deal A and Deal B now show a lender IRR.
- [x] Deal sheets: "Original issue discount", "OID", "Issue price", "Upfront fee" and "Closing fee" lines are read, cited and confirmed.
- [x] Hand checks and identity tests: tests/test_closing_fees.py. METHODOLOGY section 29.

### RMD-1 default remedies (owner request 2026-12-30; branch dev/default-remedies)
- [x] Grace, PIK toggle, principal deferral, sponsor equity cure and maturity extension, tested before a default in both engines.
- [x] Contract terms, typed changes and one attribution group per remedy.
- [x] Deal-sheet reader for remedy terms with citations and analyst confirmation; editor in step 3; results in step 6.
- [x] Hand checks and identity tests: tests/test_default_remedies.py. METHODOLOGY section 30.
- [ ] Later, not authorized: covenant-triggered remedies, waivers and amendments (V0.8), a sponsor or lender decision model.
