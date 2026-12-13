# Product vision

A private credit underwriting and analyst workflow platform. Analysts start from their own fundamental view of a borrower, see how that view translates into credit risk under a given financing structure, and measure how much individual deal terms and lender protections are worth.

This document records the long-term target. **Nothing below beyond the deterministic V0.2 engine is built yet.** The roadmap is in TASKS.md.

## Principle: simulated risk is not calibrated risk

The platform will produce *simulated* default frequencies, LGDs and expected losses. They follow from analyst-supplied forecasts, volatilities and correlations, and are only as good as those inputs. Unless a future version explicitly calibrates against observed default and recovery data, and documents that calibration, every output must be labelled as a **model-implied estimate** — never as an empirical PD, a credit rating, or a rating-agency equivalent. This applies to code, outputs, documentation and interfaces.

## Engine 1: analyst-anchored stochastic credit underwriting

- **Inputs from the analyst:** operating forecasts (the "anchor"), borrower financials, financing terms, volatility assumptions and correlations between drivers (for example revenue growth, margin and rates).
- **Simulation:** generate many stochastic operating trajectories centred on the analyst's anchored forecast, using reproducible random seeds.
- **Per path:** run the integrated cash flow, debt service and liquidity model. Find whether and when a modeled default occurs. For defaulting paths, calculate exposure at default, recovery under creditor priority, LGD and lender loss.
- **Aggregation:** simulated probability of default (overall and by year), conditional LGD and EAD, expected loss, and distributions of lender returns.

## Engine 2: dynamic deal structuring

- The analyst changes financing terms **without regenerating the operating shocks**. Adjustable terms include:
  - debt sizing, spreads, amortisation, maturity, PIK and revolving facilities;
  - collateral, seniority, covenants and cash sweeps;
  - other lender protections.
- **Common random numbers:** the same seeded operating paths are reused across structures, so differences in outcomes come from the terms, not from simulation noise.
- **Objective:** quantify how each term affects default probability, recovery, expected loss, lender returns and borrower sustainability.

## Engine 3: covenant intervention and credit migration

- **Separate states:** performing, early-warning trigger, contractual covenant breach, financial distress, payment default, and ultimate lender loss.
- **A trigger or breach doesn't end a path.** It opens a decision point where conditional interventions may apply:
  - amendments, repricing, amendment fees;
  - equity injections, cash sweeps, extra collateral;
  - PIK toggles, maturity extensions and similar protections.
- **Interventions are conditional.** They depend on contractual rights, modeled negotiation outcomes and analyst assumptions. They are **not assumed to succeed**, and success doesn't necessarily improve creditworthiness.
- **After an intervention the path continues**, and the change flows through debt balances, interest, liquidity and later default risk.
- **Objective:** compare identical economic scenarios under the original terms, alternative structures and intervention-enabled structures, to measure the risk-adjusted economics of the financing and the incremental value of lender protections.

## Three independent model layers

Engines 1–3 operate on three layers, which are kept strictly separate in the code and in `assumptions.json`:

| Layer | Contents | Varied by |
|---|---|---|
| **A. Operating forecast and external economics** | Revenue, margins, capex, working capital, taxes and other operating cash costs; reference interest rates; refinancing market conditions; recovery valuation; operating uncertainty (future) | Engine 1 (stochastic paths around the analyst anchor) |
| **B. Negotiable financing terms** | Facilities, pricing, PIK, amortisation, maturity, fees, sweeps, liquidity facilities, creditor seniority, lender participation | Engine 2 (alternative structures on identical paths) |
| **C. Conditional intervention** | Early warnings, covenant breaches, contractual remedies, negotiated amendments | Engine 3 |

These layers feed the credit risk and lender return outputs: PD, EAD, LGD, EL and IRR.

Operating scenarios are generated once and reused across every financing structure. The forecast horizon is independent of loan maturities, so changing a maturity never requires regenerating the operating paths.

## How the V0.3 architecture prepares for this

V0.3 is deterministic but organised so the engines can be added without a rewrite:

| V0.3 component | Role today | Future role |
|---|---|---|
| `PathYear` / `build_operating_path` (`credit_engine/inputs.py`) | One analyst-anchored deterministic path per scenario, with yearly operating inputs and reference rates | Engine 1's seeded generator outputs tuples of the same `PathYear` objects, one per simulated path, stored and reused (common random numbers) |
| `credit_engine/paths` (V0.4) | Seeded, correlated, persistent stochastic revenue, margin and rate paths around the analyst anchors; saved with fingerprints and reused read-only; single-path V0.3 evaluation | Engine 1 inputs; the same saved paths are evaluated under alternative structures (common random numbers) in V06-COMPARE |
| `RefinancingMarket`, `RecoveryAssumptions` (`inputs.py`) | Constant per scenario | Can become path-dependent (for example, refinancing spreads widen as EBITDA falls) |
| `FacilityTerms`, `FinancingStructure` (`inputs.py`) | Any number of facilities with their own pricing, PIK, amortisation, maturity, fees, priorities and lender share | Engine 2 swaps structures against fixed paths; `--financing` and `forecast(..., financing=)` already do this deterministically |
| `FacilityState`, `make_replacement` (`facilities.py`) | Tracks each facility's principal and commitment over time; a refinancing closes the original facility (its lenders exit) and creates a new replacement facility with its own terms and lender share | Engine 2 compares structures including replacement assumptions; Engine 3 interventions (repricing, extensions, PIK toggles, fees) become explicit, logged changes |
| `run_structure` / `step_year` (`waterfall.py`) | Runs one year at a time | Engine 3 inserts covenant tests and conditional interventions between yearly steps; the path continues afterwards |
| `status` / `default_type` | performing, liquidity_warning, payment_default, maturity_default | Expands into the credit-migration states (early warning, covenant breach, distress…) |
| `distribute` (`recovery.py`), lender fields | Absolute-priority waterfall with facility- and lender-level EAD, LGD and losses; lender cash flows and investment status kept separate from borrower status | Path-level loss and cash flow inputs for PD, LGD, EAD, EL and lender IRR |
| `reconciliation_errors` (`reconciliation.py`) | Checks every scenario, consolidated and per facility | Checks every simulated path |
| `summarize` (`credit_engine/__init__.py`) | Headline numbers per scenario | Aggregation across paths into simulated PD, LGD, EAD, EL and return distributions |

Design rules for later versions:
- Operating paths, financing terms and intervention policies stay separate inputs, and runs never modify them.
- All randomness comes from explicit seeds recorded with each run.
- Every path must reconcile.
- Interventions are explicit, logged events, never silent adjustments; they are not assumed to succeed.
