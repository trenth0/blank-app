"""Annual cash flow, debt service, liquidity and maturity waterfall.

At closing, before year 1: OID and upfront fees (credit_engine/closing.py) reduce opening cash,
unless they were funded in the sources and uses.

Order of events within each year (full detail in docs/METHODOLOGY.md §3):

 1. Interest, commitment fees, PIK and scheduled amortisation are calculated
    on OPENING balances.
 2. Taxes (after any tax-loss carryforward, F1: credit_engine/taxes.py), then
    CFADS = EBITDA - other cash costs - taxes - capex - working capital.
 3. Mandatory cash debt service = cash interest + fees + scheduled amortisation.
 4. Revolvers are drawn (year-end) to restore minimum cash, up to each
    revolver's draw capacity: commitment, or a lower borrowing limit, or zero
    under a draw stop tested on the PRIOR year-end (F2: credit_engine/availability.py).
 4a. If cash is still negative and the terms contain default remedies (RMD-1, remedies.py), they
    are applied when their conditions hold: PIK toggle, principal deferral, sponsor equity cure.
 5. If cash is still negative -> PAYMENT DEFAULT. Available cash pays interest
    and fees first, then scheduled amortisation, each by repayment priority;
    the rest is recorded as unpaid (never silently waived).
 6. PIK interest is capitalised into principal.
 7. Below minimum cash (but >= 0) -> LIQUIDITY WARNING (not a default).
 8. If cash is above minimum: optional revolver paydown, then the cash sweep.
 9. Maturities: replacement financing (new facilities) and cash repay the
    maturing facilities, in the order set by the maturity funding method. If that is not
    enough, a maturity extension in the terms is used when its conditions hold.
    Repaid facilities close and their lenders exit. An unresolved shortfall
    -> MATURITY DEFAULT (all-or-nothing, or optional partial closing).
10. On a default, all open facilities are accelerated and the recovery
    waterfall is run over them. The path then stops.

Default flags are deterministic rule-based proxies, not legal events of
default and not probabilities.
"""
from dataclasses import dataclass, field

from .availability import draw_capacity
from .closing import closing_charges, starting_cash
from .facilities import (TOLERANCE, allocate, can_be_replaced, make_replacement,
                         opening_states, replacement_commitment)
from .inputs import (FUND_CASH_FIRST, FUND_SPECIFIED_CASH, SHORTFALL_PARTIAL_CLOSING,
                     SWEEP_CASH_BALANCE, SWEEP_EXCESS_CASH_FLOW, TERM_LOAN)
from .recovery import distribute, distributable_value, enterprise_value
from .refinancing import refinancing_capacity
from .remedies import (LABELS, extended_terms, extension_problem, new_usage, shortfall_plan, use)
from .taxes import apply_year as apply_tax_year
from .taxes import opening_state as opening_tax_state

PERFORMING = 'performing'
LIQUIDITY_WARNING = 'liquidity_warning'
PAYMENT_DEFAULT = 'payment_default'
MATURITY_DEFAULT = 'maturity_default'
DEFAULT_STATUSES = (PAYMENT_DEFAULT, MATURITY_DEFAULT)

FACILITY_FLOWS = ('all_in_cash_rate', 'cash_interest', 'commitment_fee', 'pik_interest',
                  'scheduled_amortization', 'amortization_paid', 'unpaid_interest', 'draw',
                  'revolver_paydown', 'sweep_repayment', 'maturity_due',
                  'maturity_repaid_from_cash', 'maturity_repaid_by_refinancing',
                  'maturity_unpaid', 'funding')
PRINCIPAL_RECEIVED = ('amortization_paid', 'revolver_paydown', 'sweep_repayment',
                      'maturity_repaid_from_cash', 'maturity_repaid_by_refinancing')


@dataclass(frozen=True)
class ModelResult:
    scenario: str
    rows: list            # one consolidated dict per year
    facility_rows: list   # one dict per facility per year (incl. replacements)
    closing: dict = field(default_factory=dict)   # {facility: OID and upfront fee}, closing.py


def _zero(x):
    return 0.0 if abs(x) <= TOLERANCE else x


def run_structure(scenario, company, structure):
    """Run one scenario (Layer A) through one financing structure (Layer B)."""
    states = opening_states(structure)
    cash = starting_cash(company.opening_cash, structure)     # after OID and upfront fees
    tax_state = opening_tax_state(company.tax_loss)   # per path: never shared
    rows, facility_rows = [], []
    for year_inputs in scenario.path:
        row, f_rows, states, cash, tax_state = step_year(states, cash, year_inputs, company,
                                                         structure, scenario, tax_state,
                                                         rows[-1] if rows else None)
        rows.append(row)
        facility_rows.extend(f_rows)
        if row['default_proxy']:
            break
    return ModelResult(scenario.name, rows, facility_rows, closing_charges(structure))


def step_year(prev_states, opening_cash, y, company, structure, scenario, tax_state=(),
              prior_row=None):
    """Model one year. Returns (row, facility rows, closing states, closing cash,
    closing tax-loss state). `prior_row` is the previous year's consolidated row
    (None in year 1); draw stops read only that row."""
    t, market = y.year, scenario.market
    states = [s.copy() for s in prev_states]
    live = [s for s in states if not s.closed]
    flows = {s.id: dict.fromkeys(FACILITY_FLOWS, 0.0) for s in states}
    opening_principal = {s.id: s.principal for s in states}
    opening_debt = sum(opening_principal.values())

    # 1. Charges on opening balances
    for s in live:
        fl, terms = flows[s.id], s.terms
        fl['all_in_cash_rate'] = max(y.reference_rate, terms.rate_floor) + terms.cash_spread
        fl['cash_interest'] = s.principal * fl['all_in_cash_rate']
        if s.is_revolver:
            fl['commitment_fee'] = max(0.0, s.commitment - s.principal) * terms.commitment_fee
        fl['pik_interest'] = s.principal * terms.pik_rate
        if terms.type == TERM_LOAN and t <= terms.maturity_year:
            fl['scheduled_amortization'] = min(
                s.principal, terms.amortization_pct[t - 1] * terms.opening_principal)
    total = lambda key: sum(fl[key] for fl in flows.values())  # noqa: E731
    cash_interest, fees = total('cash_interest'), total('commitment_fee')
    pik, amort_due = total('pik_interest'), total('scheduled_amortization')

    # 2. Taxes and CFADS
    taxable_income = (y.ebitda - y.other_operating_cash_costs - y.tax_d_and_a
                      - cash_interest - fees - pik)
    taxes, nol, tax_state = apply_tax_year(company.tax_loss, tax_state, t, taxable_income,
                                           y.cash_tax_rate)
    capex = y.maintenance_capex + y.growth_capex
    cfads = (y.ebitda - y.other_operating_cash_costs - taxes - capex
             - y.working_capital_investment)
    free_cash_flow = cfads - cash_interest - fees  # before any principal
    excess_cash_flow = free_cash_flow - amort_due  # sweep proxy; excludes borrowings

    # 3-4. Mandatory debt service and revolver draws
    cash_after_mandatory = opening_cash + free_cash_flow - amort_due
    need = max(0.0, company.minimum_cash - cash_after_mandatory)
    draws = 0.0
    avail = {s.id: draw_capacity(s.terms.availability, s.commitment, s.principal, t, prior_row)
             for s in live if s.is_revolver and t <= s.terms.maturity_year}
    for s in live:
        if s.id in avail and need - draws > TOLERANCE:
            d = min(need - draws, avail[s.id][1])
            flows[s.id]['draw'] = d
            s.principal += d
            draws += d
    cash_after_draws = cash_after_mandatory + draws

    # 4a. Default remedies in the terms (RMD-1); without any, nothing here changes a number
    remedies = structure.default_remedies
    remedy = _new_remedy_record(prior_row) if remedies else None
    if remedies and _zero(max(0.0, -cash_after_draws)) > 0:
        _apply_shortfall_remedies(remedies, remedy, -cash_after_draws, live, flows,
                                  opening_principal, y)
        cash_interest, pik = total('cash_interest'), total('pik_interest')
        amort_due = total('scheduled_amortization')
        free_cash_flow = cfads - cash_interest - fees
        excess_cash_flow = free_cash_flow - amort_due
        if remedy['covered']:
            cash_after_draws = 0.0                   # exactly the missing cash was covered

    # 5. Payment default test: interest and fees before scheduled principal,
    #    each by repayment priority (operating priority, not recovery priority)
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
    maturing = [s for s in live if s.terms.maturity_year == t]
    capacity = refinancing_gap = None
    replacement_states = []
    if maturing and not payment_default:
        cash, capacity, refinancing_gap = _resolve_maturities(
            maturing, live, flows, cash, t, y, company, structure, market,
            len(scenario.path), replacement_states, remedies, remedy)
        pik = total('pik_interest')                  # an extension fee is added to principal
    maturity_default = refinancing_gap is not None and refinancing_gap > 0
    for new in replacement_states:
        flows[new.id] = dict.fromkeys(FACILITY_FLOWS, 0.0)
        flows[new.id]['funding'] = new.principal
        opening_principal[new.id] = 0.0
    states.extend(replacement_states)

    # Status
    if payment_default:
        status = default_type = PAYMENT_DEFAULT
    elif maturity_default:
        status = default_type = MATURITY_DEFAULT
    else:
        default_type = None
        status = LIQUIDITY_WARNING if minimum_cash_shortfall > 0 else PERFORMING
    default_proxy = default_type is not None

    # 10. Recovery waterfall at default (closed facilities have exited: no claim)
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

    facility_rows = [_facility_row(t, s, flows[s.id], opening_principal[s.id],
                                   recoveries.get(s.id, {}), avail.get(s.id)) for s in states]
    debt = sum(s.principal for s in states)
    undrawn = sum(max(0.0, s.commitment - s.principal)
                  for s in states if s.is_revolver and not s.closed)
    sum_rec = lambda key: (sum(r[key] for r in recoveries.values())  # noqa: E731
                           if default_proxy else None)
    sum_fac = lambda key: sum(f[key] for f in facility_rows)  # noqa: E731
    ead = sum_rec('exposure_at_default')
    recovery_value = sum_rec('recovery_value')
    lender_ead = sum_rec('lender_exposure_at_default')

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
        taxable_income=taxable_income, tax_loss_mode=company.tax_loss.mode, **nol,
        cash_taxes=taxes, cfads=cfads,
        free_cash_flow=free_cash_flow, excess_cash_flow=excess_cash_flow,
        # Principal flows
        scheduled_amortization=amort_due, amortization_paid=total('amortization_paid'),
        revolver_draw=draws, revolver_paydown=total('revolver_paydown'),
        draw_capacity=sum(a[1] for a in avail.values()),
        draws_stopped=any(a[2] for a in avail.values()),
        sweep_method=structure.sweep_method, sweep_target=sweep_target,
        mandatory_prepayment=(total('sweep_repayment')
                              if structure.sweep_method == SWEEP_EXCESS_CASH_FLOW else 0.0),
        voluntary_prepayment=(total('sweep_repayment')
                              if structure.sweep_method == SWEEP_CASH_BALANCE else 0.0),
        maturity_due=total('maturity_due'),
        maturity_funding_method=structure.maturity_funding_method if maturing else None,
        maturity_repaid_from_cash=total('maturity_repaid_from_cash'),
        refinanced_principal=total('maturity_repaid_by_refinancing'),
        replacement_funding=total('funding'),
        maturity_unpaid=total('maturity_unpaid'),
        debt_repayment=(total('amortization_paid') + total('revolver_paydown')
                        + total('sweep_repayment') + total('maturity_repaid_from_cash')),
        # Balances and ratios
        debt=debt, cash=cash, net_debt=debt - cash, undrawn_commitments=undrawn,
        available_liquidity=cash + undrawn,
        gross_leverage=debt / y.ebitda if y.ebitda > 0 else None,
        net_leverage=(debt - cash) / y.ebitda if y.ebitda > 0 else None,
        interest_coverage=(y.ebitda / (cash_interest + fees)
                           if cash_interest + fees > 0 else None),
        # Warnings and defaults (borrower level)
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
        # Our lender (investment level)
        lender_exposure=sum_fac('lender_exposure'),
        lender_amount_funded=sum_fac('lender_amount_funded'),
        lender_interest_received=sum_fac('lender_interest_received'),
        lender_principal_received=sum_fac('lender_principal_received'),
        lender_affected_by_default=bool(default_proxy and lender_ead and lender_ead > 0),
        lender_exposure_at_default=lender_ead,
        lender_recovery_value=sum_rec('lender_recovery_value'),
        lender_loss=sum_rec('lender_claim_loss'),
        lender_principal_loss=sum_rec('lender_principal_loss'),
    )
    if remedies:
        row.update(equity_contribution=remedy['equity'],
                   interest_paid_in_kind=remedy['paid_in_kind'],
                   principal_deferred=remedy['deferred'],
                   remedy_charges_capitalized=remedy['charges'],
                   maturity_extended=remedy['extended'], remedy_usage=remedy['usage'],
                   remedy_log='; '.join(remedy['log']))
    return row, facility_rows, states, cash, tax_state


