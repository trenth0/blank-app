# Dated credit risk: analyst guide and owner walkthrough (V065 tranche III)

**Synthetic data only. Illustrative parameters, not empirical calibration.** Default frequencies here are model-implied counts under stated assumptions, using a no-grace missed-payment proxy. They are not calibrated probabilities of default, ratings, or a legal view of default. Nothing here has had institutional validation or professional review.

## 1. Reproduce it

```bash
python examples/dated_risk_demo.py --json examples/dated_risk_demo_output.json   # ~4 s, 200 paths
python -m unittest discover -s tests                                              # 675 tests
python benchmarks/dated_bench.py --paths 1000 --ledger 3                           # optional timing
```

The saved output is `examples/dated_risk_demo_output.txt` (text) and `examples/dated_risk_demo_output.json` (structured, for a dashboard). Re-running gives identical output; the fingerprints identify the inputs.

## 2. Analyst guide: the eleven steps of the demo

1. **Assumptions.** The shipped synthetic software borrower (revenue 100, cash 15, minimum cash 10) has three facilities:
   - revolver 25 (rank 1, undrawn);
   - first-lien term loan 200 at +4.5% with 1% a year amortization (rank 1, the lender holds 10%);
   - second-lien loan 50 at +6.5% cash plus 2% PIK (rank 2).

   The run uses the "downside" forecast as its anchor, 200 paths, seed 20261212 and a five-year horizon (2027–2031). Recovery is valued on the last released LTM EBITDA × 6.5, less a 5% restructuring cost and 2.0 of priority claims, and is received 12 months after the default.
2. **Annual paths.** The annual forecast is randomized around the anchor (V04-PATHS: revenue, margin and reference-rate shocks with correlation and persistence).
3. **Intra-year allocation.** Each year's revenue, EBITDA and rate are spread over its 12 months so that they add back exactly to the annual numbers (largest error about 1e-15).
4. **Dated contract.** The demo uses quarterly interest, fees and amortization, with statements released 45 days after each quarter and an annual sweep paid 90 days after year-end. It records every convention it accepts (`conventions_in_force`). The scope must read `all_contract_terms_executed`; otherwise the run is a PARTIAL illustration.
5–6. **Execution and defaults.** Every path is run through the dated ledger. Here **57 of 200 paths default** (28.5%; Wilson 22.7–35.1%), all as payment defaults, in fiscal years 2029–2031.
7–8. **Exposure, recovery, PD/EAD/LGD/EL.**
   - Conditional EAD is 272.68 and exposure-weighted LGD is 52.6%.
   - Borrower EL is 40.911, and the identity PD × CEAD × LGD = EL holds.
   - For the lender (10% of the first lien), 57 defaults expose it and all 57 cause a loss. Its EL is 2.2451, or 11.2% of its opening exposure.
9. **Alternatives on the same paths.** Using common paths removes path-to-path noise from the difference between structures (it lowers comparison variance); it does not remove sampling uncertainty, so every difference still carries an interval.
   - **Revolver 25 → 40:** PD −15 pp (30 defaults avoided, 27 defaults later), lender ΔEL −1.12.
   - **Second-lien spread +2 pp:** PD +5.5 pp.
   - **First-lien amortization 1% → 5%:** PD +52 pp. Faster deleveraging needs cash the borrower does not have in this downside.
10. **Attribution.** Exact Shapley of the change in BORROWER expected loss (not lender expected loss) over the three changes (8 contracts, each executed separately):
    - amortization +47.17;
    - revolver −12.44;
    - spread +7.44.

    These sum exactly to the total of +42.17. One-at-a-time effects differ because the changes interact.
11. **Audit.** Path P000005 defaults on 2030-01-01 because it misses a second-lien interest payment of 1.2067. You can check it by hand:
    - Claims: first lien 194.5, revolver 25.0, second lien 53.1309 + 1.2067.
    - LTM EBITDA 27.3657 (measured 2029-09-30, released 2029-11-14).
    - EV = 27.3657 × 6.5 = 177.88.
    - Distributable = 177.88 × 0.95 − 2.0 = 166.98.
    - The first lien and the revolver share rank 1 pro rata: 166.98 × 194.5 / 219.5 = 147.96 and 19.02.
    - The second lien recovers 0. The lender recovers 10% × 147.96 = 14.80 on 2031-01-01.

