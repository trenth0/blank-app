# 5. Deterministic reconciliation specification

Status: **PROPOSED** method `AASC-SOURCE-RECON-1`. Not implemented. All tolerances and thresholds below need owner approval.

## 5.1 Purpose, and the difference from today's check

| | Existing `deterministic_reconciliation` | Proposed source reconciliation |
|---|---|---|
| Compares | AASC adapter with the canonical engine | The **analyst's model** with the canonical engine |
| Answers | Did the program feed the engine correctly? | Does the engine reproduce the underwriting case? |
| Cases | Base | Bear, base and bull |
| Status | Stays, unchanged | Added before it |

It is mandatory before any stochastic evaluation of a real transaction.

## 5.2 Three-way design

Two numbers that differ do not show which is wrong. Three do.

- **S**: the source model's result, read from `K_ModelOutputs`.
- **E**: the canonical engine's result, from the approved package.
- **H**: an independent recalculation from the same package. It is a short separate program, written from METHODOLOGY, that imports no
  engine code. It covers supported annual terms only and **is never published as a result**.

| S vs E | E vs H | S's own identities | Reading |
|---|---|---|---|
| agree | agree | hold | Match |
| differ | agree | hold | Method difference, mapping error or a source-model rule: classify (5.6) |
| differ | agree | **fail** | Source-model error |
| any | **differ** | any | Suspected implementation error in E or H: **stop** |

H reduces but does not remove shared error: both follow METHODOLOGY, so a wrong rule there would appear in both.

## 5.3 Line items and formulas

All money is in USD millions, and flows are positive in the direction named. `t` is the period. The formulas are those the engine runs today.

| # | Line | Formula on the engine side | Class |
|---|---|---|---|
| 1 | Revenue | R(t) = R(t−1) × (1 + growth) | flow |
| 2 | EBITDA | R × margin | flow |
| 3 | Operating cash flow | EBITDA − other operating cash costs − cash taxes − working-capital investment (**before** interest and capex) | flow |
| 4 | Capital expenditure | R × (maintenance % + growth % × (1 − reduction)) | flow |
| 5 | Change in working capital | % × (R(t) − R(t−1)); positive uses cash | flow |
| 6 | Cash taxes | tax rate × max(0, EBITDA − other costs − tax D&A − cash interest − fees − PIK), after the NOL rule | flow |
| 7 | Free cash flow | Line 3 − line 4 − cash interest − commitment fees (before principal) | flow |
| 8 | Beginning cash | ending cash of t−1 | balance |
| 9 | Ending cash | beginning cash + free cash flow + draws − principal repaid from cash; plus any funding gap in a default year, so that cash stops at zero | balance |
| 10 | Beginning debt | ending debt of t−1 | balance |
| 11 | Ending debt | beginning + draws + PIK + replacement funding − principal repaid or refinanced | balance |
| 12 | Cash interest | Σ opening principal × (max(reference, floor) + cash spread); commitment fees shown separately | flow |
| 13 | PIK interest | Σ opening principal × PIK rate | flow |
| 14 | Revolver draws | min(need to restore minimum cash, availability) | flow |
| 15 | Revolver repayments | min(drawn, cash above minimum) | flow |
| 16 | Scheduled amortization | min(principal, % × original principal) | flow |
| 17 | Mandatory repayments | sweep % × max(0, free cash flow − amortization), capped at cash above the minimum | flow |
| 18 | Debt maturities | principal due in the maturity year | flow |
| 19 | Gross and net leverage | debt ÷ EBITDA; (debt − cash) ÷ EBITDA; undefined if EBITDA ≤ 0 | ratio |
| 20 | Interest coverage | EBITDA ÷ (cash interest + commitment fees) | ratio |
| 21 | Debt-service coverage | (EBITDA − other costs − taxes − capex − working capital) ÷ (cash interest + fees + scheduled amortization) | ratio |
| 22 | Liquidity headroom | year-end cash + undrawn revolver commitment − minimum cash | balance |
| 23 | Refinancing obligations | principal maturing, amount refinanced, and any gap | flow |
| 24 | Default timing | first period with a payment or maturity default, and its type | event |
| 25 | Recovery proceeds | the waterfall of METHODOLOGY 7 | flow |
| 26 | Lender cash flows | share × (interest + fees + principal + recovery − funding), by period and facility | flow |

