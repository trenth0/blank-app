"""Canonical JSON and SHA-256 for contract fingerprints (standard library only).

Identical definition to credit_engine.paths.generator.canonical_json/sha256, kept
here so the contract layer and deterministic forecasts never import NumPy.
A test asserts the two definitions agree."""
import hashlib
import json


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False)


def sha256(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()
