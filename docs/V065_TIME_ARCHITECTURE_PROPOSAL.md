# V065-TIME — Subannual financial engine and contractual time architecture (proposal)

**Status: DESIGN AND PROPOSAL ONLY — revision 1 (review cycle 1).** Nothing here is implemented, approved or scheduled. No engine, path-generator, contract-execution, risk or comparison code was changed. Every methodology choice is a *recommendation* that needs an owner decision (section 13) before implementation. Section 13 separates the decisions needed **before tranche I** from those **deferred to tranches II and III**. Section 15 maps each finding of ChatGPT's review (PR #11, comment 7679343102) to the change made.

Companion documents: `docs/V065_FINANCIAL_REFERENCE_CASES.md` (hand-calculated cases T1–T14) and `docs/V065_IMPLEMENTATION_PROPOSAL.md` (tranches and blocks).

All figures are synthetic. Nothing here is calibrated, a forecast, a rating or legal advice. Timing conventions are modelling conventions; real agreements govern. Where an agreement is silent, the model uses either an analyst convention **explicitly accepted** for the run or refuses; it never applies an automatic "legal default".

## 0. Baseline and reconciliation with the queue

- `main` = `c269dff` (merge of PR #10, V06-COMPARE). **436 tests pass** on main; CI for this PR (run 49153675014 on 6d419a2) was green on 3.10, 3.12, 3.13 and clean-install, as independently verified by the reviewer.
- ChatGPT's final V0.6 review (PR #10, comment 7678471102) was `READY_FOR_OWNER_REVIEW`; annual time resolution was listed as a standing limitation.
- Engine facts this design builds on (verified in code):
  - the engine is **annual** (`credit_engine/waterfall.py::step_year`): charges accrue on **opening** balances; taxable income = EBITDA − other operating cash costs − tax D&A − cash interest − commitment fees − PIK (lines 112–114), so **taxes and NOL depend on the financing structure**; refinancing capacity uses the same year's full-year EBITDA; recovery uses default-year EBITDA; everything happens at year-end;
  - `credit_engine/taxes.py::apply_year` sets the NOL utilisation limit to `utilization_cap_pct × max(0, taxable income)` of that year, uses vintages oldest-first and expires vintages by fiscal-year count;
  - paths: revenue level, EBITDA margin, reference rate; correlated Gaussian shocks; AR(1) persistence; margin and reference rate are **hard-clipped** to configured bounds, revenue is never clipped (`credit_engine/paths/config.py`); streams `SeedSequence(seed, spawn_key=(k,))` with **0 paths, 1 reserved interventions, 2 bootstrap**; path sets immutable and fingerprinted;
  - outcomes `V05-OUTCOMES-1` carry `default_year`, `default_type`, borrower/lender EAD, recovery, losses, lender exit/entry years; risk `V05-RISK-1`; comparison `V06-COMPARISON-1` / `V06-COMPARE-1`;
  - the contract schema represents quarterly tests and cure periods, but the execution gate refuses them because `ENGINE_TIME_RESOLUTION = 'annual'`;
  - measured cost: 0.67 ms per path at 7 years (`docs/BENCHMARKS.md`).

## 1. The problem

An uploaded credit agreement specifies monthly or quarterly cash interest on balances that change during the year, floating-rate resets, quarterly instalments, maturities on specific dates, fees on daily undrawn amounts, tests on trailing measures with delivery lags and cure periods, and dated defaults and recoveries. The annual engine executes none of these faithfully, and V0.7 cannot be built honestly on it. The design must add time resolution without (a) changing validated annual results, (b) multiplying stochastic and computational cost for no financial benefit, (c) inventing legal rules, or (d) letting a finer clock read information that is not yet available.

## 2. Principles

Carried forward: Layer A/B/C separation; analyst-anchored expectations; immutable fingerprinted path sets; reproducible streams; identical operating paths across contractual alternatives; unsupported terms refused, never approximated; results labelled model-implied and uncalibrated.

New:
1. **Three clocks** (3.2): forecasting frequency, accounting frequency and contractual-event timing are separate design variables.
2. **Fail-closed resolution adequacy** (3.4): a grid coarser than any material clock is refused or run only as an explicitly accepted, labelled partial illustration — never as an invisible performance shortcut.
3. **No look-ahead by construction** (7.4): live ledger state and reported financial statements are read through different channels; reported numbers carry measurement and availability dates.
4. **Explicit conventions** (3.5): every timing convention not stated in the contract is named, explicitly accepted by the analyst, recorded in the run fingerprint and shown in the result.

## 3. Time-resolution architectures

### 3.1 Candidates

| | Description |
|---|---|
| **A. Fixed quarterly** | Ledger period = 1 quarter; all events on quarter ends. |
| **B. Fixed monthly** | Ledger period = 1 month; all events on month ends. |
| **C. Monthly + exact-date scheduler** | Monthly ledger for balances and operating flows; a scheduler places every contractual event on its calendar date and applies events in a documented phase order (7.2). |
| **D. Fully event-driven** | No fixed grid; the timeline is the union of event dates; operating flows allocated to the intervals. |

### 3.2 The three clocks

| Clock | Governs | Recommendation |
|---|---|---|
| Economic forecasting | When forecasts exist and stochastic factors are drawn | Annual anchors (unchanged) plus an *optional* intra-year component (section 5) |
| Debt accounting | When balances, accruals, cash and operating flows are recorded | Monthly ledger; coarser ledgers only where the adequacy gate passes |
| Contractual event | Dates on which the agreement says something happens | Exact calendar dates, placed by a scheduler |

Higher accounting frequency does not require a higher stochastic frequency (the intra-year component may be zero) nor monthly evaluation of every contractual calculation (a quarterly test is evaluated only on its dates).

### 3.3 Evaluation

●●● strong, ●● adequate, ● weak.

| Criterion | A. Quarterly | B. Monthly | C. Monthly + scheduler | D. Event-driven |
|---|---|---|---|---|
| Financial accuracy | ●● | ●● | ●●● | ●●● |
| Covenant execution (dates, lags, cures) | ● | ●● | ●●● | ●●● |
| Interest accrual | ● | ●● | ●●● | ●●● |
| Liquidity management | ● | ●● | ●●● | ●●● |
| Event ordering | ● | ● | ●●● | ●●● |
| Recovery timing | ● | ●● | ●●● | ●●● |
| Future IRR | ● | ●● | ●●● | ●●● |
| Performance at 10,000 paths | ●●● | ●● | ●● | ● |
| Shapley repeated evaluation | ●●● | ●● | ●● | ● |
| Implementation complexity | ●●● | ●●● | ●● | ● |
| Backward compatibility | ●● | ●● | ●● | ● |
| AI-agent usability (explainable trace) | ●● | ●● | ●●● | ●● |

### 3.4 Recommendation: option C as a common time-grid abstraction

1. **Ledger period length** is a run parameter in whole months dividing 12 (1, 3, 6, 12); default and intended production setting **1 month**.
2. **Fail-closed grid adequacy gate** (TD3). The grid is checked against **every material clock**, not only payment and reset frequency: interest, fee, amortisation and PIK-capitalisation dates; reset and rate-observation dates; maturity and funding dates; sweep measurement and payment dates; revolver availability / borrowing-base observation dates; reporting (statement availability) dates; covenant measurement and test dates when V0.7 exists; and the **granularity of the operating inputs** (analyst seasonality or explicit monthly forecasts finer than the grid). The rule: the grid must be at least as fine as the finest periodic cash-flow or observation frequency **and** the finest operating-input granularity. Otherwise the run is refused, or — only if the analyst explicitly accepts it — run as `partial_contract_illustration` listing every inadequate clock. The grid is part of every result's scope label and fingerprint; a quarterly ledger is never an invisible performance shortcut.
3. **Legacy annual engine retained unchanged** as a separate mode (`annual_legacy`): all 436 tests and every V0.2–V0.6 result stay bit-identical. The new engine also has an **annual-equivalent configuration** that reproduces the legacy *semantics* (10.1) and must match legacy to 1e-9 on supported structures; it is a validation device, never a production mode.
4. **Schedule cache.** The *deterministic* contractual schedule (scheduled interest, fee, amortisation, PIK-capitalisation, reset and observation, maturity and reporting/test deadline dates) is a pure function of the contract-version fingerprint, calendar and grid, closing date, horizon and accepted conventions, and is cached under a key containing **all** of them. *Path-dependent* events (draws, repayments, sweep amounts, refinancing outcomes, defaults, recoveries) are never cached; they are resolved per path and per structure.

**Why C.** A cannot place monthly interest, mid-quarter maturities or 45-day lags and survives only as an adequacy-checked grid. B forces events onto month ends and cannot represent dated maturities or cure deadlines. D makes state variable-length per path and structure, which hurts batching, pairing, memory sizing, audit shape and reduction to the annual case; C's scheduler gets its main benefit (exact dates) at much lower complexity.

**Trade-offs accepted.** Intra-month cash timing needs a convention (TD15); same-date order needs a specification (7.2, TD18); the scheduler needs its own validation (T13, T14); cost ≈ 12× annual steps plus overhead (section 11); no business-day calendar initially (TD23).

### 3.5 Temporal semantics (TD13, TD23, TD34)

1. **Time unit** = calendar day. Each date has ordered phases P0–P9 (7.2). An event is identified by (date, phase, tie-break key). There is no time of day beyond phases.
2. **Accrual interval (TD34; recommended convention "from and including start, to but excluding end").** An interest, fee or PIK period `[S, E)` accrues for days `S … E−1` and is payable on `E`. A balance funded on day D accrues for D; a balance repaid on D does not accrue for D. The payment date therefore belongs to the *next* accrual period: a payment on 31 March settles `[…, 31 Mar)` and 31 March accrues in `[31 Mar, 30 Apr)`. This is a stated convention, not a silent next-day payment. The alternative ("through and including the payment date") is accepted only as a contract term or explicitly accepted convention for the whole run; mixing is refused. **Invariant (tested in T0):** each owned calendar day is accrued exactly once — none missing, none doubled.
3. **Operating day ownership** uses the same half-open rule: from and including the closing date to but excluding the horizon end date.
4. **Day counts.** Distinct named functions: ACT/360; ACT/365 Fixed; **30E/360 (ISDA)** (ISDA 2006 §4.16(h): day 31 → 30; last day of February → 30 unless it is the termination date); **30/360 Bond Basis** (§4.16(f): D1 = 31 → 30; D2 = 31 → 30 only if D1 ≥ 30). A contract that says only "30/360" without the variant has a **missing term** (explicit convention or refusal). The discount year fraction for recoveries (F6) is separate (9.4).
5. **Roll rules.** Scheduled dates are generated from the contract's anchor date. End-of-month rule: if the anchor is a month's last day, every rolled date is the last day of its month (28/29 February included); otherwise the same day number clipped to the month's length, each roll computed from the anchor (no drift). Leap days are ordinary calendar days. First and last stubs (short or long) are as the contract states; if unstated, refusal or an explicitly accepted convention (recommended: short first stub).
6. **Accrual versus settlement.** Accrual is recognised for each day; settlement occurs at P6 on the payment date; accrued-unpaid amounts are a separate ledger line between the two.
7. **Rate observation.** The rate for `[S, E)` is the reference value observed on `O`: in advance `O = S − lookback` (default lookback 0, so `O ≤ S`); in arrears `O = E − lookback`. An in-arrears period is causally executable because the obligation is computed at P4 on `E ≥ O`; any earlier read of that period's rate returns `not_yet_observed`. The reference value on a date is the path's monthly reference value for the month containing it.
8. **Business days (TD23).** No business-day or holiday calendar. Unadjusted calendar dates are used only where the contract specifies unadjusted dates or the analyst explicitly accepts `calendar_day_convention`. A contract with business-day adjustment rules or business-day periods (notice, cure, grace) is refused or run as a labelled partial illustration and is never reported as exact execution.
9. **Missing material timing terms** become either an explicitly accepted analyst convention (recorded in the run's acknowledgements and fingerprint, using the existing acknowledgement mechanism) or a refusal / labelled partial illustration.
10. **Ledger periods** are calendar months `[1st, 1st of next month)`; first stub `[closing, next 1st)`; last stub `[last 1st, horizon end)`. Fiscal year-end month is a parameter (default December).

## 4. Operating forecast methodology (annual → subannual)

### 4.1 Flows versus stocks

| Variable | Type | Treatment (recommended default) |
|---|---|---|
| Revenue | flow | Fiscal-year total × monthly weights `w_m` (Σ = 1 per fiscal year); default day-weighted uniform |
| EBITDA | flow | `margin_m × revenue_m`; constant margin reproduces `M × R`; a seasonal margin profile must satisfy `Σ_m margin_m revenue_m = M R` to 1e-9 |
| Maintenance capex | flow | Uniform by day; optional profile; annual total preserved |
| Growth capex | flow | Analyst schedule, else uniform by day |
| Working-capital investment | flow derived from a stock | Annual investment allocated uniformly; an optional seasonal stock profile must open and close each fiscal year at the annual-consistent stock |
| Other operating cash costs | flow | Uniform by day unless profiled |
| Cash taxes | annual, financing-dependent | Liability determined **annually** by F1 (`taxes.apply_year`) from fiscal-year taxable income including the structure's financing deductions. Paid in one amount at fiscal year-end (TD16). No instalments in this milestone |
| NOL | stock | Annual roll-forward, unchanged (TD17) |
| Opening and minimum cash | stocks | Opening cash at closing; minimum cash a policy level, never allocated |
| Debt balances | stocks | Ledger state |

Flows are allocated and re-sum to their annual assumption; stocks are carried and close each period. Nothing is divided by 12 or 4 indiscriminately.

**Financing-dependent taxes and caching.** Taxable income includes interest, fees and PIK, so realised taxes and NOL balances **differ between structures** and are never cached or reused across structures. Only pre-financing operating flows and pre-financing taxable-income components (EBITDA, other operating costs, tax D&A) are structure-invariant and cacheable. In tranche I (T2), tax tests use **supplied** financing deductions as fixed inputs; integration with actual dated deductions happens in T4a/T4b.

### 4.2 Input hierarchy

| Level | Status |
|---|---|
| Default day-weighted uniform allocation | Inferred; disclosed |
| Analyst seasonality weights (monthly or quarterly), Σ = 1 per fiscal year | Optional |
| Explicit intra-year forecasts | Optional; must reconcile to annual (1e-9); analyst declares *deterministic anchors* or *fixed realised values* (5.3) |
| Conflicts (sums ≠ annual, weights ≠ 1, negative revenue weights, margin profile breaking annual EBITDA) | **Rejected with a message; never silently rescaled** (TD6) |

### 4.3 Required, optional and inferred inputs

| Input | Status |
|---|---|
| Closing date; horizon in months | Required |
| Fiscal year-end month | Required if not December |
| Annual forecasts | Required (unchanged) |
| Seasonality | Optional; inferred day-weighted uniform |
| Intra-year stochastic parameters | Optional; inferred zero dispersion |
| Pre-closing history | Required only where a trailing measure is read before enough post-closing periods exist (4.5) |
| Tax payment timing | Fixed: fiscal year-end |
| NOL opening vintages | Existing `tax_loss` input with each vintage's fiscal year |
| Day-count variant, frequencies, roll and stub rules, reset convention, event-order overrides | Contract terms; missing → explicitly accepted convention or refusal (3.5) |

### 4.4 Stub periods, fiscal years and investment years (TD33, TD38)

- **Fiscal year versus investment year.** Annual anchors, annual taxes, NOL vintages and annual reporting buckets are indexed by **fiscal year**. Mechanics stated per "year after closing" use the **investment year** (anniversary of closing) only where the contract says so. The time grid stores the mapping (fiscal year ↔ owned months ↔ investment year), shown in every output.
- **Full-year anchors versus post-close flows.** An annual path value always refers to the **full** fiscal year. The owned (post-close) flow is `annual value × Σ_m w_m · o_m`, where `o_m` is the owned fraction of month m (1 if fully owned, `owned days / days in month` for a partial month, otherwise 0). With uniform day-weighted weights this equals the owned day fraction of the year (T5a); with analyst seasonality it is the **sum of the owned monthly weights including the partial month's share** (T5b). The full-year day fraction is **not** applied in addition (double proration).
- **First and last stubs.** A closing inside a fiscal year creates a first stub fiscal year; a horizon end inside a fiscal year a last stub. Both use the owned-weight rule. For a last stub the fiscal year's tax is not yet determined at the horizon end: recommended convention (TD38) — a horizon tax provision equal to F1 applied to the owned stub taxable income, labelled `horizon_tax_provision`, recorded but not paid inside the horizon.
- **Stub-year tax and NOL (TD33).** F1 is applied **unchanged** to the stub fiscal year's **actual** taxable income: limit = `utilization_cap_pct × max(0, stub taxable income)`. The cap is already proportional to actual income, so it is **not prorated again** by the stub day fraction. Example (T5c): opening NOL 20, stub taxable income 10, cap 50 %, rate 25 % → NOL used 5, tax 1.25, NOL remaining 15. (A second proration by 289/365 would give use 3.96 and tax 1.51 — wrong.)
- **Opening NOL and vintages.** The opening NOL at closing is supplied as vintages with their fiscal year of generation. Expiry counts fiscal years, as `apply_year` does; a stub fiscal year counts as one fiscal year for expiry. Because the treatment of short tax years is jurisdiction-specific, this is an explicitly accepted, disclosed convention (TD38).
- **Non-calendar fiscal years:** weights are indexed by fiscal month; same rules.
- Pre-closing flows are not modelled.

### 4.5 Missing historical information (TD7, TD36)

- **Allocation-only runs**, and financing runs that never read a trailing measure, need no history.
- A run that reads a trailing measure (LTM EBITDA for recovery valuation, TD21; refinancing capacity, TD26; covenant metrics in V0.7) before enough post-closing periods exist obtains it, in order, from:
  1. analyst-supplied **pre-closing history at the granularity the measure needs** (monthly history for a TTM ending on a non-quarter-end date; quarterly history only for quarter-end measures);
  2. the **contract's own pre-history rule** (stated pro forma LTM at closing, stated annualisation), if any;
  3. an **explicitly accepted, labelled analyst fallback** (e.g. "pro forma LTM at closing = X");
  4. otherwise **refusal** with reason `insufficient_history`. In an explicitly accepted partial illustration the metric is `undefined`, and every calculation that needs it (loss, refinancing) is refused for the affected paths and counted.
- Undefined is never converted to 0, to "no default", to survival or to full recovery. A partial-period TTM is never silently annualised.

## 5. Stochastic path architecture

### 5.1 To preserve

Analyst-anchored expectations; correlated shocks; immutable verified path sets; reproducible streams; identical operating paths across alternatives; path generation independent of financing.

### 5.2 Alternatives

| Approach | Preserves | Changes / risks |
|---|---|---|
| **S1. Annual shocks allocated deterministically** | Entire annual distribution; existing sets; exact aggregates | No intra-year stress beyond seasonality |
| **S2. Native monthly/quarterly processes** | Intra-year realism | Annual distribution, persistence and anchors change; monthly AR(1) aggregates to ARMA; annual parameters cannot be divided by √12 or 12; existing sets incomparable |
| **S3. Conditional intra-year bridges** | Annual draws and aggregates exactly | New parameter layer; bounds needed |
| **S4. Separate annual and intra-year factors** | Clean separation of forecast and process uncertainty | Same as S3 when constrained to zero annual aggregate |

**Recommendation (TD8): S3/S4 combined** — the annual component is exactly the V04 process on stream 0; an intra-year component on a **new reserved stream (spawn key 3)** is constrained to leave every annual aggregate unchanged; **default intra-year volatility is zero**, reproducing S1 exactly. S2 is not recommended. The exact specification below must be approved **before T3** (tranche II).

### 5.3 Specification to approve before T3 (TD8–TD12, TD39)

Notation: fiscal year t, month m, weights `w_m`, annual revenue `R_t`, annual margin `M_t`, annual reference value `r_t`; latent intra-year Gaussian vectors `η_t` (revenue), `ε_t` (margin), `ζ_t` (rate), independent of the annual draws and (by default) across fiscal years.

**Revenue shares — two candidates (TD8).**
- **R-A, multiplicative normalised:** `s_{t,m} = w_m e^{η_{t,m}} / Σ_j w_j e^{η_{t,j}}`, `rev_{t,m} = R_t s_{t,m}`. Annual sum exact, positivity guaranteed, `w_m = 0` stays 0. **Correction of revision 0:** the latent η has mean zero, but the **realised shares are not conditionally unbiased** — in general `E[s_{t,m}] ≠ w_m` (normalised lognormal shares are pulled toward equal shares when weights are unequal, more so as volatility grows). A latent-offset correction (per-month offsets solved numerically so that `E[s_m] = w_m`) is possible but approximate; otherwise the bias is reported.
- **R-B, additive projection with hard constraints:** `s_t = w + P ε_t`, with P the projection onto `{Σ_m x_m = 0}` (zero-weight months excluded), then the constrained projection below to keep `s_{t,m} ≥ 0`. The conditional mean is exactly `w_m` while constraints do not bind; binding distorts it (reported).
- Recommendation: **R-B with constrained projection**; R-A acceptable only with the bias reported. Owner decides before T3.

**Latent versus realised moments.** Analyst parameters (intra-year volatility, within-year persistence `φ_I`, cross-factor correlation `C_I`) describe the **latent** process. After projection the covariance is `P Σ_I Pᵀ`: singular (one degree of freedom per factor per year removed), with unequal month variances (edge months differ) and a realised within-year autocorrelation different from `φ_I`. Realised means, variances, autocorrelations and cross-correlations are **reported by diagnostics, not asserted**. Intra-year volatility is never obtained by scaling annual volatility (TD9).

**Year boundaries (TD10).** Default: each fiscal year's latent vector is independent, so December→January deviations are uncorrelated although annual shocks are persistent; disclosed. Alternative: carry the latent state across years before projection.

**Zero revenue and zero weights.** `w_m = 0` → revenue 0 in that month on every path; the month is excluded from projections. `R_t = 0` → all months 0 and margin deviations are not applied. Zero-revenue months are excluded from the revenue-weighted margin constraint.

**Margin.** `margin_{t,m} = M_t + d_m + δ_{t,m}` with an optional deterministic seasonal profile `d` and stochastic `δ`; on **each path**, `d + δ` is re-projected so that `Σ_m rev_{t,m}(d_m + δ_{t,m}) = 0` using the path's realised revenue, giving `Σ_m EBITDA_{t,m} = M_t R_t` exactly.

**Explicit monthly forecasts** (analyst chooses per variable): (a) **deterministic anchors** — the forecast defines the expected shape (`w_m = forecast_m / Σ forecast`) and any intra-year component perturbs it; (b) **fixed realised values** — zero intra-year dispersion for that variable (the annual shock still scales it). Never both silently.

**Reference-rate aggregate (TD39).** The annual path value `r_t` is defined as the **day-weighted** average of the daily reference value over the fiscal year (recommended; interest accrues by day), or the simple monthly average; the chosen aggregate is preserved exactly (`Σ_m days_m ρ_{t,m} = 0`, or `Σ_m ρ_{t,m} = 0`). With zero intra-year volatility both coincide. For stub years the aggregate is over the full fiscal year (4.4).

**Bounds (TD11 — flagged; owner decision before T3).** Revision 0's "soft monthly bounds" would silently soften the existing **hard** annual clipping of margin and rate and is **withdrawn**. Revised proposal:
- **Hard domain constraints**, always enforced exactly: revenue ≥ 0; monthly margin within the configured hard margin bounds; monthly reference value within the configured hard rate bounds.
- **Analyst nominal bands** (optional): narrower bands used only as diagnostics (exceedance counts), never enforced.
- **Enforcement by constrained projection:** the intra-year vector closest in weighted least squares to the drawn one that satisfies the exact annual aggregate and the hard bounds. It is feasible whenever the annual value lies within the hard bounds, which annual clipping guarantees; computed by a bounded, deterministic clip-and-redistribute iteration. Binding frequency and induced distortion are reported.
- **Not allowed:** rejecting and redrawing paths (breaks stream reproducibility and conditions the distribution).
- Alternative for the owner: no intra-year dispersion for margin and rate in the first stochastic release (revenue only).

**Seasonality × shocks.** Seasonality is deterministic; shocks never modify `w`. A low-season month with a negative intra-year shock creates the trough annual models cannot see (T9).

### 5.4 Why not scale annual parameters

If monthly logs followed AR(1) with `φ`, annual aggregates would follow an ARMA-type process whose annual autocorrelation is not `φ^12`; matching an analyst's annual volatility and persistence would require solving for monthly parameters, and the solution need not exist or be unique. `σ_A/√12` ignores persistence. S3/S4 keeps the annual statistics on stream 0 and adds parameters for a different quantity.

### 5.5 Pairing and reproducibility

- The subannual path set stores the annual arrays (identical to the parent V04 set, verified by fingerprint), the intra-year arrays, weights, calendar, intra-year settings and lineage. All contractual alternatives are evaluated on **the saved arrays** (common random numbers).
- Regeneration from the seed is guaranteed only within the same supported environment (Python and NumPy versions recorded); cross-platform bit-identical regeneration is **not** promised, and pairing never relies on regeneration.
- **Pairing rule (TD25):** paired comparison or attribution requires the same subannual path-set fingerprint, calendar, grid and time-methodology version. Different resolutions are refused; an annual-legacy and a subannual result may appear together only in a labelled **resolution reconciliation report**, never as an incremental credit-risk comparison.

### 5.6 Required stochastic tests (T3)

Annual aggregation exact for every path and year, including stub fiscal years; zero intra-year volatility reproduces deterministic allocation exactly; extreme cases (anchors at the hard bounds, very large intra-year volatility, zero weights, zero revenue) stay feasible and exact; latent versus realised moments and correlations reported; streams 0–2 byte-identical to the parent set; **no information leakage** — perturbing a future month's realised values while keeping annual totals fixed leaves every earlier event and decision unchanged.

## 6. Contractual debt mechanics

Each term is *contractual*, an *explicitly accepted analyst convention* (disclosed in `conventions_in_force`), or *unsupported* (refused).

| Mechanic | Date-aware treatment | If missing |
|---|---|---|
| Accrual vs payment | Daily accrual (3.5) on the balance outstanding; payment on payment dates; accrued-unpaid interest a separate line, never added to principal unless the contract capitalises it | — |
| Balance changes inside a period | Accrual over segments between balance-change dates (legitimate difference from legacy: T1 9.99 vs 10.80) | — |
| Floating reference rate | One reference path per run; observation per 3.5 item 7; no term structure (TD12) | Reset convention: accepted convention (in advance) or refusal |
| Floor | `max(ref, floor) + spread`, on the reference rate | — |
| Day count | Contract term with exact variant (3.5 item 4) | Accepted convention (recommended ACT/360) or refusal (TD13) |
| Frequencies, roll and stub rules | From the contract via the scheduler (3.5 item 5) | Refusal or accepted convention |
| Revolver | Draw on the date an obligation requires it (P5), within availability from released observations, plus a disclosed month-end minimum-cash restoration policy (TD27); repay from cash above minimum | Convention explicitly accepted |
| Commitment fees | Daily on `commitment − drawn`; paid on fee dates | — |
| Cash sweep | Contract-stated sweep date (TD28), from a measurement snapshot | Refusal |
| Maturity | Exact date; principal due at P4, paid at P6 | — |
| Refinancing / replacement | At maturity date, capacity on **released** LTM only (TD26); F3/F4/F5/F7 unchanged and open | Missing history → 4.5 |
| Partial funding shortfalls | Existing `partial_closing` / `all_or_nothing`, dated | — |
| Scheduled PIK | Daily accrual into an **accrued-PIK** line; moves to principal only at capitalisation (contract date, or accepted convention = interest payment dates; TD29). Claims never count the same PIK twice | — |

**PIK policies K1–K7 (not implemented, not authorised).** Hooks only: K1 ordering of draw vs capitalisation as data in the phase table; K2 a second balance line; K3 per-period decision records (schema addition later); K4 election events resolved by an explicit policy source; K5 the observation channel (7.4); K6 the P6(a) interest class; K7 tax-deduction timing as an input to the annual tax calculation. Unsupported policies stay refused.

## 7. Contractual event scheduling and priority

### 7.1 Event catalogue

| # | Event | Date | Preconditions | Reads | Modifies | Authority | Phase |
|---|---|---|---|---|---|---|---|
| 1 | Loan funding | funding date | facility open | — | principal, cash | contract | P1 |
| 2 | Accrual close (interest, fee, PIK) | period end E | facility open | balance segments, observed rate | accrued lines | contract | P3 |
| 3 | Interest and fee payment | payment date | accrued > 0 | accrued, live cash | accrued, cash, unpaid line | contract | P6(a) |
| 4 | Principal payment | instalment date | amount > 0 | live cash | principal, cash | contract | P6(b) |
| 5 | Revolver draw | when P4 obligations or the min-cash policy require | availability > 0 | live cash, obligations, released availability | revolver, cash | contract + TD27 | P5 |
| 6 | Revolver repayment | after payments | cash > minimum | live cash | revolver, cash | contract | P6(d) |
| 7 | Cash sweep | sweep date | sweep % > 0 | measurement snapshot | principal, cash | contract | P4 amount, P6(c) |
| 8 | Observation (statement snapshot) | measurement date | — | ledger and operating state | immutable snapshot | contract metric | P9 |
| 9 | Covenant test (V0.7) | test date | snapshot released | released snapshots only | test record | contract | timing fixture only |
| 10 | Notice | contractual deadline (computed) and actual delivery (input) | breach recorded | test record | notice record | contract | — |
| 11 | Cure-period start | per contract | breach / actual notice | — | cure window | contract | — |
| 12 | Cure-period expiry | start + period | window open | cure records | cure outcome | contract | — |
| 13 | Amendment effectiveness | effective date | V0.8 | — | active contract version | amendment | P0 |
| 14 | Maturity | maturity date | facility open | balances, accrued | principal due | contract | P4 |
| 15 | Refinancing | maturity date | maturity, market open | released LTM, debt | new facility, proceeds | scenario + F3/F5/F7 | P5 |
| 16 | Payment / maturity default | first date an obligation stays unpaid | P4 obligation unpaid after P6 | obligations, payments | default state, claims | proxy definition (9.1) | P8 |
| 17 | Recovery | default date + delay | default | claims, valuation | recovery receipts | F6 conventions | dated, after default |

Audit record per event: id, kind, date, phase, ledger period, contract-version fingerprint, facility, tie-break key and its source (`contract` / `analyst_convention`), snapshots read with their measurement and availability dates, state before and after, cash and balance effects, reason codes.

### 7.2 Executable phase order within a date (TD18)

Each phase reads only outputs of earlier phases on the same date, live ledger state, and released snapshots.

| Phase | Work |
|---|---|
| P0 | Contract-version effectiveness (reserved for V0.8; no-op) |
| P1 | Loan funding at closing / scheduled funding |
| P2 | Operating-flow recognition for elapsed days (day-weighted, TD15) → live cash |
| P3 | Accrual close for each facility whose interest, fee or PIK period ends this date |
| P4 | **Obligations for all facilities**: taxes (fiscal year-end only), fees, cash interest, scheduled principal, maturity principal, PIK capitalisation amounts, sweep amounts. Fixed here |
| P5 | **Funding sources**: refinancing proceeds for maturing facilities (released LTM only), then revolver draws needed for P4 obligations and the month-end minimum-cash policy, within availability |
| P6 | **Payments**: (0) taxes; (a) fees and cash interest of all facilities (Q6: interest before principal); (b) scheduled and maturity principal; (c) sweeps; (d) voluntary revolver repayment from cash above minimum. Within a class by repayment priority; on a shortfall pro rata within equal rank (the legacy rule, made explicit and tested in T4a) |
| P7 | PIK capitalisation (accrued PIK → principal) |
| P8 | **Default checks**: any P4 obligation unpaid → payment default (maturity default for maturity principal), dated this date. Cash below minimum → warning. Operating cash deficit → 9.2 |
| P9 | End-of-day observation snapshots (measurement date = this date) |

Ties within a phase: (contract sequence, repayment priority, facility id) — **never** the input listing order.

**Contract-specified order versus convention.** The phase table is the default **analyst convention** and must be explicitly accepted unless the contract specifies an order; a contract `event_order` term overrides it and is fingerprinted. Every result lists `conventions_in_force`.

**Material unknown order.** Where swapping two events on the same date could change an outcome (a draw vs the payment it funds — T14a; a measurement vs a same-day principal payment — T14b; sweep vs maturity cash; PIK capitalisation vs a draw on limited commitment, K1) and the contract is silent, the run either (i) uses the accepted convention and discloses sensitivity, or (ii) refuses. The diagnostic permutes **only feasible orders** (consistent with the DAG's data dependencies: an obligation is computed before it is funded or paid; payments precede default checks) and reports each group `ordering_sensitive`, `ordering_insensitive` or `ordering_unassessed` (too large to permute). It discloses; it does not decide.

### 7.3 Legacy phase map

The annual engine's sequence (charges on opening balances; taxes; draws; payment test with interest before principal; PIK at year-end; sweep; maturities and refinancing after the sweep; recovery) differs from 7.2 (maturity and refinancing in P4/P5 before payments). The annual-equivalent configuration therefore uses a **legacy phase map** reproducing the legacy order exactly — a validation configuration only (10.1).

### 7.4 No look-ahead: live ledger versus reported statements

- **Live ledger channel:** cash, balances, accrued amounts, scheduled obligations and revolver availability computed from live balances, current through the current phase of the current date.
- **Reported-statement channel:** EBITDA, LTM measures, leverage, coverage, excess cash flow — only through **snapshots** carrying measurement date, availability date (measurement date + reporting lag; contract term or explicitly accepted convention) and release phase (P0 of the availability date). An event reads only snapshots released on or before its own (date, phase); otherwise `not_yet_available`.
- The event engine never reads annual totals, future months' realised values or forecasts of future periods; it reads realised operating flows to date. A draw is sized from live cash and P4 obligations only.
- Validation: a mutation reading current statements instead of released snapshots must fail T7, T8 and T13; plus the leakage test of 5.6.

## 8. Covenant readiness (data and timing only; no covenant logic)

| Concept | Meaning | Where |
|---|---|---|
| Measurement date | Date the measured quantities refer to | snapshot |
| Availability date | When the numbers can be known (reporting lag) | snapshot |
| Testing date | Date the agreement tests | covenant term, scheduler |
| Breach identification | Test result = failure | test record |
| **Notice: contractual deadline** | Latest permitted notice date (computed) | scheduler |
| **Notice: actual delivery** | When notice is actually delivered — an analyst/policy input, `unknown` by default, never assumed equal to the deadline | input |
| Cure deadline | Per contract, from breach or from actual notice | scheduler |
| Rights becoming available | After uncured expiry | rights record |
| Exercise | Never automatic; V0.8 policy | — |
| Payment default | Separate, cash-based | 9.1 |

**A covenant breach never becomes a payment default.** Business-day notice or cure periods are refused or partial (3.5 item 8). T13 and T14b are **timing fixtures**: they test dates, availability and ordering, not covenant logic, which remains V0.7.

## 9. Default, recovery and investment timing

### 9.1 Dated default events (TD19)

- **Payment default (proxy):** the first date on which a P4 obligation remains unpaid after P6, with **no grace period**. This is a model proxy, not a legal determination. A contract stating a grace period is **unsupported** until V0.7 (refused or labelled partial). No acceleration is assumed or presented as legal fact.
- **Maturity default:** maturity date with unfunded maturity principal after refinancing and draws.
- Outcome fields: `default_date`, `default_period_index`, derived `default_fiscal_year` (so annual aggregation continues), `first_missed_obligation`, `lender_original_exit_date`, `lender_replacement_entry_date`. The V0.5 distinctions — **borrower default**, **lender exposure at default**, **lender loss-positive** — are preserved; zero-EAD borrower defaults stay in PD.

### 9.2 Cash deficits and warnings (TD35)

- Cash below minimum → **warning**, not default.
- Operating outflows exceeding available cash between payment dates → **operating cash deficit**. Recommended: live cash recorded as negative with an `operating_cash_deficit` flag (an unfunded deficit is a disclosed model artefact); no default unless a due obligation is unpaid; nothing is paid from negative cash. Alternative: treat a deficit as a default trigger. Decision before tranche II.

### 9.3 Claims and recovery (TD20, TD21, TD40)

- **Claim basis (explicit model assumption, TD20):** principal including capitalised PIK + accrued-not-capitalised PIK + accrued unpaid cash interest + accrued unpaid fees, each **through the default date** under 3.5. Capitalised PIK leaves the accrued line at P7, so nothing is counted twice. Labelled an analyst model assumption, not the legal claim.
- **All-facility timing (TD40):** on a borrower default, every facility's claim is measured at the same default date and all facilities share one recovery date — a disclosed modelling convention, not an assumption about cross-default or acceleration law.
- **Valuation basis (TD21):** last **released** LTM EBITDA at the default date (4.5 hierarchy if history is insufficient; otherwise refusal — T8c). Recovery waterfall unchanged.
- **Nominal recovery is capped at total claims;** value above total claims goes to equity, never to lenders.

### 9.4 Recovery timing and discounting (TD22, TD37)

- Recovery date = default date + analyst delay (F6). Nominal EL stays primary; PV economic loss optional.
- **Horizon:** a default inside the horizon is counted; its modelled recovery receipts after the horizon are **retained and dated**. This is not time-censoring of an observed default.
- **Discount year fraction (TD37):** ACT/365 Fixed between dates, independent of any loan's day count; leap days counted as actual days; horizon boundaries do not affect it. Discounting reported from the default date and from the analysis (closing) date at the fixed F6 rate (T8d).

### 9.5 Lender cash-flow ledger (TD30)

Per facility and lender share, a sparse dated ledger (funding, draws, interest and fees received, principal received, replacement funding, recovery receipts), built on request. No IRR in this milestone.

## 10. Backward compatibility and versioning

### 10.1 Choice

| Option | Assessment |
|---|---|
| Separate execution mode | **Recommended primary.** Legacy outputs untouched |
| Replace the annual engine | Rejected |
| Common grid with annual as special case | **Recommended as a validation device** |

**Annual-equivalent configuration (validation only).** One 12-month ledger period per fiscal year; closing at fiscal-year start; opening-balance accrual; year-end payments; the **legacy phase map** (7.3); annual taxes with legacy deductions; PIK capitalised at year-end; refinancing capacity on the **same year's full-year EBITDA** and recovery on **default-year EBITDA** (legacy semantics — look-ahead in subannual terms, allowed only inside this configuration); defaults dated at fiscal year-end. It must never compare released LTM with future full-year EBITDA. Staging (TD24): **T4a** term-loan-only structures; **T4b** full debt mechanics (revolver, sweep, maturity, refinancing, replacement, PIK); **T5/T6** outcomes, recovery and risk aggregation. Legitimate differences of the subannual configuration are reported separately (10.2).

### 10.2 Three kinds of agreement

1. **Exact legacy compatibility:** unchanged code path, byte-identical outputs, all 436 tests.
2. **Reconciliation across resolutions:** same annual shocks (lineage); pre-financing annual operating flows reconcile exactly. Taxes and NOL reconcile **only when financing deductions are identical**; when debt timing differs, tax differences are legitimate and are explained, not asserted equal.
3. **Legitimate differences:** actual-balance interest, intra-year defaults, dated maturities, accrued claims, released-LTM valuation — reported in the resolution reconciliation report, never as contractual comparisons.

### 10.3 Version changes (proposed; none made)

| Artifact | Current | Proposed |
|---|---|---|
| Economic inputs | schema 0.3 | optional `time_grid` block; absent = legacy, not filled in, fingerprints unchanged |
| Contract schema | `V042-CONTRACT-1`, `V05-CONTRACT-2` | `V065-CONTRACT-3` (dates, day-count variant, frequencies, roll/stub rules, reset convention, `event_order`); upgrading existing contracts only through a separately approved operation (the V042→V05 limitation remains) |
| Paths | `V04-PATHS-1` | `V065-PATHS-1` (annual arrays identical + stream-3 intra-year arrays + lineage) |
| Engine | `MODEL_VERSION 0.3` | new subannual engine identifier; legacy stays `0.3` |
| Outcomes | `V05-OUTCOMES-1` | `V065-OUTCOMES-1` (dated fields) |
| Risk | `V05-RISK-1` | `V065-RISK-1` (same estimators; dated buckets) |
| Comparison | `V06-COMPARISON-1` | `V065-COMPARISON-1` (time-resolution basis, TD25) |

### 10.4 Migration

Saved contracts remain valid; time terms are added by typed change requests (new immutable version). Path sets are never mutated; `extend_path_set` creates a new set with lineage. Outcome files are re-evaluated, not migrated; loaders refuse mixing formats.

## 11. Performance and computational architecture

### 11.1 Measured

Environment: 2 CPU cores, Python 3.13. `docs/BENCHMARKS.md`: **0.67 ms/path** at 7 years (6.7 s per 10,000 paths per structure). Step-cost proxy measured during this design (deterministic annual engine at longer horizons; not a subannual benchmark): about **0.07 ms per annual step** (0.087 ms at 7 steps, 0.069 at 28, 0.068 at 50).

### 11.2 Estimates (not measurements)

Cost ∝ steps × 0.07 ms × an assumed 1.5–3× scheduler/event overhead.

| Per structure, 10,000 paths | Steps | Per path | Total |
|---|---|---|---|
| Annual legacy, 7 y | 7 | 0.67 ms | 6.7 s (**measured**) |
| Quarterly, 7 y | 28 | 2.9–5.9 ms | 29–59 s |
| Monthly, 7 y | 84 | 8.8–17.6 ms | 88–176 s |
| Quarterly, 10 y | 40 | 4.2–8.4 ms | 42–84 s |
| Monthly, 10 y | 120 | 12.6–25.2 ms | 126–252 s |

Six-group Shapley (64 subset evaluations), monthly 7 y: 64 × (88–176 s) ≈ **94–188 min** single-core before caching; a 3-group attribution (8 subsets) 12–23 min.

### 11.3 Bottlenecks

Pure-Python per-step bookkeeping (≈ 60 % of the existing engine), reconciliation (≈ 10 %), per-step row construction, event resolution, audit serialisation.

### 11.4 Mitigations

| Mitigation | Recommendation |
|---|---|
| **Economic cache**: pre-financing operating flows and pre-financing taxable-income components per path set | Yes. **Realised taxes, NOL and anything after financing are never cached across structures** (4.1) |
| **Schedule cache** keyed by contract fingerprint + calendar/grid + closing date + horizon + accepted conventions; deterministic scheduled events only | Yes |
| Calculation separated from audit serialisation (audit by deterministic single-path re-run) | Yes; audit on/off gives identical financial numbers |
| Batch evaluation of structures on shared cached flows | Yes |
| Vectorise operating flows; keep the debt state machine scalar and exact | Yes |
| Deterministic parallelism (fixed contiguous chunks, results in path-id order) | Yes, after validation; bit-identical for 1, 2, 4 workers **within one supported environment** |
| Path-prefix reuse across Shapley subsets | Not now (needs a correctness proof) |
| Coarser grid or fewer paths for screening | Only as an explicitly labelled screening run that passes the adequacy gate |
| Compiled extensions / numba | Not proposed (new dependency) |

### 11.5 Memory (estimates, to be measured)

Economic cache: 10,000 × 84 months × ~10 fields × 8 B ≈ 67 MB (7 y monthly), ≈ 96 MB (10 y). Intra-year arrays ≈ 20 MB. A retained per-path monthly trace ≈ 20 KB/path (≈ 200 MB per 10,000 paths), so traces are opt-in. **Shapley:** an outcome set with dated facility fields is estimated at 5–15 MB per 10,000 paths; up to 64 retained sets ≈ 0.3–1 GB, so attribution should retain only the per-path quantities it needs. Measured peak memory, including the 64-set case, is a T7 acceptance item.

### 11.6 Acceptance targets (targets, not guarantees)

Every measurement reports hardware, Python and NumPy versions, repetitions and run-to-run spread.
1. Legacy mode: no code-path change; runtime measured before and after and reported against the measured run-to-run spread (no "+0 %" claim).
2. Quarterly ledger ≤ 60 s and monthly ≤ 180 s per structure (single process; 10,000 paths, 7 years, three facilities).
3. Parallel results bit-identical for 1, 2, 4 workers in the same environment.
4. Six-group monthly Shapley ≤ 100 min on two workers with caches.
5. Audit on/off: identical financial numbers.
6. Measured peak memory reported, including 64 cached subset evaluations.

A missed target leads to reporting and optimisation, never to relaxed validation.

## 12. Financial reference cases

`docs/V065_FINANCIAL_REFERENCE_CASES.md` (revision 1): T1–T14 with dates, conventions, expected values, validation criteria and must-fail tests, plus sub-cases T5b/T5c (seasonal stub, stub NOL), T7c and T8c (missing-history refusal and fallback), T8d (dated discounting) and T11b (why instalments are deferred). Every number was recomputed by script.

## 13. Owner methodology decisions

**Only 13.1 needs approval now (tranche I).** 13.2 and 13.3 stay open until the tranche that needs them; approving tranche I decides none of them.

### 13.1 Required before tranche I (T0–T2)

| ID | Question | Alternatives | Recommended | Rationale | Implication | Limitation | Blocks |
|---|---|---|---|---|---|---|---|
| TD1 | Ledger frequency | quarterly; monthly; configurable with gate; variable | **Configurable 1/3/6/12, default monthly**, coarser only if adequacy verified | Monthly captures monthly interest and intra-quarter troughs | Grid abstraction | ≈ 12× annual cost | T0 |
| TD2 | Exact-date events | grid only; dated scheduler; fully event-driven | **Dated scheduler on the ledger** (direction; implemented in T4a) | Dated maturities, deadlines, lags | Calendar and schedule types in T0/T1 | No business days | T0 |
| TD3 | Grid adequacy | silent coarse run; refuse; accepted partial | **Fail-closed over all material clocks including operating granularity; explicitly accepted partial scope only** | Never approximate silently | Gate in T1 | Some contracts need monthly grids | T1 |
| TD4 | Default allocation | 1/12; day-weighted; revenue-proportional | **Day-weighted for flows; capex and other costs uniform by day; stocks carried** | Reconciles stubs and month lengths | T2 | Real seasonality needs input | T2 |
| TD5 | Seasonality input | monthly weights; quarterly weights; explicit forecasts | All three; explicit forecasts reconcile and declare anchor vs fixed | Expressiveness without changing annual numbers | Schema block | Input upkeep | T2 |
| TD6 | Conflicting inputs | rescale; reject | **Reject (1e-9)** | Silent rescaling hides errors | Validation | — | T2 |
| TD7 | History for trailing measures | none; required; contract rule; analyst LTM | None for allocation-only runs; **required where a trailing measure is read**, at the needed granularity; no silent annualisation | Prevents invented history | TTM rules in T2 | Some runs refused | T2 |
| TD13 | Day count | contract; accepted convention; refuse | **Contract term with exact variant (ACT/360, ACT/365F, 30E/360 ISDA, 30/360 Bond Basis); missing → explicitly accepted convention (recommended ACT/360) or refusal** | Day count moves interest (T2: +1.4 %) | T0 functions, T1 schema | — | T0/T1 |
| TD16 | Tax payment timing | year-end; YTD instalments; analyst schedule | **Year-end single payment only**; instalments deferred (need an overpayment credit/receivable policy — T11b) | Preserves F1 and legacy timing | T2 | Lumpy year-end drain | T2 |
| TD17 | NOL within a year | per-period cap; annual | **Annual determination; intra-year losses net within the fiscal year** | F1 is annual | T2 | — | T2 |
| TD23 | Calendar | business days; calendar days | **Calendar days, half-open periods, no holiday calendar; business-day mechanics refused or labelled partial, never reported as exact** | Avoids false precision | T0 | Business-day contracts not executable | T0 |
| TD24 | Legacy compatibility | replace; separate; both | **Separate unchanged legacy mode + annual-equivalent validation configuration with legacy semantics, staged T4a / T4b / T5–T6** | Zero regression risk, strong validation | Two code paths | Maintenance | T0 |
| TD33 | Stub fiscal years | day-weighted; month-based; none | **Owned monthly weights incl. partial-month share (no extra day fraction); F1 unchanged on actual stub taxable income, no second proration** | Avoids double reduction | T2 | — | T2 |
| TD34 | Accrual interval / day boundary | `[S, E)`; through payment date | **`[S, E)`, payment on E; funding day accrues, repayment day does not**; alternative only as contract term or whole-run accepted convention | No day missed or doubled | T0 | Must match the contract | T0 |
| TD36 | Missing-history hierarchy | refuse; fallback; zero | **History → contract rule → explicitly accepted labelled fallback → refusal; never zero or survival** | Honest handling | T2 (TTM); used by T4b/T5 | Some runs refused | T2 |
| TD38 | Stub conventions for NOL vintages and last stubs | stub = vintage year or not; provision or none | **Stub fiscal year counts as one vintage year (accepted, disclosed); last stub: labelled horizon tax provision, not paid inside the horizon** | Jurisdiction-specific; must be explicit | T2 | — | T2 |

### 13.2 Deferred to tranche II (T3, T4a, T4b) — flagged material choices

| ID | Question | Recommended (confirm before the block) | Blocks |
|---|---|---|---|
| TD8 | Intra-year architecture and revenue-share construction | Stream 0 unchanged + optional zero-aggregate stream-3 component, default zero; **R-B constrained projection** (R-A only with reported bias); full spec 5.3 | T3 |
| TD9 | Intra-year volatility | Separate analyst inputs; never scaled from annual | T3 |
| TD10 | Within-year persistence, correlation, year boundary | Separate latent `φ_I`; `C_I` defaults to annual matrix (disclosed); independent across years; realised moments reported | T3 |
| **TD11** | **Bounds (flagged)** | **Hard constraints enforced exactly by constrained projection; optional bands diagnostic only; no redraws.** Revision-0 soft bounds withdrawn | T3 |
| TD12 | Reset convention, term structure | Single reference path; in advance as accepted convention; arrears only causally | T4a |
| TD14 | Interest on actual balances | Actual balance segments | T4a |
| TD15 | Intra-month operating cash timing | Day-weighted recognition up to the event date | T4a |
| TD18 | Same-date order | Phase DAG (7.2) as accepted convention, overridable by contract; feasible-order sensitivity or refusal | T4a |
| TD19 | Default timing | No-grace missed-payment proxy; grace unsupported; no acceleration assumption | T4a |
| TD26 | Refinancing capacity | Released LTM only; F3/F4/F5/F7 still open | T4b |
| TD27 | Revolver draw timing | On the obligation date within availability + disclosed month-end min-cash policy | T4b |
| TD28 | Sweep timing | Contract-stated date; missing → refusal | T4b |
| TD29 | PIK capitalisation date | Contract date or accepted convention (payment dates); K1–K7 open | T4a |
| TD35 | Operating cash deficits | Negative cash flagged, not a default; nothing paid from negative cash | T4a |
| TD39 | Annual reference-rate aggregate | Day-weighted average preserved exactly | T3 |

### 13.3 Deferred to tranche III (T5, T6, T7)

| ID | Question | Recommended (confirm before the block) | Blocks |
|---|---|---|---|
| TD20 | Claim basis | Principal incl. capitalised PIK + accrued PIK + accrued unpaid interest and fees through the default date; labelled model assumption | T5 |
| TD21 | Recovery valuation EBITDA | Last released LTM at default; missing history per TD36 | T5 |
| TD22 | Dated recovery and horizon | Default date + delay; post-horizon receipts retained and dated | T5 |
| TD25 | Cross-resolution comparison | Refuse paired comparison/attribution; labelled reconciliation report only | T6 |
| TD30 | Lender cash-flow ledger | Sparse, dated, on request; no IRR | T5 |
| TD31 | Parallelism | Deterministic, bit-identical across worker counts within one environment | T7 |
| TD32 | Audit traces | On request; identical financial results | T7 |
| TD37 | Discount year fraction | ACT/365F between dates, independent of loan day count | T5 |
| TD40 | All-facility default timing | One default and one recovery date for all facilities (disclosed convention, not legal fact) | T5 |

### 13.4 Routine software choices (no owner decision)

Module and class names; JSON layout of the time block; calendar caching; chunk sizes; `datetime.date`; event-id format; test organisation; internal row format; audit file names.

### 13.5 Still open, outside this milestone

F3, F4, F5, F7 and K1–K7 (only timing hooks designed). Covenants, interventions, amendments, IRR, AI ingestion and dashboards are out of scope.

## 14. Remaining uncertainties

1. Realised intra-year moments and the frequency of binding hard bounds are known only after T3 diagnostics.
2. Performance numbers are estimates from a step-cost proxy and an assumed overhead; memory for 64 Shapley subsets is estimated only.
3. No business-day or holiday calendar.
4. A single reference-rate path, no term structure.
5. Stub-year vintage counting and the last-stub tax provision are conventions that may not match a given jurisdiction.
6. Same-date order can be disclosed but not resolved when an agreement is silent.
7. No data exists to calibrate any intra-year parameter.
8. The no-grace payment-default proxy and all-facility default timing are model conventions, not legal determinations.

## 15. Review cycle 1 — findings and changes

| Finding (comment 7679343102) | Change |
|---|---|
| 1. TD33/F1 stub tax | 4.4 rewritten: F1 cap on actual stub taxable income without second proration (T5c); vintages, opening NOL, first/last stubs, fiscal vs investment year explicit; seasonal owned weights including partial month without the day fraction (T5b); TD33, TD38 |
| 2. TD16/17 tax timing and caching | Year-end payment only; instalments removed from T2 and shown to need an overpayment policy (T11b); taxes recognised as financing-dependent; cache limited to pre-financing inputs (4.1, 11.4); T2 uses supplied financing deductions; tax reconciliation across resolutions limited to identical deductions (10.2) |
| 3. Temporal semantics and event order | New 3.5 (accrual interval, exact day-count variants, roll/EOM/stub rules, settlement vs accrual, causal arrears, business days refused, accepted conventions); fail-closed adequacy over all clocks (3.4); live vs reported channels (7.4); executable phase DAG with maturity/refinancing, multiple facilities, fees and taxes (7.2); feasible-order sensitivity; notice actual vs deadline (8); T13/T14b labelled timing fixtures |
| 4. Default and recovery | Missing-history hierarchy and refusal (4.5, TD36); no-grace proxy, grace unsupported (9.1); deficits vs warnings (9.2, TD35); claim basis without PIK double count, all-facility timing, recovery capped at claims (9.3, TD40); post-horizon receipts retained; ACT/365F discount fraction (9.4, TD37); T7c, T8c, T8d |
| 5. Stochastic specification | 5.3 rewritten: realised-share bias acknowledged, R-A vs R-B, latent vs realised moments, year boundary, zero weights/revenue, margin re-projection, anchors vs fixed values, rate aggregate (TD39), hard bounds by constrained projection (TD11 flagged); tests 5.6; pairing on saved arrays, no cross-platform regeneration promise (5.5) |
| 6. Integration and performance | Annual-equivalent configuration with explicit legacy semantics and phase map (7.3, 10.1), staged T4a / T4b / T5–T6; one canonical branch per tranche; T2→T3 sequential; V0.7 after tranche III (implementation proposal); schedule-cache key and deterministic vs path-dependent events (3.4); no "+0 %" claim, tolerance/environment reporting, measured memory including 64 sets (11.5–11.6); determinism within one environment |
