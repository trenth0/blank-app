# 5. Deterministic reconciliation specification

Status: **PROPOSED** method `AASC-SOURCE-RECON-2`, revision 2 (after review P2-R02 and P2-R03). Not implemented. Tolerances need owner approval.

## 5.1 Purpose

The engine must reproduce the analyst's own deterministic model **before** any stochastic result exists for that deal. This is a new check. The
existing `evaluate.deterministic_reconciliation` compares the AASC adapter with the canonical engine, and stays as it is.

A passed reconciliation shows that two calculations agree on stated inputs. It does not show that the inputs are right, or that simulated
frequencies are calibrated (document 08).

## 5.2 Three calculations

- **S**, the source model: results read from the workbook.
- **E**, the canonical engine: results from the approved package, for bear, base and bull.
- **H**, an independent recalculation from the same package: a separate program that imports no engine code. It is never published.

| S and E | E and H | S meets its own identities | Reading |
|---|---|---|---|
| agree | agree | yes | Match |
| differ | agree | yes | Mapping error or different method: X2 or X3 |
| differ | agree | **no** | Source-model error: X4 |
| any | **differ** | any | Suspected error in E or H: X6. Stop |

H is useful evidence, not proof. H and E follow the same METHODOLOGY, so a rule that is wrong there is wrong in both. The hand-worked cases of
document 11 have the same limit.

## 5.3 Identities

**Due and paid are different lines.** The first draft of this document mixed them, and its cash identity was wrong in every default year. On
the hand cases it overstated cash by USD 10, 6.75, 10 and 1 million (`evidence/check_reference_cases.py`).

**Cash, paid basis, every year:**

```
closing cash = opening cash + CFADS + revolver draws
             − interest and fees PAID − scheduled amortization PAID
             − revolver repayment − sweep repayment − maturity repaid from cash
             + unfunded operating shortfall
```

