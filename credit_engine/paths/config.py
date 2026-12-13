"""Validation of stochastic path settings (V04-PATHS) and PSD factorization.

Settings file (e.g. examples/simulation_example.json):

    {
      "schema_version": "V04-PATHS-1",
      "anchor_scenario": "base",
      "seed": 20261212,
      "path_count": 1000,
      "volatility": {"revenue": 0.10, "ebitda_margin": 0.04, "reference_rate": 0.01},
      "correlation": [[1, 0.6, -0.2], [0.6, 1, -0.2], [-0.2, -0.2, 1]],
      "persistence": 0.5,
      "bounds": {"ebitda_margin": [-0.5, 0.6], "reference_rate": [0.0, 0.2]}
    }

Units: revenue volatility is a decimal log-volatility; EBITDA margin
volatility is in decimal margin points (0.04 = 4 percentage points);
reference-rate volatility is in decimal rate points (0.01 = 100 bps).
Volatilities may be one number or one value per forecast year. Factor order
is always (revenue, ebitda_margin, reference_rate).

Invalid inputs are rejected with every problem listed; nothing is silently
repaired.
"""
import math

from ..validation import AssumptionError

SCHEMA_VERSION = 'V04-PATHS-1'
FACTORS = ('revenue', 'ebitda_margin', 'reference_rate')
MAX_PATHS = 100_000
# Input sanity limits (not economic judgements): keep exp() and bounds well-behaved.
MAX_VOLATILITY = {'revenue': 2.0, 'ebitda_margin': 1.0, 'reference_rate': 0.5}
SYMMETRY_TOL = 1e-12   # |C[i][j] - C[j][i]| and |C[i][i] - 1| allowed
PSD_TOL = 1e-12        # pivots within this of zero are treated as exactly singular
KEYS = {'schema_version', 'description', 'anchor_scenario', 'seed', 'path_count',
        'volatility', 'correlation', 'persistence', 'bounds'}
OPTIONAL = {'description'}


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _series(label, value, years, low, high, errors):
    """Scalar or one value per year, each in [low, high]. Returns tuple or None."""
    values = value if isinstance(value, list) else [value] * max(years, 1)
    if isinstance(value, list) and len(value) != years:
        errors.append(f'{label} has {len(value)} yearly values; forecast_years is {years}')
        return None
    ok = True
    for i, v in enumerate(values):
        where = f'{label} year {i + 1}' if isinstance(value, list) else label
        if not _num(v):
            errors.append(f'{where} must be a finite number, got {v!r}')
            ok = False
        elif not low <= v <= high:
            errors.append(f'{where} must be between {low} and {high}, got {v}')
            ok = False
    return tuple(float(v) for v in values) if ok else None


def psd_factor(c):
    """Lower-triangular L with L L^T = C for a symmetric positive SEMIdefinite C.

    Cholesky with zero-pivot handling, in plain Python floats (no LAPACK), so
    the factor is unique and identical across platforms. A pivot within
    PSD_TOL of zero is treated as exactly singular; the remaining entries of
    that column must then also be (numerically) zero, otherwise C is not PSD
    and is rejected. Returns (L, rank) or raises ValueError.
    """
    n = len(c)
    lower = [[0.0] * n for _ in range(n)]
    rank = 0
    for j in range(n):
        d = c[j][j] - sum(lower[j][k] ** 2 for k in range(j))
        if d < -PSD_TOL:
            raise ValueError('correlation matrix is not positive semidefinite')
        if d <= PSD_TOL:
            for i in range(j + 1, n):
                residual = c[i][j] - sum(lower[i][k] * lower[j][k] for k in range(j))
                if abs(residual) > 1e-9:
                    raise ValueError('correlation matrix is not positive semidefinite')
            continue
        rank += 1
        lower[j][j] = math.sqrt(d)
        for i in range(j + 1, n):
            lower[i][j] = (c[i][j] - sum(lower[i][k] * lower[j][k] for k in range(j))) / lower[j][j]
    return lower, rank


