# 9. Prioritized implementation roadmap

Status: **PROPOSED**. No tranche below is authorized. Each needs its own owner approval, branch, pull request and independent review.

## 9.1 Two sequences

| Step | A: demonstration-first | B: institutional-capability-first |
|---|---|---|
| 1 | P2-0 Test-time headroom | P2-0 |
| 2 | **P2-1 Deal package and reconciliation** | **P2-1** |
| 3 | P2-2 Scheduled pricing, OID and fees | P2-2 |
| 4 | P2-3 First real case, deterministic | P2-7 Dated engine under AASC |
| 5 | P2-4 First real case, stochastic | P2-8 Delayed-draw loans |
| 6 | P2-5 Report and guided dashboard | P2-9 Condition-dependent terms |
| 7 | P2-6 Demonstration hardening | P2-10 Executed covenants |
| 8 | P2-12 Evidence; P2-7 onward by need | P2-11 Tax limit; P2-12 Evidence; P2-13 Parallel |
| 9 | – | P2-3, P2-4, P2-5, P2-6 |

| Question | A | B |
|---|---|---|
| Tranches before the first complete real case | Five, including it | About twelve, including it |
| Engine and method changes before the first real case | One (P2-2) | Six (P2-2, P2-7 to P2-11) |
| How complete are the terms? | Several named approximations and exclusions | Few |
| Main danger | A polished demonstration is mistaken for a validated tool | Much is built before learning what users need |
| Review load before feedback | Lower | High; several large tranches |
| What it proves | That the method adds something to a real credit memo | That the engine is broad |

**Recommendation (PROPOSED, AASC-P2-P10): Sequence A**, on two conditions:

1. No real result is published until every condition in document 04, section 4.8 holds.
2. The convergence and sensitivity parts of P2-12 that need no data are included in P2-4.

Sequence A finds out which missing terms matter in a real case before much effort goes into them. **Both sequences start with
the same three steps**, so the owner can authorize P2-0 and P2-1 now and choose between A and B later.

## 9.2 The smallest coherent next tranche

**P2-1, on synthetic data.** An analyst loads a complete deal from Excel and sees, line by line, whether the engine reproduces the model.
It is useful without any simulation. It changes no approved financial method. Everything later depends on it.

P2-0 should go first as a short infrastructure change. The slowest CI job took 21.3 of 25 minutes on the last cleared head, and 22.7
once; earlier tranches added 2–3 minutes each.

## 9.3 Deferred until after the first demonstration

Dated integration (P2-7) · delayed-draw loans (P2-8) · condition-dependent terms (P2-9) · executed covenants and cures (P2-10) · interest limit
(P2-11), unless the case shows it is material · background jobs (P2-13) · whole-model cell mapping · AI-assisted reading · pricing search ·
attribution of hurdle probability · other copulas · several currencies · portfolios of loans · user accounts.

## 9.4 Deferred issues register

Recorded here, not resolved.

| ID | Issue | Effect today | Priority | Where |
|---|---|---|---|---|
| D-1 | Common-random-number mean difference: for paired values such as (1e151, 1) against (0, 1e151), the diagnostic reports 0.0 where the exact value is −0.5, because rounded differences are summed (clearance comment 8095656461) | Diagnostic only, at extreme sizes. No contribution or published total is affected | Low | A small numerical task with an exact sum over both vectors |
| D-2 | Extreme scales: results that cannot be represented are withheld | None at realistic sizes; must stay explicit | Low | Keep |
| D-3 | CI headroom: 21.3 to 22.7 of 25 minutes | May cancel checks on the next large tranche | **High** | P2-0 |
| D-4 | Unsupported contract terms | Blocks complete lender returns | **High** for OID and scheduled PIK; medium for the rest | P2-2, then P2-8 to P2-10 |
| D-5 | No empirical default calibration | Results cannot be called PDs | High as disclosure; long term as work | P2-12 |
| D-6 | No external model validation | Limits credibility | High after the demonstration | P2-6, P2-12 |
| D-7 | Accessibility, mobile and other browsers untested | Unknown usability | Medium | P2-6 |
| D-8 | Existing owner questions F3, F4, F5, F7, K1–K7, R1 | Conventions disclosed | As each tranche needs them | P2-2 (K1, K7); P2-9 |
| D-9 | An "implemented" note in `workspace/ui/aasc_page.py` still says Tranches I–III | Confusing text | Low | P2-1 or P2-5 |

