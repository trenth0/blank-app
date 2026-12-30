# 11. Independent hand-worked reference cases

Status: **PROPOSED** acceptance fixtures for P2-1. All deals are invented. The engine was not changed.

## 11.1 How they were made, and what they prove

- Each year's formula was chosen by hand for that year: which limit binds, whether tax is zero, who is paid first. The cases contain **no general
  rules**, only numbers and + − × ÷. A small calculator filled in the numbers with exact fractions. No engine code was used.
- `evidence/check_reference_cases.py` recalculates every line exactly, tests the identities of document 05 on the hand figures alone, and only then runs
  the canonical engine and compares.

**Result:** 15 cases, 713 lines recalculated without error, no identity failure, and 661 figures compared with the engine. The largest difference is
1.7e-13. The engine is right on all of them, and needs no change.

**What this does not prove.** The cases follow the same METHODOLOGY as the engine. If a rule there is a poor description of real loans, both
agree and both are wrong. They were written by the same author as the engine, so an outside reader should check some by hand.

## 11.2 Coverage

| Required situation | Case | Outcome |
|---|---|---|
| 1. Performing term loan | RC-A1, with RC-A1-BEAR and RC-A1-BULL | performing |
| 2. Negative free cash flow, solvent | RC-A2 | performing, then a liquidity warning |
| 3. Revolver drawn | RC-A3 | performing |
| 4. Interest and amortization not met | RC-A4a, RC-A4b, RC-A4c, RC-A6 | payment default, three kinds of shortfall |
| 5. Partial repayment and refinancing | RC-A5a, RC-A1-BEAR; RC-A5b when it fails | performing; maturity default |
| 6. Facilities with different recovery ranks | RC-A6 | payment default |
| 7. PIK accrued and later repaid | RC-A7 | performing |
| 8. Positive and negative taxable income | RC-A8 | performing |
| 9. Repaid before the horizon | RC-A9 | performing |
| 10. Still outstanding at the horizon | RC-A10, also RC-A2, RC-A3, RC-A8 | performing |

**Checks for every case:** every required line of document 05 for the mechanisms present; the operating build, cash, debt, claim and lender
identities; the outcome type; and the periods that must be "not applicable" after a default. Expected verdict when the source model uses these
figures: `RECONCILED`.

**Files:** inputs in `spec/reference_case_inputs.json`; expected values in `spec/reference_case_expected.json`, written from this document.

## 11.3 Refusal fixtures

These mechanisms are not supported. The expected result is a refusal, **not** a number.

| ID | Input | Expected in P2-1 | Refused today by |
|---|---|---|---|
| RF-01 | OID of 1% | `E-TERM-01` | no such input (unknown field) |
| RF-02 | Origination fee of 1% | `E-TERM-02` | contract gate |
| RF-03 | PIK by year: 2.5%, 2.5%, 0% | `E-TERM-03` | engine validation |
| RF-04 | PIK at the borrower's election | `E-TERM-03` | contract gate |
| RF-05 | PIK on a revolver | `E-TERM-03` | contract gate and engine (R1) |
| RF-06 | Spread by year: 5%, 5%, 4.75% | `E-TERM-04` | engine validation |
| RF-07 | Sweep steps down with leverage | `E-TERM-04` | contract gate |
| RF-08 | Delayed-draw loan | `E-TERM-06` | contract schema |
| RF-09 | Prepayment premium | `E-TERM-07` | new check |
| RF-10 | Interest-deduction limit | `E-TERM-08` | no such input |
| RF-11 | Contractual leverage covenant | `E-TERM-09` | contract gate (needs an acknowledgement, which P2-1 never gives) |
| RF-12 | Maturity three weeks after an anniversary | `E-DATE-06` | new check |
| RF-13 | Fiscal-year period ends | `E-DATE-05` | new check |
| RF-14 | 25% share of the replacement loan | `E-HOR-02` | new check (the engine supports it) |
| RF-15 | Lender fee hidden in "other uses" but declared in the register | `E-REG-02` | new check |

## 11.4 Discrepancy fixtures

Each starts from a passing case and changes **one** thing in the source model's figures.

| ID | Base | Change | Expected |
|---|---|---|---|
| DF-01 | RC-A1 | Average-balance interest | X2; bridge residual 0; `METHOD_DIFFERENCE`; simulation blocked |
| DF-02 | RC-A1 | All amounts and outputs in thousands, unit declared as millions | `E-UNIT-05` from the anchors. Without anchors: cannot be approved |
| DF-03 | RC-A1 | Capex entered as a negative number | `E-FCST-04` |
| DF-04 | RC-A1 | Outputs shifted by one column | `E-CELL-06` from the period date |
| DF-05 | RC-A1 | Two revenue outputs swapped | X3 at L01; the column total is unchanged |
| DF-06 | RC-A3 | Revolver draw omitted from the debt roll-forward in year 2 | X4 |
| DF-07 | RC-A4a | Interest received by the lender shown as 10 instead of 5 | X4 at L43; also L46 |
| DF-08 | RC-A4a | Closing cash shown as 10, the first draft's identity | X4 at L27 |
| DF-09 | RC-A4a | The source continues to year 2 with negative cash | X8 at L37 |
| DF-10 | RC-A5b | The source refinances in full | X8 |
| DF-11 | RC-A7 | PIK shown as cash received | X4 at L43 |
| DF-12 | RC-A10 | The source counts the outstanding loan as repaid | X8 or X2 at L44 and L48 |
| DF-13 | RC-A1 | +0.0009 on one line in one period | Passes (within 0.001) |
| DF-14 | RC-A1 | +0.0011 on the same line | X7 |
| DF-15 | RC-A1 | +0.0009 on closing cash in year 1, −0.0009 in year 2, and so on for every period in a 10-period version | Fails the total: absolute sum 0.009 is above 0.003 |
| DF-16 | RC-A2 | Zero sweep in the source, 0.0005 in the engine copy | Fails the stated-zero rule |
| DF-17 | RC-A2 | Opening cash changed so that closing cash is 0.004 above the minimum, with S and E 0.0005 apart | X8, too close to call |
| DF-18 | RC-A2 | One required output left blank | X9 |
| DF-19 | any | Recalculation H altered on purpose in the test | X6, stop |
| DF-20 | RC-A1-BEAR | Only the bear case fails | No authorization for any case |

## 11.5 The cases

Fractions such as `285/88` are exact; the decimal beside them is only for reading. "Closing and return" shows period 0 and the lender's IRR.

### RC-A1 — Performing term loan, refinanced at maturity (base case of the example deal)

Opening revenue 200, growth 10%, margin 40%, capex 5%, working capital 10% of the revenue change, cash compensation 3.0 a year, tax 25%, tax D&A 4%. Opening cash 30, minimum 20. Term loan 300: reference 4% + spread 5%, amortization 5% of original principal, maturity year 3. Refinancing: at most 3.0x EBITDA, at least 2.0x coverage at reference + 5%. The lender holds 10% and does not take part in the replacement loan.

```calc
case RC-A1
revenue                        = 200 = 200
cash                           = 30 = 30
debt                           = 300 = 300

year 1
revenue                        = 200 * 1.1 = 220
ebitda                         = 220 * 0.4 = 88
capex                          = 220 * 0.05 = 11
working_capital                = (220 - 200) * 0.10 = 2
cash_interest                  = 300 * 0.09 = 27   # opening balance; due and paid
scheduled_amortization         = 300 * 0.05 = 15
taxable_income                 = 88 - 3 - 220 * 0.04 - 27 = 49.2
cash_taxes                     = 49.2 * 0.25 = 12.3
cfads                          = 88 - 3 - 12.3 - 11 - 2 = 59.7
free_cash_flow                 = 59.7 - 27 = 32.7
cash                           = 30 + 59.7 - 27 - 15 = 47.7   # paid basis; no draw needed
check 47.7 >= 20: performing
debt                           = 300 - 15 = 285
lender_flow                    = 0.10 * (27 + 15) = 4.2
gross_leverage                 = 285 / 88 = 285/88   # about 3.2386
net_leverage                   = (285 - 47.7) / 88 = 2373/880   # about 2.6966
interest_coverage              = 88 / 27 = 88/27   # about 3.2593
debt_service_coverage          = 59.7 / (27 + 15) = 199/140   # about 1.4214

year 2
revenue                        = 220 * 1.1 = 242
ebitda                         = 242 * 0.4 = 96.8
capex                          = 242 * 0.05 = 12.1
working_capital                = (242 - 220) * 0.10 = 2.2
cash_interest                  = 285 * 0.09 = 25.65   # opening balance; due and paid
scheduled_amortization         = 300 * 0.05 = 15
taxable_income                 = 96.8 - 3 - 242 * 0.04 - 25.65 = 58.47
cash_taxes                     = 58.47 * 0.25 = 14.6175
cfads                          = 96.8 - 3 - 14.6175 - 12.1 - 2.2 = 64.8825
free_cash_flow                 = 64.8825 - 25.65 = 39.2325
cash                           = 47.7 + 64.8825 - 25.65 - 15 = 71.9325   # paid basis; no draw needed
check 71.9325 >= 20: performing
debt                           = 285 - 15 = 270
lender_flow                    = 0.10 * (25.65 + 15) = 4.065
gross_leverage                 = 270 / 96.8 = 675/242   # about 2.7893
net_leverage                   = (270 - 71.9325) / 96.8 = 79227/38720   # about 2.0462
interest_coverage              = 96.8 / 25.65 = 1936/513   # about 3.7739
debt_service_coverage          = 64.8825 / (25.65 + 15) = 8651/5420   # about 1.5961

year 3
revenue                        = 242 * 1.1 = 266.2
ebitda                         = 266.2 * 0.4 = 106.48
capex                          = 266.2 * 0.05 = 13.31
working_capital                = (266.2 - 242) * 0.10 = 2.42
cash_interest                  = 270 * 0.09 = 24.3   # opening balance; due and paid
scheduled_amortization         = 300 * 0.05 = 15
taxable_income                 = 106.48 - 3 - 266.2 * 0.04 - 24.3 = 68.532
cash_taxes                     = 68.532 * 0.25 = 17.133
cfads                          = 106.48 - 3 - 17.133 - 13.31 - 2.42 = 70.617
free_cash_flow                 = 70.617 - 24.3 = 46.317
cash                           = 71.9325 + 70.617 - 24.3 - 15 = 103.2495   # paid basis; no draw needed
maturity_due                   = 270 - 15 = 255
refinancing_capacity           = 106.48 * 3 = 319.44
check coverage capacity 106.48 / (2 * 0.09) is larger, so leverage binds
check 319.44 >= 255: fully refinanced, no cash used
maturity_repaid_from_cash      = 0 = 0
refinanced_principal           = 255 = 255
replacement_funding            = 255 = 255
debt                           = 255 - 0 - 255 + 255 = 255
lender_flow                    = 0.10 * (24.3 + 15 + 0 + 255) = 29.43
gross_leverage                 = 255 / 106.48 = 6375/2662   # about 2.3948
net_leverage                   = (255 - 103.2495) / 106.48 = 27591/19360   # about 1.4252
interest_coverage              = 106.48 / 24.3 = 5324/1215   # about 4.3819
debt_service_coverage          = 70.617 / (24.3 + 15) = 23539/13100   # about 1.7969

closing and return (lender)
lender_flow                    = -0.10 * 300 = -30
irr                            = 0.09 = 0.09   # par loan, constant 9% paid in cash, repaid at par
```

### RC-A1-BEAR — The same deal, bear case: refinancing falls short and cash fills the gap

As RC-A1, with growth of 2% and a margin of 36%.

```calc
case RC-A1-BEAR
revenue                        = 200 = 200
cash                           = 30 = 30
debt                           = 300 = 300

year 1
revenue                        = 200 * 1.02 = 204
ebitda                         = 204 * 0.36 = 73.44
capex                          = 204 * 0.05 = 10.2
working_capital                = (204 - 200) * 0.10 = 0.4
cash_interest                  = 300 * 0.09 = 27   # opening balance; due and paid
scheduled_amortization         = 300 * 0.05 = 15
taxable_income                 = 73.44 - 3 - 204 * 0.04 - 27 = 35.28
cash_taxes                     = 35.28 * 0.25 = 8.82
cfads                          = 73.44 - 3 - 8.82 - 10.2 - 0.4 = 51.02
free_cash_flow                 = 51.02 - 27 = 24.02
cash                           = 30 + 51.02 - 27 - 15 = 39.02   # paid basis; no draw needed
check 39.02 >= 20: performing
debt                           = 300 - 15 = 285
lender_flow                    = 0.10 * (27 + 15) = 4.2
gross_leverage                 = 285 / 73.44 = 2375/612   # about 3.8807
net_leverage                   = (285 - 39.02) / 73.44 = 12299/3672   # about 3.3494
interest_coverage              = 73.44 / 27 = 2.72
debt_service_coverage          = 51.02 / (27 + 15) = 2551/2100   # about 1.2148

year 2
revenue                        = 204 * 1.02 = 208.08
ebitda                         = 208.08 * 0.36 = 74.9088
capex                          = 208.08 * 0.05 = 10.404
working_capital                = (208.08 - 204) * 0.10 = 0.408
cash_interest                  = 285 * 0.09 = 25.65   # opening balance; due and paid
scheduled_amortization         = 300 * 0.05 = 15
taxable_income                 = 74.9088 - 3 - 208.08 * 0.04 - 25.65 = 37.9356
cash_taxes                     = 37.9356 * 0.25 = 9.4839
cfads                          = 74.9088 - 3 - 9.4839 - 10.404 - 0.408 = 51.6129
free_cash_flow                 = 51.6129 - 25.65 = 25.9629
cash                           = 39.02 + 51.6129 - 25.65 - 15 = 49.9829   # paid basis; no draw needed
check 49.9829 >= 20: performing
debt                           = 285 - 15 = 270
lender_flow                    = 0.10 * (25.65 + 15) = 4.065
gross_leverage                 = 270 / 74.9088 = 3125/867   # about 3.6044
net_leverage                   = (270 - 49.9829) / 74.9088 = 2200171/749088   # about 2.9371
interest_coverage              = 74.9088 / 25.65 = 6936/2375   # about 2.9204
debt_service_coverage          = 51.6129 / (25.65 + 15) = 172043/135500   # about 1.2697

year 3
revenue                        = 208.08 * 1.02 = 212.2416
ebitda                         = 212.2416 * 0.36 = 76.406976
capex                          = 212.2416 * 0.05 = 10.61208
working_capital                = (212.2416 - 208.08) * 0.10 = 0.41616
cash_interest                  = 270 * 0.09 = 24.3   # opening balance; due and paid
scheduled_amortization         = 300 * 0.05 = 15
taxable_income                 = 76.406976 - 3 - 212.2416 * 0.04 - 24.3 = 40.617312
cash_taxes                     = 40.617312 * 0.25 = 10.154328
cfads                          = 76.406976 - 3 - 10.154328 - 10.61208 - 0.41616 = 52.224408
free_cash_flow                 = 52.224408 - 24.3 = 27.924408
cash_before_maturity           = 49.9829 + 52.224408 - 24.3 - 15 = 62.907308   # paid basis; no draw needed
maturity_due                   = 270 - 15 = 255
refinancing_capacity           = 76.406976 * 3 = 229.220928
check coverage capacity 76.406976 / (2 * 0.09) is larger, so leverage binds
check 229.220928 < 255: cash must cover the rest
maturity_repaid_from_cash      = 255 - 229.220928 = 25.779072
cash_above_minimum             = 62.907308 - 20 = 42.907308
check 25.779072 <= 42.907308: the maturity is met
refinanced_principal           = 229.220928 = 229.220928
cash                           = 62.907308 - 25.779072 = 37.128236
replacement_funding            = 229.220928 = 229.220928
debt                           = 255 - 25.779072 - 229.220928 + 229.220928 = 229.220928
lender_flow                    = 0.10 * (24.3 + 15 + 25.779072 + 229.220928) = 29.43
gross_leverage                 = 229.220928 / 76.406976 = 3
net_leverage                   = (229.220928 - 37.128236) / 76.406976 = 48023173/19101744   # about 2.5141
interest_coverage              = 76.406976 / 24.3 = 3.14432
debt_service_coverage          = 52.224408 / (24.3 + 15) = 2176017/1637500   # about 1.3289

closing and return (lender)
lender_flow                    = -0.10 * 300 = -30
irr                            = 0.09 = 0.09   # par loan, constant 9% paid in cash, repaid at par
```

