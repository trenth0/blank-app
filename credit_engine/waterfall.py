"""Annual cash flow, debt service, liquidity and maturity waterfall.

Order of events within each year (full detail in docs/METHODOLOGY.md §3):

 1. Interest, commitment fees, PIK and scheduled amortisation are calculated
    on OPENING balances.
 2. Taxes, then CFADS = EBITDA - other cash costs - taxes - capex - working capital.
 3. Mandatory cash debt service = cash interest + fees + scheduled amortisation.
 4. Revolvers are drawn (year-end) to restore minimum cash, up to commitment.
 5. If cash is still negative -> PAYMENT DEFAULT. Available cash pays interest
    and fees first, then amortisation, each in repayment-priority order; the
    rest is recorded as unpaid (it is never silently waived).
 6. PIK interest is capitalised into principal.
 7. Below minimum cash (but >= 0) -> LIQUIDITY WARNING (not a default).
 8. If cash is above minimum: optional revolver paydown, then the cash sweep
    (excess cash flow / cash balance / none), never below minimum cash.
 9. Facilities maturing this year: refinance up to market capacity, then repay
    the rest from cash above minimum. Any remainder -> MATURITY DEFAULT.
10. On a default, all facilities are treated as accelerated and the recovery
    waterfall is run. The path then stops.

These default flags are deterministic rule-based proxies, not legal events of
default and not probabilities.
"""
from dataclasses import dataclass

from .facilities import TOLERANCE, allocate, opening_states
from .inputs import SWEEP_CASH_BALANCE, SWEEP_EXCESS_CASH_FLOW
from .recovery import distribute, distributable_value, enterprise_value
from .refinancing import refinancing_capacity

PERFORMING = 'performing'
LIQUIDITY_WARNING = 'liquidity_warning'
PAYMENT_DEFAULT = 'payment_default'
MATURITY_DEFAULT = 'maturity_default'
DEFAULT_STATUSES = (PAYMENT_DEFAULT, MATURITY_DEFAULT)

FACILITY_FLOWS = ('all_in_cash_rate', 'cash_interest', 'commitment_fee', 'pik_interest',
                  'scheduled_amortization', 'amortization_paid', 'unpaid_interest', 'draw',
                  'revolver_paydown', 'sweep_repayment', 'maturity_due',
                  'maturity_repaid_from_cash', 'refinanced_principal', 'maturity_unpaid')


@dataclass(frozen=True)
class ModelResult:
    scenario: str
    rows: list            # one consolidated dict per year
    facility_rows: list   # one dict per facility per year


def _zero(x):
    return 0.0 if abs(x) <= TOLERANCE else x


def run_structure(scenario, company, structure):
    """Run one scenario (Layer A) through one financing structure (Layer B)."""
    states = opening_states(structure)
    cash = company.opening_cash
    rows, facility_rows = [], []
    for year_inputs in scenario.path:
        row, f_rows, states, cash = step_year(states, cash, year_inputs, company,
                                              structure, scenario)
        rows.append(row)
        facility_rows.extend(f_rows)
        if row['default_proxy']:
            break
    return ModelResult(scenario.name, rows, facility_rows)


