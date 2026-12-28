# 2. Real-transaction integration architecture

Status: **PROPOSED**, revision 2 (after review P2-R01 to P2-R05). Nothing in this document is implemented or approved. Existing behaviour is
described only where stated.

## 2.1 Design principles

1. **The analyst's model stays the source.** The program checks it and builds on it. It does not replace it.
2. **One set of inputs, many calculations.** The approved deal package feeds the deterministic cases, the simulation and the report.
3. **Reuse before building.** Existing schemas, ledgers, the contract gate and the engines stay as they are; new code sits in front.
4. **Refuse rather than approximate silently.** P2-1 has no waiver for a required line and no approximation route.
5. **Authority is an object, not a label.** A result belongs to a reconciled deal only if the workflow issued it.
6. **Nothing deal-specific.** Clearwater is data, not code. No module may name a borrower.

## 2.2 Data flow

```
workbook bytes ─► safe reader ─► extraction ─► DEAL PACKAGE ─► validation ─► input approval
                 (existing        (every cell,   (canonical      (unit anchors,
                  workbook.py)     digest)        JSON, digest)   dates, identities)
                                                                        │
                    ┌───────────────────────────────────────────────────┤
                    ▼                                                   ▼
          AASC forecast ledger (existing)                contract version (existing gate)
                    └───────────► BEAR / BASE / BULL deterministic ◄────┘
                                          │
                                          ▼
                 RECONCILIATION: source model │ engine │ independent recalculation
                                          │
                                          ▼
                     approval ─► RECONCILIATION AUTHORIZATION  (issued object)
                                          │
        marginal and dependence approvals ┤ (existing ledgers, separate approvals)
                                          ▼
                              SIMULATION AUTHORIZATION  (issued object)
                                          │
                                          ▼
                 evaluate_transaction ─► existing evaluate, unchanged ─► TRANSACTION EVALUATION
                                          │
                                          ▼
                       comparison ─► attribution ─► report ─► export (restores as HISTORICAL)
```

## 2.3 New components

| Component | Proposed location | Purpose | Builds on |
|---|---|---|---|
| Package | `credit_engine/transaction/package.py` | `AASC-DEAL-1` record (document 10) | `aasc/schema.py`, `contracts/hashing.py` |
| Workbook reading | `credit_engine/transaction/importer.py` | Standard tabs (document 03) | `aasc/workbook.py`, extended for text and dates |
| Validation | `credit_engine/transaction/validate.py` | Units, dates, completeness, cross-statement checks, terms register | contract gate |
| Assembly | `credit_engine/transaction/assemble.py` | Package to existing inputs | `baseline_from_assumptions`, `ContractVersion` |
| Independent recalculation | `credit_engine/transaction/shadow.py` | Second calculation for supported terms; imports no engine module | none, by design |
| Reconciliation | `credit_engine/transaction/reconcile.py` | Document 05 | rows of `forecast_contract` |
| Workflow | `credit_engine/transaction/workflow.py` | States, event ledger, issued authorizations | pattern of `aasc/contractual/record.py` |
| Wrappers | `credit_engine/transaction/evaluate.py` | Evaluation, counterfactual, comparison, attribution, report, export, restore | existing public functions |
| Pages | `workspace/ui/transaction_*.py` | Document 06 | existing service layer |

`AASC-FORECAST-1`, `V05-CONTRACT-2`, `evaluate`, `compare_records` and `attribute_comprehensive` are not changed.

## 2.4 The workflow

The machine-readable version is `spec/workflow.json`. `evidence/check_workflow_spec.py` explores every reachable combination of state and
evidence, and also confirms that it notices four planted faults.

| # | State | Reached by | Exact requirement |
|---|---|---|---|
| 1 | `DRAFT` | opening a deal, or any change to its sources | – |
| 2 | `IMPORTED` | `import_package` | Every mapped cell read; no missing, error or text value in a required field; digests recorded |
| 3 | `VALIDATED` | `validate` | No blocking problem; independent anchors agree; no active unsupported term |
| 4 | `INPUTS_APPROVED` | `approve_inputs` | A named analyst approves the **displayed** package digest |
| 5 | `RECONCILED` | `reconcile` | Verdict `RECONCILED` for all three cases (document 05) |
| 6 | `RECONCILIATION_APPROVED` | `approve_reconciliation` | A named analyst approves the displayed reconciliation record. **Issues the reconciliation authorization** |
| 7 | `STOCHASTIC_APPROVED` | `approve_stochastic` | Every marginal and the dependence specification are approved and current in the existing ledgers, on the same forecast version; the set is confirmed under this reconciliation |
| 8 | `SIMULATION_AUTHORIZED` | `authorize_simulation` | An approved, current AASC run and fixed return settings. **Issues the simulation authorization** |
| 9 | `ANALYZED` | `evaluate_transaction` | The evaluation's own manifest equals the authorization, field by field |
| 10 | `HISTORICAL` | a later version, a restore | Permanent. Readable and comparable as history only |

