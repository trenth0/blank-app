# Financial methodology decisions

Source: docs/METHODOLOGY.md section 11 and TASKS.md on merged V0.3. The owner retains final authority. Recommendations below are proposals, not approved model changes. Existing implemented D1, D6, D7, D8, Q1, Q2, Q3, Q5 and Q6 are preserved.

| ID | Open issue | Current convention | Proposed direction (requires owner approval) | Gate |
|---|---|---|---|---|
| F1 | Tax losses and interest deductibility | No NOL carryforward; accrued interest/PIK fully deductible | Configurable NOL balance, opening NOL, use limits and optional interest deduction cap/carryforward; no tax refunds unless explicit. Jurisdiction-neutral synthetic defaults, not tax advice. Test loss-to-profit paths. | Before V0.5 aggregate risk; V0.4 generation independent, existing synthetic integration smoke tests only |
| F2 | Revolver availability in distress | Draws allowed to commitment | Explicit contractual borrowing base, draw stops, covenant conditions and waiver rules; distinguish committed vs usable liquidity. | Before covenant-linked liquidity modeling; disclose in V0.5 |
| F3 | Term-out of nonrenewed revolver | Cash or renewal only | Explicit optional term-out/refinancing permission, terms and market capacity; no assumed rescue. | Before relying on term-out cases |
| F4 | Scenario-dependent renewal | Facility-level renewal and market availability | Preserve contractual eligibility separately from scenario-specific renewal availability/terms. | Before scenario-dependent renewal modeling |
| F5 | Rank/pricing of replacement debt in partial closing | Inherits replaced facility rank and floor; market spread; no fees/OID | Explicit replacement rank, pricing, fees, and funding conditions; no automatic priming assumption. | Before analyzing alternative partial closing claims |
| F6 | Recovery timing/discounting | Face-value recovery in default year | Distinguish nominal claim loss, recovery delay and present-value loss; configurable timing/discount rate, no double counting. Initial V0.5 nominal EL only if approved; IRR requires dated recovery cash flows. | Before V0.5 reporting definitions approval; PV/IRR before V0.9 |
| F7 | Coverage test rate on nonmaturing debt | Replacement rate applied to all debt | Deduct interest on surviving facilities at their own modeled rates from allowed interest budget, then size new debt; preserve leverage constraints. | Before revised refinancing capacity methodology |

## V0.4.1 finding (decided)

| ID | Question and consequence | Owner decision (2026-12-13, manual session) | Implementation |
|---|---|---|---|
| R1 | **PIK on revolvers.** Found by the V0.4.1 edge stress campaign. V0.3 validation accepted `pik_rate` on revolvers, but capitalised PIK can take a fully drawn revolver above its commitment, which the engine's reconciliation then refuses. No wrong number was produced, but accepted inputs could not be evaluated. Minimal reproduction: revolver commitment 20, drawn 20, PIK 3%, no revolver paydown → 20.6 after year 1. Alternatives considered: (a) reject PIK on revolvers; (b) capitalised PIK sits outside the commitment; (c) PIK counts against the commitment and switches to cash interest once the revolver is full. | **Option (a), approved only as a temporary supported-feature limitation.** This is not a finding that revolver PIK is invalid. **Future direction:** revolver PIK must eventually be governed by the submitted contractual provisions (how capitalised PIK interacts with the commitment and availability, per facility), rather than universally prohibited. That future work needs its own owner-approved specification and task; it is not part of V0.4.1 or V0.4.2. | Validation rejects `pik_rate > 0` on revolvers with a message identifying a temporary limitation. **Term-loan PIK functionality is preserved.** The V0.4.2 contract schema represents revolver PIK policies explicitly and flags them as unsupported (never approximated). Regression test: tests/test_paths_review_v041.py::TestEdgeCampaignFindingRevolverPik. |

## V065-TIME tranche I decisions (APPROVED by the owner, 2026-12-13 ~23:02 UTC, "Begin V065-TIME — Tranche I")

Source: owner instruction in a manual Claude session after merging PR #11 (merge 2c61c9e); specification in docs/V065_TIME_ARCHITECTURE_PROPOSAL.md §13.1 with ChatGPT's final review clarifications (PR #11 comment 7682171366). Authorizes tranche I only (T0, T1, T2). All tranche II and III decisions (§13.2, §13.3) remain unapproved.

