# 1. Engine capability audit

Status: **PROPOSAL-ONLY AUDIT**, revision 2, at main `e3f0d95` (AASC Tranches I to V-B merged). No code changed.

## 1.1 How the audit was done

A capability is called executable only if it ran. Three sources of evidence were used:

1. `evidence/capability_probe.py` (output in `evidence/capability_probe_output.txt`): 40 calls to existing public entry points on
   synthetic inputs. Each line is `EXECUTES`, `REFUSED` with the engine's own message, or `IMPORTER` with the importer's own status.
2. The shipped demonstrations `examples/dated_risk_demo.py` (200 paths) and `examples/covenant_risk_demo.py --paths 40`, both run to
   completion for this audit.
3. The regression tests named in the tables. They were not re-run one by one here; the full suite runs in CI on the exact head.

The 15 hand-worked cases of document 11 were compared with the annual engine: 661 figures, largest difference 1.7e-13. A field-by-field comparison
of the proposed package with every canonical input is in `spec/field_inventory.csv`.

**Status codes**

| Code | Meaning |
|---|---|
| **DONE** | Fully implemented and independently cleared |
| **RESTR** | Implemented, but restricted to particular workflows or conventions |
| **NOT-AASC** | Implemented on a canonical route, not integrated with AASC |
| **PART** | Partially implemented |
| **PROP** | Proposed, not authorized |
| **NO** | Unsupported (refused, or no such input) |
| **HIDDEN** | Possible with existing components, not exposed in the dashboard |

**Priority:** 1 = before the first real-transaction demonstration; 2 = soon after; 3 = later or on demand; "–" = no work needed.

**Three canonical routes** are referred to throughout:

- the **annual engine** (`credit_engine/waterfall.py`; METHODOLOGY 2–9);
- the **dated engine** (`credit_engine/timing/`; METHODOLOGY 16–18), monthly or quarterly, with stub periods;
- the **covenant observer** (`credit_engine/covenants/`; METHODOLOGY 20–22), on the dated engine only.

AASC (`credit_engine/aasc/`; METHODOLOGY 23–28) uses **only the annual engine**.

## 1.2 Main findings

1. **The calculation core is real.** The annual engine, contract gate, AASC simulation, lender ledger, comparison and exact Shapley
   attribution all execute and reconcile on synthetic inputs.
2. **There is no check against the analyst's own model.** `evaluate.deterministic_reconciliation` compares the AASC adapter with the
   canonical engine, not with a source workbook. This is the largest gap for real use.
3. **Import covers operating drivers only.** Opening balances, facilities, recovery, refinancing and statistical settings are entered
   as JSON or by hand. Two unit errors pass as `ready` without a specific warning (probe section C): a money line typed in USD
   thousands, and revenue growth typed as `2` meaning 2% (the magnitude warning starts at 3.0).
4. **Prices cannot change over a facility's life.** `cash_spread` and `pik_rate` are single numbers. A list is refused. A two-year PIK
   period or a margin step-down cannot be represented.
5. **Lender returns exclude OID and upfront fees**, which are refused at the contract gate.
6. **Returns depend on when the lender's exposure is resolved.** In the probe, a loan matured after the forecast ended and no path repaid it early. With
   claims left `unresolved`, return metrics existed only for the 140 of 200 paths that defaulted. That is a feature of this example, not a
   general rule: a loan repaid early is resolved inside the horizon (RC-A9). The program labels such results conditional, which is correct.
7. **The dated engine and covenant observer are strong but separate.** Neither can be used with an AASC run.

## 1.3 Financial forecasting

