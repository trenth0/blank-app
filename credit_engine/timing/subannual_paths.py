"""V065 T3: intra-year stochastic paths (V065-PATHS-1; TD8-TD11, TD39).

A SubannualPathSet adds within-year (monthly) dispersion to a saved, verified annual
path set (V04-PATHS-1) WITHOUT changing any annual value:

* The annual arrays (revenue, EBITDA margin, reference rate) are read from the parent
  path set, which is bound by its fingerprint. Streams 0-2 and the annual generator
  are not touched. Intra-year draws come from an independent stream (spawn key 3).
* Latent process, per path, fiscal year and fiscal month m = 1..12 (three factors:
  revenue share, EBITDA margin, reference rate):
      u_m = L e_m,   L L^T = C_I (intra-year cross-factor correlation)
      Z_1 = u_1,     Z_m = phi_I Z_{m-1} + sqrt(1 - phi_I^2) u_m
  so every latent component has unit variance and within-year persistence phi_I.
  Each fiscal year's latent vector is independent of every other year's (TD10); the
  annual persistence of the parent is preserved because annual values are unchanged.
  sigma_I (per factor) are ANALYST-SPECIFIED latent scales in the units of the
  quantity perturbed (share of annual revenue, margin points, rate points). They are
  never derived from the annual volatility (TD9). Default: all zero.
* Revenue (TD8, R-B): target v = w + sigma_R Z_R over the months with positive analyst
  weight w (T2 weights: seasonality, shape-anchor forecasts or day weights); realized
  shares s = Euclidean projection of v onto the simplex. Monthly revenue = R_t s_m.
  sum_m revenue = R_t; zero-weight months stay 0; s >= 0.
* EBITDA margin (TD11): target v = M_t + d_m + sigma_M Z_M (d: optional deterministic
  seasonal deviation, a shape anchor); realized margins = least-squares projection
  with the hard annual margin bounds and the exact constraint sum_m s_m x_m = M_t, so
  sum_m EBITDA_m = M_t R_t. Months with zero revenue do not enter the constraint; their
  margin is undefined (NaN) and their EBITDA is exactly 0. A zero-revenue year has zero
  EBITDA and undefined margins.
* Reference rate (TD11, TD39): target v = r_t + sigma_r Z_r; realized monthly values =
  projection with the hard annual rate bounds and the exact day-weighted aggregate
  sum_m (days_m / days_FY) x_m = r_t over the FULL fiscal year (also for stub years:
  the annual value is the full fiscal-year anchor; owned flows use owned dates).
* Zero intra-year volatility reproduces the T2 deterministic allocation (shares = w,
  margins = M_t, rates = r_t), up to the projection tolerance (1e-12).

Latent parameters (sigma_I, phi_I, C_I) describe the latent process only. After
projection the realized moments differ (one degree of freedom per factor and year is
removed; bounds bind); `diagnostics()` reports realized moments, projection distortion
and bound frequencies. Nothing here is calibrated; all inputs are analyst assumptions.

Monthly OTHER operating flows (capex, working capital, other cash costs, tax D&A) are
the T2 deterministic allocations of each path's annual values; only revenue, EBITDA
and the reference rate carry intra-year dispersion.

Integrity: like V041 path sets, EVERY SubannualPathSet is fully verified in __init__
against its parent path set and time grid (every array is re-derived from the parent's
annual arrays, the stored intra-year innovations and the stored settings). Arrays live
on immutable bytes; reads return new read-only headers.
"""
import hashlib
import json
import math
from pathlib import Path
from types import MappingProxyType

import numpy as np

from ..paths.config import psd_factor
from ..paths.generator import canonical_json, sha256, stream
from .calendar import fiscal_year_period, month_ownership, next_month_start
from .errors import IdentityMismatchError
from .operating import _weights
from .projection import (TOLERANCE, ProjectionInfeasible, project_box_aggregate,
                         project_simplex)

METHODOLOGY_VERSION = 'V065-PATHS-1'
STREAM_INTRA_YEAR = 3
FACTORS = ('revenue', 'ebitda_margin', 'reference_rate')
MAX_INTRA_VOLATILITY = {'revenue': 1.0, 'ebitda_margin': 1.0, 'reference_rate': 0.5}
SETTING_KEYS = {'schema_version', 'description', 'volatility', 'persistence', 'correlation',
                'margin_seasonal_deviation', 'diagnostic_bands'}
