# Credit Structuring Workspace (analyst workspace V0.1) — guide

An analyst workspace (System B) on the accepted V0.6.5 quantitative backend (System A, `credit_engine`). It is a working prototype on **synthetic data**, not an institutional production system. Every risk number it shows is computed live by the backend from confirmed inputs. Results are **model-implied under the stated assumptions** (no-grace payment/maturity default proxy). They are not empirical default probabilities and not credit ratings.

## 1. Install and launch

Requirements: Python 3.10–3.13. The backend needs only NumPy. The workspace adds the `dashboard` extra: Streamlit, pypdf, python-docx and openpyxl.

```bash
git clone https://github.com/trenth0/blank-app.git && cd blank-app
python -m venv .venv && source .venv/bin/activate
pip install ".[dashboard]"
streamlit run streamlit_app.py          # from the repository root
```

The app opens at http://localhost:8501. It needs no API key and no external service. It loads the synthetic example on start.

Headless reproduction of the dual-deal-sheet demonstration (same services as the UI):

```bash
python examples/workspace_demo.py --paths 200     # output: examples/workspace_demo_output.txt
```

The workspace runs from the repository checkout. The `workspace/` package is deliberately not part of the installed backend package, so the backend installs and runs without it.

## 2. Architecture

| Layer | Code | Responsibility |
|---|---|---|
| System A (unchanged) | `credit_engine/` | paths, dated debt execution, taxes, defaults, exposure and recovery, risk, paired comparison, attribution |
| Service layer (no UI imports) | `workspace/forecast.py`, `deals.py`, `simulation.py`, `service.py`, `state.py`, `report.py`, `audit_view.py`, `export.py` | validate inputs with the backend's own validators; convert them to backend formats; orchestrate backend calls; record identities; label stale results; read backend reports into tables |
| Extraction | `workspace/extraction/` | document readers with source locations; strict extraction schema; offline deterministic parser; provider interface; analyst review and deterministic mapping |
| UI | `workspace/ui/`, `streamlit_app.py` | inputs and display only; no financial calculation |

Boundary rules:
- The AI never calculates risk, edits code, invents provisions or bypasses validation.
- Only `extraction/mapping.py` writes deal terms, and only from analyst-confirmed provisions. The backend then validates the result.
- The backend never imports the workspace.

Extension points for later approved milestones:
- **Covenant execution:** contract covenants and an acknowledgement flag already pass through `service.Prepared`.
- **Interventions:** a new deal/contract field group plus a backend gate.
- **Lender returns:** a new report reader in `report.py` and a results tab.

None of these is implemented here.

## 2b. Using the workspace without code

Everything below is done with buttons, tables, checkboxes, sliders and dropdowns. Nothing needs Python, JSON or a terminal after launch.

0. **Look and navigation.** The workspace uses a dark theme (near-black surfaces, purple and blue accents; set in `.streamlit/config.toml` and `workspace/ui/theme.py`, visual layer only). A step indicator across the top groups the sections as Inputs (1-3), Run (4) and Outputs (5-8), marks each with its status and highlights the active one. Use the sidebar to jump anywhere or the *Back* / *Next* buttons under each page to walk the workflow in order.
1. **Home.** Choose *New Analysis* (blank), *Load Example* (synthetic), *Upload Deal Sheets* or *Open Saved Analysis* (upload a file saved earlier). The sidebar lists the numbered sections with marks: ✔ done, ○ to do, ⚠ needs attention, – optional. Home shows the next step.
2. **Your name.** Type it in the sidebar. It is recorded with every confirmation and is required before you can confirm anything.
3. **Deal documents.** Upload a sheet for Deal A and Deal B (or tick the synthetic sample) and press *Read and Extract Deal Sheet A / B*. Tick the box beside each provision you have checked against its source text. Ambiguous items (for example a fee range) need a value typed in the same units as the form (bps for fees). Items the model does not execute are listed with a plain-language reason; tick *acknowledge* to proceed. *Apply confirmed terms* needs both sheets. Document-mode coverage (what is not executed) always follows each sheet's applied mapping, also after *Copy A to B*. Importing a structured file while in document mode asks you to confirm that the document analysis is discarded. Uploading a different file withdraws the previous confirmations, deals and results for that side.
4. **Operating forecast.** Edit the table, then press *Confirm forecast* (document and manual modes).
5. **Financing structure.** Edit each facility in the table (spreads, floor, PIK and fees in bps; shares and amortization in %). Use *Add facility*, *Duplicate selected facility*, *Remove*, *Reset Deal*, *Copy Deal A to Deal B*. Accept the execution conventions and, for non-synthetic inputs, the derived timing terms (maturity date and so on) for each deal. JSON import and exact contract terms are under *Advanced*.
6. **Simulation and run.** A readiness banner says whether the run can start. After *Run Analysis* succeeds, a green banner and a compact summary appear on the same page (default frequency and expected loss for Deal A and B, the key difference, number of paths, and the executed-provisions-only statement) with buttons *View Risk Comparison*, *View Attribution*, *View Path Audit* and *Download Report*; a refused run shows a red failure banner and no results. The summary is hidden while results are stale. Pick *Quick*, *Standard* or *Detailed* (or Custom), set volatility, persistence and correlation with sliders (an impossible correlation set is refused with a message), then press *Run Analysis*. The pre-run checklist says what is missing; the button is disabled until it passes.
7. **Results, Attribution, Path audit.** *Calculate Attribution* and *Inspect Path* are separate buttons. Fingerprints and raw configuration are under *Advanced / Technical details*.
8. **Report and save.** *Download Report* (refused while results are stale) and *Save Analysis* (inputs only, reopened with *Open Saved Analysis*). Exports hide clause text by default; the excerpt option is opt-in. Credentials, raw documents and provider metadata are never exported.

## 3. Owner walkthrough (Wednesday demonstration)

The header on every page shows:
- borrower, baseline and alternative deal names, and analysis horizon;
- simulation status: no results, current, or **STALE**;
- backend versions, input completeness and evaluation scope.

**A. Manual path (synthetic example, about 10 seconds).**
1. *Operating forecast.* Review the editable annual table (decimals: 0.27 = 27%; money in USD millions). Below it is the read-only backend projection: revenue, EBITDA, margin, capex, working capital and pre-tax operating cash flow.
2. *Financing structure.*
   - Deal A is the shipped three-facility structure. Deal B raises the revolver to 40 and the second-lien spread to 8.5%.
   - The *Differences* tab lists the contract terms that changed and the typed change groups.
   - The *Conventions and dependencies* tab shows the modelling conventions. Each must be accepted explicitly; for the synthetic example they are pre-accepted, labelled "synthetic demonstration".
3. *Simulation.*
   - Choose a preset. These are interface presets, not claims of statistical sufficiency.
   - Review the exact settings sent to the backend and the pre-execution checklist.
   - Click **Run both structures on the same paths**.
   - The provenance expander shows the actual path-set, grid and contract fingerprints.
4. *Risk comparison.*
   - Baseline, alternative and B − A for borrower default frequency, conditional EAD, exposure-weighted LGD, borrower claim EL, lender EL, the lender exposure-positive and loss-positive frequencies, EL relative to opening exposure, and discounted economic loss. Each row names its conditioning population and unit (% vs pp vs USD m).
   - The EL reconciliation uses the backend's own identity check.
   - Charts: cumulative default frequency, payment vs maturity defaults by fiscal year, the paired migration table, the incremental loss distribution, facility-level exposure/recovery/lender loss, and sampling intervals.
5. *Attribution.*
   - Shows the detected change groups and the number of subset evaluations before running; larger runs need an explicit tick.
   - Borrower and lender attribution are shown separately (exact Shapley, one-at-a-time effects, pairwise interactions).
6. *Path audit.*
   - Pick an avoided, new or common default (or any class) and replay it under both deals.
   - You see the cash ledger, facility balances (reconciled to the ledger debt), dated events, released LTM statements, the recovery valuation and claims waterfall, and lender cash flows.
   - A factual A-vs-B comparison is drawn from the ledger events.
7. *Export.* Download the deal JSONs, the complete run bundle, summary CSV, per-path outcomes CSV and path audits. Load a bundle later to restore the inputs and reproduce the same fingerprints.

**B. Document path (two synthetic deal sheets).**
1. *Deal documents.* Tick *Use the synthetic sample* for A (`deal_sheet_A.pdf`) and B (`deal_sheet_B.docx`), keep **Offline deterministic extraction (not AI)**, and click *Read and extract*. The status line shows file name, type, size, SHA-256, number of text segments, read status and method.
2. Review the side-by-side reconciliation. Each proposal shows:
   - value, unit and state;
   - source location (PDF page/line, DOCX paragraph, XLSX cell, pasted-text line) and the original text.
3. Confirm the unambiguous values (bulk button, analyst name required). Deal B's commitment fee is stated as a range ("0.375% - 0.50% ... depending on utilisation"), so it is *ambiguous*. Supply a value with the review form, which records the analyst and note.
4. The leverage covenant, equity cure, collateral and revolver draw condition are listed as **NOT EXECUTED**. Acknowledge them; the results will be labelled accordingly.
5. Click **Apply confirmed terms**. Unconfirmed items stay missing. On *Financing structure*:
   - supply the maturity-shortfall treatment, which the documents do not state;
   - explicitly accept each execution convention (the synthetic pre-acceptance is cleared for document deals).
6. On *Operating forecast*, confirm the shared forecast for both structures. Run, compare, attribute and audit as above. `examples/workspace_demo_output.txt` shows one reproduction: 200 paths, Deal B's default frequency +4.5 pp, borrower EL +7.58, four change groups, exact Shapley.

## 4. Input modes, units and states

- Input modes are always labelled: synthetic example, manual, document (offline deterministic or live AI), restored bundle.
- **Units:**
  - money in USD millions;
  - rates, margins and percentages as decimals in inputs;
  - results in % or USD m, with differences in pp or USD m.
- **Missing is never zero.**
  - A blank deal or a horizon extension starts empty, and nothing is filled from the synthetic borrower.
  - Structured imports leave unknown dated fields missing.
  - The backend refuses incomplete inputs, and the checklist shows why.
- **Staleness.**
  - A financing-only change keeps the same verified path context (no regeneration) and marks results STALE.
  - An economic or simulation change invalidates the paths and every result.
  - Stale results stay visible only under a STALE banner.
- **Refusals and undetermined recoveries** follow the backend policy.
  - With refused paths: no complete-population PD or EL. Refused counts and reasons are listed, nothing is excluded, and nothing is set to zero.
  - With undetermined recoveries: default information is kept and the loss estimates are shown as undetermined.
- **Economic dependencies.** A different funded principal in Deal B raises the backend's sources-and-uses dependency. It needs an explicit resolution: method, analyst, reason and documented assumption. Alternatively it can be acknowledged, which gives a labelled partial-contract illustration. Opening cash, equity and uses are never adjusted.

## 5. Document extraction

**Schema.** Each provision records:
- source document id/name, location, original text;
- normalized field, value, unit, facility;
- method, confidence or ambiguity;
- state (`extracted`, `explicitly_absent`, `not_found`, `ambiguous`, `conflicting`, `unsupported`, `analyst_supplied`, `analyst_confirmed`);
- analyst confirmation;
- support: `executable` or `information_only`.

The schema validator rejects any cited location that does not exist in the document and any quoted text that is not at that location.

**Offline deterministic extraction.**
- A rule-based parser of the supported synthetic layout. It reads the uploaded text and is labelled *not AI*.
- Ranges and conditions become *ambiguous*; a stated "None" becomes *explicitly absent* (different from *not found*); duplicates with different values become *conflicting*.
- Covenants, covenant cures, collateral, draw conditions and unrecognized lines become information-only.
- OID, fees and default remedies are optional: silence means none. A stated one must be confirmed, corrected or supplied before the sheet is applied.

**Live AI extraction (optional).**
- Configure with environment variables before launch, or in the git-ignored `.streamlit/secrets.toml`:
  ```
  WORKSPACE_LLM_PROVIDER=anthropic
  WORKSPACE_LLM_MODEL=<model id>
  ANTHROPIC_API_KEY=<key>
  ```
- The UI names the provider and model that would receive the text. Each extraction needs a named user's explicit authorization for that document, provider and model.
- The document is sent as untrusted data inside delimiters, no tools are offered, and every returned item is validated against the schema and the document. Invalid items are rejected and listed; an invalid response fails with no fallback.
- The key is never displayed, logged or exported.
- **Not tested against a real provider in this release:** no credentials were available, and no paid calls are authorized. Automated tests use a labelled mock transport.

**Scanned PDFs.** OCR is not implemented. Pages without extractable text are disclosed.

**Decision D-WS1 (owner-approved, temporary).** Document covenants, cures, draw conditions and collateral are kept as information-only provisions, outside the contract terms, until executable covenants exist. They are displayed, confirmable, never executed, and must be acknowledged. Every analysis, comparison, attribution, audit and export states that it covers executed financing provisions only, and lists the omitted provisions (by hash in exports).

## 6. What was tested (this release)

- Backend: the accepted 703 tests are unchanged and pass.
- Workspace tests (`tests/test_workspace_*.py`):
  - service layer, input validation, shared path identity, invalidation, financing-only changes;
  - live output reconciliation, stale handling, refused outcomes and undetermined recovery;
  - comparison integrity, attribution eligibility, path audit and facility-balance reconciliation;
  - export without secrets and reproduction of identical fingerprints;
  - document readers (PDF, DOCX, XLSX, text, blank PDF, corrupt file) and source provenance;
  - extraction schema, missing/ambiguous/conflicting provisions, unsupported-provision disclosure, analyst confirmation, deterministic mapping, borrower compatibility;
  - offline vs live distinction, mocked provider responses, credential handling and prompt-injection resistance.
- Correction-cycle tests (`tests/test_workspace_review1.py`): result identity and invalidation, coverage envelope and exports, reconciliation, strict normalization, timing acceptance, redaction and atomic restore.
- GUI tests (`tests/test_workspace_ui.py`, headless AppTest): Home buttons, navigation marks, facility add/duplicate/remove/reset/copy, bps and % conversion, presets, sliders and correlation refusal, upload, extract, checkbox confirmation, apply, approvals, run, replace-upload invalidation, Download Report and Save Analysis availability, Open Saved Analysis including a damaged file.
- Cycle-2 tests (`tests/test_workspace_review2.py`): Copy A to B with a unique B covenant, manual-import transition, restore consistency, unrecognized-text redaction with a confidential sentinel, live-consent binding (mock transport; no real API calls).
- Streamlit interaction is also tested with `streamlit.testing` AppTest (headless): every page renders, a live run, attribution, path audit, the stale banner, and the document upload/extraction/review/mapping flow.
- CI job `workspace`: fresh `.[dashboard]` install, workspace tests and a launch health check.
- Measured run times (2-CPU cloud workspace, Python 3.13, one repetition):
  - 200 paths, paired run: 6.6 s; attribution of 4 groups (16 evaluations): 46.6 s;
  - 1,000 paths, paired run: 33.1 s on 1 worker (path generation 0.3 s);
  - 1,000 paths, financing-only change re-run on 2 workers, paths reused: 17.3 s.
- **Not performed:** visual or browser testing, and live-provider extraction.

## 7. Known limitations (V0.1)

- Not editable in the V0.1 tables: per-year amortization schedules, revolver availability restrictions and specified-cash maturity funding. Imports containing them are refused rather than altered.
- Attribution is unavailable, with the reason shown, when Deal B differs by:
  - structure-level terms (cash sweep, maturity funding), which only `replace_structure` can express;
  - dated timing terms, because typed change requests cannot change them;
  - added or removed facilities.
- Covenants and covenant cures are not executed. Default remedies (METHODOLOGY 30) and a lender IRR (METHODOLOGY 29) are. Revolver funding of maturity principal stays refused (owner decision); for example, the shipped structure over 7 years produces refused paths.
- Speed: the accepted backend benchmark exception applies. 10,000-path runs and 16+-subset attributions are slow. Attribution runs only on explicit request.
- Session state is in memory per browser session. Uploaded documents are never written to disk by the app or committed.

## 8. Presentation layer (UI-PRO, 2026-12-30)

Every page draws through `workspace/ui/kit.py` instead of calling Streamlit directly. It changes how things look, never
what they are:

- **Wording.** Headings, labels, table headings and choices are in title case. Field names and codes such as
  `payment_default` are shown as words. The stored values and widget keys are unchanged.
- **Numbers.** Money shows 2 decimals, rates 1 or 2 decimals in percent, leverage as `7.01x`. A figure below 0.05 keeps
  4 decimals so that it can still be read. Tables, downloads and reports keep the exact values underneath.
- **Explanations.** A text longer than 95 characters goes to one collapsed **Notes** panel per section. The mandatory
  disclosures show one line, with the full wording in **About These Results**.
- **Headline figures.** Risk Comparison, the underwriting dashboard and path inspection start with four key figures.
- **Dashboard order.** 1 Credit Risk, 2 Lender Economics, 3 Path Inspection, 4 Model Inputs, then the editing,
  attribution and archive sections 5 to 9. Tab names changed as well (for example "Joint Simulation" is now
  "Correlation and Paths"). Older milestone documents and the `examples/*_browser_check.py` scripts use the old names.

Checked with headless Chrome at 1440 px on a synthetic example (no error banner on any page) and with the automated
interface tests. Not checked: phones, other browsers, screen readers.

![Risk Comparison](images/ui_pro/risk_comparison.png)
