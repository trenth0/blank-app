# V065 dated debt engine: demonstration guide (tranche II)

Status: demonstration of the tranche II engine (paths T3, term loans T4a, revolvers/fees/sweeps/maturity/refinancing T4b, FYE-1 tax timing). **Synthetic data only.** The stable annual engine (`credit_engine`, `model.py`) is unchanged and remains the fallback. Nothing here is a calibrated credit rating or probability of default.

**What this guide does not claim.** There is no integrated dated PD, LGD, EAD or expected loss yet: those need tranche III (outcomes, recovery, claims) and are not part of this PR. The "defaults" below are a model-implied, no-grace *payment-default proxy* (TD19) counted over simulated paths under stated scenario assumptions. They are not legal events of default, not calibrated, and not ratings.

## 1. Reproduce it in two commands

```bash
python examples/dated_demo.py            # about 3 seconds, deterministic (200 paths, fixed seed)
python -m unittest tests.test_dated_demo tests.test_dated_fye1   # the checks behind it
```

Every number below is printed by that script (saved in `examples/dated_demo_output.txt`). The seed (`examples/simulation_example.json`), the borrower (`examples/v0_2_assumptions.json`), the volatility and persistence settings (top of `part1`) and the accepted conventions (`CONVENTIONS`) are all visible in the files. Re-running gives identical output; the fingerprints identify the exact inputs.

```text
1. SYNTHETIC BORROWER AND COMMON STOCHASTIC PATHS
   Borrower: Illustrative Software Co. (synthetic data); revenue 100.0, cash 15.0 (minimum 10.0); 3-year horizon 2027-01-01 to 2030-01-01
   200 annual paths (fingerprint 6cccabc9c08f); monthly paths bound to them (fingerprint 0ac8ee2ec14a); identical for every structure
   path 0 feed fingerprint 22ee69e9612b is the input of every structure

   structure                          defaults first-year  mean cash  mean peak
                                                 defaults   interest   RCF draw
   S1  TL 250 @ +5.75% and RCF 15       0/200           0      74.31       0.48
   S2  TL 250 @ +5.75%, no RCF          2/200           0      73.73       0.00
   S3  TL 250 @ +6.75% and RCF 15       0/200           0      81.96       1.03
   (defaults = model-implied no-grace payment-default proxy over the paths, NOT a calibrated PD)

2. INTRA-YEAR LIQUIDITY STRESS THE ANNUAL VIEW MISSES
   Term loan 100 at 10% (30E/360), quarterly interest of 2.5; opening cash 3.0;
   operating receipts 12.0 in 2027 but lumpy (1.0 Jan, 2.0 Jul, 9.0 Oct); a 1.0 cost in Apr.
   Annual view: 3.0 + 12.0 receipts - 1.0 cost - 10.0 interest = 4.0 at year end  -> looks solvent
   Dated engine: payment_default on 2027-06-30 (first missed: interest, unpaid 2.00, cash after payments 0.00)

3. TAX SETTLEMENT (FYE-1) ON ONE PERFORMING PATH OF S1
   fiscal year 2027: tax determined from financing cost accrued through 2027-12-31, due and paid 2028-01-01: 3.680
   fiscal year 2028: tax determined from financing cost accrued through 2028-12-31, due and paid 2029-01-01: 2.480
   fiscal year 2029: finalized liability 4.688 due 2030-01-01 (on the horizon end: disclosed, not paid, not a default)
```

## 2. What the demonstration shows

**Borrower and structures.** "Illustrative Software Co." (synthetic): revenue 100, opening cash 15, minimum cash 10. Three alternative financings of the same 250 term loan are run over a three-year horizon, quarterly interest on quarter ends, rate reset quarterly in advance, reference rate from the path:

| Structure | Terms |
|---|---|
| S1 | term loan +5.75% (floor 0.75%) and a 15 revolver (+4.5%, 0.5% commitment fee) |
| S2 | same term loan, no revolver |
| S3 | term loan +6.75% and the same revolver |

**Common stochastic paths.** The 200 annual paths are generated once (V04-PATHS). The monthly paths (T3) are built once on top of them and saved with a fingerprint; every structure reads the *same* path through the same feed (the "path 0 feed fingerprint" line is identical for all three). Differences between rows therefore come from the financing terms, not from sampling noise (common random numbers). Reading the table: S2 has no liquidity backstop and shows two payment-default paths where S1 shows none; S3 pays about 7.6 more cash interest per path than S1 for its higher spread and draws the revolver more. These are comparisons within one set of scenario assumptions, not predictions.

**Intra-year stress the annual view misses (section 2 of the output).** A 100 term loan, 10% interest paid quarterly (2.5), opening cash 3.0. Receipts total 12.0 in 2027 but arrive as 1.0 in January, 2.0 in July and 9.0 in October, with a 1.0 cost in April. The annual test says 3.0 + 12.0 - 1.0 - 10.0 = 4.0 at year end, so the borrower looks solvent. By 30 June cash is 3.0 + 1.0 - 1.0 - 2.5 (March) = 0.5, short of the 2.5 June coupon by 2.0, so the dated engine records a payment default on 2027-06-30. Same annual totals, different answer, because the ledger recognizes cash on the days it arrives and pays obligations on their dates. (The annual engine and the dated engine configured as `legacy_annual` agree to 1e-9 on the shipped scenarios, so this is a timing effect, not a different economic model.)

