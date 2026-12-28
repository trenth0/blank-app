# 8. Model risk and empirical validation roadmap

Status: **PROPOSED**. The project holds **no real performance data**. Its simulated default frequencies follow from analyst assumptions.
They are **not** empirically validated default probabilities.

## 8.1 What has been shown, and what has not

| Claim | Evidence |
|---|---|
| The arithmetic does what the documents say | Strong: hand cases, 1,922 tests, exact replay, independent review of each tranche |
| Simulation error is measured | Good: intervals and standard errors |
| Assumptions for one borrower are reasonable | Depends entirely on the analyst |
| Default frequencies match real outcomes | **None** |
| Recoveries match real outcomes | **None** |
| An outside party has validated the model | **None.** Reviews so far were by an AI reviewer working with the owner |

## 8.2 Assessment by topic

"Data" means real-world data that the project does not have.

| Topic | Today | What it would take | Data? | Priority |
|---|---|---|---|---|
| Historical forecast error | None | Past forecasts against actual results, by horizon. Management forecasts in merger proxies are public and could start a small, biased sample | **Yes** (part public) | High |
| Empirical marginal calibration | Analyst percentiles | Set spread from forecast errors of comparable companies, with sample size shown | **Yes** | High, after the above |
| Correlation estimation | Analyst matrix | Company-level growth and margin changes; short annual samples give wide intervals | **Yes** | Medium |
| Regime-dependent dependence | None | Recession and normal periods estimated separately. Too few recessions for strong claims | **Yes** | Low |
| Tail dependence | None with a Gaussian copula | First a sensitivity: how much do results move with a higher correlation in stress? A new copula needs separate approval | No, then yes | Medium |
| Distribution choice | Alternatives can be compared by marginal | Re-run the same deal with each eligible distribution and report the range | No | **High, cheap** |
| Sampling convergence | Calculated, not shown in AASC | Show running estimates; state a path count for a target error | No | **High, cheap** |
| Model specification uncertainty | Disclosed | Compare annual with dated engine, and with and without sweep, revolver and recovery conventions | No | Medium |
| Parameter uncertainty | One set of assumptions | A named range for each key assumption, and the range of results | No | High |
| Out-of-sample testing | None | Fix the method, then test on deals not used to set it | **Yes** | After calibration |
| Backtesting | None | Rebuild past underwriting cases with information available then | **Yes** | After calibration |
| Realized borrower outcomes | None | Defaults, amendments and payment-in-kind switches on private loans. Mostly proprietary; public fund filings give marks, not underwriting forecasts | **Yes** (mostly private) | Long term |
| Recovery uncertainty | One constant multiple | A range of multiples first; a distribution only with evidence | No, then yes | **High** for the range |
| External benchmarks | None | Published default and recovery studies as a plausibility check only: different borrowers, definitions and periods | Partly public | Medium |
| Validation documentation | Methodology, decisions, reviews | A single model document: purpose, limits, evidence, open findings, owner | No | High |

## 8.3 Recommended order

1. **Be open about sensitivity (no data needed).** For the demonstration, report the range across: refinancing leverage cap, recovery
   multiple, correlation, distribution, and path count. This is the most useful step for a credit reader.
2. **One model document.** Collect purpose, limits and evidence in one place, written for a reviewer.
3. **A small public forecast-error study.** Compare management forecasts in public proxies with later results where companies still
   reported. State the biases: only acquired companies, and few remain public afterwards. Use it to challenge percentiles, not to set
   them.
4. **External human review** by a credit or model-validation professional, with findings published.
5. **Calibration only if real data is obtained** legally, with enough observations and a pre-registered test.

**A warning about sample size.** Defaults are rare. Take one year of 200 loans, with defaults assumed independent. Suppose we decide
"4%" when there are 6 or more defaults and "2%" otherwise. We would be wrong about one time in five either way (21% if the true rate is
2%, 19% if it is 4%). Real defaults cluster, which makes it worse. Precise-looking calibration from such data would be less honest than the
present, openly judgmental approach.

## 8.4 Language rules

| Do not say | Say |
|---|---|
| "The PD is 12%" | "12% of simulated paths default under these assumptions" |
| "95% confident" | "95% sampling range; does not cover errors in the assumptions" |
| "Validated model" | "Arithmetic tested; not validated against outcomes" |
| "The optimal structure" | "The highest value among the structures tested" |
| "Margin causes 60% of losses" | "Changing the margin assumption accounts for 60% of the modelled change" |
