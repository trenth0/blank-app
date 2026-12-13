"""A generated set of paths: immutable in memory, integrity-checked on disk.

On disk, one directory per path set (V041 format):

    paths.npz        NumPy compressed arrays, loaded with allow_pickle=False:
                     innovations, latent_shocks (paths x years x 3; factor order
                     revenue, ebitda_margin, reference_rate), revenue, revenue_growth,
                     ebitda_margin, ebitda, reference_rate (float64, paths x years),
                     margin_clipped, rate_clipped (int8: -1 low, 0, +1 high), path_ids
    metadata.json    canonical inputs (settings, anchors, anchor scenario definition,
                     company, horizon), seed, random stream, versions, fingerprints
    diagnostics.json optional descriptive diagnostics
    manifest.json    versioned manifest binding the input fingerprint, the
                     path-set fingerprint, array shapes/dtypes and SHA-256 hashes
                     of every other file (written last)

Loading fails closed, listing every problem, unless all checks pass:
manifest version and binding; file hashes; methodology/schema versions;
redundant metadata (path count, horizon, seed, factor order) consistent;
input fingerprint recomputed from the stored inputs; stored company and
scenario re-validated with the V0.3 rules and the settings with the V0.4
rules; anchors re-derived; array names, dtypes, shapes, finiteness and
bounds; path IDs; path-set fingerprint; and every stored array re-derived
from the stored innovations and inputs (relative tolerance 1e-12, which
allows last-bit differences in exp() across platforms).

Hashes detect accidental corruption and inconsistent combinations (e.g.
metadata from one simulation with arrays from another). They cannot detect a
deliberate rewrite of every file and hash.

Verification boundary (V041-R01): EVERY PathSet - generated, loaded or built
directly with the public constructor - is fully verified inside __init__
(the same checks as on load except file hashes). Construction fails on any
problem, so no unverified object can exist; evaluation additionally requires a
private verification token that only a successful __init__ sets (objects made
without __init__ are refused). Single-path evaluation does not re-hash arrays;
evaluate_paths() also re-verifies at batch start and end as defence in depth.

Immutability (V04-I02, V041-R02): metadata is a private canonical-JSON
snapshot (callers get copies). Arrays live on immutable bytes objects; the
internal ndarray headers are never handed out. `arrays` returns NEW ndarray
headers over the same immutable bytes on every access (their `.base` is the
bytes object), so a caller changing a returned array's shape or dtype, or
trying to make it writeable, cannot affect the path set. `path_ids` is a
read-only tuple and all public attributes are frozen after construction.
"""
import hashlib
import json
import platform
import sys
from pathlib import Path
from types import MappingProxyType

import numpy as np

from ..inputs import (CompanyStart, anchor_series, build_market, build_path_from_levels,
                      build_recovery)
from ..validation import AssumptionError, validate_company, validate_scenario
from .config import FACTORS, SCHEMA_VERSION, validate_config
from .generator import (ARRAY_NAMES, METHODOLOGY_VERSION, arrays_fingerprint, canonical_json,
                        path_id, paths_from_innovations, sha256)

MANIFEST_VERSION = 'V041-MANIFEST-1'
FLOAT_ARRAYS = ('innovations', 'latent_shocks', 'revenue', 'revenue_growth', 'ebitda_margin',
                'ebitda', 'reference_rate')
INT_ARRAYS = ('margin_clipped', 'rate_clipped')
RECOMPUTE_RTOL = 1e-12
SUPPORTED_FILES = ('metadata.json', 'paths.npz', 'diagnostics.json')


class PathSetError(ValueError):
    pass


