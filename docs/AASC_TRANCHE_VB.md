# AASC Tranche V-B: comprehensive operating, dependence and financing attribution

**Status:** methodology and validation plan. This document was written BEFORE the implementation, as the authorization requires; the
validation evidence will be added at the end. It is on the branch `dev/aasc-tranche-5b`, and the work will go to independent review
as its own PR. Nothing is merged without owner approval.

- **Authorization.** Owner, 2026-12-23. The preflight passed: PR #26 was cleared READY_FOR_OWNER_REVIEW at `30bfd00` (comment
  7996745711) and merged by the owner as main `e7ff2b2`. Main contains Tranches I–IV, the CI update and Tranche V-A. There was no lock
  and no conflicting branch. The lock was acquired at `f76484f`.
- **Inputs read.**
  - `docs/AASC_TRANCHE_VA_SHAPLEY_PROPOSAL.md`, including section 10 (the reviewer's recommendations);
  - `docs/METHODOLOGY.md` sections 22–27;
  - the Tranche IV and V-A review findings.

All results are **model-implied sensitivity estimates for a synthetic borrower**. They are not empirically calibrated default
probabilities, not ratings and not causal explanations.

## 1. Question and scope

How much of the change in a credit outcome, between the approved reference evaluation and a set of alternative assumptions, comes from
each group of alternatives? The groups are:

- the shape of each operating driver's marginal distribution;
- the latent correlation matrix;
- the common temporal persistence;
- grouped supported financing terms.

**Attributed metrics** (population means over the N paths):

| Metric | Per-path value m_i |
|---|---|
| Horizon default frequency | 1 if the borrower defaults in a year <= H, else 0 |
| Borrower expected loss | borrower claim loss (0 on surviving paths) |
| Lender expected loss | lender claim loss (0 on surviving paths) |
| Expected lender NPV | lender path NPV at the evaluation discount rate. **Only when every path of every coalition is resolved and representable**; otherwise unavailable with the reason |

Lender IRR and the other lender-return metrics continue to be reported for the reference and the target, but they are **not**
attributed: there is no conditional IRR attribution.

**Out of scope:**
- approximate Shapley methods (Owen, permutation sampling);
- pair-level correlation players;
- Student-t copulas;
- new distribution families;
- unsupported financing clauses;
- OID and fees;
- dated covenant execution;
- larger package limits;
- any change to canonical financial calculations.

## 2. Players

There are K players, with K ≤ 7, so at most 2^7 = 128 coalitions. Each player has a reference value (the approved basis) and an
alternative value.

| Player id | Reference → alternative | Rules |
|---|---|---|
| `marginal:<driver>` (one per changed stochastic driver) | the approved calibration of that driver in **every** run period → an alternative calibration (percentile assignment and/or an existing Tranche II method / kernel / support) in every period | The approved forecast values (bear / base / bull) are **unchanged**, so the base anchor and median are preserved. Each alternative cell must calibrate (`methods.calibrate` status ok) and pass the economic and numerical eligibility checks of `methods.eligibility`, but it is **never approved**: the approval component is not used and not fabricated. The deterministic / stochastic layout is preserved cell by cell: a deterministic reference cell stays deterministic and a stochastic one stays stochastic. Fixed drivers and drivers outside the run cannot be players |
| `dependence:matrix` | the approved latent matrix R0 → an alternative R1 as **one** player | R1 must pass `dependence.matrix_report` (exact symmetry, unit diagonal, PSD, feasible factor; singular allowed with the same reporting as approval). No pair players and no hybrid matrices: every coalition uses R0 or R1. No repair of any kind |
| `persistence:phi` | phi0 → phi1 | domain [0, 1) (`dependence.persistence_problems`) |
| `financing:<group>` | a canonical change group (Tranche IV `ChangeGroup`) | supported editable terms only (`terms.EDITABLE_FIELDS`), applied with the canonical `apply_change` gate; several edits may form one group; groups must not conflict (`_conflicts`) |

An alternative identical to its reference is allowed. It is a **dummy player**: identical cells, the identical matrix (the reference
factor is used, section 3) or the identical phi make its coalitions bit-identical, so its contribution is exactly 0 on every path.

## 3. Counterfactual construction (common random numbers)

### Shared innovations

The approved run draws, for each path k and period t, exactly N standard normals e_{k,t} (N = number of stochastic drivers), from the
private seeded generator `LatentRng(seed)`, in the fixed order: path, then period, then dimension.

**Every coalition uses these same innovations**: same seed, same path count, same consumption order. The counterfactual generator is
a verbatim copy of `joint._generate`'s loop, with the factor, phi and the cell distributions as inputs:

- `w = F e` (F is n × m);
- `z_1 = w_1`;
- `z_t = phi z_{t-1} + sqrt(1 - phi^2) w_t`;
- `x = Q_cell(Phi(z))`, through the unchanged `dependence.latent_value`.

Per-draw validation (`methods.validate_draws`) applies to every cell. Any failure makes the coalition infeasible. Nothing is clipped,
redrawn or dropped.

### Reference factor and bit-identity

Without the matrix player, F is the reference pivoted-Cholesky factor C0 (n × r0) from `matrix_report(drivers, R0)`, exactly as
`_generate` uses it. This is guarded at run time:

- **Generator equivalence.** With no operating player on, the counterfactual generator must reproduce the approved run's **path
  digest** bit-for-bit. Otherwise the attribution is refused.
- **Empty-coalition identity.** The empty coalition, and every financing-only coalition, is evaluated through the *Tranche IV route
  itself* (`evaluate` on the approved run). The empty coalition's evaluation id must equal the supplied reference evaluation's id,
  meaning bit-identical content. Otherwise the attribution is refused.

### Reference-compatible alternative factor: Procrustes alignment

**Construction.** Pad C0 and C1 (the pivoted-Cholesky factor of R1, n × r1) with zero columns to n × N: C0p and C1p. All N drawn
innovations exist even when r0 < N; the reference ignores the extra ones. Then:

- C1a = C1p Q*, where Q* = argmin over orthogonal Q of ||C1p Q − C0p||_F (orthogonal Procrustes).
- Q* = U V' from the singular value decomposition C1p' C0p = U Σ V'.
- U, Σ and V come from a deterministic **one-sided (Hestenes) Jacobi SVD** of M = C1p' C0p (`svd_jacobi`, pure Python, fixed
  sweep order). The singular values come directly from the orthogonalised columns, not from the eigenvalues of M'M.
