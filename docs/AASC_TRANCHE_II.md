# AASC Tranche II — statistical calibration and extreme-tail methodology (AASC-04b, AASC-05)

Status: **Ready for Re-review** after the PR #22 independent review corrections (AASC-II-R01..R05) on branch `dev/aasc-tranche-2` (owner authorization of 2026-12-16; Tranche I merged as PR #21,
main `3023a84`). Preview only: nothing in this tranche feeds a production simulation, PD, LGD, EAD, expected loss, lender IRR,
debt mechanics, recovery waterfall, covenant monitoring, paired comparison or Shapley attribution. Synthetic data only. No
empirical validation, production readiness or third-party workbook security is claimed. Tranche III (dependence) is not started.

> The analyst owns the forecast. The statistical methodology quantifies uncertainty. Neither the forecast nor its approved
> uncertainty assumptions may be silently overwritten.

Code: `credit_engine/aasc/kernels.py` (normal and Student-t kernels, standard library only), `credit_engine/aasc/methods.py`
(registry, support review, distributions, tail measures, comparisons), `credit_engine/aasc/calibration.py` (preview and the
approval ledger, extended), `workspace/aasc_state.py` and `workspace/ui/aasc_page.py` (calibration workspace).

## 1. Calibration specification

A **specification** is the analyst's complete statistical assumption for one driver and forecast period, held separately from the
forecast:

| Field | Meaning | Kind |
|---|---|---|
| `method`, `method_version` | registry entry (below) | analyst choice |
| `kernel`, `nu` | normal, or Student-t with nu degrees of freedom | nu is an ADDITIONAL ASSUMPTION (explicit, with a source) |
| `support` | `unbounded`, or `lower` / `upper` / `interval` bounds, marked `theoretical` or `practical` | practical bounds are assumptions (explicit, with a source) |
| `interpretation` | `median` (only supported interpretation of the base case) | fixed |
| `parameter_sources` | text source for every additional assumption | provenance |
| `stress` | unweighted stress scenarios (label, value) | no probability assigned |

The percentiles (bear p_lo, base 0.5, bull p_hi) are the approved **probability anchors**. The two scales are **derived** from the anchors
and never stored or entered as assumptions. Nothing is inferred from three anchors beyond what they determine: no tail parameter,
no bound and no extreme percentile has a default.

## 2. Methodology registry (minimal set)

Every method maps the analyst's anchors to a full quantile function Q(u), 0 < u < 1. Base b is the **median** in all of them.
Write z_K(u) for the quantile of the standard kernel K (normal or Student-t), and (p_lo, v_lo), (p_hi, v_hi) for the lower and
upper anchors (the adverse scenario is the lower anchor for drivers where lower is adverse, the upper anchor where higher is adverse).

### 2.1 `piecewise_normal_quantile` v1 (Tranche I, unchanged)

- **Definition**: Q(u) = b + s_d z(u) for u < ½, b + s_u z(u) for u ≥ ½, z = Φ⁻¹; s_d = (v_lo − b)/z(p_lo), s_u = (v_hi − b)/z(p_hi).
- **Parameterization**: b, s_d, s_u, all derived from the anchors. **Support**: ℝ.
- **CDF**: Φ((x − b)/s_d) for x < b, Φ((x − b)/s_u) for x ≥ b (erfc form, so far tails keep precision). **Inverse**: Q above.
- **PDF**: φ((x − b)/s)/s on each side; **discontinuous at b** when s_d ≠ s_u (density ratio above/below = s_d/s_u).
- **Moments**: mean b + (s_u − s_d)/√(2π); variance (s_d² + s_u²)/2 − (s_u − s_d)²/(2π). **Median** b. **Mode** b.
- **Tails**: Gaussian (thin) on each side. **Calibration requirements**: three valid ordered anchors.
- **Economic interpretation**: each side's dispersion is set only by that side's anchor; the mean is below the base when the downside is wider.
- **Refused**: derived drivers; degenerate (equal) or mis-ordered anchors; drivers whose theoretical support is an interval or a non-negative amount.

