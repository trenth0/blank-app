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
| `company.tax_loss_carryforward` | Optional tax-loss (NOL) settings, decision F1 (§3.1). Absent = `legacy_none` | object |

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
| `refinancing.term_years` | Tenor of replacement term debt: it matures `term_years` after the year it is created | 1–30 |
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
| `maturity_funding.method` | Order of funding sources at maturity: `refinancing_first` (default), `cash_first`, `specified_cash` (§6) | default `refinancing_first` |
| `maturity_funding.cash_contribution` | For `specified_cash`: borrower cash the analyst plans to apply at each maturity, in USD m (or yearly list) | ≥ 0, default 0 |
| `maturity_shortfall_treatment` | `all_or_nothing` (default) or `partial_closing` (§6) | default `all_or_nothing` |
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
| `pik_rate` | Interest added to principal instead of paid in cash. Term loans only for now: revolver PIK is a **temporary supported-feature limitation** (owner decision R1, DECISIONS.md); future support is to follow the facility's contractual provisions | 0 to < 1, default 0 |
| `amortization_pct` | Scheduled repayment, % of opening principal per year (or yearly list; term loans only) | 0–1, default 0 |
| `maturity_year` | Year all remaining principal is due; may be beyond the forecast | whole number 1–100 |
| `commitment_fee` | Annual fee on the undrawn commitment (revolvers only) | 0 to < 1, default 0 |
| `repayment_priority` | Order for paying debt service when cash is short, sweeps and maturity cash (1 = first) | whole number ≥ 1 |
| `recovery_priority` | Rank in a default (1 = most senior); equal numbers share pro rata | whole number ≥ 1 |
| `lender_share` | Our lender's participation in the facility | 0–1 |
| `sweep_eligible` | Whether the cash sweep may repay this facility | default `true` |
| `replacement.lender_share` | Our lender's participation in the facility that replaces this one at maturity: a **new investment** | 0–1, default **0** (lender exits) |
| `replacement.renew` | Revolvers only: the analyst assumes the revolver is renewed at maturity (and the market must be open) | default **false** |
| `replacement.commitment`, `.spread`, `.commitment_fee`, `.term_years` | Revolvers only: terms of the renewed revolver | default: original commitment and fee; market spread and term |

Term loan replacements always use the scenario's market refinancing spread and term; only `replacement.lender_share` may be set for a term loan.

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
3. **Taxes.** Taxable income = EBITDA − other cash costs − tax D&A − cash interest − fees − PIK. Taxes = max(0, taxable income − NOL used) × tax rate. In `legacy_none` mode (the default when no tax-loss block is given), NOL used is always 0, which is exactly the V0.3 rule. See §3.1.
4. **CFADS** = EBITDA − other cash costs − taxes − maintenance capex − growth capex − working capital.
   **Free cash flow** = CFADS − cash interest − fees.
   **Excess cash flow (ECF)** = free cash flow − scheduled amortisation.
5. **Mandatory debt service** = cash interest + fees + scheduled amortisation.
6. **Revolver draws** (year-end), in the order the revolvers are listed, to bring cash back to the minimum, limited to each revolver's **draw capacity**: the undrawn commitment, or less under an availability rule (§3.2). A revolver can't be drawn after its maturity or once closed.
7. **Payment default test.** If cash is still below zero:
   - Cash available is used first for operating spending (CFADS), then **all interest and fees, before any scheduled principal** (decision Q6), each in `repayment_priority` order (pro rata within a priority). `repayment_priority` governs payments while the borrower operates; `recovery_priority` governs only the default waterfall. The two are independent inputs.
   - What can't be paid is recorded as **unpaid interest** and **unpaid amortisation**. Unpaid amortisation stays in principal; obligations are never silently reduced.
   - This is a **payment default** (§4).
8. **PIK** is added to principal at year-end.
9. **Liquidity warning** if 0 ≤ cash < minimum.
10. **Revolver paydown, then cash sweep** (§5), only if cash ≥ minimum and there is no default. Neither ever takes cash below the minimum.
11. **Maturities** for facilities whose maturity is this year (§6). Facilities repaid in full close, and their lenders exit; replacement financing becomes new facilities.
12. **Recovery waterfall** if a default occurred (§7). The path then stops.

Everything happens at **year-end**, so there is no intra-year view. A mid-year cash crunch that recovers by year-end isn't detected.

### 3.1 Tax-loss carryforward (decision F1, V0.5.2; `credit_engine/taxes.py`)

Tax assumptions are **economic inputs** (company block), not contract terms. They are synthetic, jurisdiction-neutral modelling assumptions, not tax advice.

| Mode | Block | Meaning |
|---|---|---|
| Legacy | absent, or `{"mode": "legacy_none"}` | No carryforward. Results are identical to V0.3, bit for bit. An absent block is **not** filled in, so existing path-set input fingerprints do not change. |
| Indefinite | `{"mode": "carryforward", "opening_balance": x ≥ 0, "utilization_cap_pct": 0 < c ≤ 1, "expiry_years": null}` | Losses never expire. |
| With expiry | `{"mode": "carryforward", "utilization_cap_pct": c, "expiry_years": n ≥ 1, "opening_vintages": [{"generated_year": v ≤ 0, "amount": a ≥ 0}], "utilization_order": "oldest_first"}` | A loss generated in year v can be used in years v+1 … v+n and expires at the end of year v+n, after that year's use. `opening_balance` is not allowed here: expiry needs the year each loss arose. Opening vintages that expired before year 1, and duplicate years, are rejected. |

Each year, on the path's own history (state starts from the opening settings on every path):

```
NOL used        = min(NOL available, c × max(0, taxable income))   oldest vintage first
taxable after NOL = taxable income − NOL used
taxes           = max(0, taxable after NOL) × tax rate
NOL generated   = max(0, −taxable income)           (a new vintage for this year)
NOL closing     = NOL opening + generated − used − expired
```

No refunds and no carryback. Interest-deductibility limits and PIK tax timing are deferred (PIK is deducted when accrued, K7). Output rows add `tax_loss_mode`, `nol_opening`, `nol_generated`, `nol_used`, `nol_expired`, `nol_closing` and `taxable_income_after_nol` (zeros and taxable income in legacy mode).

Worked example (tests/test_tax_loss.py): taxable income 50, opening NOL 30, cap 50%: NOL used = min(30, 25) = 25; at 25% tax, taxes = 25 × 25% = 6.25 instead of 12.5; closing NOL 5.

### 3.2 Revolver borrowing availability (decision F2, V0.5.3; `credit_engine/availability.py`)

Optional `availability` block on a revolver (financing terms, Layer B). It limits **new draws only**. Commitment, effective borrowing limit, incremental draw capacity and outstanding balance are kept separate. A lower availability never cancels the commitment and never repays outstanding debt. The commitment fee is still charged on commitment − principal.

| Type | Block | Draw capacity in year t |
|---|---|---|
| Full commitment (default) | absent, or `{"type": "full_commitment"}` | max(0, commitment − outstanding): the V0.3 rule, bit for bit |
| Borrowing-limit schedule | `{"type": "limit_schedule", "limit": x or one per year, "deficiency_treatment": "no_new_draws_only"}` | max(0, min(commitment, limit_t) − outstanding). Outstanding above the limit only blocks new draws |
| Metric draw stop | `{"type": "draw_stop", "condition": {"metric", "operator", "threshold"}, "observation": "prior_year_end", "first_year": {...}, "undefined_metric_treatment": ...}` | 0 if the condition is TRUE on the metric at the end of year t−1, else max(0, commitment − outstanding) |

Draw-stop details:
- **Metrics:** `gross_leverage` and `net_leverage` (undefined if EBITDA ≤ 0), `interest_coverage` (undefined if cash interest + fees = 0), `minimum_cash` (year-end cash) and `minimum_ebitda` (EBITDA), as defined in the contract registry. `minimum_liquidity` is excluded because liquidity includes availability itself (circular).
- **No look-ahead:** only the prior year-end row is read.
- **Year 1** has no modelled prior year-end, so the contract must say what applies: `{"treatment": "opening_value", "value": v}` (the metric at the opening balance sheet), `block_new_draws` or `permit_new_draws`.
- **Undefined metric:** `undefined_metric_treatment` is required (`block_new_draws` or `permit_new_draws`).

Not supported (rejected): borrowing bases, collateral eligibility, covenant-linked draw stops, mandatory prepayments, and any other deficiency treatment. Revenue or EBITDA is never used in place of eligible collateral. Renewal (`replacement.renew`) of a revolver with restricted availability is rejected, because the replacement's availability would be unspecified. **Liquidity labelling (PR #9 review note; no methodology change).** `available_liquidity` and `undrawn_commitments` remain **commitment-based** (cash + undrawn commitment). Under a borrowing limit or draw stop they **overstate usable funds** and must not be read as liquidity the borrower can actually draw. The year's actual new-draw capacity is reported separately as `draw_capacity` (and `draws_stopped`), consolidated and per revolver. Rows add `draw_capacity` and `draws_stopped` (consolidated) and `availability_type`, `borrowing_limit`, `draw_capacity` and `draws_stopped` (per revolver).

### Reconciliation (checked on every run)

`credit_engine/reconciliation.py` checks every year, both consolidated and per facility. `python model.py` refuses to write outputs that fail.

