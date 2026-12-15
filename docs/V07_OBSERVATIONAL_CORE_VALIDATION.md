# V0.7 observational covenant core — validation report (CV0–CV4)

Synthetic data only. This is software and financial validation, **not empirical calibration**. Local results are labelled as local; remote CI results are recorded in HANDOFF and in the PR #18 CLAUDE RESPONSE with the exact commit SHA.

## 1. Delivery discrepancy (CV-DELIVERY) — resolved

The commit `d80056e` labelled "CV4" changed only `.agent/LOCK`. The checkpoint script ran `git add .agent ${ADD:--A}`. With `ADD` unset this becomes `git add .agent -A`, which limits `-A` to the `.agent` path. As a result:

- `credit_engine/covenants/observe.py`, `tests/test_cov_cv4_observe.py` and the documentation updates stayed uncommitted in the local working tree;
- remote CI correctly ran 909 tests;
- the local 922-test run was never evidence of delivery.

**Resolution.** The original files were recovered unchanged from the working tree (not rebuilt) and pushed at `9249fd6` after merging `main` `d006da7` (no file differences). Exact-head CI ran 922 tests on Python 3.10, 3.12 and 3.13 and in clean-install (47 optional skips each), and 140 workspace tests. The checkpoint script now stages `.agent` and the payload separately. After every push it fetches the remote head and requires every file of the commit to exist there with identical content.

## 2. Defects found by the self-review and corrected

All corrections stay within the approved methodology (CD1–CD6, CD10a, CD12, CD13, CD15, CD17–CD20). Each has a regression test in `tests/test_cov_validation.py`.

| ID | Defect | Consequence before the fix | Correction |
|---|---|---|---|
| D1 | A test that could not be determined, inside a cure-by-compliance window, was ignored. | A later event of default was recorded as **known** although the undeterminable test might have cured the breach, so an unknown became a determinate event. | The episode records `compliance_cure_undetermined` and its EoD outcome is `undetermined`. A later passing test before the determination still cures it. |
| D2 | Every unknown test made the EoD outcome `UNKNOWN`. | Paths whose EoD outcome was actually determinable were left unknown: (a) unknowns during an open episode that cannot cure it; (b) unknowns so late that no new episode could reach a determination while the path is alive. | An unknown test counts only if no episode was open at its test date and `T + minimum period length` falls on or before the last alive day. |
| D3 | The term order of defined metrics changed floating-point sums and package fingerprints. | Listing order, which has no economic meaning, could change results at knife-edges and change identities. | Terms and cap bases are put in canonical order. |
| D4 | A tiny positive denominator overflowed to infinity. | `canonical_json(allow_nan=False)` and decimal rounding raised errors, crashing record creation. | Unbounded metric rule: the outcome follows the sign; no headroom or cushion is reported; cure amounts are reported only when finite. |
| D5 | Records were bound without the path set and were not checked against the outcome's own result, feed and grid identities. Replay accepted no expected identities. No full re-derivation check existed. | A self-consistent record or measurement set of another path or structure could be accepted by a caller that trusted it. | The binding now includes the path set, reporting lag and the outcome's result, feed and grid identities, and an inconsistent binding is refused. The batch verifies each record against independently supplied identities. Replay requires the expected result and path id. New `verify_observation` re-derives the record from the engine result and requires an exact match. |
| minor | A right triggered by a determination after path end was labelled `not_eligible_while_alive`, and clocks within an episode were not chronological. | Reporting clarity only. | The right is now labelled `censored`, and clocks are listed in date order. |

## 3. Financial metric review (B1)

