# V065-TIME — Financial reference cases T1–T14 (proposal)

**Status: proposal, revision 1 (review cycle 1). Nothing here is implemented.** These cases specify what a future subannual engine must reproduce. Every expected number was recomputed independently by script (exact rational arithmetic where the case is exactly representable) before being written; the cases will become reference tests in the first implementation block that needs them (`tests/reference/`, as `docs/PIK_POLICIES_SPEC.md` did for PIK).

Synthetic data only. Units: USD millions; rates are decimals. Dates are ISO; periods are half-open `[start, end)`.

**Conventions assumed (each tied to a decision in `docs/V065_TIME_ARCHITECTURE_PROPOSAL.md` §13).** Unless a case says otherwise: accrual periods are `[S, E)` — from and including the start date to but excluding the end date, payable on E; a balance funded on D accrues for D, a balance repaid on D does not (TD34, architecture §3.5); day counts are named exactly (30E/360 ISDA, ACT/360, ACT/365F; TD13) and chosen so that hand arithmetic is exact; interest accrues on the balance actually outstanding (TD14); on a payment date the phase order of architecture §7.2 applies (obligations, then funding sources, then payments with interest before principal — decision Q6 — then default checks; TD18); a payment default is the first date an obligation remains unpaid, with no grace (TD19, a model proxy). Every convention not stated by the (synthetic) contract is assumed to have been **explicitly accepted** by the analyst for the case. A case that depends on an unresolved convention says so under "Depends on". Each case also names the tranche whose block turns it into an executable test.

Every case has: assumptions, event sequence, expected values, formulas, validation criteria and **tests that must fail**. A test that must fail is an alternative (wrong) computation that the reference expected value must *reject*; it guards against a plausible but wrong implementation.

---

## T1 — Twelve-month loan, monthly interest, quarterly amortization (tranche II, T4a; day counts in T0)

**Depends on:** TD13, TD14, TD34. **Assumptions.** Term loan 120 funded **2026-12-31**, matures **2027-12-31**. Reference 4 % flat, floor 0, spread 5 % → 9 %. Day count **30E/360 (ISDA)**. Interest periods `[last day of previous month, last day of month)`, payable on each month-end (anchor = month end, EOM rule). Principal instalments of 6 on 2027-03-31, 06-30 and 09-30; remaining principal at maturity. No default.

**Day counts.** Under 30E/360 (ISDA) every period between consecutive month-ends is 30 days (31 → 30; end of February → 30 because it is not the termination date; the final period to the 2027-12-31 termination date has D2 = 31 → 30). So each period's interest is `balance × 0.09 × 30/360 = balance × 0.0075`. A repayment on 31 March does not accrue for 31 March: the period `[28 Feb, 31 Mar)` accrues on 120 and `[31 Mar, 30 Apr)` on 114.

| Payment date | Balance accruing | Interest | Principal paid | Balance after |
|---|---|---|---|---|
| 2027-01-31 | 120 | 0.9000 | 0 | 120 |
| 2027-02-28 | 120 | 0.9000 | 0 | 120 |
| 2027-03-31 | 120 | 0.9000 | 6 | 114 |
| 2027-04-30 | 114 | 0.8550 | 0 | 114 |
| 2027-05-31 | 114 | 0.8550 | 0 | 114 |
| 2027-06-30 | 114 | 0.8550 | 6 | 108 |
| 2027-07-31 | 108 | 0.8100 | 0 | 108 |
| 2027-08-31 | 108 | 0.8100 | 0 | 108 |
| 2027-09-30 | 108 | 0.8100 | 6 | 102 |
| 2027-10-31 | 102 | 0.7650 | 0 | 102 |
| 2027-11-30 | 102 | 0.7650 | 0 | 102 |
| 2027-12-31 | 102 | 0.7650 | 102 | 0 |

Totals: **interest 9.99**, principal 120, cash paid 129.99.

**Reconciliation to the annual engine.** Legacy charges interest on the opening balance: `120 × 0.09 = 10.80`. The difference 0.81 = `0.09 × (6×9 + 6×6 + 6×3)/12` is the interest saved by intra-year amortisation — a *legitimate* difference.

**Validation.** Σ principal = 120; final balance 0; interest 9.99 ± 1e-12; every owned day accrued exactly once (365 days 2026-12-31…2027-12-30).

