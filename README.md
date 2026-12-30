# Private Credit Analyst Workflow

An independent, educational prototype for transparent cash-flow underwriting, deal structuring and scenario testing.

- **Version:** V0.5: deterministic V0.3 engine, stochastic paths (V0.4), contract schema (V0.4.2) and contract-sensitive risk aggregation (V0.5).
- **Data:** a synthetic borrower only.
- **Status:** not calibrated or validated for investment decisions. Default flags are rule-based proxies, and simulated default frequencies and losses are model-implied under stated assumptions: they are not calibrated probabilities of default or credit ratings.

## Credit Structuring Workspace (analyst workspace V0.1)

A Streamlit analyst workspace (System B) on the backend: shared operating forecast, two financing structures (Deal A / Deal B), stochastic settings, live paired runs on identical verified paths, attribution, path audit, export, and two-deal-sheet upload with source-grounded extraction (offline deterministic; optional live AI only with explicit authorization). Synthetic data only; model-implied results, not ratings.

```bash
pip install ".[dashboard]"
streamlit run streamlit_app.py      # from the repository root
python examples/workspace_demo.py   # headless reproduction of the dual-deal-sheet demo
```

The workspace is fully graphical: a Home page (New Analysis, Load Example, Upload Deal Sheets, Open Saved Analysis), guided numbered sections with completion marks, editable tables, checkboxes, sliders and buttons. No code, JSON or terminal use is needed after launch.

Guide, owner walkthrough, testing record and limitations: [docs/WORKSPACE_GUIDE.md](docs/WORKSPACE_GUIDE.md).

## Run locally or in GitHub Codespaces

Supports Python 3.10 to 3.13 (3.12 is the default in `.python-version`). No API keys are needed.

Install once from the repository folder:

```sh
pip install .                # backend: the engine and NumPy for stochastic paths
pip install ".[dashboard]"   # optional: adds Streamlit for the future dashboard (streamlit_app.py)
```

The deterministic model itself needs only the standard library. Then run from the repository folder:

```sh
python -m unittest -v                     # run all tests
python model.py                           # run assumptions.json, results in outputs/
python model.py --financing examples/financing_unitranche.json --output outputs/unitranche
python model.py --input examples/v0_2_assumptions.json --output outputs/v0_2
```

`--financing` swaps in a different debt structure while keeping every operating forecast identical, so you can compare structures side by side. Old V0.2 assumption files still run and give V0.2 results.

Every input is checked before the model runs; invalid or impossible values stop the run and list each problem. Outputs are overwritten on each run, so use `--output outputs/run_name` to keep separate runs.

## Stochastic paths (V0.4, needs NumPy)

```sh
python simulate.py generate --settings examples/simulation_example.json --output outputs/paths/base_1000
python simulate.py evaluate --path-set outputs/paths/base_1000 --path-id P000001 --financing examples/financing_unitranche.json
```

`generate` creates reproducible revenue, EBITDA margin and reference-rate paths around the analyst's forecast, using your seed, volatilities, correlations and persistence. It saves them with diagnostics. The paths don't depend on any financing structure, so the same saved set can be evaluated under any structure.

See [docs/METHODOLOGY.md](docs/METHODOLOGY.md) §12 and [docs/BENCHMARKS.md](docs/BENCHMARKS.md).

## Contract-sensitive credit risk (V0.5)

```sh
python simulate.py risk --path-set outputs/paths/base_1000 --contract examples/risk/contract_v1.json \
    --settings examples/risk/risk_settings.json
python examples/risk/demo.py --paths 10000    # two contract versions on the same verified paths
```

`risk` evaluates every path of a verified path set under a contract version and reports, at borrower, lender and facility level: annual and cumulative proxy-default frequencies, exposure at default, exposure-weighted LGD and nominal expected loss (with the EL = PD × EAD × LGD identity checked), Wilson intervals, standard errors, a seeded bootstrap and convergence diagnostics. Optional: discounted economic loss (F6). New economic inputs: tax-loss carryforward (F1). New contract terms: revolver borrowing-limit schedules and prior-year metric draw stops (F2, contract schema `V05-CONTRACT-2`). Every result is labelled model-implied, uncalibrated and horizon-limited, and partial-contract illustrations carry a prominent notice. See [docs/METHODOLOGY.md](docs/METHODOLOGY.md) §3.1, §3.2 and §14 and [examples/risk/README.md](examples/risk/README.md).

## Paired contract comparisons (V0.6)

`python simulate.py compare --path-set DIR --baseline BASE.json --alternative NAME=ALT.json [--attribution NAME=GROUPS.json]` compares financing structures on the **same verified paths**. It reports:
- lender-first ΔEL, ΔPD and other paired differences, with default migration (new, avoided and common defaults);
- two exact ΔEL decompositions;
- paired uncertainty (paired SE, Newcombe, shared-index bootstrap);
- incremental-loss distributions;
- for pure contractual changes, attribution to individual provisions (one-at-a-time, interactions, exact Shapley for up to 6 changes).

