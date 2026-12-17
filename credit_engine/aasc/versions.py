"""AASC-01: immutable forecast snapshots, version history and approval ledger.

* An ORIGINAL import (or synthetic example) is stored as a frozen snapshot and is never
  changed. Every edit creates a NEW version with a parent link; the edited point keeps the
  original source reference and the originally imported value (source type 'manual_edit').
* Approval is a separate, APPEND-ONLY event ledger (AASC-I-R01). An approval event records
  who reviewed or approved which point, AT WHICH forecast version, and the fingerprint of the
  point's full content (value, unit, currency, period label, source reference, commentary,
  provenance). Approvals are recorded against the current version only (no back-dating).
  Carry-forward policy: an approval applies to a later version only if that version descends
  from the approved version through parent links AND the point is identical in every version
  on that path. So: a new original (a replacement, even with identical values) starts
  unreviewed; a re-import of the same number from another workbook or cell, a label or
  commentary change, or an edit A -> B -> A makes the approval 'stale'; an unrelated edit or
  merge keeps it. A historical version shows only the approvals that existed for it.
* Linear working revisions (AASC-I-R07): an edit or merge is always made from the CURRENT
  version; branching from an earlier version is refused (it could bypass an intervening change
  or withdrawal). A replacement import starts a new original. Historical versions are read-only.
* A calibration (probability-anchor) assumption is a different object (calibration.py): a
  forecast edit never rewrites an anchor and an anchor change never rewrites a forecast.
"""
import json

from .canonical import canonical_json, fingerprint
from .schema import (SCENARIOS, SCHEMA_VERSION, AascError, check_raw, new_point, point_key,
                     validate_points)

KINDS = ('original_import', 'manual_entry', 'manual_edit', 'synthetic_example', 'import_merge')
ORIGINAL_KINDS = ('original_import', 'synthetic_example')
APPROVAL_STATES = ('reviewed', 'approved')
APPROVAL_ACTIONS = APPROVAL_STATES + ('withdrawn',)
LEDGER_FORMAT = 'AASC-FORECAST-LEDGER-2'
EVENT_KEYS = ('seq', 'action', 'scenario_id', 'driver_id', 'period_index', 'by', 'version',
              'point_fingerprint', 'value', 'unit', 'recorded_at')
CHANGE_KEYS = ('scenario_id', 'driver_id', 'period_index', 'value', 'commentary')