| Capability | Status | Modules | Methodology | Tests | Depends on | Material limitations | Priority |
|---|---|---|---|---|---|---|---|
| Revenue and growth | DONE | `inputs.py`, `aasc/drivers.py` | 2, 3, 23 | `test_operating`, `test_aasc_forecast` | opening revenue | Growth is the input; levels are derived. An imported level is recorded for reconciliation only and is not converted to growth | 1 (convert or tie out levels) |
| EBITDA and margin | DONE | same | 2, 3, 23 | same | EBITDA definition | One EBITDA for leverage, coverage, refinancing and recovery. No pre/post stock-compensation split | 1 (definition field) |
| Operating expenses | PART | `inputs.py` | 2 | `test_operating` | margin | Only the margin plus `other_operating_cash_costs` (USD m, tax-deductible, below EBITDA). No cost lines | 3 |
| Cash conversion | HIDDEN | `waterfall.py` rows | 3 | `test_operating` | – | CFADS and FCF exist per year; the ratio to EBITDA is not reported | 1 (report line) |
| Capital expenditure | DONE | `inputs.py` | 2, 8 | `test_operating` | revenue | % of revenue only; maintenance and growth split | – |
| Working capital | RESTR | `inputs.py` | 2, 3 | `test_operating` | revenue change | % of **incremental** revenue, −1 to 1. A balance-based or days-based model must be converted | 1 (conversion rule) |
| Cash taxes | RESTR | `taxes.py`, `waterfall.py` | 3.1 | `test_tax_loss` | tax D&A, financing cost | NOL settings available. All cash interest, fees and PIK are deducted in full: no interest limitation, no purchase-accounting detail | 2 |
| Historical statements | PART | `aasc/schema.py` | 23 | `test_aasc_forecast` | – | Historical driver values (periods 0, −1, …) can be stored. No income statement, balance sheet or cash flow statement | 2 |
| Opening balance sheet | PART | `inputs.py`, `aasc/contractual/baseline.py` | 2, 26 | `test_aasc_t4_credit` | closing date | Opening revenue, cash, minimum cash, tax losses and facility principal only. No sources and uses | 1 |
| Acquisition adjustments | NO | – | – | – | – | No pro forma, synergies or run-rate schedule. Adjusted figures can only be typed in as the input | 2 (disclosure), 3 (model) |
| Annual, quarterly, stub | annual DONE; quarterly and stub NOT-AASC | `timing/` | 16–18 | `test_timing_operating`, `test_dated_*` | fiscal-year convention | AASC is annual with full years. The dated engine allocates annual values to months | 1 (timeline decision), 2 (integration) |
| Historical vs forward metrics | RESTR | `timing/history.py`, `waterfall.py` | 17.3 | `test_dated_risk` | – | The annual engine uses the year's own EBITDA. The dated engine uses the last **released** LTM | 2 |

## 1.4 Contractual financing

