"""Shared operating forecast (layer A) for both financing structures.

The analyst forecast is a plain JSON-able dict. ``build_assumptions`` converts it, with a
financing block, into the backend's V0.3 assumptions format and validates it with the
backend's own validator. Displayed operating figures come from the backend's operating
projection (``credit_engine.inputs.build_scenario``); nothing is recomputed here except the
labelled sum "pre-tax, pre-financing operating cash flow" of backend line items.

Units: money in USD millions; rates, margins and percentages are DECIMALS (0.25 = 25%).
"""
import copy
import datetime as _dt
import json
from pathlib import Path

from credit_engine import AssumptionError, prepare_assumptions
from credit_engine.economics import economic_inputs_fingerprint
from credit_engine.inputs import build_scenario

SCENARIO = 'analyst_case'
REPO = Path(__file__).resolve().parent.parent

# yearly operating fields: (key, label, unit)
YEAR_FIELDS = (
    ('revenue_growth', 'Revenue growth', 'decimal'),
    ('ebitda_margin', 'EBITDA margin', 'decimal'),
    ('maintenance_capex_pct', 'Maintenance capex (% revenue)', 'decimal'),
    ('growth_capex_pct', 'Growth capex (% revenue)', 'decimal'),
    ('growth_capex_reduction_pct', 'Growth capex reduction', 'decimal'),
    ('working_capital_pct_incremental_revenue', 'Working capital (% incremental revenue)',
     'decimal'),
    ('other_operating_cash_costs', 'Other operating cash costs', 'USD m'),
    ('cash_tax_rate', 'Cash tax rate', 'decimal'),
    ('tax_da_pct', 'Tax D&A (% revenue)', 'decimal'),
    ('reference_rate', 'Reference rate (anchor)', 'decimal'),
)
OPERATING_KEYS = tuple(k for k, _, _ in YEAR_FIELDS if k != 'reference_rate')


class ForecastError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('forecast inputs are not valid:\n  - ' + '\n  - '.join(self.problems))


def synthetic_example(horizon_years=5):
    """The shipped synthetic borrower (assumptions.json, 'downside' operating case),
    truncated to `horizon_years`. Labelled as the synthetic example."""
    a = json.loads((REPO / 'assumptions.json').read_text())
    s = a['scenarios']['downside']
    n = horizon_years
    op = s['operating']

    def yearly(v, i):
        return v[i] if isinstance(v, list) else v
    years = []
    for i in range(n):
        row = {k: yearly(op[k], i) for k in OPERATING_KEYS}
        row['reference_rate'] = yearly(s['market']['reference_rate'], i)
        years.append(row)
    return dict(
        source='synthetic_example', borrower=a['borrower'], closing_date='2027-01-01',
        horizon_years=n,
        company=dict(opening_revenue=a['company']['opening_revenue'],
                     opening_cash=a['company']['opening_cash'],
                     minimum_cash=a['company']['minimum_cash'],
                     tax_loss=dict(mode='legacy_none')),
        years=years,
        refinancing=dict(s['market']['refinancing']),
        recovery=dict(method='default_year_ebitda', multiple=6.5, normalized_ebitda=0.0,
                      restructuring_cost_pct=0.05, priority_claims=2.0),
        history=[dict(start=f'2026-{m:02d}-01',
                      end=f'2026-{m + 3:02d}-01' if m < 10 else '2027-01-01',
                      value=7.0, availability_date='2027-01-01') for m in (1, 4, 7, 10)])


def blank_forecast(horizon_years=5, closing_date='2027-01-01'):
    """An EMPTY forecast for a different deal: every value missing (None), nothing filled
    from the synthetic borrower. build_assumptions refuses it until completed."""
    return dict(source='analyst', borrower='', closing_date=closing_date,
                horizon_years=horizon_years,
                company=dict(opening_revenue=None, opening_cash=None, minimum_cash=None,
                             tax_loss=dict(mode='legacy_none')),
                years=[{k: None for k, _, _ in YEAR_FIELDS} for _ in range(horizon_years)],
                refinancing=dict(max_leverage=None, min_interest_coverage=None, spread=None,
                                 term_years=None, available=None),
                recovery=dict(method=None, multiple=None, normalized_ebitda=0.0,
                              restructuring_cost_pct=None, priority_claims=None),
                history=[])


