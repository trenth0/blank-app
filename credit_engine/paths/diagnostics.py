"""Diagnostics for a path set, by year and pooled.

Describes the generated paths only. It contains no default, loss or other
credit-risk statistics (those are V05-RISK, not yet approved).

Anything that cannot be computed is recorded as None, with the reason listed
in "undefined" (e.g. a factor that is constant across paths has no defined
correlation; persistence needs at least two years).
"""
import numpy as np

from .config import FACTORS

PERCENTILES = (5, 25, 50, 75, 95)


def _f(x):
    return None if x is None else float(x)


def _summary(values):
    pct = np.percentile(values, PERCENTILES)
    return dict(mean=_f(values.mean()), median=_f(pct[2]),
                **{f'p{p:02d}': _f(v) for p, v in zip(PERCENTILES, pct)})


def _correlation(matrix_columns, labels, where, undefined):
    """Pearson correlation of columns; None for pairs involving a constant column."""
    n = matrix_columns.shape[0]
    if n < 2:
        undefined.append(f'{where}: correlations need at least 2 paths')
        return None
    # exact test (max == min): a computed std of a constant column can be a tiny
    # nonzero rounding artefact
    constant = [bool(matrix_columns[:, i].max() == matrix_columns[:, i].min())
                for i in range(len(labels))]
    out = [[None] * len(labels) for _ in labels]
    for i in range(len(labels)):
        for j in range(len(labels)):
            if constant[i] or constant[j]:
                continue
            with np.errstate(invalid='ignore', divide='ignore'):
                value = np.corrcoef(matrix_columns[:, i], matrix_columns[:, j])[0, 1]
            if np.isfinite(value):
                out[i][j] = _f(value)
            else:
                undefined.append(f'{where}: correlation of {labels[i]} and {labels[j]} '
                                 'is numerically undefined')
    for i, label in enumerate(labels):
        if constant[i]:
            undefined.append(f'{where}: {label} is constant across paths; its correlations are undefined')
    return out


def compute(path_set):
    arrays, meta = path_set.arrays, path_set.metadata
    settings = meta['inputs']['settings']
    anchors = meta['inputs']['anchors']
    n, years = arrays['revenue'].shape
    z = arrays['latent_shocks']
    undefined = []
    by_year = []
    for t in range(years):
        rev = arrays['revenue'][:, t]
        mar = arrays['ebitda_margin'][:, t]
        rate = arrays['reference_rate'][:, t]
        where = f'year {t + 1}'
        entry = dict(year=t + 1)
        entry['revenue'] = dict(anchor=anchors['revenue'][t], **_summary(rev),
                                mean_minus_anchor_pct=_f(rev.mean() / anchors['revenue'][t] - 1))
        for label, values, clip in (('ebitda_margin', mar, arrays['margin_clipped'][:, t]),
                                    ('reference_rate', rate, arrays['rate_clipped'][:, t])):
            entry[label] = dict(anchor=anchors[label][t], **_summary(values),
                                mean_minus_anchor=_f(values.mean() - anchors[label][t]),
                                clipped_low_share=_f((clip < 0).mean()),
                                clipped_high_share=_f((clip > 0).mean()))
        transformed = np.column_stack([np.log(rev), mar, rate])
        entry['realized_value_std'] = dict(zip(
            ('log_revenue', 'ebitda_margin', 'reference_rate'),
            [_f(s) if n > 1 else None for s in transformed.std(axis=0, ddof=1 if n > 1 else 0)]))
        entry['target_volatility'] = {f: settings['volatility'][f][t] for f in FACTORS}
        entry['latent_std'] = (dict(zip(FACTORS, [_f(s) for s in z[:, t, :].std(axis=0, ddof=1)]))
                               if n > 1 else None)
        entry['latent_correlation'] = _correlation(z[:, t, :], FACTORS, f'{where} latent', undefined)
        entry['value_correlation'] = _correlation(
            transformed, ('log_revenue', 'ebitda_margin', 'reference_rate'), f'{where} values',
            undefined)
        by_year.append(entry)

    pooled = dict(latent_std=None, latent_correlation=None, persistence=None)
    flat = z.reshape(-1, 3)
    if flat.shape[0] > 1:
        pooled['latent_std'] = dict(zip(FACTORS, [_f(s) for s in flat.std(axis=0, ddof=1)]))
        pooled['latent_correlation'] = _correlation(flat, FACTORS, 'pooled latent', undefined)
    if years >= 2:
        prev, curr = z[:, :-1, :].reshape(-1, 3), z[:, 1:, :].reshape(-1, 3)
        # pooled lag-1 regression slope through the origin (latent shocks have mean 0)
        pooled['persistence'] = dict(zip(FACTORS, [
            _f((prev[:, k] * curr[:, k]).sum() / (prev[:, k] ** 2).sum()) for k in range(3)]))
    else:
        undefined.append('pooled: persistence needs at least 2 forecast years')

    return dict(
        note=('Descriptive statistics of generated operating and market paths. '
              'No default, loss or credit-risk statistics. Not calibrated to data.'),
        path_count=n, forecast_years=years, seed=meta['seed'],
        path_set_fingerprint=meta['path_set_fingerprint'],
        targets=dict(volatility=settings['volatility'], correlation=settings['correlation'],
                     persistence=settings['persistence'], bounds=settings['bounds']),
        by_year=by_year, pooled=pooled, undefined=sorted(set(undefined)))
