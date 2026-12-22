"""Immutable AASC contractual evaluation records (AASC-08, attachment 14; AASC-IV-R01).

A record holds the evaluation manifest (complete baseline, source AASC run identity, mapping,
contract trace and financing, versions, settings), every path (run path index, mapped-input
fingerprint, the stochastic inputs, the canonical outcome, the lender ledger, yearly lines), the
validation evidence (deterministic reconciliation, same-path parity, mapped path-set
fingerprint), the results, the metric definitions and the refused outputs. The evaluation id is
the SHA-256 of the canonical content: identical inputs give the identical id.

Authority (AASC-IV-R01). Records can only be created by ``evaluate`` (origin 'evaluated') or by
``restore_record`` (origin 'restored'); the constructor refuses any other caller, so arbitrary
content can never claim evaluated or current authority. ``restore_record`` validates the whole
document: exact structure and types; manifest, baseline and settings identities and versions;
the mapping split against the source run; then it REPLAYS the deterministic core
(evaluate.execute) from the recorded baseline, financing and per-path stochastic inputs through
the canonical engine (validation, run_structure, reconciliation, input echo, outcome extraction,
lender ledger, IRR, every credit and return summary, the deterministic reconciliation and
same-path parity against the public forecast entry point with the recorded financing) and
requires the rebuilt content to be identical to the stored content. Malformed input always gives
AascCreditError. What replay cannot re-establish without the live objects -- the source run's
values and approvals, the dependence and anchor ledgers, and the contract-gate step from the
contract version to the recorded financing -- is checked by ``status`` and ``reproduce``.

Status. A record produced by ``evaluate`` is 'current' only while its run is still current
(require_current), the forecast is unchanged and the supplied baseline, contract and settings are
the bound ones; otherwise 'historical'. A RESTORED record is always 'historical': restoring never
makes a record current. ``reproduce`` re-runs the evaluation from live inputs and reports whether
it reproduces the stored id (the new record is the current one).

Fingerprints detect accidental change and inconsistent combinations; they do not authenticate
the author: a forger who fabricates stochastic inputs and recomputes everything consistently is
not detected by restore alone (only reproduce against the live run detects it).
"""
import json
import math

from ...contracts.hashing import canonical_json, sha256
from .baseline import AascCreditError, baseline_fingerprint

RECORD_FORMAT = 'AASC-EVAL-RECORD-2'
_TOKEN = object()           # only build_record and restore_record may construct records
RECORD_KEYS = ('format', 'notice', 'manifest', 'paths', 'validation', 'results',
               'metric_definitions')
NOTICE = ('SYNTHETIC DATA. Model-implied contractual credit and lender-return results for AASC '
          'operating paths through the canonical engine; not calibrated probabilities, ratings, '
          'forecasts or investment advice. Opt-in evaluation; the default production workflow '
          'and the legacy V0.4 stochastic workflow are unchanged.')
METRIC_DEFINITIONS = dict(
    default='engine proxy: first payment default (cash < 0 after the waterfall) or maturity '
            'default; the path stops; covenant breach is not default',
    cumulative_pd='number of paths defaulted by the end of year t / N (unconditional)',
    default_frequency_by_year='defaults in year t / N (unconditional)',
    hazard='defaults in year t / paths not defaulted before year t (conditional)',
    ead='principal (incl. capitalised PIK and unpaid principal) + unpaid cash interest and fees '
        'at default, per facility; lender EAD = lender share x EAD',
    lgd='claim loss / EAD per defaulted path; exposure-weighted LGD = sum loss / sum EAD',
    expected_loss='sum over paths of the path claim loss / N (path level); also as % of opening '
                  'exposure',
    recovery='absolute-priority / pro-rata waterfall of the distributable value, received in the '
             'default year, undiscounted (F6)',
    liquidity_warning='engine status liquidity_warning (cash below minimum cash after available '
                      'revolver draws, no payment default)',
    lender_cash_flow='lender view, outflows negative: initial funding, additional funding, cash '
                     'interest and fees received, principal received, recovery, terminal claim '
                     'value (only under the book_value_at_horizon treatment)',
    irr='annual rate r > -1 with sum_t c_t (1 + r)^-t = 0 on annual flows; status unique, '
        'unique_nonconventional, complete_loss (-100%), multiple_roots, no_root, no_position, '
        'unresolved_terminal_claim, numerical_failure (outside the numerical envelope or the '
        'float rate fails the scaled residual check 1e-9)',
    npv='sum_t c_t / (1 + d)^t at the explicitly entered rate d, over resolved paths '
        '(CONDITIONAL when fewer than N paths are resolved)',
    net_cash='sum of the undiscounted lender flows over resolved paths',
    gross_multiple='receipts_to_horizon = (cash interest and fees + principal + recovery) / '
                   '(initial + additional funding) from gross component totals (every funded '
                   'position; excludes outstanding claims); with_terminal_mark adds the terminal '
                   'book mark (valuation convention, not a repayment; resolved positions only)')


def _strip_origin(doc):
    return {k: doc[k] for k in RECORD_KEYS}


class EvaluationRecord:
    __slots__ = ('_json', '_id', '_origin', '__weakref__')

    def __init__(self, content, origin, _token=None):
        if _token is not _TOKEN:
            raise TypeError('evaluation records are created only by evaluate() or '
                            'restore_record() (no direct construction)')
        if origin not in ('evaluated', 'restored'):
            raise ValueError('origin must be evaluated or restored')
        text = canonical_json(_strip_origin(content))
        object.__setattr__(self, '_json', text)
        object.__setattr__(self, '_id', sha256(text))
        object.__setattr__(self, '_origin', origin)

    def __setattr__(self, *_):
        raise AttributeError('evaluation records are immutable')

    __delattr__ = __setattr__

    def __copy__(self):
        return self

    def __deepcopy__(self, memo):
        return self

    def __reduce__(self):
        raise TypeError('use to_json() / restore_record()')

    content = property(lambda self: json.loads(self._json))
    evaluation_id = property(lambda self: self._id)
    origin = property(lambda self: self._origin)
    manifest = property(lambda self: json.loads(self._json)['manifest'])
    results = property(lambda self: json.loads(self._json)['results'])
    validation = property(lambda self: json.loads(self._json)['validation'])
    paths = property(lambda self: json.loads(self._json)['paths'])

    def to_json(self):
        return json.dumps(dict(json.loads(self._json), evaluation_id=self._id), sort_keys=True)

    def status(self, run, ledger, baseline, contract_version, settings=None):
        """'current' or 'historical' with reasons (see module doc). ``settings``: the settings
        currently displayed or intended (terminal treatment, rates, risk, parity audit); any
        difference from the recorded settings makes the record historical."""
        from .. import joint as J
        from .lender import validate_return_settings
        reasons = []
        if self._origin == 'restored':
            reasons.append('restored record: restoring never makes a record current; re-run the '
                           'evaluation (reproduce) to obtain a current record')
        m = self.manifest
        try:
            J.require_current(run, ledger)
        except Exception as exc:
            reasons.append(f'source run is no longer current: {exc}')
        else:
            if run.record['run_id'] != m['source_run']['run_id']:
                reasons.append('a different AASC run is supplied')
            cur = ledger.anchors.forecast.snapshot()
            if cur.version != m['baseline']['forecast_version']:
                reasons.append(f'the forecast changed (record {m["baseline"]["forecast_version"]}, '
                               f'current {cur.version})')
        if baseline_fingerprint(baseline) != m['baseline_fingerprint']:
            reasons.append('the supplied financial baseline differs from the bound baseline')
        if contract_version.version_fingerprint != m['contract']['version_fingerprint']:
            reasons.append('the supplied contract version differs from the evaluated one')
        if settings is not None:
            try:
                same = validate_return_settings(settings) == m['settings']
            except AascCreditError as exc:
                same = False
                reasons.append(f'the displayed settings are invalid: {exc}')
            if not same:
                reasons.append('the displayed settings (terminal treatment, discount or hurdle '
                               'rate, risk or parity settings) differ from the evaluated ones')
        return dict(status='historical' if reasons else 'current', reasons=reasons,
                    origin=self._origin)

    def trace(self, path_id):
        """Everything behind one path's credit outcome: the source run path, its stochastic
        inputs, the bound deterministic inputs, the outcome, the lender ledger and the lines."""
        m = self.manifest
        for p in self.paths:
            if p['path_id'] == path_id:
                return dict(path=p, source_run=dict(run_id=m['source_run']['run_id'],
                                                    path_digest=m['source_run']['path_digest'],
                                                    run_path_index=p['run_path_index']),
                            deterministic_inputs={d: m['baseline']['operating'][d]
                                                  for d in m['mapping']['unselected_deterministic']
                                                  + m['mapping']['fixed']},
                            baseline_fingerprint=m['baseline_fingerprint'],
                            contract=dict(contract_id=m['contract']['contract_id'],
                                          version=m['contract']['contract_version'],
                                          terms_fingerprint=m['contract']['terms_fingerprint']),
                            evaluation_id=self._id)
        raise KeyError(path_id)


