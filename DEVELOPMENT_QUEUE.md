# Development queue

This is the authoritative work authorization list. PRODUCT_VISION.md defines the product; docs/METHODOLOGY.md defines the currently implemented financial rules; DECISIONS.md tracks unresolved choices; HANDOFF.md records execution state. TASKS.md remains the historical roadmap. If there is a conflict or missing authorization, stop and report it.

Status vocabulary: Draft, Approved, In Progress, Blocked, Ready for Review, Complete. Only an Approved task (or its existing In Progress continuation) may be executed. Owner approval is required for new methodology and new task scope; agents may propose but not self-approve changes. A task marked Complete requires its PR to have been merged by the owner. If main still says Approved but the active branch or PR has newer status, inspect that branch/PR instead of restarting.

## V04-PATHS — Analyst-anchored stochastic paths

Status: Ready for Review on dev/v0.4-stochastic-paths (approved by owner merge of PR #5; awaiting independent review and owner merge).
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

## Future tasks (not authorized by this PR)

| ID | Objective | Status | Dependency |
|---|---|---|---|
| V05-RISK | First modeled default event; borrower vs investment exposure; conditional EAD/LGD, expected loss and uncertainty | Draft | V04-PATHS merged; F1/F6 and material exposure decisions approved |
| V06-COMPARE | Matched path deal structure comparisons, attribution and paired uncertainty | Draft | V05-RISK |
| V07-COVENANTS | Distinct early warnings, pricing triggers and contractual breaches | Draft | V06-COMPARE; F2 decisions |
| V08-INTERVENE | Conditional lender interventions, continuation, costs, success/failure, no look-ahead | Draft | V07-COVENANTS |
| V09-RETURNS | Lender cash-flow returns, IRR and recovery timing | Draft | V08-INTERVENE; F6 |
| V10-UI | Analyst interface and auditable exports | Draft | V09-RETURNS |

Future task specs are proposals until separately reviewed and approved by the owner. Do not treat merging one completed milestone as authorization for an unapproved next one.
