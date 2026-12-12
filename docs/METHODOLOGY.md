# Model methodology (V0.3)

This is the reference for what the model calculates, in what order, and what it assumes. If the code and this document disagree, treat it as a bug.

**Status of results.** The borrower is synthetic. Each scenario is a single deterministic forecast chosen by an analyst. A scenario that ends in a default proxy has **not** been assigned a probability. Outputs are not credit ratings, are not calibrated to historical default or recovery data, and are not validated for investment decisions.

**Units.** All currency is in USD millions. All rates and percentages are decimals (`0.045` = 4.5%). Periods are annual, years 1 to `forecast_years`; "year 0" is the opening position.

---

## 1. Three independent layers

| Layer | Contents | Where in `assumptions.json` | Code |
|---|---|---|---|
| **A. Operating forecast and external economics** | Revenue, margins, capex, working capital, taxes and other cash costs; reference interest rates; refinancing market conditions; recovery valuation | `company`, `scenarios.<name>` | `PathYear`, `RefinancingMarket`, `RecoveryAssumptions` |
| **B. Negotiable financing terms** | Facilities, pricing, PIK, amortisation, maturity, fees, priorities, lender participation, cash sweep | `financing` | `FacilityTerms`, `FinancingStructure` |
| **C. Covenant and intervention policies** | Early warnings, covenants, remedies, amendments | *not implemented* | — |

The same Layer A forecast can be run through any Layer B structure without changes: use `forecast(a, scenario, financing=...)` in code, or `python model.py --financing file.json`. Inputs are never modified by a run.

**The forecast horizon is independent of loan maturities.** Maturities can fall before, at, or after `forecast_years`. Changing a maturity never changes the operating forecast.

## 2. Inputs

Every input is checked by `credit_engine/validation.py` before the model runs. Missing, misspelled, non-numeric, non-finite or out-of-range values stop the run with a list of every problem.

An input marked **"or yearly list"** accepts either one number (used for every year) or a list with exactly one value per forecast year.

### Top level and company

| Input | Meaning | Valid range |
|---|---|---|
| `schema_version` | Must be `"0.3"` | — |
| `borrower` | Label (optional) | text |
| `forecast_years` | Forecast length | whole number 1–50 |
| `company.opening_revenue` | Year-0 revenue | > 0 |
| `company.opening_cash` | Year-0 cash | ≥ 0 |
| `company.minimum_cash` | Operating cash the borrower must keep. Drives revolver draws and liquidity warnings, and is never swept | ≥ 0 |

### Scenario operating forecast (`scenarios.<name>.operating`)

| Input | Meaning | Valid range |
|---|---|---|
| `revenue_growth` | Annual revenue growth (or yearly list) | > −1 |
| `ebitda_margin` | EBITDA ÷ revenue (or yearly list) | ≤ 1 (negative allowed) |
| `maintenance_capex_pct` | Capex needed to sustain operations, % of revenue (or yearly list). Never reduced by the model | 0–1 |
| `growth_capex_pct` | Planned discretionary growth capex, % of revenue (or yearly list) | 0–1 |
| `growth_capex_reduction_pct` | Analyst-chosen share of growth capex deferred (optional, default 0; or yearly list) | 0–1 |
| `working_capital_pct_incremental_revenue` | Working capital investment per $1 of revenue change (or yearly list) | −1 to 1 |
| `other_operating_cash_costs` | Cash costs below EBITDA, e.g. restructuring, in USD m (optional, default 0; or yearly list). Tax deductible | ≥ 0 |
| `cash_tax_rate` | Tax on positive taxable income (or yearly list) | 0–1 |
| `tax_da_pct` | Tax-deductible D&A, % of revenue (or yearly list) | 0–1 |

### Scenario market (`scenarios.<name>.market`) — external, not borrower-specific

| Input | Meaning | Valid range |
|---|---|---|
| `reference_rate` | Base rate such as SOFR (or yearly list) | > −1 and < 1 |
| `refinancing.max_leverage` | Maximum total debt ÷ EBITDA the market will refinance | ≥ 0 |
| `refinancing.min_interest_coverage` | Minimum EBITDA ÷ interest on refinanced debt (0 = no coverage test) | ≥ 0 |
| `refinancing.spread` | Spread over the reference rate on refinanced debt | 0 to < 1 |
| `refinancing.term_years` | Years added to maturity when debt is refinanced | 1–30 |
| `refinancing.available` | Analyst view of market access. `false` = maturities must be repaid in cash | true / false |