- **Singular values ≤ SIGMA_TOL · max(1, σ_max)** (SIGMA_TOL = 1e-10) are treated as zero. Their columns of U are replaced
  deterministically by Gram–Schmidt completion over the standard basis vectors, in index order; the retained columns are
  re-orthonormalised. The rotation is accepted only if max |Q'Q − I| ≤ ORTHO_TOL (1e-12).

*Implementation note (changed from the first draft of this document).* The first draft took U and V from the eigen decomposition of
M'M with the tolerance applied to σ = √eigenvalue. That squares the condition number: for a **singular alternative** (R1 → Rs) the
null eigenvalue of M'M came out as 1.15e-16 (rounding), so σ ≈ 1.07e-8 exceeded the tolerance, u = M v / σ amplified rounding, Q was
not orthogonal and the reconstruction error was 0.988 (test V6 caught it). The one-sided Jacobi SVD returns the null singular
value at rounding level (≈ 1e-16 · σ_max), so it is classified as zero. SIGMA_TOL is 1e-10 to sit at the existing factor
tolerance (FACTOR_TOL, EIG_TOL = 1e-10) rather than below it.

**Properties (each tested, section 8):**

1. C1a C1a' = R1, up to the pivoted-Cholesky reconstruction error (≤ 1e-10, the existing limit), since Q* is orthogonal.
2. ||C1a − C0p||_F is the minimum over every n × N factor of R1. Every such factor is C1p O for some orthogonal O. The squared minimum
   equals the Bures–Wasserstein distance tr R0 + tr R1 − 2 tr (R0^½ R1 R0^½)^½, which tends to 0 as R1 → R0. This gives
   **near-reference continuity**, including a singular R0.
