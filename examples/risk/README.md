# V05-RISK example (synthetic data only)

| File | What it is |
|---|---|
| `economic_inputs.json` | The shipped synthetic borrower plus a tax-loss carryforward (F1: opening NOL 10, 80% annual utilization cap, no expiry). Economic inputs, not contract terms. |
| `contract_v1.json` | Contract schema `V05-CONTRACT-2`, converted from the shipped financing. The revolver has a metric draw stop (F2): no new draws in a year when gross leverage at the **prior** year-end is above 6.0x; draws permitted in year 1; undefined leverage (EBITDA ≤ 0) blocks draws. Because restricted revolvers cannot be renewed in this engine, `replacement.renew` is false (unlike the shipped financing). |
| `risk_settings.json` | Risk settings: 200 bootstrap resamples and the optional economic-loss view (F6: 1.5-year recovery delay, 10% fixed discount rate). |
| `demo.py` | Generates one verified path set, evaluates `contract_v1` and a version 2 that blocks revolver draws in year 1 on the **same** paths, and classifies the comparison (`pure_contract`). |

```
python examples/risk/demo.py --paths 10000          # writes outputs/risk_demo/ (not committed)
python simulate.py generate --settings examples/simulation_example.json \
    --assumptions examples/risk/economic_inputs.json --output outputs/paths/risk_demo
python simulate.py risk --path-set outputs/paths/risk_demo \
    --contract examples/risk/contract_v1.json --settings examples/risk/risk_settings.json
```

Every number is model-implied, uncalibrated and horizon-limited (7 years). It is not a probability of default, a rating or a forecast. Definitions: docs/METHODOLOGY.md §3.1, §3.2 and §14.
