"""CV4 - observational integration of covenant monitoring with the dated engine, covenant
integrity records, verification and replay.

Mode `observational` (scope label `covenants_observed_not_enforced`): the dated engine runs
exactly as without covenants; the monitor reads the completed, verified result through derived
measurement snapshots (sidecar) and writes covenant records only. Cash flows, balances,
payment and maturity defaults, EAD, LGD, expected loss and every legacy fingerprint are
untouched; existing scope disclosures are unchanged. A contractual event of default never
triggers acceleration or recovery. Synthetic data only."""
import multiprocessing as _mp
import threading
import time

from credit_engine.covenants.measurement import (MeasurementIntegrityError, MeasurementSet,
                                                 derive_measurements)
from credit_engine.covenants.monitor import _not_run, monitor_path
from credit_engine.timing.batch import BatchError
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.identity import canonical, fingerprint, load
from credit_engine.timing.outcomes import evaluate_dated_outcome, validate_recovery_settings
from credit_engine.timing.risk import DatedOutcomeSet

MONITOR_VERSION = 'V07-OBS-CORE-2'
LEGACY_MONITOR_VERSIONS = ('V07-OBS-CORE-1',)
MODE = 'observational'
SCOPE_LABEL = 'covenants_observed_not_enforced'


class CovenantIntegrityError(ValueError):
    """A covenant record does not match its content or its expected identities."""


class CovenantRecord:
    """Immutable, fingerprinted covenant records of one path, bound to the identities of the
    path, result, outcome, contract, feed, time grid, covenant package, notice inputs and
    measurement set. Stored as canonical JSON; reads return fresh copies."""

    def __init__(self, binding, covenants):
        body = dict(binding=binding, covenants=covenants)
        object.__setattr__(self, '_text', canonical(body))
        object.__setattr__(self, 'fingerprint', fingerprint(load(self._text)))

    @property
    def binding(self):
        return load(self._text)['binding']

    @property
    def covenants(self):
        return load(self._text)['covenants']

    def to_document(self):
        return dict(load(self._text), fingerprint=self.fingerprint)

    @classmethod
    def from_document(cls, doc, expected=None, measurements=None):
        rec = cls(doc['binding'], doc['covenants'])
        if rec.fingerprint != doc.get('fingerprint'):
            raise CovenantIntegrityError('stored covenant record does not match its fingerprint')
        return rec.verify(expected, measurements)

    def verify(self, expected=None, measurements=None):
        """Re-derive the fingerprint; compare the binding with identities supplied by the
        caller from independent sources; if a measurement set is given, it must be the bound
        one and contain every snapshot hash the determinations reference."""
        if fingerprint(load(self._text)) != self.fingerprint:
            raise CovenantIntegrityError('covenant record does not match its fingerprint')
        b = self.binding
        for k, v in (expected or {}).items():
            if b.get(k) != v:
                raise CovenantIntegrityError(f'covenant record bound to another {k}')
        if measurements is not None:
            measurements.verify()
            if measurements.fingerprint != b['measurements']:
                raise CovenantIntegrityError('covenant record bound to another measurement set')
            hashes = {s.content_hash for s in measurements.snapshots}
            for c in self.covenants:
                for t in c['tests']:
                    if t.get('snapshot_hash') and t['snapshot_hash'] not in hashes:
                        raise CovenantIntegrityError('a determination references a snapshot '
                                                     'outside its measurement set')
        return self

    def __setattr__(self, name, value):
        raise AttributeError('CovenantRecord is immutable')


def _inputs_fp(inputs):
    return fingerprint(inputs or {})


def _path_set(outcome_binding):
    ob = dict(outcome_binding)
    return dict(parent=ob.get('parent_path_set'), subannual=ob.get('subannual_path_set'))


def _record(package, ms, outcome, inputs, path_status=None, path_id=None):
    b = ms.binding if ms is not None else {}
    ob = dict(outcome.binding)
    binding = dict(monitor=MONITOR_VERSION, mode=MODE, scope_label=SCOPE_LABEL,
                   package=package.fingerprint, contract=package.contract_fingerprint,
                   inputs=_inputs_fp(inputs), outcome=outcome.fingerprint,
                   path_set=_path_set(ob), path_id=b.get('path_id', path_id),
                   result=b.get('result', ob.get('dated_result')), feed=ob.get('feed'),
                   time_grid=ob.get('time_grid'), reporting_lag_days=b.get('lag_days'),
                   measurements=ms.fingerprint if ms is not None else None)
    if ms is not None and (b['feed'] != ob.get('feed') or b['time_grid'] != ob.get('time_grid')
                           or ob.get('dated_result') not in (None, b['result'])):
        raise CovenantIntegrityError('measurements and outcome are bound to different '
                                     'results, feeds or time grids')
    if ms is None:
        covs = [dict(covenant_id=c['id'], metric=c['metric'], status='path_refused',
                     reason=path_status, basis=None, tests=[], episodes=[],
                     outcomes=_not_run(path_status, c))
                for c in package.covenants]
    else:
        covs = monitor_path(package, ms, inputs)
    return CovenantRecord(binding, _jsonable(covs))


