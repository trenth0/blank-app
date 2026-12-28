# AASC Phase II: executive summary

Status: **PROPOSAL ONLY**, 2026-12-28 (UTC), on main `e3f0d95`. Architecture, feasibility and planning. No calculation, test or CI setting changed.
Nothing here is approved, and no implementation has started.

**In one paragraph.** The calculation core works and has been independently reviewed. It cannot yet be used on a real deal, mainly because
there is no way to load a complete deal and prove that the engine reproduces the analyst's own model. The recommended next step is to
build exactly that, on synthetic data, before any real transaction or any new method.

## 1. Where the project stands

- **Built and reviewed:** annual contractual engine, contract checks, analyst-anchored simulation, model-implied credit risk, lender cash
  flows and returns, same-path comparison, exact Shapley attribution, and tamper-evident records.
- **Built but separate:** an engine that works on actual dates, and covenant monitoring. AASC cannot use either.
- **Not there:** import of a complete deal, comparison with the analyst's model, OID and fees, PIK for a limited period, delayed-draw loans,
  condition-dependent pricing, and any evidence from real defaults.

## 2. What can be used now

For **learning, demonstration and research on synthetic deals**: three-case forecasts, calibration, simulation, comparison of five loan
terms, attribution, and saving and restoring results. A deterministic case with simple terms can also be checked by hand: two years of a test
deal matched hand arithmetic exactly.

## 3. What prevents use on a real transaction

1. **No proof against the source model.** Today's check compares the program with itself.
2. **Partial import.** Only operating assumptions come from Excel. Two unit mistakes were accepted without a specific warning in testing: thousands
   entered as millions, and 2% growth typed as `2`.
3. **Missing loan terms.** OID, upfront fees and time-limited PIK are refused, so a lender IRR would be incomplete.
4. **Forecasts shorter than the loan.** Without a forecast to maturity, and with outstanding claims left unresolved, returns are available
   only for paths that default.
5. **Mid-year closings** need a stated conversion.
6. **No empirical support.** Simulated default frequencies are the result of assumptions.

## 4. What to build next

Sequence A, demonstration-first:

1. **P2-0** Test-time headroom. Checks now use up to 22.7 of the 25 allowed minutes.
2. **P2-1** Deal package, standard workbook and line-by-line reconciliation, on synthetic data. **This is the proposed first tranche.**
3. **P2-2** Margin and PIK by year; OID and fees in lender returns.
4. **P2-3** Clearwater, deterministic only.
5. **P2-4** Clearwater, simulation, with sensitivities.
6. **P2-5 and P2-6** Committee report, simpler dashboard, outside review.

The alternative, building all missing terms first, delays any real test until about nine tranches are done. Both plans share their first
three steps, so choosing between them can wait.

## 5. Decisions the owner needs to make

**Now, to start P2-1**

- Accept Sequence A and P2-1 as the next tranche, with P2-0 first (P10).
- Accept the import approach (P1), package states and gate (P4), reconciliation tolerances and blocking rules (P5), treatment of unsupported terms
  (P6) and the EBITDA basis (P7).

**Before any real case**

- Rules for real information in this public repository (P2). The current rule is "synthetic data only".
- Timeline (P3), pricing conventions (P9), and forecasts to maturity (P11).

**Later:** attribution of returns (P8) and rules for a pricing search (P12).

## 6. What a successful Clearwater demonstration looks like

- An analyst's own model loads without retyping, and each number can be traced to its cell and source.
- Bear, base and bull are reproduced line by line, with every difference explained.
- Terms that are not modelled are listed with their likely effect.
- The simulation then shows what a traditional memo cannot: how often and when liquidity or refinancing fails, what the lender loses, and which
  assumption matters most.
- A credit professional agrees that the **limits are clear** and that the ranking of risks makes sense.

It is **not** a success if the audience leaves believing the default frequency is a real PD.

**Today's obstacle.** No Clearwater workbook was found in the project. Public filings give the outline: a $2,700 million term loan, a $325 million
revolver, a $500 million delayed-draw loan, and management forecasts to 2030. They do not give the final loan agreement, fees, opening
cash or an analyst's downside case. Document 04 lists what the owner would need to supply. **No Clearwater IRR or default estimate is given.**

## 7. What the project could become

A tool that sits beside an analyst's Excel model: it checks the model, adds a consistent downside distribution, tests loan terms on the same
scenarios, and explains the result to a committee with its limits stated. With legal access to real loan data and outside validation, it could
later support portfolio monitoring. Without them, it should remain an aid to judgment, not a rating or pricing system.

## Documents

| | |
|---|---|
| [01 Capability audit](01_CAPABILITY_AUDIT.md) | What runs, what does not, and how it was checked |
| [02 Integration architecture](02_INTEGRATION_ARCHITECTURE.md) | Components, states, timeline, data rules, performance |
| [03 Excel input specification](03_EXCEL_INPUT_SPEC.md) | Approach, fields, workbook safety |
| [04 Clearwater compatibility](04_CLEARWATER_COMPATIBILITY.md) | Public facts, term matrix, what is missing |
| [05 Reconciliation specification](05_RECONCILIATION_SPEC.md) | Formulas, tolerances, blocking rules, test cases |
| [06 Analyst workflow and dashboard](06_ANALYST_WORKFLOW.md) | Stages, approvals, lender economics, layouts |
| [07 Committee report and attribution](07_IC_REPORT_DESIGN.md) | 22 sections, Shapley presentation |
| [08 Model risk roadmap](08_MODEL_RISK_ROADMAP.md) | What is unproven and what evidence would take |
| [09 Implementation roadmap](09_ROADMAP.md) | Tranches, two sequences, decisions, deferred issues |
| [`evidence/`](evidence/) | Audit scripts and their saved output (synthetic data; not application code) |