| ID | Approved treatment |
|---|---|
| TD1 | Ledger frequency configurable 1/3/6/12 months; monthly is the default; coarser grids only where adequacy is verified |
| TD2 | Exact contractual event dates are the architectural direction; dated execution stays deferred (tranche II) |
| TD3 | Fail-closed grid-adequacy gate over all material financial, contractual, observation and operating clocks; otherwise refusal or an explicitly acknowledged partial illustration |
| TD4 | Annual operating forecasts remain the foundation; day-weighted allocation is the default for flows; capex and other costs uniform by day; stocks carried, not allocated |
| TD5 | Analyst seasonality (monthly or quarterly) and explicit monthly forecasts supported, with reconciliation checks |
| TD6 | Inputs that conflict with the annual assumptions are rejected (relative tolerance 1e-9), never rescaled |
| TD7 | History is not needed for allocation-only runs; where a trailing measure is read it requires contiguous, correctly dated history at the needed granularity; no silent interpolation or annualisation |
| TD13 | Named day counts ACT/360, ACT/365F, 30E/360 (ISDA, with explicit termination date), 30/360 Bond Basis; a missing or unspecified variant requires an explicitly accepted convention or refusal |
| TD16 | Taxes paid once at fiscal year-end; instalment schemes refused |
| TD17 | Annual tax and NOL methodology (F1) unchanged; intra-year income and losses net within the fiscal year |
| TD23 | Calendar days, half-open periods, no business-day or holiday calendar; business-day mechanics never presented as exact contractual execution |
| TD24 | Legacy annual engine preserved unchanged; annual-equivalent configuration is a validation device |
| TD33 | Stub fiscal years use owned monthly weights including the partial-month share; the existing NOL utilisation percentage applies to actual stub taxable income with no additional proration |
| TD34 | First-release accrual convention `[start date, end date)`; other conventions only if fully specified and tested, otherwise refused |
| TD36 | Missing required history follows: history → contract-stated value → explicitly accepted, labelled analyst fallback → refusal; never silently zero |
| TD38 | A stub fiscal year counts as one year toward NOL vintage expiry — a synthetic, explicitly disclosed modelling convention, not a tax-law claim. Horizon tax provisions are noncash and separate from finalized taxes and NOL state |

Review clarifications adopted: actual calendar-day coverage is distinguished from contractual day-count arithmetic (30/360 fractions are not assumed additive across splits); actual-balance segmented accrual stays deferred to TD14; exact reference formulas (not rounded displays) in numerical tests; no executable subannual claim, no business-day mechanics, no implicit schema upgrade; undefined required metrics stay undefined.

## V0.6 decisions (APPROVED by the owner, 2026-12-13 ~16:33 UTC, "Begin V06-COMPARE")

| ID | Approved treatment |
|---|---|
| V6-D1 | Exact Shapley attribution for up to six feasible changes or explicitly documented change groups. Every evaluated subset must be a valid, executable contract under the existing methodology. Above six: one-at-a-time with an explicit interaction residual. No unlimited combinations. Sequential attribution only as a labelled illustration, never as order-independent attribution. Dependent changes grouped only when documented. Infeasible subsets are never silently omitted, and terms are never substituted. |
| V6-D2 | Paired SE(ΔEL) = sample sd of path-level loss differences / √N. Normal interval when ≥ 20 paths show material loss differences, with sampling limitations. Paired bootstrap with shared path indices. Below 20 changed paths, estimates and intervals are flagged unreliable. Zero observed differences do not establish a zero population difference, and a zero-width bootstrap interval is not certainty. Paired and hypothetical independent-sample SEs reported. |
| V6-D3 | ΔPD interval: the paired Newcombe hybrid-score interval (Newcombe 1998, method 10, from Wilson intervals). The exact formula is in METHODOLOGY. Never the difference of marginal Wilson bounds. Validated against independent reference cases: no discordant paths, one-directional, balanced, rare, identical deterministic. |
| V6-D4 | Comparisons with incompatible engine, outcome, risk or path-generation methodology versions are refused; re-evaluate under compatible versions. V0.5 pairing and fingerprint protections preserved. |
| V6-D5 | The bootstrap reuses spawn key 2. Identical resampled path indices are applied to the baseline and every alternative, consistent with the V0.5 marginal bootstrap under identical settings. The path-generation stream is untouched. |
| V6-D6 | Comparisons with verified derived economic inputs are allowed, classified as pure contractual, combined contractual + economic, economic only, or identical. Combined effects are never attributed to individual contractual provisions alone. Generation inputs, arrays and lineage preserved. |
| V6-D7 | Marginal intervals per alternative vs baseline, disclosed as not simultaneous. Optional Bonferroni with a clearly defined comparison family. |
| V6-D8 | Lender economics are the primary perspective, with borrower economics always alongside. Borrower proxy default, lender exposure at default, lender loss-positive events, original positions and replacement investments stay distinct. |
| V6-D9 | Descriptive mean incremental loss over the worst 1% of paths, with a documented finite-sample selection and tie convention, and an unreliability flag when events are insufficient. Not regulatory capital, a calibrated expected shortfall or a risk limit. |
| V6-D10 | A change that opens an economic dependency is infeasible for pure contractual attribution unless the dependency is explicitly resolved for the evaluation. Opening cash, sources and uses, forecasts and other economic inputs are never silently altered. A refusal explains why. |
| V6-D11 | Pairwise interaction estimates with paired SEs and intervals where appropriate. A small or insignificant interaction does not prove independence; changes are never classified as isolated on that basis. The possibility of higher-order interactions is disclosed. |

