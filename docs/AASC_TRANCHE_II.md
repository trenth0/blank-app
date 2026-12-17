# AASC Tranche II — statistical calibration and extreme-tail methodology (AASC-04b, AASC-05)

Status: **Ready for Review** on branch `dev/aasc-tranche-2` (owner authorization of 2026-12-16; Tranche I merged as PR #21,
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
- **Anchors are reproduced exactly for every ν**; ν changes only how fast probability decays beyond them.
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
- **Moments** (always finite) and conditional tail expectations: deterministic composite Simpson quadrature in the kernel variable
  (2,000 intervals per half, range ±(12 + 2.5 s)), labelled *numerical* with the Richardson error estimate |S(n) − S(n/2)|/15 shown.
  **Mode**: numerical (grid search on each side of the median including both one-sided limits, golden-section refinement) — the Jacobian
  moves the mode away from the median.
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
| Student-t inside the bounded transform | Combines two assumptions (tail shape and bound) whose interaction is not yet reviewed; open question 3 |
| Boundary probability mass | Needs an explicit economic meaning (e.g. tax rate exactly 0 in loss years) and an approval workflow; open question 4 |
| Tail parameters estimated from data | No data source is approved; three anchors cannot identify a tail |

## 3. Forecast anchoring

The base forecast remains the analyst's central operating forecast and is the **median**; the mean and mode are reported separately and
never silently equated with it. Approved anchors are reproduced within 1e-14 (tests). Bear and bull are not distribution bounds: the
probability beyond them is exactly 1 − p (for each side) and shown with excursions further out. Numerical order is separate from economic
direction (registry `adverse_direction`; for borrowing cost, working capital and operating costs higher is adverse, and the adverse
scenario is assigned the higher percentile).

## 4. Extreme-tail measures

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
documented alternative). The registry validation bounds of Tranche I are unchanged (changing them would alter existing input validation);
the capex discrepancy is recorded for owner decision (open question 5).

## 6. Calibration uncertainty

The comparison panel holds the analyst's forecast values fixed and lists, side by side: the saved record (approved, proposed or stale), the
on-screen draft when it differs, and any alternatives the analyst adds (percentile assignments, family, dispersion through the anchors, tail
shape via "Add tail-shape alternatives ν 30, 10, 5, 3", and support). Each row states which assumptions changed and the panel states which
remained fixed. Alternatives live only in the session: they are never recorded, never approved, never overwrite the saved record and are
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
  rationale rule) atomically. **Tranche I files** (anchor format 2, package format 2) are **upgraded explicitly**: every event is kept with
  its action, analyst, rationale and bindings and receives the specification it actually had (piecewise normal v1, unbounded) with that
  source recorded; the workspace shows an "UPGRADED" notice. The anchor ledger itself refuses format 2 unless the upgrade is requested.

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

Browser check `examples/aasc_t2_browser_check.py` (Chrome via Playwright; log and screenshots in `docs/screenshots/aasc_t2/`): Student-t
needs ν and a source; approval; unsaved ν change shown as draft; tail-shape comparison; bounded driver refused then calibrated with the bounded
method; deterministic point mass; stress scenario and severe threshold; package download and restore keep the approved specification; a
production page renders afterwards.

## 10. Limitations and open methodology questions

1. **Marginal only**: no cross-driver or temporal dependence (Tranche III); a coherent multi-driver bear scenario has no joint probability here.
2. **Assumed tails**: ν is an analyst assumption; no data is used. Tail probabilities beyond the anchors are consequences of that choice.
3. **Heavy tails with bounds**: the bounded method uses the normal kernel only; whether and how to combine Student-t tails with economic
   bounds is open.
4. **Boundary masses** (e.g. tax rate exactly 0, retention exactly 100%) are refused; an approved economic meaning and workflow are needed.
5. **Capex registry bound**: theoretical support ≥ 0 versus the Tranche I validation bound 1.0; owner to decide whether to relax validation.
6. **Default percentile proposals** (10 / 50 / 90) remain proposals; presets for other conventions are open.
7. **Density discontinuity** at the median for asymmetric anchors is a property of the two-piece construction; smooth alternatives were
   reviewed (§2.5) and not adopted.
8. **Integration with production paths** (Tranche IV) must decide median versus mean anchoring of the existing path engine.
9. Numerical quadrature for the bounded method assumes moderate transformed scales (error estimate reported; very large scales would need
   adaptive integration).

## 11. Proposed Tranche III scope (not started)

As assigned by the Tranche II authorization, Tranche III covers **dependence**: (a) cross-driver dependence for the calibrated marginals —
a Gaussian or t copula over the approved marginals with an analyst-specified correlation matrix, validated positive semi-definite and never
silently repaired (a refusal may show the nearest valid matrix for explicit approval); joint probabilities of coherent multi-driver
scenarios; derived drivers through their primitives; and (b) temporal shock dependence across forecast periods (persistence of shocks,
cumulative effects), with the same approval, provenance and sensitivity framework, still preview-only. Integration with the production
stochastic paths is Tranche IV (authorization numbering); the Tranche I roadmap table is superseded on this point.
