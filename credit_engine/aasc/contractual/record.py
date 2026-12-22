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
_TOKEN = object()           # internal: only _issue and restore_record construct records
_ISSUED = set()             # evaluation ids issued by evaluate() in this process (AASC-IV-R07)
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

    @property
    def provenance(self):
        """What the record's authority rests on (AASC-IV-R07)."""
        if self._origin == 'restored':
            return dict(origin='restored', replayed=True, live_source_run='unverified',
                        approvals='unverified', contract_gate='unverified',
                        note='validated structurally and by deterministic replay of the recorded '
                             'inputs; the live source run, approvals and contract-gate execution '
                             'are not verifiable without the live objects (use reproduce); not '
                             'authentication')
        return dict(origin='evaluated', replayed=False,
                    live_source_run='verified at evaluation' if _is_issued(self) else 'unverified',
                    approvals='verified at evaluation' if _is_issued(self) else 'unverified',
                    contract_gate='verified at evaluation' if _is_issued(self) else 'unverified',
                    note='issued by evaluate() in this process' if _is_issued(self) else
                         'not issued by evaluate() in this process')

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
            reasons.append('restored record: restoring never makes a record current; its live '
                           'provenance (source run values and approvals, anchor and dependence '
                           'ledgers, contract-gate execution) is unverified; re-run the evaluation '
                           '(reproduce) to obtain a current record')
        elif not _is_issued(self):
            reasons.append('record was not issued by evaluate() in this process')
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


def _issue(manifest, paths, validation, results):
    """INTERNAL to evaluate(): the only path to an 'evaluated' record, called after every gate,
    the reconciliation, the parity audit and the publication re-validation have passed. There is
    deliberately no public builder (AASC-IV-R07); the issued id is registered so that status and
    comparison authority recognise only records actually issued by evaluate()."""
    rec = EvaluationRecord(assemble(manifest, paths, validation, results), 'evaluated', _TOKEN)
    _ISSUED.add(rec.evaluation_id)
    return rec


def _is_issued(rec):
    return rec.origin == 'evaluated' and rec.evaluation_id in _ISSUED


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


SOURCE_RUN_KEYS = ('anchor_event_count', 'approval_seq', 'approved_record_fingerprint',
                   'dependence_event_count', 'dependence_spec_fingerprint', 'driver_order',
                   'fixed_drivers', 'forecast_fingerprint', 'forecast_version', 'format', 'kind',
                   'marginal_calibrations', 'n_paths', 'path_digest', 'periods', 'persistence',
                   'run_id', 'seed')
CALIBRATION_KEYS = ('anchor_seq', 'calibration_fingerprint', 'deterministic', 'driver_id',
                    'method', 'period_index')
APPROVAL_KEYS = ('action', 'by', 'record_fingerprint', 'recorded_at', 'seq')
TRACE_KEYS = ('acknowledged_dependencies', 'acknowledgements', 'contract_id',
              'contract_schema_version', 'contract_version', 'economic_inputs_fingerprint',
              'engine_model_version', 'evaluation_scope', 'mode', 'provenance_fingerprint',
              'resolved_dependencies', 'scope_limitations', 'terms_fingerprint',
              'unexecuted_covenants', 'version_fingerprint')


def _hex64(x):
    return isinstance(x, str) and len(x) == 64 and all(ch in '0123456789abcdef' for ch in x)


def _int(x, lo=None, hi=None):
    return type(x) is int and (lo is None or x >= lo) and (hi is None or x <= hi)


