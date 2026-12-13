"""Immutable, fingerprinted sets of per-path outcomes (V0.5.0).

An OutcomeSet is one triple: a ContractVersion x the economic inputs x a verified
PathSet (plus engine and risk methodology versions). It is built only through the
contract execution gate; it never modifies the path set or the contract.

Integrity follows the PathSet / ContractVersion pattern: the outcomes fingerprint
is recomputed on construction and on load, the object is frozen, copies return the
same object and pickling is refused. Hashes detect accidental change and
inconsistent combinations; they do not authenticate where a file came from and
cannot detect a deliberate rewrite with recomputed hashes. Every construction and
load therefore also runs fail-closed semantic checks (V05-R03,
outcome_problems): non-empty set, canonical path IDs, supported versions, valid
default years, types and censoring, finite non-negative amounts, EAD / recovery /
loss reconciliation, lender shares, and facility totals equal to path totals;
per facility, principal at default <= EAD and principal loss = max(0, principal -
recovery) (principal first); facility recoveries equal the existing absolute-priority /
pro-rata allocation of the recorded distributable value; opening exposure metadata
finite, non-negative and borrower >= lender (V05-R03b).
"""
import json
import math
from pathlib import Path

from ..contracts.hashing import canonical_json, sha256
from ..taxes import tax_loss_mode
from .outcomes import extract_outcome, outcome_from_record, outcome_record

DEFAULT_TYPES = ('payment_default', 'maturity_default')
LENDER_STATUSES = ('no_position', 'repaid', 'outstanding', 'defaulted')
COHORTS = ('original', 'replacement')
CHECK_TOL = 1e-6          # USD millions, scaled by magnitude below
PATH_AMOUNTS = ('borrower_ead', 'borrower_principal_at_default', 'recovery_value',
                'distributable_value', 'claim_loss', 'principal_loss', 'lender_opening_exposure',
                'lender_ead', 'lender_principal_at_default', 'lender_recovery_value',
                'lender_claim_loss', 'lender_principal_loss', 'lender_replacement_funded')
AT_DEFAULT = ('borrower_ead', 'borrower_principal_at_default', 'recovery_value',
              'distributable_value', 'claim_loss', 'principal_loss', 'lender_ead',
              'lender_principal_at_default', 'lender_recovery_value', 'lender_claim_loss',
              'lender_principal_loss')
FACILITY_AMOUNTS = ('lender_funded', 'ead', 'principal_at_default', 'recovery_value', 'claim_loss',
                    'principal_loss', 'lender_ead', 'lender_principal_at_default',
                    'lender_recovery_value', 'lender_claim_loss', 'lender_principal_loss')
# path total <- sum of facility field
TOTALS = (('borrower_ead', 'ead'), ('borrower_principal_at_default', 'principal_at_default'),
          ('recovery_value', 'recovery_value'), ('claim_loss', 'claim_loss'),
          ('principal_loss', 'principal_loss'), ('lender_ead', 'lender_ead'),
          ('lender_principal_at_default', 'lender_principal_at_default'),
          ('lender_recovery_value', 'lender_recovery_value'),
          ('lender_claim_loss', 'lender_claim_loss'),
          ('lender_principal_loss', 'lender_principal_loss'))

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
            problems = outcome_problems(meta, outs)
        if problems:                      # before hashing: NaN cannot be canonical JSON
            raise OutcomeSetIntegrityError(problems)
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


def _close(a, b):
    return abs(a - b) <= CHECK_TOL * max(1.0, abs(a), abs(b))