| Capability | Status | Modules | Methodology | Tests | Depends on | Material limitations | Priority |
|---|---|---|---|---|---|---|---|
| Senior secured term loans | DONE | `facilities.py`, `waterfall.py` | 2, 3 | `test_facilities`, `test_structures` | – | Security is only a rank (`recovery_priority`), not collateral | – |
| Revolvers | DONE | `facilities.py`, `availability.py` | 3, 5 | `test_facilities`, `test_availability` | minimum cash | Draw only to restore minimum cash; renewal is an analyst input (F4 open); term-out refused (F3 open) | – |
| Delayed-draw term loans | NO | gate in `contracts/`, `timing/contract_time.py` | 16 | `test_contracts_schema`, `test_timing_contract` | uses of proceeds | Type refused. The dated engine also requires funding on the closing date | 2 |
| Multiple tranches | DONE | `facilities.py` | 2 | `test_structures`, `test_randomized` | – | Tested to 8 facilities | – |
| Opening funded balances | DONE | `inputs.py` | 2 | `test_validation` | closing balance sheet | One entry per facility | – |
| Reference rates and floors | DONE | `inputs.py`, `waterfall.py` | 3 | `test_facilities` | rate forecast | One reference rate for all facilities; no hedges, no credit spread adjustment field; other benchmarks refused | 2 (hedges) |
| Cash interest | RESTR | `waterfall.py` | 3 | `test_facilities` | – | Charged on the **opening** balance, once a year; one spread for life; no step-downs | 1 (scheduled spreads) |
| PIK interest and elections | fixed PIK DONE; schedule and elections NO | `waterfall.py`, `contracts/registry.py` | 3, PIK_POLICIES_SPEC | `test_pik_policy_reference` | K1–K7 | Constant whole-life PIK only, on term loans. A yearly list, borrower election and revolver PIK (R1) are refused | 1 (schedule), 2 (election) |
| OID and upfront fees | NO | gate in `contracts/adapter.py` | 26 | `test_contracts_behaviour` | sources and uses | Refused; absent from lender returns | 1 |
| Commitment fees | DONE | `waterfall.py` | 3 | `test_facilities` | revolver | Flat rate, revolvers only; no ticking fee | 2 |
| Scheduled amortization | DONE | `waterfall.py` | 3 | `test_facilities` | – | % of original principal; yearly list allowed | – |
| Mandatory and voluntary repayment | DONE | `waterfall.py` | 5 | `test_sweep` | – | From the sweep only; no asset sales, no call premium | 2 (premium) |
| Cash sweeps | RESTR | `waterfall.py` | 5 | `test_sweep` | minimum cash | One percentage for life; leverage step-downs and a minimum threshold refused or absent | 2 |
| Liquidity requirements | DONE | `waterfall.py` | 3, 4 | `test_operating` | – | One constant minimum cash; a shortfall is a warning, not a default | – |
| Maturity and refinancing | RESTR | `refinancing.py`, `waterfall.py` | 6 | `test_refinancing`, `test_maturity_decisions` | analyst market inputs | Capacity = min(leverage test, coverage test). The market settings are the same on every path (F5, F7 open) | 1 (sensitivity), 3 |
| Covenant testing | NOT-AASC | `covenants/` | 20–22 | `test_cov_*` | dated engine | Observes; never changes cash flows. Annual and AASC routes only allow a labelled partial illustration | 2 |
| Breaches and cure periods | NOT-AASC | `covenants/monitor.py`, `observe.py` | 20 | `test_cov_cv3_monitor`, `test_cov_cv4_observe` | analyst notice inputs | Notice and cure **clocks** observed; equity cures not modelled | 3 |
| Default mechanics | RESTR | `waterfall.py`, `timing/ledger.py` | 4, 17 | `test_operating`, `test_dated_term_loans` | – | Payment-default and maturity-default proxies only. A path stops at the first default: no cure, sponsor support or workout | 2 (disclose), 3 |
| Recovery waterfalls | RESTR | `recovery.py` | 7 | `test_recovery` | EV multiple | One value pool; one deterministic multiple | 2 |
| Priority of claims | DONE | `recovery.py` | 7 | `test_recovery`, `test_randomized` | – | Absolute priority; no collateral split, guarantor leakage or intercreditor terms | 3 |
| Restructuring costs | DONE | `recovery.py` | 7 | `test_recovery` | – | % of EV plus a fixed priority amount | – |
| Lender participation | DONE | `facilities.py`, `lender.py` | 2, 26 | `test_aasc_t4_returns` | – | Constant share per facility; default 0% in replacements | – |

## 1.5 Statistical and risk methods

