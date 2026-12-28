# 3. Standardized Excel input and mapping specification

Status: **PROPOSED** format `AASC-DEAL-TEMPLATE-1`. Not implemented. Section 3.2 describes what exists today.

## 3.1 Three approaches compared

| Criterion | 1. Standard template | 2. Mapping an existing workbook | 3. CSV / JSON interchange |
|---|---|---|---|
| Implementation complexity | Medium: fixed cells, existing reader | High for a whole deal; already built for operating drivers | Low |
| Analyst convenience | Good if the tabs live **inside** the analyst's own workbook and link to it | Best at first use; the map must be redone when the model changes | Poor: analysts do not work in JSON |
| Financial reliability | High: one meaning per cell, declared units | Medium: a wrong map can still look plausible | High once produced |
| Auditability | High: link formula and source cell are both recorded | High per cell, but a reviewer must follow the map | Medium: the origin of the numbers is lost |
| Formula compatibility | Any Excel formula, because only saved results are read | Same | None needed |
| Reproducibility | High | Medium: depends on the model's layout | Highest |
| Error detection | Best: checks can be designed into the tabs | Limited to generic checks | Schema checks only |
| Scalability across deals | High | Low to medium | High |
| Future AI-assisted reading | Good target format with human approval | Hard to verify | Best machine format |

**Recommendation (PROPOSED, AASC-P2-P1): use approach 1 for the analyst, and store the result as approach 3.**

- The analyst copies the template tabs into the existing model and links each cell to it with ordinary formulas. The numbers are not
  retyped, and the model itself is untouched.
- The importer reads the saved results and writes one canonical JSON package, `AASC-DEAL-1`. That package is the approved record.
- The existing cell mapping (approach 2) stays for operating drivers. Extending it to a whole deal should wait until two or three real
  models show which layouts recur.

If the model has macros or exceeds the size limits, the analyst saves a macro-free copy with the template tabs pasted as values. The
package then records that the links were not available.

## 3.2 What exists and is reused

| Existing | Where | Kept |
|---|---|---|
| Safe `.xlsx` reading, limits, macro refusal, cached results only | `aasc/workbook.py` | as is |
| Explicit cell mapping with preview and confirmation | `preview_mapping`, `confirm_import` | as is |
| Forecast template (long format) | `aasc/template.py` | as is; the new operating tab produces the same points |
| Point record with source, cell, formula status, workbook fingerprint | `aasc/schema.py` | reused for every imported field |

## 3.3 Conventions for every field

- **Money.** The workbook declares one scale: `USD`, `USD_THOUSANDS` or `USD_MILLIONS`. The importer converts to USD millions by an exact
  factor and shows raw value, factor and result side by side. A single line may not override the scale.
- **Rates.** Decimals only: `0.045` for 4.5%. A cell formatted as a percentage that shows 4.5% already holds `0.045`.
- **Signs.** Costs, capex, working-capital investment, taxes, interest, repayments and draws are **positive** numbers in the direction
  named by the field.
- **Periods.** Columns are periods 1 to N, with period 0 for opening and −1, −2 for history. Each column carries a period end date.
- **Blank is missing**, never zero. Zero must be typed.
- **Every numeric field also records:** raw value, normalized value, sheet and cell, formula text, whether the result was typed or
  calculated, source ID and comment.
- **Behaviour codes** used below:
  - `BLOCK`: the package stays `DRAFT`.
  - `WARN`: shown; must be acknowledged one by one.
  - `NOT AVAILABLE`: the dependent calculation is withheld with a reason.

In the tables, "Req." is R (required), O (optional) or C (conditional). "Engine input" names the existing input, or `none` when the field is
new and has no effect on calculations.

## 3.4 Tab `A_Control`

| Field | Type | Req. | Units | Allowed values | Engine input | Validation | Missing or invalid |
|---|---|---|---|---|---|---|---|
| template_version | text | R | – | `AASC-DEAL-TEMPLATE-1` | none | exact match | BLOCK |
| transaction_basis | choice | R | – | `synthetic`, `real` | none | – | BLOCK |
| confidentiality | choice | R | – | `public`, `restricted` | none | `restricted` blocks export unless confirmed | BLOCK |
| money_scale | choice | R | – | three scales above | none (conversion) | no default; compared with magnitude checks | BLOCK |
| frequency | choice | R | – | `annual` | period frequency (annual) | quarterly refused until authorized | BLOCK |
| timeline_convention | choice | R | – | `closing_anniversary`, `synthetic_full_year` | none | see document 02, section 2.6 | BLOCK |
| conversion_rule | text | C | – | free text | none | required if the source uses fiscal years | BLOCK |
| prepared_by, prepared_on | text, date | R | – | – | `source.author` | not in the future | BLOCK |
| model_file_name | text | R | – | – | `source` | – | BLOCK |
| cell_checksum | number | R | – | formula in the template | none | equals the sum recomputed by the importer | BLOCK (shifted cells) |