def step_year(prev_states, opening_cash, y, company, structure, scenario):
    """Model one year. Returns (row, facility rows, closing states, closing cash)."""
    t = y.year
    states = [s.copy() for s in prev_states]
    live = [s for s in states if not s.closed]
    flows = {s.id: dict.fromkeys(FACILITY_FLOWS, 0.0) for s in states}
    opening_principal = {s.id: s.principal for s in states}
    opening_debt = sum(opening_principal.values())

    # 1. Charges on opening balances
    for s in live:
        fl = flows[s.id]
        fl['all_in_cash_rate'] = max(y.reference_rate, s.terms.rate_floor) + s.cash_spread
        fl['cash_interest'] = s.principal * fl['all_in_cash_rate']
        if s.is_revolver:
            fl['commitment_fee'] = max(0.0, s.commitment - s.principal) * s.terms.commitment_fee
        fl['pik_interest'] = s.principal * s.pik_rate
        if s.amortizing and t <= s.maturity_year:
            fl['scheduled_amortization'] = min(
                s.principal, s.terms.amortization_pct[t - 1] * s.terms.opening_principal)
    total = lambda key: sum(flows[s.id][key] for s in states)  # noqa: E731
    cash_interest, fees = total('cash_interest'), total('commitment_fee')
    pik, amort_due = total('pik_interest'), total('scheduled_amortization')

    # 2. Taxes and CFADS
    taxable_income = (y.ebitda - y.other_operating_cash_costs - y.tax_d_and_a
                      - cash_interest - fees - pik)
    taxes = max(0.0, taxable_income) * y.cash_tax_rate
    capex = y.maintenance_capex + y.growth_capex
    cfads = (y.ebitda - y.other_operating_cash_costs - taxes - capex
             - y.working_capital_investment)
    free_cash_flow = cfads - cash_interest - fees  # before any principal
    excess_cash_flow = free_cash_flow - amort_due  # sweep proxy; excludes borrowings

    # 3-4. Mandatory debt service and revolver draws
    cash_after_mandatory = opening_cash + free_cash_flow - amort_due
    need = max(0.0, company.minimum_cash - cash_after_mandatory)
    draws = 0.0
    for s in live:
        if s.is_revolver and t <= s.maturity_year and need - draws > TOLERANCE:
            d = min(need - draws, max(0.0, s.commitment - s.principal))
            flows[s.id]['draw'] = d
            s.principal += d
            draws += d
    cash_after_draws = cash_after_mandatory + draws

    # 5. Payment default test; pay what can be paid, record the rest as unpaid
    funding_gap = _zero(max(0.0, -cash_after_draws))
    payment_default = funding_gap > 0
    unfunded_operating = 0.0
    if payment_default:
        pre_service = opening_cash + cfads + draws
        unfunded_operating = max(0.0, -pre_service)
        pool = max(0.0, pre_service)
        paid_int = allocate(pool, [(s.id, s.terms.repayment_priority,
                                    flows[s.id]['cash_interest'] + flows[s.id]['commitment_fee'])
                                   for s in live])
        pool -= sum(paid_int.values())
        paid_amort = allocate(pool, [(s.id, s.terms.repayment_priority,
                                      flows[s.id]['scheduled_amortization']) for s in live])
        for s in live:
            fl = flows[s.id]
            fl['unpaid_interest'] = _zero(fl['cash_interest'] + fl['commitment_fee']
                                          - paid_int[s.id])
            fl['amortization_paid'] = paid_amort[s.id]
        cash = 0.0
    else:
        for s in live:
            flows[s.id]['amortization_paid'] = flows[s.id]['scheduled_amortization']
        cash = max(0.0, cash_after_draws)
    for s in live:
        s.principal -= flows[s.id]['amortization_paid']
        s.principal += flows[s.id]['pik_interest']  # 6. PIK capitalised at year-end
    unpaid_interest = total('unpaid_interest')
    unpaid_amortization = _zero(amort_due - total('amortization_paid'))

    # 7. Liquidity warning
    minimum_cash_shortfall = _zero(max(0.0, company.minimum_cash - cash))

    # 8. Revolver paydown and cash sweep (only above minimum cash, no default)
    sweep_target = 0.0
    if not payment_default and minimum_cash_shortfall == 0.0:
        excess = max(0.0, cash - company.minimum_cash)
        if structure.repay_revolver_from_excess_cash:
            paid = allocate(excess, [(s.id, s.terms.repayment_priority, s.principal)
                                     for s in live if s.is_revolver])
            for s in live:
                if s.id in paid:
                    flows[s.id]['revolver_paydown'] = paid[s.id]
                    s.principal -= paid[s.id]
            excess -= sum(paid.values())
            cash -= sum(paid.values())
        if structure.sweep_method == SWEEP_EXCESS_CASH_FLOW:
            sweep_target = structure.sweep_pct * max(0.0, excess_cash_flow)
        elif structure.sweep_method == SWEEP_CASH_BALANCE:
            sweep_target = structure.sweep_pct * excess
        paid = allocate(min(sweep_target, excess),
                        [(s.id, s.terms.repayment_priority, s.principal)
                         for s in live if s.terms.sweep_eligible])
        for s in live:
            if s.id in paid:
                flows[s.id]['sweep_repayment'] = paid[s.id]
                s.principal -= paid[s.id]
        cash -= sum(paid.values())

    # 9. Maturities
    maturing = [s for s in live if s.maturity_year == t]
    capacity = None
    refinancing_gap = None
    if maturing and not payment_default:
        due = sum(s.principal for s in maturing)
        for s in maturing:
            flows[s.id]['maturity_due'] = s.principal
        capacity = refinancing_capacity(y.ebitda, y.reference_rate, scenario.market)
        non_maturing = sum(s.principal for s in live if s.maturity_year != t)
        new_money = max(0.0, capacity['total_capacity'] - non_maturing)
        # Refinance first (keeps liquidity), then cash above minimum covers the rest.
        refinanced = min(new_money, due)
        cash_use = min(max(0.0, cash - company.minimum_cash), due - refinanced)
        refinancing_gap = _zero(due - refinanced - cash_use)
        if refinancing_gap == 0.0:
            paid = allocate(cash_use, [(s.id, s.terms.repayment_priority, s.principal)
                                       for s in maturing])
            cash -= sum(paid.values())
            for s in maturing:
                fl = flows[s.id]
                fl['maturity_repaid_from_cash'] = paid[s.id]
                s.principal = _zero(s.principal - paid[s.id])
                if s.principal > 0 or (s.is_revolver and scenario.market.available):
                    fl['refinanced_principal'] = s.principal
                    s.refinanced, s.amortizing = True, False
                    s.maturity_year = t + scenario.market.term_years
                    s.cash_spread, s.pik_rate = scenario.market.spread, 0.0
                else:
                    s.closed, s.commitment = True, 0.0
        else:
            # No partial cash repayment or refinancing in a maturity default:
            # every maturing amount stays outstanding as a claim.
            for s in maturing:
                flows[s.id]['maturity_unpaid'] = s.principal
    maturity_default = refinancing_gap is not None and refinancing_gap > 0

    # Status
    if payment_default:
        status = default_type = PAYMENT_DEFAULT
    elif maturity_default:
        status = default_type = MATURITY_DEFAULT
    else:
        default_type = None
        status = LIQUIDITY_WARNING if minimum_cash_shortfall > 0 else PERFORMING
    default_proxy = default_type is not None

    # 10. Recovery waterfall at default
    recoveries, residual, ev, dist_value = {}, None, None, None
    if default_proxy:
        claims = [dict(id=s.id, recovery_priority=s.terms.recovery_priority,
                       principal=s.principal, unpaid_interest=flows[s.id]['unpaid_interest'],
                       lender_share=s.terms.lender_share)
                  for s in states if not s.closed
                  and s.principal + flows[s.id]['unpaid_interest'] > 0]
        ev = enterprise_value(y.ebitda, scenario.recovery)
        dist_value = distributable_value(ev, cash - company.minimum_cash, scenario.recovery)
        recoveries, residual = distribute(dist_value, claims)

    debt = sum(s.principal for s in states)
    undrawn = sum(max(0.0, s.commitment - s.principal)
                  for s in states if s.is_revolver and not s.closed)
    sum_rec = lambda key: (sum(r[key] for r in recoveries.values())  # noqa: E731
                           if default_proxy else None)
    ead = sum_rec('exposure_at_default')
    recovery_value = sum_rec('recovery_value')
    lender_exposure = sum(s.principal * s.terms.lender_share for s in states)

    row = dict(
        year=t, status=status,
        # Layer A: operating forecast and market
        revenue=y.revenue, ebitda=y.ebitda,
        other_operating_cash_costs=y.other_operating_cash_costs, tax_d_and_a=y.tax_d_and_a,
        maintenance_capex=y.maintenance_capex, growth_capex_planned=y.growth_capex_planned,
        growth_capex=y.growth_capex, capex=capex, working_capital=y.working_capital_investment,
        reference_rate=y.reference_rate,
        # Cash flow
        opening_cash=opening_cash, opening_debt=opening_debt,
        cash_interest=cash_interest, commitment_fees=fees, pik_interest=pik,
        taxable_income=taxable_income, cash_taxes=taxes, cfads=cfads,
        free_cash_flow=free_cash_flow, excess_cash_flow=excess_cash_flow,
        # Principal flows
        scheduled_amortization=amort_due, amortization_paid=total('amortization_paid'),
        revolver_draw=draws, revolver_paydown=total('revolver_paydown'),
        sweep_method=structure.sweep_method, sweep_target=sweep_target,
        mandatory_prepayment=(total('sweep_repayment')
                              if structure.sweep_method == SWEEP_EXCESS_CASH_FLOW else 0.0),
        voluntary_prepayment=(total('sweep_repayment')
                              if structure.sweep_method == SWEEP_CASH_BALANCE else 0.0),
        maturity_due=total('maturity_due'),
        maturity_repaid_from_cash=total('maturity_repaid_from_cash'),
        refinanced_principal=total('refinanced_principal'),
        debt_repayment=(total('amortization_paid') + total('revolver_paydown')
                        + total('sweep_repayment') + total('maturity_repaid_from_cash')),
        # Balances and ratios
        debt=debt, cash=cash, net_debt=debt - cash, undrawn_commitments=undrawn,
        available_liquidity=cash + undrawn,
        gross_leverage=debt / y.ebitda if y.ebitda > 0 else None,
        net_leverage=(debt - cash) / y.ebitda if y.ebitda > 0 else None,
        interest_coverage=(y.ebitda / (cash_interest + fees)
                           if cash_interest + fees > 0 else None),
        lender_exposure=lender_exposure,
        # Warnings and defaults
        minimum_cash_shortfall=minimum_cash_shortfall, funding_gap=funding_gap,
        unpaid_interest=unpaid_interest, unpaid_amortization=unpaid_amortization,
        unfunded_operating_shortfall=unfunded_operating,
        refinancing_rate=capacity['rate'] if capacity else None,
        refinancing_leverage_capacity=capacity['leverage_capacity'] if capacity else None,
        refinancing_coverage_capacity=capacity['coverage_capacity'] if capacity else None,
        refinancing_capacity=capacity['total_capacity'] if capacity else None,
        refinancing_gap=refinancing_gap,
        default_proxy=default_proxy, default_type=default_type,
        # Recovery (default year only)
        enterprise_value=ev, distributable_value=dist_value, residual_equity_value=residual,
        exposure_at_default=ead, recovery_value=recovery_value,
        recovery=recovery_value / ead if default_proxy and ead else None,
        lgd=1 - recovery_value / ead if default_proxy and ead else None,
        claim_loss=sum_rec('claim_loss'), principal_loss=sum_rec('principal_loss'),
        lender_exposure_at_default=sum_rec('lender_exposure_at_default'),
        lender_recovery_value=sum_rec('lender_recovery_value'),
        lender_loss=sum_rec('lender_claim_loss'),
        lender_principal_loss=sum_rec('lender_principal_loss'),
    )

    facility_rows = []
    for s in states:
        rec = recoveries.get(s.id, {})
        facility_rows.append(dict(
            year=t, facility_id=s.id, facility_type=s.terms.type, label=s.terms.label,
            repayment_priority=s.terms.repayment_priority,
            recovery_priority=s.terms.recovery_priority, lender_share=s.terms.lender_share,
            opening_principal=opening_principal[s.id], **flows[s.id],
            closing_principal=s.principal, commitment=s.commitment,
            maturity_year=s.maturity_year, refinanced=s.refinanced, closed=s.closed,
            lender_exposure=s.principal * s.terms.lender_share,
            exposure_at_default=rec.get('exposure_at_default'),
            recovery_value=rec.get('recovery_value'), recovery=rec.get('recovery'),
            lgd=rec.get('lgd'), claim_loss=rec.get('claim_loss'),
            principal_loss=rec.get('principal_loss'),
            lender_exposure_at_default=rec.get('lender_exposure_at_default'),
            lender_recovery_value=rec.get('lender_recovery_value'),
            lender_claim_loss=rec.get('lender_claim_loss'),
            lender_principal_loss=rec.get('lender_principal_loss')))
    return row, facility_rows, states, cash
