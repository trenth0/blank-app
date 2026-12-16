"""AASC-01: versioned, validated multi-period analyst forecast representation.

A forecast is a flat list of POINTS, one per (scenario, driver, period). Each point:

  deal_id, scenario_id ('bear'|'base'|'bull'), driver_id (registry), period_index (projected
  years 1..N; historical years 0, -1, ...), period_label, frequency ('annual' only),
  horizon ('projected'|'historical'), value (float, or None when missing), status
  ('present'|'missing'), unit, currency, classification ('primitive'|'derived', from the
  registry), source{type, workbook, sheet, cell, formula_status, cached_value, imported_value,
  original_source}, commentary, provenance{origin, note}.

Approval is NOT stored in a point: it is a separate, append-only ledger bound to the point's
full content and to the forecast version lineage (versions.py), so a changed value, source,
label or commentary can never keep an earlier approval.

Period identity: within one forecast version a period index has exactly one label and a label
exactly one index, across all scenarios and drivers (never re-mapped automatically).

Rules enforced here, never silently repaired: a missing value is not a zero; units and
currency must equal the driver's and are never converted; the frequency is never changed;
missing periods are never interpolated; values outside a driver's theoretical bounds are
refused, never clipped.
"""
import math

SCHEMA_VERSION = 'AASC-FORECAST-1'
SCENARIOS = ('bear', 'base', 'bull')
FREQUENCIES = ('annual',)
HORIZONS = ('projected', 'historical')
STATUSES = ('present', 'missing')
SOURCE_TYPES = ('manual', 'manual_edit', 'template_xlsx', 'template_csv', 'workbook_mapping',
                'synthetic_example')
FORMULA_STATUSES = (None, 'literal', 'formula_cached', 'formula_no_cached_value',
                    'error_value', 'text')
PROVENANCE_ORIGINS = ('analyst_manual', 'analyst_imported', 'analyst_edited',
                      'synthetic_example')
POINT_KEYS = ('scenario_id', 'driver_id', 'period_index', 'period_label', 'frequency',
              'horizon', 'value', 'status', 'unit', 'currency', 'classification', 'source',
              'commentary', 'provenance')
# magnitude above which a decimal value is likely a percentage typed as a number (18 for 18%)
PERCENT_AS_NUMBER_SUSPECT = 3.0


class AascError(ValueError):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__('AASC input is not valid:\n  - ' + '\n  - '.join(self.problems))


def _is_number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def point_key(p):
    return (p['scenario_id'], p['driver_id'], p['period_index'])


def check_raw(scenario_id, driver_id, period_index, value):
    """Problems with raw identifiers and a raw value BEFORE any coercion (untrusted input):
    a value must be None (missing) or a finite real number; booleans, text and containers are
    refused, never converted."""
    from .drivers import DRIVERS
    out = []
    if scenario_id not in SCENARIOS:
        out.append(f'scenario {scenario_id!r} is not one of {list(SCENARIOS)}')
    if not isinstance(driver_id, str) or driver_id not in DRIVERS:
        out.append(f'unknown driver {driver_id!r}')
    if isinstance(period_index, bool) or not isinstance(period_index, int):
        out.append(f'period index {period_index!r} must be a whole number')
    if value is not None and not _is_number(value):
        out.append(f'value {value!r} must be a finite number or missing (None); text, '
                   'booleans and other types are never converted')
    return out


def new_point(scenario_id, driver_id, period_index, value, source=None, commentary='',
              period_label=None, horizon=None, provenance=None):
    """A fully populated point with unit/currency/classification taken from the registry.
    value=None records a MISSING value (never a zero). Raw input is validated before any
    coercion."""
    from .drivers import DRIVERS
    problems = check_raw(scenario_id, driver_id, period_index, value)
    if problems:
        raise AascError(problems)
    d = DRIVERS[driver_id]
    return dict(
        scenario_id=scenario_id, driver_id=driver_id, period_index=period_index,
        period_label=period_label if period_label is not None else
        (f'Y{period_index}' if period_index >= 1 else f'H{abs(period_index)}'),
        frequency='annual', horizon=horizon or ('projected' if period_index >= 1 else 'historical'),
        value=None if value is None else float(value),
        status='missing' if value is None else 'present',
        unit=d['unit'], currency=d['currency'], classification=d['classification'],
        source=dict(source or dict(type='manual')), commentary=commentary,
        provenance=dict(provenance or dict(origin='analyst_manual', note='')))


