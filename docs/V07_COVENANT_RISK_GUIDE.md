# V0.7 covenant risk — analyst guide (CV5, CV7, CV8)

Synthetic data only. Every frequency below is model-implied on synthetic scenario paths, not a
calibrated probability, credit rating or investment advice. Covenants are observed, never
enforced: no cash flow, default, recovery, PD, EAD, LGD or expected loss changes.

## Run the demonstration

    python examples/covenant_risk_demo.py                 # 1,000 paths, 2 workers
    python examples/covenant_risk_demo.py --paths 200     # quicker
    python examples/covenant_risk_demo.py --out my_run.txt

The committed output is `examples/covenant_risk_demo_output.txt` (1,000 paths, seed 20261215,
runtime printed at the end: about 11 minutes on 2 CPUs, most of it the attribution). The borrower, packages A and B, accepted assumptions and the
contract terms are described at the top of `examples/covenant_risk_demo.py`.

## What the numbered outputs mean

1. **Financial metrics unchanged.** Plain engine, package A and package B produce the same
   outcome-set fingerprint; incremental expected loss B − A is 0 because expected loss is defined
   for both identical sets (if it were undefined, no zero would be shown).
2. **Springing activation frequency.** Share of paths on which the springing test was ever
   active (utilisation above the trigger on a test's own measurement date). Inactive tests are
   never counted as compliance.
3–5. **Failure, EoD and uncured-breach frequencies.** Each is K+/N when every path is known;
   otherwise the range `[K+/N, (K+ + U)/N]` with the unknown count. Coverage here has no notice
   input, so its EoD is a full range: the notice date decides the cure deadline and is not
   known. Coverage tests in the first year are not testable (no 12 months of cash interest after
   closing), so even its test-failure frequency is a range.
6. **Headroom.** Path minima of threshold − metric (maximum covenants) or metric − threshold
   (minimum covenants), in the metric's units. "Exact" uses paths whose at-risk tests are all
   determined; "upper bounds" are paths with an undetermined test, never pooled with exact values.
7. **First failed test / first EoD timing**, in days from closing, and how the EoD is ordered
   relative to financial default (EoD before default, without default, uncertain).
8. **Stress duration.** Closed episodes are exact; episodes open at path end are lower bounds.
9. **Cure requirement.** The equity amount that would have cured each failed test (EBITDA
   deeming), compared with the cap. Recorded only — no cure is exercised (CV6 not authorized).
10. **Rights eligibility.** Draw stop and acceleration become eligible on their triggers; they
    are never exercised (lender instructions are not modelled).
11. **Joint table.** Covenant outcome class × financial outcome, reconciled to both margins.
12. **Migrations** (A row → B column): created, avoided, persisted and undetermined events.
13. **B − A difference.** A point only when every path is known in both packages; otherwise an
    interval. With independent per-path intervals the paired interval equals the marginal one —
    the report says so rather than claiming a tighter bound.
14. **Exact Shapley attribution.** How much each change group (leverage level, springing trigger,
    coverage level, liquidity terms, notice/cure clause) contributes to the A → B change of an
    output. Contributions add up exactly to the total. Outputs with unknown paths in any
    coalition are refused; the demo then shows a separate, labelled fully determined fixture
    (no notice/cure clocks; coverage first tested once interest history exists) rather than
    inventing notice dates.
15. **Unknown bounds.** Counts of unknown paths and the conditional-on-known estimate, shown
    separately and labelled conditional.
16. **Execution coverage.** Whether each covenant was executed on every path.

The demo also shows refusals: a test-frequency change in attribution (no common test universe)
and a comparison where package B sits on a contract with a different reporting lag (the lag is
a dated-contract term, so the financial outcome sets differ).

## How to use it in underwriting

- Read ranges as ranges. A wide EoD range is a finding: the outcome hinges on unmodelled notice
  timing. Supply a notice assumption only if it is genuinely agreed, and label it.
- Compare packages only on the same verified paths; use migrations to see which paths a tighter
  package catches and when.
- Use attribution to see which negotiated term drives a difference (e.g. the springing trigger
  versus the leverage level). It explains covenant outputs only; it never credits a covenant
  with lower expected loss.
- Remember what is not modelled: cure exercise, step-ups, borrowing blocks, acceleration,
  default interest, lender interventions, amendments and waivers.

## Programmatic use

```python
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import observe_verified
from credit_engine.covenants.report_export import build_report, path_csv, summary_csv
from credit_engine.covenants.compare import compare_packages
from credit_engine.covenants.attribution import attribute_covenants

obs_a = observe_verified(contract, batch, recovery, CovenantPackage(doc_a, contract), inputs)
report = build_report(obs_a)              # immutable; verify_report_document re-derives it
cmp = compare_packages(obs_a, obs_b)      # B minus A, refuses ineligible pairs
att = attribute_covenants(obs_a, doc_a, contract, groups,
                           alternative=obs_b)   # optional: bind the endpoint to verified B
# stored documents are accepted only by re-derivation:
#   verify_comparison(cmp_doc, obs_a, obs_b); verify_attribution(att_doc, obs_a, doc_a,
#   contract, groups, alternative=obs_b)
```

Attribution always uses the notice inputs of the verified baseline observations (a different
`inputs` argument is refused). Without `alternative`, the endpoint is labelled as derived, not
independently observed. Per-date tables always cover the whole financial population: refused
paths appear as absent, and a failure frequency is bounded, not exact, when any path is unknown.

Methodology: docs/METHODOLOGY.md §21; specification: docs/V07_COVENANT_RISK_SPEC.md; validation:
docs/V07_COVENANT_RISK_VALIDATION.md.

Reading the per-date table: `population_complete` means every path has a test row; it does not
mean the failure count is exact. Use `failure_complete` (exact count) and `failed_count_bounds`.
`at_risk` and `complete` are legacy names (see `legacy_aliases` in the report) and `pending` is
only an alias of `unavailable`; none of them is a strict count and none should be summed with the
new fields. A known default with undetermined recovery still has a defined default frequency and
conditional EAD; total EAD and expected loss are then undefined, never zero. For an A-to-B
attribution always pass the verified Package B observations as `alternative`.