### RC-A1-BULL — The same deal, bull case

As RC-A1, with growth of 15% and a margin of 44%.

```calc
case RC-A1-BULL
revenue                        = 200 = 200
cash                           = 30 = 30
debt                           = 300 = 300

year 1
revenue                        = 200 * 1.15 = 230
ebitda                         = 230 * 0.44 = 101.2
capex                          = 230 * 0.05 = 11.5
working_capital                = (230 - 200) * 0.10 = 3
cash_interest                  = 300 * 0.09 = 27   # opening balance; due and paid
scheduled_amortization         = 300 * 0.05 = 15
taxable_income                 = 101.2 - 3 - 230 * 0.04 - 27 = 62
cash_taxes                     = 62 * 0.25 = 15.5
cfads                          = 101.2 - 3 - 15.5 - 11.5 - 3 = 68.2
free_cash_flow                 = 68.2 - 27 = 41.2
cash                           = 30 + 68.2 - 27 - 15 = 56.2   # paid basis; no draw needed
check 56.2 >= 20: performing
debt                           = 300 - 15 = 285
lender_flow                    = 0.10 * (27 + 15) = 4.2
gross_leverage                 = 285 / 101.2 = 1425/506   # about 2.8162
net_leverage                   = (285 - 56.2) / 101.2 = 52/23   # about 2.2609
interest_coverage              = 101.2 / 27 = 506/135   # about 3.7481
debt_service_coverage          = 68.2 / (27 + 15) = 341/210   # about 1.6238

year 2
revenue                        = 230 * 1.15 = 264.5
ebitda                         = 264.5 * 0.44 = 116.38
capex                          = 264.5 * 0.05 = 13.225
working_capital                = (264.5 - 230) * 0.10 = 3.45
cash_interest                  = 285 * 0.09 = 25.65   # opening balance; due and paid
scheduled_amortization         = 300 * 0.05 = 15
taxable_income                 = 116.38 - 3 - 264.5 * 0.04 - 25.65 = 77.15
cash_taxes                     = 77.15 * 0.25 = 19.2875
cfads                          = 116.38 - 3 - 19.2875 - 13.225 - 3.45 = 77.4175
free_cash_flow                 = 77.4175 - 25.65 = 51.7675
cash                           = 56.2 + 77.4175 - 25.65 - 15 = 92.9675   # paid basis; no draw needed
check 92.9675 >= 20: performing
debt                           = 285 - 15 = 270
lender_flow                    = 0.10 * (25.65 + 15) = 4.065
gross_leverage                 = 270 / 116.38 = 13500/5819   # about 2.3200
net_leverage                   = (270 - 92.9675) / 116.38 = 70813/46552   # about 1.5212
interest_coverage              = 116.38 / 25.65 = 11638/2565   # about 4.5372
debt_service_coverage          = 77.4175 / (25.65 + 15) = 30967/16260   # about 1.9045

year 3
revenue                        = 264.5 * 1.15 = 304.175
ebitda                         = 304.175 * 0.44 = 133.837
capex                          = 304.175 * 0.05 = 15.20875
working_capital                = (304.175 - 264.5) * 0.10 = 3.9675
cash_interest                  = 270 * 0.09 = 24.3   # opening balance; due and paid
scheduled_amortization         = 300 * 0.05 = 15
taxable_income                 = 133.837 - 3 - 304.175 * 0.04 - 24.3 = 94.37
cash_taxes                     = 94.37 * 0.25 = 23.5925
cfads                          = 133.837 - 3 - 23.5925 - 15.20875 - 3.9675 = 88.06825
free_cash_flow                 = 88.06825 - 24.3 = 63.76825
cash                           = 92.9675 + 88.06825 - 24.3 - 15 = 141.73575   # paid basis; no draw needed
maturity_due                   = 270 - 15 = 255
refinancing_capacity           = 133.837 * 3 = 401.511
check coverage capacity 133.837 / (2 * 0.09) is larger, so leverage binds
check 401.511 >= 255: fully refinanced, no cash used
maturity_repaid_from_cash      = 0 = 0
refinanced_principal           = 255 = 255
replacement_funding            = 255 = 255
debt                           = 255 - 0 - 255 + 255 = 255
lender_flow                    = 0.10 * (24.3 + 15 + 0 + 255) = 29.43
gross_leverage                 = 255 / 133.837 = 255000/133837   # about 1.9053
net_leverage                   = (255 - 141.73575) / 133.837 = 41187/48668   # about 0.8463
interest_coverage              = 133.837 / 24.3 = 133837/24300   # about 5.5077
debt_service_coverage          = 88.06825 / (24.3 + 15) = 352273/157200   # about 2.2409

closing and return (lender)
lender_flow                    = -0.10 * 300 = -30
irr                            = 0.09 = 0.09   # par loan, constant 9% paid in cash, repaid at par
```

### RC-A2 — Negative free cash flow, solvent, then below minimum cash

Opening revenue 100, falling 10% a year; margin 12% then 10%; capex 5%; working capital 20% of the revenue change, so falling revenue **releases** cash; cash compensation 2.0; tax 25%; tax D&A 5%. Opening cash 12, minimum 8. Term loan 100 at 9%, no amortization, maturity year 4. No revolver.

