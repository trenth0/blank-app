# 6. Private credit analyst workflow and dashboard

Status: **PROPOSED** design, revision 2. The states and rules behind these pages are in document 02, section 2.4. Pages show authority; they never create it.

## 6.1 The workflow in one page

| Stage | The analyst does | The program does | Approval | The program refuses when |
|---|---|---|---|---|
| **A. Transaction setup** | Imports borrower, industry, transaction type, ownership, currency, closing date, opening capitalization, horizon | Checks sources = uses, facilities = opening debt, and the independent anchors; shows every date | – (part of input approval) | Currency is not USD; balances do not tie; dates are not anniversaries; anchors are missing |
| **B. Fundamental underwriting** | Supplies history, management case, and own bear, base and bull; sources, reasons, open diligence items | Shows growth, margin and cash conversion next to history; lists missing sources | – (part of input approval) | A required value or source is missing; a level disagrees with its growth rate |
| **C. Debt structure** | Enters facility terms; reviews the unsupported-terms register | Runs the contract gate; explains each refusal | **1. Inputs:** the whole displayed package | Any blocking term is active or unknown |
| **D. Deterministic proof** | Runs three deterministic cases; fixes differences in the workbook | Compares source, engine and recalculation line by line | **2. Reconciliation** | Any rule in document 05, section 5.10 |
| **E. Statistical calibration and simulation** | Sets percentiles, distribution, bounds, correlations, persistence, with reasons; starts the run | Tests eligibility and matrix validity; previews; evaluates every path | **3. Calibrations and dependence** (existing approvals, then confirmed for this deal). **4. Simulation** | Ineligible marginal; invalid matrix (never repaired); missing persistence; anything changed since approval 2 |
| **F. Underwriting judgment** | Reads liquidity, debt service, refinancing, risk and returns; tests structures | Labels every number with its population | none | The metric is not defined for the population |
| **G. Explanation and report** | Runs attribution, picks paths, writes the credit view | Builds the report from CURRENT records only | **5. Report release** | A record is HISTORICAL, or a required section is missing |

Proof comes before calibration. The first draft had them the other way round (stages D and E), which let statistical work start on an unproven
model (review P2-R01).

**Two rules**

- **Management forecasts are never the base case by default.** P2-1 keeps them as a named source for comparison. The analyst must
  create a base case, even if it copies management's, and say why.
- **Judgment and evidence stay separate.** Each calibration is tagged `analyst judgment`, `informed by history` or `estimated from data`.
  Nothing in the project can honestly use the third tag yet.

## 6.2 Diligence list

Each item has an owner, status, source and the input it affects. An open item that affects a stochastic driver or a facility term appears in
the report as a limitation. It does not block unless the analyst marks it critical. A blocking contract term always blocks.

## 6.3 Underwriting questions and where the answers come from

| Question | Output | Exists today? |
|---|---|---|
| Can the borrower pay in the bear case? | Year-by-year liquidity headroom, debt-service coverage | Values yes; page no |
| When does liquidity get tight? | Liquidity-warning frequency by year; worst paths | Yes |
| Can it refinance? | Leverage and coverage capacity in the maturity year against the amount due | Yes per path; no summary across refinancing assumptions |
| What do we lose if it goes wrong? | EAD, LGD, EL, principal loss | Yes |
| Where is the risk concentrated? | Shapley contributions; default year and type | Yes |
| Is a different structure better for us? | Same-path comparison of two contracts | Yes, for five editable terms |

The full list of committee questions is in document 13.

## 6.4 Lender economics

**Definitions to keep apart.** *Contractual yield* is the return if every payment is made. *Realized IRR* is calculated path by path, including
defaults. *Expected NPV* is an average over paths at a stated rate. None of these is a forecast.

| Topic | Today | Needed for a private credit professional |
|---|---|---|
| Contractual yield vs realized IRR | Realized IRR per path; no contractual yield line | Show both, and the gap. Calculation: IRR of the no-default schedule (P2-2) |
| Expected cash interest | In every ledger; not summarized | Mean and percentiles by year (display only) |
| Expected principal loss | Per path in recorded outcomes | Show beside claim loss |
| PIK accrued vs cash received | Separated in the ledger | Show PIK as a share of income, and PIK never collected |
| Downside IRR distribution | P5, median, P95 with counts | Add the average of the worst 5% of paths, labelled as sampling-sensitive |
| P(IRR < 0) and P(IRR < hurdle) | Yes, with denominators | – |
| Expected NPV | Yes, if the rate is entered | Show at three rates |
| Time to default | Yes, by year | – |
| Recovery timing | Default year on this route | Analyst delay, as in V0.5 (P2-9 or later) |
| Reinvestment | IRR makes no reinvestment assumption explicit; NPV does | Offer a terminal-wealth measure only after a decision on the rate |
| Cash multiples | Yes, gross; marks shown separately | – |
| Capital at risk | Lender exposure by year | Show peak exposure and average life |
| Refinancing exposure | Principal due, capacity, gap per path | Share of paths that depend on refinancing, by leverage cap |
| Facility-level economics | In the ledger; not displayed | IRR and EL by facility position |
| Lender vs borrower EL | Both | Explain the difference: share and rank |

**Horizon.** Full-population returns need every path to resolve inside the forecast (document 02, section 2.6). Book value at the horizon is a labelled
valuation, shown apart from cash.

