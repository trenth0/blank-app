# Model methodology (V0.2)

This is the reference for what the model calculates, in what order, and what it assumes. If the code and this document disagree, treat it as a bug.

**Status of results.** The borrower is synthetic. All three scenarios are deterministic "what if" cases chosen by hand. A scenario that ends in a default proxy has **not** been assigned a probability. The outputs are not credit ratings, are not calibrated to historical default data, and are not validated for investment decisions.

**Units.** All currency is in USD millions. All rates and percentages are decimals (`0.045` = 4.5%). The model runs in annual periods, years 1 to `years`. "Year 0" is the opening position.

---

## 1. Inputs (`assumptions.json`)

Every input is checked by `credit_engine/validation.py`. Missing inputs, unknown (for example misspelled) inputs, non-numbers, infinities and the out-of-range values below all stop the run with a list of every problem.

| Input | Meaning | Valid range |
|---|---|---|
| `borrower` | Label only (optional) | text |
| `opening_revenue` | Revenue in year 0 | > 0 |
| `opening_debt` | Term loan principal at year 0 | ≥ 0 |
| `opening_cash` | Cash at year 0 | ≥ 0 |
| `minimum_cash` | Cash the borrower aims to hold (operating policy) | ≥ 0 |
| `revolver_limit` | Revolving credit commitment; revolver starts undrawn | ≥ 0 |
| `spread` | Margin over SOFR, the same for the term loan and the revolver | 0 to < 1 |
| `capex_pct` | Capex as % of revenue | 0 to 1 |
| `da_pct` | Tax-deductible D&A as % of revenue | 0 to 1 |
| `working_capital_pct_incremental_revenue` | Working capital investment per $1 of revenue growth (negative = business releases cash as it grows) | −1 to 1 |
| `cash_tax_rate` | Tax rate on positive taxable income | 0 to 1 |
| `cash_sweep_pct` | Share of cash above minimum used to repay debt each year | 0 to 1 |
| `recovery_ev_haircut` | Deduction from enterprise value at default (distress and sale costs) | 0 to 1 |
| `years` | Forecast length; also the debt maturity year (see §4) | whole number 1–50 |
| `scenarios.<name>` | Name used for the output file | letters, digits, `_`, `-` |
| `growth` | Annual revenue growth, the same every year | > −1 |
| `margin` | EBITDA margin, the same every year (negative allowed) | ≤ 1 |
| `sofr` | Base rate, the same every year (negative allowed, floored at 0%) | > −1 to < 1 |
| `refinance_leverage` | Debt/EBITDA lenders will refinance at maturity | ≥ 0 |
| `recovery_multiple` | EV/EBITDA used to value the business at default | ≥ 0 |

**Warnings, not errors.** Three inputs are unusual but possible, so they print a warning and the run continues: opening cash below the minimum, negative SOFR, and a zero or negative EBITDA margin.

## 2. Annual calculation order (`credit_engine/waterfall.py`)

The steps for each year, in order:

1. **Operating path:** revenue = prior revenue × (1 + growth); EBITDA = revenue × margin; D&A = revenue × `da_pct`; capex = revenue × `capex_pct`; working capital investment = (revenue − prior revenue) × `working_capital_pct_incremental_revenue`.
2. **Interest** = opening debt (term loan + revolver) × (max(SOFR, 0%) + spread).
3. **Cash taxes** = max(0, EBITDA − D&A − interest) × tax rate.
4. **CFADS** (cash flow available for debt service) = EBITDA − taxes − capex − working capital investment.
5. **Free cash flow** = CFADS − interest. There is no scheduled amortisation; the term loan is a bullet.
6. **Cash before financing** = opening cash + free cash flow.
7. **Revolver draw** (at year-end) = min(amount needed to bring cash back to `minimum_cash`, undrawn revolver).
8. **Funding gap** = the amount by which cash is still below zero after the draw → **payment default** (§3).
9. **Minimum cash shortfall** = minimum cash − ending cash, when ending cash is between zero and the minimum → **liquidity warning** (§3).
10. **Cash sweep**, only when cash is at or above the minimum and there is no default: repayment = min(debt, `cash_sweep_pct` × (cash − minimum)). It repays the revolver first, then the term loan.
11. **Maturity test**, in the maturity year only: refinancing capacity = max(0, EBITDA) × `refinance_leverage`; refinancing gap = max(0, debt − capacity − cash above minimum) → **maturity default** (§3).
12. **Recovery** (§5), only if a default proxy occurred. The path then stops.