## 3.5 Tab `B_Transaction`

| Field | Type | Req. | Units | Allowed values | Engine input | Validation | Missing or invalid |
|---|---|---|---|---|---|---|---|
| deal_id | text | R | – | letters, digits, `_`, `-` | forecast `deal_id` | unique in the workspace | BLOCK |
| deal_name | text | R | – | – | `borrower` | – | BLOCK |
| industry | text | R | – | – | none | – | WARN |
| business_model | text | O | – | – | none | – | shown as "not provided" |
| transaction_type | choice | R | – | `acquisition`, `refinancing`, `add_on`, `recapitalization`, `other` | none | – | BLOCK |
| ownership | text | R | – | – | none | – | WARN |
| reporting_currency | choice | R | – | `USD` | baseline `currency` | other currencies refused | BLOCK |
| closing_date | date | R | – | valid date | none on the annual route | before period 1 ends | BLOCK |
| fiscal_year_end | month-day | R | – | valid | none on the annual route | – | BLOCK |
| forecast_periods | integer | R | years | 1–10 | `forecast_years` | ≤ 10 (AASC limit); warn if shorter than the longest maturity | BLOCK / WARN |
| ebitda_definition | text | R | – | – | none | says whether stock compensation and add-backs are included | BLOCK |
| enterprise_value | number | O | money | > 0 | none (not a recovery input) | – | NOT AVAILABLE |

## 3.6 Tab `C_Opening` (period 0) and `D_SourcesUses`

| Field | Type | Req. | Units | Allowed values | Engine input | Validation | Missing or invalid |
|---|---|---|---|---|---|---|---|
| opening_revenue | number | R | money | > 0 | `company.opening_revenue` | ties to period 1 level and growth | BLOCK |
| opening_ebitda | number | R | money | any | none (check, leverage display) | ties to history if supplied | BLOCK |
| opening_cash | number | R | money | ≥ 0 | `company.opening_cash` | equals cash after closing in `D_SourcesUses` | BLOCK |
| minimum_cash | number | R | money | ≥ 0 | `company.minimum_cash` | warn if above opening cash | BLOCK |
| opening_debt_total | number | R | money | ≥ 0 | none (check) | equals the sum of facility balances | BLOCK |
| tax_loss_mode | choice | R | – | modes of METHODOLOGY 3.1 | `company.tax_loss_carryforward` | explicit; no default | BLOCK |
| tax_loss_balance | number | C | money | ≥ 0 | same | required by the mode | BLOCK |
| history (revenue, EBITDA, capex, tax, periods −3 to 0) | number | O | money | – | historical forecast points where a driver exists; otherwise none | columns are dated | NOT AVAILABLE |
| each source and use | number | C | money | ≥ 0 | none, except the facility balances and opening cash they fund | total sources = total uses within the tie-out tolerance | BLOCK when `real` |

Sources and uses lines: each facility funded, sponsor equity, rollover equity, balance-sheet cash used; purchase price, debt repaid, fees by
type, OID, cash to the balance sheet, other (named).

## 3.7 Tab `E_Operating` (by scenario: bear, base, bull; by period)

| Field | Type | Req. | Units | Allowed values | Engine input | Validation | Missing or invalid |
|---|---|---|---|---|---|---|---|
| revenue (level) | number | R, or growth | money | > 0 | derived `revenue`; converted to `revenue_growth` | growth = level ÷ previous level − 1, displayed | BLOCK |
| revenue_growth | number | R, or level | decimal | > −1 | `revenue_growth` | if both are given they must agree within 1e-6 relative; **warn if above 1.0** | BLOCK |
| ebitda (level) or ebitda_margin | number | R | money or decimal | margin ≤ 1 | `ebitda_margin` | same agreement rule | BLOCK |
| maintenance_capex_pct, growth_capex_pct | number | R | decimal | 0–1 | same names | may be derived from a level ÷ revenue | BLOCK |
| growth_capex_reduction_pct | number | O | decimal | 0–1 | same | default 0, shown as an assumption | default |
| working capital: **one** of (a) cash investment, (b) % of revenue change, (c) balance | number | R | money or decimal | (b) −1 to 1 | `working_capital_pct_incremental_revenue` | the method must be named. (a) and (c) are divided by the revenue change; refused if that change is near zero or the ratio is outside −1 to 1 | BLOCK |
| other_operating_cash_costs | number | R | money | ≥ 0 | same | costs below EBITDA; type 0 if none | BLOCK |
| cash_tax_rate, tax_da_pct | number | R | decimal | 0–1 | same names | – | BLOCK |
| reference_rate | number | R | decimal | > −1 and < 1 | `reference_rate` | same dates as the periods | BLOCK |
| source_id | text | R | – | an ID in `L_Sources` | `source` | must exist | BLOCK |
| commentary | text | R for bear and bull | – | – | `commentary` | – | WARN |
| scenario_definition | text | R per scenario | – | – | – | what the case represents | BLOCK |
| other drivers (retention, bookings, pricing) | number | O | as registered | registry | recorded, **not used** by the engine | labelled "not used" | NOT AVAILABLE |

