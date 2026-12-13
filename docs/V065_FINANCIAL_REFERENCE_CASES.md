# V065-TIME — Financial reference cases T1–T14 (proposal)

**Status: proposal. Nothing here is implemented.** These cases specify what a future subannual engine must reproduce. Every expected number was recomputed independently by script (exact rational arithmetic where the case is exactly representable) before being written; the cases will become reference tests in the first implementation block that needs them (`tests/reference/`, as `docs/PIK_POLICIES_SPEC.md` did for PIK).

Synthetic data only. Units: USD millions; rates are decimals. Dates are ISO; periods are half-open `[start, end)`.

**Conventions assumed (each tied to a decision in `docs/V065_TIME_ARCHITECTURE_PROPOSAL.md` §13).** Unless a case says otherwise: 30/360 day count (so a month accrues `rate/12`), because it makes the hand arithmetic exact (TD13 is open; the ACT/360 variants are given where they matter); interest accrues on the balance actually outstanding (TD14); interest is paid in arrears on the last day of each month and, on the same date, **interest is paid before principal** (existing decision Q6); revolver draws and obligations are tested against cash at the payment date (TD15, TD27); a default is the first date an obligation is not paid in full (TD19, no grace). A case that depends on an unresolved convention says so under "Depends on".

Every case has: assumptions, event sequence, expected values, formulas, validation criteria and **tests that must fail**. A test that must fail is an alternative (wrong) computation that the reference expected value must *reject*; it guards against a plausible but wrong implementation.

---

## T1 — Twelve-month loan, monthly interest, quarterly amortization

**Depends on:** TD13, TD14. **Assumptions.** Term loan 120 funded 2027-01-01, matures 2027-12-31 (month 12 end). Reference rate 4% flat, floor 0, spread 5% → 9% all-in. 30/360. Interest paid monthly in arrears. Principal installments of 6 (5% of original) on the last day of months 3, 6 and 9; the remaining principal is repaid at maturity (month 12). No default.

**Event sequence per month `m`:** close accrual → pay interest → (months 3, 6, 9) pay 6 principal → (month 12) pay the installment and the remaining balance.

| Month | Balance accruing | Interest `bal × 0.09/12` | Principal paid | Closing balance |
|---|---|---|---|---|
| 1 | 120 | 0.9000 | 0 | 120 |
| 2 | 120 | 0.9000 | 0 | 120 |
| 3 | 120 | 0.9000 | 6 | 114 |
| 4 | 114 | 0.8550 | 0 | 114 |
| 5 | 114 | 0.8550 | 0 | 114 |
| 6 | 114 | 0.8550 | 6 | 108 |
| 7 | 108 | 0.8100 | 0 | 108 |
| 8 | 108 | 0.8100 | 0 | 108 |
| 9 | 108 | 0.8100 | 6 | 102 |
| 10 | 102 | 0.7650 | 0 | 102 |
| 11 | 102 | 0.7650 | 0 | 102 |
| 12 | 102 | 0.7650 | 102 (6 installment + 96 balloon) | 0 |

Totals: **interest 9.99**, principal 120, cash paid 129.99. **Formula:** `I_m = B_{m-1} · (max(ref, floor) + spread) / 12`.

**Reconciliation to the annual engine.** The annual engine charges interest on the *opening* balance: `120 × 0.09 = 10.80`. The difference −0.81 equals `0.09 × (6×9/12 + 6×6/12 + 6×3/12)` = `0.09 × 9 = 0.81`: the interest saved by intra-year amortization. This is a *legitimate* difference, not a defect.

**Validation.** Σ principal = 120; closing balance after month 12 = 0; interest total 9.99 ± 1e-12; every month's accrual = payment (no accrued remainder); cash paid = interest + principal each month.

**Must fail.** (a) An engine that accrues on opening-year balance (10.80). (b) Paying principal before interest on the same date changes nothing here (accrual is on prior balances), so this case does *not* test Q6; T14 does. (c) Treating the month-12 installment as 96 (dropping the 6) — closing balance would be 6 not 0.

