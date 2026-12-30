"""Hand-calculable SYNTHETIC reference cases for the AASC Phase II proposal (audit evidence only).

RC-1 and RC-2 are hand arithmetic compared with the existing canonical engine. RC-3 and RC-4 are
hand arithmetic for PROPOSED features (the engine refuses them today), checked only with the
existing IRR function. Nothing here is a transaction, a forecast or an underwriting result.

    python docs/aasc_phase2/evidence/reference_cases.py
"""
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import credit_engine as ce                                                      # noqa: E402
from credit_engine.aasc.contractual.lender import irr, npv                       # noqa: E402

DEAL = dict(
    schema_version='0.3', borrower='Synthetic reference borrower', forecast_years=2,
    company=dict(opening_revenue=500.0, opening_cash=40.0, minimum_cash=20.0),
    financing=dict(cash_sweep=dict(method='none'), facilities=[dict(
        id='tl', label='Term loan', type='term_loan', opening_principal=900.0, cash_spread=0.05,
        rate_floor=0.005, amortization_pct=0.01, maturity_year=7, repayment_priority=1,
        recovery_priority=1, lender_share=0.1)]),
    scenarios=dict(base=dict(
        operating=dict(revenue_growth=0.10, ebitda_margin=0.30, maintenance_capex_pct=0.02,
                       growth_capex_pct=0.01, growth_capex_reduction_pct=0.0,
                       working_capital_pct_incremental_revenue=0.10,
                       other_operating_cash_costs=0.0, cash_tax_rate=0.25, tax_da_pct=0.04),
        market=dict(reference_rate=0.04, refinancing=dict(
            max_leverage=5.0, min_interest_coverage=2.0, spread=0.05, term_years=5,
            available=True)),
        recovery=dict(method='default_year_ebitda', multiple=8.0, restructuring_cost_pct=0.05,
                      priority_claims=0.0))))


def show(k, v):
    print(f'  {k:32s} {v:12.6f}')


print('RC-1 hand arithmetic versus the canonical annual engine')
hand, cash, debt, rev = [], 40.0, 900.0, 500.0
for t in (1, 2):
    prev, rev = rev, rev * 1.10
    ebitda, da, capex, wc = 0.30 * rev, 0.04 * rev, 0.03 * rev, 0.10 * (rev - prev)
    interest = 0.09 * debt
    tax = 0.25 * max(0.0, ebitda - da - interest)
    cfads = ebitda - tax - capex - wc
    fcf = cfads - interest
    cash, debt = cash + fcf - 9.0, debt - 9.0
    hand.append(dict(revenue=rev, ebitda=ebitda, capex=capex, working_capital=wc,
                     cash_interest=interest, cash_taxes=tax, cfads=cfads, free_cash_flow=fcf,
                     cash=cash, debt=debt))
r = ce.forecast(ce.prepare_assumptions(DEAL), 'base')
rows = (r[0] if isinstance(r, tuple) else r).rows
worst = 0.0
for h, e in zip(hand, rows):
    print(f' year {e["year"]}')
    for k, v in h.items():
        show(k, v)
        worst = max(worst, abs(v - e[k]))
print(f'  largest |hand - engine| = {worst:.1e}')

print('RC-2 convention bridge: the source model charges interest on the AVERAGE balance (year 1)')
avg = 0.09 * (900.0 + 891.0) / 2
d = avg - rows[0]['cash_interest']
show('source interest', avg)
show('engine interest', rows[0]['cash_interest'])
show('bridge, interest', d)
show('bridge, tax (-25%)', -0.25 * d)
show('bridge, closing cash', -0.75 * d)

print('RC-3 PROPOSED scheduled PIK: half of the 5.00% margin paid in kind in years 1-2, then cash')
bal, flows = 900.0, [-900.0]
for t in range(1, 8):
    pik = 0.025 * bal if t <= 2 else 0.0
    cash_i = (0.09 - (0.025 if t <= 2 else 0.0)) * bal
    bal += pik
    flows.append(cash_i + (bal if t == 7 else 0.0))
    if t <= 3 or t == 7:
        print(f'  year {t}: cash interest {cash_i:.6f}, PIK {pik:.6f}, closing principal '
              f'before repayment {bal:.6f}')
print(f'  IRR {irr(flows)} (PIK at the same total rate does not change the no-default yield)')

print('RC-4 PROPOSED lender upfront economics: 7-year bullet, 9.00% annual cash coupon, par 100')
for price in (100.0, 99.5, 98.0):
    f = [-price] + [9.0] * 6 + [109.0]
    v = irr(f)
    print(f'  funded at {price:5.1f}: IRR {v}; NPV at 9.00% {npv(f, 0.09):.6f}')