def _new_remedy_record(prior_row):
    usage = dict(prior_row['remedy_usage']) if prior_row else new_usage()
    return dict(usage=usage, covered=False, equity=0.0, paid_in_kind=0.0, deferred=0.0,
                charges=0.0, extended=0.0, log=[])


def _apply_shortfall_remedies(remedies, remedy, need, live, flows, opening_principal, y):
    """Apply the remedies that cover `need` (RMD-1). Changes the facility flows and the record."""
    loans = [s for s in live if not s.is_revolver]
    plan = shortfall_plan(
        remedies, remedy['usage'], need,
        {s.id: (flows[s.id]['cash_interest'], s.terms.repayment_priority, 12) for s in loans},
        {s.id: (flows[s.id]['scheduled_amortization'], s.terms.repayment_priority, 12)
         for s in loans},
        sum(s.principal for s in live), y.ebitda)
    remedy['log'] += plan['reasons']
    if not plan['covered']:
        return
    use(remedy['usage'], plan)
    remedy.update(covered=True, equity=plan['equity'])
    for fid, x in plan['pik'].items():
        fl = flows[fid]
        premium = (x / fl['cash_interest'] * opening_principal[fid]
                   * remedies['pik_toggle']['premium'])
        fl['cash_interest'] -= x
        fl['pik_interest'] += x + premium
        remedy['paid_in_kind'] += x
        remedy['charges'] += premium
        remedy['log'].append(f'{LABELS["pik_toggle"]}: {x:.2f} of interest on {fid}')
    for fid, x in plan['deferred'].items():
        fee = x * remedies['principal_deferral']['fee_pct']
        flows[fid]['scheduled_amortization'] -= x
        flows[fid]['pik_interest'] += fee
        remedy['deferred'] += x
        remedy['charges'] += fee
        remedy['log'].append(f'{LABELS["principal_deferral"]}: {x:.2f} on {fid}')
    if plan['equity']:
        remedy['log'].append(f'{LABELS["equity_cure"]}: {plan["equity"]:.2f}')


