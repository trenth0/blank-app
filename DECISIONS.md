# Financial methodology decisions

Source: docs/METHODOLOGY.md section 11 and TASKS.md on merged V0.3. The owner retains final authority. Recommendations below are proposals, not approved model changes. Existing implemented D1, D6, D7, D8, Q1, Q2, Q3, Q5 and Q6 are preserved.

| ID | Open issue | Current convention | Proposed direction (requires owner approval) | Gate |
|---|---|---|---|---|
| F1 | Tax losses and interest deductibility | No NOL carryforward; accrued interest/PIK fully deductible | Configurable NOL balance, opening NOL, use limits and optional interest deduction cap/carryforward; no tax refunds unless explicit. Jurisdiction-neutral synthetic defaults, not tax advice. Test loss-to-profit paths. | Before V0.5 aggregate risk; V0.4 generation independent, existing synthetic integration smoke tests only |
| F2 | Revolver availability in distress | Draws allowed to commitment | Explicit contractual borrowing base, draw stops, covenant conditions and waiver rules; distinguish committed vs usable liquidity. | Before covenant-linked liquidity modeling; disclose in V0.5 |
| F3 | Term-out of nonrenewed revolver | Cash or renewal only | Explicit optional term-out/refinancing permission, terms and market capacity; no assumed rescue. | Before relying on term-out cases |
| F4 | Scenario-dependent renewal | Facility-level renewal and market availability | Preserve contractual eligibility separately from scenario-specific renewal availability/terms. | Before scenario-dependent renewal modeling |
| F5 | Rank/pricing of replacement debt in partial closing | Inherits replaced facility rank and floor; market spread; no fees/OID | Explicit replacement rank, pricing, fees, and funding conditions; no automatic priming assumption. | Before analyzing alternative partial closing claims |
| F6 | Recovery timing/discounting | Face-value recovery in default year | Distinguish nominal claim loss, recovery delay and present-value loss; configurable timing/discount rate, no double counting. Initial V0.5 nominal EL only if approved; IRR requires dated recovery cash flows. | Before V0.5 reporting definitions approval; PV/IRR before V0.9 |
| F7 | Coverage test rate on nonmaturing debt | Replacement rate applied to all debt | Deduct interest on surviving facilities at their own modeled rates from allowed interest budget, then size new debt; preserve leverage constraints. | Before revised refinancing capacity methodology |

## V04-PATHS items for owner confirmation (raised during implementation)

| ID | Question | Current treatment in V04-PATHS PR | Gate |
|---|---|---|---|
| P1 | Example persistence and bounds | DEVELOPMENT_QUEUE.md gives example volatilities and a correlation matrix but no example persistence or bounds. `examples/simulation_example.json` uses persistence 0.5, margin bounds [-0.5, 0.6] and rate bounds [0.0, 0.2] as clearly labelled illustrative placeholders. No methodology depends on these values. | Confirm or replace when reviewing the V04-PATHS PR |
| P2 | Cross-environment reproducibility | Exact regeneration is guaranteed only on the same NumPy version and platform; the saved, fingerprinted path set is treated as the canonical record (docs/METHODOLOGY.md §12.6). Observed: identical fingerprints for NumPy 2.2.6, 2.5.3 and 2.5.5 on one Linux x86_64 machine. | Confirm this is acceptable for V05/V06 comparisons |

V0.4 statistical method proposal is in DEVELOPMENT_QUEUE.md. Owner merge of coordination PR approves V04-PATHS scope only; it does not approve F1–F7 or V0.5+.

Lower-priority open items remain documented in docs/METHODOLOGY.md: D3, D13, Q7–Q10, capex feedback, and replacement floor/sweep eligibility.

## Decision record template

- ID:
- Question and financial consequences:
- Alternatives:
- Recommended treatment:
- Owner decision / date / source:
- Implementation PR:
- Tests / validation:
