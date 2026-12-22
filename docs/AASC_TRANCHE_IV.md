# AASC Tranche IV — Contractual Credit Engine Integration (AASC-08)

Status: implemented on `dev/aasc-tranche-4` and awaiting independent review. One PR; not merged; Tranche V not started.
Authorization: owner, 2026-12-21. Starting main: `6d45156a3ba3a1d2330da749e6fd1eac0dde5292`, the merge of PR #23. Its tree is identical to
the independently cleared head `8d6ca4c`. Synthetic data only. Every output is **model-implied** for a synthetic borrower: none is a
calibrated probability of default, a rating, a forecast or investment advice.

## 1. Preflight (mandatory, passed before any repository change)

- PR #23 was merged by the owner (`trenth0`, 2026-12-22T01:24:29Z), with merge commit `6d45156` and PR head `8d6ca4c`.
  `git diff 8d6ca4c 6d45156` is empty, and `8d6ca4c` is an ancestor of main.
- `main` had no `.agent/LOCK` and there were no open PRs. No Tranche IV branch existed (only `dev/aasc-tranche-1/2/3`).
- Before any implementation I read the following: README, TASKS, PRODUCT_VISION, HANDOFF, DEVELOPMENT_QUEUE, DECISIONS, METHODOLOGY
  sections 1–25, AASC Tranche I–III documents (including Tranche III §17 "proposed Tranche IV scope" and decision AASC-T3-D16), and the
  PR #23 review comments.
- Branch `dev/aasc-tranche-4` was created from verified main. The lock was acquired at `4e844ba`.

## 2. Capability inventory (attachment §3) — implemented vs planned, integration boundaries

| Component | What exists (implemented) | Boundary used by Tranche IV |
|---|---|---|
| Canonical operating model | V0.3 `run_structure(Scenario, CompanyStart, FinancingStructure)`. Annual periods 1..H. Revenue compounded from opening revenue; EBITDA = revenue × margin; capex, working capital, tax D&A and taxes with NOL modes (METHODOLOGY §2) | Called unchanged, one AASC path at a time |
| Stochastic path generator (V0.4) | `PathSet`: three factors (revenue level, margin, reference rate), immutable, arrays **re-derived from innovations** at construction | **Not usable** for AASC paths: an AASC path cannot be expressed as a PathSet without re-randomising. The adapter feeds yearly inputs directly; V0.4 is untouched |
| Financial statement projection | Engine rows (operating lines, cash flow, CFADS, FCF, ECF, balances, ratios) and `reconciliation_errors` | Used on every path |
| Contract schema / clauses | `ContractVersion`, the execution gate (`contract_to_financing`, `execution_problems`) and refusals (revolver PIK, toggle PIK, origination / amendment fees, borrowing bases, ...). Covenants are represented but not executed (acknowledgement required) | Every evaluation goes through the gate. Economic dependencies are never acknowledged |
| Debt service and liquidity | Floating interest (`max(ref, floor) + spread`), PIK, commitment fees, amortisation, revolver draws and availability, sweeps, maturities, refinancing, replacement facilities, liquidity warning | Unchanged |
| Default / shortfall definitions | Proxy default = first payment default or maturity default; the path stops | Unchanged; covenant breach is not default |
| Recovery waterfall | EV = max(0, EBITDA) × multiple. Distributable = EV(1 − cost) + cash above minimum − priority claims. Absolute priority, pro rata within a rank. Received in the default year, undiscounted (F6) | Unchanged |
| PD / LGD / EAD / EL aggregation | V0.5 `extract_outcome`, `aggregate`, `uncertainty` (Wilson, MC SE, bootstrap, convergence) | Reused unchanged on an outcome **adapter** (the same pattern the dated engine uses, METHODOLOGY §18.3) |
| Lender IRR | **Did not exist** (METHODOLOGY lists it as not modelled). The facility rows carry lender amounts funded, interest received and principal received | New read-only ledger and IRR / NPV in `credit_engine/aasc/contractual/lender.py` |
| Paired comparison | V0.6 `paired_metrics`, `paired_mean`, `paired_frequency`, `difference_stats` (need same path arrays) | Reused on adapters. Pairing is enforced by the record identities |
| Shapley | V0.6 exact Shapley over contract change groups (K ≤ 6) on a PathSet; `_build` change machinery | Change machinery reused; coalitions evaluated on the same AASC paths |
| Covenants / interventions | V0.7 observational covenants over the **dated** engine only; no enforcement, cures or interventions | Not available for annual AASC paths (refused output, disclosed) |
| Dated engine (V0.6.5) | Subannual ledger with dated outcomes | Not used: AASC paths are annual, with no validated intra-year allocation |
| Analyst workspace | AASC page (forecast, import, calibration, joint dependence, provenance) and legacy pages | New opt-in tab "Contractual evaluation (opt-in)" |
| AASC Tranche III | `require_current(run, ledger)` binds the run and its selected marginals only (AASC-T3-D16) | Called first. The full financial baseline is bound separately |

