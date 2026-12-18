"""AASC Tranche III: the joint operating-driver PREVIEW (gate, specification, approval,
sampler, diagnostics, joint events). Uses ``dependence`` for the mathematics.

Gate: every selected driver-period passes ``AnchorLedger.eligibility`` (approved, current,
exact forecast / calibration identity, economically coherent support, numerically supported,
finite mean, finite non-negative variance, no unresolved legacy requirement). Nothing is
substituted for an ineligible marginal. Every realised draw passes ``methods.validate_draws``;
an invalid draw fails the run (never clipped, dropped, redrawn, replaced or truncated).

Identity (AASC-III-R01 / R02): a marginal is identified by the calibration EVENT that governs it
(the anchor ledger's sequence number) AND its content fingerprint, so re-approving identical
content later (A -> removed -> A, A -> B -> A) is a different identity and never resurrects an old
dependence approval. Approved runs name the exact dependence approval event.

Preview only: no production forecast, financing, debt, covenant or credit metric is read for
writing or changed.
"""
import copy
import hashlib
import json
import math
import platform
import re
import sys
from array import array
from collections.abc import Mapping

from . import dependence as D
from . import methods as M
from .canonical import canonical_json, fingerprint
from .drivers import DRIVERS
from .schema import SCENARIOS, AascError

SPEC_FORMAT = 'AASC-DEPENDENCE-SPEC-2'
LEDGER_FORMAT = 'AASC-DEPENDENCE-LEDGER-3'
RUN_FORMAT = 'AASC-JOINT-RUN-3'
# pre-review development formats of PR #23 (never merged): refused explicitly, nothing migrated
DEV_FORMATS = ('AASC-DEPENDENCE-SPEC-1', 'AASC-DEPENDENCE-LEDGER-1', 'AASC-JOINT-RUN-1',
               'AASC-DEPENDENCE-LEDGER-2', 'AASC-JOINT-RUN-2')
ACTIONS = ('proposed', 'approved', 'withdrawn')
RUN_KINDS = ('approved', 'illustrative', 'independence')
PREVIEW_ONLY = ('JOINT OPERATING-DRIVER PREVIEW ONLY: not a production credit simulation, not '
                'completed financial statements; no PD, LGD, EAD, expected loss, lender IRR, '
                'financing, debt or covenant result is calculated or changed. Synthetic data.')
SPEC_KEYS = ('format', 'deal_id', 'drivers', 'fixed_drivers', 'periods', 'copula', 'matrix',
             'relationships', 'independence_rationale', 'persistence', 'marginals')
MARGINAL_KEYS = ('driver_id', 'period_index', 'anchor_seq', 'calibration_fingerprint', 'method',
                 'deterministic')
PERSISTENCE_KEYS = ('method', 'version', 'phi', 'source', 'rationale')
EVENT_KEYS = ('seq', 'action', 'spec', 'spec_fingerprint', 'by', 'rationale', 'recorded_at',
              'forecast_version', 'forecast_fingerprint', 'matrix_summary',
              'acknowledged_singular', 'withdraws_seq', 'anchor_event_count', 'origin',
              'record_fingerprint')
SUMMARY_KEYS = ('eigenvalues', 'rank', 'singular', 'reconstruction_error')
RUN_KEYS = ('format', 'preview_only', 'designation', 'kind', 'label', 'deal_id',
            'forecast_version', 'forecast_fingerprint', 'marginal_calibrations',
            'dependence_spec_fingerprint', 'dependence_spec', 'source_spec_fingerprint',
            'source_spec', 'approved_record_fingerprint', 'approval_seq', 'anchor_event_count',
            'dependence_event_count', 'cell_manifest', 'driver_order', 'fixed_drivers',
            'periods', 'copula', 'matrix', 'factor_rank', 'reconstruction_error', 'persistence',
            'rng', 'rng_implementation', 'rng_note', 'python', 'seed', 'n_paths', 'validation',
            'path_digest', 'run_id')
VALIDATION_KEYS = ('marginal_gate', 'per_draw', 'latent_beyond_validated_grid',
                   'latent_beyond_note')
GATE_TEXT = ('passed for every driver-period (exact calibration event identities above)')
BEYOND_NOTE = (f'|z| > {D.VALIDATED_Z:.4f} (beyond the 1e-9 tail of the Tranche II validation '
               'grid): computed by the same closed-form maps and checked per draw')
INDEPENDENCE_RATIONALE = 'explicitly defined independence (comparison only)'
HEX64 = re.compile(r'^[0-9a-f]{64}$')
EIG_COMPARE_TOL = 1e-12


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _hex(x):
    return isinstance(x, str) and bool(HEX64.match(x))


# ---- marginal gate -----------------------------------------------------------------------
def period_problems(periods):
    if not isinstance(periods, (list, tuple)) or not periods:
        return ['select at least one forecast period']
    if any(not _is_int(p) for p in periods):
        return ['periods must be whole numbers']
    out = []
    if list(periods) != sorted(set(periods)):
        out.append('periods must be unique and ascending')
    elif any(b - a != 1 for a, b in zip(periods, periods[1:])):
        out.append('periods must be consecutive: one AR(1) step is one forecast period')
    if periods[0] < 1:
        out.append('only projected periods (1 and later) can be simulated')
    if len(periods) > D.MAX_PERIODS:
        out.append(f'at most {D.MAX_PERIODS} periods')
    return out


def _values(snap, d, p):
    return {s: (lambda q: None if q is None or q['status'] != 'present' else q['value'])(
        snap.point(s, d, p)) for s in SCENARIOS}


def _cell(d, p, ev, dist, vals):
    return dict(driver_id=d, period_index=p, dist=dist, values=vals,
                percentiles=ev['percentiles'], deterministic=isinstance(dist, M.Deterministic),
                method=ev['spec']['method'], calibration_fingerprint=ev['calibration_fingerprint'],
                anchor_seq=ev['seq'])


def gate(anchors, drivers, periods, version=None):
    """Marginal eligibility for every selected (driver, period), with NO substitution. Returns
    dict(ok, problems, stochastic, fixed, cells) where cells[(d, p)] holds the governing
    calibration EVENT identity, the distribution, the bear / base / bull values and the
    percentiles."""
    problems = D.selection_problems(list(drivers)) + period_problems(periods)
    cells, by_driver = {}, {}
    if problems:
        return dict(ok=False, problems=problems, stochastic=[], fixed=[], cells={})
    snap = anchors.forecast.snapshot(version)
    for d in drivers:
        for p in periods:
            e = anchors.eligibility(d, p, version)
            if not e['joint_simulation_eligible']:
                problems.append(f'{d}, period {p}: NOT eligible (no substitute is used) - '
                                + '; '.join(e['reasons'] or [f'approval status {e["approval"]}']))
                continue
            rec = anchors.get(d, p, version)
            vals = _values(snap, d, p)
            res = M.calibrate(d, vals, rec['percentiles'], rec['spec'])
            if res['status'] != 'ok':
                problems.append(f'{d}, period {p}: calibration not available ({res["status"]})')
                continue
            cells[(d, p)] = _cell(d, p, rec, res['dist'], vals)
            by_driver.setdefault(d, []).append(cells[(d, p)]['deterministic'])
    stochastic = [d for d in drivers if d in by_driver and not all(by_driver[d])]
    fixed = [d for d in drivers if d in by_driver and all(by_driver[d])]
    return dict(ok=not problems, problems=problems, stochastic=stochastic, fixed=fixed,
                cells=cells, forecast_version=snap.version, forecast_fingerprint=snap.fingerprint)


def marginal_identities(g, drivers, periods):
    return [dict(driver_id=d, period_index=p, anchor_seq=g['cells'][(d, p)]['anchor_seq'],
                 calibration_fingerprint=g['cells'][(d, p)]['calibration_fingerprint'],
                 method=g['cells'][(d, p)]['method'],
                 deterministic=g['cells'][(d, p)]['deterministic'])
            for d in drivers for p in periods if (d, p) in g['cells']]


def identity_problems(anchors, marginals, version, where, count):
    """Relational validation of recorded marginal identities against the anchor history
    (AASC-III-R01 / R07). ``count`` is the anchor-ledger event high-water mark recorded with the
    dependence event or run: the governing event of each driver-period at ``version`` is
    RECONSTRUCTED from exactly those first ``count`` events (anchors.governing_in_prefix), so no
    cross-ledger chronology is assumed. It must be the named event (sequence number), with the
    same content fingerprint and method, approved and eligible when evaluated at ``version``."""
    out = anchors.prefix_version_problems(count, version)
    if out:
        return [f'{where}: {x}' for x in out]
    for m in marginals:
        cell = f'{where}: {m["driver_id"]}, period {m["period_index"]}'
        gov = anchors.governing_in_prefix(m['driver_id'], m['period_index'], version, count)
        if gov is None:
            out.append(f'{cell}: no calibration governed it at forecast version {version} within '
                       f'the first {count} calibration events')
            continue
        if gov['seq'] != m['anchor_seq']:
            out.append(f'{cell}: the governing calibration event at that point was {gov["seq"]} '
                       f'({gov["action"]}), not the named event {m["anchor_seq"]}')
            continue
        if gov['action'] != 'approved':
            out.append(f'{cell}: calibration event {gov["seq"]} is {gov["action"]}, not approved')
        if gov['calibration_fingerprint'] != m['calibration_fingerprint']:
            out.append(f'{cell}: calibration fingerprint does not match event {gov["seq"]}')
        if gov['spec']['method'] != m['method'] or \
                (gov['spec']['method'] == 'deterministic') != m['deterministic']:
            out.append(f'{cell}: method / deterministic flag do not match event {gov["seq"]}')
        e = anchors.event_eligibility(gov, version)
        if not e['joint_simulation_eligible']:
            out.append(f'{cell}: not eligible at forecast version {version}: '
                       + '; '.join(e['reasons'] or [f'status {e["approval"]}']))
    return out


# ---- dependence specification -------------------------------------------------------------
def pair_key(a, b):
    return f'{a}|{b}'


