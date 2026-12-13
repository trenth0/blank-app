# V06-COMPARE demonstration (synthetic)

`python examples/compare/demo.py [--paths 10000]` evaluates a baseline contract (`examples/risk/contract_v1.json`) and four alternatives on **one verified path set**: the heavily stressed `downside` anchor of `examples/risk/economic_inputs.json`. The upsize alternative uses a derived path set with the same arrays and reconciled opening cash.

It checks six demonstrations and writes `outputs/compare_demo/comparison.json` (format `V06-COMPARISON-1`) and `demo_report.json`:

1. identical PD, different EL: the second lien is made pari passu with the first lien in recovery. Ranking cannot change cash flows, so default paths are identical by construction, while the lender's recovery is diluted;
2. lower lender loss while borrower PD does not fall (faster first-lien amortization);
3. interacting provisions (pairwise interactions);
4. exact Shapley attribution (spread, amortization, sweep);
5. a combined contract and economic-input comparison (upsize with reconciled sources and uses), labelled combined and never attributed to the contract alone;
6. correctly refused comparisons: an unresolved upsize cannot be attributed (V6-D10), and a different path set cannot be paired (V6-D4).

The same comparison from the command line:

```
python simulate.py compare --path-set DIR --baseline BASE.json --alternative NAME=ALT.json \
    [--attribution NAME=GROUPS.json] [--settings SETTINGS.json] --output OUT
```

`GROUPS.json` is a list of `{"id", "label", "documentation", "changes": [ChangeRequest fields]}`.

All results are **model-implied, uncalibrated and horizon-limited**. A paired difference is the model's response to a change in terms under stated synthetic assumptions. It is not a forecast, a rating or a recommendation.