### 2.2 `piecewise_student_t_quantile` v1

- **Definition**: as 2.1 with z replaced by the Student-t quantile t_ν⁻¹(u); ν ∈ [1, 1000] is an approved assumption with a stated source.
- **Anchors are reproduced exactly for every ν**; ν changes the shape of the whole distribution between and beyond them (only the
  three anchors stay fixed; e.g. P25 and P75 move with ν), with the largest effect in the tails.
- **CDF/SF**: ½ I_{ν/(ν+t²)}(ν/2, ½) (regularized incomplete beta, modified Lentz continued fraction, relative tolerance 1e-15).
  **Inverse**: bracketed Newton/bisection on the survival function (step ≤ 1e-14 relative).
- **PDF**: Γ((ν+1)/2)/(√(νπ)Γ(ν/2)) (1 + t²/ν)^−(ν+1)/2 / s on each side; discontinuous at b like 2.1.
- **Moments**: with m₁ = E[T 1{T>0}] = √ν Γ((ν−1)/2)/(2√π Γ(ν/2)) (ν > 1) and E[T²] = ν/(ν−2) (ν > 2):
  mean b + (s_u − s_d) m₁, variance (s_d² + s_u²)/2 · ν/(ν−2) − ((s_u − s_d) m₁)². For ν ≤ 1 the mean and for ν ≤ 2 the variance are
  **UNDEFINED** and reported as such (never a number). Median and mode b.
- **Tails**: polynomial, P(beyond x) ∝ |x|^−ν. **Numerical limitations**: ν restricted to [1, 1000]; above ~1000 the kernel equals the
  normal at displayed precision. **Refused**: as 2.1; ν missing, non-numeric or out of range; no source for ν.

### 2.3 `bounded_piecewise_normal_quantile` v1

- **Definition**: an explicit strictly increasing map g of the open support to ℝ: lower bound only g(x) = ln(x − L); upper bound only
  g(x) = −ln(U − x); both g(x) = ln((x − L)/(U − x)). The piecewise-normal construction is applied to the transformed anchors g(v) and
  Q_X(u) = g⁻¹(Q_Y(u)).
- **Anchors and the median are preserved exactly** (quantiles are equivariant under increasing maps); no probability lies outside the
  support and **nothing is clipped**.
