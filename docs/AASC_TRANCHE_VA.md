# AASC Tranche V-A: integrated analytics, underwriting dashboard and explainability

Status: implemented on `dev/aasc-tranche-5a`, for independent review. Not merged.

- Authorized by the owner on 2026-12-22, after PR #25 (CI timeouts) was cleared READY_FOR_OWNER_REVIEW at `93b73dc` (comment
  7960624826) and merged (main `7049814`).
- Tranche V-B is not authorized.
- Decisions: AASC-T5A-D1..D10 (DECISIONS.md). Methodology: docs/METHODOLOGY.md section 27.

All results are **model-implied for a synthetic borrower** under stated analyst assumptions. Default frequencies are simulated
frequencies: they are not calibrated probabilities of default or ratings.

## 1. Scope

| Item | Implemented as |
|---|---|
| 1 Integrated workflow | Dashboard section 1: forecast, marginal calibrations, correlation matrix, persistence, operating fan charts, contract, lender economics, each with its identity |
| 2 Path inspection | `analytics.inspect_path`: full canonical replay of one path, with the yearly operating, liquidity, leverage, interest, PIK, default, refinancing, recovery and lender lines and the facility rows |
| 3 Visualizations | `credit_chart_data`, `return_chart_data`, `hurdle_curve` and dashboard sections 3–4 (PD with Wilson bands, EAD, LGD, EL, IRR, NPV, multiples, hurdle achievement) |
| 4 Preservation | denominators, CONDITIONAL labels, IRR status counts, numerical-failure and unavailable reasons, terminal treatment, CURRENT / HISTORICAL on every view |
| 5 Paired term-sheet comparison | `terms.edit_contract` (canonical `apply_change`, supported terms only) evaluated on the identical run; `compare_records` |
| 6 Shapley visualization | `analytics.waterfall` over the existing exact financing-only attribution: steps, one-at-a-time effects, interactions, reconciliation |
| 7 Saved evaluations in packages | workspace package format 5 (`contractual_evaluations`), restore only through `restore_record` (full replay), historical only, migration from formats 2–4 |
| 8 Legacy comparison | `legacy.legacy_comparison`: population-level, independent-sample comparison with a V0.4 path set under the same contract version |
| 9 Expanded Shapley | proposal only: docs/AASC_TRANCHE_VA_SHAPLEY_PROPOSAL.md |

Not implemented, as instructed: unsupported contractual clauses, dated covenant execution, new distribution families, Student-t
copulas, OID, fees, revenue build-up mapping, and any expanded attribution.

## 2. Preflight (2026-12-22)

- **PR #25.** Cleared READY_FOR_OWNER_REVIEW at exact head `93b73dc` in comment 7960624826 (2026-12-22T17:22:47Z). Merged by `trenth0`
  at 17:23:56Z as main `7049814`.
- **Main contents.** Main contains Tranche I (`3023a84`), II (`3b0937a`), III (`6d45156`) and IV (`db7f92f`, head `f4c7383`), and the CI
  update; `git diff 93b73dc..origin/main` is empty.
- **No conflicts.** There is no `.agent/LOCK` on main, no open PR and no other Tranche V branch.
- **Lock.** Execution lock acquired on the new branch `dev/aasc-tranche-5a` (`2923e59`).

## 3. Modules (all under `credit_engine/aasc/contractual/`, opt-in, read-only over records)

| Module | Role |
|---|---|
| `analytics.py` (AASC-ANALYTICS-1) | path inspection, chart data, hurdle curve, waterfall; authority (live / historical) |
| `terms.py` | editable term sheets through canonical change requests; attribution change groups |
| `legacy.py` (AASC-LEGACY-CMP-1) | population comparison with the legacy V0.4 pathway |

Small additive changes to existing modules:

- **`evaluate.lender_entry`.** The per-path lender entry is now built by one shared function, so the record and the path-inspection
  replay build it identically. This is a pure refactor: records are byte-identical, and every Tranche IV test, including the
  record-replay tests, passes unchanged.
- **`compare.attribute_structures`.** Each Shapley metric additionally reports `reference_value` (empty coalition) and `target_value`
  (full coalition), so a waterfall can start and end at levels. Contributions, efficiency and totals are unchanged.

## 4. Path inspection

`inspect_path(record, path_id)`:

1. Rebuilds the path's engine inputs: the recorded baseline operating series, overwritten by the recorded stochastic inputs.
2. Checks that they reproduce the recorded inputs fingerprint.
3. Runs `run_operating` with the recorded bound baseline and executed financing.
4. Requires the outcome record and the lender entry to equal the record exactly, after JSON normalisation, which is the form in which
   the record stores them. Any difference raises AascCreditError and nothing is shown.

It returns:

- **Every year until default or the horizon.** Status and default type, reference rate, revenue, EBITDA, capex lines, working capital,
  taxes, CFADS, free and excess cash flow, opening and closing cash, available liquidity, undrawn commitments, revolver draws and
  paydowns, minimum-cash shortfall, funding gap, opening and closing debt, net debt, gross and net leverage, interest coverage, cash
  interest, commitment fees, PIK interest, unpaid interest, scheduled and paid amortization, prepayments, maturity amounts, refinanced
  principal, replacement funding, refinancing rate and gap, enterprise value, distributable value, EAD, recovery, claim loss, LGD, and
  the engine lender lines.
- **`debt_service`** (cash interest + commitment fees + amortization paid) and the EBITDA margin.
- **The facility rows** of the canonical engine.
- **The stored outcome and lender ledger**, and the record's authority.

A refused path (engine domain) is shown as refused with its reason and is not replayed. Restored records can be inspected; their
authority is historical.

Independent reference: `tests/test_aasc_t5a_analytics.py`.

- The test builds a production assumptions document by hand from the run's values and runs the public `credit_engine.forecast`.
- It compares 16 yearly lines and checks that revenue is compounded from opening revenue.

## 5. Visualization data and population rules

| View | Population | Label |
|---|---|---|
| Cumulative default frequency by year | all N paths | unconditional; Wilson score interval at the record's confidence (sampling only); none for a deterministic sample; reconciled to the record |
| EAD, LGD and default year | defaulted paths (D of N) | **CONDITIONAL on borrower default**; LGD only where EAD > 0, with the count excluded |
| Expected loss | all N paths | per-path losses, zero on surviving paths |
| Path IRR | paths with a defined IRR | CONDITIONAL below N; IRR status counts and excluded statuses (numerical_failure, multiple_roots, unresolved_terminal_claim, …) shown; reconciled to `irr_defined_count` |
| Path NPV | resolved paths | unavailable with reason when no rate was entered, no path is resolved, or an NPV is not representable (numerical_failure) |
| Gross multiples | receipts: funded positions; with mark: funded and resolved positions | book mark labelled as a valuation convention |
| Hurdle achievement | IRR: defined-IRR paths; NPV: resolved paths | below / AT / above counts under the reviewed boundary policy; AT never counted as below |

`hurdle_curve` at the record's hurdle equals the record's `irr_threshold_counts['hurdle']` and `npv_at_hurdle_counts`. On an exact par
loan (floor above every simulated rate, so the IRR is 12% on every path), the counts are exactly AT at 12%, above at 5% and below at
15%.

## 6. Editable term sheets and same-path comparison

- **Editable terms** (`EDITABLE_FIELDS`):
  - cash spread;
  - rate floor;
  - scheduled amortization;
  - maturity year;
  - lender participation.
- **Mechanism.**
  - Each edit is a canonical `ChangeRequest('set_facility_term', origination)` applied with `apply_change`.
  - The canonical contract validation decides validity; for example, a negative spread or a participation above 1 is refused.
  - Nothing is clipped.
- **Excluded**: fees and OID, PIK and interest policy, principal and sources-and-uses fields, identifiers and types, and covenants.
- **Evaluation.** The edited version is evaluated on the **same approved run** with the same baseline and settings. Both records share
  the mapped path-set fingerprint, so `compare_records` pairs them path by path.
- **Status.** The comparison carries `comparison_status` against both contracts and the displayed settings.

## 7. Financing attribution waterfall

`waterfall(attribution, metric)` takes a complete `attribute_structures` result and returns:

- the reference level;
- one step per change group, with the exact Shapley contribution, the one-at-a-time change and the interaction (their difference);
- the target level.

The **reconciliation** check is reference + Σ contributions = target, within 1e-9 relative. It is reported with the per-path efficiency
error of the attribution. A partial attribution (infeasible coalitions) has no waterfall; its infeasible coalitions are listed.

The waterfall colours are neutral: blue for an increase, amber for a decrease. An increase in EL and an increase in NPV have opposite
meaning, so no "good" or "bad" colouring is used.

Independent reference: a hand two-group Shapley built from four separately evaluated contracts.

## 8. Workspace package format 5 (saved contractual evaluations)