Unsupported, and therefore refused or disclosed rather than approximated: OID and upfront fees, call premiums, delayed draws, PIK
toggles, executable covenants and cures, sponsor equity and interventions, dated timing, the extension-driver revenue build-up, and
operating / dependence attribution.

## 3. Architecture (AASC-T4-D1)

The new package is `credit_engine/aasc/contractual/`, a separate, explicitly opt-in adapter. No production module imports it (a test checks
this); only the new workspace tab does.

It is a subpackage of the AASC package, so the existing AASC isolation tests (no production module imports `credit_engine.aasc`) cover
it. `import credit_engine.aasc` does not load it: the Tranche I–III modules stay standard-library only, while the contractual subpackage
depends on the engine and, through the V0.5 risk modules, on NumPy.

```
AASC JointRun (approved, current) ──require_current──┐
Forecast snapshot (current) ─────────────────────────┼─► evaluation_manifest ─► deterministic reconciliation (gate)
Financial baseline (complete, bound) ────────────────┤                          │
ContractVersion ──canonical execution gate───────────┘                          ▼
     per path k: mapped inputs (identity) ─► canonical validate_scenario ─► run_structure ─► reconciliation_errors
                 ─► input echo ─► extract_outcome ─► [parity: forecast_contract bit-identical] ─► lender ledger
     population: V0.5 aggregate / uncertainty (adapter) + distributions, liquidity, trajectories + returns
     ─► immutable EvaluationRecord (evaluation id) ─► compare_records / attribute_structures
```

Modules: `baseline.py` (binding and manifest), `mapping.py` (AASC-MAP-1), `evaluate.py` (reconciliation, parity, execution, credit
outputs), `lender.py` (ledger, IRR, NPV), `compare.py` (paired comparison, attribution), `record.py` (records, restore, status, trace).

## 4. Baseline binding and evaluation manifest (attachment §4–5; AASC-T4-D2, D3)

**Strict policy.** The run and the complete financial baseline share one forecast snapshot, and that snapshot must be the **current**
version of the forecast ledger. Any later forecast edit refuses the evaluation, including an edit to a driver the run did not select.
Earlier evaluations then become historical. Nothing is blended, defaulted, interpolated or substituted.

The baseline (`AASC-BASELINE-1`) contains:
- deal id, forecast version and fingerprint, horizon H and periods 1..H;
- currency USD, money unit USD millions, decimal rates, annual periods (anything else is refused, with no conversion);
- the company block: opening revenue, opening cash, minimum cash and the tax-loss convention;
- the refinancing market and the recovery assumptions;
- the operating table: **every** canonical driver for every period, from the snapshot base;
- the excluded-driver list, the accounting conventions and the source of the non-operating blocks (production scenario name and
  fingerprint).

`baseline_from_assumptions` builds the baseline from a production scenario and the snapshot. The production scenario's operating and
reference-rate inputs are not used.

`baseline_problems` checks:
- completeness, units and the period map;
- the canonical engine validation of the company and scenario blocks;
- the non-operating source fingerprint (an edit after binding is refused);
- with the snapshot: identity and every operating value;
- consistency of derived levels: the forecast's recorded derived revenue and EBITDA must equal the opening revenue compounded by
  growth, within 1e-6 USD m (derived points are recorded to six decimals). An inconsistent opening revenue is refused.