def _jsonable(x):
    import datetime as _dt
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    if isinstance(x, _dt.date):
        return x.isoformat()
    if hasattr(x, 'items'):
        return {k: _jsonable(v) for k, v in x.items()}
    return x


def _check_package(package, contract):
    if package.contract_fingerprint != contract.fingerprint:
        raise IdentityMismatchError('covenant package prepared for another contract')


def _check_coherence(result, outcome, contract, time_grid, path_id):
    """The caller-supplied path id, contract and grid, and the result, must all be the
    identities the verified financial outcome is bound to (refused paths included)."""
    outcome.verify()
    ob = dict(outcome.binding)
    if str(path_id) != str(outcome.path_id) or str(path_id) != str(ob.get('path_id')):
        raise CovenantIntegrityError(f'path id {path_id!r} is not the path of the outcome '
                                     f'({outcome.path_id!r})')
    if ob.get('dated_contract') != contract.fingerprint:
        raise CovenantIntegrityError('the outcome belongs to another dated contract')
    if ob.get('time_grid') != time_grid.fingerprint:
        raise CovenantIntegrityError('the outcome belongs to another time grid')
    if result is None:
        if outcome.status != 'refused':
            raise CovenantIntegrityError('no dated result supplied for a path the engine did not '
                                         'refuse')
        return
    if outcome.status == 'refused':
        raise CovenantIntegrityError('a dated result was supplied for a refused path')
    result.verify()
    if ob.get('dated_result') != result.fingerprint:
        raise CovenantIntegrityError('the result is not the one the outcome is bound to')
    if result.basis['feed'] != ob.get('feed') or result.basis['contract'] != contract.fingerprint \
            or result.basis['time_grid'] != time_grid.fingerprint:
        raise CovenantIntegrityError('result, outcome, contract, feed and grid are not coherent')


def observe_result(result, outcome, contract, time_grid, package, path_id, inputs=None):
    """Covenant records of one completed path. `result` is None for a refused path (the
    records are then UNKNOWN). The path id, contract, grid and result must be the identities
    the verified outcome is bound to. Returns (measurement set or None, CovenantRecord)."""
    _check_package(package, contract)
    _check_coherence(result, outcome, contract, time_grid, path_id)
    if result is None:
        return None, _record(package, None, outcome, inputs, 'path refused by the dated engine',
                             path_id=str(path_id))
    ms = derive_measurements(result, contract, time_grid, path_id)
    return ms, _record(package, ms, outcome, inputs)


def observe_path(contract, feed, time_grid, tax_settings, market, recovery_settings, package,
                 path_id, inputs=None):
    """Run one path exactly as the plain engine does and add covenant records."""
    _check_package(package, contract)
    o, r = evaluate_dated_outcome(contract, feed, time_grid, tax_settings, market,
                                  recovery_settings, keep_result=True)
    ms, rec = observe_result(r, o, contract, time_grid, package, path_id, inputs)
    return dict(outcome=o, result=r, measurements=ms, covenants=rec)


def replay(measurement_document, package, outcome, inputs=None, *, trusted_measurements):
    """VERIFIED replay of covenant monitoring over a stored measurement set (no engine run).

    `trusted_measurements` is the measurement-set fingerprint obtained independently of the
    supplied document: from a verified derivation (`derive_measurements` / `observe_*`) or a
    trusted manifest. A document whose content differs in any way, even if it is internally
    self-consistent (rehashed), has a different fingerprint and is refused before any record
    is produced. The verified outcome fixes the expected path id, result, feed and grid. With
    the same inputs the record equals the in-engine record exactly. There is no unverified
    replay that returns a CovenantRecord."""
    if not isinstance(trusted_measurements, str) or len(trusted_measurements) != 64:
        raise CovenantIntegrityError('verified replay needs the trusted measurement-set '
                                     'fingerprint (from a verified derivation or manifest)')
    outcome.verify()
    ob = dict(outcome.binding)
    if outcome.status == 'refused':
        raise CovenantIntegrityError('a refused path has no measurements to replay')
    expected = dict(result=ob.get('dated_result'), path_id=str(outcome.path_id),
                    feed=ob.get('feed'), time_grid=ob.get('time_grid'),
                    contract=package.contract_fingerprint)
    try:
        ms = MeasurementSet.from_document(measurement_document, expected)
    except MeasurementIntegrityError as e:
        raise CovenantIntegrityError(f'stored measurements rejected: {e}') from e
    if ms.fingerprint != trusted_measurements:
        raise CovenantIntegrityError('stored measurements differ from the trusted measurement set')
    if ob.get('dated_contract') != package.contract_fingerprint:
        raise CovenantIntegrityError('the outcome belongs to another contract than the package')
    return _record(package, ms, outcome, inputs)


