"""Analyst-anchored stochastic operating and market paths (V04-PATHS).

Requires NumPy (see requirements.txt). The deterministic engine in
credit_engine does not import this package and needs no packages.

    from credit_engine import load_assumptions
    from credit_engine.paths import generate, load, compute_diagnostics, evaluate_path
    a = load_assumptions('assumptions.json')
    paths = generate(a, settings)             # settings: dict, see config.py
    paths.save('outputs/paths/run1', diagnostics=compute_diagnostics(paths))
    same = load('outputs/paths/run1')          # verified, read-only
    result = evaluate_path(same, 'P000001', a['financing'])
"""
try:
    import numpy  # noqa: F401
except ImportError as exc:  # pragma: no cover
    raise ImportError('credit_engine.paths needs NumPy: pip install -r requirements.txt') from exc

from .config import FACTORS, SCHEMA_VERSION, psd_factor, validate_config
from .derive import DERIVABLE, DerivationError, derive_path_set
from .diagnostics import compute as compute_diagnostics
from .evaluate import ReconciliationError, evaluate_path, evaluate_paths
from .generator import (METHODOLOGY_VERSION, STREAM_INTERVENTIONS, STREAM_PATHS, generate,
                        operating_path, path_id)
from .pathset import MANIFEST_VERSION, PathSet, PathSetError, PathSetIntegrityError, load

__all__ = ['DERIVABLE', 'DerivationError', 'derive_path_set', 'FACTORS', 'MANIFEST_VERSION', 'METHODOLOGY_VERSION', 'PathSet', 'PathSetError',
           'PathSetIntegrityError', 'ReconciliationError', 'evaluate_paths',
           'SCHEMA_VERSION', 'STREAM_INTERVENTIONS', 'STREAM_PATHS', 'compute_diagnostics',
           'evaluate_path', 'generate', 'load', 'operating_path', 'path_id', 'psd_factor',
           'validate_config']