`evaluation_manifest` performs the following steps, in order:
1. `joint.require_current`.
2. The current-snapshot check.
3. `baseline_problems`.
4. A period check: the run periods must be exactly 1..H. Partial horizons are not padded.
5. A driver-class check: derived outputs are refused.
6. A check that each selected cell's base equals the baseline.
7. Settings validation.
8. The canonical contract gate.

The manifest (`AASC-EVAL-MANIFEST-1`, with its own fingerprint) records:
- the baseline and its fingerprint;
- the source run identity: run id, path digest, kind, format, seed, path count, driver order, fixed drivers, periods, forecast
  version, marginal calibration identities, dependence spec fingerprint, approval sequence and record, anchor and dependence event
  counts, persistence;
- the approval identities (dependence approval event and marginal anchor sequences);
- the mapping version and table, with the stochastic / fixed / unselected / excluded split;
- the contract trace (id, version, terms / version / provenance fingerprints, scope, unexecuted covenants) and the executed financing;
- versions: engine 0.3, V05-RISK-1, AASC-BASELINE-1, AASC-MAP-1, AASC-LENDER-1, the manifest format, RUN-3;
- the settings.

## 5. Operating path mapping AASC-MAP-1 (attachment §6–7; AASC-T4-D4)

Identity mapping. For each canonical driver, the engine input for path k and period t is the AASC value, unchanged. There is no
rescaling, recentring, re-randomisation, clipping or extra shock.
- **Stochastic** drivers of the run: `JointRun.value(k, d, t)`.
- **Fixed** drivers (deterministic method) and **unselected** canonical drivers: the bound snapshot base on every path.

| AASC driver | Engine input | Units | Domain (engine validation) | Interpretation |
|---|---|---|---|---|
| revenue_growth | operating.revenue_growth | decimal | (−1, ∞) | growth; the engine compounds the level from opening revenue |
| ebitda_margin | operating.ebitda_margin | decimal | (−∞, 1] | EBITDA / revenue |
| maintenance_capex_pct | operating.maintenance_capex_pct | decimal | [0, 1] | / revenue |
| growth_capex_pct | operating.growth_capex_pct | decimal | [0, 1] | planned growth capex / revenue |
| growth_capex_reduction_pct | operating.growth_capex_reduction_pct | decimal | [0, 1] | fraction of planned growth capex not spent |
| working_capital_pct_incremental_revenue | operating.… | decimal | [−1, 1] | WC investment / Δrevenue |
| other_operating_cash_costs | operating.other_operating_cash_costs | USD m | [0, ∞) | below EBITDA, deductible |
| cash_tax_rate | operating.cash_tax_rate | decimal | [0, 1] | on taxable income |
| tax_da_pct | operating.tax_da_pct | decimal | [0, 1] | / revenue |
| reference_rate | market.reference_rate | decimal | (−1, 1) | floating benchmark and refinancing |

Period: AASC `period_index` t maps to engine year t (annual), and year 0 is the opening balance sheet.

The engine derives the levels: `Revenue_t = Revenue_(t−1) × (1 + g_t)` and `EBITDA_t = Revenue_t × margin_t`. Levels are never
mapped.

Exclusions:
- **Extension drivers** (customer retention, new bookings, pricing) have no validated revenue build-up. Their path values are ignored
  and never combined with revenue growth (Tranche III already refuses selecting them with revenue growth).
- **Derived outputs** are refused as inputs.

Domain refusals by the engine are kept: for example, an unbounded working-capital tail draw above 1 refuses that path.

## 6. Deterministic reconciliation, input echo and same-path parity (attachment §8; AASC-T4-D5)

Nothing is published unless all three checks pass.
- **Deterministic reconciliation.** The baseline (every driver at its snapshot base, which is the marginal median) is evaluated
  through the adapter. It is compared with `forecast_contract` on a document built by the pre-existing, independent AASC route
  (`aasc.scenarios.operating_years`). The comparison is per year and per item: revenue, EBITDA, cash taxes, capex, working capital,
  FCF, CFADS, cash interest, amortisation, PIK, debt, cash, available liquidity (relative tolerance 1e-12 each), status and default
  type (exact). Rows and facility rows must also be identical in full. No plugs. The base trajectory is reported. It is **not** the
  mean of the paths.
