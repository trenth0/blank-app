# 15. P2-1 implementation specification: synthetic transaction ingestion and deterministic reconciliation

Status: **PROPOSED. Not authorized.** Written so that work can start as soon as the owner approves it.

## 15.1 Result

One synthetic deal goes through the whole chain, in Python and on screen:

> Excel import → validation → approved inputs → line-by-line reconciliation → approved reconciliation → authorized simulation → credit and lender
> results → attribution

No later contract feature is needed. No approved calculation changes.

## 15.2 Exact scope

| In | Out (refused with a code) |
|---|---|
| Synthetic deals, actual terms of the synthetic deal | Real deals; hypothetical cases |
| USD; three money units; annual periods on exact closing anniversaries; 1 to 10 periods | Other currencies; fiscal years; quarters; stubs; rounded dates |
| Term loans and revolvers; one spread, floor and PIK rate for life; amortization by period; undrawn fee | OID; lender fees; rates by period; elections; delayed draws; premiums; hedges; letters of credit; covenants |
| Revolver limit by period | Draw stops; revolver renewal |
| Sweep by free cash flow or cash balance, one percentage | Step-downs; thresholds |
| Refinancing first or cash first; all-or-nothing at maturity | Specified cash; partial closing; lender share in the replacement loan |
| No tax-loss carryforward, or one without expiry | Expiring losses; interest-deduction limit |
| Both recovery methods; one set of market assumptions | Case-specific market assumptions |
| Existing calibration, dependence, evaluation, comparison and attribution, unchanged | New statistical methods; larger limits |

Every item on the right has a refusal test.

## 15.3 Rules for the whole tranche

- Tests first. Each milestone starts with failing tests, and the failure output is kept as evidence.
- `credit_engine/waterfall.py`, `validation.py`, `contracts/` and `aasc/contractual/` are **not edited**. If a change seems necessary, stop and ask.
- Existing evaluation IDs of the shipped examples stay identical.
- No new dependency. Standard library, NumPy where already used, and the existing optional `openpyxl`.
- All fixtures are synthetic. No workbook from a real deal is opened, even locally, during P2-1.
- At most 90 seconds are added to the slowest CI job in total. Each milestone has a share.

## 15.4 Milestones

### M1 — Package and digests

| | |
|---|---|
| **Modules** | New `credit_engine/transaction/package.py`; reuses `contracts/hashing.py` |
| **Data contract** | `AASC-DEAL-1` (document 10); `spec/field_inventory.csv` becomes a table in code, with a test that the two are identical |
| **Tests first** | Round trip; key order does not matter; one changed character changes the digest; unknown key, repeated key, `NaN`, true for 1, wrong type refused; zero, not applicable and not available stay different |
| **Reference cases** | `spec/example_deal_package.json` |
| **Security and integrity** | Strict reading; immutable objects; no evaluation of text |
| **Dashboard** | None |
| **Performance** | Read and digest under 0.1 s; 3 s of CI |
| **Accept when** | The example loads, its digest is stable on Python 3.10, 3.12 and 3.13, and all 65 canonical inputs are accounted for |
| **Refuse when** | Any field is unknown, or a required one is missing |
| **Documents** | METHODOLOGY: new section on the package |
| **Depends on** | Owner decisions P1, P7, P13 |

### M2 — Template and reader

| | |
|---|---|
| **Modules** | New `transaction/importer.py`, `transaction/template.py`; `aasc/workbook.py` is called, not changed |
| **Data contract** | `AASC-DEAL-TEMPLATE-1`; `spec/example_workbook_layout.csv`; extraction digest over every cell read |
| **Tests first** | Each `E-CELL` code; label, unit or date beside the value wrong; hidden sheet, row, column; external link; macro file; same numbers in a new file give a new digest |
| **Reference cases** | SYN-1 workbook, built by a deterministic script with saved results in the file; DF-04 |
| **Security and integrity** | All existing limits; nothing calculated; damaged files give a clear refusal, never a crash; 200 random corruptions |
| **Dashboard** | None |
| **Performance** | Import under 3 s; 12 s of CI |
| **Accept when** | SYN-1 imports to exactly the example package values, with a cell for each; the owner opens the blank template in real Excel, links it, saves it, and it imports |
| **Refuse when** | Any `E-CTL`, `E-CELL`, `E-FRESH` condition holds |
| **Documents** | Template guide with what the checks cannot detect |
| **Depends on** | M1 |