def point_fingerprint(point, deal_id):
    """Identity of a point's full content (what an approval is about)."""
    return fingerprint(dict(deal_id=deal_id, point=point))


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
        self._events = []          # append-only approval events (canonical JSON text)
        self._fp_cache = {}

    # ---- creation ---------------------------------------------------------------------
    def _working_base(self, parent):
        """The version a new working revision is made from: always the current one."""
        cur = self.snapshot()
        if parent is not None and parent != cur.version:
            raise AascError(f'new versions are made from the current version only (version '
                            f'{cur.version}); branching from version {parent!r} is refused '
                            '(linear revisions; earlier versions are read-only history)')
        return cur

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
        problems = validate_points(points, self.deal_id)       # raw input, BEFORE merging
        if not points:
            problems.append('a merge import needs at least one point')
        if problems:
            raise AascError(problems)
        base = self._working_base(parent)
        pts = {point_key(p): p for p in base.points}
        for p in points:
            pts[point_key(p)] = p
        return self._append('import_merge', list(pts.values()), who, label, base.version,
                            recorded_at)

    def merge_problems(self, points, parent=None):
        """Problems that would refuse merging these points over a version (for previews)."""
        if not self._versions:
            return []
        pts = {point_key(p): p for p in self._working_base(parent).points}
        for p in points:
            pts[point_key(p)] = p
        return validate_points(list(pts.values()), self.deal_id)

    def enter_manual(self, points, who, label='', recorded_at=None):
        """A forecast entered by hand (no import behind it)."""
        return self._append('manual_entry', points, who, label, None, recorded_at)

    def edit(self, changes, who, note='', parent=None, recorded_at=None):
        """New version = parent version + changes. Each change is dict(scenario_id,
        driver_id, period_index, value[, commentary]); value None records a missing value.
        An edited imported point keeps its original source and imported value."""
        base = self._working_base(parent)
        problems, seen = [], set()
        if not isinstance(changes, (list, tuple)) or not changes:
            problems.append('an edit needs a list of changes')
            changes = []
        for i, c in enumerate(changes, 1):
            if not isinstance(c, dict):
                problems.append(f'change {i}: not an object')
                continue
            extra = sorted(set(c) - set(CHANGE_KEYS))
            need = [k for k in ('scenario_id', 'driver_id', 'period_index', 'value') if k not in c]
            if extra or need:
                problems.append(f'change {i}: unexpected fields {extra} / missing fields {need}')
                continue
            problems += [f'change {i}: {p}' for p in check_raw(c['scenario_id'], c['driver_id'],
                                                               c['period_index'], c['value'])]
            if 'commentary' in c and not isinstance(c['commentary'], str):
                problems.append(f'change {i}: commentary must be text')
            k = (c['scenario_id'], c['driver_id'], c['period_index'])
            if k in seen:
                problems.append(f'change {i}: {k} is changed twice in one edit')
            seen.add(k)
        if not isinstance(who, str) or not who.strip():
            problems.append('the analyst name is required')
        if problems:
            raise AascError(problems)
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
            new_value = None if value is None else float(value)     # validated above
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

    # ---- version lineage ----------------------------------------------------------------
    def chain(self, version=None):
        """The version and its ancestors through parent links, newest first."""
        v = self.snapshot(version).version
        out = []
        while v is not None:
            out.append(v)
            v = self._versions[v - 1].content['parent_version']
        return out

    def _fps(self, version):
        if version not in self._fp_cache:
            self._fp_cache[version] = {point_key(p): point_fingerprint(p, self.deal_id)
                                       for p in self.snapshot(version).points}
        return self._fp_cache[version]

    def carried_unchanged(self, key, from_version, to_version=None):
        """True if ``to_version`` descends from ``from_version`` and the point ``key`` is
        identical in every version on that path (the carry-forward rule)."""
        ch = self.chain(to_version)
        if from_version not in ch:
            return False
        fp = self._fps(from_version).get(key)
        if fp is None:
            return False
        return all(self._fps(v).get(key) == fp for v in ch[:ch.index(from_version) + 1])

    def version_of_point(self, point, version=None):
        """The version number ``point`` is judged in; refuses a point that is not that
        version's point (an approval is never judged out of context)."""
        snap = self.snapshot(version)
        k = point_key(point)
        mine = snap.point(*k)
        if mine is None or point_fingerprint(mine, self.deal_id) != point_fingerprint(
                point, self.deal_id):
            raise AascError(f'{"/".join(map(str, k))}: this point is not the point of forecast '
                            f'version {snap.version}; name the version it belongs to')
        return snap.version

    # ---- approvals --------------------------------------------------------------------
    def _event_list(self):
        return [json.loads(t) for t in self._events]

    def approve(self, scenario, driver, period, who, status='approved', version=None,
                recorded_at=None):
        """Record a review or approval of the CURRENT version's point (no back-dating)."""
        if version is not None and (not self._versions or version != self.current.version):
            raise AascError('approvals are recorded against the current forecast version only; '
                            'earlier versions are read-only history')
        if status not in APPROVAL_STATES:
            raise AascError(f'approval status must be one of {list(APPROVAL_STATES)}')
        self._record(status, scenario, driver, period, who, recorded_at)

    def withdraw_approval(self, scenario, driver, period, who, recorded_at=None):
        self._record('withdrawn', scenario, driver, period, who, recorded_at)

    def _record(self, action, scenario, driver, period, who, recorded_at):
        snap = self.snapshot()
        p = snap.point(scenario, driver, period)
        if p is None:
            raise AascError(f'no such forecast point {scenario}/{driver}/{period}')
        if action != 'withdrawn' and p['status'] != 'present':
            raise AascError('a missing value cannot be reviewed or approved')
        if not isinstance(who, str) or not who.strip():
            raise AascError('the analyst name is required to approve or withdraw')
        ev = dict(seq=len(self._events) + 1, action=action, scenario_id=scenario,
                  driver_id=driver, period_index=period, by=who.strip(), version=snap.version,
                  point_fingerprint=point_fingerprint(p, self.deal_id), value=p['value'],
                  unit=p['unit'], recorded_at=recorded_at)
        self._events.append(canonical_json(ev))

    def approve_all(self, who, status='approved', version=None):
        n = 0
        for p in self.snapshot(version).points:
            if p['status'] == 'present':
                self.approve(p['scenario_id'], p['driver_id'], p['period_index'], who, status,
                             version)
                n += 1
        return n

    def _effective(self, key, version):
        ch = set(self.chain(version))
        last = None
        for ev in self._event_list():
            if (ev['scenario_id'], ev['driver_id'], ev['period_index']) == key and \
                    ev['version'] in ch:
                last = ev
        return last

    def approval_state(self, scenario, driver, period, version=None):
        """'absent' | 'missing' | 'unreviewed' | 'reviewed' | 'approved' | 'stale' for one
        point of a version (default current), reconstructed from the event history."""
        snap = self.snapshot(version)
        key = (scenario, driver, period)
        p = snap.point(*key)
        if p is None:
            return 'absent'
        if p['status'] != 'present':
            return 'missing'
        ev = self._effective(key, snap.version)
        if ev is None or ev['action'] == 'withdrawn':
            return 'unreviewed'
        if not self.carried_unchanged(key, ev['version'], snap.version):
            return 'stale'
        return ev['action']

    def approval_status(self, point, version=None):
        """Approval state of ``point`` in ``version`` (default current). The point must be that
        version's point."""
        v = self.version_of_point(point, version)
        return self.approval_state(*point_key(point), version=v)

    def approval_record(self, point, version=None):
        """A COPY of the latest approval event that governs ``point`` in its version (None if
        there is none); its 'version' says where it was made."""
        v = self.version_of_point(point, version)
        ev = self._effective(point_key(point), v)
        return None if ev is None else dict(ev)

    def approval_history(self):
        """Every approval event, oldest first (copies)."""
        return self._event_list()

    # ---- analyst table ----------------------------------------------------------------
    def table(self, version=None):
        """Rows for the primary forecast table: one per (driver, period) with bear / base /
        bull values (None = absent or missing), presence ('absent' | 'missing' | 'present'),
        per-scenario approval state and an aggregate that is 'approved' only when all three
        scenarios are present and approved ('incomplete' when any is absent or missing)."""
        snap = self.snapshot(version)
        rows = {}
        for p in snap.points:
            r = rows.setdefault((p['driver_id'], p['period_index']), dict(
                driver_id=p['driver_id'], period_index=p['period_index'],
                period_label=p['period_label'], horizon=p['horizon'], unit=p['unit'],
                currency=p['currency'], classification=p['classification'], bear=None, base=None,
                bull=None, source={}, approval={}, status={}, presence={}))
            r[p['scenario_id']] = p['value']
            r['status'][p['scenario_id']] = p['status']
            r['source'][p['scenario_id']] = p['source'].get('type')
        out = []
        for k in sorted(rows, key=lambda k: (k[0], k[1])):
            r = rows[k]
            for s in SCENARIOS:
                st = self.approval_state(s, r['driver_id'], r['period_index'], snap.version)
                r['approval'][s] = st
                r['presence'][s] = st if st in ('absent', 'missing') else 'present'
            r['approval_status'] = aggregate_approval(r['approval'].values())
            out.append(r)
        return out

    # ---- persistence ------------------------------------------------------------------
    def to_document(self):
        versions = [dict(content=s.content, fingerprint=s.fingerprint, meta=s.meta)
                    for s in self._versions]
        body = dict(format=LEDGER_FORMAT, deal_id=self.deal_id, versions=versions,
                    approval_events=self._event_list())
        return dict(body, fingerprint=fingerprint(body),
                    integrity_note='Self-consistent file; the fingerprint detects accidental or '
                                   'unrecorded changes but does not authenticate who wrote it.')

    @classmethod
    def from_document(cls, doc):
        """Atomic restore: every version, parent link, period identity and approval event is
        validated (events must be in order, unique, and bound to the exact point they name in
        the version they name), or nothing is returned."""
        try:
            if not isinstance(doc, dict) or doc.get('format') != LEDGER_FORMAT:
                raise AascError(f'not an AASC forecast ledger file of format {LEDGER_FORMAT} '
                                '(files of earlier formats are not accepted)')
            body = {k: doc[k] for k in ('format', 'deal_id', 'versions', 'approval_events')}
            if fingerprint(body) != doc.get('fingerprint'):
                raise AascError('the ledger fingerprint does not match its content')
            led = cls(doc['deal_id'])
            if not isinstance(doc['versions'], list) or not isinstance(doc['approval_events'],
                                                                       list):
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
                if parent is not None and not (isinstance(parent, int) and
                                               not isinstance(parent, bool) and parent == i - 1):
                    raise AascError(f'version {i}: parent version {parent!r} is not the '
                                    f'previous version {i - 1} (revisions must be linear)')
                problems = validate_points(c.get('points'), led.deal_id)
                if problems:
                    raise AascError([f'version {i}: {p}' for p in problems])
                snap = ForecastSnapshot(c, v.get('meta'))
                if snap.fingerprint != v.get('fingerprint'):
                    raise AascError(f'version {i}: content does not match its fingerprint')
                led._versions.append(snap)
            last_version = 0
            for n, ev in enumerate(doc['approval_events'], 1):
                where = f'approval event {n}'
                if not isinstance(ev, dict) or set(ev) != set(EVENT_KEYS):
                    raise AascError(f'{where}: malformed record')
                if ev['seq'] != n:
                    raise AascError(f'{where}: sequence number {ev["seq"]!r} (events must be '
                                    'numbered 1..N in order, without duplicates)')
                if ev['action'] not in APPROVAL_ACTIONS:
                    raise AascError(f'{where}: unknown action {ev["action"]!r}')
                if not isinstance(ev['by'], str) or not ev['by'].strip():
                    raise AascError(f'{where}: the analyst name is missing')
                ver = ev['version']
                if isinstance(ver, bool) or not isinstance(ver, int) or \
                        not 1 <= ver <= len(led._versions):
                    raise AascError(f'{where}: refers to unknown forecast version {ver!r}')
                if ver < last_version:
                    raise AascError(f'{where}: recorded against version {ver} after an event '
                                    f'of version {last_version} (back-dated approvals are '
                                    'refused)')
                last_version = ver
                key = (ev['scenario_id'], ev['driver_id'], ev['period_index'])
                p = led._versions[ver - 1].point(*key) if all(
                    isinstance(x, (str, int)) for x in key) else None
                if p is None:
                    raise AascError(f'{where}: version {ver} has no point {key} (orphaned)')
                if ev['point_fingerprint'] != point_fingerprint(p, led.deal_id) or \
                        ev['value'] != p['value'] or ev['unit'] != p['unit']:
                    raise AascError(f'{where}: the recorded point does not match version {ver}')
                if ev['action'] != 'withdrawn' and p['status'] != 'present':
                    raise AascError(f'{where}: a missing value cannot be approved')
                if ev['recorded_at'] is not None and not isinstance(ev['recorded_at'], str):
                    raise AascError(f'{where}: recorded_at must be text or empty')
                led._events.append(canonical_json(ev))
            return led
        except AascError:
            raise
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            raise AascError(f'malformed ledger: {type(e).__name__}: {e}')


def aggregate_approval(states):
    """Row-level approval for the three scenarios of one driver-period."""
    st = list(states)
    if 'stale' in st:
        return 'stale'
    if 'absent' in st or 'missing' in st:
        return 'incomplete'
    if all(x == 'approved' for x in st):
        return 'approved'
    if all(x in ('reviewed', 'approved') for x in st):
        return 'reviewed'
    if all(x == 'unreviewed' for x in st):
        return 'unreviewed'
    return 'partial'