3. When C1p' C0p is nonsingular, Q* is unique, so C1a does not depend on which square root of R1 was factored. It is the factor of R1
   closest to the reference factor.
4. For a **singular reference** (r0 < N), components of Z1 outside the span of Z0 use the innovations the reference does not use. Those
   are drawn anyway, so the coupling stays valid.
5. **Identity rule:** if R1 equals R0 entry for entry, F = C0 exactly. This avoids a rounding-level difference, so the dummy-player
   property is exact.

The coupling is a *design choice*. Population values v(S) do not depend on it, because each coalition's paths are a valid sample of
its own model. Per-path contributions and their sampling variance do depend on it. This is why it is fixed, versioned
(`COUPLING = 'procrustes-aligned-pivoted-cholesky-1'`) and fingerprinted in every artifact.

### Mapping to engine inputs

This is identical to Tranche IV `PathMapper`:
- stochastic engine drivers take the coalition's values;
- every other driver takes the bound baseline's values.

## 4. Evaluation of a coalition

**Financing-only coalitions and the empty coalition** use `evaluate(run, ledger, baseline, contract_S, settings)`, the approved
Tranche IV route on the approved run.

**Coalitions with an operating player** use `evaluate.execute`, the same deterministic core:
- the manifest is the coalition contract's evaluation manifest on the approved run and bound baseline;
- the inputs are the counterfactual mapped inputs.

The core performs, on **every path**:
- the deterministic reconciliation;
- engine reconciliation;
- input echo;
- **full same-path parity with the canonical entry point**: `parity_audit` must be `'all'` (refused otherwise; coverage is never
  reduced to fit a budget).

A coalition is **infeasible** if any of the following happens:
- the generation fails;
- the contract build fails;
- the engine refuses a path (domain);
- parity, reconciliation or echo fails;
- the results are not complete.

Each infeasible coalition is reported with its specific reason. When any coalition is infeasible:
- there is **no Shapley decomposition** (status `partial (no exact Shapley)`);
- the total change is reported when both the empty and the full coalitions are feasible;
- nothing is repaired, clipped, dropped or published as exact.

Counterfactual evaluations are **never** published as EvaluationRecords, never saved in packages and never made executable. They exist
only inside the attribution, and each one is released after its per-path vectors are extracted.

## 5. Shapley values, uncertainty and reconciliation

**Weights.** For each metric, the per-path value m_i(S) over all 2^K coalitions gives the exact Shapley weights
w(|S|) = |S|! (K − |S| − 1)! / K! (exact fractions):

phi_{k,i} = Σ_{S ∌ k} w(|S|) [m_i(S ∪ k) − m_i(S)],  and  phi_k = mean_i phi_{k,i}.

**Reported for each metric:**

| Item | Definition |
|---|---|
| Reference and target | mean m(∅), mean m(all) |
| Shapley contributions | phi_k |
| One-at-a-time effects | mean m({k}) − mean m(∅) |
| Interaction differences | phi_k − one-at-a-time_k |
| Efficiency (per path) | \|Σ_k phi_{k,i} − (m_i(all) − m_i(∅))\| ≤ 1e-9 relative on every path, else refused |
| Efficiency (aggregate) | reference + Σ phi_k = target (residual reported) |

**Sampling uncertainty.**
- Paths are independent, so phi_{k,i} is i.i.d. over i. Each contribution and the total change are reported with:
  - the standard error sd_i(phi_{k,i}) / √N;
  - a normal interval at the record's confidence;
  - a flag when the interval contains 0 ("not distinguishable from zero at this path count").
- This covers Monte Carlo sampling only, not model or assumption uncertainty.
- For the horizon default indicator, per-path contributions take few distinct values. The intervals are normal approximations and are
  labelled so.

