# Private Credit Analyst Workflow

An independent, educational prototype for transparent cash-flow underwriting, deal structuring and scenario testing.

- **Version:** V0.3, deterministic.
- **Data:** a synthetic borrower only.
- **Status:** not calibrated or validated for investment decisions. Default flags are rule-based proxies, not calibrated probabilities of default or credit ratings.

## Run locally or in GitHub Codespaces

Requires Python 3.10+. No packages or API keys are needed. Run from the repository folder:

```sh
python -m unittest -v                     # run all tests
python model.py                           # run assumptions.json, results in outputs/
python model.py --financing examples/financing_unitranche.json --output outputs/unitranche
python model.py --input examples/v0_2_assumptions.json --output outputs/v0_2
```

`--financing` swaps in a different debt structure while keeping every operating forecast identical, so you can compare structures side by side. Old V0.2 assumption files still run and give V0.2 results.

Every input is checked before the model runs; invalid or impossible values stop the run and list each problem. Outputs are overwritten on each run, so use `--output outputs/run_name` to keep separate runs.

## Run in the cloud

In GitHub, open **Actions → Run credit model → Run workflow**. The workflow tests the model, runs the synthetic example and uploads the outputs as an artifact (kept for 14 days). It is manual-only: no AI calls, scheduled jobs or automatic commits.

## What to edit

`assumptions.json` has three parts:

| Part | Layer | What you set |
|---|---|---|
| `company` | Operating | Opening revenue, opening cash, minimum operating cash |
| `scenarios.<name>` | Operating and market | Year-by-year growth, margins, maintenance and growth capex, working capital, taxes, other cash costs; reference rates; refinancing market; recovery valuation |
| `financing` | Deal terms | The cash sweep method; how maturities are funded (refinancing first, cash first or a set cash amount) and what happens if they can't be fully refinanced; and each debt facility: amount, pricing, floor, PIK, amortisation, maturity, fees, priorities, lender share, and assumptions for its replacement (our lender's share of it, and revolver renewal) |

Any operating input can be one number (used for every year) or a list with one value per year. [docs/METHODOLOGY.md](docs/METHODOLOGY.md) §2 lists every input and its valid range.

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
| `examples/` | An alternative financing structure and the V0.2 inputs |
| `tests/` | Automated tests: hand-calculated examples, edge cases, randomized checks |
| `docs/METHODOLOGY.md` | **Every formula, timing convention, assumption, limitation and open question** |
| `docs/MODEL_REVIEW_V0.2.md` | V0.2 review findings |
| `PRODUCT_VISION.md` | Long-term three-engine architecture |
| `TASKS.md` | Progress, open questions and roadmap |
| `CLAUDE.md` | Instructions for AI coding sessions |

## Outputs

- `outputs/<scenario>.csv`: one row per year for the whole borrower.
- `outputs/<scenario>_facilities.csv`: one row per facility per year.
- `outputs/summary.json`: headline results, including each facility's and the lender's exposure, recovery and loss if a default occurs.

Each year is labelled:
- **performing**;
- **liquidity warning:** cash below the minimum, but every payment made; not a default;
- **payment default:** cash and revolvers can't cover what's due;
- **maturity default:** debt due can't be refinanced or repaid.

Our lender's position is reported separately as `lender_investment_status`: `repaid`, `outstanding`, `defaulted` or `no_position`. When a loan is refinanced, the original lenders are repaid and exit, and the replacement loan is a new facility. A later borrower default causes no loss on an investment that has already been repaid.

## Next steps

See TASKS.md. Keep data, assumptions and model logic separate. Do not add confidential borrower data, credentials or employer materials.
