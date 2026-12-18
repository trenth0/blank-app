# AASC Tranche III — Cross-driver dependence and temporal persistence (AASC-06, AASC-07)

Status: implemented for review on `dev/aasc-tranche-3` (authorized by the owner on 2026-12-17 after
PR #22 was cleared READY_FOR_OWNER_REVIEW at `95ac477` and merged, main `3b0937a`).
**Preview only**: a joint stochastic *operating-driver* preview. No production operating
calculation, financing term, debt or liquidity mechanic, covenant, PD, LGD, EAD, expected loss,
lender IRR, paired comparison or Shapley attribution is read for writing or changed. Synthetic data
only. Nothing here is an empirical validation, a rating or a claim of production readiness.

Code: `credit_engine/aasc/dependence.py` (mathematics), `credit_engine/aasc/joint.py` (gate,
specification, approval ledger, sampler, diagnostics, events), `workspace/aasc_state.py` (package
format 4), `workspace/ui/aasc_dependence_page.py` (dashboard). Standard library only, deterministic
for a given seed.

> The analyst owns the forecast. Marginal calibration defines uncertainty around each assumption.
> Dependence defines how those uncertainties interact across drivers and time. Every material
> assumption remains visible, approved, reproducible and independently challengeable.

## 1. The model

For an ordered set of N stochastic drivers and T consecutive forecast periods:

```
Z_1 = C e_1,     Z_t = phi Z_(t-1) + sqrt(1 - phi^2) C e_t,     C C' = R,   e_t ~ N(0, I_N) i.i.d.
U_(i,t) = Phi(Z_(i,t)),     X_(i,t) = Q_(i,t)(U_(i,t))
```

* `R` is the analyst-approved **latent** correlation matrix; `Phi` the standard normal CDF; `Q_(i,t)`
  the approved Tranche II marginal quantile function of driver i in period t.
* Every `Z_(i,t)` is exactly N(0, 1), so every `X_(i,t)` has exactly its approved marginal; the base
  forecast remains the marginal median (Z = 0 maps to the base). Nothing is standardised,
  recentred, rescaled, clipped, dropped, redrawn or truncated.
* Contemporaneous latent correlation is `R` in **every** period; across periods
  `corr(Z_(i,t), Z_(j,s)) = R_ij phi^|t - s|` (one AR(1) step is one forecast period, so periods must
  be consecutive).
* Copula: Gaussian, method `gaussian_copula` v1. Persistence: `common_ar1` v1.

## 2. Primitive driver architecture (no double counting of uncertainty)

| Role | Drivers | Treatment |
|---|---|---|
| Production primitive | revenue growth, EBITDA margin, capex %, working capital %, other operating cash costs, cash tax rate, tax D&A %, reference rate, growth-capex reduction | may be stochastic dimensions (the production engine is not changed) |
| Extension primitive | customer retention, new bookings, pricing change | may be stochastic dimensions; flagged "not mapped into any production calculation" |
| Derived output | revenue, EBITDA | **refused**: mechanically determined by primitives; randomise the primitives |
| Deterministic (approved) | any driver approved as `deterministic` in every selected period | **fixed**: no stochastic dimension, no matrix row, no correlation |
| Alternative representation | revenue growth vs. {retention, new bookings, pricing} | **refused together**: the build-up is an alternative representation of the same revenue |

Compatibility rules (`dependence.selection_problems`): unknown or duplicate drivers, derived outputs,
alternative representations of the same economic driver and more than 12 drivers are refused with
the reason. A statistical correlation cannot restore a mechanical identity (revenue = f(retention,
bookings, price)): choose one representation. A driver that is deterministic in some selected
periods and stochastic in others keeps its latent dimension; in its deterministic periods the value
is the approved fixed value (the latent shock is not used there).

## 3. Marginal eligibility gate

`joint.gate` calls `AnchorLedger.eligibility` (the `require_eligible` test) for **every** selected
driver-period, and requires a current approved calibration, exact forecast and calibration identity
(the calibration fingerprint binds the forecast points, percentiles and full method specification),
economically coherent support, numerically supported quantiles, a finite mean, a finite
non-negative variance and no unresolved legacy approval (Tranche I records upgraded from format 2
remain evidence, never eligible). Any failure blocks the specification, the approval and the run,
with every reason listed. **No substitute** — no deterministic value, no other distribution — is
ever used for an ineligible marginal.

## 4. Correlation matrix validation and tolerances

`dependence.matrix_report` checks, in order: unique driver identities; dimension equal to the ordered
stochastic drivers; finite numbers; **exact** unit diagonal; **exact** symmetry; entries in [-1, 1];
positive semidefiniteness; numerical factorisation. It **never repairs**: no symmetrisation, identity
substitution, diagonal jitter, shrinkage, nearest-positive-definite projection or modified
eigenvalues.

| Tolerance | Value | Justification and consequence |
|---|---|---|
| symmetry, diagonal | exact | the approved matrix is a fingerprinted artifact; with a tolerance it would be ambiguous which triangle is used. The dashboard edits one row per pair, so the matrix is symmetric with a unit diagonal by construction |
| `EIG_TOL` | 1e-10 | cyclic Jacobi eigenvalues of a correlation matrix (n <= 12, norm <= 12) are accurate to ~1e-14; 1e-10 is far above that round-off and far below any economically meaningful eigenvalue. `lambda_min < -1e-10`: **refused** (indefinite); `|lambda| <= 1e-10`: numerically zero (singular) |
| `FACTOR_TOL` | 1e-10 | pivoted Cholesky stops when the largest remaining pivot is <= 1e-10; the dropped Schur complement is bounded by that, so the produced latent covariance differs from R by at most ~1e-10 per entry |
| `RECON_TOL` | 1e-10 | `max |C C' - R|` must not exceed it, and the factor rank must equal the eigenvalue rank; otherwise **refused** as numerically ambiguous. The reconstruction error is reported with every matrix and stored in every approval |
| `NEAR_SINGULAR` | 1e-6 | warning only (condition number shown) |

**Singular matrices** (e.g. a correlation of exactly +-1, or three correlations with determinant 0)
are supported: the pivoted Cholesky factor has numerical rank < N and reproduces R only within the
reported reconstruction error (<= `RECON_TOL`), latent variances included. Eigenvalues within
+-1e-10 are *treated* as zero, so a numerically singular matrix is not claimed to be an exact
dependence, and marginals are preserved only within that reconstruction error. The report shows the
numerical rank, the null vectors and the actual reconstruction error. **Approval policy:** a singular
matrix can only be approved with an explicit acknowledgement, stored in the approval record and
re-validated on restore (required exactly when an approved matrix is singular).

**Diagnostics for invalid matrices** are actionable: the eigenvalues, the most negative eigenvalue's
direction, and every triple of drivers whose three correlations cannot hold together, with the
feasible interval for the third given the other two, e.g. "corr(g, m) = 0.9 and corr(g, r) = 0.9
require corr(m, r) in [0.6200, 1.0000]; it is -0.5".

## 5. Random numbers and probability endpoints

* Private `random.Random(seed)` (Mersenne Twister, integer seed in [0, 2^63)); the global random state
  is never used. Implementation `aasc-latent-normal-1`: one 53-bit draw per standard normal — the low
  bit is the sign, the other 52 bits give `u = (k + 1/2) / 2^53` in (0, 1/2), `z = Phi^-1(u)` signed.
  `u` is never 0, 1/2 or 1, so no probability endpoint is ever formed and the normal is exactly
  symmetric. Draws are consumed in the fixed order path, period, latent dimension (N per period
  whatever the matrix rank), which makes common random numbers well defined.
* `U = Phi(Z)` is conceptual: the code never forms `Phi(Z)` near 1. For the normal kernel the map is
  exactly affine (`X = b + s Z`); for the Student-t kernel the quantile is computed from the **tail**
  probability `Phi(-|Z|)` (erfc, no cancellation) and its sign; bounded transforms apply their exact
  inverse to the inner normal value. A tail probability that underflows (|Z| > ~38) fails the run
  explicitly.
* The Tranche II numerical envelope is a finite validation grid (13 probabilities, down to 1e-9 /
  |z| <= 5.998). Latent draws beyond it are computed by the same closed-form maps, **counted in
  every run record** (`latent_beyond_validated_grid`) and checked per draw.
* **Per-draw validity**: every realised value passes `methods.validate_draws` (finite; strictly
  inside an open bound; equal to the value for a deterministic period). Any violation **fails the
  whole run** — never clipped, dropped, redrawn, replaced or truncated.
* **Aggregation**: means, variances, Pearson correlations and percentiles are computed on max-abs
  scaled data with `math.fsum`, so extreme but eligible marginals (e.g. a variance of 1e308) cannot
  overflow; a sample variance beyond the double range is reported unavailable (None), never inf.
  Non-finite inputs are refused.

## 6. Latent versus realised dependence

Reported separately and never interchanged:

1. **Input latent** correlation `R_ij` (the approved assumption).
2. **Realised latent** correlation of the simulated Z, with the large-sample standard error
   `(1 - rho^2) / sqrt(n)`.
3. **Realised rank (Spearman)** correlation of the operating values, against the Gaussian-copula
   reference `(6 / pi) asin(rho / 2)`. Ranks are invariant under the increasing marginal maps, so the
   value Spearman equals the latent Spearman exactly (tested).
4. **Realised Pearson** correlation of the operating values: depends on the nonlinear marginals; the
   latent matrix does **not** specify it.

Analytic references used in the dashboard and tests: the quadrant probability
`P(Z1 < 0, Z2 < 0) = 1/4 + asin(rho) / (2 pi)` and exact independence products. The bivariate
normal CDF for general rho is a **numerical** reference (AASC-III-R03): `bivariate_normal_cdf`
integrates in the angle `asin(rho)` with Simpson's rule, anchored at rho = 0 for rho >= 0 and at
rho = -1 for rho < 0, so both terms are non-negative and nothing cancels; closed forms at rho = 0,
+-1. `bivariate_reference` qualifies it: the integral at 4,000 and 16,000 intervals must agree
within 1e-10 and the value must lie in the Frechet bounds
`[max(0, Phi(h) - Phi(-k)), min(Phi(h), Phi(k))]`; otherwise the reference is reported
**unavailable** with the reason, never as an invalid probability. Tested against an independent
integral in another form, at near-singular (|rho| = 0.999999) and extreme (h = k = -8) arguments.
The agreement check is a finite **absolute**-error check (1e-10): it does not guarantee relative
accuracy for very rare joint events, whose reference values may be far below that tolerance.

When a driver is deterministic in a period, its operating value is constant there: the operating
Spearman, Pearson and rank reference for that period are **not applicable** (shown as such), while
the latent correlation still describes the latent chain.

**Overflow-safe diagnostics** (AASC-III-R03): empirical quantiles interpolate as a convex
combination when the neighbours differ in sign and as `x_lo + w (x_hi - x_lo)` when they share it,
so the median of [-1.7e308, 1.7e308] is 0 (it was inf); non-finite data are refused; marginal
reconciliation rows carry a status, and an analytic or empirical quantile that is not a finite
number is labelled unavailable instead of being reported.

## 7. Temporal persistence

* Common-coefficient stationary vector AR(1) with `phi` in **[0, 1)**, chosen explicitly with a source
  and rationale. There is **no default**: an unset phi blocks approval and simulation. `phi = 0` is
  the explicit independent-period treatment. Negative phi (oscillation) and phi = 1 (a permanent
  latent deviation) are refused as unauthorised methodologies.
* The recursion keeps N(0, 1) latent marginals and the contemporaneous matrix R in every period, with
  lag-k autocorrelation `phi^k`.
* **Driver-specific persistence** is not executable. `dependence.driver_specific_persistence_check`
  (diagnostic only) shows why: for `A = diag(phi_i)` the innovation covariance must be
  `Q = R - A R A'`, which need not be positive semidefinite (e.g. `R_12 = 0.9`, `phi = (0.9, 0)` gives
  det Q = 0.19 - 0.81 < 0). Independent univariate AR(1) updates with correlated innovations do not
  preserve R in general. Candidate extension, with Q validated and refused when infeasible.
* **Temporal uncertainty** (AASC-III-R03): the lag-1 latent autocorrelation is reported per
  transition t -> t+1, each estimated over n independent paths with the large-sample standard error
  `(1 - phi^2) / sqrt(n)`. The pooled estimate over all transitions uses pairs that are dependent
  within a path, so its standard error is a delete-one-group jackknife over 20 groups of whole paths
  (path k in group k mod 20; not computed below 40 paths); no independence of pooled pairs is
  assumed. Breach-persistence frequencies are pooled over transitions within paths and carry no
  standard error. Drivers with an analyst-defined direction, a deterministic period or a missing bear
  value are reported as not applicable there.
* Distinctions: persistence acts on **latent deviations** from the forecast; the **period-specific
  marginals** stay as approved; **mechanically compounded** outcomes (revenue levels, cash) are not
  computed here (a Tranche IV question); **stress regimes**, regime-transition probabilities and
  permanent impairments are not implemented.

## 8. Tail dependence: Gaussian versus Student-t copula (evaluation only)

* The Gaussian copula has **zero asymptotic tail dependence**: for |rho| < 1,
  `P(U2 < q | U1 < q) -> 0` as q -> 0. Whether that understates actual joint extremes of these
  operating drivers is an **empirical question**; synthetic runs cannot establish it.
* A Student-t copula draws `Z = C e / sqrt(W / nu_c)` with one **shared scale variable**
  `W ~ chi^2(nu_c)`; its upper and lower tail dependence is
  `lambda = 2 t_(nu_c + 1)(-sqrt((nu_c + 1)(1 - rho) / (1 + rho)))` > 0.
* **Copula degrees of freedom `nu_c` are not marginal degrees of freedom.** A Tranche II Student-t
  *marginal* (nu per driver) changes the shape of one driver's distribution; it creates no joint tail
  dependence. A Student-t *copula* changes the joint behaviour and leaves every marginal as approved
  (the latent t values are mapped through the t CDF with nu_c, then through Q). They must not be
  equated.
* Temporal implications: whether W is drawn once per path (a persistent "crisis regime" for the whole
  horizon), once per period, or follows its own process materially changes multi-year joint tails;
  each needs its own justification.
* Additional assumptions and validation: an explicit, sourced nu_c; t-copula quadrant and tail
  references; per-draw validity; rank-correlation mapping (`rho_S` differs from the Gaussian case);
  estimation evidence is thin in private credit. **Candidate extension; not executable** in this
  tranche (nor bounded heavy-tail marginal families, boundary masses or regime switching).

## 9. Joint events

An event is a set of explicit inequalities, each with its numerical side and economic direction:
`below` means `X <= x` (inclusive), `above` means `X > x` (strict) — the Tranche II convention. A
threshold is a number or an original scenario value (bear / base / bull of that driver-period).
Kinds: `all` (simultaneous, also explicit regions), `any` (e.g. any-year breach), `at_least k`
(several adverse drivers), `consecutive k` (one driver, consecutive periods: multi-year sequences).

* The probability of an exact continuous value ("exactly the bear case") is zero and is never
  reported. A coherent deterministic bear case is **not** automatically a joint P10 event.
* Deterministic drivers: for `below` at a threshold equal to the fixed value the event holds by
  **equality only, not strict deterioration** (flagged); for `above` at equality the strict condition
  does **not** hold (flagged as such). A scenario threshold that does not exist (a base-only or
  incomplete forecast has no bear / bull value) is **refused** with the reason, never resolved to
  nothing.
* Presets (`joint.preset_events`) are valid for the run or unavailable with the reason: they use only
  drivers with a defined adverse direction (analyst-defined directions are never assumed), stochastic
  periods and present bear values; consecutive-period presets need at least two periods.
* Each result reports the count, the number of paths, the frequency, the binomial standard error and
  the Wilson 95% interval. **A zero count is not proof of impossibility**: the 95% upper bound is
  shown.
* References: exact **independence** (product of the approved marginal tail probabilities for `all`,
  `1 - prod(1 - p)` for `any`), the **Gaussian-copula** bivariate value for two conditions on
  continuous marginals under the run's own matrix and persistence, and simulated comparisons under
  explicitly defined independence or an illustrative alternative specification.
* **Matched comparisons and common random numbers** (AASC-III-R05): a paired difference is reported
  only when the compared run matches the first on seed, path count and generator version; ordered
  drivers, fixed drivers and periods; complete marginal calibration identities; and the RESOLVED
  event thresholds - only the dependence specification may differ. Then path k uses the same
  innovations e and the difference has a standard error from the discordant paths
  (`sqrt(b + c - (c - b)^2 / n) / n`). Otherwise the row states why it is not matched and claims
  neither pairing nor comparability of the event. Rows are keyed by run identifier. Common random
  numbers do **not** make the transformed paths identical when the dependence specifications differ.
  No importance sampling or weighting.

## 10. Joint simulation preview and reproducibility

Every run (`joint.simulate`, format `AASC-JOINT-RUN-3`) records: deal, forecast version and
fingerprint, every marginal identity (calibration event sequence number and content fingerprint),
the dependence specification (in full) and its fingerprint, the ACTUAL source specification and its
fingerprint (independence runs), the approval event sequence number and record fingerprint
(approved runs), the anchor-ledger and dependence-ledger event counts at simulation (high-water
marks, AASC-III-R07), a **cell manifest** for every driver-period - forecast values and percentiles
used and the canonical distribution parameters, including the FIXED values of deterministic
drivers and periods, which are not in the latent / value arrays (AASC-III-R06) -
driver order, fixed drivers, periods, copula method and version,
matrix, factor rank and reconstruction error, persistence method and parameters, RNG name and
implementation version, Python version, seed, number of paths, validation results (gate, per-draw,
draws beyond the validated grid), a SHA-256 digest of the latent and value arrays (little-endian
doubles), the explicit preview-only designation and a run identifier (fingerprint of all of it).
Latent shocks and transformed values are both kept, indexed by path, period and driver
(`path_table` inspects one path).

**Run authority at the engine boundary** (AASC-III-R02): `simulate` checks the specification's deal
against the anchors' deal, its complete marginal identities (event sequence numbers included)
against the current gate, and that a supplied dependence ledger belongs to these anchors. Kinds:
`approved` (only the current approved specification, exactly; the run names the approval event),
`illustrative` (a valid unapproved specification, labelled, naming no approval), `independence`
(derived INSIDE the engine from the given specification: identity matrix, phi = 0, same marginals;
the source fingerprint is recorded, so a correlated matrix can never run under that label).

**Immutability and integrity** (AASC-III-R05 / R06): a `JointRun` stores its record and
specification as canonical JSON and returns copies. The constructor takes its OWN copies of the
latent and value arrays and of every driver-period cell (distribution objects included) and refuses
arrays or cells that do not match the record. Cells are returned as deep copies (changing a
returned distribution - e.g. the fixed cash tax rate - or a value changes nothing in the run);
arrays as read-only views; the dimensions `n`, `N`, `T` are derived read-only properties; no
attribute can be added. Every fixed value is validated like a draw (finite, inside its support)
before the run is made. `integrity_problems` recomputes the path digest, the array sizes, the run
identifier, the specification fingerprint and the cell manifest of the held distributions. This is
ordinary API integrity, not cryptographic protection: a hash is not proof of authenticity, and a
caller who edits private attributes is detected by the integrity check, not prevented. `run_status` classifies a run as **current** (intact, approved, of the current approved
dependence event over the current marginals: executable), **historical** (its approval or
marginals have since changed, been withdrawn or replaced: kept, labelled, never executable),
**comparison** (illustrative or independence: never executable) or **invalid**. `require_current`
is the only hand-off check for any downstream use (e.g. a future adapter): it requires an intact run,
then validates the COMPLETE manifest against the governing ledger (`validate_run_record`, including
the cell manifest rebuilt from the ledger's calibration events and forecast) and only then a
current approved status. It does not bind the rest of the financial baseline (section 17). The dashboard shows the
status conspicuously above every result.

**Reproduction of recorded runs**: `verify_run(anchors, record, ledger)` refuses an anchor ledger
other than the one the dependence ledger is bound to (validation and reproduction must use the same
history), validates the manifest, rebuilds each marginal from
its OWN recorded calibration event and the forecast values at the run's forecast version, and
regenerates the paths to compare the digest. This works for historical runs too (it does not require
current approval) and never makes them current. A run cannot be reproduced if its calibration
events or forecast version are not in the restored history (refused on restore).

## 11. Approval and provenance

Specification format `AASC-DEPENDENCE-SPEC-2`: deal, ordered stochastic drivers, fixed drivers,
periods, copula, matrix, per-pair relationships (source, rationale, confidence designation),
independence rationale, persistence (method, version, phi, source, rationale) and a COMPLETE list of
marginal identities - one per driver-period, in canonical order (stochastic drivers, then fixed
drivers; periods ascending), each with the governing calibration **event sequence number**, its
content fingerprint, method and deterministic flag. Its fingerprint identifies it exactly. Matrix
entries are validated as given (booleans, text, non-finite values refused) before any conversion.
The pre-review development formats of PR #23 (`...-SPEC-1`, `...-LEDGER-1`, `...-LEDGER-2`,
`...-RUN-1`, `...-RUN-2`; none merged) are refused explicitly; nothing is migrated. **Format revision
(AASC-III-R06 / R07):** the dependence ledger is now `AASC-DEPENDENCE-LEDGER-3` (each event records
the anchor-ledger event count) and run records `AASC-JOINT-RUN-3` (event counts, cell manifest,
actual independence source); the specification stays `AASC-DEPENDENCE-SPEC-2`; the workspace package
stays format 4 (unreleased).

* Sources: analyst judgment, historical borrower residuals, comparable-company residuals, industry
  evidence, macro-financial relationship, analyst override. Confidence (low / medium / high) is an
  **analyst designation, not a statistical confidence level**. Every non-zero pair needs source,
  rationale and confidence; pairs set to exactly zero need the independence rationale (independence
  is an assumption too); persistence needs a source and rationale.
* `DependenceLedger` (format `AASC-DEPENDENCE-LEDGER-3`) is append-only: proposed, approved, withdrawn
  (a withdrawal names and repeats the event it withdraws).
  Approval records the **displayed** specification only: the caller passes the fingerprint of what
  is displayed; a different specification (unsaved edits), one whose marginals are no longer the
  current governing records (a stale displayed configuration), an invalid matrix, missing
  provenance, an unset phi or an unacknowledged singular matrix are refused. Approvals are never
  automatic (also not for a proposed historical estimate).
* **Identity policy (carry-forward)** (AASC-III-R02): an approval applies while every marginal it
  names is governed by the identical calibration **event** (same sequence number and content
  fingerprint) and is still eligible, and the complete identity list equals the current gate's. The
  content fingerprint alone is not enough: re-approving identical content later (A -> removed -> A,
  A -> B -> A, same forecast version, same analyst and rationale) creates a new event with a new
  sequence number, so the old dependence approval stays **stale** and never resurrects, also after
  restore. A forecast edit to other drivers or periods creates no calibration event for the named
  marginals, so the approval carries forward (verified by identity equality; the run records the
  exact forecast version used). An edit, recalibration, removal, replacement or eligibility loss of a
  named marginal makes it **stale**; a stale approval cannot run. History is never rewritten;
  historical approvals are kept separately from current status.
* Workspace package **format 4** adds the dependence history and the joint run records (no paths).
  Restore is validated and atomic (AASC-III-R01). Hashes are recomputed, but a self-consistent hash
  is not authentication, so every dependence event is also validated structurally and relationally:
  exact keys and types; analyst; rationale for approvals; the deal; a known forecast version with
  its exact fingerprint, never earlier than the previous event; a complete identity list; the
  **anchor-event high-water mark** (AASC-III-R07): the number of calibration events that existed
  when the dependence event was recorded, non-decreasing, within the anchor history and consistent
  with the forecast version (every event in the prefix at a version <= the event's version, the next
  one at a version >= it); every identity reconstructed EXACTLY from that prefix
  (`identity_problems` via `AnchorLedger.governing_in_prefix`: the event governing that
  driver-period at that version among the first n calibration events must be the named event,
  approved, with the same fingerprint and method, and eligible at that version); the matrix summary
  recomputed; singular acknowledgement exactly when an approved matrix is singular; withdrawals
  consistent. Recording the high-water marks removes the cross-ledger chronology ambiguity of the
  previous revision for every record in these formats: a replacement recorded at the same forecast
  version before the approval is inside its prefix and is detected. The recorded counts are claims
  validated for consistency; like the hashes they are not proof of authenticity. Run manifests
  (`validate_run_record`) must reproduce
  every redundant field from their one specification (driver order, fixed drivers, periods, copula,
  matrix, persistence, marginal identities, factor rank and reconstruction error), name this deal,
  a known forecast version and fingerprint, this generator and version, allowed kind / seed / path
  count / cell limits, consistent validation texts and a 64-hex digest, and obey their kind (an
  approved run names the exact APPROVED dependence event carrying its specification; an
  independence run carries its ACTUAL source specification, whose fingerprint matches and whose
  derived independence form is the run's specification; an illustrative run names no approval).
  **Historical authority** (AASC-III-R07): the run's dependence-event count must be consistent with
  its forecast version (the last event in the prefix at a version <= the run's, the next one at a
  version >= it), so a withdrawal or replacement recorded at an EARLIER forecast version cannot be
  skipped; for an approved run the governing dependence event within that prefix must be exactly the
  named approval (not a later withdrawal or replacement), and its anchor count may not precede the
  approval's. Every marginal identity is reconstructed from the run's anchor prefix at its forecast
  version, and the cell manifest is rebuilt from those calibration events and forecast values and
  must match exactly (fixed values included). Legitimate historical runs (recorded before a later
  withdrawal) stay valid and reproducible as HISTORICAL; unrelated forecast edits still carry the
  approval forward. Format 3 and format 2 packages are upgraded explicitly with a visible note and an
  empty dependence history; nothing is inferred (fixture produced by predecessor main `3b0937a`).

## 12. Correlation evidence

The analyst-entered workflow is complete. Interfaces for future evidence are the source categories
above. `dependence.residual_correlations` is a **read-only** calculator (engine only, not in the
dashboard): it requires residuals declared as `forecast_error` or `innovation` (statement **levels**
are refused), explicit alignment by unique observation key, a complete-case (listwise) missing-data
policy so the estimate is a valid correlation matrix, at least 12 complete observations, and reports
approximate Fisher-z 95% intervals with their assumptions (independent bivariate-normal
observations; serial correlation invalidates them). Its output is a **proposal**, never approved
automatically. Robust historical estimation (shrinkage choices, serial dependence, regime changes)
is a future extension. No correlation is ever inferred from the three deterministic scenarios.

## 13. Dashboard (Joint dependence preview tab)

1. Select consecutive periods and drivers (only drivers eligible in every selected period are
   offered); excluded and ineligible drivers are listed with roles and reasons.
2. Edit the latent correlations as one row per pair (value, source, confidence, rationale) and the
   independence rationale; a heatmap, eigenvalues, rank, reconstruction error, warnings and
   incompatible relationships are shown.
3. Set phi (blank = not set), its source and rationale.
4. Review: displayed specification fingerprint, **UNSAVED** banner when it differs from the recorded
   one, the marginal identities bound, everything still needed before approval.
5. Record as proposed or approve the displayed specification (singular acknowledgement when
   needed); status (APPROVED / PROPOSED / STALE with reasons) and the full history.
6. Generate a run (approved or illustrative) with an explicit seed and path count, optionally with
   the independence comparison on common random numbers.
7. Results: a conspicuous **CURRENT / HISTORICAL / COMPARISON** status above every result (a run
   made under an earlier approval or earlier marginals stays visible as HISTORICAL, never
   executable); layout notes (fixed drivers, deterministic periods of mixed drivers,
   analyst-defined directions); run record; marginal quantile reconciliation and bear-breach
   frequencies with statuses; latent and realised dependence (operating diagnostics marked not
   applicable in deterministic periods) with a driver-pair scatter plot and original scenario lines;
   simulated percentile trajectories with bear / base / bull overlays; joint events (valid presets,
   unavailable presets with the reason, or a custom table) with sampling uncertainty, references and
   matched / unmatched comparison rows keyed by run identifier; per-transition and pooled persistence
   diagnostics; path inspection; limitations.

## 14. Validation

`tests/test_aasc_t3_dependence.py` (20), `tests/test_aasc_t3_joint.py` (27),
`tests/test_workspace_aasc_t3.py` (9); review corrections `tests/test_aasc_t3_review_r1.py` (28) and
`tests/test_workspace_aasc_t3_review_r1.py` (6), and re-review corrections
`tests/test_aasc_t3_review_r2.py` (17; 15 of the first 16 failed on head c1b8e07): mutation of a
fixed and a stochastic distribution through `run.cells`, read-only dimensions, constructor array
aliasing and digest refusal, fixed values in the manifest checked against the ledger, private
tampering detected at hand-off, hand-off with another ledger, `verify_run` with another anchor
ledger, fixed-value validation; withdrawal and replacement at an earlier version against a
forged later run, the same-version prefix policy, unrelated carry-forward with restore and
reproduction, the anchor high-water mark on dependence events, a same-version anchor replacement
inside the prefix, independence source binding, development-format refusal. Review corrections
R01-R05 were tested in the files above, written before the corrections (26 of the 28 and all 6
failed on head 21b0743): rehashed but inconsistent dependence events (missing / empty / swapped
identities, wrong forecast binding, tampered matrix summary, wrong singular acknowledgement, unknown
keys, missing analyst or rationale, inconsistent withdrawals, a marginal superseded before the
approval version); rehashed inconsistent run manifests (15 mutations) and kind semantics; A -> removed
-> A and A -> B -> A at the same version, also after restore, with unrelated edits still carrying
forward; run authority (deal, ledger, approval event, independence derivation, no coercion);
extreme finite empirical quantiles; qualified bivariate references at near-singular and extreme
arguments against an independent integral; temporal uncertainty (per-transition SE and the
path-group jackknife recomputed in the test); base-only deterministic drivers, missing thresholds,
equality conventions, mixed periods, analyst-defined directions and single-period presets; run
immutability and digest checks; current versus historical runs and their reproduction; matched and
unmatched comparisons (driver order, thresholds); stale results, layouts and presets on the page. References are written in the tests: closed-form eigenvalues of
equicorrelation matrices, the quadrant formula, an independent bivariate-normal integral, direct
`ppf(Phi(z))` composition, products under independence, `phi^k` autocorrelation, the analytic
feasible interval of a third correlation, recounting events from stored paths. Monte Carlo
tolerances are 4.5 standard errors of the statistic for the sample size (seeds fixed, so every check
is deterministic). Coverage: identity independence; positive, negative and perfect (+-1) correlation;
invalid, indefinite, singular and near-singular matrices; driver order consistency; deterministic
driver exclusion; missing, proposed, stale and ineligible marginals; marginal identity preservation;
transformation correctness; marginal quantile, latent correlation and rank correlation
reconciliation; quadrant references within and across periods; independent periods; stationary
AR(1) means, variances and autocorrelations; contemporaneous correlation in every period; incompatible
persistence; joint events of every kind; sampling uncertainty and zero counts; reproducibility and
seed sensitivity; per-draw failures (bound, NaN, outside support); extreme bit patterns and deep
tails; aggregation overflow with an eligible 1e154-scale marginal; approval, staleness, carry-forward
and withdrawal; export, restore, tampering and upgrades; production isolation (production entry
points load no `credit_engine.aasc` module; no production file imports the new modules).

## 15. Performance and memory (measured, `examples/aasc_t3_benchmark.py`)

4 stochastic drivers (bounded log, bounded upper-log, normal, Student-t nu = 5) x 5 periods, Python
3.13, 2-core container (measured while the regression suite ran on the other core):
1,000 paths — generation 5.8 s, peak traced memory 0.8 MB, diagnostics 0.15 s; 10,000 paths —
generation 40.5 s, 5.4 MB, diagnostics 1.2 s. Normal and bounded-normal marginals cost about 7
microseconds per draw (3 drivers x 3 periods x 5,000 paths in 0.3 s); the Student-t quantile
(bisection on the regularised incomplete beta function) dominates at about 0.8 ms per draw (10,000 paths x 5 periods = 50,000 Student-t draws in about 39 s). Limits:
at most 12 drivers, 10 periods, 20,000 paths and 600,000 driver-period cells per run; paths are
kept in memory for the session (at most 4 runs) and are regenerable from their records.

## 16. Known unresolved methodology questions

1. Tail dependence: whether and how to introduce a Student-t copula (nu_c source, W timing).
2. Driver-specific persistence: per-driver phi with Q = R - A R A' validation.
3. Evidence for correlations: residual definitions per driver, minimum samples, serial dependence,
   shrinkage; whether comparable-company evidence can be pooled.
4. Mixed deterministic / stochastic periods of one driver: whether the latent shock should skip
   deterministic periods in the persistence chain (currently it continues).
5. Revenue build-up versus revenue growth: the mapping from extension drivers to production revenue
   (needed before extension drivers can feed production paths).
6. Median versus mean anchoring when joint paths feed cash-flow projections (from Tranche II).
7. Student-t quantile performance for large path counts.

## 17. Proposed Tranche IV integration scope (not authorized)

Feed approved joint operating-driver paths into the production stochastic path set and credit engine
as a separate, explicitly approved input: a versioned path-set adapter from AASC runs to the
production path format (reference rate and production primitives only; extension drivers only after
a validated revenue build-up), mechanical compounding of levels in the production engine (never
in the preview), reproducibility binding between AASC run records and production path-set
fingerprints, side-by-side comparison with the existing V0.4 paths, and labelling of every credit
output as model-implied. `require_current` binds only the run and its selected marginals: forecast
edits to UNSELECTED drivers may be financially material even when the dependence approval stays
valid, so Tranche IV must separately bind the complete financial baseline (forecast version,
financing contract and assumptions snapshot) used with any approved run. Production PD / LGD / EAD / expected loss / IRR changes would require
explicit owner authorization and independent review.