**Must fail.** (a) Opening-year-balance accrual (10.80). (b) 30/360 Bond Basis or ACT/360 silently substituted for 30E/360 (the February period would then not be 30 days). (c) Accruing 31 March on 120 *and* on 114 (double-counted day) or on neither (missing day).

---

## T2 — Floating-rate loan with reset dates and a rate floor (tranche II, T4a)

**Depends on:** TD12, TD13, TD34. **Assumptions.** Principal 100 constant; spread 5.5 %; floor 3.5 % on the reference rate; quarterly interest periods `[2027-01-01, 04-01)`, `[04-01, 07-01)`, `[07-01, 10-01)`, `[10-01, 2028-01-01)`, payable on each period end; rate set **in advance** with observation on the period start date (lookback 0): observed 4.0 %, 4.5 %, 3.0 %, 5.0 %.

| Period | Observed ref | Floored | All-in | 30E/360 (90 days) | ACT/360 days | ACT/360 interest |
|---|---|---|---|---|---|---|
| Q1 | 4.0 % | 4.0 % | 9.5 % | 2.3750 | 90 | 2.375000 |
| Q2 | 4.5 % | 4.5 % | 10.0 % | 2.5000 | 91 | 2.527778 |
| Q3 | 3.0 % | **3.5 %** | 9.0 % | 2.2500 | 92 | 2.300000 |
| Q4 | 5.0 % | 5.0 % | 10.5 % | 2.6250 | 92 | 2.683333 |

**Totals:** 30E/360 **9.75**; ACT/360 **9.886111** (+1.40 %).

**In-arrears variant (causality check).** If the contract fixes the rate at the period end (observation = E), the obligation is computed at P4 on E; any read of that period's rate before E must return `not_yet_observed`. With the same observed values assigned to the period ends the totals are unchanged here; the test is that no earlier event (e.g. a draw on 2027-02-15) can read the Q1 rate.

**Validation.** Floor applied to the reference rate; the rate is fixed for the whole period at observation; day-count variant named.

**Must fail.** (a) Ignoring the floor: total 9.625. (b) Using the reference value on the payment date instead of the observation date. (c) Floor applied to the all-in rate (here equivalent to no floor): 9.625. (d) An in-arrears implementation that exposes the period rate before its observation date.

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

## T5 — Stub-period acquisition closing (tranche I, T0/T2; interest part tranche II, T4a)

**Depends on:** TD4, TD13, TD33, TD34, TD38. **Assumptions.** Fiscal year = calendar year. Closing **2027-03-18**. Annual 2027 EBITDA anchor 60.0 (full fiscal year). Term loan 100 at 9 %, ACT/360, funded at closing, interest payable on each month-end.

**T5a — uniform day-weighted allocation.** Owned days `[2027-03-18, 2028-01-01)` = 14 (March 18–31) + 275 = **289** of 365. Owned EBITDA `60 × 289/365 = 47.506849`; March `60 × 14/365 = 2.301370`; other months by day count; they re-sum to 47.506849.

**T5b — analyst seasonality.** Monthly weights (Jan…Dec) 0.05, 0.05, 0.06, 0.07, 0.08, 0.08, 0.09, 0.09, 0.09, 0.10, 0.11, 0.13 (Σ = 1). March is partially owned: `o_3 = 14/31`. Owned share = `0.06 × 14/31 + (0.07 + … + 0.13) = 0.027097 + 0.84 = 0.867097`; owned EBITDA `60 × 0.867097 = 52.025806`.

**T5c — stub-year NOL (F1 unchanged).** Opening NOL 20 (one vintage), utilisation cap 50 %, tax rate 25 %, stub fiscal-year taxable income 10 (after the supplied financing deductions). Limit `0.5 × 10 = 5`; NOL used **5**; taxable after NOL 5; tax **1.25**, paid 2027-12-31; NOL remaining **15**. The 2027 stub counts as one fiscal year for vintage expiry (TD38).

**Debt stub.** Under `[S, E)` (TD34) the first interest period is `[03-18, 03-31)` = **13 days**: `100 × 0.09 × 13/360 = 0.325`, paid 2027-03-31. The next period `[03-31, 04-30)` = 30 days: 0.75. (31 March accrues in the second period.) If the contract instead states "accrual through and including the payment date", the first period is 14 days (0.35) and every later period shifts consistently — accepted only as a contract term or whole-run convention.

**Validation.** Annual anchors stay the full-year 2027 values; Σ allocated owned flows equal the owned share to 1e-9; every owned day accrued once.

