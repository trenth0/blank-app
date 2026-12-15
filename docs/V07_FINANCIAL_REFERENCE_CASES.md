# V0.7 financial reference cases (covenant architecture)

Status: **proposal for owner review. Nothing here is implemented or approved.** Revision 1 (review CV-R01 to CV-R04): headroom redefined, domain rules and guard fixtures G1–G18 added, C1, C5, C6, C9, C10, C11, C13 and C14 clarified. Companion documents: `docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md` (design, owner decisions CD1–CD22) and `docs/V07_IMPLEMENTATION_PROPOSAL.md` (tranches). The earlier timing fixtures T13 and T14 (`docs/V065_FINANCIAL_REFERENCE_CASES.md`) are the starting points; they test dates and ordering only, and these cases add covenant logic on top.

All data is synthetic. Amounts are USD millions. Every number below was calculated by hand and then re-checked by an independent stdlib-only script (`tests/test_v07_reference_cases.py`) that imports **no engine code**: it guards the arithmetic of this document, not any implementation. **Arithmetic checks are not implementation tests**: each case and fixture must also be reproduced by implementation tests in the tranche that makes it computable.

**Precision.** Displayed values are rounded for reading (ratios to 6 decimals, percentages to 2 or 4). Expected values are the exact rational results; implementations compare to 1e-12 against them. Display rounding is never a contractual rounding (CD3; see G6).

## Conventions used by all cases

- **Calendar days only** (TD23). Weekends and holidays are ignored; a contract that states business days is refused. (2027-08-14 happens to be a Saturday; the model does not care.)
- **Reporting.** Quarterly measurement at quarter end, end-of-day state after all same-date events (the accepted P9 snapshot convention). Compliance information is available **45 days** after the measurement date (`availability = measurement + 45`), released at P0 of that date. A test can read only snapshots whose availability date is on or before the test date.
- **Test date** = availability date ("tested on delivery of the compliance certificate", as in T13) unless a case says otherwise.
- **Gross leverage** = total funded debt / trailing-twelve-month (TTM) EBITDA, where funded debt = outstanding principal of all funded facilities including capitalised PIK, excluding undrawn commitments, letters of credit and accrued interest. **TTM EBITDA** = sum of the last four quarterly EBITDA figures, unadjusted (the synthetic model has no add-backs). **Interest coverage** = TTM EBITDA / TTM cash interest paid. **Liquidity** = unrestricted cash + undrawn revolver commitment that is available to draw. Contracts differ; these are the definitions of the synthetic reference contract only, stated per case in a `definition profile` (architecture §3.2).
- **Operators.** Maximum tests pass at equality (`<=`); minimum tests pass at equality (`>=`).
- **Headroom** (architecture §3.5, revised). Absolute headroom = `threshold − metric` for a maximum test and `metric − threshold` for a minimum test; relative headroom = absolute / threshold (threshold > 0 only). The metric is never a divisor. For leverage with positive debt and EBITDA, relative headroom equals the EBITDA cushion `1 − minimum EBITDA / actual EBITDA` exactly (C1). Headroom 0 passes inclusive operators and fails strict ones.
- **Breach never means payment default.** Payment and maturity defaults are the existing cash-based events (TD19); no case below creates one from a covenant.
- Unresolved owner decisions are named `CD#`. A case that depends on one says so; its expected value is the **recommended treatment**, and the alternative is given.

Reference contract `ALPHA` (reused): term loan 100.0 funded, scheduled amortisation 1.0 per quarter; revolver commitment 25.0 (C1–C2, C5–C9), drawn 10.0 unless stated; cash margin 6.00% over a fixed 4.00% reference rate (10.00% all-in), ACT/360, quarterly interest on 03-31/06-30/09-30/12-31.

---

## C1 — Compliant leverage test

**Covenant.** Maximum gross leverage 4.50x, quarterly. **Measurement date** 2027-06-30. Debt: term loan 100.0 + revolver drawn 10.0 = **110.0**. Quarterly EBITDA: Q3-26 6.0, Q4-26 6.5, Q1-27 7.0, Q2-27 7.5.