## 9.5 Owner decisions

All are **PROPOSED**. They are recorded in `DECISIONS.md` under the same numbers.

| ID | Decision | Recommendation | Needed before |
|---|---|---|---|
| P1 | Import approach | Standard tabs inside the analyst's workbook, stored as JSON | P2-1 |
| P2 | Real information in a public repository | Public filings only, with links; everything else stays local | P2-3 |
| P3 | Timeline for a mid-year closing | Closing-anniversary years now; dated engine later | P2-3 |
| P4 | Package states, and a gate placed before `evaluate` | As in document 02 | P2-1 |
| P5 | Reconciliation method, tolerances, materiality and blocking rules | As in document 05 | P2-1 |
| P6 | Treatment of unsupported terms | Register all; approximate only with approval by name | P2-1 |
| P7 | EBITDA basis and cash paid on former stock awards | EBITDA before stock compensation, with cash awards as a separate cost; show both leverage figures | P2-1 (field), P2-3 (value) |
| P8 | Attribution of returns | Keep IRR out; consider P(NPV at hurdle < 0) later | after P2-4 |
| P9 | Scheduled margin and PIK by year; OID and fees at closing | As in P2-2 | P2-2 |
| P10 | Sequence and first tranche | Sequence A; P2-0 then P2-1 | now |
| P11 | Forecast must reach maturity for real lender returns | Yes; book value only as a labelled second view | P2-3 |
| P12 | Rules for any pricing search | Stated objective, limits and full curve; never "optimal" | before any such work |

## 9.6 Dependencies

```
P2-0 ─► P2-1 ─┬─► P2-2 ─► P2-3 ─► P2-4 ─► P2-5 ─► P2-6
              ├─► P2-7 ─┬─► P2-8
              │         ├─► P2-9 (also needs P2-2)
              │         └─► P2-10
              └─► P2-11
P2-12 (convergence, sensitivity: with P2-4; data study: later)      P2-13 (any time)
```

## 9.7 Tranche specifications

"Relative effort" compares tranches with one another. It is not a time estimate. "Modules" lists expected files, to be confirmed in each
tranche. Reference cases marked RC are in documents 05 and `evidence/reference_cases.py`.

### P2-0 Test-time headroom (infrastructure)

| | |
|---|---|
| **Objective** | Bring the slowest CI job well below the unchanged 25-minute limit |
| **Business relevance** | Without it, any new tranche risks cancelled checks |
| **Scope** | Share fixtures and repeated evaluations between test classes |
| **Exclusions** | No assertion, tolerance, case or path count removed; no timeout or workflow change |
| **Dependencies** | None |
| **Owner decisions** | Authorize as a separate small PR |
| **Modules and files** | `tests/` only |
| **Financial methodology** | None |
| **Implementation sequence** | 1. Time every test. 2. Share the slowest fixtures. 3. Compare assertion lists before and after |
| **Acceptance criteria** | Same test names and assertion count; slowest job at or below 18 minutes on three consecutive runs |
| **Numerical reference cases** | None |
| **Regression tests** | Whole suite unchanged in outcome; a seeded fault is still caught in each changed module |
| **Browser validation** | Not needed |
| **Performance** | Before and after table of job times |
| **Security and input validation** | Shared objects must be immutable, so tests cannot affect each other |
| **Documentation** | `CI_TIMEOUT_NOTE.md` |
| **Risks and limits** | Runner speed varies by about 40%; the target may need more than one pass |
| **Relative effort** | Small |

### P2-1 Deal package, standard workbook and source reconciliation (synthetic)

