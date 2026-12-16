# Covenant workspace validation (CV11)

Scope: integration of the existing observational covenant backend into the analyst workspace. No financial or covenant methodology was added (`docs/METHODOLOGY.md` section 22). Synthetic data only.

## What was validated and how

| Area | Evidence (tests) |
|---|---|
| Manual covenant input and validation (W1) | `test_cov_ws_w1_model.py`, `test_workspace_cov_w1_ui.py`: presets are editable starting points, no blank is defaulted, notice inputs explicit, confirmation bound to a digest, backend validator is the arbiter |
| Verified orchestration and reuse (W2) | `test_cov_ws_w2_engine.py`: identical financing runs the dated engine once; covenant-only and notice edits reuse paths, outcomes and measurements; warm run makes no service call; identity-bound bounded caches; 2,000-path limit; blocked reasons |
| Covenant risk presentation (W3) | `test_cov_ws_w3_*`, `test_workspace_cov_w3_ui.py`: ranges with counts for unknowns, separate status indicators, per-date completeness flags (including the springing NOT_TESTABLE fix), no Unknown to zero or Inactive to compliant |
| Eligible comparison and attribution (W4) | `test_cov_ws_w4_compare.py`, `test_workspace_cov_w4_ui.py`: eligibility mirrors the backend guard; different financing refused; typed groups, six-group and 64-coalition limits, pre-run endpoint check, actual verified Package B passed as `alternative` |
| Path inspection (W5) | `test_cov_ws_w5_path.py`, `test_workspace_cov_w5_ui.py`: same verified path id in every panel, class populations reconcile with the financial run, same-day ordering follows the contract rule, undated items shown as unavailable, A/B rows compare dates not losses |
| Mapping, exports, restore (W6) | `test_cov_ws_w6_doc.py`, `test_cov_ws_w6_export.py`, `test_workspace_cov_w6_ui.py`: partial adoption never implemented, no definition inferred from a threshold, document change withdraws confirmation, A→B copy transplants no provenance, forged report/comparison/attribution refused, stale never exported, saved bundle untrusted until reproduced, older bundle restores no covenants |
| Integrated invariants (W7) | `test_cov_ws_w7_validation.py`: financial outcome sets and risk reports bit-identical with and without covenants; covenants do not change a default; service-call counts; unknowns stay ranges; export refusal after an edit |

Backend regression: the full suite (all prior backend and workspace tests) passes unchanged except the deliberate page renumbering in three workspace test files.

## Real-interface check

`examples/covenant_workspace_browser_smoke.py` starts the app headless, loads the covenant example in Chrome (via Playwright), confirms both packages through the real widgets, runs the analysis and opens the result, path-audit and export pages. Result in this environment: health check ok, every page rendered with **zero Streamlit exception banners**. Screenshots (desktop viewport, dark theme): `docs/screenshots/cv11/`. A narrow-viewport capture was taken for inspection only.

**Not tested / not claimed:** visual-design quality beyond the screenshots, mobile behaviour, accessibility (keyboard, screen reader, contrast measurement), cross-browser behaviour, long sessions, browser downloads of the files (the download content is tested at the service level), OCR (none exists), live AI extraction (not wired; mocks only).

## Known limitations

- Covenant analysis supports up to 2,000 paths per run and two packages; Detailed (10,000 paths) is financial-only.
- Attribution over many groups is slow (about 10 s per coalition per 1,000 paths) and is refused when the typed changes cannot be grouped within 6 groups or the groups do not reproduce Package B.
- With bounded estimands (unknown paths) attribution of the affected outputs is refused with the reason, never filled with zeros.
- Document clauses are never converted into definitions automatically: every adopted clause needs analyst-chosen definitions and dates.
- Notice timing is an explicit input; the synthetic example uses a labelled synthetic assumption that real analyses never inherit.