**Reading the outputs.** In the JSON:
- `risk.status_counts` and `risk.complete_population` come first: if any path is refused, no PD or EL is published.
- `risk.borrower_default` holds PD, timing and conditional EAD.
- `risk.losses.value` holds the approved V0.5 borrower, lender, facility and cohort blocks. Their "annual" indices are fiscal-year buckets of the default date.
- `risk.uncertainty` holds Wilson intervals, standard errors and the bootstrap.
- `risk.discounted` holds the optional economic view.
- `comparison.alternatives[].losses.value` holds paired metrics, migration, decompositions and paired intervals.
- `attribution` holds the Shapley components, one-at-a-time effects and interactions.
- `audit` holds one path's outcome record and lender ledger.

**How to compare structures.**
1. Fix the borrower, seed and settings, and build one `PathBatch`.
2. Describe each alternative as a contract change.
3. Prepare it as a `DatedContract`; unsupported terms are refused here.
4. Evaluate every alternative on the same batch.
5. Run `compare_dated`.
6. Inspect migrations path by path, not only averages.
7. Use `attribute_dated` only for pure contractual changes.

## 3. Owner technical walkthrough (plain language)

**Why the analyst forecast anchors the simulation.** The model does not invent a business plan. It shakes the analyst's own annual forecast up and down to show what happens if reality is better or worse. Every path is "the analyst's plan, plus a plausible surprise".

**Correlation and persistence.** Correlation makes revenue and margin tend to move together, as they do in a real downturn. Persistence makes a bad year more likely to be followed by another bad year. More of either means deeper, longer stress and more defaults, because cash shortfalls compound.

**Why annual totals are preserved monthly.** The monthly split only decides when cash arrives within each year, not how much. Keeping the totals fixed means that any difference from the annual engine comes from timing, not from changing the forecast.

**The financing waterfall.** On each date the engine works in a fixed order:
1. Accrue interest daily on actual balances.
2. Recognize the operating cash earned so far.
3. Fix what is due: tax the day after year-end, then interest, fees, amortization and maturities.
4. Draw the revolver if allowed.
5. Pay in order: tax, interest and fees, scheduled principal, maturities, and finally discretionary sweeps and revolver paydown.

The first obligation that cannot be paid is the default date.

**Why default timing matters.** A borrower can look fine at year-end yet miss a June interest payment (reference case T3). Timing also changes what lenders can see. Recovery uses only financial statements released before the default, so a later default is valued on later information.

**Claims and recoveries.**
- **Claim.** Each lender's claim is principal (including capitalized PIK) plus interest and fees owed but unpaid on the default day. Undrawn revolver commitments do not count, and there is no penalty interest.
- **Value.** The business is valued at the last reported LTM EBITDA × multiple, less restructuring cost, plus spare cash, less priority claims.
- **Waterfall.** Value is paid by rank: senior first, and pro rata within a rank.
- **Lender share.** The lender's loss is its share of each facility's loss. Recovery arrives a set number of months later. Discounting at a fixed rate is optional, and the nominal loss stays primary.

**How PD, EAD, LGD and EL reconcile.**
- PD = defaults / paths.
- Conditional EAD = total exposure at those defaults / defaults.
- LGD = total loss / total exposure on the same defaults.
- EL = total loss / paths.

So EL = PD × EAD × LGD exactly, and the engine checks it every time. The simple average of per-path LGDs is reported separately and is not used in EL.

**Why common random numbers help.** Every structure sees exactly the same 200 futures. A change therefore shows up as "this path stopped defaulting" or "this path defaulted earlier", with no sampling noise from different scenarios. That is why a small sample can still give a sharp paired difference.

