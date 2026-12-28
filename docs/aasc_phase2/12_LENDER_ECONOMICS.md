# 12. Lender economics: features and future development

Status: assessment and **PROPOSED** roadmap. No feature below is implemented by this proposal.

## 12.1 Four different numbers that are all called "return"

| Term | Meaning | Exists? |
|---|---|---|
| **Contractual rate** | What the agreement charges: max(reference, floor) + margin + PIK | Yes |
| **Contractual yield** | IRR if every payment is made on time, including OID and fees | No |
| **Realized IRR, per path** | IRR of the cash actually received on one simulated path, with defaults and recoveries | Yes, without OID and fees |
| **Distribution of realized IRR** | All paths together, with the number of paths where it is undefined | Yes |

A 9% contractual rate is **not** a 9% expected return. The realized figure depends on default, timing, recovery and repayment, and is
model-implied.

## 12.2 Protections that every later change must keep

- Exact counting and classification of IRR roots: unique, several, none, complete loss, unresolved, numerical failure. No figure is forced.
- Conditional and full populations stay apart, with their counts. An undefined IRR is never dropped silently or set to zero.
- Cash and non-cash stay apart: PIK accrued, amounts unpaid and terminal valuations are never cash received.
- Results that cannot be calculated reliably are withheld with a reason.
- A facility's flows add to the lender's total. The identities of document 05 hold on every path.

## 12.3 Features

"Status" uses the audit codes of document 01. Fixtures marked FX are in section 12.4, RC in document 11.

| Feature | Status today | Mechanics | Inputs needed | Depends on | Main limits | Fixture | Tranche |
|---|---|---|---|---|---|---|---|
| **Original issue discount** | Refused | The lender funds principal × (1 − OID) at closing; the borrower owes full principal | OID % by facility; who bears it in sources and uses | Period-0 lender flow; opening cash | Tax treatment for the borrower is a separate question | FX-1 | P2-2 |
| **Upfront and arrangement fees** | Refused if paid to lenders | Cash to the lender at closing. Fees to arrangers or advisers are a use of cash, not lender income | Fee %, payee, date | Sources and uses | Splitting the fee among lenders | FX-1 | P2-2 |
| **Commitment fees** | Supported, one rate for life | Rate × undrawn opening commitment; reduces cash; income to the lender by share | Rate, commitment | Revolver | Uses the opening undrawn amount; ticking fees and step-downs are separate | RC-A3, FX-5 | done; P2-8, P2-9 |
| **Cash interest** | Supported, one spread for life | Opening balance × (max(reference, floor) + spread) | Reference path, floor, spread | – | Annual; opening balance; one benchmark; no hedges | RC-A1 | done |
| **PIK for the whole life** | Supported, term loans | Opening balance × rate, added to principal | Rate | – | Not on revolvers (R1) | RC-A7 | done |
| **Time-limited PIK** | Refused | Cash and PIK rates by period, set in advance | Rates by period | Yearly rate inputs | No borrower choice | FX-2 | P2-2 |
| **PIK election** | Refused | The borrower chooses at each payment date, within a cap | Cap, step-up, window, **a rule for when the borrower elects** | Time-limited PIK; K1–K7 | The election rule is an assumption about behaviour with no evidence | FX-2 with a rule | P2-9 |
| **Margin step-ups and step-downs** | Refused | By date: set in advance. By leverage: from the last **reported** ratio | Schedule or grid; test dates | Yearly rates; contract EBITDA | Never the current period's ratio (circular and unavailable in practice) | FX-3 | by date P2-2; by leverage P2-9 |
| **Covenant observation** | Dated engine only | Compare reported metrics with thresholds; no effect on cash | Definitions, levels, dates, usage measure | Dated engine | Observes only | existing `test_cov_*` | P2-7, then P2-10 |
| **Delayed-draw term loans** | Refused | Commitment at closing; funds at each draw; ticking fee until drawn or expired | Draw dates and amounts, conditions, use of money | New money in cash flow; acquired EBITDA | Whether and when it is drawn is an assumption | FX-4 | P2-8 |
| **Revolving facilities** | Supported | Draw to restore minimum cash; repay from excess | Commitment, limits, minimum cash | – | Year-end only; no letters of credit; term-out refused (F3) | RC-A3, RC-A6 | done; intra-year P2-7 |
| **Mandatory prepayments** | Partly: sweep only | Sweep. Asset-sale and debt-issue proceeds are not modelled | Triggers, percentages | – | – | RC-A9 | P2-9 |
| **Voluntary prepayments** | Partly: cash-balance sweep | A choice by the borrower; a premium may be due | Rule, premium schedule | – | Refinancing when rates fall is behaviour, not contract | FX-6 | P2-9 |
| **Cash sweeps** | Supported, one % for life | % of free cash flow after amortization, limited by cash above the minimum | Method, % | – | No leverage steps or thresholds | RC-A9 | done; P2-9 |
| **Refinancing** | Supported | Capacity = the lower of a leverage and a coverage test; the old lender leaves at par | Market inputs, one set | EBITDA path | The same market on every path; no fees | RC-A1-BEAR, RC-A5a, b | done; sensitivity P2-4 |
| **Maturity extension** | Not supported | The same loan continues, usually for a fee or margin | New date, fee, margin, who agrees | Amendments (V0.8) | A negotiation, not a contract right | FX-7 | after P2-10 |
| **Several lender positions** | Supported | Share by facility; flows add | Share per facility | – | Constant shares; no assignments. Results shown for the total | RC-A6 | done; display P2-5 |
| **Recovery waterfall** | Supported | One pool, by rank, pro rata within a rank | Multiple, costs, priority claims | – | One constant multiple; no collateral split; paid in the default year | RC-A4a, RC-A5b, RC-A6 | done; range P2-4; timing P2-9 |
| **Contractual yield** | Not supported | IRR of the no-default schedule | As above | OID and fees | Needs an assumed repayment date | FX-1 | P2-2 |
| **Realized IRR** | Supported without OID and fees | IRR of the lender's cash on each path | – | Resolution of the exposure | Annual periods | RC-A1, A4a, A9, A10 | done; P2-2 |
| **MOIC and gross multiples** | Supported, gross | Cash received ÷ cash funded | – | – | Ignores timing. With OID, "funded" must mean cash funded | RC-A10 | done; P2-2 |
| **NPV at a hurdle rate** | Supported | Sum of discounted flows | One stated rate | Resolution | The rate already reflects risk; expected loss must not be deducted a second time | RC-A9 | done |