| | |
|---|---|
| **Objective** | Import a complete annual deal from Excel and show, line by line, whether the engine reproduces the analyst's model |
| **Business relevance** | This is the first question any credit professional will ask. It is useful even without simulation |
| **Scope** | `AASC-DEAL-1`; template tabs A–H and K–M; validation report; approvals; bear, base and bull deterministic cases; three-way reconciliation; unsupported-terms register; one synthetic deal end to end; plain pages for these steps |
| **Exclusions** | Real data; new contract terms; simulation changes; tabs I–J (calibration import); mapping of whole existing workbooks; quarterly data; AI reading |
| **Dependencies** | P2-0 recommended first |
| **Owner decisions** | P1, P4, P5, P6, P7 |
| **Modules and files** | New `credit_engine/aasc/deal/`; new `workspace/ui/deal_*.py`; a version increase of the workspace package. `waterfall.py`, `evaluate.py` and the existing importer keep their behaviour |
| **Financial methodology** | No new financial method in the engine. The recalculation H follows METHODOLOGY 2–7. Debt-service coverage and headroom are report lines defined in document 05 |
| **Implementation sequence** | 1. Schema. 2. Template and reader. 3. Safety checks. 4. Assembly to existing inputs. 5. Deterministic cases. 6. H. 7. Reconciliation and classes. 8. Pages. 9. Documents |
| **Acceptance criteria** | The synthetic deal imports without retyping; every value traces to a cell; RC-1 matches; all injected defects are caught with the right class; no path sets `APPROVED` without a named action; a real-basis package cannot reach the simulation pages unless `RECONCILED` |
| **Numerical reference cases** | RC-1, RC-2, RC-5 to RC-12 (document 05), plus a three-facility case with a revolver draw and a maturity, calculated by hand first |
| **Regression tests** | All existing tests; the engine's results bit-identical; old packages still open; fuzzed workbooks; recalculation H proven to import no engine module |
| **Browser validation** | Real Chrome: upload, blocked import, correction, approval, failed and passed reconciliation, keyboard use |
| **Performance** | Import of the template under 3 s and reconciliation of three cases under 1 s on the test machine; at most 60 s added to the slowest CI job |
| **Security and input validation** | Existing reader limits; escaped text; formulas never run; no path or macro access; content fingerprints |
| **Documentation** | New METHODOLOGY section; user guide with the template; DECISIONS |
| **Risks and limits** | H and E share one author and one document, so shared misreadings are possible; working-capital conversion may be refused for real models; names are not authenticated |
| **Relative effort** | Medium to large. Can be reviewed in two checkpoints: import, then reconciliation |

### P2-2 Scheduled pricing and lender upfront economics

| | |
|---|---|
| **Objective** | Represent margin and PIK that change by year, and include OID and upfront fees in lender returns |
| **Business relevance** | Almost every private credit loan has OID. Many have a PIK period. Without them a lender IRR is incomplete |
| **Scope** | Yearly `cash_spread` and `pik_rate` per term loan; lender OID and fee at closing; contractual-yield line; borrower fees in sources and uses |
| **Exclusions** | Elections or prices that depend on borrower condition; revolver PIK; fee amortization for tax; pricing search |
| **Dependencies** | P2-1 |
| **Owner decisions** | P9, and confirmation of K1 and K7 for scheduled PIK |
| **Modules and files** | `inputs.py`, `validation.py`, `waterfall.py`, `contracts/` (new schema version), `timing/` (refuse or support explicitly), `lender.py`, `terms.py` (only if approved) |
| **Financial methodology** | Cash rate(t) = max(reference, floor) + spread(t). PIK(t) = opening principal × PIK rate(t). Lender period-0 flow = −principal × share × (1 − OID) + fee × share. **This changes the canonical engine and lender method** |
| **Implementation sequence** | 1. Approve formulas. 2. Hand cases. 3. Engine. 4. Contract gate. 5. Ledger. 6. Attribution scope unchanged. 7. Recalculation H |
| **Acceptance criteria** | A single value gives bit-identical results to today; a yearly list matches hand cases; OID never changes borrower default unless the sources and uses do |
| **Numerical reference cases** | RC-3: principal 900, PIK 22.5 then 23.0625, closing 945.5625, IRR 9.00%. RC-4: 7-year 9.00% loan funded at 99.5 gives IRR 9.0997%, at 98 gives 9.4028% |
| **Regression tests** | Whole suite; dated and annual parity; restored older records still replay; refusal tests for lists elsewhere |
| **Browser validation** | Term editing and lender page |
| **Performance** | Under 5% slower per path |
| **Security and input validation** | Lists must have one value per year; numbers type-checked |
| **Documentation** | METHODOLOGY 2, 3, 26; CONTRACT_SCHEMA; PIK_POLICIES_SPEC |
| **Risks and limits** | Touches approved code, so it needs the most careful review. Tax treatment of OID is left out and must be disclosed |
| **Relative effort** | Medium |

