# Private Credit Analyst Workflow

An independent, educational prototype for transparent cash-flow underwriting and scenario testing.

- **Version:** V0.2, deterministic.
- **Data:** a synthetic borrower only.
- **Status:** not calibrated or validated for investment decisions. Default flags are rule-based proxies, not calibrated probabilities of default or credit ratings.

## Run locally or in GitHub Codespaces

Requires Python 3.10+. No packages or API keys are needed. Run from the repository folder:

```sh
python -m unittest -v
python model.py
```

Edit `assumptions.json` to change the inputs or the scenarios. Every input is checked before the model runs: invalid or impossible values stop the run and list each problem.

The model writes one CSV per scenario and a `summary.json` to `outputs/`, and overwrites them on each run. To keep a run, copy its outputs elsewhere, or use a different folder: `python model.py --output outputs/run_name`.

## Run in the cloud

In GitHub, open **Actions → Run credit model → Run workflow**. The workflow tests the model, runs the synthetic example and uploads the outputs as an artifact (kept for 14 days). It is manual-only by design: no AI calls, scheduled jobs or automatic commits.

## Project layout

| Path | Purpose |
|---|---|
| `assumptions.json` | All inputs: the borrower, debt terms and scenarios |
| `model.py` | Command-line runner: loads inputs, runs scenarios, checks reconciliation, writes outputs |
| `credit_engine/validation.py` | Rejects invalid inputs; warns on unusual ones |
| `credit_engine/inputs.py` | Splits inputs into operating path, financing terms and valuation terms |
| `credit_engine/waterfall.py` | The annual cash flow, debt and liquidity calculation, and status and default rules |
| `credit_engine/recovery.py` | Recovery, LGD and lender loss at a modeled default |
| `credit_engine/reconciliation.py` | Checks that cash and debt add up every year |
| `tests/` | Automated tests, including hand-calculated examples and edge cases |
| `docs/METHODOLOGY.md` | **Every formula, assumption, default definition and limitation** |
| `docs/MODEL_REVIEW_V0.2.md` | V0.2 review findings and fixes |
| `PRODUCT_VISION.md` | Long-term three-engine architecture |
| `TASKS.md` | Progress, open issues and roadmap |
| `CLAUDE.md` | Instructions for AI coding sessions |

## Model conventions (summary)

The full detail is in [docs/METHODOLOGY.md](docs/METHODOLOGY.md).

- All currency is in USD millions; all rates are decimals; periods are annual.
- Interest is charged on opening balances. Draws, repayments and refinancing happen at year-end.
- There is a bullet term loan and a revolver, which share a rate and mature at the end of the forecast.
- Each year is labelled **performing**, **liquidity warning** (cash below the minimum, but obligations met: not a default), **payment default** (cash and revolver can't cover obligations) or **maturity default** (debt due can't be refinanced).
- Recovery at default = enterprise value (default-year EBITDA × multiple, less a haircut) plus cash above the minimum, divided by debt plus unpaid interest. Creditors rank equally.
- Not yet modeled: PD, expected loss, PIK, fees, amortisation, covenants, creditor priority or actual borrower data. METHODOLOGY.md §7 lists the open methodology decisions.

## Next steps

See TASKS.md. Keep data, assumptions and model logic separate. Do not add confidential borrower data, credentials or employer materials.
