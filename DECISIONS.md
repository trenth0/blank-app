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

## V0.4.1 finding requiring an owner decision

| ID | Question and consequence | Alternatives | Current treatment (V0.4.1, fail-closed) |
|---|---|---|---|
| R1 | **PIK on revolvers.** Found by the V0.4.1 edge stress campaign. V0.3 validation accepted `pik_rate` on revolvers, but capitalised PIK can take a fully drawn revolver above its commitment, which the engine's own reconciliation check rejects. The engine refused the result (no wrong number was produced), but accepted inputs could not be evaluated. Minimal reproduction: revolver commitment 20, drawn 20, PIK 3%, no revolver paydown → 20.6 after year 1. | (a) Keep rejecting PIK on revolvers (revolvers are cash-pay). (b) Allow capitalised PIK outside the commitment (the limit applies to drawings only). (c) PIK counts against the commitment and switches to cash interest once the revolver is full. | **Validation rejects `pik_rate > 0` on revolvers** with a clear message, like amortisation on revolvers. No result for previously valid inputs changes; shipped examples and tests had no revolver PIK. Regression test in tests/test_paths_review_v041.py. Owner to choose a, b or c. |

## V04-PATHS items (decided)

| ID | Question | Owner decision (2026-12-13, manual session authorizing V041-INTEGRITY) |
|---|---|---|
| P1 | Example persistence (0.5) and bounds (margin [-0.5, 0.6], rate [0.0, 0.2]) | **Accepted as illustrative synthetic assumptions only**, not calibrated defaults. Analysts retain control of these inputs. |
| P2 | Cross-environment reproducibility | **Accepted:** saved, integrity-verified path sets are the canonical record for financing comparisons. Exact cross-platform regeneration is not required. |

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
