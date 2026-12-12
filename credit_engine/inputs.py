"""Structured model inputs.

The engine keeps three kinds of input separate, because future versions will
vary them independently (see PRODUCT_VISION.md):

* PathYear        - one year of the borrower's operating and market path
                    (revenue, EBITDA, capex, SOFR...). Today this is built
                    deterministically from flat scenario assumptions; later a
                    seeded stochastic generator can produce the same objects.
* FinancingTerms  - the debt structure being tested (debt amount, spread,
                    revolver, cash sweep...). Swapping terms must not change
                    the operating path.
* ValuationTerms  - how refinancing capacity and recovery are estimated.

All currency figures are USD millions; all rates are decimals.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class PathYear:
    year: int
    revenue: float
    ebitda: float
    d_and_a: float
    capex: float
    working_capital_investment: float  # positive = cash used, negative = cash released
    cash_tax_rate: float
    sofr: float


@dataclass(frozen=True)
class FinancingTerms:
    opening_term_debt: float
    opening_revolver: float
    opening_cash: float
    minimum_cash: float
    revolver_limit: float
    spread: float           # same margin over SOFR for term loan and revolver
    sofr_floor: float       # 0.0 = interest base rate never below 0%
    cash_sweep_pct: float   # share of cash above minimum_cash used to repay debt each year
    maturity_year: int      # all facilities due at the end of this year


@dataclass(frozen=True)
class ValuationTerms:
    refinance_leverage: float   # lenders refinance up to this multiple of EBITDA
    recovery_multiple: float    # enterprise value = EBITDA x this multiple
    recovery_ev_haircut: float  # e.g. 0.05 = 5% deducted for distress/sale costs


def build_operating_path(a, scenario):
    """Deterministic operating path: flat growth and margin every year."""
    path = []
    revenue = a['opening_revenue']
    for year in range(1, a['years'] + 1):
        previous_revenue = revenue
        revenue = previous_revenue * (1 + scenario['growth'])
        path.append(PathYear(
            year=year,
            revenue=revenue,
            ebitda=revenue * scenario['margin'],
            d_and_a=revenue * a['da_pct'],
            capex=revenue * a['capex_pct'],
            working_capital_investment=(revenue - previous_revenue)
            * a['working_capital_pct_incremental_revenue'],
            cash_tax_rate=a['cash_tax_rate'],
            sofr=scenario['sofr'],
        ))
    return path


def build_financing_terms(a):
    return FinancingTerms(
        opening_term_debt=a['opening_debt'],
        opening_revolver=0.0,
        opening_cash=a['opening_cash'],
        minimum_cash=a['minimum_cash'],
        revolver_limit=a['revolver_limit'],
        spread=a['spread'],
        sofr_floor=0.0,
        cash_sweep_pct=a['cash_sweep_pct'],
        maturity_year=a['years'],  # V0.2 convention: maturity = last forecast year
    )


def build_valuation_terms(a, scenario):
    return ValuationTerms(
        refinance_leverage=scenario['refinance_leverage'],
        recovery_multiple=scenario['recovery_multiple'],
        recovery_ev_haircut=a['recovery_ev_haircut'],
    )