**Must fail.** (a) 9/12 or 10/12 of the annual EBITDA (45.0 or 50.0). (b) The full anchor 60 for the stub year. (c) T5b computed with the day fraction (47.506849) or with **both** owned weights and the day fraction (`60 × 0.867097 × 289/365 = 41.193036`). (d) T5c with the cap prorated again by 289/365: NOL used 3.958904, tax 1.510274, NOL remaining 16.041096 — double reduction. (e) A first interest period that counts 31 March both in the stub and in April, or in neither.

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

## T7 — Maturity before the fiscal year-end (tranche II, T4b)

**Depends on:** TD26, TD36. **Assumptions.** Fiscal year = calendar year. Facility A: 80 matures **2027-09-30**; no other debt; live cash after the September interest payment 30.0; minimum cash 5.0; market `max_leverage 4.0x`, `min_interest_coverage 2.0`, refinancing at 9 %; reporting lag 45 days (contract term), so the last **released** LTM EBITDA on 2027-09-30 is the LTM to 2027-06-30 (released 2027-08-14): **22.0**. `refinancing_first` funding order.

**T7a — market open.** Capacity `min(4.0 × 22, 22 / 2.0 / 0.09) = min(88, 122.2) = 88 ≥ 80`. Refinance on 2027-09-30 (P5); cash unchanged at 30.0.

**T7b — market closed.** Cash above minimum 25.0 < 80: shortfall **55.0**; **maturity default 2027-09-30** (P8), not 2027-12-31.

**T7c — missing history.** Closing 2027-04-01, no pre-closing history, no contract pre-history rule, no accepted fallback: on 2027-09-30 no LTM is released (two post-closing quarters, only one of them released). Refinancing capacity is **refused** with reason `insufficient_history` (in an accepted partial illustration the path is counted as `refinancing_undetermined`). With an explicitly accepted, labelled analyst fallback "LTM to 2027-06-30 = 21.0" (e.g. from pre-closing management accounts supplied at quarterly granularity), capacity = 84 ≥ 80 and the run is labelled `analyst_history_fallback`.

**Annual-engine contrast.** Legacy tests the maturity on the year-end state with full-year EBITDA (legacy semantics, allowed only in the annual-equivalent configuration).

**Must fail.** (a) Full-year 2027 EBITDA (look-ahead). (b) Maturity tested at 2027-12-31. (c) Using the Sep-30 LTM (not yet released). (d) T7c treated as capacity 0, as refinanced, or as "no default" without a recorded reason.

---

## T8 — Midyear default with accrued unpaid interest and facility-specific recovery (tranche III, T5)

**Depends on:** TD19, TD20, TD21, TD22, TD37, TD40. **Assumptions.** First lien 100 at 9 % (lender share **40 %**, priority 1); second lien 50 at 11 % (lender share 0, priority 2); 30E/360 monthly interest periods ending on month-ends. The borrower cannot pay the interest due **2027-07-31**; earlier payments were made; it defaults that day (no grace; a model proxy). Under `[S, E)` the July period `[06-30, 07-31)` is 30 days and 31 July itself accrues in the next period, so nothing beyond the due amount has accrued at the default date. Recovery: last released LTM EBITDA at default **18.0**, multiple 6.0, restructuring cost 5 %, cash above minimum 0, priority claims 2.0. Analysis (closing) date 2027-01-01.

**Claims (TD20 — labelled model assumption: principal + accrued unpaid interest and fees through the default date; no PIK here).** First lien `100 + 0.75 = 100.75`; second lien `50 + 0.458333 = 50.458333`. Both claims are measured on the same default date (TD40).

**Value.** `18 × 6 × 0.95 = 102.6`; less priority claims 2.0 → **100.6** distributable, capped at total claims (151.208333; not binding).

**Waterfall.** First lien **100.6** (rate 0.998511); second lien **0**.

**Lender (40 % of first lien).** EAD **40.30**; recovery **40.24**; claim loss **0.06**; principal loss **0** — loss-positive on claim loss with zero principal loss. Borrower default, lender EAD and lender loss-positive flags are all true and distinct.

**T8c — missing history.** If the default occurred before any LTM is released and no history, contract rule or accepted fallback exists, recovery valuation is **refused** (`insufficient_history`); the default still counts in PD, the loss is `undetermined` and counted, never 0 and never full recovery.