**What Shapley attribution measures and does not.** It shares the total change in expected loss among several contract changes. It averages each change's effect over every order in which the changes could be added, so the shares add up exactly. It does not prove that the changes are independent, does not forecast real-world causality, and is only computed when every combination is a valid, executable contract.

**Why the model is not empirically calibrated.** Volatilities, correlations, recovery multiples and costs are illustrative inputs, not estimates from default data. The numbers show the consequences of those assumptions, not real-world probabilities.

**What the engine cannot execute (it refuses or does not model):**
- covenants and their remedies, grace periods, acceleration, default interest and cross-default;
- business-day calendars;
- amortization on stub periods;
- revolver funding of maturity principal. A maturity gap while an undrawn non-maturing revolver exists is refused. With the shipped structure over 7 years this happens on some paths, which is why the demo uses 5 years.
- integrated returns (IRR or MOIC);
- calibrated PDs.

## 4. Hand-verifiable reference cases

| Case | Inputs | Expected |
|---|---|---|
| T8 claims | FL 100 at 9%, SL 50 at 11%, 30E/360, July interest unpaid on 31 July | claims 100.75 and 50.458333 |
| T8 waterfall | LTM 18 × 6 × 0.95 − 2 | 100.6 to the first lien, 0 to the second; lender (40%) EAD 40.30, recovery 40.24, loss 0.06 |
| T8d discounting | 12-month delay, 10%, ACT/365F | 2028-07-31; 366 days → 40.24 / 1.1^(366/365) = 36.572267 |
| T10b | replacement 100 at 9%, lender 30%, 60% recovery | EAD 30.225, recovery 18.135, claim loss 12.090, principal loss 11.865 |
| T12 | four quarterly paths, debt service 4 vs 3 | PD 75% → 50%, EL 37.5 → 25.0, avoided default −12.5 (default timing comes from the ledger; the fixed loss of 50 per default is an illustrative estimator fixture, not an integrated recovery output) |

## 5. Interview-style questions

1. *Why is PD not the lender's loss probability?* The borrower can default while the lender has no exposure, for example after being repaid at an earlier refinancing (T10a). Both frequencies are reported separately.
2. *What happens if one path cannot be executed?* No population PD or EL is published. The report lists the refused paths and reasons and labels any partial counts. Refused paths are neither survivals nor defaults.
3. *What if recovery cannot be valued?* The default still counts in PD. EL and LGD are reported as undetermined, never zero, never imputed (T8c).
4. *Why value recovery on released LTM?* At the default date lenders only know statements already published; using year-end or post-default figures would be look-ahead.
5. *Why can the annual and dated engines disagree?* Because of intra-year cash timing, daily accrual, next-day tax settlement, dated amortization, refinancing timing and recovery valuation. These differences are shown in a separately labelled reconciliation, never as a contract effect.
6. *Is the six-group Shapley fast enough?* About 52 s at 100 paths was measured. About 112 minutes at 10,000 paths on two workers is an estimate, not a measurement (docs/V065_BENCHMARKS.md).
7. *Can I trust 57 / 200?* It is a simulation count under the stated assumptions. The Wilson interval (22.7–35.1%) only covers sampling noise, not model or parameter error.

## Correction cycle 1 (TIII-R01 to R03): what changed for an analyst

- Outcome sets and path batches are now read-only and re-verified whenever risk, comparison or attribution uses them; a set with a dropped, duplicated or reordered path is refused, and a hand-built set is labelled a custom reference population that never compares with a batch population.
- Recovery settings are always re-validated; edited settings with an old fingerprint are refused.
- Attribution reuses the V0.6 eligibility rules: groups that change the same term (including parent and child terms) are refused, multi-change groups need documentation, only origination changes are allowed, and the evaluation budget is enforced. A supplied alternative must be the identical evaluation of the full change set, not merely have equal losses. Every attribution output, including a refusal, carries its full basis.
- The resolution reconciliation is an unverified side-by-side diagnostic: differences may include more than timing if the two runs are not of the same contract and economics.