```
ending cash  = opening cash + free cash flow − scheduled amortisation + revolver draws
               − revolver paydown − sweep − maturities repaid from cash + funding gap
funding gap  = unpaid interest and fees + unpaid amortisation + unfunded operating spending
ending debt  = opening debt + draws + PIK + replacement funding − amortisation paid
               − revolver paydown − sweep − maturities repaid from cash − maturities repaid by refinancing
replacement funding = maturities repaid by refinancing   (proceeds pass straight to the old lenders)
maturity due = repaid from cash + repaid by refinancing + unpaid
facility closing principal = opening + draw + PIK + funding − amortisation paid − paydown − sweep
                             − maturity cash − maturity refinancing   (a new facility opens at 0)
debt = sum of facilities; opening balances = prior closing balances;
no negative balances; revolver ≤ commitment; recoveries 0–100%;
a closed facility has no principal and no exposure at default
NOL opening = prior closing; NOL closing = opening + generated − used − expired;
NOL used ≤ opening and ≤ cap × positive taxable income; taxable after NOL = taxable − used
revolver draw ≤ draw capacity ≤ max(0, borrowing limit − opening principal);
no draw when draws are stopped; borrowing limit ≤ commitment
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
- **Borrower default and lender impact are different things.** `status` describes the borrower. Our lender is affected (`lender_affected_by_default`) only if it still has exposure when the default occurs. `summary.json` reports `lender_investment_status`:
  - `no_position`: the lender never held a facility;
  - `repaid`: every facility it held was repaid, so it has exited;
  - `outstanding`: it still holds exposure and there is no default;
  - `defaulted`: the borrower defaulted while the lender still had exposure.

  A borrower default after the lender has exited creates **no lender loss**.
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

## 6. Maturity, refinancing and replacement facilities (decisions D6, Q1, Q2, Q3, Q5)

In a facility's maturity year, all of its remaining principal is due (`maturity_due`).

### Capacity (D6)

```
refinancing rate     = max(reference rate, 0) + refinancing spread
leverage capacity    = max(0, EBITDA) × max_leverage
coverage capacity    = max(0, EBITDA) ÷ (min_interest_coverage × refinancing rate)   (no limit if 0)
total debt capacity  = min(leverage, coverage)          (0 if refinancing.available is false)
new-money capacity   = max(0, total capacity − debt that is not maturing this year)
```

Capacity is a **limit**, not money. Only replacement financing that actually funds, and actually repays maturing debt, appears in the accounts.

### Which maturing debt can be replaced

- A **term loan** can be replaced if the market is open.
- A **revolver** can be replaced (renewed) only if the analyst sets `replacement.renew: true` **and** the market is open (Q3). An open market alone never renews a revolver. A renewed revolver can absorb at most its new commitment of the drawn balance.
- A drawn revolver that isn't renewed must be repaid from cash; it can't be termed out into a term loan (flagged as F3 in §11).

### Is there a shortfall? (the same under every funding method)

```
realisable replacement = min(new-money capacity, replaceable amounts)
cash needed            = amount due − realisable replacement
refinancing gap        = max(0, cash needed − cash above minimum)   (> 0 → maturity default)
```

### Funding order when there is no shortfall (Q1)

| `maturity_funding.method` | Cash used | Replacement financing |
|---|---|---|
| `refinancing_first` (**default**) | only the cash needed | the rest |
| `cash_first` | min(cash above minimum, amount due) | the rest |
| `specified_cash` | min(cash above minimum, amount due, max(cash needed, `cash_contribution`)) | the rest |

The default determination never depends on the method; only the post-maturity mix of cash and new debt does. Cash goes first to amounts that can't be replaced, then by `repayment_priority`; replacement financing is allocated by `repayment_priority`. `specified_cash` uses the borrower's own cash. Sponsor equity is not modeled (it belongs to Layer C).

### Replacement facilities and lender exit (Q2)

When a maturing facility is repaid, **it closes and its lenders exit at par**, receiving `maturity_repaid_from_cash` plus `maturity_repaid_by_refinancing`. Replacement financing is a **new facility** `<id>_r<year>`. Its terms:

- **Amount:** the replacement funding. A renewed revolver gets its new commitment, and may be undrawn.
- **Pricing:** term loans at the market refinancing spread; revolvers at their renewal spread and fee. The original rate floor is kept. No PIK and no scheduled amortisation.
- **Maturity:** maturity year + market term (revolvers: renewal term).
- **Rank:** same repayment and recovery priority, and same sweep eligibility, as the facility it replaces.
- **Lender share:** `replacement.lender_share`, default **0**. Participation by our lender is an explicit new investment. It shows up as `lender_amount_funded` and new `lender_exposure` on the new facility, separately from the original investment.

### Maturity shortfall treatment (Q5)

- **`all_or_nothing` (default).** Nothing is booked. No hypothetical refinancing or partial cash repayment is applied. The full maturing principal stays outstanding as the original creditors' claim, and cash above minimum goes into recovery value.
- **`partial_closing` (optional).**
  - All cash above minimum and all realisable replacement financing are applied, as if the replacement actually funds and partially repays the original creditors.
  - Replacement facilities are created for the amounts funded.
  - The original creditors keep claims for the unpaid remainder (`maturity_unpaid`).
  - The borrower is still in **maturity default**. The waterfall covers original remaining claims, the new facilities (at the rank of the facility each replaced) and all other debt.
  - Cash, debt and the maturity identity (due = cash + refinancing + unpaid) all reconcile.
  - Original lenders fully repaid in a partial closing have exited and bear no loss.

### Worked example

EBITDA 50 at 5.0× gives 250; a 9% rate at 2.5× coverage gives 222.2, so total capacity is 222.2. With 250 due and 15 of excess cash, the gap is 12.8: a maturity default under every method.

**Market access.** Capacity doesn't guarantee market access. The analyst sets `available`, and capacity ignores fees, new amortisation, covenants and investor appetite.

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

**Only open facilities claim.** A facility repaid in full (by sweep, amortisation, cash or refinancing) is closed. It has no claim in a later default, and neither do its lenders.

**Lender cash flows** are tracked per facility and in total, as inputs for future return analysis:
- `lender_amount_funded`: share × (revolver draws + funding of a replacement);
- `lender_interest_received`: share × (cash interest + fees actually paid);
- `lender_principal_received`: share × (amortisation, paydown, sweep, and maturity repayments from cash and refinancing).

The year-0 investment is share × opening principal, and is not repeated in the yearly flows. Recovery is assumed received in the default year, with no workout period and no discounting.

## 8. Capital expenditure and funding shortfalls (decision D8)

- Capex is split into **maintenance**, which is never reduced, and **discretionary growth** capex.
- The model **never cuts capex automatically** to avoid a default. A borrower that can't fund planned capex plus debt service has a payment default.
- The analyst can defer growth capex explicitly with `growth_capex_reduction_pct` in any year. In V0.3 this has **no effect on later revenue or EBITDA**: the analyst should lower later growth or margins by hand if the cut would hurt the business.
- A future intervention engine (Layer C) may apply conditional capex cuts with modeled effects on later operating results.

## 9. Outputs

| File | Contents |
|---|---|
| `outputs/<scenario>.csv` | One consolidated row per year: operating lines, interest, PIK, fees, taxes, CFADS, free cash flow, ECF, amortisation, draws, paydowns, mandatory and voluntary prepayments, maturities, refinancing, gross and net debt, cash, liquidity, leverage, coverage, lender exposure, status, gaps, and in the default year the recovery results |
| `outputs/<scenario>_facilities.csv` | One row per facility per year, including replacement facilities from the year they are created: what each replaces, rate and spread, interest, PIK, fees, amortisation, draws and repayments, maturity outcome (cash, refinancing, unpaid), new funding, closing principal, commitment, maturity, closed flag, lender exposure and cash flows, and EAD, recovery, LGD, claim and principal loss (facility and lender) at default |
| `outputs/summary.json` | Headline results per scenario: borrower status, `lender_investment_status`, lender cash flows, and per-facility detail, plus the "not calibrated" note |

Ratio conventions:
- Leverage is blank when EBITDA ≤ 0.
- Interest coverage = EBITDA ÷ (cash interest + fees); it is blank when those are zero and negative when EBITDA is negative.

## 10. Compatibility with V0.2

A V0.2 file (flat inputs, `years`, no `schema_version`) is validated with the V0.2 rules and converted by `credit_engine/legacy.py`:
- a bullet term loan and a revolver, equal ranking, maturity at the horizon;
- the cash-balance sweep applied to the revolver first, with no separate revolver paydown;
- all capex treated as maintenance;
- a leverage-only refinancing test;
- revolver renewal enabled (V0.2 let any maturing debt be refinanced), with 0% lender share in replacements (V0.2 modeled nothing after maturity).

It reproduces V0.2 results exactly. This was checked on 3,621 values across 8 input sets against the approved V0.2 code, and `examples/v0_2_assumptions.json` is tested. One field changed meaning: `enterprise_value` is now **before** restructuring costs. The V0.2 net figure is part of `distributable_value`.

## 11. Decision log and open issues

### Decided by the project owner

| # | Topic | Decision |
|---|---|---|
| D1 | Cash sweep | ECF sweep by default; cash-balance and none available (§5) |
| D6 | Refinancing | min(leverage, coverage); partial refinancing; analyst-controlled market access (§6) |
| D7 | Recovery | Default-year EBITDA by default, normalized EBITDA as an option; creditor waterfall (§7) |
| D8 | Capex | Maintenance vs growth split; no automatic cuts; explicit analyst reductions (§8) |
| Q1 | Maturity funding | Refinancing first by default; cash first and specified cash as options (§6) |
| Q2 | Lender at refinancing | Original lender exits at par; replacement is a new facility; participation is an explicit new investment, default 0% (§6) |
| Q3 | Revolver renewal | Only with an explicit `renew` assumption and an open market; replacement terms tracked (§6) |
| Q5 | Unresolved maturity | All-or-nothing by default; optional partial closing with reconciled claims (§6) |
| Q6 | Payment allocation | Interest and fees before scheduled principal; repayment priority separate from recovery priority (§3) |

Also resolved: D2 (revolver paydown is configurable), D5 (independent maturities), D10 (a floor per facility), D12 (yearly paths).

### Flagged: material issues still unresolved

These were reviewed for this update. No complex new assumption was introduced for any of them; each needs an owner decision.

| # | Issue | Why it matters | Current simplification |
|---|---|---|---|
| F1 | **Tax losses (D4)** — **decided 2026-12-13, implemented in V0.5.2 (§3.1)** | Stochastic paths will often include loss years. Without loss carryforwards, taxes are overstated after losses, which reduces cash and raises default frequency | Configurable carryforward; `legacy_none` keeps the V0.3 rule. Still deferred: interest-deductibility caps and PIK tax timing |
| F2 | **Revolver availability in distress (D11)** | Real revolvers are limited by borrowing bases, springing covenants and draw-stop conditions. The model lets the revolver be drawn to its commitment in any condition, which overstates liquidity and understates payment defaults | **Decided 2026-12-13, implemented in V0.5.3 (§3.2)**: full commitment, limit schedules and prior-year metric draw stops. Borrowing bases and covenant-linked draw stops still unsupported (V0.7) |
| F3 | **Termed-out revolvers** | A drawn revolver that isn't renewed can't be refinanced into a term loan, so a maturity default can occur even with spare term-loan capacity. This affects the shipped downside scenario | Only renewal or cash can resolve a revolver maturity |
| F4 | **Renewal is a deal input, not scenario-specific** | `replacement.renew` sits in Layer B and applies in every scenario; only `market.refinancing.available` varies by scenario. A bank that renews in the base case but not the downside can't be expressed except by closing the whole market | One renewal assumption per facility |
| F5 | **Replacement terms and rank in a partial closing** | New money funding into a borrower that is defaulting on its remaining maturities would normally demand priority, or not fund at all. The model gives it the rank of the facility it replaces | Same rank; same floor; market spread; no fees or OID |
| F6 | **Recovery timing and discounting** | Recoveries are treated as received in the default year at face value. This matters for expected loss and is essential for lender IRR (V0.9) | **Decided 2026-12-13.** Nominal loss stays primary (no delay, no discounting); optional discounted economic loss implemented in V0.5.5 (§14.1). Dated recovery cash flows and floating discount rates deferred |
| F7 | **Coverage test (Q4)** | Applies the refinancing rate to all debt, including debt that isn't maturing at its own rate | Simplification; small effect unless rates differ widely |

### Lower-priority choices (documented, no change)

| # | Choice made | Alternatives |
|---|---|---|
| D3 | Interest on opening balances; annual periods | Average balance (circular); quarterly periods |
| D13 | Working capital symmetric with revenue | Slower release in distress; days-based |
| Q7 | Revolvers drawn in listed order, only to restore minimum cash | Pro rata draws |
| Q8 | ECF proxy (§5) | Contract-specific definition |
| Q9 | Recoveries applied to principal first when measuring principal loss | Interest first |
| Q10 | Cash above minimum added to distributable value; restructuring cost on EV only | Haircut cash too; all cash available |
| — | Growth capex deferral doesn't affect later operations | Feedback to growth and margins (Layer C) |
| — | Replacement facilities keep the original rate floor and sweep eligibility | Market-specific floors |

Not modeled yet:
- delayed-draw facilities, call premiums (OID and upfront fees are modeled: section 29);
- covenant cures (PIK toggles, principal deferral, sponsor equity for missed payments and maturity extensions are modeled: section 30); hedging; multiple currencies;
- actual borrower data (lender IRR is in sections 26 and 29).

## 12. Stochastic operating and market paths (V04-PATHS)

V04-PATHS generates many synthetic operating and market paths around the analyst's deterministic forecast. It stores them so they can be reused unchanged under any financing structure, and runs individual paths through the V0.3 engine.

It **does not** produce default frequencies, PD, EAD/LGD aggregation, expected loss or returns; those are V05-RISK and later, and not yet approved. Every V0.3 convention still applies when a path is evaluated, including open issues F1–F7 (DECISIONS.md).

Code: `credit_engine/paths/`. It needs NumPy (`requirements.txt`); the deterministic engine still needs only the Python standard library.

### 12.1 What is stochastic

Only three factors, in this fixed order:
1. **revenue level**;
2. **EBITDA margin**;
3. **reference interest rate**.

Everything else is derived from them exactly as in the deterministic engine, using the anchor scenario's inputs:
- EBITDA = revenue × margin;
- capex, tax D&A and working capital follow from revenue;
- other costs and the tax rate are unchanged.

Facility spreads, floors and all financing terms stay in the financing inputs. Refinancing-market and recovery assumptions are those of the anchor scenario.

### 12.2 Anchors

The anchors are the anchor scenario's deterministic forecast:
- expected revenue levels, from opening revenue and the growth inputs;
- EBITDA margins;
- reference rates.

Revenue anchors are **expected values, not medians**. Anchors must be positive (revenue) and lie inside the analyst's bounds (margin, rate); otherwise the settings are rejected.

### 12.3 Shocks

For each path and year (t = 1..T):

```
epsilon[t] ~ independent N(0, I3)                     seeded stream (12.6)
u[t]       = L · epsilon[t]                           L Lᵀ = C   (analyst correlation matrix)
Z[1]       = u[1]
Z[t]       = rho · Z[t−1] + sqrt(1 − rho²) · u[t]     t ≥ 2
```

- **Distribution:** Z[t] ~ N(0, C) in every year (stationary, unit variance).
- **Persistence:** the shared `persistence` rho (0 ≤ rho < 1) gives the same persistence to every factor.
- **No look-ahead:** Z[t] depends only on years ≤ t.
- **Independence:** paths are independent; factors are correlated within a path.
- **What correlation means:** C describes the **latent shocks**, not necessarily the transformed values. Clipping and the exponential change realised correlations, which diagnostics report separately.

**Factorization.** L comes from a Cholesky factorization with zero-pivot support, in plain Python (identical on every platform).
- **Singular (rank-deficient) PSD matrices are supported:** for example, a correlation of 1 makes two shocks identical.
- **What is rejected:** matrices that aren't symmetric (tolerance 1e-12), don't have a unit diagonal, have coefficients outside [−1, 1], or aren't positive semidefinite. **Nothing is repaired.**

### 12.4 Transforms

```
revenue[t]        = anchor_R[t] · exp(sigma_R[t] · Z_R[t] − sigma_R[t]² / 2)     ⇒ E[revenue] = anchor
ebitda_margin[t]  = clip(anchor_M[t] + sigma_M[t] · Z_M[t], margin bounds)       (negative allowed)
reference_rate[t] = clip(anchor_r[t] + sigma_r[t] · Z_r[t], rate bounds)
revenue growth[t] = revenue[t] / revenue[t−1] − 1    (year 1: over opening revenue; always defined, revenue > 0)
```

- **Clipping** at the bounds is recorded per value (−1 low, 0 none, +1 high). It shifts the mean, which is reported as `mean_minus_anchor` together with the clipping shares.
- **Zero volatility** reproduces the deterministic anchors **exactly**, and so reproduces V0.3 results exactly; this is tested.

### 12.5 Settings (`examples/simulation_example.json`)

| Setting | Meaning | Valid range |
|---|---|---|
| `schema_version` | `"V04-PATHS-1"` | — |
| `description` | Free text (optional) | — |
| `anchor_scenario` | Scenario in the assumptions file whose forecast is the anchor | existing name |
| `seed` | Random seed, recorded with the paths | whole number 0 to 2⁶³−1 |
| `path_count` | Number of paths (100 for debugging, 1,000 quick, 10,000 normal) | 1–100,000 |
| `volatility.revenue` | Log-volatility (0.10 ≈ 10%), scalar or one per year | 0–2 |
| `volatility.ebitda_margin` | Margin points (0.04 = 4 percentage points), scalar or yearly | 0–1 |
| `volatility.reference_rate` | Rate points (0.01 = 100 bp), scalar or yearly | 0–0.5 |
| `correlation` | 3×3 latent correlation matrix, order (revenue, margin, rate) | symmetric, unit diagonal, PSD |
| `persistence` | AR(1) rho, shared by all factors | 0 ≤ rho < 1 |
| `bounds.ebitda_margin` | [lower, upper] clip bounds | lower < upper ≤ 1 |
| `bounds.reference_rate` | [lower, upper] clip bounds | −1 ≤ lower < upper ≤ 1 |

- The volatility upper limits are input-sanity limits, not economic judgements.
- **Example values:** volatilities 0.10 / 0.04 / 0.01 and the correlation matrix are the illustrative values from DEVELOPMENT_QUEUE.md. Persistence 0.5 and the bounds were placeholders chosen for the example. **Owner decision P1 (2026-12-13):** these are accepted as illustrative synthetic assumptions only, and analysts keep full control of all of them.
- **Not calibrated:** nothing is calibrated to data.

### 12.6 Reproducibility, IDs and storage

**Random streams.**
- Path draws come from `PCG64(SeedSequence(seed, spawn_key=(0,)))`, drawn as one array of shape (paths, years, 3) in C order.
- Spawn key 1 is reserved for future intervention randomness, so adding interventions can never change existing paths.

**Stable IDs.**
- Path IDs are `P000001`, `P000002`, and so on.
- Because draws fill in path order, path `P000037` is identical whether 100 or 10,000 paths are generated with the same seed and settings (tested).

**Fingerprints.**
- `input_fingerprint`: SHA-256 of the canonical JSON of the settings, horizon, company, anchor scenario definition, anchors and methodology version. Financing is excluded by design.
- `path_set_fingerprint`: SHA-256 of every stored array (dtype, shape and bytes) and the path IDs.

**Storage.** Each path set is one directory, under `outputs/`, which is git-ignored:
- `paths.npz`: NumPy compressed arrays (innovations, latent shocks, revenue, growth, margin, EBITDA, rate, clipping flags, path IDs). Loaded with `allow_pickle=False`; no pickled objects.
- `metadata.json`: settings, anchors, anchor scenario, company, seed and stream, versions, fingerprints, and the saving environment.
- `diagnostics.json` (optional).
- `manifest.json` (V0.4.1, manifest version `V041-MANIFEST-1`), written last. It binds together:
  - the input fingerprint and the path-set fingerprint;
  - the methodology and schema versions, path count, horizon and factor order;
  - every array's dtype and shape;
  - the SHA-256 of every other file.

  A binding fingerprint covers the whole manifest.

**Integrity on load (V0.4.1, decision V04-I01).** Loading fails closed and lists every problem. It checks:
1. that the manifest is present, of a supported version, and matches its binding fingerprint;
2. that every file still matches its stored hash;
3. the methodology and schema versions;
4. that the redundant metadata (path count, seed, horizon, factor order) agrees with the stored settings and the manifest;
5. the **input fingerprint**, recomputed from the stored economic inputs;
6. the stored company and anchor scenario, **re-validated with the V0.3 rules**, and the settings with the V0.4 rules;
7. the anchors, re-derived from the stored scenario and company;
8. array names, dtypes and shapes; finite values; clipping flags of only −1, 0 or +1;
9. that path IDs are the canonical sequence;
10. the path-set fingerprint;
11. **every stored array, re-derived from the stored innovations and inputs** (relative tolerance 1e-12, which allows last-bit differences in `exp()` across platforms).

**What this means in practice:**
- Changing any stored economic input fails the load: opening cash, recovery, operating, market, settings, anchors, or a redundant field.
- Metadata and arrays from different simulations can't be combined.
- A V0.4 path set, which has no manifest, is rejected with a message to regenerate it.

**Limit.** Hashes detect accidental corruption and inconsistent combinations. They can't detect a deliberate rewrite of every file and every hash. A full rewrite is still caught when the change affects the paths themselves (settings, anchors, opening revenue), because the arrays are re-derived. It is **not** caught for inputs that don't shape the paths, such as opening cash or the recovery multiple (tested and documented).

**Immutability (V0.4.1, decision V04-I02).**
- A `PathSet` keeps a private canonical-JSON snapshot of its metadata. `metadata` always returns a fresh copy, so editing that copy has no effect.
- Arrays are stored as immutable `bytes`; internal array objects are never handed out. `arrays` returns **new** read-only array headers over those bytes on every access, so changing a returned array's shape or dtype, or trying to make it writeable, can't affect the path set (V041-R02).
- All attributes are frozen after construction, and `path_ids` is a read-only tuple. `copy`/`deepcopy` return the same object; pickling is refused (use save/load).
- `generate()` copies its inputs, so later changes to the caller's assumptions or settings can't affect the set.
- Evaluation draws no random numbers and never modifies the set. It uses the private snapshot for company, market, recovery and scenario inputs, and an immutable copy of the financing terms.
- **Verification boundary (V041-R01):** every `PathSet` is fully verified **when it is constructed**, whether by `generate()`, `load()` or the public constructor. Construction fails on any inconsistency, so an unverified path set can't exist. Evaluation also requires a private verification token that only a successful construction sets.
- **Further checks:** `evaluate_paths()` re-verifies at batch start and end, and `save()` verifies before writing. Single-path `evaluate_path()` doesn't re-hash the arrays, which keeps per-path evaluation cheap.
- Saving refuses an inconsistent set, and refuses a non-empty directory unless told to overwrite.

**Reproducibility limitations.** Regeneration is exact on the same environment: same settings, inputs, NumPy version and platform. Across environments:
- NumPy does not guarantee that `Generator` methods produce identical streams across NumPy versions.
- `exp()` and the matrix product may differ in the last bit across CPUs and maths libraries. A regenerated set can then have a different fingerprint even with the same seed.

Observed so far: on one Linux x86_64 machine, the example settings (1,000 paths) gave the same `path_set_fingerprint` under Python 3.10/NumPy 2.2.6, 3.12/NumPy 2.5.5 and 3.13/NumPy 2.5.3. This is evidence, not a guarantee.

**Owner decision P2 (2026-12-13):** the **saved, integrity-verified path set is the canonical record** for financing comparisons; exact cross-platform regeneration is not required. For comparisons across machines or versions, reuse the saved files, which are verified on load, rather than regenerating. The NumPy version used is stored in the metadata.

### 12.7 Diagnostics (`diagnostics.json`)

Per year:
- **revenue:** anchor, mean, median, 5/25/75/95th percentiles, and mean vs anchor (%);
- **margin and rate:** the same, plus mean shift vs anchor and the shares clipped low or high;
- **realised spread:** standard deviation of log revenue, margin and rate, against the target volatility;
- **latent shocks:** standard deviation and correlation;
- **transformed values:** correlation.

Pooled across years:
- latent standard deviation and correlation;
- persistence (lag-1 slope through the origin).

Anything that can't be computed is `null`, with the reason listed under `undefined`: for example, a factor that is constant because its volatility is zero, a single path, or a one-year horizon. Diagnostics describe the paths only; they contain no default or loss statistics.

### 12.8 Evaluating paths through V0.3

`credit_engine.paths.evaluate_path(path_set, path_id, financing)` evaluates one path; `evaluate_paths(path_set, financing, path_ids=None)` evaluates a batch, with full verification before and after. From the command line, use `python simulate.py evaluate`. Each evaluation:
- rebuilds the path's V0.3 operating path;
- runs it through `run_structure` with the given financing block (from `assumptions.json`, or an alternative such as `examples/financing_unitranche.json`);
- enforces the V0.3 cash and debt reconciliation (it raises if a check fails);
- returns the V0.3 result, including recovery fields if that path defaults.

This is **single-path evaluation only**. Results are subject to V0.3 conventions and open issues F1–F7 (for example, no tax loss carryforwards, and face-value recovery in the default year). They are not risk estimates.

### 12.9 Command line

```
python simulate.py generate --settings examples/simulation_example.json --output outputs/paths/base_1000 \
       [--assumptions assumptions.json] [--paths N] [--seed S] [--overwrite]
python simulate.py evaluate --path-set outputs/paths/base_1000 --path-id P000001 \
       [--financing assumptions.json] [--output DIR]