def assemble(manifest, paths, validation, results):
    return dict(format=RECORD_FORMAT, notice=NOTICE, manifest=manifest, paths=paths,
                validation=validation, results=results, metric_definitions=METRIC_DEFINITIONS)


def build_record(manifest, paths, validation, results):
    return EvaluationRecord(assemble(manifest, paths, validation, results), 'evaluated', _TOKEN)


def content_id(content):
    """Evaluation id of a record content (SHA-256 of its canonical JSON)."""
    return sha256(canonical_json(_strip_origin(content)))


def recompute_results(content):
    """Population results recomputed from the stored per-path data with the same functions."""
    from ...risk.outcomes import outcome_from_record
    from ...risk.uncertainty import z_value
    from .evaluate import _Adapter, adapter_metadata
    from ...risk.aggregate import aggregate
    from .lender import return_summary
    m = content['manifest']
    s = m['settings']
    evaluated = [p for p in content['paths'] if p['status'] == 'evaluated']
    outs = [outcome_from_record(p['outcome']) for p in evaluated]
    det = not m['mapping']['stochastic']
    A = _Adapter(outs, adapter_metadata(m, det))
    ledgers = [dict(flows=p['lender']['flows'], resolved=p['lender']['resolved'],
                    irr=p['lender']['irr'], gross_multiple=p['lender']['gross_multiple'],
                    noise_zeroed=p['lender']['noise_zeroed']) for p in evaluated]
    return dict(v05_aggregate=aggregate(A),
                returns=return_summary(ledgers, s, z_value(s['risk']['confidence']), det))


MANIFEST_KEYS = ('format', 'label', 'deal_id', 'baseline', 'baseline_fingerprint', 'source_run',
                 'approvals', 'mapping', 'contract', 'financing', 'versions', 'settings',
                 'manifest_fingerprint')


def _fail(msg):
    raise AascCreditError(msg)


def _expected_versions(m):
    from ... import MODEL_VERSION
    from ...risk.decisions import RISK_METHODOLOGY_VERSION
    from .baseline import BASELINE_FORMAT, MANIFEST_FORMAT
    from .lender import LENDER_METHODOLOGY_VERSION
    from .mapping import MAPPING_VERSION
    return dict(engine_model=MODEL_VERSION, risk_methodology=RISK_METHODOLOGY_VERSION,
                baseline=BASELINE_FORMAT, mapping=MAPPING_VERSION,
                lender=LENDER_METHODOLOGY_VERSION, manifest=MANIFEST_FORMAT,
                aasc_run_format=m['source_run']['format'])


