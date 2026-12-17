"""AASC-02: the standardized forecast template (CSV and XLSX) with exact round trip.

Long format, one row per (scenario, driver, period):

  schema, deal_id, scenario_id, driver_id, period_index, period_label, frequency, horizon,
  value, unit, currency, commentary

``schema`` must equal TEMPLATE_SCHEMA. A blank ``value`` is a MISSING value; the number 0 is a
zero. Numbers must be plain decimals: "10%", thousands separators and text are refused (never
parsed or converted). Unit and currency are required and must equal the driver's. Every
imported point keeps its source reference (file and row for CSV; workbook, worksheet and cell
for XLSX). A comment starting with = + - @ is written with a leading apostrophe (spreadsheet
formula-injection guard) and the apostrophe is removed again on import.
"""
import csv
import io

from .canonical import fingerprint
from .drivers import DRIVERS, UNITS, driver_ids, resolve_name
from .schema import SCENARIOS, AascError, new_point, point_key, point_warnings, validate_points

TEMPLATE_SCHEMA = 'AASC-FORECAST-TEMPLATE-1'
COLUMNS = ('schema', 'deal_id', 'scenario_id', 'driver_id', 'period_index', 'period_label',
           'frequency', 'horizon', 'value', 'unit', 'currency', 'commentary')
MAX_CSV_BYTES = 5 * 1024 * 1024
MAX_ROWS = 20000
SHEET = 'Forecast'
_INJECT = ('=', '+', '-', '@')


def _guard(text):
    return "'" + text if text[:1] in _INJECT else text


def _unguard(text):
    return text[1:] if text[:1] == "'" and text[1:2] in _INJECT else text


def _fmt(v):
    return '' if v is None else repr(float(v))


def _rows(points, deal_id):
    for p in sorted(points, key=point_key):
        yield [TEMPLATE_SCHEMA, deal_id, p['scenario_id'], p['driver_id'], str(p['period_index']),
               p['period_label'], p['frequency'], p['horizon'], _fmt(p['value']), p['unit'],
               p['currency'] or '', _guard(p['commentary'])]


def blank_points(deal_id, periods=5, drivers=None):
    """A blank template skeleton: every value MISSING (never zero), nothing pre-filled."""
    drivers = drivers or [d for d in driver_ids('primitive')]
    return [new_point(s, d, i, None) for d in drivers for s in SCENARIOS
            for i in range(1, periods + 1)]


def to_csv(points, deal_id):
    buf = io.StringIO(newline='')
    w = csv.writer(buf, lineterminator='\n')
    w.writerow(COLUMNS)
    w.writerows(_rows(points, deal_id))
    return buf.getvalue()


def _parse_number(text, where, problems):
    t = text.strip()
    if t == '':
        return None
    if any(c in t for c in '%,$ ') or t.lower() in ('nan', 'inf', '-inf', 'infinity', 'n/a', 'na'):
        problems.append(f'{where}: "{text}" is not a plain number (no percent signs, separators, '
                        'currency symbols or text are parsed or converted)')
        return 'ERR'
    try:
        return float(t)
    except ValueError:
        problems.append(f'{where}: "{text}" is not a number')
        return 'ERR'


