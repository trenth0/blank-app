"""Structured model inputs, organised in the three independent layers of
PRODUCT_VISION.md:

Layer A - operating forecast and external economic assumptions
    CompanyStart      opening revenue, cash, the minimum operating cash and the
                      tax-loss carryforward settings (F1, credit_engine/taxes.py)
    PathYear          one year of the analyst's operating forecast plus the
                      reference interest rate for that year
    RefinancingMarket market conditions for refinancing at maturity
    RecoveryAssumptions valuation assumptions used if a default occurs

Layer B - negotiable financing terms
    FacilityTerms     one debt facility (term loan or revolver)
    FinancingStructure the facilities plus cash sweep / cash management terms

Layer C - covenant and intervention policies: not implemented in V0.3.

A single operating path (list of PathYear) can be run through any number of
FinancingStructure objects without modification; nothing in Layer B changes
Layer A. All objects are immutable. Currency is USD millions; rates are
decimals.
"""
from dataclasses import dataclass, field

from .availability import FULL, build_availability
from .remedies import normalized as normalized_remedies
from .taxes import LEGACY, build_tax_loss

# Facility types
TERM_LOAN = 'term_loan'
REVOLVER = 'revolver'

# Cash sweep methods
SWEEP_EXCESS_CASH_FLOW = 'excess_cash_flow'
SWEEP_CASH_BALANCE = 'cash_balance'
SWEEP_NONE = 'none'

# Maturity funding methods (decision Q1)
FUND_REFINANCING_FIRST = 'refinancing_first'
FUND_CASH_FIRST = 'cash_first'
FUND_SPECIFIED_CASH = 'specified_cash'

# Treatment of a maturity that cannot be fully resolved (decision Q5)
CLOSING_FROM_CASH, CLOSING_FROM_SOURCES = 'opening_cash', 'sources_and_uses'
SHORTFALL_ALL_OR_NOTHING = 'all_or_nothing'
SHORTFALL_PARTIAL_CLOSING = 'partial_closing'

# Recovery valuation methods
RECOVERY_DEFAULT_YEAR_EBITDA = 'default_year_ebitda'
RECOVERY_NORMALIZED_EBITDA = 'normalized_ebitda'


# ---------------------------------------------------------------- Layer A
@dataclass(frozen=True)
class CompanyStart:
    opening_revenue: float
    opening_cash: float
    minimum_cash: float  # operating liquidity the borrower must keep
    tax_loss: object = LEGACY  # taxes.TaxLossSettings (F1); legacy = no carryforward


@dataclass(frozen=True)
class PathYear:
    """One forecast year: operating results plus the market reference rate."""
    year: int
    revenue: float
    ebitda: float
    other_operating_cash_costs: float  # cash costs below EBITDA (tax deductible)
    tax_d_and_a: float
    maintenance_capex: float
    growth_capex_planned: float
    growth_capex: float                # after any analyst-defined reduction
    working_capital_investment: float  # positive = cash used
    cash_tax_rate: float
    reference_rate: float              # e.g. SOFR; external, not borrower-specific


@dataclass(frozen=True)
class RefinancingMarket:
    max_leverage: float            # total debt / EBITDA lenders will accept
    min_interest_coverage: float   # EBITDA / interest; 0 = no coverage constraint
    spread: float                  # spread over reference rate on refinanced debt
    term_years: int                # maturity extension on refinanced debt
    available: bool                # analyst view: is refinancing market open?


@dataclass(frozen=True)
class RecoveryAssumptions:
    method: str                    # default_year_ebitda | normalized_ebitda
    multiple: float                # enterprise value / EBITDA
    normalized_ebitda: float       # used only by normalized_ebitda method
    restructuring_cost_pct: float  # deducted from enterprise value
    priority_claims: float         # USD m paid before any debt facility


@dataclass(frozen=True)
class Scenario:
    name: str
    path: tuple                    # tuple of PathYear
    market: RefinancingMarket
    recovery: RecoveryAssumptions


