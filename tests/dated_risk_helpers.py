"""Shared synthetic inputs for the tranche III dated risk tests (synthetic data only)."""
from credit_engine.paths import generate
from credit_engine.timing import subannual_paths as sp
from credit_engine.timing.batch import PathBatch
from credit_engine.timing.contract_time import ContractTiming
from credit_engine.timing.ledger import DatedContract
from credit_engine.timing.time_grid import TimeGrid
from tests.dated_helpers import ALL, conv
from tests.paths_helpers import assumptions, settings
from tests.timing_helpers import base_version, time_grid_block, timing_document

MATURITY = {'revolver': '2032-01-01', 'first_lien_tl': '2033-01-01',
            'second_lien_tl': '2034-01-01'}
VOL = dict(schema_version='V065-PATHS-1',
           volatility=dict(revenue=0.05, ebitda_margin=0.03, reference_rate=0.003),
           persistence=0.5, correlation='annual_default')


def history(value=7.0):
    """Four synthetic pre-closing quarters of EBITDA (released at closing)."""
    return [dict(metric='ebitda', start=f'2026-{m:02d}-01',
                 end=f'2026-{m + 3:02d}-01' if m < 10 else '2027-01-01', value=value,
                 availability_date='2027-01-01') for m in (1, 4, 7, 10)]


def shipped_grid(horizon='2032-01-01', hist=True, ledger=1):
    kw = dict(horizon_end_date=horizon, ledger_period_months=ledger)
    if hist:
        kw['history'] = history()
    return TimeGrid(time_grid_block(**kw))


def shipped_timing(v, lag_days=None):
    """Shipped three-facility structure with quarterly clocks on quarter START dates
    (regular periods from a 1 January closing). lag_days=1 puts statement releases and
    sweep payments on quarter-start dates (adequate for a quarterly ledger)."""
    d = timing_document(v)
    if lag_days is not None:
        d['reporting']['lag_days'] = lag_days
        d['cash_sweep']['payment_lag_days'] = lag_days
    for fid, f in d['facilities'].items():
        f['maturity_date'] = MATURITY[fid]
        for k in ('interest_payment', 'fee_payment', 'amortization'):
            if k in f:
                f[k] = dict(frequency_months=3, anchor=MATURITY[fid], roll='same_day',
                            first_stub='none', final_stub='none')
    return ContractTiming(d, v)


def shipped_contract(g, version=None, lag_days=None):
    v = version or base_version()
    return DatedContract(v, shipped_timing(v, lag_days), g, conv(*ALL))


_CACHE = {}


def batch(n=40, horizon='2032-01-01', vol=VOL, hist=True, **path_kw):
    key = (n, horizon, repr(vol), hist, repr(sorted(path_kw.items())))
    if key not in _CACHE:
        g = shipped_grid(horizon, hist)
        ps = generate(assumptions(), settings(path_count=n, **path_kw))
        sub = sp.generate_subannual(ps, g, vol)
        _CACHE[key] = PathBatch(ps, sub, g)
    return _CACHE[key]


def recovery(b, months=12, rate=0.10):
    return dict(valuation=b.parent.recovery, recovery_delay_months=months, discount_rate=rate)
