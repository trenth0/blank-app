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

## V065-TIME tranche II decisions (approved)

Owner authorization, 2026-12-13 (manual session, "V065-TIME Tranche II — Owner Authorization"); tranche I merged (PR #12). Authorizes tranche II only (T3, T4a, T4b). Tranche III (T5–T7), V0.7, V0.8, K1–K7, schema migration and the remaining tranche III decisions stay unapproved. F3, F4, F5, F7 remain open.

| ID | Topic | Approved treatment |
|---|---|---|
| TD8 | Stochastic revenue allocation | R-B constrained additive projection. Annual generator and streams 0–2 unchanged; independent stream 3 for optional intra-year deviations, zero intra-year volatility by default. Revenue shares non-negative, summing to one, zero-weight months preserved; deterministic Euclidean projection onto the simplex over active months; annual revenue preserved exactly. |
| TD9 | Intra-year volatility | Separate analyst-specified latent volatility inputs; never annual volatility divided by √12. Latent parameters clearly distinguished from realized moments. |
| TD10 | Persistence and correlation | Separate intra-year persistence and cross-factor correlation; the annual correlation matrix may be a disclosed default. Within-year latent processes independent across fiscal years; existing annual persistence preserved. |
| TD11 | Hard bounds | Constrained projection for revenue, margin and reference-rate deviations. Margins and rates: deterministic least-squares projection with the configured box bounds and the exact annual aggregate, x = clip(v − λa, lower, upper), λ by a bracketed root or exact active set; margin weights = realized monthly revenue shares, rate weights = calendar-day shares. Objective, feasibility and tolerance documented; infeasible inputs refused; no redraws or silent relaxation; narrower bands diagnostic only. Zero-revenue months excluded from the margin constraint; zero-revenue fiscal years have zero EBITDA and undefined realized margins. Shape anchors distinguished from forecasts without intra-year perturbation; a forecast scaled by annual shocks is not called fixed realized values. |
| TD12 | Rate resets | One reference-rate path with exact contractual observation dates. In-advance resets supported; in-arrears only when the reference value has been observed before it is used. An event needing interest not yet fixed is refused (no future rate). Missing pre-closing observations follow the approved history and fallback rules. Separate reset and payment schedules only when specified and supported; otherwise refused. |
| TD14 | Actual-balance accrual | Interest accrues on actual outstanding balances over half-open intervals. ACT: actual elapsed-day segment fractions. 30/360: segment fractions are not assumed additive; where an explicitly accepted segment-allocation convention is needed, differences of cumulative contractual day-count fractions from the coupon-period anchor, so an unchanged balance and rate reproduce the full coupon exactly; non-negative increments and exact reconciliation checked; incompatible or unspecified allocation refused. 30E/360 ISDA termination-date treatment retained. |
| TD15 | Operating cash recognition | Monthly operating cash recognized proportionally to elapsed owned calendar days; no future operating cash funds a current obligation; first and final stub treatment preserved. |
| TD18 | Event ordering | P0–P9 phases. Mandatory obligations separated from discretionary financing actions and internal liquidity policies; only unpaid mandatory obligations trigger the payment-default proxy; an optional sweep or an unmet minimum-cash target never does by itself. Mandatory and optional sweeps distinguished explicitly; unsupported mandatory timing refused. Refinancing proceeds and revolver draws respect permitted uses and availability. Same-date ordering sensitivity only over feasible orders consistent with data dependencies. No future observations, circular funding or implicit facility-list ordering. |
| TD19 | Default timing | No-grace missed-payment proxy dated to the first unpaid mandatory obligation; payment default distinguished from maturity default; no legal acceleration, grace-period expiry or covenant default implied. |
| TD26 | Refinancing | Released LTM measures and live debt balances; approved missing-history hierarchy; missing required refinancing inputs refused (never future EBITDA). F3, F4, F5, F7 remain open. |
| TD27 | Revolver timing | Draws on obligation dates within verified availability and permitted-use restrictions; an explicitly accepted month-end minimum-cash policy supported; minimum cash is an internal liquidity target, not a default trigger. Restricted availability executes only where the approved F2 semantics are faithfully represented with explicit dated observation rules; otherwise refused or identified as unsupported partial scope. |
| TD28 | Cash sweep | Sweeps only on specified, supported contractual dates, with the existing approved sweep basis; no invented measurement or payment dates; optional sweeps never paid ahead of mandatory obligations under the default phase convention. |
| TD29 | PIK timing | Existing scheduled PIK with specified capitalization dates or explicitly accepted payment-date capitalization; no double counting of accrued PIK and principal. K1–K7, conditional PIK toggles and expanded PIK mechanics deferred. |
| TD35 | Operating cash deficits | Explicitly flagged, not by themselves payment defaults; unfunded deficits tracked; negative cash is not funding; no payment from negative cash or unapproved funding; cures reconciled explicitly without double counting. |
| TD39 | Reference-rate aggregation | Day-weighted annual aggregate preserved exactly, including leap years and stub-year ownership; the annual value is the full fiscal-year anchor; owned-period cash flows use only owned dates. |

## V065-TIME tranche III correction cycle 1 (owner-approved exception, 2026-12-14)

- **Temporary owner-approved exception (performance):** the owner accepts the documented V0.6.5 performance shortfalls (quarterly 10,000-path single process 182.8 s vs ≈60 s; monthly single-process ≈210 s vs ≈180 s and six-group 10,000-path Shapley ≈112 min vs ≈100 min, both unmeasured; outstanding memory/repetition measurements). Further optimization is deferred until after the Wednesday 2026-12-16 deliverable. Not a calibration or accuracy waiver.
- Revolver funding of maturity principal stays refused; no new financing methodology authorized.
- TIII-R01 to R03 are integrity corrections of the approved TD20–TD40 decisions; they add no financial methodology.

## Analyst workspace V0.1 design choices (owner-approved 2026-12-14 subject to the review safeguards; no financial methodology change)

Owner approval of D-WS1–D-WS4 (2026-12-14, PR #15 correction cycle 1). **D-WS1 is a temporary workspace convention** until executable covenants exist (a later owner-approved milestone). Safeguards: every affected analysis states that it covers only executed financing provisions, in the header, comparison, attribution, audit, and exported reports and CSVs; omitted provisions are listed with hashes in portable exports; the analyst must acknowledge them; stale or unacknowledged results are not exportable; D-WS4 refuses 29-Feb closings, non-whole-year maturities and explicit maturity dates that conflict with the closing anniversary; derived timing terms need explicit analyst acceptance for non-synthetic inputs.

| ID | Topic | Treatment in the workspace |
|---|---|---|
| D-WS1 | Document covenants, cures, draw conditions, collateral | Extracted and confirmable as information-only provisions outside the contract terms; never executed; the analyst must acknowledge them before a run and results are labelled "partial document coverage". Alternative (put covenants in `terms.covenants`) would require `acknowledge_unexecuted_covenants` for every dated evaluation, which the accepted dated attribution interface does not pass, so attribution would always be infeasible. |
| D-WS2 | Deal B representation | Deal B is a child contract version of Deal A built with typed change requests, one group per changed facility provision (spread, floor and the PIK provision as a whole; other leaves one by one); a funded-principal change is grouped with its explicit dependency resolution (documented). Structure-level, facility-set or timing differences use replace_structure / independent timing, and attribution is reported unavailable with the reason. |
| D-WS3 | Path-set validation | Economic paths never read financing; the backend validator needs a financing block, so a neutral placeholder block is used for path generation and is excluded from every fingerprint (tested: economic and path-set fingerprints are independent of financing). |
| D-WS4 | Maturity date | Dated maturity = closing date + maturity years (anniversary); the annual maturity_year equals the same number, so no legacy timing note arises. |

## V0.7 covenant decisions CD1–CD22

**Owner approval 2026-12-14 ("V0.7 — Observational Core Implementation Authorization"):** the recommended treatments of CD1, CD2a, CD2b, CD3, CD4, CD5, CD6, CD10a, CD12, CD13, CD15, CD17, CD18, CD19 and CD20 are APPROVED, incorporating the conservative clarifications of the final independent review (PR #17, `CHATGPT REVIEW | 604cd37`), documented in docs/V07_OBSERVATIONAL_CORE_SPEC.md. **CD21 and CD7, CD8, CD9, CD10b, CD11, CD14, CD16, CD22 remain proposed and deferred.** Implementation authorized: CV0–CV4 only.

Source: docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md section 15, cases in docs/V07_FINANCIAL_REFERENCE_CASES.md. None changes F1–F7, K1–K7 or TD1–TD40.

| ID | Topic | Status |
|---|---|---|
| CD1 | Metric definition model (closed registry, signed capped sums, stock/flow windows, analyst-confirmed profile) | **Approved** (Core) |
| CD2 | Domain treatment: (a) leverage family with EBITDA ≤ 0; (b) coverage family with zero/non-positive denominator | **Approved** (Core) |
| CD3 | Operator, stated rounding with method, knife-edge, positive ratio thresholds | **Approved** (Core) |
| CD4 | Measurement basis; contract-silent basis needs an accepted convention before execution | **Approved** (Core) |
| CD5 | Test-date rule, lag ≥ 1, exact snapshot binding | **Approved** (Core) |
| CD6 | Causal notice states and cure clock; bounds only under an accepted assumption | **Approved** (Core) |
| CD7 | Springing activation observation and equality | **Approved** 2026-12-15 (CV5, clarified) |
| CD8 | Springing deactivation with an open episode | **Approved** 2026-12-15 (CV5, clarified) |
| CD9 | Liquidity definition; F2/TD27 reconciliation | **Approved** 2026-12-15 (CV5, clarified) |
| CD10 | Equity cure: (a) observational records; (b) analyst-scheduled cash-changing exercise | (a) **Approved** (core); (b) Deferred (CV6) |
| CD11 | Which contract-stated consequences may be executed | Deferred (CV9, CV10) |
| CD12 | Contractual EoD semantics; episodes not overwritten; rights with explicit triggers | **Approved** (Core) |
| CD13 | Calendar days, period arithmetic, serial/concurrent composition | **Approved** (Core) |
| CD14 | Population classes, denominators and bounds | **Approved** 2026-12-15 (CV7, clarified) |
| CD15 | Execution modes; separate covenant integrity fingerprint | **Approved** (Core) |
| CD16 | Comparison and attribution eligibility | **Approved** 2026-12-15 (CV8, clarified) |
| CD17 | Dated engine only | **Approved** (Core) |
| CD18 | Missing history and first test | **Approved** (Core) |
| CD19 | Incurrence covenants out of scope | **Approved** (Core (exclusion)) |
| CD20 | Amendments, waivers, resets in V0.8 only | **Approved** (Core (exclusion)) |
| CD21 | Early-warning overlay | Deferred (optional; not approved) |
| CD22 | Consequence effective date as stated; silent → refused | Deferred (CV9) |

**Next-tranche decisions (proposed in docs/V07_NEXT_TRANCHE_IMPLEMENTATION_PROPOSAL.md; CD23–CD31 APPROVED by the owner 2026-12-15, "V0.7 — Springing Covenants, Stochastic Covenant Risk Reporting and Attribution", with the conservative clarifications recorded in docs/V07_COVENANT_RISK_SPEC.md before code):**

| ID | Topic | Status |
|---|---|---|
| CD23 | Utilisation threshold comparison in decimal arithmetic on drawn vs pct × commitment | **Approved** 2026-12-15 (CV5, clarified) |
| CD24 | Revolver commitment history reconstruction and reconciliation | **Approved** 2026-12-15 (CV5, clarified) |
| CD25 | Effective-limit source: commitment unless the engine executes a stated F2 limit; else refuse | **Approved** 2026-12-15 (CV5, clarified) |
| CD26 | Restricted undrawn availability never counted as liquidity | **Approved** 2026-12-15 (CV5, clarified) |
| CD27 | First-breach timing as an interval when earlier tests are unknown | **Approved** 2026-12-15 (CV7, clarified) |
| CD28 | Minimum headroom with undetermined tests reported as an upper bound | **Approved** 2026-12-15 (CV7, clarified) |
| CD29 | Not-executed covenants get no frequency | **Approved** 2026-12-15 (CV7, clarified) |
| CD30 | Paired per-path interval bounds for B − A differences | **Approved** 2026-12-15 (CV8, clarified) |
| CD31 | B − A orientation throughout | **Approved** 2026-12-15 (CV8, clarified) |

**Owner approval 2026-12-15:** CD7, CD8, CD9, CD14, CD16 and CD23–CD31 approved with conservative clarifications (docs/V07_COVENANT_RISK_SPEC.md): inactive is never compliant; cure by deactivation only where the package states it, before determination, with an explicit same-day order; liquidity = cash + max(0, effective limit − drawn) of selected eligible revolvers, effective limit = commitment only (stated F2 limits refused); restricted undrawn never counted; estimands full / conditional / at-risk with exact fractions and refusal when eligibility is unknown; comparisons only on identical verified financial outcome sets, B − A, no point difference with unknowns; exact Shapley under V0.6 safeguards with test-calendar changes refused and financial attribution exactly zero. Still deferred: CD10b (CV6), CD11/CD22 (CV9, CV10), CD21. Implemented on branch dev/v0.7-covenant-risk (CV5, CV7, CV8); not merged.

Validation corrections D1–D5 (2026-12-15) apply the approved decisions; they add no new methodology (docs/V07_OBSERVATIONAL_CORE_VALIDATION.md).

## CV11 covenant workspace integration decisions (owner-approved WS-CV1..WS-CV6, 2026-12-15; implementation in PR for `dev/v0.7-covenant-workspace`)

| ID | Topic | Implemented treatment |
|---|---|---|
| WS-CV1 | Execution scope | Confirmed, supported covenant provisions enter the observational `covenant_package_v2`; unconfirmed, ambiguous, unsupported and consequence-only provisions stay information-only. D-WS1 is kept for the legacy financing contract. Clause-level coverage states: executed observationally, confirmed but not executed, unconfirmed, ambiguous, refused, information-only, consequence not executed. Measuring a breach authorizes no acceleration, draw restriction, pricing step-up, equity cure, enforcement or waiver. |
| WS-CV2 | Notice inputs | Explicit (`unknown`, labelled `assumed` within the window, or `dated`); never assumed timely; synthetic assumptions visibly labelled and refused outside the synthetic example. |
| WS-CV3 | Comparison modes | Identical financing: paired covenant comparison and attribution on the shared verified outcomes; different financing: standalone reports, comparison refused (guard never bypassed). Two labelled modes; no combined attribution. |
| WS-CV4 | Verification and caches | Verify at construction; verify saved results and exports against independently trusted state; identity-bound, bounded caches; stale results not exportable as current; 2,000-path covenant limit from measured memory. |
| WS-CV5 | Attribution groups | Analyst-defined typed groups with templates; six-group maximum, 64-coalition budget, rationale for multi-change groups; actual verified Package B passed as `alternative`; non-reproducing groups refused with the reason. |
| WS-CV6 | Statistical presentation | Unknowns as ranges with counts; never Unknown to zero, Inactive to compliant, Censored to survival, Refused to completed, Conditional to full population; separate status indicators; zero attribution only for defined metrics. |

## Decision record template

- ID:
- Question and financial consequences:
- Alternatives:
- Recommended treatment:
- Owner decision / date / source:
- Implementation PR:
- Tests / validation:

## FYE-1 fiscal-year tax settlement (approved 2026-12-14)

- Decision: determine a completed fiscal year's tax from the actual accrued financing deductions through the fiscal year's last day and settle it on the first calendar day after the fiscal year, under the explicitly accepted, fingerprinted execution convention `tax_settlement_timing = first_day_after_fiscal_year_end`.
- Requirements: legacy annual engine and its tax timing unchanged; finalized tax liabilities, cash settlement and noncash horizon provisions distinguished; finalized liabilities due on or after the horizon end are disclosed, not discarded and not defaults; no double counting, circular funding or look-ahead.
- Owner decision / date / source: owner message, 2026-12-14 (tranche II resumption); recommended in METHODOLOGY 17.2.
- Scope: V065-TIME tranche II only. Implementation: PR #13; tests in tests/test_dated_fye1.py.

## V065-TIME tranche III decisions (approved)

Owner authorization, 2026-12-14 ("Owner Authorization — V065-TIME Tranche III", manual session). Authorizes tranche III only (T5, T6, T7). PR #13 merged at f3dce9d. Scope exclusions: V0.7, V0.8, V0.9, F3/F4/F5/F7/K1–K7, maturity funding permissions, calibration, schema migration, dashboard.

| ID | Topic | Approved treatment |
|---|---|---|
| TD20 | Dated claim basis | Principal (incl. capitalized PIK) + accrued uncapitalized PIK + accrued and due-unpaid cash interest + accrued and due-unpaid fees at the default date (half-open accrual); no double counting; undrawn commitments not EAD; no post-default/default interest or acceleration; unpaid tax separate (never EAD); analyst modelling assumption, not a legal claim determination. |
| TD21 | Recovery valuation | Last RELEASED LTM EBITDA at the default date and phase; TD36 hierarchy (history, contract value, accepted fallback, else undetermined/refusal); known default kept when recovery is undetermined; existing valuation, costs, cash, priority claims, floor and absolute-priority waterfall unchanged; legacy default-year EBITDA only in the legacy annual-equivalent validation map. |
| TD22 | Recovery timing | Nominal primary; explicit non-negative integer recovery_delay_months, anchored date roll; 0 = default date; defaults in the horizon counted even if recovery is later; actual receipt date kept; post-horizon receipts never dropped; annual F6 recovery_delay_years not converted. |
| TD25 | Cross-resolution comparisons | Paired comparisons only on identical verified annual and subannual paths, path ids/order, grid, time methodology, compatible horizon, recovery/discounting and estimator settings; no annual-vs-dated paired attribution; separate resolution reconciliation report. |
| TD30 | Lender cash-flow ledger | Sparse dated ledger (funding, draws, interest, fees, principal, refinancing proceeds to exiting lenders, replacement funding, recoveries); outflows negative; facility lender shares; original and replacement positions separate; post-horizon recoveries kept; optional, never changes outcomes; no IRR/MOIC. |
| TD31 | Deterministic parallel execution | Fixed path ids and chunking, canonical order restored; bit-identical for 1, 2 and 4 workers in one supported environment; runtime metadata excluded from identity; no path regeneration in workers; no cross-platform claim. |
| TD32 | Audit traces | Audit off by default in batches; minimal outcomes and provenance kept; deterministic single-path audit replay; audit on/off identical outcomes; refused/undetermined results keep path id, contract identity and reason. |
| TD37 | Discount year fraction | ACT/365F between actual dates, independent of facility day counts; recovery PV at default R/(1+r)^((R_date-D)/365); economic loss at default EAD - PV; at closing / (1+r)^((D-C)/365); fixed F6 rate; nominal EL primary. |
| TD40 | Common default and recovery dates | All outstanding facilities measured at the same borrower default date and share one recovery date; claims, priorities, lender shares and entry/exit dates per facility; a model convention, not a legal conclusion; facilities repaid before default have no claim. |

## AASC Tranche I — design decisions and open methodology questions

Owner authorization: 2026-12-16 ("Analyst-Anchored Stochastic Calibration — Architecture, Roadmap and Tranche I Implementation Authorization"). Scope: Tranche I only (AASC-01, 02, 03, 04a). Details: docs/AASC_TRANCHE_I.md.

| ID | Topic | Treatment in Tranche I (agent decision, for owner review) |
|---|---|---|
| AASC-D1 | Base case interpretation | Median only; the implied mean is shown, never assumed; mean anchoring deferred |
| AASC-D2 | Scenario to percentile | Proposal only (10 / 50 / 90, adverse scenario to the adverse tail); becomes an anchor only on analyst approval with a rationale |
| AASC-D3 | Marginal family | Piecewise normal quantile transform, independently computed scales, preview only; thin tails; unbounded support |
| AASC-D4 | Bounded and derived drivers | Preview refused (with the exact mass outside the domain); planned AASC-05; derived drivers (revenue, EBITDA) never calibrated |
| AASC-D5 | Extension drivers | customer retention, new bookings, pricing change stored and previewed where unbounded but NOT mapped into production |
| AASC-D6 | Frequency | Annual only; no conversion of any kind |
| AASC-D7 | Import of partial workbooks | Merge into the working forecast by default (found in browser testing); replace creates a new original |
| AASC-D8 | Cached formula values | Read as cached results only and labelled; missing cached value = missing, never calculated |
| AASC-D9 | Approvals | Append-only events bound to the point's full content and the version lineage; carried forward only while unchanged on the parent path; never resurrected by equal values (revised after PR #21 review, AASC-I-R01) |
| AASC-D11 | Period identity | One label per period index and one index per label within a version; conflicts refused, never re-mapped; mapped cells take the working forecast's labels (AASC-I-R02) |
| AASC-D12 | Draft calibration | Preview always uses on-screen percentiles; labelled approved only when identical to a saved, still-applicable approved record; changing an approved anchor needs a new rationale (AASC-I-R03) |
| AASC-D13 | Import binding | Preview id from file hash, mapping, deal, working version and shown content; stale previews refused at service level (AASC-I-R04) |
| AASC-D14 | Workbook resource policy | 50 MB expanded, compression ratio 100:1, full XML scan, streaming read-only loads, 250k cells per read, 20k template rows; not a guarantee against malicious files (AASC-I-R05) |
| AASC-D15 | Linear revisions and displayed-value approval | Edits and merges only from the current version (no branching; restored files linear); review/approval of the grid blocked while unsaved edits are displayed and refused by the service if displayed values differ from saved ones; new-rationale rule compared with the last applicable approved anchor through proposals or removals (AASC-I-R06, R07) |
| AASC-D16 | First-import deal binding | The entered deal identifier is part of the import binding; confirmation must name it; opening another workbook clears mappings (AASC-I-R08) |
| AASC-D10 | Navigation | AASC area is opened through a flag from Home or the sidebar; the ten workflow pages and their tests are unchanged |

Open for the owner: (1) median vs mean in production simulation; (2) default percentile presets; (3) marginal family, tails and bounded transforms; (4) calibration uncertainty; (5) correlation specification and invalid-matrix policy; (6) temporal dependence; (7) quarterly / monthly forecasts; (8) promotion of extension drivers to production drivers.

## AASC Tranche II — statistical calibration and extreme-tail methodology (AASC-04b, AASC-05)

Owner authorization: 2026-12-16 ("AASC Tranche II — Statistical Calibration and Extreme-Tail Methodology"). Details: docs/AASC_TRANCHE_II.md.

| ID | Topic | Decision (agent, for owner review) |
|---|---|---|
| AASC-T2-D1 | Methodology set | Minimal: piecewise normal v1, piecewise Student-t v1, bounded (log / logit) piecewise normal v1, deterministic v1; skew-normal, Johnson SU, metalog, generalised lambda, boundary masses and data-fitted tails considered and not adopted |
| AASC-T2-D2 | Tail shape | Student-t nu is an explicit analyst assumption in [1, 1000] with a required source; no default, never inferred from anchors |
| AASC-T2-D3 | Undefined moments | Reported as UNDEFINED (no number) for nu <= 1 (mean) and nu <= 2 (variance); conditional averages likewise |
| AASC-T2-D4 | Economic support | Reviewed per driver (theoretical vs registry validation vs practical); unbounded methods refused for interval drivers and non-negative amounts; practical bounds inside the theoretical support with a source |
| AASC-T2-D5 | Boundary anchors | Refused for the bounded method with the alternatives explained; boundary probability masses not supported in Tranche II |
| AASC-T2-D6 | Deterministic treatment | Explicit method (point mass at base); equal scenarios are refused by two-piece methods rather than given volatility |
| AASC-T2-D7 | Numerical moments | Bounded method: deterministic Simpson quadrature with Richardson error estimate, labelled numerical; mode numerical; no Monte-Carlo |
| AASC-T2-D8 | Sensitivity | Session-only alternatives, never recorded, approved or weighted; forecast values held fixed; changed and fixed assumptions listed |
| AASC-T2-D9 | Provenance | Specification, forecast fingerprint and calibration fingerprint in every anchor event (format 3); any specification change needs a new rationale; uncalibratable specifications can be proposed but not approved |
| AASC-T2-D10 | Tranche I files | Explicit, disclosed, lossless upgrade of format-2 anchor histories and packages; direct format-2 restore of the anchor ledger refused |
| AASC-T2-D11 | Charts | Density drawn as two segments around the median (jump visible); point masses shown as such; support bounds marked |

Open for the owner: combining heavy tails with bounds; boundary probability masses; the capex registry validation bound (1.0) versus the theoretical support (>= 0); percentile presets; median versus mean anchoring when integrating with production paths (Tranche IV).

### AASC Tranche II — review corrections (PR #22, AASC-II-R01..R05) and owner directions of 2026-12-17

| ID | Topic | Decision |
|---|---|---|
| AASC-T2-D12 | Tail events | below = X <= x (inclusive), above = X > x (strict) for every quantity and distribution; P(X = x) reported; conditional means checked inside their event |
| AASC-T2-D13 | Bounded numerics | No exponent capping; exact one-sided (log) moments and partial moments; tail-conditioned quadrature with omitted-tail bound for logit; numerical envelope refusal; UNDEFINED vs NUMERICALLY UNAVAILABLE |
| AASC-T2-D14 | Tranche I histories | Kept losslessly as historical evidence (origin upgraded_from_format_2), validated with Tranche I rules; never eligible; fresh approval required; a new method is never authorized by an old approval |
| AASC-T2-D15 | Anti-black-box | Invalid on-screen drafts never previewed or labelled approved; all material spec differences disclosed; several changes flagged; stale references labelled counterfactual; same-support tail alternatives only; economic-direction columns |
| AASC-T2-D16 | Eligibility | Approval separate from economic and numerical eligibility; unbounded methods on bounded quantities and infinite-variance specifications ineligible; require_eligible is the gate for any future sampler |
| AASC-T2-D17 | Owner directions | Median primary; presets proposals only; no silent clipping; capex schema bound preserved now (coordinated change later); boundary masses and bounded heavy-tail families deferred; no exponentiated t on one-sided support |
| AASC-T2-D18 | Finite-moment gate and overflow (AASC-II-R06) | Numerical eligibility requires a finite mean and a finite, non-negative variance, tested on the values (`moment_problems`); two-piece variance in scaled form c²[½(a²+b²)m₂ − ((b−a)m₁)²]; a variance that is not a finite non-negative double is NUMERICALLY UNAVAILABLE (never clamped or capped); construction overflow refused as numerically unsupported. A finite but huge variance (1e308) is reported and eligible; later aggregation must recheck |
| AASC-T2-D19 | Bounded mode and quadrature disclosure (AASC-II-R07) | One-sided transforms: analytic mode (stationary point b ∓ s² versus the one-sided median limits, compared in logs); logit: bracketed roots of tanh(y/2) = (y − b)/s²; unavailable when it rounds onto a bound. Quadrature reports the Richardson estimate (not a bound), a rigorous integrand-dependent omitted-tail bound (sup\|h\| × Mills-ratio weight bound; X² units for the variance) and the propagated mean term separately. No new method families |
| AASC-T2-D20 | Finite validation grid and per-draw contract (AASC-II-R06) | The 13-probability envelope is a validation grid, not a proof of invertibility everywhere. Any future sampler checks every draw for finiteness and support (`validate_draws`) and fails explicitly; never clips, drops or resamples; no silent tail truncation |
| AASC-T3-D1 | Joint dependence method (AASC-06) | Gaussian copula v1 over the approved Tranche II marginals; X = Q(Phi(Z)) exactly, nothing standardised, recentred, rescaled or clipped; base stays the median |
| AASC-T3-D2 | Temporal persistence (AASC-07) | Common-coefficient stationary vector AR(1), phi in [0, 1), explicit with source and rationale, no default; phi = 0 explicit independence; driver-specific persistence diagnostic only (Q = R - A R A') |
| AASC-T3-D3 | Driver roles and compatibility | Derived outputs refused; revenue growth and the retention / bookings / pricing build-up are alternative representations and cannot be combined; approved deterministic drivers are fixed (no dimension, no correlation); extension drivers allowed and flagged not production-mapped |
| AASC-T3-D4 | Matrix validation and tolerances | Exact symmetry and unit diagonal; entries in [-1, 1]; EIG_TOL = FACTOR_TOL = RECON_TOL = 1e-10; never repaired (no jitter, shrinkage, nearest-PD, eigenvalue modification, identity substitution); singular supported via pivoted Cholesky with explicit acknowledgement at approval; triples with infeasible correlations named with the feasible interval |
| AASC-T3-D5 | Random numbers and endpoints | Private random.Random(seed); 53-bit sign + half-uniform normals (no probability endpoint formed); fixed consumption order (common random numbers); tail quantiles from tail probabilities; draws beyond the validated grid counted; per-draw validity or the run fails |
| AASC-T3-D6 | Dependence approval and identity policy | Displayed-specification approval (fingerprint), per-pair provenance (source, rationale, confidence designation), independence rationale for zero pairs; approval carries forward only while every named marginal keeps the identical calibration fingerprint and eligibility; otherwise stale; append-only history; package format 4 with validated restore |
| AASC-T3-D7 | Joint events and uncertainty | Explicit inequalities with the Tranche II inclusive / strict convention; all / any / at least k / k consecutive; binomial SE and Wilson 95%; zero counts not impossibility; exact independence and bivariate copula references; paired CRN differences; no importance sampling |
| AASC-T3-D8 | Deferred | Student-t copula (tail dependence; copula df distinct from marginal df; shared scale timing), driver-specific persistence, regime switching, boundary masses, bounded heavy-tail families, robust historical estimation, production integration (Tranche IV) |
| AASC-T3-D9 | Event-level marginal identity (AASC-III-R02) | A marginal is identified by its governing calibration EVENT (anchor sequence number) and content fingerprint; re-approving identical content later (A -> removed -> A, A -> B -> A) is a new identity and leaves the dependence approval stale; unrelated forecast edits create no event and carry forward |
| AASC-T3-D10 | Restore and manifest validation (AASC-III-R01) | Rehashed records are not trusted: dependence events and run manifests are validated structurally and relationally (complete identities, anchor events at the recorded version, forecast and approval bindings, matrix summary, singular acknowledgement, withdrawals, kind semantics, redundant fields reproduced from one specification); same-version cross-ledger ordering is a documented limit; PR #23 development formats refused, nothing migrated |
| AASC-T3-D11 | Run authority and immutability (AASC-III-R02 / R05) | simulate enforces deal, ledger, current approval event and derives independence runs itself; runs are immutable (copies, read-only views, digest checks); run_status current / historical / comparison / invalid; require_current is the only hand-off check; historical runs reproducible from their own events, never executable |
| AASC-T3-D12 | Qualified numerics (AASC-III-R03) | Overflow-safe empirical quantiles; the bivariate reference is numerical, anchored to avoid cancellation and reported only when two resolutions agree within 1e-10 inside the Frechet bounds, else unavailable; temporal SE per transition over independent paths plus a path-group jackknife for the pooled estimate; unavailable diagnostics labelled |
| AASC-T3-D13 | Deterministic periods, events and comparisons (AASC-III-R04 / R05) | Missing scenario thresholds refused; equality holds only for the inclusive side; analyst-defined directions never assumed; operating diagnostics not applicable in deterministic periods; presets valid or unavailable with reasons; paired CRN differences only for runs matched on seed, paths, generator, layout, marginal identities and resolved thresholds; rows keyed by run id |
| AASC-T3-D14 | Run integrity contract (AASC-III-R06) | Runs own copies of arrays and cells; cells returned as deep copies; dimensions read-only; record carries a cell manifest (forecast values, percentiles, canonical distribution parameters incl. fixed values); fixed values validated like draws; integrity checks digest, sizes, ids and manifest; require_current also validates the full manifest against the governing ledger; verify_run refuses another anchor ledger. API integrity, not cryptographic authentication |
| AASC-T3-D15 | Ledger high-water marks (AASC-III-R07) | Dependence events record the anchor event count; runs record anchor and dependence event counts; governing calibration and dependence events reconstructed exactly from those prefixes with version-consistency checks (earlier-version withdrawals / replacements cannot be skipped); independence runs bind their actual source spec; formats LEDGER-3 / RUN-3, earlier development formats refused |
| AASC-T3-D16 | Downstream baseline (scope note) | require_current binds the run and its selected marginals only; Tranche IV must bind the complete financial baseline (forecast version, financing and assumptions snapshot) separately |

### AASC Tranche IV — contractual credit engine integration (AASC-08)

Owner-authorized 2026-12-21 (attachment "AASC Tranche IV — Contractual Credit Engine Integration"). Full record: docs/AASC_TRANCHE_IV.md. No canonical credit metric definition is changed.

| ID | Topic | Decision |
|---|---|---|
| AASC-T4-D1 | Architecture | Separate opt-in package credit_engine/aasc/contractual; no production module imports it; AASC paths are fed per path into the canonical V0.3 engine (validate_scenario + run_structure; the same calls forecast() makes) because the V0.4 PathSet re-derives its arrays from innovations and cannot hold AASC paths without re-randomising; V0.5 aggregate / uncertainty and V0.6 paired functions reused unchanged on an outcome adapter (as the dated engine does) |
| AASC-T4-D2 | Strict same-snapshot policy | require_current first; the run and the complete baseline share ONE forecast snapshot, which must be the CURRENT version; any later forecast edit (selected or unselected driver) refuses; nothing blended, defaulted, interpolated or substituted |
| AASC-T4-D3 | Complete financial baseline | AASC-BASELINE-1: every canonical driver for every period from the snapshot base, opening balances, tax-loss convention, refinancing market, recovery, horizon, periods, USD / USD millions / decimal / annual (no conversion), excluded-driver list, accounting conventions and the non-operating source fingerprint; derived revenue / EBITDA recorded in the forecast must reconcile with the bound opening revenue (1e-6 USD m) |
| AASC-T4-D4 | Mapping AASC-MAP-1 | Identity mapping of the ten canonical drivers (engine input = AASC value); stochastic from the run, fixed and unselected from the snapshot base; levels compounded only by the engine; extension drivers excluded (no validated revenue build-up), derived outputs refused; engine domain refusals kept per path |
| AASC-T4-D5 | Publication gates | Deterministic reconciliation (adapter base vs forecast_contract on the independent operating_years route; per-item relative tolerance 1e-12; status exact; full row identity), input echo and engine reconciliation on every path, same-path parity (bit-identical rows, facility rows, outcome vs forecast_contract) on every path by default; any failure publishes nothing |
| AASC-T4-D6 | Credit outputs | Canonical V0.5 definitions unchanged; unconditional (denominator N) vs conditional (named set and count) separated; sampling uncertainty only; a single refused path suppresses population outputs (no reduced population) |
| AASC-T4-D7 | Lender ledger | Read-only from the facility rows; perspectives facility total / lender facility / lender total; PIK non-cash memo; OID and upfront fees unsupported by the contract engine (no line assumed); identities checked on every path and on restore |
| AASC-T4-D8 | Terminal claims | Required explicit setting, no default: unresolved (no IRR / NPV, counted) or book_value_at_horizon (labelled analyst valuation convention); no refinancing, sale or recovery after the horizon is modelled |
| AASC-T4-D9 | IRR | Annual effective rate on period-indexed flows; one sign change: unique root by bisection; otherwise exact Sturm root count in rational arithmetic (unique_nonconventional / multiple_roots / no_root); complete_loss = -100% by convention; statuses counted, never dropped; mean of path IRRs reported with the IRR of mean flows; NPV and hurdle at explicitly entered rates only |
| AASC-T4-D10 | Paired comparison | Only financing terms may differ: same baseline, run, mapping, versions, settings, mapped path-set fingerprint and per-path inputs; V0.6 paired estimators unchanged; lender ΔNPV / ΔIRR on paths resolved / defined on both sides with counts |
| AASC-T4-D11 | Attribution scope | Financing-structure Shapley only (exact, K <= 6 change groups, every coalition fully evaluated on the same AASC paths, path-level efficiency <= 1e-9); operating-risk, dependence and realised-path attribution deferred to Tranche V |
| AASC-T4-D12 | Records | Immutable AASC-EVAL-RECORD-1, evaluation id = SHA-256 of canonical content; current only while run, forecast, baseline and contract still match; restored records always historical; restore re-runs canonical outcome semantic checks, ledger sums and the population results; fingerprints are not authentication |

#### AASC Tranche IV — independent review corrections (AASC-IV-R01..R06; review comment 7938727766 on d1381ae)

| ID | Topic | Decision |
|---|---|---|
| AASC-T4-D13 | Record authority and restore (R01) | Records are created only by evaluate or restore_record (private constructor). Restore validates exact structure, manifest / baseline fingerprints, current versions, canonical settings and the mapping split, then REPLAYS the deterministic core through the canonical engine from the recorded baseline, financing and per-path inputs; the rebuilt content must equal the stored content; malformed input is AascCreditError. compare_records accepts only genuine records; any restored record makes the comparison historical; comparison_status binds both records, contracts and displayed settings. Record format AASC-EVAL-RECORD-2 (format 1 refused). Not authentication |
| AASC-T4-D14 | Owned inputs during evaluation (R02) | After the manifest, only its owned deep copies of baseline, settings and financing are used; publication re-validates require_current, the current forecast snapshot, the owned baseline and manifest fingerprints, the contract version and its execution to the recorded financing; any change refuses publication. No new economics |
| AASC-T4-D15 | IRR numerical envelope (R03) | Only exact zeros inside irr(); log-space bisection in u = ln v with r = expm1(-u); exact Sturm classification retained; every reported rate must pass the scaled residual check 1e-9, otherwise numerical_failure (counted, never complete_loss / no_root); |flow| <= 1e15 USD m; complete_loss only with no receipt at all; log-space npv raises instead of returning non-finite values; ledger netting noise <= 1e-9 USD m (engine tolerance) zeroed and disclosed. AASC-LENDER-2 |
| AASC-T4-D16 | Gross cash multiple (R04) | receipts_to_horizon = (cash interest and fees + principal + recovery) / (initial + additional funding) from component totals, every funded position; with_terminal_mark adds the book mark (valuation convention, resolved positions only); no funding = no_position. The netted period-flow ratio is withdrawn |
| AASC-T4-D17 | Dashboard status and conditional labels (R05) | Every return statistic carries its denominator and a CONDITIONAL label when it covers fewer than N paths; unavailable statistics are shown with their reason; record status is bound to the displayed settings; the comparison has its own status; previous results stay visible as HISTORICAL; restored records render as HISTORICAL |
| AASC-T4-D18 | Attribution resources and parity evidence (R06) | Explicit 2^K x N path-evaluation budget (default 128,000) checked before any evaluation; per-coalition records released after vector extraction; shared-basis check; coalition identities and parity coverage reported. Parity coverage states the actual tested population; refused paths are never counted as audited; all-path parity stays the default |

#### AASC Tranche IV — targeted re-review corrections (AASC-IV-R07..R10; re-review comment 7954325484 on 2ca713e)

| ID | Topic | Decision |
|---|---|---|
| AASC-T4-D19 | Record issuance and provenance (R07) | No public record builder; evaluate() issues records through an internal issuer that registers issued ids; status and comparison authority treat only registered evaluated records as live. Restore refuses internally contradictory provenance claims checkable without live objects (approved current-format source run, limits, driver layout, one calibration per cell, approval and contract-trace consistency); restored records expose provenance with the live source run, approvals and contract gate unverified. Not authentication |
| AASC-T4-D20 | IRR roots and threshold boundaries (R08) | Guaranteed non-root rational split points (geometric, then dyadic), bounded isolation and refinement, typed numerical_failure on any non-completing bounded step. Boundary policy: AT a threshold when the threshold passes the 1e-9 scaled residual test; AT counted separately, never below; side otherwise from the scaled NPV sign (validated rate for a double root); same band for net cash, NPV at hurdle and paired IRR order; no rounding |
| AASC-T4-D21 | Overflow-safe return summaries (R09) | Direct reductions up to 1e150; scale-normalised mean / SE / quantiles above; unavailable with reason if not representable; paired deltas use unchanged V0.6 difference_stats only inside the envelope, with NPV failures counted and reasons, denominators and conditional flags reported; credit comparison always preserved |
| AASC-T4-D22 | Economic classification (R10) | complete_loss (funded, no receipt, no mark) and no_position (exact zeros) from gross reconciled components; netted-pattern statuses no_net_inflow / no_net_outflow / no_flows are not losses or absent positions; terminal-mark multiple denominator = funded and resolved positions; 1e-9 USD m remains only a disclosed netting tolerance |

### Infrastructure — CI job timeouts (owner-authorized 2026-12-22)

| ID | Topic | Decision |
|---|---|---|
| INFRA-CI-1 | Full-suite CI timeouts | `timeout-minutes` raised from 15 to 25 on the `test` matrix, `clean-install` and `workspace` jobs of `.github/workflows/tests.yml` (branch infra/ci-timeout-25). Reason: runner speed varies by about 40% and the full suite reached 14 min 59 s. No change to tests, commands, tolerances, dependencies, Python matrix or failure conditions. Details: docs/CI_TIMEOUT_NOTE.md |

### AASC Tranche V-A — integrated analytics, underwriting dashboard and explainability (owner-authorized 2026-12-22)

| ID | Topic | Decision |
|---|---|---|
| AASC-T5A-D1 | Read-only analytics | Tranche V-A adds views only (credit_engine/aasc/contractual/analytics.py, terms.py, legacy.py; workspace dashboard tab). No canonical financial calculation, metric definition or Tranche I–IV methodology changes. Two additive refactors: evaluate.lender_entry (shared builder; records byte-identical) and reference / target levels in attribute_structures output (contributions unchanged) |
| AASC-T5A-D2 | Path inspection | Full canonical replay of one recorded path from the record's own bound baseline, executed financing and stochastic inputs; inputs fingerprint, outcome and lender entry must equal the record exactly (JSON form), else refused; refused paths shown with reason, not replayed; authority shown (restored = historical) |
| AASC-T5A-D3 | Chart populations | Every chart names its population and denominator: PD over all N (Wilson, sampling only, none if deterministic; reconciled to the record); EAD / LGD / default year CONDITIONAL on default; IRR over defined-IRR paths with status counts (reconciled to irr_defined_count); NPV over resolved paths or unavailable with reason; hurdle curve below / AT / above under the reviewed boundary policy |
| AASC-T5A-D4 | Editable terms | Only cash spread, rate floor, amortization, maturity year and lender participation; each edit a canonical origination set_facility_term ChangeRequest through apply_change (canonical validation; nothing clipped); fees / OID / PIK / principal / covenants / identifiers not editable; edited versions evaluated on the same approved run and compared with compare_records |
| AASC-T5A-D5 | Waterfall | Reference level, exact Shapley steps in group order with one-at-a-time and interaction (= Shapley - one-at-a-time), target level; reconciliation reference + sum = target within 1e-9 relative plus the per-path efficiency error; partial attributions have no waterfall; neutral colours (increase / decrease), no good / bad encoding |
| AASC-T5A-D6 | Package format 5 | AASC-WORKSPACE-PACKAGE-5 adds contractual_evaluations (exported records, inside the fingerprint). Save only records of a recorded run of the workspace (run id + path digest), of a forecast version in its ledger (fingerprint) and of its deal; idempotent; at most 6. Restore only through restore_record (full replay); membership checked; any failure refuses the package atomically; restored = historical. Formats 4 / 3 / 2 upgrade with an empty list and an UPGRADED note; newer formats refused; save writes 5. Current-format assertions in two existing tests updated from 4 to 5; format-4 restore covered by a fixture written by the Tranche IV code; two forged-package test helpers now fingerprint every body key so their forgeries are refused by the intended check, not by a fingerprint mismatch |
| AASC-T5A-D7 | Legacy comparison | Population-level only (independent samples, no pairing or attribution) between an AASC evaluation and a verified V0.4 path set evaluated under the identical contract version (version fingerprint); common horizon = min of the two horizons (engine causality tested); cumulative default frequency with Wilson and Newcombe method-10 intervals; EL with Welch SE (normal interval, Welch-Satterthwaite df reported); operating marginals; lender returns not compared; basis differences listed |
| AASC-T5A-D8 | Dashboard authority | Each view shows CURRENT / HISTORICAL bound to the run, baseline, contract and displayed settings (no context = historical with reason; restored = historical); saved / restored evaluations are read-only; per-evaluation caching keyed by the immutable evaluation id |
| AASC-T5A-D9 | Accessibility | Every chart: Vega-Lite description, visible description caption with population and key figure, data-table expander; labelled controls; neutral colour encoding; checked in a real browser (accessible names, keyboard traversal and focus indicator, axe-core); screen readers, mobile and other browsers not tested |
| AASC-T5A-D10 | Expanded attribution | Shapley attribution of operating assumptions, correlations, persistence and combined financing changes is a PROPOSAL only (docs/AASC_TRANCHE_VA_SHAPLEY_PROPOSAL.md: CRN counterfactuals, coupling factor, infeasible coalitions without repair, per-path i.i.d. contribution intervals, budgets, owner decisions); not implemented; requires separate authorization |
| AASC-T5A-D11 | R01 record binding | A financing attribution is stored with the evaluation it was computed from, the live basis (run, bound-baseline fingerprint, contract version, return settings) and the edits; it is displayed only for that evaluation, only if its empty coalition is that evaluation, with its OWN status: CURRENT only while the evaluation is current and the basis and edits are unchanged, otherwise HISTORICAL with every reason, kept under its original basis. Cached dashboard views hold numbers only (keyed by the immutable content id); authority and status are always computed from the record object and the live context. Same-path comparisons are bound to the evaluation id and its edits |
| AASC-T5A-D12 | R02 package membership | A saved evaluation belongs to a package only if every source-run identity field equals the package's validated recorded run, its dependence approval identity is the package's history entry and its marginal approvals are the run's calibrations, its baseline is bound to the package's forecast snapshot (all operating values and derived levels), and the run regenerated from its own record (joint.verify_run, digest equal; in-memory run reused when its record is identical and intact) reproduces every recorded path index, id, mapped stochastic input and inputs fingerprint in order and the mapped path-set fingerprint. Applied on save and on restore; one regeneration per run per restore; any contradiction refuses atomically. Consistency, not authorship authentication; restored records stay historical |
| AASC-T5A-D13 | R03 package size | UPLOAD_LIMIT_BYTES = 20 x 1024 x 1024 (= .streamlit/config.toml server.maxUploadSize, which Streamlit counts in MiB; a test keeps them equal); the package serialised by package_text (indent 1, the download form) may not exceed it. Enforced before a save (aggregate with saved evaluations; refusal states the sizes and the alternatives), on restore (before any validation or replay) and at download (disabled with the reason). Record downloads state their size and warn when above the limit. Nothing is truncated; no limit was raised; a larger limit needs a separate measured proposal and owner approval |
| AASC-T5A-D14 | R04 legacy binding | legacy_comparison refuses unless the outcome-set metadata equals the supplied path set's actual seed, path count, horizon, input fingerprint, methodology and fingerprint, the outcomes are the path set's paths in order, and the contract version and evaluation scope are the record's; the result records both actual bases (AASC evaluation id, run, seed, horizon, baseline, settings; legacy seed, paths, horizon, methodology, input fingerprint). The dashboard stores it with the evaluation id, the live basis and the requested controls, shows the basis, labels it HISTORICAL when the controls, the basis or the record status change or a later request fails, and allows new requests only for the CURRENT latest evaluation of the selected contract |
| AASC-T5A-D15 | R05 presentation | Chart populations, labels and summary statistics are taken from the record's canonical return summary (no independent re-reduction); NPV-at-hurdle counts are shown for every resolved population even with zero defined IRRs; unavailable results state their canonical reason (IRR status counts, no resolved path, not requested, numerical failure); a loss distribution over ALL N paths (zero-loss survivors included) is shown; the zero-default note cites the actual Wilson upper bound for a stochastic sample and no interval for a deterministic one (presentation only: the stored record text is unchanged, records are immutable); LGD with no positive-EAD default is stated as unavailable. No metric definition changes |
| AASC-T5B-D1 | V-B players | Players are (i) one marginal player per stochastic driver (its alternative calibration specification and percentile assignment in every run period, applied to the UNCHANGED approved forecast values, anchors and stochastic/fixed layout), (ii) the whole latent correlation matrix as one player (no pair players, so no hybrid matrix is ever formed), (iii) common persistence phi in [0, 1) as one player, (iv) each supported financing change group (Tranche IV edit requests) as one player. A player identical to the reference is allowed and contributes exactly 0 (dummy) |
| AASC-T5B-D2 | V-B coupling | All coalitions reuse the reference run's innovations (same seed, same draw order). The reference matrix uses its own pivoted-Cholesky factor (identity rule: an entry-for-entry identical matrix uses it exactly). An alternative matrix uses its pivoted-Cholesky factor rotated by the orthogonal Procrustes solution towards the zero-padded reference factor (Q* = U V' from a deterministic one-sided Jacobi SVD of C1p' C0p; singular values <= 1e-10 x max(1, s_max) are zero and their U columns are completed by Gram-Schmidt over the standard basis in index order; |Q'Q - I| <= 1e-12 required). The aligned factor is the factor of R1 closest to the reference factor (squared distance = Bures-Wasserstein), so it is continuous as R1 -> R0 and valid for singular matrices and rank changes. Versioned as procrustes-aligned-pivoted-cholesky-1 |
| AASC-T5B-D3 | V-B evaluation route | The empty coalition and financing-only coalitions are evaluated through the Tranche IV route unchanged (so the empty coalition IS the reference evaluation bit-for-bit and financing-only coalitions reconcile to attribute_structures); coalitions with any operating player regenerate paths from the shared innovations and run the Tranche IV deterministic core (evaluation manifest, mapping, full canonical parity on every path, input echo). A generator-equivalence gate first re-generates the reference from the innovations and requires the run's path digest and mapped path-set fingerprint |
| AASC-T5B-D4 | V-B exact Shapley only | Exact Shapley over all 2^K coalitions, K <= 7 (128 coalitions), 2^K x N <= 128,000 path evaluations (a caller may lower the budget, not raise it), checked before any computation; per-path Shapley values with per-path efficiency (relative error <= 1e-9) and a reconciliation residual; no sampling of permutations, no approximation |
| AASC-T5B-D5 | V-B metrics | Attributed: cumulative horizon default frequency, borrower EL and lender EL (means over ALL N paths, the canonical populations); lender expected NPV only when every path of every coalition is resolved at the horizon and representable (otherwise unavailable with the reason). Lender IRR is shown for the reference and the target, never attributed (no conditional IRR attribution) |
| AASC-T5B-D6 | V-B uncertainty | Each contribution is the mean of its per-path Shapley values; the standard error is the sample standard deviation / sqrt(N) and the interval uses the evaluation's confidence (normal z); it describes Monte Carlo sampling only (not model or parameter uncertainty). The common-random-number variance reduction is measured (crn_variance_study: paired vs independent-seed standard errors), not assumed |
| AASC-T5B-D7 | V-B infeasibility | A coalition refused anywhere (alternative calibration, generation, engine domain, validation, parity) is listed with its reason; no exact Shapley is published when any coalition is infeasible (no repair, clipping, dropped paths or partial results); the reference-to-target total is reported when both end coalitions are feasible |
| AASC-T5B-D8 | V-B governance | Separately governed opt-in route (credit_engine/aasc/contractual/comprehensive.py; acknowledge_sensitivity_counterfactual=True; dashboard section 9 behind an explicit opt-in). Alternatives live in an AASC-COUNTERFACTUAL-SPEC-1 document labelled SENSITIVITY COUNTERFACTUAL (author, rationale, fingerprint), never written to a ledger, run or package, never an approval or an executable calibration. The reference evaluation must be issued live and CURRENT (require_current applies unchanged) |
| AASC-T5B-D9 | V-B binding and status | The AASC-ATTRIBUTION-2 artifact binds the reference evaluation id, run id, path digest, seed, path count and RNG implementation, approvals, dependence specification fingerprint, reference and alternative factor diagnostics, counterfactual specification and alternative calibration fingerprints, base contract, financing groups, baseline fingerprint, settings and methodology versions. attribution_status is CURRENT only while the reference is current for the live context and the specification, groups and methodology are unchanged; otherwise HISTORICAL with every reason. Session-only with a JSON download; not stored in packages (package limit unchanged) |
| AASC-T5B-D10 | V-A presentation corrections (comment 7996745711) | (a) After the term-sheet edits change, the dashboard shows the earlier same-path comparison as HISTORICAL with the reason "the term-sheet edits changed since this comparison", in addition to any record reasons (display only; record authority unchanged). (b) The informational package-size display is cached on package_size_key: the workspace object's identity plus content (evaluation ids, run ids, forecast snapshot fingerprints, anchor and dependence event counts), so a same-count replacement refreshes it; the export/save cap is computed independently and remains authoritative |
| AASC-T5B-D11 | V-B level reduction | Reported reference / target levels, contributions and one-at-a-time effects are correctly rounded means (math.fsum / N) of the per-path values, as in the approved Tranche IV attribute_structures. They can differ from the canonical credit aggregate (builtin sum / N, rounding Python-version dependent) by a few ulp on Python 3.10 (1 ulp observed in CI); the empty coalition is still the reference evaluation bit-for-bit (record, per-path values, evaluation id). Default frequencies (integer counts) agree exactly. No calculation changed |
| AASC-T5B-D12 | V-B review R01: scale-safe numerics | uncertainty, the Shapley aggregation and the CRN study use the AASC-IV-R09 rule: values with \|x\| <= 1e150 use the direct formulas unchanged (bit-identical); larger finite values are normalised (per-path scale for Shapley values and per-path efficiency with floor 1/s_i, the same criterion in original units; global scale for means and standard errors). A non-representable quantity is None / unavailable with a numerical_failure reason; the other metrics are published. The aggregate reconciliation \|reference + sum contributions - target\| <= 1e-9 x max(1, \|total change\|) is checked before publication and refuses like the per-path check. No tolerance changed |
| AASC-T5B-D13 | V-B review R02: private copies and authority | Only private canonical copies of the settings (normalised once), full baseline (must match the reference's bound baseline), specification (canonical JSON; fingerprint recomputed) and financing groups (rebuilt from scope-checked scalars) are used. Full authority check (require_current, reference CURRENT for the owned inputs, the IV publication guard for the reference, private-copy integrity) before computation and immediately before publication of complete or partial results and the CRN study; before each coalition the run integrity and private-copy checks always, and the full check whenever the ledger token (run record, dependence / anchor / forecast ledger heads) changed. An authority change raises (nothing published), never an infeasible coalition |
| AASC-T5B-D14 | V-B review R02: counterfactual publication guard | After each counterfactual execution: evaluate.publication_problems VERBATIM when the ledger token changed or run integrity fails, otherwise the same checks except require_current (whose inputs are then unchanged): forecast snapshot, bound baseline, manifest fingerprint, contract version, contract execution. Tested to refuse exactly when the verbatim guard refuses. Chosen over calling the verbatim guard every time because that repeats require_current (~0.57 s) per coalition (171 s vs 85 s for the 7-player test) and would put the CI test jobs at risk of their fixed 25-minute limit |
| AASC-T5B-D15 | V-B review R02: artifact integrity | The artifact is a private canonical copy with integrity = sha256 of its canonical JSON, registered as issued in this process; artifact_problems checks digest, issue, structure and the embedded specification fingerprint; attribution_status returns INVALID (never CURRENT; the dashboard displays and exports nothing) for any failure and otherwise recomputes the live specification fingerprint from its contents. Alteration detection only; no signature or authorship claim |
| AASC-T5B-D16 | V-B review R03/R04: typed inputs and financing scope | Matrix, marginal and persistence inputs are shape/type-checked before any conversion (no coercion of strings or booleans; explicit JSON null in the dashboard matrix box is refused). financing_scope_problems enforces, in the backend before any coalition work, origination set_facility_term ChangeRequests on the five terms.EDITABLE_FIELDS with terms._check, an existing facility, requested_by and reason, and no covenant_id / payload / dependency_id; generic validation and contract conflicts still follow |
| AASC-T5B-D17 | V-B review R05: historical display | Dashboard section 9 computes only for the CURRENT latest evaluation but always displays a held attribution of the evaluation shown, read-only, with its real status (live inputs when computing is possible, else its own specification and groups; HISTORICAL with reasons without a live context) and original basis; never under another evaluation; partial evidence shown and the issued artifact (complete or partial) downloadable; INVALID artifacts are not shown |
| AASC-T5B-D18 | V-B review R06: binary-exact scaling | Values above 1e150 are multiplied by 2^-k (k = binary exponent of the largest magnitude) instead of being divided by that magnitude: exact in binary floating point absent underflow (components below ~2^-1021 of the maximum), so every scaled operation equals the unscaled float operation times 2^-k; representable differences of nearby large values are kept; values up to 1e150 use the direct arithmetic unchanged |
| AASC-T5B-D19 | V-B review R06: reconciliation of published numbers | Three checks before an exact result: per-path efficiency (Tranche IV criterion), an exact internal aggregate over unrounded per-path values (both refuse the attribution on failure: computation error), and the reconciliation of the PUBLISHED numbers recomputed exactly (published_residual / reconciliation_passes, \|residual\| <= 1e-9 x max(1, \|total change\|)); a published-number failure (levels too coarse for the change) makes that metric unavailable with numerical_limitation rather than claimed exact. The dashboard uses the same backend functions. No tolerance changed |
| AASC-T5B-D20 | V-B review R06: means and variances | Partial totals and CRN mean differences are one exact sum divided by n (no rounded means subtracted). Variances use the corrected two-pass formula (Bjorck) when the correction exceeds 2^-30 of sum (x-m)^2; below that the original formula is kept (bit-identical for ordinary dispersion: 0 of 44,028 random samples with sigma/\|mean\| > 1e-6 differ) |
| AASC-T5B-D21 | V-B review R07: authority and status | A reference whose results status is not complete is refused before any work (attribution and CRN). attribution_status validates the live groups' shape and full scope, then compares the FULL identity (every ChangeGroup and ChangeRequest field; the basis records the same). The shortcut ledger token binds the governing ledger objects (identity, kept alive by the token) and full history contents (every dependence event, AnchorLedger.fingerprint, every forecast snapshot fingerprint) plus the run record; any change triggers the verbatim Tranche IV guard. Not a defence against hostile arbitrary in-process mutation |
| AASC-T5B-D22 | V-B review R08: typed boundaries | Numbers are checked without conversion (integers compared exactly with the float range); calibration_spec_type_problems types every nested calibration-spec field before the methods hash or convert them (the methods' validation follows unchanged; a last-resort conversion of TypeError / ValueError / OverflowError into typed refusals in _alt_cell); change_request_type_problems and edit_type_problems type ChangeRequest / edit fields before terms._check, facility lookup or contract application. In-range values keep the existing contract validation |

### AASC Phase II — real-transaction underwriting architecture (PROPOSED 2026-12-28; NOT APPROVED)

Every row is a proposal awaiting independent review and an explicit owner decision. None may be implemented or relied on yet. Details:
docs/aasc_phase2/16_DECISION_REGISTER.md (alternatives, implications, risks, what each blocks). Revised 2026-12-28 after independent review
8160910176: P3, P4, P5, P6 and P11 changed in substance, P1 and P2 made stricter, P13 and P14 added.

| ID | Topic | Status | Proposal |
|---|---|---|---|
| AASC-P2-P1 | Import approach | PROPOSED | Standard tabs linked inside the analyst's workbook; stored as one canonical JSON package; at least four unit anchors typed from a separate document |
| AASC-P2-P2 | Real information and this public repository | PROPOSED | Only linked public facts, in documents. Private workbooks, extracted values, results, screenshots, packages and logs never enter. "Synthetic data only" stays the rule for all model inputs until the owner decides otherwise |
| AASC-P2-P3 | Period basis | PROPOSED | Exact closing anniversaries for P2-1. Fiscal-year conversion needs its own rules by kind of line. Dates are never rounded |
| AASC-P2-P4 | Workflow states and authority | PROPOSED | Ten states; Python-level issued authorizations; approvals in the order inputs, reconciliation, calibration, simulation; restored work always historical; counterfactuals separate; the existing evaluation functions unchanged |
| AASC-P2-P5 | Reconciliation method and tolerances | PROPOSED | Three calculations; 48 lines; profile RECON-TOL-2 (USD 0.001 million or 1e-6; ratios 0.0001); absolute totals; exact dates and events; no waiver |
| AASC-P2-P6 | Terms the engine cannot model | PROPOSED | Fixed classes; blocking terms refuse the import; no analyst override. A named hypothetical case is a later, separate route with the same tolerances |
| AASC-P2-P7 | EBITDA basis | PROPOSED | One engine EBITDA, before cash compensation and other cash costs, which are entered separately. Contract EBITDA is recorded and bridged but drives nothing |
| AASC-P2-P8 | Attribution of returns | PROPOSED | Keep IRR and P(IRR below hurdle) out. Consider P(NPV at the hurdle below 0) later, within existing limits |
| AASC-P2-P9 | Scheduled pricing, OID and lender fees | PROPOSED | Rates by period set in advance; OID and fee in the lender's period-0 flow; borrower side through sources and uses; tax effect left out and disclosed |
| AASC-P2-P10 | Order of work | PROPOSED | Sequence A; P2-0, then P2-1 |
| AASC-P2-P11 | Horizon for lender returns | PROPOSED | The forecast must run until the lender's exposure is resolved, including any share kept in a replacement loan. Book value is a separate, labelled valuation |
| AASC-P2-P12 | Pricing and frontier analysis | PROPOSED | A grid of stated structures, limits set first, sampling error on differences, no "optimal" |
| AASC-P2-P13 | Exact scope of P2-1 (new) | PROPOSED | Document 15, section 15.2. Six inputs that the engine supports are refused at first |
| AASC-P2-P14 | One speed change in approved code (new) | PROPOSED | Allow P2-0 part B to read the immutable facts of `ForecastSnapshot` once instead of re-parsing its text; no formula, rule, format, fingerprint or public result changes; separate review |

## FEE-1 and FEE-2: OID, upfront fees and lender IRR (owner request 2026-12-30)

Source: owner instruction in a manual Claude session: "include things like the possibility of oid or upfront costs or returns ... build them into
lender irr and the overall model". The treatments below are Claude's implementation choices, awaiting owner review in the pull request.

| ID | Treatment |
|---|---|
| FEE-1a | OID on term loans, % of principal. Upfront fee on any facility, % of principal or of the revolver commitment |
| FEE-1b | Paid from the borrower's opening cash by default; `sources_and_uses` when the entered opening cash is already after them |
| FEE-1c | Interest, claims, EAD and LGD stay on principal owed. No tax deduction is taken for OID or fees |
| FEE-1d | A document that is silent on OID or fees means none. A stated term is extracted, cited and confirmed like any other |
| FEE-2 | Deal A and Deal B show a lender IRR on dated flows; loans outstanding at the horizon are valued at the amount owed, with the count shown |

## RMD-1: default remedies (owner request 2026-12-30)

Source: owner instruction in a manual Claude session: "one of the biggest parts for private credit is the ai to go in and understand deal terms and possible
things to not have a full default upon reaching, we need to fix that portion where it auto defaults". The treatments below are Claude's
implementation choices, awaiting owner review in the pull request. They extend TD19 (the no-grace proxy), which still applies to terms without remedies.

| ID | Treatment |
|---|---|
| RMD-1a | Five remedies stated in the financing terms; none by default, so existing results do not change |
| RMD-1b | Order: revolver, PIK toggle, principal deferral, sponsor equity, then grace; extension at maturity |
| RMD-1c | All or nothing: a combination is used only if it covers the whole shortfall, and only for the amount needed |
| RMD-1d | Lender and sponsor consent is represented by a stated leverage limit. Never assumed; unknown EBITDA fails it |
| RMD-1e | Grace covers interest and fees only. The annual engine gives no credit for it |
| RMD-1f | Premiums and fees are added to principal and are not tax-deductible in the model |
| RMD-1g | The document reader never fills a missing remedy term. The optional AI reader has the same fields, still needs a key and per-document approval, and never calculates risk |
