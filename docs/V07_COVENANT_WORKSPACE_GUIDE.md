# Covenant workspace guide (CV11)

Synthetic data only. Covenants are **observed**: nothing is accelerated, restricted, repriced, cured, enforced or waived, and no financial outcome changes. Covenant frequencies are model-implied under stated scenario assumptions; they are not calibrated probabilities, ratings or predictions.

## Launch

```
pip install -r requirements.txt           # includes streamlit
streamlit run streamlit_app.py            # then open the printed local URL
```

No Python, JSON or file editing is needed for the default flow. Without covenants the workspace behaves exactly as before (financing comparison only).

## The ten pages

Home, 1 Deal documents, 2 Operating forecast, 3 Financing structure, **4 Covenants**, 5 Simulation and run, 6 Risk comparison, 7 Attribution, 8 Path audit, 9 Report and save.

## Recruiting-demo walkthrough (about 10 minutes, Quick mode, 200 paths)

1. **Home → Load Covenant Comparison example.** One shared financing structure, two synthetic covenant packages (A baseline, B tighter and shorter-cure). Loading confirms nothing.
2. **2. Operating forecast / 3. Financing structure.** Review the synthetic forecast and the financing shared by A and B; confirm the forecast.
3. **4. Covenants.** Enter your name in the sidebar. For each package open the three covenants (springing leverage SPR, interest coverage ICR, minimum liquidity LIQ): definition and threshold, timing, springing activation, breach/notice/grace/cure terms, rights. The notice input is a visibly labelled **synthetic assumption** (2 days); an unknown notice is also a valid choice and is never assumed timely.
4. Press **Confirm package** on A and on B. A package whose terms change after confirmation is unconfirmed again.
5. **5. Simulation and run.** Choose Quick (200 paths) and press Run Analysis. Phases are labelled honestly (economic paths, financing execution and measurement derivation, covenant observation, reports, comparison); the call counters show what actually ran.
6. **6. Risk comparison.** Financial metrics (unchanged by covenants) and, below them, **Covenant risk**: per package an executive summary and a table with every denominator class (events, non-events, unknown, not-at-risk, censored). Unknown outcomes give a **range with counts**, never a zero.
7. Covenant detail tabs: activation, headroom, timing, rights, joint tables, execution coverage by clause.
8. **7. Attribution → Covenant comparison.** Eligible only because both packages observe the same verified outcomes. Group the 12 typed A→B changes (the templates group by covenant) and calculate: exact Shapley over at most 6 groups / 64 coalitions; the groups must reproduce the actual verified Package B or the run is refused with the reason.
9. **8. Path audit.** Pick a covenant population (covenant failure, EoD observed before the payment default, unknown, inactive springing, …) and a path: the same verified path id is shown in the financial replay, the covenant tests (dates, numerators, denominators, headroom, activation, liquidity components), breach episodes, notice and clocks, rights, and the chronological timeline.
10. **9. Report and save.** *Verify covenant results* (re-derives every report, path CSV and the comparison; reused while the run identity is unchanged), then download the covenant bundle and files. *Verify attribution* is separate (it re-derives every coalition).
11. **Save Analysis** (inputs, confirmations, provenance, recorded identities) and **Open Saved Analysis**: inputs are restored; results are reproduced by running again and compared with the recorded identities.
12. Edit any covenant term: the covenant result becomes **stale** (the financial one stays current) and covenant downloads are refused until the next run.

A scripted, reproducible version of the same sequence using the same service layer: `python examples/covenant_workspace_demo.py 200`; compact output in `examples/covenant_workspace_demo_output.txt`.

## Reading the results

| Term | Meaning |
|---|---|
| Covenant test failure | A scheduled test observed a failed ratio or level. It is **not** a missed payment and not a loss. |
| Contractual event of default (EoD) observed | The contract's grace/cure/notice rules determine an EoD. It is observed only: no acceleration or other consequence is executed. |
| Failure frequency | Share of simulated paths with the event. Model-implied under the stated scenario assumptions. |
| Range ("59.5% to 100.0%") | Some paths have unknown outcomes (for example no usable snapshot). The count of unknown paths is shown; unknown is never zero. |
| Headroom | Distance from the threshold (absolute and relative); exact minima only where every test is determined. |
| Conditional right eligible | The contract would allow the right; it is never exercised. |
| Shapley contribution | Each group's average marginal effect over all orderings (exact, not sampled); contributions sum to the total change when the output is attributable. |
| Financial invariance | Covenant packages never change cash flows, defaults or recoveries; financial metrics are identical with and without covenants. |

## Source-confirmed covenant mapping (documents)

On a deal-sheet document, the Covenants page lists each covenant clause with its document, location and wording. The wording proposes a threshold and a direction only when it is unambiguous; **you** choose the definition (a labelled choice, not read from the document) and the first test date. A clause without all of this is a *partial* covenant and is never shown as implemented. Clauses you cannot represent are kept as *confirmed but not executed*; cure, right and draw-restriction clauses are *consequence not executed*. Replacing the document withdraws the confirmation. Extraction is offline and deterministic; no provider is called from this path.

## Implemented now versus future

Implemented: manual covenant editor and validation, verified orchestration with measurement reuse, covenant risk results, eligible A/B comparison, actual-endpoint attribution, integrated path inspection, verified exports and saved-analysis restoration, source-confirmed clause adoption, synthetic example.

Not implemented (explicit exclusions): cash-changing cure exercise (CV6), pricing consequences (CV9), borrowing restrictions (CV10), acceleration, default interest, collateral/borrowing base, lender interventions, amendments and waivers, lender IRR, calibration or ratings, live AI extraction or OCR.

## Corrections to know about (WS-CV-R01..R04)

- A covenant result is current only while the confirmations, information-only treatment, source provenance and assumptions it was produced under still hold: withdrawing or changing a confirmation, excluding covenants, or replacing a source document makes it STALE and removes the covenant downloads. Reconfirming the same terms makes it current again without recomputation. The financial analysis is not affected.
- Downloads are built from the snapshots verified on page 9 and are unavailable once anything they depend on changes. Changing attribution groups, assignments or rationales discards the attribution.
- Coverage labels: Unconfirmed, Confirmed and ready (not yet run), Executed observationally, Partially executed, Refused, Financially refused, Unsupported, Stale, Consequence not executed, Information only. "Executed" comes only from the current verified run.
- A threshold stated in a document is proposed only when its unit is clear; percentages, missing units and bare numbers need you to enter the value and say how the unit was resolved. Adopting a clause twice, or as both a covenant and information-only, needs an explicit replace.
- Opening a saved analysis restores inputs only. Confirmations whose content or source wording cannot be checked are withdrawn (reconfirm); those that remain are the file's own records, not independently authenticated.

## Limits

- Covenant analysis is limited to **2,000 paths** per run (verified measurement sets: about 0.65 MB per path per contract, measured; a disclosed prototype ceiling, not a memory-safety guarantee: at most two measurement populations are retained and Standard, 1,000 paths, is the practical maximum on a 2-core machine).
- Attribution costs about 10 s per coalition per 1,000 paths (measured earlier on the backend demo); 6 groups means up to 64 coalitions.
- Only the two-package, up-to-six-group design is supported.