| Metric | Definition used (profile) | Checked by |
|---|---|---|
| Gross leverage | funded principal (all or listed facilities, incl. capitalised PIK) at end of day `M` (or end of `M − 1`) / TD36 LTM EBITDA of `M` | C1, C2, C10, G5, G6; campaign reconciliation of 2,813 determinations to the engine's own snapshot debt and LTM EBITDA |
| Net leverage | debt − min(cash, cap) / LTM EBITDA; net cash passes; non-positive EBITDA with net cash is undefined | G3, G4, cap test |
| Interest coverage | LTM EBITDA / interest **paid** or **due** in `(M − 12m, M]` (+ commitment fees if stated); zero obligation and zero paid despite amounts due are undefined | C9, G1, G2 |
| Debt-service coverage | LTM EBITDA / (interest + scheduled and maturity principal, due or paid basis) | campaign; terms tests |
| Minimum EBITDA | level; absolute headroom; relative only over a positive threshold | C9, C10, G7 |
| Defined ratios and levels | signed capped sums; zero and negative denominators must be stated; canonical term order | defined-metric tests; D3 |
| Windows | stocks at the stock date; flows exactly over `(start, M]`, incomplete before closing → undefined | CV1 tests |
| Thresholds | schedule keyed by measurement date (or test date if stated); `NOT_APPLICABLE` before the first step | C12, schedule-edge test |
| Equality, strictness, rounding | contract operator; decimal rounding only with stated method; knife-edge flag | G5, G6 |
| Required cure amount | boundary vs sufficiency; undefined under rounding, caps or adjustments, defined metrics and unsupported mechanics; cap check strict/inclusive | C2, C9, C10, G5, G6, defined-metric test |

**Unsupported-provision review.**

| Limitation | 1. Why it exists | 2. Information needed | 3. Supportable from existing verified data? | 4. New methodology decision? | 5. Placement |
|---|---|---|---|---|---|
| Fixed-charge coverage / capex | The core sidecar reads ledger events; capex is not a ledger event. | Capex per day in the window and a definition: maintenance only, or maintenance + growth, financed capex excluded or not. | **Partly.** The bound operating allocation has monthly `maintenance_capex` and `growth_capex` after closing, but there is no pre-closing capex history, so TTM capex is undefined until 12 months after closing. | **Yes:** which capex items count (a CD1 profile extension) and the month-to-day allocation of capex to windows. | small CV2b extension with CV5/CV7 or separately |
| Accrued / accrued-unpaid interest | Accrual is closed only at period ends (P3 `interest_due`); intra-period accrual is not an event. | Daily accrual state per facility at `M`. | **No.** It would need either engine snapshot fields, which change legacy fingerprints, or a re-implementation of accrual in the sidecar, which duplicates approved engine methodology. | **Yes.** | defer; owner decision on a fingerprint-neutral engine export |
| EBITDA windows other than 12 months | The core reads the engine's own TD36 LTM snapshot measure. | Trailing measures of the needed window. | **3 and 6 months: yes.** `trailing_measure` supports `MEASURE_MONTHS = (3, 6, 12)` under the approved TD36 hierarchy, using the bound feed allocation and grid history. **9 months: no.** | 3/6: no (TD36 applies). 9: yes (TD36 extension). | 3/6: implementation omission, can be added in the next tranche; 9: deferred |
| Dated analyst inputs (add-backs) | No input channel or provenance contract exists. | Dated series, provenance, caps and analyst confirmation. | **No.** | **Yes:** input contract and cap semantics. | with CV11 (workspace) or a dedicated decision |
| Springing, liquidity | Revolver availability is not in the core sidecar. | Commitment history, drawn and effective limit. | **Yes:** reconstructible from events and terms (next-tranche proposal §1). | CD7–CD9, CD23–CD26 | CV5 |

## 4. Contractual lifecycle and temporal integrity (B2)

Covered by `tests/test_cov_cv3_monitor.py` and `tests/test_cov_validation.py`:

- **Measurement binding and timing:** exact measurement binding (G9); release lags and lag < 1 refusal; fixed and delayed test dates; missing intended snapshot (G10); later released snapshots ignored; start-of-day source missing.
- **Multiple tests and episodes:** independent covenants (C9); multiple episodes of one covenant; later compliant, unavailable and failing tests during an open episode; unknown test followed by a determinate one.
- **Periods:** grace-only, cure-only, zero-duration, serial and concurrent periods (G12, G13).
- **Notices:** unknown, missing and late notices, with silent and deadline rules; assumed notice within the window; invalid notice inputs refused (G15).
- **Same-day order:** same-day test and determination under both stated orders.
- **Rights:** eligibility versus exercisability; termination on cure.
- **Path end:** payment default before determination and horizon censoring.
- **No financial consequences:** an event of default creates no payment default, acceleration, recovery, default interest, draw restriction, equity or amendment (`test_eod_never_creates_financial_consequences`, and the campaign invariants on 10,000 paths).

## 5. Observational financial identity (B3)

With and without monitoring, the outcome-set fingerprint is identical. That fingerprint binds every `DatedOutcome` field: default dates and types, EAD, recovery, LGD inputs, claim and principal losses, lender figures. The result fingerprint, events, ledger, snapshots and default are also identical; together they bind:

- operating, financing, interest, fee, principal and tax cash flows;
- revolver draws and repayments;
- debt and cash balances.

Contract and outcome scope labels are unchanged. This was verified:

- on the shipped structure and three genuinely different variants (fast amortization, larger revolver, more expensive debt), in base and downside scenarios (`test_identity_matrix`, `test_ledger_level_identity_per_structure`);
- on deterministic zero-volatility paths;
- in the demonstration (no covenants / package A / package B identical on 200 paths);
- in the seeded campaign: 100 configurations, 10,000 paths, 0 identity failures.

The matrix covers:

- compliant paths;
- deteriorating headroom without breach;
- breaches with debt service current;
- events of default without payment default;
- events of default before payment default;
- payment default before determination (fixture and campaign censored episodes);
- undetermined clocks and untestable measurements.

## 6. Integrity and adversarial testing (B4)

The following are refused with explicit reasons:

- substituted snapshots: another date, another path, or altered values with hashes recomputed;
- whole-record and cross-path substitution;
- a record from another financing structure;
- another contract or package fingerprint;
- changed thresholds, definition profiles, notice inputs or conventions (they change the package or inputs fingerprint);
- an altered reporting lag;
- missing, reordered or edited determinations;
- a changed source observation date;
- stale records and stale measurement sets;
- self-consistent but incorrectly bound records;
- tampered serialized records.

Verification compares against identities supplied by the caller (outcome, result, path id, contract, package, feed, grid, path set, inputs, mode, monitor). `verify_observation` re-derives the full record. The record binds:

- economic path set, path id, feed, contract, financial outcome and result;
- time grid and reporting lag (the reporting calendar is part of the dated contract fingerprint);
- covenant package (definition profiles, thresholds, clocks, conventions) and notice inputs;
- execution mode, monitor version, measurement contents (hash per snapshot and set) and the ordered determinations (digest of the canonical record).

## 7. Reproducibility and numerical robustness (B5)

- Worker counts: records identical for 1, 2 and 4 workers.
- Replay after JSON serialization equals the in-engine records.
- Results do not depend on the listing order of covenants, rights, facility lists or terms (D3).
- Extreme permitted inputs: no NaN or infinity in records; near-zero denominators are handled (D4); negative EBITDA and net cash follow the stated domain classes.
- Unknown observations are never converted into compliance.
- Every refusal and unknown carries a reason.

## 8. Seeded synthetic stress campaign (B6)

Command: `python validation/covenant_stress_campaign.py --configs 100 --paths 100 --seed 70 --workers 2`. Full JSON report: `outputs/validation/covenant_campaign.json` (not committed). Local run on 2026-12-15: Python 3.13.18, Linux x86_64, 2 CPUs.

**Configuration mix:**

