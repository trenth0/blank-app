# AASC Phase II: executive summary

Status: **PROPOSAL ONLY**, revision 2, 2026-12-28 (UTC), on main `e3f0d95`. It answers the independent review of the first draft (document 17). No
calculation, existing test or CI setting changed. Nothing here is approved, and no implementation has started.

**In one paragraph.** The calculation core works and has been independently reviewed. It cannot yet be used on a real deal, mainly because
there is no way to load a complete deal and prove that the engine reproduces the analyst's own model. The next step is to build exactly that, on
synthetic data. The specification is now detailed enough to start: every field, line, tolerance, refusal, state and test case is written down.

## 1. Where the project stands

- **Built and reviewed:** annual contractual engine, contract checks, analyst-anchored simulation, model-implied credit risk, lender cash
  flows and returns, same-path comparison, exact Shapley attribution, and records that reveal changes.
- **Built but separate:** an engine that works on actual dates, and covenant monitoring. AASC cannot use either.
- **Not there:** import of a complete deal, comparison with the analyst's model, OID and fees, PIK for a limited period, delayed-draw loans,
  condition-dependent pricing, and any evidence from real defaults.

## 2. What can be used now

For **learning, demonstration and research on synthetic deals**: three-case forecasts, calibration, simulation, comparison of five loan
terms, attribution, and saving and restoring results. Fifteen new hand-worked cases, from a performing loan to a three-facility default, agree
with the engine on all 661 figures compared.

## 3. What prevents use on a real transaction

1. **No proof against the source model.** Today's check compares the program with itself.
2. **Partial import.** Only operating assumptions come from Excel. Two unit mistakes were accepted without a specific warning in testing.
3. **Missing loan terms.** OID, lender fees and time-limited PIK are refused, so a lender IRR would be incomplete.
4. **Forecasts shorter than the lender's exposure.** Returns are then defined only for paths that resolve in time.
5. **Mid-year closings.** The first version will accept exact closing anniversaries only.
6. **No empirical support.** Simulated default frequencies are the result of assumptions.

## 4. What to build next

1. **P2-0** Test-time headroom. The slowest CI job has used 22.8 of 25 minutes. One repeated read of
   the same stored text causes most of it. A trial on a scratch copy halved the running time of the whole suite, with all 1,922 tests passing.
2. **P2-1** One synthetic deal from Excel to attribution, through an enforced reconciliation. **This is the proposed first product tranche.**
3. **P2-2** Margin and PIK by year; OID and fees in lender returns.
4. **P2-3** First real case, deterministic only.
5. **P2-4** The same case, simulated, with sensitivities.
6. **P2-5 and P2-6** Committee report, simpler dashboard, outside review.

## 5. The rules that matter most

- **Reconciled means reconciled.** All three cases, every required line, within a tight tolerance. Nobody can waive a line.
- **The program gives the authority, not a label.** Only the workflow can issue it, and any change to the inputs removes it.
- **Statistics come after proof.** Calibration is approved separately, once the deterministic model is shown to match.
- **Missing terms are refused**, or run later as a separately named hypothetical case that is not the actual deal.
- **Units need an outside check.** If every amount is 1,000 times too large, no ratio changes. Only an amount from another document reveals it.

## 6. Decisions the owner needs to make

| To start | Decide |
|---|---|
| P2-0 | P10 (order of work); P14 for its second part, a speed change in approved code |
| P2-1 | P1 (import), P4 (workflow), P5 (tolerances), P6 (unsupported terms), P7 (EBITDA definition), P10, P13 (scope) |
| A real case | P2 (real information in a public repository), P3 (dates), P6 (hypothetical cases), P9 (pricing), P11 (horizon) |

Document 16 gives alternatives and risks for all fourteen.

## 7. What a successful Clearwater demonstration looks like

- An analyst's own model loads without retyping, and each number can be traced to its cell and source.
- Bear, base and bull are reproduced line by line.
- Terms that cannot be modelled are either developed first or named in the title of a hypothetical case.
- The simulation then shows what a traditional memo cannot: how often and when liquidity or refinancing fails, what the lender loses, and which
  assumption matters most.
- A credit professional agrees that the **limits are clear**.

It is **not** a success if the audience leaves believing the default frequency is a real PD.

**Today's obstacle.** No Clearwater workbook was found in the project. Public filings give the outline, not the final loan agreement, fees, opening cash
or an analyst's downside case. Several committed terms cannot be modelled yet. **No Clearwater IRR, default frequency or expected loss is given.**

## 8. What the project could become

A tool that sits beside an analyst's Excel model: it checks the model, adds a consistent downside distribution, tests loan terms on the same
scenarios, and explains the result to a committee with its limits stated. With legal access to real loan data and outside validation, it could
later support portfolio monitoring. Without them, it should remain an aid to judgment, not a rating or pricing system.

## Documents

| | |
|---|---|
| [01 Capability audit](01_CAPABILITY_AUDIT.md) | What runs, what does not, and how it was checked |
| [02 Integration architecture](02_INTEGRATION_ARCHITECTURE.md) | Workflow and authority, dates, data rules, performance |
| [03 Excel input specification](03_EXCEL_INPUT_SPEC.md) | Workbook, units, refusals, what cannot be detected |
| [04 Clearwater compatibility](04_CLEARWATER_COMPATIBILITY.md) | Public facts, term matrix, 15 workstreams |
| [05 Reconciliation specification](05_RECONCILIATION_SPEC.md) | Equations, tolerances, exceptions, withheld results |
| [06 Analyst workflow and dashboard](06_ANALYST_WORKFLOW.md) | Stages, approvals, layouts |
| [07 Committee report and attribution](07_IC_REPORT_DESIGN.md) | 22 sections, Shapley presentation |
| [08 Model risk](08_MODEL_RISK_ROADMAP.md) | Ten kinds of risk, validation roadmap |
| [09 Implementation roadmap](09_ROADMAP.md) | Tranches, two sequences, deferred issues |
| [10 Transaction package](10_TRANSACTION_PACKAGE.md) | The canonical record and its fields |
| [11 Reference cases](11_REFERENCE_CASES.md) | 15 hand-worked cases, 15 refusals, 20 discrepancies |
| [12 Lender economics](12_LENDER_ECONOMICS.md) | Features, mechanics, future fixtures |
| [13 Decision support](13_DECISION_SUPPORT.md) | Twelve committee questions, risk-return frontier |
| [14 P2-0 specification](14_P2-0_SPEC.md) | CI running time |
| [15 P2-1 specification](15_P2-1_IMPLEMENTATION_SPEC.md) | Ten milestones |
| [16 Decision register](16_DECISION_REGISTER.md) | Fourteen proposed decisions |
| [17 Response to the review](17_REVIEW_RESPONSE.md) | Finding by finding |
| [`spec/`](spec/) | Machine-readable fields, lines, codes, workflow, cases, example package |
| [`evidence/`](evidence/) | Scripts and saved output (synthetic data; not application code) |
