"""Annual cash flow, debt service and liquidity waterfall.

Each year runs these steps in order (full definitions in docs/METHODOLOGY.md):

 1. Interest  = opening (term loan + revolver) x (max(SOFR, floor) + spread)
 2. Taxes     = max(0, EBITDA - D&A - interest) x tax rate      (no loss carryforwards)
 3. CFADS     = EBITDA - taxes - capex - working capital investment
 4. Free cash flow = CFADS - interest
 5. Cash before financing = opening cash + free cash flow
 6. Revolver draw (year-end) = amount needed to restore minimum cash, limited
    to undrawn revolver capacity
 7. Funding gap = cash still below zero after the draw. A funding gap means
    the borrower cannot meet its cash obligations -> PAYMENT DEFAULT.
 8. Minimum cash shortfall = cash between zero and the minimum -> LIQUIDITY
    WARNING only (a policy breach, not a missed payment).
 9. Cash sweep (only if cash >= minimum) = sweep % x cash above minimum,
    applied to revolver first, then term loan.
10. In the maturity year, all debt is due. Refinancing gap = debt -
    (EBITDA x refinance leverage) - cash above minimum. Gap > 0 -> MATURITY
    DEFAULT (refinancing failure).

A modeled default ends the path. These are deterministic, rule-based default
proxies; they are not legal events of default and not calibrated
probabilities of default.
"""
from dataclasses import dataclass, replace

from .recovery import recovery_at_default

TOLERANCE = 1e-9  # USD millions; ignores floating-point dust

PERFORMING = 'performing'
LIQUIDITY_WARNING = 'liquidity_warning'
PAYMENT_DEFAULT = 'payment_default'
MATURITY_DEFAULT = 'maturity_default'
DEFAULT_STATUSES = (PAYMENT_DEFAULT, MATURITY_DEFAULT)


@dataclass(frozen=True)
class BalanceState:
    """Balances carried from one year-end to the next."""
    cash: float
    term_debt: float
    revolver: float

    @property
    def debt(self):
        return self.term_debt + self.revolver


def opening_state(financing):
    return BalanceState(cash=financing.opening_cash, term_debt=financing.opening_term_debt,
                        revolver=financing.opening_revolver)


def run_waterfall(path, financing, valuation):
    """Run the operating path through the financing structure.

    Returns one dictionary per year, stopping after a modeled default.
    """
    state = opening_state(financing)
    rows = []
    for year_inputs in path:
        row, state = step_year(state, year_inputs, financing, valuation)
        rows.append(row)
        if row['default_proxy']:
            break
    return rows