def build_spec(anchors, drivers, periods, matrix=None, relationships=None,
               independence_rationale='', persistence=None, version=None):
    """A dependence specification over the CURRENT eligible marginals. The matrix covers the
    stochastic drivers only, in selection order; ``matrix=None`` gives an initial identity
    DRAFT whose independence still has to be justified before approval. Matrix entries are
    validated as given (booleans, text and non-finite values are refused) BEFORE any conversion
    (AASC-III-R02)."""
    g = gate(anchors, drivers, periods, version)
    if not g['ok']:
        raise AascError(['the selection cannot form a dependence specification:']
                        + g['problems'])
    st = g['stochastic']
    if matrix is None:
        matrix = D.identity(len(st))
    bad = [x for row in (matrix if isinstance(matrix, (list, tuple)) else [None])
           for x in (row if isinstance(row, (list, tuple)) else [row])
           if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x)]
    if bad:
        raise AascError(f'matrix entries must be finite numbers; refused: {bad[:3]!r} (nothing is '
                        'coerced)')
    return dict(format=SPEC_FORMAT, deal_id=anchors.forecast.deal_id, drivers=list(st),
                fixed_drivers=list(g['fixed']), periods=list(periods),
                copula=dict(method=D.METHOD, version=D.METHOD_VERSION),
                matrix=[[float(x) for x in row] for row in matrix],
                relationships=json.loads(json.dumps(relationships or {})),
                independence_rationale=independence_rationale,
                persistence=dict(persistence or dict(method=D.PERSISTENCE_METHOD,
                                                     version=D.PERSISTENCE_VERSION, phi=None,
                                                     source=None, rationale='')),
                marginals=marginal_identities(g, list(st) + list(g['fixed']), periods))


def spec_fingerprint(spec):
    return fingerprint(spec)


def structure_problems(spec):
    """Exact structure of a specification: keys, types, a COMPLETE marginal identity for every
    driver-period in canonical order (stochastic drivers, then fixed drivers; periods
    ascending), consistent deterministic flags and relationship keys."""
    if not isinstance(spec, dict):
        return ['a specification must be an object']
    if spec.get('format') in DEV_FORMATS:
        return [f'{spec["format"]} is the pre-review development format of PR #23 and is not '
                'supported; rebuild the specification (nothing is migrated)']
    if spec.get('format') != SPEC_FORMAT:
        return [f'not a {SPEC_FORMAT} specification']
    if set(spec) != set(SPEC_KEYS):
        return [f'specification keys must be exactly {list(SPEC_KEYS)}']
    out = []
    if not isinstance(spec['deal_id'], str) or not spec['deal_id']:
        out.append('the specification names no deal')
    drv, fixed = spec['drivers'], spec['fixed_drivers']
    if not isinstance(drv, list) or not isinstance(fixed, list) or \
            not all(isinstance(d, str) for d in drv + fixed):
        return out + ['drivers and fixed drivers must be lists of driver identifiers']
    if set(drv) & set(fixed):
        out.append('a driver cannot be both stochastic and fixed')
    out += period_problems(spec['periods'])
    if out:
        return out
    exp = [(d, p) for d in drv + fixed for p in spec['periods']]
    ms = spec['marginals']
    if not isinstance(ms, list) or len(ms) != len(exp):
        return [f'the marginal identities must list every driver-period exactly once '
                f'({len(exp)} expected, {len(ms) if isinstance(ms, list) else 0} given)']
    for m, (d, p) in zip(ms, exp):
        if not isinstance(m, dict) or set(m) != set(MARGINAL_KEYS):
            out.append(f'marginal identity for {d}, period {p}: keys must be {list(MARGINAL_KEYS)}')
            continue
        if (m['driver_id'], m['period_index']) != (d, p):
            out.append(f'marginal identity {m["driver_id"]}, period {m["period_index"]} is out of '
                       f'place (expected {d}, period {p})')
        if not _is_int(m['anchor_seq']) or m['anchor_seq'] < 1 or \
                not _hex(m['calibration_fingerprint']) or \
                m['method'] not in M.METHODS or not isinstance(m['deterministic'], bool) or \
                (m['method'] == 'deterministic') != m['deterministic']:
            out.append(f'marginal identity for {d}, period {p} is malformed')
    if not out:
        for d in fixed:
            if not all(m['deterministic'] for m in ms if m['driver_id'] == d):
                out.append(f'fixed driver {d} has a stochastic period')
        for d in drv:
            if all(m['deterministic'] for m in ms if m['driver_id'] == d):
                out.append(f'stochastic driver {d} is deterministic in every period (it must be '
                           'fixed)')
    allowed = {pair_key(drv[i], drv[j]) for i in range(len(drv)) for j in range(i + 1, len(drv))}
    rel = spec['relationships']
    if not isinstance(rel, dict) or not set(rel) <= allowed or any(
            not isinstance(v, dict) or not set(v) <= {'source', 'rationale', 'confidence'}
            for v in rel.values()):
        out.append('relationships must be keyed by ordered driver pairs of this specification '
                   'with source, rationale and confidence only')
    if not isinstance(spec['independence_rationale'], str):
        out.append('the independence rationale must be text')
    if not isinstance(spec['persistence'], dict) or \
            set(spec['persistence']) != set(PERSISTENCE_KEYS):
        out.append(f'persistence keys must be exactly {list(PERSISTENCE_KEYS)}')
    return out


def spec_problems(spec, for_approval=False):
    """Structure, matrix and (for approval) provenance problems of a specification."""
    out = structure_problems(spec)
    if out:
        return out
    drv, fixed = list(spec['drivers']), list(spec['fixed_drivers'])
    out += D.selection_problems(drv + fixed)
    if spec['copula'] != dict(method=D.METHOD, version=D.METHOD_VERSION):
        out.append(f'copula must be {D.METHOD} v{D.METHOD_VERSION} (Student-t copulas are a '
                   'documented candidate extension, not executable)')
    if out:
        return out
    rep = D.matrix_report(drv, spec['matrix'])
    out += rep['problems']
    out += D.persistence_problems(spec['persistence'], require_provenance=for_approval)
    if len(drv) * len(spec['periods']) == 0:
        out.append('no stochastic driver is selected: there is nothing to make dependent')
    if for_approval and rep['status'] == 'ok':
        rel = spec['relationships']
        zero = []
        for i in range(len(drv)):
            for j in range(i + 1, len(drv)):
                key, v = pair_key(drv[i], drv[j]), spec['matrix'][i][j]
                if v == 0.0:
                    zero.append(key)
                    continue
                r = rel.get(key) or {}
                if r.get('source') not in D.SOURCES:
                    out.append(f'{key} = {v:g}: the source must be one of {list(D.SOURCES)}')
                if not str(r.get('rationale') or '').strip():
                    out.append(f'{key} = {v:g}: a rationale is required (why this correlation)')
                if r.get('confidence') not in D.CONFIDENCE:
                    out.append(f'{key} = {v:g}: the confidence designation must be one of '
                               f'{list(D.CONFIDENCE)} (an analyst designation, not a '
                               'statistical confidence level)')
        if zero and not spec['independence_rationale'].strip():
            out.append(f'{len(zero)} pair(s) are set to zero correlation ({", ".join(zero)}): '
                       'independence is also an assumption and needs a rationale')
    return out


def spec_view(spec):
    """Validation report for display (never mutates the specification)."""
    rep = D.matrix_report(spec['drivers'], spec['matrix'])
    return dict(fingerprint=spec_fingerprint(spec), matrix=rep,
                draft_problems=spec_problems(spec, for_approval=False),
                approval_problems=spec_problems(spec, for_approval=True))


def _summary(rep):
    return dict(eigenvalues=rep['eigenvalues'], rank=rep['rank'], singular=rep['singular'],
                reconstruction_error=rep['reconstruction_error'])


def _summary_matches(recorded, rep):
    if not isinstance(recorded, dict) or set(recorded) != set(SUMMARY_KEYS):
        return False
    ev = recorded['eigenvalues']
    if recorded['rank'] != rep['rank'] or recorded['singular'] is not rep['singular'] or \
            not isinstance(ev, list) or len(ev) != len(rep['eigenvalues'] or []):
        return False
    if any(not isinstance(a, (int, float)) or abs(a - b) > EIG_COMPARE_TOL
           for a, b in zip(ev, rep['eigenvalues'])):
        return False
    r = recorded['reconstruction_error']
    return isinstance(r, (int, float)) and abs(r - rep['reconstruction_error']) <= EIG_COMPARE_TOL


def _current_identity_problems(anchors, spec):
    """The CURRENT gate's complete identity list must equal the specification's (AASC-III-R01 /
    R02: all driver-periods, governing event sequence numbers included)."""
    g = gate(anchors, spec['drivers'] + spec['fixed_drivers'], spec['periods'])
    if not g['ok']:
        return g, list(g['problems'])
    now = marginal_identities(g, spec['drivers'] + spec['fixed_drivers'], spec['periods'])
    out = []
    if g['stochastic'] != spec['drivers'] or g['fixed'] != spec['fixed_drivers']:
        out.append('the stochastic / deterministic classification changed')
    rec = {(m['driver_id'], m['period_index']): m for m in spec['marginals']}
    for m in now:
        old = rec.get((m['driver_id'], m['period_index']))
        if old != m:
            what = ('a different calibration event governs it now (re-approval, replacement or '
                    'removal since; identical content does not restore the old identity)'
                    if old and old['calibration_fingerprint'] == m['calibration_fingerprint']
                    else 'the governing calibration record changed')
            out.append(f'{m["driver_id"]}, period {m["period_index"]}: {what}')
    if len(now) != len(spec['marginals']):
        out.append('the marginal identity list is incomplete')
    return g, out