def _resolve_maturities(maturing, live, flows, cash, t, y, company, structure, market,
                        forecast_years, replacement_states, remedies=None, remedy=None):
    """Repay maturing facilities from replacement financing and cash.

    Returns (cash, capacity dict, refinancing gap). Whether a gap exists does
    not depend on the funding method: gap = amount due - realisable
    replacement financing - cash above minimum.
    """
    due = {s.id: s.principal for s in maturing}
    total_due = sum(due.values())
    for s in maturing:
        flows[s.id]['maturity_due'] = s.principal
    capacity = refinancing_capacity(y.ebitda, y.reference_rate, market)
    non_maturing = sum(s.principal for s in live if s.terms.maturity_year != t)
    new_money = max(0.0, capacity['total_capacity'] - non_maturing)
    eligible = {s.id: (min(due[s.id], replacement_commitment(s)) if s.is_revolver else due[s.id])
                if can_be_replaced(s, market) else 0.0 for s in maturing}
    refi_max = min(new_money, sum(eligible.values()))
    excess = max(0.0, cash - company.minimum_cash)
    cash_needed = total_due - refi_max          # cash required under any method
    gap = _zero(max(0.0, cash_needed - excess))

    if gap > 0 and remedies:
        why = extension_problem(remedies, remedy['usage'], sum(s.principal for s in live), y.ebitda)
        if why is None:
            _extend(maturing, flows, t, remedies['maturity_extension'], remedy)
            return cash, capacity, 0.0
        remedy['log'].append(f'{LABELS["maturity_extension"]}: {why}')

    if gap > 0 and structure.shortfall_treatment != SHORTFALL_PARTIAL_CLOSING:
        # All-or-nothing: no refinancing or cash repayment is booked.
        for s in maturing:
            flows[s.id]['maturity_unpaid'] = s.principal
        return cash, capacity, gap

    # Cash used, by funding method (a partial closing uses all available sources)
    if gap > 0:
        cash_use = excess
    elif structure.maturity_funding_method == FUND_CASH_FIRST:
        cash_use = min(excess, total_due)
    elif structure.maturity_funding_method == FUND_SPECIFIED_CASH:
        contribution = structure.cash_contribution[t - 1]
        cash_use = min(excess, total_due, max(cash_needed, contribution))
    else:  # refinancing first
        cash_use = cash_needed
    cash_use = max(0.0, cash_use)
    prio = {s.id: s.terms.repayment_priority for s in maturing}
    # Cash goes first to amounts that cannot be refinanced, then by priority.
    cash_inel = allocate(cash_use, [(k, prio[k], due[k] - eligible[k]) for k in due])
    cash_el = allocate(cash_use - sum(cash_inel.values()),
                       [(k, prio[k], eligible[k]) for k in due])
    refi = allocate(min(refi_max, total_due - cash_use),
                    [(k, prio[k], eligible[k] - cash_el[k]) for k in due])
    cash -= cash_use
    for s in maturing:
        fl = flows[s.id]
        fl['maturity_repaid_from_cash'] = cash_inel[s.id] + cash_el[s.id]
        fl['maturity_repaid_by_refinancing'] = refi[s.id]
        s.principal = _zero(s.principal - fl['maturity_repaid_from_cash'] - refi[s.id])
        renew_revolver = s.is_revolver and can_be_replaced(s, market) and gap == 0
        if refi[s.id] > 0 or renew_revolver:
            replacement_states.append(make_replacement(s, t, refi[s.id], market, forecast_years))
        if s.principal == 0.0:
            s.closed, s.commitment = True, 0.0  # repaid in full: lenders exit
        else:
            fl['maturity_unpaid'] = s.principal  # partial closing: remaining original claim
    return cash, capacity, gap


