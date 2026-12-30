# Contract schema reference (V042-CONTRACT-1, V05-CONTRACT-2)

`V05-CONTRACT-2` (V0.5.3) is `V042-CONTRACT-1` plus two executable borrowing-availability types (decision F2). `V042-CONTRACT-1` documents are still accepted and normalize exactly as before, so their fingerprints are unchanged. A V0.3 financing block with an `availability` restriction converts to a `-2` document; one without converts to `-1`.

**Dependency resolution (`-2`, V0.5.4).** An open dependency may carry `resolution = {method: economic_inputs_reconciled | documented_assumption, economic_inputs_fingerprint, analyst, reason, assumption?}` (`assumption` is required for, and only allowed with, `documented_assumption`). It is recorded only through the change operation `resolve_dependency(dependency_id, payload)`, which leaves the terms unchanged (empty diff), creates a child version and moves it to schema `-2`. A dependency counts as resolved **only** for an evaluation whose economic-input fingerprint (credit_engine/economics.py) equals the one in the resolution; for any other inputs it is unresolved again. An evaluation is complete only when every dependency is resolved; otherwise `acknowledge_dependencies=True` gives a labelled partial-contract illustration. Traces list `resolved_dependencies` (method, analyst, reason, assumption). The analyst name is recorded, not authenticated: authentication must live outside the document payload (future work).

The contract schema is the **stable interface** between future deal ingestion (System B: documents, extraction, analyst confirmation) and the quantitative engine (System A). Code lives in `credit_engine/contracts/`. It uses the standard library only, so NumPy is needed only to evaluate stochastic paths. Example: `examples/contracts/synthetic_deal_contract.json` is built from the synthetic agreement and deal sheet in the same folder. All three are **fictional**.

```python
from credit_engine.contracts import (ContractVersion, financing_to_contract, contract_to_financing,
                                     forecast_contract, evaluate_contract_path, apply_change, ChangeRequest)
```

## 1. Three outcomes for every submitted term

| Outcome | Meaning | What happens |
|---|---|---|
| **Invalid** | Malformed, contradictory or unknown (missing field, unknown key, PIK rate on a cash-pay policy, commitment on a term loan, formula in a threshold) | `ContractValidationError` listing **every** problem; no version is created |
| **Unsupported** | Valid and representable, but the engine can't execute it faithfully (revolver PIK — R1, toggle PIK, borrowing base — F2, quarterly tests…) | The version exists and can be stored, compared and changed. `contract_to_financing` refuses with `UnsupportedContractError` listing every reason. **Nothing is approximated.** |
| **Supported** | Equivalent to V0.3 financing inputs | Executes through the unchanged engine |

## 2. Document layout

| Block | Contents | Used in calculations? |
|---|---|---|
| `contract_schema_version` | `"V042-CONTRACT-1"` or `"V05-CONTRACT-2"` (needed for `limit_schedule` and `metric_draw_stop`) | — |
| `contract_id` | `[A-Za-z0-9][A-Za-z0-9._-]{0,63}` | — |
| `version` | `number`, `context` (`origination`/`amendment`), `parent_version_fingerprint`, `effective_year` (amendments only), `description`, `change_log`, `open_dependencies` | No |
| `terms` | Normalized financial terms (§3) | **Yes — the only block that is** |
| `documents` | `document_id`, `document_type`, `version`, `sha256`, `title` | No |
| `provenance` | per term: `term_path`, `document_id`, `page`/`section`, supporting `text`, `extraction_confidence`, `interpretation`, `analyst_confirmed`, `confirmed_by`, `superseded_in_version` | No |
| `issues` | `missing` / `ambiguous` / `unsupported` terms: `material`, `status` (`open`/`resolved`), `description`, `resolution`, `superseded_in_version` | Gate only: an **open material** issue blocks execution |
| `overrides` | analyst override: `term_path`, `original_value`, `value` (must equal the term), `reason` (required), `analyst` | No |