| Step | Value |
|---|---|
| TTM EBITDA | 6.0 + 6.5 + 7.0 + 7.5 = **27.0** |
| Leverage | 110.0 / 27.0 = **4.074074x** |
| Result | 4.074074 <= 4.50 → **pass** |
| Headroom | 1 − 4.074074/4.50 = **9.4650%** |
| Minimum EBITDA to pass | 110.0 / 4.50 = 24.4444; cushion 1 − 24.4444/27.0 = **9.4650%** (identical, as predicted) |
| Availability / test date | 2027-06-30 + 45 = **2027-08-14** |

**Expected states.** 2027-06-30 – 08-13: test lifecycle `AWAITING_REPORT` (information not yet due; neither compliance nor breach, and **not** unknown; revised from `NOT_TESTABLE`). 2027-08-14: test `PASS`, status `COMPLIANT`; the test record binds the 06-30 snapshot, profile and threshold 4.50x. No breach, notice, cure or right. Cash flows: none.
**Must fail.** (a) A test that outputs `COMPLIANT` before 08-14. (b) A headroom of 5.56% (computed against the debt instead of the threshold).

## C2 — Failed leverage test without payment default

Same covenant and dates as C1. EBITDA Q3-26 6.0, Q4-26 6.0, Q1-27 5.5, Q2-27 5.0. Grace 0 days, cure 0 days, no equity cure right (so the case isolates the test and the default separation). The agreement makes an unremedied failure an event of default.

| Step | Value |
|---|---|
| TTM EBITDA | 6.0 + 6.0 + 5.5 + 5.0 = **22.5** |
| Leverage | 110.0 / 22.5 = **4.888889x** > 4.50 → **failed** |
| Headroom | 1 − 4.888889/4.50 = **−8.6420%** |
| Minimum EBITDA | 24.4444 → shortfall **1.9444** |
| Maximum debt at 22.5 EBITDA | 4.50 × 22.5 = 101.25 → paydown needed **8.75** |

