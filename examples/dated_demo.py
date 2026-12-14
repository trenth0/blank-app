"""V065 tranche II demonstration: dated debt engine on synthetic data.

    python examples/dated_demo.py [--paths 200]

Prints, from the actual engine (nothing is typed in by hand):
  1. one synthetic borrower and three alternative financing structures evaluated on the SAME
     saved stochastic paths (common random numbers);
  2. an intra-year liquidity stress that an annual view misses;
  3. the tax-settlement convention (FYE-1) on one path.

Synthetic data only. Simulated default counts are model-implied frequencies under the stated
scenario assumptions: they are not calibrated probabilities of default, ratings, LGD, EAD or
expected loss (those need tranche III and calibration).
"""
import argparse
import datetime as dt
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from credit_engine import load_assumptions                              # noqa: E402
from credit_engine.contracts import financing_to_contract              # noqa: E402
from credit_engine.inputs import PathYear, RefinancingMarket           # noqa: E402
from credit_engine.paths import generate                               # noqa: E402
from credit_engine.taxes import TaxLossSettings                        # noqa: E402
from credit_engine.timing import subannual_paths as sp                 # noqa: E402
from credit_engine.timing.contract_time import ContractTiming          # noqa: E402
from credit_engine.timing.feed import custom_feed, path_feed           # noqa: E402
from credit_engine.timing.ledger import DatedContract, run_dated       # noqa: E402
from credit_engine.timing.operating import allocate_operating          # noqa: E402
from credit_engine.timing.time_grid import TimeGrid                    # noqa: E402

CONVENTIONS = {
    'phase_order': 'V065-P0-P9',
    'segment_allocation_30_360': 'cumulative_from_period_start',
    'revolver_cash_management': 'restore_minimum_and_repay_at_ledger_period_ends',
    'tax_settlement_timing': 'first_day_after_fiscal_year_end',
}
# Every convention is an explicit, recorded analyst acceptance (it is fingerprinted).
ACCEPTED = {k: dict(value=v, accepted_by='demo analyst',
                    reason='synthetic demonstration; see docs/V065_DATED_ENGINE_GUIDE.md')
            for k, v in CONVENTIONS.items()}


# ------------------------------------------------------------------ small builders
def grid(closing, horizon_end, operating=None):
    block = dict(time_grid_schema_version='V065-TIME-GRID-1', closing_date=closing,
                 horizon_end_date=horizon_end, fiscal_year_end_month=12, ledger_period_months=1,
                 accrual_convention='start_inclusive_end_exclusive',
                 tax_payment_timing='fiscal_year_end')
    if operating:
        block['operating'] = operating
    return TimeGrid(block)


def term_loan(principal, spread, floor=0.0075):
    return dict(id='TL', type='term_loan', label='Term loan', opening_principal=principal,
                cash_spread=spread, rate_floor=floor, amortization_pct=0.0, maturity_year=7,
                repayment_priority=2, recovery_priority=2, lender_share=0.5,
                replacement=dict(lender_share=0.0))


def revolver(commitment):
    return dict(id='RCF', type='revolver', label='Revolver', opening_principal=0.0,
                commitment=commitment, cash_spread=0.045, rate_floor=0.0075, commitment_fee=0.005,
                maturity_year=7, repayment_priority=1, recovery_priority=1, lender_share=0.0,
                replacement=dict(lender_share=0.0, renew=False))


def financing(facilities):
    return dict(cash_sweep=dict(method='none', pct=0.0), repay_revolver_from_excess_cash=True,
                maturity_funding=dict(method='refinancing_first'),
                maturity_shortfall_treatment='all_or_nothing', facilities=facilities)


def schedule(freq, anchor):
    return dict(frequency_months=freq, anchor=anchor, roll='eom', first_stub='short',
                final_stub='none')