**Tax timing (section 3).** Each completed fiscal year's tax uses the financing cost actually accrued through the year's last day and is paid on the next calendar day (FYE-1). A tax that falls due on the horizon end (2030-01-01 above) is disclosed as a finalized liability, not paid inside the simulation and not a default; an incomplete year is a noncash provision.

## 3. Economic interpretation of each method

- **Intra-year paths (T3).** The annual path set stays the source of truth. Monthly revenue, EBITDA and the reference rate are spread inside each fiscal year so that they add back to the annual figures exactly (revenue and EBITDA sums, rate as a day-weighted average). Monthly variation comes from an AR(1) factor with the analyst's own intra-year volatility inputs (never annual volatility divided by the square root of 12); with zero intra-year volatility the result is the deterministic seasonal allocation. Interpretation: it asks "given this annual outcome, can the borrower fund the intra-year calendar?" It does not create new annual risk.
- **Dated term-loan ledger (T4a).** Interest accrues daily on the actual balance with the contract's day count; resets use only rates already observed; amortization, PIK and fees follow the contract dates. Cash is recognized by owned days. A default is the first date an obligation cannot be paid from cash (plus any permitted draw).
- **Revolver, fees, sweeps, maturity, refinancing (T4b).** A revolver is drawn to meet cash obligations and, under the accepted minimum-cash policy, to restore minimum cash; commitment fees accrue on the undrawn amount; sweeps pay only on contract dates and never cause a default; at maturity, refinancing capacity is sized on the **last released** LTM EBITDA (what lenders could have known that day), not on the future.
- **Same-day ordering.** Phases P0-P9 fix the order (obligations determined, then draws, then payments). With diagnostics on, the engine reports when a different feasible order would change the outcome (e.g. draw-before-payment versus payment-before-draw).
- **Taxes (FYE-1).** Taxes use the unchanged T2 rules with real accrued deductions, so each structure has its own tax bill, and a revolver draw made to pay tax accrues from that day into the next year (no circularity).

## 4. Supported and unsupported contractual mechanics

Supported (fail-closed otherwise): term loans and revolvers; fixed and floating (reference rate plus spread, floor); ACT/360, ACT/365F, 30E/360_ISDA and 30/360_BOND_BASIS; in-advance and in-arrears resets with look-back (never using an unobserved rate); stub first and final periods for interest; regular-period amortization; scheduled PIK; commitment fees; contract-date excess-cash-flow sweeps (lag of at least one day); maturity with refinancing or replacement facilities that inherit the replaced facility's dated terms; lender entry and exit dates and a dated lender cash-flow ledger.

Not supported (refused or not modeled, never approximated):

- business-day adjustment or holiday calendars (needs a calendar; dates are unadjusted);
- amortization on irregular (stub) periods, and a contract event order other than P0-P9;
- same-day sweeps (lag 0), reset observations after the date they are needed, and any refinancing without a released LTM figure;
- T2 `reconciled_values` revenue forecasts and `margin_profile` inputs as the basis of an intra-year path set (the annual allocation they define cannot be re-projected);
- covenants (carried and acknowledged, not executed), grace periods, cure rights, acceleration, default interest, cross-default;
- integrated outcomes: dated PD, LGD, EAD, expected loss and recovery (tranche III).

## 5. Assumptions and limitations

- All inputs are synthetic or illustrative; volatilities, correlations and persistence are placeholders, not calibrated.
- Every execution convention (phase order, instalment sizing, 30/360 segment allocation, minimum-cash policy, replacement timing, tax settlement date) is an explicit, recorded and fingerprinted analyst acceptance. A different acceptance changes the fingerprint.
- Default = unpaid tax, interest, fee or scheduled principal on its date (no grace): a conservative timing proxy, not a legal event.
- Operating cash is recognized by owned days at the month's daily rate; a negative live balance is flagged as an operating cash deficit and is never funded implicitly.
- 200 paths give only a coarse view of rare events (two defaults is a count, not a stable frequency). Increase `--paths` and compare confidence before using frequencies.
- Tax settlement is one day after the fiscal year (an owner-approved convention that differs by one day from the T2 reference date).

## 6. How an analyst compares alternative financing structures

1. Fix the borrower, scenario settings and seed; generate the annual path set once and the monthly path set once, and note both fingerprints.
2. Describe each structure as a base contract plus V065-CONTRACT-3 timing terms and the accepted conventions; prepare each as a `DatedContract` (this is where unsupported terms are refused).
3. Run every structure on the **same** path indices through `path_feed`; confirm the feed fingerprint is identical across structures.
4. Compare outcome counts, first-default dates, cash interest and fees, peak revolver use, minimum cash and tax paid path by path (not only averages); inspect individual paths where structures disagree.
5. Re-run with `ordering_diagnostics=True` on interesting paths to see whether the result depends on same-day ordering.
6. Treat differences as conditional on the stated assumptions; do not quote them as probabilities or ratings.

## 7. Defending the results

- Timing equivalence: with the `legacy_annual` validation map the dated engine reproduces the annual engine to 1e-9 for term-only and full shipped structures on base, downside and severe scenarios (tests/test_dated_full_structures.py).
- Hand-checked reference cases: T1, T2, T3, T5, T6, T7, T10, T13, T14, T14a; FYE-1 hand values and boundaries (tests/test_dated_fye1.py).
- Reconciliation inside every run: cash roll-forward, principal roll-forward and tax deductions must reconcile or the run is refused.
- Immutability and fingerprints: path sets, contracts, feeds and results cannot be edited after creation; the same fingerprints mean the same inputs.
- The 436 legacy tests are unchanged and pass.
