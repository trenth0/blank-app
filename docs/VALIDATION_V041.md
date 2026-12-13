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

---

## 7. Correction cycle 1: ChatGPT review of 5bb1efb (FIX_REQUIRED)

### 7.1 Issues and corrections

| ID | Review finding | Correction | Regression tests |
|---|---|---|---|
| **V041-R01** | A directly constructed `PathSet` with inconsistent fingerprints or economic inputs passed structural checks only, and single-path evaluation accepted it | `PathSet.__init__` runs the **full** integrity verification for every creation route: `generate()`, `load()` and the public constructor. Construction fails on any problem, so no unverified object exists. Evaluation also requires a private verification token, checked **before anything is read**. Objects created without `__init__` are refused. `copy`/`deepcopy` return the same immutable object; pickling is refused (use save/load). Single-path evaluation still does not re-hash; batch start and end re-verify | `tests/test_paths_review_v041.py::TestR01VerificationBoundary`: changed recovery multiple, opening cash, minimum cash, tax rate, refinancing market and swapped fingerprints all give **no result**; objects that bypass `__init__` are refused; integrity is checked exactly twice per batch and never per path |
| **V041-R02** | `path_ids` was reassignable, and callers received the internal ndarray objects, whose shape and dtype headers could be changed | All attributes are frozen after construction; `path_ids` is a read-only tuple. Arrays are stored as immutable `bytes`; internal headers are never exposed. `arrays` returns **new headers on every access** (their `.base` is the bytes object), so changing a returned array's shape or dtype, or calling setflags, cannot reach the path set | `TestR02PublicImmutability`: attribute reassignment and deletion; header shape and dtype changes; setflags; metadata edits on copies; alternative-structure evaluations. Paths, IDs, fingerprints, metadata and results are all unchanged |

**Defects found while correcting:**
- evaluation read path-set attributes before checking the token, so an unverified object gave an unclear `AttributeError`; fixed;
- the campaign's zero-volatility section crashed instead of recording an error; made robust.

### 7.2 New finding R1: PIK on revolvers (edge stress profile)

The new **edge** profile of `validation/stress_campaign.py` found that V0.3 validation accepted `pik_rate` on revolvers.
- **Effect:** capitalised PIK took a fully drawn revolver above its commitment, and the engine's reconciliation then **refused** the result. No incorrect number was ever produced.
- **Minimal reproduction:** commitment 20, drawn 20, PIK 3%, no revolver paydown → 20.6 after year 1.
- **Correction (fail-closed, no new methodology):** validation now rejects revolver PIK with a clear message, like amortisation on revolvers.
- **Owner decision (2026-12-13):** option (a), rejecting revolver PIK, approved only as a **temporary supported-feature limitation**. Revolver PIK is to be governed eventually by the submitted contractual provisions, not universally prohibited (DECISIONS.md R1). The other options considered were (b) PIK outside the commitment and (c) PIK counting against the commitment with a switch to cash interest.
- **Coverage:** regression test added, and the case is now in the invalid-input list.

### 7.3 Campaigns (local, after all corrections)

| Campaign | Configurations | Paths generated | Path evaluations | Reload comparisons | Time (s) | Failures |
|---|---|---|---|---|---|---|
| Standard, seed 41 (repeat) | 120 | 120,000 | 240,000 | 12,000 | 70.2 | 0 |
| Standard, seed 4242 (new) | 120 | 120,000 | 240,000 | 12,000 | 73.3 | 0 |
| Edge, seed 7 (new profile; 1,000 paths, every 10th config a 1-path set) | 120 | 108,012 | 216,024 | 10,812 | 101.5 | 0 |
| Edge, seed 8 (new profile; 300 paths, more configurations rather than more paths) | 120 | 32,412 | 64,824 | 5,412 | 42.1 | 0 |
| **Total** | **480** | **380,424** | **760,848** | **40,224** | 287 | **0** |

Every campaign also ran 10 zero-volatility configurations (2,000 paths in total, all exactly equal to the deterministic result) and 17 invalid-input cases each (68 of 68 rejected).

**Determinism.** The seed-41 repeat reproduced all **120/120 path-set fingerprints** of the first V0.4.1 run (before R01/R02), so the corrections changed no generated path.

**Edge-profile coverage (seeds 7 and 8, 240 configurations), previously untested:**
- horizons 1/2/12/20/30 (50/44/50/53/43 configurations);
- correlations: identity, near-singular (0.999), rank-1 all-positive, rank-1 mixed-sign, strongly negative;
- persistence 0/0.95/0.99;
- revenue volatility 0, 0.6, 1.0 or yearly paths;
- margin anchors −20%/2%/25%/60%, with tight bounds in 139 configurations;
- rate anchors −1%/0%/5%/25%, with tight bounds in 82;
- 3–8 facility structures, including:
  - zero commitments, zero principal, 100% and yearly amortisation;
  - year-1 maturities, 1–2-year renewal terms, very large specified cash contributions;
- opening revenue 0.5 to 10,000;
- zero or very large minimum cash;
- recovery with zero normalized EBITDA and 100% costs, or priority claims of 100,000;
- closed or strict refinancing markets.

### 7.4 Planted defects (test-time patches only)

| Defect | Detected? |
|---|---|
| A. Recovery ignores seniority | 370 campaign failures (30 configs × 100 paths) |
| B. Operating path depends on the financing structure | 520 campaign failures |
| C. Payment allocation overpays by 0.1% | 874 campaign failures (reconciliation) |
| D. Constructor skips full verification (R01) | 19 of 26 integrity/review tests fail |
| E. `arrays` exposes internal headers (R02) | 1 of 26 tests fails |
| F. Evaluation skips the verification token (R01) | 1 of 26 tests fails |
| G. Public attributes reassignable (R02) | 4 of 26 tests fail |
| Control (no defect) | 0 of 26 fail |

### 7.5 Tests

| | Count |
|---|---|
| Before this cycle (5bb1efb) | 140 |
| After this cycle | 149 (all pass locally on Python 3.13.18/NumPy 2.5.3, 3.12.13/2.5.5 and 3.10.20/2.2.6; CI results in the PR) |

There are 9 new tests (8 for R01/R02 and 1 for R1). Three earlier tests were updated to the stronger behaviour: inconsistent sets are now rejected at construction rather than at batch or save time.

