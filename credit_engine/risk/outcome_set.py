"""Immutable, fingerprinted sets of per-path outcomes (V0.5.0).

An OutcomeSet is one triple: a ContractVersion x the economic inputs x a verified
PathSet (plus engine and risk methodology versions). It is built only through the
contract execution gate; it never modifies the path set or the contract.

Integrity follows the PathSet / ContractVersion pattern: the outcomes fingerprint
is recomputed on construction and on load, the object is frozen, copies return the
same object and pickling is refused.
"""
import json
from pathlib import Path

from ..contracts.hashing import canonical_json, sha256
from .outcomes import extract_outcome, outcome_from_record, outcome_record

FORMAT_VERSION = 'V05-OUTCOMES-1'
REQUIRED_METADATA = ('format_version', 'risk_methodology_version', 'result_status', 'label',
                     'horizon_years', 'path_count', 'contract', 'economic_inputs_fingerprint',
                     'path_set', 'engine_model_version', 'deterministic_sample',
                     'original_facility_maturities', 'opening_exposure', 'decisions_in_force')


class OutcomeSetIntegrityError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('outcome set failed integrity checks:\n  - ' + '\n  - '.join(self.problems))


def outcomes_fingerprint(outcomes):
    return sha256(canonical_json([outcome_record(o) for o in outcomes]))


class OutcomeSet:
    def __init__(self, metadata, outcomes, expected_outcomes_fingerprint=None):
        meta = json.loads(canonical_json(metadata))        # deep JSON-only snapshot
        outs = tuple(outcomes)
        problems = [f'metadata missing {k!r}' for k in REQUIRED_METADATA if k not in meta]
        if not problems:
            if meta['format_version'] != FORMAT_VERSION:
                problems.append(f'unsupported format_version {meta["format_version"]!r}')
            if meta['path_count'] != len(outs):
                problems.append(f'path_count {meta["path_count"]} != {len(outs)} outcomes')
            if len({o.path_id for o in outs}) != len(outs):
                problems.append('duplicate path ids')
            if any(o.horizon_years != meta['horizon_years'] for o in outs):
                problems.append('an outcome has a different horizon')
        fp = outcomes_fingerprint(outs)
        if expected_outcomes_fingerprint is not None and fp != expected_outcomes_fingerprint:
            problems.append('outcomes fingerprint does not match the stored outcomes '
                            '(outcomes changed or corrupted)')
        if problems:
            raise OutcomeSetIntegrityError(problems)
        object.__setattr__(self, '_meta_json', canonical_json(meta))
        object.__setattr__(self, '_outcomes', outs)
        object.__setattr__(self, '_outcomes_fp', fp)
        object.__setattr__(self, '_set_fp', sha256(canonical_json(dict(
            metadata=meta, outcomes_fingerprint=fp))))

    # ---- immutability
    def __setattr__(self, name, value):
        raise AttributeError('OutcomeSet is immutable')

    def __delattr__(self, name):
        raise AttributeError('OutcomeSet is immutable')

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        raise TypeError('OutcomeSet cannot be pickled; use save() / load_outcome_set()')

    # ---- accessors
    @property
    def metadata(self):
        return json.loads(self._meta_json)

    @property
    def outcomes(self):
        return self._outcomes

    @property
    def outcomes_fingerprint(self):
        return self._outcomes_fp

    @property
    def set_fingerprint(self):
        return self._set_fp

    def __len__(self):
        return len(self._outcomes)

    # ---- persistence
    def save(self, path):
        doc = dict(metadata=self.metadata, outcomes=[outcome_record(o) for o in self._outcomes],
                   outcomes_fingerprint=self._outcomes_fp, set_fingerprint=self._set_fp)
        Path(path).write_text(json.dumps(doc, sort_keys=True) + '\n')
        return Path(path)


def load_outcome_set(path):
    try:
        doc = json.loads(Path(path).read_text())
        outcomes = [outcome_from_record(r) for r in doc['outcomes']]
        result = OutcomeSet(doc['metadata'], outcomes, doc['outcomes_fingerprint'])
    except OutcomeSetIntegrityError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise OutcomeSetIntegrityError([f'malformed outcome-set file: {exc!r}']) from None
    if result.set_fingerprint != doc.get('set_fingerprint'):
        raise OutcomeSetIntegrityError(['set fingerprint does not match (metadata changed)'])
    return result


def _deterministic_sample(path_set):
    """True when every path has identical operating and market values (e.g. zero
    volatility): results are then a known deterministic outcome, not a sample."""
    arrays = path_set.arrays
    for name in ('revenue', 'ebitda_margin', 'reference_rate'):
        a = arrays[name]
        if not (a == a[0]).all():
            return False
    return True


def evaluate_contract_outcomes(path_set, version, acknowledge_unexecuted_covenants=False,
                               acknowledge_dependencies=False):
    """Evaluate every path of a verified PathSet under a ContractVersion and return
    an OutcomeSet. Goes through the contract execution gate (unsupported terms are
    refused; reduced-scope runs need explicit literal-boolean acknowledgements and
    are labelled partial-contract illustrations)."""
    from .. import MODEL_VERSION
    from ..contracts.adapter import contract_to_financing, evaluation_trace
    from ..economics import path_set_economic_fingerprint
    from ..paths import evaluate_paths
    from .decisions import (MODEL_IMPLIED_LABEL, RESULT_STATUS, RISK_METHODOLOGY_VERSION,
                            decisions_in_force)
    path_set.require_verified()
    years = path_set.forecast_years
    financing = contract_to_financing(version, years, acknowledge_unexecuted_covenants,
                                      acknowledge_dependencies)
    outcomes = [extract_outcome(pid, result, years)
                for pid, result in evaluate_paths(path_set, financing)]
    meta = path_set.metadata
    economic_fp = path_set_economic_fingerprint(path_set)
    trace = evaluation_trace(version, acknowledge_unexecuted_covenants, acknowledge_dependencies,
                             mode='stochastic_path_set', economic_inputs_fingerprint=economic_fp)
    tax_mode = (meta['inputs']['company'].get('tax_loss_carryforward') or {}).get('mode', 'legacy_none')
    metadata = dict(
        format_version=FORMAT_VERSION, risk_methodology_version=RISK_METHODOLOGY_VERSION,
        result_status=RESULT_STATUS, label=MODEL_IMPLIED_LABEL,
        horizon_years=years, path_count=len(outcomes), contract=trace,
        economic_inputs_fingerprint=economic_fp,
        path_set=dict(input_fingerprint=meta['input_fingerprint'],
                      path_set_fingerprint=meta['path_set_fingerprint'],
                      methodology_version=meta['methodology_version'], seed=meta['seed'],
                      path_count=meta['path_count'], lineage=meta.get('lineage')),
        engine_model_version=MODEL_VERSION,
        deterministic_sample=_deterministic_sample(path_set),
        original_facility_maturities={f['id']: f['maturity_year'] for f in financing['facilities']},
        opening_exposure=dict(
            borrower=sum(f['opening_principal'] for f in financing['facilities']),
            lender=sum(f['opening_principal'] * f['lender_share'] for f in financing['facilities'])),
        decisions_in_force=decisions_in_force(tax_mode))
    return OutcomeSet(metadata, outcomes)