- **CDF**: F_Y(g(x)) inside the support, 0 / 1 outside. **PDF**: f_Y(g(x)) g′(x) (discontinuous at the median when the transformed scales differ).
- **Moments and tail expectations (AASC-II-R02).** One-sided transforms are exact: with W = Y − b_y = sZ on each half,
  E[e^{kW} 1{z1 < Z ≤ z2}] = e^{k²s²/2} P(z1 − ks < Z ≤ z2 − ks), evaluated with erfc so far tails keep precision; the variance
  uses an expm1 form that avoids cancellation for small scales; conditional tail means use the ratio of erfc terms in logarithms
  (with the asymptotic expansion beyond erfc's range), so E[X | X > x] is right even when P(X > x) is 1e-39. The two-sided (logit)
  transform uses tail-conditioned quadrature: E[h(X) | Z beyond z0] with Z = z0 ± t and weight exp(−|z0|t − t²/2) normalised on
  [0, t_max], t_max = −|z0| + √(z0² + 83). There is no fixed truncation of z. **Error disclosure (AASC-II-R07)** — three separate
  quantities, never summed into one "bound": (i) the **quadrature error ESTIMATE**, the Richardson difference |S(n) − S(n/2)| / 15
  (an estimate of the discretisation error, *not* a rigorous bound); (ii) a **rigorous omitted-tail bound** that depends on the
  integrand: the omitted weight is at most w(t_max)/(|z0| + t_max) and the retained weight at least 2/(|z0| + √(z0² + 4)) (Birnbaum's
  Mills-ratio bound), so with ε = omitted / (retained − omitted) the conditional average moves by at most 2·sup|h|·ε, with
  sup|h| = max(|L|, |U|) for the mean and max((L − m)², (U − m)²) for the variance integrand (x − m)², in units of X²; (iii) the
  **propagated mean term**: the variance is taken about the computed mean m, which exceeds the variance about the exact mean by
  (m − E X)², shown as (mean estimate + mean bound)², itself partly an estimate. The one-sided closed forms are exact and claim no
  numerical error. Exponents are never capped: a term beyond double precision is reported **NUMERICALLY UNAVAILABLE** (it exists but
  cannot be represented here), which is distinct from **UNDEFINED** (it does not exist, Student-t ν ≤ 1 or ≤ 2).
- **Overflow-safe moments (AASC-II-R06).** The two-piece variance is evaluated in scaled form c²·[½(a² + b²)m₂ − ((b − a)m₁)²] with
  c = max(s_d, s_u), a = s_d/c, b = s_u/c, so no intermediate square overflows: symmetric scales of exactly 1e154 give the true
  variance 1e308 (the naive ½(s_d² + s_u²) is ∞); scales of 7.8e154 (anchors ±1e155 at 10 / 50 / 90) have a true variance beyond the
  double range and it is reported NUMERICALLY UNAVAILABLE. A mean, variance or standard deviation is reported only as a finite double;
  a negative computed variance is NUMERICALLY UNAVAILABLE, never clamped to 0; construction overflow is refused as
  `numerically_unsupported`.
- **Supported numerical envelope (AASC-II-R02).** Every calibration (all methods) must satisfy, for u ∈ {1e-9, 1e-6, 1e-3, 0.01,
  0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 0.999, 1 − 1e-6, 1 − 1e-9}: the quantile is finite, strictly inside the support and strictly
  increasing, and the tail probability recomputed from it matches min(u, 1 − u) to 1e-6 relative. Otherwise it is refused as
  `numerically_unsupported` (for example anchors 1e-300 / 1 / 1e300, percentiles 0.4999999 / 0.5000001, or values so close to a
  bound that quantiles round onto it). Nothing is capped or clipped. **This is a finite validation grid, not a proof of
  invertibility at every probability** (AASC-II-R06): between and beyond the 13 grid points the quantile and tail functions are
  trusted only through their construction, which is why any sampler must still check every realised draw (section 11).
- **Mode (AASC-II-R07)** — the Jacobian moves it away from the median, possibly far beyond any probability-range search. One-sided
  transforms use **analytic candidates**: for X = L + e^Y the lower-side log-density −(y − b)²/(2s_d²) − ln s_d − y is maximal at
  y = b − s_d² (always below the median) and the upper side is decreasing, so its supremum is the one-sided limit at the median; the
  mode is the larger of the two, compared in logarithms (½s_d² − ln s_d versus −ln s_u). For X = U − e^{−Y} the mirror image
  (y = b + s_u², left limit at the median). Example: L = 0, b = 0, s_d = 10, s_u = 0.1 has mode e^{−100} = 3.72e-44, while the old
  search started at the 1e-7 quantile 2.6e-23. The logit transform: every stationary point solves tanh(y/2) = (y − b)/s² and lies in
  [b − s², b + s²]; roots are bracketed on each side (with a dense grid where tanh bends) and refined by bisection, then compared with
  the one-sided limits at the median. A mode that underflows or rounds onto a bound (e.g. L = 0, s_d = 28: e^{−784}) is reported
  **NUMERICALLY UNAVAILABLE**, never as the bound. The mode is a diagnostic, not an eligibility criterion.
- **Tails**: towards a bound the distribution approaches it without reaching it; an open side is log-normal-like.
- **Boundary anchors**: an anchor ON a bound cannot be a quantile of a continuous distribution on the open interval: **refused**, with the
  alternatives stated (deterministic treatment; practical bounds strictly enclosing the anchors; a boundary probability mass, which is
  **not supported** in Tranche II because it needs an explicit economic meaning and approval).
- **Refused**: no bound; anchors on or outside the support; theoretical bounds that differ from the reviewed support (they must then be
  marked practical); practical bounds outside the theoretical support or without a source; derived drivers.

### 2.4 `deterministic` v1

- A point mass of 1 at the base value: quantiles all b, mean b, variance 0, mode b. No density is drawn (the chart shows a point mass).
- For drivers the analyst intends not to vary. **Equal bear / base / bull values never receive invented volatility**: the two-piece methods
  refuse them as degenerate and point to this method. Deterministic is a decision, distinct from a missing or incomplete calibration.
  Bear and bull remain deterministic, unweighted scenarios. Needs only the base value.

### 2.5 Alternatives considered and not adopted

| Alternative | Why not in Tranche II |
|---|---|
| Skew-normal / skew-t | Cannot reach every analyst asymmetry; skewness parameter needs a numerical solve and its tails are not independently controllable |
| Johnson SU / sinh-arcsinh | Four parameters from three anchors: the fourth would be an unapproved tail assumption chosen silently |
| Metalog (3 terms) | Smooth, but not guaranteed monotone (feasibility must be checked per case) and tail behaviour is implicit |
| Generalised lambda, Pearson system | Feasibility regions and moment existence are hard to explain to a credit analyst |
| Student-t inside the bounded transform | Owner direction: deferred pending separate authorization. A logit-transformed t on a genuinely two-sided support is a candidate; an exponentiated t on a ONE-sided support is excluded because E[e^{kT}] diverges for every finite ν (no finite moments) |
| Boundary probability mass | Owner direction: deferred (only the deterministic point mass exists); needs an explicit mixture / atom method with an economic meaning, approved probabilities and quantile feasibility |
| Tail parameters estimated from data | No data source is approved; three anchors cannot identify a tail |

## 3. Forecast anchoring

The base forecast remains the analyst's central operating forecast and is the **median**; the mean and mode are reported separately and
never silently equated with it. Approved anchors are reproduced within 1e-14 (tests). Bear and bull are not distribution bounds: the
probability beyond them is exactly 1 − p (for each side) and shown with excursions further out. Numerical order is separate from economic
direction (registry `adverse_direction`; for borrowing cost, working capital and operating costs higher is adverse, and the adverse
scenario is assigned the higher percentile).

## 4. Extreme-tail measures

**Event convention (AASC-II-R01)**: *below* means X ≤ x (inclusive) and *above* means X > x (strict), for probabilities, partial
moments, conditional means, scenario and stress tables and comparisons alike. For continuous distributions the two conventions
coincide; for the deterministic point mass at b, P(X ≤ b) = 1, P(X > b) = 0 (so a strict tail at its own value has no probability
and its conditional mean is undefined), and P(X = x) is reported. Every conditional mean is checked to lie inside its conditioning
event (E[X | X ≤ x] ≤ x, E[X | X > x] > x); a violation would be reported as numerically unavailable, never shown.

For each calibrated driver-period the workspace shows P0.1, P1, P5, P10, P25, P50, P75, P90, P95, P99 and P99.9; the probability below and
above each original scenario; for an analyst-entered severe threshold, the probability beyond it on each side (marked adverse or not) and
the conditional average beyond it (analytic for the two-piece methods via the antiderivative G(t) of t f(t): −φ(t) for the normal,
−(ν + t²)/(ν − 1) f_ν(t) for Student-t; numerical for the bounded method; *undefined* when the mean does not exist); implied mean,
standard deviation and the downside / upside spreads (P50 − P10, P90 − P50); and unweighted stress scenarios (label and value, with the
calibrated tail probability beyond them shown but **no probability assigned to the scenario**). Every number is analytic or deterministic
quadrature; no Monte-Carlo sampling is used or presented as exact.

**Tail sensitivity example** (synthetic revenue growth year 1: bear −5% at P10, base 10% at P50, bull 18% at P90):

| Specification | P0.1 | P1 | P10 | P50 | P90 | P99 | P99.9 | Mean | P(growth < −30%) | E[growth given < −30%] |
|---|---|---|---|---|---|---|---|---|---|---|
| Normal | −26.17% | −17.23% | −5.00% | 10.00% | 18.00% | 24.52% | 29.29% | 7.82% | 0.032% | −33.00% |
| Student-t ν 30 | −28.75% | −18.13% | −5.00% | 10.00% | 18.00% | 25.00% | 30.67% | 7.81% | 0.075% | −34.21% |
| Student-t ν 10 | −35.30% | −20.21% | −5.00% | 10.00% | 18.00% | 26.11% | 34.16% | 7.79% | 0.220% | −36.99% |
| Student-t ν 5 | −49.90% | −24.20% | −5.00% | 10.00% | 18.00% | 28.24% | 41.95% | 7.75% | 0.550% | −42.18% |
| Student-t ν 3 | −83.55% | −31.59% | −5.00% | 10.00% | 18.00% | 32.18% | 59.90% | 7.64% | 1.110% | −51.82% |
| Student-t ν 1 | −1541% | −145.1% | −5.00% | 10.00% | 18.00% | 92.71% | 837.4% | undefined | 3.859% | undefined |
| Bounded (log, growth > −100%) | −22.76% | −15.70% | −5.00% | 10.00% | 18.00% | 24.95% | 30.29% | 7.81% | 0.004% | −31.78% |

All rows reproduce the anchors exactly; they differ only beyond them. Heavy Student-t tails on an unbounded support put probability below
the theoretical −100% (reported as "probability beyond the registry bounds", never clipped); ν = 1 has no mean. This is why tail shape and
economic support must be approved together (open question 3).

## 5. Economic support review

`methods.SUPPORT_REVIEW` distinguishes the **theoretical** support (the mathematical / economic limit), the **registry validation** bounds
that the Tranche I schema enforces on entered values, and **practical** bounds the analyst may impose (inside the theoretical support,
with a source).

| Driver | Theoretical support | Note |
|---|---|---|
| Revenue growth | > −100% | unbounded method allowed (outside mass reported) or log bound |
| EBITDA margin | < 100% | negative margins possible |
| Maintenance / growth capex % | ≥ 0 | registry bound 1.0 is a **practical** data-entry bound: capex can exceed revenue in a build-out |
| Growth capex reduction %, tax D&A % | [0, 1] | fractions |
| Working capital % of incremental revenue | ℝ | can be negative |
| Other operating cash costs, new bookings | ≥ 0 | monetary amounts |
| Cash tax rate | [0, 1] | 0 (losses carried forward) is an exact boundary value |
| Reference rate | ℝ | negative benchmark rates possible; floors are practical or contractual (financing terms), not distribution bounds |
| Customer retention | [0, 1] | 100% retention is an exact boundary value |
| Pricing change | > −100% | |

Unbounded methods are refused for interval drivers and non-negative amounts (the Tranche I behaviour, now with the bounded method as the
documented alternative). The workspace shows the **hard economic domain**, the **schema validation bounds** and the specification's
**practical bounds** separately (`methods.domain_report`). Capex above 100% of revenue is economically possible: the Tranche I schema
bound of 1.0 is preserved in this cycle (owner direction) and documented as a practical bound; relaxing it needs a coordinated change of
the forecast schema, the canonical engine inputs and the documentation in a later, separately authorized change.

## 5a. Approval versus eligibility (AASC-II-R05)

Approval records the analyst's decision; **eligibility** says whether a calibration could ever be used as a marginal in a future joint or
production simulation. They are separate (`AnchorLedger.eligibility`, `methods.eligibility`):

- *approval*: approved and current (not proposed, stale, removed or an unsaved draft);
- *economic*: no probability outside the hard economic domain — an unbounded method on a bounded quantity (growth > −100%, margin < 100%,
  pricing change > −100%) is ineligible even when the outside probability underflows, and even when approved; a deterministic value must lie
  in the domain;
- *numerical*: calibratable inside the numerical envelope with a **finite mean and a finite, non-negative variance**, tested on the
  values themselves (`methods.moment_problems`: None, ∞, NaN or a negative variance all fail; nothing is clamped) — Student-t ν ≤ 2
  (undefined) and moments beyond double precision (numerically unavailable) are both ineligible, with the distinction stated;
- *legacy*: an upgraded Tranche I approval is historical evidence and never eligible (a fresh approval is required).

`AnchorLedger.require_eligible` is the gate any future sampler (Tranche III / IV) must call; nothing in Tranche II samples. Illustrative
previews (including approved but ineligible ones) stay available and are labelled NOT ELIGIBLE with the reasons. Stress values outside the
hard domain are labelled INFEASIBLE rather than treated as financial scenarios.

## 6. Calibration uncertainty

The comparison panel holds the analyst's forecast values fixed and lists, side by side: the saved record (approved, proposed or stale), the
on-screen draft when it differs, and any alternatives the analyst adds (percentile assignments, family, dispersion through the anchors, tail
shape via "Add tail-shape alternatives ν 30, 10, 5, 3", and support). Each row states every assumption that changed (percentiles, family, method version, kernel, ν, support, base interpretation, parameter
sources, stress scenarios); rows that change several assumptions are flagged because their differences cannot be attributed to one
assumption; the panel states which remained fixed. A stale saved specification re-applied to the current forecast values is labelled a
counterfactual, not the approved historical result. Tail-shape alternatives keep the reference's support and are offered only where such an
alternative exists (not for the bounded or deterministic methods). Scenario columns follow the driver's economic direction (P(more adverse
than bear), P(more favourable than bull)) and the unambiguous numerical inequalities are shown as well. An on-screen input that cannot be
read (e.g. a malformed stress line) makes the screen an INVALID DRAFT: no preview is computed from a partially read specification and nothing
is shown as approved (AASC-II-R04). Alternatives live only in the session: they are never recorded, never approved, never overwrite the saved record and are
never given probability weights. The panel separates **uncertainty about the statistical parameters** (differences between rows) from the
**randomness generated by a chosen distribution** (spread within a row).

