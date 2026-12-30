# 3. Standardized Excel input and mapping specification

Status: **PROPOSED** format `AASC-DEAL-TEMPLATE-1`, revision 2 (after review P2-R04 and P2-R05). Not implemented.

**Machine-readable parts:** every field in `spec/field_inventory.csv`; a complete example layout in `spec/example_workbook_layout.csv`; the package it
produces in `spec/example_deal_package.json`. Document 10 explains the package.

## 3.1 Three approaches compared

| Criterion | 1. Standard template | 2. Mapping an existing workbook | 3. CSV / JSON interchange |
|---|---|---|---|
| Implementation complexity | Medium: fixed cells, existing reader | High for a whole deal; exists for operating drivers | Low |
| Analyst convenience | Good if the tabs live **inside** the analyst's workbook and link to it | Best at first use; redone when the model changes | Poor |
| Financial reliability | High: one meaning per cell, declared units | Medium: a wrong map can look plausible | High once produced |
| Auditability | High: link formula and source cell recorded | High per cell; the reviewer must follow the map | Medium |
| Formula compatibility | Any formula, because only saved results are read | Same | None needed |
| Reproducibility | High | Depends on the model's layout | Highest |
| Error detection | Best: labels, dates and checks are designed in | Generic checks only | Schema checks only |
| Scalability across deals | High | Low to medium | High |
| Future AI-assisted reading | Good target, with human approval | Hard to verify | Best machine format |

**Recommendation (PROPOSED, decision P1): approach 1 for the analyst, stored as approach 3.** The analyst copies the template tabs into the
existing model and links each cell. The importer writes one canonical JSON package, which becomes the approved record. Mapping whole existing
workbooks waits until two or three real models show which layouts recur.

If the model has macros or exceeds the limits, the analyst saves a macro-free copy with the template tabs pasted as values. The links are then
not available, and the package says so.

## 3.2 Workbook structure

| Tab | Shape | Content | Needed |
|---|---|---|---|
| `A_Control` | list | Template version, basis flags, units, currency, frequency, period basis, preparer, recalculation statement | yes |
| `B_Transaction` | list | Deal, borrower, type, closing date, every period end date | yes |
| `C_SourcesUses` | list | Each source and use, with the facility it funds | yes |
| `D_Opening` | list | Opening revenue, EBITDA, cash, minimum cash, debt, tax mode, working capital if needed | yes |
| `E_Forecast_BEAR`, `_BASE`, `_BULL` | matrix | Operating lines F01 to F10 by period | yes, all three |
| `E_Forecast_…_Notes` | list | EBITDA definition, working-capital basis, meaning of the case | yes |
| `F_Facilities` | list per facility | Terms, amortization by period, and the declarations NONE or 0 for unsupported terms | yes |
| `G_Structure` | list | Sweep, revolver cash rule, maturity funding, covenants, hedges, letters of credit | yes |
| `H_RefiRecovery` | list | Refinancing and recovery assumptions, one set for all three cases | yes |
| `I_Outputs_BEAR`, `_BASE`, `_BULL` | matrix | The analyst model's own results for the lines of document 05 | yes |
| `I_Outputs_…_Event` | list | Default period and type, method flags, rounding if any | yes |
| `J_Calibration`, `K_Dependence` | list, matrix | Proposed percentiles, distributions, correlations | optional; imports as **proposals** only |
| `L_Sources` | list | One row per source, with evidence status | yes |
| `M_TermsRegister` | list | Every known contract term not entered elsewhere | yes; "none" must be typed |

**Cell rules.** List tabs hold label in A, value in B, unit in C, source in D, comment in E. Matrix tabs hold code in A, label in B, unit in C,
source in D and periods from E onwards. Period end dates stand in row 2. The importer reads the **label, unit and date beside every value** and
refuses the value if any of them is not what the template expects at that address.

## 3.3 Units, signs and blanks

