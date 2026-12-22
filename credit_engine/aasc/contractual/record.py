"""Immutable AASC contractual evaluation records (AASC-08, attachment 14).

A record holds the evaluation manifest (complete baseline, source AASC run identity, mapping,
contract trace and financing, versions, settings), every path (run path index, mapped-input
fingerprint, the stochastic inputs, the canonical outcome, the lender ledger, yearly lines), the
validation evidence (deterministic reconciliation, same-path parity, mapped path-set
fingerprint), the results, the metric definitions and the refused outputs. The evaluation id is
the SHA-256 of the canonical content: identical inputs give the identical id.

Status. A record produced by ``evaluate`` in this session is 'current' only while its run is
still current (require_current), the forecast is unchanged and the supplied baseline and
contract are the bound ones; otherwise 'historical'. A RESTORED record is always 'historical':
restoring never makes a record current. ``reproduce`` re-runs the evaluation from live inputs
and reports whether it reproduces the stored id (the new record is the current one).

Fingerprints detect accidental change and inconsistent combinations; they do not authenticate
the author and cannot detect a deliberate rewrite with recomputed hashes (restore therefore also
recomputes the results from the stored per-path data and requires equality).
"""
import json

from ...contracts.hashing import canonical_json, sha256
from .baseline import AascCreditError, baseline_fingerprint

RECORD_FORMAT = 'AASC-EVAL-RECORD-1'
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
        'unresolved_terminal_claim, solver_failure',
    npv='sum_t c_t / (1 + d)^t at the explicitly entered rate d',
    net_cash='sum of the undiscounted lender flows; cash multiple = inflows / outflows')


def _strip_origin(doc):
    return {k: doc[k] for k in RECORD_KEYS}


class EvaluationRecord:
    __slots__ = ('_json', '_id', '_origin')

    def __init__(self, content, origin):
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

    def status(self, run, ledger, baseline, contract_version):
        """'current' or 'historical' with reasons (see module doc)."""
        from .. import joint as J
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


def build_record(manifest, paths, validation, results):
    content = dict(format=RECORD_FORMAT, notice=NOTICE, manifest=manifest, paths=paths,
                   validation=validation, results=results, metric_definitions=METRIC_DEFINITIONS)
    return EvaluationRecord(content, 'evaluated')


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
                    irr=p['lender']['irr'], moic=p['lender']['moic']) for p in evaluated]
    return dict(v05_aggregate=aggregate(A),
                returns=return_summary(ledgers, s, z_value(s['risk']['confidence']), det))


def outcome_semantic_problems(content):
    """The canonical fail-closed per-path and per-set outcome checks of the V0.5 OutcomeSet
    (risk.outcome_set._path_problems / _set_problems: amounts, default consistency, EAD /
    recovery / loss reconciliation, facility totals, waterfall allocation) and the lender-ledger
    sums, applied to the stored paths."""
    import math
    from ...risk.outcome_set import _path_problems, _set_problems
    from ...risk.outcomes import outcome_from_record
    from .evaluate import adapter_metadata
    from .lender import CASH_COMPONENTS
    m = content['manifest']
    H = m['baseline']['horizon_years']
    evaluated = [p for p in content['paths'] if p['status'] == 'evaluated']
    outs = [outcome_from_record(p['outcome']) for p in evaluated]
    probs = []
    for o in outs:
        probs += [f'{o.path_id}: {x}' for x in _path_problems(o, H)]
    if outs:
        probs += _set_problems(adapter_metadata(m, False), outs)
    for p in evaluated:
        L = p['lender']
        for t in range(H + 1):
            tot = math.fsum(L['components'][k][t] for k in CASH_COMPONENTS)
            fac = math.fsum(f['flows'][t] for f in L['facilities'].values())
            if abs(tot - L['flows'][t]) > 1e-9 * max(1.0, abs(tot)) or \
                    abs(fac - L['flows'][t]) > 1e-9 * max(1.0, abs(fac)):
                probs.append(f'{p["path_id"]} period {t}: lender flows do not equal their '
                             'components or facilities')
            for fid, f in L['facilities'].items():
                want = f['lender_share'] * f['facility_total_flows'][t]
                if abs(f['flows'][t] - want) > 1e-9 * max(1.0, abs(want)):
                    probs.append(f'{p["path_id"]} {fid} period {t}: lender position is not '
                                 'lender share x facility total')
    return probs


def restore_record(text):
    """Restore an exported record as HISTORICAL. Refuses a malformed document, a changed
    content (evaluation id mismatch) or stored results that the stored per-path data do not
    reproduce."""
    try:
        doc = json.loads(text)
    except (TypeError, json.JSONDecodeError) as exc:
        raise AascCreditError(f'not a JSON evaluation record: {exc}') from None
    if not isinstance(doc, dict) or set(doc) != set(RECORD_KEYS) | {'evaluation_id'}:
        raise AascCreditError('not an AASC evaluation record (keys differ)')
    if doc['format'] != RECORD_FORMAT:
        raise AascCreditError(f'unsupported record format {doc["format"]!r}')
    rec = EvaluationRecord(doc, 'restored')
    if rec.evaluation_id != doc['evaluation_id']:
        raise AascCreditError('the evaluation id does not match the content (changed or '
                              'corrupted)')
    m = doc['manifest']
    if baseline_fingerprint(m['baseline']) != m['baseline_fingerprint']:
        raise AascCreditError('the stored baseline does not match its fingerprint')
    body = {k: v for k, v in m.items() if k != 'manifest_fingerprint'}
    if sha256(canonical_json(body)) != m['manifest_fingerprint']:
        raise AascCreditError('the stored manifest does not match its fingerprint')
    probs = outcome_semantic_problems(doc)
    if probs:
        raise AascCreditError(['stored path outcomes fail the canonical V0.5 semantic checks']
                              + probs[:10])
    res = doc['results']
    if res['status'] == 'complete':
        again = recompute_results(doc)
        if canonical_json(again['v05_aggregate']) != canonical_json(res['credit']['v05_aggregate']) \
                or canonical_json(again['returns']) != canonical_json(res['returns']):
            raise AascCreditError('the stored results are not reproduced by the stored per-path '
                                  'data (inconsistent record)')
    return rec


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
