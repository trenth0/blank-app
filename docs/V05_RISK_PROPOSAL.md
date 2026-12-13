# V05-RISK: proposed implementation specification

> Superseded as the entry point by **docs/V05_IMPLEMENTATION_PROPOSAL.md** (2026-12-13), which adds the contract-schema integration, F2, the scope rule and the review recommendations. The formulas, data structures and reference tests below remain the detailed reference.

**Status: PROPOSAL ONLY.** This is documentation, prepared during V0.4.1 as a read-only architectural review. Nothing here is implemented, and nothing here approves new methodology. DEVELOPMENT_QUEUE.md lists V05-RISK as **Draft**. It needs owner approval, plus decisions on F1 and F6 and the items in §9, before any code is written.

All outputs described here would be **model-implied, simulated estimates** for synthetic borrowers. They are not calibrated probabilities of default, ratings or predictions.

---

## 1. What already exists (V0.4.1)

| Component | Provides | Used by V05 for |
|---|---|---|
| `credit_engine.paths` | Verified, immutable, saved path sets; stable path IDs; fingerprints | The population of N paths. Each path has a known ID and an input fingerprint |
| `evaluate_path` / `evaluate_paths` | One V0.3 `ModelResult` per path. Every year reconciles. Statuses: performing, liquidity_warning, payment_default, maturity_default. The path stops at the first default | First default event, type and year |
| V0.3 recovery waterfall | Per facility at default: EAD (principal including PIK + unpaid interest), recovery value, recovery %, LGD, claim loss, principal loss; lender share of each | Nominal EAD, LGD and loss |
| Lender fields | `lender_affected_by_default`, `lender_investment_status`; yearly lender funding, interest and principal received; facility `closed` flags; replacement facilities with their own lender share | Separating borrower default from lender-investment default; lenders who exit first |

**Conclusion of the review.** No engine change is needed for **nominal** horizon metrics. V05 is a pure aggregation layer over per-path outcomes. Discounted metrics need F6. Changing tax behaviour needs F1, which would change the per-path outcomes themselves.

## 2. Notation and per-path outcome definitions

Paths i = 1..N; years t = 1..T (T = forecast horizon).

| Symbol | Definition (from the V0.3 result of path i) |
|---|---|
| τ_i | First year with `default_proxy = true`; τ_i = ∞ if no default occurs by T (the path is **censored** at T) |
| k_i | Default type at τ_i: payment or maturity |
| EAD_{i,f} | Facility f exposure at default = principal (including capitalised PIK and unpaid scheduled or maturity principal) + unpaid cash interest and fees; 0 if f is closed or has no claim |
| R_{i,f} | Nominal recovery value from the absolute-priority waterfall at τ_i |
| CL_{i,f} = EAD_{i,f} − R_{i,f} | Nominal claim loss |
| PL_{i,f} = max(0, principal_{i,f} − R_{i,f}) | Nominal principal loss (recoveries applied to principal first, METHODOLOGY Q9) |
| s_f | Lender share of facility f; replacement facilities carry their own share |
| Borrower EAD_i = Σ_f EAD_{i,f} | Borrower loss L_i = Σ_f CL_{i,f} (0 if τ_i = ∞) |
| Lender EAD^L_i = Σ_f s_f·EAD_{i,f} | Lender loss L^L_i = Σ_f s_f·CL_{i,f} |
| D^L_i | Lender-investment default: τ_i ≤ T **and** EAD^L_i > 0 |
| X_i | Lender exit year: the first year in which every facility with s_f > 0 is closed, if that happens before τ_i |

**Borrower default and lender default.**
- A borrower default (τ_i ≤ T) is a lender-investment default only if the lender still has exposure at τ_i.
- A lender whose positions closed before τ_i (repaid by amortisation, sweep, cash or refinancing) has **exited**. It has no EAD and no loss for that path. This is already enforced by the engine and tested.
- Participation in a replacement facility is a **new investment**. Its exposure counts from its creation year.

## 3. Proposed metrics (nominal, horizon T)

**Default frequencies** (borrower; the same with D^L_i for the lender):

```
marginal (annual)     d_t  = #{i : τ_i = t} / N
cumulative            PD_t = #{i : τ_i ≤ t} / N            (PD_T = horizon default frequency)
conditional (hazard)  h_t  = #{i : τ_i = t} / #{i : τ_i ≥ t}
by type               d_t^payment, d_t^maturity            (sum to d_t)
```