```calc
case RC-A2
revenue                        = 100 = 100
cash                           = 12 = 12
debt                           = 100 = 100

year 1
revenue                        = 100 * 0.90 = 90
ebitda                         = 90 * 0.12 = 10.8
capex                          = 90 * 0.05 = 4.5
working_capital                = (90 - 100) * 0.20 = -2   # negative = cash released
cash_interest                  = 100 * 0.09 = 9
taxable_income                 = 10.8 - 2 - 90 * 0.05 - 9 = -4.7
cash_taxes                     = 0 = 0   # taxable income is negative; no refund
cfads                          = 10.8 - 2 - 0 - 4.5 - (-2) = 6.3
free_cash_flow                 = 6.3 - 9 = -2.7
cash                           = 12 + 6.3 - 9 = 9.3
debt                           = 100 = 100
check 9.3 >= 8: performing although free cash flow is negative
minimum_cash_shortfall         = 0 = 0
funding_gap                    = 0 = 0
lender_flow                    = 9 = 9
gross_leverage                 = 100 / 10.8 = 250/27   # about 9.2593
interest_coverage              = 10.8 / 9 = 1.2
debt_service_coverage          = 6.3 / 9 = 0.7

year 2
revenue                        = 90 * 0.90 = 81
ebitda                         = 81 * 0.10 = 8.1
capex                          = 81 * 0.05 = 4.05
working_capital                = (81 - 90) * 0.20 = -1.8   # negative = cash released
cash_interest                  = 100 * 0.09 = 9
taxable_income                 = 8.1 - 2 - 81 * 0.05 - 9 = -6.95
cash_taxes                     = 0 = 0   # taxable income is negative; no refund
cfads                          = 8.1 - 2 - 0 - 4.05 - (-1.8) = 3.85
free_cash_flow                 = 3.85 - 9 = -5.15
cash                           = 9.3 + 3.85 - 9 = 4.15
debt                           = 100 = 100
check 0 <= 4.15 < 8: liquidity warning, not a default
minimum_cash_shortfall         = 8 - 4.15 = 3.85
funding_gap                    = 0 = 0
lender_flow                    = 9 = 9
gross_leverage                 = 100 / 8.1 = 1000/81   # about 12.3457
interest_coverage              = 8.1 / 9 = 0.9
debt_service_coverage          = 3.85 / 9 = 77/180   # about 0.4278

closing and return (lender)
lender_flow                    = -100 = -100
irr                            = N/A   # unresolved: 100 is still owed at year 2
```

### RC-A3 — Revolver drawn, drawn again, then repaid

Revenue 200, flat; margin 15%, 14%, 30%; capex 4%; tax 25%; tax D&A 4%. Opening and minimum cash 20. Term loan 150 at 9%, amortization 10%. Revolver commitment 40, undrawn at closing, 8% on drawn amounts, 0.5% fee on the undrawn opening amount. Excess cash repays the revolver. Both mature in year 5.

```calc
case RC-A3
cash                           = 20 = 20
tl                             = 150 = 150
rcf                            = 0 = 0

year 1
revenue                        = 200 = 200
ebitda                         = 200 * 0.15 = 30
capex                          = 200 * 0.04 = 8
working_capital                = 0 = 0
cash_interest                  = 150 * 0.09 + 0 * 0.08 = 13.5
commitment_fees                = (40 - 0) * 0.005 = 0.2
scheduled_amortization         = 150 * 0.10 = 15
taxable_income                 = 30 - 8 - 13.5 - 0.2 = 8.3
cash_taxes                     = 8.3 * 0.25 = 2.075
cfads                          = 30 - 2.075 - 8 = 19.925
free_cash_flow                 = 19.925 - 13.5 - 0.2 = 6.225
cash_before_draw               = 20 + 6.225 - 15 = 11.225
check 11.225 < 20: draw to restore the minimum
revolver_draw                  = 20 - 11.225 = 8.775
draw_capacity                  = 40 - 0 = 40
check 8.775 <= 40
revolver_paydown               = 0 = 0
cash                           = 11.225 + 8.775 - 0 = 20
rcf                            = 0 + 8.775 - 0 = 8.775
tl                             = 150 - 15 = 135
debt                           = 135 + 8.775 = 143.775
available_liquidity            = 20 + 40 - 8.775 = 51.225
lender_flow                    = 150 * 0.09 + 15 = 28.5   # the lender holds the term loan only
gross_leverage                 = 143.775 / 30 = 4.7925
net_leverage                   = (143.775 - 20) / 30 = 4951/1200   # about 4.1258
interest_coverage              = 30 / (13.5 + 0.2) = 300/137   # about 2.1898
debt_service_coverage          = 19.925 / (13.5 + 0.2 + 15) = 797/1148   # about 0.6943

year 2
revenue                        = 200 = 200
ebitda                         = 200 * 0.14 = 28
capex                          = 200 * 0.04 = 8
working_capital                = 0 = 0
cash_interest                  = 135 * 0.09 + 8.775 * 0.08 = 12.852
commitment_fees                = (40 - 8.775) * 0.005 = 0.156125
scheduled_amortization         = 150 * 0.10 = 15
taxable_income                 = 28 - 8 - 12.852 - 0.156125 = 6.991875
cash_taxes                     = 6.991875 * 0.25 = 1.74796875
cfads                          = 28 - 1.74796875 - 8 = 18.25203125
free_cash_flow                 = 18.25203125 - 12.852 - 0.156125 = 5.24390625
cash_before_draw               = 20 + 5.24390625 - 15 = 10.24390625
check 10.24390625 < 20: draw to restore the minimum
revolver_draw                  = 20 - 10.24390625 = 9.75609375
draw_capacity                  = 40 - 8.775 = 31.225
check 9.75609375 <= 31.225
revolver_paydown               = 0 = 0
cash                           = 10.24390625 + 9.75609375 - 0 = 20
rcf                            = 8.775 + 9.75609375 - 0 = 18.53109375
tl                             = 135 - 15 = 120
debt                           = 120 + 18.53109375 = 138.53109375
available_liquidity            = 20 + 40 - 18.53109375 = 41.46890625
lender_flow                    = 135 * 0.09 + 15 = 27.15   # the lender holds the term loan only
gross_leverage                 = 138.53109375 / 28 = 4.9475390625
net_leverage                   = (138.53109375 - 20) / 28 = 758599/179200   # about 4.2333
interest_coverage              = 28 / (12.852 + 0.156125) = 44800/20813   # about 2.1525
debt_service_coverage          = 18.25203125 / (12.852 + 0.156125 + 15) = 116813/179252   # about 0.6517

year 3
revenue                        = 200 = 200
ebitda                         = 200 * 0.30 = 60
capex                          = 200 * 0.04 = 8
working_capital                = 0 = 0
cash_interest                  = 120 * 0.09 + 18.53109375 * 0.08 = 12.2824875
commitment_fees                = (40 - 18.53109375) * 0.005 = 0.10734453125
scheduled_amortization         = 150 * 0.10 = 15
taxable_income                 = 60 - 8 - 12.2824875 - 0.10734453125 = 39.61016796875
cash_taxes                     = 39.61016796875 * 0.25 = 9.9025419921875
cfads                          = 60 - 9.9025419921875 - 8 = 42.0974580078125
free_cash_flow                 = 42.0974580078125 - 12.2824875 - 0.10734453125 = 29.7076259765625
cash_before_draw               = 20 + 29.7076259765625 - 15 = 34.7076259765625
check 34.7076259765625 > 20: no draw; the excess repays the revolver
revolver_draw                  = 0 = 0
excess_cash                    = 34.7076259765625 - 20 = 14.7076259765625
check 14.7076259765625 < 18.53109375: partial repayment
revolver_paydown               = 14.7076259765625 = 14.7076259765625
cash                           = 34.7076259765625 + 0 - 14.7076259765625 = 20
rcf                            = 18.53109375 + 0 - 14.7076259765625 = 3.8234677734375
tl                             = 120 - 15 = 105
debt                           = 105 + 3.8234677734375 = 108.8234677734375
available_liquidity            = 20 + 40 - 3.8234677734375 = 56.1765322265625
lender_flow                    = 120 * 0.09 + 15 = 25.8   # the lender holds the term loan only
gross_leverage                 = 108.8234677734375 / 60 = 1.813724462890625
net_leverage                   = (108.8234677734375 - 20) / 60 = 90955231/61440000   # about 1.4804
interest_coverage              = 60 / (12.2824875 + 0.10734453125) = 15360000/3171797   # about 4.8427
debt_service_coverage          = 42.0974580078125 / (12.2824875 + 0.10734453125 + 15) = 43107797/28047188   # about 1.5370

closing and return (lender)
lender_flow                    = -150 = -150
irr                            = N/A   # unresolved: the term loan is still owed at year 3
```