def _build(records, source_for, deal_id=None):
    """records: list of dict(schema, deal_id, scenario_id, driver_id, period_index, period_label,
    frequency, horizon, value (str|float|None), unit, currency, commentary, row, cell,
    formula_status). Returns the import result dict."""
    problems, warnings, points, deals = [], [], [], set()
    if len(records) > MAX_ROWS:
        return dict(points=[], problems=[f'more than {MAX_ROWS} rows'], warnings=[],
                    status='blocked', rows=len(records), deal_id=None)
    for r in records:
        w = f'row {r["row"]}'
        if r['schema'] != TEMPLATE_SCHEMA:
            problems.append(f'{w}: schema "{r["schema"]}" is not {TEMPLATE_SCHEMA}')
            continue
        deals.add(r['deal_id'])
        name = r['driver_id']
        if name not in DRIVERS:
            kind, res = resolve_name(name)
            if kind in ('ambiguous', 'ambiguous_alias'):
                problems.append(f'{w}: driver name "{name}" is ambiguous (could be {res}); use '
                                'the exact driver id')
            else:
                problems.append(f'{w}: unknown driver "{name}"')
            continue
        if r['scenario_id'] not in SCENARIOS:
            problems.append(f'{w}: unknown scenario "{r["scenario_id"]}"')
            continue
        try:
            pidx = int(str(r['period_index']).strip())
        except ValueError:
            problems.append(f'{w}: period index "{r["period_index"]}" is not a whole number')
            continue
        value = r['value'] if not isinstance(r['value'], str) else _parse_number(
            r['value'], w, problems)
        if value == 'ERR':
            continue
        d = DRIVERS[name]
        if r['unit'] not in UNITS:
            problems.append(f'{w}: unit "{r["unit"]}" is not a supported unit '
                            f'({list(UNITS)}); no conversion is performed')
            continue
        p = new_point(r['scenario_id'], name, pidx, value, source=source_for(r),
                      commentary=_unguard(r['commentary'] or ''),
                      period_label=r['period_label'] or None, horizon=r['horizon'] or None,
                      provenance=dict(origin='analyst_imported', note='standardized template'))
        # the file's own declarations must match the driver; they are checked, never converted
        p['unit'] = r['unit']
        p['currency'] = r['currency'] or None
        p['frequency'] = r['frequency'] or 'annual'
        points.append(p)
        if value is None:
            warnings.append(f'{w}: {r["scenario_id"]}/{name}/period {pidx} has no value: '
                            'recorded as MISSING, not zero')
    if len(deals) > 1:
        problems.append(f'the file contains several deal identifiers {sorted(deals)}')
    if deal_id and deals and deals != {deal_id}:
        problems.append(f'file deal identifier {sorted(deals)} differs from the deal "{deal_id}"')
    deal = next(iter(deals)) if len(deals) == 1 else None
    if not problems:
        problems += validate_points(points, deal)
    if not problems:
        warnings += point_warnings(points)
    return dict(points=sorted(points, key=point_key) if not problems else [], problems=problems,
                warnings=list(dict.fromkeys(warnings)),
                status='blocked' if problems else 'ready', rows=len(records), deal_id=deal)


def parse_csv(text, filename='forecast.csv', deal_id=None):
    if isinstance(text, bytes):
        try:
            text = text.decode('utf-8-sig')
        except UnicodeDecodeError:
            return dict(points=[], problems=['the file is not UTF-8 text'], warnings=[],
                        status='blocked', rows=0, deal_id=None)
    if len(text) > MAX_CSV_BYTES:
        return dict(points=[], problems=['file larger than 5 MB'], warnings=[], status='blocked',
                    rows=0, deal_id=None)
    rd = csv.reader(io.StringIO(text, newline=''))
    try:
        header = next(rd)
    except StopIteration:
        return dict(points=[], problems=['the file is empty'], warnings=[], status='blocked',
                    rows=0, deal_id=None)
    if tuple(h.strip() for h in header) != COLUMNS:
        return dict(points=[], problems=[f'the header must be exactly {list(COLUMNS)}'],
                    warnings=[], status='blocked', rows=0, deal_id=None)
    recs = []
    for n, row in enumerate(rd, 2):
        if not any(c.strip() for c in row):
            continue
        if len(row) != len(COLUMNS):
            recs.append(dict(schema='?', row=n))
            continue
        recs.append(dict(zip(COLUMNS, row), row=n))
    bad = [r for r in recs if r['schema'] == '?']
    if bad:
        return dict(points=[], problems=[f'row {r["row"]}: wrong number of columns' for r in bad],
                    warnings=[], status='blocked', rows=len(recs), deal_id=None)
    return _build(recs, lambda r: dict(type='template_csv', workbook=filename, sheet=None,
                                       cell=f'row {r["row"]}', formula_status='literal'),
                  deal_id)


