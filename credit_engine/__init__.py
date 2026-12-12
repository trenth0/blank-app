"""Private credit underwriting engine (V0.3, deterministic).

Typical use:

    from credit_engine import load_assumptions, forecast
    a = load_assumptions('assumptions.json')
    result = forecast(a, 'base')              # ModelResult
    result.rows                               # consolidated, one dict per year
    result.facility_rows                      # one dict per facility per year

To test another financing structure on the identical operating forecast:

    result_b = forecast(a, 'base', financing=other_financing_dict)
"""
import json
from pathlib import Path

from .inputs import (CompanyStart, FacilityTerms, FinancingStructure, PathYear,
                     RecoveryAssumptions, RefinancingMarket, Scenario, build_company,
                     build_financing, build_operating_path, build_scenario)
from .legacy import is_legacy, upgrade_v02
from .reconciliation import reconciliation_errors
from .validation import (AssumptionError, assumption_warnings, validate_assumptions,
                         validate_financing)
from .waterfall import (DEFAULT_STATUSES, LIQUIDITY_WARNING, MATURITY_DEFAULT,
                        PAYMENT_DEFAULT, PERFORMING, ModelResult, run_structure)

MODEL_VERSION = '0.3'


def prepare_assumptions(a):
    """Validate a V0.3 dict, or validate and upgrade a V0.2 dict. Returns V0.3."""
    if is_legacy(a):
        a = upgrade_v02(a)
    validate_assumptions(a)
    return a


def load_assumptions(path):
    """Read, validate (and if needed upgrade) an assumptions JSON file."""
    try:
        a = json.loads(Path(path).read_text())
    except json.JSONDecodeError as exc:
        raise AssumptionError([f'{path} is not valid JSON: {exc}']) from exc
    return prepare_assumptions(a)


def forecast(a, scenario_name, financing=None):
    """Run one scenario through the file's financing structure, or through
    `financing` (a financing dict) if given. The operating forecast is
    identical either way."""
    a = prepare_assumptions(a)
    financing = a['financing'] if financing is None else financing
    validate_financing(financing, a['forecast_years'])
    return run_structure(build_scenario(a, scenario_name), build_company(a),
                         build_financing(financing, a['forecast_years']))


def check_result(a, result, financing=None):
    """Reconciliation errors for a result (empty list = reconciles)."""
    a = prepare_assumptions(a)
    financing = a['financing'] if financing is None else financing
    return reconciliation_errors(result, build_company(a),
                                 build_financing(financing, a['forecast_years']))


def lender_investment_status(result):
    """Our lender's position, distinct from the borrower's status.

    no_position  - the lender never held any facility
    repaid       - every facility the lender held was repaid; it has exited
    outstanding  - the lender still holds exposure and the borrower has not defaulted
    defaulted    - the borrower defaulted while the lender still had exposure
    A borrower default after the lender has exited does not affect the lender.
    """
    held = [f for f in result.facility_rows if f['lender_share'] > 0]
    if not held:
        return 'no_position'
    last = result.rows[-1]
    if last['lender_affected_by_default']:
        return 'defaulted'
    return 'outstanding' if last['lender_exposure'] > 0 else 'repaid'


def summarize(result):
    """Headline results for one scenario path, with per-facility detail."""
    rows = result.rows
    last = rows[-1]
    final_facilities = [f for f in result.facility_rows if f['year'] == last['year']]
    facilities = {}
    for f in final_facilities:
        entry = dict(closing_principal=f['closing_principal'], maturity_year=f['maturity_year'],
                     replaces=f['replaces'] or None, created_year=f['created_year'] or None,
                     closed=f['closed'], lender_share=f['lender_share'],
                     lender_exposure=f['lender_exposure'])
        if last['default_proxy']:
            entry.update({k: f[k] for k in (
                'exposure_at_default', 'recovery', 'lgd', 'claim_loss', 'principal_loss',
                'lender_exposure_at_default', 'lender_claim_loss', 'lender_principal_loss')})
        facilities[f['facility_id']] = entry
    lender_flows = {k: sum(r[k] for r in rows) for k in (
        'lender_amount_funded', 'lender_interest_received', 'lender_principal_received')}
    return dict(
        status=last['status'], default_type=last['default_type'],
        default_year=last['year'] if last['default_proxy'] else None,
        last_year=last['year'], ending_debt=last['debt'], ending_cash=last['cash'],
        minimum_cash_warning_years=[r['year'] for r in rows if r['minimum_cash_shortfall'] > 0],
        refinancing_years=[r['year'] for r in rows if r['refinanced_principal'] > 0],
        funding_gap=last['funding_gap'], refinancing_gap=last['refinancing_gap'],
        exposure_at_default=last['exposure_at_default'], recovery=last['recovery'],
        lgd=last['lgd'], claim_loss=last['claim_loss'],
        lender_investment_status=lender_investment_status(result),
        lender_exposure_at_default=last['lender_exposure_at_default'],
        lender_loss=last['lender_loss'],
        lender_cash_flows_after_year_0=lender_flows,
        facilities=facilities,
    )