### P2-3 First real case: deterministic

| | |
|---|---|
| **Objective** | Build and reconcile the Clearwater case without simulation |
| **Business relevance** | Shows the method on a known transaction, and finds problems before any probability appears |
| **Scope** | Public facts with links; analyst bear, base and bull to maturity; term-by-term treatment; reconciliation; a gap report |
| **Exclusions** | PD, expected loss, IRR distribution, attribution; any private information; code specific to Clearwater |
| **Dependencies** | P2-1; P2-2 for OID and PIK; owner inputs in document 04, section 4.9 |
| **Owner decisions** | P2, P3, P6, P7, P11, and each approximation |
| **Modules and files** | A case-study folder with public data only; private files stay outside the repository |
| **Financial methodology** | Existing methods. Fiscal-to-anniversary conversion under P3 |
| **Implementation sequence** | 1. Verify facts against filings. 2. Owner supplies cases. 3. Import. 4. Reconcile. 5. Resolve. 6. Report |
| **Acceptance criteria** | Sources equal uses; every value has a source and status; all three cases `RECONCILED`; every unsupported term listed with its effect |
| **Numerical reference cases** | Disclosed totals re-added by hand; the owner's workbook is the outside reference |
| **Regression tests** | No code change expected; a needed change becomes its own task |
| **Browser validation** | Full import and reconciliation on screen |
| **Performance** | None new |
| **Security and input validation** | Check for confidential content before each commit; public links only |
| **Documentation** | Case-study note with a facts and assumptions table |
| **Risks and limits** | Executed terms are not public; the workbook may not exist; forecasts end in 2030 |
| **Relative effort** | Medium, mostly analyst work |

### P2-4 First real case: stochastic evaluation

| | |
|---|---|
| **Objective** | Run the reconciled case through the existing simulation, comparison and attribution |
| **Business relevance** | Shows what the project adds to a traditional credit memo |
| **Scope** | Approved calibration and correlation; 1,000–5,000 paths; model-implied risk and lender results; two alternative structures; one attribution; sensitivities to refinancing cap, recovery multiple, correlation and distribution |
| **Exclusions** | New statistical methods; calibrated-PD language; "optimal" claims; larger limits |
| **Dependencies** | P2-3 `RECONCILED`; all conditions in document 04, section 4.8 |
| **Owner decisions** | Approval of calibration and publication |
| **Modules and files** | Configuration and documents only |
| **Financial methodology** | Existing METHODOLOGY 23–28 |
| **Implementation sequence** | 1. Calibrate. 2. Preview. 3. Run. 4. Sensitivities. 5. Structures. 6. Attribution. 7. Independent check of numbers |
| **Acceptance criteria** | Every result bound to the reconciled package; sampling errors shown; conclusions stated with their sensitivity range; reproduces from the saved package |
| **Numerical reference cases** | Base path equals the reconciled base case exactly; one default path checked by hand |
| **Regression tests** | None expected |
| **Browser validation** | Whole workflow recorded in screenshots |
| **Performance** | Actual time and package size recorded |
| **Security and input validation** | As P2-3 |
| **Documentation** | Case study results with limits first |
| **Risks and limits** | Readers may treat the default frequency as a real PD; results may depend mainly on the refinancing cap |
| **Relative effort** | Medium |