### Timing conventions

- Interest is charged on **opening** balances. Year-end revolver draws and repayments therefore don't affect that year's interest. This avoids a circular calculation (interest → cash → draw → interest).
- Draws, repayments and the maturity test all happen at **year-end**.
- The model has no intra-year view. A borrower that is short of cash mid-year but recovers by year-end isn't detected.

### Reconciliation (checked on every run)

`credit_engine/reconciliation.py` checks every year. `python model.py` refuses to write outputs if any check fails.

```
ending cash = opening cash + free cash flow + revolver draw − debt repayment + funding gap
ending debt = opening debt + revolver draw − debt repayment
debt        = term debt + revolver
opening balances = prior year's ending balances
no negative balances; revolver ≤ limit; recovery between 0% and 100%
```

The funding gap enters the cash equation because it is the portion of the year's obligations that went **unpaid**. Ending cash is floored at zero, and the shortfall is reported separately rather than hidden.

## 3. Borrower status and default definitions

Each year gets exactly one `status`:

| Status | Rule | Ends the path? | Meaning |
|---|---|---|---|
| `performing` | None of the triggers below | No | |
| `liquidity_warning` | 0 ≤ ending cash < `minimum_cash` after using all available revolver | No | Breach of the borrower's own cash policy. Obligations were still met. **Not a default.** |
| `payment_default` | Funding gap > 0: cash plus all available revolver could not cover the year's cash needs | **Yes** | Modeled missed payment. Takes precedence if it occurs in the maturity year. |
| `maturity_default` | Maturity year, no payment default, and refinancing gap > 0 | **Yes** | Debt due cannot be repaid from excess cash or refinanced at `refinance_leverage` × EBITDA. |

`default_proxy` is true for the two default statuses, and `default_type` names which one. These are **rule-based proxies**:
- They are not legal events of default; there are no covenants, cross-defaults or cure periods.
- They are not probabilities.

A tolerance of $0.000000001m is used so floating-point rounding can't trigger a default.

**Attributing a funding gap.** When the borrower can't pay everything, the model assumes **interest is the obligation missed first**: unpaid interest = min(interest, funding gap). Any remainder is treated as unfunded operating spending, such as capex the business couldn't pay for. Unpaid interest becomes part of the lender's claim.

## 4. Debt structure and maturity

- One term loan (a bullet, with no scheduled amortisation) and one revolver. Both use the same spread and the same SOFR floor (0%).
- The revolver starts undrawn and is drawn only to restore minimum cash.
- **Maturity = the last forecast year** for both facilities. `FinancingTerms.maturity_year` already exists in code but isn't yet a separate input (see open decision D5).
- If the maturity test passes, the model assumes the debt is refinanced. Nothing after maturity is modeled.

## 5. Recovery at default (`credit_engine/recovery.py`)

```
enterprise value (EV)  = max(0, EBITDA in default year) × recovery_multiple × (1 − recovery_ev_haircut)
value for lenders      = EV + max(0, cash − minimum_cash)
exposure at default    = debt principal (term + revolver) + unpaid interest
recovery value         = min(exposure, value for lenders)
recovery rate          = recovery value ÷ exposure      (0% to 100%)
LGD                    = 1 − recovery rate
lender loss            = exposure − recovery value
```

- Term loan and revolver rank **equally** and recover the same percentage. No other creditors (trade, tax, lease, administrative claims) are modeled.
- Negative EBITDA gives zero EV. It **never** reduces the value of cash. v0.1 netted negative EV against cash; that was a bug.
- Recovery is a nominal amount at the default date: no workout period, discounting or legal costs beyond the haircut.
- With zero exposure (no debt), recovery fields are blank.