def resize(forecast, horizon_years):
    """Change the horizon: extra years are added EMPTY (None), never copied silently."""
    f = copy.deepcopy(forecast)
    rows = f['years'][:horizon_years]
    while len(rows) < horizon_years:
        rows.append({k: None for k, _, _ in YEAR_FIELDS})
    f['years'] = rows
    f['horizon_years'] = horizon_years
    return f


def missing_fields(forecast):
    """Every missing (None/blank) required input, by name. Missing is not zero."""
    out = []
    if not str(forecast.get('borrower') or '').strip():
        out.append('borrower name')
    for k in ('opening_revenue', 'opening_cash', 'minimum_cash'):
        if forecast['company'].get(k) is None:
            out.append(f'company {k}')
    for i, row in enumerate(forecast['years']):
        for k, label, _ in YEAR_FIELDS:
            if row.get(k) is None:
                out.append(f'year {i + 1} {label}')
    for k, v in forecast['refinancing'].items():
        if v is None:
            out.append(f'refinancing {k}')
    r = forecast['recovery']
    for k in ('method', 'multiple', 'restructuring_cost_pct', 'priority_claims'):
        if r.get(k) is None:
            out.append(f'recovery {k}')
    if r.get('method') == 'normalized_ebitda' and not r.get('normalized_ebitda'):
        out.append('recovery normalized_ebitda')
    return out


def tax_block(forecast):
    t = dict(forecast['company'].get('tax_loss') or dict(mode='legacy_none'))
    return {k: v for k, v in t.items() if v is not None}


def build_assumptions(forecast, financing):
    """Backend V0.3 assumptions (validated by credit_engine). Raises ForecastError."""
    miss = missing_fields(forecast)
    if miss:
        raise ForecastError([f'missing: {m}' for m in miss])
    n = int(forecast['horizon_years'])
    if len(forecast['years']) != n:
        raise ForecastError([f'{len(forecast["years"])} forecast years for a {n}-year horizon'])
    ys = forecast['years']
    operating = {k: [float(y[k]) for y in ys] for k in OPERATING_KEYS}
    rec = forecast['recovery']
    recovery = dict(method=rec['method'], multiple=float(rec['multiple']),
                    restructuring_cost_pct=float(rec['restructuring_cost_pct']),
                    priority_claims=float(rec['priority_claims']))
    if rec['method'] == 'normalized_ebitda':
        recovery['normalized_ebitda'] = float(rec['normalized_ebitda'])
    company = {k: float(forecast['company'][k])
               for k in ('opening_revenue', 'opening_cash', 'minimum_cash')}
    company['tax_loss_carryforward'] = tax_block(forecast)
    a = dict(schema_version='0.3', borrower=str(forecast['borrower']), forecast_years=n,
             company=company, financing=copy.deepcopy(financing),
             scenarios={SCENARIO: dict(
                 operating=operating,
                 market=dict(reference_rate=[float(y['reference_rate']) for y in ys],
                             refinancing=dict(forecast['refinancing'])),
                 recovery=recovery)})
    try:
        return prepare_assumptions(a)
    except AssumptionError as e:
        raise ForecastError(getattr(e, 'errors', None) or [str(e)]) from None


def economic_fingerprint(assumptions):
    """The backend's economic-input fingerprint (excludes financing)."""
    return economic_inputs_fingerprint(assumptions['forecast_years'], assumptions['company'],
                                       assumptions['scenarios'][SCENARIO])


def operating_table(assumptions):
    """Backend-derived annual operating projection of the analyst anchor case (one dict per
    year). 'operating_cash_flow_pre_tax' is labelled as the sum of backend line items."""
    s = build_scenario(assumptions, SCENARIO)
    rows = []
    for y in s.path:
        capex = y.maintenance_capex + y.growth_capex
        rows.append(dict(
            year=y.year, revenue=y.revenue, ebitda=y.ebitda,
            ebitda_margin=(y.ebitda / y.revenue) if y.revenue else None,
            other_operating_cash_costs=y.other_operating_cash_costs,
            maintenance_capex=y.maintenance_capex, growth_capex=y.growth_capex,
            capex=capex, working_capital_investment=y.working_capital_investment,
            operating_cash_flow_pre_tax=(y.ebitda - y.other_operating_cash_costs - capex
                                         - y.working_capital_investment),
            reference_rate=y.reference_rate))
    return rows


def horizon_end(forecast):
    d = _dt.date.fromisoformat(forecast['closing_date'])
    return d.replace(year=d.year + int(forecast['horizon_years'])).isoformat()