- **Input echo, on every path.** Hand-computed operating identities of the mapped inputs must equal the engine rows within 1e-12
  relative: compounded revenue, EBITDA, maintenance and growth capex, working capital, tax D&A, other costs and reference rate. Engine
  `reconciliation_errors` must be empty.
- **Same-path parity**, on every path by default (`parity_audit='all'`, or the first k). The path is re-run through the unchanged
  public `forecast_contract` on a complete assumptions document. Rows, facility rows and the extracted outcome must be bit-identical.

## 7. Credit outputs (attachment §10; AASC-T4-D6)

Metric definitions are the **canonical V0.5 definitions, unchanged**. No credit metric definition was changed, so no separate
methodology approval was needed.
- **Default** = engine proxy. Covenant breach is not default.
- **Unconditional** (denominator N): cumulative PD by year, default frequency by year, horizon default frequency, borrower and lender
  EL (sum of path losses / N, path level; the V0.5 aggregate checks the identity EL = PD × conditional EAD × exposure-weighted LGD),
  EL as % of opening exposure, liquidity-warning frequency (any year and by year), revolver draw frequency.
- **Conditional** (named set and count): hazard by year (defaults / paths at risk); on default: EAD, lender EAD, borrower and lender
  path LGD distributions, recovery-rate distributions, default year (recovery timing = default year); trajectories per year over the
  paths that reached that year (revenue, EBITDA, debt, cash, available liquidity, gross leverage, interest coverage, debt service,
  CFADS), with undefined ratios counted.
- **Uncertainty** comes from the V0.5 `uncertainty`: Wilson intervals, Monte Carlo SEs, path bootstrap (seed from the run seed,
  spawn key 2), convergence and rare-event flags. Sampling uncertainty only; model, parameter and calibration uncertainty are excluded.
  A zero observed default count shows its upper bound and a "not proof of zero risk" note.
- **Population completeness.** If the engine refuses any path, credit and return outputs are **not computed**. The refused paths are
  listed with their reasons; no path is ever dropped.

## 8. Lender cash-flow ledger (attachment §11; AASC-T4-D7, D8)

The ledger is read from the engine facility rows and never changes a cash flow. It takes the lender's view (outflows negative), with
period 0 at closing.

Perspectives:
- tranche / facility: `facility_total[f]`, 100% of the facility (all holders);
- individual lender position: `lender_facility[f]`, lender share × total;
- aggregate lender package: `lender_total`, the modelled lender across all its positions (the sum over facilities).

Records store all three per path.

Original and replacement facilities are separate positions.

Components:
- initial funding (period 0);
- additional funding (draws and replacement funding);
- cash interest and fees **received** (due minus unpaid);
- principal received (amortisation, revolver paydown, sweep, maturity repayment from cash or by refinancing at par);
- recovery (default year);
- terminal claim value (only under `book_value_at_horizon`).

Memo lines: PIK capitalised (non-cash; received only through later principal or recovery), cash interest due, fees due, unpaid.
**OID and upfront fees are not supported by the contract engine** (refused at the gate), so no such line is assumed.

Identities, checked on every path:
- lender = share × facility, per component and period;
- recovery and the per-year lender totals equal the engine;
- principal roll-forward of each position;
- initial funding = lender opening exposure.

Restored records re-check that flows equal the sums of their components and facilities.

**Terminal claims** are an explicit required setting with no default.
- `unresolved`: claims outstanding at the horizon leave the path without IRR, NPV or net cash. It is counted as
  `unresolved_terminal_claim`.
- `book_value_at_horizon`: claims are valued at closing principal including capitalised PIK, plus unpaid interest and fees. This is an
  analyst valuation convention, not a modelled repayment, refinancing, sale or recovery.

Defaulted paths are resolved by the default-year recovery.

## 9. IRR and NPV (attachment §11; AASC-T4-D9)

IRR is the rate r > −1 with Σ c_t (1 + r)^−t = 0 on the annual flows. It is an annual effective rate, so no further annualisation is
applied. With v = 1/(1 + r) the equation is a polynomial in v > 0. The statuses are:

| Status | Condition | IRR |
|---|---|---|
| `unique` | exactly one sign change (Descartes: exactly one root) | float bisection |
| `unique_nonconventional` | two or more sign changes and **exactly one** distinct positive root, counted exactly by a **Sturm sequence in rational arithmetic** | root isolated by exact Sturm counting |
| `multiple_roots` | two or more sign changes and two or more roots | undefined; roots listed |
| `no_root` | two or more sign changes and no root | undefined |
| `complete_loss` | outflows with no inflow | −100%, by convention |
| `no_position` | no outflow | undefined |
| `unresolved_terminal_claim` | claim outstanding at the horizon under `unresolved` | undefined |
| `solver_failure` | a non-finite flow, or bisection fails to converge | undefined |

Flows below 1e-12 × the largest flow are treated as float noise.

Population statistics:
- Over paths with a defined IRR (denominator stated): mean (with SE), median, P5 and P95 (with distribution-free order-statistic
  intervals), P(IRR < 0) and P(IRR < hurdle) (Wilson).
- Over resolved paths: P(NPV at hurdle < 0), defined even where the IRR is not (equivalent to IRR < hurdle for conventional flows);
  P(net cash < 0); net cash and cash-multiple distributions; expected NPV at an **explicitly entered** rate.
- The **IRR of the mean cash flows** is reported next to the mean of the path IRRs, which is a different quantity.
- Excluded paths are counted by reason.

## 10. Same-path term-sheet comparison (attachment §12; AASC-T4-D10)

`compare_records(a, b)` requires identical deal, baseline fingerprint, source run, mapping, versions and settings; an identical mapped
path-set fingerprint; identical per-path inputs in the same order; and complete results on both sides. Only the financing terms may
differ.

Estimators are the unchanged V0.6 paired functions:
- ΔEL by level with paired SE and correlation;
- ΔPD from the migration table with Newcombe intervals;
- Δ conditional EAD / LGD.

Lender-return deltas:
- ΔNPV per path on paths resolved on both sides;
- ΔIRR on paths with a defined IRR on both sides, with counts, mean, median and P(alternative higher).

The kind (`identical_terms` / `financing_terms_differ`) and the contract relation are reported. Covenant observation and the
refusals of unsupported clauses are unchanged. The comparison isolates financing-structure effects on identical operating paths. It
does not imply identical contractual outcomes path by path.

## 11. Attribution (attachment §13; AASC-T4-D11)

**Integrated:** financing-structure attribution only. Exact Shapley over at most six contract change groups uses the existing change
machinery (`comparison.attribution._build`, `_validate_groups`, `_conflicts`). Every coalition is evaluated in full (gate,
reconciliation, parity) on the **same** AASC paths.

| Property | Definition |
|---|---|
| Reference | the base contract |
| Target | base + all groups |
| Factors | the change groups |
| Value function | path-level lender / borrower claim loss and lender NPV at the entered rate, averaged over the same N paths |
| Population | the run's paths |
| Counterfactual | none on the operating side (paths held fixed) |
| Exactness | exact (2^K coalitions) |
| Interactions | one-at-a-time effects reported |
| Reconciliation | efficiency checked path by path (≤ 1e-9) |

Any infeasible coalition makes the result `partial (no complete decomposition)`, with the reasons.

**Deferred to Tranche V:** attribution of operating-risk assumptions, dependence changes and realised path outcomes. These need
coherent correlated counterfactuals and a reference population that have not been validated.

## 12. Evaluation records (attachment §14; AASC-T4-D12)

An `EvaluationRecord` (`AASC-EVAL-RECORD-1`) is immutable: no attribute setting, copies return the same object, and pickling is
refused. It holds:
- the manifest;
- every path: run path index, input fingerprint, stochastic inputs, canonical outcome, lender ledger and yearly lines;
- validation evidence, including the mapped path-set fingerprint;
- results, metric definitions and refused outputs.

The evaluation id is the SHA-256 of the canonical content, so identical inputs give the identical id (tested).

Status:
- **current** only while the run is current, the forecast is unchanged, and the supplied baseline and contract are the bound ones;
- otherwise **historical**, with reasons;
- a **restored** record is always historical. `reproduce` re-runs the evaluation and reports whether the id is reproduced.