**T8d — dated recovery and discounting.** Recovery delay 12 months → receipt **2028-07-31**. Discount year fraction ACT/365F (independent of the 30E/360 loan day count): default→receipt 366 days (includes 2028-02-29) → **1.002740**; analysis→receipt 577 days → **1.580822**. At the fixed F6 rate 10 %: lender recovery PV at default date `40.24 / 1.10^1.002740 = 36.572267`; at the analysis date `40.24 / 1.10^1.580822 = 34.611746`. If the horizon ended 2027-12-31, the default (inside the horizon) is counted and the 2028 receipt is retained and dated.

**Must fail.** (a) Claim = principal only (lender claim loss 0, no loss-positive event). (b) Valuation on future (Dec-2027) EBITDA. (c) Pro rata allocation across liens. (d) Discounting with the loan's 30E/360 fraction or 365 days ignoring the leap day. (e) Dropping post-horizon receipts or excluding the default.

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

## T11 — Tax losses across subannual periods with annual reconciliation (tranche I, T2)

**Depends on:** TD16, TD17. **Assumptions.** Tax rate 25 %; opening NOL 20; cap 50 % of positive annual taxable income; quarterly taxable income (after supplied financing deductions): −10, +5, +15, +20 (annual **+30**). Payment: single amount at fiscal year-end (TD16).

**Annual determination (F1 unchanged).** NOL used `min(20, 0.5 × 30) = 15`; tax **3.75**, paid 2027-12-31; NOL closing **5**. The Q1 loss nets within the fiscal year before the cap applies.

**Rejected: cap per quarter.** Q2 uses 2.5 (tax 0.625), Q3 7.5 (1.875), Q4 10 (2.50): tax **5.00**, NOL closing **10** — not F1.

**T11b — why instalments are deferred (not in tranche I).** With falling income (opening NOL 0; quarterly taxable income +20, +10, −15, −5; annual +10), year-to-date tax is 5.0, 7.5, 3.75, 2.5, so YTD-true-up instalments would be 5.0, 2.5, **−3.75, −1.25**. Without refunds the borrower pays **7.5** against an annual liability of **2.5** — an overpayment of 5.0 that needs a separate credit or receivable policy. A rising-income example cannot prove reconciliation. Instalments therefore need their own approval and policy.

**Financing dependence.** The taxable income above is *after* financing deductions. Different structures (or different debt timing) change the deductions and therefore the tax; tests in T2 supply the deductions as fixed inputs, and taxes are never cached across structures.

**Validation.** Annual tax 3.75, NOL closing 5; no negative tax payment.

**Must fail.** (a) Per-quarter cap (5.00). (b) Any instalment scheme in tranche I. (c) Reusing a cached tax amount when the financing deductions change.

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

## T13 — Test, notice and cure dates differ (timing fixture only; tranche II scheduler)

**Depends on:** TD7, TD19, TD23. This is a **timing fixture**: it checks dates, availability and the no-look-ahead read, not covenant logic (V0.7). Periods are in calendar days and stated by the contract as such; business-day periods would be refused (TD23). **Assumptions (dates are calendar days).** Maintenance covenant: maximum debt / TTM EBITDA 4.25x, tested on delivery of the compliance certificate, due **45 days** after each quarter end. Cure period 30 days from the notice; notice due within **6 days** of breach identification. Measurement **2027-06-30**: debt 400, TTM EBITDA 90 → leverage **4.444 > 4.25**.

| Step | Date |
|---|---|
| Measurement date | 2027-06-30 |
| Information availability date | 2027-08-14 (`06-30 + 45`) |
| Testing date | 2027-08-14 |
| Breach identification | 2027-08-14 |
| Notice: contractual deadline | 2027-08-20 (`+ 6`) |
| Notice: actual delivery | input; here assumed delivered 2027-08-18 (if unknown, the cure start is `undetermined`, never assumed = deadline) |
| Cure deadline (contract: 30 days from actual notice) | 2027-09-17 (`08-18 + 30`) |
| Lender rights become available (if uncured) | 2027-09-18 |
| Next interest payment | 2027-09-30, **paid in full → no payment default** |

**Validation.** All dates differ; availability ≥ measurement; testing ≥ availability; notice ≥ breach; the test reads only snapshots with `availability ≤ 2027-08-14` (so it cannot use July EBITDA, available 2027-09-14); a breach creates a *record and a right*, never a payment default; no right is exercised without an explicit policy (V0.8).