**Common-random-number behaviour is demonstrated, not assumed.**
- `crn_variance_study` re-evaluates a coalition on **independent** innovations (a different seed).
- It compares the paired standard error of a difference with the independent-sample standard error, for each metric.
- The ratio is reported as an empirical observation. Variance reduction is not guaranteed; for example, it can fail for metrics whose
  path values are weakly correlated across coalitions.

## 6. Budget and resources

- K ≤ 7 (128 coalitions).
- 2^K × N path evaluations ≤ max_path_evaluations, with a hard ceiling of **128,000** (a caller may lower it, not raise it).
- **Checked before any computation.** Infeasible specifications are refused before generation (alternative calibration problems, an
  invalid R1, phi outside [0, 1), conflicting groups, K, the budget).
- **Memory:** one coalition's arrays and record at a time, plus 2^K × N × 4 floats of per-path metrics.
- Each path evaluation includes full parity, so it is about two engine runs.

## 7. Governance, binding and status

### Separately governed, opt-in route

- The route lives in `credit_engine/aasc/contractual/comprehensive.py`. It is not imported by `credit_engine.aasc` or by any
  production module.
- It requires `acknowledge_sensitivity_counterfactual=True`.
- Alternatives are given in a **counterfactual specification**, `AASC-COUNTERFACTUAL-SPEC-1`:
  - labelled SENSITIVITY COUNTERFACTUAL;
  - with an author and a rationale;
  - validated and fingerprinted.
- It is never written to the anchor ledger, the dependence ledger, a run or a package. It never creates approval events and never
  becomes an executable calibration.

### Reference authority

The supplied reference evaluation must be:
- **issued** (live) by `evaluate()` in this process;
- **CURRENT** for the run, ledger, baseline, contract and settings, so the live-run authority checks (`require_current`) apply
  unchanged.

### Artifact binding

The artifact (`AASC-ATTRIBUTION-2`) binds:
- the reference evaluation id;
- the run id, path digest, seed, path count and RNG implementation (the random innovations);
- the approval identities;
- the dependence specification fingerprint and persistence;
- the reference factor fingerprint and every alternative factor fingerprint, with the alignment diagnostics;
- the counterfactual specification fingerprint and every alternative calibration fingerprint;
- the base contract and each coalition's contract version fingerprint;
- the settings;
- the methodology versions (attribution, coupling, generator RNG implementation, engine model).

### Status

`attribution_status` is **CURRENT** only while all of the following hold:
- the reference evaluation is current for the live context;
- the counterfactual specification and financing groups are unchanged;
- the methodology versions are unchanged.

Otherwise it is **HISTORICAL**, with every reason. Artifacts are session-only, with a JSON download; they are not added to packages,
whose limits are not expanded.

## 8. Validation plan (tests written before the implementation)

| # | Property | Independent reference |
|---|---|---|
| V1 | Exact Shapley core | hand tables for K = 1, 2, 3 (closed-form values) |
| V2 | Efficiency, symmetry, dummy, additivity | synthetic value functions; per-path efficiency |
| V3 | Generator equivalence and bit-for-bit reference | path digest equals the run's; the empty coalition id equals the reference id; tampering refused |
| V4 | Financing-only parity | financing-only comprehensive attribution equals Tranche IV `attribute_structures` (contributions, levels, one-at-a-time) |
| V5 | Procrustes factor | reconstruction; optimality against random orthogonal rotations; the Bures distance from an independent numpy eigen computation; invariance to the root of R1 |
| V6 | Singular reference, singular alternative and rank change | reconstruction; extra innovations used; generation valid |
| V7 | Near-reference continuity | factor distance and matrix contribution → 0 as epsilon → 0 |
| V8 | Dummy players (identical marginal, matrix, phi) | contribution exactly 0 on every path |
| V9 | Marginal and persistence counterfactuals | hand recomputation of one path's latent and values from the innovations |
| V10 | Infeasible coalitions | engine-domain refusal and generation failure; no Shapley; reasons listed; total when available |
| V11 | Budget and limits | K > 7, budget > 128,000 or 2^K N > budget refused before any evaluation; parity reduction refused |
| V12 | Specification validation | an invalid matrix, phi outside [0, 1), ineligible or layout-changing marginals, fixed drivers, approval never fabricated |
| V13 | Sampling uncertainty | SE and interval against a hand computation from the per-path contributions |
| V14 | CRN study | paired and independent SE formulas checked; empirical ratios reported |
| V15 | Authority and state transitions | non-issued or historical reference refused; CURRENT → HISTORICAL on settings, approval withdrawal, specification or group change |
| V16 | NPV availability | unavailable unless every path of every coalition is resolved and representable |
| V17 | Dashboard (AppTest) | opt-in gate, waterfalls, uncertainty, coalition table, status |
| V18 | V-A polish | after the edits change, the earlier comparison is shown HISTORICAL; the package-size display refreshes on workspace identity and content |

