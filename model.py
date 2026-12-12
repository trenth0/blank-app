"""Transparent annual credit prototype. All currency figures are USD millions."""
import argparse
import csv
import json
from pathlib import Path


def forecast(a, s):
    """Return annual results, stopping at a modeled funding failure.

    Assumptions: bullet term loan; beginning-balance interest; revolver and
    term loan share the same rate; draw/payments at year-end; no PIK or fees.
    A liquidity policy shortfall alone is not labeled a payment default.
    """
    revenue, term, cash = a['opening_revenue'], a['opening_debt'], a['opening_cash']
    revolver = 0.0
    rows = []
    for year in range(1, a['years'] + 1):
        previous_revenue = revenue
        revenue *= 1 + s['growth']
        ebitda = revenue * s['margin']
        interest = (term + revolver) * (max(0, s['sofr']) + a['spread'])
        taxes = max(0, ebitda - revenue * a['da_pct'] - interest) * a['cash_tax_rate']
        capex = revenue * a['capex_pct']
        working_capital = (revenue - previous_revenue) * a['working_capital_pct_incremental_revenue']
        cfads = ebitda - taxes - capex - working_capital
        fcf = cfads - interest
        cash += fcf
        draw = min(max(0, a['minimum_cash'] - cash), a['revolver_limit'] - revolver)
        revolver += draw
        cash += draw
        funding_gap = max(0, -cash)
        liquidity_shortfall = max(0, a['minimum_cash'] - cash)
        repayment = 0.0
        if not liquidity_shortfall:
            repayment = min(term + revolver, (cash - a['minimum_cash']) * a['cash_sweep_pct'])
            revolver_repayment = min(revolver, repayment)
            revolver -= revolver_repayment
            term -= repayment - revolver_repayment
            cash -= repayment
        debt = term + revolver
        # All facilities assumed due at the end of the modeled horizon.
        refi_gap = (max(0, debt - max(0, ebitda * s['refinance_leverage'])
                        - max(0, cash - a['minimum_cash'])) if year == a['years'] else None)
        default_proxy = funding_gap > 1e-9 or (refi_gap is not None and refi_gap > 1e-9)
        recovery = (min(1.0, max(0, ebitda * s['recovery_multiple'] * 0.95
                                  + max(0, cash - a['minimum_cash'])) / debt)
                    if default_proxy and debt > 0 else None)
        rows.append(dict(year=year, revenue=revenue, ebitda=ebitda, cash_interest=interest,
                         cash_taxes=taxes, capex=capex, working_capital=working_capital,
                         cfads=cfads, free_cash_flow=fcf, revolver_draw=draw,
                         debt_repayment=repayment, term_debt=term, revolver=revolver,
                         debt=debt, cash=max(0, cash),
                         gross_leverage=debt/ebitda if ebitda > 0 else None,
                         interest_coverage=ebitda/interest if interest > 0 else None,
                         available_liquidity=max(0, cash)+a['revolver_limit']-revolver,
                         minimum_cash_shortfall=liquidity_shortfall, funding_gap=funding_gap,
                         refinancing_gap=refi_gap, default_proxy=default_proxy,
                         recovery=recovery, lgd=1-recovery if recovery is not None else None))
        if default_proxy:
            break
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', default='assumptions.json')
    parser.add_argument('--output', default='outputs')
    args = parser.parse_args()
    a = json.loads(Path(args.input).read_text())
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    summary = {}
    for name, scenario in a['scenarios'].items():
        rows = forecast(a, scenario)
        with (out / f'{name}.csv').open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        last = rows[-1]
        summary[name] = {'last_year': last['year'], 'ending_debt': last['debt'],
                         'ending_cash': last['cash'], 'default_proxy': last['default_proxy'],
                         'refinancing_gap': last['refinancing_gap'], 'recovery': last['recovery'],
                         'lgd': last['lgd']}
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    print(json.dumps(summary, indent=2))


if __name__ == '__main__':
    main()
