# Development queue

This is the authoritative work authorization list. PRODUCT_VISION.md defines the product; docs/METHODOLOGY.md defines the currently implemented financial rules; DECISIONS.md tracks unresolved choices; HANDOFF.md records execution state. TASKS.md remains the historical roadmap. If there is a conflict or missing authorization, stop and report it.

Status vocabulary: Draft, Approved, In Progress, Blocked, Ready for Review, Complete. Only an Approved task (or its existing In Progress continuation) may be executed. Owner approval is required for new methodology and new task scope; agents may propose but not self-approve changes. A task marked Complete requires its PR to have been merged by the owner. If main still says Approved but the active branch or PR has newer status, inspect that branch/PR instead of restarting.

## V04-PATHS — Analyst-anchored stochastic paths

Status: Complete — merged by the owner via PR #6 (merge commit 9e6b824, 2026-12-13). Post-merge ChatGPT review (PR #6 comment 7664546071) raised V04-I01..I04, addressed by V041-INTEGRITY below.
Dependency: V0.3 merged via PR #4.
Canonical branch: dev/v0.4-stochastic-paths
Scope: path generation, storage, diagnostics, and limited deterministic integration tests. No aggregate risk reporting or new financial methodology. Merging this queue authorizes using the existing documented V0.3 conventions for synthetic integration smoke tests only; F1–F7 remain open in DECISIONS.md.

### Requirements

1. Use year-by-year analyst anchors, preserving the deterministic engine. Generate uncertainty only in revenue levels, EBITDA margin and external reference rates. Keep other operating variables as configured/derived by the existing engine. Facility contractual floors and spreads stay in financing inputs.
2. Revenue: R[t] = anchor[t] * exp(sigma[t] * Z[t] - sigma[t]^2 / 2), with unit-variance marginal Gaussian shocks. Anchors are expected revenue levels, not medians. Derive growth from consecutive levels, using opening revenue for year one; validate positive anchor/denominator or explicitly reject unsupported zero-base growth conversions. Margins and rates use additive Gaussian shocks with analyst-configurable bounds, allowing negative EBITDA. Report clipping frequency and mean shifts; zero volatility must exactly reproduce valid deterministic anchors.
3. Volatility is manually configured, scalar or yearly array; decimal log-volatility, decimal margin shocks (0.04 = 4 percentage points), decimal rate shocks (0.01 = 100 bps). No empirical calibration. Synthetic example only: 0.10, 0.04, 0.01 respectively.
4. Correlated Gaussian innovations with analyst-provided symmetric positive semidefinite 3x3 matrix, unit diagonal, valid coefficients. Support singular matrices using a suitable factorization or explicitly reject unsupported singular inputs with a clear message; never silently repair invalid inputs. Correlation describes latent shocks, not necessarily transformed values. Example matrix [[1,.6,-.2],[.6,1,-.2],[-.2,-.2,1]] is illustrative only.
5. Shared stationary AR(1) persistence rho, initially 0 <= rho < 1. Initialize first shock as correlated N(0, C); Z[t]=rho*Z[t-1]+sqrt(1-rho^2)*epsilon[t]. Independent paths, correlated factors within a path. No future-information leakage.
6. Explicit seed, configurable path count (100 debugging, 1,000 quick, 10,000 normal subject to benchmarking), stable IDs, reproducible generator. Persist shocks, generated operating/market paths, anchors, volatility, correlations, persistence, seed, horizon, methodology/schema version and input/path-set fingerprints. Store numeric arrays in efficient transparent format (NumPy compressed arrays + JSON metadata acceptable); no pickled objects or committed large outputs. Document exact reproducibility limitations across environments.
7. Path generation must not depend on financing. Loading and reusing an identical saved set under alternative structures must not mutate it or consume different random draws. Future intervention randomness must use separate explicit streams.
8. Provide a simple interface to evaluate a generated path through V0.3, preserving reconciliation and recovery checks. Only limited synthetic smoke tests and benchmarks using existing V0.3 rules; label limitations F1–F7. Do not implement PD, LGD/EAD aggregation, EL or IRR yet. No changes to tax, recovery timing, covenant or refinancing methodology without owner approval.
9. Diagnostics by year: mean/median and percentiles of revenue; margin/rate mean/median; realized latent volatility, correlations and persistence; anchor deviations; clipping frequency; counts. Record undefined diagnostics explicitly (e.g., constant factors).
10. Preserve deterministic CLI and all prior tests. Add fixed-seed tests for zero volatility, reproducibility, save/load integrity, valid bounds and negative margin, invalid matrices/inputs, large-sample mean/correlation/persistence with justified tolerances, stable IDs, financing independence, and financial reconciliation. Benchmark generation separately from deterministic evaluation for 100 and 1,000 paths; 10,000 if practical. Report actual environment and runtime; do not fabricate results.
11. NumPy allowed if useful; pin/document dependencies consistently with project setup. No new paid services, UI, LLM calls, ML, automatic calibration, optimization, or covenant interventions. Synthetic data only. Document methodology, limitations, CLI, test results and handoff. Produce one PR for owner review, never merge.