def to_xlsx(points, deal_id):
    """The XLSX template (needs openpyxl): 'Forecast' sheet in the long format plus a
    'Drivers' reference sheet and 'README'."""
    from .workbook import _openpyxl
    ox = _openpyxl()
    wb = ox.Workbook()
    ws = wb.active
    ws.title = SHEET
    ws.append(list(COLUMNS))
    for row in _rows(points, deal_id):
        out = []
        for i, c in enumerate(row):
            if COLUMNS[i] == 'value':
                out.append(None if c == '' else float(c))
            elif COLUMNS[i] == 'period_index':
                out.append(int(c))
            else:
                out.append(c)
        ws.append(out)
    for r in ws.iter_rows(min_row=2):                  # strings stay strings (never formulas)
        for c in r:
            if isinstance(c.value, str):
                c.data_type = 's'
    ref = wb.create_sheet('Drivers')
    ref.append(['driver_id', 'name', 'unit', 'currency', 'classification', 'adverse_direction',
                'definition'])
    for k, d in DRIVERS.items():
        ref.append([k, d['name'], d['unit'], d['currency'] or '', d['classification'],
                    d['adverse_direction'], d['definition']])
    rd = wb.create_sheet('README')
    for line in ('AASC analyst forecast template (synthetic example data unless you replace it).',
                 'One row per scenario, driver and period. A blank value is MISSING, not zero.',
                 'Decimal drivers are fractions (0.25 = 25%); money is USD millions.',
                 'Do not use percent signs, separators or text in the value column.',
                 'Macros and external links are not accepted; formulas are read as cached results.'):
        rd.append([line])
    bio = io.BytesIO()
    wb.save(bio)
    return bio.getvalue()


def parse_xlsx(data, filename='forecast.xlsx', deal_id=None):
    from .workbook import Workbook
    wb = Workbook(data, filename)
    if SHEET not in wb.sheetnames:
        return dict(points=[], problems=[f'worksheet "{SHEET}" not found (template sheet)'],
                    warnings=[], status='blocked', rows=0, deal_id=None, flags=dict(wb.flags))
    from .workbook import classify, index_to_col
    try:
        grid = wb.grid(SHEET, len(COLUMNS))
    except AascError as e:
        return dict(points=[], problems=e.problems, warnings=[], status='blocked', rows=0,
                    deal_id=None, flags=dict(wb.flags))
    hdr = [str(c[0]).strip() if c[0] is not None else '' for c in grid[0]] if grid else []
    if tuple(hdr[:len(COLUMNS)]) != COLUMNS:
        return dict(points=[], problems=[f'the "{SHEET}" header must be exactly {list(COLUMNS)}'],
                    warnings=[], status='blocked', rows=0, deal_id=None, flags=dict(wb.flags))
    recs, extra_problems, extra_warnings = [], [], []
    vcol = COLUMNS.index('value') + 1
    for row, cells in enumerate(grid[1:], 2):
        raw = [c[0] for c in cells]
        if all(v is None for v in raw):
            continue
        rec = {COLUMNS[i]: ('' if raw[i] is None else str(raw[i])) for i in range(len(COLUMNS))
               if COLUMNS[i] != 'value'}
        ref = f'{index_to_col(vcol)}{row}'
        value, status, info = classify(cells[vcol - 1], SHEET, ref, False)
        if status in ('error_value', 'text'):
            extra_problems.append(f'row {row}: value cell is {status.replace("_", " ")} '
                                  f'"{info.get("cached_repr")}" (never parsed or converted)')
            continue
        if status == 'formula_cached':
            extra_warnings.append(f'row {row}: value is a CACHED formula result, not '
                                  'independently calculated')
        elif status == 'formula_no_cached_value':
            extra_warnings.append(f'row {row}: formula without a cached result: MISSING, not zero')
        rec.update(row=row, value=value, formula_status=status, cell=ref)
        recs.append(rec)

    def src(r):
        fs = {'empty': None}.get(r['formula_status'], r['formula_status'])
        return dict(type='template_xlsx', workbook=filename, sheet=SHEET, cell=r['cell'],
                    formula_status=fs, workbook_sha256=wb.flags['sha256'],
                    cached_value=r['value'] if r['formula_status'] == 'formula_cached' else None)
    res = _build(recs, src, deal_id)
    res['problems'] = extra_problems + res['problems']
    res['warnings'] = list(dict.fromkeys(extra_warnings + res['warnings']))
    if extra_problems:
        res['status'], res['points'] = 'blocked', []
    if wb.flags['external_links']:
        res['warnings'].append('the workbook contains external links: never followed')
    res['flags'] = dict(wb.flags)
    return res


def points_fingerprint(points):
    return fingerprint(sorted(points, key=point_key))