def outcome_problems(meta, outs):
    """Fail-closed structural and financial checks on an outcome set (V05-R03).
    Returns a list of problems (empty = valid). Pure function, no re-evaluation."""
    from .. import MODEL_VERSION
    from ..contracts.schema import CONTRACT_SCHEMA_VERSIONS
    from ..paths.generator import METHODOLOGY_VERSION, path_id
    from .decisions import RISK_METHODOLOGY_VERSION
    p = []
    if meta['format_version'] != FORMAT_VERSION:
        p.append(f'unsupported format_version {meta["format_version"]!r}')
    if meta['risk_methodology_version'] != RISK_METHODOLOGY_VERSION:
        p.append(f'unsupported risk_methodology_version {meta["risk_methodology_version"]!r}')
    if meta['engine_model_version'] != MODEL_VERSION:
        p.append(f'unsupported engine_model_version {meta["engine_model_version"]!r}')
    ps, contract = meta['path_set'], meta['contract']
    if not isinstance(ps, dict) or ps.get('methodology_version') != METHODOLOGY_VERSION:
        p.append('path_set methodology_version is missing or unsupported')
    if not isinstance(contract, dict) or \
            contract.get('contract_schema_version') not in CONTRACT_SCHEMA_VERSIONS:
        p.append('contract schema version is missing or unsupported')
    horizon = meta['horizon_years']
    if type(horizon) is not int or horizon < 1:
        return p + [f'horizon_years must be a whole number >= 1, got {horizon!r}']
    if not outs:
        return p + ['an outcome set must contain at least one path']
    if meta['path_count'] != len(outs):
        p.append(f'path_count {meta["path_count"]} != {len(outs)} outcomes')
    if isinstance(ps, dict) and ps.get('path_count') != len(outs):
        p.append('path_set path_count does not match the number of outcomes')
    if [o.path_id for o in outs] != [path_id(i) for i in range(len(outs))]:
        p.append('path ids must be the canonical ordered sequence P000001.. of the path set')
    if type(meta['deterministic_sample']) is not bool:
        p.append('deterministic_sample must be true or false')
    elif meta['deterministic_sample'] and len({canonical_json(
            {k: v for k, v in outcome_record(o).items() if k != 'path_id'}) for o in outs}) > 1:
        p.append('deterministic_sample is true but the outcomes differ between paths')
    for o in outs:
        p.extend(f'path {o.path_id}: {x}' for x in _path_problems(o, horizon))
        if len(p) > 50:
            return p[:50] + ['(further problems not listed)']
    p.extend(_set_problems(meta, outs))
    return p[:50] + (['(further problems not listed)'] if len(p) > 50 else [])


# Facility attributes fixed by the contract and the engine: identical on every path
# where the facility exists (block 4 adversarial review, V05-R03 follow-up).
STATIC_FACILITY = ('facility_type', 'cohort', 'replaces', 'created_year', 'recovery_priority',
                   'lender_share')


def _finite_amount(x):
    return not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x) and x >= 0


def _set_problems(meta, outs):
    p = []
    opening = meta.get('opening_exposure')
    if not isinstance(opening, dict) or not all(_finite_amount(opening.get(k)) for k in ('borrower', 'lender')):
        return ['opening_exposure must give finite non-negative borrower and lender amounts '
                '(they are the EL% denominators)']
    if opening['lender'] > opening['borrower'] + CHECK_TOL * max(1.0, opening['borrower']):
        p.append('opening lender exposure exceeds opening borrower exposure')
    lender_opening = opening['lender']
    if lender_opening is None or any(not _close(o.lender_opening_exposure, lender_opening)
                                     for o in outs):
        p.append('lender_opening_exposure must equal metadata opening_exposure.lender on every path')
    seen = {}
    for o in outs:
        for f in o.facilities:
            attrs = tuple(getattr(f, k) for k in STATIC_FACILITY)
            if seen.setdefault(f.facility_id, attrs) != attrs:
                p.append(f'facility {f.facility_id}: contractual attributes {STATIC_FACILITY} '
                         'differ between paths')
                seen[f.facility_id] = attrs     # report each facility once per change
    return p


