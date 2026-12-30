"""Cash and debt reconciliation checks, consolidated and per facility.

Consolidated, every year:
  ending cash = opening cash + free cash flow - scheduled amortisation
                + revolver draws - revolver paydown - sweep repayments
                - maturities repaid from cash + funding gap
                + sponsor equity contributions (default remedies, RMD-1)
      free cash flow = CFADS - cash interest - commitment fees
      funding gap    = unpaid interest + unpaid amortisation + unfunded operating needs
  ending debt = opening debt + draws + PIK + replacement funding - amortisation paid
                - revolver paydown - sweep repayments - maturities repaid from cash
                - maturities repaid by refinancing
  replacement funding = maturities repaid by refinancing (proceeds never sit in cash)
  debt = sum of facility principals; opening balances = prior closing balances
  tax losses (F1): NOL closing = opening + generated - used - expired;
      opening = prior closing; used <= opening and <= cap x positive taxable
      income; taxable income after NOL = taxable income - used

Per facility, every year:
  closing principal = opening principal + draw + PIK + funding - amortisation paid
                      - revolver paydown - sweep repayment - maturity repaid from cash
                      - maturity repaid by refinancing
  (a replacement facility starts at zero in the year it is created)
  no negative balances; revolver principal <= commitment; recovery 0-100%
  borrowing availability (F2): draw <= draw capacity; no draw when draws are
      stopped; capacity <= max(0, effective limit - opening principal);
      effective limit <= commitment

model.py refuses to write outputs for any scenario that fails a check.
"""
from collections import defaultdict

from .closing import closing_charges, starting_cash

CHECK_TOLERANCE = 1e-6  # USD millions


def reconciliation_errors(result, company, structure, tol=CHECK_TOLERANCE):
    errors = []

    def check(label, actual, expected):
        if abs(actual - expected) > tol:
            errors.append(f'{label}: {actual:.6f} != expected {expected:.6f}')

    by_year = defaultdict(list)
    for f in result.facility_rows:
        by_year[f['year']].append(f)

    prev_cash = starting_cash(company.opening_cash, structure)
    if result.closing != closing_charges(structure):
        errors.append('OID and upfront fees recorded in the result do not equal the contract terms')
    prev_principal = {f.id: f.opening_principal for f in structure.facilities}
    tax_loss = company.tax_loss
    prev_nol = sum(a for _, a in tax_loss.opening_vintages)
    for r in result.rows:
        y = r['year']
        sweep = r['mandatory_prepayment'] + r['voluntary_prepayment']
        check(f'year {y} opening cash', r['opening_cash'], prev_cash)
        check(f'year {y} opening debt', r['opening_debt'], sum(prev_principal.values()))
        check(f'year {y} free cash flow', r['free_cash_flow'],
              r['cfads'] - r['cash_interest'] - r['commitment_fees'])
        check(f'year {y} ending cash', r['cash'],
              r['opening_cash'] + r['free_cash_flow'] - r['scheduled_amortization']
              + r['revolver_draw'] - r['revolver_paydown'] - sweep
              - r['maturity_repaid_from_cash'] + r['funding_gap']
              + r.get('equity_contribution', 0.0))
        check(f'year {y} funding gap', r['funding_gap'],
              r['unpaid_interest'] + r['unpaid_amortization'] + r['unfunded_operating_shortfall'])
        check(f'year {y} ending debt', r['debt'],
              r['opening_debt'] + r['revolver_draw'] + r['pik_interest']
              + r['replacement_funding'] - r['amortization_paid'] - r['revolver_paydown']
              - sweep - r['maturity_repaid_from_cash'] - r['refinanced_principal'])
        check(f'year {y} replacement funding = refinanced', r['replacement_funding'],
              r['refinanced_principal'])
        check(f'year {y} maturity sources', r['maturity_due'],
              r['maturity_repaid_from_cash'] + r['refinanced_principal'] + r['maturity_unpaid']
              + r.get('maturity_extended', 0.0))
        check(f'year {y} debt = sum of facilities', r['debt'],
              sum(f['closing_principal'] for f in by_year[y]))
        check(f'year {y} NOL opening', r['nol_opening'], prev_nol)
        check(f'year {y} NOL roll-forward', r['nol_closing'],
              r['nol_opening'] + r['nol_generated'] - r['nol_used'] - r['nol_expired'])
        check(f'year {y} taxable income after NOL', r['taxable_income_after_nol'],
              r['taxable_income'] - r['nol_used'])
        if r['nol_used'] > min(r['nol_opening'], tax_loss.utilization_cap_pct
                               * max(0.0, r['taxable_income'])) + tol:
            errors.append(f'year {y}: NOL used {r["nol_used"]:.6f} exceeds the available '
                          'balance or the utilization cap')
        if min(r['nol_generated'], r['nol_used'], r['nol_expired'], r['nol_closing']) < -tol:
            errors.append(f'year {y}: negative NOL amount')
        prev_nol = r['nol_closing']
        if r['cash'] < -tol:
            errors.append(f'year {y}: negative cash {r["cash"]:.6f}')
        if r['recovery'] is not None and not -tol <= r['recovery'] <= 1 + tol:
            errors.append(f'year {y}: recovery {r["recovery"]:.6f} outside 0-100%')

        for f in by_year[y]:
            label = f'year {y} {f["facility_id"]}'
            check(f'{label} opening principal', f['opening_principal'],
                  prev_principal.get(f['facility_id'], 0.0))
            check(f'{label} closing principal', f['closing_principal'],
                  f['opening_principal'] + f['draw'] + f['pik_interest'] + f['funding']
                  - f['amortization_paid'] - f['revolver_paydown'] - f['sweep_repayment']
                  - f['maturity_repaid_from_cash'] - f['maturity_repaid_by_refinancing'])
            if f['closed'] and (abs(f['closing_principal']) > tol
                                or (f['lender_exposure_at_default'] or 0) > tol):
                errors.append(f'{label}: closed facility still has exposure')
            if f['closing_principal'] < -tol:
                errors.append(f'{label}: negative principal {f["closing_principal"]:.6f}')
            if f['facility_type'] == 'revolver' and not f['closed'] \
                    and f['closing_principal'] > f['commitment'] + tol:
                errors.append(f'{label}: principal above commitment')
            if f['recovery'] is not None and not -tol <= f['recovery'] <= 1 + tol:
                errors.append(f'{label}: recovery outside 0-100%')
            if f['draw_capacity'] is not None:
                if f['draw'] > f['draw_capacity'] + tol:
                    errors.append(f'{label}: draw {f["draw"]:.6f} exceeds draw capacity '
                                  f'{f["draw_capacity"]:.6f}')
                if f['draws_stopped'] and f['draw'] > tol:
                    errors.append(f'{label}: drawn although new draws were stopped')
                if f['draw_capacity'] > max(0.0, f['borrowing_limit']
                                            - f['opening_principal']) + tol:
                    errors.append(f'{label}: draw capacity above the borrowing limit')
                if f['borrowing_limit'] > f['commitment'] + tol and not f['closed']:
                    errors.append(f'{label}: borrowing limit above the commitment')
            elif f['draw'] > tol:
                errors.append(f'{label}: draw without a draw capacity')
            prev_principal[f['facility_id']] = f['closing_principal']
        prev_cash = r['cash']
    return errors