python benchmarks/benchmark_paths.py [--sizes 100 1000 10000] [--output FILE]
```

Measured benchmark results are in docs/BENCHMARKS.md.

### 12.10 Derived path sets and comparison kinds (V0.5.4)

`derive_path_set(path_set, changes, reason, analyst)` (`credit_engine/paths/derive.py`) reuses a verified path set's arrays when only economic inputs that do **not** enter path generation change: `company.opening_cash`, `company.minimum_cash`, `company.tax_loss_carryforward`, `scenario.recovery` and `scenario.market.refinancing`. Anything else is refused. Before building, it proves the generation inputs are identical (opening revenue, settings including seed and path count, and anchors re-derived from the new inputs). The derived set keeps the parent's path-set fingerprint (byte-identical arrays), gets a new input fingerprint and stores `lineage` = {parent input and path-set fingerprints, changes, reason, analyst, parent lineage}. It is then verified in full like any path set, and lineage consistency is checked on every construction and load. Nothing is regenerated silently; the parent is not modified.

`classify_comparison(a, b)` (`credit_engine/risk/compare.py`) refuses to pair outcome sets on different arrays and otherwise labels the comparison `pure_contract` (same economic inputs, different terms), `contract_and_economic_input`, `economic_input` or `identical`. Paired comparison statistics are V0.6 (not approved).

## 13. Contract layer (V042-CONTRACTS)

The contract schema (`credit_engine/contracts/`, reference: docs/CONTRACT_SCHEMA.md) is an **interface**, not new financial methodology. It changes no calculation.

- **Equivalence.** For supported terms, `contract_to_financing` produces the V0.3 financing block field for field, and the engine runs unchanged. `forecast_contract` and `evaluate_contract_path` give results identical to `forecast` and `evaluate_path`: all rows and facility rows are equal, not merely close. Tests cover every shipped scenario for the shipped, unitranche and V0.2 example structures, 25 stochastic paths under two structures, and 150 random structures.
- **Supported terms** are those the engine already executes: cash-pay interest, term-loan scheduled PIK, the scenario reference rate, floors, amortisation, commitment fees, sweeps, maturity funding, replacements and lender participation.
- **Represented but refused** (never approximated): revolver PIK (R1); toggle, within-commitment, outside-commitment and cash-fallback PIK (docs/PIK_POLICIES_SPEC.md, decisions K1–K7); other benchmarks; origination and amendment fees; borrowing bases, old-style `draw_stop_conditions`, mandatory-prepayment or unspecified deficiency treatments, liquidity draw stops and renewal of restricted revolvers (outside the approved F2 scope; `limit_schedule` and `metric_draw_stop` in schema `V05-CONTRACT-2` ARE executed, §3.2); sweep step-downs; amendment versions (V0.8); and open material missing, ambiguous or unsupported issues.
- **Covenants** are represented but not executed (V0.7 at the earliest). Evaluating a contract with covenants requires an explicit acknowledgement (the literal boolean True), which is recorded in the trace. A run that leaves out a contractual covenant, or relies on an acknowledged but unresolved dependency, is labelled `partial_contract_illustration` (C7): it is not a complete contract-sensitive underwriting result. Sub-annual tests and cure periods under a year are reported as not representable by the annual engine.
- **Change requests** alter only `/terms`. Operating forecasts, scenarios and saved path sets are out of reach. A change to funded debt raises an explicit sources-and-uses dependency and does not alter opening cash. Execution then requires acknowledging the dependency.
- **Fail-closed coverage.** The adapter refuses any term it does not execute, rather than ignoring it (V042-R01). Facility order is an explicit term, `/terms/facility_order`, and is audited in every change (V042-R02).
- **Traceability.** Each contract evaluation returns a trace linking contract id and version, the terms, version and provenance fingerprints, the engine model version, and either the economic-input fingerprint or the path methodology version and path-set fingerprints.
- Execution design for covenants, rights and interventions: docs/CONTRACT_EXECUTION_ARCHITECTURE.md (proposal).

## 14. Credit risk aggregation (V05-RISK)

Code: `credit_engine/risk/` (outcomes, outcome_set, aggregate, uncertainty, report, compare, discount). CLI: `python simulate.py risk`. Every result is **model-implied, uncalibrated and horizon-limited**: a simulated frequency under stated synthetic assumptions, not a probability of default, a rating or a forecast.

### 14.0 Pipeline and definitions (V0.5.0–V0.5.1)

1. `evaluate_contract_outcomes(path_set, contract_version, acknowledgements)` runs every path of a **verified** path set through the contract execution gate (§13) and the V0.3 engine, and extracts one `PathOutcome` per path (`outcomes.py`, a pure function of the engine rows; nothing is re-estimated). The result is an immutable, fingerprinted `OutcomeSet` carrying the contract trace, economic-input, path-set, methodology and decision records.
2. `summarize_risk(outcomes, settings)` aggregates.

Per path: **default** = first payment or maturity proxy default (no covenant defaults before V0.7; the path stops there; no cures). **EAD** = drawn principal (incl. capitalised PIK and unpaid principal) + unpaid cash interest and fees at the default year-end; undrawn commitments are not exposure. **Nominal claim loss** = EAD − recovery; **principal loss** applies recoveries to principal first. Lender amounts = lender share × facility amounts; a lender repaid before the default has no exposure, and participation in a replacement facility is a new investment.

With N paths, D = paths with a borrower default by the horizon T (zero-EAD defaults included) and E = paths where the lender is exposed at the default:

```
annual default frequency   d_t  = #{default in t} / N        cumulative PD_t = #{default by t} / N
conditional annual rate    h_t  = #{default in t} / #{no default before t}      (borrower only)
conditional EAD            Σ_D EAD / |D|
exposure-weighted LGD      Σ_D loss / Σ_D EAD         simple mean LGD (transparency only)
expected loss (primary)    EL = Σ_all paths loss / N  = PD_T × conditional EAD × LGD_EW
```

The identity is checked (relative tolerance 1e-10) whenever total default exposure > 0. Lender metrics are reported on D and on E, with loss-positive events counted separately. Undefined statistics are `{value: null, reason: code}`, never 0. Lender hazard is deferred (the annual engine cannot place intra-year exits and entries). Results are also broken down by facility, by original vs replacement cohort, and by lender exit and repayment.

**Uncertainty** (sampling uncertainty given the assumptions only): Wilson intervals for frequencies (with the zero-default upper bound), Monte Carlo standard errors, a seeded bootstrap by path on the reserved random stream (SeedSequence spawn key 2), percentile intervals flagged when there are few events or a zero-width interval, convergence (running estimates and batch means) and rare-event warnings. A zero-volatility path set is reported as a deterministic result, not a sample. No adaptive stopping, importance sampling or calibration.

**Scope.** A run that leaves out a contractual covenant or relies on an acknowledged but unresolved economic dependency is a `partial_contract_illustration` and its summary carries a prominent notice (C7). A dependency counts as resolved only for the exact economic inputs it was resolved for (§13, V0.5.4). Each summary records the fingerprints of the contract version, terms, provenance, economic inputs, path-set inputs and arrays, outcomes and risk settings, plus the decisions and open conventions in force (F3–F5, F7, K1–K7).

**Comparisons.** Paired comparisons use identical verified arrays; `classify_comparison` distinguishes pure-contract from economic-input changes (§12.10).

### 14.1 Optional discounted economic loss (decision F6, V0.5.5; `credit_engine/risk/discount.py`)

Nominal expected loss remains the **primary** measure. `summarize_risk(outcomes, {"economic_loss": {"recovery_delay_years": δ, "discount_rate": r}})` adds an economic view. δ ≥ 0 and the fixed annual rate 0 ≤ r ≤ 1 are analyst assumptions, not calibrated or market data. For each path with a borrower default in year τ, with EAD and nominal recovery R unchanged from the recovery waterfall:

```
PV recovery at default          R_PV = R / (1 + r)^δ
economic loss at default        L_D  = EAD − R_PV            (≥ nominal loss EAD − R)
PV at the analysis date (t = 0) L_0  = L_D / (1 + r)^τ
economic LGD (exposure-weighted) = Σ_D L_D / Σ_D EAD
expected economic loss at default = Σ L_D / N = PD × conditional EAD × economic LGD   (checked)
expected PV economic loss         = Σ L_0 / N
```

The same formulas apply to the lender's share. **No double counting:** EAD contains only unpaid interest accrued before the default year-end, and no post-default interest is added, so discounting is the only allowance for the workout period. One recovery date per default and one fixed rate: dated recovery cash flows and floating contractual discount rates are deferred (needed for lender IRR, V0.9). Hand example: EAD 100, R 60, δ 2, r 10% → R_PV 49.587, L_D 50.413 (economic LGD 50.41% vs nominal 40%); default at τ = 3 → L_0 = 37.88.

**Outcome boundary (V05-R03 and Block 4).** Every OutcomeSet construction and load runs fail-closed semantic checks before hashing:
- structure: non-empty set, canonical ordered ids, supported versions;
- timing: default timing and censoring at the horizon;
- amounts: finite and non-negative; claim loss = EAD − recovery at path, facility and lender levels; lender amounts = share × facility amounts; facility totals equal path totals;
- recovery waterfall: recovery ≤ distributable value, with equality when there is a loss;
- lender exit, replacement entry and funding derived from the facilities;
- facility cohort, created and closed years consistent; no exposure on a repaid facility;
- set level: lender opening exposure equals the metadata, and contractual facility attributes are identical across paths.
- **existing recovery identities (V05-R03b):** per facility, principal at default ≤ EAD, recovery ≤ EAD, and principal loss = max(0, principal at default − recovery) (principal first). Facility recoveries must equal the absolute-priority / pro-rata allocation of the recorded distributable value (`facilities.allocate`, as used by `recovery.distribute`). Opening borrower and lender exposure must be finite and non-negative, with borrower ≥ lender (the EL% denominators). These are checks of the existing waterfall, not a new recovery model.

Hashes do not authenticate where a file came from. Adversarial validation: docs/V05_ADVERSARIAL_VALIDATION.md. Paired-comparison design (not implemented): docs/V06_COMPARISON_PROPOSAL.md.

## 15. Paired contract comparisons and attribution (V06-COMPARE)

Code: `credit_engine/comparison/` (basis, paired, uncertainty, attribution, output). CLI: `python simulate.py compare`. Demo: `examples/compare/demo.py`. Decisions V6-D1–D11 (DECISIONS.md). Every result is **model-implied, uncalibrated and horizon-limited**. A paired difference is the model's response to a change in terms under synthetic assumptions, not a forecast of real-world risk reduction.

**Basis (V0.6.0; V6-D4, V6-D6).**
- A baseline and K ≥ 1 alternatives are compared on the **same verified paths**. Each pair must pass the V0.5 pairing rules: identical arrays and ordered path ids; identical outcome, risk, engine and path methodology versions, horizon and N; equal path-set input fingerprints when economic inputs are equal, and recorded derivation lineage when they differ. Every refusal reason is listed.
- Each alternative is classified as `pure_contract`, `contract_and_economic_input`, `economic_input` or `identical`. Only a pure contractual change of the **same contract id** is eligible for attribution. A different contract id is a competing structure: total difference only.
- If any side is a partial-contract illustration, the whole comparison is labelled partial and keeps every side's limitations.
- Risk settings are applied identically to all sides within one run.

**Paired estimators and migration (V0.6.1; V6-D8: lender first, borrower alongside).** With d_i = L_i^B − L_i^A on the shared paths:
- ΔEL = mean(d) and must equal EL_B − EL_A from the V0.5 aggregates (relative 1e-12, else an internal error).
- ΔPD = (n01 − n10)/N from the borrower migration table: n00 common survivors, n01 new defaults, n10 avoided defaults, n11 common defaults. Common defaults are split by timing (earlier, same year, later; year-shift histogram) and by type change.
- Separate migration tables cover lender exposure at default and lender loss-positive events.
- Δ conditional EAD and Δ LGD_EW are differences of the V0.5 ratio estimators, null with a reason if either side is undefined. They are not path-paired, because the default sets differ.
- Optional F6 economic-loss differences are given only under one shared F6 setting, reconciled to the V0.5 economic-loss results.

**Decompositions (V0.6.2).** Two exact views, kept distinctly labelled:
- **Path level (primary):** ΔEL = new-default effect + avoided-default effect + common-default severity effect. Severity splits exactly into an exposure effect (EAD^B − EAD^A)(ℓ^A + ℓ^B)/2 and an LGD effect (ℓ^B − ℓ^A)(EAD^A + EAD^B)/2, with ℓ = L/EAD. Where EAD = 0, ℓ = 0 is an internal convention only (never an observed LGD); such paths are counted and disclosed.
- **Portfolio Shapley (secondary):** EL = PD × conditional EAD × LGD_EW on each side, split by the Shapley rule over all 6 orderings. Null with a reason if either side has no defaults or zero exposure.
- The two views answer different questions and can have opposite signs (reference R1).

**Uncertainty (V0.6.3).** Sampling uncertainty only; no calibration or adaptive stopping.
- **ΔEL (V6-D2):** paired SE = sd(d)/√N, with the hypothetical independent-sample SE and the correlation alongside. The normal interval is given only when ≥ 20 paths change materially (|d_i| > 1e-9 USD m); otherwise it is flagged `unreliable_few_changed_paths`. Zero observed differences are not proof of zero effect.
- **ΔPD and other paired frequencies (V6-D3):** Newcombe (1998) method 10. With table r (both), s (alternative only), t (baseline only), u (neither); p1 = (r+s)/N, p2 = (r+t)/N; Wilson limits (l1,u1), (l2,u2):
  - φ = 0 if any margin is 0; otherwise φ = C/√((r+s)(t+u)(r+t)(s+u)), with B = ru − st and C = B − N/2 if B > N/2, 0 if 0 ≤ B ≤ N/2, B if B < 0.
  - lower = D − √((p1−l1)² − 2φ(p1−l1)(u2−p2) + (u2−p2)²); upper = D + √((p2−l2)² − 2φ(p2−l2)(u1−p1) + (u1−p1)²).
  - It reproduces published values (CAMIS 20/15/6/5 → 0.002602 to 0.369943; ratesci 1/1/7/12 → −0.5069 to −0.0256).
- **Paired bootstrap (V6-D5):** `risk.uncertainty.bootstrap_index_chunks` (spawn key 2), with the same indices applied to the baseline and every alternative, so the marginals equal the V0.5 bootstrap. A zero width is flagged.
- **Multiple alternatives (V6-D7):** marginal intervals, disclosed as not simultaneous. Optional Bonferroni over the family of K alternative-vs-baseline comparisons of one statistic.
- **Tail (V6-D9):** the mean of the k = ⌈0.01 N⌉ largest d_i. This is value-based, so ties don't matter. It is flagged when fewer than max(k, 20) paths increase. Descriptive only: not capital, a calibrated expected shortfall or a limit.
- **Special cases (correction cycle 1, V06-R03).** Three states are kept apart in every uncertainty output (paired means, frequencies, incremental-loss distribution, bootstrap):
  - *identical configuration* (same terms and economic inputs): every difference is zero **by construction**; sampling intervals, the Wilson interval for the probability of an increase and the bootstrap intervals are not computed (`identical_comparison`);
  - *deterministic sample* (zero volatility for every stochastic factor): the difference is known, not estimated; sampling intervals are suppressed (`deterministic_sample`) even when the loss change is nonzero;
  - *stochastic sample* (including one in which no path happens to change): sampling uncertainty is kept and flagged. `unreliable_few_changed_paths` (< 20 changed paths, applies to the mean, quantiles and bootstrap), `unreliable_rare_increases` (< 20 loss increases, applies to the probability of an increase), `unreliable_insufficient_loss_increases` (tail), `single_path_sample`, `zero_observed_differences_not_proof_of_zero_effect` and `zero_width_interval_not_certainty` (normal interval of zero width because every path differs by the same constant). A zero-width bootstrap interval on a stochastic sample keeps `zero_width_not_certainty`. Zero observed differences never establish a zero population difference.
  The shared-index bootstrap and the Newcombe interval are unchanged; an identical alternative in a multi-alternative run reports a structural zero and does not alter the indices used for the others.

**Attribution (V0.6.4; V6-D1, V6-D10, V6-D11).**
- **Change groups:** a single change, or several dependent changes grouped with explicit documentation. Groups must change disjoint terms, so that application commutes; `replace_structure` is attributable only alone; only origination changes are attributable.
- **Subsets:** each subset is built from the baseline through `apply_change` in canonical group order and evaluated through `evaluate_contract_outcomes` on the same verified paths, cached by a complete evaluation fingerprint (terms, path-set inputs, arrays, acknowledgements).
- **Infeasible subsets** (invalid contract, unsupported term, unresolved economic dependency; dependency acknowledgements are never accepted here) are reported and never skipped or substituted. A dependent change may be grouped with its resolution: inside a group, a `resolve_dependency` with no explicit id binds to the dependency raised by the change immediately before it.
- **Results:** total (the full set must reproduce the alternative's terms fingerprint), one-at-a-time effects, the interaction residual (total − Σ OAT), pairwise interactions, and a sequential increment shown as an order-dependent illustration only.
- **Exact Shapley** for K ≤ 6 when every subset is feasible: efficiency is checked path by path, and symmetry and null change hold by construction. For K > 6: OAT plus residual; pairwise only within `max_evaluations` (default 64).
- **Uncertainty:** every component is a linear combination of per-path losses, so it gets a paired SE and the V6-D2 interval rule.
- **Interactions:** no change is ever labelled isolated. A small interaction does not prove independence, and higher-order interactions may exist.

**Attribution evaluation integrity and binding (correction cycle 1; V06-R01, V06-R02).**
- *Execution gate per subset.* Every subset is built as its own contract version and passes the execution gate (`execution_problems`, dependencies **never** acknowledged) against the path set's economic inputs before any evaluation is reused. A dependency resolution is part of the version, not of the terms, so two subsets with identical terms but different resolution state are different evaluations.
- *Evaluation identity.* The evaluation cache key is the complete version fingerprint (terms, dependency resolutions, provenance) with the terms fingerprint, the economic-input fingerprint, the path-set input and array fingerprints, covenant and dependency acknowledgements, engine, risk and path methodology versions. A reused evaluation is checked against its version, economic inputs and paths; a mismatch is an error, never silently accepted.
- *The full change set reproduces the alternative.* Same contract id, same terms fingerprint, executable without acknowledgements on its own, same evaluation scope and the same resolved economic dependencies (kind, method, documented assumption). Version provenance of the generated subset version may legitimately differ from a separately built alternative, so semantic identity is used instead.
- *Binding.* `attribute()` returns format `V06-ATTRIBUTION-1` with a `basis` (versions, path-set fingerprints, seed, economic inputs, acknowledgements, attribution-relevant settings, change-group fingerprint, baseline and alternative contract identity, execution-basis digests and fingerprints of the per-path outcomes) and its own fingerprint. `compare_outcomes` attaches an attribution only when every element matches the comparison it is attached to **and** the lender and borrower attribution totals reproduce the reported ΔEL; every mismatch is listed in a `ComparisonRefused`. This prevents accidental composition errors (another loan, seed, economic case, alternative, settings or a swapped baseline and alternative) and detects edited results; it is not authentication, and a deliberately rewritten file with a recomputed fingerprint is outside the protection.

**Change-group conflict detection (correction cycle 2; V06-R04).** Groups must change disjoint terms so that application order cannot matter (V6-D1). The guard no longer relies on the net before/after difference of a group. It takes the typed write target of EVERY change request in every group (`write_target`): `set_facility_term` writes its field path, `set_interest_provision` the whole `interest` block, covenant operations the covenant (and `threshold`), `replace_structure` the whole contract; a missing or malformed identifier widens the target to its parent. Two groups conflict when any pair of targets is equal or one is a parent of the other, whatever the intermediate edits (a change that is later restored still counts), and including groups that are infeasible on their own. `resolve_dependency` is a metadata operation with no write target, so documented dependency resolutions do not conflict with disjoint terms. A conflict is refused; the remedy is to combine the overlapping changes into one explicitly documented group, whose internal order is then part of the documented change. The net-difference check is kept as a second guard. Disjoint groups, economic dependency resolution and infeasible-subset reporting are unchanged.

**Output (V0.6.5).** `V06-COMPARISON-1` JSON (`output.py` docstring), with lender-first metrics, migration, decompositions, uncertainty, incremental-loss distributions, optional economic loss and attribution, bootstrap, decision records and its own fingerprint. Save and load verify format, methodology version and fingerprint. Consumers (future dashboard or agent) display these numbers and never compute them.

**Validation (V0.6.6).** See docs/V06_VALIDATION.md.

**Known limitation.** A change request cannot move a `V042-CONTRACT-1` document to `V05-CONTRACT-2`, so V0.5 availability types can only be introduced into contracts that are already V2 (contract-layer behaviour, unchanged).

## 16. Subannual foundations (V065-TIME tranche I: T0–T2)

Approved 2026-12-13 (DECISIONS.md: TD1–TD7, TD13, TD16, TD17, TD23, TD24, TD33, TD34, TD36, TD38). Design: docs/V065_TIME_ARCHITECTURE_PROPOSAL.md. Package: `credit_engine/timing/` (standard library only). **No debt mechanic is executed on a subannual grid**: the dated debt engine is tranche II, which is not approved. The annual engine does not import this package and is unchanged.

### 16.1 Calendar, periods and day counts (T0, `calendar.py`)

- Calendar days only; no business-day or holiday calendar (TD23).
- Periods are half-open `[start, end)` (TD34): a period owns the days start … end−1; a balance funded on D accrues for D, a balance repaid on D does not; a payment on E belongs to the next period.
- Two separate questions: **calendar coverage** (which actual days are owned; additive, checked by `coverage_problems`) and **contractual day-count arithmetic** (the fraction a convention gives one date pair). 30/360 fractions are not additive across splits (Bond Basis 29 Jan→31 Jan + 31 Jan→1 Feb = 3/360, but 29 Jan→1 Feb = 2/360), so every contractual date pair is evaluated on its own.
- Named day counts (TD13): ACT/360, ACT/365F, 30E/360 ISDA (2006 §4.16(h); the termination date must be passed explicitly — the last day of February is 30 unless it is the termination date), 30/360 Bond Basis (§4.16(f)). "30/360", "30E/360", "ACT/365" and "ACT/ACT" do not name an exact variant and are refused. All fractions are exact `Fraction`s.
- Schedules are generated from an anchor (each date computed from the anchor, no drift), with an end-of-month or same-day roll and declared first and final stubs (`none`, `short`, `long`); an undeclared stub is refused.
- Accounting grids of 1, 3, 6 or 12 months tile each fiscal year (fiscal year labelled by the calendar year in which it ends), with first and final stubs. Investment years run from closing-date anniversaries (29 February → 28 February).
- Discount year fraction for future recoveries: ACT/365F, independent of any loan day count (function only).

### 16.2 Contract timing terms and the fail-closed gate (T1, `contract_time.py`, `time_grid.py`)

- **V065-CONTRACT-3** timing terms are a separate immutable document bound to exactly one base contract version by its version fingerprint (and contract id; every base facility must have terms; no extra facilities). The base contract schema, its normalization, its fingerprints and legacy execution are untouched; the legacy validator refuses a timing document; no change request can add timing terms (there is no migration path).
- Terms represented: funding and maturity dates, named day count, interest/fee/amortisation schedules (frequency, anchor, roll, stubs), rate-reset frequency, reporting frequency and lag, PIK capitalisation, contract-stated pre-history values, event order, accepted analyst conventions.
- Dispositions: `contractual`; `accepted_convention` (a missing term supplied by an explicitly accepted analyst convention, which must refine — never override — what the agreement states, is fingerprinted and is listed in `conventions_in_force`); `missing`; `unsupported` (business-day adjustment, holiday calendars); `deferred_data_only` (reset convention and look-back — TD12; PIK capitalisation — TD29; event order — TD18: data only, no semantics).
- `assess_timing` returns `representation_complete` only when nothing is missing or unsupported and the grid is adequate; with problems it raises a refusal unless the literal `True` acknowledges a `partial_contract_illustration`. Malformed documents can never be acknowledged. **The assessment is never executable** (`subannual_executable` is always False; `require_subannual_execution` always raises).
- Grid adequacy (TD3) covers every clock derivable from the timing terms and the bound base contract: interest, fee and amortisation schedules; PIK capitalisation (on the interest dates, or on its own schedule when the rule — stated or accepted by convention — is `schedule`, whose fields are then required); funding and maturity dates; rate-reset **observation dates** (period start for in-advance, period end for in-arrears, minus the look-back; when the reset frequency differs from the interest periods the dates cannot be derived before TD12 and the terms are refused); reporting **measurement dates** (fiscal-period ends) and **release dates** (measurement date + reporting lag); cash-sweep measurement and payment dates (`cash_sweep` timing block, required when the base contract has an active sweep; semantics deferred to TD28, data only); and operating-input granularity. The grid must be at least as fine as each periodic clock and divide its frequency; on a grid coarser than a month every derived date must sit on a period boundary or the last day of a period (so quarterly statements released 45 days after quarter-end make a quarterly ledger inadequate). Restricted borrowing availability (`limit_schedule`, `metric_draw_stop`) has no approved subannual observation clock (TD26–TD27 deferred) and is refused, or reported in an acknowledged partial illustration.
- Funding dates must equal the closing date (delayed funding is not representable). Differences between dated maturities and the annual base contract's `maturity_year` are reported as informational legacy-mapping notes; nothing is reconciled automatically.
- The optional **time_grid** block (V065-TIME-GRID-1) is separate from the V0.3 assumptions; legacy economic inputs and fingerprints are unchanged (a combined fingerprint binds both). The legacy validator refuses an assumptions object containing `time_grid`. Only `accrual_convention = start_inclusive_end_exclusive` and `tax_payment_timing = fiscal_year_end` are accepted; tax instalment schemes are refused (TD16).

- Identity (review TI-R01): timing documents, time grids and base terms are stored as canonical JSON text and every read returns a fresh copy, so neither the caller's input nor anything returned can alter them. `ContractTiming.combined_fingerprint` binds the timing fingerprint to the base contract's version and terms fingerprints; `verify(base_version)` refuses another version. `TimingAssessment` is immutable (tuples, read-only basis) and its fingerprint covers status, problems, missing/unsupported/deferred terms, conventions, adequacy reasons and its basis (timing, base, grid, acknowledgement); `verify(timing, grid)` refuses other inputs.

### 16.3 Operating allocation (T2, `operating.py`)

- Annual operating forecasts remain the foundation. Forecast year 1 is the fiscal year containing the closing date; annual values always refer to the **full** fiscal year.
- Flows: owned flow of month m = annual value × w_m × o_m, where w_m is the month's weight (default day-weighted, days_m / days in the fiscal year; TD4) and o_m the owned fraction of the month (owned days / days in month for the closing or horizon month). The stub's day fraction is never applied a second time (TD33).
- Analyst inputs (TD5): monthly or quarterly seasonality (quarterly split by day inside the quarter) for revenue, maintenance capex, growth capex, working-capital investment and other operating cash costs; explicit monthly forecasts as a `shape_anchor` (shape only) or `reconciled_values` (used as given); a monthly EBITDA-margin profile; a working-capital stock profile (month-end deviations that close each fiscal year at zero). Anything that does not reconcile with the annual assumption (relative 1e-9) is rejected, never rescaled (TD6). Tax D&A is allocated by day.
- EBITDA = margin × revenue per month (constant annual margin unless a reconciled profile is given).
- Stocks (opening cash, minimum cash) are carried, not allocated.
- The allocation is financing-independent and immutable, so it may be shared across structures (`shareable_components()` contains no taxes). Its fingerprint covers every financially material value: monthly records, fiscal-year records (fiscal-year mapping, stub kinds, full-year annual values, owned totals and shares, annual cash tax rates, margins), carried cash stocks, conventions and basis (time-grid fingerprint, fiscal year-end month, fiscal years, economic inputs when known). `basis` and `carried_stocks` are read-only; `verify(time_grid)` re-derives the fingerprint and requires the allocation's own grid and exact day coverage of its span.
- Aggregation to ledger periods first verifies the allocation against the given grid (a different grid — longer horizon, other ledger, other conventions — is refused, never filled with zero rows) and requires each ledger period to be covered exactly; it is refused when operating inputs are finer than the grid, unless acknowledged as a partial illustration.

### 16.4 History and trailing measures (T2, `history.py`; TD7, TD36)

- Historical observations (actual pre-closing statements: metric, window, value, availability date) are kept separate from forecast anchors. Windows must end on or before closing, may not overlap for one metric, and must be available no earlier than their end.
- A trailing measure is defined only when its window is covered exactly: pre-closing days by history lying wholly inside the window, post-closing days by allocated records lying wholly inside it. Straddling pieces are never split (no interpolation) and gaps are never filled (no annualisation). Otherwise, in order: an exactly matching contract-stated value; an exactly matching, explicitly accepted and labelled analyst fallback; else **undefined** with a reason code (`insufficient_history`, `history_granularity_mismatch`, `post_closing_window_not_on_record_boundary`, `window_beyond_horizon`). An undefined measure has no value and raises if used as a number or truth value. The latest availability date of the history used is recorded for the (tranche II) release channel.

### 16.5 Annual taxes with supplied financing deductions (T2, `taxes.py`; TD16, TD17, TD33, TD38)

- Opening vintages (TI-R02b): the public boundary enforces the existing F1 contract unchanged: with expiry n (1..100) generated years are in -100..0, unique, oldest first, and not expired (g + n >= 1); indefinite carryforward is exactly one (0, balance) vintage; legacy mode has none. Noncanonical order is rejected, not normalized (`build_tax_loss` already sorts).
- F1 is applied unchanged per fiscal year: taxable income = owned EBITDA − owned other operating cash costs − owned tax D&A − financing deductions. Intra-year income and losses net within the fiscal year. The NOL limit is the configured percentage of the fiscal year's actual positive taxable income — for a stub year, its owned income, with no further proration.
- Financing deductions (interest, fees, PIK) are **supplied** for every owned fiscal year as fixed inputs; no defaults. Every call validates strictly before anything else: keys are integers (not booleans) or `"YYYY"` strings, one entry per fiscal year (aliases such as 2027 and "2027" refused), amounts finite and ≥ 0 (booleans refused), exactly the owned fiscal years; the settings must be a valid `TaxLossSettings`; the allocation must verify against the given time grid. There is **no tax-result cache** (review TI-R02): tax results depend on financing and are never shared across structures. A `TaxResult` is immutable and bound to the allocation, time grid, canonical deductions and settings; `verify_for` re-validates its arguments and refuses any difference.
- Taxes are paid once on the last day of each fiscal year ending inside the horizon. A fiscal year cut by the horizon end gets a **noncash horizon tax provision** on its owned taxable income, computed with F1 on a copy of the NOL state. Its finalized NOL movements are zero and its finalized NOL closing equals its opening; the NOL use, generation and expiry the provision assumes are reported only in `provisional_nol_used/generated/expired/closing`. Both roll-forwards are checked (opening − used − expired + generated = closing) and a provision is never paid.
- Vintage expiry counts fiscal years (forecast-year index), so a first stub year counts as one year. This is a synthetic modelling convention, not a tax-law claim; when a stub exists in carryforward mode it must be accepted explicitly (`time_grid.accepted_conventions.stub_year_counts_as_vintage_year = true`) and is disclosed.
- Annual-equivalent check: with closing on a fiscal-year start, whole fiscal years, default weights and the legacy engine's own deductions, allocation totals and taxes reproduce the legacy annual results (tests).

### 16.6 Validation

`tests/test_timing_calendar.py`, `test_timing_contract.py`, `test_timing_operating.py`, `test_timing_reference_cases.py`, `test_timing_review1.py` (review cycle 1: identity, tax validation and provision state, adequacy clocks, 8 further planted defects): independent day-by-day and formula references (exact Fractions), randomized schedules, grids, allocations and tax reconciliation, the tranche I portions of reference cases T1, T2, T4, T5, T8d, T9, T11, adversarial timing documents, and 11 planted defects that the reference checks must detect.

## 17. Dated engine (V065-TIME tranche II: T3, T4a, T4b)

Approved 2026-12-13 (DECISIONS.md: TD8–TD12, TD14, TD15, TD18, TD19, TD26–TD29, TD35, TD39). Package `credit_engine/timing/`. The annual engine is unchanged and remains the stable fallback; nothing here alters an annual path, a legacy result or a legacy fingerprint. Synthetic data only; simulated frequencies are not calibrated ratings.

### 17.1 Intra-year stochastic paths (T3, `subannual_paths.py`, `projection.py`, `feed.py`; TD8–TD11, TD39)

- **What is preserved.** A `SubannualPathSet` (`V065-PATHS-1`) is bound to one saved, verified annual path set (V04-PATHS-1) and one time grid by fingerprint. The annual revenue, EBITDA margin and reference rate of every path and fiscal year are read from the parent and reproduced exactly by the monthly values (tolerance 1e-12 relative). Streams 0–2 and the annual generator are untouched; intra-year draws use an independent stream (spawn key 3). The fiscal year with forecast-year index *t* uses the parent's year *t*.
- **Latent process (TD9, TD10).** Per path, fiscal year and fiscal month m = 1..12, three standard normal innovations are correlated with the intra-year correlation C_I (`u_m = L e_m`, L L^T = C_I) and made persistent within the year: `Z_1 = u_1`, `Z_m = φ_I Z_{m−1} + √(1−φ_I²) u_m` (unit variance). Each fiscal year's latent vector is independent of every other year's; the annual persistence is untouched because annual values are unchanged. The latent scales σ_I are analyst inputs in the units of the quantity they perturb (share of annual revenue per month; margin points; rate points) and are **never** derived from annual volatility (no σ/√12). Default: all σ_I = 0. C_I is an analyst matrix or the disclosed default `annual_default` (the parent's annual correlation).
- **Revenue (TD8, R-B).** Target `v = w + σ_R Z_R` over months with positive analyst weight w (the T2 revenue weights: monthly or quarterly seasonality, shape-anchor monthly forecasts, or day weights). Realized shares `s` = Euclidean projection of v onto the simplex {s ≥ 0, Σ s = 1} (sort-and-threshold algorithm; deterministic). Monthly revenue = annual revenue × s. Zero-weight months are excluded and stay exactly 0. While no share hits zero, s = w + (σ_R Z_R − mean) so E[s] = w; when the non-negativity constraint binds, the mean is distorted, which is reported.
- **EBITDA margin (TD11).** Target `v_m = M_t + d_m + σ_M Z_M` (d: optional deterministic seasonal deviation, a shape anchor that is re-projected on every path). Realized margins = least-squares projection `x = clip(v − λ a, lower, upper)` with the parent's **hard** margin bounds and the exact constraint Σ a_m x_m = M_t, where a = the path's realized monthly revenue shares. So Σ_m EBITDA_m = M_t × R_t exactly. Months with zero revenue have zero weight, do not enter the constraint, have EBITDA exactly 0 and an **undefined** margin (NaN, never 0). A zero-revenue fiscal year has zero EBITDA and undefined margins.
- **Reference rate (TD11, TD39).** Target `v_m = r_t + σ_r Z_r`; realized monthly rates = the same projection with the hard rate bounds and weights a = calendar-day shares of the **full** fiscal year (leap years included). The day-weighted average over the full fiscal year equals the annual value exactly, also for stub years (the annual value is the full fiscal-year anchor; owned interest uses only owned dates).
- **Projection algorithm and feasibility.** g(λ) = Σ a clip(v − λa) is continuous and non-increasing, so λ is found by bisection (200 steps) on a bracket where g runs from the upper to the lower bound, followed by one exact step on the final linear piece. Feasible if and only if lower ≤ annual value ≤ upper (guaranteed by the parent's annual clipping); otherwise the input is **refused**, never relaxed and never redrawn. A result that does not reproduce the aggregate to 1e-12 relative is refused. Optional narrower `diagnostic_bands` only count exceedances.
- **Anchors versus fixed values.** Every factor is a deterministic shape anchor scaled by the annual shock; σ_I > 0 adds intra-year perturbation (`factor_modes` records which). T2 `reconciled_values` revenue forecasts and `margin_profile` cannot be fixed realised values when annual shocks scale them, so they are refused (declare a shape anchor / use `margin_seasonal_deviation`).
- **Zero intra-year volatility** reproduces the T2 deterministic allocation of each path's annual values (shares = w, margins = M_t, rates = r_t).
- **Other operating flows** (capex, working capital, other cash costs, tax D&A) are the T2 deterministic allocations of the path's annual values; only revenue, EBITDA and the reference rate carry intra-year dispersion.
- **Latent versus realized.** After projection the covariance is singular (one degree of freedom per factor and year removed), edge months differ, and realized within-year autocorrelations and cross-correlations differ from φ_I and C_I. `diagnostics()` reports them separately from the latent parameters, with projection distortion (share bias, months at zero share or at a bound), undefined-margin months and aggregation errors. Deviation moments are simple (unweighted) monthly statistics.
- **Integrity and reuse.** Every `SubannualPathSet` is fully verified in its constructor: parent and grid binding, layout, normalized settings, shapes and dtypes, and every array re-derived from the parent's annual arrays, the stored innovations and the settings (relative tolerance 1e-12). Arrays are stored on immutable bytes. `save`/`load` use a manifest with file hashes and fail closed. Saved sets are the common random numbers for every contract structure; pairing never relies on regeneration (regeneration is guaranteed only in the same environment).
- **Feeds.** `path_feed` returns the per-path `PathFeed` the dated engine reads: a T2 `OperatingAllocation` with revenue and EBITDA replaced by the path's monthly values × owned fraction, and one monthly reference-rate path (a rate observed on date d is the value of d's month). `scenario_feed` is the deterministic equivalent (annual rate in every month). Feeds contain nothing that depends on financing.

### 17.2 Dated term-loan ledger (T4a, `ledger.py`; TD12, TD14, TD15, TD18, TD19, TD29, TD35)

- **Inputs.** A base contract version and its V065-CONTRACT-3 timing terms, prepared on one time grid as a `DatedContract`; one `PathFeed` (T3); the unchanged F1 tax settings; the scenario refinancing market. Preparation fails closed: the timing gate must report `representation_complete`; the base contract must pass the existing executability checks (covenants and open dependencies only with the existing acknowledgements, labelled partial); every analyst convention the engine needs must be accepted explicitly by name (`phase_order`, `amortization_instalments`, `segment_allocation_30_360`), with who accepted it and why; all are listed in `conventions_in_force` and fingerprinted. In T4a, revolvers, sweeps and maturities needing refinancing are refused (T4b).
- **Phases on each event date** (closing, every contractual date, fiscal-year starts and last days, ledger boundaries, reporting measurement dates): accrual for the days since the last event date on the balance outstanding at the end of that date; P1 funding at closing (principal established; company cash is the post-transaction opening cash); P2 operating cash for elapsed owned days at each month's constant daily rate (TD15: no future month funds a current obligation); P3 accrual close; P4 obligations (fiscal-year tax, cash interest, scheduled principal, maturity principal); P5 funding sources (none in T4a); P6 payments from non-negative cash — (0) taxes, (a) cash interest, (b) scheduled principal, then maturity principal from cash above the minimum (the legacy maturity rule; all-or-nothing or partial closing); by repayment priority, pro rata within equal priority, never by input order; P7 PIK capitalization; P8 default checks; P9 snapshots.
- **Accrual (TD14).** Interest periods `[S, E)` come from the contract schedule; interest accrues day by day on the actual balance. ACT conventions use actual days. 30/360 conventions use differences of cumulative contractual fractions from the period start (with the 30E/360 ISDA termination date), so an unchanged balance reproduces the full coupon exactly; any split at a balance change or fiscal-year boundary needs the accepted `segment_allocation_30_360` convention; a negative increment is refused. Every owned day of each facility accrues exactly once (checked).
- **Rates (TD12).** One monthly reference path; the value observed on date d is d's month value. In advance: observation = period start − look-back; in arrears: period end − look-back. A value observed on date d can be used from that date. Cash rate = max(reference, floor) + spread. Any event needing interest whose observation is later than the event (a tax determination, a horizon provision, a default record) is **refused** (`NotYetFixedRefusal`), never filled with a future rate. A first observation before closing is refused (the approved history rules have no reference-rate source). Reset frequency must equal the interest frequency (separate reset schedules are not representable: refused).
- **Amortization.** The annual percentage of the base contract is paid in equal instalments per **regular** amortization period under the accepted `amortization_instalments` convention: instalment = annual % (of the forecast year containing the period's last day) × original principal × frequency / 12, capped at the outstanding principal. Irregular (stub) amortization periods are refused. On the maturity date the remaining principal, including accrued PIK, is the maturity obligation.
- **Scheduled PIK (TD29).** PIK accrues daily on principal at the PIK rate (same day count) into an accrued-PIK line and moves to principal on capitalization dates (P7) — interest payment dates or a stated schedule. On the maturity date accrued PIK joins the maturity principal at P4. It is never counted twice. Cash interest accrues on principal only (accrued, uncapitalized PIK does not bear interest).
- **Taxes with actual financing deductions.** Each fiscal year's financing deduction is the cash interest and PIK accrued for its owned days, read from the ledger; taxes are computed with the unchanged T2 function (`compute_annual_taxes`, F1, stub and horizon-provision rules), so they are structure-specific and never shared. At the horizon the T2 function is re-run on the realized deductions and must reproduce every tax paid.
- **Fiscal year-end settlement (FYE-1; owner-approved 2026-12-14; accepted convention `tax_settlement_timing = first_day_after_fiscal_year_end`).** A completed fiscal year's tax is determined at P4 and paid at P6(0) on the **first calendar day D after the fiscal year**. Its deduction is the financing cost (cash interest, PIK, commitment fees) actually accrued on the owned days through the year's last day L, from balances that existed before D; day L accrues on the balance at the end of L, so a payment, PIK capitalization or draw on L is already reflected. Anything that changes a balance on D (a draw, instalment, sweep, repayment, refinancing or PIK capitalization) accrues from D and belongs to the next fiscal year, so the tax cannot depend on its own funding (no circularity) and no information after the year is read (no look-ahead); each accrual day sits in exactly one fiscal year, and at the horizon the deductions are reconciled to the ledger (no double counting). The convention is required, fingerprinted and recorded in `conventions_in_force`; without it the run is refused. This moves the settlement date by one day from the T2 reference date (`tax_years[].payment_date` still shows the unchanged T2 date; the engine's due and payment dates are `tax_settlements` and the `tax_due`/`tax_paid` events). The legacy annual engine and its tax timing are unchanged, and the `legacy_annual` validation map is unaffected. **Three distinct treatments:** (1) *cash settlement* - a tax due before the horizon end is paid from cash (revolver draws permitted); unpaid cash is a payment default on D (TD19); (2) *finalized liability payable outside the horizon* - a completed fiscal year whose due date D is on or after the horizon end is disclosed in `finalized_tax_liabilities` (fiscal year, amount, due date, deductions used), is not paid in the simulation and is never a default before its due date; (3) *noncash horizon provision* - an incomplete fiscal year (T2 `horizon_provision`) is shown as `horizon_tax_provision`, never as cash. The three sets are disjoint. The earlier refusal (`FiscalYearEndTimingRefusal`) is removed.
- **Defaults (TD19).** An unpaid tax, interest or scheduled-principal obligation after P6 is a payment default dated that day; unpaid maturity principal alone is a maturity default. The record lists the first missed obligation, every unpaid amount, cash after payments and each facility's principal, accrued PIK and accrued cash interest of the open period (through the start of the default date). This is a no-grace model proxy, not a legal event of default, and implies no acceleration. The path stops at the default date (outcomes and recovery are tranche III).
- **Operating cash deficits (TD35).** Negative cash after P2 is flagged as an operating cash deficit (start, peak, cure date). It is not a default by itself, is never used to pay anything, and a later cure is simply the running cash balance turning non-negative (no double counting). Cash below the minimum after payments is a liquidity warning.
- **Live ledger and released snapshots.** Events read live cash and balances. Reported measures exist only as snapshots taken at P9 on reporting measurement dates: debt, cash and LTM EBITDA (T2 trailing-measure rules: allocation, history, contract-stated pre-history or an accepted fallback; otherwise undefined, never 0). A snapshot is released at its availability date (measurement + reporting lag); `released_snapshot(date)` never returns an unreleased one (reference case T13).
- **Same-date ordering diagnostics (TD18).** On request, every date with two or more obligation classes is re-settled under every permutation of (taxes, interest, scheduled principal) — always after P4 and before the default check, so only feasible orders — and measurement dates are compared with a measurement before payments (T14b). Each group is reported `ordering_sensitive` or `ordering_insensitive` with the outcomes; the result uses the accepted convention and says so.
- **Reconciliation (fail closed).** Cash: opening + recognized operating cash − taxes − interest − principal = closing. Debt per facility: funded + PIK capitalized − principal paid = outstanding. Interest paid ≤ due. Recognized operating cash = allocated flows over the horizon. Day coverage per facility. Deductions booked = deductions used for each tax.
- **Annual-equivalent validation configuration** (`phase_map='legacy_annual'`): closing on a fiscal-year start, annual ledger, annual 30/360 interest and amortization dates on fiscal-year starts (a full year is exactly 1), reset in advance, and each fiscal year's tax settled on the first day after it together with that day's annual debt service. For term-loan-only structures without sweeps it reproduces the legacy engine's cash, debt, interest, taxes and NOL to 1e-9 each year, and its default year and type (tests on the base, downside and severe scenarios, with PIK, amortization, tax losses and maturity repaid from cash). Validation only; the default phase map is the dated methodology.
- **No look-ahead (tested).** Changing a later month's operating values (with the annual total fixed) or a later month's reference rate leaves every earlier event and every snapshot released earlier unchanged.

### 17.3 Revolvers, fees, sweeps, maturities and refinancing (T4b, `ledger.py`; TD26–TD28)

- **Revolver draws (TD27).** At P5 on any date with P4 obligations, revolvers are drawn for the obligations payable from cash (taxes, cash interest, fees, scheduled principal) — never for maturity principal, which is funded by refinancing and cash above the minimum (the existing funding rule). Under the accepted policy `revolver_cash_management` (required whenever a revolver exists, because the contract states no draw timing), draws also restore the minimum cash on obligation dates and at ledger-period ends, and cash above the minimum repays drawn revolvers at ledger-period ends when the contract repays from excess cash. Draws use full-commitment availability (`commitment − drawn`) before the revolver's maturity date, by repayment priority then id; restricted availability (F2 limit schedules and draw stops) stays refused by the gate because no approved dated observation rule exists. A draw accrues interest from its date (`[S, E)`). Minimum cash is a liquidity target: a shortfall is a warning, never a default.
- **Commitment fees.** Accrue daily on `commitment − drawn` (end-of-day balances) at the fee rate with the facility's day count, over the contract fee periods; due at each fee period end and paid with interest in P6(a). Fees are financing deductions in the fiscal year in which they accrue.
- **Sweeps (TD28).** Executed only on the contract's sweep payment dates: measurement period ends (fiscal-year-aligned, contract frequency) plus the contract payment lag. A lag of 0 is refused (the measured period includes the measurement day, complete only at its end). Excess cash flow of the measurement period = realized operating cash flow of its days − taxes, interest, fees and scheduled principal settled in it (the existing sweep basis on dated inputs); cash-balance sweeps use cash above the minimum on the payment date. The amount paid is capped at cash above the minimum and is skipped when a mandatory obligation of that day is unpaid or cash is below the minimum — so, under the existing approved basis, a sweep is never an unpaid obligation and never triggers a default. Excess-cash-flow sweeps are labelled mandatory prepayments, cash-balance sweeps voluntary. Optional sweeps are paid after mandatory obligations (P6(c)).
- **Maturity and refinancing (TD26).** On the exact maturity date the outstanding principal (with accrued PIK) is due (P4). Refinancing capacity is computed from the **last released** LTM EBITDA (snapshot availability on or before the maturity date), the reference rate observed that day and live non-maturing debt; capacity, funding method (`refinancing_first`, `cash_first`, `specified_cash`), eligibility (revolver renewal) and shortfall treatment (`all_or_nothing`, `partial_closing`) follow the existing rules unchanged, with cash above the minimum. If no released LTM is defined (insufficient history) and no contract-stated value or accepted analyst fallback exists, refinancing is **refused** (`RefinancingInputRefusal`) — future EBITDA is never substituted (reference case T7c). An accepted fallback is labelled in the capacity event. A gap leaves the facility unpaid: maturity default dated that day (T7b), distinct from payment default. F3, F4, F5 and F7 remain open and unchanged.
- **Replacement facilities.** Created by the existing `make_replacement` rule (market spread and term for term loans; renewal terms for revolvers; no PIK or amortization; the replacement's own lender share). Its dated terms are not in the timing document, so the accepted convention `replacement_timing` is required: it inherits the replaced facility's day count, frequencies, roll, reset convention and look-back, anchored on its own maturity (funding date + term years); otherwise refused. Original lenders exit on the maturity date (`lender_exit`); a lender share in the replacement is a new investment dated that day (`lender_entry`). `lender_cash_flows()` gives the sparse dated lender ledger (funding negative) — reference case T10.
- **Facility priorities and exposure.** Payments within a class follow repayment priority (pro rata within equal priority, ties by id); claims and recovery priorities are carried for tranche III. Borrower default, the lender's facility shares and the lender's entry and exit dates are kept separate in the default record.
- **FYE-1 with revolvers.** Revolver draws, repayments, sweeps and refinancing may occur on a fiscal year's last day or on the settlement day without refusal: the tax is fixed from balances before D, and a draw on D to fund it accrues interest from D into the next year (17.2).
- **Ordering diagnostics.** In addition to 17.2, dates with revolver availability and obligations compare "draws before payments" (the convention) with "payments before draws" (reference case T14a: no default versus payment default).
- **Annual-equivalent validation for full structures.** The `legacy_annual` map settles, on the first day after each fiscal year: taxes; draws restoring the minimum after mandatory service (revolvers usable up to their maturity date); interest and fees; scheduled principal (including the maturity year); PIK; revolver paydown; the legacy excess-cash-flow sweep; maturities with legacy refinancing on the fiscal year's EBITDA (legacy semantics, validation only — never mixed with released LTM). It reproduces the legacy engine to 1e-9 (cash, debt, draws, repayments, sweeps, refinancing, taxes) for the shipped revolver + term loan + PIK structure on the base, downside and severe scenarios, and with cash-first funding and partial closing.

Demonstration and reproduction of the tranche II methods: docs/V065_DATED_ENGINE_GUIDE.md and examples/dated_demo.py (synthetic; no dated PD, LGD, EAD or expected loss before tranche III).

### 17.4 Tranche II correction cycle 1 (TII-R01, TII-R02)

- **Immutability and integrity (TII-R01).** `PathFeed` keeps its reference rates in a read-only mapping, rejects bool, text, NaN and infinite rates, and `verify()` compares the stored rates with the fingerprinted ones. `DatedResult` deep-freezes every nested field (read-only mappings, tuples; `events_of` returns read-only views), refuses any non-finite number in the reported state, and its fingerprint covers all financially material fields: events, ledger, released snapshots, tax years, tax settlements, finalized tax liabilities, horizon provision, deficits, ordering diagnostics, closing state, conventions and evaluation scope. `DatedResult.verify()` re-derives it; consumers call it before use. This protects against ordinary mutation and aliasing, not deliberate tampering.
- **Maturity funding and revolver availability (TII-R02).** Revolver draws are approved (TD27) for cash obligations and the minimum-cash policy, not for maturity principal. If a maturity leaves a funding gap on the default map while a live, non-maturing revolver still has undrawn availability, the run is **refused** (`DatedExecutionRefusal`) instead of recording a maturity default the borrower might have avoided, and instead of assuming unapproved borrowing. With no availability the gap is a maturity default as before. The refinancing, cash-first, specified-cash and partial-closing rules are unchanged; the legacy annual map is unchanged.
- **No discretionary paydown after an unpaid maturity.** Sweeps and voluntary revolver repayment are skipped whenever any maturity principal due that day is unpaid (in addition to the unpaid-mandatory-service test, which covers only pre-maturity service). The excess-cash-flow sweep keeps its approved convention (capped at cash above the minimum, so it is a capped prepayment, not an unpaid obligation); the label `mandatory_prepayment` marks the contractual sweep kind only.
- **Phase-causal snapshots.** No P9 snapshot or sweep measurement is taken on a date on which a P8 default occurred, so nothing measured after the default is released as available at it.

## 18. V065-TIME tranche III: dated outcomes, recovery and risk (V065-OUTCOMES-1)

### 18.1 Dated outcomes and claims (T5a; TD20, TD40)

`credit_engine/timing/outcomes.py`. Each outcome is built from one verified `DatedResult` (its `verify()` is called; its basis must match the contract, feed, grid, tax settings and market supplied) and is immutable and fingerprinted. It is bound to the path id and annual/subannual path-set fingerprints (from the feed provenance, not caller labels), feed and allocation fingerprints, base contract version, timing identity, dated contract and execution conventions, phase map, engine version, time grid, closing and horizon, tax settings, market, recovery settings and evaluation scope.

Statuses: `performing`; `defaulted` (recovery determined); `default_recovery_undetermined` (the default is known and counted, loss undetermined); `refused` (execution refused; neither survival nor default; reason kept).

Claim per facility outstanding at the default date D (analyst modelling assumption, not a legal determination): principal (includes capitalized PIK and any unpaid scheduled or maturity principal, which was never deducted) + accrued uncapitalized PIK + accrued cash interest of the open period + due-but-unpaid cash interest + accrued fees + due-but-unpaid fees. Under `[S, E)` day D is not accrued. Capitalized PIK is reported for information only (already in principal); at maturity accrued PIK joins principal before the claim, so it appears once. Undrawn revolver commitments are not exposure. No post-default or default interest, acceleration premium or other legal component. Unpaid tax is reported as `unpaid_tax`, a borrower obligation, never EAD. Facilities repaid before D have no claim (status `repaid`, lender exit date kept). Lender EAD = lender share x claim per facility; original and replacement positions are separate facilities with their own entry and exit dates. All facilities share the borrower default date (TD40).

Invariants checked on construction and by `verify()`: EAD equals its components; no EAD without a claim; EAD, principal >= 0; unpaid principal inside principal; lender EAD = share x EAD; outcome totals reconcile to facility claims. A borrower default with zero lender EAD is not a lender exposure or loss event.

### 18.2 Recovery, dates and discounting (T5b; TD21, TD22, TD37)

- **Valuation measure.** Method `default_year_ebitda`: the last released LTM EBITDA at D (`DatedResult.released_snapshot(D)`: availability date <= D; no snapshot is taken on or after a P8 default), with its source (history, contract value, accepted fallback) and measurement and availability dates recorded. If no snapshot is released or its LTM is undefined, the recovery is **undetermined** (`insufficient_history: ...`), the default counts and nothing is imputed (T8c). Method `normalized_ebitda`: the analyst value. Under the `legacy_annual` validation map only, the default fiscal year's EBITDA (legacy semantics).
- **Value and waterfall (unchanged V0.3 rules).** EV = max(0, EBITDA basis) x multiple; distributable = max(0, EV x (1 - restructuring cost) + max(0, cash after payments on D - minimum cash) - priority claims); absolute priority by recovery priority, pro rata within equal priority, each claim capped; residual equity reported. Claim loss = EAD - recovery; principal loss = max(0, principal - recovery) (recoveries applied to principal first); lender amounts x share.
- **Dates (TD22, TD40).** Recovery date = D + `recovery_delay_months` (non-negative integer), anchored on D with the `eom` roll (a month-end D maps to month-ends; any other day keeps its day number, clipped to the month length). Receipts after the horizon are kept and dated. The annual F6 `recovery_delay_years` is refused in dated settings (no fractional-year conversion).
- **Discounting (TD37, optional).** ACT/365F between actual dates (leap days counted), independent of facility day counts, fixed rate r in [0, 1]: recovery PV at D = R / (1 + r)^((R_date - D).days/365); economic loss at D = EAD - PV; at closing C: / (1 + r)^((D - C).days/365). Nominal loss is primary.
- **Lender ledger (TD30).** `lender_ledger(result, outcome)`: the ledger's dated lender cash flows plus recovery receipts on the recovery date; outflows negative; separate original and replacement positions; optional, never changes outcomes; no return measures.
- **Reference cases (tests/test_dated_outcomes.py, actual ledger runs).** T8 (claims 100.75 / 50.458333, distributable 100.6, lender EAD 40.30, recovery 40.24, claim loss 0.06, principal loss 0), T8c (undetermined), T8d (2028-07-31 receipt, 366 and 577 days, PV 36.572267 and 34.611746), T10a (exited lender, no loss, 50.375 received), T10b (EAD 30.225, recovery 18.135, claim loss 12.090, principal loss 11.865), T3 (default 2027-06-30, EAD 102.0, recovery undetermined).

### 18.3 Dated stochastic credit risk (T6a; V065-RISK-1, TD31, TD32)

- **Batch.** `credit_engine/timing/batch.py`: `PathBatch(parent, sub, grid)` binds one verified annual path set, its verified subannual path set and the grid; path feeds are built once per path and re-verified on every use (financing-independent; no tax, NOL, cash, obligation, default or recovery is cached). `evaluate_contract(contract, batch, recovery_settings, workers)` executes the contract in full on every path. Parallel workers (fork start method; they inherit the verified arrays and never regenerate paths) take fixed contiguous index chunks; outcomes are re-verified and restored to canonical path order, so 1, 2 and 4 workers give identical fingerprints (tested). Runtime metadata is excluded from identity. `audit_path()` replays one path with the full ledger and lender ledger and must reproduce the batch outcome exactly (TD32); ordering diagnostics, if requested, are a separate labelled run.
- **Outcome set.** `DatedOutcomeSet` (credit_engine/timing/risk.py): outcomes in canonical path order, each verified, all sharing one basis (contract, grid, engine, recovery, tax, market, path sets, scope); fingerprint over that basis and every outcome fingerprint.
- **Statuses and completeness.** performing / defaulted / default_recovery_undetermined / refused. Any refused path: no population PD, EL or attribution; the report gives status counts, each refused path id and reason, and a separately labelled partial count block (never divided into a PD). All default statuses known but some recoveries undetermined: PD, timing and conditional EAD stay defined; EL, LGD and loss-positive statistics are null with a reason, with the missing-recovery count and affected borrower and lender EAD; no imputation or bounds.
- **Estimators.** For complete, recovery-determined sets the approved V0.5 functions (`credit_engine.risk.aggregate` and `uncertainty`: Wilson intervals, Monte Carlo SEs, seeded path bootstrap, rare-event warnings, convergence, deterministic-sample suppression) run unchanged on adapters whose year index is the fiscal-year bucket of the default date (legacy validation map: the fiscal year settled on that date). PD = defaults/N; EL = Σ losses/N; conditional EAD = Σ EAD/defaults; LGD_EW = Σ loss/Σ EAD on the same set; EL = PD × CEAD × LGD_EW checked; simple mean LGD separately labelled; borrower and lender levels, facilities, original/replacement cohorts, lender status and exits. Default counts by bucket are cross-checked against the V0.5 aggregate. Additional dated timing: counts by fiscal year (stub years possible; not investment or calendar years), cumulative, payment vs maturity, by calendar month, days from closing. A deterministic sample requires zero annual AND zero intra-year volatility in the verified settings.
- **Discounted view.** If the recovery settings give a discount rate, expected economic loss at default and at closing and economic LGD (TD37), separately from the primary nominal EL.
- **Scope label.** The contract's evaluation scope (complete or PARTIAL CONTRACT ILLUSTRATION with limitations) is carried in every report.

### 18.4 Dated comparison, attribution and resolution reconciliation (T6b; TD25)

`credit_engine/timing/compare.py` (V065-COMPARISON-1).

- **Basis (TD25).** `compare_dated(baseline, alternatives)` accepts only `DatedOutcomeSet`s with identical annual and subannual path sets, path ids and order, per-path feed fingerprints (identical economic inputs path by path), grid, closing and horizon, engine, phase map, execution conventions, outcome methodology, recovery/discount settings, tax settings, market, feed kind, deterministic flag and seed; no side may have refused paths. Refused otherwise, with reasons: annual vs dated (cross-resolution), different path sets or grids, different recovery settings, and combined economic + contractual changes (economic inputs must be fixed for a pure contractual comparison). With undetermined recoveries only default migration and ΔPD are reported; loss deltas are null with a reason.
- **Estimators (approved V0.6, unchanged).** Applied to the V0.5 adapters: ΔEL (lender primary, borrower alongside) reconciled to the aggregates; ΔPD from the paired migration table (n00, n01, n10, n11) with paired Newcombe intervals; Δ conditional EAD and Δ LGD_EW as differences of side values; path-level decomposition (new defaults, avoided defaults, common-default exposure and LGD effects) and the portfolio Shapley split; paired SEs; incremental loss distribution; shared-index paired bootstrap; lender exposed-at-default and loss-positive migration; payment/maturity composition changes. Added: dated timing migration of common defaults (earlier / same date / later, day shifts).
- **Attribution.** `attribute_dated(baseline_version, timing, groups, batch, recovery, conventions)`: every subset of change groups is built with the existing change machinery (`_build`), re-bound to the same timing terms (`rebind_timing`), prepared as a `DatedContract` (full gate; open economic dependencies are never acknowledged here) and executed in full on the same batch. A subset that cannot be built or prepared, or whose evaluation has refused paths or undetermined recoveries, is reported infeasible with its reason. Exact Shapley over all 2^K subsets (K <= 6, every subset feasible), with path-by-path efficiency checked (Σφ = total); one-at-a-time effects, interaction residual, pairwise interactions and paired SEs. Otherwise status `partial (no complete decomposition)`: Shapley null with the reasons. If an alternative set is supplied, the full subset must reproduce its losses.
- **Resolution reconciliation.** `resolution_reconciliation(annual_report, dated_report)` puts the annual V0.5 and dated results of the same structure and economics side by side, labelled as NOT a paired comparison and NOT a contractual effect, listing the legitimate sources of difference (intra-year liquidity timing, actual-balance accrual, FYE-1 tax timing and deductions, dated amortization, refinancing on released LTM, default timing, released-LTM vs default-year recovery valuation).
- **T12.** Default quarters of the four paths under structures A (4 per quarter) and B (3) come from the dated ledger (A: none, Q2, Q3, Q3; B: none, Q2, Q4, none); with the case's illustrative fixed loss of 50 per default: PD 75% / 50%, EL 37.5 / 25.0, ΔPD -25 pp, ΔEL -12.5, migration n00 1, n01 0, n10 1, n11 2, P3 later under B, avoided-default effect -12.5 (tests/test_dated_compare.py). The four paths have different intra-year profiles, which the time grid carries, so each is executed on its own grid; the paired estimator check uses the ledger's default flags and timing.

### 18.4a Correction cycle 1 (TIII-R01 to R03; no new financial methodology)

- **Population identity (R01).** `DatedOutcomeSet` is immutable (no reassignment; read-only basis, population and runtime mappings) and `verify()` re-derives its fingerprint from its current content; `dated_risk`, `compare_dated` and `attribute_dated` call it. A batch-produced set is bound to its `PathBatch`: non-empty, unique, canonical full population; deterministic flag and seed taken from and checked against the batch; every outcome's path-set, grid and (cached) feed fingerprint checked. A set built without a batch is a labelled `custom_reference` population (explicit fixtures only), never comparable with a batch population. `PathBatch` attributes are read-only, `verify()` re-derives key, flag and seed, and a cached feed must be the very feed built for its slot (fingerprint), not only carry its labels. Per-path feed identity is exact in cached and uncached modes: the batch records only canonical feed fingerprints (never full allocations), workers return the fingerprint of the feed they built from the verified arrays, a cached feed without a trusted fingerprint is rejected, and the public `DatedOutcomeSet(batch=...)` constructor checks every outcome's feed against `batch.expected_feed_fp(i)` (rebuilding and discarding the feed from the verified arrays when none is recorded). The process-global worker state is guarded by a lock (simultaneous calls serialize); worker determinism is unchanged.
- **Unconditional validation (R02).** `validate_recovery_settings` always re-derives the settings fingerprint; a supplied fingerprint is only checked (stale or forged identity is refused) at `evaluate_dated_outcome`, `outcome_from_result`, `evaluate_contract` and `audit_path`. Outcomes with non-finite numbers are refused. `compute_annual_taxes` has no bypass keyword and always verifies the allocation against the grid; the ledger uses a private `compute_annual_taxes_verified` only after its own exact feed verification.
- **Attribution and comparison eligibility (R03).** `attribute_dated` reuses the V0.6 `_validate_groups` and `_conflicts` (documented grouping, origination-only changes, disjoint typed write targets including parent/child) and the evaluation budget; subsets are never enumerated above the supported limit; a supplied alternative must have the identical dated contract and outcome-set fingerprint of the full change set under a verified common basis and full-length vectors; outputs and refusals carry the full basis. `compare_dated` requires matching unique non-empty labels, verifies every set and requires identical populations. The resolution reconciliation is labelled an unverified side-by-side diagnostic.

### 18.5 Performance architecture (T7a)

- **What is reused.** Verified, financing-independent path feeds (operating allocation and monthly reference rates) are built once per path in a `PathBatch` and reused by every contract; pure calendar helpers (`_day_weights`, `month_ownership`) are memoized (functions of dates only); the LTM inputs of a run (history observations, post-closing EBITDA series, contract-stated history, accepted fallbacks) are built once per run instead of per snapshot; the operating allocation is verified once at run entry and the T2 tax function is told so (`allocation_verified=True`, only inside the same run); a `DatedResult` created inside `evaluate_dated_outcome` is not re-hashed before its outcome is built (stored results are always verified). Contract schedules are prepared once per `DatedContract`.
- **What is never shared.** Taxes, NOL, financing-dependent obligations, cash, defaults, recoveries, refinancing or intervention events: every contract (and every attribution subset) is executed in full on every path; there is no prefix reuse across Shapley subsets.
- **Identity.** The fast paths in `_jsonable` and `_require_finite` give byte-identical canonical content; outcome-set fingerprints were checked identical before and after the changes. Cached/uncached, batch/single-path, audit on/off and 1/2/4 workers agree exactly (tests/test_dated_batch.py, tests/test_dated_risk.py); a foreign feed planted in the cache is detected; economic and timing changes produce new identities.

### 18.6 Validation, benchmarks and demonstration (T7b, T7c)

Actual testing performed is recorded in docs/V065_VALIDATION.md (reference cases, staged legacy equivalence through outcomes and risk, seeded randomized invariants, planted defects). Measured performance and the targets not met are in docs/V065_BENCHMARKS.md. The end-to-end demonstration is examples/dated_risk_demo.py (docs/V065_DATED_RISK_GUIDE.md). Not claimed: calibration, institutional validation, cross-platform bit-identity, unmeasured benchmark sizes.



## 19. Analyst workspace V0.1 (System B interface; no methodology change)

The Credit Structuring Workspace (`workspace/`, `streamlit_app.py`; docs/WORKSPACE_GUIDE.md) adds no financial rule. It converts analyst inputs into the existing validated formats (assumptions V0.3, financing, contract schema, V065-CONTRACT-3 timing, V04/V065 path settings, dated recovery settings), executes the accepted V0.6.5 dated engine, risk (V065-RISK-1), paired comparison and attribution (V065-COMPARISON-1) and audit replay, and displays their outputs. The only arithmetic outside the backend is labelled display arithmetic: the B − A difference of two backend values where the comparison document gives no delta, the pre-tax operating cash flow line (a sum of backend operating line items), and running sums of dated balance events, shown only when they reconcile with the ledger debt. Workspace design choices D-WS1 to D-WS4 are in DECISIONS.md.

**Review corrections (WS-R01 to WS-R03; no methodology change).** (1) *Result identity.* The inputs key of every run also binds the input mode, per-side document SHA-256, the digest of the reviewed provisions, the applied mapping, manual overrides, forecast confirmation, timing acceptance and rejected-item acknowledgement. Replacing a document, withdrawing a confirmation or changing any bound item makes results stale; a stale run cannot be exported. (2) *Partial contractual coverage (D-WS1).* Every analysis carries a coverage envelope (scope `executed_financing_provisions_only`, omitted provisions by hash, uninterpreted document lines, acknowledgement, data origin, synthetic-only flag) that is fingerprinted and included in all exports; backend reports are not altered. (3) *Reconciliation.* Extracted provisions are grouped by economic key; duplicates and conflicts must be resolved (superseded items keep their citations); borrower and closing date must be confirmed and agree across both sheets and the forecast; values are validated strictly (finite, no bool or int coercion). (4) *Derived timing.* Maturity date, first payment dates and similar terms derived from closing date and tenor are shown and must be explicitly accepted by the analyst for non-synthetic inputs. (5) *Exports.* Clause text and source excerpts are replaced by length-and-hash placeholders by default; identities use the clause hash so a redacted export restores with the same identity; spreadsheet cells are protected against formula injection; restore is atomic.

**GUI units.** Spreads, floors, PIK margins and fees are entered in basis points and shares, amortization and sweep percentages in percent; the conversion to backend decimals is exact decimal arithmetic (for example 475.5 bps = 0.04755) and is reversible. Presets (Quick 200, Standard 1000, Detailed 10,000 paths) are interface presets, not claims of statistical sufficiency.

## 20. V0.7 observational covenant core (CV0–CV4; V07-OBS-CORE-1)

Owner-authorized 2026-12-14 (decisions CD1, CD2a, CD2b, CD3, CD4, CD5, CD6, CD10a, CD12, CD13, CD15, CD17, CD18, CD19, CD20 with the final-review clarifications; CD21 and all others deferred). Specification and clarifications: `docs/V07_OBSERVATIONAL_CORE_SPEC.md`; design: `docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md`.

- **Observational only.** Covenant monitoring is a read-only sidecar over the completed, verified dated result (`credit_engine/covenants/`). It never changes cash flows, balances, payment or maturity defaults, recovery, EAD, LGD, expected loss, the event calendar or any legacy fingerprint; tests prove bit-identity on deterministic and stochastic engine paths with 1, 2 and 4 workers. Records carry mode `observational` and the additive label `covenants_observed_not_enforced`; existing scope disclosures (contract `evaluation_scope`, D-WS1) are unchanged.
- **Package (CV0).** `covenant_package_v1`: closed registries, analyst-confirmed definition profiles, contract operators, stated rounding with method, domain statements, timing (first measurement date, frequency, test-date rule, measurement basis), breach clocks (notice, grace, cure, anchor, serial/concurrent composition, late/missing notice rules, EoD, cure by subsequent compliance with stated same-day order), rights with explicit triggers, cure terms. Refused: springing, liquidity, capex/fixed-charge coverage, accrued-interest items, dated analyst inputs, EBITDA windows ≠ 12 months, incurrence covenants, early warnings, consequences, cure exercise, business days, intermediate measurement points. Bound to the contract by fingerprint; the legacy representational covenant registry is untouched.
- **Measurements (CV1).** One derived snapshot (`V07-MEASUREMENT-2`) per engine reporting date: release rule of the engine snapshot (`M + lag`), end-of-day and start-of-day (end of `M − 1`) stocks reconciled to the ledger, TD36 12-month EBITDA, exact half-open flow windows `(M − n months, M]` with completeness. Tests read the snapshot of their own `M` only (never the latest released one). Start-of-day basis: prior closing stocks, flows to `M`, release of `M`.
- **Metrics (CV2).** Domain classes before division (leverage: EBITDA ≤ 0 with positive debt fails, with non-positive debt undefined, net cash passes; coverage: no obligation and zero paid despite amounts due are undefined unless stated, non-positive numerator fails; defined ratios state zero and negative denominators). Headroom = threshold − metric (maximum) or metric − threshold (minimum), relative only over a positive threshold; strict equality fails at zero headroom. Required cure amounts are records with boundary versus sufficiency, undefined under rounding or unsupported profiles.
- **Lifecycle (CV3).** Calendar with lag ≥ 1 and `T ≥ R`; lifecycle SCHEDULED/AWAITING_REPORT then PASS, FAIL, NOT_TESTABLE, DOMAIN_UNDEFINED, NOT_APPLICABLE or CENSORED; independent episodes never overwritten by later tests; causal notice states; grace/cure clocks (calendar days, "within k days after A" = last day `A + k`); contractual EoD recorded only on its determination date and never accelerating or ending the path; rights eligible/exercisable, never exercised; cure-right records without any equity contribution; while-alive outcome classes (KNOWN_EVENT, KNOWN_NO_EVENT, UNKNOWN, NOT_AT_RISK) with censoring that never erases unknowns.
- **Integrity (CV4).** `CovenantRecord` binds:
  - the path id, the path set (annual and sub-annual), the feed, the grid and the reporting lag;
  - the dated result, the financial outcome and the contract;
  - the covenant package (profiles, thresholds, clocks, conventions) and the notice inputs;
  - the measurement set (a hash per snapshot), the execution mode and the monitor version.

  The record is refused if the outcome's own result, feed or grid identities disagree with the measurements. It is verified against identities the caller supplies independently. `verify_observation` re-derives the whole record from the engine result and requires an exact match. Verified replay over stored measurements requires the trusted measurement-set fingerprint (from a verified derivation or manifest) and refuses any other document, including forged ones that are rehashed internally. The path id, result, contract, grid and feed must be those the verified outcome is bound to, refused paths included (CORE-R01).
- **Cure windows and censoring (CORE-R02).** A cure right is eligible on the breach date. Its exercise window opens on the day the cure clock starts running and closes on the cure period's last day. With no cure period there is no window. An undetermined anchor gives an undetermined window. When even the earliest possible determination falls after the path ends, the while-alive EoD outcome is known (censored), not unknown; earlier unknowns stay visible.
- **Numerical guards (CORE-R03).** Overflowing or NaN sums, caps and components make a test `NOT_TESTABLE`, never sign-classified. Comparison, rounding and headroom use exact high-precision decimals. A derived diagnostic that cannot be represented (relative or absolute headroom, compared metric, cushion, cure amount) is emitted as `None` and listed in `unrepresentable`, and the determination is kept. No NaN or infinity is serialised.
- **Validation rules added after the self-review (2026-12-15; D1–D5, `docs/V07_OBSERVATIONAL_CORE_VALIDATION.md`):**
  - A test that cannot be determined, inside a cure-by-compliance window, makes that episode's EoD outcome undetermined.
  - For the EoD outcome, an unknown test counts only if no episode was open at its test date and the earliest possible determination falls while the path is alive.
  - Defined-metric terms are summed in canonical order.
  - An unbounded ratio (a near-zero positive denominator overflows) is decided by its sign, with no headroom reported.
  - Clocks are listed chronologically.
  - A right whose determination falls after path end is `censored`.
- **Demonstration and campaign:** `examples/observational_covenant_demo.py` (guide: `docs/V07_OBSERVATIONAL_CORE_GUIDE.md`) and `validation/covenant_stress_campaign.py` (100 configurations × 100 paths, 0 problems; local run, 2026-12-15).
- **Not included in the core:** springing and liquidity (CV5), aggregate frequencies (CV7) and comparison/attribution (CV8) — added in §21 — and cure exercise (CV6), consequences (CV9/CV10), workspace mapping (CV11), which remain unimplemented. Covenant outcomes are model-implied under synthetic scenario assumptions, not calibrated probabilities or ratings.

## 21. V0.7 covenant risk: springing, liquidity, aggregate reporting, comparison and attribution (CV5, CV7, CV8)

Owner-authorized 2026-12-15 (CD7, CD8, CD9, CD14, CD16, CD23–CD31 with conservative clarifications; `docs/V07_COVENANT_RISK_SPEC.md`). Still observational: nothing here changes a cash flow, balance, default, recovery, PD, EAD, LGD or expected loss, and tests prove bit-identical outcome sets.

- **Versions.** Measurements `V07-MEASUREMENT-3` (adds revolver stocks; `-2` documents stay readable). Packages `covenant_package_v2` (activation, minimum liquidity); `covenant_package_v1` fingerprints are unchanged, and a v1 package must be migrated explicitly (`migrate_package_v1_to_v2`). Monitor `V07-OBS-CORE-2`: records made by `-1` are refused by `verify_observation` (re-derive instead).
- **Revolver measurements (N1, CD24/CD25).** Per revolver, per basis: status (not funded, open, closed, matured-open), commitment in force, drawn principal, effective limit, eligible available `max(0, commitment − drawn)`, funding/maturity, replacement link and the last commitment and principal change dates. Commitment comes from contract terms at funding and is zero after a facility closes. A replacement revolver's commitment is read from the engine closing state only while it is open; otherwise it is `unsupported` (never inferred). A draw, replacement funding or capitalisation that takes principal above the commitment in force (zero after closure) refuses the measurement set. Effective limit = commitment; a package stating any other limit source (an F2 borrowing base or other limit the engine does not execute) is refused.
- **Springing activation (N2, CD7, CD8, CD23).** Activation on revolver utilisation (`drawn / commitment`, selected revolvers, stated operator `>` or `>=`, threshold in (0, 1], compared in exact decimals as drawn vs threshold × commitment) or on drawn amount, on the covenant's own measurement basis and the bound snapshot of `M`, never later balances. States ACTIVE, INACTIVE, UNDETERMINED (missing or unverified revolver data, positive drawn with zero commitment, 0/0 unless the package states zero-commitment treatment); activation is not applicable to a non-springing covenant, and an unsupported activation definition refuses the package. An inactive test is never compliant: the metric is kept only as a shadow diagnostic, with no outcome or headroom. Deactivation does not close an open breach unless the package states cure by deactivation; it then cures only before determination, with an explicit same-day order. Undetermined activation inside an open episode leaves the EoD undetermined.
- **Minimum liquidity (N2, CD9, CD26).** Liquidity = cash + Σ eligible available undrawn on the selected revolvers when `include_undrawn = eligible_available` and the undrawn use is unrestricted; restricted undrawn availability is never counted (reported as excluded with its reason). No borrowing is simulated and no balance is altered.
- **Aggregate report (N3, CD14, CD29).** `V07-COVENANT-RISK-1` over `VerifiedCovenantObservations` only (verified derivation, re-verification against the engine, or a trusted manifest whose digest comes from a separate trusted source). Per covenant and output (test failure, contractual EoD, uncured breach, springing activation, each right): counts K+, K−, U, NAR over N financial paths and three estimands with exact fractions — full population `[K+/N, (K+ + U)/N]` (a point only when U = 0), conditional on known `K+/(K+ + K−)` (undefined when 0, labelled conditional), at risk `[K+/(N − NAR), (K+ + U)/(N − NAR)]` (not applicable when N = NAR, refused when eligibility is unknown). Not-executed covenants get no frequency; scope labels: executed, executed with financially refused paths unknown, partially executed, not executed. The verified dated risk block is embedded unchanged.
- **Timing, headroom, cure, rights, joint tables (N4, CD27, CD28).** First failed test exact or as an interval when earlier tests are undetermined; first EoD exact, bounded or unavailable (earliest and latest possible dates are both reported; `pending` kept as a legacy alias of `unavailable`); lead time to financial default only where ordering is known (otherwise uncertain or lower bounds); stress duration exact for closed episodes, lower bounds for open ones, uncertain when an earlier cure was possible. Headroom per test date and path minima: exact minima only when every at-risk test is determined; otherwise upper bounds, never pooled with exact values and never pooled across metrics. Quantiles are nearest-rank (inverted CDF, no interpolation). Cure requirements and windows and rights are recorded, never exercised. Joint tables cross every outcome class with financial outcome status and reconcile to both margins.
- **Exports (N5).** Immutable reports with canonical JSON; verification re-derives the whole content from the verified observations and requires byte identity, so a self-rehashed altered report fails. Path-level and summary CSV are re-derivable; every export carries the note that frequencies are model-implied on synthetic scenario paths, not calibrated probabilities. Workspace scope disclosures (D-WS1) are unchanged; the workspace does not execute covenants (CV11 is a separate proposal).
- **Paired comparison (N6, CD16, CD30, CD31).** Only two verified observation sets on the identical financial outcome set, contract, path set and ordered path ids, horizon and methodology; refused otherwise (as is any comparison involving unverified or missing records). Orientation B minus A. Different test calendars are labelled a whole-horizon package effect (per-date and headroom comparisons refused). Per path, the event indicator under each package is an interval (unknown = [0, 1]); the aggregate difference is the mean of per-path difference intervals and a point only when every path is known in both. Because the per-path intervals are independent, the aggregate paired bounds equal the marginal-difference bounds; they are reported side by side and their containment is checked, and no tighter bound is claimed. Migration tables (rows A, columns B: known event, known non-event, unknown, not at risk) reconcile to both margins with creation, avoidance, persistence and undetermined counts. Financial identity is structural invariance; incremental expected loss is 0 only where expected loss is defined for both sets, otherwise none is manufactured.
- **Exact Shapley attribution (N7).** Change groups of typed operations (threshold schedule, springing trigger level and operator, notice/grace/cure clocks, notice days, definition profile) applied to the baseline package; at most 6 groups and 2^g ≤ 64 coalition evaluations (V0.6 safeguards), unique ids, canonical order by id (order-invariant results), overlapping or contradictory targets refused, multi-change groups need a documented rationale (V6-D1), unknown operations or fields refused, test-frequency changes refused (a common test universe is required). Each coalition package is validated (an invalid coalition refuses the run) and re-monitored on the same verified measurement sets and outcome set — no engine re-run. Eligible outputs: full-population frequencies (every coalition must have U = 0) and the median exact path-minimum headroom (every path exact in every coalition; refused for a covenant whose profile changes). Any undefined, unknown or non-comparable coalition value refuses that output only. Arithmetic is exact (fractions), so efficiency holds exactly. Financial attribution is exactly zero for every group.
- **Validation and demonstration.** `validation/covenant_risk_campaign.py` (`docs/V07_COVENANT_RISK_VALIDATION.md`), `examples/covenant_risk_demo.py` (`docs/V07_COVENANT_RISK_GUIDE.md`).
- **Independent-review corrections RISK-R01..R04 (2026-12-15; no new financial methodology, observational only).**
  - *R01 trust boundary.* Every observation record (refused paths included) is derived or independently re-derived from the verified measurement set, outcome, package and bound inputs; a hash-consistent forged record, a measurement population of the wrong length, schema or identity, or modified inputs/bindings after verification are refused. `derived_observations(base, package)` can no longer elevate caller-supplied records; inputs and bindings are held as private canonical copies and exposed as fresh copies. Binding carries the measurement schema and measurement-set identity. (The claim remains integrity against accidental or hash-consistent forgery, not defence against arbitrary Python code execution, CORE-R01.)
  - *R02 population and rights.* Per-date reporting runs over the whole financial population N: financially refused and monitor-refused paths appear as `ABSENT:<status>`; `known_at_risk + censored + unknown_eligibility = N`; compliance counts PASS only (INACTIVE, undetermined activation and unknown tests are never compliance); failed counts carry lower and upper bounds; unexecuted covenants, monitor refusals and financially refused paths have distinct scope labels. Right classification is right-specific: a later known failure no longer erases an earlier unknown test whose grace could have expired (or whose cure was possible) before the path ended; known-positive precedence is unchanged. Comparisons additionally require equal resolved measurement bases and report per-date failed-count bounds over the common population.
  - *R03 timing and numerics.* First failed test and first contractual EoD report kind (exact / interval or bounded / unavailable / none) with the actual earliest and latest dates; a first confirmed event is never labelled exact while an earlier one is possible; closed episodes with a possible earlier cure are bracketed (`closed_uncertain`); uncertain contractual-to-financial ordering stays uncertain (`same_day_or_earlier` when bounded). Paired headroom differences are formed as exact rationals and reported only if representable as finite floats (otherwise null, counted); quantile configuration is validated (finite, in [0,1], strictly increasing, no unknown keys).
  - *R04 attribution identity.* Attribution always uses the verified baseline's notice/convention inputs (a different explicit `inputs` is refused); every coalition is re-monitored on the baseline's verified measurement sets; the empty coalition must reproduce the verified baseline records; if the verified alternative observations are supplied the all-groups coalition must equal them (package, inputs, records), otherwise the endpoint is labelled derived, not independently observed. The attribution and comparison envelopes carry methodology, estimator configuration, coalition identities, bindings with trust and the full output content; `verify_attribution` and `verify_comparison` accept a stored document only if it equals the deterministic re-derivation. Where PD/EL are undefined (financially refused paths) the financial block reports structural invariance only, never a numerical zero. Covenants whose accepted inputs differ between A and B, or whose rights triggers differ, are not compared; headroom attribution is refused for profile and activation changes.
- **Residual review corrections RISK-R02b/R03b/R04b (2026-12-15; no new financial methodology).**
  - *Coverage versus outcome completeness.* Each per-date row reports `population_complete` (every financial path has a test row), `failure_complete` (and no failure outcome is undetermined, so the failed count is exact) and `activation_complete` (no undetermined activation) separately. A fully covered population with NOT_TESTABLE, DOMAIN_UNDEFINED or ACTIVATION_UNDETERMINED rows is `population_complete` but not `failure_complete`; a known non-failure with undetermined activation is `failure_complete` but not `activation_complete`, and is never counted as compliance. The legacy per-date `complete` equals `failure_complete` (it is not coverage); legacy `at_risk` is N − censored and includes paths of unknown eligibility (use `known_at_risk`); timing `pending` is a legacy alias of `unavailable`, never an independent category and never to be summed with it. The report states these definitions (`legacy_aliases`).
  - *Unknown EoD precedence.* In the lead-time ordering, an unavailable (undetermined, possibly earlier) contractual EoD takes precedence over a later censored episode: such a path is `uncertain_ordering`, never `default_before_determination`.
  - *Financial definedness.* The covenant sidecar reads each financial metric from the existing dated risk report and recomputes nothing. Horizon default frequency (PD) and the conditional EAD on borrower defaults are read from `borrower_default`, which is defined whenever every default status is known, including when recovery is undetermined; total EAD and expected loss are read from `losses`, which is undefined unless recovery is determined for every default. Conditional EAD (per default) and total EAD are separate metrics and never substitute for each other. With refused paths no metric is defined. Observational attribution reports exactly zero only for defined metrics and structural invariance only for undefined ones.
  - *Serialization and configuration.* Shapley outputs keep exact numerators/denominators; a value whose float conversion would overflow reports `value: null` with `float_representable: false`, never infinity or NaN. Estimator configuration accepts only the implemented quantile method label (nearest rank, inverted CDF); other labels are refused, and `verify_report_document` / `verify_comparison` accept an independently supplied configuration that must equal the stored one.
  - *CSV schema.* The path CSV is `V07-COVENANT-PATH-CSV-2` (kind / earliest / latest columns for the first failed test and the first contractual EoD), superseding version 1 (single date columns); the report content states the version.
- **Not included:** cure exercise (CV6), pricing step-ups (CV9), borrowing blocks (CV10), workspace integration (CV11, proposal only), acceleration, default interest, lender interventions, amendments/waivers (V0.8), fixed-charge coverage, accrued-interest methodology, new add-backs, F2 borrowing mechanics.

## 22. V0.7 covenant workspace integration (CV11; no new financial or covenant methodology)

The workspace gains a covenant step, verified orchestration and result views. No financial or covenant calculation is added: the workspace builds `covenant_package_v2` documents from analyst inputs, validates them with the existing backend (`CovenantPackage`, `monitor.calendar`), and executes only the existing observational services (`observe_verified`, `derived_observations`, `build_report`, `compare_packages`, `attribute_covenants`).

- **Execution scope (WS-CV1).** Confirmed, supported covenant provisions enter the observational `covenant_package_v2`; unconfirmed, ambiguous, unsupported and consequence-only provisions stay information-only and are never executed. Rights, equity-cure terms and every remedy are records: no acceleration, draw restriction, pricing step-up, equity-cure exercise, enforcement, waiver or amendment is executed, and a covenant observation changes no cash flow (the financial outcome set is bit-identical with and without covenants; tested). Covenant terms never enter the legacy financing contract.
- **Notice and conventions (WS-CV2).** Every notice input is explicit (`unknown`, a labelled `assumed` delivery within the contractual window, or actual `dated` deliveries); a blank is never an assumed zero or timely notice. Synthetic notice assumptions are labelled, preloaded only in the synthetic example, and refused in any other input mode. Contract-silent measurement bases need an accepted analyst convention, otherwise the covenant is not executed.
- **Same paths, same outcomes (WS-CV3).** Covenant observations use the verified financial outcomes of the associated deal. Identical financing economics (equal dated-contract fingerprints) run the dated engine once and observe both packages on the same verified measurement sets (`derived_observations`), so the outcome sets coincide and the paired covenant comparison is eligible. Different financing runs each contract on the shared path set; the backend eligibility guard is never bypassed and no combined financing-and-covenant attribution exists.
- **Verification and caching (WS-CV4).** Results are verified when constructed (`observe_verified` is token-guarded). The workspace keeps bounded, separate, identity-bound cache layers (economic paths, financial outcome, verified measurements, observations, reports, comparisons, attributions); keys bind the contract fingerprint, path-set key, recovery settings, package fingerprint, notice-input fingerprint, estimator-configuration fingerprint, monitor version and engine version. Counters record hits, misses and the actual backend service calls. Invalidation: a covenant-only or notice edit reuses paths, outcomes and measurements; a financing change preserves valid paths; a forecast, horizon or stochastic change invalidates everything downstream. A covenant result whose key is not the current one is stale and is not shown as current. The verified measurement sets are the large objects (measured about 0.65 MB per path per contract); covenant analysis is therefore limited to 2,000 paths per run (a disclosed prototype ceiling, not a memory-safety guarantee; the financial analysis has no such limit). Retention is bounded across layers (WS-CV-R04): the observation entries hold references to measurement sets, so evicting a measurement context (limit 2, one per financing contract) also evicts every observation derived from it, the previous covenant run is released before a new one is built, and the engine disclosure reports the unique verified measurement populations actually reachable from the caches and the current run (about 0.65 MB per path per population, an estimate).
- **Backend changes.** `derived_observations(base, package, inputs=None)` accepts the notice inputs of the derived package (private copy, bound into the observation identity). The per-date report flags gain `activation_applicable` and `activation_undetermined_not_testable`: for a springing covenant a NOT_TESTABLE row (no usable snapshot) carries no activation determination, so the date is not `activation_complete`; for a non-springing covenant activation is not applicable. The legacy aliases keep their documented meaning.
- **Path inspection (W5).** A selected path shows the same verified path id in every panel: the financial outcome of the deal, the covenant tests (measurement, release and test dates, metric, threshold, headroom, numerator and denominator, activation measure with the revolver drawn / commitment / utilisation, liquidity components cash / counted undrawn / excluded undrawn with the exclusion reason), breach episodes with notice states, grace and cure clocks, the contractual event-of-default determination and conditional-right eligibility. The chronological timeline orders dates only: items on one date are marked, their relative order within a covenant is the contract's test-versus-determination rule, and nothing implies a cause. A date that is unavailable is shown as unavailable (never invented, never failed). Path-level A/B rows compare the first failed-test and first contractual-EoD dates; an earlier observed protection is never read as a lower loss.
- **Document mapping, exports and saved analyses (W6).**
  - *Source-confirmed mapping.* A covenant clause of a reviewed document becomes a covenant draft only by an explicit analyst action (`adopt`): the wording proposes a threshold and a direction only when it states exactly one number and one direction; the definition (the preset) is the analyst's labelled choice, never read from the document, and a threshold never implies a numerator, denominator or test date. A draft without a first test date is partial (refused by the readiness check, shown as partial, never as implemented). Provenance (document name and SHA-256, location, wording, normalized value and unit, direction, analyst, definition and convention labels) is part of the package identity. Clauses the analyst reads but cannot represent are retained as confirmed-but-not-executed; cure, right and draw-restriction clauses are consequence-not-executed. Replacing or detaching a document withdraws the confirmation of every covenant that cites it and marks its provenance `source_changed`; copying A to B never copies provenance or confirmation. Offline and deterministic: no provider call exists in this path.
  - *Verified downloads.* Covenant downloads (confirmed packages, report JSON, summary CSV, path CSV `V07-COVENANT-PATH-CSV-2`, comparison JSON, attribution JSON, complete bundle, selected-path record) are offered only for a current covenant run whose reports, path CSVs and comparison were re-derived from the run's verified observations and found identical; the verification record is bound to the run key and reused while it is unchanged. The attribution file additionally requires an explicit verification that re-derives every coalition. Every file carries the execution scope, identities, estimator configuration, denominators and the synthetic / model-implied disclosures. Source wording is redacted to length and SHA-256 unless the exporter opts in; raw documents, credentials and provider metadata are never written.
  - *Saved analyses.* Save Analysis gains a `WORKSPACE-COVENANTS-1` section (packages, conventions, notice inputs with labelled sources, confirmations, provenance, scope, recorded result identities). Restoring is inputs-only and atomic: the whole covenant section is structurally validated (exactly packages A and B; typed fields; unique covenant ids; well-formed confirmation records) and a malformed section refuses the restore with nothing changed. A confirmation survives only if the two recorded confirmation records agree, the package digest recomputes to the recorded one and the source wording is not redacted (a redacted source cannot be checked, so the package must be reconfirmed). A surviving confirmation is the uploaded file's own self-consistent record and is NOT independently authenticated (disclosed with the restore result). Results are never loaded; after a new run the freshly derived identities are compared with the recorded ones over the union of the saved and the current packages (`reproduced`, `differs`, `not_run`). A file without the section (older bundle) restores no covenants and says so.

### 22.1 Targeted corrections WS-CV-R01..R04 (no new financial or covenant methodology)

- **R01 approval-bound currentness.** A covenant result is current only while the complete approval state it was produced under still holds: per package the confirmation (of exactly the current content digest), the information-only treatment (content, not only ids), the source provenance and, outside the synthetic example, the acceptance of every synthetic notice assumption; and while covenants are not excluded and the package set is unchanged. `covenant_key` binds this state; numerical caches (paths, outcomes, measurements, observations, reports) are keyed by package and measurement identities only, so a withdraw / reconfirm cycle recomputes nothing and a covenant-only approval change never invalidates the financial analysis.
- **R02 export and attribution staleness.** Export verification re-derives reports, path CSVs, summary and comparison from the verified observations and stores immutable text snapshots with a manifest of content identities (run key, estimator configuration, execution scope, observation identities, report/path CSV/comparison hashes). Downloads are built from those snapshots; any later change to the live content or run makes the verification unavailable. Attribution is bound to the current covenant run, the verified Package B, the group definitions (groups, assignments, rationales), the estimator budget (`max_evaluations`, which verification passes explicitly) and its content; a change of any discards the attribution and its verification without touching the financial or covenant results.
- **R03 execution coverage and source identity.** Coverage states are separated: unconfirmed, confirmed and ready (inputs only; nothing executed yet), executed observationally, partially executed (with the executed / population counts), refused by the monitor, financially refused, unsupported, stale, consequence not executed, information only. A covenant is reported as executed only from the current verified report's scope label. Source provenance cites the document SHA-256 and the clause identity (field, normalised wording, location), not the provision index; a duplicate adoption or an adoption that contradicts an information-only retention is refused unless the analyst replaces it explicitly. Threshold units are never converted silently: percentages, missing or mismatched units, and a bare number need an explicit analyst resolution (value and note), money is normalised to USD m, ratios to x.
- **R04 memory and restoration.** See the retention and restore paragraphs above and `docs/V07_COVENANT_WORKSPACE_PERFORMANCE.md`.

## 23. Analyst-anchored stochastic calibration, Tranche I (AASC; preview only, no production effect)

Full specification: [docs/AASC_TRANCHE_I.md](AASC_TRANCHE_I.md). Tranche I adds, without changing any production financial rule, an
analyst forecast with three coherent scenarios (bear / base / bull), versioned and traceable to source cells, and an *illustrative* calibration
preview. Formulas (implemented in `credit_engine/aasc/calibration.py`): with base b (the **median**), lower anchor (v_lo at p_lo) and upper anchor (v_hi at p_hi),
Q(u) = b + s_d Φ⁻¹(u) for u < 0.5 and b + s_u Φ⁻¹(u) for u ≥ 0.5, with s_d = (v_lo − b)/Φ⁻¹(p_lo) and s_u = (v_hi − b)/Φ⁻¹(p_hi); mean = b + (s_u − s_d)/√(2π).
Bear / bull are percentile anchors only when the analyst approves them; they are not hard bounds and bear is not automatically the 10th percentile. The preview is marginal
(no cross-driver or temporal dependence), has thin Gaussian tails, refuses bounded and derived drivers, never clips and never feeds the simulation, PD, LGD, EAD,
expected loss, lender IRR or covenant results. It is a scenario-assumption preview, not a calibrated credit rating.
Approvals and probability anchors are append-only events bound to the full content of the approved points and to the forecast
version lineage; they carry forward only while the points are unchanged, never on numerical equality alone. A preview whose on-screen
percentiles differ from the saved anchors is an unsaved draft and is never shown as approved. Forecast revisions are linear
(always from the current version), and only displayed values equal to the saved values can be approved.

## 24. Analyst-anchored calibration, Tranche II (AASC-04b, AASC-05; preview only, no production effect)

Full specification: [docs/AASC_TRANCHE_II.md](AASC_TRANCHE_II.md). A versioned methodology registry maps approved bear / base / bull
anchors (base = median) to a full distribution: piecewise normal (Tranche I), piecewise Student-t with an explicit, sourced tail assumption
nu (anchors reproduced exactly for every nu; mean undefined for nu <= 1, variance for nu <= 2, reported as undefined), a bounded
log / logit-transformed piecewise normal for drivers with economic bounds (anchors and median preserved exactly, no clipping, boundary
anchors refused with the alternatives stated; numerical moments with error estimates), and an explicit deterministic treatment (point mass;
equal scenarios never receive invented volatility). Extreme-tail measures (P0.1 to P99.9, probability beyond scenarios and thresholds,
conditional averages, unweighted stress scenarios) are analytic or deterministic quadrature, never sampling. Alternative specifications are
compared with the forecast held fixed and are never recorded, weighted or approved. Calibration specifications extend the Tranche I approval
ledger (format 3; Tranche I files upgraded explicitly and disclosed); any specification change needs a new rationale. Not a calibrated credit
rating and not a probability of default; marginal only (dependence is Tranche III; production paths Tranche IV). Review corrections:
tail events use one convention (below X <= x, above X > x) including point masses; one-sided bounded moments and tail expectations are
exact and two-sided ones use tail-conditioned quadrature with an omitted-tail bound; a numerical envelope refuses calibrations that cannot
be represented or inverted reliably (nothing capped); 'undefined' and 'numerically unavailable' are distinguished; Tranche I approvals are
kept as historical evidence but are never eligible; approval is separate from economic and numerical eligibility for any future joint
simulation (unbounded methods on bounded quantities are ineligible). Re-review corrections (R06 / R07): the numerical gate requires a
finite mean and a finite, non-negative variance tested on the values themselves (never clamped); two-piece variances use a scaled,
overflow-safe form and moments beyond double precision are 'numerically unavailable'; the bounded mode uses analytic one-sided candidates
(stationary point versus the one-sided limits at the median) and the logit stationarity equation, or is reported unavailable; quadrature
disclosure separates the Richardson estimate (not a rigorous bound), the integrand-dependent rigorous omitted-tail bound and the
propagated mean term; the numerical envelope is a finite 13-point validation grid, not a proof of invertibility everywhere, so any future
sampler must check every draw for finiteness and support and fail explicitly, never clipping, dropping or resampling, and never silently
truncating tails (`methods.validate_draws`).

## 25. Analyst-anchored calibration, Tranche III: cross-driver dependence and temporal persistence (AASC-06, AASC-07; preview only)

Full specification: [docs/AASC_TRANCHE_III.md](AASC_TRANCHE_III.md). A joint operating-driver PREVIEW built on the approved Tranche II
marginals: a Gaussian copula (`Z ~ N(0, R)`, `X_(i,t) = Q_(i,t)(Phi(Z_(i,t)))`) with a common stationary vector AR(1) for the latent shocks
(`Z_t = phi Z_(t-1) + sqrt(1 - phi^2) C e_t`, `C C' = R`), so every marginal stays exactly as approved (the base remains the median), the
contemporaneous latent correlation is R in every period and `corr(Z_(i,t), Z_(j,s)) = R_ij phi^|t-s|`. Every driver-period must pass the
Tranche II eligibility gate (no substitution); approved deterministic drivers are fixed values without a stochastic dimension; derived
outputs and alternative representations of the same economic driver (revenue growth versus retention / bookings / pricing) are refused.
The latent matrix is validated (exact symmetry and unit diagonal, entries in [-1, 1], eigenvalues >= -1e-10, pivoted-Cholesky
reconstruction within 1e-10) and never repaired; singular matrices are supported with disclosure and explicit acknowledgement. phi in
[0, 1) has no default. Random numbers come from a private seeded generator whose uniforms never reach 0, 1/2 or 1; tail quantiles are
formed from tail probabilities; every draw passes the per-draw validity contract or the run fails. Latent, realised latent, realised rank
and realised Pearson correlations are reported separately; joint events (all / any / at least k / k consecutive periods) report
frequencies with binomial standard errors and Wilson intervals, exact independence references, Gaussian-copula bivariate references and
paired common-random-number comparisons. Dependence specifications carry per-pair source, rationale and confidence designation, bind the
exact marginal calibration fingerprints, are approved only as displayed, become stale when a named marginal changes and are stored in
workspace package format 4 with every run record (seed, generator, specification, digest). Student-t copulas, driver-specific
persistence, regime switching and production integration are candidate extensions. No PD, LGD, EAD, expected loss, IRR or other credit
result is calculated or changed.

