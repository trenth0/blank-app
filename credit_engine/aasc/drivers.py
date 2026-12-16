"""Driver registry for analyst forecasts.

The CANONICAL operating drivers are exactly the production workspace's yearly operating
fields (``workspace.forecast.YEAR_FIELDS``; a test asserts equality) with the same keys and
units, so an analyst forecast never creates a second, incompatible representation of an
existing input. Drivers that the production engine does not take as inputs are EXTENSION
drivers (``engine_key`` is None): they can be recorded and previewed but are not mapped into
any production calculation in Tranche I. DERIVED drivers are outputs of primitives; they can
be recorded for reconciliation but are never independently calibrated (no double counting of
uncertainty).

Fields: unit ('decimal' = a fraction, 0.25 = 25%; 'usd_m' = USD millions), classification,
adverse direction ('lower' / 'higher' = which NUMERICAL direction is adverse for credit;
'analyst_defined' = context dependent, no default proposal), theoretical bounds, and the
preview class: 'unbounded' (the piecewise-normal preview applies; any probability beyond a
theoretical bound is reported) or 'bounded' (a strict economic domain; the unbounded preview
is REFUSED until a bounded treatment exists, planned AASC-05).
"""

UNITS = {'decimal': 'decimal fraction (0.25 = 25%)', 'usd_m': 'USD millions'}


def _d(id_, name, definition, unit, cls, adverse, lo, hi, preview, engine_key=None,
       derived_from=(), note=''):
    return id_, dict(id=id_, name=name, definition=definition, unit=unit,
                     currency='USD' if unit == 'usd_m' else None, classification=cls,
                     adverse_direction=adverse, lower_bound=lo, upper_bound=hi,
                     preview_class=preview, engine_key=engine_key,
                     production_mapped=engine_key is not None,
                     derived_from=tuple(derived_from), note=note)


DRIVERS = dict([
    # ---- canonical operating drivers (production keys) -------------------------------
    _d('revenue_growth', 'Revenue growth', 'Year-over-year change in revenue.', 'decimal',
       'primitive', 'lower', -1.0, None, 'unbounded', 'revenue_growth',
       note='Revenue cannot fall by more than 100%: that theoretical floor is reported, not '
            'enforced, by the preview.'),
    _d('ebitda_margin', 'EBITDA margin', 'EBITDA as a fraction of revenue.', 'decimal',
       'primitive', 'lower', None, 1.0, 'unbounded', 'ebitda_margin',
       note='May be negative; a margin above 100% is impossible and is reported, not '
            'enforced, by the preview.'),
    _d('maintenance_capex_pct', 'Maintenance capex (% revenue)',
       'Maintenance capital expenditure as a fraction of revenue.', 'decimal', 'primitive',
       'higher', 0.0, 1.0, 'bounded', 'maintenance_capex_pct'),
    _d('growth_capex_pct', 'Growth capex (% revenue)',
       'Growth capital expenditure as a fraction of revenue.', 'decimal', 'primitive',
       'higher', 0.0, 1.0, 'bounded', 'growth_capex_pct'),
    _d('growth_capex_reduction_pct', 'Growth capex reduction',
       'Fraction by which growth capex can be reduced.', 'decimal', 'primitive',
       'analyst_defined', 0.0, 1.0, 'bounded', 'growth_capex_reduction_pct'),
    _d('working_capital_pct_incremental_revenue', 'Working capital (% incremental revenue)',
       'Working-capital investment as a fraction of the revenue increase.', 'decimal',
       'primitive', 'higher', None, None, 'unbounded',
       'working_capital_pct_incremental_revenue'),
    _d('other_operating_cash_costs', 'Other operating cash costs',
       'Operating cash costs outside the EBITDA margin (operating expenses outside margin).',
       'usd_m', 'primitive', 'higher', 0.0, None, 'bounded', 'other_operating_cash_costs'),
    _d('cash_tax_rate', 'Cash tax rate', 'Cash taxes as a fraction of taxable income.',
       'decimal', 'primitive', 'higher', 0.0, 1.0, 'bounded', 'cash_tax_rate'),
    _d('tax_da_pct', 'Tax D&A (% revenue)', 'Tax depreciation and amortisation as a fraction '
       'of revenue.', 'decimal', 'primitive', 'analyst_defined', 0.0, 1.0, 'bounded',
       'tax_da_pct'),
    _d('reference_rate', 'Reference rate (benchmark interest rate)',
       'Benchmark interest rate anchor.', 'decimal', 'primitive', 'higher', None, None,
       'unbounded', 'reference_rate', note='May be negative.'),
    # ---- extension drivers (recorded and previewed; not mapped into production) --------
    _d('customer_retention', 'Customer (gross revenue) retention',
       'Share of opening recurring revenue retained.', 'decimal', 'primitive', 'lower', 0.0,
       1.0, 'bounded', note='Extension driver: not a production input in Tranche I.'),
    _d('new_bookings', 'New bookings', 'New recurring bookings in the period.', 'usd_m',
       'primitive', 'lower', 0.0, None, 'bounded',
       note='Extension driver: not a production input in Tranche I.'),
    _d('pricing_change', 'Pricing change', 'Net change in realised price.', 'decimal',
       'primitive', 'lower', -1.0, None, 'unbounded',
       note='Extension driver: not a production input in Tranche I.'),
    # ---- derived outputs (recorded for reconciliation; never independently calibrated) --
    _d('revenue', 'Revenue (derived)', 'Revenue level implied by opening revenue and growth.',
       'usd_m', 'derived', 'lower', 0.0, None, 'bounded', derived_from=('revenue_growth',),
       note='Derived: do not shock independently of revenue growth.'),
    _d('ebitda', 'EBITDA (derived)', 'EBITDA implied by revenue and margin.', 'usd_m',
       'derived', 'lower', None, None, 'unbounded',
       derived_from=('revenue_growth', 'ebitda_margin'),
       note='Derived: do not shock independently of revenue and margin.'),
])

