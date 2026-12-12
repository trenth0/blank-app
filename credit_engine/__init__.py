"""Private credit underwriting engine (V0.2, deterministic).

Typical use:

    from credit_engine import load_assumptions, forecast
    a = load_assumptions('assumptions.json')
    rows = forecast(a, a['scenarios']['base'])
"""
import json
from pathlib import Path

from .inputs import (FinancingTerms, PathYear, ValuationTerms, build_financing_terms,
                     build_operating_path, build_valuation_terms)
from .reconciliation import reconciliation_errors
from .recovery import recovery_at_default
from .validation import AssumptionError, assumption_warnings, validate_assumptions
from .waterfall import (DEFAULT_STATUSES, LIQUIDITY_WARNING, MATURITY_DEFAULT,
                        PAYMENT_DEFAULT, PERFORMING, run_waterfall)

MODEL_VERSION = '0.2'


def load_assumptions(path):
    """Read and validate an assumptions JSON file."""
    try:
        a = json.loads(Path(path).read_text())
    except json.JSONDecodeError as exc:
        raise AssumptionError([f'{path} is not valid JSON: {exc}']) from exc
    validate_assumptions(a)
    return a


def forecast(a, scenario):
    """Validate inputs, then run one scenario. Returns a list of annual rows."""
    validate_assumptions(a)
    return run_waterfall(build_operating_path(a, scenario), build_financing_terms(a),
                         build_valuation_terms(a, scenario))


def summarize(rows):
    """Headline results for one scenario path."""
    last = rows[-1]
    warning_years = [r['year'] for r in rows if r['minimum_cash_shortfall'] > 0]
    return dict(
        status=last['status'], default_type=last['default_type'],
        default_year=last['year'] if last['default_proxy'] else None,
        last_year=last['year'], ending_debt=last['debt'], ending_cash=last['cash'],
        minimum_cash_warning_years=warning_years,
        default_proxy=last['default_proxy'], funding_gap=last['funding_gap'],
        refinancing_gap=last['refinancing_gap'],
        exposure_at_default=last['exposure_at_default'], recovery=last['recovery'],
        lgd=last['lgd'], lender_loss=last['lender_loss'],
    )