def _source_problems(src, where):
    out = []
    if not isinstance(src, dict):
        return [f'{where}: source must be an object']
    if src.get('type') not in SOURCE_TYPES:
        out.append(f'{where}: unknown source type "{src.get("type")}"')
    if src.get('formula_status') not in FORMULA_STATUSES:
        out.append(f'{where}: unknown formula status "{src.get("formula_status")}"')
    for k in ('workbook', 'sheet', 'cell'):
        if src.get(k) is not None and not isinstance(src[k], str):
            out.append(f'{where}: source.{k} must be text')
    if src.get('type') in ('workbook_mapping', 'template_xlsx') and not (
            src.get('workbook') and src.get('sheet') and src.get('cell')):
        out.append(f'{where}: a workbook source needs workbook, worksheet and cell references')
    return out


def validate_points(points, deal_id=None):
    """All problems with a list of points (empty list = valid). Collects every problem."""
    from .drivers import DRIVERS
    out, seen = [], set()
    if not isinstance(points, (list, tuple)):
        return ['points must be a list']
    for i, p in enumerate(points):
        where = f'point {i + 1}'
        if not isinstance(p, dict):
            out.append(f'{where}: not an object')
            continue
        extra = sorted(set(p) - set(POINT_KEYS))
        miss = sorted(set(POINT_KEYS) - set(p))
        if extra or miss:
            out.append(f'{where}: unexpected fields {extra} / missing fields {miss}')
            continue
        d = DRIVERS.get(p['driver_id'])
        if p['scenario_id'] not in SCENARIOS:
            out.append(f'{where}: scenario "{p["scenario_id"]}" is not one of {list(SCENARIOS)}')
        if d is None:
            out.append(f'{where}: unknown driver "{p["driver_id"]}"')
            continue
        where = f'{p["scenario_id"]}/{p["driver_id"]}/period {p["period_index"]}'
        pi = p['period_index']
        if isinstance(pi, bool) or not isinstance(pi, int):
            out.append(f'{where}: period index must be a whole number')
        elif p['horizon'] not in HORIZONS:
            out.append(f'{where}: horizon must be one of {list(HORIZONS)}')
        elif (p['horizon'] == 'projected') != (pi >= 1):
            out.append(f'{where}: projected periods are 1..N, historical periods are 0, -1, ...')
        if p['frequency'] not in FREQUENCIES:
            out.append(f'{where}: frequency "{p["frequency"]}" is not supported (only '
                       f'{list(FREQUENCIES)}); no frequency conversion is performed')
        if p['unit'] != d['unit']:
            out.append(f'{where}: unit "{p["unit"]}" differs from the driver unit '
                       f'"{d["unit"]}"; no unit conversion is performed')
        if p['currency'] != d['currency']:
            out.append(f'{where}: currency "{p["currency"]}" must be {d["currency"]!r} for this '
                       'driver; no currency conversion is performed')
        if p['classification'] != d['classification']:
            out.append(f'{where}: classification must be "{d["classification"]}"')
        if p['status'] not in STATUSES:
            out.append(f'{where}: status must be one of {list(STATUSES)}')
        elif p['status'] == 'missing' and p['value'] is not None:
            out.append(f'{where}: a missing value must have no number')
        elif p['status'] == 'present' and not _is_number(p['value']):
            out.append(f'{where}: a present value must be a finite number '
                       f'(got {p["value"]!r}); missing is not zero')
        elif p['status'] == 'present':
            v = p['value']
            lo, hi = d['lower_bound'], d['upper_bound']
            if lo is not None and v < lo or hi is not None and v > hi:
                out.append(f'{where}: value {v} is outside the economic range of this driver '
                           f'[{lo}, {hi}] (never clipped)')
        out += _source_problems(p['source'], where)
        prov = p['provenance']
        if not isinstance(prov, dict) or prov.get('origin') not in PROVENANCE_ORIGINS:
            out.append(f'{where}: provenance.origin must be one of {list(PROVENANCE_ORIGINS)}')
        if not isinstance(p['commentary'], str) or not isinstance(p['period_label'], str):
            out.append(f'{where}: commentary and period label must be text')
        k = (p['scenario_id'], p['driver_id'], p['period_index'])
        if k in seen:
            out.append(f'{where}: duplicate point (conflicting values are never merged)')
        seen.add(k)
    out += period_identity_problems(points)
    if deal_id is not None and (not isinstance(deal_id, str) or not deal_id.strip()):
        out.append('deal identifier is required')
    return out