---

## T2 — Floating-rate loan with reset dates and a rate floor

**Depends on:** TD12, TD13. **Assumptions.** Principal 100 constant; spread 5.5%; reference-rate **floor 3.5%** applies to the reference rate; resets quarterly **in advance** on 2027-01-01, 04-01, 07-01, 10-01 with observed reference rates 4.0%, 4.5%, 3.0%, 5.0%. Interest paid monthly in arrears.

| Quarter | Observed ref | Floored ref `max(ref, 3.5%)` | All-in | 30/360 quarter interest | Monthly payment |
|---|---|---|---|---|---|
| Q1 | 4.0% | 4.0% | 9.5% | 2.3750 | 0.791667 |
| Q2 | 4.5% | 4.5% | 10.0% | 2.5000 | 0.833333 |
| Q3 | 3.0% | **3.5%** | 9.0% | 2.2500 | 0.750000 |
| Q4 | 5.0% | 5.0% | 10.5% | 2.6250 | 0.875000 |

**Total, 30/360: 9.75.**

**ACT/360 variant (calendar 2027, quarter lengths 90, 91, 92, 92 days):** `100 × all-in × days/360` = 2.375000, 2.527778, 2.300000, 2.683333 → **9.886111** (+1.40 % versus 30/360).

**Validation.** The floor is applied to the *reference* rate before adding the spread; Q3's all-in is 9.0 %, not 8.5 %; the rate is fixed for the whole interest period at the reset date (a mid-quarter path move changes nothing until the next reset).

**Must fail.** (a) An engine that ignores the floor: Q3 = 2.125, total **9.625** ≠ 9.75. (b) An engine that uses the *observed* rate at payment date instead of the reset-date rate. (c) A floor applied to the all-in rate (here equivalent to no floor, since every all-in rate exceeds 3.5 %): total 9.625 ≠ 9.75.

---

## T3 — Liquid at year-end but an intra-year payment default

**Depends on:** TD15, TD19. **Assumptions.** Term loan 100, 10% fixed, interest 2.5 paid at the end of each quarter (30/360, quarterly payments), no amortization, no revolver. Opening cash 3.0, minimum cash 0. Operating cash flow before debt service by quarter (already net of tax and capex): Q1 +1.0, Q2 −1.0, Q3 +2.0, Q4 +9.0 (annual total +11.0). Cash is accrued by the day within the quarter (TD15), so for a payment at quarter end the whole quarter's flow is available.

**Sequence.** Q1: cash 3 + 1 = 4.0; pay 2.5 → 1.5. Q2: cash 1.5 − 1.0 = 0.5; interest due 2.5, only 0.5 payable → **unpaid interest 2.0; payment default on 2027-06-30**.

**Annual engine.** Year-end cash = 3.0 + 11.0 − 10.0 = **4.0 ≥ 0**: no default.

**Expected subannual outputs.** `default_date = 2027-06-30`, `default_type = payment_default`, `first_missed_obligation` = the June interest payment, unpaid accrued interest 2.0 (plus accrued-through-default if the default date is not a payment date), cash after default 0.0.

**Validation.** Default date earlier than year-end; the annual-aggregate operating flow = 11.0 (reconciles); the legacy-mode run of the same inputs reports no default.

**Must fail.** (a) Testing liquidity only at year-end. (b) Netting the entire year's flow before testing any payment. (c) Recording the default on 2027-12-31.

---

## T4 — Quarterly EBITDA and trailing-twelve-month measures

**Depends on:** TD7. **Assumptions.** Quarterly EBITDA after closing (Q1..Q8): 20, 22, 25, 30, 21, 23, 26, 32. Analyst-supplied **pre-closing** quarters (oldest to newest): 18, 19, 19.5, 20.5. Debt 400 constant. Measurement dates are quarter ends.