**Notes.** Line 21 is not an engine column today, but every input to it is. Line 3 is before interest, so it is not the reported cash flow from
operations; the source line must be stated on the same basis. Line 22 uses the full undrawn commitment. Where a borrowing limit
applies, the engine's start-of-year `draw_capacity` is shown beside it. Lines 24–25 apply only if the source model has a default test. If it does not, they are
`NOT_IN_SOURCE` and are listed, not passed.

**Identities each side must meet by itself:** cash roll-forward (9), debt roll-forward (11), free cash flow (7), sources = uses at period
0, and Σ facility balances = total debt.

## 5.4 Unit normalization

1. The source value is multiplied by the exact factor of the declared scale. No other scaling is allowed.
2. Signs are changed only by the direction declared for that line in the template, and shown.
3. Percentages are decimals.
4. Period labels must match by **end date**, never by column position.
5. The report shows raw source value, normalized source value, engine value, difference and percentage.

## 5.5 Tolerances and materiality (PROPOSED, AASC-P2-P5)

**Tie-out tolerance:** the largest difference treated as equal.

| Class | Tolerance |
|---|---|
| Inputs echoed to the engine | 1e-9 relative |
| Flows and balances | greater of USD 0.01 million and 0.01% of the source value |
| Ratios | 0.01x |
| Events (default period and type) | exact |
| E against H | 1e-9 relative, or 1e-9 USD million |

**Materiality:** a difference this large blocks unless it is fully explained.

| Class | Material when above |
|---|---|
| Flows | 0.5% of that period's source EBITDA (absolute value) |
| Balances | 0.25% of opening total debt |
| Ratios | 0.05x |
| Lender cash flow | 0.5% of the lender's first-year contractual interest |
| Events | any difference |
| Drift | the sum of same-direction differences over the horizon exceeds twice the period threshold |

- If a base is zero or negative, the absolute 0.01 rule applies and the line is marked "relative test not available".
- A difference between tie-out and materiality still needs a class and a comment. It does not block.
- Tolerances are a versioned, fingerprinted profile, stored with the result. A change creates a new profile and voids earlier passes.
  **There is no setting on the page that loosens a tolerance.**

## 5.6 Exception classes

| Code | Class | Example | Needed to clear |
|---|---|---|---|
| R0 | Match | within tie-out | – |
| R1 | Source rounding | the source line is rounded to 0.1 | show that the difference is no more than half the displayed unit |
| R2 | Convention difference | average-balance interest | a registered **bridge** that calculates the difference independently; the residual must be within tie-out |
| R3 | Mapping or input error | wrong column, scale or sign | correct and re-import |
| R4 | Source-model error | the source's own debt roll-forward fails | correct the source, or acknowledge and exclude the line with a reason |
| R5 | Unsupported method | leverage-based pricing | registered, with quantified effect or an approved approximation |
| R6 | Suspected engine or recalculation error | E differs from H | stop; investigate as a defect |
| R7 | Unexplained | anything else | **always blocks when material** |

**No balancing entries.** A bridge is a calculation from approved inputs. It is never the leftover difference itself. "Other" and "plug" lines are
not allowed, engine inputs may not be changed to force agreement, and residuals stay visible.

### Registered bridges proposed for the first version

| Bridge | Calculation |
|---|---|
| B1 Average-balance interest | rate × ((opening + closing) ÷ 2 − opening), per facility, with its tax and cash effects carried forward |
| B2 Day-count interest | opening principal × rate × (actual days ÷ 360 − 1) |
| B3 Book versus cash taxes | source book tax − source cash tax, from separate source lines |
| B4 Fees or OID amortized in interest expense | the source's non-cash amortization line |
| B5 Working-capital definition | balance change against % of revenue change |

Bridges that affect cash carry into later years through interest, sweep and tax. Each must therefore be computed by re-running **H** with
the source's convention, not by adjusting one year alone. **H with convention X, minus H, is the bridge.** This keeps the engine untouched.

## 5.7 Telling causes apart

- **Unsupported method or implementation error?** If the source uses a term listed in the unsupported register and the difference
  appears only in the lines that term affects, it is R5. If E and H disagree on a *supported* term, it is R6. A term that is supported and
  still differs, while E = H, is a mapping or convention question, never "unsupported".