**Exposure and loss**, conditional on default (D = {i : τ_i ≤ T}; empty D → undefined, reported as such):

```
conditional EAD                 E[EAD | D]   = Σ_{i∈D} EAD_i / |D|
exposure-weighted LGD           LGD_EW       = Σ_{i∈D} L_i  / Σ_{i∈D} EAD_i     (headline)
simple mean LGD                 LGD_mean     = Σ_{i∈D} (L_i / EAD_i) / |D|      (reported for transparency)
expected loss (horizon, nominal) EL          = Σ_i L_i / N
identity (exact)                EL = PD_T × E[EAD | D] × LGD_EW
```

- The **same formulas apply per facility**, and to the lender (EAD^L, L^L, D^L).
- **Principal-loss** versions use PL in place of CL.
- EL is reported both as currency and as a percentage of opening exposure, for the borrower and for the lender.
- Recovery-value sums are reconciled with the engine: R_i + residual equity = distributable value. Distributable value is available per path.

## 4. Discounted recovery and economic loss (requires F6)

Not implemented until F6 is decided. The candidate definitions, with recovery delay δ (years from default to recovery) and discount rate r:

```
PV recovery at default date     R_i^PV  = R_i / (1 + r)^δ
economic loss at default        EL_i^D  = EAD_i − R_i^PV
economic LGD                    LGD_i^E = EL_i^D / EAD_i
PV to the analysis date (t = 0) EL_i^0  = EL_i^D / (1 + r)^τ_i
```

**Double-counting rule.** If r is the contract rate, discounting already compensates for interest lost during the workout. In that case no post-default interest may be added to the claim. If r is a market or cost-of-capital rate, document what the difference represents.

**Example (hand-calculated).** EAD 100, nominal recovery 60:
- nominal LGD = 40%;
- with δ = 2 and r = 10%: R^PV = 60 / 1.21 = 49.587, so economic LGD = 50.41%;
- with default at τ = 3, the PV to t = 0 of the economic loss = 50.413 / 1.331 = 37.88.

## 5. Statistical uncertainty and Monte Carlo convergence

All are model-sampling uncertainty given the assumptions; they don't capture assumption or model uncertainty.

| Quantity | Proposed estimator of uncertainty |
|---|---|
| PD_t (a proportion) | Standard error sqrt(p(1−p)/N). **Wilson 95% interval** (well-behaved near 0 and 1). If there are zero defaults, report 0 with the Wilson upper bound (≈ 3.84/(N + 3.84); compare the "rule of three", ≈ 3/N) |
| EL (a mean of L_i) | Standard error = sample standard deviation of L_i / √N. Heavy tails are expected (most L_i = 0), so also report the share of paths with a loss and a **seeded bootstrap** percentile interval |
| E[EAD \| D], LGD_EW (ratios) | Seeded nonparametric **bootstrap by path** (resample path IDs). Use a dedicated random stream: proposed SeedSequence spawn key **2** (keys 0 = paths, 1 = interventions are reserved) |
| Convergence | Running estimates at N = 100, 200, …, N; standard error ∝ 1/√N; **batch means** (e.g. 20 batches) as a check. Proposed stopping rule, for the owner to choose: relative SE(EL) ≤ x% or absolute SE(PD_T) ≤ y bps |
| Structure comparisons (V06 prep) | Paired differences on **identical path IDs** from the same verified path set (common random numbers): Δ_i = L_i^A − L_i^B; SE = sd(Δ)/√N. This requires the same `path_set_fingerprint` |

## 6. Proposed data structures

