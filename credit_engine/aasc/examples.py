"""SYNTHETIC software-company underwriting example for AASC Tranche I.

ALL NUMBERS ARE INVENTED for illustration. This is not any real company's forecast (in
particular not Clearwater Analytics or any other named borrower) and nothing here is a
validated real-world credit outcome. The bear scenario is a COHERENT underwriting scenario
(slower growth, margin compression, more working capital, higher benchmark rates, weaker
retention and bookings, weaker pricing), written by the "analyst"; it is not a percentile.
"""
from .schema import new_point

DEAL_ID = 'SYNTH-SOFTWARE-01'
BORROWER = 'Illustrative Software Co. (synthetic data)'
OPENING_REVENUE = 100.0          # USD m, matches the shipped synthetic borrower

_Y = 5
_BASE = dict(
    revenue_growth=[0.10, 0.11, 0.10, 0.09, 0.08],
    ebitda_margin=[0.26, 0.27, 0.28, 0.29, 0.29],
    maintenance_capex_pct=[0.03] * _Y,
    growth_capex_pct=[0.04, 0.04, 0.035, 0.03, 0.03],
    growth_capex_reduction_pct=[0.0] * _Y,                 # a real zero, not missing
    working_capital_pct_incremental_revenue=[0.10] * _Y,
    other_operating_cash_costs=[2.0, 2.0, 2.1, 2.1, 2.2],
    cash_tax_rate=[0.21] * _Y,
    tax_da_pct=[0.05] * _Y,
    reference_rate=[0.045, 0.040, 0.0375, 0.035, 0.035],
    customer_retention=[0.92] * _Y,
    new_bookings=[18.0, 20.0, 21.0, 22.0, 23.0],
    pricing_change=[0.03] * _Y,
)
_BEAR = dict(
    revenue_growth=[-0.05, 0.00, 0.03, 0.04, 0.04],
    ebitda_margin=[0.20, 0.20, 0.21, 0.22, 0.22],
    maintenance_capex_pct=[0.035] * _Y,
    growth_capex_pct=[0.04, 0.04, 0.035, 0.03, 0.03],
    growth_capex_reduction_pct=[0.0] * _Y,
    working_capital_pct_incremental_revenue=[0.15] * _Y,   # adverse = HIGHER
    other_operating_cash_costs=[2.4, 2.5, 2.6, 2.7, 2.8],  # adverse = HIGHER
    cash_tax_rate=[0.21] * _Y,
    tax_da_pct=[0.05] * _Y,
    reference_rate=[0.055, 0.0525, 0.05, 0.0475, 0.045],   # adverse = HIGHER
    customer_retention=[0.86] * _Y,
    new_bookings=[12.0, 13.0, 14.0, 15.0, 15.0],
    pricing_change=[-0.01] * _Y,
)
_BULL = dict(
    revenue_growth=[0.18, 0.17, 0.15, 0.13, 0.11],
    ebitda_margin=[0.29, 0.31, 0.33, 0.34, 0.35],
    maintenance_capex_pct=[0.028] * _Y,
    growth_capex_pct=[0.045, 0.045, 0.04, 0.035, 0.035],
    growth_capex_reduction_pct=[0.0] * _Y,
    working_capital_pct_incremental_revenue=[0.08] * _Y,
    other_operating_cash_costs=[1.9] * _Y,
    cash_tax_rate=[0.21] * _Y,
    tax_da_pct=[0.05] * _Y,
    reference_rate=[0.040, 0.0325, 0.03, 0.0275, 0.0275],
    customer_retention=[0.95] * _Y,
    new_bookings=[22.0, 25.0, 27.0, 29.0, 30.0],
    pricing_change=[0.05] * _Y,
)
_HISTORY = dict(revenue_growth={0: 0.12, -1: 0.15}, ebitda_margin={0: 0.24, -1: 0.22})
_COMMENT = {
    'bear': 'Synthetic coherent bear: slower growth, margin compression, weaker retention, '
            'higher rates.',
    'base': 'Synthetic base case (analyst central forecast).',
    'bull': 'Synthetic bull: faster growth, operating leverage, lower rates.',
}


def synthetic_points():
    """The example forecast as validated points (source type 'synthetic_example')."""
    src = dict(type='synthetic_example', workbook=None, sheet=None, cell=None,
               formula_status=None)
    prov = dict(origin='synthetic_example', note='invented illustrative data')
    pts = []
    for scen, table in (('bear', _BEAR), ('base', _BASE), ('bull', _BULL)):
        rev = OPENING_REVENUE
        for i in range(_Y):
            for drv, vals in table.items():
                pts.append(new_point(scen, drv, i + 1, vals[i], source=src, provenance=prov,
                                     commentary=_COMMENT[scen] if i == 0 else ''))
            rev *= 1.0 + table['revenue_growth'][i]
            pts.append(new_point(scen, 'revenue', i + 1, round(rev, 6), source=src,
                                 provenance=prov, commentary='Derived: opening revenue '
                                 f'{OPENING_REVENUE} compounded by revenue growth.' if i == 0
                                 else ''))
            pts.append(new_point(scen, 'ebitda', i + 1, round(rev * table['ebitda_margin'][i], 6),
                                 source=src, provenance=prov))
    for drv, byp in _HISTORY.items():
        for pidx, v in byp.items():
            pts.append(new_point('base', drv, pidx, v, source=src, provenance=prov,
                                 commentary='Synthetic historical actual.'))
    return pts
