# 7. Investment committee report and attribution design

Status: **PROPOSED** design, revision 2. Not implemented. Document 13 lists the committee questions the report must answer.

## 7.1 Purpose

The report supports a credit judgment written by a person. It does not recommend, rate or approve. The credit view is typed by the analyst
and signed; the program fills in numbers, sources and limits.

**Every number carries four things:** its unit, its population, its status, and its evaluation ID. The front page states: "Model-implied
simulated results under stated analyst assumptions. Not calibrated default probabilities, ratings or investment advice."

## 7.2 Contents

| # | Section | Calculation today | Work needed |
|---|---|---|---|
| 1 | Transaction overview | None | Package fields (P2-1) |
| 2 | Business and credit profile | None | Analyst text with sources (P2-5) |
| 3 | Capital structure | Facility inputs exist | Sources and uses, leverage by tranche (P2-1, P2-5) |
| 4 | Fundamental assumptions | Forecast, sources and comments exist | Layout |
| 5 | Deterministic projections | Engine exists; three AASC cases not displayed | Display (P2-1) |
| 6 | Base and downside liquidity | Row values exist | Headroom table (P2-1) |
| 7 | Key credit metrics | Leverage and coverage exist | Debt-service coverage and cash conversion as report lines |
| 8 | Statistical assumptions | Exists | Layout; judgment tag |
| 9 | Correlation matrix | Exists | Layout with a reason per pair |
| 10 | Model-implied default frequency | Exists | Layout |
| 11 | Exposure at default | Exists (conditional on default) | Layout |
| 12 | Loss given default | Exists (conditional; constant multiple) | Sensitivity to the multiple |
| 13 | Expected loss | Exists, borrower and lender | Layout |
| 14 | Lender IRR distribution | Exists without OID and fees | P2-2, forecast to maturity |
| 15 | Expected lender NPV | Exists without OID and fees | P2-2 |
| 16 | Principal recovery | Exists per path | Summary |
| 17 | Refinancing exposure | Exists per path | Sensitivity to the leverage cap |
| 18 | Alternative financing | Exists, two contracts at a time | Table of several pairs |
| 19 | Shapley waterfall | Exists | Layout in section 7.4 |
| 20 | Questions for the committee | None | Analyst text; prompts in section 7.3 |
| 21 | Assumptions and limitations | Labels and registers exist | Assembled from the register (P2-1) |
| 22 | Reproducibility and approvals | Exists in manifests | Layout |

**Summary.** Sections 4, 5 and 7–19 (15 of 22) already have their main calculations, with the gaps named above; 14 and 15 are incomplete
for a loan sold with OID or fees. Section 6 needs a small table and section 22 only layout. Sections 1, 2, 3, 20 and 21 mainly need inputs
or text.

## 7.3 Prompts for section 20

The program may list facts that raise a question. It may not answer them.

- "The bear case uses the revolver in years 2–4. What else would the borrower do?"
- "X of N defaults are maturity defaults. How sure are we of the refinancing leverage cap?"
- "Growth and margin are assumed to be positively correlated. What supports that?"
- "Two provisions are not modelled. Would either change the decision?"

## 7.4 Showing attribution to a committee

**What exists.** Exact Shapley over at most 7 players, 128 coalitions and 128,000 path evaluations, for default frequency, borrower EL,
lender EL and, when every path is resolved, lender NPV. All safeguards and limits are retained.

| Change the analyst wants explained | Supported today? | How |
|---|---|---|
| Revenue growth, EBITDA margin | Yes | One player per stochastic driver |
| Operating volatility | Partly | A changed distribution or percentile for each driver. No single "volatility" player |
| Capex, working capital | Yes, if stochastic | One player each |
| Interest rates | Yes, if stochastic | Reference-rate player |
| Correlation | Yes | The whole matrix is one player |
| Persistence | Yes | One player |
| Pricing, repayment, maturity | Yes | Financing groups over five editable terms |
| Refinancing and recovery assumptions | **No** | Not players today. Show as sensitivities |
| Changed bear, base or bull **values** | **No** | V-B holds forecast values fixed. A new forecast is a new run, and is compared without attribution |

**Three panels, always together**

```
1. WHAT CHANGED THE RESULT       lender expected loss, USD m
   Reference ──► growth ──► margin ──► correlation ──► spread ──► Target
                 bars with 95% sampling ranges; adds up exactly

2. DOES IT STAND ALONE?          one at a time │ Shapley │ joint effect
   margin                             value    │  value  │  value
   correlation                        value    │  value  │  value
   "Joint effect" = Shapley minus the one-at-a-time change: what appears only in combination.

3. HOW SURE ARE WE?
   ✓ exact for this model and these paths     ~ sampling range shown
   ✗ says nothing about whether the assumptions are right
```

- Expected loss and NPV are **separate charts**. They have different signs and units.
- A contribution whose sampling range includes zero is labelled "not distinguishable from zero in this run".
- Fixed sentence: "This shows how the *model's* result changes when assumptions change. It does not show what causes defaults."
- Order players by size, and always show the smallest as well.

## 7.5 Attributing IRR or hurdle achievement: an evaluation

Not implemented and not recommended now.

| Metric | Difficulty | Assessment |
|---|---|---|
| Mean IRR | IRR is undefined on some paths, and that set changes between coalitions, so each coalition averages a different population | Not suitable |
| IRR of mean cash flows | Defined for more cases, and one number per coalition. It is not linear in paths, so there are no per-path values and sampling error needs another method | Possible later as an exact game on a single number; needs a decision and review |
| P(IRR < hurdle) | Same population problem, plus paths exactly at the hurdle | Not suitable as stated |
| P(NPV at the hurdle rate < 0) | Defined on every resolved path; per-path 0/1 values | **The most promising.** Works when all paths of all coalitions are resolved and the hurdle is fixed. Undefined-IRR paths still count |
| Lender NPV | – | Already supported when resolved |

**Proposal (AASC-P2-P8):** keep IRR out of attribution. Consider P(NPV at the hurdle < 0) after the first demonstration, under its own
authorization and within the existing limits.

## 7.6 Format

One self-contained HTML file for reading and printing, plus a JSON file with every number and its ID. A PDF is printed from the browser.

- The report function accepts only **issued** transaction evaluations (document 02, section 2.5). An ordinary evaluation, a copied ID or a restored file
  is refused.
- The first page states the case basis: actual, hypothetical or synthetic. Withheld results appear as `WITHHELD: <term not modelled>`, never as a blank.
- Counterfactual structures are printed in their own section, marked "not reconciled to the analyst's model".
- A HISTORICAL result can be printed only with that word on every page.
