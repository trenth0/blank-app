# V0.7 CV11 — Workspace covenant integration proposal (docs only; NOT authorized)

Status: proposal for owner decision. Nothing here is implemented. The analyst workspace
(`workspace/`, `streamlit_app.py`) does not execute covenants today, and D-WS1 stays in force
until the owner approves this proposal or a variant. Synthetic data only; frequencies are
model-implied on synthetic scenario paths, not calibrated probabilities.

## 1. Goal

Let an analyst enter a covenant package, run it observationally next to the accepted dated
engine, and read the CV7 risk report, CV8 comparison and attribution, with the same audit and
export discipline as the financial results. No new financial methodology; the workspace only
converts inputs into `covenant_package_v2` and displays backend outputs.

## 2. Inputs (new workspace step "Covenants", after Financing and Timing)

| Input | Maps to | Notes |
|---|---|---|
| Covenant list (id, label, kind maintenance) | `covenants[].id/label/kind` | incurrence refused (CD19) |
| Metric and definition profile | `metric`, `profile` | closed registry only; analyst must confirm each profile field (CD1); no add-backs beyond the registry |
| Operator, threshold schedule, rounding | `operator`, `threshold` | stated rounding with method or none (CD3) |
| Test timing (first measurement date, frequency, test-date rule, basis) | `timing` | contract-silent basis needs an accepted convention (CD4) |
| Springing trigger (measure, operator, threshold, revolvers, zero-commitment rule, deactivation rule) | `activation` | inactive is never shown as compliant (CD7, CD8) |
| Liquidity (undrawn inclusion, revolvers, permitted use) | `profile` of `minimum_liquidity` | restricted undrawn never counted (CD26); effective limit = commitment only (CD25) |
| Notice, grace, cure, anchor, composition, same-day order | `breach` | silent terms stay undetermined (CD6) |
| Rights (id, trigger, termination, preconditions) | `rights` | recorded only, never exercised |
| Equity cure terms | `equity_cure` | records only; no exercise (CV6 not authorized) |
| Dated notice inputs | `inputs` | each one an explicit, labelled, accepted assumption; none pre-filled |

Every field shows its source: document extraction (untrusted until confirmed, as for financing
provisions), analyst entry, or accepted convention. Unconfirmed extracted covenants stay
information-only under D-WS1.

## 3. Mapping changes

- Confirmed covenant provisions move from the information-only list into the covenant package;
  unconfirmed or unsupported ones remain information-only, listed with hashes, and the scope
  label stays "partial document coverage" while any remain.
- The package is bound to the dated contract by fingerprint; any financing change invalidates
  covenant results (stale, not exportable), as for financial results.
- No covenant term enters `terms.covenants` of the financing contract, so dated attribution keeps
  working (the reason for D-WS1 is preserved).

## 4. Outputs (read-only panels)

1. **Definitions**: each covenant's formula in words, profile, units and threshold schedule.
2. **Springing and liquidity**: activation frequency, per-date activation states, liquidity
   components (cash, counted and excluded undrawn with reasons).
3. **Timing and grace/cure**: first failed test, first EoD (exact/bounded/pending), lead times,
   stress durations, cure windows and requirement amounts (record only).
4. **Risk summary**: per covenant and output, K+/K−/U/NAR and the three estimands; bounds shown
   as ranges; never a single number when U > 0; scope labels; not-executed covenants show no
   frequency.
5. **Headroom**: per-date distributions and exact path minima; upper bounds in a separate,
   labelled series.
6. **Timeline**: one path's tests, episodes, notices, clocks, determinations and rights.
7. **Joint results**: covenant outcome × financial outcome tables with margins.
8. **Comparisons**: B − A paired differences (point or interval), migration tables, refusals
   with reasons; whole-horizon label when calendars differ.
9. **Attribution**: exact Shapley per eligible output with efficiency check, coalition count,
   refused outputs with reasons; financial attribution shown as exactly zero.
10. **Disclosures**: observational-only label, model-implied (not calibrated) note, list of
    unexecuted provisions, accepted assumptions.
11. **Path inspection**: drill-down from any table cell to the paths behind it.
12. **Exports**: report JSON, path CSV, summary CSV, comparison and attribution JSON, each with
    its fingerprint; exports verified by re-derivation before download.

## 5. Owner decisions needed

| ID | Question | Recommendation |
|---|---|---|
| WS-CV1 | Retire D-WS1 for confirmed covenant provisions? | Yes for confirmed, supported provisions only; keep D-WS1 for the rest |
| WS-CV2 | Must every dated notice input be entered explicitly? | Yes; no defaults |
| WS-CV3 | Path count default for covenant runs | Same as the financial run (identical outcome set required) |
| WS-CV4 | Where verification runs (on export only, or on every display) | On export and on loading saved bundles |
| WS-CV5 | Attribution groups: analyst-built or templates | Analyst-built with templates for common A/B differences; rationale required for multi-change groups |
| WS-CV6 | Display of unknowns | Range plus counts; never hidden behind a conditional estimate |

## 6. Safeguards kept

Credentials only via environment or local secret config; no automatic paid calls; uploaded
documents are untrusted; exports exclude credentials, raw documents and provider metadata; no
OCR, visual or browser testing is claimed beyond what is run; live AI extraction remains
untested.

## 7. Size and testing (estimate)

One step, about eight read-only panels, conversion and export code; workspace tests for mapping,
staleness, refusals, D-WS1 coexistence and export verification. No backend change is expected
beyond public accessors already present.