### Scenario recovery (`scenarios.<name>.recovery`)

| Input | Meaning | Valid range |
|---|---|---|
| `method` | `default_year_ebitda` (default transparent method) or `normalized_ebitda` | — |
| `multiple` | Enterprise value ÷ EBITDA | ≥ 0 |
| `normalized_ebitda` | Analyst's emergence EBITDA in USD m (required for `normalized_ebitda`) | ≥ 0 |
| `restructuring_cost_pct` | Costs deducted from enterprise value | 0–1 |
| `priority_claims` | USD m paid before any facility, such as administrative and other priority claims (optional, default 0) | ≥ 0 |

### Financing structure (`financing`)

| Input | Meaning | Valid range / default |
|---|---|---|
| `cash_sweep.method` | `excess_cash_flow`, `cash_balance` or `none` (§5) | — |
| `cash_sweep.pct` | Sweep percentage | 0–1, default 0 |
| `repay_revolver_from_excess_cash` | Repay drawn revolvers from cash above minimum before any sweep | default `true` |
| `facilities` | List of one or more facilities | — |

### Facility (`financing.facilities[]`)

| Input | Meaning | Valid range / default |
|---|---|---|
| `id` | Unique name, used in output files | letters, digits, `_`, `-` |
| `label` | Description (optional) | text |
| `type` | `term_loan` or `revolver` | — |
| `opening_principal` | Funded principal at year 0 (revolver: drawn amount) | ≥ 0 |
| `commitment` | Revolver limit (revolvers only, required) | ≥ opening principal |
| `cash_spread` | Cash margin over the reference rate | 0 to < 1 |
| `rate_floor` | Floor on the reference rate | 0 to < 1, default 0 |
| `pik_rate` | Interest added to principal instead of paid in cash | 0 to < 1, default 0 |
| `amortization_pct` | Scheduled repayment, % of opening principal per year (or yearly list; term loans only) | 0–1, default 0 |
| `maturity_year` | Year all remaining principal is due; may be beyond the forecast | whole number 1–100 |
| `commitment_fee` | Annual fee on the undrawn commitment (revolvers only) | 0 to < 1, default 0 |
| `repayment_priority` | Order for paying debt service when cash is short, sweeps and maturity cash (1 = first) | whole number ≥ 1 |
| `recovery_priority` | Rank in a default (1 = most senior); equal numbers share pro rata | whole number ≥ 1 |
| `lender_share` | Our lender's participation in the facility | 0–1 |
| `sweep_eligible` | Whether the cash sweep may repay this facility | default `true` |

**Warnings, not errors.** These are valid but noteworthy, so the run continues with a warning: cash starting below the minimum, a maturity after the forecast horizon, a zero or negative EBITDA margin in any year, a negative reference rate, and a closed refinancing market.

## 3. Annual calculation order and timing (`credit_engine/waterfall.py`)

For each year:

1. **Operating forecast.**
   - Revenue = prior revenue × (1 + growth); EBITDA = revenue × margin.
   - Maintenance capex = revenue × %; growth capex = revenue × % × (1 − reduction).
   - Working capital = revenue change × %.
