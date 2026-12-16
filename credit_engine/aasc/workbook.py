"""AASC-02: safe workbook reading and explicit cell-range mapping.

SAFETY. Workbooks are untrusted input. This module never executes anything: no macros (any
macro-enabled workbook is REFUSED), no external links (never followed; formulas that
reference them are flagged), no formula evaluation (a formula's CACHED result is read and
labelled as a cached result, never recomputed or treated as independently calculated). Size and
structure limits, and a refusal of XML DOCTYPE / ENTITY declarations, bound resource use. The
optional ``openpyxl`` dependency is imported only here and only when a workbook is read.

WHAT IS SUPPORTED. (1) the standardized forecast template (template.py) and (2) EXPLICIT
mappings: the analyst names, for each driver and scenario, a sheet, a start cell, a direction
(row or column) and a number of periods, and confirms the unit and currency. NOT SUPPORTED:
automatic discovery of drivers, evaluation of arbitrary formulas, macros, external links,
pivot tables, named-range resolution, unit or currency conversion, frequency conversion,
quarterly-to-annual aggregation, text such as "10%" (never parsed), dates, array formulas as
values, Excel what-if tables.

RESOURCE POLICY (AASC-I-R05). Enforced before and while reading: file size <= 20 MB; total
expanded size <= 50 MB; <= 500 package parts; per-part compression ratio <= 100 (parts over
1 MB), against zip bombs; EVERY XML part is streamed in full and refused if it declares a
DOCTYPE or ENTITY; <= 50 worksheets; workbooks are opened in openpyxl's streaming READ-ONLY
mode (two passes: formulas and cached values), and only the bounding box of the requested
cells is read, at most 250,000 cells per read; a template sheet may have at most 20,000 rows.
These limits bound memory and time for ordinary files. They are NOT a guarantee: the importer
is not safe against all malicious workbooks (it relies on openpyxl and Python's XML parser),
and real third-party workbooks need a separate security review before production use.

Cell classes: 'literal' (a typed number), 'formula_cached' (a formula whose cached numeric
result is read), 'formula_no_cached_value' (never calculated or saved: the value is MISSING,
not zero), 'error_value' (#REF!, #DIV/0!, ...: blocks the import), 'text' (blocks the import),
and empty (MISSING, warned).
"""
import hashlib
import io
import re
import zipfile

from .drivers import DRIVERS, UNITS, resolve_name
from .schema import (SCENARIOS, AascError, new_point, point_key, point_warnings,
                     validate_points)

MAX_BYTES = 20 * 1024 * 1024
MAX_UNCOMPRESSED = 50 * 1024 * 1024
MAX_PARTS = 500
MAX_COMPRESSION_RATIO = 100
RATIO_CHECK_FROM = 1024 * 1024
MAX_SHEETS = 50
MAX_READ_CELLS = 250_000
MAX_TEMPLATE_ROWS = 20_000
SCAN_CHUNK = 65536
MAX_PERIODS = 40
CELL_RE = re.compile(r'^([A-Za-z]{1,3})([1-9][0-9]{0,6})$')
ERROR_VALUES = ('#NULL!', '#DIV/0!', '#VALUE!', '#REF!', '#NAME?', '#NUM!', '#N/A',
                '#GETTING_DATA')
EXTERNAL_REF = re.compile(r"\[[^\]]*\]|https?://|file:|\\\\", re.I)


class AascImportError(AascError):
    """The workbook or file was refused (not a validation problem of the content)."""


def _openpyxl():
    try:
        import openpyxl
        return openpyxl
    except ImportError:
        raise AascImportError('reading Excel workbooks needs the optional dashboard '
                              'dependency "openpyxl" (pip install .[dashboard]); the CSV '
                              'template needs no extra dependency')


def col_to_index(letters):
    n = 0
    for ch in letters.upper():
        n = n * 26 + (ord(ch) - 64)
    return n