def manifest_problems(m):
    """Structural and internal-consistency checks of a recorded manifest (no live objects)."""
    from ..drivers import DRIVERS, driver_ids
    from ...validation import validate_financing
    from .baseline import MANIFEST_FORMAT, MODEL_IMPLIED, baseline_problems
    from .lender import validate_return_settings
    from .mapping import MAPPING_VERSION, mapping_table
    p = []
    if not isinstance(m, dict) or set(m) != set(MANIFEST_KEYS):
        return ['manifest keys differ from the manifest format']
    if m['format'] != MANIFEST_FORMAT or m['label'] != MODEL_IMPLIED:
        p.append('unsupported manifest format or label')
    body = {k: v for k, v in m.items() if k != 'manifest_fingerprint'}
    if sha256(canonical_json(body)) != m['manifest_fingerprint']:
        p.append('the stored manifest does not match its fingerprint')
    B = m['baseline']
    bp = baseline_problems(B)
    if bp:
        return p + ['recorded baseline: ' + x for x in bp]
    if baseline_fingerprint(B) != m['baseline_fingerprint']:
        p.append('the stored baseline does not match its fingerprint')
    if m['deal_id'] != B['deal_id']:
        p.append('manifest deal differs from the baseline deal')
    sr = m['source_run']
    if not isinstance(sr, dict) or type(sr.get('n_paths')) is not int or sr['n_paths'] < 1:
        return p + ['source_run.n_paths must be a whole number >= 1']
    H = B['horizon_years']
    if sr.get('periods') != list(range(1, H + 1)):
        p.append('source run periods are not the baseline periods 1..H')
    if (sr.get('forecast_version'), sr.get('forecast_fingerprint')) != \
            (B['forecast_version'], B['forecast_fingerprint']):
        p.append('source run forecast differs from the baseline forecast (strict policy)')
    if m['versions'] != _expected_versions(m):
        p.append('record produced under different methodology / format versions: '
                 f'{m["versions"]} (re-evaluate under the current versions)')
    try:
        if validate_return_settings(m['settings']) != m['settings']:
            p.append('recorded settings are not in validated canonical form')
    except AascCreditError as exc:
        p.append(f'recorded settings invalid: {exc}')
    order = sr.get('driver_order') or []
    fixed = sr.get('fixed_drivers') or []
    if not all(d in DRIVERS for d in list(order) + list(fixed)):
        return p + ['source run names unknown drivers']
    selected = list(order) + list(fixed)
    want = dict(version=MAPPING_VERSION, table=mapping_table(),
                stochastic=[d for d in order if DRIVERS[d]['engine_key']],
                fixed=[d for d in fixed if DRIVERS[d]['engine_key']],
                unselected_deterministic=[d for d in driver_ids('canonical')
                                          if d not in selected],
                excluded_from_run=[d for d in selected if DRIVERS[d]['engine_key'] is None])
    if m['mapping'] != want:
        p.append('the recorded mapping split is not the one implied by the source run')
    try:
        validate_financing(m['financing'], H)
    except Exception as exc:                            # noqa: BLE001 - reported
        p.append(f'recorded financing invalid: {exc}')
    c = m['contract']
    if not isinstance(c, dict) or not all(isinstance(c.get(k), str) for k in (
            'contract_id', 'version_fingerprint', 'terms_fingerprint', 'evaluation_scope')):
        p.append('recorded contract trace incomplete')
    return p


def _stochastic_inputs(paths, m):
    """Per-path mapped inputs from the recorded stochastic inputs and the recorded baseline."""
    from .mapping import MAPPING
    B = m['baseline']
    H = B['horizon_years']
    stoch = m['mapping']['stochastic']
    n = m['source_run']['n_paths']
    if not isinstance(paths, list) or len(paths) != n:
        _fail(f'the record must hold exactly the {n} paths of the source run in order')
    out = []
    for k, e in enumerate(paths):
        if not isinstance(e, dict) or not isinstance(e.get('stochastic_inputs'), dict):
            _fail(f'path {k}: malformed entry')
        si = e['stochastic_inputs']
        if sorted(si) != sorted(stoch):
            _fail(f'path {k}: stochastic inputs are not exactly the mapped stochastic drivers')
        for d in stoch:
            v = si[d]
            if not isinstance(v, list) or len(v) != H or any(
                    not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x)
                    for x in v):
                _fail(f'path {k}: {d} must list {H} finite numbers')
        ops = {d: list(B['operating'][d]) for d in MAPPING}
        ops.update({d: list(si[d]) for d in stoch})
        out.append(ops)
    return out