class PathSetIntegrityError(PathSetError):
    """Saved or in-memory path set failed integrity checks. `.problems` lists them."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('path set failed integrity checks:\n  - ' + '\n  - '.join(self.problems))


def _file_sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


_VERIFIED = object()  # private token set only by a successful PathSet.__init__


class PathSet:
    def __init__(self, metadata, arrays, path_ids):
        try:
            self._metadata_json = canonical_json(metadata)   # deep, JSON-only snapshot
        except (TypeError, ValueError) as exc:
            raise PathSetIntegrityError([f'metadata is not valid canonical JSON: {exc}']) from None
        self._meta = json.loads(self._metadata_json)          # private; never handed out
        missing = [name for name in ARRAY_NAMES if name not in arrays]
        if missing:
            raise PathSetIntegrityError([f'missing array {name!r}' for name in missing])
        buffers = {}
        for name in ARRAY_NAMES:
            arr = np.ascontiguousarray(arrays[name])
            buffers[name] = (arr.tobytes(), arr.shape, arr.dtype)  # bytes: immutable
        self._buffers = MappingProxyType(buffers)
        self._arrays = MappingProxyType({name: np.ndarray(shape, dtype, buffer=raw)
                                         for name, (raw, shape, dtype) in buffers.items()})
        self._path_ids = tuple(str(x) for x in path_ids)
        problems = self._structure_problems()
        if problems:
            raise PathSetIntegrityError(problems)
        self._index = {pid: i for i, pid in enumerate(self.path_ids)}
        inputs = self._meta['inputs']
        self._years = inputs['forecast_years']
        self._company_inputs = inputs['company']
        self._scenario = inputs['anchor_scenario']['definition']
        self._company = CompanyStart(inputs['company']['opening_revenue'],
                                     inputs['company']['opening_cash'],
                                     inputs['company']['minimum_cash'])
        self._market = build_market(self._scenario)
        self._recovery = build_recovery(self._scenario)
        problems = self.integrity_problems()       # full verification (V041-R01)
        if problems:
            raise PathSetIntegrityError(problems)
        object.__setattr__(self, '_token', _VERIFIED)
        object.__setattr__(self, '_frozen', True)

    def __setattr__(self, name, value):
        if getattr(self, '_frozen', False):
            raise AttributeError(f'PathSet is immutable; cannot set {name!r}')
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        raise AttributeError(f'PathSet is immutable; cannot delete {name!r}')

    def __copy__(self):
        return self      # immutable: a copy is the same verified object

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        raise TypeError('PathSet cannot be pickled; use save() and load(), which verify integrity')

    @property
    def is_verified(self):
        return getattr(self, '_token', None) is _VERIFIED

    def require_verified(self):
        """Raise unless this object passed full verification in __init__."""
        if not self.is_verified:
            raise PathSetError('path set has not passed full integrity verification; '
                               'create it with generate(), load() or the PathSet constructor')

    # ---------------------------------------------------------- read access
    @property
    def metadata(self):
        """A fresh copy of the metadata; changing it cannot affect the path set."""
        return json.loads(self._metadata_json)

    @property
    def arrays(self):
        """Read-only mapping of NEW read-only array headers over the immutable
        bytes (fresh on every access; changing them cannot affect the path set)."""
        return MappingProxyType({name: np.ndarray(shape, dtype, buffer=raw)
                                 for name, (raw, shape, dtype) in self._buffers.items()})

    @property
    def path_ids(self):
        return self._path_ids

    @property
    def forecast_years(self):
        return self._years

    @property
    def company(self):
        return self._company

    @property
    def market(self):
        return self._market

    @property
    def recovery(self):
        return self._recovery

    def __len__(self):
        return len(self.path_ids)

    def index_of(self, path_id_):
        try:
            return self._index[path_id_]
        except KeyError:
            raise PathSetError(f'unknown path id {path_id_!r}') from None

    def operating_path(self, index):
        """V0.3 operating/market path (tuple of PathYear) for path `index`."""
        a = dict(forecast_years=self._years, company=self._company_inputs)
        return build_path_from_levels(a, self._scenario,
                                      [float(x) for x in self._arrays['revenue'][index]],
                                      [float(x) for x in self._arrays['ebitda_margin'][index]],
                                      [float(x) for x in self._arrays['reference_rate'][index]])

    # ---------------------------------------------------------- integrity
    def fingerprint(self):
        return arrays_fingerprint(self._arrays, self.path_ids)

    def _structure_problems(self):
        """Cheap checks: versions, redundant metadata, dtypes, shapes, IDs."""
        p, meta = [], self._meta
        for key in ('methodology_version', 'schema_version', 'path_count', 'forecast_years',
                    'seed', 'factor_order', 'inputs', 'input_fingerprint', 'path_set_fingerprint'):
            if key not in meta:
                p.append(f'metadata missing {key!r}')
        if p:
            return p
        if meta['methodology_version'] != METHODOLOGY_VERSION:
            p.append(f'unsupported methodology_version {meta["methodology_version"]!r} '
                     f'(expected {METHODOLOGY_VERSION!r})')
        if meta['schema_version'] != SCHEMA_VERSION:
            p.append(f'unsupported schema_version {meta["schema_version"]!r}')
        if meta['factor_order'] != list(FACTORS):
            p.append(f'factor_order must be {list(FACTORS)}')
        inputs = meta['inputs']
        for key in ('methodology_version', 'settings', 'forecast_years', 'company',
                    'anchor_scenario', 'anchors'):
            if not isinstance(inputs, dict) or key not in inputs:
                p.append(f'metadata inputs missing {key!r}')
        if p:
            return p
        settings = inputs['settings']
        n, years = meta['path_count'], meta['forecast_years']
        if inputs['methodology_version'] != meta['methodology_version']:
            p.append('inputs methodology_version differs from metadata')
        if inputs['forecast_years'] != years:
            p.append('inputs forecast_years differs from metadata forecast_years')
        if not isinstance(settings, dict):
            return p + ['inputs settings must be an object']
        if settings.get('path_count') != n:
            p.append('settings path_count differs from metadata path_count')
        if settings.get('seed') != meta['seed']:
            p.append('settings seed differs from metadata seed')
        if settings.get('schema_version') != meta['schema_version']:
            p.append('settings schema_version differs from metadata')
        if not (isinstance(n, int) and n >= 1 and isinstance(years, int) and years >= 1):
            return p + ['path_count and forecast_years must be positive whole numbers']
        for name in FLOAT_ARRAYS + INT_ARRAYS:
            arr = self._arrays[name]
            shape = (n, years, 3) if name in ('innovations', 'latent_shocks') else (n, years)
            dtype = np.float64 if name in FLOAT_ARRAYS else np.int8
            if arr.shape != shape:
                p.append(f'array {name!r} has shape {arr.shape}, expected {shape}')
            if arr.dtype != dtype:
                p.append(f'array {name!r} has dtype {arr.dtype}, expected {np.dtype(dtype)}')
        expected_ids = tuple(path_id(i) for i in range(n))
        if self.path_ids != expected_ids:
            p.append(f'path ids are not the canonical sequence P000001..{path_id(n - 1)}')
        return p

    def integrity_problems(self):
        """Full checks: inputs, fingerprints, values and re-derivation from innovations."""
        p, meta = [], self._meta
        inputs = meta['inputs']
        fingerprint_problems = []
        if sha256(canonical_json(inputs)) != meta['input_fingerprint']:
            fingerprint_problems.append('input fingerprint does not match the stored inputs '
                                        '(economic inputs were changed or corrupted)')
        if self.fingerprint() != meta['path_set_fingerprint']:
            fingerprint_problems.append(
                'path-set fingerprint does not match the arrays '
                '(arrays changed, or arrays and metadata come from different simulations)')
        # Re-validate stored economic inputs with the model's own rules.
        years, name = inputs['forecast_years'], inputs['anchor_scenario'].get('name')
        definition = inputs['anchor_scenario'].get('definition')
        try:
            validate_company(inputs['company'], years)
            validate_scenario(name, definition, years)
            assumptions = dict(forecast_years=years, company=inputs['company'],
                               scenarios={name: definition})
            cfg = validate_config({k: v for k, v in inputs['settings'].items()
                                   if k != 'correlation_rank'}, assumptions)
        except AssumptionError as exc:
            return fingerprint_problems + [f'stored inputs invalid: {e}' for e in exc.errors]
        if cfg['correlation_rank'] != inputs['settings'].get('correlation_rank'):
            p.append('stored correlation_rank does not match the stored correlation matrix')
        anchors = anchor_series(assumptions, definition)
        for f in FACTORS:
            if list(anchors[f]) != inputs['anchors'][f]:
                p.append(f'stored {f} anchors do not match the stored scenario and company inputs')
        if p:
            return fingerprint_problems + p   # cannot re-derive arrays from inconsistent inputs
        # Values: finite, within bounds, consistent with stored inputs and innovations.
        arrays = self._arrays
        for name in FLOAT_ARRAYS:
            if not np.isfinite(arrays[name]).all():
                p.append(f'array {name!r} contains NaN or infinite values')
        for name in INT_ARRAYS:
            if not np.isin(arrays[name], (-1, 0, 1)).all():
                p.append(f'array {name!r} must contain only -1, 0, 1')
        if p:
            return fingerprint_problems + p
        expected = paths_from_innovations(arrays['innovations'], inputs['settings'],
                                          inputs['anchors'], inputs['company']['opening_revenue'])
        for name in ARRAY_NAMES:
            if name == 'innovations':
                continue
            if name in INT_ARRAYS:
                ok = np.array_equal(arrays[name], expected[name])
            else:
                ok = np.allclose(arrays[name], expected[name], rtol=RECOMPUTE_RTOL, atol=1e-15)
            if not ok:
                p.append(f'array {name!r} is not consistent with the stored innovations and inputs')
        return fingerprint_problems + p

    def verify(self):
        """Raise PathSetIntegrityError unless every check passes. Returns the fingerprint."""
        problems = self.integrity_problems()
        if problems:
            raise PathSetIntegrityError(problems)
        return self._meta['path_set_fingerprint']

    # ---------------------------------------------------------- persistence
    def manifest(self, file_hashes):
        meta = self._meta
        body = dict(
            manifest_version=MANIFEST_VERSION, methodology_version=meta['methodology_version'],
            schema_version=meta['schema_version'], path_count=meta['path_count'],
            forecast_years=meta['forecast_years'], factor_order=meta['factor_order'],
            arrays={name: dict(dtype=self._arrays[name].dtype.str,
                               shape=list(self._arrays[name].shape)) for name in ARRAY_NAMES},
            input_fingerprint=meta['input_fingerprint'],
            path_set_fingerprint=meta['path_set_fingerprint'], files=file_hashes)
        body['binding_fingerprint'] = sha256(canonical_json(body))
        return body

    def save(self, directory, diagnostics=None, overwrite=False):
        self.verify()  # never persist an inconsistent set
        out = Path(directory)
        if out.exists() and any(out.iterdir()) and not overwrite:
            raise PathSetError(f'{out} is not empty; choose a new directory or pass overwrite')
        out.mkdir(parents=True, exist_ok=True)
        for stale in ('manifest.json', 'diagnostics.json'):
            (out / stale).unlink(missing_ok=True)
        np.savez_compressed(out / 'paths.npz', path_ids=np.array(self.path_ids, dtype='U16'),
                            **self._arrays)
        meta = self.metadata
        meta['saved_with'] = dict(numpy=np.__version__, python=sys.version.split()[0],
                                  platform=platform.platform())
        (out / 'metadata.json').write_text(json.dumps(meta, indent=2, allow_nan=False) + '\n')
        if diagnostics is not None:
            (out / 'diagnostics.json').write_text(
                json.dumps(diagnostics, indent=2, allow_nan=False) + '\n')
        hashes = {name: _file_sha256(out / name) for name in SUPPORTED_FILES
                  if (out / name).exists()}
        (out / 'manifest.json').write_text(
            json.dumps(self.manifest(hashes), indent=2, sort_keys=True) + '\n')
        return out


def _manifest_problems(manifest, directory):
    p = []
    if not isinstance(manifest, dict):
        return ['manifest.json must be a JSON object']
    if manifest.get('manifest_version') != MANIFEST_VERSION:
        return [f'unsupported manifest_version {manifest.get("manifest_version")!r} '
                f'(expected {MANIFEST_VERSION!r})']
    body = {k: v for k, v in manifest.items() if k != 'binding_fingerprint'}
    try:
        binding = sha256(canonical_json(body))
    except (TypeError, ValueError):
        return ['manifest.json is not valid canonical JSON']
    if binding != manifest.get('binding_fingerprint'):
        p.append('manifest binding fingerprint does not match its contents')
    files = manifest.get('files')
    if not isinstance(files, dict) or not {'metadata.json', 'paths.npz'} <= set(files):
        return p + ['manifest must list hashes for metadata.json and paths.npz']
    for name, digest in files.items():
        if name not in SUPPORTED_FILES:
            p.append(f'manifest lists unexpected file {name!r}')
        elif not (directory / name).exists():
            p.append(f'{name} is listed in the manifest but missing')
        elif _file_sha256(directory / name) != digest:
            p.append(f'{name} has changed since it was saved (hash mismatch)')
    return p


def load(directory):
    """Load a saved path set, verifying everything (fails closed)."""
    d = Path(directory)
    if not (d / 'manifest.json').exists():
        if (d / 'metadata.json').exists():
            raise PathSetError(f'{d} has no manifest.json: it was saved by V0.4 or is incomplete. '
                               'Regenerate it with this version (same settings and seed).')
        raise PathSetError(f'missing path set file: {d / "manifest.json"}')
    try:
        manifest = json.loads((d / 'manifest.json').read_text())
    except json.JSONDecodeError as exc:
        raise PathSetIntegrityError([f'manifest.json is not valid JSON: {exc}']) from None
    problems = _manifest_problems(manifest, d)
    if problems:
        raise PathSetIntegrityError(problems)
    try:
        metadata = json.loads((d / 'metadata.json').read_text())
        with np.load(d / 'paths.npz', allow_pickle=False) as data:
            extra = sorted(set(data.files) - set(ARRAY_NAMES) - {'path_ids'})
            if extra:
                raise PathSetIntegrityError([f'unexpected arrays in paths.npz: {extra}'])
            arrays = {name: data[name] for name in ARRAY_NAMES}
            ids = [str(x) for x in data['path_ids']]
    except KeyError as exc:
        raise PathSetIntegrityError([f'paths.npz is missing array {exc}']) from None
    except (ValueError, json.JSONDecodeError) as exc:
        if isinstance(exc, PathSetIntegrityError):
            raise
        raise PathSetIntegrityError([f'cannot read path set files: {exc}']) from None
    path_set = PathSet(metadata, arrays, ids)
    for key in ('input_fingerprint', 'path_set_fingerprint', 'path_count', 'forecast_years',
                'methodology_version', 'schema_version'):
        if manifest.get(key) != metadata.get(key):
            problems.append(f'manifest {key} does not match metadata.json')
    for name, spec in manifest.get('arrays', {}).items():
        arr = path_set.arrays.get(name)
        if arr is None or spec != dict(dtype=arr.dtype.str, shape=list(arr.shape)):
            problems.append(f'manifest array spec for {name!r} does not match paths.npz')
    if problems:
        raise PathSetIntegrityError(problems)
    return path_set  # fully verified by PathSet.__init__
