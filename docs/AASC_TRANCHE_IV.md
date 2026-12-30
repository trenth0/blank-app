# AASC Tranche IV — Contractual Credit Engine Integration (AASC-08)

Status: implemented on `dev/aasc-tranche-4`; independent review corrections AASC-IV-R01..R06 (§19) and re-review corrections
AASC-IV-R07..R10 (§20) complete, awaiting targeted independent re-review. One PR (#24); not merged; Tranche V not started.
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
- **Same-path parity**, on every evaluated path by default (`parity_audit='all'`; an explicit integer k audits the first k evaluated
  paths). The path is re-run through the unchanged public `forecast_contract` on a complete assumptions document. Rows, facility rows
  and the extracted outcome must be bit-identical. The record states the actual tested population (`audited_paths`,
  `evaluated_paths`, `all_evaluated_paths`, `coverage`); refused paths are never executed and are never counted as audited (R06).
- **Publication re-validation (R02).** After all paths, `require_current`, the current forecast snapshot, the owned baseline and
  manifest fingerprints, the contract version fingerprint and the contract's execution to the recorded financing are checked again;
  any change during the run refuses publication. Throughout the run only the manifest's owned deep copies of the baseline, settings
  and financing are used, so the caller's objects (or a progress callback) cannot change the economics.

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
- terminal BOOK MARK (only under `book_value_at_horizon`): a valuation convention, never a repayment or receipt.

Memo lines: PIK capitalised (non-cash; received only through later principal or recovery), cash interest due, fees due, unpaid.
**OID and upfront fees were not supported by the contract engine when this tranche was built** (they are since FEE-1, METHODOLOGY 29), so no such line is assumed.

Identities, checked on every path:
- lender = share × facility, per component and period;
- recovery and the per-year lender totals equal the engine;
- principal roll-forward of each position;
- initial funding = lender opening exposure.

Period flows within the engine's own tolerance (1e-9 USD m) of zero are netting noise; they are set to zero and disclosed
(`noise_zeroed`). **Gross cash multiples (R04)** come from the reconciled component totals, not from netted period flows:
`receipts_to_horizon` = (cash interest and fees + principal + recovery) / (initial + additional funding), defined for every funded
position (an unconditional statistic that excludes claims still outstanding), and `with_terminal_mark`, which adds the terminal book
mark and is defined only for resolved positions. A position with no funding is `no_position` (no multiple).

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
| `unique` | exactly one sign change (Descartes: exactly one root) | sign bisection in u = ln v with log-space scaling, r = expm1(−u), residual-validated |
| `unique_nonconventional` | two or more sign changes and **exactly one** distinct positive root, counted exactly by a **Sturm sequence in rational arithmetic** | isolated by exact counting, refined by log-space bisection (odd multiplicity) or exact counting (even), residual-validated |
| `multiple_roots` | two or more sign changes and two or more roots | undefined; roots listed |
| `no_root` | two or more sign changes and no root | undefined |
| `complete_loss` | **gross** funding > 0 with no receipt and no terminal mark at all (decided from the reconciled components, R10) | −100%, by convention |
| `no_position` | no gross funding, no receipt, no mark (exact zeros; zero participation) | undefined |
| `no_net_inflow` / `no_net_outflow` / `no_flows` | the NETTED annual flows have no positive / no negative / no non-zero period although gross receipts or funding exist: the netted IRR has no root; not a total loss or an absent position | undefined, counted |
| `unresolved_terminal_claim` | claim outstanding at the horizon under `unresolved` | undefined |
| `numerical_failure` | a non-finite or out-of-envelope flow (|c| > 1e15 USD m, more than 200 periods), a root whose float rate fails the residual check, or a bounded root-isolation / refinement step that cannot complete (R08) | undefined, counted |

**Numerical envelope (R03).** Inside `irr()` only exact zeros are zero: tiny real receipts are kept. Every reported rate must satisfy the
scaled residual check |Σ c_t (1+r)^−t| ≤ 1e-9 × Σ |c_t| (1+r)^−t evaluated in log space (no overflow or underflow). Roots whose float
representation fails the check (in practice 1 + r below about 1e-7) are `numerical_failure`, never `complete_loss` or `no_root`. `npv`
is evaluated in log space and raises rather than returning a non-finite value; population NPV statistics are unavailable, with the
count, if any path NPV is not representable.

Population statistics:
- Over paths with a defined IRR (denominator stated): mean (with SE), median, P5 and P95 (with distribution-free order-statistic
  intervals), P(IRR < 0) and P(IRR < hurdle) (Wilson).
- Over resolved paths: P(NPV at hurdle < 0), defined even where the IRR is not (equivalent to IRR < hurdle for conventional flows);
  P(net cash < 0); net cash and gross-multiple-with-mark distributions; expected NPV at an **explicitly entered** rate.
- Over every funded position (unconditional): the gross receipts-to-horizon multiple.
- **Conditional labelling (R05).** Every statistic carries its population (`denominator`) and is labelled `CONDITIONAL on k of N paths`
  whenever k < N; with no resolved path the NPV, hurdle-NPV and IRR-of-mean statistics are `unavailable` with the reason, never a
  value.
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

**Resources (R06).** The 2^K × N path-evaluation budget (`max_path_evaluations`, default 128,000, raised only explicitly) is checked
**before** any evaluation. Each coalition's full record is released as soon as its per-path value vectors and identities are extracted,
so at most one full record is alive at a time (peak memory does not grow with K; see §15). Every coalition must share the basis of the
first one (baseline, run, mapping, settings, ordered path inputs). The result lists each coalition's evaluation id, contract version
fingerprint and actual parity coverage, the path count over which efficiency was checked and the maximum efficiency error.

**Deferred to Tranche V:** attribution of operating-risk assumptions, dependence changes and realised path outcomes. These need
coherent correlated counterfactuals and a reference population that have not been validated.

## 12. Evaluation records (attachment §14; AASC-T4-D12)

An `EvaluationRecord` (`AASC-EVAL-RECORD-2`; format 1 records are refused) is immutable: no attribute setting, copies return the
same object, and pickling is refused. It holds:
- the manifest;
- every path: run path index, input fingerprint, stochastic inputs, canonical outcome, lender ledger and yearly lines;
- validation evidence, including the mapped path-set fingerprint;
- results, metric definitions and refused outputs.

The evaluation id is the SHA-256 of the canonical content, so identical inputs give the identical id (tested).

Only `evaluate` and `restore_record` can create records (the constructor refuses any other caller, R01).

Status:
- **current** only while the run is current, the forecast is unchanged, and the supplied baseline, contract **and displayed settings**
  are the bound ones (R05);
- otherwise **historical**, with reasons;
- a **restored** record is always historical. `reproduce` re-runs the evaluation and reports whether the id is reproduced.

On restore (R01), the following checks apply, and any failure (including malformed input) is an `AascCreditError`:
- exact top-level structure, supported format, id = content;
- manifest structure, manifest and baseline fingerprints, complete baseline validation, current methodology / format versions,
  settings in validated canonical form, the mapping split implied by the source run, valid executed financing, contract trace present;
- exactly `n_paths` path entries in order with well-formed stochastic inputs for exactly the mapped stochastic drivers;
- **full replay**: the deterministic core `evaluate.execute` is re-run from the recorded baseline, financing and per-path inputs through
  the canonical engine (validation, `run_structure`, reconciliation, input echo, outcome extraction, lender ledger, IRR, every credit
  and return summary, the deterministic reconciliation and same-path parity against the public `forecast` with the recorded
  financing), and the rebuilt content must be **identical** to the stored content (first difference reported).

Not re-established by restore (needs the live objects; checked by `status` and `reproduce`): the source run's values and approvals, the
dependence and anchor ledgers, and the contract-gate step from the contract version to the recorded financing.

**Comparison authority (R01).** `compare_records` accepts only genuine records. Two records from `evaluate` give a `live` comparison whose
currency is checked by `comparison_status` (both records current for the run, ledger, baseline, both contracts and the displayed
settings); any restored record gives a `historical` comparison.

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
- Review corrections: `tests/test_aasc_t4_review_r1.py` (34 tests: record integrity and replay, tamper cases, refusal states,
  constructor, comparison authority and status, baseline binding under callbacks and mid-run authority changes, IRR numerics with
  residual checks and scaled analytic cases, gross multiples, conditional returns, settings-bound status, attribution budget and record
  release, parity coverage) and `tests/test_workspace_aasc_t4_review_r1.py` (5 AppTest tests). See §19.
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

After the review corrections (R01–R06):

| Paths | AASC run (s) | Evaluation, full parity (s) | Evaluation, parity on 10 paths (s) | Restore (validation + full replay) (s) | Peak Python allocation (MiB) | Record JSON (MiB) |
|---|---|---|---|---|---|---|
| 500 | 1.22 | 2.63 | 1.93 | 0.93 | 28.5 | 2.89 |
| 1000 | 0.91 | 4.73 | 2.89 | 1.59 | 56.7 | 5.71 |
| 2000 | 1.09 | 7.22 | 4.59 | 4.64 | 113.9 | 11.36 |
| 5000 | 1.05 | 18.06 | 8.45 | 9.23 | 238.1 | 28.32 |

Exact financing-structure attribution (`python examples/aasc_t4_benchmark.py --attribution`):

| Groups K | Coalitions | Paths | Path evaluations | Time (s) | s per path evaluation | Peak Python allocation (MiB) | Max efficiency error |
|---|---|---|---|---|---|---|---|
| 2 | 4 | 500 | 2,000 | 8.6 | 0.0043 | 21.5 | 1.8e-15 |
| 3 | 8 | 500 | 4,000 | 17.8 | 0.0045 | 21.6 | 1.8e-15 |
| 3 | 8 | 1000 | 8,000 | 25.4 | 0.0032 | 43.5 | 1.8e-15 |

Peak memory depends on N (one record alive at a time), not on K. At about 3–4.5 ms per path evaluation (full parity), the default
budget of 128,000 path evaluations corresponds to roughly 7–10 minutes on this container (for example K = 6 with 2,000 paths);
larger problems must raise `max_path_evaluations` explicitly.

(2026-12-22, Python 3.13, 2 cores, default risk settings with 1000 bootstrap resamples; the peak allocation is measured in a separate
tracemalloc pass because tracing slows execution. Before the corrections: 1.73 / 2.99 / 6.78 / 13.31 s full parity and 27.1 MiB record at
5,000 paths; the evaluation is now somewhat slower mainly because of the log-space, residual-validated IRR solver.)

The cost is linear in paths. Full parity roughly doubles engine time; `parity_audit=k` audits the first k evaluated paths and the record
states the reduced coverage. The record holds every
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
6. **IRR conventions.** Complete loss (no receipt at all) counts as −100%. Book-value terminal valuation is a convention and is labelled
   as one; it is never presented as a repayment. Rates outside the numerical envelope are `numerical_failure` (§9).
7. **Quantile intervals** use the normal approximation to the binomial.
8. **Record size** grows with the path count; records are not stored in the workspace package.
9. **Fingerprints are not authentication.** Restore replays every published figure from the recorded inputs, but fabricated
   self-consistent inputs (stochastic values, manifest identities) are detectable only by `reproduce` against the live run and ledgers.
11. **Restore cost.** Restore replays every path through the engine (§15), so it costs about as much as an evaluation.
10. Workspace contracts are limited to the two shipped synthetic V0.3 structures. Mapping workspace deal documents (dated contracts)
    into V0.3 contracts is not part of this tranche.

## 18. Proposed Tranche V (not started)

- Comprehensive dashboard: path explorer, distributions and trajectories charts, saved evaluations in the workspace package.
- Attribution of operating-risk assumptions, dependence and realised path outcomes, with validated correlated counterfactuals.
- Side-by-side with the legacy V0.4 paths.
- Optional dated evaluation of AASC paths (needs a validated intra-year allocation) and therefore covenant observation.
- Revenue build-up mapping for extension drivers.
- Lender economics needing contract support (OID, fees, call protection), each only after its own methodology decision.

## 19. Independent review corrections AASC-IV-R01..R06 (review comment 7938727766 on `d1381ae`)

Authorised 2026-12-21 / 22. Reproduction tests were written first (`tests/test_aasc_t4_review_r1.py`,
`tests/test_workspace_aasc_t4_review_r1.py`).
- First run, on the reviewed code plus the lock file: 18 failures and 12 errors out of 36 tests.
- The final 39 tests against a clean worktree of `d1381ae`: 22 failures and 14 errors. The three passes are the legitimate round trip
  and two numerical guard tests. Log: `docs/screenshots/aasc_t4/review_r1_reproduction_on_d1381ae.log`.
- After the corrections, all 39 pass. Full regression: 1735 tests OK. Browser check: 15 of 15 True (C8b–C8d and C11 are new). Accepted methodology is unchanged:
- fail-closed population on any refused path;
- all-path parity by default;
- the explicit terminal treatment, with the book mark labelled as a valuation convention;
- the canonical V0.5 / V0.6 metrics;
- financing-only attribution.

There is no OID, covenant enforcement, dated AASC integration, new distribution family, copula or operating-risk attribution.

| Finding | Correction | Decision |
|---|---|---|
| R01 record integrity, restore validation, comparison authority | Private constructor (only `evaluate` / `restore_record`). Restore = exact structural and manifest validation plus **full deterministic replay** of `evaluate.execute` through the canonical engine; rebuilt content must equal the stored content. Malformed input gives `AascCreditError`. `compare_records` accepts only genuine records and reports `authority` live / historical; `comparison_status` binds both records, both contracts and the displayed settings. Record format 2 | AASC-T4-D13 |
| R02 immutable baseline binding | Only the manifest's owned deep copies (baseline, settings, financing) are used after the manifest. Publication re-validation (run, forecast, fingerprints, contract version and execution) refuses any change made during the run | AASC-T4-D14 |
| R03 IRR numerical validity | Only exact zeros inside `irr()`. Log-space bisection in u = ln v (relative precision), `r = expm1(−u)`. Exact Sturm classification kept. Every reported rate passes the scaled residual check (1e-9), otherwise `numerical_failure` (counted). Log-space `npv` never returns a non-finite value. Ledger netting noise (≤ 1e-9 USD m, the engine tolerance) is zeroed and disclosed. AASC-LENDER-2 | AASC-T4-D15 |
| R04 gross multiple | `gross_multiples` from reconciled component totals: `receipts_to_horizon` (every funded position) and `with_terminal_mark` (resolved positions, book mark labelled); `no_position` without funding | AASC-T4-D16 |
| R05 dashboard | Unavailable statistics rendered with their reasons and denominators. CONDITIONAL / UNCONDITIONAL labels on every return statistic. Record status bound to the displayed settings. The comparison has its own CURRENT / HISTORICAL status. A previous result stays visible as HISTORICAL when the run stops being current. A restored record is rendered in full as HISTORICAL | AASC-T4-D17 |
| R06 attribution resources and parity evidence | Budget preflight before any evaluation; records released per coalition (at most one alive); shared-basis check; per-coalition identities and parity coverage; efficiency path count. Parity coverage states the actual tested population; refused paths are never counted as audited | AASC-T4-D18 |

Remaining limitations:
- restore cannot authenticate fabricated but self-consistent inputs (only `reproduce` against the live run can);
- the default attribution budget is a policy choice for owner confirmation;
- the 5-year illustrative horizon keeps CONDITIONAL return figures under `unresolved` (owner methodology note: decision use later
  needs mature or resolved claims or a separately justified valuation, including replacement facilities).

## 20. Re-review corrections AASC-IV-R07..R10 (re-review comment 7954325484 on `2ca713e`)

Reproduction tests were written first: `tests/test_aasc_t4_review_r2.py` (16) and `tests/test_workspace_aasc_t4_review_r2.py` (1,
AppTest). On the reviewed head, 15 of the 17 tests fail (10 failures and 5 errors). The other two are never-raise guards that happen to
pass. The log is `docs/screenshots/aasc_t4/review_r2_reproduction_on_2ca713e.log`. All 17 pass after the corrections.

Accepted methodology is preserved:
- owned-baseline binding and full-record replay;
- the canonical engine integration;
- the gross cash multiple;
- dashboard history handling and financing-only Shapley attribution;
- all-path parity by default and fail-closed populations.

No production calculation and no CI configuration changed.

- **R07 — record creation and provenance.**
  - There is no public builder. `_issue` is internal to `evaluate`, and it registers the id of every record that `evaluate` issues in
    the current process. `status` and comparison `authority` recognise as live only registered, evaluated records, and anything else
    is historical.
  - Restore now refuses internally contradictory provenance claims that can be checked without live objects (`provenance_problems`):
    - an exact source-run layout and types, `kind = approved`, and the current `RUN_FORMAT`; the record's `versions` no longer simply
      copy the recorded run format;
    - SHA-256 identities;
    - seed, path and cell limits;
    - a unique, disjoint stochastic and fixed driver layout with no derived drivers;
    - exactly one governing calibration per selected driver and period, inside the recorded anchor prefix, with consistent
      deterministic flags;
    - persistence keys;
    - the approval identity (action, sequence, record fingerprint) consistent with the source run, and marginal approvals consistent
      with the calibrations;
    - a contract trace with the exact AASC layout, the `aasc_contractual_evaluation` mode, binding to the recorded baseline, the
      engine version, a known scope consistent with the covenant acknowledgements, and no economic dependencies.
  - Restored records expose `provenance` (live source run, approvals and contract gate marked `unverified`). Their status reasons say
    so. This is not authentication.
- **R08 — IRR roots and boundaries.**
  - Root isolation now picks a rational split point that is guaranteed not to be a root. It tries the log-space geometric mean first,
    then distinct dyadic points, with an exact fallback. Isolation and refinement have step bounds, and any bounded procedure that
    cannot complete returns a typed `numerical_failure`, never an exception.
  - `irr([-100, 400, -400, 100])` gives `multiple_roots` with roots −61.8034%, 0% and 161.8034%.
  - **Boundary policy.** A path is AT a threshold (0 for negative returns, or the hurdle) when the threshold passes the same scaled
    residual test used to accept a root. AT paths are counted separately (`irr_threshold_counts`, `at_threshold`) and are never counted
    as below. Otherwise the side follows the sign of the scaled NPV at the threshold; for a double root it follows the validated float
    rate. Net cash and NPV at the hurdle use the same 1e-9 relative band. Paired superiority reports higher / equal / lower under the
    same policy. Rates are never rounded.
- **R09 — overflow.**
  - Distribution summaries use the direct sums up to 1e150 in magnitude. Above that they are normalised by the largest magnitude
    (mean, standard error and quantiles), and anything still not representable is reported unavailable with the reason.
  - Paired return deltas call the unchanged V0.6 `difference_stats` only inside the same envelope. Path NPV failures are counted, and
    unavailable deltas carry the reason, denominator and conditional flag. The credit comparison is always preserved.
  - The dashboard renders the nested reasons.
- **R10 — economic classification.** `classify` decides `complete_loss` and `no_position` from the GROSS reconciled components:
  - Funding 100 with a draw of 20 and an interest receipt of 10 nets to [−100, −10]; this is `no_net_inflow`, not complete loss.
  - A tiny receipt zeroed by the 1e-9 USD m netting tolerance is never called complete loss.
  - The terminal-mark multiple's denominator is the funded *and* resolved positions; the receipts-to-horizon denominator is every
    funded position.
  - The difference between the netted IRR and the receipts-to-horizon multiple is explained in the documentation and the dashboard.

Validation:
- Full regression at the corrected code: 1752 tests, OK.
- Real-browser check: 15 of 15 True.

The CI time margin is documented separately in `docs/CI_TIMEOUT_NOTE.md`. CI configuration is unchanged pending owner authorisation.