def step_year(state, y, financing, valuation):
    """Model one year. Returns (row, closing BalanceState)."""
    # 1-4. Operating cash flow, interest and taxes
    all_in_rate = max(y.sofr, financing.sofr_floor) + financing.spread
    interest = state.debt * all_in_rate
    taxable_income = y.ebitda - y.d_and_a - interest
    taxes = max(0.0, taxable_income) * y.cash_tax_rate
    cfads = y.ebitda - taxes - y.capex - y.working_capital_investment
    free_cash_flow = cfads - interest

    # 5-6. Revolver draw to restore minimum cash
    cash_before_financing = state.cash + free_cash_flow
    undrawn_revolver = max(0.0, financing.revolver_limit - state.revolver)
    revolver_draw = min(max(0.0, financing.minimum_cash - cash_before_financing),
                        undrawn_revolver)
    cash_after_draw = cash_before_financing + revolver_draw
    revolver = state.revolver + revolver_draw
    term_debt = state.term_debt

    # 7-8. Payment default vs liquidity warning
    funding_gap = max(0.0, -cash_after_draw)
    payment_default = funding_gap > TOLERANCE
    # Of the unpaid amount, interest is treated as unpaid first (it becomes part
    # of the lender claim); any remainder is unfunded operating spending.
    unpaid_interest = min(interest, funding_gap) if payment_default else 0.0
    cash = max(0.0, cash_after_draw)
    minimum_cash_shortfall = max(0.0, financing.minimum_cash - cash)
    if minimum_cash_shortfall <= TOLERANCE:
        minimum_cash_shortfall = 0.0

    # 9. Cash sweep (only when cash is at or above the minimum)
    revolver_repayment = term_repayment = 0.0
    if not payment_default and minimum_cash_shortfall == 0.0:
        excess_cash = max(0.0, cash - financing.minimum_cash)
        sweep = min(term_debt + revolver, excess_cash * financing.cash_sweep_pct)
        revolver_repayment = min(revolver, sweep)
        term_repayment = sweep - revolver_repayment
        revolver -= revolver_repayment
        term_debt -= term_repayment
        cash -= sweep
    debt = term_debt + revolver

    # 10. Maturity / refinancing test
    refinancing_capacity = refinancing_gap = None
    is_maturity = y.year == financing.maturity_year
    if is_maturity and not payment_default:
        refinancing_capacity = max(0.0, y.ebitda) * valuation.refinance_leverage
        excess_cash = max(0.0, cash - financing.minimum_cash)
        refinancing_gap = max(0.0, debt - refinancing_capacity - excess_cash)
        if refinancing_gap <= TOLERANCE:
            refinancing_gap = 0.0
    maturity_default = refinancing_gap is not None and refinancing_gap > 0.0

    if payment_default:
        status, default_type = PAYMENT_DEFAULT, PAYMENT_DEFAULT
    elif maturity_default:
        status, default_type = MATURITY_DEFAULT, MATURITY_DEFAULT
    elif minimum_cash_shortfall > 0.0:
        status, default_type = LIQUIDITY_WARNING, None
    else:
        status, default_type = PERFORMING, None
    default_proxy = default_type is not None

    exposure_at_default = debt + unpaid_interest if default_proxy else None
    if default_proxy:
        rec = recovery_at_default(y.ebitda, cash - financing.minimum_cash,
                                  exposure_at_default, valuation)
    else:
        rec = dict(enterprise_value=None, recovery_value=None, recovery=None,
                   lgd=None, lender_loss=None)

    row = dict(
        year=y.year, status=status,
        # Operating path
        revenue=y.revenue, ebitda=y.ebitda, d_and_a=y.d_and_a, capex=y.capex,
        working_capital=y.working_capital_investment, sofr=y.sofr, all_in_rate=all_in_rate,
        # Cash flow
        opening_cash=state.cash, opening_debt=state.debt,
        cash_interest=interest, taxable_income=taxable_income, cash_taxes=taxes,
        cfads=cfads, free_cash_flow=free_cash_flow,
        # Financing
        revolver_draw=revolver_draw, revolver_repayment=revolver_repayment,
        term_repayment=term_repayment, debt_repayment=revolver_repayment + term_repayment,
        term_debt=term_debt, revolver=revolver, debt=debt, cash=cash,
        # Credit metrics
        gross_leverage=debt / y.ebitda if y.ebitda > 0 else None,
        interest_coverage=y.ebitda / interest if interest > 0 else None,
        available_liquidity=cash + max(0.0, financing.revolver_limit - revolver),
        # Warnings and defaults
        minimum_cash_shortfall=minimum_cash_shortfall, funding_gap=funding_gap,
        unpaid_interest=unpaid_interest, refinancing_capacity=refinancing_capacity,
        refinancing_gap=refinancing_gap, default_proxy=default_proxy,
        default_type=default_type, exposure_at_default=exposure_at_default,
        enterprise_value=rec['enterprise_value'], recovery_value=rec['recovery_value'],
        recovery=rec['recovery'], lgd=rec['lgd'], lender_loss=rec['lender_loss'],
    )
    return row, replace(state, cash=cash, term_debt=term_debt, revolver=revolver)