### P2-5 Investment committee report and guided dashboard

| | |
|---|---|
| **Objective** | Produce the 22-section report, and lead the user through one workflow |
| **Business relevance** | Committees read documents, not dashboards |
| **Scope** | Document 07 report; document 06 groups and status header; older duplicate pages moved to "Research tools" |
| **Exclusions** | New calculations beyond display lines; editing results; removing older functions |
| **Dependencies** | P2-1; best after P2-4 shows what readers need |
| **Owner decisions** | Report wording; what to move |
| **Modules and files** | `credit_engine/aasc/deal/report.py`, `workspace/ui/` |
| **Financial methodology** | None |
| **Implementation sequence** | 1. Report from records. 2. Status header. 3. Page groups. 4. Move older pages |
| **Acceptance criteria** | Every number equals the record; historical records are marked; missing results show a reason; no number without a population |
| **Numerical reference cases** | Report totals re-added from the exported JSON |
| **Regression tests** | Existing pages still pass; saved packages still open |
| **Browser validation** | Real Chrome, print view, keyboard |
| **Performance** | Report under 5 s for 2,000 paths |
| **Security and input validation** | All text escaped; no scripts from input; one self-contained file |
| **Documentation** | User guide |
| **Risks and limits** | Scope growth: keep layout and calculation separate |
| **Relative effort** | Medium |

### P2-6 Demonstration hardening

| | |
|---|---|
| **Objective** | Make the demonstration safe to show to an outside professional |
| **Business relevance** | First impressions matter, and outside review is the best evidence available now |
| **Scope** | Accessibility, 390 px reading view, a second browser, error messages, a scripted walk-through, one outside reader's comments |
| **Exclusions** | New features |
| **Dependencies** | P2-4, P2-5 |
| **Owner decisions** | Who reviews; what may be shared |
| **Modules and files** | `workspace/ui/`, `examples/` |
| **Financial methodology** | None |
| **Implementation sequence** | 1. Test. 2. Fix. 3. Outside read. 4. Fix or record |
| **Acceptance criteria** | All sections usable by keyboard; report readable on a phone; every reviewer comment answered or recorded |
| **Numerical reference cases** | None |
| **Regression tests** | Existing suite |
| **Browser validation** | Chrome and one other browser; one screen reader |
| **Performance** | Walk-through under 15 minutes including waiting |
| **Security and input validation** | No secrets or private data in the demo |
| **Documentation** | Known limitations page |
| **Risks and limits** | A reviewer may find a method problem that reopens an earlier tranche |
| **Relative effort** | Small to medium |

### P2-7 Dated engine under AASC

| | |
|---|---|
| **Objective** | Run AASC paths on actual dates, with a partial first year and quarterly liquidity |
| **Business relevance** | Removes the anniversary-year approximation and shows quarters where cash runs short |
| **Scope** | Bind an approved AASC run to the dated engine; stub; quarterly results; dated lender return |
| **Exclusions** | Covenant actions; delayed draw; Shapley on dated paths at first |
| **Dependencies** | P2-1 |
| **Owner decisions** | Within-year volatility and seasonality; dated IRR convention |
| **Modules and files** | New adapter beside `contractual/`; `timing/` reused |
| **Financial methodology** | METHODOLOGY 16–18. A dated return (actual days) is new |
| **Implementation sequence** | 1. Proposal. 2. Adapter. 3. Annual-equivalent check. 4. Dated ledger return |
| **Acceptance criteria** | Annual-equivalent setting reproduces the annual result to 1e-9; no look-ahead |
| **Numerical reference cases** | Existing dated cases; a two-date return solved by hand |
| **Regression tests** | All dated and AASC tests |
| **Browser validation** | Timeline and quarterly liquidity pages |
| **Performance** | 1,000 quarterly paths under 30 s on two processes |
| **Security and input validation** | Dates validated; no silent day-count change |
| **Documentation** | METHODOLOGY; dated guide |
| **Risks and limits** | About five times slower; more assumptions within the year |
| **Relative effort** | Large |