### M3 — Validation

| | |
|---|---|
| **Modules** | New `transaction/validate.py` |
| **Data contract** | Validation report: code, place, found, reason, action; `spec/message_codes.csv` |
| **Tests first** | One failing test per code; anchors missing, wrong, or from the same workbook by name; leap-day closing; maturity three weeks late; blank against zero; engine defaults never used silently |
| **Reference cases** | RF-01 to RF-15; DF-02, DF-03 |
| **Security and integrity** | Every problem reported together; workbook text shown as plain text |
| **Dashboard** | None |
| **Performance** | Under 0.2 s; 5 s of CI |
| **Accept when** | SYN-1 validates; every refusal fixture gives exactly its code; the consistent thousand-fold error is found **only** through the anchors, and a test records that fact |
| **Refuse when** | Any `E-` code is present |
| **Documents** | Refusal list in the guide |
| **Depends on** | M2 |

**Review checkpoint A: import.**

### M4 — Assembly and deterministic cases

| | |
|---|---|
| **Modules** | New `transaction/assemble.py`; calls `ForecastLedger`, `ContractVersion`, `baseline_from_assumptions`, `forecast_contract` |
| **Data contract** | Engine inputs for three cases, each with a digest and a map back to package fields |
| **Tests first** | Every engine input equals the package (T3); three cases run; level-to-rate conversion returns the level to 1e-12; working-capital limits; no field reaches the engine without a package source |
| **Reference cases** | All 15 cases of document 11, entered as packages |
| **Security and integrity** | The contract gate runs with **no** acknowledgement |
| **Dashboard** | None |
| **Performance** | Three cases under 0.1 s; 5 s of CI |
| **Accept when** | Engine results equal the hand figures to 1e-9 |
| **Refuse when** | The gate or engine validation refuses anything |
| **Documents** | Conversion rules in METHODOLOGY |
| **Depends on** | M3 |

### M5 — Independent recalculation

| | |
|---|---|
| **Modules** | New `transaction/shadow.py`, importing only the standard library |
| **Data contract** | Same line codes as `spec/reconciliation_lines.csv` |
| **Tests first** | All hand cases; a test that the module imports nothing from `credit_engine`; 500 random supported deals against the engine |
| **Reference cases** | All 15, with facility detail for RC-A3 and RC-A6 |
| **Security and integrity** | Results marked "check only"; no function publishes them |
| **Dashboard** | None |
| **Performance** | 12 s of CI, including the random deals |
| **Accept when** | E and H agree to 1e-9 on every line of every case and random deal |
| **Refuse when** | A mechanism is not covered: H refuses, never guesses |
| **Documents** | A statement of what H does and does not prove |
| **Depends on** | M4. Written from METHODOLOGY, not from `waterfall.py` |

### M6 — Reconciliation

| | |
|---|---|
| **Modules** | New `transaction/reconcile.py` |
| **Data contract** | `spec/reconciliation_lines.csv`; profile `RECON-TOL-2`; immutable record |
| **Tests first** | Every DF case; both cash identities; each side of each tolerance; zero, negative, missing and not-applicable values; totals without cancellation; too-close-to-call; periods after default |
| **Reference cases** | RC-A1 family, RC-A2 to RC-A10, DF-01, DF-05 to DF-20 |
| **Security and integrity** | No parameter loosens a tolerance; failed runs are kept |
| **Dashboard** | None |
| **Performance** | Three cases under 1 s; 10 s of CI |
| **Accept when** | Each fixture gives exactly its expected code and verdict; the first draft's cash identity fails on RC-A4a, b, c and RC-A6; planted engine defects give X6 |
| **Refuse when** | Anything but X0 or X1 is present |
| **Documents** | METHODOLOGY: reconciliation section |
| **Depends on** | M4, M5; owner decision P5 |

**Review checkpoint B: reconciliation.** This is the financial core, and the best place for an independent reader to check cases by hand.

### M7 — Workflow and authority