# Names an analyst may use in a workbook or template that are NOT driver ids. A name that
# maps to more than one canonical driver is ambiguous and must be resolved by the analyst.
ALIASES = {
    'operating expenses': ('other_operating_cash_costs',),
    'opex': ('other_operating_cash_costs',),
    'capital expenditures': ('maintenance_capex_pct', 'growth_capex_pct'),
    'capex': ('maintenance_capex_pct', 'growth_capex_pct'),
    'working capital intensity': ('working_capital_pct_incremental_revenue',),
    'benchmark interest rate': ('reference_rate',),
    'cash taxes': ('cash_tax_rate',),
    'retention': ('customer_retention',),
    'growth': ('revenue_growth',),
    'margin': ('ebitda_margin',),
    'pricing': ('pricing_change',),
    'bookings': ('new_bookings',),
}


def driver(driver_id):
    try:
        return DRIVERS[driver_id]
    except KeyError:
        raise KeyError(f'unknown driver "{driver_id}"')


def driver_ids(kind=None):
    """All driver ids, or those of a kind: 'canonical' (production keys), 'extension',
    'derived', 'primitive'."""
    out = []
    for k, d in DRIVERS.items():
        if kind == 'canonical' and d['engine_key'] is None:
            continue
        if kind == 'extension' and (d['engine_key'] is not None or d['classification'] != 'primitive'):
            continue
        if kind == 'derived' and d['classification'] != 'derived':
            continue
        if kind == 'primitive' and d['classification'] != 'primitive':
            continue
        out.append(k)
    return out


def resolve_name(text):
    """Map a user-facing label to a driver id: ('ok', id) exact id or display name,
    ('ambiguous', [ids]) for an alias with several candidates, ('unknown', None)."""
    t = ' '.join(str(text).strip().lower().split())
    for k, d in DRIVERS.items():
        if t == k or t == d['name'].lower():
            return 'ok', k
    cand = ALIASES.get(t)
    if cand is None:
        return 'unknown', None
    if len(cand) == 1:
        return 'ambiguous_alias', list(cand)      # single candidate, still needs confirmation
    return 'ambiguous', list(cand)