# ---- approval ledger ----------------------------------------------------------------------
class DependenceLedger:
    """Append-only dependence approvals for one workspace, bound to an AnchorLedger.

    Identity policy (carry-forward): an approved specification applies while EVERY marginal it
    names is still governed by the identical calibration EVENT (same anchor sequence number and
    content fingerprint; the fingerprint binds the forecast points, percentiles and full method
    specification) and is still eligible. A forecast edit elsewhere (other drivers or periods)
    leaves those identities unchanged and the approval carries forward, verified by identity
    equality; any edit, recalibration, removal, replacement or re-approval of a named marginal
    makes it STALE, including a later re-approval of identical content. History is never
    rewritten: historical approvals stay in the history, separate from current status."""

    def __init__(self, anchors):
        self.anchors = anchors
        self._events = []

    def history(self):
        return [json.loads(t) for t in self._events]

    def _latest(self):
        ev = self.history()
        return ev[-1] if ev else None

    def record(self, spec, who, rationale, status, expected_fingerprint,
               acknowledge_singular=False, recorded_at=None):
        """Record the DISPLAYED specification. ``expected_fingerprint`` is the fingerprint of the
        specification the analyst is looking at; a different specification (unsaved edits,
        another tab, a stale page) is refused, as is one whose marginals are no longer the
        current governing calibration events."""
        problems = []
        if status not in ('proposed', 'approved'):
            problems.append('status must be proposed or approved')
        if not isinstance(who, str) or not who.strip():
            problems.append('the analyst name is required')
        if not isinstance(spec, dict) or spec_fingerprint(spec) != expected_fingerprint:
            problems.append('the specification differs from the one displayed (unsaved or '
                            'changed values): review the displayed configuration again')
        else:
            problems += spec_problems(spec, for_approval=status == 'approved')
        if not problems:
            if spec['deal_id'] != self.anchors.forecast.deal_id:
                problems.append('the specification belongs to another deal')
            else:
                g, idp = _current_identity_problems(self.anchors, spec)
                if idp:
                    problems += ['STALE displayed configuration: the marginals are not the '
                                 'current eligible governing calibrations; rebuild and review'] \
                        + idp
        rep = D.matrix_report(spec['drivers'], spec['matrix']) if not problems else None
        if status == 'approved' and not problems:
            if not str(rationale or '').strip():
                problems.append('an approval needs a rationale')
            if rep['singular'] and not acknowledge_singular:
                problems.append(f'the matrix is SINGULAR (numerical rank {rep["rank"]} of '
                                f'{len(spec["drivers"])}): approval requires an explicit '
                                'acknowledgement of the linear dependence')
        if problems:
            raise AascError(problems)
        snap = self.anchors.forecast.snapshot()
        ev = dict(seq=len(self._events) + 1, action=status, spec=json.loads(canonical_json(spec)),
                  spec_fingerprint=expected_fingerprint, by=who.strip(),
                  rationale=rationale or '', recorded_at=recorded_at,
                  forecast_version=snap.version, forecast_fingerprint=snap.fingerprint,
                  matrix_summary=_summary(rep),
                  acknowledged_singular=bool(status == 'approved' and acknowledge_singular and
                                             rep['singular']),
                  withdraws_seq=None, anchor_event_count=self.anchors.event_count(),
                  origin='recorded')
        ev['record_fingerprint'] = fingerprint(ev)
        self._events.append(canonical_json(ev))
        return ev

    def withdraw(self, who, recorded_at=None):
        last = self._latest()
        if last is None or last['action'] == 'withdrawn':
            raise AascError('there is no dependence specification to withdraw')
        if not isinstance(who, str) or not who.strip():
            raise AascError('the analyst name is required')
        snap = self.anchors.forecast.snapshot()
        ev = dict(last, seq=len(self._events) + 1, action='withdrawn', by=who.strip(),
                  rationale='', recorded_at=recorded_at, forecast_version=snap.version,
                  forecast_fingerprint=snap.fingerprint, withdraws_seq=last['seq'],
                  acknowledged_singular=False, anchor_event_count=self.anchors.event_count(),
                  origin='recorded')
        ev.pop('record_fingerprint')
        ev['record_fingerprint'] = fingerprint(ev)
        self._events.append(canonical_json(ev))

    def current(self):
        last = self._latest()
        return None if last is None or last['action'] == 'withdrawn' else last

    def status(self):
        """dict(status 'not_set' | 'proposed' | 'approved' | 'stale', reasons, record). 'stale':
        the recorded specification no longer matches the CURRENT complete set of eligible
        governing calibration events."""
        cur = self.current()
        if cur is None:
            return dict(status='not_set', reasons=[], record=None)
        _, reasons = _current_identity_problems(self.anchors, cur['spec'])
        return dict(status='stale' if reasons else cur['action'], reasons=reasons, record=cur)

    def approved_spec(self):
        """The approved specification if it is CURRENT; raises otherwise."""
        st = self.status()
        if st['status'] != 'approved':
            raise AascError([f'no current approved dependence specification (status: '
                             f'{st["status"]})'] + st['reasons'])
        return st['record']['spec']

    def to_document(self):
        return dict(format=LEDGER_FORMAT, events=self.history())

    @classmethod
    def from_document(cls, doc, anchors):
        """Validated restore (AASC-III-R01). Hashes are recomputed, but a self-consistent hash is
        not authentication, so every event is also validated structurally and relationally:
        exact keys and types; the deal; a known forecast version with its exact fingerprint,
        never earlier than the previous event; the specification (complete identities); every
        identity against the anchor history at that version (identity_problems); the matrix
        summary recomputed; singular acknowledgement exactly when an approved matrix is singular;
        a withdrawal names and repeats the event it withdraws. Any failure refuses the whole
        document; nothing is migrated."""
        if isinstance(doc, dict) and doc.get('format') in DEV_FORMATS:
            raise AascError(f'{doc["format"]} is the pre-review development format of PR #23 and '
                            'is not supported (nothing was restored)')
        if not isinstance(doc, dict) or doc.get('format') != LEDGER_FORMAT or \
                set(doc) != {'format', 'events'} or not isinstance(doc['events'], list):
            raise AascError(f'not a {LEDGER_FORMAT} document')
        led = cls(anchors)
        nver = len(anchors.forecast.versions)
        last_version, last_count, prev = 0, 0, None
        for i, ev in enumerate(doc['events'], 1):
            w = f'dependence event {i}'
            if not isinstance(ev, dict) or set(ev) != set(EVENT_KEYS):
                raise AascError(f'{w}: keys must be exactly {list(EVENT_KEYS)}')
            if ev['seq'] != i or ev['action'] not in ACTIONS or ev['origin'] != 'recorded':
                raise AascError(f'{w}: malformed, out of order or unknown action / origin')
            body = {k: v for k, v in ev.items() if k != 'record_fingerprint'}
            if fingerprint(body) != ev['record_fingerprint']:
                raise AascError(f'{w}: record fingerprint mismatch')
            if spec_fingerprint(ev['spec']) != ev['spec_fingerprint']:
                raise AascError(f'{w}: specification fingerprint mismatch')
            if not isinstance(ev['by'], str) or not ev['by'].strip() or \
                    not isinstance(ev['rationale'], str) or \
                    not (ev['recorded_at'] is None or isinstance(ev['recorded_at'], str)):
                raise AascError(f'{w}: analyst, rationale or time malformed')
            v = ev['forecast_version']
            if not _is_int(v) or not 1 <= v <= nver or v < last_version or \
                    anchors.forecast.snapshot(v).fingerprint != ev['forecast_fingerprint']:
                raise AascError(f'{w}: forecast version / fingerprint do not match the forecast '
                                'ledger (or are earlier than the previous event)')
            last_version = v
            cnt = ev['anchor_event_count']
            cp = anchors.prefix_version_problems(cnt, v)
            if not cp and cnt < last_count:
                cp = [f'anchor event count {cnt} is smaller than the previous event\'s '
                      f'({last_count})']
            if cp:
                raise AascError([f'{w}: anchor high-water mark inconsistent:'] + cp)
            last_count = cnt
            probs = structure_problems(ev['spec'])
            if not probs and ev['spec']['deal_id'] != anchors.forecast.deal_id:
                probs.append('the specification belongs to another deal')
            if probs:
                raise AascError([f'{w}:'] + probs)
            rep = D.matrix_report(ev['spec']['drivers'], ev['spec']['matrix'])
            if ev['action'] == 'withdrawn':
                if prev is None or prev['action'] == 'withdrawn' or \
                        ev['withdraws_seq'] != prev['seq'] or \
                        ev['spec_fingerprint'] != prev['spec_fingerprint'] or \
                        ev['matrix_summary'] != prev['matrix_summary'] or \
                        ev['acknowledged_singular'] is not False:
                    raise AascError(f'{w}: a withdrawal must follow, name and repeat the '
                                    'specification it withdraws')
            else:
                if ev['withdraws_seq'] is not None:
                    raise AascError(f'{w}: only a withdrawal names a withdrawn event')
                probs = spec_problems(ev['spec'], for_approval=ev['action'] == 'approved')
                if ev['action'] == 'approved' and not ev['rationale'].strip():
                    probs.append('an approval needs a rationale')
                if not _summary_matches(ev['matrix_summary'], rep):
                    probs.append('the recorded matrix summary does not match the matrix')
                want = ev['action'] == 'approved' and bool(rep['singular'])
                if ev['acknowledged_singular'] is not want:
                    probs.append('singular acknowledgement inconsistent with the matrix '
                                 '(required exactly for an approved singular matrix)')
                probs += identity_problems(anchors, ev['spec']['marginals'], v, w, cnt)
                if probs:
                    raise AascError([f'{w}: not a valid historical record:'] + probs)
            led._events.append(canonical_json(ev))
            prev = ev
        return led