```
FacilityOutcome (frozen dataclass)
  facility_id, replaces, created_year, recovery_priority, lender_share
  ead, recovery_value, claim_loss, principal_loss                 # nominal, at τ (0/None if no default)
  lender_ead, lender_recovery_value, lender_claim_loss, lender_principal_loss

PathOutcome (frozen dataclass)          # one per (path, financing structure)
  path_id, default_year (None = censored), default_type
  borrower_ead, borrower_claim_loss, borrower_principal_loss, recovery_value, distributable_value
  lender_ead, lender_claim_loss, lender_principal_loss
  lender_status_at_end   # no_position | exited (repaid) | outstanding | defaulted
  lender_exit_year       # None if never exited before τ / T
  facilities: tuple[FacilityOutcome]

OutcomeSet (immutable; same integrity pattern as PathSet)
  arrays (NumPy, one row per path): default_year (int, -1 = none), default_type code,
          borrower_ead, borrower_loss, lender_ead, lender_loss, ...
  metadata: path_set_fingerprint, financing_fingerprint (SHA-256 of the canonical financing JSON),
            engine/methodology versions, F-decision flags in force
  manifest + fingerprints; verified on construction and load (like V041-R01)

RiskSummary (plain dict / JSON)
  by_year: d_t, PD_t, h_t (borrower, lender, by type), with SE and Wilson intervals
  aggregates: PD_T, E[EAD|D], LGD_EW, LGD_mean, EL (+ % of exposure) for borrower and lender
  uncertainty: bootstrap settings (seed, resamples), intervals, convergence table
  labels: "simulated, model-implied; not calibrated"; open decisions in force (F1–F7, R1)
```

## 7. Proposed modules (new package `credit_engine/risk/`)

| Module | Responsibility | Depends on |
|---|---|---|
| `outcomes.py` | `extract_outcome(result) -> PathOutcome`: a pure function, with no aggregation and no randomness | V0.3 ModelResult |
| `outcome_set.py` | Build from a verified PathSet × financing (via `evaluate_paths`); save, load and verify (manifest) | `paths` |
| `aggregate.py` | Frequencies, conditional EAD, LGD_EW and LGD_mean, EL; the exact identity check | numpy |
| `uncertainty.py` | SE, Wilson intervals, seeded bootstrap (spawn key 2), convergence tables, batch means | numpy |
| `compare.py` | Paired differences across structures; requires the same `path_set_fingerprint` (V06 groundwork, not V05 scope unless approved) | `aggregate` |
| `discount.py` | Only after F6: PV recovery and economic loss | F6 decision |
| CLI | `simulate.py risk --path-set DIR --financing FILE --output DIR` → `outcomes.npz`, `summary.json` | all |

**Principles:**
- The financial engine stays untouched; aggregation never changes per-path results.
- Outcomes are keyed by (`path_set_fingerprint`, `financing_fingerprint`).
- Every outcome is reproducible from the saved path set and the financing file.
- Parallel evaluation across paths (docs/BENCHMARKS.md option 1) gives identical results, because paths are independent.

## 8. Hand-calculated reference tests (proposed)

**T1. Five-path toy** (borrower level; EAD and loss given directly to test the aggregation alone):

| Path | τ | EAD | Loss L |
|---|---|---|---|
| P1 | 2 | 100 | 40 |
| P2 | ∞ | — | 0 |
| P3 | 1 | 80 | 80 |
| P4 | 3 | 120 | 30 |
| P5 | ∞ | — | 0 |

Expected results with T = 3, N = 5:
- d = (0.2, 0.2, 0.2); PD = (0.2, 0.4, 0.6); h = (1/5, 1/4, 1/3).
- E[EAD | D] = 300/3 = 100.
- LGD_EW = 150/300 = 0.5; LGD_mean = (0.4 + 1.0 + 0.25)/3 = 0.55.
- EL = 150/5 = 30 = 0.6 × 100 × 0.5 (identity holds).

**T2. The lender exits before the borrower defaults.** The lender holds 40% of a term loan that is refinanced in year 1 (replacement lender share 0), and the borrower defaults in year 2. The existing V0.3 test case gives:
- borrower: τ = 2 and a loss > 0;
- lender: D^L false, EAD^L = 0, L^L = 0, status `exited` / `repaid`;
- the borrower PD includes the path; the lender PD does not.

**T3. Participation in the replacement.** The same case with a 25% replacement share: the lender funds 25 in year 1, EAD^L = 27.5 at τ = 2, and L^L = 27.5. This counts as a lender-investment default on the *new* position only.

**T4. Zero defaults** (N = 1,000): PD = 0; Wilson upper bound ≈ 3.84/1003.84 = 0.38%; LGD and conditional EAD reported as undefined, not as 0.

**T5. A zero-volatility path set.** All paths are identical, so PD ∈ {0, 1}, SE = 0, and EL equals the deterministic V0.3 loss exactly.

**T6. Paired comparison.** Two structures on the same 4 paths with losses A = (10, 0, 5, 0) and B = (8, 0, 9, 0): Δ = (2, 0, −4, 0), mean −0.5, sd(Δ) = 2.517, SE = 1.258.