### P2-8 Delayed-draw loans and ticking fees

| | |
|---|---|
| **Objective** | Represent committed money drawn after closing |
| **Business relevance** | Common in buy-and-build deals |
| **Scope** | Scheduled draws with stated uses; fee on the undrawn amount; draw conditions observed |
| **Exclusions** | Draws chosen by the model; acquisition modelling beyond entered revenue and EBITDA |
| **Dependencies** | P2-7 preferred |
| **Owner decisions** | How acquired EBITDA enters; failed draw conditions |
| **Modules and files** | `contracts/`, `timing/`, `waterfall.py` if annual |
| **Financial methodology** | Debt rises on the draw date; fee = rate × undrawn × time; lender funds its share then |
| **Implementation sequence** | 1. Proposal. 2. Schema. 3. Engine. 4. Ledger |
| **Acceptance criteria** | Cash, debt and lender funding reconcile on each draw |
| **Numerical reference cases** | Draw 50 of 100 after one year with a 1% fee: fee 1.00 in year 1, 0.50 in year 2 |
| **Regression tests** | Existing refusals still hold where not enabled |
| **Browser validation** | Facility editor |
| **Performance** | No material change |
| **Security and input validation** | Draw dates within availability |
| **Documentation** | METHODOLOGY; CONTRACT_SCHEMA |
| **Risks and limits** | Draw behaviour under stress is unknown |
| **Relative effort** | Medium |

### P2-9 Terms that depend on borrower condition

| | |
|---|---|
| **Objective** | Leverage-based margins and sweeps, PIK election rules, prepayment premium, recovery delay |
| **Business relevance** | These are usual terms, and they matter most in stress |
| **Scope** | One family at a time: pricing grid, then sweep steps, then PIK election |
| **Exclusions** | Lender consent and negotiation; several families in one PR |
| **Dependencies** | P2-2; P2-7 for quarterly tests |
| **Owner decisions** | Test date, EBITDA definition, election policy; K1–K7 and R1 |
| **Modules and files** | `contracts/registry.py`, `waterfall.py` or `timing/ledger.py` |
| **Financial methodology** | Price for period t uses the last **known** ratio, never the current one. An election policy is an analyst assumption about behaviour |
| **Implementation sequence** | 1. Reference cases. 2. Gate. 3. Engine. 4. Attribution scope decision |
| **Acceptance criteria** | No look-ahead; unchanged results when a grid has one level |
| **Numerical reference cases** | Leverage 7.6x then 7.4x: the lower margin applies only from the next period |
| **Regression tests** | Refusals remain for terms not enabled |
| **Browser validation** | Term editor with the schedule shown |
| **Performance** | Under 10% slower |
| **Security and input validation** | Closed list of conditions; no expressions |
| **Documentation** | PIK_POLICIES_SPEC; METHODOLOGY |
| **Risks and limits** | Election behaviour is hard to support with evidence |
| **Relative effort** | Large |

### P2-10 Executed covenants and cures

| | |
|---|---|
| **Objective** | Let a breach have a modelled effect |
| **Business relevance** | Covenants are a main source of lender protection |
| **Scope** | Usage measures net of cash and carve-outs; blocked draws; default on an uncured breach; equity-cure limits |
| **Exclusions** | Negotiated amendments; waiver behaviour |
| **Dependencies** | P2-7 |
| **Owner decisions** | What a breach does; whether an owner cures |
| **Modules and files** | `covenants/`, `timing/ledger.py` |
| **Financial methodology** | New: moves from observing to acting |
| **Implementation sequence** | 1. Usage measure (observation only). 2. Draw stop. 3. Default. 4. Cure |
| **Acceptance criteria** | Observed results unchanged when actions are off |
| **Numerical reference cases** | Usage 79% and 81% of a facility with an 80% trigger |
| **Regression tests** | All observational tests |
| **Browser validation** | Covenant pages |
| **Performance** | Existing covenant targets |
| **Security and input validation** | Closed registry |
| **Documentation** | METHODOLOGY 20–22 |
| **Risks and limits** | Sponsor behaviour drives the result |
| **Relative effort** | Large |