# ---- sampler ------------------------------------------------------------------------------
def dist_params(dist):
    """Canonical parameters of an approved distribution (AASC-III-R06): every number that
    determines its values, so the run manifest binds deterministic values too."""
    if isinstance(dist, M.Deterministic):
        return dict(type='deterministic', base=dist.base)
    if isinstance(dist, M.TwoPiece):
        return dict(type='two_piece', kernel=dist.k.name, nu=getattr(dist.k, 'nu', None),
                    base=dist.base, s_down=dist.s_down, s_up=dist.s_up)
    if isinstance(dist, M.Bounded):
        return dict(type='bounded', transform=dict(kind=dist.t.kind, lower=dist.t.lower,
                                                   upper=dist.t.upper),
                    inner=dist_params(dist.inner))
    raise AascError(f'unsupported distribution type {type(dist).__name__}')


def cell_manifest(cells, drivers, periods):
    """Every driver-period of a run (stochastic drivers, then fixed drivers; periods ascending):
    identity, method, the forecast values and percentiles used, and the canonical distribution
    parameters - including the FIXED values of deterministic drivers and periods, which are not
    in the latent / value arrays."""
    out = []
    for d in drivers:
        for p in periods:
            c = cells[(d, p)]
            out.append(dict(driver_id=d, period_index=p, anchor_seq=c['anchor_seq'],
                            calibration_fingerprint=c['calibration_fingerprint'],
                            method=c['method'], deterministic=c['deterministic'],
                            values={k: c['values'][k] for k in SCENARIOS},
                            percentiles=(dict(c['percentiles']) if c['percentiles'] is not None
                                         else None),
                            distribution=dist_params(c['dist'])))
    return json.loads(canonical_json(out))


def validate_fixed_cell(driver_id, period_index, dist):
    """A fixed (deterministic) value must be a finite number inside its own support, exactly as
    the per-draw contract requires of stochastic draws (AASC-III-R06)."""
    if not isinstance(dist, M.Deterministic):
        raise AascError(f'{driver_id}, period {period_index}: not a deterministic treatment')
    if not isinstance(dist.base, float) or not math.isfinite(dist.base):
        raise AascError(f'{driver_id}, period {period_index}: fixed value {dist.base!r} is not a '
                        'finite number; the run fails')
    try:
        M.validate_draws(dist, [dist.base])
    except AascError as e:
        raise AascError([f'{driver_id}, period {period_index}: fixed value invalid; the run '
                         'fails'] + e.problems)


class _CellsView(Mapping):
    """Read-only view of a run's driver-period cells: every lookup returns a DEEP COPY, so changing
    a returned distribution or value cannot change the run."""
    __slots__ = ('_cells',)

    def __init__(self, cells):
        self._cells = cells

    def __getitem__(self, key):
        return copy.deepcopy(self._cells[key])

    def __iter__(self):
        return iter(list(self._cells))

    def __len__(self):
        return len(self._cells)


class JointRun:
    """A reproducible joint preview run, IMMUTABLE through its public interface (AASC-III-R05 /
    R06): the record and the specification are stored as canonical JSON and returned as copies;
    the constructor takes its OWN copies of the latent and value arrays and of every cell
    (distribution objects included) and refuses arrays or cells that do not match the record's
    path digest and cell manifest; cells are returned as deep copies; arrays as read-only views;
    the dimensions n, N, T are derived read-only properties; no attribute can be added. This is
    ordinary API integrity, not cryptographic protection against a caller that edits private
    attributes (integrity_problems detects such edits)."""
    __slots__ = ('_record', '_spec', '_latent', '_values', '_cells', '_drivers', '_periods',
                 '_fixed')

    def __init__(self, record, latent, values, cells, spec):
        self._record = canonical_json(record)
        self._spec = canonical_json(spec)
        self._latent, self._values = array('d', latent), array('d', values)
        self._cells = {k: copy.deepcopy(dict(c)) for k, c in cells.items()}
        self._drivers, self._periods = tuple(record['driver_order']), tuple(record['periods'])
        self._fixed = tuple(record['fixed_drivers'])
        probs = integrity_problems(self)
        if probs:
            raise AascError(['the run does not match its record:'] + probs)

    record = property(lambda self: json.loads(self._record))
    spec = property(lambda self: json.loads(self._spec))
    cells = property(lambda self: _CellsView(self._cells))
    drivers = property(lambda self: list(self._drivers))
    periods = property(lambda self: list(self._periods))
    fixed_drivers = property(lambda self: list(self._fixed))
    latent = property(lambda self: memoryview(self._latent).toreadonly())
    values = property(lambda self: memoryview(self._values).toreadonly())
    run_id = property(lambda self: json.loads(self._record)['run_id'])
    n = property(lambda self: json.loads(self._record)['n_paths'])
    N = property(lambda self: len(self._drivers))
    T = property(lambda self: len(self._periods))

    def cell(self, driver, period):
        return copy.deepcopy(self._cells[(driver, period)])

    def idx(self, path, t, j):
        return (path * self.T + t) * self.N + j

    def column(self, which, driver, period):
        j, t = self._drivers.index(driver), self._periods.index(period)
        arr = self._latent if which == 'latent' else self._values
        T, N = len(self._periods), len(self._drivers)
        return [arr[(k * T + t) * N + j] for k in range(self.n)]

    def value(self, path, driver, period):
        if driver in self._fixed:
            return self._cells[(driver, period)]['dist'].base
        return self._values[(path * self.T + self._periods.index(period)) * self.N
                            + self._drivers.index(driver)]


def _digest(*arrays):
    h = hashlib.sha256()
    for a in arrays:
        b = a
        if sys.byteorder == 'big':
            b = type(a)(a.typecode, a)
            b.byteswap()
        h.update(b.tobytes())
    return h.hexdigest()


def integrity_problems(run):
    """Digest and identifier checks of a run (AASC-III-R05): the recorded path digest must equal
    the digest of the held arrays, the run identifier the fingerprint of the record, and the
    specification fingerprint the fingerprint of the recorded specification."""
    rec = run.record
    out = []
    if _digest(run._latent, run._values) != rec['path_digest']:
        out.append('path digest does not match the held latent shocks and values')
    if fingerprint({k: v for k, v in rec.items() if k != 'run_id'}) != rec['run_id']:
        out.append('run identifier does not match the record')
    if spec_fingerprint(rec['dependence_spec']) != rec['dependence_spec_fingerprint'] or \
            canonical_json(rec['dependence_spec']) != run._spec:
        out.append('specification does not match the record')
    if len(run._latent) != rec['n_paths'] * len(run._periods) * len(run._drivers) or \
            len(run._values) != len(run._latent):
        out.append('array sizes do not match the recorded dimensions')
    try:
        held = cell_manifest(run._cells, list(run._drivers) + list(run._fixed),
                             list(run._periods))
    except (AascError, KeyError, AttributeError, TypeError) as e:
        held = f'unreadable ({e})'
    if held != rec['cell_manifest']:
        out.append('cell manifest (distribution parameters, fixed values, forecast values) does '
                   'not match the record')
    return out


def independence_spec(spec):
    """The explicitly defined INDEPENDENCE comparison: identity latent matrix, phi = 0, same
    drivers, periods and marginal identities."""
    out = json.loads(canonical_json(spec))
    out['matrix'] = D.identity(len(spec['drivers']))
    out['relationships'] = {}
    out['independence_rationale'] = INDEPENDENCE_RATIONALE
    out['persistence'] = dict(method=D.PERSISTENCE_METHOD, version=D.PERSISTENCE_VERSION,
                              phi=0.0, source='analyst_judgment',
                              rationale='independence comparison: no persistence')
    return out


def _generate(dists, spec, seed, n_paths):
    """Shared path generator (fixed RNG consumption order: path, period, N latent dimensions)."""
    drivers, periods = spec['drivers'], spec['periods']
    N, T = len(drivers), len(periods)
    rep = D.matrix_report(drivers, spec['matrix'])
    c, rank = rep['factor'], rep['rank']
    phi = float(spec['persistence']['phi'])
    a = math.sqrt(1.0 - phi * phi)
    rng = D.LatentRng(seed)
    lat, val = D.new_values_array(n_paths * T * N), D.new_values_array(n_paths * T * N)
    beyond = 0
    for k in range(n_paths):
        prev = None
        for t in range(T):
            e = [rng.normal() for _ in range(N)]
            w = [math.fsum(c[i][q] * e[q] for q in range(rank)) for i in range(N)]
            z = w if prev is None else [phi * prev[i] + a * w[i] for i in range(N)]
            base = (k * T + t) * N
            for i in range(N):
                zi = z[i]
                if not math.isfinite(zi):
                    raise AascError(f'path {k}, period {periods[t]}, {drivers[i]}: non-finite '
                                    'latent shock; the run fails')
                if abs(zi) > D.VALIDATED_Z:
                    beyond += 1
                lat[base + i] = zi
                val[base + i] = D.latent_value(dists[t][i], zi)
            prev = z
    for t, p in enumerate(periods):
        for i, d in enumerate(drivers):
            col = [val[(k * T + t) * N + i] for k in range(n_paths)]
            try:
                M.validate_draws(dists[t][i], col)
            except AascError as e:
                raise AascError([f'{d}, period {p}: per-draw validation failed; the run fails '
                                 '(nothing is clipped, dropped, redrawn, replaced or truncated)']
                                + e.problems)
    return lat, val, beyond, rep


def _check_run_inputs(n_paths, seed, spec):
    if not _is_int(n_paths) or not 2 <= n_paths <= D.MAX_PATHS:
        raise AascError(f'the number of paths must be a whole number in [2, {D.MAX_PATHS}]')
    if not _is_int(seed) or not 0 <= seed < 2 ** 63:
        raise AascError('the seed must be a whole number in [0, 2^63)')
    cells = n_paths * len(spec['drivers']) * len(spec['periods'])
    if cells > D.MAX_CELLS:
        raise AascError(f'{n_paths} paths x {len(spec["periods"])} periods x '
                        f'{len(spec["drivers"])} drivers exceeds the preview memory limit of '
                        f'{D.MAX_CELLS} cells')