Review corrections (PR #23, AASC-III-R01..R05): marginal identities name the governing calibration EVENT (sequence number and content
fingerprint), so re-approving identical content never resurrects a dependence approval; restored dependence events and run manifests
are validated structurally and relationally (complete identities, forecast and approval bindings, matrix summary, singular
acknowledgement, kind semantics), not only by recomputed hashes, with the limit that the anchor and dependence ledgers share no clock at
the same forecast version; `simulate` enforces deal, ledger, approval-event and independence-derivation authority; empirical quantiles are
overflow-safe, the bivariate reference is qualified (two resolutions, Frechet bounds) or unavailable, and temporal uncertainty is per
transition over independent paths with a path-group jackknife for the pooled estimate; missing scenario thresholds are refused,
deterministic equality follows the inclusive / strict convention, analyst-defined directions are never assumed and operating diagnostics
are not applicable in deterministic periods; runs are immutable with digest checks, historical runs stay visible but never executable, and
paired comparisons require the same layout, generator, marginal identities and resolved thresholds.

Re-review corrections (PR #23, AASC-III-R06 / R07): runs are immutable through their public interface (owned array copies, deep-copied
cells, read-only dimensions) and their record carries a cell manifest binding every driver-period's forecast values, percentiles and
distribution parameters, fixed values included; fixed values are validated like draws; the hand-off check validates the complete manifest
against the governing ledger, and reproduction cannot use another anchor ledger. Dependence events record the anchor-ledger event count and
runs record anchor and dependence event counts, so governing records are reconstructed exactly from those prefixes: a withdrawal or
replacement at an earlier forecast version can no longer be skipped, while legitimate historical runs and unrelated carry-forward remain
valid. Independence runs carry their actual source specification. Formats: dependence ledger 3, run 3 (development formats refused). A
downstream consumer must separately bind the complete financial baseline.

