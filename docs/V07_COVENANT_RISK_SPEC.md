# V0.7 covenant risk tranche (CV5, CV7, CV8) — implementation specification

Status: implementation specification under the owner authorization of 2026-12-15 ("V0.7 — Springing Covenants, Stochastic Covenant Risk Reporting and Attribution"). One PR, checkpoints N1–N7, on `dev/v0.7-covenant-risk`, starting from main `2a7c56a`, where PR #18 (CV0–CV4) is merged.

**Approved decisions:** CD7, CD8, CD9, CD14, CD16 and CD23–CD31. The recommended treatments of `docs/V07_NEXT_TRANCHE_IMPLEMENTATION_PROPOSAL.md` apply, together with the owner's clarifications in the authorization, which are recorded here **before** the affected code. Anything not covered here stays refused.

Synthetic data only. Every covenant frequency is **model-implied under the stated synthetic scenario assumptions and is not a calibrated probability**.

## 1. Form and versioning

- **Architecture.** The read-only sidecar architecture is unchanged. The engine, its calendar, its legacy `Snapshot`s and the economic fingerprints are untouched.
- **Measurements.** `V07-MEASUREMENT-3` adds revolver stocks to each derived measurement snapshot (§2.1). `MeasurementSet.from_document` still reads stored `V07-MEASUREMENT-2` documents, but only for packages that need no revolver data. A revolver-dependent covenant evaluated on a v2 set is `NOT_TESTABLE` with the reason `measurement schema V07-MEASUREMENT-2 has no revolver stocks`.
- **Packages.**
  - `covenant_package_v2` adds springing `activation` blocks and the `minimum_liquidity` metric.
  - `covenant_package_v1` documents remain valid and keep their fingerprints.
  - `migrate_package_v1_to_v2(doc)` is an explicit function. It changes only the schema label, so the migrated document has a new fingerprint.
  - A v1 document carrying v2 constructs is refused.
- **Monitor.** The version becomes `V07-OBS-CORE-2`, because outcome classes gain `uncured_breach`, `activation` and `rights`. A stored record from `V07-OBS-CORE-1` is never reinterpreted. `verify_observation` refuses it explicitly ("re-derive under the current monitor").

## 2. CV5 — springing covenants and liquidity (N1, N2)

### 2.1 Revolver measurement (CD24, CD25)

For each revolving facility (contract type `revolver`, or a replacement whose `replaces` is a revolver), and for each stock basis, the measurement records the following.

**Facility status:**

| Status | Meaning |
|---|---|
| `not_funded` | before closing |
| `open` | funded, not closed, stock date before the contractual maturity |
| `closed` | `facility_closed` dated on or before the stock date |
| `matured_open` | on or after maturity without closure; inconsistent, so the reconstruction is refused |

**Commitment history** (effective-dated):
- the contract commitment from the funding date;
- 0 from the date of `facility_closed`;
- a replacement revolver's commitment is taken from the result's verified closing state, **only if the replacement is still open at the end of the result**. A replacement closed within the horizon has no recorded commitment, so its reconstruction is `unsupported` with that reason. Nothing is ever inferred.

**Other quantities:**
- **Drawn principal:** the CV1 principal reconstruction, which is already reconciled to the ledger.
- **Draw validation:** every principal-increasing event is checked against the commitment in force on its date (`drawn ≤ commitment + 1e-9 × max(1, commitment)`). A violation, or positive drawn principal with zero commitment, marks the facility `inconsistent` and the measurement is refused, because it does not reconcile.
- **Effective limit:** the dated engine executes no F2 limit, so the effective limit is the commitment for `open` facilities and 0 otherwise. A **stated** F2 limit that the engine does not execute is refused at package validation (CD25). S7 and S8 therefore remain isolated arithmetic fixtures.
- **Eligible undrawn availability:** `max(0, effective limit − drawn)` for `open` facilities, 0 for `closed` and `not_funded`, `None` for `unsupported`.
- **Source dates:** the dates of the last commitment change and the last principal change at or before the stock date.

Same-date draws and repayments are already netted at the end of day by the stock basis (CD4). The start-of-day basis reads the end of `M − 1`.

### 2.2 Activation (CD7, CD8, CD23)

The `activation` block of a v2 covenant has these fields:

| Field | Values and rules |
|---|---|
| `measure` | `revolver_utilisation` or `revolver_drawn` |
| `operator` | `>` or `>=`; required |
| `threshold` | utilisation: a fraction in (0, 1]; drawn: an amount ≥ 0 |
| `revolvers` | a non-empty list of facility ids, or `"all"`. A listed id that is not a revolver of the contract is refused at validation. A listed id absent at `M` (not funded, or unsupported) makes activation `UNDETERMINED`. The list is never replaced by "all". |
| `zero_commitment` | `inactive`, `active` or absent. Absent means a selection with zero total commitment is `UNDETERMINED`; 0/0 is never treated as 0%. |
| `on_deactivation` | `breach_persists` (default) or `cure_on_deactivation`. The latter requires `same_day_order`. |

Activation is observed on the **bound snapshot of `M`**, on the covenant's stated measurement basis, never on live or test-date balances. Utilisation is compared in decimal arithmetic: `drawn ⋚ threshold × commitment`, using the decimal values of the binary64 inputs.

**Activation states:**

| State | Test lifecycle | Notes |
|---|---|---|
| `ACTIVE` | the metric outcome | the test is evaluated normally |
| `INACTIVE` | `INACTIVE` | a determined non-compliance status. The shadow metric is kept as a diagnostic only, never counted as a test. |
| `UNDETERMINED` | `NO_FAILURE_ACTIVATION_UNDETERMINED` if the metric passes, otherwise `ACTIVATION_UNDETERMINED` (unknown) | a passing metric is a known non-failure whether active or not; activation stays unknown |
| `NOT_APPLICABLE` | the metric outcome | the covenant is not springing |
| `REFUSED` | — | a package refusal |

An inactive test is never compliance.

**Breach lifecycle:**
- A later `INACTIVE` test never closes an open episode, unless `cure_on_deactivation` is stated. The episode then closes on that test date, but only before its contractual determination (or on it, under `test_before_determination`).
- An `UNDETERMINED` activation inside such a window marks the episode's outcome undetermined (it could have cured). It never cures.
- Determined events are immutable. Rights are recorded, never exercised.

### 2.3 Minimum liquidity (CD9, CD26)

`minimum_liquidity` (level, minimum direction) has this profile:

| Field | Values |
|---|---|
| `include_undrawn` | `none` or `eligible_available` |
| `revolvers` | a list or `"all"` |
| `undrawn_permitted_use` | `unrestricted` or `restricted` |
| `effective_limit` | `commitment`, or `{"stated_limit": x}`, which is refused under CD25 |

Liquidity is unrestricted cash plus eligible undrawn availability, counted only if `eligible_available` and `unrestricted`. Restricted availability is excluded (CD26) and shown as `excluded_undrawn` with the reason. An `unsupported` selected revolver makes the test `NOT_TESTABLE`. The measure is a contractual quantity: it does not assert executable funding capacity, because TD27 draws only fund obligations.

## 3. CV7 — covenant population reporting (N3–N5)

### 3.1 Trust boundary

Reports, comparisons and attributions accept only a `VerifiedCovenantObservations` object. It is created by exactly one of three routes:

- `observe_verified(contract, batch, recovery_settings, package, inputs, workers)`: fresh derivation from verified engine results;
- `reverify(...)`: each stored record re-derived with `verify_observation`;
- `from_trusted_manifest(...)`: stored records accepted only against a manifest that the caller obtained from an independently verified observation process. A digest computed from the same documents is never trusted.

A self-consistent fingerprint is never proof of authenticity. Each observation set binds:

- the outcome set, contract, path set, ordered path ids and records (each with its result, feed and measurements);
- the time grid, package, inputs and conventions;
- the measurement schema, the monitor version and the mode.

Records must be complete and in order: missing, duplicate, reordered or substituted records are refused.

### 3.2 Per-path classes (from the monitor; no reclassification in the report)

**Event definitions**, each "while the path is alive":

| Output | Event |
|---|---|
| `test_failure` | a determined `FAIL` |
| `contractual_eod` | a contractual EoD determined |
| `uncured_breach` | an episode reaches its contractual determination without cure, whether or not the contract makes it an EoD (`CONTRACTUAL_EVENT_OF_DEFAULT` or `UNRESOLVED_BREACH`) |
| `activation` | springing covenants only: an `ACTIVE` test |
| `rights[r]` | right `r` becomes eligible |