# ---------------------------------------------------------------- Layer B
@dataclass(frozen=True)
class ReplacementTerms:
    """Analyst assumptions for the facility that replaces this one at maturity.

    Term loans: replacement is priced at the scenario's market refinancing
    spread and term. Revolvers: replaced (renewed) ONLY if `renew` is true and
    the refinancing market is open; commitment, spread, fee and term default to
    the original commitment and fee and the market spread and term.
    `lender_share` is our lender's participation in the replacement, a new
    investment; default 0 = our lender exits when repaid.
    """
    lender_share: float = 0.0
    renew: bool = False                  # revolvers only
    commitment: float = None             # revolvers only
    spread: float = None                 # revolvers only
    commitment_fee: float = None         # revolvers only
    term_years: int = None               # revolvers only


@dataclass(frozen=True)
class FacilityTerms:
    id: str
    type: str                      # term_loan | revolver
    opening_principal: float       # funded amount at year 0
    commitment: float              # revolver limit; equals opening principal for term loans
    cash_spread: float
    rate_floor: float              # floor on the reference rate
    pik_rate: float                # interest added to principal instead of paid
    amortization_pct: tuple        # per forecast year, % of opening principal
    maturity_year: int             # may be after the forecast horizon
    commitment_fee: float          # on undrawn revolver commitment
    repayment_priority: int        # 1 = paid / swept first
    recovery_priority: int         # 1 = most senior in a default
    lender_share: float            # our lender's share of the facility (0-1)
    sweep_eligible: bool
    label: str = ''
    replacement: ReplacementTerms = ReplacementTerms()
    replaces: str = ''                   # id of the facility this one refinanced
    created_year: int = 0                # 0 = in place at the start of the forecast
    availability: object = FULL          # revolvers: availability.Availability (F2)
    oid_pct: float = 0.0                 # term loans: discount to par at closing (FEE-1)
    upfront_fee_pct: float = 0.0         # paid to lenders at closing: % of principal, or of
                                         # commitment for a revolver (FEE-1)


@dataclass(frozen=True)
class FinancingStructure:
    facilities: tuple              # tuple of FacilityTerms
    sweep_method: str
    sweep_pct: float
    repay_revolver_from_excess_cash: bool
    maturity_funding_method: str = FUND_REFINANCING_FIRST
    cash_contribution: tuple = ()        # per year, for specified_cash
    shortfall_treatment: str = SHORTFALL_ALL_OR_NOTHING
    closing_costs_paid_from: str = CLOSING_FROM_CASH   # see closing.py
    default_remedies: dict = field(default_factory=dict)   # see remedies.py; empty = none


# ---------------------------------------------------------------- builders
def _by_year(value, years):
    """A constant applies to every year; a list gives one value per year."""
    return tuple(value) if isinstance(value, list) else (value,) * years


def build_company(a):
    return company_from_block(a['company'])


def company_from_block(c):
    """CompanyStart from a validated company block. An absent tax-loss block
    means legacy (no carryforward); nothing is inserted into the stored block."""
    return CompanyStart(c['opening_revenue'], c['opening_cash'], c['minimum_cash'],
                        build_tax_loss(c.get('tax_loss_carryforward')))


OPTIONAL_OPERATING = {'growth_capex_reduction_pct': 0.0, 'other_operating_cash_costs': 0.0}
OPERATING_SERIES = ('revenue_growth', 'ebitda_margin', 'maintenance_capex_pct',
                    'growth_capex_pct', 'growth_capex_reduction_pct',
                    'working_capital_pct_incremental_revenue', 'other_operating_cash_costs',
                    'cash_tax_rate', 'tax_da_pct')


def _operating_series(a, scenario):
    years = a['forecast_years']
    op = scenario['operating']
    return {k: _by_year(op.get(k, OPTIONAL_OPERATING.get(k)), years) for k in OPERATING_SERIES}


def anchor_series(a, scenario):
    """The analyst's year-by-year anchors: expected revenue levels (from opening
    revenue and the growth inputs), EBITDA margins and reference rates."""
    series = _operating_series(a, scenario)
    revenues, revenue = [], a['company']['opening_revenue']
    for g in series['revenue_growth']:
        revenue = revenue * (1 + g)
        revenues.append(revenue)
    return dict(revenue=tuple(revenues), ebitda_margin=series['ebitda_margin'],
                reference_rate=_by_year(scenario['market']['reference_rate'], a['forecast_years']))


