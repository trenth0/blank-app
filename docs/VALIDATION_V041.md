# V0.4.1 validation report (V041-INTEGRITY)

This is software and financial-consistency validation on synthetic inputs. It is **not** empirical credit-risk calibration, and it contains no default rates or other risk statistics.

## 1. Test counts

| Point | Tests | Where |
|---|---|---|
| Baseline, `main` 9e6b824 (V0.4 merged) | 117 passed | local, Python 3.13.18 / NumPy 2.5.3 |
| Final, this branch | 140 passed | local, Python 3.13.18 / NumPy 2.5.3 (see §6 for other environments and CI) |

The 23 new tests:
- `tests/test_paths_integrity.py` (17): manifest, tampering of economic inputs, mixed simulations, malformed sets, immutability, batch-boundary verification;
- `tests/test_environment.py` (5): Python version and dependency consistency;
- `tests/test_stress_subset.py` (1): a 15-configuration slice of the campaign in regular CI.

Two existing tests changed only to expect the new `manifest.json` file. One existing randomized check was **strengthened** (§4, defect D3).

## 2. Stress-testing campaign

Script: `validation/stress_campaign.py` (seed 41), run outside CI:

```
python validation/stress_campaign.py --configs 120 --paths 1000 --reload-sample 100 --seed 41
```

**Configurations.**
- 120 configurations. Each dimension's levels are repeated evenly and shuffled with their own seed, so every level is covered and the dimensions vary independently.
- Per configuration, operating growth paths, opening cash, minimum cash, capex deferral, other costs, refinancing market conditions and the random structure all come from a seeded generator.

| Dimension | Levels (configurations each) |
|---|---|
| Forecast horizon (years) | 1, 3, 5, 7, 10 (24 each) |
| Revenue log-volatility | low 0.03, medium 0.10, high 0.35 (40 each) |
| Persistence ρ | 0.0, 0.5, 0.9 (40 each) |
| Latent correlation | positive, zero (identity), negative, singular (ρ = +1), singular (ρ = −1) (24 each) |
| EBITDA margin anchor / volatility | healthy 30% ± 4 pts, thin 8% ± 6 pts, **negative −5%** ± 8 pts (40 each) |
| Reference rate anchor / volatility / bounds | normal 4% ± 1 pt; zero 0% at a 0% floor; **high 18%** ± 3 pts (bound 35%); **negative −0.5%** (bound −2%) (30 each) |
| Recovery | default-year EBITDA × 6; normalized EBITDA 20 × 5 with 10% costs and 3 of priority claims; multiple 0 (zero recovery); × 12 with 30% costs and 10 of priority claims (30 each) |
| Fixed structure | three-tranche (revolver with renewal; amortising first lien with lender share; second lien with PIK, not swept), unitranche with partial closing and cash-first funding, light bullet with specified-cash funding (40 each) |
| Seeded random structure | 1–4 facilities (30 / 31 / 25 / 34 configurations): random types, priorities, maturities up to horizon + 2, PIK, amortisation, floors, fees, renewal, replacement lender shares, sweep methods, funding methods and shortfall treatments |

**Scale.**

| Item | Count |
|---|---|
| Configurations | 120 |
| Paths generated (1,000 per configuration) | 120,000 |
| Path evaluations through V0.3 (2 structures each) | 240,000 |
| Same path compared across the two structures | 120,000 |
| Save, reload, re-evaluate comparisons (100 per configuration) | 12,000 |
| Zero-volatility configurations / paths exactly equal to the deterministic V0.3 result | 10 / 500 of 500 |
| Invalid-input cases / rejected | 16 / 16 |
| **Failures** | **0** |

**Checked on every evaluated path:**
- cash and debt reconciliation, in total and per facility (enforced by `evaluate_path`);
- no NaN or infinite value in any output field;
- the path stops at the first default; statuses are valid;
- no negative cash, debt or facility principal; revolver principal ≤ commitment;
- a facility that has closed never regains exposure or a claim;
- recoveries between 0% and 100% and never above exposure;
- **absolute priority** (a junior rank recovers only if every senior rank is paid in full);
- recovery value plus residual equity = distributable value;
- lender loss only when the lender still has exposure at default, and never above that exposure.

