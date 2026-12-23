# Proposal: Shapley attribution of operating assumptions, dependence, persistence and financing (AASC Tranche V-A item 9)

Status: **PROPOSAL ONLY. Not implemented. Implementation requires separate owner authorization.** Nothing in this document changes a
calculation. The implemented attribution remains the exact financing-only Shapley of Tranche IV (`attribute_structures`, decisions
AASC-T4-D11 and AASC-T4-D18), visualised in Tranche V-A as a contribution waterfall (docs/AASC_TRANCHE_VA.md section 7).

All results discussed here would be model-implied attributions for a synthetic borrower. They would not be calibrated probabilities of
default, ratings or causal statements about a real company.

## 1. Question

An analyst asks how much of a change in a credit metric comes from each change in assumptions. Examples:

- the bear anchor of revenue growth moves from P10 to P5;
- a heavier left tail is chosen for EBITDA margin;
- the revenue–margin latent correlation moves from 0.5 to 0.7;
- persistence moves from 0.5 to 0.8;
- the cash spread is widened.

The metric could be lender expected loss, cumulative default frequency at the horizon, or expected lender NPV.

## 2. Players and the value function

### Players
A **player** is one named group of assumption changes. Each player has a reference value and an alternative value. The proposed
player types are:

| Type | Reference to alternative | Granularity options |
|---|---|---|
| Marginal | the approved calibration of one driver (all periods, or one period) to an alternative calibration | per driver; per driver and period; all marginals as one player |
| Dependence | the approved latent correlation matrix R0 to an alternative R1 | whole matrix; blocks of drivers; single pairs (see section 4) |
| Persistence | phi0 to phi1 | one player |
| Financing | a contract change group (as in Tranche IV) | one group per edit, or grouped edits |

### Value function
For a coalition S, `v(S)` is the population metric. It is computed with the players in S at their alternative values and all other
players at their reference values. The evaluation uses the same N paths and the same random innovations for every coalition (common
random numbers, section 5).

`v(∅)` must reproduce the approved current evaluation **bit-identically**. The empty coalition is the record the analyst already has,
so this is a hard gate: if it fails, nothing is published.

### Shapley value
The Shapley value is the exact weighted average of marginal contributions over all 2^K coalitions:

`phi_k = sum over S not containing k of |S|! (K - |S| - 1)! / K! x [v(S ∪ {k}) - v(S)]`

It satisfies **efficiency**: `sum over k of phi_k = v(all players) - v(∅)`. Efficiency is checked per path and in aggregate, as in
Tranche IV.

## 3. Constructing correlated counterfactuals

The AASC joint model draws latent Gaussian vectors:

- `Z_1 = A e_1`
- `Z_t = phi Z_(t-1) + sqrt(1 - phi^2) A e_t`, where `A A' = R`.

The operating value is `X_(i,t) = F_(i,t)^-1(Phi(Z_(i,t)))`.

A counterfactual for coalition S keeps the innovations `e_t` of every path. It then rebuilds the path from the coalition's R, phi and
marginals:

- **Marginal players.** The same latent `Z` goes through the alternative quantile function. Ranks, and therefore dependence, are
  unchanged, so the contribution isolates the marginal shape. Eligibility rules (support, bounded methods, monotonicity) are checked for
  the alternative exactly as for an approved calibration. An ineligible alternative is refused, never repaired.
- **Persistence.** The same `e_t` with `phi1`. Feasible for `0 <= phi < 1`, the existing domain (`credit_engine/aasc/dependence.py` refuses negative, oscillating persistence). *Corrected after the independent review: an earlier version said `|phi| < 1`.*
- **Correlation.** The same `e_t` with a factor `A1` of `R1`. **The coupling depends on the factor.**
  - A Cholesky factor depends on driver order.
  - The symmetric square root `R^(1/2)` does not depend on order. Its eigenvector signs and degenerate eigenspaces must be fixed
    deterministically.
  - Population values `v(S)` do not depend on the coupling: each coalition's paths are a valid sample of its own model whatever the
    factor.
  - Per-path contributions, and so the sampling variance of `phi_k`, do depend on the coupling.
  - Proposal:
    - use the factor of the existing joint engine for the reference coalition, so that `v(∅)` is reproduced bit-identically;
    - use the symmetric square root for every coalition that changes R, so the result is order-invariant;
    - report only population contributions, never a per-path "cause".
  - **Owner decision needed:** whether the reference coalition should also move to the symmetric square root. That would require a
    new joint-run format, because the approved run's paths would change.