def _path_problems(o, horizon):
    p = []
    if o.horizon_years != horizon:
        p.append('horizon differs from the set')
    if type(o.last_year) is not int or not 1 <= o.last_year <= horizon:
        return p + [f'last_year {o.last_year!r} outside 1..{horizon}']
    for k in PATH_AMOUNTS:
        x = getattr(o, k)
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) \
                or x < -CHECK_TOL:
            return p + [f'{k} must be a finite non-negative amount, got {x!r}']
    if o.default_year is None:
        if o.default_type is not None:
            p.append('default_type without a default year')
        if o.last_year != horizon:
            p.append('a path without a default must run to the horizon (censored at T)')
        if any(abs(getattr(o, k)) > CHECK_TOL for k in AT_DEFAULT):
            p.append('amounts at default are non-zero on a path without a default')
    else:
        if type(o.default_year) is not int or o.default_year != o.last_year:
            p.append(f'default_year {o.default_year!r} must equal the last modelled year '
                     '(paths stop at the first default)')
        if o.default_type not in DEFAULT_TYPES:
            p.append(f'default_type must be one of {DEFAULT_TYPES}, got {o.default_type!r}')
    for ead, rec, loss, label in (('borrower_ead', 'recovery_value', 'claim_loss', 'borrower'),
                                  ('lender_ead', 'lender_recovery_value', 'lender_claim_loss',
                                   'lender')):
        if not _close(getattr(o, loss), getattr(o, ead) - getattr(o, rec)):
            p.append(f'{label} claim loss != EAD - recovery')
    if o.borrower_principal_at_default > o.borrower_ead + CHECK_TOL * max(1.0, o.borrower_ead):
        p.append('principal at default exceeds EAD')
    if o.principal_loss > min(o.claim_loss, o.borrower_principal_at_default) \
            + CHECK_TOL * max(1.0, o.claim_loss):
        p.append('principal loss exceeds claim loss or principal at default')
    if o.lender_ead > o.borrower_ead + CHECK_TOL * max(1.0, o.borrower_ead):
        p.append('lender EAD exceeds borrower EAD')
    if o.lender_status not in LENDER_STATUSES:
        p.append(f'lender_status must be one of {LENDER_STATUSES}')
    if o.default_year is not None:
        # Recovery waterfall: creditors never recover more than the distributable value,
        # and a claim loss means the whole distributable value went to creditors.
        if o.recovery_value > o.distributable_value + CHECK_TOL * max(1.0, o.distributable_value):
            p.append('recovery exceeds distributable value')
        if o.claim_loss > CHECK_TOL and not _close(o.recovery_value, o.distributable_value):
            p.append('claim loss with recovery below distributable value')
    orig = [f for f in o.facilities if f.cohort == 'original' and f.lender_share > 0]
    exit_year = (max(f.closed_year for f in orig)
                 if orig and all(f.closed_year is not None for f in orig) else None)
    if o.lender_original_exit_year != exit_year:
        p.append('lender_original_exit_year does not match the closing of the original lender positions')
    repl = [f for f in o.facilities if f.cohort == 'replacement' and f.lender_funded > CHECK_TOL]
    if not _close(o.lender_replacement_funded, sum(f.lender_funded for f in repl)):
        p.append('lender_replacement_funded != sum of replacement facility lender funding')
    if o.lender_replacement_entry_year != min((f.created_year for f in repl), default=None):
        p.append('lender_replacement_entry_year does not match the replacement facilities')
    ids = [f.facility_id for f in o.facilities]
    if not o.facilities or len(set(ids)) != len(ids):
        p.append('facilities must be non-empty with unique ids')
    for f in o.facilities:
        p.extend(f'facility {f.facility_id}: {x}' for x in _facility_problems(f, o.last_year))
    for total, field in TOTALS:
        if not _close(getattr(o, total), sum(getattr(f, field) for f in o.facilities)):
            p.append(f'{total} != sum of facility {field}')
    if o.default_year is not None and not p:
        p.extend(_allocation_problems(o))
    return p


