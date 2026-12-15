"""Shared synthetic covenant packages for the V0.7 observational core tests (synthetic data
only)."""
import copy

LEVERAGE = dict(
    id='L1', kind='maintenance', metric='gross_leverage',
    profile=dict(debt_facilities='all', ebitda_window_months=12),
    operator='<=', threshold=dict(schedule=[dict(**{'from': '2027-01-01'}, value=4.5)]),
    timing=dict(first_measurement_date='2027-03-31', frequency_months=3,
                test_date=dict(rule='on_delivery'), measurement_basis='end_of_day'),
    breach=dict(notice_days=6, grace_days=0, cure_days=30, cure_anchor='notice',
                unresolved_is_event_of_default=True, cured_by_subsequent_compliance=False),
    rights=[dict(id='acceleration', trigger='on_eod_determination', termination='none',
                 preconditions='unmodelled'),
            dict(id='draw_stop', trigger='on_failed_test', termination='on_episode_cure',
                 preconditions='unmodelled')],
    equity_cure=dict(allowed=True, max_uses_total=4, max_consecutive=2, max_amount=3.0,
                     mechanic='ebitda_deemed'))

COVERAGE = dict(
    id='C1', kind='maintenance', metric='interest_coverage',
    profile=dict(interest_basis='cash_paid', interest_facilities='all',
                 include_commitment_fees=False, window_months=12),
    operator='>=', threshold=dict(schedule=[dict(**{'from': '2027-01-01'}, value=2.5)]),
    timing=dict(first_measurement_date='2027-12-31', frequency_months=3,
                test_date=dict(rule='on_delivery'), measurement_basis='end_of_day'),
    breach=dict(notice_days=None, grace_days=0, cure_days=0,
                unresolved_is_event_of_default=True, cured_by_subsequent_compliance=False))


def cov(base=LEVERAGE, **changes):
    c = copy.deepcopy(base)
    for k, v in changes.items():
        if v is None:
            c.pop(k, None)
        elif isinstance(v, dict) and isinstance(c.get(k), dict) and k not in ('profile', 'domain'):
            c[k] = {**c[k], **v}
        else:
            c[k] = v
    return c


def package(*covs, conventions=None):
    d = dict(schema='covenant_package_v1', covenants=list(covs) or [cov()])
    if conventions is not None:
        d['conventions'] = conventions
    return d