| | |
|---|---|
| **Modules** | New `transaction/workflow.py` |
| **Data contract** | `spec/workflow.json`; event ledger; the two authorization objects and their bound digests |
| **Tests first** | WF-01, WF-02, WF-05 to WF-13, WF-17, WF-18; every transition in the specification, and every one that is not in it |
| **Reference cases** | SYN-1 |
| **Security and integrity** | Objects issued and registered in the process; live digests recalculated at each use; approval needs the displayed digest; blank names and reasons refused |
| **Dashboard** | None |
| **Performance** | 5 s of CI |
| **Accept when** | No sequence of public calls reaches a simulation authorization without all six earlier steps; random sequences of 1,000 calls agree with the specification |
| **Refuse when** | Any digest, state or object does not match |
| **Documents** | The limit: not a security boundary; names are not authenticated |
| **Depends on** | M6; owner decision P4 |

### M8 — Evaluation, comparison, attribution, export, restore

| | |
|---|---|
| **Modules** | New `transaction/evaluate.py`; calls `evaluate`, `edit_contract`, `compare_records`, `attribute_comprehensive` unchanged |
| **Data contract** | `TransactionEvaluation` with role, authorization and evaluation ID; export format |
| **Tests first** | WF-03, WF-04, WF-14 to WF-16, WF-19 to WF-22; result equals a direct `evaluate` call on the same inputs, bit for bit; the base path equals the reconciled base case |
| **Reference cases** | SYN-1 with 200 paths; one counterfactual; attribution with 2 players |
| **Security and integrity** | Checks before and after; nothing published on change; restore is always `HISTORICAL`; `restricted` export refused inside a Git tree |
| **Dashboard** | None |
| **Performance** | Extra time at most 10% of `evaluate`; 18 s of CI |
| **Accept when** | All 22 workflow cases pass; existing Shapley limits are unchanged and tested |
| **Refuse when** | An ordinary evaluation is offered |
| **Documents** | METHODOLOGY: authority section |
| **Depends on** | M7 |

### M9 — Pages

| | |
|---|---|
| **Modules** | New `workspace/ui/transaction_*.py`, `workspace/transaction_state.py`; one new page entry |
| **Data contract** | Pages read objects from M1 to M8 and never calculate |
| **Tests first** | Page tests: refused import, correction, approvals, failed and passed reconciliation, closed simulation page, historical and counterfactual labels, plain-text display of hostile labels |
| **Reference cases** | SYN-1; DF-01 on screen |
| **Security and integrity** | A page cannot approve by itself or on reload; the digest shown is the digest approved |
| **Dashboard** | Import and validation; reconciliation grid with cell detail; approvals; results with labels; states of document 06 |
| **Performance** | Page changes under 1 s apart from calculations; 12 s of CI |
| **Accept when** | The full chain works in real Chrome with keyboard only; screenshots kept |
| **Refuse when** | – (pages show refusals) |
| **Documents** | User guide |
| **Depends on** | M8 |

### M10 — Demonstration and handover

| | |
|---|---|
| **Modules** | `examples/transaction/`: template builder, SYN-1, a script that runs the chain |
| **Data contract** | – |
| **Tests first** | The script runs in CI at 200 paths |
| **Reference cases** | SYN-1; a second synthetic deal with a revolver, second lien, PIK and a bear-case default |
| **Security and integrity** | Scan of the change for private data |
| **Dashboard** | The recorded walk-through |
| **Performance** | Chain under 60 s on the test machine at 1,000 paths; 6 s of CI; before-and-after CI times reported |
| **Accept when** | Section 15.5 holds |
| **Refuse when** | – |
| **Documents** | HANDOFF, TASKS, QUEUE, DECISIONS, README |
| **Depends on** | M9 |

**Review checkpoint C: the complete tranche.** One pull request; stop for independent review; no merge by Claude.

## 15.5 Acceptance of the whole tranche

1. SYN-1 goes from file to attribution without retyping, and any result can be traced to workbook cells.
2. All 15 hand cases, 15 refusal cases, 20 discrepancy cases and 22 workflow cases give their stated outcome.
3. No required line can be waived. No label, flag, copied ID or restored file gives authority.
4. The approved engine, contract gate, evaluation, comparison and attribution files are unchanged, and existing evaluation IDs are identical.
5. The full suite passes on every CI job within the unchanged limits.
6. The guide lists what the checks cannot detect, and does not claim that unit errors are always found.

## 15.6 Open points

| Point | Default if the owner does not say otherwise |
|---|---|
| Tolerances of `RECON-TOL-2` | None: P5 must be decided first |
| Is the source stored rounded allowed at all? | Yes, within the small limit of document 05 |
| Who approves? | One person may give every approval; each is a separate act with a reason |
| Hosted app | Not used for transactions until reviewed |
