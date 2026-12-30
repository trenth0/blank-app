# 13. Private credit decision support

Status: **PROPOSED** vision. It says which answers the existing program can give, and what is missing. All results are model-implied under stated
analyst assumptions.

## 13.1 The aim

Help an analyst answer a committee's questions with numbers that can be traced and limits that can be seen. The program supports a judgment. It
does not rate, price, approve or recommend.

## 13.2 Twelve questions

| Question | Answer to show | Available today? | What the analyst must still judge |
|---|---|---|---|
| 1. What is the probability of modelled default? | Share of paths that default, by year and type, with a sampling range | Yes | Whether the assumptions deserve belief. It is not a calibrated PD |
| 2. How much capital is exposed at default? | EAD on defaulted paths: average and range, borrower and lender | Yes, conditional on default | Draws before default; undrawn commitments |
| 3. What is the expected economic loss? | Expected loss in dollars and % of exposure; principal loss apart | Yes, undiscounted | The recovery multiple, which is one fixed number |
| 4. How much liquidity remains in bad conditions? | Cash plus undrawn revolver by year: bear case, and the 5th percentile path range | Yes, partly displayed | Minimum cash; whether a revolver would really be available |
| 5. How does refinancing risk develop? | By year: debt against capacity at several leverage caps; share of maturity defaults | Per path yes; view no | The future debt market |
| 6. What is the lender paid for the risk? | Contractual yield, realized IRR range, NPV at the required return, expected loss, side by side | Partly (no contractual yield, OID or fees) | What return is fair for risks the model leaves out |
| 7. How do two term sheets compare? | Differences on identical paths, with ranges; a table of paths where each does better | Yes, five editable terms | Whether the borrower would accept |
| 8. Which operating assumptions matter most? | Exact Shapley contributions to the change in expected loss | Yes | Whether the alternative assumptions are plausible |
| 9. Which protections improve bad outcomes? | Effect of each supported term on expected loss and liquidity, alone and together | Yes for amortization, maturity, floor. Covenants no | Legal enforceability, negotiation |
| 10. How does more spread affect lender and borrower? | Section 13.4 | Yes, by repeated evaluation | Competition, relationship, behaviour |
| 11. What is the chance of reaching a hurdle return? | Share of paths at or above the hurdle, with undefined and unresolved paths counted | Yes, without OID and fees | The hurdle |
| 12. When does the deal become unattractive? | Section 13.5 | By hand, one change at a time | What "unattractive" means for this lender |

Questions 1 to 3, 7, 8 and 11 describe a **reconciled** deal only when they come from the transaction workflow (document 02).

## 13.3 Risk-return frontier (future, needs its own authorization)

**Purpose.** Show candidate structures side by side, so that a trade-off is visible. Not to pick one.

**Design**

- **Grid, not search.** The analyst lists candidate structures in advance: spread, amortization, maturity, floor, participation, and later PIK and OID. All
  combinations are counted and shown, including the bad ones.
- **Same everything else.** One reconciled reference, one approved run, identical operating paths. Every candidate is a labelled counterfactual.
- **Vertical axis:** lender NPV at a stated required return. IRR is not used as the axis: its population changes between structures.
- **Horizontal axis:** the analyst's choice of lender expected loss, default frequency, or average of the worst 5% of outcomes.
- **Feasibility limits** are typed first: for example minimum coverage in the base case, or maximum default frequency.
- **Sampling error** is drawn on every point, and on the **difference** between points, which is smaller because paths are shared.
- **Dominated** means: another candidate is no worse on both axes and better on one, by more than the sampling range. Others are "not distinguishable".
- A result at the edge of the grid is flagged: the best value may be outside.
- Unresolved or refused candidates are listed, not dropped.

**Cost.** One evaluation of 1,000 paths takes 2 to 5 seconds on two cores. A grid of 60 structures takes a few minutes. A later tranche would set
its own limit. The Shapley limits are not affected.

**Words.** "Highest NPV among the 60 structures tested, under these assumptions." Never "optimal".

## 13.4 A higher spread does not always help the lender

A higher spread raises contractual income. It also takes cash from the borrower, which can cause earlier defaults, weaker refinancing and smaller
recoveries. Which effect wins depends on the deal.

