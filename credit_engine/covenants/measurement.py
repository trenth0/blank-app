"""CV1 - derived, immutable covenant measurement snapshots (`V07-MEASUREMENT-2`) and exact
measurement-date binding.

A measurement snapshot is derived read-only from a verified DatedResult: for every reporting
measurement date M of the engine it holds
  * the release rule of the engine snapshot of M (availability date = M + lag),
  * stock observations at the end of day M and at the end of day M - 1 (start-of-day basis):
    cash, total debt and per-facility principal, reconciled to the ledger row of that day,
  * the engine's TD36 trailing-12-month EBITDA of M (value or undefined with its reason),
  * flow sums over the half-open windows (M - n months, M] for n in 3, 6, 9, 12, per kind and
    facility, with a completeness flag (a window starting before closing is incomplete).
Only events dated on or before the stock date (or M for flows) are read. The legacy
`Snapshot`, the result and its fingerprint are untouched. Synthetic data only."""
import datetime as _dt
from types import MappingProxyType

from credit_engine.timing.calendar import add_months
from credit_engine.timing.identity import fingerprint, load, canonical

SCHEMA = 'V07-MEASUREMENT-3'
LEGACY_SCHEMAS = ('V07-MEASUREMENT-2',)        # readable; no revolver stocks
WINDOWS = (3, 6, 9, 12)
FLOW_KINDS = {                       # covenant item -> engine event kind
    'interest_paid': 'interest_paid', 'interest_due': 'interest_due',
    'commitment_fee_paid': 'commitment_fee_paid', 'commitment_fee_due': 'commitment_fee_due',
    'scheduled_principal_due': 'scheduled_principal_due',
    'scheduled_principal_paid': 'scheduled_principal_paid',
    'maturity_principal_due': 'maturity_due', 'maturity_principal_paid': 'maturity_principal_paid',
    'taxes_paid': 'tax_paid'}
PRINCIPAL_UP = ('funding', 'revolver_draw', 'replacement_funding', 'pik_capitalized')
PRINCIPAL_DOWN = ('scheduled_principal_paid', 'maturity_principal_paid', 'sweep_paid',
                  'revolver_repayment', 'maturity_refinanced')
TOTAL = '_total'
DAY = _dt.timedelta(days=1)


class MeasurementIntegrityError(ValueError):
    """Derived measurements do not reconcile or do not match their bound identities."""


def _iso(d):
    return d.isoformat() if d is not None else None


def _stock(result, facilities, closing, day):
    """Stock observation at the end of `day` (None + reason before closing)."""
    if day < closing:
        return dict(stock_source_date=_iso(day), defined=False, reason='before_closing')
    rows = [r for r in result.ledger if r['date'] <= day]
    if not rows:
        return dict(stock_source_date=_iso(day), defined=False, reason='no_ledger_state')
    row = rows[-1]
    principal = {f: 0.0 for f in facilities}
    for e in result.events:
        if e['date'] > day or e['facility'] not in principal or e['amount'] is None:
            continue
        if e['kind'] in PRINCIPAL_UP:
            principal[e['facility']] += e['amount']
        elif e['kind'] in PRINCIPAL_DOWN:
            principal[e['facility']] -= e['amount']
    total = sum(principal.values())
    if abs(total - row['debt']) > 1e-9 * max(1.0, abs(row['debt'])):
        raise MeasurementIntegrityError(
            f'principal reconstructed at {day} ({total!r}) does not reconcile to the ledger '
            f'({row["debt"]!r})')
    return dict(stock_source_date=_iso(day), defined=True, reason=None,
                cash=row['closing_cash'], debt_total=row['debt'],
                principal=dict(sorted(principal.items())))


def _flows(result, facilities, closing, m):
    out = {}
    for n in WINDOWS:
        start = add_months(m, -n, roll='eom')               # window (start, m]
        complete = start + DAY >= closing
        sums = {item: {f: 0.0 for f in facilities + (TOTAL,)} for item in FLOW_KINDS}
        if complete:
            for e in result.events:
                if not start < e['date'] <= m or e['amount'] is None:
                    continue
                for item, kind in FLOW_KINDS.items():
                    if e['kind'] == kind:
                        if e['facility'] in sums[item]:
                            sums[item][e['facility']] += e['amount']
                        sums[item][TOTAL] += e['amount']
        out[str(n)] = dict(window_start_exclusive=_iso(start), complete=complete,
                           reason=None if complete else 'window_starts_before_closing',
                           sums=sums if complete else None)
    return out


def _freeze(x):
    if isinstance(x, dict):
        return MappingProxyType({k: _freeze(v) for k, v in x.items()})
    if isinstance(x, (list, tuple)):
        return tuple(_freeze(v) for v in x)
    return x