def contract(fin, years, g, day_count='ACT/360'):
    """Dated contract: quarterly interest on quarter ends, quarterly rate resets in advance."""
    v = financing_to_contract(fin, 'demo', years)
    facilities = {}
    for f in fin['facilities']:
        mat = f'{2027 + f["maturity_year"]}-12-31'
        facilities[f['id']] = dict(
            funding_date=g.closing.isoformat(), maturity_date=mat, day_count=day_count,
            interest_payment=schedule(3, mat),
            rate_reset=dict(frequency_months=3, convention='in_advance', lookback_days=0))
        if f['type'] == 'revolver':
            facilities[f['id']]['fee_payment'] = schedule(3, mat)
    doc = dict(timing_schema_version='V065-CONTRACT-3', contract_id=v.contract_id,
               base_version_fingerprint=v.version_fingerprint,
               calendar=dict(business_day_adjustment='unadjusted', holiday_calendar=None),
               facilities=facilities, reporting=dict(measurement_frequency_months=3, lag_days=45))
    return DatedContract(v, ContractTiming(doc, v), g, ACCEPTED)


def short(fp):
    return fp[:12]


# ------------------------------------------------------------------ part 1: common paths
STRUCTURES = [
    ('S1  TL 250 @ +5.75% and RCF 15', [term_loan(250.0, 0.0575), revolver(15.0)]),
    ('S2  TL 250 @ +5.75%, no RCF', [term_loan(250.0, 0.0575)]),
    ('S3  TL 250 @ +6.75% and RCF 15', [term_loan(250.0, 0.0675), revolver(15.0)]),
]


def part1(n_paths):
    a = load_assumptions(REPO / 'examples' / 'v0_2_assumptions.json')
    cfg = json.loads((REPO / 'examples' / 'simulation_example.json').read_text())
    cfg['path_count'] = n_paths
    parent = generate(a, cfg)                                  # annual paths (V04-PATHS)
    g = grid('2027-01-01', '2030-01-01')
    sub = sp.generate_subannual(parent, g, dict(              # monthly paths on top (T3)
        schema_version='V065-PATHS-1',
        volatility=dict(revenue=0.05, ebitda_margin=0.03, reference_rate=0.003),
        persistence=0.5, correlation='annual_default'))
    sub.verify(parent, g)
    print('1. SYNTHETIC BORROWER AND COMMON STOCHASTIC PATHS')
    print(f'   Borrower: {a["borrower"]}; revenue {a["company"]["opening_revenue"]}, '
          f'cash {a["company"]["opening_cash"]} (minimum {a["company"]["minimum_cash"]}); 3-year horizon '
          f'2027-01-01 to 2030-01-01')
    print(f'   {n_paths} annual paths (fingerprint {short(parent.fingerprint())}); monthly paths '
          f'bound to them (fingerprint {short(sub.fingerprint)}); identical for every structure')
    rows = []
    for name, facs in STRUCTURES:
        dc = contract(financing(facs), 3, g)
        results = []
        for i in range(n_paths):
            fd = path_feed(sub, parent, g, i)
            results.append(run_dated(dc, fd, g, parent.company.tax_loss, parent.market))
        rows.append((name, dc, results))
    feeds = {short(path_feed(sub, parent, g, 0).fingerprint)}
    print(f'   path 0 feed fingerprint {feeds.pop()} is the input of every structure')
    print()
    print(f'   {"structure":34s} {"defaults":>8s} {"first-year":>10s} {"mean cash":>10s} '
          f'{"mean peak":>10s}')
    print(f'   {"":34s} {"":>8s} {"defaults":>10s} {"interest":>10s} {"RCF draw":>10s}')
    for name, dc, results in rows:
        bad = [r for r in results if r.status != 'performing']
        early = [r for r in bad if r.default['date'] < dt.date(2028, 1, 1)]
        interest = sum(r.total('interest_paid') + r.total('commitment_fee_paid')
                       for r in results) / n_paths
        peak = 0.0
        for r in results:
            draws = r.events_of('revolver_draw')
            peak += max((e['amount'] for e in draws), default=0.0)
        print(f'   {name:34s} {len(bad):>3d}/{n_paths:<4d} {len(early):>10d} '
              f'{interest:>10.2f} {peak / n_paths:>10.2f}')
    print('   (defaults = model-implied no-grace payment-default proxy over the paths, NOT a '
          'calibrated PD)')
    return parent, g, rows


