"""Synthetic fixtures for the V065 timing tests (synthetic data only)."""
import copy
import json
from pathlib import Path

from credit_engine import load_assumptions
from credit_engine.contracts import financing_to_contract

ROOT = Path(__file__).resolve().parent.parent


def assumptions():
    return load_assumptions(ROOT / 'assumptions.json')


def base_version():
    a = assumptions()
    return financing_to_contract(a['financing'], 'demo', a['forecast_years'])


def time_grid_block(**overrides):
    block = dict(time_grid_schema_version='V065-TIME-GRID-1', closing_date='2027-01-01',
                 horizon_end_date='2034-01-01', fiscal_year_end_month=12, ledger_period_months=1,
                 accrual_convention='start_inclusive_end_exclusive',
                 tax_payment_timing='fiscal_year_end')
    block.update(overrides)
    return block


def _sched(freq, anchor, roll='eom', first='short', final='none'):
    return dict(frequency_months=freq, anchor=anchor, roll=roll, first_stub=first, final_stub=final)


def timing_document(version=None, closing='2027-01-01'):
    """Complete V065-CONTRACT-3 terms for the shipped three-facility structure:
    quarterly interest on quarter-end dates, so a quarterly ledger is adequate."""
    v = version or base_version()
    y = int(closing[:4])
    mat = {'revolver': f'{y + 4}-12-31', 'first_lien_tl': f'{y + 5}-12-31',
           'second_lien_tl': f'{y + 6}-12-31'}
    fac = {}
    for f in v.terms['facilities']:
        fid = f['id']
        d = dict(funding_date=closing, maturity_date=mat[fid], day_count='ACT/360',
                 interest_payment=_sched(3, mat[fid]),
                 rate_reset=dict(frequency_months=3, convention='in_advance', lookback_days=0))
        if fid == 'revolver':
            d['fee_payment'] = _sched(3, mat[fid])
        if fid == 'first_lien_tl':
            d['amortization'] = _sched(3, mat[fid])
        if fid == 'second_lien_tl':
            d['pik_capitalization'] = dict(rule='interest_payment_dates')
        fac[fid] = d
    return dict(timing_schema_version='V065-CONTRACT-3', contract_id=v.contract_id,
                base_version_fingerprint=v.version_fingerprint,
                calendar=dict(business_day_adjustment='unadjusted', holiday_calendar=None),
                facilities=fac, reporting=dict(measurement_frequency_months=3, lag_days=45),
                cash_sweep=dict(measurement_frequency_months=12, payment_lag_days=90))


def aligned_timing_document(version=None, closing='2027-01-01'):
    """Control: every clock on quarter-end dates (statements released and sweeps paid on
    the measurement date), so a quarterly ledger is adequate."""
    d = timing_document(version, closing)
    d['reporting']['lag_days'] = 0
    d['cash_sweep']['payment_lag_days'] = 0
    return d


def edited(doc, fn):
    d = copy.deepcopy(doc)
    fn(d)
    return d


def dumps(obj):
    return json.dumps(obj, sort_keys=True)
