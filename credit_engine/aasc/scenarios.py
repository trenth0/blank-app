"""AASC-01/08 (initial interfaces): independent deterministic scenarios and reconciliation.

The original bear, base and bull scenarios stay independently inspectable and executable:
``operating_years`` turns ONE scenario of a forecast version into the production workspace's
yearly operating rows (canonical keys; money in USD millions; decimals), refusing, with the
list of what is missing, rather than interpolating or defaulting anything.
``reconcile_operating`` compares a scenario with an existing workspace operating forecast and
only REPORTS differences: it never modifies either side.
"""
from .drivers import DRIVERS, driver_ids
from .schema import SCENARIOS, AascError

TOLERANCE = 1e-12


def scenario_series(snapshot, scenario):
    """{driver_id: {period_index: value-or-None}} for one scenario of a snapshot."""
    if scenario not in SCENARIOS:
        raise AascError(f'unknown scenario "{scenario}"')
    out = {}
    for p in snapshot.points:
        if p['scenario_id'] == scenario:
            out.setdefault(p['driver_id'], {})[p['period_index']] = p['value']
    return out


def projected_periods(snapshot):
    return sorted({p['period_index'] for p in snapshot.points if p['period_index'] >= 1})


def operating_years(snapshot, scenario):
    """(years, missing): years = list of dicts keyed by the canonical operating keys, one per
    projected period 1..N; missing = list of '<driver> period <n>' that are absent or missing.
    If anything is missing, years is None (a partial scenario is never executed)."""
    series = scenario_series(snapshot, scenario)
    periods = projected_periods(snapshot)
    if not periods or periods != list(range(1, periods[-1] + 1)):
        return None, ['projected periods are absent or have gaps (no interpolation)']
    keys = driver_ids('canonical')
    missing = [f'{k} period {i}' for k in keys for i in periods
               if series.get(k, {}).get(i) is None]
    if missing:
        return None, missing
    return [{DRIVERS[k]['engine_key']: series[k][i] for k in keys} for i in periods], []


def reconcile_operating(snapshot, scenario, rows):
    """Compare one scenario with workspace operating rows (list of dicts, one per year, canonical
    keys). Returns a list of dict(driver_id, period_index, aasc, workspace, difference, status)
    with status 'equal', 'differs', 'missing_in_aasc' or 'missing_in_workspace'. Read-only."""
    series = scenario_series(snapshot, scenario)
    out = []
    for k in driver_ids('canonical'):
        ek = DRIVERS[k]['engine_key']
        n = max(len(rows), max((i for i in series.get(k, {}) if i >= 1), default=0))
        for i in range(1, n + 1):
            a = series.get(k, {}).get(i)
            w = rows[i - 1].get(ek) if i - 1 < len(rows) else None
            if a is None and w is None:
                continue
            if a is None:
                st, diff = 'missing_in_aasc', None
            elif w is None:
                st, diff = 'missing_in_workspace', None
            else:
                diff = a - w
                st = 'equal' if abs(diff) <= TOLERANCE else 'differs'
            out.append(dict(driver_id=k, period_index=i, aasc=a, workspace=w, difference=diff,
                            status=st))
    return out