**The same identity, due basis** (this is how the engine's own check is written):

```
closing cash = opening cash + (CFADS − interest and fees DUE) − scheduled amortization DUE
             + revolver draws − revolver repayment − sweep repayment − maturity repaid from cash
             + funding gap
funding gap  = unpaid interest and fees + unpaid amortization + unfunded operating shortfall
```

The funding gap belongs **only** with the due basis. The two forms must give the same number.

*Example (RC-A4a).* Cash before debt service is 5; interest of 10 and principal of 10 are due. Interest paid is 5, principal paid is 0.
Paid basis: 5 − 5 − 0 + 0 = 0. Due basis: 5 − 10 − 10 + 15 = 0. The first draft gave −5 + 15 = 10.

**Unfunded operating shortfall** is the part of negative operating cash flow that no source covers. It is not a lender claim and not cash
received. It is reported so that cash stops at zero instead of going negative.

**Operating build:** CFADS = EBITDA − cash compensation and other costs − cash taxes − capex − working-capital investment.

**Debt, by facility:**

```
closing principal = opening principal + draw + PIK accrued + new funding (replacement loan)
                  − amortization PAID − revolver repayment − sweep repayment
                  − maturity repaid from cash − maturity repaid by refinancing
```

**Refinancing.** The replacement loan's proceeds equal the principal refinanced, and go directly to the old lender. They never pass through the
borrower's cash.

**Claims at default, by facility:** exposure = principal (with accrued PIK and any unpaid principal) + unpaid interest and fees. Unpaid interest
appears once. Exposure = recovery + claim loss.

**Lender, by facility and in total:**

```
net cash = − opening funding − later funding + share × interest and fees PAID
           + share × principal PAID or refinanced + share × recovery
```

- PIK is not cash when it accrues. It becomes cash only if the principal it joined is repaid.
- Amounts due but unpaid are never lender cash.
- Recovery is a separate line from interest and principal.
- A terminal valuation is a separate line from all cash (section 5.8).

## 5.4 Lines to reconcile

Machine-readable: `spec/reconciliation_lines.csv`. "Facility" lines are compared for each facility **and** in total.

| Code | Line | Equation | Level | Needed |
|---|---|---|---|---|
| L01 | Revenue | revenue(t-1) x (1 + growth) | borrower | required |
| L02 | EBITDA (engine definition) | revenue x margin | borrower | required |
| L03 | Adjusted or contract EBITDA | engine EBITDA + named adjustments; each side adds | borrower | disclosure |
| L04 | Cash compensation and other cash costs | input | borrower | required |
| L05 | Capital expenditure | maintenance + growth x (1 - reduction) | borrower | required |
| L06 | Working-capital investment | % x (revenue(t) - revenue(t-1)); negative = cash released | borrower | required |
| L07 | Taxable income | L02 - L04 - tax D&A - L11 - L12 - L15 | borrower | required |
| L08 | Tax losses used and closing balance | METHODOLOGY 3.1 | borrower | if carryforward |
| L09 | Cash taxes | rate x max(0, L07 - losses used) | borrower | required |
| L10 | Cash flow available for debt service (CFADS) | L02 - L04 - L09 - L05 - L06 | borrower | required |
| L11 | Cash interest DUE | opening principal x (max(reference, floor) + spread) | facility | required |
| L12 | Commitment fees DUE | (commitment - opening principal) x fee | facility | if revolver |
| L13 | Interest and fees PAID | L11 + L12 - L14 | facility | required |
| L14 | Interest and fees UNPAID | due - paid; zero unless payment default | facility | required |
| L15 | PIK accrued | opening principal x PIK rate; not cash | facility | if PIK |
| L16 | Scheduled amortization DUE | min(opening principal, % x original principal) | facility | required |
| L17 | Scheduled amortization PAID | equals L16 unless payment default | facility | required |
| L18 | Revolver draw | min(cash needed to restore the minimum, capacity) | facility | if revolver |
| L19 | Revolver repayment | from cash above the minimum | facility | if revolver |
| L20 | Sweep repayment | sweep rule, limited by cash above the minimum and the balance | facility | if sweep |
| L21 | Principal DUE at maturity | balance before maturity funding | facility | if maturity |
| L22 | Maturity repaid from cash | METHODOLOGY 6 | facility | if maturity |
| L23 | Refinanced principal = replacement funding | paid directly to the old lender | facility | if maturity |
| L24 | Closing principal | facility debt identity (5.3) | facility | required |
| L25 | Total debt | sum of L24 | borrower | required |
| L26 | Opening cash | closing cash of t-1; period 1 = opening balance | borrower | required |
| L27 | Closing cash | cash identity (5.3) | borrower | required |
| L28 | Undrawn commitment and draw capacity | commitment - drawn; capacity respects the borrowing limit | borrower | if revolver |
| L29 | Closing liquidity | L27 + undrawn commitment | borrower | required |
| L30 | Interest coverage | L02 / (L11 + L12) | borrower | required |
| L31 | Debt service coverage | L10 / (L11 + L12 + L16) | borrower | required |
| L32 | Gross leverage | L25 / L02 | borrower | required |
| L33 | Net leverage | (L25 - L27) / L02 | borrower | required |
| L34 | Shortfall against minimum cash | max(0, minimum - L27) | borrower | required |
| L35 | Funding gap and its three parts | unpaid interest and fees + unpaid amortization + unfunded operating shortfall | borrower | required |
| L36 | Refinancing capacity and gap | METHODOLOGY 6 | borrower | if maturity |
| L37 | Status, default period and default type | engine rules | borrower | required |
| L38 | Exposure at default | principal incl. PIK + L14 | facility | if default |
| L39 | Enterprise and distributable value | METHODOLOGY 7 | borrower | if default |
| L40 | Recovery | by recovery rank; equal ranks pro rata to claims | facility | if default |
| L41 | Loss and loss given default | L38 - L40; divided by L38 | facility | if default |
| L42 | Lender funding | share x (opening principal; later draws and new loans) | lender | required |
| L43 | Lender interest and fees RECEIVED | share x L13, never share x due | lender | required |
| L44 | Lender principal RECEIVED | share x (L17 + L19 + L20 + L22 + L23) | lender | required |
| L45 | Lender recovery RECEIVED | share x L40, in the default period | lender | if default |
| L46 | Lender net cash flow | - L42 + L43 + L44 + L45 | lender | required |
| L47 | Claim still owed at the horizon | share x closing principal; not cash | lender | if unresolved |
| L48 | Terminal valuation | only under a stated policy; shown apart from cash | lender | if policy |

**Conditional lines** ("if …") are required whenever the package contains the mechanism. Otherwise both sides must show that it does not apply.
L03 is the only disclosure line: it is reported and never drives a result.

**Basis notes**

- L10 uses taxes calculated on interest **due**, as the engine does, also in a default year.
- L11 and L12 use opening balances. Draws and repayments happen at period end.
- L29 counts the full undrawn commitment. L28 shows how much of it could really be drawn.

## 5.5 Behaviour by type of year

| | Performing | Stressed but solvent | Payment default | Maturity default |
|---|---|---|---|---|
| Example | RC-A1 | RC-A2 year 2, RC-A3 | RC-A4a, b, c; RC-A6 | RC-A5b |
| Free cash flow | any sign | often negative | usually negative | any sign |
| Paid = due? | yes | yes | **no** | yes for interest; **no** for maturing principal |
| Funding gap | 0 | 0 | above 0 | 0 (the refinancing gap is above 0) |
| Closing cash | at or above the minimum | from 0 to the minimum: a warning; or at the minimum after a draw | 0 | unchanged by the failed maturity |
| Order of payment | – | – | interest and fees first, then amortization, each by repayment priority; equal ranks pro rata | nothing is repaid or refinanced (all-or-nothing) |
| Sweep and voluntary repayment | by rule | none below the minimum | none | after normal sweeps |
| Recovery lines | not applicable | not applicable | required | required |
| Later years | continue | continue | **not applicable on both sides** | **not applicable on both sides** |

If the source model carries on after a default, for example with negative cash, the outcome is X8: the two models disagree about the event, and
later numbers cannot be compared.

## 5.6 Tolerances

Every comparison uses **unrounded** values. Six levels are kept apart:

| Level | Compares | Tolerance |
|---|---|---|
| T1 | Engine with its own checks and parity audits | Existing, unchanged (1e-12 relative and stricter) |
| T2 | Engine with the independent recalculation | 1e-9 relative, or USD 1e-9 million |
| T3 | Inputs in the package with inputs used by the engine | 1e-12 relative |
| T4 | Source model with the engine, by line | Table below |
| T5 | Totals over periods and lines | Section 5.6.2 |
| T6 | Dates, periods, statuses, default type | Exact. No tolerance |

**T4 tie-out (PROPOSED, profile `RECON-TOL-2`)**

| Output | Unit | Absolute | Relative to the source value | A line passes when |
|---|---|---|---|---|
| Flows and balances | USD m | 0.001 (USD 1,000) | 1e-6 | the difference is within the larger of the two |
| Leverage, coverage, LGD | x or fraction | 0.0001 | 1e-6 | the same, **and** the numerator and denominator each pass |
| Rates and percentages used as inputs | decimal | 1e-12 | 1e-12 | level T3 |
| Default period, type, status, maturity date | – | 0 | 0 | identical |

The first draft allowed USD 0.01 million or 0.01% per line, and allowed "explained" material differences. That was too loose: 0.01% of a USD
2,700 million loan is USD 270,000. An unrounded spreadsheet using the same method agrees far more closely than this.

### 5.6.1 Special cases

| Case | Rule |
|---|---|
| Source value is exactly zero | The engine value must be within USD 1e-6 million. A mechanism that exists in one model only is not a rounding matter |
| Negative values | Relative tolerance uses the absolute source value |
| Opposite signs | Pass only if both are within the absolute tolerance of zero and neither is a stated zero |
| Ratio with a denominator that is zero or negative | Both sides must show "not applicable" for the same reason. A number against "not applicable" fails |
| Missing value | Fails (X9). Never read as zero |
| Source stored rounded | The analyst declares the decimals. The importer checks that every value fits. Allowance: half of the last digit, at most USD 0.005 million or 0.005x. **Inputs may not use this** |
| Cash near zero or near the minimum; refinancing gap near zero | Section 5.6.3 |

### 5.6.2 Totals, without cancellation

Differences are added as **absolute** values, so that +1 and −1 do not cancel.

- For each line: the sum over all periods may be at most 3 times that line's largest single tolerance.
- For each period: the sum over cash lines L05 to L23 may be at most 3 times the tolerance of closing cash.
- Lender net cash (L46): the sum over all periods may be at most 3 times its tolerance.

These limits do not grow with the number of periods, so a small repeated error cannot hide.

### 5.6.3 Results that are too close to call

A default is a yes-or-no event, so a tiny difference can change it. Four quantities decide the event or status:

1. cash after draws, against zero;
2. closing cash, against the minimum;
3. the refinancing gap, against zero;
4. the draw needed, against draw capacity.

If one of these is within USD 0.01 million of its limit in S, E or H, the three must agree on that quantity to 1e-9. Otherwise the result is X8,
even when all three give the same status. The report shows the margin.

## 5.7 Differences and what happens to them

| Code | Meaning | Can it pass? | What clears it |
|---|---|---|---|
| X0 | Match | yes | – |
| X1 | Declared source rounding, within its limit | yes, shown | – |
| X2 | Different calculation method, for example average-balance interest | **no** | Change the source to the engine's method |
| X3 | Mapping, unit, sign or period error | no | Correct and import again |
| X4 | The source model breaks its own identities | no | Correct the source model |
| X5 | A mechanism the engine does not support | no | Remove it in a **separately named hypothetical case** (5.9), or wait for the feature |
| X6 | Engine and recalculation disagree | no, **stop** | Investigate as a defect |
| X7 | Unexplained | no | Find the cause |
| X8 | Event, status or date differs, or is too close to call | no | Find the cause |
| X9 | A required value is missing | no | Supply it |

**Verdicts**

| Verdict | Meaning | Simulation allowed |
|---|---|---|
| `RECONCILED` | Every required line, total and event passes in all three cases, with X0 or X1 only | after approval |
| `METHOD_DIFFERENCE` | The only differences are X2, and a registered bridge explains them within T4 | **no** |
| `NOT_RECONCILED` | Anything else | **no** |

**No exceptions for required lines.** Nobody can waive, exclude, override or comment away a required line. There is no "material but explained" pass, no
balancing entry, and no input changed to force agreement. Comments document; they never clear.

**Bridges are diagnostic.** A bridge recalculates H with the source's method and compares that with S. It shows *why* the models differ. It does
not make them the same. Proposed bridges: average-balance interest, actual/360 day count, book against cash tax, and working capital by
balance. The practical fix for the most common one is easy: most models have a switch to charge interest on opening balances.

**Order of investigation.** Work from L01 down. The first line that fails is usually the cause. Later ones are marked "possibly caused by L05".

## 5.8 Loans outstanding at the horizon

- The claim still owed (L47) is reconciled as a **balance**, not as cash.
- Under `unresolved`, IRR and NPV are not available for that path (RC-A10).
- Under `book_value_at_horizon`, the book mark (L48) is a valuation. It is shown in its own line, outside "cash received".
- S must state the same policy. If S assumes a sale or repayment at the horizon, that is a different method: X2.

## 5.9 Exact deals, hypothetical cases, and withheld results

**Two kinds of case, never mixed**

| | Actual terms | Hypothetical terms (not in P2-1) |
|---|---|---|
| Contains | Every known economic term of the deal | A named change, such as "no OID, PIK not elected" |
| Reconciles to | The analyst's model of the deal | The analyst's model **run with the same change** |
| Reconciliation rules | Sections 5.6 and 5.7 | The same. No looser tolerance |
| Title on every page | `ACTUAL TERMS` | `HYPOTHETICAL TERMS: <list>. Not the actual deal` |
| Claims about the actual deal | Allowed for what is modelled | **Withheld** for every affected output |

P2-1 accepts one kind only: a **synthetic deal whose terms are all supported**. The hypothetical route needs its own approval (decision P6).

**Which actual-deal results are withheld when a term is not modelled.** ■ withheld · □ may be shown with the limitation named beside it.

| Term not modelled | Liquidity, coverage | Leverage | Default frequency | EAD | LGD | Expected loss | IRR, NPV, multiple |
|---|---|---|---|---|---|---|---|
| OID or upfront fee to the lender | □ | □ | □ | □ | □ | □ | ■ |
| The same fee paid from borrower cash and missing from uses | ■ | ■ | ■ | ■ | ■ | ■ | ■ |
| Time-limited or elective PIK | ■ | ■ | ■ | ■ | ■ | ■ | ■ |
| Margin step-ups or step-downs | ■ | ■ | ■ | ■ | ■ | ■ | ■ |
| Delayed-draw loan that may be used | ■ | ■ | ■ | ■ | ■ | ■ | ■ |
| Prepayment premium | □ | □ | □ | □ | □ | □ | ■ |
| Sweep step-downs or thresholds | ■ | ■ | ■ | ■ | ■ | ■ | ■ |
| Contractual covenants with consequences | ■ | □ | ■ | ■ | ■ | ■ | ■ |
| Interest-deduction limit that applies | ■ | ■ | ■ | ■ | ■ | ■ | ■ |
| Letters of credit that use the revolver | ■ | □ | ■ | ■ | ■ | ■ | ■ |
| Structural or collateral leakage | □ | □ | □ | □ | ■ | ■ | ■ |
| Share kept in a replacement loan beyond the horizon | □ | □ | □ | □ | □ | ■ | ■ |

**No general direction is claimed.** Leaving a term out can move results either way. For example, a higher spread raises contractual income but can
also raise defaults, so the realized return need not rise (document 13, section 13.4). Where the engine can calculate a range, the size of the
effect should be calculated, not described.

**Who decides that a term matters?** Not the analyst, case by case. Each kind of term has a fixed class in the register: `BLOCKING` if it can change
cash, claims, timing, default or lender receipts; `DISCLOSURE` if it cannot, such as governing law or reporting deadlines. An unknown term is
`BLOCKING`. A blocking term clears only if its value is neutral, such as a fee of exactly zero.

## 5.10 When simulation is blocked

Always, unless a current reconciliation authorization exists (document 02). That requires `RECONCILED` in **all three** cases. In particular:

- any required line missing, or any code from X2 to X9;
- any total above its limit;
- any active `BLOCKING` term;
- any independent anchor missing or in disagreement;
- any change after approval.

## 5.11 Record and display

Each run, passed or failed, creates an immutable record: all bound digests, S, E and H for every line, differences, tolerances, codes, comments,
totals, near-limit margins, versions and time.

The page shows a verdict for each case, a grid of lines by period, and a panel for one cell: raw source value, unit, sheet and cell, source
formula text, engine value, recalculated value, difference and tolerance. Status is given in words as well as colour.

```
RECONCILIATION  synthetic-01 v4 · profile RECON-TOL-2                    BASE: NOT_RECONCILED
Line                         Y1          Y2          Y3
L10 CFADS                    match       match       match
L11 Interest due             X2 −0.405   X2 −0.405   X2 −0.405    ◄ first failure
L27 Closing cash             X2 +0.304   …                        possibly caused by L11
Bridge "average balance"     residual 0.000 → METHOD_DIFFERENCE. Simulation stays blocked.
What to do: switch the source model to opening-balance interest and import again.
```

## 5.12 Changes to the engine: none, and possible later ones

Nothing here changes the engine or adds a method. The specification found no defect in it: all hand cases agree. The following would each need
a separate, authorized change:

| Possible later change | Why | Tranche |
|---|---|---|
| Debt service coverage as a standard engine column | Today it is derived from existing columns | P2-1, as a report line outside the engine |
| Spread and PIK by period; OID and fees in the lender ledger | Common terms that are refused today | P2-2 |
| Interest-deduction limit | Can change taxes and cash | P2-11 |
| Interest on average balances | A different method, not a correction | Not proposed |