| Quarter | TTM EBITDA (sum of last four quarters) | Debt / TTM |
|---|---|---|
| Q1 | 19 + 19.5 + 20.5 + 20 = **79.0** | 5.0633 |
| Q2 | 19.5 + 20.5 + 20 + 22 = **82.0** | 4.8780 |
| Q3 | 20.5 + 20 + 22 + 25 = **87.5** | 4.5714 |
| Q4 | 20 + 22 + 25 + 30 = **97.0** | 4.1237 |
| Q5 | 22 + 25 + 30 + 21 = **98.0** | 4.0816 |
| Q6 | 25 + 30 + 21 + 23 = **99.0** | 4.0404 |
| Q7 | 30 + 21 + 23 + 26 = **100.0** | 4.0000 |
| Q8 | 21 + 23 + 26 + 32 = **102.0** | 3.9216 |

**Missing history.** Without the pre-closing quarters (and without a contract pre-history rule), TTM at Q1–Q3 is `undefined`, reason `insufficient_history`; Q4 onward are defined and identical to the table. Debt/TTM at Q1–Q3 is then undefined too (never zero).

**Validation.** TTM(Q8) − TTM(Q7) = EBITDA(Q8) − EBITDA(Q4) = 32 − 30 = 2 ✓ (rolling sum identity); the annual EBITDA of year 1 (97) equals TTM(Q4).

**Must fail.** (a) Using a calendar-year sum at Q5 (97, not 98). (b) Defining TTM at Q1 as `20 × 4 = 80` without a contract annualization rule. (c) Treating undefined as 0.

---

## T5 — Stub-period acquisition closing

**Depends on:** TD4, TD13, TD33. **Assumptions.** Fiscal year = calendar year. Closing 2027-03-18. Annual 2027 EBITDA anchor 60.0 (full fiscal year). Term loan 100 at 9% all-in funded at closing, ACT/360, interest paid on the last day of each month in arrears.

**Operating stub.** Days owned `[2027-03-18, 2028-01-01)` = 14 (March) + 30 + 31 + 30 + 31 + 31 + 30 + 31 + 30 + 31 = **289** days of 365. Share `289/365 = 0.791781`; stub-year EBITDA `60 × 289/365 = 47.506849`. Monthly day-weighted allocation: March `60 × 14/365 = 2.301370`; April `60 × 30/365 = 4.931507`; … each remaining month by its day count; they re-sum to 47.506849.

**Debt stub.** First interest period `[03-18, 04-01)` = **14 days**; interest `100 × 0.09 × 14/360 = 0.350000` paid on 2027-03-31. Second period (April) `100 × 0.09 × 30/360 = 0.75`.

**Validation.** Σ allocated EBITDA = 47.506849 ± 1e-9; the *annual anchors* are still the full-year 2027 values (the same annual path set serves the stub year); the annual NOL cap and tax treatment of the stub year are as decided in TD33.

**Must fail.** (a) Nine-twelfths (45.0) or ten-twelfths (50.0) of the annual EBITDA. (b) A 30-day first interest period. (c) Allocating the *full* annual anchor of 60 to the stub year.

---

## T6 — Revolver with monthly draws, repayments and commitment fees

**Depends on:** TD14, TD15, TD27. **Assumptions.** Commitment 50; revolver all-in 8% (30/360); commitment fee 0.50 % on undrawn (30/360); minimum cash 5.0; opening cash 5.0, revolver drawn 0. Monthly cash flow *before revolver interest and fees*: −4, −3, +2, +6, +4, −1. Policy: at each month-end pay revolver interest and fee from cash; if cash < minimum, draw the amount that restores the minimum (within commitment); if cash > minimum and the revolver is drawn, repay from the excess. Interest and fee accrue on the balance outstanding during the month (i.e. the previous month-end balance).

| Month | Interest | Fee | Draw | Repay | Closing balance | Closing cash |
|---|---|---|---|---|---|---|
| 1 | 0.000000 | 0.020833 | 4.020833 | 0 | 4.020833 | 5.000000 |
| 2 | 0.026806 | 0.019158 | 3.045964 | 0 | 7.066797 | 5.000000 |
| 3 | 0.047112 | 0.017889 | 0 | 1.934999 | 5.131798 | 5.000000 |
| 4 | 0.034212 | 0.018695 | 0 | 5.131798 | 0.000000 | 5.815295 |
| 5 | 0.000000 | 0.020833 | 0 | 0 | 0.000000 | 9.794462 |
| 6 | 0.000000 | 0.020833 | 0 | 0 | 0.000000 | 8.773629 |