def period_identity_problems(points):
    """One period index has ONE label and one label ONE index, across every scenario and
    driver of a forecast version (AASC-I-R02). A conflict is refused, never re-mapped: the
    analyst corrects the labels or imports with an explicit replacement."""
    labels, indices, out = {}, {}, []
    for p in points if isinstance(points, (list, tuple)) else []:
        if not isinstance(p, dict) or not isinstance(p.get('period_label'), str):
            continue
        pi = p.get('period_index')
        if isinstance(pi, bool) or not isinstance(pi, int):
            continue
        where = f'{p.get("scenario_id")}/{p.get("driver_id")}'
        lab = p['period_label']
        if pi in labels and labels[pi][0] != lab:
            out.append(f'period {pi} is labelled "{labels[pi][0]}" ({labels[pi][1]}) but "{lab}" '
                       f'({where}): one period must have one label across all scenarios and '
                       'drivers (never re-mapped automatically)')
        labels.setdefault(pi, (lab, where))
        if lab in indices and indices[lab][0] != pi:
            out.append(f'label "{lab}" is used for period {indices[lab][0]} ({indices[lab][1]}) '
                       f'and period {pi} ({where}): one label must identify one period')
        indices.setdefault(lab, (pi, where))
    return list(dict.fromkeys(out))


def period_labels(points):
    """{period_index: period_label} of a valid forecast version."""
    return {p['period_index']: p['period_label'] for p in points}


def point_warnings(points):
    """Non-blocking observations the analyst should read: suspicious magnitudes (percent typed
    as a number), partial scenario coverage, period gaps (never interpolated)."""
    from .drivers import DRIVERS
    w = []
    by = {}
    for p in points:
        d = DRIVERS.get(p['driver_id'])
        if d is None:
            continue
        by.setdefault(p['driver_id'], {}).setdefault(p['scenario_id'], {})[p['period_index']] = p
        v = p['value']
        if (p['status'] == 'present' and d['unit'] == 'decimal'
                and abs(v) >= PERCENT_AS_NUMBER_SUSPECT):
            w.append(f'{p["scenario_id"]}/{p["driver_id"]}/period {p["period_index"]}: '
                     f'{v} is large for a decimal fraction (0.25 = 25%); check that a percentage '
                     'was not entered as a number')
    for drv, sc in by.items():
        for s in SCENARIOS:
            if s not in sc:
                w.append(f'{drv}: no {s} scenario values')
        proj = sorted({pi for s in sc.values() for pi in s if pi >= 1})
        if proj and proj != list(range(proj[0], proj[-1] + 1)):
            w.append(f'{drv}: projected periods {proj} have gaps; gaps are not interpolated')
        for s, rows in sc.items():
            miss = sorted(pi for pi, p in rows.items() if p['status'] == 'missing')
            if miss:
                w.append(f'{drv}/{s}: missing value(s) in period(s) {miss}')
            if proj and sorted(pi for pi in rows if pi >= 1) != proj:
                w.append(f'{drv}/{s}: covers periods {sorted(pi for pi in rows if pi >= 1)} '
                         f'while other scenarios of this driver cover {proj}')
    return w