V0.6 implementation conventions (routine; within the approvals above): a material path difference is |d_i| > 1e-9 USD m (the engine tolerance); attribution subsets are applied in canonical group order and groups must change disjoint terms; a `resolve_dependency` without an id binds to the dependency raised by the immediately preceding change in its group; `max_evaluations` defaults to 64; the coverage diagnostic is asserted for the regular population at N = 2000, and the smaller-sample under-coverage is disclosed (docs/V06_VALIDATION.md).

## V0.5 decisions (APPROVED by the owner, 2026-12-13 ~05:42 UTC, "Begin V05-RISK")

| ID | Approved treatment | Implementation |
|---|---|---|
| F1 | Configurable tax-loss (NOL) carryforward: explicit legacy mode (no carryforward, results preserved exactly); opening balance; path-specific accumulation and use; configurable annual utilization cap; indefinite carryforward; optional expiry only with explicitly specified and validated vintage mechanics. No refunds or carryback. Interest-deductibility limits and PIK tax timing deferred. Tax assumptions are economic inputs, not contract terms. | V0.5.2 |
| F2 | Executable borrowing availability: full commitment; explicit annual borrowing-limit schedules; metric-based draw stops only where metric, observation timing and opening-period information are explicit. Commitment, effective limit or incremental availability, and outstanding balance are kept separate. Lower availability never cancels or repays outstanding debt. Explicit no-new-draws-only deficiency treatment. Mandatory prepayments, complex borrowing bases, collateral eligibility and covenant-linked draw stops stay unsupported. Revenue or EBITDA is never used in place of eligible collateral. No look-ahead. Undefined or missing metrics need an explicit treatment. Treatment follows each contract. | V0.5.3 |
| F6 | Nominal EL is primary. Optional discounted economic loss uses an analyst recovery delay and a fixed discount rate: nominal recovery and loss, discounted recovery at default, and PV of modelled loss at the analysis date. No double-counted post-default interest. Floating contractual discount rates and dated recovery cash flows deferred. | V0.5.5 |
| V0.5 reporting | Borrower proxy-default frequencies (annual, cumulative), first default timing and type; lender exposure at default and loss-positive events kept separate; conditional EAD including zero-EAD borrower defaults; exposure-weighted LGD (simple mean for transparency); nominal claim and principal loss; EL = Σ path losses / N = PD × conditional EAD × LGD_EW, reconciled when total default exposure > 0; nulls with reason codes; lender hazard deferred if the annual model can't support its denominator. | V0.5.1 (implemented) |
| V0.5 uncertainty | 10,000 paths as an adjustable starting configuration; Wilson intervals; Monte Carlo standard errors; seeded bootstrap on the reserved stream (spawn key 2); event counts; convergence; rare-event warnings; zero-default limits; deterministic results distinguished. No adaptive stopping, importance sampling or calibration. | V0.5.1 (implemented) |
| V5-S1/S2, V5-P1 | Acknowledged partial-contract illustrations, prominently labelled. Complete evaluations need dependencies resolved by reconciled economic inputs or a documented analyst assumption tied to contract and economic-input versions. Derived verified path sets reuse arrays only for economic changes that provably don't alter generation, with lineage recorded. | V0.5.4 |

F3, F4, F5, F7 and K1–K7 remain open; current conventions are disclosed in every risk result (credit_engine/risk/decisions.py).

## V0.4.2 contract-layer conventions (ACCEPTED as provisional by the owner, 2026-12-13)

These are interface and governance conventions, not financial methodology. No calculation changes. The owner accepted C1–C6 as **provisional** conventions (manual session, 2026-12-13 ~05:11 UTC) with the clarification recorded as C7.