Worked months: M1 fee `50 × 0.005/12 = 0.020833`; cash `5 − 4 − 0.020833 = 0.979167 < 5` → draw `4.020833`. M2 interest `4.020833 × 0.08/12 = 0.026806`; fee `45.979167 × 0.005/12 = 0.019158`; cash `5 − 3 − 0.026806 − 0.019158 = 1.954036` → draw `3.045964`. M3 interest `7.066797 × 0.08/12 = 0.047112`; fee `42.933203 × 0.005/12 = 0.017889`; cash `5 + 2 − 0.047112 − 0.017889 = 6.934999`; excess `1.934999` repays. Totals: interest **0.108130**, fees **0.118242**.

**Validation.** Cash conservation each month: `closing cash = opening + flow − interest − fee + draw − repay`; balance ≤ commitment; no draw and repayment in the same month; fee base = commitment − accruing balance (never the closing balance).

**Must fail.** (a) Fee on the *full* commitment (0.0208333 every month). (b) Interest on the closing balance of the same month (charging month 1 interest 0.0268 on the draw made at its end). (c) Drawing an amount that restores cash only to *zero* (not to the minimum).

---

## T7 — Maturity occurring before the end of a financial year

**Depends on:** TD26. **Assumptions.** Fiscal year = calendar year. Facility A: 80 matures **2027-09-30**; no other debt; cash after the September interest payment 30.0; minimum cash 5.0; market `max_leverage 4.0x`, `min_interest_coverage 2.0`, refinancing at 9% all-in; reporting lag 45 days so the last EBITDA *available* on 2027-09-30 is the TTM to 2027-06-30 (available 2027-08-14), **22.0**. `refinancing_first` funding order.

**Case 7a — market open.** Capacity by leverage `4.0 × 22 = 88`; by coverage `22 / 2.0 / 0.09 = 122.2`; binding capacity 88 ≥ 80. Refinance 80 on 2027-09-30; cash unchanged at 30.0. Original lender exits on that date (if its replacement share is 0).

**Case 7b — market closed.** Cash above minimum 25.0 < 80: shortfall **55.0**; **maturity default on 2027-09-30** (not 2027-12-31).

**Annual-engine contrast.** Maturity falls in the 2027 row and is tested on the year-end state; a borrower whose Q4 cash recovery brings year-end cash above the due amount would not show a default, although the maturity default on 09-30 had already occurred.

**Validation.** `default_date = 2027-09-30`; shortfall 55.0; capacity inputs reference only information with availability date ≤ 2027-09-30.

**Must fail.** (a) Using the full-year 2027 EBITDA (30.0 → capacity 120) — not available on 09-30 (look-ahead). (b) Testing the maturity at 2027-12-31. (c) Using the Sep-30 TTM (not yet available).

---

## T8 — Midyear default with accrued unpaid interest and facility-specific recovery

**Depends on:** TD19, TD20, TD21. **Assumptions.** First lien 100 at 9% (lender share **40 %**, recovery priority 1); second lien 50 at 11 % (lender share 0, priority 2). 30/360, interest paid monthly in arrears. The borrower cannot pay the July interest on **2027-07-31** and defaults that day (earlier payments were made). Recovery: last available LTM EBITDA at default **18.0**, multiple 6.0, restructuring cost 5 %, cash above minimum 0, priority claims 2.0.

**Claims.** Unpaid July interest: first lien `100 × 0.09/12 = 0.75`; second lien `50 × 0.11/12 = 0.458333`. (No accrual after 07-31 because the default date is the payment date.) Claim: first lien **100.75**, second lien **50.458333**.

**Distributable value.** `18 × 6 × (1 − 0.05) = 102.6`; less priority claims 2.0 → **100.6**.

