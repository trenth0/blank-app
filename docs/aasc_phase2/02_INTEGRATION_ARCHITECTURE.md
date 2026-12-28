# 2. Real-transaction integration architecture

Status: **PROPOSED**. Nothing in this document is implemented or approved. Existing behaviour is described only where stated.

## 2.1 Design principles

1. **The analyst's model stays the source.** The program checks it and builds on it. It does not replace it.
2. **One set of inputs, many calculations.** The approved deal package feeds the deterministic cases, the simulation and the report.
3. **Reuse before building.** Existing schemas, ledgers, the contract gate and the engines stay as they are; new code sits in front of
   them.
4. **Refuse rather than approximate silently.** An unsupported term is registered, explained and either blocked or covered by a named,
   approved approximation.
5. **Nothing deal-specific.** Clearwater is data, not code. No module may name a borrower.

## 2.2 Data flow

```
analyst workbook ─► safe reader ─► import preview ─► DEAL PACKAGE (draft)
 (template tabs)     (existing      + validation       │  immutable, fingerprinted
                      workbook.py)    report           ▼
                                               analyst approval of each block
                                                       │
                  ┌────────────────────────────────────┤
                  ▼                                    ▼
      AASC forecast ledger (existing)     contract version (existing gate)
                  │                                    │
                  └──────────► deterministic cases ◄───┘
                                 bear / base / bull
                                       │
                                       ▼
                        SOURCE RECONCILIATION (document 05)
                     source model │ engine │ independent recalculation
                                       │  approved result required
                                       ▼
        calibration ► dependence ► joint run ► AASC evaluation (existing, unchanged)
                                       │
                                       ▼
              comparison ► Shapley ► IC report (document 07) ► saved package
```

## 2.3 New components

| Component | Proposed location | Purpose | Builds on |
|---|---|---|---|
| Deal package schema `AASC-DEAL-1` | `credit_engine/aasc/deal/schema.py` | Canonical JSON record of everything imported: raw value, declared scale, normalized value, source cell, status | `aasc/schema.py` point and source model |
| Workbook template and reader | `credit_engine/aasc/deal/template.py` | Standard tabs (document 03); no second Excel parser | `aasc/workbook.py` |
| Unsupported-terms register | `credit_engine/aasc/deal/register.py` | Every provision the engine cannot run, its effect and its treatment | contract gate messages |
| Assembly | `credit_engine/aasc/deal/assemble.py` | Turns an approved package into the existing inputs: forecast ledger, contract version, baseline blocks | `baseline_from_assumptions`, `contracts/adapter.py` |
| Source reconciliation | `credit_engine/aasc/deal/reconcile.py` | Document 05 | row outputs of `forecast_contract` |
| Independent recalculation | `credit_engine/aasc/deal/shadow.py` | A short, separate annual calculation for supported terms, written from METHODOLOGY and importing no engine module | none, by design |
| Report builder | `credit_engine/aasc/deal/report.py` | Document 07 | evaluation records |
| Pages | `workspace/ui/deal_*.py` | Document 06 | existing service layer |

**Why not extend `AASC-FORECAST-1` itself?** It is an approved format that saved packages depend on. A separate package that *produces* a
forecast ledger leaves it untouched.

## 2.4 Deal package states

| State | Meaning | Can feed |
|---|---|---|
| `DRAFT` | Imported; may have problems | preview only |
| `VALIDATED` | No blocking problem | deterministic cases marked "not approved" |
| `APPROVED` | Every block approved by a named analyst | deterministic cases, reconciliation |
| `RECONCILED` | Source reconciliation passed or accepted under the rules of document 05 | stochastic evaluation |
| `SUPERSEDED` | A newer version exists | history only |

- Any change creates a new version and returns the package to `DRAFT`. Unchanged blocks keep their approval by fingerprint.
- Approval covers **what was displayed**, as in AASC Tranches II and III.
- An import can never set `APPROVED`.
- The names on approvals are typed, not authenticated. This limit must be shown until user accounts exist.

## 2.5 The gate before simulation

The existing `evaluate` function and its semantics are **not changed**. The gate sits in the new assembly layer:

- Packages marked `transaction_basis: real` can reach the simulation pages only in state `RECONCILED`.
- The report builder refuses a real-transaction report whose evaluation is not bound to a `RECONCILED` package.
- The synthetic examples keep today's route.

A direct Python call to `evaluate` could still bypass the gate, because nothing in `evaluate` would know about it. That is acceptable for a
single-user tool and must be disclosed. Moving the gate into `evaluate` would change approved semantics and needs its own decision.

## 2.6 The timeline question

AASC uses full annual periods. Real deals close mid-year. Four treatments are possible.

| Option | How it works | Strengths | Weaknesses |
|---|---|---|---|
| **T1 Closing-anniversary years** | Year 1 is the 12 months after closing. Fiscal forecasts are converted before import | Funding is at period 0; a 7-year maturity is year 7; two-year terms are years 1–2; no engine change | Needs a conversion rule or quarterly source data; columns differ from reported fiscal years |
| T2 First fiscal year-end as year 0 | Start at the first year-end after closing with a pro forma balance sheet | Uses reported fiscal years | Drops the first months of interest and cash flow; the lender's IRR starts late; maturity becomes a part-year |
| T3 Treat the closing year as a full year | Year 1 is the whole fiscal year | Simple | Overstates first-year interest and cash flow |
| T4 Dated engine under AASC | Actual dates, stubs and quarters | Most faithful | A large, separately authorized tranche |

**Recommendation (PROPOSED, AASC-P2-P3): T1** for the first demonstration, T4 later. The rule for converting two fiscal years into an
anniversary year must be stated in the workbook. If the source has quarterly figures, sum four quarters. If not, use day weights and
label the result an approximation. T2 and T3 should be refused for lender returns.

## 2.7 Handling real information in this repository

The repository is public and its rules say "Use synthetic data only". A real case needs an explicit owner rule. **Proposed
(AASC-P2-P2):**

- Only facts from **public filings**, each with a link, may be committed, and only in documentation or a clearly named case-study folder.
- Analyst workbooks, private terms, lender materials and anything received under confidentiality are **never committed**. They stay in a
  local folder outside the repository. `.gitignore` would exclude `*.xlsx` in a `private/` folder as a second safeguard.
- CI, tests and screenshots use synthetic deals only.
- Each package carries a `confidentiality` field. Export is blocked for `restricted` packages unless the analyst confirms.
- The hosted app must not be used for confidential files until hosting, access and retention have been reviewed.

## 2.8 Performance and scalability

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
| CI | 1,922 tests; slowest job 21.3 min on the cleared head, once 22.7 min, limit 25 min | **Little headroom.** A tranche that adds 2–3 minutes, as earlier ones did, risks the limit |
| Background running | Evaluations are pure functions of a manifest, so they suit a job queue | Results must be re-checked for CURRENT status when the job returns; the publication guard already does this |

### Improvements that keep exact results and full checks

In recommended order:

1. **Parallel evaluation across paths.** Paths are independent. Results must be reassembled in path order and be bit-identical to the
   single-process run. The dated engine already does this with identical fingerprints for 1, 2 and 4 workers.
2. **Cheaper tests, same coverage.** Share fixtures and evaluations between test classes that use the same inputs. Every assertion stays.
3. **Reuse coalitions already evaluated** when only the set of metrics changes. Key them by the full manifest fingerprint.
4. **Reuse the regenerated run** across the comparison and attribution pages (already cheap: under 0.3 s).

**Rejected:** fewer parity checks, partial restore, sampled Shapley, larger budgets, or longer CI timeouts.