**Checked per configuration:**
- generated arrays are finite;
- the path set's fingerprint is unchanged after all evaluations;
- operating paths are identical under both structures;
- reloaded sets give identical results.

**Invalid inputs** (all rejected):
- correlation matrices: not PSD, inconsistent singular, asymmetric, diagonal ≠ 1, coefficient > 1, NaN;
- settings: persistence = 1, negative or infinite volatility, an anchor outside its bounds, zero paths;
- assumptions: negative principal, revolver drawn above its commitment, 150% tax rate, −100% revenue growth, 100% reference rate.

**Runtime:** 68.59 s in total (generation 0.29 s, save and load with full verification 2.4 s, evaluation 65.68 s), on Python 3.13.18, NumPy 2.5.3, Linux-6.18.44-fc-v1607-x86_64-with-glibc2.39, 2 cores.

## 3. Are the checks sensitive enough?

A campaign with zero failures is only meaningful if its checks can fail. Two defects were planted temporarily, using test-time patches only, with no code change:

| Planted defect | Before the fix to the checks | After |
|---|---|---|
| A. Recovery waterfall ignores seniority (one pro-rata pool) | **not detected** | 385 priority violations (campaign, 30 × 200 paths); 79 failures in `tests/test_randomized.py` |
| B. The operating path differs slightly (1e-9) under one structure | 220 detections | 220 detections |

## 4. Defects found and corrected in this milestone

| ID | Found by | Defect | Correction | Regression test |
|---|---|---|---|---|
| D1 (V04-I01) | ChatGPT review of PR #6 | Loading verified only the arrays; edited economic metadata (cash, recovery, tax, market) could silently change results | Versioned manifest; full verification on load (§12.6 of METHODOLOGY.md) | `TestEconomicInputTampering`, `TestManifest`, `TestMixedAndMalformedSets` |
| D2 (V04-I02) | ChatGPT review | Mutable metadata, and arrays that could be made writeable again | Private snapshot; copies out; immutable byte buffers; batch-boundary verification | `TestImmutability` |
| D3 | Sensitivity check (§3) | The absolute-priority checks in `tests/test_randomized.py` and the campaign accepted a pro-rata allocation across ranks (too weak) | Checks require seniors to be paid in full before any junior recovery | planted-defect result above; strengthened `test_randomized` |
| D4 | New test while implementing D1 | `integrity_problems()` stopped after a fingerprint mismatch and did not report further problems (it still failed closed) | Reports all problems | `test_non_finite_and_out_of_range_values` |
| D5 (V04-I04) | Clean-install check | Template packaging metadata (Python ≥ 3.14, Streamlit as core); the deprecated license table would break builds after 2027-02-18 | New `pyproject.toml`; SPDX license; Streamlit as the optional `dashboard` extra | `tests/test_environment.py`; CI `clean-install` job |
| D6 | Campaign design review | The first level-assignment scheme tied dimensions together (negative margins always with ρ = 0.9) | Independent, balanced, seeded shuffles per dimension | coverage table in §2 |

The financial engine (V0.3 waterfall, refinancing, recovery) was **not changed**. No campaign configuration found an engine defect, and V0.2/V0.3 equivalence is unchanged.

## 5. Remaining limitations

- **Hash limit.** Hashes cannot detect a deliberate rewrite of every file and hash for inputs that don't shape the paths, such as opening cash or the recovery multiple. Changes that do shape the paths are still caught by re-deriving the arrays.
- **Open methodology decisions.** F1–F7 (DECISIONS.md) remain open and still affect every evaluated path, for example no tax loss carryforwards and face-value recovery in the default year. The campaign checks consistency with the documented rules, not whether the rules are right.
- **Scope of the campaign.** It covers the dimensions above with fixed seeds. It is not exhaustive, and its structures are synthetic.
- **Speed.** Evaluation is single-threaded pure Python (about 0.3–0.7 ms per path, depending on structure and horizon). See docs/BENCHMARKS.md.

## 6. CI and other environments

See the pull request for independent GitHub Actions results, kept separate from these local results.