**Waterfall.** First lien receives `min(100.75, 100.6) = 100.6` (recovery rate 0.998511); second lien **0**.

**Lender (40 % of the first lien).** EAD `0.4 × 100.75 = 40.30`; recovery `0.4 × 100.6 = 40.24`; claim loss **0.06**; principal `40.0`, recovery 40.24 ≥ 40 → principal loss **0** (recoveries apply to principal first). The lender event is therefore **loss-positive on claim loss, with zero principal loss**. The borrower default, lender exposure at default and lender loss-positive flags are all true and distinct.

**Validation.** Σ recoveries = 100.6 = distributable value; second lien lender exposure 0 (lender holds no position); claim = principal + unpaid interest.

**Must fail.** (a) Recording the claim as principal only (100): lender claim loss 0.0 and no loss-positive event. (b) Valuing recovery on the *Dec-2027* forecast EBITDA (not yet available). (c) Allocating recovery pro rata between the two liens.

---

## T9 — Seasonal borrower: unchanged annual forecast, different quarterly liquidity risk

**Depends on:** TD4, TD5, TD15. **Assumptions.** Annual operating cash flow before debt service 40, identical in both profiles. Debt service 8 at the end of every quarter (32 per year). Opening cash 1.0, minimum cash 0, no revolver.

| Quarter | Uniform profile (10 / 10 / 10 / 10): closing cash | Seasonal profile (weights 1/8, 1/8, 1/4, 1/2 → 5, 5, 10, 20): closing cash |
|---|---|---|
| Q1 | 1 + 10 − 8 = 3 | 1 + 5 − 8 = **−2 → payment default 2027-03-31** |
| Q2 | 5 | (stopped) |
| Q3 | 7 | |
| Q4 | 9 | |

**Annual view.** Both profiles end the year with `1 + 40 − 32 = 9`; the annual engine cannot distinguish them.

**Validation.** Σ weights = 1; Σ quarterly flows = 40 in both; the two profiles differ only in intra-year allocation; the seasonal run reports a default in Q1, the uniform run none.

**Must fail.** (a) Accepting weights summing to 0.9. (b) Allocating by revenue when the analyst supplied explicit cash-flow weights. (c) Ignoring the supplied seasonality (both profiles would then match).

---

## T10 — Refinancing that exits the original lender during a financial period

**Depends on:** TD26, TD30. **Assumptions.** Facility F1 100 at 9%, lender share **50 %**, matures **2027-06-30**; replacement facility 100 at 9 %, 30/360, monthly interest, funded 2027-06-30. The borrower later defaults on the replacement on **2027-10-31** (unpaid October interest 0.75; recovery 60 % of the claim for this illustration).

**Case 10a — replacement lender share 0 (lender exits).** On 2027-06-30 the lender receives principal `50` and June interest `50 × 0.09/12 = 0.375`: lender cash received **50.375**; `lender_original_exit_date = 2027-06-30`; `lender_status = repaid`. The October borrower default is counted in borrower PD, but the lender has **no exposure at default and no loss** (status stays `repaid`).

**Case 10b — replacement lender share 30 %.** New investment: funded **30** on 2027-06-30 (`lender_replacement_entry_date`); net lender cash on that date `50.375 − 30 = +20.375`. At the default: claim `100 + 0.75 = 100.75`; lender share `0.30 × 100.75 = 30.225` EAD; recovery `0.6 × 30.225 = 18.135`; claim loss **12.090**; principal loss `max(0, 30 − 18.135) = 11.865`. Original exit and replacement entry are the same date but distinct fields.

**Validation.** Lender holds the original facility on dates `< 2027-06-30` only; `lender_replacement_funded = 30` only in 10b; lender cash flows on 06-30 sum as stated.

**Must fail.** (a) Exit recorded at year-end. (b) A lender loss in 10a. (c) Treating the replacement as the original position (no new-investment record).

---

## T11 — Tax-loss carryforward across subannual periods with annual reconciliation