## 7. Approval and provenance (extends Tranche I)

The existing append-only anchor ledger is extended, not replaced (format `AASC-ANCHOR-LEDGER-3`, package `AASC-WORKSPACE-PACKAGE-3`). Every
event records: deal (ledger), forecast version **and fingerprint**, driver and period, bound point fingerprints and values, approved
percentiles (none for deterministic), the full specification (method and version, ν, support, parameter sources, stress scenarios),
analyst, rationale, status and a **calibration fingerprint** over all of these.

- A change to any part of the specification is material: approving it needs a new rationale (compared with the last approved record that
  still applies, through intermediate proposals or removals, and replayed on restore).
- A specification that cannot be calibrated can be proposed but never approved.
- The accepted unchanged-point carry-forward for linear revisions and the no-resurrection rules of Tranche I apply unchanged.
- Proposed, approved, stale and unsaved (draft) specifications stay distinct in the ledger and on screen.
- Restore validates every event (sequence, versions, point and forecast fingerprints, specification, anchors, calibration fingerprint,
  rationale rule) atomically. **Tranche I files** (anchor format 2, package format 2) are **upgraded explicitly** (AASC-II-R03): every
  event is kept, with its action, analyst, rationale and bindings, as historical evidence with `origin = upgraded_from_format_2` and the
  specification it actually had (piecewise normal v1, unbounded, source recorded). Tranche I allowed approved anchors on bounded and derived
  drivers whose previews were refused; such approvals are now restored (previously they made the restore fail) and keep their recorded
  status in the history, but no upgraded approval is eligible or authorizes any method: a fresh approval is required (and a changed
  specification needs a new rationale). Upgraded records are validated with the Tranche I rules; recorded Tranche II events with the full
  rules. The workspace shows an "UPGRADED" notice; the anchor ledger itself refuses format 2 unless the upgrade is requested. Fixtures
  produced by the predecessor code (main 3023a84; generator `tests/fixtures/make_aasc_v2_fixtures.py`) are tested.

