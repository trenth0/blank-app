# AASC Tranche V-A: integrated analytics, underwriting dashboard and explainability

Status: implemented on `dev/aasc-tranche-5a`. The independent review (PR #26, comment 7967994722, CHANGES_REQUESTED on
`4812c9e`) raised AASC-VA-R01..R05; the corrections are in section 14 and wait for independent re-review. Not merged.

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

## 14. Independent review corrections AASC-VA-R01..R05 (review comment 7967994722 on `4812c9e`)

Authorized by the owner on 2026-12-22.

- **Preflight.** The branch was at the reviewed head `4812c9e`; PR #26 was open and unmerged; main was `7049814`; there was no lock.
  The lock was acquired at `d7c9377`.
- **Tests first.** The reproduction tests were written before any correction and run on the reviewed code:
  `tests/test_aasc_t5a_review_r1.py` (backend, 27) and `tests/test_workspace_aasc_t5a_review_r1.py` (AppTest, 13).
  - Every test that targets a finding failed; four guard tests passed as expected.
  - Evidence: `docs/screenshots/aasc_t5a_r1/reproduction_before_corrections.txt`.
- **Unchanged.** No canonical financial calculation, metric definition, Tranche I–IV safeguard, tolerance, approval gate or CI file
  changed. Decisions: AASC-T5A-D11..D15.

### R01: attribution and cached results bound to the selected evaluation

**Attribution binding.** A financing attribution is stored with:
- the evaluation it was computed from;
- the live basis: run, bound-baseline fingerprint, contract version and return settings;
- the edits.

It is shown only for that evaluation, and only if its empty coalition *is* that evaluation. It carries its own status:
- **CURRENT** while the evaluation is current and the basis and edits are unchanged.
- Otherwise **HISTORICAL**, with every reason: the evaluation is historical, the run, baseline, contract or settings changed, or the
  edits changed. It is still displayed under its original basis.

For any other evaluation the dashboard says that the attribution belongs to another evaluation and does not draw it. Same-path
comparisons are bound to the evaluation id and their edits; a later edit is flagged.

**Caching.** Cached dashboard views hold numbers only, keyed by the immutable content id. Authority (LIVE / HISTORICAL) and status
are always computed from the record object and the live context. A restored copy with the same id therefore shows HISTORICAL even
when the cache is warm.

**Tests:**
- switching to a saved evaluation B while A is the latest;
- changing the discount rate;
- withdrawing the dependence approval;
- changing the edits;
- a restored same-id copy with a warm cache.

### R02: package membership checked against the package's own run and ledger

`AascWorkspace._evaluation_problems` now requires all of the following:

1. Every source-run identity field equals the package's validated recorded run: seed, path count, layout, periods, forecast,
   marginal calibrations, specification and approval, event counts and persistence.
2. The dependence approval identity is the package's history entry, and the marginal approvals are the run's calibrations.
3. The baseline is bound to the package's forecast snapshot: every operating value and the derived levels, via
   `baseline_problems`, under the strict same-snapshot policy. The run's base values for the selected drivers equal the baseline.
4. The run, **regenerated** from its own record (`joint.verify_run`, digest equal), reproduces every recorded path's index, id,
   mapped stochastic inputs and inputs fingerprint, in order, and the mapped path-set fingerprint. Deterministic and fixed drivers
   come from the bound baseline.

How it is applied:
- **When.** On save (reusing the in-memory run when its record is identical and intact) and on restore (one regeneration per run).
  Any contradiction refuses atomically.
- **Authority.** It never grants live authority: restored records stay HISTORICAL. A standalone record restore stays historically
  unverified.
- **Scope of the guarantee.** This is package consistency, not authorship authentication.

**Tests.** Each substitute below is built with recomputed fingerprints and replay-consistent content, and `restore_record` accepts
it (checked as a precondition):
- seed;
- path count;
- a baseline value of an unselected deterministic driver;
- the approval identity;
- marginal provenance;
- a single mapped stochastic input;
- saving a substituted record.

All are refused by the package; the genuine record restores.