- **Source error or engine error?** Test the source's identities first. If they fail, the source is wrong whatever the engine shows. If they hold
  and E = H, check the declared method. Only E ≠ H points to the engine.
- **Order of investigation.** Work down the lines: revenue, EBITDA, capex, working capital, opening balances, interest, taxes, cash,
  debt, ratios. The first line that breaks is usually the cause. Later differences are marked "possibly caused by line n".

## 5.8 Minimum set and blocking rules

**Minimum source lines for a real transaction:** 1, 2, 4, 5, 6, 7, 9, 11, 12, 16, plus 13–15, 17 and 18 where the term exists. Lines 19–20
are recalculated if absent.

**Stochastic evaluation is blocked when any of these is true:**

1. The package is not approved, or changed after reconciliation.
2. Any of the three cases has not been reconciled.
3. A minimum line is missing.
4. Any R3 or R6 exists.
5. Any material R4 or R7 exists.
6. Any R5 has neither a quantified effect nor an approved approximation.
7. An R2 bridge leaves a residual above tie-out.
8. Default timing or type differs between S and E in a case where both test for it.
9. E and H disagree anywhere.

**A named analyst may accept** immaterial R1, R2, R4 and R5 items. Nobody can accept R3, R6 or a material R7; they must be fixed.

## 5.9 Retention and display

- Each run creates an immutable record: package fingerprint, engine and method versions, tolerance profile, all S, E and H values, classes,
  comments, approver, time, and a content fingerprint. A failed run is kept too.
- Status is CURRENT or HISTORICAL by the existing rule. A new package version makes it HISTORICAL.
- Evaluations and reports store the reconciliation ID.
- Display: a summary strip per case; a grid of lines by period (match, explained, blocked); a detail panel with raw values, source cell,
  formula, bridge and comment; a CSV download. Status is written in words as well as colour.

```
SOURCE RECONCILIATION   base · package v4 · profile RECON-TOL-1                     BLOCKED (1)
Line                  Y1        Y2        Y3        Y4        Y5
Revenue               match     match     match     match     match
Cash interest         R2 −0.41  R2 …      R2 …      R2 …      R2 …     bridge B1, residual 0.00
Ending debt           match     match     R7 +4.80  R7 +4.80  R7 +4.80 ◄ first break: year 3
E versus H            agree     agree     agree     agree     agree
```

## 5.10 Reference cases for the implementation

Synthetic and verified by `evidence/reference_cases.py`.

**RC-1.** Opening revenue 500, cash 40, minimum cash 20. Growth 10%, margin 30%, capex 3%, working capital 10% of the revenue change, tax 25%, tax
D&A 4%. Term loan 900, reference 4%, spread 5%, amortization 1%, no sweep.

| Line | Year 1 | Year 2 |
|---|---|---|
| Revenue / EBITDA | 550.0 / 165.0 | 605.0 / 181.5 |
| Capex / working capital | 16.5 / 5.0 | 18.15 / 5.5 |
| Cash interest | 81.0 | 80.19 |
| Cash taxes | 15.5 | 19.2775 |
| Free cash flow | 47.0 | 58.3825 |
| Ending cash / debt | 78.0 / 891.0 | 127.3825 / 882.0 |

The hand figures and the existing engine agree exactly.

**RC-2.** The same deal with average-balance interest in the source, amortization paid at year-end. Year 1: source interest 80.595; bridge
−0.405 in interest, +0.10125 in tax, +0.30375 in ending cash. Expected result: R2 with zero residual. Year 2 must include the effect
of year 1.

**Injected defects**, each of which must be caught with the class shown:

| Case | Defect | Expected |
|---|---|---|
| RC-5 | Scale declared as millions, values in thousands | BLOCK at import, R3 |
| RC-6 | Capex entered as negative | BLOCK at import, R3 |
| RC-7 | Output range shifted one column | BLOCK by period date |
| RC-8 | Source debt roll-forward off by 5.0 in year 3 | R4 |
| RC-9 | Source PIK ends after year 2 | R5, with the effect shown |
| RC-10 | Recalculation deliberately altered in the test | R6, stop |
| RC-11 | Unexplained 4.8 in year 3 | R7, material, first break in year 3 |
| RC-12 | Difference of 0.02 on every line | classified, not blocking, unless drift applies |

(RC-3 and RC-4 belong to the pricing tranche; see document 09.)