## 8. Analyst workspace

The calibration tab shows the original bear / base / bull values, editable percentiles, the methodology selector (with tails and moment
availability), ν and its source, the support choice (theoretical or practical with source), unweighted stress scenarios and a severe
threshold; the saved record (status, method, parameters, rationale, calibration fingerprint); STALE and UNSAVED DRAFT notices; density and
cumulative charts drawn as two segments (the jump at the median is visible) with anchor and support-bound markers, or a point-mass notice for
deterministic treatment; the quantile table with a text summary; moment status (analytic / numerical with error / undefined); tail
measures; parameters derived from anchors versus additional assumptions; method definition and refusal conditions; and the comparison panel.
Refusals and incomplete calibrations are explained in words. The page says "not a probability of default".

## 9. Validation

Tests (`tests/test_aasc_t2_methods.py`, `tests/test_aasc_t2_approval.py` in every CI job; `tests/test_workspace_aasc_t2.py` in the workspace
job) use **independent references**: Student-t closed forms for ν = 1, 2, 4; t-table quantiles cross-checked with SciPy (plus an optional
wide-grid SciPy comparison where SciPy is installed); the tests' own densities and quadrature for normalisation, means, variances, partial
moments and conditional tail expectations (with log substitution for polynomial tails and integration split at the median); exact closed
forms for the log-bounded means and variances; an independent quantile-function quadrature for the logit case; an independent fine grid
for the bounded mode. Tolerances: closed forms and quantiles 1e-10 to 1e-15; quadrature references 1e-8 to 1e-10 (their own
discretisation dominates). Covered: exact anchor reconciliation, CDF and inverse-CDF monotonicity and inversion (to u = 1e-12), density
normalisation, known moments, undefined moments, support, extreme tails, asymmetry, bounded transforms, boundary anchors, deterministic
drivers, invalid and incomplete anchors and specifications, sensitivity isolation, approval invalidation, version and provenance, export and
restore integrity (tampering, forged fingerprints, explicit upgrade), reproducibility and production isolation (every non-AASC engine
module imported in a fresh interpreter without loading AASC).