# ------------------------------------------------------------------ part 2: intra-year stress
def stress_case():
    rev = {'2026': [0.0] * 12, '2027': [1, 0, 0, 0, 0, 0, 2, 0, 0, 9, 0, 0]}   # lumpy receipts
    oth = {'2026': [0.0] * 12, '2027': [0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0]}   # Q2 one-off cost
    op = dict(monthly_forecasts=dict(
        revenue=dict(mode='reconciled_values', values_by_fiscal_year=rev),
        other_operating_cash_costs=dict(mode='reconciled_values', values_by_fiscal_year=oth)))
    g = grid('2026-12-31', '2028-01-01', operating=op)

    def py(y, revenue=0.0, other=0.0):
        return PathYear(year=y, revenue=revenue, ebitda=revenue, other_operating_cash_costs=other,
                        tax_d_and_a=0.0, maintenance_capex=0.0, growth_capex_planned=0.0,
                        growth_capex=0.0, working_capital_investment=0.0, cash_tax_rate=0.0,
                        reference_rate=0.0)
    alloc = allocate_operating([py(1), py(2, 12.0, 1.0)], g, 3.0, 0.0)
    from credit_engine.timing.calendar import fiscal_year_period, next_month_start
    months = []
    for fy in g.owned_fiscal_years():
        p = fiscal_year_period(fy, 12)
        d = p.start
        while d < p.end:
            months.append((d, 0.0))
            d = next_month_start(d)
    fd = custom_feed(alloc, months, g, 'stress')
    fin = financing([term_loan(100.0, 0.10, floor=0.0)])
    fin['facilities'][0]['maturity_year'] = 3
    dc = contract(fin, 2, g, day_count='30E/360_ISDA')
    return run_dated(dc, fd, g, TaxLossSettings(), RefinancingMarket(4.0, 2.0, 0.05, 5, False))


def part2():
    r = stress_case()
    print()
    print('2. INTRA-YEAR LIQUIDITY STRESS THE ANNUAL VIEW MISSES')
    print('   Term loan 100 at 10% (30E/360), quarterly interest of 2.5; opening cash 3.0;')
    print('   operating receipts 12.0 in 2027 but lumpy (1.0 Jan, 2.0 Jul, 9.0 Oct); a 1.0 cost in Apr.')
    annual_cash = 3.0 + 12.0 - 1.0 - 4 * 2.5
    print(f'   Annual view: 3.0 + 12.0 receipts - 1.0 cost - 10.0 interest = {annual_cash:.1f} '
          f'at year end  -> looks solvent')
    d = r.default
    print(f'   Dated engine: {r.status} on {d["date"]} (first missed: '
          f'{d["first_missed_obligation"]["kind"]}, unpaid {d["first_missed_obligation"]["amount"]:.2f}, '
          f'cash after payments {d["cash_after"]:.2f})')
    return r


# ------------------------------------------------------------------ part 3: tax convention
def part3(parent, g, rows):
    name, dc, results = rows[0]
    r = next(x for x in results if x.status == 'performing')
    print()
    print('3. TAX SETTLEMENT (FYE-1) ON ONE PERFORMING PATH OF ' + name.split('  ')[0])
    for s in r.tax_settlements:
        print(f'   fiscal year {s["fiscal_year"]}: tax determined from financing cost accrued '
              f'through {dt.date(s["fiscal_year"], 12, 31)}, due and paid {s["due_date"]}: '
              f'{s["amount_paid"]:.3f}')
    for x in r.finalized_tax_liabilities:
        print(f'   fiscal year {x["fiscal_year"]}: finalized liability {x["amount"]:.3f} due '
              f'{x["due_date"]} (on the horizon end: disclosed, not paid, not a default)')
    if r.horizon_tax_provision is not None:
        print(f'   noncash horizon provision: {r.horizon_tax_provision.horizon_tax_provision:.3f}')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--paths', type=int, default=200)
    args = ap.parse_args(argv)
    parent, g, rows = part1(args.paths)
    part2()
    part3(parent, g, rows)


if __name__ == '__main__':
    main()
