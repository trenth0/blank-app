# V0.7 — Executable covenant architecture proposal

Status: **proposal for independent review and owner decisions. Nothing in this document is approved or implemented.** It authorizes no code. Companion documents: `docs/V07_FINANCIAL_REFERENCE_CASES.md` (14 hand-calculated cases, C1–C14) and `docs/V07_IMPLEMENTATION_PROPOSAL.md` (tranches CV0–CV11). Owner decisions are numbered **CD1–CD22** and consolidated in section 15; they are *proposed* decisions, not entries in `DECISIONS.md` as approved.

Baseline verified at the start of this work: `main` = `5d829ed` (PR #16 merged); 843 tests (703 financial backend, 140 workspace); V0.6.5 dated engine and the analyst workspace accepted; dashboard design frozen. F3, F4, F5, F7 and K1–K7 remain open and are not touched.

## 1. Purpose, principles and non-goals

**Purpose.** Measure, on identical stochastic economic paths, how the contractual covenant package of each financing structure behaves: compliance, breach, cure, event of default, and the conditional rights a breach creates, **separately** from payment and maturity default.

Principles (each is testable; section 12):

1. **Separate categories.** Covenant breach, contractual event of default, availability of a right, exercise of a right, payment default, maturity default and recovery are different things (`CONTRACT_EXECUTION_ARCHITECTURE.md` §1, categories 2–7). A breach is never a payment default and never accelerates debt.
2. **No look-ahead, no retroactivity, no circularity.** A test reads only snapshots released on or before its test date; a determination is immutable; a consequence acts only on events strictly after the information that caused it.
3. **Nothing assumed about definitions.** EBITDA, debt, cash, coverage, liquidity differ between agreements. Every executed metric carries an explicit, analyst-confirmed *definition profile*; what cannot be represented is refused or labelled, never approximated.
4. **Observation first, consequences second.** Monitoring alone must leave every cash flow, default, EAD, LGD and expected-loss figure **bit-identical**. Consequences that change later financing cash flows are separate, individually approved tranches.
5. **Rights are not exercise.** Availability of a right (cure, acceleration, draw stop) is recorded; exercise needs an explicit policy and is out of V0.7 except where stated (CD10).
6. **Model-implied frequencies, not calibrated probabilities.** Covenant event frequencies describe the synthetic stochastic scenario assumptions; they are not ratings or default probabilities.
7. **Fail closed, disclose partial scope.** The scope label of every result lists which provision categories were executed; the workspace disclosure (D-WS1) is replaced per category only as each category is validated.

**Non-goals (explicit).** Waivers, amendments, resets, negotiated outcomes, lender interventions (V0.8); lender IRR (V0.9); automatic acceleration, automatic equity contributions or any successful negotiation; borrowing bases, collateral eligibility and other funding mechanics not already approved; incurrence-test actions the model does not take (CD19); K1–K7 PIK and F3/F4/F5/F7; business-day calendars; restatements of reported figures; any dashboard redesign; any AI or provider call from model code.

## 2. Reconciliation with the accepted V0.6.5 architecture

Earlier documents were written for the annual engine. Where they conflict with the accepted dated engine, the accepted engine and `main` govern.

| Earlier statement | Source | Accepted reality | V0.7 treatment |
|---|---|---|---|
| "The annual engine executes only annual tests; quarterly tests and sub-annual cure periods are rejected." | `CONTRACT_EXECUTION_ARCHITECTURE.md` §2 step 5, §3; `CONTRACT_SCHEMA.md` §5 | The dated engine (`credit_engine/timing`) has exact-date P0–P9 phases, reporting snapshots with measurement and availability dates, day-weighted operating allocation and actual-balance accrual. | Covenants execute **only on the dated engine** (CD17). The legacy annual engine keeps refusing sub-annual covenants; no annual-equivalent covenant mode is created. |
| "Consequences take effect from the next period." | `CONTRACT_EXECUTION_ARCHITECTURE.md` §2 step 8 | There is no fixed period; events are dated. | A consequence takes effect on a **contractual effective date** (CD22), always on or after the determination date and strictly after the measurement date of the data that caused it. |
| "Covenant test follows period-end state computed in step 4." | same §2 step 5 | Snapshots are taken at P9 (end of day, after payments) and released at P0 of `measurement + lag`. | Tests read **released snapshots** only. Snapshot content is extended (CV1) without changing any outcome. |
| "Ten-step annual event sequence." | same §2 | P0–P9 phases (TD18), ties by (contract sequence, repayment priority, facility id), never input order. | Covenant work is added as P0 sub-phases and a post-P9 snapshot read (section 4.4). |
| "V0.7 waits for V065-TIME tranche III." | `DEVELOPMENT_QUEUE.md` V07 row | Tranche III accepted and merged (PR #14, `efccba3`). | Dependency satisfied. The queue row is updated to "Proposal in review". |
| "Grace period unsupported until V0.7; refuse or label partial" | TD19, `V065_TIME_ARCHITECTURE_PROPOSAL.md` §9.1 | Payment default is a no-grace proxy. | Unchanged. Covenant grace and cure periods are covenant-specific clocks; they never delay or create a payment default. |
| "Covenants not executed; acknowledge `unexecuted_covenants`." | adapter, `CONTRACT_SCHEMA.md` §5 | Workspace temporary convention D-WS1 shows covenants as information-only provisions. | Kept until implementation and validation justify replacement per category (CV11). Backward compatible. |
| "F2: covenant-linked draw restrictions unsupported." | F2 decision | TD27: restricted availability executes only with explicit dated observation rules. | V0.7 provides the dated observation rules (section 6); a covenant-linked draw stop exists only as the optional consequence `borrowing_block` (CD11, CV10). |

## 3. Covenant measurement

### 3.1 Closed registries (no expressions, no code)

Everything is declarative and validated against closed registries (as already required by `CONTRACT_SCHEMA.md` §5). **No formula, expression or code from a document is ever evaluated.** A document line that does not map to the registry stays an information-only provision and is disclosed.

**Line items** that a metric may reference (each with its data source in the dated engine):

| Item | Meaning | Source today | New data needed |
|---|---|---|---|
| `ebitda` | operating EBITDA of the period | operating allocation (monthly, day-weighted) | none |
| `interest_cash_paid` | cash interest paid | ledger events (P6) | trailing sum in snapshot (CV1) |
| `interest_accrued_total` | cash + PIK interest accrued | ledger accruals | trailing sum |
| `scheduled_principal_paid` | scheduled and maturity principal paid | ledger | trailing sum |
| `taxes_paid` | cash taxes (fiscal year-end) | ledger | trailing sum |
| `capex` | capital expenditure | operating allocation | none |
| `funded_debt` | outstanding principal incl. capitalised PIK, selected facilities | ledger state | per-facility principal in snapshot |
| `revolver_commitment`, `revolver_drawn` | commitments and drawn principal per revolver | contract, ledger | snapshot fields |
| `cash_unrestricted` | live cash (all modelled cash is unrestricted) | ledger | in snapshot already |
| `undrawn_available` | undrawn commitment that is actually available to draw (F2) | availability rules | snapshot field |
| `cure_ebitda` | deemed EBITDA from an exercised cure | cure records | CV6 |
| `dated_analyst_input` | analyst-supplied dated add-back or adjustment series | workspace input | optional, labelled |

**Metrics** (all are ratios of two signed sums of line items, or a single sum compared with a threshold):

| Metric | Numerator | Denominator | Window / observation | Direction |
|---|---|---|---|---|
| `gross_leverage` | `funded_debt` (selected facilities) | TTM `ebitda` (+ permitted adjustments) | point-in-time debt at measurement date; trailing 12 months | maximum |
| `net_leverage` | `funded_debt` − `cash_unrestricted` (cash netting cap optional) | TTM `ebitda` | same | maximum |
| `interest_coverage` | TTM `ebitda` | TTM `interest_cash_paid` (or `interest_accrued_total` if the contract says) | trailing | minimum |
| `fixed_charge_coverage` | TTM `ebitda` − `capex` − `taxes_paid` | TTM `interest_cash_paid` + `scheduled_principal_paid` | trailing | minimum |
| `debt_service_coverage` | TTM `ebitda` (or cash flow available for debt service if contract-defined) | TTM `interest_cash_paid` + `scheduled_principal_paid` | trailing | minimum |
| `minimum_liquidity` | `cash_unrestricted` + `undrawn_available` | — (a level) | point-in-time at measurement date | minimum |
| `minimum_ebitda` | TTM `ebitda` | — (a level) | trailing | minimum |
| `defined_metric` | sum of registered items with signs and optional caps | optional sum | stated window | per contract |

### 3.2 Definition profile (per covenant, analyst-confirmed)

Because agreements differ, each executed covenant carries a **definition profile** recorded with provenance and confirmed by the analyst (this is an input to the identity of the covenant):

- **numerator and denominator** as lists of registry items with signs, included facilities (for example "senior secured only"), whether capitalised PIK counts, whether letters of credit count (not modelled; "yes" is refused), cash netting rule and cap;
- **measurement window**: `point_in_time`, `trailing_months` (N), or `fiscal_ytd`; **never** annualised partial periods, forecasts or forward-looking measures (refused);
- **permitted adjustments** from a closed list: `dated_analyst_input` add-backs with an explicit cap (percent of EBITDA or amount), `cure_ebitda`; pro forma acquisitions/disposals, restatements, cost-saving synergies and similar are **refused**;
- **observation**: observation date rule (period end), measurement basis (CD4), reporting `lag_days` and its source;
- **data availability and missing-data treatment**: a metric whose inputs are not released or not defined is `undefined` and the test state is `NOT_TESTABLE` with a reason; pre-closing history follows the TD36 hierarchy (history → contract-stated → accepted analyst fallback → refusal; CD18); undefined is never converted to pass, fail, zero or an annualised value;
- **non-positive denominator treatment** (`fail`, `not_meaningful`, `refuse`; CD2); **equality** is the contract's operator (CD3); optional contract-stated **rounding** before comparison (CD3).

`metric_definition` text from the agreement stays provenance; the registry definition is what executes. A mismatch between the text and the registry is a recorded issue, not an inferred formula. A covenant whose profile cannot be represented is not executed and is disclosed (the workspace coverage envelope lists it).

### 3.3 Headroom

For a maximum test `headroom = 1 − metric/threshold`; for a minimum test `1 − threshold/metric`; negative when failed. Where the metric is `debt/EBITDA` the headroom equals the **EBITDA cushion** exactly (reference case C1), which is reported alongside as "EBITDA decline to breach". Also reported: required cure amount (EBITDA to add, or debt to repay) for failed tests.

## 4. Covenant timing and the dated scheduler

### 4.1 Date taxonomy

| Concept | Rule | Engine anchor |
|---|---|---|
| Measurement date `M` | end of the covenant's reporting period | P9 snapshot (end of day, after same-date events) |
| Reporting / release date `R = M + lag_days` | snapshot becomes readable at **P0** of `R` | existing `Snapshot.availability_date` |
| Contractual test date `T` | per contract: `on_delivery` (`T = R`, default), fixed offset `M + n`, or fixed calendar date; always `T ≥ R` | P0 sub-phase P0c |
| Breach identification `B` | the test date whose result is a failure (`B = T`) | P0c |
| Notice deadline `N_d = B + notice_days` | computed; calendar days | scheduler |
| Notice actual delivery `N_a` | **input**, `unknown` by default; never assumed equal to `N_d` (CD6) | analyst or policy input |
| Grace expiry `G = B + grace_days` (or from notice if the contract says) | calendar days | scheduler |
| Cure period start `S` | per contract: `B`, `N_a`, or end of grace; `undetermined` if it depends on an unknown `N_a` | scheduler |
| Cure expiry `E = S + cure_days` (last day inclusive) | calendar days | scheduler |
| Event-of-default determination `D_e = E + 1` (or `B` if there is no grace and no cure) | unresolved breach after the last period | P0c |
| Rights available `A = D_e` | the date conditional lender rights become available (reference T13: `2027-09-18`) | P0c |
| Consequence effective date `F` | contract rule (CD22), `F ≥ D_e`/`B` as stated | P0d |

All periods are calendar days (TD23). Business-day grace, notice or cure periods are refused. Tests whose `lag_days < 1` are refused for covenant use (a snapshot taken at P9 cannot be released at P0 of the same day; CD5).

### 4.2 Scheduler

A **covenant calendar** is derived once per path set and contract from the covenant terms, the reporting calendar and the time grid: for every test, `M`, `R`, `T` are known in advance; `B`-dependent dates are computed when a failure occurs; dates that depend on unknown inputs are carried as `undetermined` (never silently filled). The calendar is deterministic, contains no path data, and is part of the covenant identity. Dates beyond the horizon are recorded as `after_horizon` (the path ends first), consistent with the treatment of recoveries after the horizon.

### 4.3 Anti-look-ahead, anti-retroactivity, anti-circularity

- A test at `T` reads `released_snapshot(as_of=T)` semantics only: snapshots with `availability ≤ T`. Mutation tests must fail if current-day state is read (C1, C5).
- A determination (state record) is **append-only** and immutable. Later information, later thresholds (V0.8 amendments) or later snapshots never rewrite an earlier determination (C12).
- **Dependency graph** (acyclic by construction): `ledger state ≤ M` → `snapshot(M)` → `test(T ≥ R > M)` → `state transitions` → `consequence effective date F ≥ T` → `ledger events on or after F`. A static check proves that every consequence's `F` is strictly later than the `M` of the snapshot that triggered it, so a consequence cannot alter the data it was triggered by, and a feedback loop (breach → higher interest → breach) can only act through *later* snapshots and *later* tests.
- Cure exercise (when admitted) is an explicit dated event `X`; it changes later cash and the deemed EBITDA of tests whose windows include it, never an already determined test (a new determination for the same breach episode is recorded as a new record with its date).

### 4.4 Phase integration (P0–P9, TD18)

P0 is reserved today for contract-version effectiveness. V0.7 splits it, without changing existing behaviour when no covenant is present:

| Sub-phase | Work | Reads | Writes |
|---|---|---|---|
| P0a | contract-version effectiveness (existing, V0.8 later) | contract | — |
| P0b | release snapshots with `availability = today` (existing implicit rule, made explicit) | snapshots | released set |
| **P0c** | covenant clocks and tests due today: evaluate tests with `T = today`; advance grace/cure/determination dates; record states | released snapshots, covenant calendar, cure records | covenant records only |
| **P0d** | activate consequences whose `F = today` (consequence-bearing mode only) | covenant records | effective-dated term overlay for events from P1 onward |
| P1–P8 | unchanged | | |
| P9 | take snapshots (extended content, CV1) | live state | snapshots |

In observational mode P0d does nothing and P0c writes only the covenant record, so the ledger is untouched (identity guarantee, C13). Same-date interaction between measurement and a draw or payment (C11) is governed by the measurement basis (CD4): the accepted convention is **end-of-day state after all same-date events**, flagged `ordering_sensitive` when contract-silent, with the T14b sensitivity diagnostic restricted to feasible orders.

## 5. Contractual state machine

### 5.1 States

Each covenant has, per **covenant instance** (`covenant_id`), a state at every date. A *breach episode* starts at the first failed test and ends at cure or path end.

| State | Meaning | Category |
|---|---|---|
| `NOT_APPLICABLE` | covenant not in effect on this date (outside `effective` window, incurrence-type with no triggering action, or contractually "not meaningful" under CD2) | structural |
| `INACTIVE` | springing covenant whose activation condition is not met on the observed snapshot | structural |
| `NOT_TESTABLE` | a test is due but the information is not available or not defined (reason recorded); **neither compliant nor breached** (proposed addition to the list in the task statement; required by section 3.2) | data |
| `COMPLIANT` | latest determined test passed | status |
| `EARLY_WARNING` | internal lender signal (notify-only overlay on `COMPLIANT`; thresholds are lender-defined, never contractual, never a cash flow) | overlay |
| `FAILED_TEST` | a test failed; notice or the next clock has not started or is `undetermined` | breach |
| `GRACE_PERIOD` | contractual grace running; no cure election yet required | breach |
| `CURE_PERIOD` | cure window running (cure right availability recorded separately) | breach |
| `CURED` | a valid cure or a later compliant test (per contract) ended the episode | resolved |
| `UNRESOLVED_BREACH` | all periods expired without cure | breach |
| `CONTRACTUAL_EVENT_OF_DEFAULT` | the agreement makes the unresolved breach an event of default; a **record**, not a payment default and not acceleration | breach |
| `RIGHTS_AVAILABLE` | conditional lender rights (acceleration, commitment termination or draw stop, default interest, and so on) became available on `A`; each right has `exercised = false` unless a policy exists | rights |

### 5.2 Transitions

```mermaid
stateDiagram-v2
    [*] --> NOT_APPLICABLE
    NOT_APPLICABLE --> INACTIVE: effective window opens, springing condition not met
    NOT_APPLICABLE --> NOT_TESTABLE: effective, test due, information unavailable
    INACTIVE --> COMPLIANT: activation observed and test passes
    INACTIVE --> FAILED_TEST: activation observed and test fails
    NOT_TESTABLE --> COMPLIANT: information released, test passes
    NOT_TESTABLE --> FAILED_TEST: information released, test fails
    COMPLIANT --> EARLY_WARNING: internal threshold crossed (overlay)
    EARLY_WARNING --> COMPLIANT: internal threshold recovered
    COMPLIANT --> FAILED_TEST: test fails
    FAILED_TEST --> GRACE_PERIOD: grace_days > 0
    FAILED_TEST --> CURE_PERIOD: no grace, cure clock started
    FAILED_TEST --> UNRESOLVED_BREACH: no grace, no cure
    GRACE_PERIOD --> COMPLIANT: later test passes inside grace (contract-specific)
    GRACE_PERIOD --> CURE_PERIOD: grace ended, cure available
    GRACE_PERIOD --> UNRESOLVED_BREACH: grace ended, no cure
    CURE_PERIOD --> CURED: valid cure exercised or compliant test
    CURE_PERIOD --> UNRESOLVED_BREACH: cure period expired
    UNRESOLVED_BREACH --> CONTRACTUAL_EVENT_OF_DEFAULT: agreement defines it as EoD
    CONTRACTUAL_EVENT_OF_DEFAULT --> RIGHTS_AVAILABLE: determination date reached
    CURED --> COMPLIANT: next compliant test
    COMPLIANT --> INACTIVE: springing condition lapses
```

Guards and rules:

- **Deterministic and dated.** Every transition has a date and a source (test id, clock, input). Transitions at the same date are applied in a fixed order (instance id, then state precedence), never listing order.
- **Cure clock `undetermined`.** If `S` depends on an unknown notice delivery `N_a` and no accepted convention exists, the state stays `FAILED_TEST` with `cure_clock = undetermined`; the path reports it separately and the determination of EoD is `undetermined` (CD6). It is never assumed equal to the deadline.
- **Later tests during a breach.** A failing test while a breach episode is open is *continuing breach* (recorded, no new clocks) unless the contract states otherwise; a passing test does not cure unless the contract says compliance cures (CD8 covers springing deactivation).
- **EoD does not stop the path.** `CONTRACTUAL_EVENT_OF_DEFAULT` and `RIGHTS_AVAILABLE` do not terminate the simulation, accelerate debt, charge default interest or alter payments (CD12). Only the existing payment, maturity and recovery logic ends a path.
- **After a payment or maturity default** the path ends (TD19, TD40): covenant records stop at that date; tests after the default date are `NOT_APPLICABLE (path_ended)`.
- **Concurrent covenants** are independent instances; an EoD exists while **any** instance is unresolved; curing one does not cure another (C9).
- No waiver, amendment or negotiated state exists in V0.7 (V0.8).

## 6. Springing covenants and liquidity

### 6.1 Activation

Activation conditions come from a closed registry: `always`, `revolver_utilisation_above` (percent of commitments), `revolver_drawn_above_amount`, optionally `liquidity_below`. Each must state:

- **Observation**: the condition is evaluated on the **released snapshot of the measurement date** (end of day, after same-date events, CD4/CD7), never on live balances at the test date (C3).
- **Threshold equality**: `above` versus `at_or_above` must be stated by the contract; missing → refused (CD7, C4b).
- **Utilisation basis**: drawn principal of the named revolver facilities over **total commitments** at the observation date. Commitment, effective limit (F2) and outstanding balance stay separate; a restricted availability does not reduce the commitment denominator. Letters of credit and cash-collateralised items are not modelled; a contract that includes them in utilisation is refused.
- **Effect of an existing breach**: an open breach episode is not erased because the springing condition lapses (CD8, default `breach_persists`); a contract-stated cure-on-deactivation is the alternative.
- `INACTIVE` is not `COMPLIANT`; a shadow metric may be reported as a labelled diagnostic (C4) but is never a test and never a headroom statement.

### 6.2 Liquidity and F2 / TD27 reconciliation

| Approved element | Source | V0.7 treatment |
|---|---|---|
| Commitment, effective limit, outstanding kept separate; lower availability never cancels or repays debt | F2 | `minimum_liquidity` uses **eligible** availability = effective limit − drawn (never commitment − drawn when a limit applies). A draw stop lowers availability, never the outstanding balance. |
| Metric-based draw stops only with explicit metric, observation timing and opening-period information | F2 | A covenant-linked draw stop (`borrowing_block`) uses the same released-snapshot channel and covenant records; it is the optional consequence of CV10, not a direct metric rule. |
| Revenue/EBITDA never used in place of eligible collateral; no borrowing base | F2 | Unchanged: no borrowing base, no collateral eligibility. Liquidity = unrestricted cash + available undrawn revolver only (CD9). |
| Draws on obligation dates within verified availability; minimum cash is an internal target | TD27 | Unchanged. A same-date draw and measurement are ordered by the phase DAG; the measurement basis is explicit (C11). |
| Restricted availability executes only with explicit dated observation rules | TD27 | Provided by sections 4.4 and 6.1; otherwise refused or labelled partial. |

**Not assumed:** that undrawn commitments are accessible. If an F2 limit, a draw condition or an active `borrowing_block` makes availability zero, liquidity excludes it. Whether cash held at the observation date is "unrestricted" follows the definition profile (all modelled cash is unrestricted; restricted cash is not modelled and is refused if the contract excludes it).

## 7. Cure rights and contractual consequences

### 7.1 Equity cure (rights vs exercise)

Terms (from the existing schema): `allowed`, `max_uses_total`, `max_consecutive`, `max_amount`, plus cure period and EBITDA-deeming rule. V0.7 models:

- **Eligibility** on the breach date: uses so far, consecutive-use counter (counted in tests/quarters as the contract states), per-use cap, cure window open, covenant eligible for cure (not every covenant is). Output: `cure_right_available` and **`required_cure_amount`** (EBITDA to add, or debt to repay) for each failed test (C6, C9).
- **Cure timing**: the cure must be exercised on a date inside the window; late contributions are ineffective.
- **Cure mechanics (when exercised)**: *EBITDA cure*: the amount is deemed EBITDA for the test and for later trailing windows as the contract states; *debt repayment*: an actual payment reducing debt (an ordinary prepayment). The two have different cash and metric effects and are never interchanged.
- **Exercise policy**: none in the base V0.7 (right recorded, `exercised = false`). An **analyst-scheduled exercise** (explicit dated amount, C7b) is optional (CV6, CD10); stochastic, rule-based or optimising elections are V0.8. An exercised equity cure is **one** cash inflow, reconciled once (TD35), never operating cash and never double counted.
- No automatic equity contribution, waiver, amendment or negotiated success exists at any point.

### 7.2 Contractual consequences — what belongs where

| Consequence | Automatic by contract? | Cash-flow effect | Proposed placement |
|---|---|---|---|
| Notify-only / reporting | yes | none | V0.7 (CV2–CV4) |
| Conditional rights recorded (acceleration, commitment termination, default interest right) | right only | none | V0.7 |
| Mandatory pricing step-up | yes, if the contract says so | later cash interest (C14) | V0.7 final tranche **CV9**, separate approval (CD11) |
| Contractual draw restriction (`borrowing_block`) | yes, if the contract says so | lowers availability, may cause later payment default | V0.7 **CV10**, separate approval; needs F2 reconciliation (CD11) |
| Cash sweep increase | yes, if stated | changes later principal paid | **V0.8 or later** (touches the approved sweep basis, TD28) |
| Default interest | usually a lender election | changes accrual | **V0.8** (an election unless the contract states automatic; needs default-interest base and timing decisions) |
| Equity cure exercise (policy-driven), waiver, amendment, reset, extension, additional collateral | no (negotiated or elective) | various | **V0.8** |
| Acceleration | **never automatic** | ends the path | V0.8 policy at the earliest; never in V0.7 |

Consequence terms apply from the effective date `F` (CD22), through an effective-dated term overlay at P0d (the same mechanism V0.8 amendments will use), never by re-running past periods. A run with executed consequences carries the scope `covenant_consequences_executed`, and any resulting PD, EAD or EL difference from the observational run is attributable to that term alone.

## 8. Stochastic covenant risk reporting

### 8.1 Path-level record (`CovenantPathRecord`)

Per path and covenant instance: ordered determinations (test id, `M`, `R`, `T`, state, metric, threshold, headroom, definition-profile id); first breach date; episode list (start, cure/EoD/rights dates, duration in days and in tests); springing activation dates; cure eligibility, required amount, exercise record (if any); rights list (`available_since`, `exercised`); consequence activations (if any); `not_testable` counts with reasons; refusal reasons. Records are sparse, deterministic, fingerprinted, and kept for refused or undetermined paths with their reasons (as TD32).

### 8.2 Aggregate outputs (all over the same path set, denominators stated)

| Output | Definition |
|---|---|
| Covenant test failure frequency | paths with at least one `FAILED_TEST` / N paths; also per test date and per covenant |
| Uncured breach frequency | paths reaching `UNRESOLVED_BREACH` / N |
| Contractual EoD frequency | paths reaching `CONTRACTUAL_EVENT_OF_DEFAULT` / N (**model-implied under the stated scenario assumptions, not a calibrated PD**) |
| First-breach timing | distribution of first `B` (years from closing and dates), conditional on breach |
| Headroom distributions | quantiles of headroom per test date and of the minimum headroom over the horizon; EBITDA-cushion distribution |
| Duration of covenant stress | days (and tests) in `FAILED_TEST`/`GRACE_PERIOD`/`CURE_PERIOD`/`UNRESOLVED_BREACH` per episode and per path |
| Springing activation frequency | paths with at least one active test / N, and activation frequency per test date |
| Rights-available frequency | paths reaching `RIGHTS_AVAILABLE` / N, by right type |
| Cure eligibility | frequency a cure is available; distribution of required cure amount relative to the cap |
| Not-testable frequency | paths with a `NOT_TESTABLE` test and reasons (reported, never folded into compliance) |
| Joint distributions | cross-table of {no covenant EoD, covenant EoD} × {no payment default, payment default, maturity default}; for paths with both, ordering classes (`eod_before_default`, `default_before_eod`, same date, neither) and the lead-time distribution in days (C13) |
| Structure comparison | paired differences between structures on identical verified paths with the V0.6 paired estimators |

**Population rules.** Existing V0.5 policy applies: if any path is refused, complete-population estimates are not shown; undetermined clocks and `not_testable` paths are counted and reported separately and never excluded or treated as zero. Covenant frequencies are labelled **model-implied event frequencies under stated scenario assumptions**; they are not calibrated default probabilities, ratings or forecasts of lender behaviour.

**Invariants.** PD, EAD, LGD and expected-loss *definitions* are unchanged. In observational mode the numbers are bit-identical to a covenant-free run (C13). In consequence-bearing mode they may legitimately differ, are labelled so, and the observational run of the same package remains available as the control.

## 9. Comparison and attribution

- **Pairing.** Comparisons run only on identical verified paths, path ids/order, time grid, reporting calendar, snapshot channel and estimator settings (TD25). The covenant package identity (terms, definition profiles, calendar, execution mode) is part of the comparison key; a package change cannot silently change the paths.
- **Isolating changes.** Typed change requests (the existing machinery plus `set_covenant_threshold`, `set_test_frequency`, `set_activation_condition`, `set_definition_profile_item`, `set_grace_cure_days`, `set_cure_terms`, `set_consequence`) isolate: threshold levels and schedules; test frequency; activation condition and its threshold; definition-profile items (for example an add-back cap); grace/cure periods; cure terms; supported consequences.
- **Two kinds of attribution.** (i) *Covenant-output attribution* (frequencies of failure, EoD, rights, headroom) by exact Shapley over covenant term groups; always meaningful. (ii) *Financial-outcome attribution* (PD, EL) of a covenant term: exactly **zero** and labelled `no financial effect (observational)` unless consequences are executed; with consequences executed, only executed consequence terms can carry an attribution.
- **Never attribute what was not executed.** A provision that is information-only in either structure is excluded and listed (consistent with the coverage envelope). A counterfactual that needs a provision that is not executed is refused, not approximated.
- **Dependency constraints and explicit refusals.** Refused counterfactuals include: a springing threshold on a structure with no revolver; a test frequency finer than the reporting measurement frequency; a lag that makes `T` precede `R`; a cure term on a covenant that has no cure; a consequence without its covenant; a definition-profile change that alters which snapshot items must exist (data not available); a non-contiguous or incompatible schedule; and any counterfactual spanning different time methodologies (TD25).
- **Interaction.** Covenant terms may interact (a threshold change and a frequency change change the same test dates); the exact Shapley over a declared set of groups reports interaction through its standard decomposition and refuses sets whose coalition values cannot all be evaluated (consistent with the existing attribution refusal rules).

## 10. Workspace integration (eventual; no dashboard redesign)

1. **Mapping.** Confirmed covenant provisions (information-only today, D-WS1) map to executable terms through the existing mapping layer: each field goes to the closed covenant registry, with provenance (document hash, location, citation) preserved; the analyst must **confirm each definition-profile item** (EBITDA definition, debt inclusions, cash netting, adjustments, test timing, thresholds, grace/cure, consequences). Anything not representable stays information-only and is still disclosed.
2. **Coverage envelope.** The statement "executed financing provisions only" becomes a per-category list (`covenant_tests`, `springing`, `cure_rights`, `consequences`, ...) naming exactly what executed. D-WS1 is replaced **only for a category whose tranche has been implemented, validated and accepted**; until then the current convention stays. Exports carry the new label; old exports remain valid.
3. **Display** (inside existing pages, behind a feature flag): covenant table in the financing section; headroom distribution and breach frequency charts in the risk comparison section; a covenant tab in the path audit showing dated determinations and clocks for one path; a covenant package comparison table; refusal and unsupported-provision lists; the disclosure that frequencies are model-implied.
4. **Inputs the analyst can supply** (graphical): dated analyst add-backs, notice-delivery convention, scheduled cure exercise (if CD10 admits it), conventions for CD4/CD5/CD6/CD18 as explicit acceptances recorded with the run (like the existing convention approvals).
5. **No AI involvement** in calculation; extraction suggestions still pass strict schema validation and analyst confirmation; uploaded text remains untrusted.

## 11. Identity, versioning and backward compatibility

- A covenant package has its own fingerprint (terms, definition profiles, calendar, execution mode); the `terms_fingerprint` of existing contracts is unchanged when no covenant is executed. The contract schema version increases only with CV0 and migration is explicit; covenants stored today (represented, unexecuted) remain valid.
- `execution_mode` ∈ {`none`, `observational`, `consequences`} appears in the evaluation scope, results, exports and the workspace result identity binding.
- Existing behaviour is preserved: with no executed covenants every output, fingerprint and test is unchanged (the 703 backend and 140 workspace tests stay green). Covenants on the legacy annual engine keep being refused or labelled.
- Determinism: fixed path ids and chunking; covenant records identical for 1, 2 and 4 workers (TD31); no randomness in covenant logic; no path regeneration.

## 12. Validation strategy

1. Reference cases C1–C14 reproduced exactly (dates to the day, ratios to 1e-12), plus T13 and T14b as timing fixtures.
2. **Observational identity**: covenant-free versus observational runs bit-identical for deterministic and stochastic paths, 1/2/4 workers (C13).
3. **Replay equivalence**: in-engine monitoring equals replay over stored snapshots (observational).
4. **Mutation tests** (must fail): read current rather than released data; threshold keyed by test date; cure clock from the measurement date; undefined/negative denominator passing; input-order dependence; retroactive consequence; breach converted to payment default; double-counted cure cash.
5. **Property tests**: monotonicity (a looser threshold never increases failure frequency on the same paths); a covenant tested more often cannot have fewer failed tests on tested dates; headroom sign equals pass/fail; cure window never earlier than breach.
6. **Refusal tests** for every refused construct in this document (business days, lag 0, missing equality rule, LC utilisation, unsupported adjustments, annualised measures).
7. **Leakage test** extended to covenant tests (TD7/5.6 style). 8. Documentation in `docs/METHODOLOGY.md` per tranche.

## 13. Risks

- **Definition fidelity** is the dominant risk: a covenant tested with the wrong EBITDA definition gives a confident wrong answer. Mitigation: explicit confirmed profiles, refusal over approximation, scope labels.
- **Same-date ordering** (C11): material and contract-dependent. Mitigation: explicit basis, sensitivity flag, refusal where the basis is not representable.
- **Unknown notice delivery** makes cure and EoD dates uncertain. Mitigation: `undetermined` reporting and bounds (CD6).
- **Consequences feeding back** into defaults change PD semantics. Mitigation: separate tranches and approvals, observational control run, explicit scope label.
- **Scope creep** into V0.8 behaviours (elections, waivers). Mitigation: section 7.2 placement table and the non-goals.

## 14. Where each requested topic is answered

| Topic | Section | Reference cases |
|---|---|---|
| Covenant measurement (metrics, numerator, denominator, window, adjustments, availability, missing data) | 3 | C1, C2, C5, C9, C10 |
| Timing (measurement, release, test, notice, grace, cure, determination, rights) | 4 | C5, C6, C7, C12, T13 |
| State machine | 5 | C2, C6, C7, C8, C9 |
| Springing covenants and liquidity; F2 and TD27 | 6 | C3, C4, C11 |
| Cure rights and consequences; V0.7 versus V0.8 | 7 | C6, C7, C8, C14 |
| Stochastic reporting | 8 | C13 |
| Comparison and attribution | 9 | C12, C13 |
| Workspace integration | 10 | — |
| Identity and validation | 11, 12 | C13 and all |

## 15. Consolidated owner decisions (all proposed; none approved)

Recommended treatments are what the reference cases assume. "Implication" states the financial effect of choosing the recommendation versus the main alternative.

| ID | Decision | Recommended treatment | Alternatives | Financial implication | Blocks |
|---|---|---|---|---|---|
| CD1 | How metric definitions are represented | Closed registry of line items plus an **analyst-confirmed definition profile** per covenant (section 3.2); unrepresentable constructs refused | Fixed registry definitions only (no profile) | Profiles let EBITDA/debt differences change failure frequency materially; fixed definitions run more agreements but with systematic definitional error | CV0, CV2 |
| CD2 | Non-positive denominator (EBITDA ≤ 0) | Maximum-ratio tests **fail**; coverage tests fail; contract may state "not meaningful" (`NOT_APPLICABLE`, labelled); never a numeric pass (C10) | Refuse the run; treat as not meaningful by default | Failing raises breach frequency in distressed paths; "not meaningful" lowers it and can hide the paths where covenants matter most | CV2 |
| CD3 | Equality, rounding and knife-edge | Contract operator decides equality; **no implicit tolerance**; contract-stated rounding applied before comparison only when stated; results within 1e-9 relative of the threshold flagged `knife_edge` | Fixed tolerance; round to two decimals by default | A default two-decimal rounding can flip tests that are within 0.005x; flagging keeps the exact result visible | CV2 |
| CD4 | Measurement basis and same-date order | **End of day after all same-date events** (accepted P9 convention); contract-stated alternative honoured only if representable by the phase DAG, else refused; always flagged `ordering_sensitive` when contract-silent (C11) | Start-of-day basis; sensitivity bounds only | Changes both activation and result on draw/payment dates (C11: pass vs fail) | CV4 |
| CD5 | Test-date rule and lag | `on_delivery` default (`T = R`), fixed offset or fixed date if stated; tests with `lag_days < 1` refused | Allow lag 0 with next-day release | Lag 0 would let a test read same-day end-of-day state (look-ahead) | CV3 |
| CD6 | Notice delivery and cure clock | Actual notice date is an **input**; unknown → clock `undetermined`, EoD `undetermined`, reported separately; an analyst may accept a labelled convention (earliest = identification date, latest = notice deadline) and the run then reports both bounds | Assume delivery on the deadline or on the identification date by default | Borrower-favourable (later) vs lender-favourable (earlier) cure expiry moves EoD by up to the notice period (C6: 2 to 6 days) | CV3 |
| CD7 | Springing activation observation and equality | Released snapshot of the measurement date; `above` vs `at_or_above` **must be stated**, missing → refused; LC-inclusive utilisation refused (C4b) | Default to strict "above"; use live balances at test date | At exactly the threshold the covenant is active or not; live balances introduce look-ahead | CV5 |
| CD8 | Effect of springing deactivation on an open breach | `breach_persists` (episode continues until cured or EoD), unless the contract states cure-on-deactivation | Deactivation cures by default | Persisting breaches raise EoD frequency on paths that repay the revolver after a breach | CV5 |
| CD9 | Liquidity definition and F2/TD27 reconciliation | Liquidity = unrestricted cash + **available** undrawn revolver (effective limit, zero under an active block); no borrowing base, no collateral eligibility | Count full undrawn commitments | Counting inaccessible commitments overstates headroom exactly when the borrower is stressed | CV5 |
| CD10 | Equity cure scope in V0.7 | **Rights and required cure amount recorded** (V0.7); an **analyst-scheduled** exercise (explicit dated amount, one cash inflow, C7b) allowed as optional tranche CV6; stochastic or policy elections V0.8 | No exercise at all in V0.7; or admit a deterministic rule now | Scheduled exercise changes cash and can turn a breach into `CURED` (and lowers EoD frequency); an automatic cure would be an unapproved assumption | CV6 |
| CD11 | Which consequences V0.7 may execute | Observational first (CV1–CV8); then **pricing step-up** (CV9) and **borrowing block** (CV10) as separately approved tranches; sweep increase, default interest, amendments, acceleration → V0.8 or later | Observational only in V0.7 | Consequences change later cash flows and can raise PD (extra interest, lost draws); labelled `covenant_consequences_executed` with the observational run as control | CV9, CV10 |
| CD12 | Event-of-default semantics | EoD and rights are **records**; the path continues; no acceleration, no default interest, no change to payment default, PD, EAD, LGD or EL definitions | A path-terminating covenant EoD | Terminating at EoD would change the meaning of PD and recovery timing; rejected for V0.7 | CV3 |
| CD13 | Calendar-day periods | Confirm TD23: notice, grace and cure in calendar days; business-day terms refused | Accept a stated business-day calendar | A calendar adds data and holiday risk with small effect (days) | CV3 |
| CD14 | Reporting denominators and labels | Frequencies over N paths; refused paths → no complete-population figure; `not_testable` and `undetermined` reported separately; labelled model-implied, not calibrated | Exclude refused/undetermined paths | Excluding them biases frequencies downward on exactly the hardest paths | CV7 |
| CD15 | Execution modes and identity guarantee | `none` / `observational` / `consequences` scope labels; observational runs bit-identical to covenant-free runs; mode in result identity | Single mode | None financially; protects the 703-test baseline | CV4 |
| CD16 | Comparison and attribution units | Exact Shapley over declared covenant term groups for covenant outputs; financial-outcome attribution zero unless consequences executed; incompatible counterfactuals refused (section 9) | Attribute only thresholds | Without grouping, interacting terms (threshold × frequency) are misattributed | CV8 |
| CD17 | Time resolution | Covenants execute on the **dated engine only**; annual engine keeps refusing; no annual-equivalent covenants | Accept annual-only covenants as the queue allows | Annual covenants cannot represent 45-day lags, quarterly tests or 30-day cures | CV0 |
| CD18 | Missing history and first test | TD36 hierarchy; explicit `first_test_date`; before it the state is `NOT_APPLICABLE`; `NOT_TESTABLE` when history is missing (C5b); no annualised partial periods | Allow a stated annualisation rule | An annualised partial period can fail or pass a first test spuriously | CV2 |
| CD19 | Incurrence covenants and unmodelled actions | Remain information-only (`NOT_APPLICABLE`): the model takes no incurrence actions | Execute incurrence tests on modelled refinancing | Only refinancing actions are modelled (F3/F4/F5/F7 open); testing them would depend on unapproved rules | CV0 |
| CD20 | Amendments, waivers, resets | V0.8 only; thresholds are immutable per contract version and never re-open earlier tests (C12) | Allow analyst-scheduled amendments in V0.7 | Retroactive changes would contaminate headroom and breach history | — |
| CD21 | Early-warning signals | Allowed as a notify-only overlay, separate from contractual states, lender-defined thresholds, no cash flow | Drop them | None financially; useful for lender monitoring statistics | CV3 |
| CD22 | Consequence effective date | Exactly as the contract states (for example the first interest period starting on or after the determination date, C14); contract-silent → refused (no default rule) | Default to the next interest period | One interest period of extra margin per breach (C14: 0.127778 on 100.0) and the possibility of a later payment default | CV9 |

**Not requested and not proposed:** any change to approved F1, F2, F6, TD1–TD40, or to the open F3/F4/F5/F7 and K1–K7.