### P2-11 Interest-deduction limit and tax attributes

| | |
|---|---|
| **Objective** | Limit deductible interest and use entered tax-attribute schedules |
| **Business relevance** | Can matter for highly levered borrowers |
| **Scope** | Limit as % of a stated income measure; carryforward; yearly tax-attribute cash benefit |
| **Exclusions** | Tax advice; state and foreign tax |
| **Dependencies** | P2-1 |
| **Owner decisions** | Income measure and order against NOL use (open part of F1) |
| **Modules and files** | `taxes.py`, `inputs.py` |
| **Financial methodology** | Deductible = min(interest + carried forward, limit % × income measure) |
| **Implementation sequence** | 1. Owner and adviser confirm the rule. 2. Cases. 3. Engine |
| **Acceptance criteria** | Limit of 100% or more reproduces today |
| **Numerical reference cases** | Income 100, limit 30%, interest 50: deduct 30, carry 20 |
| **Regression tests** | `test_tax_loss` |
| **Browser validation** | Tax inputs |
| **Performance** | No change |
| **Security and input validation** | Ranges checked |
| **Documentation** | METHODOLOGY 3.1 |
| **Risks and limits** | The law changes; needs a tax professional |
| **Relative effort** | Small to medium |

### P2-12 Empirical evidence

| | |
|---|---|
| **Objective** | Test assumptions against data where data can be obtained legally |
| **Business relevance** | The only route to stronger claims |
| **Scope** | Convergence display; sensitivity set; model document; then a small forecast-error study |
| **Exclusions** | Calling anything a calibrated PD; bought data without approval |
| **Dependencies** | None for the first three parts |
| **Owner decisions** | Data source, licence and budget; study design fixed in advance |
| **Modules and files** | New `research/` area outside the engine |
| **Financial methodology** | Descriptive statistics first |
| **Implementation sequence** | Document 08, section 8.3 |
| **Acceptance criteria** | Sample, biases and uncertainty shown with every estimate |
| **Numerical reference cases** | Published totals re-added |
| **Regression tests** | Engine never imports research code |
| **Browser validation** | Convergence chart |
| **Performance** | None |
| **Security and input validation** | Licence and privacy check |
| **Documentation** | Model document |
| **Risks and limits** | Small, biased samples |
| **Relative effort** | Medium, then open-ended |

### P2-13 Parallel and background evaluation

| | |
|---|---|
| **Objective** | Run long jobs without blocking the page |
| **Business relevance** | Needed for larger attribution and dated runs |
| **Scope** | Parallel paths; job status; result recovery |
| **Exclusions** | Larger limits; fewer checks; paid services without approval |
| **Dependencies** | None |
| **Owner decisions** | Where jobs run; hosting cost |
| **Modules and files** | `evaluate.py` wrapper, `workspace/` |
| **Financial methodology** | None |
| **Implementation sequence** | 1. Bit-identity proof. 2. Workers. 3. Jobs |
| **Acceptance criteria** | Same fingerprint for 1, 2 and 4 workers; authority re-checked on return |
| **Numerical reference cases** | None |
| **Regression tests** | Whole suite with one and two workers |
| **Browser validation** | Progress, cancel, HISTORICAL on changed input |
| **Performance** | At least 1.6 times faster on two cores |
| **Security and input validation** | Workers receive only the owned manifest |
| **Documentation** | BENCHMARKS |
| **Risks and limits** | Little gain on small machines |
| **Relative effort** | Medium |