def verify_observation(record, *, result, outcome, contract, time_grid, package, path_id,
                       inputs=None):
    """Strongest check: re-derive measurements and covenant records from the verified
    engine result and the independently supplied contract, grid, package, path id and
    inputs, and require the stored record to be identical. Nothing self-reported by the
    record is trusted."""
    record.verify()
    if record.binding.get('monitor') != MONITOR_VERSION:
        raise CovenantIntegrityError(
            f'record produced by monitor {record.binding.get("monitor")!r}; stored records are '
            f'never reinterpreted: re-derive under {MONITOR_VERSION}')
    _, fresh = observe_result(result, outcome, contract, time_grid, package, path_id, inputs)
    if record.fingerprint != fresh.fingerprint:
        raise CovenantIntegrityError('covenant record differs from its independent re-derivation')
    return record


# ------------------------------------------------------------------ batch
_WORK = {}
_WORK_LOCK = threading.Lock()


def _run_chunk(bounds):
    w = _WORK
    out = []
    for i in range(*bounds):
        f = w['batch'].feed(i)
        o, r = evaluate_dated_outcome(w['contract'], f, w['batch'].grid, w['tax'], w['market'],
                                      w['rs'], keep_result=True)
        ms, rec = observe_result(r, o, w['contract'], w['batch'].grid, w['package'],
                                 w['batch'].path_ids[i], w['inputs'])
        out.append((o, f.fingerprint, rec.to_document(),
                    ms.to_document() if (w['keep'] and ms is not None) else None))
    return out


def _chunks(n, workers):
    size = -(-n // workers)
    return [(a, min(a + size, n)) for a in range(0, n, size)]


def observe_contract(contract, batch, recovery_settings, package, inputs=None, workers=1,
                     label=None, tax_settings=None, market=None, return_measurements=False):
    """(DatedOutcomeSet, tuple of CovenantRecord) of `contract` on every path of `batch`.
    The outcome set is identical to evaluate_contract's; records are in path order."""
    batch.verify()
    _check_package(package, contract)
    rs = validate_recovery_settings(recovery_settings)
    if contract.basis['time_grid'] != batch.grid.fingerprint:
        raise IdentityMismatchError('contract prepared for a different time grid')
    if type(workers) is not int or workers < 1:
        raise BatchError('workers must be a positive integer')
    tax = tax_settings if tax_settings is not None else batch.tax_settings()
    mkt = market if market is not None else batch.market()
    n = len(batch.parent.path_ids)
    t0 = time.perf_counter()
    with _WORK_LOCK:
        _WORK.update(contract=contract, batch=batch, tax=tax, market=mkt, rs=rs,
                     package=package, inputs=inputs, keep=return_measurements)
        try:
            if workers == 1 or n < 2:
                rows = _run_chunk((0, n))
            else:
                if 'fork' not in _mp.get_all_start_methods():
                    raise BatchError('parallel workers need the fork start method; use workers=1')
                if batch.cache_feeds:
                    for i in range(n):
                        batch.feed(i)
                with _mp.get_context('fork').Pool(workers) as pool:
                    parts = pool.map(_run_chunk, _chunks(n, workers))
                rows = [x for part in parts for x in part]
        finally:
            _WORK.clear()
    outcomes, records, measurements = [], [], []
    for i, (o, fp, doc, mdoc) in enumerate(rows):
        o.verify()
        batch._register_feed_fp(i, fp)
        ob = dict(o.binding)
        records.append(CovenantRecord.from_document(doc, expected=dict(
            outcome=o.fingerprint, path_id=batch.path_ids[i], package=package.fingerprint,
            contract=contract.fingerprint, feed=fp, time_grid=batch.grid.fingerprint,
            result=ob.get('dated_result'), inputs=_inputs_fp(inputs), path_set=_path_set(ob),
            mode=MODE, monitor=MONITOR_VERSION)))
        outcomes.append(o)
        if return_measurements:
            ms = None if mdoc is None else MeasurementSet.from_document(mdoc, dict(
                result=ob.get('dated_result'), path_id=str(batch.path_ids[i]), feed=fp,
                time_grid=batch.grid.fingerprint, contract=contract.fingerprint))
            if ms is not None and ms.fingerprint != records[-1].binding['measurements']:
                raise CovenantIntegrityError('worker measurements differ from the bound record')
            measurements.append(ms)
    runtime = dict(workers=workers, seconds=time.perf_counter() - t0)
    os_ = DatedOutcomeSet(outcomes, contract, batch.grid, batch.path_ids,
                          deterministic_sample=batch.deterministic_sample, seed=batch.seed,
                          label=label, runtime=runtime, batch=batch)
    if return_measurements:
        return os_, tuple(records), tuple(measurements)
    return os_, tuple(records)


__all__ = ['CovenantIntegrityError', 'CovenantRecord', 'MODE', 'MONITOR_VERSION', 'SCOPE_LABEL',
           'observe_contract', 'observe_path', 'observe_result', 'replay', 'verify_observation']