### RC-A4a — Default: interest part-paid, principal unpaid (the reviewer's example)

Opening revenue 80, growth 25%, margin 8%, capex 4%, working capital 5% of the revenue change, tax 25%, tax D&A 4%. Opening cash 2, minimum 0. Term loan 100 at 10%, amortization 10%. Recovery: 6.0x default-year EBITDA, 5% costs, 0.6 priority claims.

```calc
case RC-A4a
cash                           = 2 = 2

year 1
revenue                        = 80 * 1.25 = 100
ebitda                         = 100 * 0.08 = 8
capex                          = 100 * 0.04 = 4
working_capital                = (100 - 80) * 0.05 = 1
cash_interest                  = 100 * 0.10 = 10   # due
scheduled_amortization         = 100 * 0.10 = 10   # due
taxable_income                 = 8 - 4 - 10 = -6
cash_taxes                     = 0 = 0   # taxable income is negative
cfads                          = 8 - 0 - 4 - 1 = 3
free_cash_flow                 = 3 - 10 = -7   # after interest DUE
pre_service_cash               = 2 + 3 = 5   # opening cash + CFADS + draws
check 5 < 10 interest due: interest is part-paid, principal unpaid
unfunded_operating_shortfall   = 0 = 0
interest_paid                  = 5 = 5
amortization_paid              = 0 = 0
unpaid_interest                = 10 - 5 = 5
unpaid_amortization            = 10 - 0 = 10
funding_gap                    = 5 + 10 + 0 = 15
cash                           = 2 + 3 - 5 - 0 + 0 = 0   # paid basis
debt                           = 100 - 0 = 100
exposure_at_default            = 100 + 5 = 105
enterprise_value               = 8 * 6 = 48
distributable_value            = 48 * 0.95 - 0.6 = 45
check 45 < 105: all of it goes to the loan
recovery_value                 = 45 = 45
claim_loss                     = 105 - 45 = 60
principal_loss                 = 100 - 45 = 55
lgd                            = 60 / 105 = 4/7   # about 0.5714
lender_flow                    = 5 + 0 + 45 = 50
gross_leverage                 = 100 / 8 = 12.5
interest_coverage              = 8 / 10 = 0.8
debt_service_coverage          = 3 / (10 + 10) = 0.15

closing and return (lender)
lender_flow                    = -100 = -100
irr                            = 50 / 100 - 1 = -0.5   # one period
```

### RC-A4b — Default: interest paid, principal part-paid

As RC-A4a with a margin of 17%.

```calc
case RC-A4b
cash                           = 2 = 2

year 1
revenue                        = 80 * 1.25 = 100
ebitda                         = 100 * 0.17 = 17
capex                          = 100 * 0.04 = 4
working_capital                = (100 - 80) * 0.05 = 1
cash_interest                  = 100 * 0.10 = 10   # due
scheduled_amortization         = 100 * 0.10 = 10   # due
taxable_income                 = 17 - 4 - 10 = 3
cash_taxes                     = 3 * 0.25 = 0.75
cfads                          = 17 - 0.75 - 4 - 1 = 11.25
free_cash_flow                 = 11.25 - 10 = 1.25   # after interest DUE
pre_service_cash               = 2 + 11.25 = 13.25   # opening cash + CFADS + draws
check 10 <= 13.25 < 20: interest is paid, principal is part-paid
unfunded_operating_shortfall   = 0 = 0
interest_paid                  = 10 = 10
amortization_paid              = 13.25 - 10 = 3.25
unpaid_interest                = 10 - 10 = 0
unpaid_amortization            = 10 - 3.25 = 6.75
funding_gap                    = 0 + 6.75 + 0 = 6.75
cash                           = 2 + 11.25 - 10 - 3.25 + 0 = 0   # paid basis
debt                           = 100 - 3.25 = 96.75
exposure_at_default            = 96.75 + 0 = 96.75
enterprise_value               = 17 * 6 = 102
distributable_value            = 102 * 0.95 - 0.6 = 96.3
check 96.3 < 96.75: all of it goes to the loan
recovery_value                 = 96.3 = 96.3
claim_loss                     = 96.75 - 96.3 = 0.45
principal_loss                 = 96.75 - 96.3 = 0.45
lgd                            = 0.45 / 96.75 = 1/215   # about 0.0047
lender_flow                    = 10 + 3.25 + 96.3 = 109.55
gross_leverage                 = 96.75 / 17 = 387/68   # about 5.6912
interest_coverage              = 17 / 10 = 1.7
debt_service_coverage          = 11.25 / (10 + 10) = 0.5625

closing and return (lender)
lender_flow                    = -100 = -100
irr                            = 109.55 / 100 - 1 = 0.0955   # one period
```

### RC-A4c — Default: operations cannot be funded

As RC-A4a with a margin of −1% and no priority claims.

```calc
case RC-A4c
cash                           = 2 = 2

year 1
revenue                        = 80 * 1.25 = 100
ebitda                         = 100 * (-0.01) = -1
capex                          = 100 * 0.04 = 4
working_capital                = (100 - 80) * 0.05 = 1
cash_interest                  = 100 * 0.10 = 10   # due
scheduled_amortization         = 100 * 0.10 = 10   # due
taxable_income                 = (-1) - 4 - 10 = -15
cash_taxes                     = 0 = 0   # taxable income is negative
cfads                          = (-1) - 0 - 4 - 1 = -6
free_cash_flow                 = (-6) - 10 = -16   # after interest DUE
pre_service_cash               = 2 + (-6) = -4   # opening cash + CFADS + draws
check -4 < 0: operations themselves cannot be funded; nothing is left for lenders
unfunded_operating_shortfall   = 0 - (-4) = 4
interest_paid                  = 0 = 0
amortization_paid              = 0 = 0
unpaid_interest                = 10 - 0 = 10
unpaid_amortization            = 10 - 0 = 10
funding_gap                    = 10 + 10 + 4 = 24
cash                           = 2 + (-6) - 0 - 0 + 4 = 0   # paid basis
debt                           = 100 - 0 = 100
exposure_at_default            = 100 + 10 = 110
enterprise_value               = 0 = 0   # EBITDA is negative
distributable_value            = 0 = 0
recovery_value                 = 0 = 0
claim_loss                     = 110 - 0 = 110
principal_loss                 = 100 - 0 = 100
lgd                            = 110 / 110 = 1
lender_flow                    = 0 + 0 + 0 = 0
gross_leverage                 = N/A   # EBITDA is not positive
interest_coverage              = (-1) / 10 = -0.1
debt_service_coverage          = (-6) / (10 + 10) = -0.3

closing and return (lender)
lender_flow                    = -100 = -100
irr                            = -1 = -1   # nothing received: complete loss by convention
```