| Rule | Behaviour |
|---|---|
| Format | `AASC-WORKSPACE-PACKAGE-5` adds `contractual_evaluations`: a list of exported evaluation records, inside the package fingerprint |
| Saving | `AascWorkspace.save_evaluation(record)` accepts only EvaluationRecords whose source run is a recorded run of the workspace (same run id and path digest), whose bound forecast version exists in the ledger with the recorded fingerprint, and whose deal matches. Idempotent by evaluation id; at most 6 per workspace (each holds every path) |
| Restoring | Every saved evaluation is restored **only** through `restore_record`: structural, manifest and provenance validation, then full deterministic replay through the canonical engine, with identical content required. It must belong to the package (its run and forecast version). Any failure refuses the whole package atomically |
| Authority | Restored evaluations are HISTORICAL; restoring never makes one current |
| Migration | Formats 4, 3 and 2 are upgraded explicitly with an empty evaluation list and a visible UPGRADED note. A newer `AASC-WORKSPACE-PACKAGE-*` format is refused, never down-converted. Saving always writes format 5 |
| Compatibility | A format-4 fixture written by the Tranche IV code (`tests/fixtures/aasc_v4_tranche4_package.json`) restores. Two existing assertions of the current save format were updated from 4 to 5 (tests/test_aasc_t2_approval.py, tests/test_workspace_aasc_t3.py), and the format-4 restore is now covered by the fixture test |
| Forgery helpers | Two existing test helpers build self-consistent forged packages by re-fingerprinting a hard-coded format-4 key list (tests/test_workspace_aasc_t3.py, tests/test_workspace_aasc_t3_review_r1.py). With format 5 their forgeries no longer matched the fingerprint, so the packages were refused for the wrong reason; the full regression run exposed this when one test also checked the refusal message. Both helpers now fingerprint every body key, so each forgery is again refused by the check under test. Verified: an untampered re-fingerprinted package restores, and the development-format, run-identity and dependence-fingerprint forgeries are refused with their specific reasons. No test was weakened |

The package carries every path of each saved evaluation. In the browser check, one 500-path, three-year evaluation gave a 3.66 MiB
package.

## 9. Comparison with the legacy stochastic pathway

`legacy_comparison(record, outcome_set, path_set)` compares the AASC evaluation with a V0.4 legacy path set
(`credit_engine.paths.generate`) evaluated by `evaluate_contract_outcomes` under the **same contract version**. The comparison is
refused when:

- the contract version fingerprints differ;
- the path set is unverified;
- the outcomes were not evaluated on the supplied path set.

Methodological basis:

- **Independent samples.** The two operating models differ, as do the assumption documents and seeds, so there is no path-level
  correspondence. Every statistic is population-level: no pairing, no per-path differences, no attribution.
- **Common horizon** T = min(AASC horizon, legacy horizon).
  - The canonical engine is causal. A test checks that public forecast rows for years ≤ 5 are identical whether the forecast runs 7
    years or is truncated to 5.
  - Legacy defaults after year T are therefore not counted, and their losses are zero within T.
  - Lender returns are **not** compared, because their terminal valuation depends on the horizon.
- **Statistics.**
  - Cumulative default frequency by year, with a Wilson interval on each side and the Newcombe (1998, method 10) hybrid score interval
    for the difference of two independent proportions.
  - Borrower and lender EL with Welch's standard error (normal interval; Welch–Satterthwaite degrees of freedom reported).
  - Revenue and EBITDA-margin marginals by year from the full operating paths.
- **Basis disclosure.** Each comparison lists its differences: models, assumptions, independent draws, truncated horizon, returns not
  compared.

Independent reference: hand counts, a hand Newcombe interval and a hand Welch standard error.

## 10. Underwriting dashboard (workspace)

The new opt-in tab "Underwriting dashboard (opt-in)" sits on the AASC page (`workspace/ui/aasc_dashboard_page.py`). It reads the
latest evaluation of the Contractual evaluation tab, or a saved evaluation. Its sections:

1. integrated workflow;
2. path inspection;
3. credit risk;
4. lender economics;
5. term-sheet editor;
6. financing attribution;
7. saved evaluations;
8. legacy comparison.

Behaviour:

- **Status.** Every view shows the record's CURRENT / HISTORICAL status, bound to the run, baseline, contract and displayed settings.
- **Read-only cases.** Saved and restored evaluations are read-only: no term editing, and no legacy comparison, because a restored
  record carries only the contract fingerprint.
- **Caching.** Computations are cached per evaluation id, which is safe because records are immutable.
- **Saving.** Saving an evaluation reruns the page, so the package download in the Provenance tab includes it. The first browser run
  found this lag and it was corrected.

## 11. Accessibility

Every chart has:

- a Vega-Lite `description`;
- a visible "Chart description" caption with the population and the key number;
- a "Data table (text alternative)" expander.

Interactive controls carry visible labels. Measured in the real-browser check (section 12):

- every chart has a description;
- every interactive control in the dashboard has an accessible name;
- keyboard Tab traversal reaches the controls, each with a focus indicator;
- axe-core 4.x (local tool, not a project dependency) found:
  - one `region` node, Streamlit's own `#stFloatingOverlayPortal`, which is not dashboard content;
  - nothing else.

