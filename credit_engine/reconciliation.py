"""Cash and debt reconciliation checks.

Every year must satisfy:

  ending cash = opening cash + free cash flow + revolver draw
                - debt repayment + funding gap
      (a funding gap is the unpaid amount that would otherwise make cash negative)
  ending debt = opening debt + revolver draw - debt repayment
  debt        = term debt + revolver
  opening balances = prior year's ending balances
  no negative balances; revolver never above its limit

The model runner calls this on every scenario and refuses to write outputs
that fail, so a broken calculation cannot silently produce results.
"""

CHECK_TOLERANCE = 1e-6  # USD millions


def reconciliation_errors(rows, financing, tol=CHECK_TOLERANCE):
    """Return a list of human-readable reconciliation failures (empty = OK)."""
    errors = []
    prev_cash = financing.opening_cash
    prev_debt = financing.opening_term_debt + financing.opening_revolver
    for r in rows:
        y = r['year']

        def check(label, actual, expected):
            if abs(actual - expected) > tol:
                errors.append(f'year {y}: {label} {actual:.6f} != expected {expected:.6f}')

        check('opening cash', r['opening_cash'], prev_cash)
        check('opening debt', r['opening_debt'], prev_debt)
        check('ending cash', r['cash'],
              r['opening_cash'] + r['free_cash_flow'] + r['revolver_draw']
              - r['debt_repayment'] + r['funding_gap'])
        check('ending debt', r['debt'],
              r['opening_debt'] + r['revolver_draw'] - r['debt_repayment'])
        check('debt components', r['debt'], r['term_debt'] + r['revolver'])
        check('free cash flow', r['free_cash_flow'], r['cfads'] - r['cash_interest'])
        for field in ('cash', 'term_debt', 'revolver', 'debt'):
            if r[field] < -tol:
                errors.append(f'year {y}: {field} is negative ({r[field]:.6f})')
        if r['revolver'] > financing.revolver_limit + tol:
            errors.append(f'year {y}: revolver {r["revolver"]:.6f} exceeds limit')
        if r['recovery'] is not None and not -tol <= r['recovery'] <= 1 + tol:
            errors.append(f'year {y}: recovery {r["recovery"]:.6f} outside 0-100%')
        prev_cash, prev_debt = r['cash'], r['debt']
    return errors
