# Contract execution architecture (design for V0.7–V0.8; nothing here is implemented)

> **Note (V0.7 proposal):** the annual-period event sequence and "quarterly tests refused" statements below predate the accepted V0.6.5 dated engine. `docs/V07_COVENANT_ARCHITECTURE_PROPOSAL.md` section 2 reconciles them (proposal only; nothing changes until approved).

This is the proposed design for executing contractual rules, conditional rights and negotiated interventions. It is a **proposal for owner review**. Each part needs its own approved milestone, and V0.4.2 implements none of it beyond representing the terms (CONTRACT_SCHEMA.md).

## 1. Seven categories that must stay distinct

| # | Category | Examples | Automatic? |
|---|---|---|---|
| 1 | **Mandatory contract mechanics** | cash interest, scheduled PIK, amortisation, commitment fees, ECF sweep, maturity | Yes. They always apply as written (implemented in V0.3) |
| 2 | **Conditional contractual rights** | PIK toggle election, equity cure, revolver draw stop, springing covenant activation | **No.** A right exists; whether it is exercised needs an explicit policy |
| 3 | **Internal lender warning signals** | `early_warning` thresholds, liquidity watch | Signal only. Never a breach, never a cash flow |
| 4 | **Contractual breaches** | maintenance covenant failed on a test date, after grace and cure | Recorded as a breach. **Not** a payment default |
| 5 | **Potential negotiated interventions** | waiver, waiver with fee, reset, repricing, extension | **No.** An available remedy is not exercised automatically, and a negotiated amendment is not assumed to succeed |
| 6 | **Payment and maturity defaults** | unpaid interest or principal, unfunded maturity (V0.3 §4) | Yes, by definition, from cash |
| 7 | **Recovery and lender losses** | waterfall by recovery priority, lender share (V0.3 §7) | Yes, after a default ends the path |

Three rules follow directly. A covenant breach (4) does not become a payment default (6). A breach may give the lender the **right** to accelerate, which is category 2 or 5, and the right is exercised only by an explicit policy. An available remedy (5) is not exercised automatically. A negotiated amendment (5) does not automatically succeed: its success is an explicit, recorded assumption, or later a modelled outcome drawn from the reserved intervention stream (seed key 1).

## 2. Proposed event sequence within a period

Each step reads only state that is already final: the opening state or earlier steps of the same period. No step reads a later step's output or a later period. That rules out circularity and look-ahead.

1. **Open period.** Opening balances, opening cash and the active contract version, including any amendment whose `effective_year` ≤ t. Amendments take effect only at a period boundary.
2. **Activation checks** on opening state, e.g. springing covenant via opening revolver utilisation, and conditional PIK conditions on prior period-end metrics.
3. **Elections for rights** (category 2), by an explicit, recorded policy: analyst schedule, deterministic rule or intervention stream. Elections are fixed **before** the period's cash flows are computed.
4. **Mandatory mechanics** (category 1): charges on opening balances, operating cash flow, taxes, mandatory service, draws subject to availability (F2), payment-default test, PIK capitalisation, sweep, maturities (V0.3 order, unchanged).
5. **Test-date measurement.** Covenant metrics from the period-end state computed in step 4. Test dates follow `test_frequency`. The annual engine executes only annual tests, and everything else is rejected until sub-annual time steps exist.
6. **Breach determination** (category 4), after grace and cure. An equity cure is an election (step 3 of the **cure** period). It is funded as new equity cash, recorded once, and cannot be double counted as operating cash.
7. **Warning signals** (category 3), recorded and never fed back into cash flows.
8. **Consequences.** Contractual consequences of a breach that take effect **from the next period**: pricing step-up, borrowing block, sweep increase, default interest. Applying them next period prevents the circularity "breach → higher interest → breach".
9. **Interventions** (category 5), by explicit policy. Results are recorded as a new amendment version with `context="amendment"` and `effective_year = t + 1`, through the same change-request machinery. Each amendment has its own fingerprint and provenance (`requested_by` = policy id).
10. **Defaults and recovery** (categories 6–7) as in V0.3. Acceleration after a breach is a lender right (step 3/9) and is never automatic.

### Guards against duplicated cash flows

- Each cash flow has exactly one source step. Reconciliation (METHODOLOGY §3) is extended with: equity cure cash = recorded cure amounts; fee and amendment cash = the change-log entries for the period; PIK accrued = capitalised + paid in cash.
- Consequences change **terms** for later periods. They never re-run the current period.
- A version is immutable, so an amendment produces a new version rather than editing the active one, and every result row carries the active version fingerprint.

## 3. Time resolution

The engine is annual (`ENGINE_TIME_RESOLUTION = 'annual'`). Quarterly tests and cure periods under a year are **rejected explicitly** and never approximated by annual results. The proposed path is a sub-annual engine milestone (suggested V0.6.5, before V0.7): quarterly steps with annual results as aggregates, and a bit-identical annual mode retained so existing results don't change.

## 4. Owner decisions this design will need

F2 (revolver availability in distress) before draw stops or borrowing bases; the K1–K7 PIK decisions (PIK_POLICIES_SPEC.md); the policy source for elections and interventions (analyst schedule vs rule vs stochastic stream); whether acceleration is modelled at all before V0.8; default-interest base and timing; and how amendment fees enter sources and uses.