**Dates and states.** 2027-08-14: `FAILED_TEST` → (no grace, no cure) `UNRESOLVED_BREACH` → `CONTRACTUAL_EVENT_OF_DEFAULT` on the same date → `RIGHTS_AVAILABLE` on the same date. Conditional rights: acceleration / draw-stop rights **available, not exercised**.
**Economic result.** Cash at 2027-06-30 12.0; Q3 operating cash flow 2.5; interest 3.0 and principal 1.0 on 09-30 (stylised round figures; see the C13 ledger) are paid from cash: **no payment default on 09-30, none on 08-14.** Debt balances are unchanged by the breach. Joint classification: covenant EoD without payment default.
**Must fail.** A payment default or acceleration dated 2027-08-14; a test that uses 110 / 27.0 (the previous year's data).

## C3 — Springing covenant activation

**Covenant.** Maximum gross leverage 5.00x, **springing**: tested only if revolver drawn principal on the measurement date is **above 35.0% of revolver commitments** (strictly above; equality rule is CD7). Revolver commitment 50.0 (this case only). Measurement 2027-06-30: revolver drawn **20.0**; term loan 100.0; TTM EBITDA **25.0**.

| Step | Value |
|---|---|
| Utilisation | 20.0 / 50.0 = **40.0%** > 35.0% → **active** |
| Leverage | (100.0 + 20.0) / 25.0 = **4.80x** |
| Result | 4.80 <= 5.00 → **pass**; headroom 1 − 4.80/5.00 = **4.00%** |

**Expected states.** Before the activation is observed: `INACTIVE`. 2027-08-14 (test date): `COMPLIANT` with `activated = true`, activation observed on the released 06-30 snapshot (not on live utilisation at 08-14). Springing activation frequency counts this test.
**Must fail.** Reading the 08-14 live revolver balance instead of the released 06-30 snapshot.

## C4 — Springing covenant remaining inactive

Same covenant. Measurement 2027-06-30: revolver drawn **15.0** of 50.0; term loan 100.0; TTM EBITDA **20.0**.

| Step | Value |
|---|---|
| Utilisation | 15.0 / 50.0 = **30.0%** ≤ 35.0% → **inactive** |
| Shadow metric (diagnostic only, not a test) | (100.0 + 15.0) / 20.0 = 5.75x, which *would* exceed 5.00x |
| Result | **No test, no breach.** State `INACTIVE` (not `COMPLIANT`; no headroom is reported as compliance headroom) |

**C4b (equality).** Revolver drawn **17.5** (exactly 35.0%). Rule "above 35%" → inactive; rule "at or above 35%" → active and then the test applies: leverage (100.0 + 17.5) / 20.0 = 5.875x > 5.00 → `FAILED_TEST`. The contract must state which; a missing statement is **refused** (CD7), never defaulted.
**Must fail.** Reporting a breach for the inactive covenant; reporting `COMPLIANT` for it; defaulting the equality rule silently.

## C5 — Reporting lag and unavailable information

**C5a (lag).** Quarterly leverage covenant, lag 45 days. On **2027-08-10** (an interim lender review date, not a contractual test date) the 06-30 snapshot (available 08-14) may not be read; the test is `AWAITING_REPORT` (not due, so not `NOT_TESTABLE`) and an interim review produces no determination. The 09-30 snapshot (EBITDA Q3-27 could be anything) is available **2027-09-30 + 45 = 2027-11-14**, so the 2027-08-14 test must ignore it. **Look-ahead trap:** Q3-27 EBITDA 3.0 (would yield a failure) is invisible on 08-14.

**C5b (insufficient history).** Closing 2027-03-31. First test measured 2027-06-30 needs TTM EBITDA but only 3 post-closing months exist and no history or contract-stated pre-history is supplied.

| Treatment (TD36 order) | TTM EBITDA | Leverage (debt 110.0) | State |
|---|---|---|---|
| history / contract-stated pre-history | absent | undefined | — |
| accepted analyst fallback "pro forma LTM at closing = 26.0" | 26.0 | 110.0 / 26.0 = **4.230769x** | `COMPLIANT` (labelled `analyst_fallback`) |
| nothing | undefined | undefined | **`NOT_TESTABLE`, reason `insufficient_history`** |

Undefined is never converted to pass, to fail, to 0 or to an annualised partial period. A test left `NOT_TESTABLE` on a date at which the contract requires a test is counted and reported separately (it is neither compliance nor breach).
**Must fail.** Annualising 3 months; treating undefined as compliant; reading data available after the test date.

## C6 — Cure rights becoming available

Failure as in C2 (leverage 4.888889x, minimum EBITDA 24.4444, test date **2027-08-14**), but now: grace **0** days; notice due within **6 days** of identification; cure period **30 days from actual notice**; equity cure allowed, `max_uses_total` 4, `max_consecutive` 2, **uses so far 0**, `max_amount` per use **3.0** (EBITDA deemed amount). Actual notice delivery is an input: delivered **2027-08-18**.

| Step | Date / value |
|---|---|
| Measurement | 2027-06-30 |
| Information available / test / breach identified | 2027-08-14 |
| Notice deadline (08-14 + 6) | 2027-08-20 |
| Actual notice | 2027-08-18 (an input; if unknown the cure clock is `undetermined`, CD6) |
| Cure period | starts 08-18; deadline **2027-09-17** (08-18 + 30) |
| Required cure (EBITDA) | 110.0 / 4.50 − 22.5 = **1.9444** ≤ `max_amount` 3.0 and uses 0 < 4 → **cure right available** |

**Expected records (revised).** Test `FAIL` on 08-14 opens episode 1. Notice state 08-14 – 08-17 `PENDING` (known, not unknown); 08-18 `DELIVERED(2027-08-18)`; the cure clock is `NOT_STARTED` until then and `RUNNING(last_day = 2027-09-17)` from 08-18 (days 08-19 … 09-17). Cure-right record (CD10a, observational): eligible at `B` = 08-14 (uses 0 < 4, consecutive 0 < 2, required 1.9444 ≤ 3.0); the exercise window is derived from the contractual anchor (CORE-R02): it opens on 08-18, when the notice-anchored cure clock starts running, and closes on 09-17. Eligibility (08-14) and the window are separate records. `exercised = false`; no cash flow.

**Rights (explicit triggers).** ALPHA states: *draw-stop* right triggered `on_failed_test` → eligible 08-14, `exercisable = undetermined` (lender instruction not modelled), not exercised; *acceleration* right triggered `on_eod_determination` → **not eligible** while the cure period runs; eligible only from `D_e` (C7). A right without a stated trigger would stay information-only. The cure right (borrower) and lender rights are separate records.
**Must fail.** (a) Cure deadline 2027-07-30 (from the measurement date) or 2027-09-19 (from the notice deadline although actual delivery is earlier) or silently equating actual delivery with the deadline; (b) recording an equity contribution without an election.

## C7 — Cure-period expiration

Continuation of C6 with **no exercise** (observational core).

| Date | State |
|---|---|
| 2027-09-17 | last day of the cure period: still `CURE_PERIOD` |
| **2027-09-18** | cure period expired unexercised → `UNRESOLVED_BREACH` → `CONTRACTUAL_EVENT_OF_DEFAULT` → `RIGHTS_AVAILABLE` (determination date = expiry + 1) |
| 2027-09-30 | interest 3.0 paid in full → **no payment default** |

**C7b (cure exercised by analyst schedule; mode `scheduled_cure_executed`, tranche CV6, depends on CD10b; changes cash, so it is never part of an observational run).** An explicit dated input: equity cure of **2.0** on **2027-09-10**, inside the window and within `max_amount` 3.0. EBITDA for the test is deemed 22.5 + 2.0 = 24.5; leverage 110.0 / 24.5 = **4.489796x** ≤ 4.50 → state `CURED` on 2027-09-10; uses_total becomes 1, consecutive 1. Cash: +2.0 equity cash **once** (not operating cash; reconciled per TD35). No acceleration right ever becomes available for this breach. If the exercised amount were 1.5 (< 1.9444), leverage 110.0 / 24.0 = 4.5833x fails the cure test: the cure is ineffective, the clock is not extended, and the state still expires on 09-18 (the cash was nonetheless contributed).
**Must fail.** Expiry on 09-17 or 09-19; a cure counted twice; a payment default on 09-18.

## C8 — Conditional rights remaining unexercised

Path of C7 (no cure). Rights records: *draw-stop* `eligible_since = 2027-08-14` (trigger `on_failed_test`), *acceleration* `eligible_since = 2027-09-18` (trigger `on_eod_determination`); both `exercisable = undetermined`, `exercised = false`, `exercise_policy = none`.

Economic consequences (all must hold): no balance, interest rate, accrual, payment date or maturity changes because of the right; no default interest and no acceleration; interest keeps accruing at the contract rate (the C14 base figure 2.555556 for the 06-30 → 09-30 period is unchanged); the 09-30 and 12-31 payments are made as in C13. The borrower default, EAD, LGD and expected loss of this path are **bit-identical** to the same path with covenants switched off.
**Must fail.** Any balance, rate, maturity or default change caused by the unexercised right; a right marked exercised without an explicit policy.

## C9 — Multiple covenants failing on the same date

Same measurement 2027-06-30, test 2027-08-14. Data: debt 110.0, TTM EBITDA **22.5**, TTM cash interest **11.0**, cash 12.0, revolver commitment 25.0 drawn 10.0.

| Covenant | Metric | Threshold | Result | Cure requirement |
|---|---|---|---|---|
| L1 maximum gross leverage | 4.888889x | 4.50x | **fail** (absolute −0.388889x, relative −8.64%) | EBITDA +1.9444 |
| L2 minimum interest coverage (basis `interest_cash_paid`) | 22.5 / 11.0 = 2.045455x | 2.50x | **fail** (absolute −0.454545x, relative −18.18%) | EBITDA +5.0 (2.50 × 11.0 − 22.5) |
| L3 minimum liquidity (CV5; effective limit = commitment) | 12.0 + max(0, 25.0 − 10.0) = **27.0** | 15.0 | pass (absolute 12.0, relative 80.00%) | — |
| L4 minimum EBITDA | 22.5 | 20.0 | pass (absolute 2.5, relative 12.50%) | — |

(Revised: relative headroom of minimum tests is now `(metric − threshold)/threshold`; the earlier 44.44% and 11.11% used the withdrawn formula.)

**Expected.** Two independent covenant instances in `FAILED_TEST` on the same date, each with its own clocks; evaluation and record order is by covenant id (never input order); the path's `failed_covenants_on_date = 2`; the first-breach date is 2027-08-14 for both. With `max_amount` 3.0 the L1 cure right is available (1.9444 ≤ 3.0) but the L2 cure is **not eligible by amount** (5.0 > 3.0); curing L1 does not close the L2 episode. A path-level contractual EoD exists only once some episode reaches its contractual determination date `D_e`; an unresolved episode before `D_e` is not an EoD. The distribution of "number of covenants failing" and the joint-failure table are populated.
**Must fail.** One failure masking the other; double-counting the first-breach date; an order dependent on listing.

## C10 — Negative or zero EBITDA (domain classes, CD2a/CD2b)

Debt 110.0, test 2027-08-14, maximum leverage 4.50x, minimum EBITDA 20.0, minimum coverage 2.50x with TTM cash interest paid 11.0. Classification happens **before** any division (architecture §3.3).

| TTM EBITDA | Metric | Domain class | Required result | Headroom |
|---|---|---|---|---|
| **0.0** | leverage 110.0 / 0.0 | `nonpositive_ebitda_positive_debt` | **fail** (CD2a) | not reported |
| **−3.0** | leverage 110.0 / −3.0 = −36.67x (numerically ≤ 4.50: the trap) | `nonpositive_ebitda_positive_debt` | **fail**, never pass | not reported |
| −3.0 | coverage −3.0 / 11.0 = −0.272727x | `nonpositive_numerator` (coverage) | **fail** | absolute −2.772727x; relative −110.91% (the withdrawn formula `1 − 2.50/−0.2727` would have given **+1016.67%**, a false cushion) |
| −3.0 | minimum EBITDA −3.0 vs 20.0 (level) | — | **fail** | absolute −23.0; relative −115.00% |

Alternative (contract-stated): "not meaningful, not tested" → `NOT_APPLICABLE` for the date, labelled. A silent pass is never allowed. Required EBITDA cure for leverage = 110.0 / 4.50 − (−3.0) = **27.4444** (record only; exceeds `max_amount`). Zero-interest coverage, net cash and other boundaries: G1–G7.
**Must fail.** A pass from a negative ratio; a division error; a positive cushion for negative EBITDA.

## C11 — Same-date revolver draw and covenant measurement (CD4)

Data on **2027-06-30** (T14a figures): opening cash 4.0, minimum cash 2.0, interest due 3.0, scheduled principal due 5.0, revolver commitment **20.0**, drawn 0.0 before; term loan 100.0 before. Draw needed = 3.0 + 5.0 + 2.0 − 4.0 = **6.0** (within availability 20.0; P5 before P6 is the valid phase order). TTM EBITDA 25.0.

**C11-core (observational core; non-springing leverage, maximum 4.02x).**

| Measurement basis | Supported? | Debt | Leverage | Result |
|---|---|---|---|---|
| **A. `end_of_day(M)`** (P9, after all same-date events; recommended) | yes | 95.0 + 6.0 = **101.0** | 101.0 / 25.0 = **4.04x** | **fail** |
| B. `start_of_day(M)` = `end_of_day(M − 1)` | yes, if stated | 100.0 | **4.00x** | pass |
| C. after the P5 draw, before P6 payments | **no**: a valid phase order but not a snapshot point | 106.0 | (106.0 / 25.0 = 4.24x, not produced) | **refused** if the contract requires it |

If the contract states A or B, that basis executes. If it is **silent**, the covenant is **not executed** until the analyst accepts a labelled convention (T14); after acceptance the record carries `conventions_in_force` and `ordering_sensitive`. Row C is refused rather than approximated by another basis.

**C11-springing (CV5).** Same data, springing activation if revolver drawn **> 25.0% of commitments** (utilisation over the commitment). Basis A: 6.0 / 20.0 = **30.0%** → active → 4.04x fails. Basis B: 0.0% → `INACTIVE` (shadow 4.00x, diagnostic only). Activation is validated only in CV5, never claimed by the core.
**Must fail.** A result depending on input listing order; executing a contract-silent basis without an accepted convention; offering row C as a sensitivity.

## C12 — Covenant threshold changes across dates

Maximum gross leverage with a **step-down schedule keyed by measurement date**: **4.50x** for quarters ending on or before 2027-09-30; **4.25x** for quarters ending on or after 2027-12-31. Debt 110.0, TTM EBITDA 25.0 at both quarters → leverage **4.40x**.

| Quarter | Measurement | Test date | Threshold | Result |
|---|---|---|---|---|
| Q3-27 | 2027-09-30 | 2027-11-14 | 4.50x | 4.40 <= 4.50 → **pass** (headroom 2.22%) |
| Q4-27 | 2027-12-31 | 2028-02-14 | 4.25x | 4.40 > 4.25 → **fail** (headroom −3.53%) |

**Trap.** A schedule keyed by *test date* with a step on 2027-10-01 would apply 4.25x to the Q3-27 test (test date 2027-11-14) and wrongly fail it. A threshold change is part of an immutable contract version; a later amendment (V0.8) applies only to tests whose test date is on or after its effective date and never re-opens an earlier determination, so an earlier `COMPLIANT` is never rewritten to `FAILED_TEST`.
**Must fail.** Key by test date; recomputing a past test with a later threshold.

## C13 — Identical financial outcomes when monitoring is observational only

Two runs of the C2 path, same inputs: **Run X** covenants absent; **Run Y** covenants monitored with **no consequences**. Cash and balances (leverage breach on 2027-08-14 in Y):

| Date | Operating CF | Interest | Principal | Closing cash (X and Y) |
|---|---|---|---|---|
| 2027-06-30 | — | — | — | 12.0 |
| 2027-09-30 | +2.5 | 3.0 | 1.0 | 12.0 + 2.5 − 3.0 − 1.0 = **10.5** |
| 2027-12-31 | +2.0 | 3.0 | 1.0 | 10.5 + 2.0 − 4.0 = **8.5** |

All of: ledger events, balances, cash, default flags and dates, EAD, LGD, recovery, expected loss, snapshots and the outcome fingerprint are **bit-identical** in X and Y; only the covenant record differs, and it carries the scope label `covenants_observed_not_enforced`.

**Joint timing (path P2, same covenant failure).** P2 differs from the C2 path only by a fully drawn revolver (commitment 10.0, availability 0) and Q4 operating cash flow **−8.0**. Cash at 2027-09-30 is 10.5 as above (P2 and C2 share Q3). On 2027-12-31 cash before payments = 10.5 − 8.0 = **2.5** < obligations 4.0 (interest 3.0 first, then principal 1.0): interest is paid 2.5 of 3.0, unpaid interest 0.5 and unpaid principal 1.0 → **payment default on 2027-12-31** (first unpaid obligation, TD19). The covenant EoD (2027-08-14) precedes it by **139 days** (17 + 30 + 31 + 30 + 31). Joint table row: `covenant_eod_before_payment_default`, lead 139 days. Run X and Run Y report the same payment-default date, EAD, LGD and EL for P2.
(C13 is a **stylised arithmetic ledger** with round interest of 3.0 per quarter; it fixes the expected pattern, not engine output. Observational identity is validated in CV4 on **actual dated-engine paths**, deterministic and stochastic, 1/2/4 workers. C14 isolates one term-loan interest period at the contract rate; the two are not meant to reconcile.)

**Population note.** P2's payment default on 2027-12-31 censors later tests (`CENSORED(path_ended)`); later tests of P2 are not at risk and are not unknown (architecture §8.1).
**Must fail.** Any difference between X and Y outside the covenant record; a covenant event changing a default flag or date.

## C14 — A supported mandatory consequence affecting later financing cash flows (CV9; depends on CD11 and CD22; later approval)

**Isolated fixture.** One facility (term loan 100.0, constant balance in this fixture), not the amortising ALPHA structure; the C8/C13 amortisation would be applied identically with and without the step-up. The contract text (synthetic) states **both** mechanics explicitly:

1. *Step-up:* "if a leverage test fails, the margin increases by 0.50% for interest periods commencing on or after the date of that determination";
2. *Reversal:* "the increase ceases for interest periods commencing on or after a subsequent determination of compliance."

Reversal is applied **only because clause 2 exists**. Without a reversal clause the step-up persists until another contract-defined end, and if the contract defines no end the consequence is refused (not executed). Reversal of pricing does **not** cure the breach episode: the C2 episode (no grace, no cure) remains a contractual EoD determined 08-14.

Failure determined **2027-08-14**; the Q3-27 test (measurement 2027-09-30, available 2027-11-14) shows leverage **4.40x** ≤ 4.50 (debt 110.0, TTM EBITDA 25.0) → compliance determined **2027-11-14**.

| Interest period | Starts | Determination in force at start? | Rate | Balance | Days | Interest (ACT/360) |
|---|---|---|---|---|---|---|
| 06-30 → 09-30 | 2027-06-30 | no (failure not yet determined) | 10.00% | 100.0 | 92 | 100.0 × 0.10 × 92/360 = **2.555556** (unchanged) |
| **09-30 → 12-31** | 2027-09-30 | **yes (failure determined 08-14)** | **10.50%** | 100.0 | 92 | 100.0 × 0.105 × 92/360 = **2.683333** |
| 12-31 → 03-31 | 2027-12-31 | no: compliance determined 11-14 → clause 2 | 10.00% | 100.0 | 91 | 100.0 × 0.10 × 91/360 = **2.527778** |

Extra cash interest = 2.683333 − 2.555556 = **0.127778**, paid 2027-12-31. The 08-14 test reads only the 06-30 snapshot (`F` = 09-30 > `M` = 06-30): no circularity. Mode `consequences_executed`; the observational run is the control, and differences are statements about the model under its assumptions, not claims of enforceability or real-world causation.
**Must fail.** Retroactive step-up of the 06-30 → 09-30 period; reversal without a reversal clause; treating reversal as a cure; double counting in fees and interest.

---

## Guard fixtures G1–G18 (revision 1)

Small boundary fixtures for CV-R01 to CV-R03. Synthetic; dates calendar; same conventions unless stated.

### Numerical domain (CV-R01)

| ID | Data | Domain class / rule | Expected |
|---|---|---|---|
| G1 | coverage: EBITDA 20.0, interest 0.0 (no obligation) | `no_obligation` (CD2b) | `DOMAIN_UNDEFINED` (not fail, not pass) unless the contract states an outcome; reported as unknown |
| G2 | coverage: EBITDA −3.0, interest 11.0, minimum 2.50x | `nonpositive_numerator` | fail; absolute −2.772727x, relative −110.91% (withdrawn formula would give +1016.67%) |
| G3 | net leverage: debt 10.0, cash 15.0, EBITDA 20.0, maximum 4.50x | `nonpositive_numerator`, flag `net_cash` | metric −0.25x, **pass**; absolute 4.75x, relative 105.56%; EBITDA cushion `unconstrained` |
| G4 | net leverage: net debt −5.0, EBITDA −2.0 | `nonpositive_ebitda_nonpositive_debt` | numeric 2.50x would pass; required `DOMAIN_UNDEFINED` unless contract states |
| G5 | debt 112.5, EBITDA 25.0 → exactly 4.50x vs 4.50x | equality | operator `<=` pass, `<` **fail**; absolute headroom 0 in both |
| G6 | debt 112.6 / 25.0 = 4.504x; 112.625 / 25.0 = 4.505x; maximum `<=` 4.50 | rounding (CD3) | no stated rounding: both fail. 2 dp `half_up`: 4.50 pass, 4.51 fail. 2 dp `half_even`: 4.50 pass, 4.50 pass. 2 dp `truncate`: both 4.50 pass. Rounding stated without method: refused. Neither is `knife_edge` (\|m − t\| ≥ 0.004 > 1e-9 × 4.50) |
| G7 | minimum EBITDA threshold 0.0, EBITDA 5.0; ratio threshold 0.0 | thresholds | level: pass, absolute 5.0, relative not reported; ratio with threshold ≤ 0: refused at validation |
| G8 | cash 4.0, revolver commitment 25.0, F2 effective limit 18.0, drawn 10.0 (CV5) | liquidity / utilisation | availability max(0, 18 − 10) = 8.0, liquidity 12.0; utilisation 10/25 = **40.0%** (not 10/18 = 55.6%). Drawn 20.0 with limit 18.0: availability max(0, −2) = **0**, liquidity 4.0, utilisation 80.0%. Active `borrowing_block`: availability 0 |

### Calendar and lifecycle (CV-R02)

| ID | Data | Expected |
|---|---|---|
| G9 | `M` 2027-06-30, lag 45, **fixed** test date 2027-11-20 (`M` + 143); on 11-20 the 09-30 snapshot (available 11-14) is also released | test binds the **06-30** snapshot; the newer one is ignored (the existing latest-snapshot accessor would return 09-30: mutation must fail) |
| G10 | covenant `M` 2027-06-15, grid snapshots only at month ends | `NOT_TESTABLE(missing_snapshot)`; never the 05-31 or 06-30 snapshot |
| G11 | horizon 2027-12-31; tests `M` 09-30 (`T` 11-14) and `M` 12-31 (`T` 2028-02-14) | first evaluated; second `CENSORED(after_horizon)` |
| G12 | `B` 2027-08-14, grace 10, cure 30 | serial: grace last day 08-24, cure last day 09-23, `D_e` **09-24**; concurrent (both from `B`): last day max(08-24, 09-13) = 09-13, `D_e` **09-14**; composition unstated: refused |
| G13 | `B` 08-14, grace 0 cure 0; grace 5 only | `D_e` = 08-14 (C2); grace only: last day 08-19, `D_e` **08-20** |
| G14 | C6 window (notice 08-18, last day 09-17); scheduled cure (CV6 mode) on 09-17 vs 09-18 | 09-17 inside the window (P1 before P0c of 09-18) → effective; 09-18 = `D_e` → late, ineffective, EoD 09-18 |
| G15 | `B` 08-14, notice deadline 08-20, cure 30 days after notice | 08-16 no delivery yet: `PENDING` (known); input missing: `UNKNOWN` → clock `UNDETERMINED` from 08-21; delivered 08-22: `LATE` → contract rule, silent → `UNDETERMINED`. With an accepted within-window assumption only: bounds last day 09-13 … 09-19, `D_e` 09-14 … 09-20 (6 days) |

### Population, pairing, integrity (CV-R03)

**G16 (10 paths, one covenant).** P1, P2: determined `FAIL`; P3: `FAIL` on one date and `NOT_TESTABLE` on another (still `KNOWN_EVENT`); P4–P8: all `PASS`; P9: one `NOT_TESTABLE`, rest `PASS`; P10: `DOMAIN_UNDEFINED`, rest `PASS`.

| Output | K+ | K− | U | Bounds | Conditional on known |
|---|---|---|---|---|---|
| Test failure | 3 | 5 | 2 | [30.0%, 50.0%]; **no point estimate** | 3/8 = 37.5% (labelled conditional) |
| Contractual EoD (P1 `D_e` reached; P2 clock `UNDETERMINED`; P3 path ended by payment default before `D_e` → censored, known no EoD while alive) | 1 | 6 | 3 (P2, P9, P10) | [10.0%, 40.0%] | 1/7 = 14.29% |

Joint table rows {EoD determined 1, known none 6, unknown 3} are kept separate; P3 appears under "known none" × "payment default" with the censoring count shown.

**G17 (paired).** Structure A failure bounds [30.0%, 50.0%] (G16); structure B fully known 20.0%. Paired difference A − B: bounds [10.0%, 30.0%]; point difference refused; Shapley attribution of this output refused (a coalition has `U > 0`).

**G18 (integrity).** Covenant integrity fingerprint = SHA-256 of canonical JSON of the binding identities and ordered records (each with the bound snapshot content hash). Substituting the 06-30 snapshot by the 09-30 snapshot, by another path's 06-30 snapshot, swapping the threshold or the notice input, or reordering two records must each change the fingerprint and fail verification; the **legacy economic outcome fingerprint is unchanged** by adding covenant records.

---

## Cross-case validation requirements

1. Every state, date and value above is reproduced exactly (dates to the day, ratios to 1e-12 against exact rationals) by implementation tests in the tranche that makes it computable (implementation proposal, case allocation table).
2. **Mutation tests** that must make at least one case fail: latest instead of bound snapshot (G9); current statements (C1, C5); threshold keyed by test date (C12); cure from measurement date (C6); negative-EBITDA leverage passing (C10); zero-interest coverage failing by default (G1); metric used as headroom divisor (G2); strict equality passing (G5); unknown counted as no event (G16); input-order dependence (C9, C11); retroactive consequence (C14); breach → payment default (C2, C7, C8, C13).
3. **Observational identity** (C13 pattern) on actual engine paths, deterministic and stochastic, 1/2/4 workers.
4. **Replay, parallel and tamper equivalence** (G18).
5. Decision dependence (expected values are the recommended treatments; alternatives change the case, not the architecture): core — C1–C2 and G9–G11 (CD5), C5b (CD18), C6/C7, G12–G15 (CD6, CD13), C10, G1–G7 (CD2, CD3), C11-core (CD4); deferred — C3, C4, C4b, C11-springing, G8 (CD7–CD9, CV5), C7b, G14 exercise (CD10b, CV6), G16–G17 (CD14, CD16), C14 (CD11, CD22, CV9).