**Confidence scores are informational only.** They never block or permit execution and never establish contractual validity (tested: confidence 0.10 still executes). Analyst confirmation and issue resolution are the controls.

## 3. Terms

### Facilities (`terms.facilities[]`, order preserved)

**Order matters.** Revolvers are drawn in listed order (Q7), so facility order is part of the terms fingerprint. It is also an explicit term path, `/terms/facility_order` (the list of ids), that appears in every diff and change log, can carry provenance, and can only be changed by `replace_structure` (V042-R02). Covenants are sorted by id because their order has no economic meaning.

| Field | Notes | V0.3 field |
|---|---|---|
| `id`, `type` (`term_loan`/`revolver`), `label` | id and type are protected from change requests | same |
| `principal.opening_funded` | funded at closing | `opening_principal` |
| `principal.commitment` | revolvers only (required) | `commitment` |
| `ranking.repayment_priority`, `ranking.recovery_priority`, `ranking.seniority_label` | label is descriptive | same |
| `lender_participation` | the lender's share, 0–1 | `lender_share` |
| `interest.reference_rate` | `scenario_reference_rate` (supported), `other_benchmark` (unsupported) | — |
| `interest.cash_spread`, `interest.rate_floor` | | same |
| `interest.policy` + parameters | see §4 | `pik_rate` |
| `amortization.pct_of_original_per_year` | number or per-year list; revolvers must be 0 | `amortization_pct` |
| `maturity_year` | | same |
| `fees.commitment_fee` (revolvers), `fees.origination_fee_pct`, `fees.oid_pct` (term loans, V05-CONTRACT-2), `fees.amendment_fee_pct` | amendment fees > 0 are unsupported; OID and origination fees are executed (METHODOLOGY 29) | `commitment_fee`, `upfront_fee_pct`, `oid_pct` |
| `sweep_eligible` | | same |
| `borrowing_availability` | `{type: full_commitment}` (supported; **takes no parameters**). Schema `-2` only, supported: `{type: limit_schedule, limit: x or one per year, deficiency_treatment: no_new_draws_only \| mandatory_prepayment \| not_specified}` and `{type: metric_draw_stop, condition: {metric, operator, threshold}, observation: prior_year_end, first_year: {treatment: opening_value, value} \| {treatment: block_new_draws \| permit_new_draws}, undefined_metric_treatment: block_new_draws \| permit_new_draws}`. Refused (represented, never approximated): `borrowing_base`, `draw_stop_conditions`, deficiency treatments other than `no_new_draws_only`, the `minimum_liquidity` metric (circular), and renewal of a restricted revolver. Revolvers only. Each type accepts only its own parameters from closed registries (V042-R01). Execution: docs/METHODOLOGY.md §3.2 | — |
| `replacement` | `lender_share`; revolvers also `renew`, `commitment`, `spread`, `commitment_fee`, `term_years` | `replacement` |

### Structure-level terms

`cash_sweep` {`method`, `pct`, `leverage_step_downs` (unsupported if non-empty)}, `revolver_cash_management.repay_from_excess_cash`, `maturity_funding` {`method`, `cash_contribution`}, `maturity_shortfall_treatment`, `covenants[]`.

## 4. Interest policies (`credit_engine/contracts/registry.py`)

| Policy | Parameters | Executable for |
|---|---|---|
| `cash_pay_only` | — (normalized `pik_rate` 0) | term loans, revolvers |
| `scheduled_pik` | `pik_rate` | **term loans** (revolvers: R1) |
| `conditional_pik_toggle` | `pik_rate`, `toggle_condition`, `max_toggle_periods` | none yet |
| `pik_capitalized_within_commitment` | `pik_rate`, `when_capacity_exhausted` | none yet (revolvers only) |
| `pik_capitalized_outside_commitment` | `pik_rate` | none yet |
| `pik_with_cash_fallback` | `pik_rate`, `capitalization_restriction` | none yet |

The policies are **not interchangeable**. Specifications and reference cases are in `docs/PIK_POLICIES_SPEC.md`.

