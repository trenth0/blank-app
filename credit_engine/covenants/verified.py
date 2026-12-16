"""CV7/CV8 trust boundary: verified covenant observations.

Reports, comparisons and attributions accept only a `VerifiedCovenantObservations` object.
It can be created in exactly three ways (spec §3.1; CORE-R01 trust boundary):

  * `observe_verified`: fresh derivation from verified dated-engine results;
  * `reverify`: every stored record re-derived from the engine with `verify_observation`;
  * `from_trusted_manifest`: stored records and measurement sets accepted only against a
    manifest the caller obtained from an independently verified observation process (e.g.
    `manifest()` of a verified object kept separately). A digest computed from the same
    untrusted documents is not a manifest.

A self-consistent fingerprint is never treated as proof of authenticity. Construction also
reconciles the complete record population with the verified financial outcome set: missing,
duplicate, reordered or substituted records are refused; the measurement population (length,
schema, content digests, bindings to the verified outcomes) is validated; records of financially
refused paths are always independently reconstructed; records restored from a manifest are
re-derived from the (trusted) measurement sets when those are supplied.

Alternative-package observations (comparison and attribution coalitions) come only from
`derived_observations(base, package)`, which itself generates every record - refused paths
included - from the base's verified measurement sets, outcomes and bound inputs. There is no
function that accepts caller-supplied records as trusted. The object keeps private immutable
copies of its inputs and bindings (reads return fresh copies), so later caller-side mutation
cannot change the meaning of a verified object. No claim is made against arbitrary Python
runtime code execution (a caller who bypasses this module's API can bypass any Python
immutability). Synthetic data only."""
import threading

from credit_engine.covenants.measurement import (LEGACY_SCHEMAS, SCHEMA as MEASUREMENT_SCHEMA,
                                                 MeasurementIntegrityError, MeasurementSet)
from credit_engine.covenants.observe import (MODE, MONITOR_VERSION, CovenantIntegrityError,
                                             CovenantRecord, _inputs_fp, _path_set, _record,
                                             observe_contract, verify_observation)
from credit_engine.timing.identity import canonical, fingerprint, load
from credit_engine.timing.outcomes import evaluate_dated_outcome

_TOKEN = object()
_LOCK = threading.Lock()