## 12.4 Hand-worked fixtures for future features

Arithmetic only, checked by the same script. **The engine refuses all of these today.**

```calc
case FX-1
year 1
funded_at_98                   = 100 * (1 - 0.02) = 98   # OID 2%
received                       = 100 * 0.09 + 100 = 109   # one-year loan, 9% cash
contractual_yield              = 109 / 98 - 1 = 11/98   # about 11.22%, against a 9% rate
fee_instead_net_funding        = 100 - 100 * 0.02 = 98   # a 2% upfront fee gives the same lender flows
multiple_on_cash_funded        = 109 / 98 = 109/98   # about 1.1122; on par it would be 1.09
```

```calc
case FX-2
year 1
cash_interest                  = 100 * (0.04 + 0.025) = 6.5   # margin 5%, half paid in kind in years 1 and 2
pik_interest                   = 100 * 0.025 = 2.5
principal                      = 100 + 2.5 = 102.5
year 2
cash_interest                  = 102.5 * 0.065 = 6.6625
pik_interest                   = 102.5 * 0.025 = 2.5625
principal                      = 102.5 + 2.5625 = 105.0625
year 3
cash_interest                  = 105.0625 * 0.09 = 9.455625   # full margin in cash again
pik_interest                   = 0 = 0
principal                      = 105.0625 = 105.0625
```

```calc
case FX-3
year 1
margin                         = 0.05 = 0.05   # no earlier test
year 2
check 7.6 > 7.5: leverage reported at the end of year 1 is above the threshold
margin                         = 0.05 = 0.05
year 3
check 7.4 <= 7.5: leverage reported at the end of year 2 is below it
margin                         = 0.05 - 0.0025 = 0.0475   # applies from year 3, never within year 2
```

```calc
case FX-4
year 1
ticking_fee                    = 100 * 0.01 = 1   # commitment 100, nothing drawn during the year
draw_at_year_end               = 50 = 50
year 2
interest                       = 50 * 0.09 = 4.5
ticking_fee                    = (100 - 50) * 0.01 = 0.5
lender_flow_at_10_percent      = 0.10 * (4.5 + 0.5) = 0.5
closing and return (lender)
lender_flow                    = 0 = 0   # nothing is funded at closing
```

```calc
case FX-5
year 1
fee_flat                       = (40 - 10) * 0.005 = 0.15
fee_after_step_down            = (40 - 10) * 0.00375 = 0.1125
```

```calc
case FX-6
year 1
premium                        = 40 * 0.01 = 0.4   # 1% premium on a voluntary repayment of 40
lender_receives                = 40 + 0.4 = 40.4
borrower_debt_falls_by         = 40 = 40
```

```calc
case FX-7
year 5
extension_fee                  = 200 * 0.005 = 1   # same loan, new date: principal is not a receipt
principal_received             = 0 = 0
```

## 12.5 Order of development

1. **P2-2** adds the terms that almost every private loan has and that need no assumption about behaviour: OID, upfront fees, rates by period.
2. **P2-7 and P2-8** add real dates, then delayed draws.
3. **P2-9** adds terms that depend on the borrower's condition or choice. Each needs a stated behaviour rule, which should be tested as a sensitivity.
4. **P2-10** lets covenants have effects.

Each changes approved code, so each needs its own methodology approval, hand cases written first, and proof that existing inputs give bit-identical
results.