## 3.8 Tabs `F_Facilities` and `G_Schedules`

| Field | Type | Req. | Units | Allowed values | Engine input | Validation | Missing or invalid |
|---|---|---|---|---|---|---|---|
| facility_id | text | R | – | letters, digits, `_`, `-` | `id` | unique; same terms and amount under two IDs is flagged as a possible duplicate | BLOCK / WARN |
| facility_type | choice | R | – | `term_loan`, `revolver` | `type` | others go to `M_UnsupportedTerms` | BLOCK |
| opening_principal | number | R | money | ≥ 0 | same | sums to opening debt | BLOCK |
| commitment | number | C (revolver) | money | ≥ principal | same | – | BLOCK |
| maturity_date | date | R | – | after closing | converted to `maturity_year` | must be a whole anniversary under T1; otherwise the rounding is shown and approved | BLOCK |
| reference_rate_name | text | R | – | one name per deal | shared `reference_rate` | two benchmarks refused | BLOCK |
| cash_spread | number | R | decimal | 0 to < 1 | same | warn above 0.15 | BLOCK |
| rate_floor | number | R | decimal | 0 to < 1 | same | type 0 if none | BLOCK |
| pik_rate | number | R | decimal | 0 to < 1; 0 for revolvers | same | constant for life; anything else is unsupported | BLOCK |
| amortization_pct by period | number | R (term loan) | decimal of original principal | 0–1 | same | sum ≤ 1 | BLOCK |
| commitment_fee | number | C (revolver) | decimal | 0 to < 1 | same | flat | BLOCK |
| upfront_fee_pct, oid_pct | number | R | decimal | 0 today | **none: refused above 0** | recorded in the register until authorized | see register |
| repayment_priority, recovery_priority | integer | R | – | ≥ 1 | same | – | BLOCK |
| lender_share | number | R | decimal | 0–1 | same | at least one above 0 | BLOCK |
| sweep_eligible | yes/no | R | – | – | same | – | BLOCK |
| sweep method and percentage | choice, number | R | – | three methods; 0–1 | `cash_sweep` | one per deal | BLOCK |
| repay_revolver_from_excess_cash, maturity_funding, shortfall treatment | choice | R | – | engine values | same names | no silent default: the engine default is shown and accepted | BLOCK |
| replacement terms | several | O | – | METHODOLOGY 2 | `replacement.*` | default: the lender exits | default shown |

## 3.9 Tab `H_MarketRecovery`

| Field | Type | Req. | Units | Allowed values | Engine input | Validation | Missing or invalid |
|---|---|---|---|---|---|---|---|
| refinancing: available, max_leverage, min_interest_coverage, spread, term_years | mixed | R | x, decimal, years | METHODOLOGY 2 | `market.refinancing.*` | rationale required | BLOCK |
| recovery method, multiple, normalized_ebitda | choice, number | R / C | x, money | ≥ 0 | `recovery.*` | rationale required; compared with the entry multiple for information | BLOCK |
| restructuring_cost_pct, priority_claims | number | R | decimal, money | 0–1; ≥ 0 | same | – | BLOCK |

## 3.10 Tabs `I_Calibration` and `J_Correlation`

| Field | Type | Req. | Units | Allowed values | Engine input | Validation | Missing or invalid |
|---|---|---|---|---|---|---|---|
| treatment per driver | choice | R | – | `stochastic`, `fixed` | run layout | – | BLOCK for simulation |
| distribution | choice | C | – | `piecewise_normal_quantile`, `piecewise_student_t_quantile`, `bounded_piecewise_normal_quantile`, `deterministic` | calibration `method` | existing eligibility rules | BLOCK for simulation |
| bear and bull percentiles | number | C | probability | strictly between 0 and 1, either side of the median | calibration anchors | existing rules | BLOCK for simulation |
| student_nu | number | C | – | existing envelope | `nu` | source needed | BLOCK for simulation |
| lower and upper bound | number | C | driver unit | within the driver's economic range | bounds | anchors strictly inside | BLOCK for simulation |
| rationale | text | R | – | – | approval rationale | not blank | BLOCK for simulation |
| correlation matrix with row and column names | number | C (2 or more stochastic drivers) | – | −1 to 1 | dependence `matrix` | symmetric, unit diagonal, positive semidefinite; **never repaired** | BLOCK for simulation |
| persistence | number | C | – | 0 ≤ value < 1 | `phi` | no default | BLOCK for simulation |
| seed | integer | R | – | existing range | `seed` | – | BLOCK for simulation |
| number_of_paths | integer | R | – | 2–20,000 | `n_paths` | cell limit 600,000 | BLOCK for simulation |
| terminal_claims, discount_rate, hurdle_rate | choice, number | R, O, O | decimal | existing | return settings | `terminal_claims` has no default | BLOCK / NOT AVAILABLE |

Importing a calibration creates a **draft**. The existing approval steps for each marginal and the dependence specification still apply.

## 3.11 Tabs `K_ModelOutputs`, `L_Sources`, `M_UnsupportedTerms`

**`K_ModelOutputs`** holds the analyst model's own results by scenario and period, for the 26 lines in document 05. All are optional in the
file, but a real transaction needs the minimum set in section 5.8 before it can be reconciled. Each line also states its method: interest on
opening or average balance; taxes cash or book; and so on. None of these values ever feeds a calculation.

**`L_Sources`** has one row per source: `source_id`, title, type (`filing`, `management`, `analyst`, `lender_document`, `market_data`),
document date, page or section, link, and `status` (`disclosed`, `analyst_estimate`, `assumption`). A field with no valid source is
`BLOCK` for a real transaction.

**`M_UnsupportedTerms`** has one row per provision the engine cannot run: name, description, source, effect on the eight areas in
document 04, and proposed treatment (`exclude_and_disclose`, `approximate`, `block`). The importer adds a row for every refusal the contract gate
returns. It never removes one.

## 3.12 Workbook safety

| Hazard | Protection | Exists today? |
|---|---|---|
| USD versus USD millions | One declared scale; raw and normalized values shown; revenue, EBITDA and debt ratios compared with plausible ranges; tie to reported history | No. A thousands line passes today |
| Percent versus decimal | Cell format check; growth above 1.0 warned; levels and rates must agree | Partly. Warning starts at 3.0 |
| Annual versus quarterly | Declared frequency; period end dates must be 12 months apart; four-quarter sum check against history | Partly (declared only) |
| Wrong signs | Named positive directions; negative values in cost, capex and interest lines block or warn; reconciliation shows the doubled difference | Partly (bounds) |
| Formula errors | `#REF!`, `#DIV/0!` and others block | Yes |
| Missing cached values | Recorded as missing, blocks required fields | Yes |
| Stale calculations | "Recalculate on load" warning; control checksum; the template's own totals are recomputed and compared | Partly (warning only) |
| Hidden or unsupported assumptions | Hidden sheets flagged; external links flagged; unsupported-terms tab required | Partly |
| Duplicate facilities | Unique ID; near-duplicate terms flagged | Partly (ID only) |
| Inconsistent horizons | Every line must cover periods 1 to N; the longest maturity is compared with N | Partly |
| Wrong maturity dates | Must follow closing; term in years displayed for confirmation | No |
| Debt that does not reconcile | Facilities = opening debt = sources and uses | No |
| Shifted cell references | Row labels and period dates are read next to each value and must match; control checksum | Partly (template headers) |
| Unknown sources | `source_id` required and must exist | Partly (free text) |

**Mandatory steps, in order:** import preview → structured validation report → explicit mapping confirmation → package version with
source cells → deterministic reconciliation → analyst approval → immutable provenance in every evaluation.

**Further rules**

- Formulas are never evaluated. Their text is stored for tracing only and shown as plain text.
- Text from a workbook is escaped before display or export, including cells that start with `=`, `+`, `-` or `@`.
- The importer guards against common problems. It is **not** proof against every malicious file, as `workbook.py` already states.
- No AI-generated assumptions. Any later AI reader could only fill a `DRAFT`, with a quoted source for each value.

## 3.13 Example of the validation report

```
Package synthetic-ref v3 · DRAFT · workbook sha256 4f1c… · scale USD_THOUSANDS → USD millions (÷ 1,000)
BLOCK  F_Facilities!D7   first_lien principal 900,000 (900.0) + revolver 0 ≠ opening debt 950.0   difference −50.0
BLOCK  L_Sources         E_Operating!F12 uses source_id "MGMT-9", which does not exist
WARN   E_Operating!G9    revenue growth 1.20 (120%) is above 100%: confirm it is not a percentage typed as a number
WARN   B_Transaction     forecast ends in year 5; first_lien matures in year 7: lender returns need a terminal treatment
INFO   142 values read · 97 formulas with saved results · 45 typed · 0 missing · 3 unsupported terms registered
```