| Capability | Status | Modules | Methodology | Tests | Depends on | Material limitations | Priority |
|---|---|---|---|---|---|---|---|
| Bear/base/bull interpretation | DONE | `aasc/schema.py`, `calibration.py` | 23 | `test_aasc_forecast`, `test_aasc_calibration` | percentiles | The analyst states what percentile bear and bull mean; base is the median | – |
| Marginal calibration | DONE | `aasc/calibration.py`, `methods.py` | 23, 24 | `test_aasc_calibration`, `test_aasc_t2_*` | approval | Judgment, not estimated from data | 2 (evidence) |
| Normal and Student-t | DONE | `aasc/methods.py`, `kernels.py` | 24 | `test_aasc_t2_methods` | nu rationale | Piecewise quantile forms through the anchors | – |
| Bounded and unbounded | DONE | `aasc/methods.py` | 24 | `test_aasc_t2_methods` | bounds | Anchors exactly on a bound are refused | – |
| Gaussian copula | DONE | `aasc/dependence.py`, `joint.py` | 25 | `test_aasc_t3_*` | matrix | Same matrix every period | – |
| Correlation matrix validation | DONE | `aasc/dependence.py` | 25 | `test_aasc_t3_dependence` | – | Validated, never repaired | – |
| Singular matrices | DONE | `aasc/dependence.py` | 25 | `test_aasc_t3_dependence` | acknowledgement | Needs explicit acknowledgement | – |
| Temporal persistence | DONE | `aasc/joint.py` | 25 | `test_aasc_t3_joint` | – | One AR(1) coefficient for all drivers | 3 |
| Joint operating paths | DONE | `aasc/joint.py` | 25 | `test_aasc_t3_joint` | approvals | At most 12 drivers, 10 periods, 20,000 paths, 600,000 cells | – |
| Convergence diagnostics | HIDDEN | `risk/uncertainty.py` | 14 | `test_risk_residual`, `test_risk_aggregate` | – | V0.5 calculates running estimates and batch-means errors; AASC does not chart them | 1 (display) |
| Sampling uncertainty | DONE | `risk/uncertainty.py`, `lender.py` | 14, 26 | `test_aasc_t5a_analytics` | – | Wilson intervals, Monte Carlo errors, bootstrap. Sampling only, not model error | – |
| PD, EAD, LGD, EL | DONE | `risk/aggregate.py`, `aasc/contractual/evaluate.py` | 14, 26 | `test_risk_aggregate`, `test_aasc_t4_credit` | – | Model-implied frequencies, never calibrated PDs | – |
| Default timing and shortfalls | DONE | `risk/`, `analytics.py` | 14, 27 | `test_risk_r03_timing` | – | Year of default only on the annual route | – |
| Recovery uncertainty | NO | – | 7 | – | recovery data | The multiple is a constant; LGD varies only with EBITDA and debt | 2 |
| Tail dependence | NO (disclosed) | – | 25 | – | data | The Gaussian copula has no tail dependence for correlations below 1 | 2 (sensitivity first) |
| Calibration and correlation uncertainty | PART | `aasc/calibration.py`, `comprehensive.py` | 24, 28 | `test_aasc_t5b_attribution` | alternatives | Alternatives can be compared; no parameter distribution | 2 |

## 1.6 Lender economics

| Capability | Status | Modules | Methodology | Tests | Depends on | Material limitations | Priority |
|---|---|---|---|---|---|---|---|
| Lender cash-flow ledger | DONE | `aasc/contractual/lender.py` | 26 | `test_aasc_t4_returns` | lender share | Annual, year-end flows. Funding at par | 1 (upfront economics) |
| Cash vs accrued interest | DONE | same | 26 | same | – | PIK is non-cash and only reaches the lender as principal | – |
| Principal repayment | DONE | same | 26 | same | – | – | – |
| Recovery proceeds | RESTR | same | 26 | same | – | Received in the default year. A delay exists only in V0.5 discounting and the dated engine | 2 |
| Terminal claims | DONE | same | 26 | same | horizon | Analyst must choose `unresolved` or book value; no refinancing model beyond the horizon | 1 (forecast to maturity) |
| Lender IRR | RESTR | same | 26 | `test_aasc_t4_returns`, `test_aasc_t4_review_r1`, `_r2` | above | No OID or fees; annual periods | 1 |
| NPV | RESTR | same | 26 | same | discount rate | Same exclusions | 1 |
| Cash multiples | RESTR | same | 26 | same | – | Same exclusions | 1 |
| Hurdle achievement | DONE | `analytics.py` | 27 | `test_aasc_t5a_analytics` | hurdle | Curve over many hurdles available | – |
| Conditional vs unconditional | DONE | `lender.py`, `analytics.py` | 26, 27 | `test_aasc_t5a_review_r1` | – | Denominators always shown | – |
| Deal, facility and lender level | PART / HIDDEN | `lender.py` | 26 | `test_aasc_t4_returns` | – | The ledger holds facility totals and lender flows; IRR statistics are shown only for the lender's combined position | 2 |