### RC-A5a — Maturity met partly from cash, partly by refinancing

Revenue 250, flat; margin 20%; capex 2%; tax 25%; tax D&A 2%. Opening cash 40, minimum 10. Term loan 200 at 8%, no amortization, maturity year 2. Refinancing at most 3.0x. The replacement loan costs reference + 5%.

```calc
case RC-A5a
cash                           = 40 = 40

year 1
revenue                        = 250 = 250
ebitda                         = 250 * 0.20 = 50
capex                          = 250 * 0.02 = 5
cash_interest                  = 200 * 0.08 = 16
taxable_income                 = 50 - 5 - 16 = 29
cash_taxes                     = 29 * 0.25 = 7.25
cfads                          = 50 - 7.25 - 5 = 37.75
free_cash_flow                 = 37.75 - 16 = 21.75
cash                           = 40 + 37.75 - 16 = 61.75
debt                           = 200 = 200
lender_flow                    = 16 = 16
interest_coverage              = 50 / 16 = 3.125

year 2
revenue                        = 250 = 250
ebitda                         = 250 * 0.20 = 50
capex                          = 250 * 0.02 = 5
cash_interest                  = 200 * 0.08 = 16
taxable_income                 = 50 - 5 - 16 = 29
cash_taxes                     = 29 * 0.25 = 7.25
cfads                          = 50 - 7.25 - 5 = 37.75
free_cash_flow                 = 37.75 - 16 = 21.75
cash_before_maturity           = 61.75 + 37.75 - 16 = 83.5
maturity_due                   = 200 = 200
refinancing_capacity           = 50 * 3 = 150
check coverage capacity 50 / (2 * 0.09) is larger, so leverage binds
cash_needed                    = 200 - 150 = 50
cash_above_minimum             = 83.5 - 10 = 73.5
check 50 <= 73.5: the maturity is met
refinancing_gap                = 0 = 0
maturity_repaid_from_cash      = 50 = 50
refinanced_principal           = 150 = 150
replacement_funding            = 150 = 150
cash                           = 83.5 - 50 = 33.5   # replacement proceeds go straight to the old lender
debt                           = 200 - 50 - 150 + 150 = 150
lender_flow                    = 16 + 50 + 150 = 216

year 3
revenue                        = 250 = 250
ebitda                         = 250 * 0.20 = 50
capex                          = 250 * 0.02 = 5
cash_interest                  = 150 * 0.09 = 13.5   # replacement loan: reference 4% + 5%
taxable_income                 = 50 - 5 - 13.5 = 31.5
cash_taxes                     = 31.5 * 0.25 = 7.875
cfads                          = 50 - 7.875 - 5 = 37.125
free_cash_flow                 = 37.125 - 13.5 = 23.625
cash                           = 33.5 + 37.125 - 13.5 = 57.125
debt                           = 150 = 150
lender_flow                    = 0 = 0   # the original lender has left

closing and return (lender)
lender_flow                    = -200 = -200
irr                            = 0.08 = 0.08   # par loan, 8% cash, repaid at par in year 2
```

### RC-A5b — Maturity default with full recovery

As RC-A5a, but refinancing is limited to 2.0x and the horizon ends in year 2. Recovery: 5.0x EBITDA, 10% costs.

```calc
case RC-A5b
cash                           = 40 = 40

year 1
revenue                        = 250 = 250
ebitda                         = 250 * 0.20 = 50
capex                          = 250 * 0.02 = 5
cash_interest                  = 200 * 0.08 = 16
taxable_income                 = 50 - 5 - 16 = 29
cash_taxes                     = 29 * 0.25 = 7.25
cfads                          = 50 - 7.25 - 5 = 37.75
free_cash_flow                 = 37.75 - 16 = 21.75
cash                           = 40 + 37.75 - 16 = 61.75
debt                           = 200 = 200
lender_flow                    = 16 = 16
interest_coverage              = 50 / 16 = 3.125

year 2
revenue                        = 250 = 250
ebitda                         = 250 * 0.20 = 50
capex                          = 250 * 0.02 = 5
cash_interest                  = 200 * 0.08 = 16
taxable_income                 = 50 - 5 - 16 = 29
cash_taxes                     = 29 * 0.25 = 7.25
cfads                          = 50 - 7.25 - 5 = 37.75
free_cash_flow                 = 37.75 - 16 = 21.75
cash_before_maturity           = 61.75 + 37.75 - 16 = 83.5
maturity_due                   = 200 = 200
refinancing_capacity           = 50 * 2 = 100
check coverage capacity 50 / (2 * 0.09) is larger, so leverage binds
cash_needed                    = 200 - 100 = 100
cash_above_minimum             = 83.5 - 10 = 73.5
check 100 > 73.5: maturity default; nothing is refinanced or repaid (all-or-nothing)
refinancing_gap                = 100 - 73.5 = 26.5
maturity_repaid_from_cash      = 0 = 0
refinanced_principal           = 0 = 0
replacement_funding            = 0 = 0
maturity_unpaid                = 200 = 200
cash                           = 83.5 = 83.5
debt                           = 200 = 200
unpaid_interest                = 0 = 0   # interest was paid
exposure_at_default            = 200 + 0 = 200
enterprise_value               = 50 * 5 = 250
distributable_value            = 250 * 0.90 + 83.5 - 10 = 298.5   # cash above the minimum joins the pool
check 298.5 > 200: paid in full
recovery_value                 = 200 = 200
residual_equity_value          = 298.5 - 200 = 98.5
claim_loss                     = 0 = 0
lgd                            = 0 = 0
lender_flow                    = 16 + 200 = 216

closing and return (lender)
lender_flow                    = -200 = -200
irr                            = 0.08 = 0.08   # default without loss: default is not the same as loss
```

### RC-A6 — Three facilities, two recovery ranks

Revenue 100, flat; margin 10%; capex 3%; tax 25%; tax D&A 3%. Opening and minimum cash 1. Revolver 17 drawn of 20 at 8%, fee 0.5%. First lien 100 at 9%, amortization 1%. Second lien 50 at 12%. Revolver and first lien rank equally, for payment and recovery; the second lien ranks behind. Recovery: 9.0x EBITDA, 10% costs, 6 of priority claims. The lender holds 20%, 20% and 50%.