class VerifiedCovenantObservations:
    """Immutable, verified covenant records (and optionally measurement sets) of every path
    of one verified dated outcome set, for one covenant package and input set."""

    def __init__(self, token, outcome_set, package, inputs, records, measurements, trust):
        if token is not _TOKEN:
            raise CovenantIntegrityError('verified observations are created only by '
                                         'observe_verified, reverify, from_trusted_manifest or '
                                         'derived_observations')
        outcome_set.verify()
        outs = outcome_set.outcomes
        if len(records) != len(outs):
            raise CovenantIntegrityError(f'{len(records)} covenant records for {len(outs)} '
                                         'financial paths (missing or extra records)')
        ids = [str(o.path_id) for o in outs]
        if len(set(ids)) != len(ids):
            raise CovenantIntegrityError('duplicate path ids in the outcome set')
        inputs_text = canonical(inputs or {})              # private immutable copy
        ifp = fingerprint(load(inputs_text))
        measurements = _check_measurements(outs, measurements)
        seen = set()
        for i, (o, r) in enumerate(zip(outs, records)):
            if not isinstance(r, CovenantRecord):
                raise CovenantIntegrityError(f'record {i} is not a covenant record')
            r.verify()
            b = r.binding
            ob = dict(o.binding)
            expected = dict(outcome=o.fingerprint, path_id=ids[i], package=package.fingerprint,
                            contract=package.contract_fingerprint, inputs=ifp,
                            feed=ob.get('feed'), time_grid=ob.get('time_grid'),
                            path_set=_path_set(ob), mode=MODE, monitor=MONITOR_VERSION)
            if ob.get('dated_result') is not None:
                expected['result'] = ob.get('dated_result')
            bad = [k for k, v in expected.items() if b.get(k) != v]
            if bad:
                raise CovenantIntegrityError(f'record {i} ({ids[i]}) is not bound to path {i} of '
                                             f'the verified outcome set: {bad}')
            if r.fingerprint in seen:
                raise CovenantIntegrityError('duplicate covenant record')
            seen.add(r.fingerprint)
            ms = None if measurements is None else measurements[i]
            if measurements is not None:
                if (ms is None) != (b.get('measurements') is None) or (
                        ms is not None and ms.fingerprint != b['measurements']):
                    raise CovenantIntegrityError(f'measurement set {i} is not the one record {i} '
                                                 'is bound to')
                if ms is not None:
                    r.verify(measurements=ms)
            # refused paths have no measurements: their records are always reconstructed
            # independently; records restored from a manifest are re-derived from the
            # measurement sets whenever those are present (never trusted on their own)
            if o.status == 'refused' or (trust == 'trusted_manifest' and ms is not None):
                fresh = _record(package, ms, o, load(inputs_text),
                                None if ms is not None else 'path refused by the dated engine',
                                path_id=ids[i])
                if fresh.fingerprint != r.fingerprint:
                    raise CovenantIntegrityError(f'record {i} ({ids[i]}) differs from its '
                                                 'independent re-derivation')
        if package.contract_fingerprint != dict(outs[0].binding).get('dated_contract'):
            raise CovenantIntegrityError('package and outcome set belong to different contracts')
        schemas = sorted({m.binding.get('schema') for m in (measurements or ()) if m is not None})
        if len(schemas) > 1:
            raise CovenantIntegrityError(f'measurement sets of mixed schemas {schemas}')
        binding = dict(
            outcome_set=outcome_set.fingerprint, contract=package.contract_fingerprint,
            path_set=_path_set(dict(outs[0].binding)), path_ids=fingerprint(ids),
            path_count=len(ids), time_grid=dict(outs[0].binding).get('time_grid'),
            package=package.fingerprint, package_schema=package.schema, inputs=ifp,
            conventions=fingerprint(_plain(package.conventions)),
            records=fingerprint([r.fingerprint for r in records]),
            measurement_schema=(schemas[0] if schemas else 'not_loaded' if measurements is None
                                else 'none (all paths financially refused)'),
            measurement_set=None if measurements is None else fingerprint(
                [None if m is None else m.fingerprint for m in measurements]),
            monitor=MONITOR_VERSION, mode=MODE)
        object.__setattr__(self, 'outcome_set', outcome_set)
        object.__setattr__(self, 'package', package)
        object.__setattr__(self, '_inputs_text', inputs_text)
        object.__setattr__(self, '_binding_text', canonical(binding))
        object.__setattr__(self, 'records', tuple(records))
        object.__setattr__(self, 'measurements', measurements)
        object.__setattr__(self, 'trust', trust)

    @property
    def inputs(self):
        """The bound notice inputs: a fresh copy on every read (the verified copy is private)."""
        return load(self._inputs_text)

    @property
    def binding(self):
        """The bound identities: a fresh copy on every read."""
        return load(self._binding_text)

    def manifest(self):
        """Identities to store separately (trusted) for a later `from_trusted_manifest`."""
        return dict(outcome_set=self.outcome_set.fingerprint, package=self.package.fingerprint,
                    inputs=self.binding['inputs'], monitor=MONITOR_VERSION,
                    records=[r.fingerprint for r in self.records],
                    measurements=None if self.measurements is None else
                    [None if m is None else m.fingerprint for m in self.measurements])

    def __setattr__(self, name, value):
        raise AttributeError('VerifiedCovenantObservations is immutable')


def _check_measurements(outs, measurements):
    """Population length, schema, content digests and bindings of the measurement sets."""
    if measurements is None:
        return None
    measurements = tuple(measurements)
    if len(measurements) != len(outs):
        raise CovenantIntegrityError(f'{len(measurements)} measurement sets for {len(outs)} '
                                     'financial paths (missing or extra measurements)')
    for i, (o, ms) in enumerate(zip(outs, measurements)):
        if o.status == 'refused':
            if ms is not None:
                raise CovenantIntegrityError(f'measurement set {i} supplied for a financially '
                                             'refused path')
            continue
        if not isinstance(ms, MeasurementSet):
            raise CovenantIntegrityError(f'measurement set {i} is missing for a path the engine '
                                         'did not refuse')
        ob = dict(o.binding)
        try:
            ms.verify(dict(result=ob.get('dated_result'), path_id=str(o.path_id),
                           feed=ob.get('feed'), time_grid=ob.get('time_grid'),
                           contract=ob.get('dated_contract')))
        except MeasurementIntegrityError as e:
            raise CovenantIntegrityError(f'measurement set {i}: {e}') from e
        if ms.binding.get('schema') not in (MEASUREMENT_SCHEMA,) + tuple(LEGACY_SCHEMAS):
            raise CovenantIntegrityError(f'measurement set {i}: unknown schema '
                                         f'{ms.binding.get("schema")!r}')
    return measurements


def _plain(x):
    if hasattr(x, 'items'):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    return x


def observe_verified(contract, batch, recovery_settings, package, inputs=None, workers=1,
                     keep_measurements=True):
    """Fresh, verified observations of every path (engine + monitor)."""
    out = observe_contract(contract, batch, recovery_settings, package, inputs, workers=workers,
                           return_measurements=keep_measurements)
    os_, recs = out[0], out[1]
    return VerifiedCovenantObservations(_TOKEN, os_, package, inputs, recs,
                                        out[2] if keep_measurements else None, 'derived')