## 26. Analyst-anchored calibration, Tranche IV: contractual credit engine integration (AASC-08; opt-in)

Full specification: [docs/AASC_TRANCHE_IV.md](AASC_TRANCHE_IV.md); decisions AASC-T4-D1..D12. A separate, explicitly opt-in adapter
(`credit_engine/aasc/contractual`) evaluates the paths of an approved, CURRENT AASC joint run through the canonical V0.3 contractual engine.
Nothing in the default production workflow, the V0.4 path generator, the contract semantics, the unsupported-clause refusals, the V0.5 /
V0.6 metric definitions or the reviewed AASC Tranche I–III methodology changes.

- **Gate and baseline.** `joint.require_current` first; the run and the complete financial baseline (every canonical driver for every
  period from the snapshot base, opening balances, tax-loss convention, refinancing market, recovery, horizon, periods, USD millions,
  decimal rates, annual periods) share one forecast snapshot, which must be the current version (strict policy: any later forecast
  edit refuses). Derived revenue / EBITDA in the forecast must reconcile with the bound opening revenue. The contract passes the
  canonical execution gate (covenants only with acknowledgement; economic dependencies never acknowledged). An immutable manifest binds
  all identities and versions.
- **Mapping AASC-MAP-1.** Identity: engine input = AASC value for path k, period t (stochastic drivers from the run; fixed and
  unselected drivers from the snapshot base); revenue is compounded by the engine (`R_t = R_(t-1)(1 + g_t)`), EBITDA = revenue x margin;
  extension drivers excluded; derived outputs refused; engine domain refusals kept per path.