def _allocation_problems(o):
    """Recorded facility recoveries must equal the EXISTING waterfall applied to the
    recorded distributable value: paid by recovery_priority (1 first), pro rata to EAD
    within a priority (credit_engine.facilities.allocate, used by recovery.distribute)."""
    from ..facilities import allocate
    if type(o.facilities[0].recovery_priority) is not int:
        return []                      # reported by the facility checks
    paid = allocate(o.distributable_value,
                    [(f.facility_id, f.recovery_priority, f.ead) for f in o.facilities])
    return [f'facility {f.facility_id}: recovery {f.recovery_value!r} != {paid[f.facility_id]!r} '
            'under the absolute-priority / pro-rata waterfall'
            for f in o.facilities if not _close(f.recovery_value, paid[f.facility_id])]


def _facility_problems(f, last_year):
    p = []
    if f.cohort not in COHORTS:
        p.append(f'cohort must be one of {COHORTS}')
    if type(f.created_year) is not int or not 0 <= f.created_year <= last_year:
        return p + [f'created_year {f.created_year!r} outside 0..{last_year}']
    if (f.cohort == 'original') != (f.created_year == 0 and f.replaces == ''):
        p.append('original facilities exist at closing (created_year 0) and replace nothing; '
                 'replacement facilities are created later and name the facility they replace')
    if f.closed_year is not None:
        if type(f.closed_year) is not int or not f.created_year <= f.closed_year <= last_year:
            p.append(f'closed_year {f.closed_year!r} outside {f.created_year}..{last_year}')
        elif f.ead > CHECK_TOL:
            p.append('a closed (repaid) facility has exposure at default')
    if type(f.recovery_priority) is not int or f.recovery_priority < 1:
        p.append('recovery_priority must be a whole number >= 1')
    share = f.lender_share
    if isinstance(share, bool) or not isinstance(share, (int, float)) or not 0 <= share <= 1:
        return p + [f'lender_share must be in [0, 1], got {share!r}']
    for k in FACILITY_AMOUNTS:
        x = getattr(f, k)
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) \
                or x < -CHECK_TOL:
            return p + [f'{k} must be a finite non-negative amount, got {x!r}']
    if not _close(f.claim_loss, f.ead - f.recovery_value):
        p.append('claim loss != EAD - recovery')
    if f.principal_at_default > f.ead + CHECK_TOL * max(1.0, f.ead):
        p.append('principal at default exceeds EAD')
    if f.recovery_value > f.ead + CHECK_TOL * max(1.0, f.ead):
        p.append('recovery exceeds EAD')
    # Recoveries are applied to principal first (credit_engine/recovery.py, METHODOLOGY Q9):
    if not _close(f.principal_loss, max(0.0, f.principal_at_default - f.recovery_value)):
        p.append('principal loss != max(0, principal at default - recovery)')
    for lender, base in (('lender_ead', 'ead'), ('lender_recovery_value', 'recovery_value'),
                         ('lender_claim_loss', 'claim_loss'),
                         ('lender_principal_at_default', 'principal_at_default'),
                         ('lender_principal_loss', 'principal_loss')):
        if not _close(getattr(f, lender), share * getattr(f, base)):
            p.append(f'{lender} != lender_share x {base}')
    return p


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
    """True only when the VERIFIED generation settings make every path identical by
    construction: zero volatility for every stochastic factor in every year (V05-R01).

    Equality among the realized paths is NOT evidence of determinism: one path with
    nonzero volatility, or a finite sample that coincides (for example after
    clipping), is still a random sample and keeps its sampling uncertainty. Any
    other configuration is conservatively treated as stochastic."""
    path_set.require_verified()
    vol = path_set.metadata['inputs']['settings']['volatility']
    return all(float(v) == 0.0 for series in vol.values() for v in series)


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
    economic_fp = path_set_economic_fingerprint(path_set)
    financing = contract_to_financing(version, years, acknowledge_unexecuted_covenants,
                                      acknowledge_dependencies, economic_fp)
    outcomes = [extract_outcome(pid, result, years)
                for pid, result in evaluate_paths(path_set, financing)]
    meta = path_set.metadata
    trace = evaluation_trace(version, acknowledge_unexecuted_covenants, acknowledge_dependencies,
                             mode='stochastic_path_set', economic_inputs_fingerprint=economic_fp)
    tax_mode = tax_loss_mode(meta['inputs']['company'])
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
