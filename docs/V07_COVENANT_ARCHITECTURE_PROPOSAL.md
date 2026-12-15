# V0.7 — Executable covenant architecture proposal

Status: **proposal for independent review and owner decisions. Nothing in this document is approved or implemented.** It authorizes no code. Companion documents: `docs/V07_FINANCIAL_REFERENCE_CASES.md` (cases C1–C14 and guard fixtures G1–G18) and `docs/V07_IMPLEMENTATION_PROPOSAL.md` (observational core and later tranches). Owner decisions are numbered **CD1–CD22** and consolidated in section 15; all 22 remain *proposed*.

Baseline verified at the start of this work: `main` = `5d829ed` (PR #16 merged); 843 tests (703 financial backend, 140 workspace); V0.6.5 dated engine and the analyst workspace accepted; dashboard design frozen. F3, F4, F5, F7 and K1–K7 remain open and are not touched.

## 0. Revision 1 (review of `b4788fc`, items CV-R01 to CV-R04)

| Item | What changed | Where |
|---|---|---|
| CV-R01 measurement and numerical domain | Per-metric domain rules (no obligation, zero or negative numerator/denominator, undefined, contract-stated not applicable); CD2 split into CD2a (leverage family) and CD2b (coverage family); headroom redefined as a signed margin in metric units, divided only by a positive threshold; strict equality and stated rounding; negative net debt; supported signed and capped expressions; stock versus flow windows with exact trailing sums; cash versus due versus accrued interest and principal; liquidity `max(0, effective limit − drawn)` restricted by permitted use; springing utilisation over the **commitment**, never the effective limit | §3, §6, CD1–CD3, CD9, CD18; fixtures G1–G8 |
| CV-R02 calendar and lifecycle | Each test is bound to its exact measurement date, profile, threshold and expected availability (the existing "latest released snapshot" accessor is not used); test lifecycle separated from compliance status (`AWAITING_REPORT` versus `NOT_TESTABLE`); state held in independent dimensions (applicability, determinations, episodes, clocks, overlay, rights) so nothing is overwritten; grace and cure composition (serial or concurrent) must be stated; zero-duration and grace-only rules; notice states (pending, delivered, late, missing, unknown) used only when causally available; same-day cure and expiry; rights eligible versus exercisable with explicit triggers; contractual EoD only on a contractual determination; an unsupported measurement basis is refused, and a silent contract needs an accepted analyst convention before execution | §4, §5, §6.1, CD4–CD8, CD10, CD12, CD13, CD21; fixtures G9–G15; C1, C6, C11 revised |
| CV-R03 identity and population | Known event / known non-event / unknown / censored outcome per path and output; exact denominators, dates at risk, bounds instead of a full-population estimate when outcomes are unknown; unknown row in joint tables; paired eligibility and coalition refusals for attribution; financial zero effect defined *holding all other terms constant*; immutable versioned snapshots and a separate covenant integrity fingerprint bound to path set, contract, grid, profiles, notices and conventions; corrected property statements; existing scope labels and D-WS1 preserved | §8, §9, §11, §12, CD14–CD16; fixtures G16–G18 |
| CV-R04 tranches and references | CV0–CV4 proposed as **one observational-core PR** with ordered checkpoints, subject to explicit owner authorization; cure-right *records* in the core, cash-changing scheduled cure exercise moved to a separate mode and tranche; springing and liquidity removed from the core; CV9/CV10 need later decisions and dedicated cases; C13/C14 scope clarified; precision note; decisions split into core and deferred | §7, §15; implementation proposal; C13, C14 |

## 1. Purpose, principles and non-goals

**Purpose.** Measure, on identical stochastic economic paths, how the contractual covenant package of each financing structure behaves: compliance, breach, cure, event of default, and the conditional rights a breach creates, **separately** from payment and maturity default.

Principles (each is testable; section 12):

1. **Separate categories.** Covenant breach, contractual event of default, eligibility of a right, exercise of a right, payment default, maturity default and recovery are different things (`CONTRACT_EXECUTION_ARCHITECTURE.md` §1, categories 2–7). A breach is never a payment default and never accelerates debt.
2. **No look-ahead, no retroactivity, no circularity.** A test reads only the snapshot of its own measurement date, and only once released; a determination is immutable; a consequence acts only on events strictly after the information that caused it.
3. **Nothing assumed about definitions.** EBITDA, debt, cash, coverage and liquidity differ between agreements. Every executed metric carries an explicit, analyst-confirmed *definition profile*; what cannot be represented is refused or labelled, never approximated. No generic financial convention is assumed where the contract is silent on a point that changes the result.
4. **Observation first, consequences second.** Observational monitoring leaves every cash flow, default, EAD, LGD and expected-loss figure **bit-identical**. Anything that changes cash (consequences, a scheduled cure) is a separate mode, tranche and approval.
5. **Eligibility is not exercise.** A right's eligibility is recorded; exercise needs an explicit policy and is outside V0.7 except an analyst-scheduled cure (CD10b, separate mode).
6. **Model-implied frequencies, not calibrated probabilities.** Covenant event frequencies describe the synthetic stochastic scenario assumptions; they are not ratings or default probabilities.
7. **Unknown is not "no event".** Outcomes that cannot be determined are reported as unknown or censored, with bounds; they never silently count as non-events.
8. **Fail closed, disclose partial scope.** Existing financial scope labels stay; covenant labels are additive; the workspace disclosure (D-WS1) remains for every category that is not executed.

**Non-goals (explicit).** Waivers, amendments, resets, negotiated outcomes, lender interventions (V0.8); lender IRR (V0.9); automatic acceleration, automatic equity contributions or any successful negotiation; borrowing bases, collateral eligibility and other funding mechanics not already approved; incurrence-test actions the model does not take (CD19); K1–K7 PIK and F3/F4/F5/F7; business-day calendars; restatements; any dashboard redesign; any AI or provider call from model code; legal interpretation of agreements (the analyst confirms definitions; the model only executes them).

## 2. Reconciliation with the accepted V0.6.5 architecture

Earlier documents were written for the annual engine. Where they conflict with the accepted dated engine, the accepted engine and `main` govern.

| Earlier statement | Source | Accepted reality | V0.7 treatment |
|---|---|---|---|
| "The annual engine executes only annual tests; quarterly tests and sub-annual cure periods are rejected." | `CONTRACT_EXECUTION_ARCHITECTURE.md` §2 step 5, §3; `CONTRACT_SCHEMA.md` §5 | The dated engine (`credit_engine/timing`) has exact-date P0–P9 phases, reporting snapshots with measurement and availability dates, day-weighted operating allocation and actual-balance accrual. | Covenants execute **only on the dated engine** (CD17). The legacy annual engine keeps refusing sub-annual covenants; no annual-equivalent covenant mode is created. |
| "Consequences take effect from the next period." | same §2 step 8 | There is no fixed period; events are dated. | A consequence takes effect on a **contractual effective date** (CD22), always strictly after the measurement date of the data that caused it. |
| "Covenant test follows period-end state computed in step 4." | same §2 step 5 | Snapshots are taken at P9 (end of day, after payments) and released at P0 of `measurement + lag`. `Ledger.released_snapshot(as_of)` returns the **latest** released snapshot. | Tests read the snapshot of their **own** measurement date through a new exact accessor (§4.3); the latest-snapshot accessor is not used for covenants. Snapshot content is extended (CV1) without changing any outcome. |
| "Ten-step annual event sequence." | same §2 | P0–P9 phases (TD18), ties by (contract sequence, repayment priority, facility id), never input order. | Covenant work is added as P0 sub-phases and a P9 snapshot read (§4.5). |
| "V0.7 waits for V065-TIME tranche III." | `DEVELOPMENT_QUEUE.md` V07 row | Tranche III accepted and merged (PR #14, `efccba3`). | Dependency satisfied. |
| "Grace period unsupported until V0.7." | TD19, `V065_TIME_ARCHITECTURE_PROPOSAL.md` §9.1 | Payment default is a no-grace proxy. | Unchanged. Covenant grace and cure periods are covenant clocks; they never delay or create a payment default. |
| "Covenants not executed; acknowledge `unexecuted_covenants`." | adapter, `CONTRACT_SCHEMA.md` §5 | Workspace convention D-WS1 shows covenants as information-only provisions. | Kept for every category not executed and validated (CV11). Backward compatible. |
| "F2: covenant-linked draw restrictions unsupported." | F2 decision | TD27: restricted availability executes only with explicit dated observation rules. | V0.7 provides the dated observation rules (§6); a covenant-linked draw stop exists only as the optional consequence `borrowing_block` (CV10). |
| T14: "a contract-silent same-date basis needs an accepted analyst convention before execution." | `V065_FINANCIAL_REFERENCE_CASES.md` T14 | Accepted. | Honoured: a contract-silent basis is **not executed** until the analyst accepts the convention (CD4); flagging alone is not enough. |

## 3. Covenant measurement

### 3.1 Line items (closed registry)

Everything is declarative and validated against closed registries. **No formula, expression or code from a document is ever evaluated.** A document line that does not map to the registry stays an information-only provision and is disclosed.

Each item is either a **stock** (a balance read at the end of day of the measurement date `M`) or a **flow** (an exact sum of dated ledger or operating-allocation entries over a window ending at `M`).

| Item | Kind | Exact meaning | Source |
|---|---|---|---|
| `ebitda` | flow | operating EBITDA allocated to days in the window | operating allocation (day-weighted) |
| `capex` | flow | capital expenditure allocated to the window | operating allocation |
| `taxes_paid` | flow | cash tax payments dated in the window | ledger |
| `interest_cash_paid` | flow | cash interest actually paid in the window (P6 events) | ledger |
| `interest_due` | flow | cash interest that fell due in the window, whether paid or not | ledger obligations (P4) |
| `interest_accrued` | flow | interest accrued in the window, cash and PIK, whether due or not | ledger accruals |
| `principal_scheduled_due` | flow | scheduled amortisation and maturity principal due in the window | ledger obligations |
| `principal_scheduled_paid` | flow | the paid part of the above (voluntary prepayments and sweeps excluded) | ledger |
| `funded_debt[facility set]` | stock | outstanding principal incl. capitalised PIK of the listed facilities; accrued unpaid interest excluded unless the profile includes `interest_accrued_unpaid` | ledger state at end of day `M` |
| `interest_accrued_unpaid` | stock | accrued interest not yet paid | ledger |
| `cash_unrestricted` | stock | live cash (all modelled cash is unrestricted; restricted cash is not modelled and is refused if the definition excludes it) | ledger |
| `revolver_commitment`, `revolver_drawn` | stock | per named revolver | contract, ledger |
| `revolver_effective_limit` | stock | F2 effective limit at `M` (commitment unless a modelled limit or block reduces it) | availability rules |
| `cure_ebitda` | flow | deemed EBITDA from an exercised cure (CD10b mode only) | cure records |
| `dated_analyst_input[name]` | flow or stock | analyst-supplied dated series (for example a permitted add-back), labelled | workspace input |

**Windows.** A flow window is `trailing_months n` (calendar months, `n` ∈ {3, 6, 9, 12}), `fiscal_ytd`, or `since_closing`. The window is the half-open day range `(M − n months, M]`; month subtraction is calendar (2027-06-30 − 12 months = 2026-06-30). Entries are summed exactly at their dates. A window that starts before the earliest available data is **incomplete**; it is completed only by the TD36 hierarchy (contract-stated pre-history, then an accepted analyst fallback). Otherwise the item is `undefined` (never zero, never annualised). Forward-looking or annualised measures are refused.

### 3.2 Supported expressions

A metric side is a **signed capped sum**: `Σ sign_i × min(item_i, cap_i)`, where each `cap_i` is optional and is either an absolute amount or a percentage of a named **base sum** computed from uncapped items (no recursion, no cap referencing a capped sum). A metric is either a **level** (one sum) or a **ratio** (sum / sum). Products, nested ratios, max/min beyond caps, conditional clauses and pro forma adjustments are refused.

Net debt is `funded_debt − min(cash_unrestricted, cash_cap)` where `cash_cap` is optional; net debt may be negative.

### 3.3 Metric registry and domain rules

| Metric | Numerator | Denominator | Test |
|---|---|---|---|
| `gross_leverage` | funded debt | TTM EBITDA (+ permitted adjustments) | maximum |
| `net_leverage` | net debt | TTM EBITDA | maximum |
| `interest_coverage` | TTM EBITDA | TTM `interest_cash_paid` **or** `interest_due` **or** `interest_accrued` (the profile must name one) | minimum |
| `fixed_charge_coverage` | TTM EBITDA − capex − taxes paid | TTM interest (named basis) + `principal_scheduled_due` **or** `_paid` (named) | minimum |
| `debt_service_coverage` | TTM EBITDA (or a stated signed sum) | TTM interest (named basis) + scheduled principal (named basis) | minimum |
| `minimum_liquidity` | cash + eligible undrawn availability (§6.2) | — (level) | minimum |
| `minimum_ebitda` | TTM EBITDA | — (level) | minimum |
| `defined_metric` | signed capped sum | optional signed capped sum | per contract |

**Thresholds** for ratio metrics must be finite and strictly positive; a threshold ≤ 0 on a ratio is refused at validation. Level thresholds may be any finite number.

**Evaluation order and domain classes.** For a ratio `m = N / D` the evaluator classifies before dividing (first matching row):

| Class | Condition | Leverage family (CD2a) | Coverage family (CD2b) |
|---|---|---|---|
| `undefined_input` | any item undefined | test `NOT_TESTABLE` (reason) | same |
| `contract_not_applicable` | the contract states the test does not apply in this condition | `NOT_APPLICABLE` for this test, labelled | same |
| `negative_denominator` | `D < 0` in a coverage-family or defined metric | — | refused at validation unless the contract states the outcome |
| `nonpositive_ebitda_positive_debt` | `D ≤ 0`, `N > 0` | **fail** (debt and no earnings) | — |
| `nonpositive_ebitda_nonpositive_debt` | `D ≤ 0`, `N ≤ 0` (net cash and no earnings) | **domain undefined** unless the contract states the outcome | — |
| `no_obligation` | `D = 0` because nothing was due, paid or accrued | — | **domain undefined** unless the contract states the outcome (zero interest with positive EBITDA is not a failure by default) |
| `nonpositive_numerator` | `D > 0`, `N ≤ 0` | `m ≤ 0`: **pass**, flagged `net_cash` | `m ≤ 0`: **fail** (well defined; e.g. negative EBITDA with positive interest) |
| `normal` | `D > 0`, `N > 0` | compare `m` with the threshold | compare |

`DOMAIN_UNDEFINED` is a determined test outcome that is neither compliance nor breach; it is reported like an unknown (§8) and can be resolved only by a contract-stated rule or an accepted, labelled analyst convention for that profile. Level metrics have no domain problem: any finite value is compared.

### 3.4 Comparison, equality and rounding

- The operator is the contract's: `<=`, `<` (maximum), `>=`, `>` (minimum). There is **no implicit tolerance** (CD3).
- **Rounding** is applied only when the contract states it, with the number of decimals **and** the method (`half_up`, `half_even`, `truncate`); a stated rounding without a method is refused. Rounding is applied to the metric before comparison, in decimal arithmetic; the unrounded value is kept as a diagnostic.
- Results with `|m − t| ≤ 1e-9 × max(1, |t|)` before rounding are flagged `knife_edge`; the flag never changes the result.

### 3.5 Headroom and cushions

- **Absolute headroom** (defined whenever `m` is defined): maximum test `t − m`; minimum test `m − t` (in metric units: turns, multiples or currency).
- **Relative headroom** = absolute headroom / `t`, reported only when `t > 0` (always for ratios; for levels only when the threshold is positive). The metric is never in a denominator, so negative or zero metrics cause no division and no spurious positive cushion. *Revision note:* the earlier minimum-test formula `1 − t/m` is withdrawn (it divided by the metric and gave a positive cushion for negative EBITDA).
- **Pass/fail and headroom.** Headroom > 0 ⇒ pass; headroom < 0 ⇒ fail; headroom = 0 ⇒ pass for inclusive operators and **fail** for strict ones. Headroom is computed on the compared (rounded, if stated) metric. For `nonpositive_ebitda_positive_debt` (a fail by rule) and `DOMAIN_UNDEFINED`, no headroom is reported.
- **EBITDA cushion** (leverage family, `N > 0`, `D > 0`): minimum EBITDA `N / t` and cushion `1 − (N/t)/D`, which equals the relative headroom exactly (C1). For `N ≤ 0` the cushion is `unconstrained`; for `D ≤ 0` it is not reported.
- Headroom quantiles are computed only over determined, defined tests of one profile and one threshold basis; excluded tests are counted (§8).

### 3.6 Definition profile (per covenant, analyst-confirmed)

Each executed covenant carries a profile recorded with provenance and confirmed by the analyst; it is part of the covenant identity: numerator and denominator expressions (§3.2) with facility sets, PIK and accrued-interest inclusion, cash netting and cap, interest and principal bases; windows per item; permitted adjustments with caps; operator, rounding and domain statements (§3.3–3.4); cure mechanic (§7.1); observation and test-date rules; reporting lag and its source; first test date. `metric_definition` text from the agreement stays provenance; a mismatch with the profile is a recorded issue, not an inferred formula. A covenant whose profile cannot be represented is not executed and is disclosed.

## 4. Covenant timing and the dated scheduler

### 4.1 Date taxonomy

| Concept | Rule |
|---|---|
| Measurement date `M` | end of the covenant's reporting period (the P9 end-of-day snapshot of `M`) |
| Expected availability `R = M + lag_days` | the snapshot of `M` becomes readable at P0 of `R`; `lag_days ≥ 1` (CD5) |
| Contractual test date `T` | `on_delivery` (`T = R`, default), fixed offset `M + n`, or fixed calendar date; must satisfy `T ≥ R` (else refused) |
| Breach identification `B` | the test date of a failed test (`B = T`) |
| Notice deadline `N_d` | `B + notice_days` |
| Notice delivery | an input with a state (§5.4); never assumed equal to `N_d` |
| Grace and cure periods | "within `k` days after anchor `A`" means days `A+1 … A+k`; last day `A + k`; `k = 0` means no period |
| Contractual EoD determination `D_e` | the day after the last day of the last applicable period; if no period applies, `B` itself |
| Right eligibility date | per right, by its contractual trigger (§5.5) |
| Consequence effective date `F` | contract rule (CD22); `F > M` always |

All periods are calendar days (TD23). Business-day periods are refused.

### 4.2 Scheduler and test records

A **covenant calendar** is derived once per contract and grid: for every scheduled test it fixes a **test record key** `(covenant_id, test_seq, M, R, T, profile_id, threshold)`. The threshold is selected by the schedule's key (measurement date unless the contract keys by test date, which must be stated). The calendar contains no path data and is part of the covenant identity. Tests whose `T` falls after the horizon are recorded `CENSORED(after_horizon)`.

### 4.3 Exact snapshot binding

The existing `Ledger.released_snapshot(as_of)` returns the **latest** snapshot released by `as_of`, which is not necessarily the snapshot of the test's `M`. Covenants use a new exact accessor (CV1): `snapshot_for(measurement_date=M, as_of=T)` returns the snapshot whose measurement date is exactly `M` and whose availability date is on or before `T`, or a typed absence:

| Situation | Test outcome |
|---|---|
| snapshot of `M` exists and is released by `T` | evaluate |
| a **later** snapshot is also released (late fixed test date, G9) | still evaluate the snapshot of `M`; the newer one is ignored |
| no snapshot of `M` (not on the grid, not taken) | `NOT_TESTABLE(missing_snapshot)`; never fall back to another date (G10) |
| path ended (payment or maturity default, TD19/TD40) before `T` | `CENSORED(path_ended)` |
| `T` after the horizon | `CENSORED(after_horizon)` (G11) |

The test record stores the snapshot's identity (path id, `M`, availability, snapshot content hash) so a substituted snapshot is detectable (§11).

### 4.4 Anti-look-ahead, anti-retroactivity, anti-circularity

- A test at `T` reads only its bound snapshot. Mutation tests must fail if current-day state or the latest snapshot is read.
- Determinations are **append-only and immutable**. Later information, later thresholds (V0.8 amendments) or later snapshots never rewrite an earlier determination (C12).
- Dependency graph (acyclic by construction): `ledger ≤ M` → `snapshot(M)` → `test(T ≥ R > M)` → `records` → `consequence effective F > M` → `ledger events on or after F`. A static check proves `F > M` for every consequence.
- Notice delivery and cure exercise inputs are read only on or after their own dates (§5.4); a cure never alters an already determined test.

### 4.5 Phase integration (P0–P9, TD18)

| Sub-phase | Work | Reads | Writes |
|---|---|---|---|
| P0a | contract-version effectiveness (existing, reserved) | contract | — |
| P0b | release snapshots with availability = today (existing rule, made explicit) | snapshots | released set |
| **P0c** | tests due today; clock advances; determinations; eligibility records | bound snapshots, calendar, inputs dated ≤ today | covenant records only |
| **P0d** | consequences effective today (consequence modes only) | covenant records | effective-dated term overlay |
| P1–P8 | unchanged (a scheduled cure, CD10b mode only, is a dated equity inflow at P1) | | |
| P9 | take snapshots (extended content, CV1) | live state | snapshots |

In observational mode P0d does nothing and P0c writes only covenant records, so the ledger is untouched.

**Measurement basis (CD4).** Supported bases are those that coincide with a snapshot: `end_of_day(M)` (P9 after all same-date events; recommended) and `start_of_day(M)` = `end_of_day(M − 1)`. An intermediate point inside the day (for example after P5 funding and before P6 payments, which is a valid phase order) is **not a supported measurement point**; a contract requiring it is refused, not approximated. If the contract is silent and same-date events can occur on measurement dates, the covenant is **not executed** until the analyst accepts a labelled convention (T14); the run then records `conventions_in_force` and flags `ordering_sensitive`.

## 5. Contractual state model

### 5.1 Independent dimensions (nothing is overwritten)

Per covenant instance and date, the record holds separate dimensions; later facts add records and never replace earlier ones.

| Dimension | Values |
|---|---|
| Applicability | `NOT_APPLICABLE` (outside effective window, incurrence-type, path ended) / `APPLICABLE` |
| Test lifecycle (per test record) | `SCHEDULED` (before `M`) → `AWAITING_REPORT` (`M ≤ d < T`) → determined: `PASS` / `FAIL` / `INACTIVE` (springing, CV5) / `NOT_TESTABLE(reason)` / `DOMAIN_UNDEFINED` / `CENSORED(reason)` |
| Compliance status | latest determined outcome (`COMPLIANT` after `PASS`; unchanged while the next test is `AWAITING_REPORT`); `NOT_TESTABLE` only for a test that is due and cannot be determined |
| Breach episodes | zero or more open or closed episodes, each with its own clocks (§5.3) |
| Overlay | `EARLY_WARNING` flag (lender-defined, notify-only, CD21) |
| Rights | per right: eligibility, exercisability, exercise (§5.5) |

*Revision note:* C1 previously labelled 2027-06-30 to 08-13 `NOT_TESTABLE`; the correct lifecycle is `AWAITING_REPORT` (information not yet due), which is neither compliance nor breach and is not counted as unknown.

### 5.2 Episodes

- A `FAIL` with no open episode opens an episode `(covenant_id, episode_seq, B)`.
- A later `FAIL`, `PASS`, `INACTIVE`, `NOT_TESTABLE` or `DOMAIN_UNDEFINED` while an episode is open **does not close it**. A later `PASS` closes it only if the contract states that subsequent compliance cures (`cured_by_subsequent_compliance`); springing deactivation follows CD8; a later `FAIL` is a continuing breach (recorded) unless the contract states that each failure is a separate breach.
- An episode closes only by a valid cure (CD10), a contract-stated cure-by-compliance rule, or path end (censored). After `D_e` the episode records `CONTRACTUAL_EVENT_OF_DEFAULT` and stays open until a closing event (V0.8 adds waivers).
- Episodes of different covenants are independent (C9); curing one never closes another.

### 5.3 Clocks within an episode

| Clock state | Meaning |
|---|---|
| `NOT_STARTED` | waiting for the anchor (e.g. notice) |
| `RUNNING(last_day)` | period running, last day known |
| `EXPIRED` | last day passed |
| `NOT_APPLICABLE` | period length 0 or not in the contract |
| `UNDETERMINED(reason)` | anchor depends on an unknown or contract-silent input |

- **Composition.** If both grace and cure exist, the contract must state `serial` (cure anchored on the grace last day) or `concurrent` (each anchored on its own anchor; the last applicable day is the later one). Missing → refused. Example (G12): breach 08-14, grace 10, cure 30: serial → last day 09-23, `D_e` 09-24; concurrent (both from 08-14) → last day 09-13, `D_e` 09-14.
- **Zero durations.** Grace 0 and cure 0 → `D_e = B` (C2). Grace only → `D_e` = grace last day + 1 (G13).
- **Same-day cure and expiry.** A cure exercised on the last day of the cure period is inside the window (P1 of that day, before P0c of the next); a cure on `D_e` or later is late and ineffective (G14).
- **Contractual EoD** is recorded only on `D_e` of an episode whose agreement defines the unresolved breach as an event of default. An open episode before `D_e`, or one whose clocks are `UNDETERMINED`, is **not** an EoD; its EoD status is `undetermined` (§8).

### 5.4 Notice states (causal)

A notice-delivery input is a dated fact; on day `d` the monitor knows it only if its date is ≤ `d`.

| State on day `d` | Condition | Effect on the cure clock |
|---|---|---|
| `NOT_REQUIRED` | the contract runs the clock from `B` or grace end | clock not notice-dependent |
| `PENDING` | `d ≤ N_d`, no delivery dated ≤ `d` | `NOT_STARTED` (this is known, not unknown) |
| `DELIVERED(date)` | delivery dated ≤ `d` and ≤ `N_d` | clock anchored on the delivery date |
| `LATE(date)` | delivered after `N_d` | contract's late-notice rule (e.g. clock from `N_d`, or late notice is itself a default); silent → `UNDETERMINED` |
| `MISSING` | `d > N_d`, input states no delivery | contract's missing-notice rule; silent → `UNDETERMINED` |
| `UNKNOWN` | no input supplied | `UNDETERMINED` from `N_d + 1` on |

**Bounds (CD6).** Only when the analyst accepts the labelled assumption "notice delivered within the permitted window `[B, N_d]`" does the run report the two endpoint cases as bounds; without that acceptance, or when the contract's late-notice consequence is unknown, no bounds are given (G15).

### 5.5 Rights

Each right in the registry has an explicit **trigger** (`on_failed_test`, `on_grace_expiry`, `on_eod_determination`) and an explicit **termination** (`on_episode_cure`, `none`; waivers are V0.8). There is no default trigger: a right without a stated trigger stays information-only and is disclosed.

| Record | Meaning |
|---|---|
| `eligible_since` | the trigger occurred |
| `exercisable` | `true` only if the contract states no further precondition; otherwise `undetermined` (lender instruction thresholds, acceleration notices and similar are not modelled) |
| `exercised` | always `false` in V0.7 |
| `terminated_on` | per termination rule |

Example (C6): a *draw-stop* right triggered `on_failed_test` is eligible from 08-14; an *acceleration* right triggered `on_eod_determination` is eligible only from `D_e`. The **cure right** is a borrower right with its own eligibility (§7.1).

### 5.6 Interaction with payment and maturity default

Contractual EoD and rights never terminate the path, accelerate debt, charge default interest or alter payments (CD12). A payment or maturity default ends the path (TD19, TD40): later tests are `CENSORED(path_ended)` and open episodes are closed as censored.

## 6. Springing covenants and liquidity (CV5; not in the observational core)

### 6.1 Activation

Activation conditions come from a closed registry: `revolver_utilisation_above` / `_at_or_above` (percentage), `revolver_drawn_above` / `_at_or_above` (amount), optionally `liquidity_below` / `_at_or_below`. Each must state:

- **Observation:** the bound snapshot of `M` (CD7), never live balances at `T` (C3).
- **Equality:** the operator is part of the condition; a missing statement is refused (C4b).
- **Utilisation basis:** drawn principal of the named revolvers divided by their **total commitments** at `M`. The F2 effective limit is **not** the denominator. Letters of credit are not modelled; a definition that includes them is refused.
- **Open episodes:** deactivation does not close an open episode unless the contract states cure-on-deactivation (CD8).
- `INACTIVE` is a determined test outcome, not compliance; a shadow metric may be shown as a labelled diagnostic, never as headroom.

### 6.2 Liquidity and F2 / TD27 reconciliation

**Eligible undrawn availability** at `M` = `max(0, revolver_effective_limit − revolver_drawn)` where the effective limit is `min(commitment, any modelled F2 limit)` and is 0 under an active `borrowing_block` or a modelled draw condition that would fail at `M`. It is included in liquidity only if the definition profile counts it **and** its permitted use is compatible with the definition. Inclusion is a contractual measurement; it does **not** assert that the engine could draw the amount on `M` (under TD27 draws occur only on obligation dates within verified availability).

| Approved element | V0.7 treatment |
|---|---|
| F2: commitment, effective limit, outstanding separate; lower availability never cancels or repays debt | liquidity uses the effective limit; utilisation uses the commitment; neither changes balances |
| F2: metric-based draw stops need explicit metric, observation timing and opening-period information | a covenant-linked stop exists only as `borrowing_block` (CV10) through the same bound-snapshot channel |
| F2: no borrowing base; revenue/EBITDA never replaces eligible collateral | unchanged |
| TD27: draws on obligation dates within verified availability | unchanged; same-date measurement basis per §4.5 |

## 7. Cure rights and contractual consequences

### 7.1 Equity cure: records (core) versus exercise (separate mode)

**CD10a — observational cure-right records (observational core).** For each failed test of a cure-eligible covenant: eligibility at `B` (uses so far, consecutive-use counter as the contract counts it, per-use cap, covenant eligible), the cure window (§5.3), and the **required cure amount** under the profile's cure mechanic (EBITDA deeming: `N/t − D` for leverage with `N > 0`; `t × D_cov − N` for coverage; debt repayment: `N − t × D`). Records only; no cash; bit-identical outcomes. A cure mechanic the profile does not state → required amount `not_defined`.

**CD10b — analyst-scheduled cure exercise (separate mode `scheduled_cure_executed`, tranche CV6).** An explicit dated amount inside the window: one equity inflow at P1, reconciled once (TD35); EBITDA deeming into trailing windows as the contract states, or an ordinary prepayment for a debt cure. It **changes cash and later outcomes** and therefore can never satisfy observational identity; it has its own scope label and the observational run is its control. Stochastic or rule-based elections are V0.8.

No automatic equity contribution, waiver, amendment or negotiated success exists at any point.

### 7.2 Consequences — placement

| Consequence | Automatic by contract? | Cash effect | Placement |
|---|---|---|---|
| Notify-only, records of rights | — | none | observational core |
| Cure-right records (CD10a) | — | none | observational core |
| Analyst-scheduled cure (CD10b) | no (borrower election) | equity inflow, metric effect | CV6, separate mode and approval |
| Mandatory pricing step-up | only if the contract text makes it automatic | later interest (C14) | CV9, later approval; needs CD11, CD22 |
| Contractual draw restriction (`borrowing_block`) | only if automatic in the text | lower availability; may cause later payment default | CV10, later approval; needs CD11, CD9 and dedicated reference cases |
| Cash sweep increase | if stated | later principal | V0.8 or later (touches TD28) |
| Default interest | usually a lender election | accrual | V0.8 |
| Acceleration, waiver, amendment, reset | no | various | V0.8 at the earliest; acceleration never automatic |

Executing a consequence models the contractual mechanic as written; it does not assert enforceability, and differences against the observational control are statements about the model under its assumptions, not causal claims about real outcomes.

## 8. Stochastic covenant risk reporting (CV7)

### 8.1 Path-level outcome classes

Per path, covenant instance and output, the outcome over the **at-risk period** (dates on which the path is alive and the covenant applicable) is one of:

| Class | Meaning | Example |
|---|---|---|
| `KNOWN_EVENT` | the event is determined on some date, even if other tests are unknown | a `FAIL` on one test date; another test `NOT_TESTABLE` |
| `KNOWN_NO_EVENT` | every test at risk is determined and none produced the event | all `PASS`, or `INACTIVE` |
| `UNKNOWN` | no determined event and at least one at-risk test or clock is `NOT_TESTABLE`, `DOMAIN_UNDEFINED` or `UNDETERMINED` | |
| `CENSORED` | at-risk period ended (path ended, after horizon) before any event; known up to the censoring date, reason reported | |
| `NOT_AT_RISK` | no scheduled test in the period (`NOT_APPLICABLE`) | |

Outputs are defined as "event on a date while the path is alive", so a path that defaulted earlier is not unknown: its remaining tests are not at risk. `CENSORED` paths with no earlier event count as known-no-event *for that definition*, and the censoring counts are reported.

### 8.2 Estimates and denominators

Let `N` = all paths in the set (including engine-refused paths), `K+`, `K−`, `U` the known-event, known-no-event and unknown counts (refused paths count in `U`).

- If `U = 0`: frequency = `K+ / N`.
- If `U > 0`: **no full-population point estimate**; report bounds `[K+/N, (K+ + U)/N]` and, separately labelled as conditional, `K+ / (K+ + K−)` over known paths only. Existing V0.5 policy is preserved (refused paths suppress complete-population figures).
- **Per test date**, denominators are the paths at risk on that date; `INACTIVE`, `AWAITING_REPORT`, `CENSORED` and `NOT_APPLICABLE` are listed separately.
- **Headroom distributions** use only determined, defined tests of one profile and threshold basis; excluded tests are counted. No imputation.
- **Stress duration** is a lower bound with a censoring flag where an episode is open at path end or a clock is undetermined.
- **First-breach timing** is conditional on `KNOWN_EVENT`, with the unknown count alongside.

### 8.3 Outputs

Covenant test failure; uncured breach; contractual EoD (model-implied under the stated scenario assumptions, **not a calibrated PD**); first-breach timing; headroom distributions; stress duration; springing activation (CV5); right eligibility by right type; cure eligibility and required amounts relative to caps; `NOT_TESTABLE`/`DOMAIN_UNDEFINED` counts with reasons.

**Joint table.** Rows: covenant EoD {determined, known none, unknown}; columns: existing default outcomes {no default, payment default, maturity default, refused/undetermined}. The unknown row is never merged into "no EoD". For paths with both a determined EoD and a default: ordering classes and lead-time distribution (C13).

PD, EAD, LGD and EL definitions are unchanged. In observational mode they are bit-identical to a covenant-free run.

## 9. Comparison and attribution (CV8)

- **Pairing.** Only on identical verified paths, path ids/order, time grid, reporting calendar and estimator settings (TD25). The covenant identity (calendar, profiles, conventions, notice inputs, mode) is part of the comparison key.
- **Paired eligibility per output.** A paired point difference of a covenant output is shown only when `U = 0` on both sides; otherwise bounds `[low_A − high_B, high_A − low_B]` are shown and the point difference is refused (G17).
- **Attribution (exact Shapley)** of a covenant output over declared covenant term groups is computed only when every coalition evaluates that output with `U = 0`, the same test universe (identical measurement dates and at-risk definition), and — for headroom outputs — identical profiles and threshold bases; otherwise it is refused for that output with the reason. The existing group budget and dependency guards of V0.6 attribution are preserved.
- **Financial zero effect.** Holding all other terms, paths, inputs and conventions constant, changing an observational covenant term has exactly zero effect on financial outputs (PD, EAD, LGD, EL); its financial attribution is reported as zero and labelled. When a comparison also changes financial terms, financial effects are attributed only to those terms or to executed consequences.
- **Never attribute what was not executed.** Information-only provisions are excluded and listed.
- **Refused counterfactuals:** springing threshold without a revolver; test frequency finer than the reporting measurement frequency; a lag making `T < R`; a cure term on a covenant without cure; a consequence without its covenant; a profile change requiring snapshot items that do not exist; cross-methodology counterfactuals (TD25).

## 10. Workspace integration (CV11; separate approval; no dashboard redesign)

1. **Mapping.** Confirmed covenant provisions (information-only today, D-WS1) map to executable terms through the existing mapping layer with provenance; the analyst confirms each profile item and each required convention (CD4, CD6, CD18 and domain statements). Anything not representable stays information-only and is disclosed.
2. **Coverage envelope.** "Executed financing provisions only" becomes a per-category list naming exactly what executed (e.g. `covenant_tests_observed`). D-WS1 is replaced **only for a category whose tranche has been implemented, validated and accepted**, and remains for unexecuted consequences. Existing financial scope labels are unchanged; exports carry the additive covenant label; old exports remain valid.
3. **Display** inside existing pages behind a feature flag (covenant table, headroom and frequency charts with bounds, path audit covenant tab, package comparison, refusal lists). No redesign.
4. **No AI involvement** in calculation; extraction suggestions still pass strict schema validation and analyst confirmation; uploaded text remains untrusted.

## 11. Identity, integrity, versioning and backward compatibility

- **Extended snapshots** (CV1) are immutable (frozen) and versioned (`snapshot_schema = 2`). Existing snapshot fields and the **legacy economic outcome fingerprint are unchanged**; new content is not folded into it.
- **Covenant integrity fingerprint** (new, separate): a hash over the binding identities — path set and feed fingerprint, path id, contract terms fingerprint, time grid and reporting calendar, covenant calendar, definition profiles, notice and other dated inputs, accepted conventions, execution mode, monitor version — and over the ordered covenant records including each bound snapshot's content hash. It is stored with the result (not an unbound sidecar) and re-verified on load, restore and comparison.
- **Execution modes:** `none`, `observational`, `scheduled_cure_executed` (CV6), `consequences_executed` (CV9/CV10); the mode is part of the result identity and comparison keys.
- With no executed covenant every output, fingerprint and test is unchanged (the 703 backend and 140 workspace tests stay green). Covenants on the legacy annual engine keep being refused or labelled.
- Determinism: fixed path ids and chunking; covenant records identical for 1, 2 and 4 workers (TD31) and between in-engine monitoring and replay over stored snapshots.

## 12. Validation strategy

1. Reference cases C1–C14 and guard fixtures G1–G18 reproduced exactly (dates to the day; ratios to 1e-12 against exact rational values). The stdlib arithmetic file checks the documents only; implementation tests are separate and required at every checkpoint.
2. **Observational identity**: covenant-free versus observational runs bit-identical (ledger, balances, defaults, EAD, LGD, EL, economic fingerprint), deterministic and stochastic, 1/2/4 workers, on **actual engine paths** (not only the stylised C13 ledger).
3. **Replay and parallel equivalence** of covenant records and integrity fingerprints.
4. **Tamper and substitution tests** (must be detected): altered snapshot item; snapshot from another path or measurement date; swapped profile, threshold, notice input or convention; reordered or deleted records.
5. **Mutation tests** (must fail): read the latest instead of the bound snapshot; threshold keyed by test date; cure clock from the measurement date; negative-EBITDA leverage passing; zero-interest coverage failing by default; dividing by the metric in headroom; strict equality passing; unknown counted as no event; input-order dependence; retroactive consequence; breach converted to payment default.
6. **Property tests (corrected scope):** on identical paths, dates and definitions, a looser threshold never increases failed determinations; on common measurement dates with identical definitions and thresholds, two schedules give identical determinations (no broader frequency claim); headroom sign rule per §3.5 including strict equality; cure window never before `B`.
7. **Refusal tests** for every refused construct (business days, lag < 1, missing equality or composition rule, rounding without method, LC utilisation, unsupported adjustments, annualised measures, intermediate measurement basis, non-positive ratio threshold, missing right trigger).
8. Leakage test extended to covenant tests; methodology text in `docs/METHODOLOGY.md` per checkpoint.

## 13. Risks

- **Definition fidelity** is the dominant risk. Mitigation: confirmed profiles, domain statements, refusal over approximation, scope labels.
- **Same-date ordering** (C11) is material. Mitigation: snapshot-coincident bases only, accepted convention required when silent, refusal of intermediate points.
- **Unknown notice and undetermined clocks** make EoD dates uncertain. Mitigation: causal notice states, unknown class, bounds only under accepted assumptions.
- **Unknowns hidden in frequencies.** Mitigation: outcome classes, bounds, unknown rows.
- **Consequences feeding back** into defaults change PD semantics. Mitigation: separate modes, tranches and approvals; observational control run.
- **Scope creep** into V0.8. Mitigation: §7.2 placement table and the non-goals.

## 14. Where each requested topic is answered

| Topic | Section | Cases and fixtures |
|---|---|---|
| Measurement and numerical domain | 3 | C1, C2, C5, C9, C10; G1–G8 |
| Timing and snapshot binding | 4 | C5, C6, C7, C12, T13; G9–G11 |
| State model, clocks, notices, rights | 5 | C2, C6, C7, C8, C9; G12–G15 |
| Springing and liquidity; F2 and TD27 | 6 | C3, C4, C11; G8 |
| Cure records versus exercise; consequences | 7 | C6, C7, C7b, C8, C14 |
| Stochastic reporting and population | 8 | C13; G16 |
| Comparison and attribution | 9 | C12, C13; G17 |
| Workspace integration | 10 | — |
| Identity, integrity and validation | 11, 12 | G18 and all |

## 15. Consolidated owner decisions (all proposed; none approved)

"Needed for" states the earliest tranche that requires the decision. **Observational core** = CV0–CV4 (implementation proposal). Approval of a tranche approves only the decisions it lists.

| ID | Decision | Recommended treatment | Alternatives | Financial implication | Needed for |
|---|---|---|---|---|---|
| CD1 | Metric definition model | Closed line-item registry, signed capped sums, stock/flow windows (§3.1–3.2), analyst-confirmed profile per covenant; unrepresentable constructs refused | Fixed registry definitions only | Profiles capture EBITDA/debt differences that change failure frequency materially | **Core** |
| CD2 | Domain treatment: **(a)** leverage family with EBITDA ≤ 0; **(b)** coverage family with zero or non-positive denominator | (a) `N > 0, D ≤ 0` fail; `N ≤ 0, D ≤ 0` domain undefined unless contract states; `N ≤ 0, D > 0` pass (net cash). (b) zero denominator (no obligation) domain undefined unless contract states; `N ≤ 0, D > 0` fail; negative denominator refused unless stated (§3.3) | Fail all non-positive cases; treat all as not meaningful; refuse runs | Failing zero-interest coverage would invent breaches; "not meaningful" for negative-EBITDA leverage hides the most distressed paths | **Core** |
| CD3 | Operator, rounding, knife-edge, thresholds | Contract operator; no tolerance; rounding only with stated decimals and method; `knife_edge` flag; ratio thresholds > 0 | Default tolerance or default 2-dp rounding | Default rounding flips tests within half a unit of the last decimal (G6) | **Core** |
| CD4 | Measurement basis and same-date order | `end_of_day(M)`; `start_of_day(M)` if stated; intermediate points refused; contract-silent with same-date events → not executed until the analyst accepts a labelled convention (T14) | Execute with a flag only; start-of-day default | C11: pass versus fail on draw/payment dates | **Core** |
| CD5 | Test-date rule, lag and snapshot binding | `on_delivery` default, fixed offset or date if stated; `T ≥ R`; lag ≥ 1; tests bound to their own `M` (§4.3) | Allow lag 0; latest released snapshot | Lag 0 or latest-snapshot reads are look-ahead or wrong-period tests (G9) | **Core** |
| CD6 | Notice and cure clock | Causal notice states (§5.4); unknown → undetermined; late/missing per contract, else undetermined; bounds only under an accepted within-window assumption | Assume delivery on the deadline or identification date | Moves EoD by up to the notice period (G15: 6 days) | **Core** |
| CD7 | Springing activation | Bound snapshot of `M`; equality stated or refused; utilisation over commitments; LC refused | Strict "above" default; live balances | Activation at the threshold; look-ahead | CV5 |
| CD8 | Springing deactivation with an open episode | Episode persists unless the contract states cure-on-deactivation | Deactivation cures | Persisting breaches raise EoD frequency | CV5 |
| CD9 | Liquidity definition | Cash + `max(0, effective limit − drawn)` where counted by the profile and compatible with permitted use; no borrowing base | Full undrawn commitment | Overstated headroom under stress (G8) | CV5 |
| CD10 | Equity cure: **(a)** records; **(b)** exercise | (a) eligibility, window and required amount recorded, no cash (core); (b) analyst-scheduled exercise as a separate cash-changing mode (CV6); policy elections V0.8 | No cure records; or a rule-based exercise now | (b) changes cash and can turn breaches into cures; must never be mixed with observational results | (a) **Core**; (b) CV6 |
| CD11 | Which consequences V0.7 may execute | Only contract-stated automatic consequences: pricing step-up (CV9), then borrowing block (CV10), each separately approved with dedicated cases; others V0.8+ | Observational only in V0.7 | Consequences change later cash flows and PD | CV9, CV10 |
| CD12 | Contractual EoD semantics | Recorded only on `D_e` per contract; does not end the path; no acceleration; no change to payment default or PD/EAD/LGD/EL definitions; episodes not overwritten (§5.2); rights need explicit triggers (§5.5) | Path-terminating covenant EoD | Termination would redefine PD and recovery timing | **Core** |
| CD13 | Calendar days and period arithmetic | TD23 calendar days; "within k days after A" = last day `A + k`; serial/concurrent composition must be stated; zero-duration rules (§5.3) | Business-day calendars; default composition | Days to weeks of difference in EoD dates (G12: 10 days) | **Core** |
| CD14 | Population and denominators | Outcome classes, bounds when unknown, no full-population estimate with `U > 0`, unknown rows (§8.2) | Exclude unknowns; treat unknown as no event | Excluding or zeroing unknowns biases frequencies downward on the hardest paths (G16) | CV7 (core records carry the classes) |
| CD15 | Execution modes and integrity | Modes `none`/`observational`/`scheduled_cure_executed`/`consequences_executed`; observational bit-identity; separate covenant integrity fingerprint; legacy fingerprint unchanged (§11) | Single mode; fold into economic fingerprint | Protects the 703-test baseline and prevents silent substitution | **Core** |
| CD16 | Comparison and attribution | Paired eligibility per output; bounds when unknown; Shapley only with `U = 0` and identical test universes/profiles; existing guards kept; financial zero effect holding other terms constant (§9) | Attribute thresholds only | Misattribution of interacting or undefined outputs (G17) | CV8 |
| CD17 | Time resolution | Dated engine only; annual engine keeps refusing | Annual-only covenants | Annual cannot represent lags, quarterly tests or cures | **Core** |
| CD18 | Missing history and first test | TD36 hierarchy; explicit `first_test_date`; incomplete windows undefined → `NOT_TESTABLE`; no annualisation | Stated annualisation rule | Spurious first-test outcomes | **Core** |
| CD19 | Incurrence covenants | Information-only (`NOT_APPLICABLE`) | Test on modelled refinancing | Would depend on open F3/F4/F5/F7 | **Core** (as an exclusion) |
| CD20 | Amendments, waivers, resets | V0.8 only; thresholds immutable per contract version | Analyst-scheduled amendments now | Retroactive contamination of history | **Core** (as an exclusion) |
| CD21 | Early-warning overlay | Notify-only flag, lender-defined, separate dimension | Drop it | None financially | Core, optional (can be deferred) |
| CD22 | Consequence effective date | Exactly as the contract states; silent → refused | Default to the next interest period | One period of extra margin per breach (C14) | CV9 |

Summary: **14 decisions are needed for the observational core** (CD1–CD6, CD10a, CD12, CD13, CD15, CD17–CD20); CD21 is optional there; **CD7–CD9, CD10b, CD11, CD14, CD16 and CD22 can be deferred** to the tranches named. No change is proposed to approved F1, F2, F6, TD1–TD40, or to the open F3/F4/F5/F7 and K1–K7.
