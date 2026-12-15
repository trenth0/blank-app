# V0.7 observational core — implementation specification (CV0–CV4)

Status: **implementation specification under the owner authorization of 2026-12-14** ("V0.7 — Observational Core Implementation Authorization"): CV0–CV4 only, one PR, five ordered checkpoints. Approved decisions (recommended treatments): CD1, CD2a, CD2b, CD3, CD4, CD5, CD6, CD10a, CD12, CD13, CD15, CD17, CD18, CD19, CD20, **incorporating the conservative clarifications of the final independent review** (PR #17, `CHATGPT REVIEW | 604cd37`). CD21 and every other decision are deferred. Design source: `docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md`; values: `docs/V07_FINANCIAL_REFERENCE_CASES.md`.

This document records (1) how the clarifications are resolved **before** the affected code, and (2) the implementation choices that differ in form, not substance, from the proposal. No clarification below needed an owner decision beyond the approved treatments: each resolves to the more conservative option (refuse, or record as undefined/unknown).

## 1. Implementation form

| Choice | Reason |
|---|---|
| **Read-only sidecar.** The monitor runs after `run_dated` on the completed, verified `DatedResult`; it never calls into or alters the engine, its event calendar or its phases. The "P0c" semantics of the proposal are reproduced by a date-ordered evaluation that reads only information whose release date is on or before each evaluation date. | The legacy `DatedResult` fingerprint covers its `snapshots` and events; adding covenant dates to the engine calendar would split periods and could change the event sequence. The review states a read-only replay/sidecar is preferable. Observational identity then holds by construction **and** is tested. |
| **Separate executable covenant package** (`covenant_package_v1`, `credit_engine/covenants/terms.py`) bound to the contract by fingerprint, instead of editing the representational covenant registry in `credit_engine/contracts/schema.py`. | The existing registry is year-keyed and feeds the legacy terms fingerprint and the `acknowledge_unexecuted_covenants` gate. Leaving it untouched preserves every existing fingerprint, the adapter gate and the D-WS1 disclosure. Mapping representational covenants to packages is CV11. |
| **Measurement snapshots v2 are derived** (`credit_engine/covenants/measurement.py`, schema `V07-MEASUREMENT-2`) from the engine's own snapshot of each reporting date plus ledger rows and events dated on or before the stock date; they are not new fields of `Snapshot`. | Keeps the legacy snapshot content and the economic fingerprint unchanged. |

## 2. Resolution of the review clarifications

### CV0/CV2 — numerical domain and required cure amounts

- **Exhaustive domain handling.** Named metrics use the classification table of architecture §3.3. `defined_ratio` metrics must state, in the package, the outcome (`fail`, `pass` or `not_applicable`) for `denominator_zero` and `denominator_negative`; with `D > 0` the ratio is compared directly. A package that omits either statement is refused. Named coverage metrics are sums of non-negative flows, so their denominators cannot be negative.
- **Zero obligations versus zero cash paid.** For a coverage denominator on the `cash_paid` basis, `D = 0` is `no_obligation` only when the corresponding *due* amounts in the same window and scope are also zero; if amounts fell due but nothing was paid, the class is `zero_paid_with_amounts_due`. Both are `DOMAIN_UNDEFINED` unless the package states an outcome for that class.
- **Unsupported combinations rejected.** Leverage-family metrics only with `<=`/`<`; coverage-family and level metrics only with `>=`/`>`; ratio thresholds must be > 0; `defined_*` metrics state their direction explicitly.
- **Required cure amount** (CD10a, records only, no cash). Computed only for the supported profile: mechanic `ebitda_deemed` on a metric in which TTM EBITDA enters exactly once, unsigned and uncapped (gross/net leverage denominator; coverage and debt-service numerator; minimum EBITDA), or mechanic `debt_repayment` on gross leverage. The record distinguishes the **boundary amount** `x*` from sufficiency:
  - inclusive operator, no rounding: `x*` is the minimum sufficient amount (`boundary_sufficient = true`);
  - strict operator: `x*` is an infimum and is not itself sufficient (`boundary_sufficient = false`; no minimum sufficient amount exists);
  - rounding stated: sufficiency is **not established** (`required = undefined`, reason `rounding`);
  - any other profile (caps, adjustments, defined metrics, debt cure on net leverage or coverage): `required = undefined` with the reason.
  `amount_within_cap` is `true` only if a sufficient amount ≤ `max_amount` provably exists, `false` if provably none, otherwise `null`.

### CV1/CV4 — start-of-day basis, binding and integrity

- **Start-of-day basis** (`start_of_day`) binds the *actual prior closing stock observation*: the ledger state at the end of day `M − 1` (the last ledger row dated ≤ `M − 1`; per-facility principal from events dated ≤ `M − 1`, reconciled to that row). Flow items keep the **reporting-period endpoint `M`** (the period the compliance certificate covers), and the release rule is the engine snapshot of `M`: availability `R = M + lag`. If `M − 1` precedes closing, or the engine snapshot of `M` is missing, the test is `NOT_TESTABLE`; the latest snapshot is never substituted.
- **Source date versus measurement date.** Every measurement record carries both `measurement_date` (the contractual `M`) and `stock_source_date` (`M` or `M − 1`).
- **Binding to independently expected identities.** A covenant record's binding holds the expected identities: path id, result fingerprint, contract, feed and time-grid fingerprints, covenant package fingerprint, input and convention fingerprints, execution mode and monitor version. `verify(expected=...)` compares the binding with identities supplied **by the caller from independent sources** (the batch, the contract and the outcome), and recomputes the record digest; a self-consistent record of another path or contract fails. Measurement snapshots carry content hashes that the records reference.
- **Legacy sequence preserved.** No covenant date is added to the engine calendar (sidecar); the identity tests compare ledgers, events, outcomes and economic fingerprints with and without monitoring.

### CV3 — censoring, unknowns, same-day order, notices

- **Censoring never erases unknowns.** Per output: a determined event anywhere ⇒ `KNOWN_EVENT`; otherwise, any at-risk test or clock that was `NOT_TESTABLE`, `DOMAIN_UNDEFINED` or `UNDETERMINED` ⇒ `UNKNOWN`, even if the path later ends; only a fully determined history counts as `KNOWN_NO_EVENT` for the while-alive outcome. The censoring reason is always recorded.
- **Known pending periods.** An open episode whose clocks are determined and whose `D_e` falls after the path end is a *known* non-EoD while alive (censored), not unknown.
- **Same-day order.** In the observational core the only same-day interaction that can change a state is a test on the determination date of an episode that the contract cures by subsequent compliance. Such a package must state `same_day_order` (`test_before_determination` or `determination_before_test`); otherwise it is refused. All other same-day events are order-independent.
- **Notice validation and causality.** Notice inputs are validated: a delivery date before the breach identification date is refused; an assumed delivery must lie within `[B, N_d]`. States are recorded as dated transitions whose dates are never earlier than the information they use: a late delivery on day `x > N_d` records `NOT_DELIVERED_BY_DEADLINE` from `N_d + 1` and `LATE` from `x`; it never rewrites earlier states. Late- and missing-notice clock rules are taken from the package (`clock_from_deadline`) or the clock is `UNDETERMINED` (contract silent).
- **Cure by subsequent compliance** closes an episode only before its `D_e`; an EoD, once determined, is not cured by a later passing test (waivers are V0.8).

### Deferred items (not implemented; noted for later tranches)

CV7/CV8 accounting of `NOT_AT_RISK`, censoring, zero conditional denominators and first-event timing uncertainty; B-minus-A orientation for paired outputs (G17 will be restated when CV8 is approved). CV9/CV10: `F` on or after the triggering determination and causally available. None is implemented here.

## 3. Core scope

**Executed (observational):** maintenance covenants with metrics `gross_leverage`, `net_leverage`, `interest_coverage`, `debt_service_coverage`, `minimum_ebitda`, `defined_ratio`, `defined_level`.

**Refused with a reason (not executed; disclosed):** springing activation and `minimum_liquidity` (CV5); `fixed_charge_coverage` and any `capex` item (no capex line in the dated ledger); EBITDA windows other than 12 trailing months (the engine snapshot provides the TD36 12-month measure only); `interest_accrued` and accrued-unpaid-interest items; dated analyst inputs (no input channel in the core); incurrence covenants (CD19); early-warning overlays (CD21 deferred); consequences of any kind (CV9/CV10, V0.8); cure exercise (CV6); business-day periods; lag < 1; `T < R`; intermediate measurement points; contract-silent measurement basis without an accepted convention (not executed).

**Records produced per path:** test determinations bound to snapshots; breach episodes with notice, grace and cure clocks; contractual EoD determinations; conditional-rights records (eligible, exercisable, never exercised); cure-right records (CD10a); outcome classes for test failure and contractual EoD. **No aggregate reporting** (CV7) and **no attribution** (CV8).

## 4. Execution mode and scope labels

Mode `observational`; additive label `covenants_observed_not_enforced`. The contract's `evaluation_scope`, the outcome's scope and every existing disclosure are unchanged; covenants in the representational contract terms remain unexecuted and still require their acknowledgement.