## 1.7 Explainability and governance

| Capability | Status | Modules | Methodology | Tests | Depends on | Material limitations | Priority |
|---|---|---|---|---|---|---|---|
| Financing-only Shapley | DONE | `aasc/contractual/compare.py` | 26, 27 | `test_aasc_t4_compare` | – | At most 6 groups; five editable terms in the dashboard | – |
| Comprehensive Shapley | DONE | `aasc/contractual/comprehensive.py` | 28 | `test_aasc_t5b_*` | complete reference | At most 7 players, 128 coalitions, 128,000 path evaluations. Lender NPV only if every path of every coalition is resolved | – |
| Common random numbers | DONE | `comprehensive.py` | 28 | same | – | Extreme-scale rounding observation in the diagnostic study (deferred issue D-1) | 3 |
| Path inspection | DONE | `analytics.py` | 27 | `test_aasc_t5a_analytics` | – | Replays one path exactly | – |
| Exact deterministic reconciliation | RESTR | `evaluate.py`, `reconciliation.py` | 26 | `test_aasc_t4_credit` | – | Engine against engine only. **Not against the analyst's model** | 1 |
| Evaluation record integrity | DONE | `record.py` | 26 | `test_aasc_t4_review_r1`, `_r2` | – | Fingerprints detect change; they do not prove who wrote a record | – |
| Approval ledgers | DONE | `aasc/schema.py`, `calibration.py`, `dependence.py` | 23–25 | `test_aasc_t2_approval` | – | A typed name, not an authenticated user. No approval step for opening balances, terms or recovery | 1 |
| CURRENT / HISTORICAL | DONE | `record.py`, `compare.py`, `comprehensive.py` | 26–28 | `test_workspace_aasc_t5a_review_r1` | – | – | – |
| Package import/export | DONE | `workspace/aasc_state.py` | 27 | `test_workspace_aasc_t5a_review_r1` | – | 20 MiB; about 2,290 paths at 5 periods | 2 |
| Reproducibility | DONE | `joint.py`, `record.py` | 25, 26 | `test_aasc_t3_joint` | versions | Bit-for-bit within the recorded environment | – |
| Numerical limits | DONE | `lender.py`, `comprehensive.py` | 26, 28 | `test_aasc_t5b_review*` | – | Unrepresentable results are withheld, not approximated | – |
| Computational budgets | DONE | `compare.py`, `comprehensive.py` | 26, 28 | `test_aasc_t5b_attribution` | – | Retained unchanged by this proposal | – |

## 1.8 Possible today, but not shown in the dashboard

The probe ran each of these through existing functions. None needs new methodology.

- **Deterministic bear, base and bull cases** through the contract engine (`operating_years` + `assumptions_document` +
  `forecast_contract`). The AASC page shows only the base trajectory as a check.
- **Convergence** of the simulated default frequency.
- **Facility-level lender cash flows** (in every evaluation record).
- **Cash conversion** and **debt service coverage** (CFADS ÷ (cash interest + fees + amortization)), from existing row values.

## 1.9 Not verified by this audit

- Browser behaviour, screen readers, mobile layout and browsers other than Chrome: only the earlier tranche evidence exists.
- Performance on another machine, or above the sizes in section 2.8.
- Any claim about accuracy against real borrowers. No such evidence exists (document 08).