**Must fail.** (a) Cure deadline from the measurement date (2027-07-30) or from the notice deadline when an earlier actual delivery is given (2027-09-19). (b) A test on 08-14 using 2027-07-31 statements (look-ahead). (c) A payment default on 2027-08-14 or 2027-09-18. (d) Actual delivery silently set equal to the deadline.

---

## T14 — Same-day events whose order changes the financial outcome

**Depends on:** TD18. T14b is a **timing fixture** (no covenant logic). **T14a (draw vs payment).** On 2027-06-30: cash 4.0; minimum cash 2.0; interest due 3.0; scheduled principal due 5.0; undrawn revolver availability 10.0.

| Order | Result |
|---|---|
| **Draw before payments** (annual-engine convention) | Needs `3 + 5 + 2 − 4 = 6` ≤ 10 → draw 6; pay 3 + 5; closing cash 2.0; revolver 6.0; **no default** |
| **Payments before any draw** | Pay interest 3 → cash 1.0; principal 5 cannot be paid from 1.0 → **unpaid 4.0, payment default** |

**T14b (measurement vs principal payment).** Debt 100, TTM EBITDA 25, a principal payment of 10 on the same date as the covenant measurement, maximum leverage 3.75x.

| Order | Leverage | Result |
|---|---|---|
| Measure **before** the payment | `100 / 25 = 4.00` | breach |
| Measure **after** the payment | `90 / 25 = 3.60` | no breach |

**Expected behaviour.** The engine applies the phase DAG (architecture §7.2: obligations P4, funding P5, payments P6, defaults P8) — contract-specified if the agreement says so, otherwise the explicitly accepted analyst convention — records the source of the ordering, and runs the sensitivity diagnostic over **feasible** orders only (an obligation is always computed before it is funded or paid; payments always precede the default check). Both groups are reported `ordering_sensitive`. Under the default DAG, T14a gives the draw-first result (no default). If the analyst has not accepted the convention and the contract is silent, the run is refused.

**Validation.** The result of each order is reproduced exactly under an explicit `event_order` override; the diagnostic flags both groups; the default-convention result carries `analyst_convention` in `conventions_in_force`.

**Must fail.** (a) An engine whose result changes with the *input listing order* of same-date events. (b) An engine that reports no ordering sensitivity for T14a or T14b. (c) An engine that silently treats the convention as contract-specified. (d) A sensitivity diagnostic that "permutes" into an infeasible order (e.g. a default check before payments).

---

## Cross-case validation requirements

1. **Annual-equivalent configuration (validation only).** One 12-month period per fiscal year, closing at fiscal-year start, opening-balance accrual, year-end payments, the **legacy phase map**, annual taxes with legacy deductions, PIK at year-end, refinancing on same-year full-year EBITDA and recovery on default-year EBITDA (legacy semantics) must reproduce the legacy engine to 1e-9 — staged: T4a term-loan-only structures; T4b full debt mechanics; T5/T6 outcomes, recovery and risk. It must never mix released LTM with future full-year EBITDA.
2. **Reconciliation** each ledger period: cash roll-forward (opening + operating flow − taxes − capex − interest − fees − principal ± draws/repayments ± sweeps ± funding − unfunded = closing); debt, accrued-interest and accrued-PIK roll-forwards; allocated flows re-sum to annual assumptions (1e-9). Taxes reconcile across resolutions only when financing deductions are identical.
3. **Day coverage:** each owned day accrued exactly once (T0 invariant).
4. **Look-ahead:** a mutation reading current statements instead of released snapshots must fail T7, T8 and T13; perturbing future realised months (annual totals fixed) must not change earlier decisions.
5. **Determinism:** identical results for 1, 2, 4 workers within one supported environment; audit on/off identical financial numbers.
6. **Adequacy:** T1 on a quarterly grid is refused (monthly payment clock finer than the grid), or runs only as an explicitly accepted partial illustration.
7. **Caching:** a cached tax or NOL value reused across structures with different financing deductions must be detected (T11 must-fail c).

## Index: cases by tranche

| Tranche | Block | Cases |
|---|---|---|
| I | T0 | T1 and T2 day counts, T5 day ownership and stub periods |
| I | T2 | T4, T5a–c, T9, T11 |
| II | T3 | T9 (with shocks), T12 (paths) |
| II | T4a | T1, T2, T3, T5 (interest), T14 |
| II | T4b | T6, T7, T10 (mechanics), T14a |
| II | scheduler fixtures | T13 |
| III | T5 | T3 (dated outcome), T8, T10 |
| III | T6 | T12 |