## 4. Infeasible coalitions

A coalition is **infeasible** when its configuration is not a valid model or the canonical engine refuses it. The cases are:

1. **Hybrid correlation matrices.** With pair-level players, a coalition can mix entries of R0 and R1 into a matrix that is not
   positive semi-definite.
   - A convex combination of two valid correlation matrices is valid, but an entrywise mix generally is not.
   - Proposal: no repair, no nearest-PSD projection. The coalition is reported infeasible with its smallest eigenvalue, and the
     decomposition is partial, exactly as in Tranche IV.
   - The analyst can regroup: the whole matrix as one player is always feasible. A block player is feasible when every mixed matrix is
     PSD, and this is checked up front for all 2^K coalitions before any engine run.
2. **Ineligible marginal combinations.** For example, a bounded method with a support that another player's change violates, or a
   non-monotone quantile function.
3. **Financing conflicts.** These follow the existing `_conflicts` and the canonical change gate.
4. **Engine domain refusals.** For example, a path whose revenue growth is at or below -100%. As in Tranche IV, any refused path stops
   the population outputs of that coalition from being computed. They are never computed on a reduced population.

With an infeasible coalition there is no Shapley decomposition. The report lists every infeasible coalition with its reason, and gives
the total change when the empty and full coalitions are both feasible. Alternatives that could be offered later, each requiring a
decision:

- the **Owen value**, a hierarchical grouping in which the infeasible mixes are never formed;
- a **path (Aumann–Shapley) decomposition** along `R(t) = (1 - t) R0 + t R1`. Every point on this path is valid, but the metric must be
  differentiable, and default indicators are not.

## 5. Common random numbers and sampling uncertainty

- **Common random numbers.** Every coalition reuses the same innovations, the same path ids and the same mapped deterministic inputs.
  Differences `v(S ∪ {k}) - v(S)` are therefore paired and have far lower variance than independent runs. This is the same principle
  as the Tranche IV same-path comparison.
- **Sampling uncertainty.**
  - For each path i, the per-path contribution is `phi_(k,i) = sum_S w_S [m_i(S ∪ {k}) - m_i(S)]`, where `m_i` is the path-level metric
    (for example the path loss, the default indicator or the path NPV).
  - Paths are independent, so the `phi_(k,i)` are i.i.d. across paths. The estimate is `phi_k = mean_i phi_(k,i)`, with standard error
    `sd_i(phi_(k,i)) / sqrt(N)` and a normal or bootstrap interval.
  - Efficiency holds exactly per path, so the intervals are coherent with the total change.
  - Metrics that are ratios (conditional LGD, conditional IRR statistics) are not linear in the paths. They are excluded from
    attribution or handled with the delta method. Proposal: attribute only population means, namely EL, the PD indicator and the NPV
    over resolved paths, and only where the resolved set is identical across coalitions.
- **Discontinuities.** Default indicators make `phi_(k,i)` take a few discrete values. Intervals can be wide, and rare-event rules
  (minimum event counts, as in the V0.5 rare-event threshold) apply. A contribution whose interval contains zero is labelled "not
  distinguishable from zero at this path count".
- **Interactions.**
  - Shapley shares each interaction equally. The report would also give one-at-a-time effects, the Shapley–one-at-a-time difference
    already shown in the Tranche V-A waterfall, and optionally the pairwise Shapley interaction index for K ≤ 6.
  - Operating–financing interactions (a spread change mattering more on weak paths) would be shown explicitly, not hidden in either
    side.

## 6. Computational budget

Each coalition is a full evaluation of N paths through the canonical engine, with the parity audit, reconciliation and input echo. The
cost is therefore about `2^K x N x (engine cost per path)`.

| Grouping | K | Coalitions | Engine runs at N = 1,000 |
|---|---|---|---|
| marginals as one player + matrix + phi + 2 financing groups | 5 | 32 | 32,000 |
| 3 driver marginals + matrix + phi + 2 financing groups | 7 | 128 | 128,000 |
| 3 driver marginals + 3 correlation pairs + phi + 3 financing groups | 10 | 1,024 | 1,024,000 |