## 5. Covenants and other rules (represented; executed from V0.7 at the earliest)

All of these come from closed registries. **No formulas, expressions or code from documents are ever evaluated.**

- `category`: `early_warning` (internal lender signal, `notify_only`, no remedies or grace), `maintenance_covenant`, `incurrence_covenant`, `event_of_default` (must include the `event_of_default` consequence). Contractual categories must state their consequences and cannot use `notify_only`. This keeps internal warnings separate from contractual covenants and events of default.
- `metric`: `gross_leverage`, `net_leverage`, `interest_coverage`, `minimum_cash`, `minimum_liquidity`, `minimum_ebitda`. Each has a registry definition. `metric_definition` records the agreement's own definition text, while `registry_definition` must equal the metric. A mismatch with the agreement is recorded as an issue, not as a formula.
- `operator` (`<=`, `<`, `>=`, `>`), `threshold` (number or `{"schedule": [{from_year, value}]}`, starting at year 1), `test_frequency` (`annual`, `semi_annual`, `quarterly`, `monthly`), `effective` {`first_test_year`, `last_test_year`}, `activation_condition` (`always`, `revolver_utilisation_above`), `grace_period_days`, `cure_period_days`, `equity_cure` {`allowed`, `max_uses_total`, `max_consecutive`, `max_amount`}.
- `consequences`: `notify_only`, `pricing_step_up`, `borrowing_block`, `cash_sweep_increase`, `default_interest`, `event_of_default`.
- `negotiated_remedies` (potential, never automatic): `waiver`, `waiver_with_fee`, `covenant_reset`, `pricing_amendment`, `maturity_extension`, `additional_collateral`, `equity_cure`.

**Execution today.** Covenants are not executed. Evaluating a contract that has covenants needs `acknowledge_unexecuted_covenants=True` (the literal boolean), and the trace lists them. If any is contractual, the trace marks the run `partial_contract_illustration` (§8). Time resolution is reported explicitly: the engine is annual, so `quarterly`/`semi_annual`/`monthly` tests and grace or cure periods under a year are flagged as **not representable**. Annual results are never treated as equivalent to them.

## 6. Fingerprints and immutability

- `terms_fingerprint` = SHA-256 of the canonical JSON of the normalized terms. Equivalent documents (defaults spelled out, ints vs floats, covenant order) give the same fingerprint. Facility order does not, because it is economic.
- `provenance_fingerprint` covers documents, provenance, issues and overrides.
- `version_fingerprint` covers schema, contract id, version metadata (including the parent fingerprint) and both fingerprints above. Version 1's fingerprint is pinned by a golden test.
- `ContractVersion` is immutable. Attributes can't be set or deleted, `document()`/`terms` return copies, copy returns itself, pickling is refused, and equality is by version fingerprint. Normalization is idempotent.
- `document_hash_problems(version, {document_id: path})` checks source files against the recorded SHA-256. A match proves the cited document is the one supplied. It doesn't prove the interpretation, which is the analyst's confirmation.

## 7. Change requests (`apply_change`)

| Operation | Target | Notes |
|---|---|---|
| `set_facility_term` | `facility_id`, `field` (e.g. `interest/cash_spread`, `principal/opening_funded`) | `id`/`type` protected; interest policy & PIK fields refused here |
| `set_interest_provision` | `facility_id`, complete interest block in `payload` | the PIK provision changes as a whole |
| `add_covenant` / `remove_covenant` / `set_covenant_threshold` | covenant | |
| `replace_structure` | complete `terms` in `payload` | |

Every change needs a `reason` and `requested_by`. It produces a new child version (number + 1, parent fingerprint, change-log entry with changed paths) and a `ChangeResult` with the before/after **diff**. The original version is untouched.

