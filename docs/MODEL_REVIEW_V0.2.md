# V0.2 model review log

This is a line-by-line review of the v0.1 `model.py` and `assumptions.json`. Each finding was confirmed by running the v0.1 code, then either **fixed**, or **documented** as an open methodology decision (see METHODOLOGY.md §7).

## Fixed

| # | Area | v0.1 behaviour | Evidence (v0.1 run) | V0.2 fix |
|---|---|---|---|---|
| F1 | Cash reconciliation | In a payment-default year, ending cash was floored at 0 and the unpaid amount disappeared from the cash roll-forward | Severe, year 3: reported cash 0.000 against implied −2.410 | `funding_gap` is part of the reconciliation identity; an automatic check on every run refuses to write outputs that don't reconcile |
| F2 | Recovery with negative EBITDA | Recovery used `max(0, EV + cash)`, so a negative EV cancelled out cash available to lenders | EBITDA −5, cash above minimum 37.75, debt 50: recovery 18.5% instead of 75.5% | EV floored at zero **before** adding cash |
| F3 | Exposure at default | Interest that couldn't be paid was left out of the lender claim | Severe: 2.41 of unpaid interest left out | EAD = principal + unpaid interest. Severe recovery 19.37% → 19.20% |
| F4 | Liquidity warning vs payment default | `minimum_cash_shortfall` included the funding gap, mixing a policy breach with a missed payment | Severe, year 3: shortfall 12.41 = 10 policy + 2.41 unpaid | Measured separately; every year has an explicit `status` (performing / liquidity_warning / payment_default / maturity_default) |
| F5 | Default types | A single `default_proxy` flag didn't say whether the borrower missed a payment or failed to refinance | — | `default_type` and `default_year` added to outputs and the summary |
| F6 | Input validation | None. Impossible inputs ran silently; a missing input gave a bare KeyError; scenario names became file paths unchecked | Tax rate 150% gave 15.98 of taxes; growth −150% gave revenue of −50 | `validate_assumptions` checks types, ranges, missing and unknown inputs and scenario names, and reports all errors at once |
| F7 | Hard-coded assumption | The 5% recovery EV haircut was buried in the code | — | Moved to `assumptions.json` as `recovery_ev_haircut` |
| F8 | Floating-point checks | `if not liquidity_shortfall` relied on an exact zero | — | Explicit tolerance constant |
| F9 | Tests | Tests depended on the current folder and covered only the shipped scenarios | — | 38 tests: hand-calculated year, edge cases, validation, recovery, reconciliation, command line |

Results for **base** and **downside** are identical to v0.1 on every original output field. Only the severe scenario's default-year values changed (F3, F4).

## Reviewed and found correct (unchanged)

- Revenue, EBITDA, capex, D&A and working capital formulas; the first year grows from opening revenue.
- Interest on opening balances, with a 0% SOFR floor.
- The tax base excludes negative taxable income (no refunds).
- The revolver draw is limited to undrawn capacity, and the revolver never exceeds its limit.
- The sweep never repays more than outstanding debt; debt never goes negative; the revolver is repaid before the term loan.
- The refinancing test runs only in the maturity year and treats negative EBITDA as zero capacity.
- Recovery is capped at 100%.
- The path stops after a default.

## Documented, not changed (need a methodology decision)

D1–D13 in METHODOLOGY.md §7. The most material are:
- **D1 cash sweep base:** a balance sweep versus an excess-cash-flow sweep.
- **D6 refinancing test:** whether the interest-rate level and partial refinancing should count.
- **D7 recovery valuation:** trough versus normalised EBITDA, and creditor priority.
- **D8:** whether a borrower would cut capex before missing interest.