def _first_difference(a, b, where=''):
    if type(a) is not type(b):
        return where or '/'
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return f'{where}/{k}'
            d = _first_difference(a[k], b[k], f'{where}/{k}')
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f'{where} (length)'
        for i, (x, y) in enumerate(zip(a, b)):
            d = _first_difference(x, y, f'{where}/{i}')
            if d:
                return d
        return None
    return None if a == b else where


def restore_record(text):
    """Restore an exported record as HISTORICAL after full validation and replay (module doc).
    Any malformed, inconsistent or non-reproducing document gives AascCreditError."""
    try:
        return _restore(text)
    except AascCreditError:
        raise
    except Exception as exc:                            # noqa: BLE001 - boundary
        raise AascCreditError(f'malformed evaluation record ({type(exc).__name__}: {exc})') \
            from None


def _restore(text):
    from ... import forecast
    from .evaluate import execute
    from .mapping import MAPPING
    if not isinstance(text, (str, bytes)):
        _fail('an evaluation record must be JSON text')
    doc = json.loads(text)
    if not isinstance(doc, dict) or set(doc) != set(RECORD_KEYS) | {'evaluation_id'}:
        _fail('not an AASC evaluation record (keys differ)')
    if doc['format'] != RECORD_FORMAT:
        _fail(f'unsupported record format {doc["format"]!r} (current {RECORD_FORMAT})')
    content = _strip_origin(doc)
    if content_id(content) != doc['evaluation_id']:
        _fail('the evaluation id does not match the content (changed or corrupted)')
    m = content['manifest']
    probs = manifest_problems(m)
    if probs:
        raise AascCreditError(['inconsistent manifest'] + probs)
    inputs = _stochastic_inputs(content['paths'], m)
    B, fin = m['baseline'], m['financing']
    H = B['horizon_years']
    years = [{MAPPING[d]['engine_input']: B['operating'][d][t] for d in MAPPING}
             for t in range(H)]

    def canonical(doc_, name):
        return forecast(doc_, name)
    paths, validation, results = execute(m, B, fin, lambda k: inputs[k], len(inputs), years,
                                         canonical)
    rebuilt = json.loads(canonical_json(assemble(m, paths, validation, results)))
    if canonical_json(rebuilt) != canonical_json(content):
        where = _first_difference(rebuilt, json.loads(canonical_json(content)))
        _fail(f'the record is not reproduced by replaying its recorded inputs through the '
              f'canonical engine (first difference at {where})')
    return EvaluationRecord(content, 'restored', _TOKEN)


def reproduce(record, run, ledger, baseline, contract_version, acknowledge_unexecuted_covenants=None):
    """Re-run the evaluation from live inputs. Returns (new_record, reproduced: bool)."""
    from ...contracts.adapter import PARTIAL
    from .evaluate import evaluate
    m = record.manifest
    ack = (m['contract']['evaluation_scope'] == PARTIAL and
           bool(m['contract']['unexecuted_covenants'])) \
        if acknowledge_unexecuted_covenants is None else acknowledge_unexecuted_covenants
    s = m['settings']
    settings = dict(terminal_claims=s['terminal_claims'], discount_rate=s['discount_rate'],
                    hurdle_rate=s['hurdle_rate'], risk=s['risk'], parity_audit=s['parity_audit'])
    new = evaluate(run, ledger, baseline, contract_version, settings, ack)
    return new, new.evaluation_id == record.evaluation_id
