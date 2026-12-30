# 16. Decision register

Status: every decision is **PROPOSED**. None is approved. Only the owner can approve, explicitly and by number. The same numbers are used in
`DECISIONS.md` with the prefix `AASC-P2-`.

Changes from the first draft: P3, P4, P5, P6 and P11 are substantially different; P1 and P2 are stricter; P13 and P14 are new. The independent reviewer's
preferences are noted, but a reviewer's recommendation is not an approval.

## 16.1 What blocks what

| Before | Decide |
|---|---|
| **P2-0** | P10; P14 for part B |
| **P2-1** | P1, P4, P5, P6 (refusal part), P7 (definition), P10, P13. P3 fixes its scope |
| **P2-2** | P9 |
| **P2-3** | P2, P3 (conversion), P6 (hypothetical route), P7 (values), P11 |
| Later | P8, P12 |

## 16.2 Decisions

### P1 — Import approach

| | |
|---|---|
| **Recommended** | Standard tabs linked inside the analyst's workbook; stored as one canonical JSON package; at least four unit anchors typed from a separate document |
| **Alternatives** | (a) Map whole existing workbooks. (b) JSON or CSV only. (c) Rely on scale checks without anchors |
| **Implications** | One meaning per cell and full tracing. The analyst does linking work once per model. Anchors are the only defence against a consistent scale error |
| **Risks** | Analysts may dislike the extra tabs; an anchor copied from the same workbook proves nothing |
| **Review findings** | P2-R04 |
| **Depends on** | – |
| **Blocks** | P2-1 |

### P2 — Real information and this public repository

| | |
|---|---|
| **Recommended** | Only linked public facts, in documents. Private workbooks, extracted values, results, screenshots, packages and logs never enter. "Synthetic data only" stays the rule for all model inputs until the owner decides otherwise |
| **Alternatives** | (a) A private repository for case work. (b) No real cases at all |
| **Implications** | Private work stays in a local folder; public fixtures are invented. (a) is safer if real work becomes regular |
| **Risks** | One mistaken commit to a public repository cannot be fully undone |
| **Review findings** | P2-R05 |
| **Depends on** | – |
| **Blocks** | P2-3 |

### P3 — Period basis

| | |
|---|---|
| **Recommended** | Exact closing anniversaries for P2-1. Fiscal-year conversion needs its own rules by kind of line. Dates are never rounded |
| **Alternatives** | (a) Start at the first fiscal year-end. (b) Treat the closing year as full. (c) Integrate the dated engine first |
| **Implications** | No engine change; the maturity year is exact. Real models on fiscal years must wait or be rebuilt |
| **Risks** | Limits which real deals fit |
| **Review findings** | P2-R05 |
| **Depends on** | P2-7 as the alternative |
| **Blocks** | Scope for P2-1; the conversion rule blocks P2-3 |

### P4 — Workflow states and authority

| | |
|---|---|
| **Recommended** | Ten states; Python-level issued authorizations; approvals in the order inputs, reconciliation, calibration, simulation; restored work always historical; counterfactuals separate; the existing evaluation functions unchanged |
| **Alternatives** | (a) A gate inside `evaluate`. (b) Labels on pages only |
| **Implications** | Same pattern as the cleared evaluation records. (a) would change approved behaviour and break research use; (b) gives no real protection |
| **Risks** | Not a security boundary: a person who controls Python can go around it |
| **Review findings** | P2-R01 |
| **Depends on** | P1 |
| **Blocks** | P2-1 |

### P5 — Reconciliation method and tolerances

| | |
|---|---|
| **Recommended** | Three calculations; 48 lines; profile RECON-TOL-2 (USD 0.001 million or 1e-6; ratios 0.0001); absolute totals; exact dates and events; no waiver |
| **Alternatives** | (a) The first draft: 0.01 or 0.01%, with explained exceptions. (b) Exact equality. (c) A percentage of EBITDA |
| **Implications** | Tight enough to expose method differences, loose enough for unrounded spreadsheets. The levels are **judgment**, not derived from data |
| **Risks** | Models that charge interest on average balances must change a switch first; rounded models may fail |
| **Review findings** | P2-R02, P2-R03 |
| **Depends on** | P1 |
| **Blocks** | P2-1 |

### P6 — Terms the engine cannot model

| | |
|---|---|
| **Recommended** | Fixed classes; blocking terms refuse the import; no analyst override. A named hypothetical case is a later, separate route with the same tolerances |
| **Alternatives** | (a) Approximations approved by name. (b) A direction-of-effect note |
| **Implications** | Results are never presented as the real deal when they are not. Few real deals can pass before P2-2 and P2-9 |
| **Risks** | Slower path to a real case |
| **Review findings** | P2-R03 |
| **Depends on** | P2-2, P2-8, P2-9 |
| **Blocks** | P2-1 (refusal); P2-3 (hypothetical route) |

### P7 — EBITDA basis