**Depends on:** TD16, TD17. **Assumptions.** Tax rate 25 %; opening NOL 20; utilisation cap 50 % of positive annual taxable income; quarterly taxable income: Q1 −10, Q2 +5, Q3 +15, Q4 +20 (annual **+30**).

**Annual determination (recommended; F1 unchanged).** NOL used `min(20, 0.5 × 30) = 15`; taxable after NOL 15; tax `3.75`; NOL closing `20 − 15 = 5`. (The Q1 loss nets inside the fiscal year before the cap applies.)

**Instalment view (YTD true-up, optional TD16 variant).** Year-to-date taxable income: −10, −5, +10, +30. Cumulative tax: 0, 0, `0.25 × (10 − min(20, 5)) = 1.25`, `3.75`. Instalments: 0, 0, **1.25**, **2.50**; total **3.75 = annual tax** ✓.

**Rejected alternative (cap applied per quarter).** Q1: loss, NOL → 30. Q2: used `min(30, 2.5) = 2.5`, tax 0.625. Q3: used 7.5, tax 1.875. Q4: used 10, tax 2.50. Total tax **5.00**, NOL closing **10**: differs from the annual determination, so it is not acceptable under F1.

**Validation.** Annual tax = 3.75 and annual NOL closing = 5 in every implementation; instalments (if used) sum to the annual tax; NOL never negative; no refund (an instalment is never negative).

**Must fail.** (a) Per-quarter application (tax 5.00). (b) Instalments that sum to 3.75 only by allowing a negative (refund) instalment. (c) Losing the Q1 loss because it occurs in a loss quarter.

---

## T12 — Two structures on identical subannual stochastic paths

**Depends on:** TD8, TD25. **Assumptions.** Four fixed illustrative paths with quarterly operating cash flow before debt service: P1 [5, 5, 5, 5]; P2 [2, −1, 4, 8]; P3 [6, 6, −4, −6]; P4 [3, 3, 3, 3]. Opening cash 2.0, minimum cash 0. **Structure A:** debt service 4 per quarter. **Structure B:** 3 per quarter. A path defaults in the first quarter in which cash after the quarter's flow is less than the debt service due. Exposure 100, LGD 50 % (loss 50 per default), lender share 100 %.

| Path | Structure A default quarter | Structure B default quarter |
|---|---|---|
| P1 | none | none |
| P2 | Q2 | Q2 |
| P3 | Q3 | Q4 |
| P4 | Q3 | **none** |

(P3 under A: cash 8 → 4 after Q1, 10 → 6 after Q2, 2 < 4 at Q3. P4 under B: cash 5 → 2, 5 → 2, 5 → 2, 5 → 2.)

**Results.** PD_A = 3/4 = 0.75; PD_B = 2/4 = 0.50; **ΔPD = −0.25**. EL_A = `3 × 50 / 4 = 37.5`; EL_B = `2 × 50 / 4 = 25.0`; **ΔEL = −12.5**. Paired migration: `n00 = 1` (P1), `n10 = 1` (P4 avoided), `n11 = 2` (P2, P3), `n01 = 0`. Timing: P3 defaults **later** under B. Decomposition: avoided default P4 contributes `−50/4 = −12.5`; common defaults have equal severity, so exposure and LGD effects are 0; total −12.5 ✓.

**Validation.** Both structures consume the identical path-set fingerprint and identical arrays (common random numbers); changing the structure never changes any array; the comparison is refused if one structure were evaluated on a different grid, calendar or path set (TD25).

**Must fail.** (a) A comparison of A on a quarterly grid with B on an annual grid. (b) Regenerating different paths per structure (P4 would not be a paired avoided default). (c) Reporting ΔPD from marginal Wilson bounds instead of the paired table (approved V6-D3, still applicable).

---

## T13 — Contractual test, notice and cure deadline on different dates

**Depends on:** TD7 (availability), TD19. **Assumptions (dates are calendar days).** Maintenance covenant: maximum debt / TTM EBITDA 4.25x, tested on delivery of the compliance certificate, due **45 days** after each quarter end. Cure period 30 days from the notice; notice due within **6 days** of breach identification. Measurement **2027-06-30**: debt 400, TTM EBITDA 90 → leverage **4.444 > 4.25**.