def simulate(anchors, spec, seed, n_paths, kind='approved', ledger=None, run_label=''):
    """Generate a joint preview run, with the authority checks at THIS boundary (AASC-III-R02):
    the specification's deal is the anchors' deal and its COMPLETE marginal identities are the
    current governing calibration events; a supplied ledger must belong to these anchors.
    kind 'approved': exactly the CURRENT approved specification of ``ledger``; the run names that
    approval event. 'illustrative': an unapproved valid specification, labelled. 'independence':
    the independence comparison DERIVED here from ``spec`` (identity matrix, phi = 0; the source
    fingerprint is recorded) - a correlated matrix can never run under that label. Every draw is
    validated; any invalid draw fails the whole run."""
    if kind not in RUN_KINDS:
        raise AascError(f'run kind must be one of {list(RUN_KINDS)}')
    if ledger is not None and (not isinstance(ledger, DependenceLedger) or
                               ledger.anchors is not anchors):
        raise AascError('the dependence ledger does not belong to these calibrations')
    probs = structure_problems(spec)
    if probs:
        raise AascError(['the specification cannot be simulated:'] + probs)
    if spec['deal_id'] != anchors.forecast.deal_id:
        raise AascError('the specification belongs to another deal')
    approval, source_fp, source = None, None, None
    if kind == 'approved':
        if ledger is None:
            raise AascError('an approved run needs the dependence ledger')
        appr = ledger.approved_spec()
        if spec_fingerprint(appr) != spec_fingerprint(spec):
            raise AascError('only the CURRENT APPROVED specification can be used for an approved '
                            'run (the displayed specification differs: unsaved values are never '
                            'used by an approved simulation)')
        approval = ledger.current()
    elif kind == 'independence':
        source_fp, source = spec_fingerprint(spec), json.loads(canonical_json(spec))
        spec = independence_spec(spec)
    probs = spec_problems(spec, for_approval=kind != 'illustrative')
    if probs:
        raise AascError(['the specification cannot be simulated:'] + probs)
    _check_run_inputs(n_paths, seed, spec)
    g, idp = _current_identity_problems(anchors, spec)
    if idp:
        raise AascError(['the specification is STALE or ineligible (no substitute is used):']
                        + idp)
    for (d, p), c in g['cells'].items():
        if c['deterministic']:
            validate_fixed_cell(d, p, c['dist'])
    dists = [[g['cells'][(d, p)]['dist'] for d in spec['drivers']] for p in spec['periods']]
    lat, val, beyond, rep = _generate(dists, spec, seed, n_paths)
    snap = anchors.forecast.snapshot()
    counts = (anchors.event_count(), len(ledger.history()) if ledger is not None else None)
    manifest = cell_manifest(g['cells'], spec['drivers'] + spec['fixed_drivers'], spec['periods'])
    record = _record(spec, kind, run_label, anchors.forecast.deal_id, snap.version,
                     snap.fingerprint, approval, source_fp, rep, seed, n_paths, beyond, lat, val,
                     source, counts, manifest)
    return JointRun(record, lat, val, g['cells'], spec)


def _record(spec, kind, label, deal, version, ffp, approval, source_fp, rep, seed, n, beyond,
            lat, val, source, counts, manifest):
    N, T = len(spec['drivers']), len(spec['periods'])
    record = dict(
        format=RUN_FORMAT, preview_only=True, designation=PREVIEW_ONLY, kind=kind,
        label=label, deal_id=deal, forecast_version=version, forecast_fingerprint=ffp,
        marginal_calibrations=spec['marginals'], dependence_spec_fingerprint=spec_fingerprint(spec),
        dependence_spec=json.loads(canonical_json(spec)), source_spec_fingerprint=source_fp,
        source_spec=source,
        approved_record_fingerprint=approval['record_fingerprint'] if approval else None,
        approval_seq=approval['seq'] if approval else None,
        anchor_event_count=counts[0], dependence_event_count=counts[1], cell_manifest=manifest,
        driver_order=list(spec['drivers']), fixed_drivers=list(spec['fixed_drivers']),
        periods=list(spec['periods']), copula=dict(spec['copula']), matrix=spec['matrix'],
        factor_rank=rep['rank'], reconstruction_error=rep['reconstruction_error'],
        persistence=dict(spec['persistence']), rng=D.RNG_NAME, rng_implementation=D.RNG_IMPL,
        rng_note=D.RNG_IMPL_NOTE, python=platform.python_version(), seed=seed, n_paths=n,
        validation=dict(marginal_gate=GATE_TEXT,
                        per_draw=f'{n * N * T} draws finite and inside their support',
                        latent_beyond_validated_grid=beyond, latent_beyond_note=BEYOND_NOTE),
        path_digest=_digest(lat, val))
    record['run_id'] = fingerprint(record)
    return record


def validate_run_record(rec, ledger):
    """Structural and relational validation of a recorded run manifest (AASC-III-R01): exact
    keys; a self-consistent identifier; one specification from which EVERY redundant manifest
    field (driver order, fixed drivers, periods, copula, matrix, persistence, marginal
    identities, factor rank and reconstruction error) must be reproduced exactly; the deal and
    forecast binding; the generator and its version; allowed kind, seed, path count and cell
    limits; validation texts; a 64-hex digest; kind semantics (approved: names an APPROVED
    dependence event of this history with this specification, recorded no later than the run;
    independence: the derived identity / phi = 0 form; illustrative: no approval); every marginal
    identity against the anchor history at the run's forecast version. Returns the record or
    raises; nothing is repaired."""
    anchors = ledger.anchors
    if isinstance(rec, dict) and rec.get('format') in DEV_FORMATS:
        raise AascError(f'{rec["format"]} is the pre-review development run format of PR #23 and '
                        'is not supported')
    if not isinstance(rec, dict) or set(rec) != set(RUN_KEYS) or rec['format'] != RUN_FORMAT:
        raise AascError(f'joint run record: keys must be exactly {list(RUN_KEYS)} ({RUN_FORMAT})')
    p = []
    if fingerprint({k: v for k, v in rec.items() if k != 'run_id'}) != rec['run_id']:
        p.append('run identifier does not match its content')
    spec = rec['dependence_spec']
    sp = structure_problems(spec)
    if sp:
        raise AascError(['joint run record: specification malformed:'] + sp)
    if spec_fingerprint(spec) != rec['dependence_spec_fingerprint']:
        p.append('specification fingerprint mismatch')
    if rec['preview_only'] is not True or rec['designation'] != PREVIEW_ONLY:
        p.append('the preview-only designation is missing or altered')
    if rec['kind'] not in RUN_KINDS or not isinstance(rec['label'], str):
        p.append(f'kind must be one of {list(RUN_KINDS)}')
    if rec['deal_id'] != anchors.forecast.deal_id or spec['deal_id'] != rec['deal_id']:
        p.append('the run belongs to another deal')
    v = rec['forecast_version']
    if not _is_int(v) or not 1 <= v <= len(anchors.forecast.versions) or \
            anchors.forecast.snapshot(v).fingerprint != rec['forecast_fingerprint']:
        p.append('forecast version / fingerprint do not match the forecast ledger')
        v = None
    for key, want in (('marginal_calibrations', spec['marginals']),
                      ('driver_order', spec['drivers']), ('fixed_drivers', spec['fixed_drivers']),
                      ('periods', spec['periods']), ('copula', spec['copula']),
                      ('matrix', spec['matrix']), ('persistence', spec['persistence'])):
        if rec[key] != want:
            p.append(f'{key} does not match the recorded specification')
    for key, want in (('rng', D.RNG_NAME), ('rng_implementation', D.RNG_IMPL),
                      ('rng_note', D.RNG_IMPL_NOTE)):
        if rec[key] != want:
            p.append(f'{key} is not this generator ({want})')
    if not isinstance(rec['python'], str):
        p.append('python version malformed')
    try:
        _check_run_inputs(rec['n_paths'], rec['seed'], spec)
    except AascError as e:
        p += e.problems
    if not _hex(rec['path_digest']):
        p.append('path digest is not a 64-character hexadecimal SHA-256')
    val = rec['validation']
    if not isinstance(val, dict) or set(val) != set(VALIDATION_KEYS):
        p.append('validation block malformed')
    elif not p:
        cells = rec['n_paths'] * len(spec['drivers']) * len(spec['periods'])
        b = val['latent_beyond_validated_grid']
        if val['marginal_gate'] != GATE_TEXT or val['latent_beyond_note'] != BEYOND_NOTE or \
                val['per_draw'] != f'{cells} draws finite and inside their support' or \
                not _is_int(b) or not 0 <= b <= cells:
            p.append('validation results inconsistent with the manifest')
    probs = spec_problems(spec, for_approval=rec['kind'] in ('approved', 'independence'))
    p += probs
    if not probs:
        rep = D.matrix_report(spec['drivers'], spec['matrix'])
        if rec['factor_rank'] != rep['rank'] or not isinstance(
                rec['reconstruction_error'], (int, float)) or \
                abs(rec['reconstruction_error'] - rep['reconstruction_error']) > EIG_COMPARE_TOL:
            p.append('factor rank / reconstruction error do not match the matrix')
    k = rec['kind']
    hist = ledger.history()
    dc = rec['dependence_event_count']
    if dc is not None:
        if not _is_int(dc) or not 0 <= dc <= len(hist):
            p.append(f'dependence event count {dc!r} is not within the dependence history')
        elif v is not None:
            if dc and hist[dc - 1]['forecast_version'] > v:
                p.append(f'dependence event {dc} was recorded after forecast version {v}')
            if dc < len(hist) and hist[dc]['forecast_version'] < v:
                p.append(f'dependence event {dc + 1}, recorded at forecast version '
                         f'{hist[dc]["forecast_version"]} < {v}, must already have existed when '
                         'the run was made: the dependence event count is too small (a '
                         'withdrawal or replacement before the run cannot be skipped)')
    if k == 'approved':
        seq = rec['approval_seq']
        ev = hist[seq - 1] if _is_int(seq) and 1 <= seq <= len(hist) else None
        if ev is None or ev['action'] != 'approved' or \
                ev['record_fingerprint'] != rec['approved_record_fingerprint'] or \
                ev['spec_fingerprint'] != rec['dependence_spec_fingerprint'] or \
                rec['source_spec_fingerprint'] is not None or rec['source_spec'] is not None:
            p.append('an approved run must name the exact approved dependence event of this '
                     'history that carries its specification')
        elif not _is_int(dc) or not seq <= dc:
            p.append('an approved run must record the dependence event count, which must '
                     'include its approval')
        elif hist[dc - 1]['seq'] != seq:
            p.append(f'the governing dependence event when the run was made (event {dc}, '
                     f'{hist[dc - 1]["action"]}) is not the named approval {seq}: the approval had '
                     'been withdrawn or replaced')
        elif not _is_int(rec['anchor_event_count']) or \
                rec['anchor_event_count'] < ev['anchor_event_count']:
            p.append('the run\'s anchor event count precedes its approval\'s')
    else:
        if rec['approved_record_fingerprint'] is not None or rec['approval_seq'] is not None:
            p.append(f'a {k} run cannot name a dependence approval')
        if k == 'independence':
            src = rec['source_spec']
            sp_ = structure_problems(src) if isinstance(src, dict) else ['missing']
            if spec != independence_spec(spec) or sp_ or \
                    spec_fingerprint(src) != rec['source_spec_fingerprint'] or \
                    independence_spec(src) != spec:
                p.append('an independence run must carry its ACTUAL source specification, whose '
                         'fingerprint matches and whose derived independence form is the run\'s '
                         'specification')
        elif rec['source_spec_fingerprint'] is not None or rec['source_spec'] is not None:
            p.append('only an independence run names a source specification')
    if v is not None and not p:
        p += identity_problems(anchors, spec['marginals'], v, 'run', rec['anchor_event_count'])
    if not p:
        try:
            rebuilt = cell_manifest(reproduction_cells(anchors, rec),
                                    spec['drivers'] + spec['fixed_drivers'], spec['periods'])
        except AascError as e:
            rebuilt = None
            p += e.problems
        if rebuilt is not None and rebuilt != rec['cell_manifest']:
            p.append('the cell manifest (fixed values, distribution parameters, forecast values) '
                     'does not match the calibrations and forecast it names')
    if p:
        raise AascError(['joint run record refused:'] + p)
    return rec