```calc
case RC-A6

year 1
revenue                        = 100 = 100
ebitda                         = 100 * 0.10 = 10
capex                          = 100 * 0.03 = 3
cash_interest                  = 17 * 0.08 + 100 * 0.09 + 50 * 0.12 = 16.36   # due: 1.36, 9 and 6
commitment_fees                = (20 - 17) * 0.005 = 0.015
scheduled_amortization         = 100 * 0.01 = 1
taxable_income                 = 10 - 3 - 16.36 - 0.015 = -9.375
cash_taxes                     = 0 = 0   # taxable income is negative
cfads                          = 10 - 0 - 3 = 7
free_cash_flow                 = 7 - 16.36 - 0.015 = -9.375
cash_before_draw               = 1 + (-9.375) - 1 = -9.375
draw_capacity                  = 20 - 17 = 3
revolver_draw                  = 3 = 3   # the need of 10.375 is larger than the capacity
pre_service_cash               = 1 + 7 + 3 = 11
rank1_due                      = 1.36 + 0.015 + 9 = 10.375
rank1_paid                     = 10.375 = 10.375   # paid in full
second_lien_paid               = 11 - 10.375 = 0.625
amortization_paid              = 0 = 0
unpaid_interest                = 6 - 0.625 = 5.375
unpaid_amortization            = 1 = 1
unfunded_operating_shortfall   = 0 = 0
funding_gap                    = 5.375 + 1 + 0 = 6.375
interest_paid                  = 10.375 + 0.625 = 11
cash                           = 1 + 7 + 3 - 11 - 0 + 0 = 0
rcf.exposure_at_default        = 17 + 3 = 20
first_lien.exposure_at_default = 100 = 100
second_lien.exposure_at_default = 50 + 5.375 = 55.375
debt                           = 20 + 100 + 50 = 170
exposure_at_default            = 20 + 100 + 55.375 = 175.375
enterprise_value               = 10 * 9 = 90
distributable_value            = 90 * 0.90 - 6 = 75
rcf.recovery_value             = 75 * 20 / 120 = 12.5   # equal rank: pro rata to claims
first_lien.recovery_value      = 75 * 100 / 120 = 62.5
second_lien.recovery_value     = 0 = 0   # nothing is left
recovery_value                 = 12.5 + 62.5 + 0 = 75
claim_loss                     = 175.375 - 75 = 100.375
lgd                            = 100.375 / 175.375 = 803/1403   # about 0.5723
lender_exposure_at_default     = 0.2 * 20 + 0.2 * 100 + 0.5 * 55.375 = 51.6875
lender_recovery_value          = 0.2 * 12.5 + 0.2 * 62.5 = 15
lender_loss                    = 51.6875 - 15 = 36.6875
lender_flow                    = -0.2 * 3 + 0.2 * 10.375 + 0.5 * 0.625 + 15 = 16.7875   # draw funded, interest received, recovery
check -9.375 + 3 < 0: payment default

closing and return (lender)
lender_flow                    = -(0.2 * 17 + 0.2 * 100 + 0.5 * 50) = -48.4
irr                            = 16.7875 / 48.4 - 1 = -2529/3872   # about -0.6532; one period
```

### RC-A7 — PIK for the whole life, repaid at maturity; rate floor active

Revenue 100, flat; margin 40%; capex 5%; tax 25%; tax D&A 5%. Opening and minimum cash 10. Term loan 100: reference 2% with a 3% floor, spread 3%, so 6% in cash, plus 4% PIK; no amortization; maturity year 3. Refinancing at most 4.0x.

```calc
case RC-A7
cash                           = 10 = 10
debt                           = 100 = 100

year 1
revenue                        = 100 = 100
ebitda                         = 100 * 0.40 = 40
capex                          = 100 * 0.05 = 5
cash_interest                  = 100 * 0.06 = 6   # floor 3% + spread 3%
pik_interest                   = 100 * 0.04 = 4   # added to principal, not paid
taxable_income                 = 40 - 5 - 6 - 4 = 25   # PIK is deducted when accrued
cash_taxes                     = 25 * 0.25 = 6.25
cfads                          = 40 - 6.25 - 5 = 28.75
free_cash_flow                 = 28.75 - 6 = 22.75
cash                           = 10 + 28.75 - 6 = 32.75
debt                           = 100 + 4 = 104
lender_flow                    = 6 = 6

year 2
revenue                        = 100 = 100
ebitda                         = 100 * 0.40 = 40
capex                          = 100 * 0.05 = 5
cash_interest                  = 104 * 0.06 = 6.24   # floor 3% + spread 3%
pik_interest                   = 104 * 0.04 = 4.16   # added to principal, not paid
taxable_income                 = 40 - 5 - 6.24 - 4.16 = 24.6   # PIK is deducted when accrued
cash_taxes                     = 24.6 * 0.25 = 6.15
cfads                          = 40 - 6.15 - 5 = 28.85
free_cash_flow                 = 28.85 - 6.24 = 22.61
cash                           = 32.75 + 28.85 - 6.24 = 55.36
debt                           = 104 + 4.16 = 108.16
lender_flow                    = 6.24 = 6.24

year 3
revenue                        = 100 = 100
ebitda                         = 100 * 0.40 = 40
capex                          = 100 * 0.05 = 5
cash_interest                  = 108.16 * 0.06 = 6.4896   # floor 3% + spread 3%
pik_interest                   = 108.16 * 0.04 = 4.3264   # added to principal, not paid
taxable_income                 = 40 - 5 - 6.4896 - 4.3264 = 24.184   # PIK is deducted when accrued
cash_taxes                     = 24.184 * 0.25 = 6.046
cfads                          = 40 - 6.046 - 5 = 28.954
free_cash_flow                 = 28.954 - 6.4896 = 22.4644
cash                           = 55.36 + 28.954 - 6.4896 = 77.8244
maturity_due                   = 108.16 + 4.3264 = 112.4864
refinancing_capacity           = 40 * 4 = 160
check 160 >= 112.4864, and coverage capacity 40 / (2 * 0.07) is larger: fully refinanced
refinanced_principal           = 112.4864 = 112.4864
debt                           = 112.4864 = 112.4864   # the replacement loan
lender_flow                    = 6.4896 + 112.4864 = 118.976   # accrued PIK turns into cash only here

closing and return (lender)
lender_flow                    = -100 = -100
irr                            = 0.10 = 0.1   # 6% cash + 4% PIK, no default, repaid at the accreted balance
```

### RC-A8 — Tax losses created, then used under an 80% limit

Revenue 100, flat; margin 10%, 20%, 30%; capex 2%; tax 25%; tax D&A 5%. Opening cash 20, minimum 5. Term loan 100 at 10%, no amortization. Opening tax losses 5; losses may offset at most 80% of positive taxable income; no expiry.

```calc
case RC-A8
cash                           = 20 = 20
nol_closing                    = 5 = 5

year 1
revenue                        = 100 = 100
ebitda                         = 100 * 0.10 = 10
capex                          = 100 * 0.02 = 2
cash_interest                  = 100 * 0.10 = 10
taxable_income                 = 10 - 5 - 10 = -5
nol_used                       = 0 = 0
nol_generated                  = 0 - (-5) = 5
cash_taxes                     = 0 = 0   # a loss: no refund
nol_closing                    = 5 + 5 - 0 = 10
cfads                          = 10 - 0 - 2 = 8
free_cash_flow                 = 8 - 10 = -2
cash                           = 20 + 8 - 10 = 18
debt                           = 100 = 100
lender_flow                    = 10 = 10

year 2
revenue                        = 100 = 100
ebitda                         = 100 * 0.20 = 20
capex                          = 100 * 0.02 = 2
cash_interest                  = 100 * 0.10 = 10
taxable_income                 = 20 - 5 - 10 = 5
check losses available 10 > limit 0.80 * 5: the limit binds
nol_used                       = 0.80 * 5 = 4
nol_generated                  = 0 = 0
cash_taxes                     = (5 - 4) * 0.25 = 0.25
nol_closing                    = 10 + 0 - 4 = 6
cfads                          = 20 - 0.25 - 2 = 17.75
free_cash_flow                 = 17.75 - 10 = 7.75
cash                           = 18 + 17.75 - 10 = 25.75
debt                           = 100 = 100
lender_flow                    = 10 = 10

year 3
revenue                        = 100 = 100
ebitda                         = 100 * 0.30 = 30
capex                          = 100 * 0.02 = 2
cash_interest                  = 100 * 0.10 = 10
taxable_income                 = 30 - 5 - 10 = 15
check losses available 6 < limit 0.80 * 15: all are used
nol_used                       = 6 = 6
nol_generated                  = 0 = 0
cash_taxes                     = (15 - 6) * 0.25 = 2.25
nol_closing                    = 6 + 0 - 6 = 0
cfads                          = 30 - 2.25 - 2 = 25.75
free_cash_flow                 = 25.75 - 10 = 15.75
cash                           = 25.75 + 25.75 - 10 = 41.5
debt                           = 100 = 100
lender_flow                    = 10 = 10

closing and return (lender)
lender_flow                    = -100 = -100
irr                            = N/A   # unresolved: the loan is still owed at year 3
```

