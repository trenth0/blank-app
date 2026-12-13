# Long-term validation strategy (proposal)

**Status: PROPOSAL** for owner review, prepared during V0.4.1. It describes how the backend should be validated as it grows. Adopting any element that needs new data, tools or methodology requires owner approval. It introduces no machine learning, external AI calls, paid data or calibration.

## 0. Two different questions

| | **Software robustness and internal consistency** | **Predictive accuracy** |
|---|---|---|
| Question | Does the code do exactly what the documented methodology says, for every valid input, reproducibly? | Do the model's outputs (default frequencies, losses) match what actually happens to real borrowers? |
| Evidence | Hand calculations, independent re-implementations, invariants, randomized and planted-defect tests, statistical checks of the simulator | Comparison with observed outcomes on real, representative data, out of sample |
| Status today | **Strong and growing** (V0.2–V0.4.1) | **None.** All data are synthetic; no outputs are calibrated or validated against reality |

Passing every test in the left column says **nothing** about the right column. Reports must keep the two apart. Simulated frequencies must always be labelled "model-implied, not calibrated".

## 1. Independent mathematical reference calculations

- **Hand-calculated cases** for every formula, with the arithmetic in the test docstring (the established practice since V0.2).
- **Independent re-implementation** of key calculations in a deliberately simple style: plain loops, no shared helpers. Compare against the production code on randomized inputs. Candidates:
  - the annual waterfall for one facility (closed-form checks);
  - the recovery waterfall (sort by priority, then pro rata);
  - V0.5 aggregation (§10 of docs/V05_RISK_PROPOSAL.md);
  - path transforms (lognormal revenue, clipping, AR(1) recursion). These are already re-derived on every load since V0.4.1.
- **Identities checked on every run:** cash and debt reconciliation; maturity due = cash + refinancing + unpaid; recovery value + residual equity = distributable value; EL = PD × E[EAD|D] × LGD_EW (V0.5).
- **Spreadsheet cross-check** (optional): export one path's yearly table and confirm it in an independent spreadsheet built from the documented formulas.

## 2. Property-based and randomized testing

- **Already in place:** seeded randomized structures (`tests/test_randomized.py`, 300 cases) and the stress campaign (`validation/stress_campaign.py`, standard and edge profiles).
- **Proposed properties** to add as they become relevant:
  - **Monotonicity, with care:** more debt never reduces interest; a higher recovery multiple never lowers recovery. Some intuitive monotonicities are **false** in this model (e.g. more cash sweep can raise maturity risk), so each property must be derived from the methodology, not intuition.
  - **Invariance:** relabelling facility IDs, or reordering facilities that are equal in every priority, leaves borrower totals unchanged; scaling all currency inputs by k scales all currency outputs by k (homogeneity), up to rounding.
  - **Boundaries:** zero volatility equals the deterministic forecast; zero debt gives no lender metrics; a recovery multiple of 0 means recovery from cash only.
- A **property-based testing library** (e.g. Hypothesis, free and open source) could replace the hand-rolled generators later. This is a new development dependency, so it needs owner approval.

## 3. Mutation testing (do the tests catch defects?)

- **Done in V0.4.1:** planted financial defects (ignore seniority, operating path depends on structure, overpayment) and integrity defects (skipped verification, exposed internal arrays, bypassed verification token, reassignable IDs). Every one was detected after one weak check was strengthened (docs/VALIDATION_V041.md).
- **Proposal:**
  - keep a versioned list of planted defects, rerun before each milestone, and require detection;
  - optionally add a mutation tool (e.g. mutmut or cosmic-ray, free) run occasionally, outside CI, with surviving mutants reviewed by hand.

## 4. Regression testing

- **Frozen reference outputs:** the V0.2 example (already exact), the V0.3 shipped scenarios, and V0.4 path fingerprints for fixed seeds. Store small JSON or CSV "golden files" with hashes. Any intended change must update them explicitly, with an explanation in the PR.
- **Every defect** found gets a permanent minimal regression test (practice since V0.2; R1 and V041-R01/R02 in V0.4.1).
- **CI** runs the full suite on Python 3.10, 3.12 and 3.13 plus a clean install, on every pull request.

## 5. Statistical distribution verification (simulator)

- **Already in place** (fixed seeds, 5-standard-error tolerances with the derivations written out): revenue mean = anchor; median = anchor × e^(−σ²/2); unit latent variance; latent correlation; persistence; zero-persistence independence.
- **Proposed additions:**
  - **Distributional tests:** Kolmogorov–Smirnov or Anderson–Darling on standardised latent shocks against N(0, 1).
  - **Joint structure:** sample covariance against C with a Wishart-based tolerance.
  - **Persistence at longer lags:** ρ^k.
  - **Clipping:** shares against the analytic Gaussian tail probability.
  - **Coverage studies:** repeat with many seeds and check that nominal 95% intervals cover the truth about 95% of the time. This is slow, so run it outside CI.

## 6. Monte Carlo convergence testing (V0.5+)

- Standard error ∝ 1/√N: check the slope on a log-log plot of SE against N for PD, EL and LGD_EW.
- Batch means and bootstrap must agree within tolerance.
- **Seed stability:** estimates across independent seeds must agree within their stated uncertainty (a chi-square test across seeds).
- **Paired comparisons:** the variance of differences under common random numbers must be smaller than with independent paths (V0.6).
- Publish each milestone's convergence table next to its results.

## 7. Extreme borrower and financing scenarios

- Keep and extend the **edge profile**:
  - very long horizons, refinancing chains, rank-1 and near-singular correlations, persistence near 1;
  - heavy clipping, single-path sets, very large and zero-size structures;
  - closed markets, extreme recovery settings.
- **Deterministic extremes:** zero revenue growth with negative margins (certain default); massive equity cushions (no default); all debt maturing in year 1; every facility at the same priority.
- **Numerical extremes:** very large and very small currency scales, to check for overflow and catastrophic cancellation.

## 8. Future historical backtesting and empirical calibration (not authorised)

These activities would require **owner approval, real data and new methodology**. They are listed for planning only.

- **Data:** licensed or public default and recovery datasets for comparable loans, and borrower financial histories. Licensing, privacy and confidentiality reviews come first; the CLAUDE.md rule of no confidential data stays in force until changed by the owner.
- **Backtesting design:** out-of-time and out-of-sample splits, with forecasts frozen before outcomes are known:
  - discrimination: AUC/Gini of model-implied PD rankings;
  - calibration: observed against simulated default frequencies by bucket, with binomial or Hosmer–Lemeshow-style tests;
  - LGD accuracy: observed against modeled recovery, with workout-timing adjustment (needs F6).
- **Calibration** of volatilities, correlations and recovery multiples would be a separate, documented, owner-approved methodology, kept apart from the analyst-anchored inputs. Its validation must use data not used for fitting.
- **Model-risk governance:** a model inventory, assumption register (DECISIONS.md), change log, independent review (the current ChatGPT reviewer role), and limits of use.

## 9. Cadence

| When | What |
|---|---|
| Every pull request (CI) | Full unit, regression and statistical tests; campaign slice; clean install |
| Every milestone | Full stress campaigns (standard + edge, several seeds); planted-defect suite; benchmarks; validation report like docs/VALIDATION_V041.md |
| Occasionally / pre-release | Mutation tool; coverage studies; independent spreadsheet cross-check |
| Only after owner approval | Real-data backtesting and calibration |
