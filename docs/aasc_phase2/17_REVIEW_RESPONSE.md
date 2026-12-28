# 17. Response to the independent review

Review: comment 8160910176 on head `97d3f16`, CHANGES_REQUESTED, findings P2-R01 to P2-R05 and a P2-0 note. All findings were accepted. The owner authorized
corrections to the proposal only. No application code, calculation, existing test or CI setting was changed.

## 17.1 Correction matrix

| Finding | What was wrong | What the code does | Correction | Where | Evidence | Acceptance |
|---|---|---|---|---|---|---|
| **P2-R01** Workflow authority | "Reconciled" was a state label. A direct evaluation could be reported as if it belonged to a reconciled deal. Calibration came before proof | Evaluation records are already issued objects that cannot be constructed directly, but they know nothing about a source model | Ten states with exact requirements; issued reconciliation and simulation authorizations bound to every digest; transaction-only wrappers; restore always historical; reference and counterfactual kept apart; one route for real and synthetic; existing functions unchanged | 02 §2.4–2.5; 06 §6.1; `spec/workflow.json` | `check_workflow_spec.py`: every reachable state checked; four planted faults found | WF-01 to WF-22; milestones M7, M8 |
| **P2-R02** Default-year identities | The cash identity added the whole funding gap to a balance that already used actual principal. Lender cash was not clearly based on amounts paid | `waterfall.py` calculates the gap against contractual service, and is right | Two equivalent identities, paid and due; 48 lines with due, paid and unpaid apart, by facility; behaviour by type of year; claims, recovery and terminal valuation apart | 05 §5.3–5.5, 5.8; 11 | 15 hand cases, 713 exact lines; the old identity is wrong by 10, 6.75, 10 and 1; 661 engine comparisons agree | M4 to M6; DF-06 to DF-12 |
| **P2-R03** Exceptions | "Explained" material differences could pass; source errors could be excluded; approximations could be approved by name | – | No waiver for any required line. Method differences and bridges never authorize. Blocking classes are fixed. Named hypothetical cases are separate and use the same tolerances. Results affected by a missing term are withheld | 05 §5.6–5.10; 04 §4.5–4.6 | – | DF-01, DF-13 to DF-20 |
| **P2-R04** Import fidelity | Claimed too much for scale checks and a checksum. The field list was not compared with the engine. Defaults were unclear | The engine has silent defaults, and accepts inputs the first list had missed | Independent anchors for every deal; no claim that saved results are fresh; 141 fields mapped to all 65 engine inputs; six inputs refused by name; no default used silently; working-capital rules; the same rules for synthetic deals | 03; 10; `spec/field_inventory.csv` | `check_field_inventory.py`; `detection_limits.py` shows four errors and which checks miss them | RF-01 to RF-15; DF-02 to DF-05; M1 to M3 |
| **P2-R05** Periods, horizon, data | Fiscal conversion was allowed in the first version; directions were claimed for missing terms; the horizon rule was too broad; the data rule was too weak | Annual engine, whole years; a replacement loan can keep a lender share | Exact anniversaries only; later conversion rules by kind of line; horizon defined by resolution of the lender's exposure; all direction claims removed; nothing private in the repository, logs or screenshots; Clearwater marked illustrative | 02 §2.6–2.7; 03 §3.5; 04; 13 §13.4 | RC-A9 resolves before its maturity; `spread_probe.py` shows a higher spread helping and then not | RF-12 to RF-14; decisions P2, P3, P11 |
| **P2-0 note** | A fixed 18-minute target | – | A measured plan, no repeated runs to get a lucky time, order checks, planted faults | 14 | Full-suite profile | 14 §14.7 |

## 17.2 Found while correcting

1. **A gap in my own first correction.** The cash and debt identities alone did not notice a capex line 1,000 times too large. The operating-build identity
   was added (document 05, section 5.3).
2. **Most time in the slowest tests is one repeated read**, not test fixtures (document 14). The best fix touches approved code, so it is a separate
   decision (P14).
3. **One existing test module loads only if another module has loaded `importlib.util` first.** Harmless in the normal run. It is on the P2-0 list.
4. **Evaluation records always say "SYNTHETIC".** Right for P2-1, wrong for a real deal. It must change, with review, before P2-3.
5. **No defect was found in the canonical engine.**

## 17.3 What still depends on judgment or on others

- Tolerances are proposals based on judgment, not on data.
- Hand cases, engine and recalculation share one METHODOLOGY and one author.
- The workflow prevents mistakes. It does not stop someone who controls the Python process.
- Anchors work only if they really come from a separate document.
- Public Clearwater figures were not all checked again by a person.
- Fourteen decisions wait for the owner.