- **Money:** one declared unit for the workbook: `USD`, `USD_THOUSANDS` or `USD_MILLIONS`. The conversion to USD millions is exact. The page
  shows raw value, unit, factor and result together.
- **Rates:** decimals only, `0.045` for 4.5%.
- **Signs:** costs, capex, working-capital investment, taxes, interest, draws and repayments are positive in the direction their name states. A
  **release** of working capital is a negative investment (RC-A2).
- **Blank is not zero.** Blank, `N/A` and `0` are three different things. Zero must be typed. `N/A` is allowed only where the template offers it.
- **No silent defaults.** The engine has defaults for several terms, such as the rate floor, sweep eligibility and use of excess cash for the
  revolver. The importer never uses them: the workbook must state each one.

## 3.4 Fields

The inventory has 141 fields. It accounts for all 65 inputs that the canonical engine accepts (`evidence/check_field_inventory.py`). For each field
it gives tab, type, unit, whether it is required, status, engine input, validation, and the code used when it is missing or invalid.

| Status in P2-1 | Fields | Meaning |
|---|---|---|
| Supported | 103 | Read and used, or read and checked |
| Conditional | 15 | Supported only for the stated values; otherwise refused |
| Unsupported | 12 | Must be declared as none, zero or not applicable; anything else is refused |
| Deferred | 11 | The engine could run it, or it could be stored; P2-1 refuses it or marks it not used |

**Conversions that need care**

| Input | Converted to | Refused when | Note shown to the analyst |
|---|---|---|---|
| Revenue level | growth rate | the previous level is zero or negative | – |
| Capex, tax D&A in dollars | % of that period's revenue | the result is outside 0 to 1 | In simulation these amounts will move with revenue |
| Cash compensation, other costs | stays in dollars | negative | In simulation these amounts will **not** move with revenue |
| Working capital: cash flow | % of the revenue change | the change is below 0.1% of revenue, or the result is outside −1 to 1 | In simulation it follows the revenue change |
| Working capital: balance | change in balance, then as above | opening working capital is missing | The opening balance must be on the closing date |

If working capital is zero in a flat year, the percentage is zero. If it is not zero while revenue is flat, the engine cannot represent it, and the
import is refused.

**One set of market assumptions.** Refinancing and recovery inputs must be the same in the three cases, because the simulation uses one set for every
path. Case-specific values are refused (`E-REFI-01`, `E-REC-01`).

## 3.5 Periods and contract dates

- Annual periods that end on exact anniversaries of closing. Fiscal years, quarters and stubs are refused.
- Each period end date is read from the workbook **and** calculated. They must be equal.
- Maturity must be an exact anniversary. No rounding, and no option to accept a rounded date.
- Every line must have a value for every period. A shorter line is refused.
- The page compares the horizon with each facility's maturity, and states whether lender returns can be complete.

## 3.6 Formulas and saved results

The importer reads two things for each cell: the saved result and the formula text. It **never calculates a formula**, never runs a macro and never
opens a link.

| Cell | Result |
|---|---|
| Typed number, text or date | Read; recorded as typed |
| Formula with a saved result | Read; recorded as calculated, with the formula text |
| Formula with no saved result | Refused `E-CELL-01`: "Open the file in Excel, recalculate, save, and import again" |
| Formula with a saved error, such as `#REF!` | Refused `E-CELL-02` |
| Text or true/false where a number is needed | Refused `E-CELL-03` |
| Formula that refers to another workbook | Refused `E-CELL-04` in any required cell |
| Cell in a hidden sheet, row or column | Refused in a required cell `E-CELL-05` |

**Is the saved result up to date?** The file cannot prove it. A saved result can be older than its inputs, and nothing inside the file reveals that
reliably. A checksum does not help: it only shows that the bytes, or a total, are what they were. The specification therefore uses:

1. a statement by the analyst: who recalculated and saved the file, and when;
2. a refusal if the workbook is marked "recalculate on load", unless the tabs were pasted as values;
3. independent recalculation of everything the template itself defines: totals, growth, margins, sources and uses, and the source model's identities;
4. the full reconciliation, which fails if inputs and outputs come from different calculations.

If the **whole** workbook is old but consistent with itself, none of these will notice, except an independent anchor or the analyst.

## 3.7 Independent anchors

Before validation can pass, a person types at least four amounts **into the app**, with their units, from a document **other than the workbook**:
opening revenue, opening EBITDA, opening debt and opening cash. Each must agree with the converted workbook value to the precision typed (at least three
significant digits).

- If no separate document exists, the status is `PROVISIONAL – UNITS NOT INDEPENDENTLY CONFIRMED`. The deal can be viewed but cannot be approved.
- Synthetic deals follow the same rule. Their fixture includes a separate closing statement.
- An anchor copied from the same workbook proves nothing. The program cannot detect that, so the analyst confirms the source by name.

## 3.8 Cross-statement checks at import

| Check | Code |
|---|---|
| Total sources = total uses | `E-SU-01` |
| Debt in sources = principal of each facility = total opening debt | `E-SU-02`, `E-OPEN-05` |
| Cash to balance sheet = opening cash | `E-OPEN-03` |
| Period 1 opening balances in the outputs = opening tab | `E-OPEN-03`, `E-OPEN-05` |
| History for period 0 = opening revenue, if supplied | `W-HIST-01` |
| Reported EBITDA + named adjustments = adjusted EBITDA, if supplied | `E-EBITDA-02` |
| Levels agree with growth rates and margins, if both are supplied | `E-FCST-02` |
| CFADS build, cash, debt, claims and lender identities on the source's own outputs (document 05) | `E-OUT-04` |
| Bear ≤ base ≤ bull is **not** required, but every reversal is shown | `W-FCST-07` |
| Growth above 100%, or a rate that looks like a percentage typed as a number (`2` for 2%) | `W-FCST-08` |
| A facility matures after the forecast ends | `W-HOR-01` |

## 3.9 What the checks cannot detect

Notes (`W-`) must be acknowledged one by one. Refusals (`E-`) cannot be acknowledged away.

`evidence/detection_limits.py` applies four errors to the hand cases:

| Error | Identities | Column total | Anchor |
|---|---|---|---|
| Every money amount and output 1,000 times too large, unit undeclared | **not detected** | recomputed with the error | detected |
| One line 1,000 times too large | detected | changed | – |
| Two revenue periods swapped | **not detected** | **unchanged** | **not detected** |
| The whole workbook old, but consistent | **not detected** | **unchanged** | only if an anchor has moved |

Consequences:

- Consistent scale errors leave every ratio unchanged. **Only an independent amount can reveal them.**
- Swapped periods are found by the date beside each value, and by reconciliation with the engine. A sum check does not find them.
- If an analyst swaps two values and their dates, or types a wrong number in both the model and the anchor, no program check will notice.
- No acceptance test may claim that unit errors are "always" detected. Tests use stated corruptions, and this list is part of the user guide.

## 3.10 Security model

| Threat | Rule | Exists today? |
|---|---|---|
| Macros | `.xlsm`, `.xlsb`, `.xls` and any file with macro content refused | yes |
| Code or formula execution | None. Read with a parser, never with Excel | yes |
| External links | Never followed; refused in required cells | partly (flagged) |
| Zip bombs, huge files | 20 MB file, 50 MB expanded, 500 parts, 100:1 ratio, 50 sheets, 250,000 cells | yes |
| Hostile XML, unsafe paths | Entity and DOCTYPE declarations and unsafe paths refused | yes |
| Text that acts as a formula when exported | Cells that start with `=`, `+`, `-` or `@` are escaped in every CSV or workbook the program writes | to check in P2-1 |
| Text that acts as code in a page | Shown as plain text only | to check in P2-1 |
| Leaks through logs | Codes and cell addresses, not values, for `restricted` packages | new |
| Unknown attacks | The reader reduces known risks. It does not prove a file safe. Open only files from people you trust | stated |