| ID | Convention | Why |
|---|---|---|
| C1 | Invalid terms are rejected. Unsupported terms are stored but refused at execution, with every reason listed. Nothing is approximated. | Owner instruction: "Do not silently approximate" |
| C2 | Evaluating a contract that has covenants requires `acknowledge_unexecuted_covenants=True`. The trace lists the unexecuted covenants. | Results must not look covenant-aware when they aren't |
| C3 | Extraction confidence never blocks or permits execution. An **open material** issue blocks execution. A changed or removed term marks its issues `superseded_in_version` but does **not** resolve them: the analyst must resolve them explicitly. | Confidence is informational; resolution is an analyst act |
| C4 | Facility order is part of the terms fingerprint. Covenant order is not. | Revolvers are drawn in listed order (Q7) |
| C5 | A change to funded debt or origination fees adds an open sources-and-uses dependency. Opening cash and saved paths are unchanged. Execution requires `acknowledge_dependencies=True`. | Owner instruction: identify the dependency, never edit silently |
| C6 | Amendment versions (`context="amendment"`) are stored with `effective_year` but not executed until V0.8. Origination changes can't be stacked on an amendment. | Origination changes and mid-investment amendments are different things |
| C7 | **Owner clarification.** Any evaluation that excludes contractual covenants or relies on unresolved economic dependencies is a **partial-contract illustration**, not a complete contract-sensitive underwriting result. Implemented: every contract trace carries `evaluation_scope` (`all_contract_terms_executed` or `partial_contract_illustration`) and `scope_limitations`. Internal early-warning thresholds are not contractual, so leaving them out is disclosed but does not by itself make a run partial. Acknowledgements must be the literal booleans (V042-R03). | Owner instruction, 2026-12-13 |
| C8 | Facility order is an explicit term (`/terms/facility_order`). It appears in every diff, change log and stray-change check, and only `replace_structure` can change it (V042-R02). Borrowing-availability types take only their own parameters, and the adapter refuses any term it does not execute (V042-R01). | Review findings V042-R01/R02 |

Future direction from the ChatGPT review (PR #8), for V0.5 and not implemented: complete results should require **resolved** dependencies (reconciled economic inputs or a documented assumption), not just an acknowledgement. Approval or authentication of analyst overrides must live outside the untrusted document payload. See docs/V05_IMPLEMENTATION_PROPOSAL.md §1 (V5-S1, V5-S2).

## Contract-PIK specification decisions (OPEN; for a future approved milestone, not V0.4.2)

Details and hand-calculated reference cases: docs/PIK_POLICIES_SPEC.md. Not needed for V0.4.2, because all four policies are refused today.

| ID | Question | Why it matters |
|---|---|---|
| K1 | Within-commitment PIK: do liquidity draws or PIK capitalisation have first call on limited commitment? | Changes cash, liquidity status and default timing (cases PIK-W2 vs PIK-W3) |
| K2 | Outside-commitment PIK: is the PIK balance interest-bearing, and excluded from commitment usage and the fee base? A per-contract parameter may be better than a global rule. | Changes interest, availability and recovery claims |
| K3 | PIK toggle economics (all-PIK plus a premium, split cash/PIK, or a stated PIK margin). Needs a schema minor version. | The schema has only `pik_rate` today |
| K4 | How `borrower_election` is decided in simulation (analyst schedule, deterministic rule, or intervention policy) | Behavioural assumption |
| K5 | Conditions tested on the prior year-end (proposed) | Prevents look-ahead |
| K6 | PIK paid in cash under a fallback ranks as interest (Q6), and failure to pay it is a payment default (proposed) | Default definition |
| K7 | Tax timing of PIK deductions (today: deducted when accrued) | Interacts with F1 |

## V04-PATHS items (decided)

| ID | Question | Owner decision (2026-12-13, manual session authorizing V041-INTEGRITY) |
|---|---|---|
| P1 | Example persistence (0.5) and bounds (margin [-0.5, 0.6], rate [0.0, 0.2]) | **Accepted as illustrative synthetic assumptions only**, not calibrated defaults. Analysts retain control of these inputs. |
| P2 | Cross-environment reproducibility | **Accepted:** saved, integrity-verified path sets are the canonical record for financing comparisons. Exact cross-platform regeneration is not required. |

V0.4 statistical method proposal is in DEVELOPMENT_QUEUE.md. Owner merge of coordination PR approves V04-PATHS scope only; it does not approve F1–F7 or V0.5+.

Lower-priority open items remain documented in docs/METHODOLOGY.md: D3, D13, Q7–Q10, capex feedback, and replacement floor/sweep eligibility.

## Decision record template

- ID:
- Question and financial consequences:
- Alternatives:
- Recommended treatment:
- Owner decision / date / source:
- Implementation PR:
- Tests / validation:
