# Analyst-Anchored Stochastic Calibration (AASC) — architecture, roadmap and Tranche I

Status: Tranche I **Ready for Re-review** after the PR #21 independent review corrections (AASC-I-R01..R05) and re-review corrections (AASC-I-R06..R08) (branch `dev/aasc-tranche-1`). Tranches II–VI are a roadmap only and
are NOT authorized. Synthetic data only. Nothing here is production calibration, a rating or a probability of default.

## 1. Why AASC, and how it differs from the existing stochastic framework

The existing stochastic framework (`credit_engine/paths`, V0.4) already anchors *simulated operating paths* to the
analyst's expected operating forecast: the analyst's year-by-year numbers are the centre of the simulated paths and
volatility, mean reversion and shocks are explicit, documented parameters. It has no way to represent *what the analyst
believes about the whole distribution*: an analyst's bear / base / bull are three coherent deterministic cases, not
statements about the distribution of each driver.

AASC adds the missing layer in front of it:

| | Existing stochastic paths (V0.4+) | AASC (Tranche I = preview) |
|---|---|---|
| Analyst input | one expected forecast (the "anchor case") | three coherent scenarios (bear / base / bull), multi-period, versioned, with source references |
| Dispersion | analyst-set volatility parameters | to be *calibrated* from analyst-approved probability anchors (preview only now) |
| Base case means | expected (mean) revenue level used as path centre | the **median** (approved interpretation); mean is implied and shown, never assumed |
| Status in Tranche I | unchanged, production | preview only, feeds nothing in production |

The two are deliberately not merged in Tranche I (§8).

## 2. Product flow and principles

Map → Reconcile → Calibrate → Review → Approve → Simulate → Understand → Restructure. Tranche I implements Map
(import), Reconcile (read-only), the editing of the analyst forecast, and the first, preview-only part of Calibrate,
Review and Approve (anchors). Simulate / Understand / Restructure remain the existing production features and are not
connected.

Non-negotiable principles, and how Tranche I honours them:

- **The analyst owns the forecast.** The engine never invents a forecast. Missing is recorded as missing (never zero);
  nothing is interpolated, unit-converted, currency-converted or re-frequencied silently.
- **Forecast ≠ calibration.** Forecast versions (`credit_engine/aasc/versions.py`) and probability anchors
  (`calibration.AnchorLedger`) are separate ledgers. Calibration never rewrites a forecast.
- **Originals are immutable and independently executable.** Every import is stored as an immutable, fingerprinted
  snapshot; edits create new versions; bear, base and bull each can be run through the existing deterministic operating
  projection on their own (tested).
- **Base case ≠ mean.** Only the *median* interpretation is supported; the mean is reported as implied.
- **Bear / bull inform dispersion, not hard bounds.** The preview puts positive probability beyond them and reports it.
- **Bear ≠ automatically the 10th percentile.** Percentiles are *proposals* until the analyst approves them with a
  written rationale. A proposal maps the adverse scenario to the adverse tail (aware of drivers where higher is worse).
- **A coherent multi-variable bear is not the joint probability of marginal quantiles.** The page says so; joint
  behaviour needs the dependence layer (Tranche III).
- **Marginals, cross-driver dependence and temporal dependence are separate layers**; only marginal previews exist.
- **Primitive vs derived drivers.** Revenue and EBITDA are derived: they are stored for reconciliation but refused as
  calibration targets (no double counting).
- **Never silently clip, never silently repair.** Out-of-domain values and degenerate anchors are errors or reported
  mass, never adjusted.
- **AI separation.** No AI is used in any AASC code. Everything is deterministic, reproducible and tested.

## 3. Roadmap (only Tranche I is authorized)

| Tranche | Content | Status |
|---|---|---|
| I | AASC-01 forecast schema and versioning; AASC-02 import (CSV/XLSX template, explicit workbook mapping); AASC-03 manual editor; AASC-04a quantile-anchor preview | **Ready for Review** |
| II | Production marginal distributions: asymmetric families, tail and bound treatments (bounded drivers such as retention / tax rate, AASC-05), calibration uncertainty and sensitivity of the dispersion to the percentile assignments | Planned, not authorized |
| III | Cross-driver dependence (correlation matrix handling, never silently repaired; coherent scenario joint probability) | Planned |
| IV | Temporal dependence (persistence across periods; path coherence) and overlays of the analyst forecast on simulated paths | Planned |
| V | Integration into the production path generator (explicit opt-in; reconciliation to the existing mean anchoring; regression gates) | Planned |
| VI | Attribution and restructuring support on calibrated forecasts (forecast overlays, Shapley over forecast views) | Planned |

## 4. What Tranche I implements

Code: `credit_engine/aasc/` (pure, stdlib only), workspace layer `workspace/aasc_state.py`, page
`workspace/ui/aasc_page.py` (entry points: Home card and a sidebar button; the ten workflow pages are unchanged and the
area is opened through a flag, so the existing navigation tests are unaffected).

### 4.1 Forecast representation and versioning (AASC-01)

A *point* is one value for one (scenario, driver, period): deal id, schema version, scenario (bear / base / bull),
driver id, period index (≥ 1 projected, ≤ 0 historical) and label, frequency (annual), unit (`decimal` fraction or `usd_m`),
currency (USD for money, none for fractions), primitive / derived classification, historical / projected, source
(type, workbook, worksheet, cell, formula status, workbook SHA-256), commentary, approval status, provenance
(origin, who, when, note) and a *missing-data status* (`present` / `missing`). Drivers are a registry
(`drivers.py`): the **ten existing production operating drivers** (ids equal to the workspace forecast fields; asserted by
a test), three *extension* drivers (customer retention, new bookings, pricing change; **not** mapped into production)
and two derived drivers (revenue, EBITDA). Each driver has a definition, unit, adverse direction, theoretical bounds and a
preview class (`unbounded` or `bounded`).

`ForecastLedger` holds an append-only list of immutable `ForecastSnapshot`s (canonical JSON + SHA-256 fingerprint,
`verify()`). Kinds: `original_import`, `synthetic_example`, `manual_entry`, `manual_edit`, `import_merge`. An edit
creates a new version and records the previous value; an edited imported point keeps its original source and imported
value. **Merge import** lays imported points over the working forecast (nothing else dropped; found in browser testing,
see §7) and *replace import* makes the import a new original. Package export/import is atomic, fingerprint-checked and says
explicitly that the check detects accidental change but does not authenticate the author.

**Approval identity and lineage (PR #21 review, AASC-I-R01).** Approvals are an append-only list of events
(`reviewed`, `approved`, `withdrawn`), each recording who, the forecast **version** it was made at, and the SHA-256
fingerprint of the point's **full content** (deal, value, unit, currency, period label, source reference including workbook /
sheet / cell / file hash, commentary, provenance). Approvals are recorded against the current version only (no back-dating).
*Carry-forward policy:* an approval made at version *v* applies to version *w* only if *w* descends from *v* through parent
links **and** the point is identical in every version on that path. Consequences: a new original or a replacement import
starts unreviewed even with identical values; re-importing the same number from another workbook or cell, changing the
label or commentary, or editing A → B → A makes the approval `stale` (numerical equality is never treated as approval);
an unrelated edit or merge keeps unaffected approvals; a historical version shows only the approvals it had at the time;
records are returned as copies. Per-scenario states are `absent`, `missing`, `unreviewed`, `reviewed`, `approved`, `stale`;
the row aggregate is `approved` only when bear, base and bull are all present and approved, `incomplete` when one is
absent or missing, `stale` when an approved point changed (AASC-I-R02). **Linear working revisions (AASC-I-R07):** an
edit or merge is always made from the current version (branching from an earlier, approved version is refused, so an
intervening change or withdrawal cannot be bypassed); a restored file must be linear (each edit or merge's parent is the
previous version); a replacement import starts a new original. The accepted carry-forward of approvals on unchanged points
is unchanged. **Approval of displayed values (AASC-I-R06):** review and approval in the forecast table act on the values as
displayed; while the grid shows unsaved edits both buttons are disabled with the reason stated (save or discard first), and
the service (`approve_displayed`) refuses, recording nothing, if any displayed value differs from the saved value or the
displayed version is not the current one. Restore validates every event (numbered 1..N
without duplicates, not back-dated, bound to an existing point of the version it names, fingerprint and value matching)
and is refused otherwise; earlier file formats (`…-LEDGER-1`, `…-PACKAGE-1`) are refused.

**Period identity (AASC-I-R02).** Within a version a period index has exactly one label and a label exactly one index,
across all scenarios and drivers; a conflict is refused (never re-mapped). Mapped workbook cells take the working
forecast's label for each period index; a template whose labels differ cannot be merged (only replaced), and the preview says so.

**Untrusted input (AASC-I-R05).** Raw values are validated before any coercion: a value must be `None` (missing) or a finite real
number; booleans, text (`"0.1"`), NaN and containers are refused, as are non-integer period indices. Edits are validated
as a whole (exact fields, no duplicate keys, analyst name) before any change is applied; merge input is validated before
duplicates could collapse.

Validation collects every problem at once (unknown driver or scenario, period / horizon rules, unit / currency /
classification mismatches — "no conversion is performed" —, missing vs present, theoretical bounds "never clipped",
incomplete source references, duplicates) and separately warns (percent-looking values, scenario coverage, period gaps
"not interpolated", missing values). A bear value is **not** required to be numerically below base.

### 4.2 Import (AASC-02)

Supported:

- **CSV template** (`template.py`): strict numbers only, blank = missing, formula-injection guard.
- **Excel template** (`.xlsx` written and read by the same module: sheets Forecast / Drivers / README), round-trip tested.
- **Explicit mapping of existing workbooks** (`workbook.py`): the analyst names, per driver and scenario, the worksheet, start
  cell, direction (row or column), number of periods and first period, and confirms the unit (and currency); an optional
  label cell is cross-checked. A preview lists every cell read with its status and every warning; import requires
  explicit acknowledgement. Source workbook, worksheet, cell, formula status and file SHA-256 are kept on every point.

**Bound previews (AASC-I-R04).** Every preview carries an identifier derived from the exact file SHA-256, the mapping rows,
the target deal, the working version (number and fingerprint) and the points, problems and warnings shown. Confirmation
must name that identifier; the service refuses it if the preview was discarded, the mapping or open workbook changed, the
working version moved on, or its content changed. Adding or removing a mapping, opening another workbook (also when the
new file is refused), or selecting a different file discards the preview; the warning acknowledgement is per preview and
every warning is listed (no truncation). *Merge* creates a NEW VERSION of the working forecast; *replace* creates a new ORIGINAL.
**Deal and file identity (AASC-I-R08):** for a first import the deal identifier entered is part of the binding (changing it
discards the preview) and the confirmation must name the previewed deal; the confirmation line states preview id, deal, mode,
file and SHA-256; opening a different workbook clears the mappings; when an uploader has been cleared the page states which
file the active preview or open workbook comes from.

Safe parsing and resource policy: size ≤ 20 MB, ≤ 50 MB expanded, ≤ 500 parts, per-part compression ratio ≤ 100:1 (parts
over 1 MB), every XML part streamed in full for `DOCTYPE`/`ENTITY`, ≤ 50 worksheets, streaming **read-only** openpyxl loads
(formulas and cached values), only the bounding box of requested cells read (≤ 250,000 cells per read), template sheets ≤ 20,000
rows and never truncated at a wrong declared dimension. These bound ordinary resource use but are **not** a guarantee: the importer
is not safe against all malicious workbooks and needs a separate security review before real third-party use. Macros (`.xlsm`, `.xlsb`, `.xls`, `vbaProject`),
`DOCTYPE`/`ENTITY`, unsafe zip paths and non-spreadsheet packages are refused; external links are flagged and **never
followed**; hidden sheets and external-workbook formulas produce warnings. Formula cells are read as **cached results only** and labelled
so; a formula without a cached value is MISSING (with a "possibly stale / never calculated" warning), error values
(`#DIV/0!`) and text such as `10%` block the import (never parsed or converted).

**Unsupported (documented, refused or warned):** evaluating or recalculating formulas, macros, external links, `.xls` /
`.xlsm` / `.xlsb`, automatic discovery of rows and columns, quarterly-to-annual or any frequency conversion, unit or currency conversion,
percent-text parsing, merged-cell interpretation, pivot tables and named-range resolution. No claim of arbitrary Excel execution is made.

### 4.3 Manual editor (AASC-03)

The Forecast tab shows the primary table *Driver | Forecast period | Bear | Base | Bull | Units | Source | Approval status*.
Cells Bear / Base / Bull are editable (a diff produces a new version with a recorded reason); a single-value editor
supports recording a value as missing; imported and manual values are distinguished in the Source column; earlier versions are read-only; a
version selector and diff are on the Provenance tab. The table can be checked per scenario against the production operating forecast
(read-only reconciliation) and each scenario can be run through the existing deterministic operating projection without
touching the production forecast or any simulation.

### 4.4 Calibration preview (AASC-04a) — methodology

An *anchor record* binds, for one driver-period, a percentile to each scenario value (bear p_lo, base 0.5, bull p_hi),
a rationale and who. Anchors are an append-only event list bound to the forecast ledger (AASC-I-R01): the values are
taken from the current forecast version (never supplied by the caller), and each event records the version and the
fingerprints of the three points; the forecast carry-forward rule decides whether it still applies (otherwise `stale`, or
`not_set` outside the lineage). Approving percentiles that differ from the last approved record that still applies needs a
new rationale, whatever proposals or removals were recorded in between (AASC-I-R07); restored histories are checked by the
same rule. Removal is an event.
**Saved vs draft (AASC-I-R03):** the preview always uses the percentiles on screen; it is labelled as the saved record
(approved only if that record is approved and still applies) only when screen and saved record are identical, otherwise
"UNSAVED DRAFT (not saved, not approved)" with the saved record shown separately and unchanged. The base percentile must be exactly 0.5; the three percentiles must be distinct with one below and one above 0.5; the
values must rise strictly with the percentile (for a driver where the adverse case is numerically higher, the adverse scenario is
assigned the higher percentile). Anything else, including equal values at different percentiles, is rejected, never reordered or repaired.

With base b, lower anchor (v_lo at p_lo) and upper anchor (v_hi at p_hi), the **piecewise-normal quantile function** is

    Q(u) = b + s_d · Φ⁻¹(u)   for u < 0.5,      Q(u) = b + s_u · Φ⁻¹(u)   for u ≥ 0.5
    s_d = (v_lo − b) / Φ⁻¹(p_lo),    s_u = (v_hi − b) / Φ⁻¹(p_hi)

so the anchors reconcile exactly (Q(p_lo) = v_lo, Q(0.5) = b, Q(p_hi) = v_hi), the downside and upside scales are computed
independently, and the **median equals base by construction**. The CDF is Φ((x − b)/s) on each side (computed with erfc / survival
functions so tails keep precision). Implied moments: mean = b + (s_u − s_d)/√(2π), variance = (s_d² + s_u²)/2 − (s_u − s_d)²/(2π).
Illustration (bear −5%, base 10%, bull 18% at 10 / 50 / 90): s_d = 0.11705, s_u = 0.06242, mean 7.82%, P1 −17.23%, P99 24.52%.

The preview shows anchors, assigned percentiles, scales and asymmetry ratio, implied mean and median, standard deviation,
percentiles 0.1%–99.9%, illustrative P1 / P99, the probability beyond each anchor, further excursions, the probability
mass beyond the driver's theoretical bounds, a density and cumulative curve, the methodology and limitations, the approval
status (labels "ILLUSTRATIVE: anchors not approved", "ILLUSTRATIVE: UNSAVED DRAFT percentiles" or "Approved anchors (analyst)")
and `production_effect: none`.

Limitations (stated in the preview): marginal only; thin Gaussian tails on both sides (no fat tails, no tail parameter is
chosen silently); the density is discontinuous at the median whenever the scales differ; unbounded support, so
**bounded drivers (retention, tax rate, …) are refused** (with the exact mass outside the domain) until bounded
treatments exist (AASC-05); derived drivers are refused; incomplete calibration is flagged, never filled in.

## 5. Production integration strategy (future; none in Tranche I)

Production code does not import `credit_engine.aasc` (tested by subprocess and import grep, excluding the two navigation
entry points in the UI). A later tranche must, before any use in simulation: (1) decide the relationship between the
existing mean-centred path anchoring and AASC's median anchoring; (2) provide validated marginals for bounded drivers; (3) add
dependence layers; (4) reconcile the existing, unchanged production results as a regression baseline; (5) be an explicit opt-in.

## 6. Unresolved methodology decisions (see DECISIONS.md, AASC section)

1. Median vs mean anchoring in production simulation (mean anchoring deferred).
2. Default percentile proposals (10 / 50 / 90 here) and whether to offer 5 / 95 or 25 / 75 presets.
3. Marginal family beyond piecewise normal, tail thickness, bounded transformations.
4. Calibration uncertainty (how the dispersion should respond to the analyst's own uncertainty about the percentile assignments).
5. Dependence: correlation specification and the policy on invalid matrices (never silently repaired).
6. Temporal dependence across periods and the treatment of cumulative effects.
7. Treatment of quarterly or monthly forecasts (frequency conversion is unsupported).
8. Whether extension drivers (retention, bookings, pricing) become production drivers.

## 7. Validation

Tests (all new): `tests/test_aasc_forecast.py`, `tests/test_aasc_calibration.py`, `tests/test_aasc_template.py`,
`tests/test_aasc_review_r1.py` (all jobs), `tests/test_workspace_aasc_workbook.py`, `tests/test_workspace_aasc_ui.py` and
`tests/test_workspace_aasc_review_r1.py` (workspace job; workbook tests are skipped without openpyxl). The two `review_r1` files
reproduce every finding of the PR #21 independent review (36 of their 37 initial tests failed on head bfaa22c) and pin the corrections;
`tests/test_aasc_review_r2.py` and `tests/test_workspace_aasc_review_r2.py` do the same for the re-review (15 of their 17 initial tests failed
on 0173220).
They cover the schema, multi-period data, scenario preservation, immutable originals, version changes, units and currency, missing and ambiguous
inputs, template round trips, workbook source-cell provenance, unsupported workbook content, manual vs imported, drivers where higher is adverse,
anchor approval and staleness, probability and numerical ordering, exact quantile reconciliation, asymmetry, extreme tails, bounded-driver
restriction, reproducibility, workspace integration (each scenario executable independently; read-only reconciliation) and regression preservation.

The browser check `examples/aasc_workspace_browser_check.py` drives the real Streamlit page through Chrome: open the area, load the synthetic
example, edit a value, inspect provenance and versions, import a CSV, map a workbook, propose and approve an anchor, view the preview, see it go stale after an edit,
download and restore the package, and open a production page afterwards. Screenshots and the log are in `docs/screenshots/aasc/`.
It found and led to fixing: a partial workbook import replacing the whole working forecast (now merge by default), and selections resetting after each save (stable keys).
Review steps added (R01–R04): approval of rows, stale after an edit and after a same-value re-import from another source, the historical
version view; all warnings listed; a different template file, a mapping change and a refused workbook discard the preview; merge described and
confirmed as a new version; an unsaved percentile change shown as UNSAVED DRAFT and the approved label restored when the screen matches the saved record.
Re-review steps (R06, R08): a grid cell edited through the canvas (keyboard navigation to the cell, then typing) shows the unsaved-edit
warning and disables review and approval until discarded; in a fresh session, a first-import preview names its deal, changing the deal
discards it, and clearing the uploader states which workbook remains open. The headless tests also inject pending grid edits through the
editor's widget state to exercise the same page logic deterministically (pending edit, discard, filter change, earlier version).
Not tested: accessibility, mobile, other browsers, large workbooks. The canvas automation relies on cell positions and keyboard
navigation and may need adjustment if the grid layout changes.

## 8. Synthetic example

"Illustrative Software Co. (synthetic data)", deal `SYNTH-SOFTWARE-01`, invented numbers, not any real company: five projected years
and two historical years, coherent bear / base / bull for the ten operating drivers and three extension drivers, with
derived revenue and EBITDA. Includes a real zero value (growth capex reduction) to demonstrate zero ≠ missing.