| | |
|---|---|
| **Recommended** | One engine EBITDA, before cash compensation and other cash costs, which are entered separately. Contract EBITDA is recorded and bridged but drives nothing |
| **Alternatives** | (a) EBITDA after all cash compensation. (b) Contract EBITDA drives tests |
| **Implications** | Clear cash effect. Leverage, refinancing and recovery do not see the separate costs, so both leverage figures are shown |
| **Risks** | Overstated debt capacity if cash compensation is large |
| **Review findings** | P2-R03 (recommendation) |
| **Depends on** | – |
| **Blocks** | P2-1 (definition); P2-3 (values) |

### P8 — Attribution of returns

| | |
|---|---|
| **Recommended** | Keep IRR and P(IRR below hurdle) out. Consider P(NPV at the hurdle below 0) later, within existing limits |
| **Alternatives** | (a) Attribute mean IRR on defined paths. (b) IRR of average cash flows |
| **Implications** | Avoids comparing different populations |
| **Risks** | Users may ask for IRR attribution |
| **Review findings** | – |
| **Depends on** | P2-4 |
| **Blocks** | later tranche |

### P9 — Scheduled pricing, OID and lender fees

| | |
|---|---|
| **Recommended** | Rates by period set in advance; OID and fee in the lender's period-0 flow; borrower side through sources and uses; tax effect left out and disclosed |
| **Alternatives** | (a) Treat OID as extra margin. (b) Wait for the dated engine |
| **Implications** | Needed for any complete lender return. Changes approved engine and lender code |
| **Risks** | Highest review risk of the early tranches |
| **Review findings** | P2-R03 |
| **Depends on** | P2-1; K1 and K7 |
| **Blocks** | P2-2 |

### P10 — Order of work

| | |
|---|---|
| **Recommended** | Sequence A; P2-0, then P2-1 |
| **Alternatives** | (a) Sequence B. (b) P2-1 without P2-0 |
| **Implications** | Both sequences share the first three tranches. The slowest CI job has taken 22.8 of 25 minutes |
| **Risks** | P2-0 takes time without visible features |
| **Review findings** | P2-0 note |
| **Depends on** | – |
| **Blocks** | P2-0 and P2-1 |

### P11 — Horizon for lender returns

| | |
|---|---|
| **Recommended** | The forecast must run until the lender's exposure is resolved, including any share kept in a replacement loan. Book value is a separate, labelled valuation |
| **Alternatives** | (a) Always use book value. (b) Accept returns on resolved paths only |
| **Implications** | Full-population returns are comparable. Needs long forecasts |
| **Risks** | Late forecast years are weakly supported |
| **Review findings** | P2-R05 |
| **Depends on** | P3 |
| **Blocks** | P2-3; P2-1 refuses a retained share |

### P12 — Pricing and frontier analysis

| | |
|---|---|
| **Recommended** | A grid of stated structures, limits set first, sampling error on differences, no "optimal" |
| **Alternatives** | (a) An automatic search for the best spread |
| **Implications** | Shows trade-offs, including cases where more spread hurts |
| **Risks** | Results may be read as a recommendation |
| **Review findings** | P2-R05 (direction claims) |
| **Depends on** | P2-4 |
| **Blocks** | later tranche |

### P13 — Exact scope of P2-1 (new)

| | |
|---|---|
| **Recommended** | Document 15, section 15.2. Six inputs that the engine supports are refused at first |
| **Alternatives** | (a) Accept every canonical input. (b) Term loans only |
| **Implications** | Small enough to verify by hand, large enough for a full demonstration |
| **Risks** | A follow-up is needed for the six inputs |
| **Review findings** | P2-R04 |
| **Depends on** | P1, P5 |
| **Blocks** | P2-1 |

### P14 — One speed change in approved code (new)

| | |
|---|---|
| **Recommended** | Allow P2-0 part B to change how `ForecastSnapshot` in `credit_engine/aasc/versions.py` reads its own immutable text: facts that cannot change are read once. No formula, rule, format, fingerprint or public result changes |
| **Alternatives** | (a) Tests only. (b) Postpone and accept the CI risk |
| **Implications** | Measured on a scratch copy: the slowest test falls from 57 to 8 seconds (document 14). Users also gain, because pages and attributions read the same way. It is a change to independently cleared code, so it needs its own review |
| **Risks** | A shared object could be altered by a caller if copies were no longer fresh. The proposal keeps every public return value a fresh copy, with tests |
| **Review findings** | P2-0 note: the reviewer supported a tests-focused tranche. This goes further, so it is a separate decision |
| **Depends on** | P10 |
| **Blocks** | P2-0 part B only |

## 16.3 Existing open decisions that matter later

| ID | Topic | Needed for |
|---|---|---|
| F3 | Terming out a revolver | revolver maturities beyond P2-1 |
| F4 | Renewal that depends on the scenario | P2-9 |
| F5 | Rank of replacement debt | retained shares |
| F7 | Rate used in the refinancing coverage test | P2-4 sensitivities |
| K1–K7 | PIK policies | P2-2 (K1, K7), P2-9 |
| R1 | PIK on revolvers | none planned |