**Order of approvals.** Inputs first, because there is no point reconciling unapproved inputs. The reconciliation is approved separately, after
its result is known. Statistical judgment comes last, because it is not evidence that the deterministic model is right, and must not be
mistaken for it. A failed validation or reconciliation leaves the state where it was and is recorded.

### What a change does

| The analyst changes | The deal returns to | Lost |
|---|---|---|
| A forecast value, a reference financing term, a historical figure, an opening balance, a model output | `DRAFT` (a new workbook file, so a new version) | everything |
| The mapping or template version | `DRAFT` | everything |
| A listed source document, or an anchor | `DRAFT` | everything |
| The synthetic/real or hypothetical flag | `DRAFT`; the flag is inside the package digest | everything |
| The tolerance profile, or the engine or method version | `INPUTS_APPROVED` | reconciliation and all that follows |
| A marginal, the correlation matrix or persistence | `RECONCILIATION_APPROVED` | stochastic approval, simulation, results |
| Seed, number of paths, terminal policy, discount or hurdle rate | `STOCHASTIC_APPROVED` | simulation and results |
| Adds a counterfactual term sheet | no change | nothing: a separate object |

- P2-1 has **no in-app editing of imported values**. Edits are made in the workbook and imported again, so the workbook and the package
  can never disagree.
- Approvals are never carried to a new version automatically. The page may show "unchanged since version 3" to make a new approval quick.
- Work based on a previous version becomes `HISTORICAL`, with the reason.

## 2.5 The Python boundary

Dashboard labels carry no authority. These functions do.

```python
artifact = read_artifact(data, filename)                     # bytes, digest; nothing executed
deal     = Transaction.from_artifact(artifact, template)     # IMPORTED, or raises with every reason
report   = deal.validate(anchors)
deal.approve_inputs(by, reason, displayed=package_digest)
rec      = deal.reconcile(profile)                           # ReconciliationRecord, passed or failed
auth     = deal.approve_reconciliation(by, reason, displayed=rec.record_id)
deal.approve_stochastic(run, ledger, by, reason, displayed)
sim      = deal.authorize_simulation(run, ledger, settings, by)
result   = evaluate_transaction(deal, sim, run, ledger)      # TransactionEvaluation, role "reference"
variant  = evaluate_counterfactual(result, edits, by, reason)
diff     = compare_transaction(result, variant)
why      = attribute_transaction(result, specification, groups)
page     = build_report(result, comparisons, attributions)
text     = deal.export();   old = restore_transaction(text)  # always HISTORICAL
```

**What the reconciliation authorization is bound to.** One digest over all of:

- the workbook file digest, extraction digest, and template or mapping digest;
- the package digest, which covers every input, unit, date, source and register entry;
- the source model's required outputs for the three cases;
- the complete baseline digest for each case, and the forecast version and digest;
- the reference contract's version and terms digests, and the executed financing;
- the reconciliation method, the independent recalculation version, the engine version and the tolerance profile;
- the reconciliation record, and the input and reconciliation approval events.

The simulation authorization adds the run ID and path digest, each marginal approval, the dependence approval, and the settings.

**How authority is held.** The pattern is the one already cleared for evaluation records:

- `ReconciliationAuthorization`, `SimulationAuthorization` and `TransactionEvaluation` cannot be constructed directly. Only the workflow
  creates them, and it registers each one in the running process.
- Every function checks the **object itself**, not a text identifier: the registry holds the issued objects, not only their IDs. A copied ID, a flag or a JSON
  document with the right words is refused.
- Before **and after** each calculation, every bound digest is recalculated from the live objects. A difference refuses publication.
- `evaluate_transaction` builds the baseline and contract from the package itself. The caller cannot supply them.
- It then calls the unchanged `evaluate` and compares the returned manifest with the authorization: baseline, contract version, financing,
  forecast, run, approvals and settings.

**Ordinary evaluations.** `evaluate` keeps working exactly as today for research and synthetic examples. Its records say nothing about
reconciliation. No function turns an ordinary `EvaluationRecord` into a `TransactionEvaluation`; the deal must go through the workflow.

**The limit, stated plainly.** This prevents mistakes and mislabelled results. It is not a security boundary: someone who controls the Python
process can call anything or alter memory, and typed names are not authenticated users.

### Reference and counterfactual term sheets

| | Reference | Counterfactual |
|---|---|---|
| Is | The financing in the analyst's model | A variation of a reference |
| Reconciled to the analyst's model? | Yes, exactly | **No, and labelled so on every output** |
| Created by | Import | Recorded edits to a reference that is still current |
| Holds | Reconciliation authorization | A link to the reference result and its authorization, plus the list of edits |
| Editing it | Invalidates the reconciliation | Creates another counterfactual |
| Label | `REFERENCE · reconciled to source model v4` | `COUNTERFACTUAL · not reconciled · 1 change from reference` |