## 6. Outputs

`outputs/<scenario>.csv` has one row per year with every intermediate figure: opening balances, interest, taxable income, taxes, CFADS, free cash flow, draws, revolver and term repayments, balances, leverage, interest coverage, available liquidity, status, gaps, exposure, enterprise value, recovery, LGD and lender loss.

`outputs/summary.json` has the headline results per scenario, the model version and the "not calibrated" note.

- Leverage is blank when EBITDA ≤ 0.
- Interest coverage is blank when interest is 0, and negative when EBITDA is negative.
- Running again overwrites files with the same names. A renamed scenario leaves its old file behind.

## 7. Limitations and open methodology decisions

These are known simplifications. Each has more than one defensible answer, so **none was changed in V0.2**; they are listed here for a decision. The full review log is in [MODEL_REVIEW_V0.2.md](MODEL_REVIEW_V0.2.md).

| # | Topic | Current V0.2 treatment | Alternatives | Effect of current choice |
|---|---|---|---|---|
| D1 | Cash sweep base | % of the **cash balance** above minimum, every year. Retained cash is swept again the following year. | (a) % of that year's **excess cash flow**, as in a typical credit agreement ECF sweep; (b) step-downs by leverage | Repays debt faster than a typical ECF sweep |
| D2 | Revolver repayment | The sweep repays the revolver first, at the same sweep % | 100% of excess cash to the revolver before any term loan sweep | Revolver stays drawn longer |
| D3 | Interest timing | Opening balances; annual periods | Average balance (circular, solved iteratively); quarterly or monthly periods | Ignores interest on draws within the year |
| D4 | Taxes | No loss carryforwards (NOLs); interest fully deductible; tax D&A = `da_pct` × revenue | NOL carryforward; interest deductibility cap (e.g. US §163(j)); separate tax D&A | Overstates taxes after loss years; understates them where interest caps bind |
| D5 | Maturity | Equals the forecast horizon; same for both facilities | Separate maturity input per facility, with a rule for years after a successful refinancing (refinance on same terms, or end the path) | Maturity can't be tested independently of the horizon |
| D6 | Refinancing test | Maturity-year EBITDA × leverage multiple, plus cash above minimum; any gap is a default | Forward EBITDA; interest-coverage-based capacity at prevailing rates; partial refinancing plus equity cure; market-access stress | Binary; ignores the rate level at refinancing |
| D7 | Recovery valuation | Default-year (trough) EBITDA × multiple, minus haircut; cash above minimum only; equal ranking | Normalised EBITDA; liquidation or asset-based value; all cash available; priority waterfall (super-senior revolver, admin claims); discounting of recovery timing | Simple and transparent, but sensitive to the multiple |
| D8 | Funding gap attribution | Interest is unpaid first | Management cuts capex or working capital first; equity injection; payment default only if interest itself can't be paid | May call a default where a real borrower would cut capex |
| D9 | Path termination | First default ends the path | Continue after default (restructuring, interventions: Engine 3) | No post-default dynamics |
| D10 | SOFR floor | 0% (not an input yet) | Contractual floor input (often 0.5–1.0%) | Understates interest when SOFR is low |
| D11 | Revolver availability | Always available up to the limit | Borrowing-base limits, springing covenant, conditions precedent that block draws in distress | Overstates liquidity in distress |
| D12 | Assumption paths | Flat growth, margin and SOFR every year | Year-by-year paths (planned for V0.3) | Can't represent recovery or deterioration curves |
| D13 | Working capital | % of revenue change; falling revenue releases cash | Asymmetric treatment (releases slower in distress); days-based working capital | May overstate cash in a downturn |

Not modeled at all yet: fees, OID, scheduled amortisation, PIK, covenants, equity cures, multiple tranches or seniority, currency, hedging, and actual borrower data.
