"""AASC-01: immutable forecast snapshots, version history and approval ledger.

* An ORIGINAL import (or synthetic example) is stored as a frozen snapshot and is never
  changed. Every edit creates a NEW version with a parent link; the edited point keeps the
  original source reference and the originally imported value (source type 'manual_edit').
* Approval is a separate ledger bound to the exact value of a point. Changing a value makes
  its earlier approval 'stale'; an approval can never silently carry over to a new number.
* A calibration (probability-anchor) assumption is a different object (calibration.py): a
  forecast edit never rewrites an anchor and an anchor change never rewrites a forecast.
"""
import json

from .canonical import canonical_json, fingerprint
from .schema import (SCENARIOS, SCHEMA_VERSION, AascError, new_point, point_key,
                     validate_points)

KINDS = ('original_import', 'manual_entry', 'manual_edit', 'synthetic_example', 'import_merge')
ORIGINAL_KINDS = ('original_import', 'synthetic_example')
APPROVAL_STATES = ('reviewed', 'approved')
LEDGER_FORMAT = 'AASC-FORECAST-LEDGER-1'


class ForecastSnapshot:
    """An immutable forecast version: canonical text + fingerprint. ``content`` and
    ``points`` return fresh copies, so a caller can never alter the stored snapshot."""
    __slots__ = ('_text', '_fp', '_meta')

    def __init__(self, content, meta=None):
        object.__setattr__(self, '_text', canonical_json(content))
        object.__setattr__(self, '_fp', fingerprint(content))
        object.__setattr__(self, '_meta', canonical_json(meta or {}))

    def __setattr__(self, *_):
        raise AttributeError('forecast snapshots are immutable')

    __delattr__ = __setattr__

    @property
    def content(self):
        return json.loads(self._text)

    @property
    def points(self):
        return self.content['points']

    @property
    def fingerprint(self):
        return self._fp

    @property
    def meta(self):
        return json.loads(self._meta)

    @property
    def version(self):
        return self.content['version']

    @property
    def kind(self):
        return self.content['kind']

    def verify(self):
        return fingerprint(self.content) == self._fp

    def point(self, scenario, driver, period):
        for p in self.points:
            if point_key(p) == (scenario, driver, period):
                return p
        return None


def _vkey(scenario, driver, period):
    return f'{scenario}|{driver}|{period}'