If the reference becomes `HISTORICAL`, so do its counterfactuals, comparisons and attributions.

### Restore

A restored deal is `HISTORICAL`. Its calculations are replayed and must match, but its approvals are recorded claims, not current ones. To
continue work, the analyst supplies the original file. If the file, extraction and package digests all match, a **new** transaction starts at
`IMPORTED`, and each approval is given again.

### Acceptance cases for the boundary

| ID | Attempt | Must happen |
|---|---|---|
| WF-01 | `evaluate_transaction` without an authorization, or with `None`, text or a dictionary | Refused, naming the missing step |
| WF-02 | A direct constructor call for any issued object | `TypeError` |
| WF-03 | An ordinary `EvaluationRecord` given to transaction comparison, attribution, report or export | Refused |
| WF-04 | Valid authorization IDs copied into an ordinary record's JSON | Refused |
| WF-05 | An authorization from deal A used with deal B | Refused |
| WF-06 | An authorization from version 3 after version 4 is imported | Refused; version 3 is `HISTORICAL` |
| WF-07 | An **unselected** driver (for example the tax rate) changes after approval | Refused: forecast and baseline digests differ |
| WF-08 | A reference term changes by re-import | Back to `DRAFT`; earlier results `HISTORICAL` |
| WF-09 | Reconciliation fails in the bull case only | No authorization; the failed record is kept |
| WF-10 | Approval of a digest that is not the displayed one | Refused |
| WF-11 | The tolerance profile changes after approval | Back to `INPUTS_APPROVED` |
| WF-12 | A calibration changes after the simulation authorization | Refused; stochastic approval needed again |
| WF-13 | The run is replaced by another approved run | Refused; new simulation authorization needed |
| WF-14 | An input changes **during** the evaluation, from a progress callback | Nothing is published |
| WF-15 | Export, restore, then evaluate or report as current | Refused; `HISTORICAL` |
| WF-16 | A restored file has one changed number and recalculated digests | Replay or reconciliation fails, or it stays `HISTORICAL` with unverified approvals |
| WF-17 | The synthetic/real flag is switched on an analyzed deal | A new version at `DRAFT` |
| WF-18 | The same import with the flag set to `synthetic` | The same gates, with no shortcut |
| WF-19 | A counterfactual presented as a reference, or used to create a reconciliation | Refused |
| WF-20 | A counterfactual made from a `HISTORICAL` reference | Refused |
| WF-21 | A second process imports the exported text and claims it is current | `HISTORICAL` |
| WF-22 | The existing synthetic examples run as before | Same results and evaluation IDs |

## 2.6 Periods, dates and horizon

**P2-1 supports closing-anniversary years only.** Period 0 is the closing date and period *t* ends exactly *t* years later.

- The workbook states every period end date. Each must equal the calculated anniversary. A closing on 29 February is refused.
- Every maturity date must be an exact anniversary. It is **never rounded**. A maturity of 30 June 2033 on a closing of 25 June 2026 is
  refused in P2-1.
- Fiscal-year forecasts are refused. The template does not convert them.

**Later, for real deals (separate approval).** Converting fiscal to contractual years needs a rule for each kind of line:

| Kind of line | Example | Needs |
|---|---|---|
| Flow over a period | revenue, EBITDA, capex, taxes | A split by quarter, or stated day weights labelled as an approximation |
| Balance at a date | cash, debt, working capital | The balance on that date. Never an average of two year-ends |
| Rate over a period | reference rate | The rate for the actual interest periods |
| Ratio | leverage, coverage | Recalculated from converted amounts. Never averaged |
| Contract event | maturity, step-down, call period, covenant test | The actual date |

If any of these cannot be met, the dated engine (P2-7) is the right tool.

**Horizon.** Return figures need the forecast to run until the lender's exposure is **resolved**: repaid, refinanced with the lender leaving, or
recovered after default.

- A loan can resolve early: RC-A9 is repaid in year 2 although its maturity is after the horizon.
- A stated maturity inside the horizon is not enough if the lender keeps a share of the replacement loan. That share is a new exposure,
  and must also resolve. P2-1 refuses a retained share above zero (`E-HOR-02`).
- When some paths are unresolved, return statistics are conditional on the others, and the program says so. Full-population return figures are
  withheld.
- **Terminal valuation is a policy, not cash.** Under `book_value_at_horizon` the book mark is shown apart from cash received, and is never
  called a repayment.

## 2.7 Data boundary for a public repository

The repository is public and its rules say "Use synthetic data only". Until the owner explicitly authorizes otherwise:

- **None of the following may enter the repository:** a confidential workbook, inputs extracted from one, reconciled results, screenshots, saved
  packages, or test and CI logs that contain them.
- Public tests, CI, examples and screenshots use synthetic deals only.
- Private files stay in a folder **outside** the repository. The program reads it from a local setting. It refuses to write a
  `restricted` package inside a Git working tree.
- Error messages and logs name cells and field codes, not values, for `restricted` packages.
- A public example made from a private deal must be rebuilt with invented numbers. Removing names is not enough.
- The hosted app must not be used for private files until hosting, access and retention have been reviewed.

**One existing text must change before any real case.** Evaluation records carry fixed notices that say "SYNTHETIC DATA" and "a SYNTHETIC borrower".
They are part of the cleared, versioned format, so they are correct for P2-1 and wrong for a real deal. The change belongs to P2-3, with its own
review.

## 2.8 Relationship to existing workflows

| Existing | After P2-1 |
|---|---|
| Single-case workspace, V0.4 simulation, V0.5 risk, V0.6 comparison | Unchanged |
| AASC page and dashboard | Unchanged; not labelled as reconciled |
| Forecast import by cell mapping | Unchanged; not a route into a transaction |
| Dated engine, covenant observer | Unchanged; not used by transactions |

## 2.9 Performance and scalability

### Measured evidence

New measurements (`evidence/scaling_probe.txt`; one process, two cores, Python 3.13; indicative only):

| Annual engine, ms per path | 1 facility | 3 facilities | 6 facilities |
|---|---|---|---|
| 5 years | 0.27 | 0.41 | 0.58 |
| 7 years | 0.33 | 0.50 | 0.72 |
| 10 years | 0.44 | 0.66 | 0.97 |

| AASC evaluation, 5 years, full parity | 1 facility | 3 facilities | 6 facilities |
|---|---|---|---|
| 250 paths | 1.29 s | 1.53 s | 1.82 s |
| 500 paths | 1.69 s | 2.03 s | 2.52 s |
| 1,000 paths | 2.42 s, 3.68 MiB | 3.17 s, 5.13 MiB | 4.16 s, 7.30 MiB |

Existing evidence: `docs/AASC_TRANCHE_IV.md` section 15, `AASC_TRANCHE_VA.md`, `AASC_TRANCHE_VB.md`, `V065_BENCHMARKS.md`,
`V07_COVENANT_WORKSPACE_PERFORMANCE.md`, `BENCHMARKS.md`.

### Assessment

| Topic | Finding | Practical meaning |
|---|---|---|
| Paths | Close to linear above about 1,000 paths; fixed cost of roughly one second. 5,000 paths took 18 s with full parity | 1,000–5,000 paths are interactive |
| Facilities | 6 facilities cost about 1.7 times 1 facility | Three or four tranches are not a problem |
| Horizon | 7 years cost about 1.2 times 5 years per path | Forecasting to a 7-year maturity is affordable |
| Subannual | Dated engine: 1,000 quarterly paths about 12 s plus 6 s of feeds; 10,000 about 180 s on one process | Roughly 5 times slower or more than the annual route; exact Shapley on it would be costly |
| Shapley | 128,000 path evaluations took 318 to 690 s on the same code family, depending on machine load | Needs a background job, not a page that waits. Limits unchanged |
| Memory | About 126 MiB peak at the Shapley ceiling; 238 MiB for a 5,000-path evaluation | Not a constraint |
| Package storage | About 9 KB per path at 5 periods; 20 MiB holds about 2,290 paths | A 7-year, 4-facility case stores fewer. Keep one reference evaluation per package, or store large records separately |
| Reproducibility | Bit-for-bit in the recorded environment | Record library versions in every report (already in the manifest) |
| CI | 1,922 tests; slowest job 21.3 min on the cleared head, once 22.7 min, limit 25 min | **Little headroom**, and 22.8 min on the first proposal head. See document 14 |
| Background running | Evaluations are pure functions of a manifest, so they suit a job queue | Results must be re-checked for CURRENT status when the job returns; the publication guard already does this |

### Improvements that keep exact results and full checks

In recommended order:

1. **Read immutable snapshots once.** Profiling for P2-0 found that one property re-parses the same stored text hundreds of thousands of times. It
   takes most of the time in the slowest tests, and slows pages and attribution too (document 14, decision P14).
2. **Parallel evaluation across paths.** Paths are independent. Results must be reassembled in path order and be bit-identical to the
   single-process run. The dated engine already does this with identical fingerprints for 1, 2 and 4 workers.
3. **Cheaper tests, same coverage.** Share immutable fixtures within a test class where inputs are identical. Every assertion stays.
4. **Reuse coalitions already evaluated** when only the set of metrics changes. Key them by the full manifest fingerprint.

**Rejected:** fewer parity checks, partial restore, sampled Shapley, larger budgets, or longer CI timeouts.