**Classes:**
- `KNOWN_EVENT`, `KNOWN_NO_EVENT`, `UNKNOWN` and `NOT_AT_RISK` (no test scheduled while alive). `CENSORED` is an additional flag; it never erases a relevant earlier unknown.
- An event is unknown when a relevant test or clock is undetermined, using the CV3 relevance rules: for EoD and uncured breach, unknown tests that could open an episode determining while alive; for activation, any `UNDETERMINED` activation without a known `ACTIVE`; for rights, the class of the underlying trigger, or a right that is itself `undetermined`.

**Scope statuses** (per covenant and path):

| Status | Meaning | Treatment |
|---|---|---|
| `executed` | the covenant ran | normal classes |
| `not_executed` | package-level: contract-silent basis, no convention | no frequency at all (CD29) |
| `refused` | per path, e.g. invalid notice input | `UNKNOWN`, at-risk eligibility unknown |
| `path_refused` | the financial engine refused the path | `UNKNOWN`, at-risk eligibility unknown |

### 3.3 Estimands (CD14)

Here N is all paths, and `K+ + K− + U + NAR = N` (checked).

| Estimand | Formula | Label |
|---|---|---|
| Full population | `U = 0`: point `K+/N`; otherwise bounds `[K+/N, (K+ + U)/N]` | `complete` or `bounded` |
| Conditional on known at-risk outcomes | `K+/(K+ + K−)`; `undefined` when the denominator is 0 | conditional |
| At-risk population | `[K+/(N − NAR), (K+ + U)/(N − NAR)]` (a point if `U = 0`) | `not_applicable` when `N − NAR = 0`; **refused** when any path's at-risk eligibility is unknown (financially refused paths, refused or unexecuted per-path records), with the count disclosed |

- No confidence intervals or calibration are added.
- A covenant `not_executed` on every path has no frequency; only its scope is reported.
- A covenant executed on some paths only is labelled `partially_executed`, and its unexecuted paths stay `UNKNOWN`. The denominator is never reduced silently.

**Per test date** (one covenant, one calendar): the population is every path with a test record of that sequence, with counts by lifecycle. At risk means not `CENSORED`. The identity: lifecycle counts sum to the population, and censored + at risk = population.

### 3.4 Timing, duration, headroom, cure and rights (N4)

**First failed test:**
- `exact` when no at-risk test before the first `FAIL` is unknown (`NOT_TESTABLE`, `DOMAIN_UNDEFINED`, `ACTIVATION_UNDETERMINED`);
- otherwise an `interval` [earliest earlier unknown test date, first FAIL date] (CD27).

Distributions are given over exact values, with interval counts reported separately.

**First contractual EoD:**
- `exact` when no earlier episode is `undetermined` and no relevant unknown test could have produced an earlier determination (`T + minimum period length` before it);
- otherwise `bounded` (an earlier EoD is possible);
- `unavailable` (legacy key `pending`) when the EoD is undetermined with no known EoD; the earliest possible date is still reported.

**Lead time to financial default:** `default date − first EoD date`, exact only when the first EoD is exact. A bounded first EoD gives a lead-time lower bound. The ordering classes are:

- `eod_before_payment_default` and `eod_before_maturity_default`;
- `same_day`;
- `default_before_determination` (the episode is censored by the default);
- `eod_without_financial_default`;
- `uncertain_ordering`.

**Stress duration** is counted in days from identification:
- `exact` for closed episodes (closure date − B);
- a `lower_bound` (alive end − B + 1) for episodes open at path end that could not have been cured earlier;
- `uncertain` (no bound) when an earlier cure was possible (`compliance_cure_undetermined`).

**Headroom** is computed per covenant only, never pooled across covenants, metrics, units or profiles:
- per-date absolute and relative headroom over determined tests with finite values;
- excluded counts by reason (inactive, not testable, undefined domain, domain rule, unrepresentable, censored);
- **path minimum headroom:** `exact` when every at-risk test is determined, being either active with finite headroom or inactive; otherwise an `upper_bound` (CD28). Exact minima and upper bounds are reported as separate distributions.

Quantiles use the inverted empirical CDF (nearest rank, no interpolation) at 0, 5, 25, 50, 75, 95 and 100%. Missing values are never zero.

**Cure and rights.**
- **Cure requirements:** counts for each failing determination: boundary sufficient (inclusive), infimum (strict), undefined by reason, within cap true/false/unknown. Also window states (`determined`, `undetermined`, `no_cure_period`) and `window_open_while_alive` counts. Boundary-amount quantiles are given over defined amounts.
- **Rights:** per right, the classes of §3.2, plus `exercisable` counts among eligible rights (true / undetermined); exercised is always 0.