The dashboard heading was changed to h2 to keep the heading order; the existing Contractual evaluation tab still has a pre-existing
`heading-order` finding, which was left unchanged.

Not tested: screen readers, mobile layouts, high-contrast modes and browsers other than Chrome.

## 12. Validation

- **Tests first.**
  - The 19 Tranche V-A tests were written before the implementation and run on `2923e59`, which is main `7049814` plus the lock only.
  - All 19 failed, each because the feature did not exist (missing modules, workspace methods or dashboard): 18 errors and 1 failure.
    Log: docs/screenshots/aasc_t5a/tests_before_implementation.txt.
  - Final count: 23 tests in the two new modules (tests/test_aasc_t5a_analytics.py 14, tests/test_workspace_aasc_t5a.py 9).
    Added during the work: a horizon-causality basis test, a newer-format refusal and two AppTests (path inspection with legacy
    comparison; restored package shown historical and read-only).
- **Independent references.**
  - The public `credit_engine.forecast` on a hand-built assumptions document (path inspection).
  - Hand counts and Wilson intervals (charts).
  - An exact par-loan IRR case (hurdle curve).
  - A hand two-group Shapley from four separately evaluated contracts (waterfall).
  - A hand Newcombe method-10 interval and a hand Welch SE (legacy comparison).
  - A format-4 fixture written by the Tranche IV code (migration).
- **Full regression** (`python3 -m unittest`, local, Python 3.13):
  - **1775 tests OK** on `0eab290`, the code of the final head, in 1530 s.
  - The first full run, on `16c3361`, found one failure. A pre-existing test helper re-fingerprinted packages with the format-4 key
    list; it was fixed and documented in section 8.
- **AppTest.** The dashboard workflow, term edit with comparison and waterfall, path inspection with legacy comparison, and a restored
  package shown historical and read-only.
- **Real browser** (Streamlit 1.68 + Chrome, `examples/aasc_t5a_browser_check.py`, synthetic package; log and screenshots in
  docs/screenshots/aasc_t5a), checks D1–D18 all passed:
  - the dashboard renders with every section and CURRENT status;
  - 11 charts, each with a description and a data table;
  - 134 controls, all with accessible names;
  - keyboard focus indicators;
  - axe-core: only Streamlit's overlay-portal `region` node;
  - path inspection replay verified on a defaulted path;
  - edited term sheet on identical paths (CURRENT comparison);
  - waterfall reconciliation passed;
  - legacy comparison of 500 paths in 8.2 s;
  - save, then a 3.66 MiB format-5 package download, then restore with replay in 8.3 s, then shown HISTORICAL and read-only;
  - a production page renders afterwards with no exception.
- **Benchmark** (`examples/aasc_t5a_benchmark.py`, single process, two-core machine, 5 periods, parity on 10 paths; seconds;
  raw output: docs/screenshots/aasc_t5a/benchmark.txt):

| Paths | Evaluate | Inspect one path | Credit chart data | Return chart data | Hurdle curve (21) | Edit + evaluate + compare | Legacy generate + evaluate + compare | Record MiB | Restore with replay |
|---|---|---|---|---|---|---|---|---|---|
| 500 | 2.69 | 0.07 | 0.23 | 0.11 | 0.15 | 2.60 | 0.71 | 2.94 | 1.03 |
| 1,000 | 3.33 | 0.19 | 0.63 | 0.29 | 0.52 | 6.79 | 1.92 | 5.80 | 3.37 |
| 2,000 | 6.80 | 0.52 | 1.55 | 0.82 | 1.18 | 11.43 | 2.65 | 11.54 | 6.14 |

  The analytics costs are dominated by parsing the immutable record JSON. The dashboard caches each view per evaluation id. Package
  size is about 5.8 MiB per 1,000 saved paths.
- **Exact-head CI**: reported in the review request on the PR, because recording it here would change the head.

## 13. Limitations

- **Waterfall scope.** Financing-only attribution, at most 6 change groups, exact. Operating, dependence and persistence attribution
  is proposed but not implemented.
- **Legacy comparison scope.** Population-level only, from different models; it cannot explain *why* the frequencies differ. It is
  available only for the latest evaluation, because a restored record keeps the contract fingerprint, not the contract.
- **Hurdle curve** on a fixed 0–20% grid in the dashboard; the API accepts any grid in (-1, 10].
- **Term editing** is limited to five executed fields, with origination context only (no amendments).
- **Package size** grows with paths × years for each saved evaluation (cap: 6 evaluations).
- **Uncertainty scope.** Wilson, Newcombe and Welch intervals describe Monte Carlo sampling only, not model or assumption uncertainty.
- **Accessibility.** Automated and keyboard checks only (see section 11).
