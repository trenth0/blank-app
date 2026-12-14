# V065-TIME tranche III validation record

Synthetic data only. This records the testing that was **actually executed** for tranche III (T5–T7). It is not institutional validation, professional approval or analyst review. No mutation campaign beyond the targeted planted defects listed here was run.

## Reference cases (actual dated ledger runs)

| Case | Where | Result |
|---|---|---|
| T3 dated outcome | tests/test_dated_outcomes.py | default 2027-06-30, first missed interest 2.0, EAD 102.0, recovery undetermined (no released LTM) |
| T8 | tests/test_dated_outcomes.py | claims 100.75 / 50.458333; distributable 100.6; first lien 100.6, second lien 0; lender EAD 40.30, recovery 40.24, claim loss 0.06, principal loss 0; valuation on the 2027-06-30 LTM (never the default-date or year-end measure) |
| T8c | tests/test_dated_outcomes.py | no history: recovery undetermined, default counted, lender loss-positive = undetermined (not false) |
| T8d | tests/test_dated_outcomes.py | receipt 2028-07-31 (after the horizon, kept); 366 and 577 ACT/365F days; lender PV 36.572267 at default and 34.611746 at closing |
| T10a | tests/test_dated_outcomes.py | original lender receives 50.375 and exits 2027-06-30; later borrower default gives no lender exposure or loss |
| T10b | tests/test_dated_outcomes.py | replacement investment 30 (entry 2027-06-30); EAD 30.225, recovery 18.135, claim loss 12.090, principal loss 11.865 |
| T12 | tests/test_dated_compare.py | default quarters from the ledger (A: -, Q2, Q3, Q3; B: -, Q2, Q4, -); PD 75%/50%, EL 37.5/25.0 (illustrative fixed loss), ΔPD -25 pp, ΔEL -12.5, n00 1 n01 0 n10 1 n11 2, P3 later, avoided-default effect -12.5 |

## Staged legacy annual-equivalent validation (tests/test_dated_validation.py)

- Deterministic shipped scenarios (base, downside, severe) under the `legacy_annual` validation map: default year and every facility's EAD, recovery, claim loss, principal loss and lender claim loss equal the legacy engine to 1e-9 (downside and severe default; base performs).
- Stochastic paths (30 paths each on base and downside anchors, zero intra-year volatility): each path's default year, borrower and lender EAD and claim losses, and the expected loss equal the legacy V0.5 outcomes to 1e-9 over the six settled years.
- Earlier stages (tranche II): cash, debt, draws, repayments, sweeps, refinancing and taxes (tests/test_dated_full_structures.py).

## Seeded randomized invariant tests

- 8 seeded random structures (random.Random(20261214)): spreads on all three facilities, first-lien amortization 1–10%, second-lien recovery rank 1 or 2 (equal ranking with the first lien), revolver commitment 10–40, second-lien lender participation 0 or 25%; anchors base/downside/severe; history present or absent; recovery delay 0–18 months; discounting on or off; 12 paths each (96 outcomes). Every outcome's invariants are re-verified (EAD components, recovery within [0, EAD], loss identities, lender recovery within lender claim, repaid lender positions without loss, valuation measure released before default, economic loss >= nominal), and the EL identity is checked where the population is complete.
- Also exercised elsewhere: zero-volatility deterministic samples, workers 1/2/4, refused execution paths, undetermined recoveries, leap-year discounting, stub periods (tranche II tests), PIK capitalization (shipped second lien), replacement lender investments (T10b).

## Planted-defect tests (each must be caught)

| Planted defect | Caught by |
|---|---|
| Double-counted PIK (EAD + extra) | outcome invariant (EAD = components) |
| Principal-only EAD | outcome invariant |
| Future or post-default snapshot used for valuation | refusal in `_valuation_measure` |
| Pro rata allocation across different recovery ranks | T8 expectation (lender recovery 40.24) |
| 30/360-style discount year fraction | T8d expectation (36.572267) |
| Silently dropped (refused) path | `DatedOutcomeSet` path-order check |
| Simple mean LGD instead of exposure-weighted | exposure-weighted identity check |
| Foreign feed planted in the cache | `PathBatch.feed` provenance check (tests/test_dated_batch.py) |
| Lost lender exit identity | T10a (exit date, no loss) |
| Different paths across alternatives | comparison refusal (tests/test_dated_compare.py) |
| Post-horizon receipt dropped | T8d / lender ledger test (receipt on 2028-07-31 present) |

## Known limitations found during validation

- With the shipped structure and a seven-year horizon, paths where the revolver is renewed at its maturity and the first lien later matures with a funding gap are **refused** (approved TII-R02 rule: revolver funding of maturity principal is not authorized). Such a set has no population PD/EL. The demonstration uses a five-year horizon; the benchmark uses a non-renewing revolver. Allowing revolver funding of maturity principal needs an owner decision.
- Annual-vs-dated differences are reported only as a labelled resolution reconciliation, never as paired effects (TD25).


## Owner decision and correction cycle 1

The owner accepted the documented performance shortfalls and outstanding measurements as a temporary exception for V0.6.5 (DECISIONS.md); further optimization is deferred until after the 2026-12-16 deliverable. Correction cycle 1 (TIII-R01 to R03) adds 25 regression tests (tests/test_dated_tiii_fixes.py: population immutability and batch binding, substituted feeds, stale recovery settings, wrong-grid tax allocation, overlapping attribution groups, strict alternative identity, comparison label and population checks). These are source-level tests and independent CI, not institutional validation.