**Joint tables.** The covenant class (`KNOWN_EVENT`, `KNOWN_NO_EVENT`, `UNKNOWN`, `NOT_AT_RISK`, `NOT_EXECUTED`) is crossed with the financial outcome (performing, payment default, maturity default, refused or recovery undetermined). The margins must equal the outcome set's status counts exactly. PD, EAD, LGD and EL come only from the existing `dated_risk` report of the same outcome set and are never recomputed.

### 3.5 Reports (N5)

`CovenantRiskReport` (schema `V07-COVENANT-RISK-1`) is canonical JSON, immutable and fingerprinted. It binds every identity listed in §3.1 plus the estimator configuration and the methodology version. It also carries the scope envelope and the note "model-implied under synthetic scenario assumptions; not calibrated probabilities".

`verify_report_document(doc, observations)` re-derives the report from verified observations and requires byte-identical content. A self-rehashed report with altered metrics fails.

Exports:
- JSON (the full report);
- path-level CSV (one row per path and covenant);
- summary CSV (one row per covenant and output).

D-WS1 and the existing financial disclosures are unchanged. The workspace does not execute these covenants (CV11).

## 4. CV8 — comparison and attribution (N6, N7)

### 4.1 Eligibility (CD16)

**Both observation sets must have:**
- identical outcome-set fingerprints (which implies identical financing economics, horizon and financial-risk methodology);
- identical path sets and ordered path ids;
- identical contract and time grid;
- per path, identical result and measurement fingerprints;
- the same monitor and measurement schema;
- verified records (§3.1).

**Per covenant id present in both packages:**
- **Whole-horizon event outputs** (path-level classes) are comparable. If the calendars differ (first `M`, frequency, test-date rule), the comparison is labelled `whole_horizon_package_effect`, the schedule difference is disclosed, and only full-population event estimands are shown.
- **Per-date and headroom outputs** require an identical calendar, metric, definition profile, rounding and threshold keying. Thresholds may differ.
- Covenants present in only one package, or `not_executed` in either, are listed and not compared.

### 4.2 Paired bounds (CD30, CD31)

**Orientation is B − A.**
- **Per path:** `KNOWN_EVENT` maps to [1, 1]; `KNOWN_NO_EVENT` and `NOT_AT_RISK` map to [0, 0] (full-population estimand only); `UNKNOWN` maps to [0, 1]. Then `d_i ∈ [b_lo − a_hi, b_hi − a_lo]`.
- **Aggregate:** the sums of the per-path bounds, divided by N. A point is given only when no path has an unknown side. Two unknowns never cancel.
- **Check:** the paired bounds must lie within the marginal bounds `[low_B − high_A, high_B − low_A]`; this is tested. Because each path's interval is independent of the others, the aggregate paired bounds in fact equal the marginal bounds (the sums decompose); both are reported and no tighter bound is claimed. The per-path intervals add information through the migration tables, not through narrower aggregate bounds.
- **Migration tables:** 4×4 tables (A rows by B columns) over `KNOWN_EVENT`, `KNOWN_NO_EVENT`, `UNKNOWN` and `NOT_AT_RISK`, reconciled to both marginals. Counts are given for event creation (known no event to event), avoidance (event to known no event) and persistence; every cell involving `UNKNOWN` is undetermined. Not-at-risk is distinct from compliance.

**Financial identity.** The comparison shows the outcome-set fingerprint. ΔEL = 0 is reported only when the `dated_risk` EL is defined. When it is undefined (refused paths), the comparison reports `structural_invariance: true` and no number.

### 4.3 Exact Shapley attribution (N7)

**Group budget.** The V0.6 limits apply: at most 6 groups and 64 coalition evaluations; groups must not overlap or contradict each other.

**Supported typed changes:**

| Operation | Changes |
|---|---|
| `set_threshold_schedule` | the threshold schedule |
| `set_activation_threshold` | the springing activation threshold |
| `set_activation_operator` | the activation comparison operator |
| `set_clocks` | notice, grace, cure, cure anchor and composition (notice keys share the target of `set_notice_days`) |
| `set_notice_days` | the notice period |
| `set_profile` | a compatible definition-profile change |