On restore, the following checks apply:
- id = content;
- baseline and manifest fingerprints;
- the canonical V0.5 per-path and per-set semantic checks (`risk.outcome_set._path_problems`, `_set_problems`);
- the lender-ledger sums;
- the results are recomputed from the stored paths and must be equal.

`trace(path_id)` links an outcome to its run path index, its stochastic and deterministic inputs, the baseline and the contract.
Fingerprints detect accidental change and inconsistency. They do not authenticate the author.

## 13. Analyst workflow (attachment §15)

The workspace AASC page has a new tab, **Contractual evaluation (opt-in)** (`workspace/ui/aasc_credit_page.py`). It is labelled as
distinct from the legacy stochastic workflow. The steps are:
1. Select a current approved run. Historical, illustrative and independence runs are listed but not selectable.
2. Inspect the mapping, with each driver's role on this run.
3. See the excluded drivers and any baseline problems; choose the production scenario for the non-operating inputs.
4. Select and review the contract: the two shipped synthetic structures.
5. Review the complete baseline.
6. Choose the terminal treatment (required; run buttons are disabled until it is chosen), optional NPV and hurdle rates, then run.
7. Read the credit outputs (PD table with intervals and liquidity, EL, conditional EAD / LGD).
8. Read the lender returns (status counts, IRR statistics, IRR of mean flows, NPV, hurdle probabilities, one traced path's ledger) and
   download the record.
9. Compare the two structures on identical paths.

A restored record is shown as HISTORICAL. The comprehensive dashboard is Tranche V.

## 14. Validation

Tests use hand-calculable synthetic references, not only self-validation:
- `tests/test_aasc_t4_credit.py` (26 tests):
  - handoff refusals: illustrative, independence, withdrawn and stale runs; an unselected-driver edit;
  - baseline edits: currency, units, opening cash, operating value, missing value; inconsistent opening revenue; horizon / period map;
    explicit terminal treatment; unsupported clause;
  - compounding by hand; unchanged values; deterministic drivers identical across paths; base = median ≠ mean; extension driver
    excluded;
  - recorded reconciliation and parity; one path rebuilt by hand and run through the public `forecast`;
  - **no-default** par loan (IRR = coupon 12% exactly, NPV by hand); floating NPV by hand from the stored rates; PIK (non-cash memo,
    IRR = 14%); amortising 50% participation (flows and IRR by hand);
  - **all-default** year 1 (EV and distributable by hand, EAD = principal + unpaid, IRR = (paid + recovery)/P − 1, EL = mean loss);
  - seniority waterfall; maturity default without refinancing; unresolved terminal claims counted;
  - engine domain refusal reported, never dropped;
  - legacy isolation: no production import of the adapter; production forecast unchanged.
- `tests/test_aasc_t4_returns.py` (8 tests): analytic IRR cases (10%; roots 10% and 20%; double root 50%; no root; complete loss; no
  position; non-finite; partial loss; deferred start); 300 random flows against an independent NumPy polynomial solver; NPV; the mean
  of IRRs versus the IRR of the mean (0% versus √1.04 − 1); undefined-IRR accounting; settings; revolver-draw ledger identities; no
  OID line.
- `tests/test_aasc_t4_compare.py` (12 tests): identical comparison = 0; ΔEL, ΔNPV and its SE, and ΔPD by hand; pairing refusals;
  different contract ids; two-group Shapley by hand with efficiency; infeasible coalition; K > 6 refused; reproducible id;
  export / restore historical / reproduce; three tamper cases; historical after an edit or other inputs; trace and immutability.
- `tests/test_workspace_aasc_t4.py` (3 tests): AppTest workflow, the strict-policy block after an unselected-driver edit, and the no-current-run state.
- Browser: `examples/aasc_t4_browser_check.py` (real Streamlit + Chrome). Evidence is in `docs/screenshots/aasc_t4/`, with the log in
  `docs/screenshots/aasc_t4/browser_log.txt`.
- Benchmark: `examples/aasc_t4_benchmark.py`; results in §15.
- Full regression with the CI command (`python3 -m unittest`) at the final code: 1696 tests, OK (49 new). A clean install of
  `.[dashboard]` into a fresh virtual environment, followed by the Tranche IV tests in it: 49 tests, OK. Browser check at the final code:
  12 of 12 checks True.
- Exact-head CI correction. On `1669306`, the Python 3.13 job failed. The Tranche III isolation text scan also reads the `build/lib`
  copy that `pip install .` leaves in the checkout, and it found the literal Tranche III module name in the adapter package docstring. I
  reproduced this locally with a build directory, then reworded the docstring (no code or test change).

## 15. Performance and memory

Measured with `examples/aasc_t4_benchmark.py` on the development container (2 CPU cores, single process). The setup is 3 stochastic
drivers plus 1 fixed, 5 periods, the shipped synthetic financing, and full same-path parity unless stated.

| Paths | AASC run (s) | Evaluation, full parity (s) | Evaluation, parity on 10 paths (s) | Peak Python allocation (MiB) | Record JSON (MiB) |
|---|---|---|---|---|---|
| 500 | 0.96 | 1.73 | 1.00 | 28.1 | 2.76 |
| 1000 | 1.20 | 2.99 | 2.12 | 56.3 | 5.46 |
| 2000 | 1.06 | 6.78 | 3.57 | 112.6 | 10.87 |
| 5000 | 0.87 | 13.31 | 6.24 | 254.1 | 27.09 |

(2026-12-22, Python 3.13, 2 cores, default risk settings with 1000 bootstrap resamples; the peak allocation is measured in a separate
tracemalloc pass because tracing slows execution. The browser check evaluated 500 paths under two structures, comparison included, in
about 9–11 s end to end.)

The cost is linear in paths. Full parity roughly doubles engine time; `parity_audit=k` audits the first k paths. The record holds every
path (ledger and outcome), so its size grows linearly.

## 16. Legacy preservation

Unchanged:
- default production behaviour and the shipped assumptions;
- V0.4 path generation and PathSet;
- contractual semantics and unsupported-clause refusals;
- V0.5 / V0.6 metric functions and the dated, covenant and workspace production pages;
- the reviewed AASC Tranche I–III methodology (no AASC module was modified);
- the workspace package format (records are exported as separate JSON).

The full regression suite runs with the same command as CI, and CI configuration and timeouts are unchanged.

## 17. Limitations and unresolved questions

1. **Horizon.** The AASC example has five periods and the shipped financing has maturities 5–7. Claims outstanding at the horizon need
   the explicit terminal treatment; no refinancing or recovery beyond the horizon is modelled.
2. **Median anchoring.** Paths are fed as generated: the marginals are anchored at the median (the base) and there is no recentring.
   The mean path generally differs from the base.
3. **OID / upfront fees, call premiums, delayed draws, PIK toggles** are unsupported by the contract engine, so no IRR includes them.
4. **Covenant observation** is not available for annual AASC paths (dated engine only).
5. **Population completeness.** A single engine-refused path suppresses population outputs. A domain-truncated AASC calibration may be
   needed for unbounded working-capital tails.
6. **IRR conventions.** Complete loss counts as −100%. Book-value terminal valuation is a convention and is labelled as one.
7. **Quantile intervals** use the normal approximation to the binomial.
8. **Record size** grows with the path count; records are not stored in the workspace package.
9. **Fingerprints are not authentication.** A deliberate rewrite that preserves every identity and recomputes all checks is not
   detectable.
10. Workspace contracts are limited to the two shipped synthetic V0.3 structures. Mapping workspace deal documents (dated contracts)
    into V0.3 contracts is not part of this tranche.

## 18. Proposed Tranche V (not started)

- Comprehensive dashboard: path explorer, distributions and trajectories charts, saved evaluations in the workspace package.
- Attribution of operating-risk assumptions, dependence and realised path outcomes, with validated correlated counterfactuals.
- Side-by-side with the legacy V0.4 paths.
- Optional dated evaluation of AASC paths (needs a validated intra-year allocation) and therefore covenant observation.
- Revenue build-up mapping for extension drivers.
- Lender economics needing contract support (OID, fees, call protection), each only after its own methodology decision.
