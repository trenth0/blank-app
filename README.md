# Private Credit Analyst Workflow

Independent, educational prototype for transparent cash-flow underwriting and scenario testing. Synthetic borrower only; not calibrated or validated for investment decisions.

## Run locally or in GitHub Codespaces

Requires Python 3.10+; no packages or API keys needed.

```sh
python -m unittest -v
python model.py
```

Edit `assumptions.json` to change the three scenarios. The model writes annual CSV files and a JSON summary to `outputs/`. To retain a specific run, copy its outputs to a separate archive before running again, or use GitHub Actions artifacts.

## Run in the cloud

In GitHub, open Actions > Run credit model > Run workflow. The workflow tests the model, runs the synthetic example, and uploads an artifact (14-day retention). It is manual-only by design; no AI calls, scheduled jobs or automatic commits.

## Model conventions and limitations

All currency in USD millions; rates as decimals. Annual timing; beginning-balance interest; end-of-year draws and voluntary repayments; simplified cash taxes; flat scenario assumptions. The bullet term loan and revolver share a rate and modeled maturity. Recovery uses a hypothetical 5% EV haircut, excess cash and equal-ranking claims, with no separate priority claims. A minimum-cash shortfall is a warning; an unfunded cash deficit or modeled refinancing gap is a default proxy, not a legal or statistically calibrated default. Recovery is only computed for a proxy default. No PD, expected loss, PIK, fees, covenant tests, contractual draw restrictions or actual borrower data yet. Inputs are not comprehensively validated.

## Next steps

See TASKS.md. Keep data, assumptions and model logic separate. Do not add confidential borrower data, credentials or employer materials.
