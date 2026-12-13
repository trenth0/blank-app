"""A generated set of paths, and transparent save/load.

On disk, one directory per path set:

    paths.npz       NumPy compressed arrays (no pickled objects):
                    innovations, latent_shocks   (paths x years x 3, factor order
                                                  revenue, ebitda_margin, reference_rate)
                    revenue, revenue_growth, ebitda_margin, ebitda, reference_rate,
                    margin_clipped, rate_clipped (paths x years; clipped: -1 low, 0, +1 high)
                    path_ids                     (fixed-width text)
    metadata.json   settings, anchors, anchor scenario definition, company,
                    seed and random stream, versions, input and path-set fingerprints
    diagnostics.json  (optional) per-year diagnostics

Loading verifies the path-set fingerprint, and loaded arrays are read-only,
so a path set reused under different financing structures cannot be
modified or silently corrupted.
"""
import json
import platform
import sys
from pathlib import Path

import numpy as np

from .generator import ARRAY_NAMES, arrays_fingerprint


class PathSetError(ValueError):
    pass


class PathSet:
    def __init__(self, metadata, arrays, path_ids):
        self.metadata = metadata
        self.arrays = {}
        for name in ARRAY_NAMES:
            arr = np.array(arrays[name], copy=True)
            arr.setflags(write=False)
            self.arrays[name] = arr
        self.path_ids = tuple(path_ids)
        self._index = {pid: i for i, pid in enumerate(self.path_ids)}

    def __len__(self):
        return len(self.path_ids)

    def index_of(self, path_id):
        try:
            return self._index[path_id]
        except KeyError:
            raise PathSetError(f'unknown path id {path_id!r}') from None

    def fingerprint(self):
        return arrays_fingerprint(self.arrays, self.path_ids)

    def verify(self):
        actual = self.fingerprint()
        if actual != self.metadata['path_set_fingerprint']:
            raise PathSetError('path set fingerprint mismatch: arrays differ from metadata')
        return actual

    def save(self, directory, diagnostics=None, overwrite=False):
        out = Path(directory)
        if out.exists() and any(out.iterdir()) and not overwrite:
            raise PathSetError(f'{out} is not empty; choose a new directory or pass overwrite')
        out.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(out / 'paths.npz', path_ids=np.array(self.path_ids, dtype='U16'),
                            **self.arrays)
        meta = dict(self.metadata)
        meta['saved_with'] = dict(numpy=np.__version__, python=sys.version.split()[0],
                                  platform=platform.platform())
        (out / 'metadata.json').write_text(json.dumps(meta, indent=2, allow_nan=False) + '\n')
        if diagnostics is not None:
            (out / 'diagnostics.json').write_text(
                json.dumps(diagnostics, indent=2, allow_nan=False) + '\n')
        return out


def load(directory):
    """Load and verify a saved path set (read-only arrays)."""
    d = Path(directory)
    try:
        metadata = json.loads((d / 'metadata.json').read_text())
        with np.load(d / 'paths.npz', allow_pickle=False) as data:
            arrays = {name: data[name] for name in ARRAY_NAMES}
            ids = [str(x) for x in data['path_ids']]
    except FileNotFoundError as exc:
        raise PathSetError(f'missing path set file: {exc.filename}') from None
    except KeyError as exc:
        raise PathSetError(f'path set is missing array {exc}') from None
    path_set = PathSet(metadata, arrays, ids)
    path_set.verify()
    return path_set