def provenance_problems(m):
    """Structural provenance claims that can be checked WITHOUT live objects (AASC-IV-R07): the
    exact source-run layout, an APPROVED run of the current run format inside the generation
    limits, a unique selected-driver layout, exactly one governing calibration per selected
    driver and period, approval identities consistent with the source run, and a contract trace
    produced by the AASC contractual evaluation with a consistent scope. An internally
    contradictory claim is refused even when the replay would reproduce the content."""
    from .. import dependence as D
    from .. import joint as J
    from ... import MODEL_VERSION
    from ...contracts.adapter import COMPLETE, PARTIAL
    from ..drivers import DRIVERS
    p = []
    sr = m['source_run']
    if not isinstance(sr, dict) or set(sr) != set(SOURCE_RUN_KEYS):
        return ['source_run keys differ from the recorded source-run layout']
    if sr['kind'] != 'approved':
        p.append(f'source run kind {sr["kind"]!r}: only APPROVED runs can enter the contractual '
                 'engine (illustrative and independence runs never can)')
    if sr['format'] != J.RUN_FORMAT:
        p.append(f'source run format {sr["format"]!r} is not the current run format '
                 f'{J.RUN_FORMAT}')
    for k in ('run_id', 'path_digest', 'dependence_spec_fingerprint',
              'approved_record_fingerprint', 'forecast_fingerprint'):
        if not _hex64(sr[k]):
            p.append(f'source_run.{k} is not a SHA-256 hex digest')
    if not _int(sr['seed'], 0, 2 ** 63 - 1):
        p.append('source_run.seed must be a whole number in [0, 2^63)')
    if not _int(sr['n_paths'], 2, D.MAX_PATHS):
        p.append(f'source_run.n_paths must be a whole number in [2, {D.MAX_PATHS}]')
    order, fixed = sr['driver_order'], sr['fixed_drivers']
    if not isinstance(order, list) or not isinstance(fixed, list) or not order or \
            len(set(order)) != len(order) or len(set(fixed)) != len(fixed) or \
            set(order) & set(fixed) or not all(d in DRIVERS for d in order + fixed):
        return p + ['source run driver layout must be unique known stochastic and fixed drivers '
                    '(disjoint, at least one stochastic)']
    if any(DRIVERS[d]['classification'] == 'derived' for d in order + fixed):
        p.append('derived outputs cannot be run drivers')
    periods = sr['periods']
    if _int(sr['n_paths']) and isinstance(periods, list) and \
            sr['n_paths'] * len(periods) * len(order + fixed) > D.MAX_CELLS:
        p.append(f'paths x periods x drivers exceeds the run memory limit {D.MAX_CELLS}')
    if not _int(sr['anchor_event_count'], 1) or not _int(sr['dependence_event_count'], 1) or \
            not _int(sr['approval_seq'], 1) or \
            (_int(sr['approval_seq']) and _int(sr['dependence_event_count']) and
             sr['approval_seq'] > sr['dependence_event_count']):
        p.append('source run event counts and approval sequence are inconsistent')
    cals = sr['marginal_calibrations']
    want = [(d, t) for d in order + fixed for t in (periods if isinstance(periods, list) else [])]
    if not isinstance(cals, list) or any(not isinstance(c, dict) or set(c) != set(CALIBRATION_KEYS)
                                         for c in cals):
        p.append('marginal calibrations malformed')
    else:
        got = [(c['driver_id'], c['period_index']) for c in cals]
        if sorted(got) != sorted(want) or len(set(got)) != len(got):
            p.append('marginal calibrations must name exactly one governing calibration per '
                     'selected driver and period')
        for c in cals:
            if not _int(c['anchor_seq'], 1) or (_int(sr['anchor_event_count']) and
                                                c['anchor_seq'] > sr['anchor_event_count']):
                p.append(f'calibration {c["driver_id"]} period {c["period_index"]}: anchor event '
                         'outside the recorded anchor ledger prefix')
            if c['deterministic'] is not (c['driver_id'] in fixed):
                p.append(f'calibration {c["driver_id"]}: deterministic flag contradicts the '
                         'fixed-driver layout')
            if not _hex64(c['calibration_fingerprint']) or not isinstance(c['method'], str):
                p.append(f'calibration {c["driver_id"]}: identity malformed')
    if not isinstance(sr['persistence'], dict) or set(sr['persistence']) != set(J.PERSISTENCE_KEYS):
        p.append('source run persistence malformed')
    ap = m['approvals']
    dep = ap.get('dependence') if isinstance(ap, dict) else None
    if not isinstance(ap, dict) or set(ap) != {'dependence', 'marginals'} or \
            not isinstance(dep, dict) or set(dep) != set(APPROVAL_KEYS):
        p.append('approval identities malformed')
    else:
        if dep['action'] != 'approved' or dep['seq'] != sr['approval_seq'] or \
                dep['record_fingerprint'] != sr['approved_record_fingerprint'] or \
                not isinstance(dep['by'], str) or not dep['by'].strip():
            p.append('the dependence approval identity contradicts the source run')
        if isinstance(cals, list) and all(isinstance(c, dict) for c in cals) and \
                ap['marginals'] != [dict(driver_id=c.get('driver_id'),
                                         period_index=c.get('period_index'),
                                         anchor_seq=c.get('anchor_seq')) for c in cals]:
            p.append('marginal approval identities contradict the source run calibrations')
    c = m['contract']
    if not isinstance(c, dict) or set(c) != set(TRACE_KEYS):
        return p + ['contract trace keys differ from the AASC evaluation trace layout']
    if c['mode'] != 'aasc_contractual_evaluation':
        p.append('the contract trace was not produced by the AASC contractual evaluation')
    if c['economic_inputs_fingerprint'] != m['baseline_fingerprint']:
        p.append('the contract trace is not bound to the recorded baseline')
    if c['engine_model_version'] != MODEL_VERSION:
        p.append('the contract trace names a different engine version')
    if c['evaluation_scope'] not in (COMPLETE, PARTIAL):
        p.append(f'unknown evaluation scope {c["evaluation_scope"]!r}')
    acks = c['acknowledgements']
    if not isinstance(acks, dict) or set(acks) != {'dependencies', 'unexecuted_covenants'} or \
            acks['dependencies'] is not False or type(acks['unexecuted_covenants']) is not bool:
        p.append('contract acknowledgements malformed (economic dependencies are never '
                 'acknowledged)')
    elif c['unexecuted_covenants'] and not acks['unexecuted_covenants']:
        p.append('unexecuted covenants without the required acknowledgement')
    if c['acknowledged_dependencies'] or c['resolved_dependencies']:
        p.append('contracts with economic dependencies cannot be evaluated here')
    if c['evaluation_scope'] == PARTIAL and not c['unexecuted_covenants']:
        p.append('a partial scope must name the unexecuted covenants')
    if not _int(c['contract_version'], 1) or not all(
            _hex64(c[k]) for k in ('terms_fingerprint', 'version_fingerprint',
                                   'provenance_fingerprint')):
        p.append('contract identity malformed')
    return p


def _expected_versions(m):
    from .. import joint as J
    from ... import MODEL_VERSION
    from ...risk.decisions import RISK_METHODOLOGY_VERSION
    from .baseline import BASELINE_FORMAT, MANIFEST_FORMAT
    from .lender import LENDER_METHODOLOGY_VERSION
    from .mapping import MAPPING_VERSION
    return dict(engine_model=MODEL_VERSION, risk_methodology=RISK_METHODOLOGY_VERSION,
                baseline=BASELINE_FORMAT, mapping=MAPPING_VERSION,
                lender=LENDER_METHODOLOGY_VERSION, manifest=MANIFEST_FORMAT,
                aasc_run_format=J.RUN_FORMAT)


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
    return p + provenance_problems(m)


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