- **Stray-change guard:** any changed path outside the operation's declared target is refused, including a change to `/terms/facility_order`. Planted leaks and silent reorders are tested. A deliberate reorder through `replace_structure` is disclosed in the diff and in the change log as `facility_order_change`.
- **Only `/terms` is addressable.** Operating forecasts, scenarios and saved path sets can't be reached by a change. Tests confirm the path-set fingerprint and the assumptions are unchanged.
- **Dependencies:** a change to funded debt adds an open `sources_and_uses` dependency. Opening cash, sources and uses, and saved paths are **not** silently changed. Execution then needs `acknowledge_dependencies=True`, and the trace records it.
- **Origination vs amendment:** `context="origination"` revises the deal before closing. `context="amendment"` needs `effective_year` and records a contractual amendment during the simulated investment. Amendment versions are stored but **not executable** until V0.8, and an origination change can't be stacked on an amendment.
- **Provenance:** records for changed terms are kept and marked `superseded_in_version`, never deleted. The same applies to issues. An open material issue **still blocks** after its term changes, until it is explicitly resolved. Overrides of changed terms move to the change log as `superseded_overrides`.
- `verify_lineage([v1, v2, …])` returns problems for broken parent chains, numbering or mixed contracts.

## 8. Adapter and traceability (`adapter.py`)

**Fail-closed execution coverage (V042-R01).** Every leaf of the normalized terms must fall into one of four groups: executed by the adapter; descriptive (labels); executable only at a neutral value (reference rate = scenario rate, supported interest policy, zero amendment fees, `full_commitment`, no sweep step-downs); or covenants (gated by acknowledgement). Anything else is refused with `refused rather than ignored`, including fields added to the schema later.

**Acknowledgements (V042-R03)** must be the literal `True` or `False`. Strings, numbers, `None`, NumPy booleans and objects raise `InvalidAcknowledgementError` at every public boundary.

`financing_to_contract(financing, contract_id, forecast_years)` converts V0.3 inputs (`pik_rate > 0` → `scheduled_pik`). `contract_to_financing(version, forecast_years, acknowledge_unexecuted_covenants=False, acknowledge_dependencies=False)` returns V0.3 financing for supported terms. It re-validates with `validate_financing` as defence in depth. Round trips are exact (tested on all shipped structures and 150 random structures).

`forecast_contract(assumptions, scenario, version, …)` and `evaluate_contract_path(path_set, path_id, version, …)` return `(ModelResult, trace)`. Results are **identical** to the direct V0.3 calls. The trace begins with `evaluation_scope`: `all_contract_terms_executed`, or `partial_contract_illustration` when a contractual covenant is not executed or an open dependency was acknowledged rather than resolved (owner clarification C7). It also gives `scope_limitations`. The trace links the result to `contract_id`, contract version and schema, the terms, version and provenance fingerprints, engine `MODEL_VERSION`, acknowledgements, unexecuted covenants and acknowledged dependencies. It also includes the economic-input fingerprint (deterministic), or the path methodology version, input fingerprint and path-set fingerprint (stochastic).

## 9. Timing terms (V065-CONTRACT-3, tranche I)

Dated timing terms are a separate document bound to one contract version by its version fingerprint (`credit_engine/timing/contract_time.py`; METHODOLOGY §16.2). They do not change this schema, its fingerprints or legacy execution; the validator here refuses a timing document, and no change request can add timing terms. Timing terms are representation only: the subannual debt engine is not implemented.

**Closing costs (FEE-1).** `terms.closing_costs_paid_from` is `opening_cash` (default, not stored) or `sources_and_uses`. It states whether OID and
origination fees reduce the borrower's opening cash, so changing them leaves no open dependency.

**Default remedies (RMD-1).** `terms.default_remedies` holds up to five blocks: `payment_grace`, `pik_toggle`, `principal_deferral`, `equity_cure`, `maturity_extension`.
It needs schema `V05-CONTRACT-2`, is stored only when present, and changes through the typed operation `set_default_remedy`. Fields and rules: METHODOLOGY section 30.
It is separate from a covenant's `equity_cure` and `negotiated_remedies`, which are recorded and not executed.
