"""Credit Structuring Workspace (System B, analyst workspace V0.1).

A thin, separately testable service layer between the Streamlit user interface and the
accepted V0.6.5 quantitative backend (System A, ``credit_engine``). This package:

* collects and validates analyst inputs (forecast, two financing structures, simulation
  settings) and converts them into the backend's own validated input formats;
* orchestrates backend calls (path generation, dated contract preparation, execution,
  risk, paired comparison, attribution, path audit) and records their identities;
* reads deal documents, proposes source-grounded terms and maps CONFIRMED terms to the
  contract schema deterministically;
* never calculates credit risk itself: every risk number shown comes from credit_engine.

The backend never imports this package; it remains fully usable without Streamlit or any
AI provider. Synthetic data only.
"""
WORKSPACE_VERSION = 'WORKSPACE-0.1'