After implementation: full regression, exact-head CI, a real-browser check and benchmarks (time and memory at K = 3, 5, 7 within the
128,000 budget), plus the empirical CRN study.

## 9. Decisions taken within the authorization (no material conflict found)

- **Marginal alternatives** change only the calibration specification and percentile assignment, applied to the unchanged approved
  forecast values. This reads "preserve the approved reference forecast, base anchors and stochastic/fixed driver layout" strictly.
  Alternative bear or bull values would change the forecast and are therefore not offered.
- **Coupling:** Procrustes alignment to the reference pivoted-Cholesky factor, with the identity rule for an unchanged matrix. This is
  the reviewer's suggested "deterministic orthogonal alignment".
- **Route split:** financing-only coalitions use the Tranche IV route literally; operating coalitions use the shared deterministic
  core with full parity.
- **Package scope:** attribution artifacts are not saved in packages, which keeps the package limit unchanged.

## 10. Implementation and validation evidence

**Tests.** tests/test_aasc_t5b_attribution.py (28 tests, V1–V16) and tests/test_workspace_aasc_t5b.py (4 tests, V17–V18) were
written first and none passed on the pre-implementation code (the runner reported 26 results because a setUpClass error counts once
for its class) (docs/screenshots/aasc_t5b/tests_before_implementation.txt, which
also records three corrections to the pre-written tests; none loosens a check). All pass. Both V-A presentation regression tests
fail on main's dashboard and pass on the fix. Full regression: **1847 tests, OK** (19.4 min, Python 3.13); the new and changed files
compile under Python 3.10 (the CI version). The full regression ran before two final presentation-only dashboard edits (the
section 6 caption and a de-duplicated section 9 label); the dashboard suites (tests/test_workspace_aasc_t5b.py,
tests/test_workspace_aasc_t5a.py) were re-run after them, and CI runs the full suite on the exact final head.

Highlights verified by the tests:
- the empty coalition is the reference evaluation (same evaluation id), and the reference EL and horizon default frequency are
  reproduced exactly;
- financing-only coalitions give the same coalition evaluation ids and the same contributions as Tranche IV `attribute_structures`;
- identical marginal, matrix and phi players contribute exactly 0.0 with standard error 0.0;
- a singular alternative matrix, a singular reference and near-reference matrices give valid, continuous factors (reconstruction
  ≤ 1e-10; Procrustes distance equals the numpy Bures–Wasserstein distance);
- an engine-refused coalition (extreme reference-rate percentiles) makes the result partial with no Shapley values and every
  infeasible coalition listed with its reason;
- budget, K, parity reduction, missing acknowledgement, restored and historical references are refused before any coalition is
  evaluated; conflicting financing groups (two edits of the same term) are refused with the reason.

**Benchmark** (examples/aasc_t5b_benchmark.py; docs/screenshots/aasc_t5b/benchmark.txt; one case per process on a 2-core
workspace; full parity on every path of every coalition; spread edit 6% and amortization 3% as financing players):