- **Gates before publication.** Deterministic reconciliation of the adapter base (the marginal medians, not the mean path) against
  `forecast_contract` on the independent `operating_years` route (per-item tolerance 1e-12 relative, full row identity); on every path,
  input echo (hand identities = engine rows), engine reconciliation and same-path parity (bit-identical to `forecast_contract`).
- **Credit outputs.** Canonical V0.5 functions on an outcome adapter: cumulative PD, default frequency and hazard by year, EAD, LGD and
  recovery distributions, EL (path level) in USD m and % of opening exposure, default timing, liquidity-warning frequency, conditional
  trajectories; unconditional versus conditional statistics labelled with denominators; Wilson intervals, Monte Carlo SEs and bootstrap.
  A refused path suppresses population outputs.
- **Lender ledger and returns.** Read-only ledger from the facility rows (facility total, lender facility, lender total; PIK non-cash;
  OID and upfront fees at period 0 when the contract states them, section 29); explicit terminal treatment (unresolved, or book value at the horizon as a labelled
  convention). IRR on annual flows with exact root classification (Descartes for one sign change; exact Sturm count otherwise; complete
  loss -100% by convention; undefined statuses counted); mean / median / P5 / P95 IRR with order-statistic intervals, P(IRR < 0),
  P(IRR < hurdle) and P(NPV at hurdle < 0), expected NPV at an entered rate, IRR of the mean cash flows reported separately.
