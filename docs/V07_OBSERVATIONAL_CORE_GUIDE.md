# V0.7 observational covenant core — analyst guide

Synthetic data only. Nothing in the engine or in this guide is a calibrated probability, a real transaction or investment advice.

## Run the demonstration

```bash
python examples/observational_covenant_demo.py            # 200 synthetic downside paths (~5 s)
python examples/observational_covenant_demo.py --paths 400 --out my_run.txt
```

The committed output of the default run is `examples/observational_covenant_demo_output.txt`. The demonstration evaluates one synthetic borrower (first-lien term loan, revolver and second-lien term loan from the shipped illustrative assumptions) on correlated stochastic paths. It then monitors two covenant packages, A with more headroom and B with tighter protection, on the **same** verified paths. It prints eight per-path situations and confirms that the financial outcome sets of "no covenants", A and B are bit-identical.

## What the engine executes today (CV0–CV4)

| Executed (observational) | How |
|---|---|
| Maintenance covenants: gross and net leverage, interest coverage, debt-service coverage, minimum EBITDA, defined ratios and levels (signed, capped sums) | `credit_engine/covenants/terms.py` (closed registry; analyst-confirmed definition profile per covenant) |
| Exact measurement | one derived snapshot per reporting date: stocks at end of day `M` (or end of `M − 1` for a start-of-day basis), TD36 LTM EBITDA, exact flow windows `(M − n months, M]` |
| Tests | on the contractual test date, reading only the snapshot of their own measurement date once released (`M + lag`) |
| Breach episodes, notice, grace and cure clocks, contractual event of default | dated records; never overwritten by later tests |
| Conditional rights and cure rights | eligibility and exercisability recorded; **never exercised** |

**What stays observational:** everything. No covenant result changes a cash flow, balance, payment or maturity default, recovery, EAD, LGD or expected loss. A contractual event of default never accelerates debt, charges default interest, blocks draws, injects equity or amends the contract.

## How results are bound to financial paths

`observe_contract(contract, batch, recovery_settings, package, notice_inputs, workers)` returns the usual dated outcome set (identical to `evaluate_contract`) and one `CovenantRecord` per path. Each record binds:

- the path id, the path set (annual and sub-annual), the feed, the time grid and the reporting lag;
- the dated result, the financial outcome and the contract;
- the covenant package (definitions, thresholds, conventions), the notice inputs, the measurement set, the execution mode and the monitor version.

`verify_observation(record, result=..., outcome=..., contract=..., time_grid=..., package=..., path_id=...)` re-derives the record from the engine result and requires an exact match. `replay(measurement_document, package, outcome, inputs, trusted_measurements=<fingerprint>)` is a **verified** replay. The trusted measurement-set fingerprint must come from a verified derivation or a trusted manifest, never from the supplied document. A forged document is refused even if it is internally rehashed. The verified outcome fixes the path id, result, feed and grid. There is no unverified replay that returns a record. All `observe_*` functions refuse a path id, result, contract or grid that is not the one the financial outcome is bound to, including on refused paths.

## Inspect one path

```python
from credit_engine.covenants.observe import observe_path
from credit_engine.covenants.monitor import status_on
obs = observe_path(contract, feed, grid, tax, market, recovery_settings, package, path_id, notices)
rec = obs['covenants'].covenants          # list, one per covenant, in covenant-id order
rec[0]['tests']                           # M, R, T, numerator, denominator, metric, threshold,
                                          # headroom, lifecycle, bound snapshot hash
rec[0]['episodes']                        # notice states, clocks, determination, rights, cure right
status_on(rec[0], '2028-03-01')           # lifecycle and compliance status on any date
```

## How to read a contractual breach

1. A **failed test** (`FAIL`) opens a breach episode on the test date.
2. **Notice** is a dated input: `PENDING` until delivered or until the deadline passes. When no input is supplied it becomes `UNKNOWN` (never assumed). The analyst may accept a labelled assumption that notice was delivered within the permitted window.
3. **Cure rights:** eligibility is recorded on the breach date. The exercise window opens on the day the cure clock starts running (breach date, notice delivery, the day after grace expires, or the day after the notice deadline under a stated rule) and closes on the period's last day. With no cure period there is no window. An undetermined anchor gives an undetermined window, never an open one.
4. **Grace and cure clocks** run in calendar days ("within k days after A" ends on `A + k`). If a clock depends on an unknown notice, it is `UNDETERMINED`.
5. The **contractual determination** comes the day after the last period ends. Only if the contract makes an unresolved breach an event of default is it recorded as `CONTRACTUAL_EVENT_OF_DEFAULT`. Otherwise it is `UNRESOLVED_BREACH`. If even the earliest possible determination falls after the path ends, the event of default is known not to occur while the path is alive (censored), not unknown.
6. A later passing test closes an episode only if the contract says subsequent compliance cures, and only before the determination.

**Why a breach is not a loss.** A breach or event of default gives the lender conditional rights: to stop draws, accelerate or charge default interest. Whether a lender would exercise them, and on what terms (waiver, amendment, reset or enforcement), is a negotiated decision that this milestone does not model (V0.8). The lender loses principal only if the borrower misses a payment or cannot repay at maturity and recovery falls short. Demo case 5 shows an event of default on a path where every payment is made and there is no principal loss.

**Why rights stay unexercised.** Rights are recorded as `eligible` from their contractual trigger. They are `exercisable` only when the contract states no further precondition; lender instructions are not modelled. `exercised` is always `false`. Recording a right does not assume it would be used.

## Contract provisions not supported yet (refused or information-only)

| Provision | Status | Why |
|---|---|---|
| Springing covenants, minimum liquidity, revolver availability items | refused (CV5) | needs commitment, effective-limit and availability measurement (see the next-tranche proposal) |
| Fixed-charge coverage, any capex item | refused | capex exists in the operating allocation but not in the core measurement sidecar; the capex definition needs an owner decision (see the validation report) |
| Accrued or accrued-unpaid interest | refused | not exactly reconstructible from dated events |
| EBITDA windows other than 12 months | refused | 3- and 6-month windows are available in TD36 but not wired in; 9 months is not |
| Dated analyst add-backs and adjustments | refused | no input channel yet |
| Incurrence covenants, early-warning overlays | information-only / deferred | CD19, CD21 |
| Cure exercise, pricing step-ups, draw blocks, default interest, acceleration, waivers, amendments | not modelled | CV6, CV9, CV10, V0.8 |
| Business-day periods, intermediate measurement points | refused | TD23, CD4 |

## Why covenant frequencies will be model-implied

Once aggregate reporting exists (CV7, not yet authorized), any covenant "frequency" will count paths in a synthetic simulation whose volatilities, correlations and forecasts are analyst assumptions. It describes those assumptions, not real-world likelihoods. It is not a calibrated probability, a rating or a forecast of lender behaviour. Paths whose outcome cannot be determined will be reported as unknown, which gives a range rather than a single number.
