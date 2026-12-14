"""Financial identity helpers for the V065 timing objects (TI-R01).

Validated documents are stored as their canonical JSON text, so ordinary mutation of
anything a caller passed in or received back cannot change the stored content, and
every read returns a fresh copy. Fingerprints are SHA-256 of canonical JSON (the same
definition as the contract layer). Objects can re-derive their fingerprint from their
content (`verify()`), and consumers verify before use. This protects against ordinary
mutation and aliasing; it is not authentication against deliberate tampering.
"""
import json
from types import MappingProxyType

from ..contracts.hashing import canonical_json, sha256


def canonical(obj):
    return canonical_json(obj)


def fingerprint(obj):
    return sha256(canonical_json(obj))


def load(text):
    """Fresh, independent copy of stored canonical content."""
    return json.loads(text)


def readonly(mapping):
    """Read-only view of a flat mapping whose values are immutable."""
    return MappingProxyType(dict(mapping))
