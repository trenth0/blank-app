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
from credit_engine.covenants.monitor import monitor_path
from credit_engine.timing.batch import BatchError
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.identity import canonical, fingerprint, load
from credit_engine.timing.outcomes import evaluate_dated_outcome, validate_recovery_settings
from credit_engine.timing.risk import DatedOutcomeSet

MONITOR_VERSION = 'V07-OBS-CORE-1'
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
                     outcomes=dict(test_failure=dict(cls='UNKNOWN', censored=None,
                                                     reason=path_status),
                                   contractual_eod=dict(cls='UNKNOWN', censored=None,
                                                        reason=path_status)))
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


def observe_result(result, outcome, contract, time_grid, package, path_id, inputs=None):
    """Covenant records of one completed path. `result` is None for a refused path (the
    records are then UNKNOWN). Returns (measurement set or None, CovenantRecord)."""
    _check_package(package, contract)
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


def replay(measurement_document, package, outcome, inputs=None, expected=None):
    """Replay covenant monitoring over a stored measurement set (no engine run). With the
    same inputs the record equals the in-engine record exactly. `expected` must give the
    independently known `result` and `path_id` (a self-consistent set of another path is
    refused)."""
    if not expected or not {'result', 'path_id'} <= set(expected):
        raise CovenantIntegrityError('replay needs independently expected result and path_id')
    try:
        ms = MeasurementSet.from_document(measurement_document, expected)
    except MeasurementIntegrityError as e:
        raise CovenantIntegrityError(f'stored measurements rejected: {e}') from e
    if ms.binding['contract'] != package.contract_fingerprint:
        raise CovenantIntegrityError('stored measurements belong to another contract')
    return _record(package, ms, outcome, inputs)


def verify_observation(record, *, result, outcome, contract, time_grid, package, path_id,
                       inputs=None):
    """Strongest check: re-derive measurements and covenant records from the verified
    engine result and the independently supplied contract, grid, package, path id and
    inputs, and require the stored record to be identical. Nothing self-reported by the
    record is trusted."""
    outcome.verify()
    if result is not None and dict(outcome.binding).get('dated_result') != result.fingerprint:
        raise CovenantIntegrityError('outcome and result are not bound to each other')
    _, fresh = observe_result(result, outcome, contract, time_grid, package, path_id, inputs)
    record.verify()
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
        _, rec = observe_result(r, o, w['contract'], w['batch'].grid, w['package'],
                                w['batch'].path_ids[i], w['inputs'])
        out.append((o, f.fingerprint, rec.to_document()))
    return out


def _chunks(n, workers):
    size = -(-n // workers)
    return [(a, min(a + size, n)) for a in range(0, n, size)]


def observe_contract(contract, batch, recovery_settings, package, inputs=None, workers=1,
                     label=None, tax_settings=None, market=None):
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
                     package=package, inputs=inputs)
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
    outcomes, records = [], []
    for i, (o, fp, doc) in enumerate(rows):
        o.verify()
        batch._register_feed_fp(i, fp)
        ob = dict(o.binding)
        records.append(CovenantRecord.from_document(doc, expected=dict(
            outcome=o.fingerprint, path_id=batch.path_ids[i], package=package.fingerprint,
            contract=contract.fingerprint, feed=fp, time_grid=batch.grid.fingerprint,
            result=ob.get('dated_result'), inputs=_inputs_fp(inputs), path_set=_path_set(ob),
            mode=MODE, monitor=MONITOR_VERSION)))
        outcomes.append(o)
    runtime = dict(workers=workers, seconds=time.perf_counter() - t0)
    os_ = DatedOutcomeSet(outcomes, contract, batch.grid, batch.path_ids,
                          deterministic_sample=batch.deterministic_sample, seed=batch.seed,
                          label=label, runtime=runtime, batch=batch)
    return os_, tuple(records)


__all__ = ['CovenantIntegrityError', 'CovenantRecord', 'MODE', 'MONITOR_VERSION', 'SCOPE_LABEL',
           'observe_contract', 'observe_path', 'observe_result', 'replay', 'verify_observation']