def reproduction_cells(anchors, rec):
    """Distributions of a RECORDED run rebuilt from its own calibration events and the forecast
    values at the run's forecast version (historical, not current)."""
    snap = anchors.forecast.snapshot(rec['forecast_version'])
    cells = {}
    for m in rec['marginal_calibrations']:
        ev = anchors.event(m['anchor_seq'])
        vals = _values(snap, m['driver_id'], m['period_index'])
        res = M.calibrate(m['driver_id'], vals, ev['percentiles'], ev['spec'])
        if res['status'] != 'ok':
            raise AascError(f'{m["driver_id"]}, period {m["period_index"]}: the recorded '
                            f'calibration cannot be rebuilt ({res["status"]})')
        cells[(m['driver_id'], m['period_index'])] = _cell(m['driver_id'], m['period_index'], ev,
                                                           res['dist'], vals)
    return cells


def verify_run(anchors, record, ledger):
    """See below; ``anchors`` must be the very ledger the dependence ledger is bound to."""
    if anchors is not ledger.anchors:
        raise AascError('verify_run: the anchor ledger is not the one the dependence ledger is '
                        'bound to (validation and reproduction must use the same history)')
    return _verify(record, ledger)


def _verify(record, ledger):
    """Reproduce a RECORDED run from its own marginal calibration events, forecast version,
    specification, seed and path count, and compare the path digest. This verifies historical
    runs too (it does not require the run to be current) and returns (digest matches, the
    reproduced run); the reproduced run carries the original record and is NOT made executable:
    run_status / require_current decide that."""
    validate_run_record(record, ledger)
    spec = record['dependence_spec']
    cells = reproduction_cells(ledger.anchors, record)
    dists = [[cells[(d, p)]['dist'] for d in spec['drivers']] for p in spec['periods']]
    lat, val, _, _ = _generate(dists, spec, record['seed'], record['n_paths'])
    ok = _digest(lat, val) == record['path_digest']
    return ok, JointRun(record, lat, val, cells, spec)


def run_status(run, ledger):
    """'current' (an intact APPROVED run of the current approved dependence event over the
    current marginals: executable), 'historical' (an approved run whose approval or marginals
    have since changed, withdrawn or been replaced: kept for the record, never executable),
    'comparison' (illustrative or independence: never executable) or 'invalid' (integrity
    failure)."""
    rec = run.record
    reasons = integrity_problems(run)
    if reasons:
        return dict(status='invalid', executable=False, reasons=reasons)
    if rec['kind'] != 'approved':
        _, idp = _current_identity_problems(ledger.anchors, rec['dependence_spec'])
        return dict(status='comparison', executable=False,
                    reasons=([f'{rec["kind"]} run: a comparison, never an executable approved '
                              'run'] + (['its marginals are no longer current: ' + x for x in idp]
                                        if idp else [])))
    st = ledger.status()
    cur = ledger.current()
    if cur is None or cur['record_fingerprint'] != rec['approved_record_fingerprint']:
        reasons.append('the dependence approval it used is no longer the current record '
                       '(withdrawn, replaced or superseded)')
    if st['status'] != 'approved':
        reasons += [f'dependence status is now {st["status"].upper()}'] + st['reasons']
    _, idp = _current_identity_problems(ledger.anchors, rec['dependence_spec'])
    reasons += [x for x in idp if x not in reasons]
    if reasons:
        return dict(status='historical', executable=False, reasons=reasons)
    return dict(status='current', executable=True, reasons=[])


def require_current(run, ledger):
    """The ONLY hand-off check for any downstream use (e.g. a future Tranche IV adapter): raises
    unless the run is intact (arrays, cells and record agree), its COMPLETE manifest validates
    against this governing ledger (validate_run_record: identities, counts, approval, cell
    manifest rebuilt from the ledger) and it is approved and current. It does NOT bind the rest of
    the financial baseline (unselected forecast drivers, financing terms): a downstream consumer
    must bind that snapshot separately."""
    if not isinstance(run, JointRun) or not isinstance(ledger, DependenceLedger):
        raise AascError('require_current needs a JointRun and its DependenceLedger')
    probs = integrity_problems(run)
    if probs:
        raise AascError(['run integrity failed; not executable'] + probs)
    validate_run_record(run.record, ledger)
    st = run_status(run, ledger)
    if not st['executable']:
        raise AascError([f'run {run.record["run_id"][:16]} is {st["status"].upper()}: not '
                         'executable'] + st['reasons'])
    return st


# ---- diagnostics --------------------------------------------------------------------------
def adverse_side(driver_id):
    a = DRIVERS[driver_id]['adverse_direction']
    return dict(lower='below', higher='above').get(a)


def _tail(dist, x, side):
    return dist.cdf(x) if side == 'below' else dist.sf(x)


def _hit(v, x, side):
    return v <= x if side == 'below' else v > x


def layout_notes(run):
    """Plain statements of how each driver enters the run (fixed, mixed deterministic periods,
    analyst-defined direction)."""
    out = []
    for d in run.fixed_drivers:
        out.append(f'{d}: approved deterministic in every period - fixed value, no stochastic '
                   'dimension, no correlation')
    for d in run.drivers:
        det = [p for p in run.periods if run.cells[(d, p)]['deterministic']]
        if det:
            out.append(f'{d}: deterministic in period(s) {det} - operating value fixed there; the '
                       'latent chain continues through those periods (latent diagnostics only)')
    for d in run.drivers + run.fixed_drivers:
        if adverse_side(d) is None:
            out.append(f'{d}: adverse direction defined by the analyst - no preset assumes one')
    return out


def marginal_reconciliation(run):
    """Per stochastic driver-period: analytic quantile versus empirical quantile, and the
    empirical CDF at the analytic quantile with its binomial standard error (density-free). Each
    row has a status; an analytic or empirical quantile that is not a finite number is labelled
    'unavailable' instead of being reported (AASC-III-R03)."""
    rows = []
    for d in run.drivers:
        for p in run.periods:
            cell = run.cells[(d, p)]
            if cell['deterministic']:
                continue
            xs = sorted(run.column('values', d, p))
            n = len(xs)
            pct = cell['percentiles']
            for u in sorted({0.01, 0.1, 0.5, 0.9, 0.99, pct['bear'], pct['bull']}):
                row = dict(driver_id=d, period_index=p, probability=u, analytic=None,
                           empirical=None, empirical_cdf_at_analytic=None,
                           standard_error=math.sqrt(u * (1 - u) / n), z=None, status='ok')
                try:
                    q = cell['dist'].ppf(u)
                    if not math.isfinite(q):
                        raise AascError(f'analytic quantile {q!r}')
                    e = D.empirical_quantile(xs, u)
                except (AascError, OverflowError, ValueError) as ex:
                    row['status'] = f'unavailable: {getattr(ex, "problems", [ex])[0]}'
                    rows.append(row)
                    continue
                k = _bisect_le(xs, q)
                row.update(analytic=q, empirical=e, empirical_cdf_at_analytic=k / n,
                           z=(k / n - u) / row['standard_error'])
                rows.append(row)
    return rows


def _bisect_le(sorted_xs, x):
    lo, hi = 0, len(sorted_xs)
    while lo < hi:
        mid = (lo + hi) // 2
        if sorted_xs[mid] <= x:
            lo = mid + 1
        else:
            hi = mid
    return lo


def scenario_breaches(run):
    """How often simulated drivers breach their ORIGINAL bear value in the adverse direction,
    against the approved tail probability of the bear anchor. Rows that cannot be assessed say
    why (analyst-defined direction, deterministic period, missing bear value)."""
    out = []
    for d in run.drivers:
        side = adverse_side(d)
        for p in run.periods:
            cell = run.cells[(d, p)]
            bear = cell['values']['bear']
            row = dict(driver_id=d, period_index=p, bear=bear, side=side)
            if side is None:
                out.append(dict(row, status='not assessed: adverse direction defined by the '
                                            'analyst'))
            elif cell['deterministic']:
                out.append(dict(row, status='not applicable: deterministic period'))
            elif bear is None:
                out.append(dict(row, status='not applicable: no bear value'))
            else:
                xs = run.column('values', d, p)
                k = sum(1 for v in xs if _hit(v, bear, side))
                out.append(dict(row, status='ok', approved_probability=_tail(cell['dist'], bear,
                                                                              side),
                                **D.proportion(k, run.n)))
    return out