### RC-A9 — Loan repaid by the cash sweep before the horizon

Revenue 100, flat; margin 50%; capex 5%; tax 25%; tax D&A 5%. Opening and minimum cash 10. Term loan 60 at 10%, amortization 10%, maturity year 6, **after** the four-year horizon. Sweep: 100% of free cash flow after scheduled amortization.

```calc
case RC-A9
cash                           = 10 = 10
debt                           = 60 = 60

year 1
revenue                        = 100 = 100
ebitda                         = 100 * 0.50 = 50
capex                          = 100 * 0.05 = 5
cash_interest                  = 60 * 0.10 = 6
taxable_income                 = 50 - 5 - 6 = 39
cash_taxes                     = 39 * 0.25 = 9.75
cfads                          = 50 - 9.75 - 5 = 35.25
free_cash_flow                 = 35.25 - 6 = 29.25
scheduled_amortization         = 60 * 0.10 = 6
excess_cash_flow               = 29.25 - 6 = 23.25
balance_before_sweep           = 60 - 6 = 54
check 23.25 < 54: all of it is swept
mandatory_prepayment           = 23.25 = 23.25
cash                           = 10 + 35.25 - 6 - 6 - 23.25 = 10
debt                           = 60 - 6 - 23.25 = 30.75
lender_flow                    = 6 + 6 + 23.25 = 35.25

year 2
revenue                        = 100 = 100
ebitda                         = 100 * 0.50 = 50
capex                          = 100 * 0.05 = 5
cash_interest                  = 30.75 * 0.10 = 3.075
taxable_income                 = 50 - 5 - 3.075 = 41.925
cash_taxes                     = 41.925 * 0.25 = 10.48125
cfads                          = 50 - 10.48125 - 5 = 34.51875
free_cash_flow                 = 34.51875 - 3.075 = 31.44375
scheduled_amortization         = 60 * 0.10 = 6
excess_cash_flow               = 31.44375 - 6 = 25.44375
balance_before_sweep           = 30.75 - 6 = 24.75
check 25.44375 > 24.75: the sweep stops at the balance
mandatory_prepayment           = 24.75 = 24.75
cash                           = 10 + 34.51875 - 3.075 - 6 - 24.75 = 10.69375
debt                           = 30.75 - 6 - 24.75 = 0
lender_flow                    = 3.075 + 6 + 24.75 = 33.825

year 3
revenue                        = 100 = 100
ebitda                         = 100 * 0.50 = 50
capex                          = 100 * 0.05 = 5
cash_interest                  = 0 * 0.10 = 0
taxable_income                 = 50 - 5 - 0 = 45
cash_taxes                     = 45 * 0.25 = 11.25
cfads                          = 50 - 11.25 - 5 = 33.75
free_cash_flow                 = 33.75 - 0 = 33.75
scheduled_amortization         = 0 = 0   # nothing is owed
mandatory_prepayment           = 0 = 0
cash                           = 10.69375 + 33.75 - 0 - 0 - 0 = 44.44375
debt                           = 0 - 0 - 0 = 0
lender_flow                    = 0 + 0 + 0 = 0

year 4
revenue                        = 100 = 100
ebitda                         = 100 * 0.50 = 50
capex                          = 100 * 0.05 = 5
cash_interest                  = 0 * 0.10 = 0
taxable_income                 = 50 - 5 - 0 = 45
cash_taxes                     = 45 * 0.25 = 11.25
cfads                          = 50 - 11.25 - 5 = 33.75
free_cash_flow                 = 33.75 - 0 = 33.75
scheduled_amortization         = 0 = 0   # nothing is owed
mandatory_prepayment           = 0 = 0
cash                           = 44.44375 + 33.75 - 0 - 0 - 0 = 78.19375
debt                           = 0 - 0 - 0 = 0
lender_flow                    = 0 + 0 + 0 = 0

closing and return (lender)
lender_flow                    = -60 = -60
irr                            = 0.10 = 0.1   # resolved in year 2 although the stated maturity is after the horizon
npv_check                      = -60 + 35.25 / 1.1 + 33.825 / 1.21 = 0   # must be zero at the IRR
```

### RC-A10 — Loan still outstanding at the horizon

Revenue 100, flat; margin 30%; capex 5%; tax 25%; tax D&A 5%. Opening and minimum cash 10. Term loan 100 at 9%, amortization 2%, maturity year 5; the forecast stops in year 2.

```calc
case RC-A10
cash                           = 10 = 10
debt                           = 100 = 100

year 1
revenue                        = 100 = 100
ebitda                         = 100 * 0.30 = 30
capex                          = 100 * 0.05 = 5
cash_interest                  = 100 * 0.09 = 9
scheduled_amortization         = 100 * 0.02 = 2
taxable_income                 = 30 - 5 - 9 = 16
cash_taxes                     = 16 * 0.25 = 4
cfads                          = 30 - 4 - 5 = 21
free_cash_flow                 = 21 - 9 = 12
cash                           = 10 + 21 - 9 - 2 = 20
debt                           = 100 - 2 = 98
lender_flow                    = 9 + 2 = 11   # cash actually received

year 2
revenue                        = 100 = 100
ebitda                         = 100 * 0.30 = 30
capex                          = 100 * 0.05 = 5
cash_interest                  = 98 * 0.09 = 8.82
scheduled_amortization         = 100 * 0.02 = 2
taxable_income                 = 30 - 5 - 8.82 = 16.18
cash_taxes                     = 16.18 * 0.25 = 4.045
cfads                          = 30 - 4.045 - 5 = 20.955
free_cash_flow                 = 20.955 - 8.82 = 12.135
cash                           = 20 + 20.955 - 8.82 - 2 = 30.135
debt                           = 98 - 2 = 96
lender_flow                    = 8.82 + 2 = 10.82   # cash actually received
terminal_claim                 = 96 = 96   # still owed; not a receipt
terminal_book_mark             = 96 = 96   # a valuation, only under the book-value policy

closing and return (lender)
lender_flow                    = -100 = -100
irr                            = N/A   # unresolved policy: no IRR
irr_with_book_mark             = 0.09 = 0.09   # book-value policy: par mark on a 9% loan
receipts_multiple              = (11 + 10.82) / 100 = 0.2182   # cash received only
```
