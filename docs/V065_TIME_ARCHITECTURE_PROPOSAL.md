# V065-TIME — Subannual financial engine and contractual time architecture (proposal)

**Status: DESIGN AND PROPOSAL ONLY. Nothing here is implemented, approved or scheduled.** No engine, path-generator, contract-execution, risk or comparison code was changed. Every methodology choice below is a *recommendation* that needs an owner decision (section 13) before any implementation. Companion documents: `docs/V065_FINANCIAL_REFERENCE_CASES.md` (hand-calculated cases T1–T14) and `docs/V065_IMPLEMENTATION_PROPOSAL.md` (milestones).

All figures are synthetic. Nothing here is calibrated, a forecast, a rating or legal advice. Timing conventions are modelling conventions; real agreements govern, and where they are missing the model must say so rather than guess.

## 0. Baseline and reconciliation with the queue

- `main` = `c269dff` (merge of PR #10, V06-COMPARE). Verified here: **436 tests pass** (Python 3.13; CI for the PR head was green on 3.10, 3.12, 3.13 and clean-install). The earlier note in `DEVELOPMENT_QUEUE.md` that V06-COMPARE was "Ready for Review, correction cycle 1" is stale and is corrected by this branch.
- ChatGPT's final V0.6 review (PR #10, comment 7678471102) was `READY_FOR_OWNER_REVIEW` with no open finding; it lists "annual time resolution" among the standing limitations and says the subannual milestone needs separate owner approval. V0.7 is not authorized.
- Engine facts this design builds on (all verified in code and `docs/METHODOLOGY.md`):
  - the engine is **annual** (`credit_engine/waterfall.py::step_year`); charges accrue on **opening** balances; everything is year-end; a mid-year cash crunch that recovers by year-end is invisible (METHODOLOGY §3);
  - three layers: A operating/economic, B contract-driven financing, C conditional interventions (not implemented);
  - paths: three stochastic factors (revenue level, EBITDA margin, reference rate), correlated Gaussian shocks, shared AR(1) persistence; random streams are `SeedSequence(seed, spawn_key=(k,))` with **0 = paths, 1 = reserved interventions, 2 = bootstrap**; path sets are immutable and fingerprinted;
  - outcomes (`V05-OUTCOMES-1`) carry `default_year` (int or None), `default_type`, EAD/recovery/loss at borrower and lender level, lender exit/entry **years**; risk methodology `V05-RISK-1`; comparison `V06-COMPARISON-1` / `V06-COMPARE-1`;
  - the contract schema (`V042-CONTRACT-1`, `V05-CONTRACT-2`) *represents* quarterly tests and short cure periods but the execution gate **refuses** them because `ENGINE_TIME_RESOLUTION = 'annual'`;
  - measured cost: 0.67 ms per path at a 7-year horizon (`docs/BENCHMARKS.md`), i.e. 6.7 s for 10,000 paths per structure.

## 1. The problem in one paragraph

An analyst who uploads a credit agreement needs the model to execute what the agreement actually says: monthly or quarterly cash interest on balances that change during the year, floating-rate resets, quarterly installments, maturities on specific dates, commitment fees on daily undrawn amounts, quarterly maintenance tests on trailing-twelve-month measures with a delivery lag and a cure period, and recovery after a default on a specific day. The annual engine can do none of this faithfully, and V0.7 (covenants) cannot be built honestly on it. The architectural question is how to add time resolution **without** (a) breaking validated annual results, (b) multiplying stochastic and computational cost for no financial benefit, (c) inventing legal rules, or (d) letting a finer clock leak information backwards.

## 2. Principles (carried forward, plus three new ones)

Carried forward: Layer A/B/C separation; analyst-anchored expectations; immutable fingerprinted path sets; reproducible random streams; identical underlying operating paths across contractual alternatives; "unsupported terms are refused, never approximated"; every result labelled model-implied and uncalibrated; partial-contract illustrations are labelled.

New for this milestone:
1. **Three clocks, not one** (section 3.2). Forecasting frequency, accounting frequency and contractual-event timing are separate design variables.
2. **Resolution adequacy.** A contract mechanic finer than the engine's accounting grid is *refused* (or run only as an explicitly acknowledged partial illustration), exactly like an unsupported covenant today. The grid is never silently coarser than the contract.
3. **No look-ahead by construction.** Every state observed by an event carries an *information availability date*; an event may read only snapshots available on or before its execution date (section 7.4).

## 3. Time-resolution architectures

### 3.1 The four candidates

| | Description |
|---|---|
| **A. Fixed quarterly periods** | Ledger period = 1 quarter. Covenant tests fall on period ends. Interest, amortization, draws and maturities are assumed to occur on quarter ends. |
| **B. Fixed monthly periods** | Ledger period = 1 month. Same as A at 3× the steps. |
| **C. Monthly periods + exact-date scheduler** | Monthly ledger for balances and operating flows; a scheduler places every contractual event on its exact calendar date (interest dates, resets, maturity, test and delivery dates, cure deadlines) and applies them in a documented intra-period order against the ledger. |
| **D. Fully event-driven, variable-length periods** | No fixed grid. The timeline is the sorted union of all event dates; operating flows are allocated to the intervals between events. |

### 3.2 The three clocks

| Clock | What it governs | Recommendation |
|---|---|---|
| **Economic forecasting clock** | Frequency at which analyst forecasts exist and stochastic factors are drawn | Annual anchors (unchanged) plus an *optional* intra-year component (section 5). Not tied to the ledger frequency. |
| **Debt accounting clock** | Frequency at which balances, accruals, cash and operating flows are recorded and reconciled | Monthly ledger (a month is the atomic accounting period); quarterly and annual ledgers are permitted only where the adequacy rule passes (section 3.4). |
| **Contractual event clock** | Dates on which the agreement says something happens | Exact calendar dates (day resolution), placed by a scheduler. |

Raising the accounting frequency does **not** require raising the stochastic frequency (the intra-year component can be zero, giving deterministic seasonal allocation of the annual draws) nor does it require every contractual calculation to be monthly (a covenant tested quarterly is evaluated only on its test dates).

### 3.3 Evaluation against the requested criteria

Ratings: ●●● strong, ●● adequate, ● weak. "Cost" is relative per-path steps over a 7-year horizon (annual = 7).

| Criterion | A. Quarterly | B. Monthly | C. Monthly + date scheduler | D. Event-driven |
|---|---|---|---|---|
| Financial accuracy | ●● interest and payments forced onto quarter ends | ●● better, still forces events onto month ends | ●●● dates exact; ledger monthly | ●●● exact if every flow is allocated correctly |
| Covenant execution | ●● tests on quarter ends only; delivery lags and cure deadlines (days) cannot be placed | ●● same limitation, finer | ●●● test, availability, notice, cure dates exact | ●●● |
| Interest accrual | ● period-based, balance changes inside a quarter ignored | ●● monthly | ●●● accrual segments between balance-change dates; day counts exact | ●●● |
| Liquidity management | ● a 2-month trough inside a quarter is invisible | ●● | ●●● monthly trough plus exact payment dates | ●●● |
| Contractual event ordering | ● no intra-period order | ● | ●●● explicit documented order within a date | ●●● |
| Recovery timing | ● | ●● | ●●● dated default and recovery | ●●● |
| Future IRR | ● quarter-end flows | ●● monthly flows | ●●● dated flows (XIRR-ready) | ●●● |
| Performance, 10,000 paths | ●●● (≈ 4× annual steps) | ●● (≈ 12×) | ●● (≈ 12× plus event overhead) | ● variable-length state, hard to batch or cache |
| Shapley repeated evaluations | ●●● | ●● | ●● (cacheable schedule; see section 11) | ● |
| Implementation complexity | ●●● simplest | ●●● | ●● moderate | ● highest |
| Backward compatibility | ●● separate mode needed | ●● same | ●● same | ● hardest to reduce to the annual case |
| Future AI-agent usability | ●● | ●● | ●●● dated, explainable audit trace | ●● very explainable per event but unbounded trace shape |

### 3.4 Recommendation: option C, as a common time-grid abstraction

**Recommended architecture:** a calendar-aware **time grid** with a monthly ledger and an exact-date contractual event scheduler (option C), where:

1. The **ledger period length** is a run parameter in whole months dividing 12 (1, 3, 6, 12). The default and intended production setting is **1 month**.
2. A **grid adequacy gate** (new, parallel to the existing execution gate) compares the grid with the finest mechanics in the contract (payment frequency, reset frequency, amortization frequency, test frequency). A coarser grid is refused, or run only as an acknowledged `partial_contract_illustration` with the limitation recorded. This is what lets Shapley screening or fast exploratory runs use a quarterly ledger *honestly* when the contract has no monthly mechanics.
3. The **annual legacy engine is retained unchanged** as a separate execution mode (`annual_legacy`), so all 436 tests and every V0.2/V0.3/V0.5/V0.6 result stay bit-identical. The new engine additionally supports an **annual-equivalent configuration** (one 12-month period, year-end payments, opening-balance accrual, annual taxes) that must reproduce the legacy engine to 1e-9; that equivalence is a validation target, not a production mode (section 10).
4. The event scheduler is a pure function of the contract version, the calendar and the closing date, so it is computed once per contract version and cached; only *state-dependent* events (draws, defaults, tests that depend on path values) are resolved per path.

**Why C rather than the others.**
- **A** cannot place monthly interest, a mid-quarter maturity or a 45-day delivery lag; it would also need to be replaced as soon as any monthly mechanic appears, so it is a stepping stone rather than an architecture. It survives only as an *allowed grid* under the adequacy rule.
- **B** alone still forces every event onto month ends. A maturity on the 18th or a cure deadline 30 days after a notice cannot be represented; interest day counts would be approximated. It is C without the part that makes covenants executable.
- **D** is the most faithful in principle but makes the state space variable-length per path and per structure: vectorization, cross-path batching, paired comparison of alternatives with different event sets, memory sizing and audit-trace shape all become harder, and the annual special case is not a simple restriction. Its main benefit (exact dates) is obtained by C's scheduler at a fraction of the complexity.

**Trade-offs accepted by C.** (i) A monthly ledger means operating cash flows are recognised monthly; intra-month cash timing needs an explicit convention (TD15). (ii) Same-day ordering has to be specified (TD18). (iii) The scheduler adds a layer whose correctness must be validated separately (T13/T14). (iv) Cost is roughly 12× the annual steps plus scheduler overhead (section 11). (v) There is no business-day or holiday calendar in the first release (TD23).

**Calendar conventions (proposed).** Dates are ISO calendar dates; periods are half-open `[start, end)`; ledger periods end on the last day of a calendar month; the fiscal year-end month is a parameter (default December); the closing (funding) date may fall inside a month, producing a **stub first period** `[closing, first month end + 1 day)`. No business-day adjustment or holiday calendar is applied unless the contract provides an explicit adjustment rule and the (future) calendar is supplied; absent that, the date is the calendar date and the result is labelled `calendar_day_convention`.

## 4. Operating forecast methodology (annual → subannual)

### 4.1 Flow variables versus stocks

| Variable | Type | Subannual treatment (recommended default) |
|---|---|---|
| Revenue | flow | Annual total allocated by monthly seasonality weights `w_m` (Σ over the fiscal year = 1). Default uniform **day-weighted** weights (`days_in_month / days_in_year`), so a stub or non-calendar year reconciles by day. |
| EBITDA | flow | `EBITDA_m = margin_m × revenue_m`. Constant annual margin reproduces `annual EBITDA = M × R` exactly. A seasonal margin profile is accepted only if `Σ_m margin_m·revenue_m = M·R` within 1e-9 (reconciliation validation). |
| Maintenance capex | flow | Default allocated **uniformly by day** (not pro rata to revenue), because it sustains assets rather than tracking sales; optional analyst profile. Annual total preserved. |
| Growth capex | flow | Analyst schedule if given, otherwise uniform by day. Annual total preserved. |
| Working capital investment | flow derived from a stock | Annual investment = `% × Δrevenue` (existing rule). Default: allocated uniformly (no intra-year balance swing). A seasonal working-capital **stock profile** is optional and must start and end each fiscal year at the annual-consistent stock; intra-year stock changes then net to the annual flow. |
| Other operating cash costs | flow | Uniform by day unless the analyst profile says otherwise. |
| Cash taxes | flow derived from an annual calculation | Liability is determined **annually** by the existing mechanics (annual taxable income, annual NOL cap, annual reconciliation, F1 unchanged). Payment timing is a decision (TD16); recommended first release: paid at fiscal year-end. |
| Tax losses (NOL) | stock | Annual roll-forward, unchanged. Intra-year quarterly losses net within the fiscal year before the annual cap applies (T11). |
| Opening cash, minimum cash | stocks | Opening cash at the closing date; minimum cash constant by default, optional dated schedule. Minimum cash is a policy level, never allocated or divided. |
| Debt balances | stocks | Ledger state; never allocated. |

Principle: **flows are allocated and must re-sum to their annual assumption; stocks are carried and must close each period.** Nothing is divided by 12 or 4 indiscriminately: for example, the working-capital *flow* is derived from the annual revenue change and allocated, while minimum cash is a level carried unchanged.

### 4.2 Input hierarchy

| Level | Meaning | Status |
|---|---|---|
| Default uniform allocation | day-weighted uniform weights | Inferred; disclosed in the result's scope |
| Analyst-provided seasonality | monthly (or quarterly) weight vectors per variable, summing to 1 per fiscal year | Optional |
| Explicit intra-year forecasts | analyst gives monthly values for a variable | Optional; must reconcile to the annual assumption within tolerance or the run is refused |
| Conflict validation | annual vs subannual assumptions that disagree beyond 1e-9 (or the stated tolerance), weights not summing to 1, negative revenue weights, margin profile that breaks the annual EBITDA | **Rejected with a message; never silently scaled** |

### 4.3 Required, optional and inferred inputs

| Input | Status | Notes |
|---|---|---|
| Closing (funding) date; analysis horizon in months | Required | The analysis start is the closing date |
| Fiscal year-end month | Required if not calendar | Default December, disclosed |
| Annual forecasts (as today) | Required | Unchanged |
| Seasonality weights | Optional | Inferred = day-weighted uniform |
| Intra-year volatility, persistence, correlation | Optional | Inferred = zero intra-year dispersion (deterministic seasonal allocation) |
| Pre-closing quarterly/LTM history | Required **only** if a trailing-twelve-month measure is needed before four post-closing quarters exist (covenants, V0.7); otherwise optional | TD7 |
| Tax payment schedule | Optional | Inferred = fiscal year-end |
| Day count, payment frequencies, reset convention, event order overrides | Contract terms (required for execution; otherwise a disclosed analyst convention or unsupported) | section 6 |

### 4.4 Stub periods and non-calendar fiscal years

A closing date inside a fiscal year gives a **stub fiscal year**: the first fiscal year's annual flows are multiplied by the share of that year *after closing* (day-weighted by default; T5), the annual **anchors remain the full fiscal-year anchors** (so the same annual paths apply), and the stub's allocation, tax and NOL treatment are stated explicitly (the stub year's tax liability is computed on the stub's taxable income with the stub's share of the annual NOL cap — a decision, TD16/TD33). A non-calendar fiscal year shifts which months belong to each annual anchor; weights are indexed by fiscal month. Pre-closing flows are not modelled; only opening balances, and (for TTM) the optional history of TD7.

### 4.5 Missing historical quarterly data

No historical series is required to run the financing mechanics. If a covenant needs a TTM measure at test dates before four quarters exist, the contract's own rule governs (annualization of elapsed quarters, pro-forma LTM at closing, or "not tested until four quarters"). The model must not invent one: absent the contract's rule and an analyst-supplied pro-forma LTM at closing, the measure is `undefined` with reason code `insufficient_history` and the V0.7 undefined-metric treatment applies (the F2 precedent).

## 5. Stochastic path architecture

### 5.1 What must be preserved

Analyst-anchored expectations; correlated shocks; immutable verified path sets; reproducible streams; **identical operating paths across contractual alternatives** (common random numbers); path generation independent of financing.

### 5.2 Alternatives considered

| Approach | What it does | Preserves | Changes / risks |
|---|---|---|---|
| **S1. Annual shocks allocated across subannual periods** | Existing annual draws, deterministic seasonal allocation | Everything about the annual distribution; existing annual path sets reusable; exact annual aggregates | No intra-year liquidity stress at all; the only intra-year shape is the analyst's seasonality |
| **S2. Native monthly/quarterly processes** | New factor draws at the finer frequency | Intra-year realism | Annual marginal distribution, annual persistence and annual anchors **change** unless re-derived; temporal aggregation of a monthly AR(1) is not AR(1); annual vol/persistence cannot be obtained by dividing by √12 or 12; all existing annual path sets become incomparable |
| **S3. Conditional intra-year bridges around annual anchors** | Draw the annual shocks exactly as today, then draw intra-year deviations *conditional on the annual aggregate* | Annual draws and aggregates exactly; expectations; annual correlation/persistence of annual aggregates | Adds a second layer of parameters; monthly bounds need a rule (TD11) |
| **S4. Separate annual and intra-year risk factors** | Two independent factor sets, annual (existing) and intra-year (new) | Clean separation of forecast-level and process uncertainty; separate streams | Same parameter layer as S3; S3 and S4 are the same design when the intra-year factor is constrained to aggregate to zero within the year |

**Recommendation: S3/S4 combined — "annual component unchanged, plus a zero-aggregate intra-year component on a new reserved random stream".**

- The **annual component** is exactly the V04 process on stream 0. It is the analyst's *forecast-level* uncertainty (what the whole year turns out to be).
- The **intra-year component** is the *process* uncertainty within the year: how the year's total is distributed over months. It is drawn from a **new reserved stream, spawn key 3** (keys 0, 1, 2 are untouched), per path and per fiscal year, and is constrained to leave every annual aggregate unchanged.
- **Default intra-year volatility is zero**, which reproduces S1 exactly (deterministic seasonal allocation of the same annual shocks). Intra-year stress is opt-in and analyst-specified.

### 5.3 Mathematical properties

Notation: fiscal year `t`, month `m = 1..12`, seasonal weights `w_m` (Σ = 1), annual revenue `R_t`, annual margin `M_t`, annual-average reference rate `r_t`.

| Factor | Intra-year construction (recommended) | Annual property preserved | Property changed |
|---|---|---|---|
| Revenue | `rev_{t,m} = R_t · w_m e^{η_m} / Σ_j w_j e^{η_j}` with `η` zero-mean Gaussian (intra-year volatility `σ_I^R`, persistence `φ_I` between consecutive months) | `Σ_m rev_{t,m} = R_t` exactly; positivity guaranteed; annual distribution untouched | `E[rev_{t,m} \| R_t]` differs from `w_m R_t` by a second-order normalisation bias. **Required diagnostic:** the realised mean share per month is reported against `w_m`; a tolerance breach is flagged, never hidden. |
| EBITDA margin | `margin_{t,m} = M_t + δ_m` with `Σ_m rev_{t,m} δ_m = 0` (revenue-weighted zero sum, by orthogonal projection) | `Σ_m EBITDA_{t,m} = M_t R_t` exactly; mean margin unchanged | Monthly margin can leave bounds (TD11) |
| Reference rate | `r_{t,m} = r_t + ρ_m` with `Σ_m ρ_m = 0` (simple-average zero sum) | annual average rate preserved; annual distribution untouched | A month-to-month step at year boundaries (default flat-within-year) is an artifact, disclosed; optional smoothing is a later decision |

Properties of the intra-year component: zero conditional mean given the annual aggregate; its variance is its own parameter (**never** derived by dividing annual volatility or persistence by 12); within-year persistence `φ_I` and cross-factor correlation `C_I` are separate analyst inputs (TD10; default `C_I` = the annual matrix, disclosed). Projection onto the zero-aggregate subspace preserves the *marginal* annual joint law only because the component is independent of the annual draws (a stated assumption).

**Interaction of seasonality and shocks.** Seasonality is deterministic and multiplicative (`w_m`); the shock enters through `η_m`. A seasonal low month with a negative intra-year shock creates the liquidity trough that annual models cannot see (T9). Seasonality weights are never modified by shocks, so the same seasonal shape applies to every alternative.

### 5.4 Volatility, persistence and temporal aggregation (why no scaling)

If monthly logs followed an AR(1) with parameter `φ`, annual aggregates would follow an ARMA(1,1)-type process whose annual autocorrelation is not `φ^12`, and annual variance depends on `φ`; matching an analyst's annual volatility `σ_A` and annual persistence `ρ` then requires solving for the monthly parameters, and the solution need not exist or be unique. Treating annual statistics as `σ_A/√12` ignores persistence entirely. S3/S4 avoids the problem: annual statistics are those the analyst already specified (stream 0), and the new parameters describe a different quantity (within-year distribution). A **native monthly process (S2)** is therefore *not recommended*; it could be offered later only with an explicit calibration-to-annual-aggregates procedure and a separate approval.

### 5.5 Common random numbers and cross-resolution pairing

- The subannual path set stores, immutably and fingerprinted, the annual arrays (identical to a V04 set's), the intra-year arrays, the seasonality weights, the calendar and the intra-year settings. It records **lineage to the annual path set** it extends. Contract alternatives are always evaluated on one stored set, so every alternative sees identical monthly paths (CRN).
- **Pairing rule (recommended, TD25).** Two evaluations may be paired in a V0.6-style comparison only if they share the **same subannual path set fingerprint, calendar, ledger grid and time-methodology version**. Different ledger frequencies are **refused** as contract comparisons (D4 extended): the difference would mix a contractual effect with a resolution effect. An annual-legacy outcome and a subannual outcome may be shown side by side only in a clearly labelled **resolution reconciliation report** (same annual shocks via the lineage link; differences reported as legitimate timing effects), never as an incremental credit-risk comparison.
- With intra-year volatility = 0 and a flat allocation, the subannual set is a deterministic function of the annual set; the resolution reconciliation is then exact for operating flows and differs from legacy only through debt timing.

## 6. Contractual debt mechanics

All mechanics are executed from the **contract version** and the calendar. For each, a term is either *contractual* (stated in the agreement), an *analyst convention* (explicit, disclosed, labelled), or *unsupported* (refused). A run containing analyst conventions is labelled with them in its scope.

| Mechanic | Date-aware treatment | Missing information |
|---|---|---|
| **Accrual vs payment** | Interest *accrues* every day (or ledger segment) on the balance outstanding; it is *paid* on payment dates. Accrued-unpaid interest is its own sub-ledger line (never added to principal unless the contract capitalises it). | — |
| **Balance changes inside a period** | Accrual is computed over segments between balance-change dates (draws, repayments, sweeps, PIK capitalisation). This replaces the annual engine's opening-balance convention and is a *legitimate* source of difference (T1: 9.99 vs 10.80). | — |
| **Floating reference rate** | One reference path per run (the stochastic annual-average rate plus intra-year component). Each interest period's rate = the path value at its **reset date** (in advance) or at period end (in arrears), per a `reset_convention` term. No term-structure (3M vs 1M) in the first release (TD12). | Unspecified convention → analyst convention `in_advance`, disclosed |
| **Rate resets / floor** | Floor applies to the **reference** rate at the reset: `max(ref, floor) + spread` (consistent with the existing engine). | — |
| **Day count** | A required contract term per facility: 30/360, ACT/360 or ACT/365F. | Missing → refused, or analyst convention ACT/360 with disclosure (TD13) |
| **Cash payment frequency** | Monthly, quarterly, semiannual, annual, per facility; payment dates from the scheduler. | Missing → refused |
| **Principal amortization** | Installments on stated dates; an annual percentage of original principal is split into the contract's number of installments per year. | Missing frequency → refused |
| **Revolver draws/repayments** | Draw to cover cash obligations and to restore minimum cash, within availability (existing F2 rules applied at the draw date using prior-observation metrics); repay from cash above minimum. Draw *timing* inside the month is a convention (TD27). | Convention disclosed |
| **Commitment fees** | Accrue daily on `commitment − drawn` over balance segments; paid on the fee payment dates. | — |
| **Cash sweep** | Excess-cash-flow sweep is an *annual* contractual calculation paid on a stated date after fiscal year-end (T-days after year-end per the contract); cash-balance sweep on stated test dates. | Missing payment date → refused |
| **Maturity** | Exact `maturity_date`; principal plus accrued interest due that day (T7). | — |
| **Refinancing / replacement** | At the maturity date: refinancing capacity measured on information available at that date (LTM EBITDA from the last available measurement; TD26); existing F3/F4/F5/F7 conventions are **unchanged and still open** (only their timing is dated). | — |
| **Partial funding shortfalls** | Existing `partial_closing` and `all_or_nothing` semantics, now at the maturity date. | — |
| **Existing scheduled PIK** | Accrues daily; capitalised on the contract's capitalisation dates (default = interest payment dates, analyst convention). Capitalisation compounding frequency differs from annual-year-end, a legitimate difference. | — |

**PIK policies K1–K7 (not implemented, not authorised).** The architecture only reserves the places they would plug into, so a later approved milestone does not need a redesign:

| Decision | Architectural hook | Notes |
|---|---|---|
| K1 (draws vs PIK capitalisation on limited commitment) | Event ordering table (section 7): ordering of `revolver_draw` and `pik_capitalisation` on the same date | The ordering is *explicit data*, so K1 becomes a configuration of the order rather than new engine logic |
| K2 (outside-commitment PIK balance) | A second balance sub-ledger line per facility | The ledger already separates principal, accrued interest and PIK capitalised |
| K3 (toggle economics) | Accrual-period decision records per interest period | Needs a contract schema addition; not here |
| K4 (how a borrower election is decided) | Election events resolved by an explicit policy source (analyst schedule / rule / V0.8 stream 1) | The election occurs before the period's cash events (existing CONTRACT_EXECUTION_ARCHITECTURE step 3) |
| K5 (test on prior observation) | The look-ahead guard (7.4): a condition may read only snapshots with availability ≤ execution date | Solved structurally rather than by a convention |
| K6 (PIK paid in cash ranks as interest) | `interest_payment` event class and the Q6 ordering rule | |
| K7 (PIK tax timing) | Tax-deduction timing is an input to the annual tax calculation (accrued vs capitalised); decision stays open |

Until K1–K7 and a PIK milestone are approved, unsupported policies stay refused and `scheduled_pik` on term loans remains the only PIK executed.

**Year-end, stub and mixed frequencies.** Facilities may have different payment frequencies; each facility's payment dates come from its own schedule; a stub first interest period runs from the funding date to the first period end (T5). The fiscal year-end affects tax, NOL, annual flows and the ECF sweep, not interest.

## 7. Contractual event scheduling and priority

### 7.1 Event catalogue

Each event has a **kind**, a **date** (or a state-dependent date resolved on the path), **preconditions**, an **observed state** (read-only), a **modified state**, a **contractual authority** (the contract term or the analyst convention that creates it), an **order key** and a mandatory **audit record**.

| # | Event | Date or period | Preconditions | Observes | Modifies | Authority | Order relative to others on the same date |
|---|---|---|---|---|---|---|---|
| 1 | Loan funding | funding date | facility open at closing | — | principal, cash | contract (funding date) | first |
| 2 | Interest accrual | daily, closed at each period end | facility open | balance segments, reference path at reset | accrued interest | contract (rate, day count) | before payments on the date |
| 3 | Interest payment | payment dates | accrued interest > 0 | accrued interest, cash | accrued interest, cash, unpaid-interest line | contract (frequency) | after accrual close, before principal (Q6) |
| 4 | Principal payment | installment dates | scheduled amount > 0 | scheduled amount, cash | principal, cash | contract | after interest on the same date (Q6) |
| 5 | Revolver draw | state-dependent, on dates when cash obligations or the minimum-cash policy require it | availability > 0 | cash, availability (prior observation) | revolver balance, cash | contract (availability) + convention TD27 | before the payment it funds (existing annual convention) |
| 6 | Revolver repayment | after payments, when cash > minimum | `repay_from_excess_cash` | cash | revolver balance, cash | contract | after mandatory payments |
| 7 | Cash sweep | contract-stated sweep dates | sweep % > 0, no default | ECF or cash measured at the measurement date | principal, cash | contract | after mandatory payments and revolver repayment |
| 8 | Covenant observation | period end | covenant defined (V0.7) | operating and balance-sheet state | measurement snapshot (immutable, timestamped) | contract (metric definition) | after all ledger events of the period |
| 9 | Covenant testing | test date (may be after availability date) | information available | snapshots with availability ≤ test date | test result | contract | per contract; default after payments on the same date |
| 10 | Notice delivery | notice date (breach date + notice period) | breach identified | test result | notice record | contract | — |
| 11 | Cure period start | per contract (breach or notice date) | breach identified | — | cure window | contract | — |
| 12 | Cure period expiration | start + cure days | cure window open | cure payments recorded | cure outcome | contract | — |
| 13 | Amendment effectiveness | effective date | amendment version exists (V0.8) | — | active contract version | amendment | start of date, before everything else |
| 14 | Maturity | `maturity_date` | facility open | balances, accrued interest | principal due | contract | after interest payment on that date |
| 15 | Refinancing | maturity date | maturity occurred and market open | LTM EBITDA at last available measurement, debt | new facility, repays maturing principal | analyst scenario (existing market inputs) + F3/F5/F7 conventions | immediately after maturity |
| 16 | Payment default | first missed payment date | obligation unpaid | cash, obligations | default state, claims | definition (existing) | when payment obligations are evaluated |
| 17 | Recovery | default date + recovery delay (analyst, F6) | default occurred | claims, recovery valuation | recovery cash flows | F6 conventions | — |

Audit record for every event: event id, kind, execution date, ledger period, contract version fingerprint, facility id, order key and its source (`contract` or `analyst_convention`), observed snapshot ids and their availability dates, state before and after, cash and balance effects, and reason codes.

### 7.2 Same-day ordering

Most same-date interactions are **not** ambiguous (interest accrues before it is paid). Ordering is *materially ambiguous* when swapping two events changes a financial outcome: (i) a draw before or after a payment it funds (T14a, payment default vs not); (ii) a covenant measured before or after a same-day principal payment (T14b, breach vs not); (iii) a sweep before or after maturity cash; (iv) a PIK capitalisation before or after a draw on limited commitment (K1). The engine must not invent a universal legal rule.

Proposed mechanism:
1. Order key = `(date, phase, contract_sequence, repayment_priority, facility id)`. `phase` has a documented default ordering of the event classes in the table above; every phase placement is tagged **`contract_specified`** if the agreement states it and **`analyst_convention`** otherwise.
2. A contract term may override phase ordering (`event_order`), which is recorded in the contract version and fingerprint.
3. **Ordering-sensitivity diagnostic:** on request, same-date groups with two or more *state-dependent* events are re-evaluated under permuted orders (small groups only); outcomes that differ are flagged `ordering_dependent` with counts in the result, so the analyst sees where an unstated convention drives the answer. This is a *disclosure* feature, not a decision rule.

### 7.3 Contract-specified order versus analyst convention

Every result carries `conventions_in_force` listing each analyst convention that executed (day count if unstated, reset convention, draw timing, intra-month cash timing, tax timing, event-order default). A run relying on any of them is `convention_dependent`; whether that also demotes the scope label to a partial illustration is TD18/TD13's decision. Contract-specified terms never appear in the list.

### 7.4 No look-ahead

- Every observation produces an **immutable snapshot** `(metric inputs, measurement date, availability date)`. The availability date of a period's financial statements is `measurement date + reporting lag` (contract term or disclosed analyst convention; default none → availability = end of the next ledger period, TD7).
- Events may read only snapshots with `availability_date ≤ execution_date`. The read API enforces this and returns `undefined (not yet available)` otherwise. The `observe()` function is the *only* way events read financial state.
- Validation: a mutation test replaces the guard with "read current state" and must fail the T13 look-ahead case and the unit tests.
- Decisions that depend on future cash (e.g. a draw to cover a payment due later in the month) use only obligations already scheduled (known from the contract) and the *current* cash balance, never future operating flows.

## 8. Covenant readiness (data and timing; no covenant logic)

V0.7 needs a timeline with distinct dates. This design provides the structures, not the rules.

| Concept | Meaning | Where it lives |
|---|---|---|
| Financial **measurement date** | The date the measured quantities refer to (e.g. 2027-06-30) | Snapshot `measurement_date` |
| **Information availability date** | When those numbers can be known to the contract (reporting lag) | Snapshot `availability_date` |
| Contractual **testing date** | The date the agreement tests the covenant (often the certificate delivery date) | Covenant term, scheduler |
| **Breach identification** | The date the test result is a failure | Test event result |
| **Notice date** | Date notice must/does go out | Notice event |
| **Cure deadline** | Notice or breach date + cure period | Cure event |
| **Rights becoming available** | Date the lender's rights (e.g. acceleration) come into being after cure expiry | Rights event |
| **Actual exercise** | Whether the right is exercised | **Never automatic**; V0.8 policy |
| **Payment default** | Separate, cash-based event | existing definition |

**A covenant breach never becomes a payment default.** A breach produces a record and, at most, a *right* (category 2/4 in CONTRACT_EXECUTION_ARCHITECTURE §1). Acceleration, waivers and amendments are explicitly out of scope.

Supported later by this data model without redesign: quarterly maintenance and incurrence tests; springing covenants (activation by a prior-observation revolver utilisation); minimum liquidity; leverage, interest coverage and fixed-charge coverage on TTM measures (TTM = rolling sum of ledger quarters/months with the optional history of TD7 and the contract's own pre-history rule); threshold **step-down schedules keyed by date**; equity cures as dated cash injections plus a *metric-adjustment overlay* that is applied to the measure but never alters the operating ledger; covenant holidays and testing-date exceptions as dated exemption windows.

## 9. Default, recovery and investment timing

### 9.1 From default years to dated default events

| V0.5 outcome field | Proposed dated successor | Notes |
|---|---|---|
| `default_year` | `default_date`, `default_period_index`, derived `default_fiscal_year` | The year is kept as a derived field so existing annual aggregation continues |
| `default_type` | adds `first_missed_obligation` id (which payment or maturity) | payment vs maturity default as today |
| `borrower_ead` etc. | measured **at the default date** | principal outstanding on that date |
| (implicit) | `accrued_unpaid_interest` shown separately | see TD20 |
| `lender_original_exit_year` | `lender_original_exit_date` | |
| `lender_replacement_entry_year` | `lender_replacement_entry_date` | |
| recovery value, claim and principal loss | nominal values unchanged in meaning | recovery dated (9.3) |

The distinctions in V0.5 are preserved exactly: **borrower default**, **lender exposure at default** (the lender still held a position on the default date) and **lender loss-positive** (positive claim loss), reported separately; zero-EAD borrower defaults stay in PD.

### 9.2 Exposure and claims at the default date

- First payment default: the date of the first obligation not paid in full when due (no grace period unless the contract provides one, which is V0.7 territory; here grace is *unsupported* and refused).
- Maturity default: the maturity date with a failed refinancing/repayment.
- Claim at default = principal outstanding (including capitalised PIK and drawn revolver) + **accrued interest and fees through the default date** (recommended; TD20). The annual engine counts only interest "due but unpaid"; accrued-but-not-yet-due interest is a new, legitimate difference and a decision.
- Facility-specific lender ownership: each facility records its lender share and the dates the lender holds it; an exited lender has no exposure after its exit date; replacement investments carry their funding date.

### 9.3 Recovery timing and discounting

- Nominal recovery: V0.5's waterfall (absolute priority, pro rata within equal rank) is unchanged; the **valuation EBITDA basis** changes from "default-year EBITDA" to the *last available LTM EBITDA at the default date* (recommended; TD21) because "default year" is ill-defined for a mid-year default.
- Recovery date = default date + analyst recovery delay (F6, in months/days). Discounting (F6, fixed analyst rate) is measured from the default date and from the analysis (closing) date; nominal EL stays primary; PV economic loss stays optional. The recovery delay may extend beyond the analysis horizon; the loss is *right-censored in time but not in amount*: a default inside the horizon counts, and recovery cash flows after the horizon are dated and discounted (TD22).
- Dated recovery cash flows (an input to future IRR) are **recorded** but IRR is not implemented.

### 9.4 Supporting future lender cash-flow schedules and IRR

The ledger stores, per facility and lender share, dated lender cash flows: initial funding, draws, interest received, fees received, principal received, replacement funding, recovery receipts. They are stored sparsely (event-dated, not per month) and only when requested (section 11). V0.9 can then compute XIRR from them without re-engineering the engine. Nothing in this milestone computes IRR.

## 10. Backward compatibility and versioning

### 10.1 Design choice

| Option | Assessment |
|---|---|
| Separate execution mode | **Recommended primary.** The annual engine and its V0.2/V0.3/V0.5/V0.6 outputs are untouched. Zero regression risk. Cost: two code paths. |
| New version of the existing engine (replace) | Rejected: risks the validated annual results and the 436 tests; "legitimate differences" would be indistinguishable from regressions. |
| Common time-grid abstraction with annual as a special case | **Recommended as a validation device**, not as a production replacement: the new engine in its annual-equivalent configuration must reproduce the legacy engine to 1e-9 on the shipped assumptions and random structures; this is the strongest possible regression test of the new engine and keeps the two paths honest. |

### 10.2 Three kinds of agreement

1. **Exact backward compatibility in legacy mode.** Unchanged code path, byte-identical outputs, all 436 tests.
2. **Financial reconciliation across resolutions.** Same annual shocks (lineage); annual-aggregate operating flows reconcile exactly; annual NOL/tax liabilities reconcile; debt differences are attributable to named timing mechanics.
3. **Legitimate differences from more precise timing.** Interest on actual balances, intra-year defaults, dated maturities, accrued interest in claims, LTM-based recovery EBITDA. These are expected, are not defects, and are reported by the resolution reconciliation report (never as contractual comparisons).

### 10.3 Version changes (proposed; none made)

| Artifact | Current | Proposed | Compatibility |
|---|---|---|---|
| Economic inputs | `schema_version` 0.3, no time block | Optional `time_grid` block (closing date, fiscal year-end, horizon months, seasonality, tax timing). An **absent block is not filled in**, so existing input fingerprints do not change (the F1 precedent) | Legacy inputs run only in legacy mode |
| Contract schema | `V042-CONTRACT-1`, `V05-CONTRACT-2` | `V065-CONTRACT-3`: dates (funding, maturity), day count, payment/reset/amortisation frequencies, reset convention, optional `event_order` | Older versions remain valid for the legacy mode. Upgrading a contract to the new schema needs an explicit, owner-approved upgrade operation (the known V042→V05 limitation remains until approved) |
| Stochastic paths | `V04-PATHS-1` (stream 0 annual) | `V065-PATHS-1`: annual arrays identical to V04 plus intra-year arrays, stream 3, lineage field | A V04 set is valid input for the legacy mode and for `extend_path_set()` |
| Financial engine | `MODEL_VERSION` `0.3` | New `ENGINE` identifier for the subannual engine; legacy remains `0.3` | Comparison refuses mixed engine versions (D4) |
| Outcome records | `V05-OUTCOMES-1` | `V065-OUTCOMES-1` with dated fields; loader refuses cross-format comparison | Old files remain loadable in legacy mode only |
| Risk methodology | `V05-RISK-1` | `V065-RISK-1`: dated aggregation (annual and sub-year buckets), same estimators, same decisions F1/F2/F6 | |
| Comparison output | `V06-COMPARISON-1` | `V065-COMPARISON-1`: adds time-resolution basis; pairing rule of TD25 | |

### 10.4 Migration procedures

- **Saved contracts:** remain valid. To run subannual, the analyst adds the time terms through typed change requests (a new contract version, immutable parent, fingerprinted); missing time terms are listed with their disposition (contractual / analyst convention / unsupported).
- **Saved path sets:** never mutated. `extend_path_set(annual_set, intra_year_settings)` creates a *new* immutable set with lineage; the annual arrays are verified identical by fingerprint.
- **Saved outcome files:** not migrated; they are re-evaluated. Loaders refuse mixing formats.
- **Existing comparisons:** remain valid documents of their own versions.

## 11. Performance and computational architecture

### 11.1 Measured baseline and measured step-cost proxy

*Measured* on this environment (2 CPU cores, Python 3.13): `docs/BENCHMARKS.md` reports **0.67 ms/path** for the shipped three-facility structure at 7 years (10,000 paths = 6.7 s per structure). During this design I additionally measured the deterministic annual engine at longer horizons as a **per-step cost proxy** (not a benchmark of any subannual engine): 7 years 0.607 ms per run (0.087 ms/step), 28 years 1.93 ms (0.069 ms/step), 50 years 3.40 ms (0.068 ms/step). Cost is therefore linear in the number of steps at about **0.07 ms per step** for the existing step logic including reconciliation.

### 11.2 Estimates (clearly estimates, not measurements)

Assumptions: cost ∝ steps × 0.07 ms; subannual steps carry extra scheduler and event work, modelled as a multiplier of 1.5–3× (an assumption to be replaced by measurement in the performance milestone).

| Case (per structure, 10,000 paths) | Steps | Estimated per path | Estimated total |
|---|---|---|---|
| Annual legacy, 7 y (measured) | 7 | 0.67 ms | 6.7 s (**measured**) |
| Quarterly, 7 y | 28 | 2.9–5.9 ms | 29–59 s |
| Monthly, 7 y | 84 | 8.8–17.6 ms | 88–176 s |
| Quarterly, 10 y | 40 | 4.2–8.4 ms | 42–84 s |
| Monthly, 10 y | 120 | 12.6–25.2 ms | 126–252 s |

Multiple alternatives scale linearly. **Shapley with up to 64 subset evaluations, monthly 7 y:** 64 × (88–176 s) ≈ **94–188 min single-core** (before caching), ≈ half on two cores. A V0.6 six-group Shapley (64 subsets) is therefore the stress case; a typical 3-group attribution (8 subsets) is 12–23 min.

### 11.3 Likely bottlenecks (from the V0.4.1 profile and the design)

Pure-Python per-step bookkeeping (≈ 60 % in the existing engine), per-path reconciliation (≈ 10 %), per-step row construction for output, scheduler/event resolution, and audit serialization.

### 11.4 Mitigations, evaluated

| Mitigation | Effect | Risk | Recommendation |
|---|---|---|---|
| **Immutable economic-path cache**: operating flows (monthly revenue, EBITDA, capex, taxes before debt) computed once per path set | Removes the operating part from every structure/subset evaluation | None (inputs are immutable and fingerprinted) | Yes |
| **Precomputed contractual event schedule** per contract version | Scheduler cost paid once per version; reused across paths | None | Yes |
| **Separate calculation from audit serialization** | Per-path monthly rows and event traces built only when requested (single-path drill-down by deterministic re-run) | The audit run must be bit-identical to the risk run (tested) | Yes |
| **Batch evaluation** across structures on shared flows | Shares loads of the path set and cached flows | Memory | Yes |
| **Vectorization** | Operating cash flows and taxes (pure array arithmetic) are natural candidates; the debt/waterfall state machine branches per path (defaults, draws, availability) and vectorizes poorly | Reimplementation risk and equivalence burden | Vectorize operating flows only; keep the debt state machine scalar and exact |
| **Deterministic parallelism** | Process pool over fixed contiguous path chunks; results concatenated in path-id order; per-path arithmetic independent | Result must be bit-identical for any worker count (tested) | Yes, after the engine is validated |
| **Path-prefix reuse across Shapley subsets** (states identical until the first changed event) | Large savings on 64 subsets | Needs a correctness proof | Not now; a later research item |
| **Reduced path counts or coarser grid for Shapley screening** | Time savings | A different result, not an approximation of the same one | Only as an explicitly labelled screening run (quarterly grid allowed only if the adequacy gate passes), never silently |
| Compiled extensions / numba | Large speedups | New dependency, validation burden | Not proposed; would need approval |

### 11.5 Memory

Immutable economic cache: 10,000 paths × 84 months × ~10 flow fields × 8 bytes ≈ **67 MB** (monthly, 7 y); 10 y ≈ 96 MB. Intra-year arrays for the path set (three factors × 84 months × 10,000 × 8 B) ≈ 20 MB. Outcome sets are small (per-path scalars and facility tuples) unless audit traces are retained; a retained monthly state trace is ≈ 84 × 30 fields × 8 B ≈ 20 KB per path, i.e. ≈ 200 MB for 10,000 paths, so it must be opt-in and never stored by default.

### 11.6 Proposed acceptance targets (targets, not guarantees; to be re-measured)

Reference environment: 2 cores, 10,000 paths, 7-year horizon, three facilities. (1) legacy mode unchanged: ≤ +0 % runtime; (2) quarterly ledger ≤ 60 s per structure; (3) monthly ledger ≤ 180 s per structure single-process; (4) deterministic parallel result bit-identical for 1, 2 and 4 workers; (5) six-group Shapley monthly ≤ 100 min on two workers with the economic cache and schedule cache; (6) audit off costs nothing and audit on reproduces the identical financial numbers. If targets are missed, the response is reporting and optimisation, never relaxing validation.

## 12. Financial reference cases

Fourteen hand-calculated cases with assumptions, event sequences, formulas, expected balances and cash flows, validation criteria and deliberately failing tests are in **`docs/V065_FINANCIAL_REFERENCE_CASES.md`**. Every number was independently recomputed by script (exact rational arithmetic where applicable) before being written.

## 13. Owner methodology decisions

"Blocks" = must be decided before the implementation block named in the right-hand column can start (block names are defined in `docs/V065_IMPLEMENTATION_PROPOSAL.md`). Items marked *routine* are listed in section 13.2 and need no owner approval.

### 13.1 Material decisions

| ID | Question | Alternatives | Recommended | Financial rationale | Implementation implication | Limitations | Blocks |
|---|---|---|---|---|---|---|---|
| TD1 | Ledger (financial period) frequency | A quarterly only; B monthly only; C configurable 1/3/6/12 months with adequacy gate; D variable | **C**, default monthly | Monthly captures monthly interest, intra-quarter troughs and mid-period defaults; quarterly allowed where the contract has no finer mechanics | Grid abstraction in T0 | ≈ 12× annual cost | T0 |
| TD2 | Exact-date contractual event handling | none (grid only); scheduler with exact dates; fully event-driven | **Exact-date scheduler on the ledger** | Maturities, test dates, delivery lags and cure deadlines are dated, not month-end | Scheduler and calendar (T0/T4) | No business-day calendar in release 1 (TD23) | T0 |
| TD3 | Grid adequacy rule | silent coarse run; refuse; refuse unless acknowledged partial illustration | **Refuse, or acknowledged partial illustration** | Consistent with "never approximate silently" | New gate parallel to the execution gate | Some contracts need monthly grids | T1 |
| TD4 | Annual→subannual default allocation | uniform equal 1/12; **day-weighted uniform**; revenue-proportional for everything | **Day-weighted uniform for flows**; maintenance capex/other costs uniform by day; carry stocks | Reconciles stubs and different month lengths; capex is not a sales-driven flow | Operating allocation (T2) | Real seasonality needs analyst input | T2 |
| TD5 | Seasonality input form | monthly weights; quarterly weights; explicit monthly forecasts | Weights per fiscal month or quarter, and explicit monthly forecasts that must reconcile | Lets analysts express seasonality without changing annual numbers | Schema block | Another input to maintain | T2 |
| TD6 | Conflicting annual/subannual inputs | silent rescale; reject | **Reject** with message (tolerance 1e-9) | Silent rescaling hides inconsistent forecasts | Validation | — | T2 |
| TD7 | History required for TTM and reporting lag | none; pre-closing quarterly history required; contract's own pre-history rule; analyst pro forma LTM | Not required to run; required **only** where a TTM measure is needed; otherwise `undefined` with reason; reporting lag = contract or disclosed convention | Prevents invented history | Snapshot model | V0.7 may need the field | T2/T1 |
| TD8 | Intra-year stochastic architecture | S1 annual-only; S2 native monthly; S3/S4 annual unchanged + zero-aggregate intra-year component | **S3/S4**, with default intra-year volatility 0 | Preserves analyst-anchored annual distributions and existing sets; adds only the missing liquidity-timing risk | New path methodology and stream key 3 | Intra-year parameters are analyst-set, uncalibrated | T3 |
| TD9 | Intra-year volatility parameters | derive from annual; analyst-specified separate inputs | **Separate analyst inputs; never derived by scaling annual volatility** | Annual and within-year uncertainty are different quantities | Config | No data to calibrate (synthetic) | T3 |
| TD10 | Intra-year persistence and correlation | scale from annual; separate; reuse annual matrix | **Separate within-year persistence; correlation defaults to the annual matrix, disclosed** | Avoids a false scaling rule | Config | Default correlation is an assumption | T3 |
| TD11 | Monthly margin/rate bounds vs exact annual aggregate | exact aggregate, bounds soft; bounds exact, aggregate approximate; reject paths | **Annual aggregate exact; monthly bounds soft with exceedance reported** | Annual forecast integrity is the contract with the analyst | Reporting field | Some monthly margins outside nominal bounds | T3 |
| TD12 | Floating-rate reset convention and term structure | single reference path; term structure | **Single reference path per run; reset in advance** (analyst convention if unstated) | No term structure is modelled today | Reset events | No 3M vs 1M distinction | T4 |
| TD13 | Day count | 30/360; ACT/360; ACT/365F; contract term required | **Contract term required; unstated = disclosed analyst convention ACT/360** (30/360 for hand cases) | Day count changes interest (T2: +1.4 % for ACT/360 vs 30/360) | Schema term | — | T1/T4 |
| TD14 | Interest on actual balances inside a period | opening-balance convention; actual balance segments | **Actual balance segments** | The agreement accrues daily on what is outstanding | Segment accrual | Legitimate difference from legacy | T4 |
| TD15 | Intra-month cash timing for payment tests | month-end netting; opening cash only; day-weighted accrual of the month's operating flow | **Day-weighted accrual of monthly operating flow up to the payment date** | Avoids both overstated and understated liquidity | Ledger rule | A convention, disclosed | T4 |
| TD16 | Tax payment timing | year-end single payment; YTD instalments with true-up and credit carryover; analyst instalment schedule | **Year-end payment first; YTD instalments as a later option** (annual liability and NOL cap unchanged, T11) | Preserves F1 exactly and the legacy tax timing | Tax module | Overstates year-end liquidity trough | T2 |
| TD17 | NOL treatment inside a year | apply cap per period; annual determination | **Annual determination; intra-year losses net within the fiscal year** | Annual cap is the approved F1 mechanic | Reconciliation | Intra-year instalments are provisional | T2 |
| TD18 | Same-day event ordering default | fixed default order; contract-specified only; refuse ambiguous | **Documented default phase order tagged `analyst_convention`, overridable by contract `event_order`, with ordering-sensitivity disclosure** | Avoids inventing a legal rule while staying executable | Order key | Results may be `convention_dependent` | T4 |
| TD19 | Default timing | year-end; first missed payment date; with grace | **First payment date on which an obligation is not paid in full; no grace (grace unsupported)** | Matches the definition at finer resolution | Default event | Grace/cure periods wait for V0.7 | T4 |
| TD20 | Accrued interest in the claim | due-but-unpaid only (current); accrued through the default date | **Accrued through the default date** | Claims include accrued interest to the default date | Outcome record | Differs from legacy | T5 |
| TD21 | Recovery valuation EBITDA basis | default-year EBITDA; last available LTM EBITDA at the default date | **Last available LTM at the default date** | "Default year" is undefined for a mid-year default | Recovery module | Needs LTM availability rules | T5 |
| TD22 | Dated recovery, delay, discounting, horizon | annual recovery; dated recovery with F6 delay and fixed rate; discounting from analysis date | **Dated recovery = default date + analyst delay; discount from default date and from analysis date; flows after the horizon dated, not truncated** | Needed for IRR and consistent with F6 | Outcome extraction | Floating discount rates stay deferred | T5 |
| TD23 | Calendar conventions | business-day and holiday calendars; calendar-day only | **Calendar days, half-open periods, month-end ledger, no holiday calendar in release 1; contract business-day rules refused or flagged `calendar_day_convention`** | Avoids false precision | Calendar | Cure/notice periods in business days are approximated | T0 |
| TD24 | Legacy compatibility | replace; separate mode; both | **Separate retained legacy mode plus annual-equivalent configuration of the new engine for validation** | Zero regression risk plus a strong validation target | Two paths | Maintenance of two paths | T0 |
| TD25 | Cross-resolution comparison | allow with warning; refuse; refuse but provide a labelled reconciliation report | **Refuse as contract comparisons; offer a resolution reconciliation report** | Prevents mixing contractual and resolution effects | Comparison basis extension | — | T6 |
| TD26 | Refinancing capacity measured at the maturity date | annual forecast EBITDA; LTM at maturity | **LTM at the last available measurement** (F3/F4/F5/F7 unchanged, still open) | Information-consistent | Refinancing timing | LTM availability rule | T4 |
| TD27 | Revolver draw timing | month-end only; on the payment date it funds | **On the date a cash obligation requires it, limited by availability; plus restore-minimum at month-end** | Matches how revolvers are used | Draw event | A convention | T4 |
| TD28 | Sweep timing | annual after year-end; contract date | **Contract-stated sweep date** | The agreement fixes it | Sweep event | Contract term required | T4 |
| TD29 | Scheduled PIK capitalisation date | year-end; payment dates; contract date | **Contract date, default payment dates (analyst convention)** | Compounding frequency affects balances | PIK event | K1–K7 stay open | T4 |
| TD30 | Lender cash-flow ledger scope | none; sparse dated ledger | **Sparse dated ledger, on request, no IRR** | Prepares V0.9 | Ledger | — | T5 |
| TD31 | Parallelism and reproducibility policy | none; deterministic chunked | **Deterministic, bit-identical for any worker count** | Reproducibility is a project principle | Executor | — | T7 |
| TD32 | Audit trace policy | always; on request | **On request, bit-identical to the non-audit run** | Memory and speed | Executor | — | T7 |
| TD33 | Stub-period conventions | day-weighted; month-based; no stubs | **Day-weighted stub; stub-year tax and NOL cap pro-rated by day share (to be confirmed)** | Closings rarely fall on month ends | Operating and tax | The tax pro-rating is a methodological choice needing confirmation | T2 |

### 13.2 Routine software choices (not owner decisions)

Module and class names; the JSON layout of the time block; how the calendar is cached; chunk size for the process pool; use of `datetime.date`; the representation of event ids; unit-test organisation; the internal row format of the ledger; file names for audit traces.

### 13.3 What cannot be decided yet and remains open

F3, F4, F5, F7 and K1–K7 stay open (their *timing hooks* are designed, their *economics* are not). Covenant rules, interventions, amendments, IRR and AI ingestion are out of scope.

## 14. Remaining uncertainties (honest list)

1. The intra-year component's second-order bias in monthly revenue means and its interaction with margin/rate bounds will only be known after simulation diagnostics.
2. The performance estimates rest on a step-cost proxy and an assumed 1.5–3× overhead; real numbers could differ.
3. Business-day and holiday calendars are not modelled; contracts that specify business-day cure or notice periods are only approximated and flagged.
4. A single reference-rate path (no term structure) simplifies resets.
5. The day-weighted stub tax treatment (TD33) is a methodological choice that needs explicit confirmation.
6. Same-day ordering can only be *disclosed*, not resolved, when an agreement is silent.
7. No data is available to calibrate any intra-year parameter; every such input is a synthetic or analyst assumption.