def _extend(maturing, flows, t, extension, remedy):
    """Extend every maturing facility (RMD-1): no cash moves, the fee is added to principal."""
    remedy['usage']['extensions'] += 1
    for s in maturing:
        fee = s.principal * extension['fee_pct']
        remedy['extended'] += s.principal
        remedy['charges'] += fee
        flows[s.id]['pik_interest'] += fee
        s.principal += fee
        if s.is_revolver:                      # the capitalised fee never exceeds the commitment
            s.commitment = max(s.commitment, s.principal)
        s.terms = extended_terms(s.terms, extension, t + extension['years'])
    remedy['log'].append(f'{LABELS["maturity_extension"]}: {remedy["extended"]:.2f} extended '
                         f'{extension["years"]} year(s)')


def _facility_row(t, s, fl, opening, rec, avail=None):
    share = s.terms.lender_share
    interest_paid = fl['cash_interest'] + fl['commitment_fee'] - fl['unpaid_interest']
    principal_received = sum(fl[k] for k in PRINCIPAL_RECEIVED)
    funded = fl['draw'] + fl['funding']
    return dict(
        year=t, facility_id=s.id, facility_type=s.terms.type, label=s.terms.label,
        replaces=s.terms.replaces, created_year=s.terms.created_year,
        repayment_priority=s.terms.repayment_priority,
        recovery_priority=s.terms.recovery_priority, lender_share=share,
        cash_spread=s.terms.cash_spread, maturity_year=s.terms.maturity_year,
        opening_principal=opening, **fl,
        availability_type=s.terms.availability.type if s.is_revolver else None,
        borrowing_limit=avail[0] if avail else None,
        draw_capacity=avail[1] if avail else None,
        draws_stopped=avail[2] if avail else None,
        closing_principal=s.principal, commitment=s.commitment, closed=s.closed,
        lender_exposure=s.principal * share,
        lender_amount_funded=funded * share,
        lender_interest_received=interest_paid * share,
        lender_principal_received=principal_received * share,
        exposure_at_default=rec.get('exposure_at_default'),
        recovery_value=rec.get('recovery_value'), recovery=rec.get('recovery'),
        lgd=rec.get('lgd'), claim_loss=rec.get('claim_loss'),
        principal_loss=rec.get('principal_loss'),
        lender_exposure_at_default=rec.get('lender_exposure_at_default'),
        lender_recovery_value=rec.get('lender_recovery_value'),
        lender_claim_loss=rec.get('lender_claim_loss'),
        lender_principal_loss=rec.get('lender_principal_loss'))