class ForecastLedger:
    def __init__(self, deal_id):
        if not isinstance(deal_id, str) or not deal_id.strip():
            raise AascError('deal identifier is required')
        self.deal_id = deal_id.strip()
        self._versions = []
        self._approvals = {}

    # ---- creation ---------------------------------------------------------------------
    def _append(self, kind, points, who, label, parent, recorded_at):
        if kind not in KINDS:
            raise AascError(f'unknown version kind "{kind}"')
        problems = validate_points(points, self.deal_id)
        if not isinstance(who, str) or not who.strip():
            problems.append('the analyst name is required')
        if problems:
            raise AascError(problems)
        pts = sorted((dict(p) for p in points), key=point_key)
        content = dict(schema=SCHEMA_VERSION, deal_id=self.deal_id, version=len(self._versions) + 1,
                       parent_version=parent, kind=kind, created_by=who.strip(),
                       label=str(label or ''), points=pts)
        snap = ForecastSnapshot(content, dict(recorded_at=recorded_at))
        self._versions.append(snap)
        return snap

    def import_original(self, points, who, label='', kind='original_import', recorded_at=None):
        """Store an imported forecast as an immutable ORIGINAL snapshot (no parent)."""
        if kind not in ORIGINAL_KINDS:
            raise AascError('an original snapshot must be an import or the synthetic example')
        return self._append(kind, points, who, label, None, recorded_at)

    def import_merge(self, points, who, label='', parent=None, recorded_at=None):
        """A partial import (for example a few mapped workbook ranges) laid over a version: the
        new version holds the parent's values everywhere EXCEPT the imported points, which
        replace the same scenario / driver / period and keep their own source references. The
        parent and every earlier original are untouched."""
        base = self.snapshot(parent)
        pts = {point_key(p): p for p in base.points}
        for p in points:
            pts[point_key(p)] = p
        return self._append('import_merge', list(pts.values()), who, label, base.version,
                            recorded_at)

    def enter_manual(self, points, who, label='', recorded_at=None):
        """A forecast entered by hand (no import behind it)."""
        return self._append('manual_entry', points, who, label, None, recorded_at)

    def edit(self, changes, who, note='', parent=None, recorded_at=None):
        """New version = parent version + changes. Each change is dict(scenario_id,
        driver_id, period_index, value[, commentary]); value None records a missing value.
        An edited imported point keeps its original source and imported value."""
        base = self.snapshot(parent)
        pts = {point_key(p): p for p in base.points}
        changed = 0
        for c in changes:
            k = (c['scenario_id'], c['driver_id'], c['period_index'])
            old = pts.get(k)
            value = c.get('value')
            commentary = c.get('commentary', old['commentary'] if old else '')
            if old is None:
                if value is None and not commentary:
                    continue
                p = new_point(k[0], k[1], k[2], value, commentary=commentary,
                              provenance=dict(origin='analyst_manual', note=note))
                p['provenance']['origin'] = 'analyst_edited' if base.kind != 'manual_entry' \
                    else 'analyst_manual'
                pts[k] = p
                changed += 1
                continue
            new_value = None if value is None else float(value)
            if new_value == old['value'] and commentary == old['commentary']:
                continue
            p = dict(old)
            p['value'] = new_value
            p['status'] = 'missing' if new_value is None else 'present'
            p['commentary'] = commentary
            if old['source'].get('type') in ('manual',):
                p['source'] = dict(old['source'])
            elif old['source'].get('type') == 'manual_edit':
                p['source'] = dict(old['source'])               # keeps original_source
            else:
                p['source'] = dict(type='manual_edit', original_source=dict(old['source']),
                                   imported_value=old['value'])
            p['provenance'] = dict(origin='analyst_edited', note=note)
            pts[k] = p
            changed += 1
        if not changed:
            raise AascError('no change: the edit would create an identical version')
        return self._append('manual_edit', list(pts.values()), who, note, base.version,
                            recorded_at)

    # ---- access -----------------------------------------------------------------------
    @property
    def versions(self):
        return tuple(self._versions)

    @property
    def current(self):
        return self._versions[-1] if self._versions else None

    def snapshot(self, version=None):
        if not self._versions:
            raise AascError('no forecast has been imported or entered yet')
        v = len(self._versions) if version is None else version
        if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= len(self._versions):
            raise AascError(f'unknown forecast version {version!r}')
        return self._versions[v - 1]

    def originals(self):
        return tuple(s for s in self._versions if s.kind in ORIGINAL_KINDS)

    def diff(self, a, b):
        """Changed points between two versions: list of dict(key, a, b)."""
        pa = {point_key(p): p for p in self.snapshot(a).points}
        pb = {point_key(p): p for p in self.snapshot(b).points}
        out = []
        for k in sorted(set(pa) | set(pb)):
            va = pa[k]['value'] if k in pa else 'absent'
            vb = pb[k]['value'] if k in pb else 'absent'
            if va != vb:
                out.append(dict(scenario_id=k[0], driver_id=k[1], period_index=k[2], a=va, b=vb))
        return out

    # ---- approvals --------------------------------------------------------------------
    def approve(self, scenario, driver, period, who, status='approved', version=None):
        p = self.snapshot(version).point(scenario, driver, period)
        if p is None:
            raise AascError(f'no such forecast point {scenario}/{driver}/{period}')
        if p['status'] != 'present':
            raise AascError('a missing value cannot be reviewed or approved')
        if status not in APPROVAL_STATES:
            raise AascError(f'approval status must be one of {list(APPROVAL_STATES)}')
        if not isinstance(who, str) or not who.strip():
            raise AascError('the analyst name is required to approve')
        self._approvals[_vkey(scenario, driver, period)] = dict(
            status=status, by=who.strip(), value=p['value'], unit=p['unit'])

    def approve_all(self, who, status='approved', version=None):
        n = 0
        for p in self.snapshot(version).points:
            if p['status'] == 'present':
                self.approve(p['scenario_id'], p['driver_id'], p['period_index'], who, status,
                             version)
                n += 1
        return n

    def withdraw_approval(self, scenario, driver, period):
        self._approvals.pop(_vkey(scenario, driver, period), None)

    def approval_status(self, point):
        """'unreviewed' | 'reviewed' | 'approved' | 'stale' (the value changed after the
        review or approval, so it no longer applies)."""
        a = self._approvals.get(_vkey(point['scenario_id'], point['driver_id'],
                                      point['period_index']))
        if a is None or point['status'] != 'present':
            return 'unreviewed'
        if a['value'] != point['value'] or a['unit'] != point['unit']:
            return 'stale'
        return a['status']

    def approval_record(self, point):
        return self._approvals.get(_vkey(point['scenario_id'], point['driver_id'],
                                         point['period_index']))

    # ---- analyst table ----------------------------------------------------------------
    def table(self, version=None):
        """Rows for the primary forecast table: one per (driver, period) with bear / base /
        bull values (None = missing), units, source labels and approval status."""
        snap = self.snapshot(version)
        rows = {}
        for p in snap.points:
            r = rows.setdefault((p['driver_id'], p['period_index']), dict(
                driver_id=p['driver_id'], period_index=p['period_index'],
                period_label=p['period_label'], horizon=p['horizon'], unit=p['unit'],
                currency=p['currency'], classification=p['classification'], bear=None, base=None,
                bull=None, source={}, approval={}, status={}))
            r[p['scenario_id']] = p['value']
            r['status'][p['scenario_id']] = p['status']
            r['source'][p['scenario_id']] = p['source'].get('type')
            r['approval'][p['scenario_id']] = self.approval_status(p)
        out = []
        for k in sorted(rows, key=lambda k: (k[0], k[1])):
            r = rows[k]
            ap = set(r['approval'].values())
            r['approval_status'] = ('approved' if ap == {'approved'} else
                                    'stale' if 'stale' in ap else
                                    'reviewed' if ap <= {'reviewed', 'approved'} and 'reviewed' in ap
                                    else 'unreviewed' if ap == {'unreviewed'} else 'partial')
            out.append(r)
        return out

    # ---- persistence ------------------------------------------------------------------
    def to_document(self):
        versions = [dict(content=s.content, fingerprint=s.fingerprint, meta=s.meta)
                    for s in self._versions]
        body = dict(format=LEDGER_FORMAT, deal_id=self.deal_id, versions=versions,
                    approvals=dict(self._approvals))
        return dict(body, fingerprint=fingerprint(body),
                    integrity_note='Self-consistent file; the fingerprint detects accidental or '
                                   'unrecorded changes but does not authenticate who wrote it.')

    @classmethod
    def from_document(cls, doc):
        """Atomic restore: either every version, parent link and approval is valid or nothing
        is returned."""
        try:
            if not isinstance(doc, dict) or doc.get('format') != LEDGER_FORMAT:
                raise AascError('not an AASC forecast ledger file')
            body = {k: doc[k] for k in ('format', 'deal_id', 'versions', 'approvals')}
            if fingerprint(body) != doc.get('fingerprint'):
                raise AascError('the ledger fingerprint does not match its content')
            led = cls(doc['deal_id'])
            if not isinstance(doc['versions'], list) or not isinstance(doc['approvals'], dict):
                raise AascError('malformed ledger')
            for i, v in enumerate(doc['versions'], 1):
                c = v['content']
                if c.get('version') != i or c.get('deal_id') != led.deal_id or \
                        c.get('schema') != SCHEMA_VERSION:
                    raise AascError(f'version {i}: header does not match the ledger')
                if c.get('kind') not in KINDS:
                    raise AascError(f'version {i}: unknown kind')
                parent = c.get('parent_version')
                if (c['kind'] in ORIGINAL_KINDS or c['kind'] == 'manual_entry') != (parent is None):
                    raise AascError(f'version {i}: inconsistent parent link')
                if parent is not None and not (isinstance(parent, int) and 1 <= parent < i):
                    raise AascError(f'version {i}: invalid parent version')
                problems = validate_points(c.get('points'), led.deal_id)
                if problems:
                    raise AascError([f'version {i}: {p}' for p in problems])
                snap = ForecastSnapshot(c, v.get('meta'))
                if snap.fingerprint != v.get('fingerprint'):
                    raise AascError(f'version {i}: content does not match its fingerprint')
                led._versions.append(snap)
            for k, a in doc['approvals'].items():
                parts = k.split('|')
                if (len(parts) != 3 or parts[0] not in SCENARIOS or not isinstance(a, dict)
                        or a.get('status') not in APPROVAL_STATES
                        or not isinstance(a.get('by'), str) or not a['by'].strip()
                        or isinstance(a.get('value'), bool)
                        or not isinstance(a.get('value'), (int, float))):
                    raise AascError(f'malformed approval record "{k}"')
                led._approvals[k] = dict(status=a['status'], by=a['by'], value=a['value'],
                                         unit=a.get('unit'))
            return led
        except AascError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise AascError(f'malformed ledger: {type(e).__name__}: {e}')