Each change targets one covenant and one field family. Two groups touching the same target conflict and are refused. Every coalition package must validate, or the attribution is refused. A group with more than one change needs a documented `rationale` (V6-D1). Groups declare no dependencies: a coalition that would be invalid without another group is refused by package validation, and unknown group fields are refused. Groups are put in canonical order by id, so results do not depend on input order. The median headroom refusal for a profile change applies only to the covenant whose profile changes. Uncured-breach frequency is also eligible.

**Refusals by change type.** `set_test_frequency` and any other calendar change are refused for Shapley, because the common test universe is required. Profile changes are refused for headroom outputs (incompatible quantities) but allowed for event outputs.

**Evaluation.** Each coalition is evaluated with the actual monitor on the **same verified measurement sets** (no engine re-run) and the same outcome set.

**Eligible outputs:**
- full-population frequencies of failure, EoD, activation and rights (point values; every coalition must have `U = 0`);
- the median exact path-minimum absolute headroom (every path exact in every coalition, same metric and profile).

Otherwise the output is refused with the reason; values are never interpolated.

**Reported per output:** the baseline, the alternative, the total, each group's contribution, the efficiency gap and the number of coalitions.

**Financial attribution** is exactly zero, asserted by the identical outcome-set fingerprint. It is never presented as covenants lowering expected loss: only executed consequences or interventions (CV9/CV10, V0.8) could change financial outcomes.

## 5. Review corrections RISK-R01..R04

Normative additions to §3–§4 (details in `docs/METHODOLOGY.md` §21).

- **Trust (R01).** Records of every path, refused paths included, are derived from, or re-derived against, the verified measurement set, outcome, package and bound inputs; there is no public way to elevate a caller-supplied record. The measurement population must match the outcome set in length, schema and content identity; the binding records the measurement schema and measurement-set identity.
- **Population (R02).** Per-date rows cover all N paths: `population`, `absent` (by status), `censored`, `known_at_risk`, `unknown_eligibility`, `failed` with `failed_count_bounds {lower, upper, of}`, `compliant` (PASS only), `inactive`, `activation_undetermined_no_failure`, `complete`. Scope labels: `executed`, `executed (financially refused paths unknown)`, `partially_executed`, `not_executed`, `refused_by_monitor`, `financially_refused`; no frequencies when no path executed. Right classes use the right's own trigger (`on_failed_test`, `on_grace_expiry`, `on_eod_determination`).
- **Timing (R03).** Path timing rows: `first_failed_test_kind/earliest/latest` and `first_contractual_eod_kind/earliest/latest`; kinds `exact`, `interval`|`bounded`, `unknown`|`unavailable`, `none`, `not_evaluable`. Exports carry these columns instead of a single date.
- **Attribution and comparison (R04).** `V07-COVENANT-ATTRIBUTION-1` and `V07-COVENANT-COMPARISON-1` envelopes include methodology, estimator, coalition identities, bindings and complete outputs, and are verified by re-derivation. Optional `alternative` argument binds the all-groups coalition to verified alternative observations.

## 6. Residual corrections RISK-R02b/R03b/R04b

- **Per-date flags.** `population_complete`, `failure_complete`, `activation_complete` (separate; for a springing covenant a NOT_TESTABLE row has no activation determination and counts in `activation_undetermined_not_testable`, so the date is not activation-complete; `activation_applicable` is false for a covenant without an activation, CV11); legacy `complete` = `failure_complete`; legacy `at_risk` = N − censored (includes unknown eligibility; not a strict count; use `known_at_risk`). In comparisons, per-date `complete` means the B − A failed-count difference is determined and `population_complete` means no path is absent on either side.
- **Timing.** `pending` = legacy alias of `unavailable`; not an independent category. Lead-time ordering: an `unavailable` first EoD gives `uncertain_ordering` before `default_before_determination` is considered.
- **Financial metrics.** `probability_of_default_horizon` and `conditional_ead_borrower` (from `borrower_default`); `exposure_at_default_total`, `expected_loss_borrower`, `expected_loss_lender` (from `losses`). Undefined metrics carry the source reason; no zero is manufactured.
- **Estimator configuration.** Only the nearest-rank (inverted CDF) method label is supported; verification accepts an independently supplied configuration. Path CSV schema `V07-COVENANT-PATH-CSV-2`.
- **Attribution numbers.** Each exact value is `{numerator, denominator, value, float_representable}`; `value` is null when not representable as a finite float.
- **Alternative endpoint.** A derived endpoint is supported only when labelled; analyst-facing A-to-B attribution (CV11) must pass the actual verified Package B as `alternative` and refuse on mismatch.

