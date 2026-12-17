"""Canonical JSON and SHA-256 fingerprints (deterministic; NaN and infinity are refused)."""
import hashlib
import json


def canonical_json(obj):
    return json.dumps(obj, sort_keys=True, separators=(',', ':'), allow_nan=False,
                      ensure_ascii=True)


def fingerprint(obj):
    return hashlib.sha256(canonical_json(obj).encode('ascii')).hexdigest()