Review corrections (PR #22): `tests/test_aasc_t2_review_r1.py` and `tests/test_workspace_aasc_t2_review_r1.py` reproduce every finding
(24 of 25 initial tests failed on head 2c4d11c) and add a seeded sweep of 400 extreme but legal anchor sets across the methods (no crash;
monotone quantiles inside the support; conditional means inside their events; explicit refusals). References: closed forms for the
log-normal tail expectation E[e^Y | Y > 1.3] at z = 13 and for one-sided moments and partial moments, and the test's own Simpson integration
for the logit tail at z = 14 (SciPy quad agreed with the implementation to 2.4e-14).

Browser check `examples/aasc_t2_browser_check.py` (Chrome via Playwright; log and screenshots in `docs/screenshots/aasc_t2/`): Student-t
needs ν and a source; approval; approved but NOT ELIGIBLE (outside the hard domain), with hard / schema / practical bounds; unsaved ν change
shown as draft; tail-shape comparison with several changes flagged; bounded driver refused then calibrated with the bounded method and
ELIGIBLE, with tail-shape alternatives unavailable; deterministic point mass with a threshold exactly at its value; stress scenario and severe
threshold; an unreadable stress line with an approved record shown as INVALID DRAFT; an infeasible stress value; a higher-is-adverse driver
with the direction stated; package download and restore keep the approved specification; a production page renders afterwards.

Re-review corrections (PR #22, AASC-II-R06 / R07): `tests/test_aasc_t2_review_r2.py` and `tests/test_workspace_aasc_t2_review_r2.py`
reproduce the reviewer's examples (11 of 14 engine tests failed on head a19575c: OverflowError from summarize and eligibility at
anchors ±1e155; an infinite variance accepted as eligible at scales 1e154; bounded mode 4.8e-21 instead of e^{−100}): extreme finite
anchors and widths through calibration, preview, eligibility, approval, package restore and the page; the gate tested with ∞ / NaN /
negative variances; analytic one-sided modes (both sides, both median-limit cases) and the logit stationarity equation against the
test's own 400,001-point density grid; integrand-dependent omitted-tail bounds; the per-draw validity contract.

## 10. Limitations and owner directions

Owner directions recorded with the review corrections (2026-12-17): median anchoring remains primary; percentile presets remain proposals
requiring explicit approval; no silent clipping; approval and economic / numerical eligibility are separate; no distribution with probability
outside a hard economic domain may qualify for joint or production simulation; capex above 100% of revenue is economically possible but the
schema restriction is preserved in this cycle (coordinated change later); boundary masses deferred (except the deterministic treatment);
bounded heavy-tail families deferred pending separate authorization; no exponential transformation of Student-t variables on one-sided
support.

1. **Marginal only**: no cross-driver or temporal dependence (Tranche III); a coherent multi-driver bear scenario has no joint probability here.
2. **Assumed tails**: ν is an analyst assumption; no data is used.
3. **Heavy tails with bounds** are not available (bounded method uses the normal kernel); heavy-tailed unbounded previews on bounded quantities
   are illustrative and ineligible.
4. **Boundary masses** (tax rate exactly 0, retention exactly 100%) are refused; deferred.
5. **Capex schema bound** 1.0 vs theoretical ≥ 0: preserved; coordinated change needed later.
6. **Default percentile proposals** (10 / 50 / 90) remain proposals.
7. **Density discontinuity** at the median for asymmetric anchors is a property of the two-piece construction.
8. **Integration with production paths** (Tranche IV) must decide median versus mean anchoring of the existing path engine and must call
   `require_eligible`.
9. **Numerical envelope**: calibrations outside it are refused, not approximated; deep-tail quantities beyond double precision are reported
   numerically unavailable. The envelope is a finite grid of 13 probabilities, not a proof of invertibility everywhere.
10. **Representable moments are not bounded in size**: a finite variance near the double limit (e.g. 1e308) is eligible; any later
   aggregation of such moments (Tranche III / IV) must itself check finiteness rather than assume it.

## 11. Proposed Tranche III scope (not started)

As assigned by the Tranche II authorization, Tranche III covers **dependence**: (a) cross-driver dependence for the calibrated marginals —
a Gaussian or t copula over the approved marginals with an analyst-specified correlation matrix, validated positive semi-definite and never
silently repaired (a refusal may show the nearest valid matrix for explicit approval); joint probabilities of coherent multi-driver
scenarios; derived drivers through their primitives; and (b) temporal shock dependence across forecast periods (persistence of shocks,
cumulative effects), with the same approval, provenance and sensitivity framework, still preview-only. Integration with the production
stochastic paths is Tranche IV (authorization numbering); the Tranche I roadmap table is superseded on this point.

**Mandatory per-draw validity (AASC-II-R06), for any future sampler:** every realised draw must be checked for finiteness and support
(strictly inside an open bound; equal to the value for a deterministic driver) — `methods.validate_draws` is the contract, raising an
explicit error that fails the run. Invalid draws are **never clipped, dropped or resampled**; sampling uses the approved quantile
functions over the whole of (0, 1) or an approved numerical method with a stated supported sampling envelope, and never silently
truncates a distribution's tails. Eligibility (`require_eligible`) is checked before sampling; per-draw validity during it.