`evidence/spread_probe.py` shows this with the **existing** engine on one invented borrower: 1,000 identical paths, a loan of 160, four years, lender
share 10%, required return 10%, USD millions.

| Spread | Paths that default | Lender expected loss | Mean interest received | Lender NPV (standard error) | Paths with IRR below 10% |
|---|---|---|---|---|---|
| 3% | 10.1% | 0.043 | 4.542 | −1.476 (0.013) | 100.0% |
| 5% | 14.4% | 0.136 | 5.768 | −0.534 (0.022) | 96.8% |
| 7% | 21.1% | 0.318 | 6.782 | 0.307 (0.036) | 7.4% |
| 9% | 34.4% | 0.484 | **7.312** | 1.036 (0.048) | 10.3% |
| 12% | 66.9% | 0.650 | 6.637 | 1.667 (0.060) | 14.3% |
| 16% | 96.6% | 0.505 | 4.417 | 1.778 (0.054) | 10.2% |
| 20% | 100.0% | 0.571 | 3.237 | 1.658 (0.046) | 9.8% |

**What it shows**

- Interest actually **received** rises, peaks near 9%, then falls, although the contractual rate keeps rising.
- Expected loss does not move in one direction.
- The share of paths below the hurdle falls sharply, then **rises again**, then falls.
- NPV stops improving at high spreads; the last three points are close relative to their errors.

**What it does not show.** The high NPV at spreads where nearly every path defaults comes from a modelling convention: recovery is paid in the
default year, without delay, legal contest or loss of customers. No lender should read it as attractive. This is why default frequency, loss and
NPV must always be shown together, and why the analyst sets feasibility limits first.

## 13.5 When would the deal become unattractive?

A **break-point table**: change one assumption at a time from the reconciled case until a limit chosen in advance is crossed, such as NPV below zero or
default frequency above a stated level.

| Assumption | Unit of change | Notes |
|---|---|---|
| Revenue growth, EBITDA margin | percentage points, all periods | Needs a new forecast version, so it is a separate counterfactual run |
| Refinancing leverage cap | 0.5x | Same paths |
| Recovery multiple | 0.5x | Same paths |
| Reference rate | 0.50% | Same shocks |
| Growth–margin correlation | 0.1 | Existing attribution handles the change |
| Loan amount or share | – | Contract counterfactual |

The table shows the break-point with its sampling range, or "not reached within the tested range". It also tests two or three assumptions **together**,
because failures often come from combinations.

## 13.6 How Shapley attribution connects assumptions to results

```
distributions (each driver) ─┐
correlation matrix ──────────┼─► same underlying random numbers ─► operating paths ─┐
persistence ─────────────────┘                                                      ├─► engine ─► default, EL, NPV
financing terms (groups) ───────────────────────────────────────────────────────────┘
```

- **Reference:** the reconciled deal with its approved assumptions. **Target:** the same deal with stated alternatives.
- Each changed assumption is a **player**. All combinations are evaluated, up to 7 players, 128 combinations and 128,000 path evaluations. These limits stay.
- Each player's contribution is its average effect over all orders. The contributions add exactly to the total change.
- **Metrics:** default frequency, borrower and lender expected loss; lender NPV when every path of every combination is resolved.
- **Not attributed:** IRR and hurdle probabilities, because the set of paths on which they exist changes (document 07, section 7.5).
- Refinancing and recovery assumptions are not players today. Show them as sensitivities.

**Attribution is not causation.**

| Statement | Type | Supported? |
|---|---|---|
| "Changing the margin assumption accounts for 60% of the modelled increase in expected loss" | Attribution of a change **in the model** | Yes |
| "Low margins cause 60% of losses" | Claim about the world | No |
| "Raising margins by 2 points would cut losses by this much" | Prediction of an intervention | No. In reality growth, prices and margins move together |
| "Margin matters more than growth for borrowers like this" | General claim | No. One deal, one set of alternatives |

A contribution also depends on **which alternative was chosen**. A driver given a large change will look important.

## 13.7 Where judgment remains necessary

Quality of earnings and customers · whether bear and bull are honest · correlation and persistence values · refinancing market · recovery multiple
and time · sponsor behaviour · legal terms and enforcement · price against other opportunities · portfolio effects · whether a missing term matters ·
the final decision.