def correlation_diagnostics(run):
    """Per pair and period: input latent correlation, realised latent Pearson (with its large-
    sample standard error (1 - rho^2) / sqrt(n) over independent paths), realised Spearman of the
    operating values with the Gaussian-copula reference (6 / pi) asin(rho / 2), and realised
    Pearson of the operating values (depends on the marginals; NOT specified by the matrix). When
    either operating value is constant (a deterministic period of a mixed driver) the operating
    diagnostics and the rank reference are NOT APPLICABLE; the latent values still describe the
    latent chain (AASC-III-R04)."""
    out = []
    m = run.spec['matrix']
    for i in range(run.N):
        for j in range(i + 1, run.N):
            di, dj = run.drivers[i], run.drivers[j]
            for p in run.periods:
                rho = m[i][j]
                zi, zj = run.column('latent', di, p), run.column('latent', dj, p)
                row = dict(pair=(di, dj), period_index=p, input_latent=rho,
                           realised_latent=D.pearson(zi, zj),
                           latent_se=(1 - rho * rho) / math.sqrt(run.n),
                           spearman_reference=None, realised_spearman_values=None,
                           realised_pearson_values=None)
                det = [d for d in (di, dj) if run.cells[(d, p)]['deterministic']]
                if det:
                    row['operating_status'] = (f'not applicable: constant operating value '
                                               f'({", ".join(det)} deterministic in period {p}); '
                                               'latent values describe the latent chain only')
                else:
                    xi, xj = run.column('values', di, p), run.column('values', dj, p)
                    row.update(operating_status='ok',
                               spearman_reference=D.spearman_reference(rho),
                               realised_spearman_values=D.spearman(xi, xj),
                               realised_pearson_values=D.pearson(xi, xj))
                out.append(row)
    return out


JACKKNIFE_GROUPS = 20


def temporal_diagnostics(run):
    """Lag-1 latent autocorrelation per driver (AASC-III-R03). Per transition t -> t+1 the n
    pairs come from independent paths: estimate with its large-sample standard error
    (1 - phi^2) / sqrt(n). The pooled estimate over all transitions uses pairs that are
    DEPENDENT within a path, so its standard error is a delete-one-group jackknife over
    JACKKNIFE_GROUPS groups of whole paths (path k in group k mod G); no independence of pooled
    pairs is assumed."""
    phi = run.spec['persistence']['phi']
    out = []
    if run.T < 2:
        return out
    for d in run.drivers:
        j = run.drivers.index(d)
        cols = [run.column('latent', d, p) for p in run.periods]
        per = [dict(from_period=run.periods[t], to_period=run.periods[t + 1],
                    estimate=D.pearson(cols[t], cols[t + 1]),
                    se=(1 - phi * phi) / math.sqrt(run.n), n=run.n) for t in range(run.T - 1)]

        def pooled(keep):
            x, y = [], []
            for t in range(run.T - 1):
                x += [run._latent[(k * run.T + t) * run.N + j] for k in keep]
                y += [run._latent[(k * run.T + t + 1) * run.N + j] for k in keep]
            return D.pearson(x, y)
        row = dict(driver_id=d, phi=phi, per_transition=per,
                   realised_lag1=pooled(range(run.n)), pooled_se=None, pooled_groups=None)
        g = JACKKNIFE_GROUPS
        if run.n >= 2 * g:
            ests = [pooled([k for k in range(run.n) if k % g != i]) for i in range(g)]
            mean = sum(ests) / g
            row.update(pooled_se=math.sqrt((g - 1) / g * sum((e - mean) ** 2 for e in ests)),
                       pooled_groups=g,
                       pooled_se_method=f'delete-one-group jackknife over {g} groups of whole '
                                        'paths (pairs within a path are dependent; paths are '
                                        'independent)')
        else:
            row['pooled_se_method'] = (f'not computed: fewer than {2 * g} paths for the '
                                       'path-group jackknife')
        out.append(row)
    return out


def persistence_diagnostics(run):
    """Adverse persistence of bear breaches: P(breach at t+1 | breach at t) against the
    unconditional frequency, and the distribution of the longest run of consecutive breaches.
    Pooled over transitions within paths (dependent), so no standard error is attached. Drivers
    whose direction is analyst-defined, or with a deterministic period or a missing bear value,
    are reported as not applicable."""
    out = []
    for d in run.drivers:
        side = adverse_side(d)
        cells = [run.cells[(d, p)] for p in run.periods]
        row = dict(driver_id=d, conditional=None, conditional_n=None, unconditional=None,
                   longest_run_distribution=None)
        if run.T < 2:
            out.append(dict(row, status='not applicable: a single period'))
            continue
        if side is None:
            out.append(dict(row, status='not assessed: adverse direction defined by the analyst'))
            continue
        bad = [c['period_index'] for c in cells if c['deterministic'] or
               c['values']['bear'] is None]
        if bad:
            out.append(dict(row, status=f'not applicable: deterministic period or no bear value '
                                        f'in period(s) {bad}'))
            continue
        hits = [[_hit(run.value(k, d, c['period_index']), c['values']['bear'], side)
                 for c in cells] for k in range(run.n)]
        both = sum(1 for h in hits for t in range(run.T - 1) if h[t] and h[t + 1])
        first = sum(1 for h in hits for t in range(run.T - 1) if h[t])
        uncond = sum(1 for h in hits for t in range(1, run.T) if h[t]) / (run.n * (run.T - 1))
        longest = {}
        for h in hits:
            best = cur = 0
            for x in h:
                cur = cur + 1 if x else 0
                best = max(best, cur)
            longest[best] = longest.get(best, 0) + 1
        out.append(dict(row, status='ok (pooled over transitions within paths; no standard '
                                    'error)', conditional=both / first if first else None,
                        conditional_n=first, unconditional=uncond,
                        longest_run_distribution=dict(sorted(longest.items()))))
    return out


def percentile_trajectories(run, probs=(0.1, 0.5, 0.9)):
    out = []
    for d in run.drivers + run.fixed_drivers:
        for p in run.periods:
            cell = run.cells[(d, p)]
            if d in run.fixed_drivers:
                emp = {u: cell['dist'].base for u in probs}
            else:
                xs = sorted(run.column('values', d, p))
                emp = {u: D.empirical_quantile(xs, u) for u in probs}
            out.append(dict(driver_id=d, period_index=p, **{f'P{round(u * 100)}': v for u, v in
                                                            emp.items()},
                            bear=cell['values']['bear'], base=cell['values']['base'],
                            bull=cell['values']['bull'], deterministic=cell['deterministic']))
    return out


def path_table(run, path):
    if not 0 <= path < run.n:
        raise AascError(f'path must be in [0, {run.n - 1}]')
    rows = []
    for d in run.drivers + run.fixed_drivers:
        for t, p in enumerate(run.periods):
            fixed = d in run.fixed_drivers
            cell = run.cells[(d, p)]
            rows.append(dict(driver_id=d, period_index=p,
                             latent=None if fixed else run.latent[run.idx(path, t,
                                                                          run.drivers.index(d))],
                             value=run.value(path, d, p), **dict(cell['values']),
                             fixed=fixed, deterministic_period=cell['deterministic']))
    return rows


# ---- joint events -------------------------------------------------------------------------
EVENT_KINDS = ('all', 'any', 'at_least', 'consecutive')


def event_problems(event, run_or_spec):
    """Structural problems of an event; with a run, also every scenario threshold must resolve
    to an actual forecast value (a base-only or incomplete forecast has no bear / bull value)."""
    run = run_or_spec if isinstance(run_or_spec, JointRun) else None
    spec = run.spec if run else run_or_spec
    out = []
    if not isinstance(event, dict) or event.get('kind') not in EVENT_KINDS:
        return [f'event kind must be one of {list(EVENT_KINDS)}']
    conds = event.get('conditions') or []
    if not conds:
        out.append('an event needs at least one condition')
    known = spec['drivers'] + spec['fixed_drivers']
    for c in conds:
        if not isinstance(c, dict):
            out.append('each condition must be an object')
            continue
        if c.get('driver_id') not in known:
            out.append(f'condition driver {c.get("driver_id")!r} is not in the specification')
        if c.get('period_index') not in spec['periods']:
            out.append(f'condition period {c.get("period_index")!r} is not in the specification')
        if c.get('side') not in ('below', 'above'):
            out.append('side must be "below" (X <= x, inclusive) or "above" (X > x, strict)')
        th = c.get('threshold')
        if isinstance(th, dict):
            if set(th) != {'scenario'} or th.get('scenario') not in SCENARIOS:
                out.append('a scenario threshold must name bear, base or bull')
            elif run and c.get('driver_id') in known and c.get('period_index') in spec['periods']:
                if run.cells[(c['driver_id'], c['period_index'])]['values'][th['scenario']] \
                        is None:
                    out.append(f'{c["driver_id"]}, period {c["period_index"]}: the '
                               f'{th["scenario"]} value is missing (base-only or incomplete '
                               'forecast); use a numeric threshold')
        elif isinstance(th, bool) or not isinstance(th, (int, float)) or not math.isfinite(th):
            out.append(f'threshold must be a finite number or a scenario reference: {th!r}')
    if len({(c.get('driver_id'), c.get('period_index')) for c in conds
            if isinstance(c, dict)}) != len(conds):
        out.append('each driver-period may appear once per event')
    k = event.get('k')
    if event.get('kind') in ('at_least', 'consecutive'):
        if not _is_int(k) or not 1 <= k <= len(conds):
            out.append(f'k must be a whole number in [1, {len(conds)}]')
    if event.get('kind') == 'consecutive' and not out:
        if len({c['driver_id'] for c in conds}) != 1:
            out.append('a consecutive-period event concerns one driver')
        ps = [c['period_index'] for c in conds]
        if ps != sorted(ps) or any(b - a != 1 for a, b in zip(ps, ps[1:])):
            out.append('a consecutive-period event lists consecutive periods in order')
    return out