| Step | Date |
|---|---|
| Measurement date | 2027-06-30 |
| Information availability date | 2027-08-14 (`06-30 + 45`) |
| Testing date | 2027-08-14 |
| Breach identification | 2027-08-14 |
| Notice date | 2027-08-20 (`+ 6`) |
| Cure deadline | 2027-09-19 (`08-20 + 30`) |
| Lender rights become available (if uncured) | 2027-09-20 |
| Next interest payment | 2027-09-30, **paid in full → no payment default** |

**Validation.** All dates differ; availability ≥ measurement; testing ≥ availability; notice ≥ breach; the test reads only snapshots with `availability ≤ 2027-08-14` (so it cannot use July EBITDA, available 2027-09-14); a breach creates a *record and a right*, never a payment default; no right is exercised without an explicit policy (V0.8).

**Must fail.** (a) Computing the cure deadline from the measurement date (2027-07-30). (b) A test on 08-14 that uses 2027-07-31 EBITDA (look-ahead). (c) Recording a payment default on 2027-08-14 or 2027-09-20.

---

## T14 — Same-day events whose order changes the financial outcome

**Depends on:** TD18. **T14a (draw vs payment).** On 2027-06-30: cash 4.0; minimum cash 2.0; interest due 3.0; scheduled principal due 5.0; undrawn revolver availability 10.0.

| Order | Result |
|---|---|
| **Draw before payments** (annual-engine convention) | Needs `3 + 5 + 2 − 4 = 6` ≤ 10 → draw 6; pay 3 + 5; closing cash 2.0; revolver 6.0; **no default** |
| **Payments before any draw** | Pay interest 3 → cash 1.0; principal 5 cannot be paid from 1.0 → **unpaid 4.0, payment default** |

**T14b (measurement vs principal payment).** Debt 100, TTM EBITDA 25, a principal payment of 10 on the same date as the covenant measurement, maximum leverage 3.75x.

| Order | Leverage | Result |
|---|---|---|
| Measure **before** the payment | `100 / 25 = 4.00` | breach |
| Measure **after** the payment | `90 / 25 = 3.60` | no breach |

**Expected behaviour.** The engine applies the order key (contract-specified if the agreement says so, otherwise the documented analyst convention), records the *source* of the ordering, and reports the group as `ordering_dependent` when a permuted order changes the outcome (here both groups do). It never silently chooses without disclosure.

**Validation.** The result of each order is reproduced exactly under an explicit `event_order` override; the diagnostic flags both groups; the default-convention result carries `analyst_convention` in `conventions_in_force`.

**Must fail.** (a) An engine whose result changes with the *input listing order* of same-date events. (b) An engine that reports no ordering sensitivity for T14a or T14b. (c) An engine that silently treats the convention as contract-specified.

---

## Cross-case validation requirements

1. **Annual-equivalent configuration (L1).** With one 12-month ledger period, year-end payments, opening-balance accrual, annual taxes and annual events, the new engine must reproduce the legacy engine to 1e-9 on `assumptions.json` and on randomized structures (the validation device of TD24). Any mismatch is a defect of the new engine.
2. **Reconciliation.** Each ledger period: `closing cash = opening cash + operating flow − taxes − capex − interest − fees − principal ± draws/repayments ± sweeps ± funding − unfunded`; debt roll-forward; accrued-interest roll-forward (`opening + accrual − paid = closing`); annual re-sums of every allocated flow equal the annual assumptions to 1e-9.
3. **Look-ahead guard.** A mutation that reads current state instead of the availability-filtered snapshot must fail T7, T8 and T13.
4. **Determinism.** Same inputs and seed give bit-identical outcomes for 1, 2 and 4 workers; audit on/off gives identical financial numbers.
5. **Resolution adequacy.** A contract with monthly interest evaluated on a quarterly ledger is refused (or labelled a partial illustration); T1 on a quarterly grid must therefore be refused.