Combined contract and economic-input changes are labelled, never attributed to the contract alone. Demo: `python examples/compare/demo.py`. Methodology: docs/METHODOLOGY.md §15; validation: docs/V06_VALIDATION.md. Results are model-implied, uncalibrated and horizon-limited.

## Run in the cloud

Every pull request automatically runs the full test suite on Python 3.10, 3.12 and 3.13, plus a clean-install check (the **Tests** workflow).

To run the model itself, in GitHub open **Actions → Run credit model → Run workflow**. The workflow tests the model, runs the synthetic example and uploads the outputs as an artifact (kept for 14 days). It is manual-only: no AI calls, scheduled jobs or automatic commits.

## What to edit

`assumptions.json` has three parts:

| Part | Layer | What you set |
|---|---|---|
| `company` | Operating | Opening revenue, opening cash, minimum operating cash, optional tax-loss carryforward (F1) |
| `scenarios.<name>` | Operating and market | Year-by-year growth, margins, maintenance and growth capex, working capital, taxes, other cash costs; reference rates; refinancing market; recovery valuation |
| `financing` | Deal terms | The cash sweep method; how maturities are funded (refinancing first, cash first or a set cash amount) and what happens if they can't be fully refinanced; and each debt facility: amount, pricing, floor, PIK, amortisation, maturity, fees, priorities, lender share, revolver borrowing availability (F2), and assumptions for its replacement (our lender's share of it, and revolver renewal) |

Any operating input can be one number (used for every year) or a list with one value per year. [docs/METHODOLOGY.md](docs/METHODOLOGY.md) §2 lists every input and its valid range.

## Contracts (V0.4.2)

`credit_engine/contracts/` defines a versioned contract schema for deal terms, with provenance, change requests and an adapter to the engine. For supported terms the results are identical to the financing inputs. Unsupported terms (for example revolver PIK, quarterly covenant tests) are stored but **refused**, never approximated. Covenants are monitored observationally only (V0.7, `credit_engine/covenants/`); they never change financial results. See [docs/CONTRACT_SCHEMA.md](docs/CONTRACT_SCHEMA.md) and the fictional example in `examples/contracts/`.

## Project layout