def reverify(record_documents, outcome_set, contract, batch, recovery_settings, package,
             inputs=None):
    """Accept stored records only after re-deriving each one from the dated engine."""
    if len(record_documents) != len(outcome_set.outcomes):
        raise CovenantIntegrityError('record count differs from the outcome set')
    recs, mss = [], []
    for i, doc in enumerate(record_documents):
        rec = CovenantRecord.from_document(doc)
        f = batch.feed(i)
        o, r = evaluate_dated_outcome(contract, f, batch.grid, batch.tax_settings(),
                                      batch.market(), recovery_settings, keep_result=True)
        if o.fingerprint != outcome_set.outcomes[i].fingerprint:
            raise CovenantIntegrityError(f'path {i}: re-run outcome differs from the outcome set')
        verify_observation(rec, result=r, outcome=o, contract=contract, time_grid=batch.grid,
                           package=package, path_id=batch.path_ids[i], inputs=inputs)
        recs.append(rec)
        from credit_engine.covenants.measurement import derive_measurements
        mss.append(None if r is None else derive_measurements(r, contract, batch.grid,
                                                               batch.path_ids[i]))
    return VerifiedCovenantObservations(_TOKEN, outcome_set, package, inputs, recs, mss,
                                        'reverified')


def from_trusted_manifest(record_documents, outcome_set, package, inputs, manifest,
                          measurement_documents=None):
    """Accept stored records (and measurement sets) only if every fingerprint equals the
    caller's independently trusted manifest, in order, and the manifest is bound to the
    same outcome set, package, inputs and monitor."""
    want = dict(outcome_set=outcome_set.fingerprint, package=package.fingerprint,
                inputs=_inputs_fp(inputs), monitor=MONITOR_VERSION)
    bad = [k for k, v in want.items() if manifest.get(k) != v]
    if bad:
        raise CovenantIntegrityError(f'manifest bound to another {bad}')
    fps = manifest.get('records') or []
    if len(fps) != len(record_documents) or len(fps) != len(outcome_set.outcomes):
        raise CovenantIntegrityError('record count differs from the trusted manifest')
    recs = []
    for i, doc in enumerate(record_documents):
        rec = CovenantRecord.from_document(doc)
        if rec.fingerprint != fps[i]:
            raise CovenantIntegrityError(f'record {i} is not the trusted record (forged, stale or '
                                         'reordered)')
        recs.append(rec)
    mss = None
    if measurement_documents is not None:
        mfps = manifest.get('measurements')
        if mfps is None or len(mfps) != len(measurement_documents):
            raise CovenantIntegrityError('measurement sets are not covered by the manifest')
        mss = []
        for i, doc in enumerate(measurement_documents):
            if doc is None:
                mss.append(None)
                continue
            try:
                ms = MeasurementSet.from_document(doc)
            except MeasurementIntegrityError as e:
                raise CovenantIntegrityError(f'measurement set {i}: {e}') from e
            if ms.fingerprint != mfps[i]:
                raise CovenantIntegrityError(f'measurement set {i} is not the trusted one')
            mss.append(ms)
    return VerifiedCovenantObservations(_TOKEN, outcome_set, package, inputs, recs, mss,
                                        'trusted_manifest')


def derived_observations(base, package, inputs=None):
    """Observations of another package on the SAME verified measurement sets and outcome set
    (comparison, attribution coalitions and workspace covenant-only edits; no engine re-run).
    The notice inputs are the base's unless `inputs` is given (a package of its own); either
    way they are bound into every record and into the observation identity, so records of
    different notice inputs never compare as equal. Every record, including those of
    financially refused paths, is generated here from the base's trusted measurement sets and
    verified outcomes; nothing is accepted from the caller."""
    if not isinstance(base, VerifiedCovenantObservations) or base.measurements is None:
        raise CovenantIntegrityError('coalition evaluation needs verified observations with '
                                     'their measurement sets')
    if package.contract_fingerprint != base.package.contract_fingerprint:
        raise CovenantIntegrityError('package prepared for another contract')
    inputs = base.inputs if inputs is None else load(canonical(inputs))   # private copy
    recs = [_record(package, ms, o, inputs,
                    None if ms is not None else 'path refused by the dated engine',
                    path_id=str(o.path_id))
            for o, ms in zip(base.outcome_set.outcomes, base.measurements)]
    return VerifiedCovenantObservations(_TOKEN, base.outcome_set, package, inputs, recs,
                                        base.measurements, 'derived_from_verified_measurements')


__all__ = ['VerifiedCovenantObservations', 'derived_observations', 'from_trusted_manifest',
           'observe_verified', 'reverify']