**Cost.** Regeneration is small next to the record replay (section 12 benchmark below).

### R03: package size bounded by the app's upload limit

The limit is `UPLOAD_LIMIT_BYTES` = 20 × 1024 × 1024 bytes:
- It equals `.streamlit/config.toml` `server.maxUploadSize = 20`. Streamlit multiplies by 1024 × 1024, and a test keeps the two equal.
- It applies to the package as serialised by `package_text`, the download form (JSON, indent 1).

Where it is enforced:
- **Before a save.** The size includes the saved evaluations (aggregate). The refusal gives the package size, the record size, the
  limit and the alternatives: fewer paths, remove a saved evaluation, or keep the record download, which is subject to the same
  limit.
- **On restore.** Checked before any validation or replay.
- **At download.** The button is disabled with the reason.

Other rules:
- Record downloads state their size and warn when a record cannot be re-uploaded.
- Nothing is truncated, and no infrastructure limit was raised. A larger limit would need a separate measured proposal (memory,
  replay time) and owner approval.

**Tests:**
- an exact inclusive boundary;
- an aggregate refusal with the first save kept;
- an oversized restore refused atomically;
- the download problem reported;
- the AppTest refusal message.

### R04: legacy comparisons bound to their actual basis

`legacy_comparison` refuses unless the outcome-set metadata agrees with the supplied path set's actual values:
- seed, path count, horizon, input fingerprint, methodology and fingerprint;
- the outcomes are the path set's paths, in order;
- the contract version and the evaluation scope are the record's.

The result records both actual bases:
- **AASC:** evaluation, run, seed, horizon, baseline and settings;
- **legacy:** seed, paths, horizon, methodology and input fingerprint.

The dashboard stores each comparison with the evaluation id, the live basis and the requested controls, and shows its basis. It is
labelled **HISTORICAL** when any of these happens:
- the legacy seed or path count changes;
- the run, baseline, contract or settings change;
- the evaluation becomes historical;
- a later request fails. The failure is reported and the earlier result is never relabelled as new.

New requests are allowed only for the CURRENT latest evaluation of the selected contract; otherwise the button is disabled with the
reasons. Kept: independent-sample population comparison, common horizon, no lender-return comparison.

### R05: populations, unavailable results and the loss distribution

**Canonical populations.** Chart populations, labels and summary statistics come from the record's canonical return summary; there
is no independent re-reduction. The NPV chart title and description carry the canonical CONDITIONAL / UNCONDITIONAL label.

**NPV at each hurdle.** NPV-at-hurdle counts and a curve are shown for every resolved population, also when no IRR is defined. In
that case the IRR curve is explicitly unavailable, with the status counts (for example no_root).

**Unavailable results** state their canonical reason:
- not requested;
- no resolved path;
- numerical failure;
- no defaulted path with positive EAD.

**Loss distribution.** A histogram of per-path loss over **all N** paths (zero-loss survivors included), with the canonical
unconditional EL and robust summaries.

**Zero-default note.**
- Stochastic sample: the note cites the actual Wilson upper bound.
- Deterministic sample: the note cites no interval.
- This is presentation only: the stored record text is unchanged because records are immutable. The Contractual evaluation tab uses
  the same note.

**Tests:**
- zero defined IRRs with resolved NPV;
- partial resolution (unresolved terminal treatment);
- numerical failure, in the canonical unavailable form;
- deterministic zero default with no positive-EAD default;
- a stochastic zero default;
- the loss distribution.

No metric definition changes.

### Expanded Shapley proposal

- The persistence domain was corrected to [0, 1), as the code enforces.
- The reviewer's V-B recommendations are recorded as input in proposal section 10. They are not authorized and not implemented.

### Validation of the corrections

- **Full regression** (`python3 -m unittest`, local, Python 3.13): **1815 tests OK** on `d0d1c12`, in 1541 s. The package, workspace
  and test code at `d0d1c12` is identical to the final head; later commits change docs, evidence and the two example scripts only.
- **Targeted tests.** 63 tests across the reproduction and Tranche V-A modules pass after the corrections. Before the corrections they
  failed as recorded.