2. **Facility charges, calculated on OPENING balances** (draws and repayments during the year don't accrue interest until the next year):
   - cash interest = opening principal × (max(reference rate, floor) + cash spread);
   - PIK interest = opening principal × PIK rate;
   - commitment fee = (commitment − opening drawn) × fee;
   - scheduled amortisation = min(opening principal, amortisation % × original principal), until the facility's maturity.
3. **Taxes** = max(0, EBITDA − other cash costs − tax D&A − cash interest − fees − PIK) × tax rate. There are no loss carryforwards.
4. **CFADS** = EBITDA − other cash costs − taxes − maintenance capex − growth capex − working capital.
   **Free cash flow** = CFADS − cash interest − fees.
   **Excess cash flow (ECF)** = free cash flow − scheduled amortisation.
5. **Mandatory debt service** = cash interest + fees + scheduled amortisation.
6. **Revolver draws** (year-end), in the order the revolvers are listed, to bring cash back to the minimum, limited to undrawn commitment. A revolver can't be drawn after its maturity or once closed.
7. **Payment default test.** If cash is still below zero:
   - Cash available is used first for operating spending (CFADS), then interest and fees, then amortisation, each in `repayment_priority` order (pro rata within a priority).
   - What can't be paid is recorded as **unpaid interest** and **unpaid amortisation**. Unpaid amortisation stays in principal; obligations are never silently reduced.
   - This is a **payment default** (§4).
8. **PIK** is added to principal at year-end.
9. **Liquidity warning** if 0 ≤ cash < minimum.
10. **Revolver paydown, then cash sweep** (§5), only if cash ≥ minimum and there is no default. Neither ever takes cash below the minimum.
11. **Maturities** for facilities whose (current) maturity is this year (§6).
12. **Recovery waterfall** if a default occurred (§7). The path then stops.

Everything happens at **year-end**, so there is no intra-year view. A mid-year cash crunch that recovers by year-end isn't detected.

### Reconciliation (checked on every run)

`credit_engine/reconciliation.py` checks every year, both consolidated and per facility. `python model.py` refuses to write outputs that fail.

```
ending cash  = opening cash + free cash flow − scheduled amortisation + revolver draws
               − revolver paydown − sweep − maturities repaid from cash + funding gap
funding gap  = unpaid interest and fees + unpaid amortisation + unfunded operating spending
ending debt  = opening debt + draws + PIK − amortisation paid − revolver paydown − sweep
               − maturities repaid from cash
facility closing principal = opening + draw + PIK − amortisation paid − paydown − sweep − maturity cash
debt = sum of facilities; opening balances = prior closing balances;
no negative balances; revolver ≤ commitment; recoveries 0–100%
```

## 4. Borrower status and default definitions

| Status | Rule | Ends path? | Meaning |
|---|---|---|---|
| `performing` | None of the below | No | |
| `liquidity_warning` | 0 ≤ ending cash < `minimum_cash` after using all available revolver | No | Cash policy breached, but every obligation was paid. **Not a default.** |
| `payment_default` | Funding gap > 0: cash plus available revolver can't pay operating spending and mandatory debt service | **Yes** | Modeled missed payment |
| `maturity_default` | No payment default, and debt maturing this year can't be refinanced or repaid from cash above minimum (§6) | **Yes** | Modeled refinancing failure |

- A payment default takes precedence if both occur in the same year.
- Any default is assumed to **accelerate all facilities** (cross-default). All of them claim in the recovery waterfall, not only the facility that missed a payment.
- These are deterministic rule-based proxies. They are not legal events of default (there are no covenants, cure periods or grace periods) and not probabilities.
- A tolerance of $0.000000001m stops rounding from triggering a default.

## 5. Cash sweep and revolver repayment (decision D1)

| Method | Amount (before limits) | Reported as |
|---|---|---|
| `excess_cash_flow` (**default**) | `pct` × max(0, ECF), with ECF = CFADS − cash interest − fees − scheduled amortisation | `mandatory_prepayment` |
| `cash_balance` | `pct` × (cash − minimum cash); retained cash is swept again each year | `voluntary_prepayment` |
| `none` | 0 | — |

**Limits.**
- The sweep is capped at cash above the minimum, after any revolver paydown, so borrowed revolver proceeds are never swept.
- It goes only to `sweep_eligible` facilities, in `repayment_priority` order (pro rata within a priority).
- It never exceeds what is owed.

**Revolver paydown.** With `repay_revolver_from_excess_cash: true`, cash above the minimum first repays drawn revolvers (`revolver_paydown`); the commitment stays available. This happens before the sweep and uses the same pool of excess cash, so nothing is counted twice.

**Proxy, not a contract.** The ECF definition here is a **simplified modeling proxy**. Real credit agreements define ECF with negotiated deductions (permitted investments, acquisitions, tax distributions, capex financed with debt, voluntary prepayments), thresholds and leverage-based step-downs, none of which are modeled.

Example (USD m): cash 50, minimum 10, 50% sweep, ECF of 10 a year.

| Year | Cash before sweep | Cash-balance sweep | ECF sweep |
|---|---|---|---|
| 1 | 60 | 25 | 5 |
| 2 | 45 (balance) / 55 (ECF) | 17.5 | 5 |

## 6. Maturity and refinancing (decision D6)

In a facility's maturity year, all of its remaining principal is due (`maturity_due`). For all facilities maturing that year together:

```
refinancing rate     = max(reference rate, 0) + refinancing spread
leverage capacity    = max(0, EBITDA) × max_leverage
coverage capacity    = max(0, EBITDA) ÷ (min_interest_coverage × refinancing rate)   (no limit if 0)
total debt capacity  = min(leverage, coverage)          (0 if refinancing.available is false)
new-money capacity   = max(0, total capacity − debt that is not maturing this year)
refinanced           = min(new-money capacity, amount due)
repaid from cash     = min(cash above minimum, amount due − refinanced)
refinancing gap      = amount due − refinanced − repaid from cash      (> 0 → maturity default)
```

Example: EBITDA 50, 5.0× → 250; rate 9%, 2.5× coverage → 222.2. Total capacity is 222.2. With 250 due and 15 of excess cash, the gap is 12.8, which is a maturity default.

- **Refinance first, then cash.** This keeps the borrower's liquidity. Cash is used only where capacity falls short (alternative: use cash first).
- **Partial outcomes.** If the gap is zero, the refinancing and cash repayment are applied. If the gap is positive, **nothing is applied**: the full maturing principal stays outstanding as a claim, and cash above minimum goes into recovery value. A partial refinancing only counts if it completes the maturity.
- **After a successful refinancing, the refinanced principal stays in the same facility** (same id, seniority and lender share) and is repriced:
  - cash spread = market refinancing spread; the facility's floor is kept;
  - PIK = 0; scheduled amortisation stops;
  - new maturity = maturity year + `term_years`.

  This assumes the existing lenders roll into the refinancing (see open question Q2).
- **Revolvers** are renewed on the same terms if `refinancing.available` is true and the maturity is resolved. Otherwise they must be repaid in cash and are closed (commitment 0).
- **Term loans fully repaid** at maturity are closed.
- **Market access.** Theoretical capacity doesn't guarantee market access. The analyst sets `available`, and capacity ignores fees, new amortisation, covenants and investor appetite. The coverage test applies the refinancing rate to all debt, including debt that isn't maturing (a simplification).

## 7. Recovery valuation and creditor waterfall (decision D7)

```
EBITDA basis         = max(0, default-year EBITDA)        (default_year_ebitda — default method)
                     = analyst normalized EBITDA           (normalized_ebitda)
enterprise value     = EBITDA basis × multiple
distributable value  = max(0, EV × (1 − restructuring_cost_pct) + cash above minimum − priority_claims)
```

**Waterfall.** Distributable value is paid to facilities by `recovery_priority`:
- 1 is most senior;
- facilities with equal priority share pro rata to their claims (they are treated as one collateral pool);
- anything left over is `residual_equity_value`.

Example: EV 200, 5% costs → 190. First lien 150 → 100%; second lien 75 → 40 (53.3%); unsecured 50 → 0%.

**Claims and losses per facility.** Accrued interest is counted once: unpaid cash interest sits outside principal, while PIK already sits inside it.

| Term | Definition |
|---|---|
| Exposure at default (EAD) / claim | principal outstanding (including capitalised PIK, revolver draws and unpaid amortisation or maturity principal) + cash interest and fees due but unpaid |
| Recovery value | amount paid to the facility in the waterfall |
| Recovery rate | recovery value ÷ EAD |
| LGD | 1 − recovery rate |
| Claim loss | EAD − recovery value (includes lost interest) |
| Principal loss | max(0, principal − recovery value): recoveries are applied to principal first |
| Lender EAD, recovery and losses | facility amount × `lender_share` |

Consolidated figures are sums over facilities.

**Limitations of this waterfall.** It assumes a single common pool of value with absolute priority. It ignores:
- separate collateral pools and unencumbered assets;
- guarantees and structural subordination between legal entities;
- intercreditor terms and plan negotiation (value given to junior classes or equity);
- set-off; and
- the time value and cost of a workout beyond `restructuring_cost_pct`.

Actual recoveries depend on collateral, documentation and insolvency law. Cash above minimum is added to value; cash up to the minimum is assumed consumed by the business.

## 8. Capital expenditure and funding shortfalls (decision D8)

- Capex is split into **maintenance**, which is never reduced, and **discretionary growth** capex.
- The model **never cuts capex automatically** to avoid a default. A borrower that can't fund planned capex plus debt service has a payment default.
- The analyst can defer growth capex explicitly with `growth_capex_reduction_pct` in any year. In V0.3 this has **no effect on later revenue or EBITDA**: the analyst should lower later growth or margins by hand if the cut would hurt the business.
- A future intervention engine (Layer C) may apply conditional capex cuts with modeled effects on later operating results.

## 9. Outputs

| File | Contents |
|---|---|
| `outputs/<scenario>.csv` | One consolidated row per year: operating lines, interest, PIK, fees, taxes, CFADS, free cash flow, ECF, amortisation, draws, paydowns, mandatory and voluntary prepayments, maturities, refinancing, gross and net debt, cash, liquidity, leverage, coverage, lender exposure, status, gaps, and in the default year the recovery results |
| `outputs/<scenario>_facilities.csv` | One row per facility per year: rate, interest, PIK, fees, amortisation, draws and repayments, maturity outcome, closing principal, current maturity, refinanced or closed flags, lender exposure, and EAD, recovery, LGD, claim and principal loss (facility and lender) at default |
| `outputs/summary.json` | Headline results per scenario, with per-facility detail and the "not calibrated" note |

Ratio conventions:
- Leverage is blank when EBITDA ≤ 0.
- Interest coverage = EBITDA ÷ (cash interest + fees); it is blank when those are zero and negative when EBITDA is negative.

## 10. Compatibility with V0.2

A V0.2 file (flat inputs, `years`, no `schema_version`) is validated with the V0.2 rules and converted by `credit_engine/legacy.py`:
- a bullet term loan and a revolver, equal ranking, maturity at the horizon;
- the cash-balance sweep applied to the revolver first, with no separate revolver paydown;
- all capex treated as maintenance;
- a leverage-only refinancing test.

It reproduces V0.2 results exactly. This was checked on 3,621 values across 8 input sets against the approved V0.2 code, and `examples/v0_2_assumptions.json` is tested. One field changed meaning: `enterprise_value` is now **before** restructuring costs. The V0.2 net figure is part of `distributable_value`.

## 11. Decision log

| # | Topic | Status in V0.3 |
|---|---|---|
| D1 | Cash sweep | **Decided:** ECF sweep is the default; cash-balance and none are available (§5) |
| D2 | Revolver repayment | Configurable: `repay_revolver_from_excess_cash` |
| D5 | Maturity | **Resolved:** each facility has its own maturity, independent of the horizon |
| D6 | Refinancing | **Decided:** min(leverage, coverage); partial refinancing; analyst-controlled availability (§6) |
| D7 | Recovery | **Decided:** default-year EBITDA (default) or normalized EBITDA; creditor waterfall (§7) |
| D8 | Capex | **Decided:** maintenance vs growth split; no automatic cuts; explicit analyst reductions (§8) |
| D10 | Rate floor | **Resolved:** a floor per facility |
| D12 | Assumption paths | **Resolved:** yearly lists for operating inputs and reference rates |
| D3 | Interest timing | Open: opening balances, annual periods (alternatives: average balance, quarterly periods) |
| D4 | Taxes | Open: no loss carryforwards; interest and PIK fully deductible in the year accrued; no interest deductibility cap |
| D11 | Revolver availability | Open: always available to its commitment (alternatives: borrowing base, springing covenant, draw stop in distress) |
| D13 | Working capital | Open: symmetric % of revenue change (alternatives: slower release in distress; days-based) |

### Open questions introduced by V0.3 (choices made for review)

| # | Choice made | Alternatives |
|---|---|---|
| Q1 | At maturity, refinance first, then use cash | Use cash first (faster deleveraging, less liquidity) |
| Q2 | Refinanced debt stays in the same facility with the same lenders, repriced to market, no PIK or amortisation | Lender exits at par, with a new facility from new lenders; or keep the original pricing (amend and extend) |
| Q3 | Revolvers renewed at maturity whenever the market is open | Renewal subject to the capacity test; a smaller renewed commitment; closure |
| Q4 | Coverage test applies the refinancing rate to all debt | Use each facility's actual rate for debt that isn't maturing |
| Q5 | A maturity default books no partial refinancing; all facilities are accelerated | Partial refinancing of senior tranches, with only the junior shortfall in default |
| Q6 | In a cash shortfall: operating spending first, then interest and fees, then amortisation, each by repayment priority | Pro rata across all debt service; junior payment blockage rules |
| Q7 | Revolvers drawn in listed order, only to restore minimum cash | Draw pro rata; draw for other purposes |
| Q8 | ECF proxy (§5) | A contract-specific ECF definition with deductions and step-downs |
| Q9 | Recoveries applied to principal first when measuring principal loss | Apply to accrued interest first |
| Q10 | Cash above minimum is added to distributable value; restructuring cost applies to EV only | Haircut cash as well; treat all cash as available |
| Q11 | `lender_share` is fixed through refinancings | Our lender exits on refinancing, or changes its hold |

Not modeled yet:
- delayed-draw facilities, OID and upfront fees, call premiums, PIK toggles;
- covenants and equity cures; hedging; multiple currencies;
- lender returns (IRR); and actual borrower data.
