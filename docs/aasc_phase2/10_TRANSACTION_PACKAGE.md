# 10. Transaction package specification

Status: **PROPOSED** format `AASC-DEAL-1`. Not implemented.

The package is one canonical JSON record that holds everything needed to rebuild a supported deal. It is written by the importer, never by hand.
Machine-readable parts: `spec/field_inventory.csv` (141 fields), `spec/example_deal_package.json`, `spec/message_codes.csv`.

## 10.1 What each value carries

```json
{"path": "forecast.revenue[t]", "instance": "BASE[1]", "sheet": "E_Forecast_BASE", "cell": "E4",
 "raw": 220000, "unit": "USD_THOUSANDS", "value": 220, "origin": "formula", "source_id": "SYN"}
```

- `raw` is what the workbook holds. `value` is what the engine receives. Both are always kept.
- `origin` is `typed`, `formula`, `pasted_value` or `declared`.
- **Evidence status** comes from the source: `DISCLOSED` (in a public or signed document), `COMMITTED` (promised, not confirmed at closing), `ESTIMATE`
  (a third party's), `ASSUMPTION` (the analyst's judgment) or `SYNTHETIC`. An assumption is never shown as a fact.

**Three kinds of absence**

| State | Meaning | Effect |
|---|---|---|
| `0` | The amount is known to be zero | Used |
| `NOT_APPLICABLE` | The item does not exist in this deal | Recorded; refused where the field needs a number |
| `NOT_AVAILABLE` | It exists or may exist, but is unknown | A required field is refused. An optional field withholds whatever depends on it |

## 10.2 Blocks

Status refers to P2-1. "Reaches the engine" means that the value becomes an existing canonical input.

| Block | Holds | Status | Reaches the engine? |
|---|---|---|---|
| Identification and provenance | Deal, file and extraction digests, mapping, sources, evidence status | Supported | No: identity only |
| Historical statements | Period 0 and earlier revenue and EBITDA with named adjustments | Conditional | Only as historical forecast points. Full statements are deferred |
| Operating forecasts | Three cases, 10 operating lines | Supported | Yes |
| Growth and profitability | Derived from levels, and shown | Supported | Yes |
| Cash compensation and other adjustments | Dollar cost by period, separate from EBITDA | Supported | Yes, as `other_operating_cash_costs` |
| Working capital, capex, tax | Section 3.4 of document 03 | Conditional | Yes |
| Sources and uses | Every line | Supported | Through opening cash and debt only |
| Opening balances | Revenue, cash, minimum cash, debt | Supported | Yes |
| Facilities | Terms of each term loan and revolver | Supported, except the refused terms | Yes, through the contract gate |
| Revolver availability | Full commitment or a limit by period | Conditional | Yes. Draw stops are deferred |
| Interest, PIK, repayment | One spread and one PIK rate for life; amortization by period; one sweep | Conditional | Yes |
| Refinancing and recovery | One set for all cases | Supported | Yes |
| Analyst model outputs | The lines of document 05 | Supported | **Never.** Used for comparison only |
| Calibration and dependence | Proposals | Supported, separate approval | Through the existing ledgers |
| Terms register | Every other known term, with a fixed class | Supported | No: it can only block |
| Approvals and versions | Event ledger, versions of every component | System | No |

## 10.3 EBITDA: one definition for the engine

The engine uses one EBITDA for leverage, coverage, refinancing capacity and recovery. The package therefore separates three things:

| Term | Meaning | Use |
|---|---|---|
| **Engine EBITDA** | Before cash compensation and other cash costs entered separately | Drives all calculations |
| **Cash compensation and other cash costs** | Paid in cash, below engine EBITDA | Reduces taxes, cash flow, liquidity |
| **Contract EBITDA** | The credit agreement's definition | Recorded and bridged. Drives nothing in P2-1 |

A consequence must be visible: costs entered below EBITDA reduce cash but **not** leverage, refinancing capacity or recovery value. The report shows
leverage on both bases. Counting the same cost in both places is an error, and the bridge would reveal it.

## 10.4 Canonical form and digest

- Keys sorted; compact separators; text in one Unicode form; numbers as finite JSON numbers; dates as `YYYY-MM-DD`. The existing `canonical_json` and
  `sha256` functions are reused.
- The digest covers all blocks except the event ledger.
- Reading is strict: unknown keys, repeated keys, wrong types, `NaN` and infinite values are refused.
- A package is immutable. A change means a new version that names its predecessor.

## 10.5 From package to engine

| Engine object | Built from | Existing function |
|---|---|---|
| Forecast ledger, version 1 | Operating lines of three cases | `ForecastLedger` and `new_point` |
| Contract version | Facilities, structure | `ContractVersion`, with its execution gate |
| Company, refinancing, recovery | Opening and market blocks | `baseline_from_assumptions` |
| Deterministic cases | The three above | `forecast_contract` |

After assembly, every value in the engine inputs is compared with the package (tolerance T3 of document 05).

## 10.6 Canonical inputs that P2-1 does not accept

These run in the engine today. P2-1 refuses them, with a named code, to keep its first scope small enough to verify by hand.

| Input | Code |
|---|---|
| Expiring tax losses and their vintages | `E-TAX-03` |
| Revolver draw stops | `E-DEFER-01` |
| Revolver renewal terms | `E-DEFER-02` |
| Cash contribution at maturity (`specified_cash`) | `E-DEFER-03` |
| Partial closing at maturity | `E-DEFER-04` |
| Lender share in a replacement loan | `E-HOR-02` |

They are the natural content of a small follow-up, because only the importer, the recalculation and the hand cases need extending.