- **Comparison and attribution.** Same-path comparison of two contracts with identical baseline, run, mapping, settings and per-path
  inputs (V0.6 paired estimators unchanged; lender ΔNPV / ΔIRR with counts). Exact Shapley over at most six contract change groups on
  the same paths, efficiency checked per path; operating-risk, dependence and path attribution deferred (Tranche V).
- **Records.** Immutable evaluation records (id = SHA-256 of content) with manifest, per-path outcomes, ledgers and inputs, validation
  evidence, results and metric definitions; current only while all inputs still match; restored records are historical and are
  re-checked (canonical outcome semantics, ledger sums, recomputed results). Fingerprints are not authentication.
- **Workspace.** AASC page tab "Contractual evaluation (opt-in)": run selection, mapping, exclusions, contract, baseline, explicit
  terminal treatment, credit outputs, lender returns, path trace, record download / historical restore, two-structure comparison.
- **Review corrections (AASC-IV-R01..R06, decisions AASC-T4-D13..D18).** Records are created only by `evaluate` or a validated
  `restore_record`; restore replays the deterministic core through the canonical engine from the recorded inputs and requires identical
  content (malformed input refused); comparisons accept only genuine records and carry live / historical authority and their own status.
  Evaluations use only owned copies of the baseline, settings and financing and re-validate every authority at publication. IRR:
  log-space bisection with exact Sturm classification and a scaled residual check (1e-9) on every reported rate, numerical_failure
  otherwise; complete loss only with no receipt at all. Gross cash multiples from component totals (book mark separately labelled).
  Return statistics name their population and are labelled CONDITIONAL below N; status is bound to the displayed settings. Exact
  attribution has an explicit path-evaluation budget and releases records per coalition; parity coverage states the actual tested
  population.