Acceptance: all prior/new tests pass; paths reproducible and reusable; diagnostics and benchmark available; no unsupported empirical claims; original deterministic functionality preserved; open decisions explicitly documented.

## V041-INTEGRITY — Backend integrity, validation and reliability (V0.4.1)

Status: Complete — merged by the owner via PR #7 (merge commit 885b4fa, 2026-12-13). Correction cycle 1 resolved V041-R01/R02; ChatGPT re-review OWNER_DECISION_REQUIRED for R1 only; owner decided R1 (temporary supported-feature limitation).
Approval: owner instruction in a manual Claude session, 2026-12-13 ~03:14 UTC ("I authorize this development milestone"). Same instruction approved P1 and P2 (DECISIONS.md).
Dependency: V04-PATHS merged (PR #6).
Canonical branch: dev/v0.4.1-path-integrity. Lock and checkpoint protocol: HANDOFF.md.
Scope: correct V04-I01..I04 from the PR #6 review; structured synthetic stress-testing campaign; benchmarks. No new financial methodology; F1–F7 stay open; no V0.5 work.

### Requirements

1. **V04-I01 path and metadata integrity.** Verify the canonical input fingerprint on load. A versioned manifest binds input and path-set fingerprints. Validate metadata, array dimensions, schema versions and path identifiers. Clear errors for inconsistent or corrupted saved inputs; detect metadata and arrays from different simulations. Changing stored economic inputs (opening cash, recovery, operating, market...) must not silently change financial results.
2. **V04-I02 path immutability.** Defensive copies / immutable structures for saved inputs and metadata. Evaluating alternative financing structures cannot modify operating paths or economic assumptions. No full-array verification per path evaluation; validate at the path-set / batch boundary.
3. **V04-I03 coordination.** Documents reflect GitHub state (V0.4 merged; V0.4.1 current). Update this queue and HANDOFF.md at each checkpoint. Preserve future milestones and their approval gates.
4. **V04-I04 environment.** Align pyproject.toml, .python-version, requirements and CI with supported backend environments (Python 3.10–3.13). Keep Streamlit files for the future dashboard, but separate UI dependencies from the engine. Verify a clean-environment install.
5. **Stress-testing campaign** (outside regular CI where large): seeded, documented combinations of horizons; low/medium/high revenue volatility; persistence; positive/zero/negative correlations; singular and invalid matrices; negative EBITDA margins; extreme valid reference rates; multiple facilities and structures; maturities, repayment priorities, recovery assumptions; zero-volatility equivalence. At least 100 configurations × 1,000 paths where practical. Check: every path reconciles; invalid assumptions rejected; no unintended NaN/inf; debt and recovery constraints; alternative structures preserve operating paths; repaid lender investments never lose later; save/reload gives identical evaluation results. Reproduce failures minimally, fix implementation defects, add regression tests. Benchmark and identify bottlenecks without sacrificing accuracy. Never change assumptions or loosen tolerances to pass tests.
6. **Completion.** Full test suite; independently verify GitHub Actions; document original/final test counts, configurations and paths evaluated, defects found and fixed, limitations, benchmarks, files changed, next steps. One PR for ChatGPT review; never merge automatically.

Exclusions: V0.5 (PD/EAD/LGD/EL aggregation), ML, empirical calibration, covenant interventions, dashboard, paid services, scheduled-task changes.

## V042-CONTRACTS — Contract schema and rule architecture (V0.4.2)

Status: Complete — merged by the owner via PR #8 (merge commit cb13a67, 2026-12-13T05:39Z). ChatGPT final review READY_FOR_OWNER_REVIEW (PR #8 comment 7666724888).
Approval: owner instruction in a manual Claude session, 2026-12-13 ~04:47 UTC (product-vision expansion, "New approved milestone: V042-CONTRACTS"), effective after the PR #7 merge (done 04:46 UTC).
Dependency: V041-INTEGRITY merged (PR #7).
Canonical branch: dev/v0.4.2-contract-schema. Lock and checkpoint protocol: HANDOFF.md.

Scope:
1. Architectural audit of the backend: what to preserve, extend or adapt (docs/ARCHITECTURE_AUDIT_V042.md).
2. A versioned contract schema, as the stable interface between future deal ingestion (System B) and the engine (System A), covering:
   - **facilities:** ids and types, principal and commitments, seniority and recovery priority, lender participation, reference rate, spreads and floors, cash and PIK provisions, amortisation and maturity, fees (commitment, origination, amendment), cash sweeps, borrowing availability, refinancing and replacement provisions;
   - **interest policies:** cash-pay only, scheduled PIK, conditional PIK toggle, PIK capitalised within commitment, PIK outside commitment, cash-pay fallback. These are distinct and never interchangeable. Only currently supported calculations execute; the rest are flagged unsupported and never approximated;
   - **covenant rules:** typed and declarative with a validated registry of metrics, conditions and actions (no arbitrary code or expressions). Internal early warnings, contractual covenants and contractual events of default are kept separate. Unsupported timing (e.g. quarterly tests, cure periods under a year on an annual engine) is rejected for execution;
   - **provenance:** document id, version and hash, page/section, supporting text, extraction confidence (informational only), analyst confirmation, missing/ambiguous/unsupported issues, overrides with reasons. Provenance is kept separate from the normalized terms.
3. Deal versioning: immutable snapshots with parent ids; typed change requests with validation and before/after diffs; no silent changes to unrelated terms or to operating forecasts; origination changes distinguished from amendments during a simulated investment; explicit dependencies (e.g. sources and uses, opening cash) instead of silent edits to saved paths; fingerprints and traceability (path set ↔ contract version ↔ methodology version ↔ outcome).
4. Backward compatibility: a documented adapter to and from the existing financing inputs; exactly identical financial outcomes for supported terms (deterministic and stochastic); path generation stays independent of financing; the 149-test baseline, reconciliation and integrity protections are preserved; no weakened tests.
5. Documentation: future contractual execution architecture and event sequencing (no circularity, duplicate cash flows or look-ahead); implementation specifications and financial reference tests for the additional PIK policies (not implemented).
6. Tests listed in the owner's instruction, using synthetic agreements and deal sheets only; targeted randomized and mutation testing.

Exclusions:
- no AI agent, document extraction or dashboard;
- no unapproved financial rules (F1, F2, F6 and the other V0.5 choices remain open);
- no covenant execution;
- no paid services and no confidential data.

## V05-RISK — Contract-sensitive stochastic credit risk engine (V0.5)

Status: Complete — merged by the owner via PR #9 (merge commit eea0b47, 2026-12-13T16:30Z). ChatGPT final review READY_FOR_OWNER_REVIEW (PR #9 comment 7675979884) after correction cycles 1–2 (V05-R01, R02, R03, R03b).
Approval: owner instruction in a manual Claude session, 2026-12-13 ~05:42 UTC ("Begin V05-RISK"), after the PR #8 merge. All seven sub-steps V0.5.0–V0.5.6 are authorized within the scope below.
Dependency: V042-CONTRACTS merged (PR #8). Canonical branch: dev/v0.5-risk. Lock and checkpoint protocol: HANDOFF.md.

Approved methodology (recorded in DECISIONS.md):
- **F1 net operating losses:** explicit legacy mode (no carryforward); opening balance; path-specific accumulation and use; configurable annual utilization cap; indefinite carryforward; optional expiry only with explicitly specified and validated vintage mechanics. No refunds or carryback. Legacy results preserved exactly. Interest-deductibility limits and PIK tax timing deferred. Tax assumptions are economic inputs, not contract terms.
- **F2 borrowing availability:** full commitment; explicit annual borrowing-limit schedules; metric-based draw stops only where the metric, observation timing and opening-period information are explicit. Commitment, effective limit or incremental availability, and outstanding balance are kept separate. A lower availability never cancels or repays outstanding debt. An explicit no-new-draws-only deficiency treatment is supported. Unsupported: mandatory prepayments, complex borrowing bases, collateral eligibility, and covenant-linked draw restrictions. Revenue or EBITDA must not be used in place of eligible collateral. No look-ahead. Undefined or missing metrics need an explicit treatment. Treatment follows each contract.
- **F6 recovery timing:** nominal EL is primary; optional discounted economic loss uses an analyst recovery delay and a fixed discount rate (discounted recovery at default; PV of modelled loss at the analysis date). No double-counted post-default interest. Floating contractual discount rates and dated recovery cash flows deferred.
- F3, F4, F5, F7 and K1–K7 stay open. Current conventions are preserved and disclosed in results.

Approved reporting:
- annual and cumulative borrower proxy-default frequencies; first default timing and type;
- lender exposure at borrower default; separate loss-positive lender events;
- conditional EAD, including zero-EAD borrower defaults; exposure-weighted LGD; simple mean LGD;
- nominal claim and principal loss; EL over all paths, with EL = Σ losses / N = PD × conditional mean EAD × LGD_EW reconciled whenever total default exposure > 0;
- facility, borrower and lender levels; original and replacement cohorts; lender exit and repayment;
- horizon-limited results; nulls with reason codes. Lender hazard is deferred if the annual model can't support its denominator.

Uncertainty:
- 10,000 paths as an adjustable starting configuration;
- Wilson intervals, Monte Carlo standard errors, seeded bootstrap on the reserved stream (spawn key 2);
- event counts, convergence diagnostics, rare-event warnings, zero-default limits;
- deterministic zero-volatility results distinguished from sampling.

No adaptive stopping, importance sampling or calibration. Every output is labelled model-implied and uncalibrated.

Contract integration:
- runs through ContractVersion, preserving the contract, terms, economic-input, path-set, methodology and risk-settings fingerprints and the decision records;
- acknowledged partial-contract illustrations are allowed, prominently labelled;
- complete evaluations require dependencies resolved by reconciled economic inputs or a documented analyst assumption tied to contract and economic-input versions;
- derived verified path sets with unchanged arrays only for economic changes that provably don't alter generation, with lineage recorded; no silent regeneration;
- pure contract comparisons are distinguished from combined contract and economic-input comparisons.

Sub-steps (each an independently tested checkpoint):
- V0.5.0 PathOutcome extraction and immutable OutcomeSet.
- V0.5.1 Nominal risk aggregation and statistical uncertainty. Results before F1 and F2 are labelled development results.
- V0.5.2 Configurable NOL carryforward.
- V0.5.3 Contractual borrowing availability mechanics.
- V0.5.4 Economic dependency resolution and verified path reuse.
- V0.5.5 Optional discounted economic loss.
- V0.5.6 Integrated validation: independent reference calculation, hand examples, randomized stress and mutation tests, convergence. Demo: a synthetic contract run, plus altered supported terms on the same verified paths.

Exclusions: V0.6+ (only a validation demonstration of the paired comparison), AI agent, dashboard, paid services, confidential data, automatic merge, new financial methodology beyond the above. If a genuinely new methodology question arises, stop the affected part, document it, and continue independent approved work.

## V06-COMPARE — Paired contract comparisons and incremental credit-risk attribution (V0.6)

Status: Complete — merged by the owner via PR #10 (merge commit c269dff3bd11e2f1fb113b40b821995981bf47ba). ChatGPT final review READY_FOR_OWNER_REVIEW (PR #10 comment 7678471102) after correction cycles 1–2 (V06-R01..R04 resolved). Test baseline on main: 436.
Approval: owner instruction in a manual Claude session, 2026-12-13 ~16:33 UTC ("Begin V06-COMPARE"), after the PR #9 merge. All seven sub-steps V0.6.0–V0.6.6 are authorized within the scope below. Design: docs/V06_COMPARISON_PROPOSAL.md. Decisions V6-D1–D11 are approved as recorded in DECISIONS.md.
Dependency: V05-RISK merged (PR #9). Canonical branch: dev/v0.6-compare. Lock and checkpoint protocol: HANDOFF.md. Three-correction-cycle limit applies.

Sub-steps (each an independently tested checkpoint):
- **V0.6.0 Admissibility and basis.** Extend the V0.5 classification to a baseline plus several alternatives. Validate contract versions and terms, full economic-input, path-generation and array fingerprints, ordered path ids, methodology compatibility, evaluation scope, derived lineage, and risk settings where relevant. Refuse with reasons. A partial-contract illustration on either side keeps that limitation prominently.
- **V0.6.1 Paired estimators and migration.**
  - Δ borrower PD, Δ lender exposure-at-default frequency, Δ lender loss-positive frequency, Δ conditional EAD, Δ LGD_EW, Δ claim and principal loss, ΔEL, and optional F6 loss under matching settings.
  - Borrower and lender migration tables (common survivors, new, avoided and common defaults; timing and type changes).
  - ΔEL reconciled to the V0.5 EL difference.
- **V0.6.2 Decompositions.** Primary path-level decomposition (new-default, avoided-default, common-default severity split into exposure and LGD by the symmetric identity). Secondary portfolio Shapley split across PD, conditional EAD and LGD_EW. Kept distinct; null with reason when undefined; zero-EAD conventions never reported as an observed LGD; exact reconciliation.
- **V0.6.3 Paired uncertainty.**
  - Paired SE and normal interval when ≥ 20 paths change materially; paired Newcombe interval for ΔPD; shared-index paired bootstrap on spawn key 2.
  - Rare-event and zero-event warnings; marginal-interval disclosure and optional Bonferroni; deterministic and identical handling.
  - Incremental loss distributions and the descriptive worst-1% tail.
- **V0.6.4 Contractual attribution.**
  - One-at-a-time effects, total, interaction residual, pairwise interactions; exact Shapley for ≤ 6 feasible changes or documented groups.
  - Every subset goes through the contract versioning and execution gate on the same verified paths, with a fingerprint cache and a check that the full set reproduces the alternative.
  - Refuse ambiguous, conflicting or infeasible subsets.
  - Per-path attribution uncertainty; progress reporting.
- **V0.6.5 `V06-COMPARISON-1` output, CLI and synthetic demo.** Demo shows:
  1. identical PD with different EL;
  2. lower lender loss without lower borrower PD;
  3. interacting provisions;
  4. exact Shapley;
  5. a combined contract + economic comparison;
  6. a refused infeasible comparison.
- **V0.6.6 Integrated validation.** Reference cases R1–R8, an independent reference implementation, ≥ 200 randomized cases, seeded coverage experiments (regular, rare-event and degenerate; report actual coverage and Monte Carlo uncertainty; no tuning), mutation tests, and preservation of the 343 existing tests.

Exclusions:
- not implemented: V0.7 covenants, sub-annual timing and cure periods, unapproved PIK, V0.8 interventions, IRR or dated recoveries, calibration, optimization or negotiation advice, AI ingestion, dashboard;
- F3, F4, F5, F7 and K1–K7 stay open;
- no paid services, confidential data or extra permissions; no automatic merge.

## Roadmap (proposals; each needs separate owner approval)

| ID | Version | Objective | Status | Dependency / gate |
|---|---|---|---|---|
| V05-RISK | V0.5 | Contract-sensitive PD, LGD, EAD and expected loss | **Complete** (PR #9, eea0b47) | V042 merged |
| V06-COMPARE | V0.6 | Paired contract comparisons and incremental credit-risk attribution (docs/V06_COMPARISON_PROPOSAL.md) | **Complete** (PR #10, c269dff) | V05-RISK merged |
| V065-TIME | V0.6.5 | Subannual financial engine and contractual time architecture (docs/V065_TIME_ARCHITECTURE_PROPOSAL.md, docs/V065_FINANCIAL_REFERENCE_CASES.md, docs/V065_IMPLEMENTATION_PROPOSAL.md) | **Tranche I Complete** (PR #12 merged); **Tranche II Complete** (PR #13 merged, f3dce9d); **Tranche III Complete** (PR #14 merged, efccba3; T5, T6, T7 approved 2026-12-14; benchmark shortfalls documented) | V06 merged; owner approval per tranche |
| V07-COVENANTS | V0.7 | Executable covenant rules and conditional contractual rights (docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md, docs/V07_OBSERVATIONAL_CORE_SPEC.md, docs/V07_OBSERVATIONAL_CORE_VALIDATION.md, docs/V07_OBSERVATIONAL_CORE_GUIDE.md, docs/V07_NEXT_TRANCHE_IMPLEMENTATION_PROPOSAL.md) | Architecture accepted (PR #17, merged d006da7). Observational core CV0–CV4 merged (PR #18, 2a7c56a). **CV5 springing/liquidity, CV7 aggregate covenant risk reporting and CV8 paired comparison + exact Shapley attribution Ready for Review (independent-review corrections RISK-R01..R04 and residual R02b/R03b/R04b applied; awaiting re-review)** (owner authorization 2026-12-15; one PR from dev/v0.7-covenant-risk, checkpoints N1–N7, focused validation campaign, demo; not merged). CV11 workspace integration proposed (docs/V07_WORKSPACE_INTEGRATION_PROPOSAL.md, docs only, not authorized). CV6, CV9, CV10 not authorized | V06 merged; F2 approved; V065-TIME tranche III accepted (PR #14) |
| V07-WORKSPACE | V0.7 | CV11 integrated covenant workspace (docs/V07_COVENANT_WORKSPACE_GUIDE.md, docs/V07_COVENANT_WORKSPACE_VALIDATION.md, docs/V07_COVENANT_WORKSPACE_PERFORMANCE.md) | **Ready for Review** (W1–W7 implemented on `dev/v0.7-covenant-workspace`; nothing merged) | V07-COVENANTS merged (PR #19, 0f029ea) |
| AASC | — | Analyst-Anchored Stochastic Calibration (docs/AASC_TRANCHE_I.md); later tranches need owner authorization | Tranche I **merged** (PR #21, main 3023a84); Tranche II **merged** (PR #22, main 3b0937a); Tranche III **merged** (PR #23, main 6d45156); Tranche IV **merged** (PR #24, main db7f92f); CI timeouts **merged** (PR #25, main 7049814); Tranche V-A **merged** (PR #26, main e7ff2b2); Tranche V-B **merged** (PR #27, main e3f0d95); **Phase II real-transaction architecture: proposal only, Ready for Re-review** (PR #28; docs/aasc_phase2, dev/aasc-phase2-proposal; no implementation authorized) | V07-WORKSPACE merged (PR #20, e300137) |
| V08-INTERVENE | V0.8 | Conditional lender interventions and negotiated amendments | Draft | V07 |
| V09-RETURNS | V0.9 | Lender IRR and comparative risk-adjusted economics | Draft | V08; F6 dated recovery cash flows |
| V010-API | V0.10 | Stable backend API and agent integration interface | Draft | V09 (could start earlier, see below) |
| V10-UI | V1.0 | Interactive analyst dashboard | Draft | V010-API |
| V11-INGEST | V1.1 | AI document ingestion, source-grounded extraction, conversational modification | Draft | V10-UI; contract schema stable |
| V12-NEGOTIATE | V1.2 | Advanced negotiation assistance and constrained optimization | Draft | V11 |

**Proposed sequencing adjustments** (agent proposals, not approved):
1. **Time resolution before V0.7.** Quarterly covenant tests and short cure periods can't be represented faithfully by the annual engine. V065-TIME proposal merged (PR #11); tranche I approved and in progress; tranches II–III unapproved. V0.7 waits for tranche III acceptance or a separate owner decision.
2. **F2 before or within V0.5.** Revolver availability in distress drives payment-default timing, so it should be decided before relying on V0.5 default frequencies.
3. **Draft API earlier.** A read-only API surface (V0.10 draft) could start after V0.6, so System B integration design isn't blocked until V0.9. The V0.10 stability guarantee would stay last.
4. **Contract-PIK policies.** A small milestone after V0.5 could implement the contract-governed PIK policies specified in docs/PIK_POLICIES_SPEC.md (owner decision R1 future direction).

Future task specs are proposals until separately reviewed and approved by the owner. Do not treat merging one completed milestone as authorization for an unapproved next one.

## ANALYST-WORKSPACE-V0.1 — Credit Structuring Workspace (System B, limited acceleration)

Status: Correction cycle 1 (WS-R01–R03 and owner usability requirements) on dev/analyst-workspace-v0.1 (PR #15; not merged). Live AI extraction not tested against a real provider (no credentials); D-WS1–D-WS4 owner-approved with safeguards (D-WS1 temporary), see DECISIONS.md.
Approval: owner instruction in a manual Claude session, 2026-12-14 ("OWNER AUTHORIZATION — ANALYST WORKSPACE V0.1"), after PR #14 merged (efccba3; backend baseline 703 tests incl. 436 legacy). Deadline Wednesday 2026-12-16 midday Central.
Scope: D1 workspace foundation and service boundary; D2 operating forecast and two financing structures; D3 simulation configuration and live paired results (fallback deliverable); D4 dual-document ingestion and a provider-independent extraction interface (offline deterministic mode; live provider only with credentials AND explicit per-call user authorization); D5 source-grounded extraction schema, analyst confirmation and deterministic mapping to the contract schema; D6 attribution, path audit, export and reproducibility; D7 testing and interface refinement.
Limits: System B only. The accepted backend (System A) is unchanged and remains usable without Streamlit or any AI provider; the AI never calculates risk, edits financial code, invents provisions or bypasses validation. Not authorized: V0.7/V0.8/V0.9, the full future AI workspace, covenant execution, interventions, lender returns, new financial methodology, paid API usage, automatic external calls, deployment, schedules, merges.

## V065-TIME — Tranche III: dated outcomes, recovery, risk, comparison, performance (T5, T6, T7)

Status: Complete — merged by the owner via PR #14 (efccba3, 2026-12-14) after correction cycles 1–2 (TIII-R01, R01b, R02, R03); final independent acceptance PR #14 comment 7703090233. Performance shortfalls accepted as a temporary owner-approved exception (DECISIONS.md).
Approval: owner instruction in a manual Claude session, 2026-12-14 ("Owner Authorization — V065-TIME Tranche III"), after merging PR #13 (f3dce9d). Decisions TD20, TD21, TD22, TD25, TD30, TD31, TD32, TD37, TD40 approved (DECISIONS.md). V0.7, V0.8, V0.9, F3/F4/F5/F7/K1–K7, maturity funding permissions, calibration, schema migration and dashboards are not approved.
Scope: T5 V065-OUTCOMES-1 (claims, released-LTM recovery, dated recovery and ACT/365F discounting, lender ledger; T3, T8, T8c, T8d, T10); T6 V065-RISK-1 and V065-COMPARISON-1 (complete-population policy, V0.5/V0.6 estimators on dated outcomes, TD25 paired comparison, exact Shapley attribution, resolution reconciliation; T12); T7 batch architecture, deterministic workers, audit replay, validation, benchmarks and the Wednesday demonstration.

## V065-TIME — Tranche II: intra-year paths and dated debt engine (T3, T4a, T4b)

Status: Complete (PR #13 merged, f3dce9d).
Approval: owner instruction in a manual Claude session, 2026-12-13 ("V065-TIME Tranche II — Owner Authorization"), after merging PR #12 (40683ec). Authorizes T3, T4a and T4b only, in sequence. Decisions TD8–TD12, TD14, TD15, TD18, TD19, TD26–TD29, TD35, TD39 approved (DECISIONS.md). Tranche III, V0.7, V0.8, K1–K7, schema migration, AI ingestion and dashboards are not approved.
Scope: T3 V065-PATHS-1 intra-year paths bound to annual path sets; T4a dated term-loan ledger (exact dates, actual-balance accrual, resets and floors, amortisation, scheduled PIK, accrued vs settled, live ledger and released snapshots, dated payment-default proxy, same-date ordering diagnostics, taxes with actual financing deductions, annual-equivalent validation for term-loan-only structures; cases T1, T2, T3, T5, T13, T14); T4b revolver, commitment fees, dated availability, sweeps, maturity, refinancing on released LTM, replacement and partial funding (cases T6, T7, T10, T14a). Unsupported mechanics fail closed. Demonstration documentation for the owner's Wednesday review.
Gate: full regression at each checkpoint (436 legacy tests unchanged), one tranche II PR, ChatGPT review (max three correction cycles), owner merge. Never merge automatically.

## V065-TIME — Tranche I: calendar, contract time schema and operating foundations (T0–T2)

Status: Complete (PR #12 merged by the owner, 40683ec).
Approval: owner instruction in a manual Claude session, 2026-12-13 ~23:02 UTC ("Begin V065-TIME — Tranche I"), after merging PR #11 (2c61c9e). Authorizes T0, T1 and T2 only. Decisions TD1–TD7, TD13, TD16, TD17, TD23, TD24, TD33, TD34, TD36, TD38 approved as recorded in DECISIONS.md; all other V065 decisions deferred.
Scope: T0 pure calendar, grid and day-count library; T1 V065-CONTRACT-3 timing schema, optional time_grid input block and fail-closed adequacy gate (deferred terms as data only, never executable); T2 deterministic operating allocation, stubs, historical snapshots and TTM with missing-history hierarchy, annual F1 taxes with supplied financing deductions. Integrated validation of the tranche I portions of reference cases T1, T2, T4, T5, T8d, T9, T11.
Exclusions: T3–T7, V0.7, V0.8, K1–K7, automatic schema migration, tax instalments, business-day calendars, IRR, AI ingestion, dashboards, paid services.
Gate: full regression (436 existing tests unchanged), independent CI, tranche I PR, ChatGPT review (max three correction cycles), owner merge.

## V065-TIME — Subannual financial engine and contractual time architecture (V0.6.5) — PROPOSAL

Status: Proposal merged (PR #11, 2c61c9e). Tranche I approved and in progress (section above); tranches II and III **not approved**.
Review: ChatGPT architectural review (PR #11 comment 7679343102, OWNER_DECISION_REQUIRED) — six design findings addressed in revision 1 (architecture §15).
Deliverables: docs/V065_TIME_ARCHITECTURE_PROPOSAL.md, docs/V065_FINANCIAL_REFERENCE_CASES.md (T1–T14), docs/V065_IMPLEMENTATION_PROPOSAL.md.
Structure: three tranches, one canonical branch each — I foundations (T0–T2), II stochastic and debt engine (T3, T4a, T4b), III outcomes/risk/comparison/performance (T5–T7).
Decisions: only those in architecture §13.1 (TD1–TD7, TD13, TD16, TD17, TD23, TD24, TD33, TD34, TD36, TD38) are needed for tranche I; §13.2 (tranche II, incl. flagged TD11) and §13.3 (tranche III) stay open.
Gate: ChatGPT re-review, then explicit owner approval of tranche I only. V0.7 waits for tranche III acceptance or a separate owner decision.

## AASC — Tranche I: analyst forecast foundation and calibration preview (AASC-01, 02, 03, 04a)

Status: review corrections AASC-I-R01..R08 complete, awaiting independent re-review (PR #21) — authorized by the owner on 2026-12-16; PR #20 (CV11) was merged first (main e300137).
Canonical branch: dev/aasc-tranche-1. Documentation: docs/AASC_TRANCHE_I.md, METHODOLOGY §23, DECISIONS.md (AASC section).
Scope: versioned multi-period bear / base / bull forecast, CSV / Excel template and explicit workbook-cell import, manual editor, illustrative quantile-anchor preview; **preview only, no production effect**.
Not authorized: Tranche II (production marginals, bounded drivers, calibration uncertainty), III (cross-driver dependence), IV (temporal dependence), V (production integration), VI (attribution on calibrated forecasts). Do not start them without a separate owner authorization.

## AASC — Tranche III: cross-driver dependence and temporal persistence (AASC-06, AASC-07)

Status: **merged** (PR #23, main 6d45156; cleared READY_FOR_OWNER_REVIEW at 8d6ca4c). Review corrections AASC-III-R01..R07 complete (review on 21b0743, re-review on c1b8e07) — authorized by the owner on 2026-12-17 after PR #22 was cleared READY_FOR_OWNER_REVIEW at 95ac477 and merged (main 3b0937a). One PR from dev/aasc-tranche-3; stop for independent review; do not merge; Tranche IV not authorized.
Documentation: docs/AASC_TRANCHE_III.md, METHODOLOGY section 25, DECISIONS AASC-T3-D1..D8. Preview only: no production calculation, credit metric, financing, debt, covenant, comparison or attribution changes.

## AASC — Tranche II: statistical calibration and extreme-tail methodology (AASC-04b, AASC-05)

Status: **merged** (PR #22, main 3b0937a; cleared READY_FOR_OWNER_REVIEW at 95ac477) — review corrections R01..R07 complete — authorized by the owner on 2026-12-16 after Tranche I (PR #21) was cleared READY_FOR_OWNER_REVIEW at e074070 and merged by the owner (main 3023a84).
Canonical branch: dev/aasc-tranche-2. Documentation: docs/AASC_TRANCHE_II.md, METHODOLOGY section 24, DECISIONS (AASC Tranche II).
Scope: methodology registry (piecewise normal, piecewise Student-t, bounded log / logit, deterministic), extreme-tail measures, economic support review, calibration sensitivity, specification provenance in the approval ledger, calibration workspace; **preview only**.
Not authorized: Tranche III (cross-driver correlation and temporal shock dependence), Tranche IV (integration with production stochastic paths).

## AASC — Tranche IV: contractual credit engine integration (AASC-08)

Status: **merged** (PR #24, main db7f92f; cleared READY_FOR_OWNER_REVIEW at f4c7383, comment 7958291785). Review corrections AASC-IV-R01..R10 complete (review on d1381ae, re-review on 2ca713e); CI timeouts raised in the separate PR #25 (main 7049814; docs/CI_TIMEOUT_NOTE.md) — authorized by the owner on 2026-12-21 after PR #23 was cleared READY_FOR_OWNER_REVIEW at 8d6ca4c and merged (main 6d45156). One PR from dev/aasc-tranche-4; do not merge; Tranche V not authorized.
Documentation: docs/AASC_TRANCHE_IV.md, METHODOLOGY section 26, DECISIONS AASC-T4-D1..D12.
Scope: opt-in adapter credit_engine/aasc/contractual feeding approved, current AASC operating paths into the canonical V0.3 contractual engine with complete baseline binding, reconciliation and parity gates, canonical credit outputs, lender cash-flow ledger with IRR / NPV, same-path term-sheet comparison, financing-structure attribution, immutable records and a minimal workspace tab. Default production behaviour, V0.4 paths, contract semantics and metric definitions unchanged.
Not authorized at the time: Tranche V (comprehensive dashboard, operating-risk / dependence / path attribution, dated AASC evaluation, revenue build-up, OID / fee economics).

## AASC — Tranche V-A: integrated analytics, underwriting dashboard and explainability

Status: **merged** (PR #26; cleared READY_FOR_OWNER_REVIEW at 30bfd00, comment 7996745711; owner merge 2026-12-23, main e7ff2b2).
Documentation: docs/AASC_TRANCHE_VA.md, docs/AASC_TRANCHE_VA_SHAPLEY_PROPOSAL.md, METHODOLOGY section 27, DECISIONS AASC-T5A-D1..D10.
Scope: path inspection by canonical replay; credit and lender-economics visualizations with populations, uncertainty, statuses and CURRENT / HISTORICAL; editable supported term sheets on identical paths; financing-only Shapley waterfall; saved evaluations in workspace package format 5 (replay restore, historical only); population-level legacy V0.4 comparison; underwriting dashboard tab; expanded-attribution proposal.
Not authorized at the time: expanded Shapley implementation (authorized later as Tranche V-B), unsupported clauses, dated covenant execution, new distribution families, Student-t copulas, OID / fees, revenue build-up mapping.

## AASC — Tranche V-B: comprehensive operating, dependence and financing attribution

Status: **merged** (PR #27; cleared READY_FOR_OWNER_REVIEW at 30381d1, comment 8095656461; owner merge 2026-12-28 UTC, main e3f0d95). Review corrections AASC-VB-R01..R08 complete (review comments 8017470168 on fea520c and 8048956974 on 977c988; docs/AASC_TRANCHE_VB.md sections 11-12) — authorized by the owner on 2026-12-23 after PR #26 was cleared READY_FOR_OWNER_REVIEW at 30bfd00 (comment 7996745711) and merged (main e7ff2b2).
Documentation: docs/AASC_TRANCHE_VB.md, METHODOLOGY section 28, DECISIONS AASC-T5B-D1..D22.
Scope: exact Shapley attribution (K <= 7, 128 coalitions, 128,000 path evaluations) of marginal-distribution, whole-correlation-matrix, common-persistence and supported financing players on the identical innovations (Procrustes-aligned factor coupling); horizon default frequency, borrower / lender EL, lender NPV when fully resolved; IRR shown, not attributed; sampling uncertainty, one-at-a-time effects, interactions, coalition feasibility, reconciliation, empirical CRN study; opt-in dashboard section 9; the two V-A presentation corrections (comment 7996745711).
Not authorized: approximate Shapley, Student-t copulas, new distribution families, unsupported financing clauses, expanded package limits, dated covenant execution, changes to canonical financial calculations, any later tranche.

## AASC — Phase II: real-transaction underwriting platform architecture (proposal only)

Status: **Ready for Re-review** (PR #28, dev/aasc-phase2-proposal). Independent review CHANGES_REQUESTED at 97d3f16 (comment 8160910176, P2-R01..R05); corrections and implementation-readiness work authorized by the owner on 2026-12-28 and complete. Documentation, specifications and read-only evidence only. Do not merge without the owner. **No implementation tranche is authorized.**
Documentation: docs/aasc_phase2/00_EXECUTIVE_SUMMARY.md (index), documents 01 to 17, spec/, evidence/. Decisions AASC-P2-P1..P14, all PROPOSED.
Unchanged: application code, financial calculations, existing tests, CI, Shapley limits.
Proposed next, **Draft, not authorized**: P2-0 test-time headroom (document 14); P2-1 synthetic transaction ingestion and deterministic reconciliation (document 15).

## UI-PRO: professional presentation of the workspace

Status: **Ready for Review** (branch dev/ui-professional). Approval: owner instruction in a manual Claude session, 2026-12-30 ("fix those and overall make the application more professional ... start on this").
Scope: wording, number formats, layout and explanatory text of the existing pages. No financial calculation, stored value or test of behaviour changed.
Next, approved in the same instruction as separate pull requests: FEE-1 (OID, upfront fees, lender IRR), then RMD-1 (default remedies).

## FEE-1: OID, upfront fees and lender IRR

Status: **Ready for Review** (branch dev/oid-upfront-fees, stacked on UI-PRO). Approval: owner instruction 2026-12-30. Methodology: METHODOLOGY section 29; DECISIONS FEE-1, FEE-2.

## RMD-1: default remedies

Status: **Ready for Review** (branch dev/default-remedies, stacked on FEE-1). Approval: owner instruction 2026-12-30. Methodology: METHODOLOGY section 30; DECISIONS RMD-1.