- **Real browser** (`examples/aasc_t5a_review_browser_check.py`, Streamlit 1.68 + Chrome, synthetic package; log and screenshots in
  `docs/screenshots/aasc_t5a_r1`). Every check passed:
  - **R01a/b.** Attribution CURRENT for A. With saved B shown, A's waterfall is hidden and the reason is given.
  - **R01c.** After a discount-rate change the attribution is HISTORICAL, still under its basis.
  - **R04a/b.** Legacy comparison CURRENT with its basis. After a seed change it is HISTORICAL with the actual basis kept.
  - **R05.** NPV at each hurdle, and the loss distribution over ALL paths.
  - **R02a–c.** Two evaluations saved; a 6.63 MiB package restored through the uploader with replay and run regeneration in 12.4 s.
  - **R01d.** The restored copy of A, whose id equals the cached live A, shows authority HISTORICAL.
  - **R03a.** A 2,000-path evaluation with two saved is refused: the aggregate would be 20.22 MiB, above 20.00 MiB. Sizes and
    alternatives are shown.
  - **R03b–e.** After removing both, the 2,000-path evaluation is saved, and its 13.80 MiB (14,465,946-byte) package is downloaded,
    restored through the uploader in 19.0 s and shown HISTORICAL.
- **Resource benchmark** (`examples/aasc_t5a_review_benchmark.py`; workspace fixture, 5 periods, shipped synthetic financing,
  all-path parity; seconds; raw output in `docs/screenshots/aasc_t5a_r1/benchmark.txt`):

| Paths | Evaluate | Save (membership + size) | Package MiB | Bytes per path | Regenerate run | Restore (replay + regeneration) |
|---|---|---|---|---|---|---|
| 500 | 2.42 | 0.29 | 4.51 | 9,050 | 0.17 | 1.99 |
| 1,000 | 4.12 | 0.59 | 8.72 | 8,942 | 0.19 | 3.69 |
| 2,000 | 7.08 | 1.08 | 17.15 | 8,890 | 0.24 | 6.58 |

  - **Capacity.** At about 9 KB per path for a 5-period evaluation, the 20 MiB limit holds one evaluation of about 2,290 paths, or
    several smaller ones in aggregate. Bytes per path depend on the facility structure: the browser package's 2,000-path evaluation
    was 13.8 MiB.
  - **Too large to save.** The 5,000- and 10,000-path runs offered by the run generator can be evaluated and downloaded as records
    (with a size warning), but cannot be saved in a package. This is refused with the sizes, never truncated.
  - **Regeneration** is under 0.3 s and is negligible next to the record replay.
- **CI on `8acdc9e` (run 51191654520).** The test (3.10) job failed: `tests/test_aasc_t5a_review_r1.py` imported `tomllib`, which
  exists only from Python 3.11. Its import error stopped the whole module.
  - The test now reads the `[server] maxUploadSize` line directly, keeping the same assertion. No product code changed.
  - Every new or changed file compiles under Python 3.10.20.
  - `tests.test_aasc_t5a_review_r1` and `tests.test_aasc_t5a_analytics` (41 tests) pass under Python 3.10 after `pip install .`,
    the CI test-job install.
- **Exact-head CI** on the corrected final head: reported in the consolidated response on PR #26, because recording it here would
  change the head.

### Remaining limitations and decisions for the owner

- **Package capacity** is bounded by the 20 MiB upload limit, about 2,300 paths at 5 periods for the shipped structure. A larger
  limit or a compact export format (for example no indentation, or compression) would need a separate measured proposal and owner
  approval. Nothing was changed.
- **Package consistency is not authentication.** A forger who also rewrites the run record, the approvals and the ledger
  consistently can still build a self-consistent package. Restored evaluations therefore remain HISTORICAL, never authoritative.
- **Legacy comparison input.** Each comparison regenerates the legacy path set from the shipped assumptions and simulation settings.
  Comparing against a saved legacy path set is not offered.
- **Expanded attribution** remains a proposal; the reviewer's recommendations are recorded for the separate authorization.