The features behind these figures, and what each needs, are in document 12.

### Could it support pricing analysis?

| Question | Possible today | What is missing |
|---|---|---|
| Effect of a spread, floor, amortization, maturity or participation change | **Yes**: same-path comparison and exact Shapley | Wider terms (P2-2) |
| Minimum spread for a model-implied hurdle | **No** | A search over spreads. A higher spread also raises interest burden and defaults, so expected return may peak and then fall. The search must show the whole curve, not one answer |
| Trade-off between price and protection | By hand, pair by pair | A grid of stated structures with EL, NPV and default frequency side by side |

**Proposed limits on any later pricing work.** It would need its own authorization, plus: a stated objective (for example mean NPV at a
required return); stated constraints (maximum EL, minimum coverage, borrower acceptance); the same paths for every structure; sampling
error on each point; and a warning when the best point sits on the edge of the grid. It must never be called an optimal structure: the
model leaves out competition, relationship value and borrower behaviour.

## 6.5 Today's interface: duplication and confusion

| Finding | Effect | Proposal |
|---|---|---|
| Two forecast editors: single-case page 2 and three-case AASC | Two versions of "the forecast" | One deal package feeds both. The older editor stays for synthetic examples |
| Two simulation routes: volatility settings (V0.4) and approved anchors (AASC) | Different numbers for the same deal | Make AASC the underwriting route. Move V0.4 to "Research tools" |
| Two comparison and attribution pages | Unclear which to quote | One entry, with the method named |
| Two path-inspection views | Same question, two layouts | One view with an engine label |
| Two save and export systems | Easy to save the wrong one | One package per deal |
| The main AASC results sit behind two opt-in tabs | The main workflow looks optional | Put them in the workflow once the gate exists |
| Nine sections on one dashboard page | Long scrolling, hidden dependencies | One page per question |
| An "implemented" note that still says Tranches I–III | Out of date | Remove when that page is next changed |

## 6.6 Proposed dashboard

Fifteen sections in four groups. Each group ends with a decision.

| Group | Sections | Decision at the end |
|---|---|---|
| **1. Inputs** | Transaction setup · Forecast import · Input validation · Contractual financing | Approve the package |
| **2. Proof** | Deterministic financial reconciliation | Approve the reconciliation. Group 3 stays closed until then |
| **3. Risk** | Distribution calibration · Correlation and dependence · Monte Carlo simulation · Credit risk · Lender economics · Path inspection | Judge the credit |
| **4. Decision** | Financing comparison · Shapley explainability · Investment committee reporting · Saved evaluations and approval history | Release the report |

**Status shown everywhere, in words and with a symbol, never by colour alone**

| User question | Label | Where |
|---|---|---|
| Is this input approved? | `APPROVED by <name>, <date>` or `NOT APPROVED` | on every input block |
| Is this only an example? | `ILLUSTRATIVE` banner | whole page for synthetic or unapproved data |
| Is this result current? | `CURRENT`, or `HISTORICAL: <reason>` | next to every result title |
| Is it conditional? | `CONDITIONAL on 140 of 200 paths` | in the number's own caption |
| Is it unavailable? | `NOT AVAILABLE: <reason>` instead of a number | in the number's place, never 0 or blank |
| Is it the analyst's own deal? | `REFERENCE · reconciled` or `COUNTERFACTUAL · not reconciled` | next to every result title |
| Is a term unsupported? | `NOT MODELLED: <term>` and which results are withheld | contract page, every result page, report |

### Layout sketches (documentation only)

**Persistent header**

```
Deal: Synthetic Reference Co.   Package v4 APPROVED   Reconciliation PASSED   Run CURRENT   [SYNTHETIC · all terms modelled]
Inputs ✓ ── Proof ✓ ── Risk ● ── Decision ○
```

**Input validation**

```
┌ Refused (0) ┬ Notes (2) ┬ Anchors (4 of 4) ┬ Sources (18 of 18) ┐
│ ⚠ Growth 120% in bull year 1         E_Forecast_BULL  [Confirm] [Go to cell]       │
│ ⚠ Forecast ends before maturity      B_Transaction    [Confirm] [Why this matters] │
├────────────────────────────────────────────────────────────────────┤
│ Field            Source cell     In workbook    In the model    Approved           │
│ Opening cash     D_Opening!B5    30,000         30.0 USD m      –                  │
└ [Approve all inputs shown: package 7be2…] ────────────────────┘
```

**Credit risk**

```
Model-implied, not a calibrated probability · 2,000 of 2,000 paths
┌ Default frequency to year 7 ┐ ┌ Lender expected loss ┐ ┌ Main default type ┐
│  value  (95% sampling range)│ │ value, % of exposure  │ │ payment / maturity │
└─────────────────────────────┘ └───────────────────────┘ └────────────────────┘
[default by year] [loss distribution] [convergence]
Sensitivity to the refinancing leverage cap:  4.0x | 5.0x | 6.0x
REFERENCE · reconciled to source model v4
```

**Shapley explainability** — see document 07, section 7.4.

## 6.7 Accessibility and device support

Earlier browser checks covered desktop Chrome only. Screen readers, mobile layouts, high-contrast modes and other browsers are untested.
Targets for the new pages: keyboard access throughout, a table behind every chart, no meaning carried by colour alone, and readable
status and report pages at 390 px width. Editing correlation matrices and facilities stays desktop-only, and the page should say so.