**T7. Discount** (F6 illustration, only if approved): the example in §4.

**T8. Exact identity** EL = PD × E[EAD|D] × LGD_EW on every randomized case, to a tolerance of 1e-12 relative.

## 9. Edge cases and the decisions they need

| # | Issue | Why it matters for V05 | Options | Recommendation |
|---|---|---|---|---|
| **F1** | **Tax losses** | Loss years are common on stochastic paths. With no loss carryforward, taxes are overstated after a loss, which lowers cash and **biases PD and EL upward** | (a) Status quo, documented; (b) loss carryforward: opening balance, indefinite carryforward, optional annual usage cap as a % of taxable income, no refunds; (c) (b) plus an optional cap on interest deductibility with carryforward | **(b) with the usage cap defaulting to 100% and the interest cap off**, all analyst-configurable and labelled jurisdiction-neutral and synthetic. It needs a per-path loss-carryforward balance in the waterfall state and hand-calculated loss-to-profit tests. **Not implemented; owner decision** |
| **F6** | **Recovery timing and discounting** | Nominal LGD understates the economic loss when workouts take time. IRR (V0.9) needs dated recovery cash flows | (a) Nominal only; (b) nominal plus economic LGD with recovery delay δ and analyst rate r (§4); (c) (b) with r = each facility's contract rate; (d) dated recovery cash flows in lender cash-flow arrays | **Start V05 nominal-only (a), presented as such; add (b) as an optional second measure, with δ and r as analyst inputs**. Defer (d) to V0.9. **Owner decision** |
| H1 | Horizon censoring | Defaults after T are not observed. Maturities after T are never tested, so PD_T is a **horizon** frequency, not a lifetime PD | Report horizon PD only; or require T ≥ the last maturity; or extend paths | Report PD_T as horizon-limited; warn when any maturity is after T |
| H2 | EAD for undrawn revolvers | Engine EAD is drawn plus accrued at default. In payment defaults the revolver is usually already fully drawn | Drawn only (current); a credit conversion factor for undrawn amounts | Keep drawn only and document. The engine already draws to the limit before a payment default |
| H3 | Default definition | Defaults are rule-based proxies: missed payment, or maturity not refinanced. There are no covenants (V0.7) | — | Label all frequencies as proxy-default frequencies |
| H4 | Unit of aggregation | Borrower-level and lender-level results differ, and a lender can hold several positions | Report both; per facility and in total | Report both, always side by side |
| H5 | Single default per path | Paths stop at the first default: no cures or re-defaults | — | Document; interventions arrive in V0.8 |
| H6 | Open F2, F3, F5, R1 | Revolver availability in distress (F2), term-outs (F3), new money in partial closings (F5) and revolver PIK (R1) change default timing and recovery | Decide individually | Flag on every report as "in force"; **F2 is the most material for payment-default timing** |
| H7 | Sample-size target | Rare events need large N; uncertainty must be shown | Fixed N; or a stopping rule on SE | Default N = 10,000 with SE and intervals always shown. Owner to set the SE targets |
| H8 | Expected-loss unit | Percent of opening exposure, or of average or peak exposure | — | Report currency plus % of opening exposure; others optional |
| H9 | Defaults with zero exposure | A borrower with no debt can run short of cash (EAD = 0) | — | Count as a borrower proxy default. EAD = 0 contributes no loss; flag separately |

Lower-priority items (D3 interest timing, D13 working capital, Q7–Q10) affect results marginally and can stay documented.

## 10. Validation plan for V05 (see also docs/VALIDATION_STRATEGY.md)

- **Hand-calculated tests** T1–T8.
- **Independent reference implementation** of the aggregation (a plain-Python loop), compared with the NumPy implementation on randomized outcome sets.
- **Identity checks:** EL = PD × E[EAD|D] × LGD_EW; lender ≤ borrower when every share ≤ 1; recovery values reconcile with the engine.
- **Statistical checks:** Wilson coverage on synthetic Bernoulli populations with known p; bootstrap reproducibility under a fixed seed; convergence slope ≈ −1/2 on a log-log plot of SE against N.
- **Planted defects:** off-by-one year in τ; a lender loss counted after exit; LGD averaged by count instead of by exposure; censored paths counted as defaults.
- **Re-run of the V0.4.1 campaigns:** outcomes must be identical for saved and reloaded path sets, and across repeated runs.