The measured Tranche V-A benchmark (docs/AASC_TRANCHE_VA.md section 12) puts the cost of one evaluation at about 3.3 seconds per
1,000 paths (5 periods, parity audit on 10 paths) on this two-core machine, and several times more with all-path parity. So K = 7 at
N = 1,000 is about 7 minutes with reduced parity and tens of minutes with full parity, in one process. K = 10 (over 55 minutes with
reduced parity) is impractical without sampling.

Proposal:

1. **Exact Shapley up to K = 7** behind the explicit budget preflight of Tranche IV (R06). Path evaluations above the budget are
   refused before any work. Coalition records are released after their per-path vectors are extracted.
2. **Above K = 7: Owen values with owner-chosen groups**, or **permutation-sampling Shapley** (Castro, Gómez and Tejada 2009) with
   antithetic permutations. This adds a second sampling layer, which is reported separately from the path-sampling interval.
   Efficiency then holds only in expectation and must be reported as such.
3. Parity audit: full on `v(∅)` and `v(all players)`, reduced and disclosed on the intermediate coalitions. This is an owner decision,
   because Tranche IV keeps all-path parity by default.
4. No caching across coalitions beyond the shared innovations. Every coalition's financial statements are recomputed by the canonical
   engine.

## 7. Authority and labelling

- Alternatives are **sensitivity assumptions**, not approved calibrations. They never become executable calibrations, and the
  attribution never changes a production result.
- The attribution artifact is bound to:
  - the source run's identity and approvals;
  - the reference and alternative specifications, with their fingerprints;
  - the coupling factor;
  - the contract versions;
  - the settings.
- It is current only while all of these still match. Once restored it is historical.
- Labels: "model-implied attribution under stated analyst assumptions; population contributions; not causal; not calibrated".

## 8. Validation plan (to be written as tests first if authorized)

- Two-player hand cases with closed-form metrics, for example a linear loss in the marginal mean, checking the exact Shapley,
  efficiency, symmetry, the dummy player and additivity.
- `v(∅)` bit-identical to the approved evaluation. `v(financing-only coalitions)` equal to the Tranche IV `attribute_structures`.
- PSD feasibility of hybrid matrices, checked independently by eigenvalues.
- A common-random-numbers variance reduction demonstrated against independent seeds.
- The budget preflight refuses before any evaluation, and memory is bounded by one coalition record.
- Interval coverage of the per-path contribution estimator, by repeated seeds on a small synthetic model.

## 9. Owner decisions requested

1. Player granularity: driver-level marginals; matrix, block or pair dependence players.
2. The coupling factor for changed correlation matrices, and whether the reference coalition keeps the existing joint-engine factor.
3. Exact up to K = 7 only, or also Owen or permutation-sampling Shapley.
4. The metrics to attribute: EL, horizon PD, expected NPV.
5. Parity coverage on the intermediate coalitions.
6. Whether a combined operating-plus-financing attribution is shown in the dashboard or only exported.

## 10. Independent review notes (PR #26, comment 7967994722): input for the separate authorization

The reviewer's notes are recorded here as input for the owner. They are not decisions and not an authorization; nothing below is
implemented.

- **Recommended scope.**
  - Per-driver marginal players, the entire correlation matrix as one player, one common persistence player, and grouped supported
    financing terms.
  - Exact Shapley only, K ≤ 7, with an explicit 128,000 path-evaluation budget.
  - All-path parity for every coalition (this replaces the reduced-parity option in section 6, point 3).
  - Lender and borrower EL and horizon PD as metrics. NPV only for a fully resolved, representable population.
  - Defer conditional IRR attribution and the Owen and permutation approximations.
- **Preserve:** the bit-identical reference coalition and parity with the existing financing-only attribution.
- **Coupling.** The proposed switch from the reference factor to the symmetric square root for changed matrices needs separate
  justification:
  - finite-sample coalition means depend on the coupling;
  - a discontinuous switch of factor can add Monte Carlo variation between nearly identical matrices.
  - Required instead: a reference-compatible coupling (for example orthogonal alignment to the reference factor), with tests for
    singular, near-reference and dummy-player cases.
- **Persistence domain** is [0, 1) (corrected in section 3).
- **Common random numbers.** Their variance reduction is empirical, not guaranteed, and must be shown rather than assumed.
- **Permutation sampling.** Complete sampled permutation contributions telescope exactly, if permutation sampling is ever considered.
- **Claims.** No causal claims.
- **Timing.** Separate authorization, after Tranche V-A closes.