def index_to_col(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def parse_cell(ref):
    m = CELL_RE.match(str(ref).strip())
    if not m:
        raise AascError(f'"{ref}" is not a cell reference such as B7')
    return col_to_index(m.group(1)), int(m.group(2))


def scan_zip(data, filename=''):
    """Structural safety scan of a workbook package; returns flags or raises AascImportError."""
    if len(data) > MAX_BYTES:
        raise AascImportError(f'file larger than {MAX_BYTES // (1024 * 1024)} MB')
    low = (filename or '').lower()
    if low.endswith(('.xlsm', '.xlsb', '.xls', '.xltm')):
        raise AascImportError(f'{filename}: macro-enabled or legacy binary workbooks are not '
                              'accepted; save a macro-free .xlsx')
    if not zipfile.is_zipfile(io.BytesIO(data)):
        raise AascImportError('not an .xlsx workbook (unsupported or corrupted file)')
    flags = dict(macros=False, external_links=False, sha256=hashlib.sha256(data).hexdigest())
    try:
        zf = zipfile.ZipFile(io.BytesIO(data))
    except zipfile.BadZipFile:
        raise AascImportError('corrupted workbook package')
    infos = zf.infolist()
    if len(infos) > MAX_PARTS:
        raise AascImportError('workbook has too many parts')
    if sum(i.file_size for i in infos) > MAX_UNCOMPRESSED:
        raise AascImportError('workbook expands to more than the permitted size')
    for i in infos:
        if i.file_size > RATIO_CHECK_FROM and i.file_size > MAX_COMPRESSION_RATIO * max(
                i.compress_size, 1):
            raise AascImportError(f'{i.filename}: compression ratio above '
                                  f'{MAX_COMPRESSION_RATIO}:1 is refused (zip bomb guard)')
    for i in infos:
        n = i.filename
        if n.startswith('/') or '..' in n.split('/'):
            raise AascImportError('workbook contains an unsafe path')
        if 'vbaproject' in n.lower() or n.lower().startswith('xl/macrosheets'):
            raise AascImportError('macro-enabled content found: the workbook is refused '
                                  '(macros are never executed or read)')
        if n.lower().startswith('xl/externallinks/'):
            flags['external_links'] = True
        if n.lower().endswith(('.xml', '.rels', '.vml')):
            _scan_xml(zf, i)
    try:
        ct = zf.read('[Content_Types].xml').lower()
    except KeyError:
        raise AascImportError('not an Office workbook ([Content_Types].xml missing)')
    if b'macroenabled' in ct:
        raise AascImportError('macro-enabled workbook is refused')
    if b'spreadsheetml' not in ct:
        raise AascImportError('not a spreadsheet package')
    return flags


def _scan_xml(zf, info):
    """Stream the WHOLE part (bounded by the expanded-size limit) for DOCTYPE / ENTITY."""
    tail = b''
    with zf.open(info) as fh:
        while True:
            chunk = fh.read(SCAN_CHUNK)
            if not chunk:
                return
            low = (tail + chunk).lower()
            if b'<!entity' in low or b'<!doctype' in low:
                raise AascImportError(f'{info.filename}: XML DOCTYPE/ENTITY declarations are '
                                      'refused')
            tail = low[-16:]


class Workbook:
    """A safely opened workbook: formulas and cached values side by side, streamed in
    read-only mode; only requested cells are kept."""

    def __init__(self, data, filename):
        self.filename = filename or 'workbook.xlsx'
        self.flags = scan_zip(data, self.filename)
        ox = _openpyxl()
        try:
            self._f = ox.load_workbook(io.BytesIO(data), read_only=True, data_only=False,
                                       keep_vba=False, keep_links=False)
            self._v = ox.load_workbook(io.BytesIO(data), read_only=True, data_only=True,
                                       keep_vba=False, keep_links=False)
            names = list(self._f.sheetnames)
            if len(names) > MAX_SHEETS:
                raise AascImportError('workbook has too many worksheets')
            self._sheets = [dict(name=ws.title, state=getattr(ws, 'sheet_state', 'visible'),
                                 rows=ws.max_row, columns=ws.max_column)
                            for ws in self._f.worksheets]
            p = self._f.properties
            calc = getattr(self._f, 'calculation', None)
        except AascImportError:
            raise
        except Exception as e:                       # corrupt package, bad XML, ...
            raise AascImportError(f'the workbook could not be read safely: '
                                  f'{type(e).__name__}')
        self.flags.update(
            last_modified=str(getattr(p, 'modified', '') or ''),
            full_calc_on_load=bool(getattr(calc, 'fullCalcOnLoad', False)))
        self._cache = {}

    @property
    def sheetnames(self):
        return [x['name'] for x in self._sheets]

    @property
    def sheets(self):
        return [dict(x) for x in self._sheets]

    def _state(self, sheet):
        return next(x['state'] for x in self._sheets if x['name'] == sheet)

    def _read_box(self, sheet, min_row, max_row, min_col, max_col, keep=None):
        """Stream one rectangle from both passes; returns {(col, row): (raw, data_type,
        number_format, cached)} for the coordinates in ``keep`` (all when None)."""
        if (max_row - min_row + 1) * (max_col - min_col + 1) > MAX_READ_CELLS:
            raise AascError(f'the requested cells of "{sheet}" span more than {MAX_READ_CELLS:,} '
                            'cells; map a smaller area')
        out = {}
        try:
            fr = self._f[sheet].iter_rows(min_row=min_row, max_row=max_row, min_col=min_col,
                                          max_col=max_col)
            vr = self._v[sheet].iter_rows(min_row=min_row, max_row=max_row, min_col=min_col,
                                          max_col=max_col)
            for r_off, (frow, vrow) in enumerate(zip(fr, vr)):
                for c_off, (cf, cv) in enumerate(zip(frow, vrow)):
                    xy = (min_col + c_off, min_row + r_off)
                    if keep is None or xy in keep:
                        out[xy] = (cf.value, getattr(cf, 'data_type', None),
                                   getattr(cf, 'number_format', None), cv.value)
        except AascError:
            raise
        except Exception as e:
            raise AascImportError(f'the workbook could not be read safely: {type(e).__name__}')
        return out

    def prefetch(self, sheet, refs):
        """Read many cells of one sheet in a single bounded pass."""
        if sheet not in self.sheetnames:
            raise AascError(f'worksheet "{sheet}" does not exist')
        coords = {parse_cell(r) for r in refs}
        need = {xy for xy in coords if (sheet, xy) not in self._cache}
        if not need:
            return
        cols = [c for c, _ in need]
        rows = [r for _, r in need]
        got = self._read_box(sheet, min(rows), max(rows), min(cols), max(cols), need)
        for xy in need:
            self._cache[(sheet, xy)] = got.get(xy, (None, None, None, None))

    def raw(self, sheet, ref):
        self.prefetch(sheet, [ref])
        return self._cache[(sheet, parse_cell(ref))]

    def grid(self, sheet, ncols, max_rows=None):
        """All rows of the first ``ncols`` columns (template reading). Streams every row of the
        sheet (the declared dimension is not trusted, so no row is silently skipped) and
        refuses a sheet with more than MAX_TEMPLATE_ROWS rows."""
        limit = MAX_TEMPLATE_ROWS if max_rows is None else max_rows
        if sheet not in self.sheetnames:
            raise AascError(f'worksheet "{sheet}" does not exist')
        rows = []
        try:
            for book in (self._f, self._v):
                book[sheet].reset_dimensions()       # never stop at a declared dimension
            fr = self._f[sheet].iter_rows(min_row=1, min_col=1, max_col=ncols)
            vr = self._v[sheet].iter_rows(min_row=1, min_col=1, max_col=ncols)
            for frow, vrow in zip(fr, vr):
                if len(rows) >= limit:
                    raise AascError(f'"{sheet}" has more than {limit:,} rows; larger templates '
                                    'are refused')
                cells = [(cf.value, getattr(cf, 'data_type', None),
                          getattr(cf, 'number_format', None), cv.value)
                         for cf, cv in zip(frow, vrow)]
                cells += [(None, None, None, None)] * (ncols - len(cells))
                rows.append(cells)
        except AascError:
            raise
        except Exception as e:
            raise AascImportError(f'the workbook could not be read safely: {type(e).__name__}')
        return rows

    def cell(self, sheet, ref):
        """(value, status, info) for one cell. value is a float or None (MISSING, never
        zero); status in the classes of the module docstring or 'empty'."""
        if sheet not in self.sheetnames:
            raise AascError(f'worksheet "{sheet}" does not exist')
        return classify(self.raw(sheet, ref), sheet, ref, self._state(sheet) != 'visible')

    def label(self, sheet, ref):
        v = self.raw(sheet, ref)[3]
        return None if v is None else str(v)[:80]


def classify(cell, sheet, ref, hidden):
    """(value, status, info) from one (raw, data_type, number_format, cached) tuple."""
    raw, dtype, fmt, cached = cell
    info = dict(sheet=sheet, cell=ref, hidden_sheet=hidden, number_format=fmt,
                external_reference=False)
    is_formula = dtype == 'f' or (isinstance(raw, str) and raw.startswith('='))
    if is_formula:
        text = raw if isinstance(raw, str) else str(getattr(raw, 'text', '')) or '<array/table formula>'
        info['external_reference'] = bool(EXTERNAL_REF.search(text))
        if cached is None:
            return None, 'formula_no_cached_value', info
        if isinstance(cached, bool):
            return None, 'text', dict(info, cached_repr=repr(cached))
        if isinstance(cached, (int, float)):
            return float(cached), 'formula_cached', dict(info, cached_value=float(cached))
        if isinstance(cached, str) and cached in ERROR_VALUES:
            return None, 'error_value', dict(info, cached_repr=cached)
        return None, 'text', dict(info, cached_repr=str(cached)[:40])
    if raw is None:
        return None, 'empty', info
    if isinstance(raw, bool):
        return None, 'text', dict(info, cached_repr=repr(raw))
    if isinstance(raw, (int, float)):
        return float(raw), 'literal', info
    if isinstance(raw, str) and raw in ERROR_VALUES:
        return None, 'error_value', dict(info, cached_repr=raw)
    return None, 'text', dict(info, cached_repr=str(raw)[:40])



# --------------------------------------------------------------------------- mapping
MAP_KEYS = ('driver_id', 'scenario_id', 'sheet', 'start_cell', 'orientation', 'periods',
            'first_period_index', 'unit', 'currency')


def validate_mapping(rows):
    """Problems with the mapping specification itself (before any cell is read)."""
    out, seen = [], {}
    if not isinstance(rows, list) or not rows:
        return ['the mapping has no rows']
    for i, m in enumerate(rows, 1):
        w = f'mapping row {i}'
        if not isinstance(m, dict):
            out.append(f'{w}: not an object')
            continue
        miss = [k for k in MAP_KEYS if k not in m]
        if miss:
            out.append(f'{w}: missing {miss}')
            continue
        d = DRIVERS.get(m['driver_id'])
        if d is None:
            out.append(f'{w}: unknown driver "{m["driver_id"]}"')
            continue
        if m['scenario_id'] not in SCENARIOS:
            out.append(f'{w}: scenario must be one of {list(SCENARIOS)}')
        if m['orientation'] not in ('row', 'column'):
            out.append(f'{w}: orientation must be "row" or "column"')
        if (isinstance(m['periods'], bool) or not isinstance(m['periods'], int)
                or not 1 <= m['periods'] <= MAX_PERIODS):
            out.append(f'{w}: periods must be a whole number 1..{MAX_PERIODS}')
        if isinstance(m['first_period_index'], bool) or not isinstance(m['first_period_index'], int) \
                or m['first_period_index'] < 1:
            out.append(f'{w}: first period index must be a whole number >= 1')
        if m['unit'] not in UNITS or m['unit'] != d['unit']:
            out.append(f'{w}: unit "{m["unit"]}" must be confirmed as "{d["unit"]}" for '
                       f'{d["name"]}; no unit conversion is performed')
        if m['currency'] != d['currency']:
            out.append(f'{w}: currency "{m["currency"]}" must be {d["currency"]!r} for '
                       f'{d["name"]}; no currency conversion is performed')
        try:
            parse_cell(m['start_cell'])
        except AascError as e:
            out.append(f'{w}: {e.problems[0]}')
        k = (m['driver_id'], m['scenario_id'])
        if k in seen:
            out.append(f'{w}: {m["driver_id"]}/{m["scenario_id"]} is already mapped by row '
                       f'{seen[k]} (conflicting mappings are never merged)')
        seen[k] = i
    return out


def _cells(m):
    c0, r0 = parse_cell(m['start_cell'])
    for j in range(m['periods']):
        c, r = (c0 + j, r0) if m['orientation'] == 'row' else (c0, r0 + j)
        yield m['first_period_index'] + j, f'{index_to_col(c)}{r}'


def preview_mapping(wb, mapping, deal_id, period_labels=None):
    """Read the mapped cells and build an import PREVIEW (nothing is stored).

    ``period_labels`` ({period_index: label}, normally the working forecast's) gives the mapped
    periods the SAME identity as the forecast they will be merged into; indices without a label
    get the default label 'Y<n>' and the preview lists them.

    Returns dict(points, cells, problems (blocking), warnings, flags, status) where status is
    'ready' (no blocking problem) or 'blocked'. Empty cells and formulas without a cached value
    become MISSING values with a warning, never zeros."""
    problems = validate_mapping(mapping)
    warnings, points, cells = [], [], []
    if not isinstance(deal_id, str) or not deal_id.strip():
        problems.append('deal identifier is required')
    if problems:
        return dict(points=[], cells=[], problems=problems, warnings=[], flags=dict(wb.flags),
                    status='blocked')
    flags = wb.flags
    if flags['external_links']:
        warnings.append('the workbook contains external links: they are never followed; any '
                        'formula using them is flagged and only its cached result is read')
    if flags.get('full_calc_on_load'):
        warnings.append('the workbook is flagged "recalculate on load": cached results may be '
                        'stale relative to the inputs; verify them in Excel')
    labels = dict(period_labels or {})
    by_sheet = {}
    for m in mapping:
        by_sheet.setdefault(m['sheet'], []).extend(ref for _, ref in _cells(m))
    for sheet, refs in by_sheet.items():
        if sheet in wb.sheetnames:
            try:
                wb.prefetch(sheet, refs)
            except AascImportError:
                raise
            except AascError as e:
                problems.append(f'worksheet "{sheet}": {e.problems[0]}')
    if problems:
        return dict(points=[], cells=[], problems=problems, warnings=[], flags=dict(wb.flags),
                    status='blocked')
    cell_owner = {}
    n_formula = n_nocache = 0
    for mi, m in enumerate(mapping, 1):
        d = DRIVERS[m['driver_id']]
        for pidx, ref in _cells(m):
            try:
                value, status, info = wb.cell(m['sheet'], ref)
            except AascError as e:
                problems.append(f'mapping row {mi}: {e.problems[0]}')
                break
            key = (m['sheet'], ref)
            if key in cell_owner and cell_owner[key] != (m['driver_id'], m['scenario_id']):
                warnings.append(f'{m["sheet"]}!{ref} is mapped to two different drivers/scenarios '
                                f'({cell_owner[key]} and {(m["driver_id"], m["scenario_id"])}): '
                                'ambiguous mapping')
            cell_owner[key] = (m['driver_id'], m['scenario_id'])
            if info['hidden_sheet']:
                warnings.append(f'{m["sheet"]} is a hidden worksheet')
            if info['external_reference']:
                warnings.append(f'{m["sheet"]}!{ref}: formula references another workbook; '
                                'only its cached result is read')
            if status in ('formula_cached', 'formula_no_cached_value'):
                n_formula += 1
            if status == 'formula_no_cached_value':
                n_nocache += 1
                warnings.append(f'{m["sheet"]}!{ref}: formula has no cached result (never '
                                'calculated or saved): recorded as MISSING, not zero')
            elif status == 'formula_cached':
                warnings.append(f'{m["sheet"]}!{ref}: formula result is a CACHED value read from '
                                'the file, not independently calculated')
            elif status == 'empty':
                warnings.append(f'{m["sheet"]}!{ref}: empty cell: recorded as MISSING, not zero')
            elif status == 'error_value':
                problems.append(f'{m["sheet"]}!{ref}: error value {info.get("cached_repr")}')
            elif status == 'text':
                problems.append(f'{m["sheet"]}!{ref}: text "{info.get("cached_repr")}" is not a '
                                'number (text such as "10%" is never parsed or converted)')
            if status in ('literal', 'formula_cached') and d['unit'] == 'decimal' \
                    and '%' not in (info.get('number_format') or '') and abs(value) >= 3.0:
                warnings.append(f'{m["sheet"]}!{ref}: value {value} is large for a decimal '
                                'fraction and the cell is not formatted as a percentage')
            fs = {'literal': 'literal', 'formula_cached': 'formula_cached', 'empty': None,
                  'formula_no_cached_value': 'formula_no_cached_value',
                  'error_value': 'error_value', 'text': 'text'}[status]
            cells.append(dict(driver_id=m['driver_id'], scenario_id=m['scenario_id'],
                              period_index=pidx, sheet=m['sheet'], cell=ref, status=status,
                              value=value))
            if status in ('error_value', 'text'):
                continue
            points.append(new_point(
                m['scenario_id'], m['driver_id'], pidx, value, period_label=labels.get(pidx),
                source=dict(type='workbook_mapping', workbook=wb.filename, sheet=m['sheet'],
                            cell=ref, formula_status=fs, cached_value=value
                            if status == 'formula_cached' else None,
                            workbook_sha256=flags['sha256']),
                provenance=dict(origin='analyst_imported', note='explicit workbook mapping')))
        label_cell = m.get('label_cell')
        if label_cell:
            lab = wb.label(m['sheet'], label_cell)
            if lab is not None:
                kind, res = resolve_name(lab)
                if kind == 'ok' and res != m['driver_id']:
                    warnings.append(f'mapping row {mi}: the workbook label "{lab}" is the '
                                    f'driver {res}, but the mapping says {m["driver_id"]}')
                elif kind in ('ambiguous', 'ambiguous_alias'):
                    warnings.append(f'mapping row {mi}: the workbook label "{lab}" may mean '
                                    f'{res}; confirm the mapped driver {m["driver_id"]}')
                elif kind == 'unknown':
                    warnings.append(f'mapping row {mi}: the workbook label "{lab}" is not a '
                                    f'known driver name; confirm the mapped driver '
                                    f'{m["driver_id"]}')
    if n_nocache and n_nocache == n_formula:
        warnings.append('no formula cell has a cached result: the workbook looks never '
                        'calculated; results are potentially stale or absent')
    problems += validate_points(points, deal_id) if not problems else []
    warnings += point_warnings(points)
    return dict(points=sorted(points, key=point_key), cells=cells, problems=problems,
                warnings=list(dict.fromkeys(warnings)), flags=dict(flags),
                status='blocked' if problems else 'ready')


def confirm_import(ledger, preview, who, acknowledge_warnings=False, label=''):
    """Store a ready preview as an immutable ORIGINAL snapshot. Blocking problems refuse;
    warnings must be acknowledged explicitly by the analyst."""
    if preview['status'] != 'ready':
        raise AascError(['the import has blocking problems'] + list(preview['problems']))
    if preview['warnings'] and not acknowledge_warnings:
        raise AascError(['the import has warnings that the analyst must acknowledge explicitly'])
    return ledger.import_original(preview['points'], who, label or 'workbook mapping import')
