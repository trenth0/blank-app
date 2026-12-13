# V0.5 adversarial validation (Block 4, owner instruction 2026-12-13)

**Goal:** try to break the new V0.5 engine. The checks use independent reference calculations, metamorphic properties, randomized inputs and deliberate corruption or mutation.

**Approach:** they target new functionality only. They complement, and do not repeat, the sub-step tests and the agent's V05-R01..R03 regression tests (`tests/test_review_v05.py`). The permanent tests are in `tests/test_adversarial_v05.py`, and the planted defects are in `validation/risk_mutations.py`.

All amounts are synthetic. No financial methodology was changed. Defects were fixed only inside the approved methodology.

## Strategy by area

| Area (owner priority) | Attack | Reference / oracle | Outcome |
|---|---|---|---|
| Default and loss aggregation | Path permutation, duplication (N → 2N), scaling all money by 3 | Metamorphic: frequencies and LGD invariant, money scales linearly | **No defect**: exact to 1e-12 |
| Rare-event interpretation | N = 1, coincident paths, zero volatility, zero losses with defaults | V05-R01 tests (agent) and V0.5.1 flags | Covered by existing tests; not repeated |
| Conditional EAD and LGD_EW | Independent plain-loop reference over randomized and engine outcome sets (existing); EL identity under scaling (new) | `tests/risk_reference.py` | **No defect** |
| Lender repayment and replacement | Exit then re-entry in one year; replacement of a replacement | Hand-traced engine chain (tl 40% → tl_r1 25% → tl_r1_r3 0%) | **No defect.** The V0.3 convention (lender share applies to the first replacement only) is confirmed and pinned |
| NOL accumulation, use, expiry | 400 random borrowers × random F1 settings | Separate pool algorithm recomputing use, tax, expiry, closing balance | **No defect** (≈260 cases checked) |
| Borrowing restrictions | 400 random borrowers × random F2 rules | Independent draw-capacity formula; draws ≤ capacity | **No defect** (≈700 revolver-years) |
| No look-ahead (whole engine) | Perturb operating and market inputs **after** year t | Prefix invariance: every row and facility row for years ≤ t identical | **No defect** (≈160 cases with F1/F2 active) |
| Restricted vs nominal liquidity | Deficiency (limit < outstanding) with no draws needed | Identical cash flows to the full-commitment run; capacity ≤ commitment-based undrawn | **No defect.** Labelling in METHODOLOGY §3.2 and the demo confirmed |
| Recovery timing and discounting | 500 random (EAD, R, τ, δ, r) | Closed form; monotone in δ and r; L_0 ≤ L_D; L_D ≥ nominal | **No defect** |
| Invalid or inconsistent outcome records | Every single numeric field change in path and facility records, **with hashes recomputed** (so only the semantic checks can catch it) | Fail-closed `outcome_problems` | **Defects found, fixed below** |
| Misclassified comparisons | Same arrays with different inputs, permuted ids, versions, lineage | V05-R02 tests (agent) | Covered; not repeated |

## Findings and fixes

**F-A (outcome boundary, within V05-R03 scope).** After the cycle-1 fix, the corruption fuzz showed that a rewritten outcome file with recomputed hashes could still change these fields undetected:
- distributable value;
- the lender's opening exposure, replacement funding and entry year;
- the lender's original exit year;
- a facility's created and closed years, recovery priority and (on censored paths) lender share.

New checks, each confirmed on 600 random engine cases before being enforced:
- **Recovery waterfall:** recovery ≤ distributable value, and recovery = distributable value whenever there is a claim loss.
- **Derived lender fields:** the exit year equals the closing of the last original lender position; the replacement entry year and replacement funding equal what the replacement facilities show.
- **Facility structure:**
  - an original facility exists at closing and replaces nothing;
  - a replacement is created later and names the facility it replaces;
  - created ≤ closed ≤ last year;
  - **a closed (repaid) facility has no exposure at default**;
  - recovery_priority ≥ 1.
- **Set level:** the lender's opening exposure equals the metadata on every path, and a facility's contractual attributes (type, cohort, replaces, created year, recovery priority, lender share) are identical on every path.

Fields that deliberately stay unconstrained, because checking them would need re-evaluating the path, and that are not used in any loss figure: original-facility `lender_funded` (revolver draws are path-dependent), and `distributable_value` **above** total claims when creditors recover in full.

**F-B (test fixtures).** Four synthetic fixtures were financially impossible:
- per-path lender shares in one set;
- an "exit" for a lender with no position;
- a repaid facility that still carried exposure;
- an opening exposure inconsistent with the metadata.

They were corrected, not the checks. The fixture builder now models an exit before default as the lender's facility being repaid, with the borrower defaulting on other debt. The cohort test now uses real engine outcomes from one contract.

**Mutation results:** `validation/risk_mutations.py` detects 39/39 planted defects, including 5 new outcome-boundary defects. Two of these initially survived, because a second check masked them or the fuzz did not reach them; targeted tests now isolate them.

## Correction cycle 2 (V05-R03b)

ChatGPT's re-review showed that coordinated multi-field rewrites could still pass. Two examples:
- principal loss zeroed at facility and path level;
- recovery shifted from a senior to a junior facility, or split non-pro-rata between pari-passu facilities, with all losses recomputed consistently.

The boundary now enforces the existing identities: principal-first principal loss, the per-facility bounds, and the recorded allocation recomputed with the approved waterfall from the recorded EAD, priority and distributable value. Before enforcing them, the waterfall recomputation reproduced every recorded recovery **exactly** (maximum difference 0.0) on 1,153 random engine defaults, 804 of them with more than one priority tier. Tests: `tests/test_review_v05_r03b.py`. They include hand cases checked against `recovery.distribute`: EAD 110 = 100 principal + 10 interest, recovery 105 → claim loss 5, principal loss 0; a senior/junior case; a pari-passu case. A forged file with recomputed hashes is rejected on load. The synthetic fixture builder now uses the principal-first formula. Mutation harness: 44/44.

## Limitations

- Hashes and semantic checks detect accidental or inconsistent changes. They do **not** authenticate where a file came from, or catch a deliberate, internally consistent rewrite (stated in `outcome_set.py`).
- The randomized campaigns are targeted (a few hundred cases each), not large stress campaigns. Unchanged V0.3/V0.4 components were not re-campaigned.
- Statistical coverage of the Wilson and bootstrap intervals was checked in V0.5.1 at moderate p. Coverage at very small p (rare events) is known to be weaker, and is disclosed through the rare-event flags rather than corrected (no new methodology).

## How to rerun

```
python -m unittest tests.test_adversarial_v05
python validation/risk_mutations.py        # expect 44/44
python validation/contract_mutations.py    # expect 29/29
```