def _thaw(x):
    if isinstance(x, (dict, MappingProxyType)):
        return {k: _thaw(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_thaw(v) for v in x]
    return x


class MeasurementSnapshot:
    """Immutable derived measurement of one contractual measurement date."""

    def __init__(self, content):
        object.__setattr__(self, '_content', canonical(content))
        object.__setattr__(self, 'content', _freeze(content))
        object.__setattr__(self, 'content_hash', fingerprint(content))
        object.__setattr__(self, 'measurement_date',
                           _dt.date.fromisoformat(content['measurement_date']))
        object.__setattr__(self, 'availability_date',
                           _dt.date.fromisoformat(content['availability_date']))

    def stock(self, basis):
        return self.content['stocks'][basis]

    def verify(self):
        if fingerprint(load(self._content)) != self.content_hash or \
                fingerprint(_thaw(self.content)) != self.content_hash:
            raise MeasurementIntegrityError('measurement snapshot does not match its hash')
        return self

    def __setattr__(self, name, value):
        raise AttributeError('MeasurementSnapshot is immutable')


class MeasurementSet:
    """All derived measurement snapshots of one dated result, bound to its identities."""

    def __init__(self, binding, snapshots):
        snaps = tuple(sorted(snapshots, key=lambda s: s.measurement_date))
        object.__setattr__(self, 'binding', MappingProxyType(dict(binding)))
        object.__setattr__(self, 'snapshots', snaps)
        object.__setattr__(self, 'fingerprint', self._digest())

    def _digest(self):
        return fingerprint(dict(schema=self.binding.get('schema', SCHEMA),
                                binding=dict(self.binding),
                                snapshots=[s.content_hash for s in self.snapshots]))

    def verify(self, expected=None):
        """Re-derive every hash; if `expected` identities are given (from independent
        sources: the contract, the feed, the grid, the result), they must match."""
        for s in self.snapshots:
            s.verify()
        if self._digest() != self.fingerprint:
            raise MeasurementIntegrityError('measurement set does not match its fingerprint')
        for k, v in (expected or {}).items():
            if self.binding.get(k) != v:
                raise MeasurementIntegrityError(f'measurement set bound to another {k}')
        return self

    def snapshot_for(self, measurement_date, as_of):
        """Exact accessor (CD5): the snapshot whose measurement date is exactly
        `measurement_date` and which is released on or before `as_of`. Returns
        (snapshot, None) or (None, reason); never another measurement date."""
        for s in self.snapshots:
            if s.measurement_date == measurement_date:
                if s.availability_date <= as_of:
                    return s, None
                return None, 'not_released'
        return None, 'missing_snapshot'

    def to_document(self):
        return dict(schema=self.binding.get('schema', SCHEMA), binding=dict(self.binding),
                    snapshots=[load(s._content) for s in self.snapshots],
                    fingerprint=self.fingerprint)

    @classmethod
    def from_document(cls, doc, expected=None):
        if doc.get('schema') not in (SCHEMA,) + LEGACY_SCHEMAS:
            raise MeasurementIntegrityError('unknown measurement schema')
        if (doc.get('binding') or {}).get('schema') != doc.get('schema'):
            raise MeasurementIntegrityError('measurement document schema label differs from its '
                                            'bound schema (legacy documents are never relabelled)')
        ms = cls(doc['binding'], [MeasurementSnapshot(c) for c in doc['snapshots']])
        if ms.fingerprint != doc.get('fingerprint'):
            raise MeasurementIntegrityError('stored measurement set does not match its '
                                            'fingerprint')
        return ms.verify(expected)

    def __setattr__(self, name, value):
        raise AttributeError('MeasurementSet is immutable')


UP = ('funding', 'revolver_draw', 'replacement_funding', 'pik_capitalized')


class _Revolvers:
    """CV5/N1: effective-dated revolver commitment histories (CD24, CD25), reconstructed from
    verified contract terms, financing events and the verified closing state; every
    principal-increasing event is validated against the commitment in force at that point
    of the event sequence. The dated engine executes no F2 limit, so the effective limit is
    the commitment of an open facility and 0 otherwise."""

    def __init__(self, result, contract):
        base = {f.id: f for f in contract.structure().facilities if f.type == 'revolver'}
        self.info = {}
        for fid, f in base.items():
            sch = contract.schedules[fid]
            self.info[fid] = dict(funding=sch.funding, maturity=sch.maturity,
                                  commitment=float(f.commitment), replaces=None,
                                  reconstruction='verified', reason=None)
        for e in result.events:
            if e['kind'] == 'replacement_funding' and e.get('replaces') in self.info:
                fin = (result.closing_state or {}).get('facilities', {}).get(e['facility'])
                ok = fin is not None and not fin['closed']
                self.info[e['facility']] = dict(
                    funding=e['date'], maturity=e.get('maturity'), replaces=e['replaces'],
                    commitment=float(fin['commitment']) if ok else None,
                    reconstruction='verified' if ok else 'unsupported',
                    reason=None if ok else 'replacement revolver closed within the horizon: its '
                                           'commitment is not recorded and is not inferred')
        self.closed = {}
        self.principal_changes = {k: [] for k in self.info}
        running = {k: 0.0 for k in self.info}
        for e in result.events:
            k = e['facility']
            if k not in self.info or e['amount'] is None:
                continue
            if e['kind'] == 'facility_closed':
                self.closed.setdefault(k, e['date'])
                continue
            if e['kind'] in UP:
                running[k] += e['amount']
            elif e['kind'] in PRINCIPAL_DOWN:
                running[k] -= e['amount']
            else:
                continue
            self.principal_changes[k].append(e['date'])
            c = self.info[k]['commitment']
            if e['kind'] in UP and c is not None:
                limit = 0.0 if k in self.closed else c
                if running[k] > limit + 1e-9 * max(1.0, limit):
                    raise MeasurementIntegrityError(
                        f'{k}: principal {running[k]!r} after {e["kind"]} on {e["date"]} exceeds '
                        f'the commitment in force ({limit!r})')

    def stock(self, day, principal):
        out = {}
        for k, i in sorted(self.info.items()):
            drawn = principal.get(k, 0.0)
            closed_on = self.closed.get(k)
            rec = dict(funding_date=_iso(i['funding']), maturity=_iso(i['maturity']),
                       replaces=i['replaces'], closed_on=_iso(closed_on), drawn=drawn,
                       reconstruction=i['reconstruction'], reason=i['reason'],
                       last_principal_change=_iso(max((x for x in self.principal_changes[k]
                                                       if x <= day), default=None)))
            if day < i['funding']:
                rec.update(status='not_funded', commitment=0.0, effective_limit=0.0,
                           eligible_available=0.0, last_commitment_change=None)
            elif closed_on is not None and closed_on <= day:
                rec.update(status='closed', commitment=0.0, effective_limit=0.0,
                           eligible_available=0.0, last_commitment_change=_iso(closed_on))
            elif i['maturity'] is not None and day >= i['maturity']:
                rec.update(status='matured_open', commitment=None, effective_limit=None,
                           eligible_available=None, reconstruction='inconsistent',
                           reason='on or after maturity without a recorded closure',
                           last_commitment_change=None)
            elif i['commitment'] is None:
                rec.update(status='open', commitment=None, effective_limit=None,
                           eligible_available=None, last_commitment_change=_iso(i['funding']))
            else:
                c = i['commitment']
                rec.update(status='open', commitment=c, effective_limit=c,
                           eligible_available=max(0.0, c - drawn),
                           last_commitment_change=_iso(i['funding']))
            out[k] = rec
        return out


def derive_measurements(result, contract, time_grid, path_id):
    """Derive the measurement set of a verified DatedResult of `contract` on `time_grid`."""
    result.verify()
    if result.basis['contract'] != contract.fingerprint:
        raise MeasurementIntegrityError('the result belongs to another contract')
    if result.basis['time_grid'] != time_grid.fingerprint:
        raise MeasurementIntegrityError('the result belongs to another time grid')
    closing = time_grid.closing
    facilities = tuple(sorted({f.id for f in contract.structure().facilities}
                              | {e['facility'] for e in result.events if e['facility']}))
    snaps = []
    rev = _Revolvers(result, contract)
    for s in result.snapshots:
        m = s.measurement_date
        stocks = dict(end_of_day=_stock(result, facilities, closing, m),
                      start_of_day=_stock(result, facilities, closing, m - DAY))
        for basis, day in (('end_of_day', m), ('start_of_day', m - DAY)):
            st = stocks[basis]
            st['revolvers'] = rev.stock(day, st['principal']) if st['defined'] else None
        snaps.append(MeasurementSnapshot(dict(
            schema=SCHEMA, measurement_date=_iso(m), availability_date=_iso(s.availability_date),
            lag_days=(s.availability_date - m).days,
            engine_snapshot=dict(debt=s.debt, cash=s.cash),
            ebitda_ttm=dict(value=s.ltm_ebitda, reason=s.ltm_reason, source=s.ltm_source),
            stocks=stocks, flows=_flows(result, facilities, closing, m))))
        eod = snaps[-1].content['stocks']['end_of_day']
        if not eod['defined'] or abs(eod['debt_total'] - s.debt) > 1e-9 * max(1.0, abs(s.debt)) \
                or abs(eod['cash'] - s.cash) > 1e-9 * max(1.0, abs(s.cash)):
            raise MeasurementIntegrityError(f'end-of-day stocks of {m} do not reconcile to the '
                                            'engine snapshot')
    default = result.default['date'] if result.default else None
    lag = contract._timing_values['/reporting/lag_days']
    if any((x.availability_date - x.measurement_date).days != lag for x in result.snapshots):
        raise MeasurementIntegrityError('engine snapshots do not follow the contract lag')
    binding = dict(schema=SCHEMA, path_id=str(path_id), result=result.fingerprint, lag_days=lag,
                   contract=contract.fingerprint, feed=result.basis['feed'],
                   time_grid=time_grid.fingerprint, closing=_iso(closing),
                   horizon_end=_iso(time_grid.horizon_end), path_end=_iso(default),
                   status=result.status, facilities=list(facilities))
    return MeasurementSet(binding, snaps)


__all__ = ['MeasurementIntegrityError', 'MeasurementSet', 'MeasurementSnapshot', 'SCHEMA',
           'derive_measurements']