| Dimension | Values |
|---|---|
| Forecast scenario | base 34, downside 33, severe 33 |
| Horizon | 2030, 2031, 2032 (34 / 33 / 33) |
| Structure | 25 each of base, fast amortization, large revolver, expensive debt |
| Reporting lag | 1, 30, 45 and 60 days (25 each) |
| Opening leverage | four pre-closing EBITDA levels |
| Volatility | 10 zero-volatility (deterministic) configurations; the rest varied revenue, margin and rate volatility and intra-year volatility |
| Covenant package (six covenants per configuration) | random thresholds, operators, rounding, test frequency and test-date rule, basis (including contract-silent with and without convention), notice/grace/cure clocks, rights, cure terms and notice inputs |

Path seeds: `seed × 100000 + index`.

**Results:**

| Measure | Actual |
|---|---|
| Configurations completed | **100 / 100** (0 refused, 0 reconciliation failures, 0 errors) |
| Paths evaluated | **10,000** (5,622 performing, 4,378 defaulted, 0 refused) |
| Covenant records | 60,000 covenant-path records (53,200 executed; 6,800 not executed because a contract-silent basis had no accepted convention) |
| Test determinations | PASS 187,385; FAIL 193,937; NOT_TESTABLE 22,800; CENSORED 152,078; DOMAIN_UNDEFINED 0 |
| Episodes | EoD 33,618; unresolved (non-EoD) 5,038; undetermined 4,255; censored 152; cured by compliance 3 |
| Problems (identity, invariants, round trip, re-derivation, replay, reconciliation) | **0** |
| Sampled full re-derivation + replay | 500 paths, all equal |
| Gross-leverage reconciliation to the engine snapshot | 2,813 determinations, all equal |
| Malformed packages refused | 10 / 10 |
| Runtime | 298 s total; 1.9–5.4 s per configuration |

**Honest limitations of the campaign:**

- The random thresholds are tight relative to the shipped structure's roughly 8x opening leverage, so failures dominate. The counts describe the campaign's own random packages and say nothing about any real covenant package.
- No path produced non-positive LTM EBITDA or a near-zero denominator, so `DOMAIN_UNDEFINED` and the D4 path never occurred. These are covered only by unit tests.
- Cure by subsequent compliance closed only 3 episodes.
- Contract-silent conventions were exercised; incurrence and springing constructs were not, because they are refused.
- Nothing here is a statistical estimate or a calibrated frequency.

## 9. Review corrections CORE-R01 to CORE-R03 (review of 42509fc)

| Item | Defect | Correction | Regression tests (`tests/test_cov_validation.py`) |
|---|---|---|---|
| CORE-R01 | Replay accepted a self-consistent forged measurement set (rehashed after changing EBITDA, source date or lag) and returned a record; only a separate `verify_observation` call caught it. `observe_*` and `verify_observation` trusted a caller-supplied path id. | `replay` is now verified-only: it requires the trusted measurement-set fingerprint, and expected path, result, feed and grid are taken from the verified outcome. `observe_result` checks the path id, contract, grid, result and feed against the outcome binding. It refuses a result supplied for a refused path, and a missing result for a non-refused path. | `test_forged_but_self_consistent_measurements_rejected` (replay itself refuses), `TestCoreR01PathIdentity` |
| CORE-R02 | The cure window began on the breach date for every anchor. An undetermined clock or a possible earlier cure made the EoD outcome unknown even when the earliest possible determination fell after the path ended. | The window opens when the cure clock starts running and closes on its last day; eligibility is recorded separately. Undetermined windows and no-period cases are never "open". The earliest possible determination is tested against the path end before the outcome is called undetermined. | `TestCoreR02CureWindowsAndCensoring`, updated C6 assertion |
| CORE-R03 | Finite metrics could produce infinite relative headroom (tiny positive threshold). Stated rounding of large metrics raised `InvalidOperation`. Overflowing sums were unguarded. | Finiteness checks on every sum, cap and component (`NOT_TESTABLE` with reason). Decimal context exact for binary64. Unrepresentable diagnostics become `None` and are listed; the determination is kept. A final sanitizer removes any non-finite value. | `TestCoreR03NumericalBoundaries` |

Observational identity and replay equivalence were re-verified by the existing CV4 and identity-matrix tests. The broad campaign was not re-run (review instruction).
