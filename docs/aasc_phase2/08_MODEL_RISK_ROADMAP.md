# 8. Model risk and validation framework

Status: **PROPOSED**, revision 2. The project holds **no real performance data**. Simulated default frequencies follow from analyst assumptions. They are
model-implied. They are **not** observed, and **not** calibrated probabilities.

## 8.1 What has been shown, and what has not

| Claim | Evidence |
|---|---|
| The arithmetic does what the documents say | Strong: hand cases (document 11), 1,922 tests, exact replay, independent review of each tranche |
| Simulation error is measured | Good: ranges and standard errors |
| The engine reproduces an analyst's model | **Not shown for any real model.** This is what P2-1 builds |
| Assumptions for one borrower are reasonable | Depends on the analyst |
| Default frequencies or recoveries match real outcomes | **None** |
| An outside party has validated the model | **None.** Reviews so far were by an AI reviewer working with the owner |

## 8.2 Ten kinds of model risk

| Risk | Example | How to detect it | Validation needed | Limits |
|---|---|---|---|---|
| **1. Implementation error** | Unpaid interest counted as received | Hand cases; independent recalculation; identities; planted defects; exact replay | Every P2 tranche: cases written before code | Cannot find a rule that is coded correctly but wrong |
| **2. Financial methodology** | Interest on opening balances; first default ends the path; recovery without delay | Reconciliation to real analyst models; comparison of annual and dated engines; outside review | Written reason for each convention; effect measured on several deals | Some choices have no single right answer |
| **3. Analyst forecast error** | Base case too optimistic | Compare past forecasts with results; compare the base case with history and with management's case | A forecast-error study with real data | Every deal is different; past errors may not repeat |
| **4. Distribution misspecification** | Tails too thin; bounds in the wrong place | Re-run with each eligible distribution and other percentiles; show the range | Sensitivity on every real case; later, data on forecast errors | Sensitivity shows importance, not truth |
| **5. Correlation error** | Growth and margin move together more than assumed | Re-run at higher and lower correlations; break-point for each important pair | Reasons for each pair; later, estimates **with** ranges | Short annual histories give very wide ranges |
| **6. Persistence uncertainty** | A bad year is followed by another | Re-run at several values, including zero and high | As above | One common value for all drivers is itself a simplification |
| **7. Tail dependence** | Everything goes wrong together in a crisis | Compare the frequency of joint bad outcomes with a stress-correlation run; add hand-made crisis scenarios | A new dependence method needs separate approval | A Gaussian copula has no tail dependence below correlation 1: joint extremes may be **understated** |
| **8. Recovery uncertainty** | 6x assumed, 3x received, two years later | Range of multiples, costs and delays; compare with published recovery studies for plausibility | Range shown beside every loss figure | One fixed multiple makes LGD look more certain than it is |
| **9. Refinancing market** | The market is closed in the maturity year | Range of leverage caps and coverage tests; closed-market scenario | Shown beside every default frequency for loans that mature within the horizon | The same market is assumed on every path, so timing risk is missing |
| **10. Sampling uncertainty** | 1,000 paths give 12% ± 2% | Ranges; running estimates; a second seed | State the target precision before choosing the number of paths | Shrinks with more paths. **The other nine do not** |

**Reading the ranges.** A sampling range answers only "what if we had drawn other random numbers?" It must never be described as confidence in the
default frequency.

## 8.3 Why a passed reconciliation is not calibration

Reconciliation compares two **deterministic** calculations on the **same** inputs. It says nothing about:

- whether revenue will grow 10%, or how far it could fall;
- how wide the distributions should be, or how drivers move together;
- how often such borrowers default, or what lenders recover.

Two models can agree to the dollar and both be wrong about the future. The base case is also only one path; default risk lies in the others. So the
workflow approves statistical assumptions separately, and every page says "reconciled inputs, judgmental risk assumptions".

Even full reconciliation of all three cases tests just three points of each distribution, not the probabilities attached to them.

## 8.4 Validation roadmap

| Step | Work | Data? | When |
|---|---|---|---|
| 1 | Hand cases, recalculation, planted defects for the transaction workflow | no | P2-1 |
| 2 | Sensitivity set on every real case: refinancing cap, recovery multiple, correlation, persistence, distribution, second seed | no | P2-4 |
| 3 | Convergence shown for default frequency and expected loss | no | P2-4 |
| 4 | One model document: purpose, limits, evidence, open findings | no | P2-6 |
| 5 | Outside human review by a credit or validation professional, with findings published | no | P2-6 |
| 6 | Benchmark: published default and recovery studies as a plausibility check. Different borrowers, definitions and periods | partly public | P2-12 |
| 7 | Forecast-error study: management forecasts in public merger documents against later results | public, small, biased | P2-12 |
| 8 | Estimated marginals and correlations with ranges | **yes** | after 7 |
| 9 | Backtest: rebuild past deals with information available then; fix the method first | **yes** | after 8 |
| 10 | Calibration to realized defaults, tested on deals not used to set it | **yes**, mostly private | long term |

**Benchmarks are not calibration.** Agreement with a published average could be luck. Disagreement could have a good reason.

**A warning about sample size.** Take one year of 200 loans, with defaults assumed independent. Suppose we decide "4%" when there are 6 or more
defaults and "2%" otherwise. We would be wrong about one time in five either way (21% if the true rate is 2%, 19% if it is 4%). Real defaults
cluster, which makes it worse. Precise-looking calibration from such data would be less honest than the present, openly judgmental approach.

## 8.5 Language rules

| Do not say | Say |
|---|---|
| "The PD is 12%" | "12% of simulated paths default under these assumptions" |
| "95% confident" | "95% sampling range; does not cover errors in the assumptions" |
| "Validated model" | "Arithmetic tested; not validated against outcomes" |
| "Reconciled, so reliable" | "Reproduces the analyst's deterministic model" |
| "The optimal structure" | "The highest value among the structures tested" |
| "Margin causes 60% of losses" | "Changing the margin assumption accounts for 60% of the modelled change" |
