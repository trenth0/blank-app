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

## How the V0.2 architecture prepares for this

V0.2 stays deterministic but is organised so these engines can be added without a rewrite:

| V0.2 component | Role today | Future role |
|---|---|---|
| `PathYear` and `build_operating_path` (`credit_engine/inputs.py`) | One flat deterministic operating and market path per scenario | Engine 1's stochastic generator will output lists of the same `PathYear` objects, one list per simulated path, seeded and stored for reuse |
| `FinancingTerms` (`inputs.py`) | One debt structure from `assumptions.json` | Engine 2 varies these terms against fixed paths (common random numbers). It will grow into a list of facilities with their own terms and seniority |
| `ValuationTerms` (`inputs.py`) | Refinancing and recovery multiples | Recovery under creditor priority; possibly path-dependent valuation |
| `run_waterfall` / `step_year` (`waterfall.py`) | Steps one year at a time from a `BalanceState` | The per-path engine. Engine 3 inserts covenant tests and interventions between yearly steps, changing balances and terms before the next year |
| `status` / `default_type` (`waterfall.py`) | performing, liquidity_warning, payment_default, maturity_default | Expands into the credit-migration state set (early warning, covenant breach, distress…); defaults are already separated from warnings |
| `recovery_at_default` (`recovery.py`) | Equal-ranking recovery | Priority waterfall across facilities and other claims |
| `reconciliation_errors` (`reconciliation.py`) | Checks every scenario | Checks every simulated path, so stochastic results can't silently break accounting identities |
| `summarize` (`credit_engine/__init__.py`) | Headline numbers per scenario | Aggregation across paths into simulated PD, LGD, EAD, EL and return distributions |

Design rules for later versions:
- Operating paths, financing terms and valuation rules stay separate inputs.
- All randomness comes from explicit seeds recorded with each run.
- Every path must reconcile.
- Interventions are explicit, logged events, never silent adjustments.