def validate_config(cfg, assumptions):
    """Validate settings against prepared V0.3 assumptions.

    Returns a normalized dict (volatility tuples per year, factor matrix L).
    Raises AssumptionError listing every problem.
    """
    errors = []
    if not isinstance(cfg, dict):
        raise AssumptionError(['simulation settings must be a JSON object'])
    for key in sorted(set(cfg) - KEYS):
        errors.append(f'unknown setting "{key}" (check spelling)')
    for key in sorted(KEYS - OPTIONAL - set(cfg)):
        errors.append(f'missing required setting "{key}"')
    if 'schema_version' in cfg and cfg['schema_version'] != SCHEMA_VERSION:
        errors.append(f'schema_version must be "{SCHEMA_VERSION}"')

    years = assumptions['forecast_years']
    scenario = cfg.get('anchor_scenario')
    if 'anchor_scenario' in cfg and scenario not in assumptions['scenarios']:
        errors.append(f'anchor_scenario {scenario!r} is not a scenario in the assumptions file')

    seed = cfg.get('seed')
    if 'seed' in cfg and (not isinstance(seed, int) or isinstance(seed, bool)
                          or not 0 <= seed < 2 ** 63):
        errors.append(f'seed must be a whole number from 0 to 2**63-1, got {seed!r}')
    count = cfg.get('path_count')
    if 'path_count' in cfg and (not isinstance(count, int) or isinstance(count, bool)
                                or not 1 <= count <= MAX_PATHS):
        errors.append(f'path_count must be a whole number from 1 to {MAX_PATHS}, got {count!r}')

    rho = cfg.get('persistence')
    if 'persistence' in cfg and (not _num(rho) or not 0 <= rho < 1):
        errors.append(f'persistence must be a number with 0 <= persistence < 1, got {rho!r}')

    vols = {}
    vol = cfg.get('volatility')
    if 'volatility' in cfg:
        if not isinstance(vol, dict):
            errors.append('volatility must be an object with revenue, ebitda_margin, reference_rate')
        else:
            for key in sorted(set(vol) - set(FACTORS)):
                errors.append(f'volatility: unknown factor "{key}"')
            for f in FACTORS:
                if f not in vol:
                    errors.append(f'volatility: missing "{f}"')
                else:
                    vols[f] = _series(f'volatility {f}', vol[f], years, 0.0, MAX_VOLATILITY[f],
                                      errors)

    bounds = {}
    b = cfg.get('bounds')
    if 'bounds' in cfg:
        if not isinstance(b, dict):
            errors.append('bounds must be an object with ebitda_margin and reference_rate')
        else:
            for key in sorted(set(b) - {'ebitda_margin', 'reference_rate'}):
                errors.append(f'bounds: unknown factor "{key}" (revenue is never clipped)')
            limits = {'ebitda_margin': (-math.inf, 1.0), 'reference_rate': (-1.0, 1.0)}
            for f, (lo_lim, hi_lim) in limits.items():
                pair = b.get(f)
                if not (isinstance(pair, list) and len(pair) == 2 and all(_num(x) for x in pair)):
                    errors.append(f'bounds {f} must be [lower, upper] finite numbers, got {pair!r}')
                elif not pair[0] < pair[1]:
                    errors.append(f'bounds {f}: lower must be below upper, got {pair}')
                elif pair[0] < lo_lim or pair[1] > hi_lim:
                    errors.append(f'bounds {f} must lie within [{lo_lim}, {hi_lim}], got {pair}')
                else:
                    bounds[f] = (float(pair[0]), float(pair[1]))

    lower = rank = None
    corr = cfg.get('correlation')
    if 'correlation' in cfg:
        shape_ok = (isinstance(corr, list) and len(corr) == 3
                    and all(isinstance(r, list) and len(r) == 3 for r in corr)
                    and all(_num(x) for r in corr for x in r))
        if not shape_ok:
            errors.append('correlation must be a 3x3 matrix of finite numbers '
                          '(order: revenue, ebitda_margin, reference_rate)')
        else:
            matrix_ok = True
            for i in range(3):
                if abs(corr[i][i] - 1) > SYMMETRY_TOL:
                    errors.append(f'correlation diagonal must be 1, got {corr[i][i]} at [{i}][{i}]')
                    matrix_ok = False
                for j in range(3):
                    if not -1 <= corr[i][j] <= 1:
                        errors.append(f'correlation [{i}][{j}] must be between -1 and 1')
                        matrix_ok = False
                    if abs(corr[i][j] - corr[j][i]) > SYMMETRY_TOL:
                        errors.append(f'correlation must be symmetric: [{i}][{j}] != [{j}][{i}]')
                        matrix_ok = False
            if matrix_ok:
                try:
                    lower, rank = psd_factor([[float(x) for x in r] for r in corr])
                except ValueError as exc:
                    errors.append(f'{exc}; it is rejected, not repaired')

    # Anchors must lie inside bounds so that zero volatility reproduces them exactly.
    if scenario in assumptions['scenarios'] and len(bounds) == 2:
        from ..inputs import anchor_series
        anchors = anchor_series(assumptions, assumptions['scenarios'][scenario])
        for f in ('ebitda_margin', 'reference_rate'):
            lo, hi = bounds[f]
            for t, v in enumerate(anchors[f]):
                if not lo <= v <= hi:
                    errors.append(f'anchor {f} in year {t + 1} ({v}) is outside bounds [{lo}, {hi}]')
        for t, v in enumerate(anchors['revenue']):
            if not v > 0:
                errors.append(f'revenue anchor in year {t + 1} must be positive, got {v}')

    if errors:
        raise AssumptionError(errors)
    return dict(schema_version=SCHEMA_VERSION, description=cfg.get('description', ''),
                anchor_scenario=scenario, seed=seed, path_count=count,
                volatility={f: vols[f] for f in FACTORS}, correlation=corr,
                correlation_factor=lower, correlation_rank=rank, persistence=float(rho),
                bounds=bounds)