| Path | Purpose |
|---|---|
| `assumptions.json` | Inputs for the synthetic borrower, three scenarios and one capital structure |
| `model.py` | Command-line runner: loads inputs, runs scenarios, checks reconciliation, writes outputs |
| `credit_engine/inputs.py` | Input structures for the three layers, and builders |
| `credit_engine/validation.py` | Rejects invalid inputs; warns on unusual ones |
| `credit_engine/legacy.py` | Reads V0.2 files |
| `credit_engine/facilities.py` | Facility balances over time and priority-based payments |
| `credit_engine/waterfall.py` | The annual cash flow, debt service, liquidity and maturity calculation; status and default rules |
| `credit_engine/refinancing.py` | Refinancing capacity (leverage and interest coverage) |
| `credit_engine/recovery.py` | Enterprise value and the creditor recovery waterfall |
| `credit_engine/reconciliation.py` | Checks that cash and debt add up every year, in total and per facility |
| `credit_engine/taxes.py`, `credit_engine/availability.py` | Tax-loss carryforward (F1) and revolver borrowing availability (F2) |
| `credit_engine/risk/` | Per-path outcomes, risk aggregation, uncertainty, economic loss (F6) and comparison classification (V0.5) |
| `examples/` | An alternative financing structure, the V0.2 inputs, and example simulation settings |
| `simulate.py`, `credit_engine/paths/` | Stochastic path generation, storage, diagnostics and single-path evaluation (V0.4) |
| `credit_engine/comparison/` | Paired comparisons and attribution (V0.6) |
| `credit_engine/contracts/` | Contract schema, versions, change requests, dependency resolution and adapter (V0.4.2, V0.5) |
| `credit_engine/timing/` | V065 tranche I foundations: calendar, day counts and grids; dated contract timing terms and fail-closed adequacy gate (representation only, never executed); monthly operating allocation, history and annual taxes with supplied financing deductions (METHODOLOGY §16) |
| `credit_engine/covenants/` | V0.7 observational covenants (never enforced): packages, derived measurements, monitor, verified observations; springing and liquidity (CV5), aggregate covenant risk reports and exports (CV7), paired comparison and exact Shapley attribution (CV8). Guides: docs/V07_OBSERVATIONAL_CORE_GUIDE.md, docs/V07_COVENANT_RISK_GUIDE.md; demo `examples/covenant_risk_demo.py` |
| `credit_engine/aasc/` | AASC Tranche I: analyst bear / base / bull forecast (versioned, source-traced), CSV / Excel template and workbook-cell import, anchored quantile **preview** (never feeds production results); Tranche II adds Student-t, bounded and deterministic calibration methods, extreme-tail measures and sensitivity comparisons (docs/AASC_TRANCHE_II.md); Tranche III adds a joint operating-driver **preview** with a Gaussian copula, common AR(1) persistence, approved dependence specifications and joint event probabilities (docs/AASC_TRANCHE_III.md). Guide: docs/AASC_TRANCHE_I.md; synthetic example in `credit_engine/aasc/examples.py` |
| `credit_engine/aasc/contractual/` | AASC Tranche IV (**opt-in**): approved, current AASC operating paths through the canonical contractual engine with complete baseline binding, reconciliation and parity gates, model-implied PD / EAD / LGD / EL, lender cash-flow ledger with IRR / NPV, same-path term-sheet comparison, financing-structure attribution and immutable evaluation records; workspace tab "Contractual evaluation (opt-in)" (docs/AASC_TRANCHE_IV.md). Tranche V-A adds read-only analytics (path inspection by canonical replay, chart data with populations and intervals, hurdle curve, Shapley waterfall), editable supported term sheets on identical paths, a population-level legacy comparison, saved evaluations in workspace package format 5 and the workspace tab "Underwriting dashboard (opt-in)" (docs/AASC_TRANCHE_VA.md). Tranche V-B adds an opt-in exact Shapley attribution of SENSITIVITY COUNTERFACTUALS (marginal distributions, the correlation matrix, persistence and financing changes on identical innovations; model-implied, not causal) in `comprehensive.py` and dashboard section 9 (docs/AASC_TRANCHE_VB.md). Default production behaviour unchanged |
| `examples/risk/` | V0.5 demo: economic inputs with a tax-loss carryforward, a contract with a revolver draw stop, risk settings |
| `benchmarks/` | Benchmark script for path generation and evaluation |
| `pyproject.toml` | Package definition: Python 3.10+, NumPy; optional `dashboard` extra (Streamlit) |
| `requirements.txt` | The same core dependency for `pip install -r` (kept in sync by a test) |
| `validation/` | Stress-testing campaign and planted-defect (mutation) checks for contracts and risk (run outside CI) |
| `tests/` | Automated tests: hand-calculated examples, edge cases, randomized checks |
| `docs/METHODOLOGY.md` | **Every formula, timing convention, assumption, limitation and open question** |
| `docs/aasc_phase2/` | **Proposal only:** architecture for real-transaction underwriting (audit, specifications, roadmap); start with `00_EXECUTIVE_SUMMARY.md` |
| `docs/MODEL_REVIEW_V0.2.md` | V0.2 review findings |
| `PRODUCT_VISION.md` | Long-term two-system, contract-driven architecture |
| `TASKS.md` | Progress, open questions and roadmap |
| `CLAUDE.md` | Instructions for AI coding sessions |

Tranche II demonstration (dated debt engine, FYE-1 tax timing, common-path comparisons): see [docs/V065_DATED_ENGINE_GUIDE.md](docs/V065_DATED_ENGINE_GUIDE.md) and `python examples/dated_demo.py`.

**Latest demonstrations.** Annual engine: `python model.py` (unchanged). Dated debt engine (tranche II): `python examples/dated_demo.py` and [docs/V065_DATED_ENGINE_GUIDE.md](docs/V065_DATED_ENGINE_GUIDE.md). **Dated credit risk end to end (tranche III: outcomes, recovery, PD/EAD/LGD/EL, paired alternatives, Shapley attribution, audit):** `python examples/dated_risk_demo.py --json examples/dated_risk_demo_output.json`, explained in [docs/V065_DATED_RISK_GUIDE.md](docs/V065_DATED_RISK_GUIDE.md); validation record [docs/V065_VALIDATION.md](docs/V065_VALIDATION.md); benchmarks [docs/V065_BENCHMARKS.md](docs/V065_BENCHMARKS.md). Synthetic data; illustrative, not calibrated.

## Outputs

- `outputs/<scenario>.csv`: one row per year for the whole borrower.
- `outputs/<scenario>_facilities.csv`: one row per facility per year.
- `outputs/summary.json`: headline results, including each facility's and the lender's exposure, recovery and loss if a default occurs.

Each year is labelled:
- **performing**;
- **liquidity warning:** cash below the minimum, but every payment made; not a default;
- **payment default:** cash, revolvers and any default remedies in the terms can't cover what's due;
- **maturity default:** debt due can't be refinanced, repaid or, if the terms allow it, extended.

Our lender's position is reported separately as `lender_investment_status`: `repaid`, `outstanding`, `defaulted` or `no_position`. When a loan is refinanced, the original lenders are repaid and exit, and the replacement loan is a new facility. A later borrower default causes no loss on an investment that has already been repaid.

## Next steps

See TASKS.md. Keep data, assumptions and model logic separate. Do not add confidential borrower data, credentials or employer materials.
