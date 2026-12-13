"""Immutable contract versions and their fingerprints.

    terms_fingerprint       SHA-256 of the canonical normalized FINANCIAL TERMS only.
                            Two contracts with the same terms have the same terms
                            fingerprint, whatever their provenance.
    provenance_fingerprint  SHA-256 of documents, provenance, issues and overrides.
    version_fingerprint     SHA-256 binding schema version, contract id, version
                            metadata (number, parent fingerprint, context, effective
                            year, change log, open dependencies) and both fingerprints
                            above. Child versions reference it as their parent.

A ContractVersion is validated and normalized on construction, keeps a private
canonical snapshot (callers get copies), and cannot be modified, deleted from,
copied into a mutable twin, or pickled - the same guarantees as PathSet.
"""
import json

from .hashing import canonical_json, sha256
from .schema import (ContractValidationError, covenant_execution_notes, normalize_document,
                     unsupported_terms)

_VALID = object()


class ContractVersion:
    def __init__(self, document):
        normalized = normalize_document(document)
        self._json = canonical_json(normalized)
        self._doc = json.loads(self._json)
        self._terms_fp = sha256(canonical_json(self._doc['terms']))
        self._prov_fp = sha256(canonical_json({k: self._doc[k] for k in
                                               ('documents', 'provenance', 'issues', 'overrides')}))
        self._version_fp = sha256(canonical_json(dict(
            contract_schema_version=self._doc['contract_schema_version'],
            contract_id=self._doc['contract_id'], version=self._doc['version'],
            terms_fingerprint=self._terms_fp, provenance_fingerprint=self._prov_fp)))
        object.__setattr__(self, '_token', _VALID)
        object.__setattr__(self, '_frozen', True)

    # immutability
    def __setattr__(self, name, value):
        if getattr(self, '_frozen', False):
            raise AttributeError(f'ContractVersion is immutable; cannot set {name!r}')
        object.__setattr__(self, name, value)

    def __delattr__(self, name):
        raise AttributeError(f'ContractVersion is immutable; cannot delete {name!r}')

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        raise TypeError('ContractVersion cannot be pickled; store document() as JSON')

    def __eq__(self, other):
        return isinstance(other, ContractVersion) and other.version_fingerprint == self.version_fingerprint

    def __hash__(self):
        return hash(self._version_fp)

    # read access (always copies)
    @property
    def is_valid(self):
        return getattr(self, '_token', None) is _VALID

    def document(self):
        """The full normalized document (a fresh copy)."""
        return json.loads(self._json)

    @property
    def terms(self):
        return json.loads(canonical_json(self._doc['terms']))

    @property
    def contract_id(self):
        return self._doc['contract_id']

    @property
    def version_number(self):
        return self._doc['version']['number']

    @property
    def parent_version_fingerprint(self):
        return self._doc['version']['parent_version_fingerprint']

    @property
    def context(self):
        return self._doc['version']['context']

    @property
    def open_dependencies(self):
        return json.loads(canonical_json(self._doc['version']['open_dependencies']))

    @property
    def terms_fingerprint(self):
        return self._terms_fp

    @property
    def provenance_fingerprint(self):
        return self._prov_fp

    @property
    def version_fingerprint(self):
        return self._version_fp

    def unsupported_terms(self):
        return unsupported_terms(self._doc)

    def covenant_execution_notes(self):
        return covenant_execution_notes(self._doc)

    def provenance_for(self, term_path):
        """Provenance records for one term path (copies), current and superseded."""
        return [p for p in self.document()['provenance'] if p['term_path'] == term_path]

    def require_valid(self):
        if not self.is_valid:
            raise ContractValidationError(['contract version was not created through the '
                                           'validating constructor'])


def verify_lineage(versions):
    """Check that `versions` (oldest first) form an unbroken parent chain for one
    contract. Returns a list of problems (empty = valid)."""
    problems = []
    for n, ver in enumerate(versions):
        if ver.version_number != n + 1:
            problems.append(f'position {n + 1}: version number is {ver.version_number}')
        if n == 0:
            if ver.parent_version_fingerprint is not None:
                problems.append('first version must not have a parent')
            continue
        if ver.contract_id != versions[0].contract_id:
            problems.append(f'version {ver.version_number} belongs to another contract')
        if ver.parent_version_fingerprint != versions[n - 1].version_fingerprint:
            problems.append(f'version {ver.version_number} does not point to version {n}')
    return problems


def document_hash_problems(version, files):
    """Check source documents against the SHA-256 recorded in the contract.
    `files` maps document_id -> path. Returns a list of problems (empty = all match).
    A hash match proves the document is the one cited; it does not prove that the
    extracted terms interpret it correctly (that is the analyst confirmation)."""
    import hashlib
    from pathlib import Path
    problems = []
    for d in version.document()['documents']:
        path = files.get(d['document_id'])
        if path is None:
            problems.append(f'document {d["document_id"]}: no file supplied')
            continue
        digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
        if digest != d['sha256']:
            problems.append(f'document {d["document_id"]}: file hash {digest[:12]}... does not match '
                            f'the recorded {d["sha256"][:12]}...')
    return problems