## 3.11 Versions and digests

| Item | Purpose |
|---|---|
| File digest (SHA-256 of the bytes) | Identifies the exact file |
| Extraction digest | Covers every cell read: address, type, raw value, saved result, formula text, neighbouring label, unit and date |
| Template version | One version per layout. An unknown version is refused; versions are never guessed or upgraded silently |
| Package version | Rises with every import. Any new file digest is a new version, even if the numbers are the same |
| Reader version | Program and library versions, because a different reader could read a file differently |

Digests identify content. They do not prove that it is correct, current, or written by the person named.

## 3.12 Unsupported contract terms

Every facility and structure tab contains a row for each common unsupported term. The analyst must type `NONE`, `0` or `NOT APPLICABLE`. Leaving it
blank is refused, so a term cannot be forgotten silently. Known terms with no row go in `M_TermsRegister`.

- A blocking term with an active value refuses the import and names the later tranche.
- The analyst cannot change a term's class (document 05, section 5.9).
- The program can only check what is declared. **It cannot know about a term nobody typed in.** The analyst confirms that the register is complete.

## 3.13 Refusal messages

Each message has a code, the place, what was found, why it matters and what to do.

| Code | Example text |
|---|---|
| `E-UNIT-05` | Opening revenue is USD 200,000.0 million in the workbook but USD 200.0 million in your closing statement. The workbook unit is probably wrong. Check `A_Control!B7` |
| `E-CELL-01` | `E_Forecast_BASE!F5` holds a formula with no saved result. Recalculate and save in Excel, then import again |
| `E-DATE-05` | `E_Forecast_BULL!G2` says 2030-01-31. Period 3 must end on 2030-01-15, three years after closing. Fiscal-year forecasts are not supported yet |
| `E-DATE-06` | Term loan matures on 2030-06-30, which is not an anniversary of closing. Dates are never rounded. This deal needs the dated engine (P2-7) |
| `E-SU-01` | Sources are 800.0 and uses are 795.0 (USD m). Difference 5.0. Correct the workbook; no balancing line is added |
| `E-TERM-01` | `F_Facilities` states OID of 1.0%. The engine cannot model OID, so lender returns would be wrong. Planned: P2-2 |
| `E-TERM-03` | PIK is limited to two years. The engine supports PIK for the whole life only. Planned: P2-2 |
| `E-HOR-02` | The lender keeps 25% of the replacement loan. That exposure continues after the forecast. Not supported in P2-1 |
| `E-WC-03` | Period 2 working capital is 1.2 but revenue changes by only 0.1. The engine expresses working capital as a share of the revenue change |
| `E-REG-02` | "Equity cure" is not a known term type, so it is treated as blocking |

**Example report**

```
SYN-1 v2 · file 4f1c… · USD_THOUSANDS → USD millions (÷ 1,000)                       IMPORT REFUSED
REFUSED  F_Facilities!B16   OID 0.01                         E-TERM-01  not supported; planned P2-2
REFUSED  C_SourcesUses      sources 800.0, uses 795.0        E-SU-01    difference 5.0
REFUSED  E_Forecast_BULL!F5 formula without a saved result   E-CELL-01  recalculate, save, import again
NOTE     E_Forecast_BULL    margin falls below the base case in period 3   W-FCST-07
346 of 349 values read · nothing was changed · fix the workbook and import again
```

## 3.14 The example

`SYN-1` is an invented deal: a term loan of 300, three annual periods, and three cases. Its inputs and outputs are the hand-worked cases RC-A1,
RC-A1-BEAR and RC-A1-BULL of document 11. The layout lists 372 cells. The package holds 349 field values with cell, raw value, unit, converted value
and source. No Excel file was created: that is the first step of P2-1.
