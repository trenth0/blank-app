# Product vision

A **contract-driven quantitative underwriting and deal negotiation platform**. Analysts start from their own fundamental view of a borrower and the actual contractual terms of a deal. They see how those terms translate into credit risk and lender economics, and measure how much individual terms and lender protections are worth.

This document records the long-term target (expanded by the owner on 2026-12-13). The approved roadmap is in DEVELOPMENT_QUEUE.md (authoritative) and TASKS.md (history). **Built so far:**
- the deterministic financing engine (V0.3);
- analyst-anchored stochastic paths (V0.4);
- integrity and validation hardening (V0.4.1);
- the contract schema (V0.4.2, in progress).

## Two-system design

### System A: quantitative financial backend (this repository)

A reproducible financial engine responsible for:
- analyst-anchored operating forecasts;
- stochastic economic scenarios;
- contract-sensitive debt and cash-flow calculations;
- contractual covenant evaluation;
- conditional lender remedies and negotiated interventions;
- borrower and lender default detection;
- PD, LGD, EAD, expected loss and lender returns;
- paired comparisons using identical underlying economic scenarios.

**System A must remain fully functional without System B or any dashboard.** Its only input contract with the outside world is the versioned contract schema (V0.4.2, `credit_engine/contracts`) plus the existing assumptions and path-set formats, and later a stable API (V0.10).

### System B: intelligent analyst workspace (separate application; not started)

A separate application and AI agent responsible for:
- uploading deal sheets, credit agreements and amendments;
- extracting structured contractual provisions, each associated with its source document and clause;
- identifying ambiguous, missing or unsupported terms;
- proposing modifications to specific metrics, terms and covenants, and creating new versions of deal structures;
- requesting analyst confirmation for material changes;
- calling System A through its validated interface;
- presenting, explaining and comparing **actual System A outputs**.

### Boundary rules

The AI agent must never:
- calculate financial risk outputs itself;
- modify the financial calculation code;
- silently invent contractual provisions;
- bypass backend validation.

Every number shown to an analyst comes from System A. Every contract term System A uses carries its source and confirmation status (provenance), kept separate from the normalized terms used in calculations. Confidence scores from extraction are informational only and never establish contractual validity.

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

## Contract-driven execution (future, see docs/CONTRACT_EXECUTION_ARCHITECTURE.md)

These outcome categories are kept distinct and executed in an explicit sequence:
1. mandatory contract mechanics;
2. conditional contractual rights;
3. internal lender warning signals;
4. contractual breaches;
5. potential negotiated interventions;
6. payment and maturity defaults;
7. recovery and lender losses.

Rules that follow from this:
- A covenant breach does not automatically become a payment default.
- An available lender remedy is not automatically exercised.
- A negotiated amendment does not automatically succeed.
- Every intervention has explicit conditions, timing, assumptions and auditable state changes.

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
