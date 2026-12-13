# PIK policy implementation specifications (V0.4.2 — specification only)

**Status: NOT IMPLEMENTED.** V0.4.2 represents these policies in the contract schema and the execution gate refuses them (`UnsupportedContractError`). Nothing here is approximated by the engine. Implementing any of them needs a separately approved milestone and owner answers to the decisions K1–K7 below.

Supported today (unchanged from V0.3): `cash_pay_only` (term loans and revolvers) and `scheduled_pik` (**term loans only**). Revolver `scheduled_pik` is refused under owner decision **R1**: a temporary supported-feature limitation. Future revolver PIK behaviour is set by the submitted contractual provision, through the policies below.

**Principle.** These policies are **not interchangeable**. A contract states which one applies. If the language doesn't settle it, the analyst records an `ambiguous` issue, and a material open issue blocks execution. The engine never picks a "closest" policy.

## Shared timing (consistent with METHODOLOGY §3)

- PIK accrues on the **opening** balance at the PIK rate. Cash interest and commitment fees are also calculated on opening balances.
- Capitalised PIK is added at **year-end**, after revolver draws (step 8 today).
- PIK accrued in a year is deductible for tax in that year (current engine treatment; owner decision K7 confirms or changes it).
- Every unit of accrued PIK is either capitalised or paid in cash. It is never dropped or counted twice (reference test `test_cases_conserve_pik`).
- Conditions are tested on information known **at the start of the year**, meaning prior year-end values (K5). This avoids look-ahead.

## 1. `pik_capitalized_within_commitment` (revolvers)

PIK is capitalised into the revolver's drawn balance. It therefore uses undrawn commitment and shrinks the commitment-fee base. **Parameters:** `pik_rate`, `when_capacity_exhausted` ∈ `cash_pay_fallback` | `event_of_default` | `not_specified`.

- `cash_pay_fallback`: PIK that doesn't fit is paid in cash that year. It joins mandatory debt service and the payment-default test, ranking as interest (decision Q6).
- `event_of_default`: the excess triggers a **contractual** event of default. This is not a payment default, and its consequence follows the V0.7/V0.8 architecture (CONTRACT_EXECUTION_ARCHITECTURE.md).
- `not_specified`: **refused.** The analyst must resolve the gap first.

**K1 (owner): which comes first on limited capacity, liquidity draws or PIK capitalisation?** Option A, draws first and then PIK, matches today's step order and protects liquidity. Option B, PIK first, matches agreements where capitalisation is automatic on the interest date.

| Case | Assumes | Year 1 numbers (commitment 100, ref 5%, spread 4%, PIK 3%, fee 0.5%) |
|---|---|---|
| PIK-W1 | K1 = A, ample room | Opening 90: cash interest 8.10, fee 0.05, PIK 2.70 capitalised, closing 92.70. Year 2: 8.343 / 0.0365 / 2.781 → 95.481 |
| PIK-W2 | K1 = A, fallback | Opening 97, draw 1.5: interest 8.73, fee 0.015, PIK 2.91 → 1.50 capitalised, **1.41 paid in cash**, closing 100 |
| PIK-W3 | K1 = B, fallback | Opening 97: PIK 2.91 all capitalised, then **only 0.09 drawn** of the 1.5 needed, closing 100. The liquidity shortfall remains |

W2 and W3 show that K1 changes cash, liquidity status and possibly default timing. The choice is material.

## 2. `pik_capitalized_outside_commitment` (revolvers or term loans)

Capitalised PIK forms a separate balance that does **not** use the drawing commitment. **K2 (owner, or set per contract): does the PIK balance bear interest, and is it excluded from commitment usage and the fee base?** Usually it does bear interest and is excluded. A per-contract parameter may be better than a global rule.

| Case | Assumes | Numbers (commitment 100, opening drawn 99, ref 5%, spread 4%, PIK 3%, fee 0.5%) |
|---|---|---|
| PIK-O1 | K2 = interest-bearing, excluded | Y1: interest 8.91, fee 0.005, PIK 2.97; drawn 99, PIK balance 2.97, total 101.97, undrawn **1.0**. Y2: interest 9.1773, PIK 3.0591, total 105.0291 |

Engine impact: the facility state needs a second balance, which affects recovery claims, leverage and reconciliation identities. Recovery ranks the PIK balance with its facility unless the contract says otherwise.

## 3. `conditional_pik_toggle` (term loans first)

In a toggled period, interest is paid in kind. **Parameters:** `pik_rate`, `toggle_condition` ∈ `borrower_election` | `leverage_above` | `liquidity_below`, `max_toggle_periods`.

- **K3 (owner, schema extension): toggle economics.** Agreements differ. Interest may be wholly PIK at all-in rate plus a premium, split cash/PIK, or a stated PIK margin replacing the cash margin. V042-CONTRACT-1 has only `pik_rate`, so implementation needs a schema minor version adding e.g. `toggle_treatment` and `toggle_premium`. The reference cases assume "all interest PIK at all-in rate + 0.75%".
- **K4 (owner): how is `borrower_election` decided in simulation?** It could be an analyst-specified schedule, a deterministic rule (e.g. elect when cash after mandatory service would fall below minimum), or a future intervention policy (V0.8). This is behavioural, so it needs approval.
- **K5:** `leverage_above` / `liquidity_below` are tested on the prior year-end (no look-ahead).

| Case | Assumes | Numbers (TL 100, ref 5%, floor 0, spread 6%) |
|---|---|---|
| PIK-T1 | elections every year, max 2 | Y1 PIK 11.75 → 111.75; Y2 PIK 13.130625 → 124.880625; Y3 limit reached: cash interest 13.73686875 |
| PIK-T2 | leverage above 6.0x, prior year-end | Y1 (5.5x) cash 11.00; Y2 (6.2x) PIK 11.75 → 111.75 |

## 4. `pik_with_cash_fallback` (term loans first)

PIK is capitalised unless a restriction applies, and then that year's PIK is paid in cash. **Parameters:** `pik_rate`, `capitalization_restriction` ∈ `commitment_exhausted` | `leverage_above` | `not_specified` (refused).

| Case | Assumes | Numbers (TL 100, ref 5%, spread 6%, PIK 2%, restriction leverage > 7.0x) |
|---|---|---|
| PIK-F1 | prior year-end test | Y1 (6.5x): PIK 2.00 capitalised, cash interest 11.00 → 102. Y2 (7.4x): cash interest 11.22 **plus PIK 2.04 paid in cash** |

## Further owner decisions

- **K6:** whether PIK paid in cash under a fallback ranks as interest (proposed: yes, Q6 ordering) and whether a failure to pay it is a payment default (proposed: yes, like any unpaid cash interest).
- **K7:** tax deductibility timing of PIK. Today PIK is deducted when accrued. This is relevant with F1 (no NOLs).

## Reference tests

`tests/reference/pik_policy_cases.json` holds every case above. `tests/test_pik_policy_reference.py`:
1. re-derives every value with an independent mini-calculator, so the spec's arithmetic is checked;
2. checks that accrued PIK = capitalised + paid in cash in every case;
3. asserts each policy is represented and **refused** today.

When a policy is implemented, a new test must run these cases through the engine, for the adopted K-options, and match them to 1e-10. The refusal test for that policy is then replaced, not deleted silently.

## Proposed implementation order

See docs/V05_IMPLEMENTATION_PROPOSAL.md §14. In summary: shared infrastructure, then term-loan toggles on an analyst election schedule, then term-loan cash fallback, then metric-conditioned toggles, then revolver within-commitment PIK (after F2), then outside-commitment PIK, then behavioural elections (V0.8). This is a proposal only.

## Implementation outline (for the future milestone)

1. Add a per-facility `interest_policy` object to the V0.3 facility terms (default `scheduled`, which is today's behaviour). Today's results must stay bit-identical, and every existing test keeps passing.
2. Implement the policy step in `step_year` at the point fixed by K1. Add the second balance for K2.
3. Extend reconciliation: debt roll-forward including PIK capitalised and PIK paid in cash, and the PIK conservation identity.
4. Flip `supported_for` in `contracts/registry.py` only for the facility types implemented, in the same commit as the tests.
