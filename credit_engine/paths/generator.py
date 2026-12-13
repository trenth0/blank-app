"""Analyst-anchored stochastic operating and market paths (V04-PATHS).

For path i, year t (1..T), factor k in (revenue, ebitda_margin, reference_rate):

    epsilon[i, t]  ~ independent standard normal 3-vectors (seeded stream)
    u[i, t]        = L @ epsilon[i, t]           L L^T = C  (correlation, PSD)
    Z[i, 1]        = u[i, 1]
    Z[i, t]        = rho * Z[i, t-1] + sqrt(1 - rho^2) * u[i, t]      (t >= 2)

Z is stationary with unit marginal variance and correlation C in every year;
Z[t] uses only information up to year t (no look-ahead).

    revenue[t]      = anchor_revenue[t] * exp(sigma_R[t] * Z_R[t] - sigma_R[t]^2 / 2)
    ebitda_margin[t]= clip(anchor_margin[t] + sigma_M[t] * Z_M[t], margin bounds)
    reference_rate[t]= clip(anchor_rate[t] + sigma_r[t] * Z_r[t], rate bounds)

Revenue anchors are EXPECTED revenue levels (E[revenue] = anchor), not
medians. Margins and rates are additive Gaussian shocks; clipping at the
analyst's bounds is counted and shifts the mean (reported in diagnostics).
Zero volatility reproduces the deterministic anchors exactly.

Paths are independent of any financing structure. Draws for paths come from
an explicit stream (spawn key STREAM_PATHS); future intervention randomness
must use its own stream (STREAM_INTERVENTIONS is reserved), so adding it can
never change these paths.
"""
import hashlib
import json
import math

import numpy as np

from ..inputs import anchor_series, build_path_from_levels
from ..legacy import is_legacy
from .config import FACTORS, validate_config

METHODOLOGY_VERSION = 'V04-PATHS-1'
STREAM_PATHS = 0
STREAM_INTERVENTIONS = 1  # reserved for future intervention randomness; never used here
ARRAY_NAMES = ('innovations', 'latent_shocks', 'revenue', 'revenue_growth', 'ebitda_margin',
               'ebitda', 'reference_rate', 'margin_clipped', 'rate_clipped')


def path_id(index):
    """Stable identifier for the path at zero-based `index` (P000001, P000002...)."""
    return f'P{index + 1:06d}'


def stream(seed, key):
    """Independent, reproducible random stream for a purpose key."""
    return np.random.Generator(np.random.PCG64(np.random.SeedSequence(seed, spawn_key=(key,))))


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)


def sha256(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def arrays_fingerprint(arrays, path_ids):
    h = hashlib.sha256()
    for name in sorted(arrays):
        arr = np.ascontiguousarray(arrays[name])
        h.update(f'{name}|{arr.dtype.str}|{arr.shape}|'.encode())
        h.update(arr.tobytes())
    h.update('|'.join(path_ids).encode())
    return h.hexdigest()


def _yearly(values):
    return np.asarray(values, dtype=np.float64)


def generate(assumptions, settings):
    """Generate a PathSet from prepared V0.3 assumptions and path settings.

    `assumptions` must be a V0.3 dict that has passed prepare_assumptions.
    """
    from .pathset import PathSet
    if is_legacy(assumptions):
        raise ValueError('prepare (upgrade) V0.2 assumptions before generating paths')
    cfg = validate_config(settings, assumptions)
    scenario = assumptions['scenarios'][cfg['anchor_scenario']]
    years, n = assumptions['forecast_years'], cfg['path_count']
    anchors = anchor_series(assumptions, scenario)
    a_rev, a_mar, a_rate = (_yearly(anchors[f]) for f in FACTORS)
    s_rev, s_mar, s_rate = (_yearly(cfg['volatility'][f]) for f in FACTORS)
    lower = np.asarray(cfg['correlation_factor'], dtype=np.float64)
    rho = cfg['persistence']

    eps = stream(cfg['seed'], STREAM_PATHS).standard_normal((n, years, 3))
    correlated = eps @ lower.T
    z = np.empty_like(correlated)
    z[:, 0, :] = correlated[:, 0, :]
    scale = math.sqrt(1.0 - rho * rho)
    for t in range(1, years):
        z[:, t, :] = rho * z[:, t - 1, :] + scale * correlated[:, t, :]

    revenue = a_rev * np.exp(s_rev * z[:, :, 0] - s_rev * s_rev / 2.0)
    raw_margin = a_mar + s_mar * z[:, :, 1]
    raw_rate = a_rate + s_rate * z[:, :, 2]
    (m_lo, m_hi), (r_lo, r_hi) = cfg['bounds']['ebitda_margin'], cfg['bounds']['reference_rate']
    margin = np.clip(raw_margin, m_lo, m_hi)
    rate = np.clip(raw_rate, r_lo, r_hi)
    margin_clipped = (raw_margin > m_hi).astype(np.int8) - (raw_margin < m_lo).astype(np.int8)
    rate_clipped = (raw_rate > r_hi).astype(np.int8) - (raw_rate < r_lo).astype(np.int8)
    previous = np.concatenate([np.full((n, 1), float(assumptions['company']['opening_revenue'])),
                               revenue[:, :-1]], axis=1)
    arrays = dict(innovations=eps, latent_shocks=z, revenue=revenue,
                  revenue_growth=revenue / previous - 1.0, ebitda_margin=margin,
                  ebitda=revenue * margin, reference_rate=rate,
                  margin_clipped=margin_clipped, rate_clipped=rate_clipped)
    ids = [path_id(i) for i in range(n)]

    inputs_record = dict(
        methodology_version=METHODOLOGY_VERSION, settings=settings_record(cfg),
        forecast_years=years, company=assumptions['company'],
        anchor_scenario=dict(name=cfg['anchor_scenario'], definition=scenario),
        anchors={f: list(anchors[f]) for f in FACTORS})
    metadata = dict(
        methodology_version=METHODOLOGY_VERSION, schema_version=cfg['schema_version'],
        factor_order=list(FACTORS), path_count=n, forecast_years=years,
        seed=cfg['seed'], random_stream=dict(bit_generator='PCG64', seed_sequence_spawn_key=[STREAM_PATHS],
                                             reserved_intervention_spawn_key=[STREAM_INTERVENTIONS]),
        inputs=inputs_record, input_fingerprint=sha256(canonical_json(inputs_record)),
        path_set_fingerprint=arrays_fingerprint(arrays, ids),
        environment=dict(numpy=np.__version__))
    return PathSet(metadata, arrays, tuple(ids))


def settings_record(cfg):
    return dict(schema_version=cfg['schema_version'], description=cfg['description'],
                anchor_scenario=cfg['anchor_scenario'], seed=cfg['seed'],
                path_count=cfg['path_count'],
                volatility={f: list(v) for f, v in cfg['volatility'].items()},
                correlation=cfg['correlation'], correlation_rank=cfg['correlation_rank'],
                persistence=cfg['persistence'],
                bounds={f: list(v) for f, v in cfg['bounds'].items()})


def operating_path(path_set, index):
    """Rebuild the V0.3 operating/market path (tuple of PathYear) for one path."""
    rec = path_set.metadata['inputs']
    a = dict(forecast_years=rec['forecast_years'], company=rec['company'])
    scenario = rec['anchor_scenario']['definition']
    arrays = path_set.arrays
    return build_path_from_levels(a, scenario,
                                  [float(x) for x in arrays['revenue'][index]],
                                  [float(x) for x in arrays['ebitda_margin'][index]],
                                  [float(x) for x in arrays['reference_rate'][index]])