def _resolve(cell, threshold):
    return cell['values'][threshold['scenario']] if isinstance(threshold, dict) else \
        float(threshold)


def describe_condition(c, x):
    d = c['driver_id']
    rel = '<=' if c['side'] == 'below' else '>'
    adv = adverse_side(d)
    direction = ('adverse direction' if adv == c['side'] else 'favourable direction') if adv \
        else 'direction defined by the analyst'
    ref = f' ({c["threshold"]["scenario"]} value)' if isinstance(c['threshold'], dict) else ''
    return f'{d} period {c["period_index"]}: X {rel} {x:g}{ref} [{direction}]'


def resolved_conditions(run, event):
    """The event as numerical inequalities for THIS run: (driver, period, side, threshold)."""
    return [(c['driver_id'], c['period_index'], c['side'],
             _resolve(run.cells[(c['driver_id'], c['period_index'])], c['threshold']))
            for c in event['conditions']]


def evaluate_event(run, event):
    """Simulated frequency with binomial standard error and Wilson 95% interval; references:
    exact independence (product of approved marginal tail probabilities) and, for two
    conditions on continuous marginals, the QUALIFIED Gaussian-copula bivariate value under the
    run's own matrix and persistence (reported only when its numerical checks pass)."""
    probs = event_problems(event, run)
    if probs:
        raise AascError(probs)
    conds = event['conditions']
    res = [(c, run.cells[(c['driver_id'], c['period_index'])]) for c in conds]
    xs = [_resolve(cell, c['threshold']) for c, cell in res]
    hits_per_path = [[_hit(run.value(k, c['driver_id'], c['period_index']), x, c['side'])
                      for (c, _), x in zip(res, xs)] for k in range(run.n)]
    kind, kk = event['kind'], event.get('k')

    def occurs(h):
        if kind == 'all':
            return all(h)
        if kind == 'any':
            return any(h)
        if kind == 'at_least':
            return sum(h) >= kk
        run_ = best = 0
        for x in h:
            run_ = run_ + 1 if x else 0
            best = max(best, run_)
        return best >= kk
    flags = [occurs(h) for h in hits_per_path]
    out = dict(name=event.get('name', ''), kind=kind, k=kk,
               inequalities=[describe_condition(c, x) for (c, _), x in zip(res, xs)],
               resolved=resolved_conditions(run, event), convention=M.CONVENTION,
               **D.proportion(sum(flags), run.n), flags=flags)
    marg = [_tail(cell['dist'], x, c['side']) for (c, cell), x in zip(res, xs)]
    out['marginal_probabilities'] = marg
    eq = []
    for (c, cell), x in zip(res, xs):
        if cell['deterministic'] and cell['dist'].base == x:
            text = describe_condition(c, x)
            eq.append(('holds by EQUALITY only, not strict deterioration: ' + text)
                      if c['side'] == 'below' else
                      ('value equals the threshold: equality does not satisfy the strict '
                       '"above" condition: ' + text))
    if eq:
        out['deterministic_equality'] = eq
    if kind == 'all':
        out['independence_reference'] = math.prod(marg)
    elif kind == 'any':
        out['independence_reference'] = 1.0 - math.prod(1.0 - m for m in marg)
    if kind == 'all' and len(res) == 2 and not any(cell['deterministic'] for _, cell in res):
        (c1, l1), (c2, l2) = res
        i1, i2 = run.drivers.index(c1['driver_id']), run.drivers.index(c2['driver_id'])
        rho = D.latent_correlation(run.spec['matrix'], run.spec['persistence']['phi'], i1,
                                   run.periods.index(c1['period_index']), i2,
                                   run.periods.index(c2['period_index']))
        h1 = D.latent_threshold(l1['dist'], xs[0], c1['side'])
        h2 = D.latent_threshold(l2['dist'], xs[1], c2['side'])
        s1 = 1 if c1['side'] == 'below' else -1
        s2 = 1 if c2['side'] == 'below' else -1
        a, b = s1 * h1, s2 * h2
        out['copula_reference_latent_correlation'] = rho
        if math.isfinite(a) and math.isfinite(b):
            ref = D.bivariate_reference(a, b, s1 * s2 * rho)
            out['copula_reference'] = ref['value'] if ref['status'] == 'ok' else None
            out['copula_reference_status'] = ref['status'] if ref['status'] == 'ok' else \
                'unavailable: ' + ref['reason']
        else:
            out['copula_reference'] = None
            out['copula_reference_status'] = 'unavailable: a threshold beyond the support'
    return out


def preset_events(run):
    """Default events that are VALID for this run, or unavailable with the reason
    (AASC-III-R04): only drivers with a defined adverse direction, stochastic periods and present
    bear values are used; consecutive-period presets need at least two periods."""
    def usable(d, p):
        c = run.cells[(d, p)]
        return adverse_side(d) is not None and not c['deterministic'] and \
            c['values']['bear'] is not None

    def cond(d, p):
        return dict(driver_id=d, period_index=p, side=adverse_side(d),
                    threshold=dict(scenario='bear'))
    out = []
    p0 = run.periods[0]
    two = [d for d in run.drivers if usable(d, p0)][:2]
    out.append(dict(key='two_bear', label='Two drivers beyond their bear values (adverse side) '
                                          'in the first period',
                    event=dict(name='two drivers beyond bear, first period', kind='all',
                               conditions=[cond(d, p0) for d in two]) if len(two) == 2 else None,
                    unavailable=None if len(two) == 2 else
                    'needs two drivers with a defined adverse direction, stochastic in the first '
                    'period, with bear values'))
    any_d = next((d for d in run.drivers if any(usable(d, p) for p in run.periods)), None)
    out.append(dict(key='any_year', label='Any period: a driver beyond its bear value (adverse '
                                          'side)',
                    event=dict(name=f'{any_d} beyond bear in any period', kind='any',
                               conditions=[cond(any_d, p) for p in run.periods
                                           if usable(any_d, p)]) if any_d else None,
                    unavailable=None if any_d else
                    'no driver with a defined adverse direction and a stochastic period with a '
                    'bear value'))
    if run.T < 2:
        out.append(dict(key='consecutive', label='A driver beyond its bear value in 2+ '
                                                 'consecutive periods', event=None,
                        unavailable='needs at least two periods (a single period is selected)'))
    else:
        cd = next((d for d in run.drivers if all(usable(d, p) for p in run.periods)), None)
        out.append(dict(key='consecutive', label='A driver beyond its bear value in 2+ '
                                                 'consecutive periods',
                        event=dict(name=f'{cd} beyond bear in 2+ consecutive periods',
                                   kind='consecutive', k=2,
                                   conditions=[cond(cd, p) for p in run.periods]) if cd else None,
                        unavailable=None if cd else
                        'needs a driver with a defined adverse direction, stochastic with a bear '
                        'value in every period'))
    return out


def _pairing(r0, r, row0, row):
    """Why two runs are NOT a matched, common-random-number comparison of the same event (empty
    when they are). Matched means: same seed, path count and generator version; the same ordered
    drivers, fixed drivers and periods; identical marginal identities; and identical resolved
    thresholds. Only the dependence specification may differ."""
    a, b = r0.record, r.record
    why = []
    if a['driver_order'] != b['driver_order'] or a['fixed_drivers'] != b['fixed_drivers']:
        why.append('driver order or fixed drivers differ')
    if a['periods'] != b['periods']:
        why.append('periods differ')
    if a['seed'] != b['seed'] or a['n_paths'] != b['n_paths'] or \
            a['rng_implementation'] != b['rng_implementation']:
        why.append('seed, path count or generator version differ (no common random numbers)')
    if a['marginal_calibrations'] != b['marginal_calibrations']:
        why.append('marginal calibration identities differ (different forecast assumptions)')
    if row0['resolved'] != row['resolved']:
        why.append('resolved event thresholds differ (not the same event)')
    return why


def compare_event(runs, event):
    """The same event under several runs (a list of runs, or a dict label -> run). Rows are
    keyed by run identifier. A paired common-random-number difference is reported ONLY for runs
    matched with the first one (see _pairing); otherwise the row says why and claims neither
    pairing nor comparability of the event (AASC-III-R05). Common random numbers do NOT make the
    transformed paths identical when the dependence specifications differ."""
    items = list(runs.items()) if isinstance(runs, dict) else \
        [(f'{r.record["kind"]} {r.record["run_id"][:8]}', r) for r in runs]
    rows = []
    for lab, r in items:
        row = evaluate_event(r, event)
        row.update(label=lab, run_id=r.record['run_id'], run_kind=r.record['kind'])
        rows.append(row)
    base, r0 = rows[0], items[0][1]
    base.update(paired_with_first=None, matched_event=True, pairing_reason='reference run')
    for row, (_, r) in zip(rows[1:], items[1:]):
        why = _pairing(r0, r, base, row)
        row['matched_event'] = base['resolved'] == row['resolved']
        row['paired_with_first'] = not why
        row['pairing_reason'] = '; '.join(why) if why else \
            'matched: same seed, paths, generator, layout, marginal identities and thresholds'
        if not why:
            b = sum(1 for x, y in zip(base['flags'], row['flags']) if x and not y)
            c = sum(1 for x, y in zip(base['flags'], row['flags']) if y and not x)
            n = r.n
            row['difference_vs_first'] = (c - b) / n
            row['paired_se'] = math.sqrt(max(0.0, (b + c) - (c - b) ** 2 / n)) / n
            row['discordant_paths'] = b + c
    for row in rows:
        row.pop('flags', None)
    return rows
