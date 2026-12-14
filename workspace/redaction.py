"""Privacy-safe handling of clause text (WS-R02).

Source excerpts and information-only clause text (covenants, cures, collateral...) may be
confidential. Exports replace them with a placeholder that keeps the length and the SHA-256
of the text, so identities and digests (which use the hash, never the text) are the same
with or without the excerpt, and a restored analysis reproduces the same result identity.
Including the real text is an explicit opt-in at export time.
"""
import hashlib
import re

_MARK = re.compile(r'^\[redacted: (\d+) characters, sha256 ([0-9a-f]{64})\]$')


def sha(text):
    return hashlib.sha256(str(text).encode('utf-8')).hexdigest()


def redact(text):
    return f'[redacted: {len(text)} characters, sha256 {sha(text)}]'


def is_redacted(text):
    return isinstance(text, str) and _MARK.match(text) is not None


def ref(text):
    """Identity of a clause: the hash of the text, whether the text or its placeholder
    is present."""
    if not isinstance(text, str):
        return text
    m = _MARK.match(text)
    return m.group(2) if m else sha(text)


def maybe(text, include):
    if text is None or include or is_redacted(text):
        return text
    return redact(text)


def length(text):
    """Characters of the clause, from the text or from its placeholder."""
    if not isinstance(text, str):
        return 0
    m = _MARK.match(text)
    return int(m.group(1)) if m else len(text)