FLOAT_ARRAYS = ('intra_innovations', 'intra_latent', 'revenue_share', 'revenue', 'ebitda',
                'ebitda_margin', 'reference_rate')
INT_ARRAYS = ('share_at_zero', 'margin_bound', 'rate_bound')
ARRAY_NAMES = FLOAT_ARRAYS + INT_ARRAYS
MANIFEST_VERSION = 'V065-PATHS-MANIFEST-1'
RECOMPUTE_RTOL = 1e-12


class SubannualPathError(ValueError):
    """Invalid settings, refused inputs or failed integrity checks. `.problems` lists them."""

    def __init__(self, problems):
        self.problems = list(problems) if isinstance(problems, (list, tuple)) else [problems]
        super().__init__('subannual path set refused:\n  - ' + '\n  - '.join(self.problems))


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


# ------------------------------------------------------------------ settings
def validate_intra_settings(settings, parent_settings):
    """Normalized settings record or SubannualPathError. `None` or {} = zero intra-year
    volatility (the default; deterministic within-year allocation)."""
    s = {} if settings is None else settings
    errors = []
    if not isinstance(s, dict):
        raise SubannualPathError(['intra-year settings must be an object'])
    for k in sorted(set(s) - SETTING_KEYS):
        errors.append(f'unknown intra-year setting "{k}" (check spelling)')
    if s and s.get('schema_version') != METHODOLOGY_VERSION:
        errors.append(f'schema_version must be "{METHODOLOGY_VERSION}"')
    vol_in = s.get('volatility', {})
    vols = {}
    if not isinstance(vol_in, dict):
        errors.append('volatility must be an object keyed by factor')
        vol_in = {}
    for k in sorted(set(vol_in) - set(FACTORS)):
        errors.append(f'volatility: unknown factor "{k}"')
    for f in FACTORS:
        v = vol_in.get(f, 0.0)
        if not _num(v) or not 0 <= v <= MAX_INTRA_VOLATILITY[f]:
            errors.append(f'volatility {f} must be a number in [0, {MAX_INTRA_VOLATILITY[f]}] '
                          f'(latent, analyst-specified), got {v!r}')
        else:
            vols[f] = float(v)
    any_vol = any(vols.get(f, 0) > 0 for f in FACTORS)
    phi = s.get('persistence')
    corr = s.get('correlation')
    if any_vol:
        if 'persistence' not in s:
            errors.append('persistence (within-year, monthly) is required when any intra-year '
                          'volatility is positive')
        elif not _num(phi) or not 0 <= phi < 1:
            errors.append(f'persistence must satisfy 0 <= persistence < 1, got {phi!r}')
        if 'correlation' not in s:
            errors.append('correlation is required when any intra-year volatility is positive '
                          '(a 3x3 matrix, or "annual_default" to use the annual correlation)')
    else:
        if phi is not None and (not _num(phi) or not 0 <= phi < 1):
            errors.append(f'persistence must satisfy 0 <= persistence < 1, got {phi!r}')
    matrix, source = None, None
    if corr is None or corr == 'annual_default':
        matrix, source = parent_settings['correlation'], 'annual_default'
    elif (isinstance(corr, list) and len(corr) == 3 and all(isinstance(r, list) and len(r) == 3
                                                            for r in corr)
          and all(_num(x) for r in corr for x in r)):
        ok = True
        for i in range(3):
            if abs(corr[i][i] - 1) > 1e-12:
                ok = False
            for j in range(3):
                if not -1 <= corr[i][j] <= 1 or abs(corr[i][j] - corr[j][i]) > 1e-12:
                    ok = False
        if not ok:
            errors.append('correlation must be symmetric with unit diagonal and entries in [-1, 1]')
        matrix, source = [[float(x) for x in r] for r in corr], 'analyst'
    else:
        errors.append('correlation must be a 3x3 matrix or "annual_default"')
    if matrix is not None and not errors:
        try:
            psd_factor(matrix)
        except ValueError as e:
            errors.append(f'correlation: {e}; rejected, not repaired')
    dev = s.get('margin_seasonal_deviation')
    if dev is not None and not (isinstance(dev, list) and len(dev) == 12
                                and all(_num(x) and abs(x) <= 1 for x in dev)):
        errors.append('margin_seasonal_deviation must be 12 numbers in [-1, 1] (fiscal-month order)')
    bands = s.get('diagnostic_bands', {})
    hard = parent_settings['bounds']
    if not isinstance(bands, dict) or set(bands) - {'ebitda_margin', 'reference_rate'}:
        errors.append('diagnostic_bands must be an object with ebitda_margin and/or reference_rate')
        bands = {}
    for f, pair in bands.items():
        lo, hi = hard[f]
        if not (isinstance(pair, list) and len(pair) == 2 and all(_num(x) for x in pair)
                and lo <= pair[0] < pair[1] <= hi):
            errors.append(f'diagnostic_bands {f} must be [lower, upper] inside the hard bounds '
                          f'[{lo}, {hi}] (diagnostic only, never enforced)')
    if 'description' in s and not isinstance(s['description'], str):
        errors.append('description must be text')
    if errors:
        raise SubannualPathError(errors)
    modes = {f: ('shape_anchor_with_intra_year_perturbation' if vols[f] > 0 else
                 'shape_anchor_without_intra_year_perturbation') for f in FACTORS}
    return dict(schema_version=METHODOLOGY_VERSION, description=s.get('description', ''),
                volatility=vols, persistence=float(phi) if phi is not None else 0.0,
                correlation=matrix, correlation_source=source,
                margin_seasonal_deviation=[float(x) for x in dev] if dev else [0.0] * 12,
                diagnostic_bands={f: [float(x) for x in p] for f, p in sorted(bands.items())},
                factor_modes=modes,
                latent_scale_units=dict(revenue='share of annual revenue per month',
                                        ebitda_margin='EBITDA margin points',
                                        reference_rate='reference-rate points'))


# ------------------------------------------------------------------ layout (time grid)
def layout_for(time_grid):
    """Fiscal-year month layout: weights, day shares and owned fractions (exact)."""
    op = time_grid.operating
    refused = []
    fc = op.get('monthly_forecasts', {}).get('revenue')
    if fc and fc.get('mode') == 'reconciled_values':
        refused.append('revenue monthly_forecasts in mode "reconciled_values" cannot be fixed '
                       'realised values when annual shocks scale revenue; declare them as '
                       '"shape_anchor" (refused, not reinterpreted)')
    if op.get('margin_profile'):
        refused.append('margin_profile fixes monthly margins that cannot reconcile with '
                       'stochastic annual margins; use margin_seasonal_deviation in the '
                       'intra-year settings (a re-projected shape anchor) instead')
    if refused:
        raise SubannualPathError(refused)
    fye = time_grid.fiscal_year_end_month
    span = time_grid.span
    out = []
    for i, fy in enumerate(time_grid.owned_fiscal_years()):
        errors, conv = [], set()
        kind, w = _weights('revenue', fy, op, fye, 0.0, errors, conv)
        if errors or kind != 'weights':
            raise SubannualPathError(errors or ['revenue weights unavailable'])
        p = fiscal_year_period(fy, fye)
        months, d = [], p.start
        while d < p.end:
            n = next_month_start(d)
            frac, _ = month_ownership(d.year, d.month, span)
            months.append(dict(month_start=d.isoformat(), days=(n - d).days,
                               owned_fraction=str(frac)))
            d = n
        wf = [float(x) for x in w]
        if any(x < 0 for x in wf) or not abs(sum(wf) - 1.0) <= 1e-9:
            raise SubannualPathError([f'revenue weights for fiscal year {fy} must be >= 0 and '
                                      'sum to one'])
        out.append(dict(fiscal_year=fy, forecast_year=i + 1, days=p.days,
                        revenue_weights=[repr(x) for x in wf],
                        weight_source=sorted(conv), months=months))
    return out


def _layout_arrays(layout):
    w = np.array([[float(x) for x in y['revenue_weights']] for y in layout])
    days = np.array([[m['days'] for m in y['months']] for y in layout], dtype=np.float64)
    day_share = days / days.sum(axis=1, keepdims=True)
    return w, day_share


# ------------------------------------------------------------------ derivation
def derive_arrays(innovations, annual, settings, layout, bounds):
    """Every intra-year array from the innovations (paths x years x 12 x 3), the parent's
    annual arrays (paths x years) and the settings. Pure and deterministic."""
    eps = np.asarray(innovations, dtype=np.float64)
    n, years = eps.shape[0], eps.shape[1]
    lower = np.asarray(psd_factor(settings['correlation'])[0], dtype=np.float64)
    phi = settings['persistence']
    u = eps @ lower.T
    z = np.empty_like(u)
    z[:, :, 0, :] = u[:, :, 0, :]
    sc = math.sqrt(1.0 - phi * phi)
    for m in range(1, 12):
        z[:, :, m, :] = phi * z[:, :, m - 1, :] + sc * u[:, :, m, :]
    vol = settings['volatility']
    dev = np.asarray(settings['margin_seasonal_deviation'], dtype=np.float64)
    w_all, day_share = _layout_arrays(layout)
    (m_lo, m_hi), (r_lo, r_hi) = bounds['ebitda_margin'], bounds['reference_rate']
    out = {k: np.zeros((n, years, 12)) for k in ('revenue_share', 'revenue', 'ebitda',
                                                  'ebitda_margin', 'reference_rate')}
    share_at_zero = np.zeros((n, years, 12), dtype=np.int8)
    margin_bound = np.zeros((n, years, 12), dtype=np.int8)
    rate_bound = np.zeros((n, years, 12), dtype=np.int8)
    for y in range(years):
        R = annual['revenue'][:, y]
        M = annual['ebitda_margin'][:, y]
        r = annual['reference_rate'][:, y]
        w = w_all[y]
        active = w > 0
        # revenue shares
        s = np.zeros((n, 12))
        if vol['revenue'] == 0:
            s[:] = w
        else:
            v = w[None, active] + vol['revenue'] * z[:, y, :, 0][:, active]
            s[:, active] = project_simplex(v)
            share_at_zero[:, y, :] = (active[None, :] & (s == 0)).astype(np.int8)
        rev = R[:, None] * s
        # margins (revenue-weighted, zero-revenue months excluded)
        margin = np.full((n, 12), np.nan)
        pos = R > 0
        if np.any(pos):
            target_v = M[pos, None] + dev[None, :] + vol['ebitda_margin'] * z[pos, y, :, 1]
            a = s[pos]
            a = np.where(a > 0, a, 0.0)
            a = a / a.sum(axis=1, keepdims=True)
            x, _, b = project_box_aggregate(target_v, a, m_lo, m_hi, M[pos])
            margin[pos] = x
            margin_bound[pos, y, :] = b
        ebitda = np.where(np.isnan(margin), 0.0, rev * np.nan_to_num(margin))
        # reference rate (day-weighted over the full fiscal year)
        target_r = r[:, None] + vol['reference_rate'] * z[:, y, :, 2]
        a_r = np.broadcast_to(day_share[y], (n, 12))
        xr, _, br = project_box_aggregate(target_r, a_r, r_lo, r_hi, r)
        out['revenue_share'][:, y] = s
        out['revenue'][:, y] = rev
        out['ebitda'][:, y] = ebitda
        out['ebitda_margin'][:, y] = margin
        out['reference_rate'][:, y] = xr
        rate_bound[:, y, :] = br
    out.update(intra_innovations=eps, intra_latent=z, share_at_zero=share_at_zero,
               margin_bound=margin_bound, rate_bound=rate_bound)
    return out


def aggregation_errors(arrays, annual, layout):
    """Max relative errors of the annual aggregates (revenue, EBITDA, day-weighted rate)."""
    _, day_share = _layout_arrays(layout)
    R, M, r = annual['revenue'], annual['ebitda_margin'], annual['reference_rate']
    rev = arrays['revenue'].sum(axis=2)
    ebt = arrays['ebitda'].sum(axis=2)
    rate = (arrays['reference_rate'] * day_share[None, :, :]).sum(axis=2)

    def rel(x, ref):
        return float(np.max(np.abs(x - ref) / np.maximum(1.0, np.abs(ref)))) if x.size else 0.0
    return dict(revenue=rel(rev, R), ebitda=rel(ebt, R * M), reference_rate=rel(rate, r),
                share_sum=rel(arrays['revenue_share'].sum(axis=2), np.ones_like(R)))


def _annual_from_parent(parent, years):
    arr = parent.arrays
    return {f: np.array(arr[f][:, :years], dtype=np.float64) for f in FACTORS}


def _arrays_fingerprint(arrays):
    h = hashlib.sha256()
    for name in ARRAY_NAMES:
        a = np.ascontiguousarray(arrays[name])
        h.update(f'{name}|{a.dtype.str}|{a.shape}|'.encode())
        h.update(a.tobytes())
    return h.hexdigest()


# ------------------------------------------------------------------ the path set
class SubannualPathSet:
    """Immutable, fingerprinted intra-year path set bound to one parent path set and one
    time grid. Fully verified in __init__ (no unverified object can exist)."""

    def __init__(self, metadata, arrays, parent, time_grid):
        try:
            text = canonical_json(metadata)
        except (TypeError, ValueError) as e:
            raise SubannualPathError([f'metadata is not canonical JSON: {e}']) from None
        object.__setattr__(self, '_metadata_json', text)
        meta = json.loads(text)
        missing = [k for k in ARRAY_NAMES if k not in arrays]
        if missing:
            raise SubannualPathError([f'missing array {k!r}' for k in missing])
        buffers = {}
        for name in ARRAY_NAMES:
            a = np.ascontiguousarray(arrays[name])
            buffers[name] = (a.tobytes(), a.shape, a.dtype)
        object.__setattr__(self, '_buffers', MappingProxyType(buffers))
        problems = self._problems(meta, parent, time_grid)
        if problems:
            raise SubannualPathError(problems)
        object.__setattr__(self, 'fingerprint', sha256(canonical_json(dict(
            metadata=meta, arrays=_arrays_fingerprint(self.arrays)))))
        object.__setattr__(self, 'parent_fingerprint', meta['parent']['path_set_fingerprint'])
        object.__setattr__(self, 'time_grid_fingerprint', meta['time_grid_fingerprint'])

    def __setattr__(self, name, value):
        raise AttributeError('SubannualPathSet is immutable')

    def __delattr__(self, name):
        raise AttributeError('SubannualPathSet is immutable')

    def __reduce__(self):
        raise TypeError('SubannualPathSet cannot be pickled; use save() and load()')

    @property
    def metadata(self):
        return json.loads(self._metadata_json)

    @property
    def arrays(self):
        return MappingProxyType({k: np.ndarray(shape, dtype, buffer=raw)
                                 for k, (raw, shape, dtype) in self._buffers.items()})

    @property
    def path_count(self):
        return self.metadata['parent']['path_count']

    @property
    def fiscal_years(self):
        return [y['fiscal_year'] for y in self.metadata['layout']]

    def _problems(self, meta, parent, time_grid):
        problems = []
        if meta.get('methodology_version') != METHODOLOGY_VERSION:
            return [f'methodology_version must be {METHODOLOGY_VERSION}']
        try:
            parent.require_verified()
            time_grid.verify()
        except Exception as e:                      # noqa: BLE001 - report, never bypass
            return [f'parent path set or time grid failed verification: {e}']
        pm = parent.metadata
        if meta['parent'] != _parent_record(parent):
            problems.append('parent path set does not match the stored binding '
                            '(fingerprint, inputs, seed or count differ)')
        if meta['time_grid_fingerprint'] != time_grid.fingerprint:
            problems.append('time grid does not match the stored binding')
        if problems:
            return problems
        try:
            layout = layout_for(time_grid)
        except SubannualPathError as e:
            return e.problems
        if meta['layout'] != layout:
            problems.append('stored month layout differs from the time grid layout')
        try:
            settings = validate_intra_settings(_settings_input(meta['settings']),
                                               pm['inputs']['settings'])
        except SubannualPathError as e:
            return e.problems
        if settings != meta['settings']:
            problems.append('stored settings are not in normalized form')
        if meta['hard_bounds'] != pm['inputs']['settings']['bounds']:
            problems.append('stored hard bounds differ from the parent bounds')
        if problems:
            return problems
        n, years = pm['path_count'], len(layout)
        if years > pm['forecast_years']:
            return [f'time grid has {years} fiscal years; parent covers {pm["forecast_years"]}']
        arrays = self.arrays
        shapes = {k: (n, years, 12) for k in ARRAY_NAMES}
        shapes.update(intra_innovations=(n, years, 12, 3), intra_latent=(n, years, 12, 3))
        for k in ARRAY_NAMES:
            a = arrays[k]
            want = np.float64 if k in FLOAT_ARRAYS else np.int8
            if a.dtype != want or a.shape != shapes[k]:
                problems.append(f'array {k}: expected {want.__name__} {shapes[k]}, '
                                f'got {a.dtype} {a.shape}')
        if problems:
            return problems
        for k in FLOAT_ARRAYS:
            if k != 'ebitda_margin' and not np.all(np.isfinite(arrays[k])):
                problems.append(f'array {k} contains non-finite values')
        annual = _annual_from_parent(parent, years)
        try:
            again = derive_arrays(arrays['intra_innovations'], annual, settings, layout,
                                  {f: tuple(v) for f, v in meta['hard_bounds'].items()})
        except (ProjectionInfeasible, ValueError) as e:
            return [f'cannot re-derive arrays: {e}']
        for k in ARRAY_NAMES:
            a, b = arrays[k], again[k]
            if k in INT_ARRAYS:
                if not np.array_equal(a, b):
                    problems.append(f'array {k} does not match its re-derivation')
            elif not (np.array_equal(np.isnan(a), np.isnan(b))
                      and np.allclose(np.nan_to_num(a), np.nan_to_num(b), rtol=RECOMPUTE_RTOL,
                                      atol=1e-15)):
                problems.append(f'array {k} does not match its re-derivation')
        err = aggregation_errors(arrays, annual, layout)
        for k, v in err.items():
            if v > TOLERANCE * 10:
                problems.append(f'annual aggregation error for {k}: {v}')
        if meta.get('aggregation_errors') != err:
            problems.append('stored aggregation errors differ from those of the arrays')
        return problems

    def verify(self, parent, time_grid):
        """Re-run the full verification against a parent path set and time grid."""
        problems = self._problems(self.metadata, parent, time_grid)
        if problems:
            raise SubannualPathError(problems)
        if parent.fingerprint() != self.parent_fingerprint:
            raise IdentityMismatchError('different parent path set')
        return self

    def require_binding(self, parent, time_grid):
        """Cheap check used per path: the same parent (fingerprint) and time grid."""
        time_grid.verify()
        if time_grid.fingerprint != self.time_grid_fingerprint:
            raise IdentityMismatchError('subannual path set belongs to a different time grid')
        parent.require_verified()
        if parent.metadata['path_set_fingerprint'] != self.parent_fingerprint:
            raise IdentityMismatchError('subannual path set belongs to a different parent '
                                        'path set')

    # ------------------------------------------------------------ persistence
    def save(self, directory, overwrite=False):
        d = Path(directory)
        if d.exists() and any(d.iterdir()) and not overwrite:
            raise FileExistsError(f'{d} exists and is not empty')
        d.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(d / 'paths.npz', **{k: np.asarray(v) for k, v in self.arrays.items()})
        (d / 'metadata.json').write_text(self._metadata_json)
        files = {name: hashlib.sha256((d / name).read_bytes()).hexdigest()
                 for name in ('paths.npz', 'metadata.json')}
        manifest = dict(manifest_version=MANIFEST_VERSION, fingerprint=self.fingerprint,
                        parent_fingerprint=self.parent_fingerprint,
                        time_grid_fingerprint=self.time_grid_fingerprint, files=files)
        (d / 'manifest.json').write_text(canonical_json(manifest))
        return d


def _settings_input(record):
    """The analyst-facing settings that normalize to `record`."""
    out = dict(schema_version=record['schema_version'], description=record['description'],
               volatility=dict(record['volatility']), persistence=record['persistence'],
               correlation=('annual_default' if record['correlation_source'] == 'annual_default'
                            else record['correlation']),
               margin_seasonal_deviation=record['margin_seasonal_deviation'],
               diagnostic_bands=record['diagnostic_bands'])
    return out


def _parent_record(parent):
    pm = parent.metadata
    return dict(path_set_fingerprint=pm['path_set_fingerprint'],
                input_fingerprint=pm['input_fingerprint'],
                methodology_version=pm['methodology_version'], seed=pm['seed'],
                path_count=pm['path_count'], forecast_years=pm['forecast_years'])


def generate_subannual(parent, time_grid, settings=None):
    """Build the intra-year path set for a verified parent path set and a time grid."""
    parent.require_verified()
    time_grid.verify()
    pm = parent.metadata
    cfg = validate_intra_settings(settings, pm['inputs']['settings'])
    layout = layout_for(time_grid)
    years = len(layout)
    if years > pm['forecast_years']:
        raise SubannualPathError([f'the time grid touches {years} fiscal years but the parent '
                                  f'path set covers {pm["forecast_years"]} forecast years'])
    n = pm['path_count']
    eps = stream(pm['seed'], STREAM_INTRA_YEAR).standard_normal((n, years, 12, 3))
    bounds = {f: tuple(v) for f, v in pm['inputs']['settings']['bounds'].items()}
    annual = _annual_from_parent(parent, years)
    try:
        arrays = derive_arrays(eps, annual, cfg, layout, bounds)
    except ProjectionInfeasible as e:
        raise SubannualPathError([str(e)]) from None
    metadata = dict(
        methodology_version=METHODOLOGY_VERSION, parent=_parent_record(parent),
        time_grid_fingerprint=time_grid.fingerprint, layout=layout, settings=cfg,
        hard_bounds=pm['inputs']['settings']['bounds'],
        random_stream=dict(bit_generator='PCG64', seed=pm['seed'],
                           seed_sequence_spawn_key=[STREAM_INTRA_YEAR],
                           note='independent of streams 0-2; annual arrays unchanged'),
        tolerance=TOLERANCE, aggregation_errors=aggregation_errors(arrays, annual, layout),
        environment=dict(numpy=np.__version__),
        conventions=[
            'revenue: R-B additive deviations, Euclidean simplex projection (TD8)',
            'margin and rate: least-squares projection with hard bounds and exact annual '
            'aggregate (TD11); margin weights = realized revenue shares, rate weights = '
            'calendar-day shares of the full fiscal year (TD39)',
            'intra-year latent processes independent across fiscal years (TD10)',
            'correlation source: ' + cfg['correlation_source'],
            'other operating flows: T2 deterministic allocation of each path\'s annual values'])
    return SubannualPathSet(metadata, arrays, parent, time_grid)


def load(directory, parent, time_grid):
    """Load a saved subannual path set; fails closed on any integrity problem."""
    d = Path(directory)
    problems = []
    try:
        manifest = json.loads((d / 'manifest.json').read_text())
    except (OSError, ValueError) as e:
        raise SubannualPathError([f'cannot read manifest: {e}']) from None
    if manifest.get('manifest_version') != MANIFEST_VERSION:
        problems.append('unsupported manifest version')
    for name, digest in (manifest.get('files') or {}).items():
        p = d / name
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != digest:
            problems.append(f'file {name} is missing or its hash does not match the manifest')
    if set(manifest.get('files') or {}) != {'paths.npz', 'metadata.json'}:
        problems.append('manifest must list exactly paths.npz and metadata.json')
    if problems:
        raise SubannualPathError(problems)
    meta = json.loads((d / 'metadata.json').read_text())
    with np.load(d / 'paths.npz', allow_pickle=False) as z:
        arrays = {k: z[k] for k in z.files}
    sub = SubannualPathSet(meta, arrays, parent, time_grid)
    if sub.fingerprint != manifest.get('fingerprint'):
        raise SubannualPathError(['fingerprint does not match the manifest'])
    return sub


# ------------------------------------------------------------------ diagnostics
def diagnostics(sub):
    """Descriptive realized moments, projection distortion and bound frequencies.
    Latent parameters are reported separately from realized statistics."""
    meta = sub.metadata
    arr = sub.arrays
    layout = meta['layout']
    w, _ = _layout_arrays(layout)
    s = np.asarray(arr['revenue_share'])
    active = np.broadcast_to(w[None] > 0, s.shape)
    dev_share = np.where(active, s - w[None], np.nan)
    margin = np.asarray(arr['ebitda_margin'])
    rate = np.asarray(arr['reference_rate'])
    rev = np.asarray(arr['revenue'])
    rev_y = rev.sum(axis=2, keepdims=True)
    ann_margin = np.where(rev_y > 0, arr['ebitda'].sum(axis=2, keepdims=True)
                          / np.where(rev_y > 0, rev_y, 1.0), np.nan)
    _, day_share = _layout_arrays(layout)
    ann_rate = (rate * day_share[None]).sum(axis=2, keepdims=True)
    dev_margin = margin - ann_margin
    dev_rate = rate - ann_rate

    def lag1(x):
        a, b = x[:, :, :-1].ravel(), x[:, :, 1:].ravel()
        ok = ~(np.isnan(a) | np.isnan(b))
        if ok.sum() < 3 or np.std(a[ok]) == 0 or np.std(b[ok]) == 0:
            return None
        return float(np.corrcoef(a[ok], b[ok])[0, 1])

    def cross(x, y):
        a, b = x.ravel(), y.ravel()
        ok = ~(np.isnan(a) | np.isnan(b))
        if ok.sum() < 3 or np.std(a[ok]) == 0 or np.std(b[ok]) == 0:
            return None
        return float(np.corrcoef(a[ok], b[ok])[0, 1])

    def moments(x):
        ok = x[~np.isnan(x)]
        return dict(mean=float(ok.mean()) if ok.size else None,
                    std=float(ok.std()) if ok.size else None)

    n_active = int(active.sum())
    bands = meta['settings']['diagnostic_bands']
    band_exceed = {}
    for f, x in (('ebitda_margin', margin), ('reference_rate', rate)):
        if f in bands:
            lo, hi = bands[f]
            ok = ~np.isnan(x)
            band_exceed[f] = dict(below=int((x[ok] < lo).sum()), above=int((x[ok] > hi).sum()),
                                  months=int(ok.sum()))
    return dict(
        latent_parameters=dict(volatility=meta['settings']['volatility'],
                               persistence=meta['settings']['persistence'],
                               correlation=meta['settings']['correlation'],
                               correlation_source=meta['settings']['correlation_source'],
                               note='latent process parameters; realized moments differ after '
                                    'projection and are reported below'),
        realized=dict(
            revenue_share_deviation=moments(dev_share),
            revenue_share_mean_by_fiscal_month=[
                [None if np.isnan(v) else float(v) for v in row]
                for row in np.nanmean(np.where(active, s, np.nan), axis=0)]
            if s.shape[0] else [],
            margin_deviation=moments(dev_margin), rate_deviation=moments(dev_rate),
            within_year_lag1_autocorrelation=dict(revenue_share=lag1(dev_share),
                                                  ebitda_margin=lag1(dev_margin),
                                                  reference_rate=lag1(dev_rate)),
            cross_correlation=dict(revenue_margin=cross(dev_share, dev_margin),
                                   revenue_rate=cross(dev_share, dev_rate),
                                   margin_rate=cross(dev_margin, dev_rate))),
        projection=dict(
            active_month_share_at_zero=(float(arr['share_at_zero'].sum() / n_active)
                                        if n_active else 0.0),
            margin_at_lower=float((arr['margin_bound'] == -1).mean()),
            margin_at_upper=float((arr['margin_bound'] == 1).mean()),
            rate_at_lower=float((arr['rate_bound'] == -1).mean()),
            rate_at_upper=float((arr['rate_bound'] == 1).mean()),
            mean_share_bias_max_abs=(float(np.nanmax(np.abs(np.nanmean(dev_share, axis=0))))
                                     if s.shape[0] else 0.0)),
        undefined_margin_months=int(np.isnan(margin).sum()),
        zero_revenue_fiscal_years=int((rev_y[..., 0] == 0).sum()),
        diagnostic_band_exceedances=band_exceed,
        aggregation_errors=meta['aggregation_errors'],
        caveat='descriptive statistics of simulated paths from analyst assumptions; not '
               'calibrated and not predictions')


__all__ = ['METHODOLOGY_VERSION', 'STREAM_INTRA_YEAR', 'SubannualPathError', 'SubannualPathSet',
           'aggregation_errors', 'derive_arrays', 'diagnostics', 'generate_subannual',
           'layout_for', 'load', 'validate_intra_settings']