| K | paths N | coalitions | path evaluations | attribution (s) | s / path evaluation | peak RSS (MiB) | lender EL residual | max per-path efficiency error |
|---|---|---|---|---|---|---|---|---|
| 3 | 1,000 | 8 | 8,000 | 21.5 | 0.0027 | 117 | 2.2e-16 | 4.4e-16 |
| 5 | 500 | 32 | 16,000 | 45.9 | 0.0029 | 82 | 0.0 | 1.7e-15 |
| 7 | 200 | 128 | 25,600 | 98.0 | 0.0038 | 61 | −8.9e-16 | 2.7e-15 |
| 7 | 1,000 | 128 | 128,000 (the ceiling) | 317.6 | 0.0025 | 126 | 0.0 | 5.8e-15 |

Run time is linear in path evaluations (about 2.5–4 ms each, parity included); memory stays small because one coalition's record
is held at a time.

**Empirical common-random-number study** (full coalition vs reference; ratio = paired SE / independent-seed SE; < 1 means CRN
reduced the variance of the difference in this run):

| case | horizon default frequency | borrower EL | lender EL | lender NPV |
|---|---|---|---|---|
| K 3, N 1,000 | 0.43 | 0.55 | 0.64 | 0.64 |
| K 5, N 500 | 0.40 | 0.72 | 0.81 | 0.84 |
| K 7, N 200 | 0.50 | 0.73 | 0.80 | 0.82 |
| K 7, N 1,000 | 0.53 | 0.74 | 0.81 | 0.83 |

In every case here CRN reduced the standard error of the difference, by roughly 15–60%. This is an observation for these synthetic
runs, not a guarantee; the study is available per attribution (`crn_variance_study`).

**Real-browser check** (examples/aasc_t5b_browser_check.py, Streamlit + headless Chrome; docs/screenshots/aasc_t5b/browser_log.txt
and screenshots):
- correction (a): after the term-sheet edits change, the earlier comparison is shown HISTORICAL with "term-sheet edits changed";
- correction (b): the section 7 package size equals the Provenance package size before and after a save (the same-count replacement
  case is covered by AppTest, not the browser);
- section 9: the run button is disabled before the opt-in; a 2,000-path, 3-player attribution (revenue_growth marginal, phi 0.7,
  one spread edit; 8 coalitions, 16,000 path evaluations) shows CURRENT status, coalition feasibility, waterfalls, reconciliation,
  standard errors, one-at-a-time effects and the not-causal notice; the downloaded JSON is complete with both gates true; changing phi
  makes it HISTORICAL, naming the counterfactual specification.
- Not tested: other browsers, mobile layouts, screen readers.

**Python 3.10 finding (exact-head CI on 4d03ee7).** The reported reference and target levels are the correctly rounded means
(math.fsum / N) of the coalition records' per-path values, the convention of the approved Tranche IV `attribute_structures` (which
the financing-only parity tests require). The canonical credit aggregate reduces the same per-path values with builtin sum(), whose
float rounding depends on the Python version (compensated from 3.12, naive on 3.10). On 3.10 the reference lender EL level therefore
differed from the canonical aggregate by 1 ulp (0.5846986380204289 vs …288), reproduced locally. The empty coalition is still the
reference evaluation bit-for-bit (same record, same per-path values, same evaluation id; both gates true); the test that asserted the
level equals the canonical aggregate exactly was restated as: the level equals fsum of the reference record's per-path values / N
exactly, and agrees with the canonical aggregate within 4 ulp. Default frequencies (integer counts / N) remain exact. No calculation
changed. Separately, a dashboard test that imports the dashboard module (altair) was missing the skip guard the other UI tests use in
the CI test jobs; it now has it and still runs in the CI workspace job.

**Not changed.** Canonical financial calculations, contract semantics, metric definitions, distribution families, the copula, package
formats and limits, CI configuration.

**Observation outside this tranche (not changed).** The AASC page expander "What is implemented (Tranches I-III) and what is not"
still lists attribution among later tranches; it is explicitly scoped to Tranches I-III and predates Tranches IV and V-A.