def build_path_from_levels(a, scenario, revenues, margins, reference_rates):
    """Operating/market path from revenue LEVELS, margins and reference rates.

    All other operating lines (capex, working capital, tax D&A, other costs,
    tax rate) are derived exactly as in the deterministic engine. Used both by
    the deterministic forecast and by stochastic paths (V04-PATHS).
    """
    series = _operating_series(a, scenario)
    path = []
    previous = a['company']['opening_revenue']
    for i, (revenue, margin, rate) in enumerate(zip(revenues, margins, reference_rates)):
        planned = revenue * series['growth_capex_pct'][i]
        path.append(PathYear(
            year=i + 1, revenue=revenue, ebitda=revenue * margin,
            other_operating_cash_costs=series['other_operating_cash_costs'][i],
            tax_d_and_a=revenue * series['tax_da_pct'][i],
            maintenance_capex=revenue * series['maintenance_capex_pct'][i],
            growth_capex_planned=planned,
            growth_capex=planned * (1 - series['growth_capex_reduction_pct'][i]),
            working_capital_investment=(revenue - previous)
            * series['working_capital_pct_incremental_revenue'][i],
            cash_tax_rate=series['cash_tax_rate'][i], reference_rate=rate))
        previous = revenue
    return tuple(path)


def build_operating_path(a, scenario):
    """Analyst-anchored deterministic path from (constant or yearly) inputs."""
    anchors = anchor_series(a, scenario)
    return build_path_from_levels(a, scenario, anchors['revenue'], anchors['ebitda_margin'],
                                  anchors['reference_rate'])


def build_market(scenario):
    r = scenario['market']['refinancing']
    return RefinancingMarket(r['max_leverage'], r['min_interest_coverage'], r['spread'],
                             r['term_years'], r['available'])


def build_recovery(scenario):
    r = scenario['recovery']
    return RecoveryAssumptions(r['method'], r['multiple'], r.get('normalized_ebitda', 0.0),
                               r['restructuring_cost_pct'], r.get('priority_claims', 0.0))


def build_scenario(a, name):
    s = a['scenarios'][name]
    return Scenario(name, build_operating_path(a, s), build_market(s), build_recovery(s))


def build_financing(financing, forecast_years):
    facilities = []
    for f in financing['facilities']:
        is_revolver = f['type'] == REVOLVER
        facilities.append(FacilityTerms(
            id=f['id'], type=f['type'], opening_principal=f['opening_principal'],
            commitment=f['commitment'] if is_revolver else f['opening_principal'],
            cash_spread=f['cash_spread'], rate_floor=f.get('rate_floor', 0.0),
            pik_rate=f.get('pik_rate', 0.0),
            amortization_pct=_by_year(f.get('amortization_pct', 0.0), forecast_years),
            maturity_year=f['maturity_year'], commitment_fee=f.get('commitment_fee', 0.0),
            repayment_priority=f['repayment_priority'],
            recovery_priority=f['recovery_priority'], lender_share=f['lender_share'],
            sweep_eligible=f.get('sweep_eligible', True), label=f.get('label', ''),
            replacement=ReplacementTerms(**f.get('replacement', {})),
            availability=build_availability(f.get('availability'), forecast_years),
            oid_pct=f.get('oid_pct', 0.0), upfront_fee_pct=f.get('upfront_fee_pct', 0.0)))
    sweep = financing['cash_sweep']
    funding = financing.get('maturity_funding', {})
    return FinancingStructure(
        facilities=tuple(facilities), sweep_method=sweep['method'],
        sweep_pct=sweep.get('pct', 0.0),
        repay_revolver_from_excess_cash=financing.get('repay_revolver_from_excess_cash', True),
        maturity_funding_method=funding.get('method', FUND_REFINANCING_FIRST),
        cash_contribution=_by_year(funding.get('cash_contribution', 0.0), forecast_years),
        shortfall_treatment=financing.get('maturity_shortfall_treatment',
                                          SHORTFALL_ALL_OR_NOTHING),
        closing_costs_paid_from=financing.get('closing_costs_paid_from', CLOSING_FROM_CASH),
        default_remedies=(normalized_remedies(financing['default_remedies'])
                          if financing.get('default_remedies') else {}))