- **Re-review corrections (AASC-IV-R07..R10, decisions AASC-T4-D19..D22).** No public record builder (internal issuer with an
  issued-id registry; only issued evaluated records are live); restore refuses contradictory provenance claims (approved current-format
  run, limits, layout, calibrations, approvals, contract trace) and marks live provenance unverified. IRR root isolation with guaranteed
  non-root splits and bounded steps (typed numerical_failure); explicit boundary policy (AT a threshold within the 1e-9 scaled residual
  band, counted separately). Overflow-safe distribution summaries and guarded paired return deltas with reasons. complete_loss and
  no_position decided from gross components; netted no_net_inflow / no_net_outflow are not losses; terminal-mark multiple over funded and
  resolved positions.
All results are model-implied for a synthetic borrower: not calibrated probabilities, ratings, forecasts or investment advice.

## 27. Analyst-anchored calibration, Tranche V-A: integrated analytics, underwriting dashboard and explainability (opt-in)

Full specification: [docs/AASC_TRANCHE_VA.md](AASC_TRANCHE_VA.md); decisions AASC-T5A-D1..D10. No canonical financial calculation,
contract semantic, V0.5 / V0.6 metric definition or Tranche I–IV methodology changes; every Tranche V-A number is either a stored
per-path value of an evaluation record or a count, mean or interval over those values.

- **Path inspection.** One recorded path is replayed through the canonical engine (`run_operating` with the recorded bound baseline,
  executed financing and stochastic inputs); the inputs fingerprint, outcome and lender entry must equal the record exactly, else
  nothing is shown. All yearly operating, liquidity, leverage, interest, PIK, default, refinancing and recovery lines and the facility
  rows are returned; debt service = cash interest + commitment fees + amortization paid.
- **Populations.** Cumulative default frequency over all N paths with Wilson score intervals (sampling only; none for deterministic
  samples); EAD / LGD / default year CONDITIONAL on default (LGD where EAD > 0); EL over all N; IRR over defined-IRR paths with status
  counts; NPV over resolved paths or unavailable with reason; multiples over funded (and resolved) positions; hurdle curve counts
  below / AT / above under the reviewed boundary policy.
- **Term sheets.** Edits are canonical `set_facility_term` change requests on five executed fields (cash spread, rate floor,
  amortization, maturity, lender participation), validated by the canonical contract gate; the edited version is evaluated on the same
  approved run and paired with `compare_records`.
- **Waterfall.** The existing exact financing-only Shapley result (now also reporting its empty- and full-coalition levels) is shown as
  reference -> contribution steps -> target with one-at-a-time and interaction terms and a reconciliation check (1e-9 relative).
- **Packages.** Workspace package format 5 stores exported evaluation records; restore goes only through `restore_record` (full
  replay), requires the record's run and forecast version to belong to the package, and is atomic; restored evaluations are
  historical; formats 2–4 upgrade explicitly, newer formats are refused.
- **Legacy comparison.** Population-level comparison of an AASC evaluation with a V0.4 path set under the identical contract version:
  independent samples, common horizon min(H_AASC, H_legacy) (engine causality tested), cumulative default frequency with Wilson
  intervals and the Newcombe method-10 difference interval, EL with Welch standard errors, operating marginals; lender returns not
  compared (horizon-dependent terminal valuation).
- **Expanded attribution** of operating assumptions, correlations, persistence and combined financing changes: proposal only
  (docs/AASC_TRANCHE_VA_SHAPLEY_PROPOSAL.md), not implemented.
All results are model-implied for a synthetic borrower: not calibrated probabilities, ratings, forecasts or investment advice.

**Review corrections AASC-VA-R01..R05 (PR #26, comment 7967994722; docs/AASC_TRANCHE_VA.md section 14; DECISIONS AASC-T5A-D11..D15).**

- **Record binding.** Dashboard attributions, comparisons and legacy comparisons are bound to their evaluation and basis and carry
  their own CURRENT / HISTORICAL status. Cached views hold numbers only.
- **Package membership.** A saved evaluation must match the package's recorded run (every identity field), its approvals, its
  forecast snapshot binding and the regenerated operating paths, path by path.
- **Package size.** The serialised package size is bounded by the app's 20 MiB upload limit (refused, never truncated).
- **Legacy binding.** Legacy outcome sets must match the supplied path set's actual seed, count, horizon, input fingerprint,
  methodology and path order, and the record's contract scope.
- **Presentation.** Populations come from the canonical return summary. NPV-at-hurdle counts are shown without a defined IRR. A loss
  distribution covers all N paths. Zero-default notes cite only intervals that exist.
- No calculation or metric definition changed.

## 28. Analyst-anchored calibration, Tranche V-B: comprehensive operating, dependence and financing attribution (opt-in sensitivity counterfactuals)

Full specification and validation: [docs/AASC_TRANCHE_VB.md](AASC_TRANCHE_VB.md); decisions AASC-T5B-D1..D22. No canonical financial
calculation, contract semantic, metric definition, distribution family, copula, package limit or Tranche I–V-A methodology changes.

- **Question.** How much of the change from the approved reference evaluation to a stated set of alternatives is attributable to
  each alternative, measured as exact Shapley values on the identical random innovations. Results are model-implied sensitivity
  estimates for a synthetic borrower: population contributions, not causal explanations, not calibrated default probabilities.
- **Players** (at most 7): one marginal player per stochastic driver (alternative calibration specification / percentile assignment
  in every period on the unchanged approved forecast values, anchors and stochastic/fixed layout); the whole latent correlation
  matrix (one player); common persistence phi in [0, 1) (one player); each supported financing change group (one player each).
- **Common random numbers.** Every coalition reuses the reference run's innovations e (same seed and draw order) through the existing
  recursion Z_1 = F e_1, Z_t = phi Z_(t-1) + sqrt(1 - phi^2) F e_t and the existing marginal maps; F is the reference pivoted-Cholesky
  factor for the reference matrix (exactly) and, for an alternative matrix, its pivoted-Cholesky factor rotated by the orthogonal
  Procrustes solution towards the zero-padded reference factor (deterministic one-sided Jacobi SVD; singular values <= 1e-10 x
  max(1, s_max) are zero; |Q'Q - I| <= 1e-12). Valid for singular matrices and rank changes; continuous as the alternative matrix
  approaches the reference.
- **Evaluation.** The empty coalition and financing-only coalitions go through the Tranche IV route unchanged (the empty coalition is
  the reference evaluation bit-for-bit; financing-only coalitions reconcile to attribute_structures). Other coalitions regenerate paths
  and run the Tranche IV deterministic core with full canonical parity and input validation on every path. Any refusal makes the
  coalition infeasible with its reason, and then no Shapley result is published.
- **Metrics.** Cumulative horizon default frequency, borrower EL and lender EL over all N paths; lender expected NPV only when every
  path of every coalition is resolved and representable. Lender IRR is shown for the reference and the target, not attributed.
- **Shapley.** v(S) is evaluated for all 2^K coalitions (2^K x N <= 128,000 path evaluations, enforced before computing); per-path
  Shapley values use the exact combinatorial weights (fractions, converted once to floating point, as in Tranche IV) with per-path
  efficiency checked (<= 1e-9 relative) and a reconciliation residual;
  one-at-a-time effects v({i}) - v({}) and interactions (Shapley minus one-at-a-time) are reported; standard errors and intervals
  describe Monte Carlo sampling only. Levels are correctly rounded means (fsum / N, the Tranche IV convention); on Python 3.10 they
  can differ from the canonical credit aggregate (builtin sum) by a few ulp. Common-random-number variance reduction is measured per run (paired vs independent-seed
  standard errors), not assumed.
- **Governance.** Opt-in route (comprehensive.py; dashboard section 9) requiring acknowledgement; alternatives are SENSITIVITY
  COUNTERFACTUAL documents, never calibrations, approvals or ledger entries; the reference must be issued live and CURRENT. The
  attribution artifact binds every input identity and carries CURRENT / HISTORICAL status; it is session-only (JSON download).
- **V-A presentation corrections (comment 7996745711).** A same-path comparison is shown HISTORICAL after the term-sheet edits change;
  the package-size display refreshes on workspace identity and content. Presentation only.
- **Review corrections AASC-VB-R01..R05 (comment 8017470168; docs/AASC_TRANCHE_VB.md section 11; DECISIONS AASC-T5B-D12..D17).**
  - **R01: numerics.** Uncertainty, Shapley aggregation and the CRN study use the IV-R09 scale-safe rule. Values up to 1e150 use the
    unchanged direct arithmetic; larger ones are normalised. Non-representable quantities are unavailable with a reason, and the
    other metrics are kept. The aggregate reconciliation is checked before publication.
  - **R02: ownership and authority.** Settings, baseline, specification and groups are used only as private canonical copies.
    Authority is re-checked before computation, before each coalition (token-gated), after each counterfactual execution (the
    Tranche IV publication guard, or its documented equivalent) and immediately before publication. Changes refuse publication,
    including partial results and CRN studies. Artifacts carry an integrity digest registered as issued: altered artifacts are
    INVALID, and status recomputes the live specification fingerprint.
  - **R03: input validation.** Malformed matrix, marginal and persistence inputs are refused with typed reasons before conversion.
    Normalised settings are used on every route, so omitted discount and hurdle rates keep the credit attribution.
  - **R04: financing scope.** Only origination `set_facility_term` changes on the five editable fields, with provenance, are
    accepted in the backend, before any coalition work.
  - **R05: historical results.** Computing and inspecting are separated in the dashboard. Matching results remain visible read-only
    with their status; partial evidence is shown and exportable without Shapley values.
- **Second review corrections AASC-VB-R06..R08 (comment 8048956974; docs/AASC_TRANCHE_VB.md section 12; DECISIONS AASC-T5B-D18..D22).**
  - **R06: precision.** Values above 1e150 are scaled by an exact power of two, so differences are preserved, rather than divided by
    the largest magnitude.
    - Per-path efficiency, an exact internal aggregate and reconciliation of the published numbers are all checked. Published numbers
      that cannot reconcile at 1e-9 × max(1, |total change|) make the metric unavailable (`numerical_limitation`).
    - Mean differences are single exact sums, and variances use the corrected two-pass formula when it is material.
    - The dashboard uses the backend criterion, and ordinary results are unchanged.
  - **R07: authority and status.**
    - A complete reference evaluation is required before any work.
    - Status validates the live groups' scope and full identity.
    - The shortcut token binds the ledger objects and full history contents.
  - **R08: typed refusals.** Oversized integers, nested calibration-spec types and ChangeRequest field types get typed refusals before
    any conversion.

## 29. OID, upfront fees and lender IRR on Deal A / Deal B (FEE-1, FEE-2)

Code: `credit_engine/closing.py`, both engines, `credit_engine/timing/returns.py`, `credit_engine/aasc/contractual/lender.py`
(AASC-LENDER-3). Tests: `tests/test_closing_fees.py`.

**What the two terms do**

| Term | Base | Cash at closing |
|---|---|---|
| OID (`oid_pct`, term loans) | funded principal | The lender funds principal x (1 - OID). The borrower owes the full principal |
| Upfront fee (`upfront_fee_pct`, any facility) | funded principal; the commitment for a revolver | Paid to the lenders in cash |

Interest, amortization, claims, EAD and LGD stay on the principal owed. Our lender receives its share of both.

**Who pays** (`closing_costs_paid_from`)
- `opening_cash` (default): the borrower's opening cash falls by OID and fees. Less cash can mean more defaults.
- `sources_and_uses`: the opening cash entered is already after these costs, so only the lender's return changes.
If the costs exceed opening cash, the run is refused.

**Hand check (FX-1).** Two years at 9% on 100: par flows (-100, 9, 109) give an IRR of 9.00%. With 2% OID the flows
are (-98, 9, 109) and the IRR is 10.15%. A one-year loan with 98 out and 109 back returns 109 / 98 - 1 = 11.22%.

**Lender IRR on the dated engine (FEE-2).** For each path, the lender's dated flows are netted by day. The IRR is the annual effective rate r with
sum of flow x (1 + r)^-(days / 365) = 0. Every path is replayed and must equal its batch outcome.
- Loans outstanding at the horizon are valued at principal plus accrued PIK owed. This is a valuation convention, not a repayment, and it
  flatters a weak borrower. The number of such paths is shown.
- Flows that change sign more than once get a rate only if the running total changes sign once. Otherwise the path has no single IRR and is counted.
- A position that is funded and never receives anything is -100%.
- The reported mean and median are over paths with an IRR. They are model-implied under synthetic assumptions, not forecasts.

**Not modeled:** tax deduction of amortized OID and fees (none is taken, which slightly overstates tax), arranger or adviser fees, OID or fees on
replacement facilities, a lower claim for unamortized OID in an insolvency, call premiums, prepayment fees and exit fees.

**Identity.** A contract without these terms has the same normalized terms, fingerprints and results as before. OID needs schema V05-CONTRACT-2.
Lender-return records carry version AASC-LENDER-3, so evaluations saved under the earlier version must be run again.

## 30. Default remedies: between a missed payment and a default (RMD-1)

Code: `credit_engine/remedies.py` (the rules), `credit_engine/waterfall.py` and `credit_engine/timing/ledger.py` (applied before the default test).
Tests: `tests/test_default_remedies.py`.

Earlier versions called any unpaid amount a default on the same day, even USD 0.01 million. Real credit agreements often give the borrower or its
lenders something to do first. The financing terms can now state five remedies. **Without them nothing changes:** results and fingerprints are the same.

| Remedy | What happens | Terms that must be stated |
|---|---|---|
| PIK toggle | Cash interest of term loans is added to principal, with a premium rate | months of interest allowed; premium; optional leverage condition |
| Principal deferral | Scheduled principal moves to maturity, for a fee added to principal | months allowed; fee; leverage condition |
| Sponsor equity cure | The sponsor pays in exactly the missing cash | uses; amount per use; leverage condition |
| Payment grace | Interest and fees may be paid some days late. Taxes and principal have no grace | days (1 to 90) |
| Maturity extension | All maturing facilities move out by whole years; fee added to principal; higher margin; no scheduled principal | uses; years; fee; margin; leverage condition |

**Rules**
1. Revolver draws come first, as before. The remedies apply to what is still missing.
2. The first three are applied in the order of the table and only if together they cover the whole shortfall. Otherwise none is used.
3. Only the amount needed is used, junior facilities first.
4. Nothing is assumed to succeed. The leverage condition (total debt / EBITDA) stands for the decision of the lenders or the sponsor, whose behaviour is
   not modeled. EBITDA that is unknown or not positive fails the condition. Only a PIK toggle may be unconditional, because it can be a contractual right.
5. If grace runs out, the default is dated on the last day of grace. Late amounts are paid before anything newer in the same class.
6. Every use, and every refusal with its reason, is in the event ledger (dated engine) or in `remedy_log` (annual engine).

**Hand checks.** A loan of 100 at 9% with 8 of cash: 1 of interest is paid in kind. With a 1% premium, debt becomes
100 + 1 + (1/9 x 100 x 1%) = 101.11. A maturity of 100 extended for a 1% fee and a 2% higher margin: debt 101, next year's interest 101 x 11% = 11.11.

**The two engines**

| | Dated engine (Deal A / Deal B) | Annual engine (underwriting dashboard, `model.py`) |
|---|---|---|
| EBITDA tested | last released LTM | the year's EBITDA |
| Months used | the months of the interest or principal period | 12 per year |
| Payment grace | applied | no credit: a year-end model cannot see a delay of days |

**What it means for the results**
- Default frequency can fall. Exposure and LGD can rise, because debt was added and time was lost. Read them together.
- "No default" means none before the horizon. A remedy can move the problem past it. The app shows how many rescued paths default later.
- Interest still within grace at the horizon counts as performing, and the app shows how many paths that is.
- Attribution treats each remedy as its own change (`set_default_remedy`).

**Not modeled:** default interest, tax deduction of remedy premiums and fees, a paydown as a condition of extending, waivers, covenant resets, new collateral, a sponsor's
own decision model, cures of failed covenant tests (section 20 only observes them), and court or insolvency processes. These are mechanics of stated
terms, not a legal reading of a credit agreement.

**Reading the terms from a document.** The deal-sheet reader recognizes "Payment Grace Period", "PIK Toggle", "Principal Deferral", "Sponsor Equity Contribution"
and "Maturity Extension". Each term is cited and must be confirmed. A term that the clause does not state clearly has no value, and the document
cannot be applied until the analyst supplies it. "Equity Cure" next to a financial covenant stays information-only: it cures a failed test, not a missed payment.
