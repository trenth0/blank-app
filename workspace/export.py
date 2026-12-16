"""Export and reproducibility (JSON and CSV): privacy-safe, scope-labelled, run-bound.

Two bundle kinds:

* ``analysis_bundle``  the CURRENT inputs, reviewed document records and approvals, no
  results (Save Analysis). Restoring it reproduces the session and its identity.
* ``run_bundle``       the immutable snapshot of ONE run: the inputs, document records and
  approvals AS THEY WERE when it ran, the workspace coverage envelope and the backend
  reports. A run whose inputs have since changed is STALE and is refused (never exported as
  current, never mixed with newer inputs).

Every download carries the run-level envelope (workspace scope = executed financing
provisions only, result status, data origin, run identity). Privacy defaults: no raw
document bytes or text, no credentials, no provider metadata; the quoted source excerpts and
information-only clause text are replaced by a placeholder that keeps length and SHA-256,
unless the exporter explicitly opts in. Restoring verifies the identity of what is loaded
and replaces the whole session atomically.
"""
import copy
import csv
import io
import json
import math
import re

from credit_engine.timing.identity import fingerprint

from . import WORKSPACE_VERSION, deals, redaction, service
from . import forecast as fc
from . import simulation as sim

SECRET_HINTS = ('api_key', 'apikey', 'secret', 'token', 'password', 'authorization',
                'credential')
RUN_FORMAT = 'WORKSPACE-RUN-2'
ANALYSIS_FORMAT = 'WORKSPACE-ANALYSIS-1'


class ExportRefused(RuntimeError):
    pass


def scrub(obj):
    """Remove any credential-like key (defence in depth: none should be present)."""
    if isinstance(obj, dict):
        return {k: scrub(v) for k, v in obj.items()
                if not any(h in str(k).lower() for h in SECRET_HINTS)}
    if isinstance(obj, (list, tuple)):
        return [scrub(v) for v in obj]
    return obj


def _jsonable(x):
    return json.loads(json.dumps(x, default=str))


def privacy_block(include_excerpts):
    return dict(
        included=['structured term values', 'document name, type, size and SHA-256',
                  'exact source locations', 'reviewed states, analyst names',
                  'borrower name and closing date (needed to verify the pairing)'],
        excluded=['raw document bytes and full document text', 'credentials and provider '
                  'metadata', 'live-extraction request/response bodies'],
        source_excerpts_and_clause_text='INCLUDED (opt-in)' if include_excerpts else
        'REDACTED: length and SHA-256 only')


# ------------------------------------------------------------------ redaction
def _redact_provision(p, include):
    q = dict(p)
    if not include:
        q['original_text'] = redaction.maybe(p['original_text'], False)
        if p['support'] == 'information_only' and p['scope'] != 'deal':
            q['value'] = redaction.maybe(p['value'], False)
            q['proposed_value'] = redaction.maybe(p['proposed_value'], False)
    return q


def _redact_deal(d, include):
    d = copy.deepcopy(d)
    if not include:
        for x in d.get('information_only') or []:
            for k in ('text', 'value'):
                if isinstance(x.get(k), str):
                    x[k] = redaction.maybe(x[k], False)
    return d


def _redact_unrecognized(items, include):
    """Lines the parser did not interpret are literal source text. By default only the
    location, length, hash and a numeric-line flag travel (the flag, not the marker, drives
    the uninterpreted-number count after a restore)."""
    out = []
    for u in items or []:
        t = u.get('text') if isinstance(u.get('text'), str) else ''
        flag = u.get('has_digit', bool(re.search(r'\d', t)))
        out.append(dict(u, text=redaction.maybe(t, include), has_digit=flag,
                        characters=redaction.length(t), sha256=redaction.ref(t)))
    return out


def redact_documents(docs, include):
    out = copy.deepcopy(docs or {})
    for rec in out.values():
        rec['provisions'] = [_redact_provision(p, include) for p in rec['provisions']]
        rec['unrecognized'] = _redact_unrecognized(rec.get('unrecognized'), include)
        if not include:                       # reasons from live validation may quote text
            rec['rejected'] = [dict(r, reasons=[redaction.maybe(x, False)
                                                for x in (r.get('reasons') or [])])
                               for r in rec.get('rejected') or []]
            if rec.get('method') != 'offline_deterministic':
                for p in rec['provisions']:
                    p['ambiguity'] = redaction.maybe(p.get('ambiguity'), False)
        if rec.get('applied'):
            rec['applied']['mapped_deal'] = _redact_deal(rec['applied']['mapped_deal'], include)
    return out


def redact_inputs(inputs, include):
    i = copy.deepcopy(inputs)
    i['deal_a'] = _redact_deal(i['deal_a'], include)
    i['deal_b'] = _redact_deal(i['deal_b'], include)
    return i


# ------------------------------------------------------------------ envelope
def _completeness(run):
    from . import report
    return report.completeness(run)


def envelope(session, run=None):
    """The run-level identity and scope that every download carries."""
    r = run or session.run
    if r is None:
        raise ExportRefused('there is no run to export')
    status, why = session.result_status() if run is None else ('current', '')
    cov = r.coverage
    return dict(workspace=WORKSPACE_VERSION, run_id=r.key[:16], inputs_key=r.key,
                result_status=status, stale_reason=why or None,
                scope=cov['scope'], scope_statement=cov['statement'],
                comparison_label=cov['comparison_label'], data_origin=cov['data_origin'],
                synthetic_data_only=cov['synthetic_data_only'],
                omitted_provisions=cov['omitted_count'],
                omitted_acknowledged=cov['omitted_acknowledged'],
                created=r.created, result_completeness=_completeness(r))


def _require_current(session):
    if session.run is None:
        raise ExportRefused('there is no run to export: run the analysis first')
    status, why = session.result_status()
    if status != 'current':
        raise ExportRefused(f'the result is STALE ({why}); it is not exported as a current '
                            'result. Run the analysis again.')


# ------------------------------------------------------------------ bundles
def analysis_bundle(session, include_excerpts=False):
    """Save Analysis: current inputs, reviewed documents and approvals (no results)."""
    docs = redact_documents(session.document_state(), include_excerpts)
    b = dict(format=ANALYSIS_FORMAT, workspace=WORKSPACE_VERSION,
             input_mode=session.input_mode,
             data_origin=service.DATA_ORIGIN[session.input_mode],
             scope_statement=service.EXECUTED_ONLY,
             privacy=privacy_block(include_excerpts),
             inputs=redact_inputs(session.snapshot(), include_excerpts), documents=docs,
             integrity=dict(inputs_key=session.current_key()),
             covenants=_covenant_section(session, include_excerpts),
             note='Inputs only. Results are not stored: restore, then run the analysis again '
                  '(deterministic: the same inputs reproduce the same identities).')
    return scrub(_jsonable(b))


def _covenant_section(session, include):
    from . import cov_export
    return cov_export.saved_state(session, include)


def run_bundle(session, attribution=None, audits=None, include_excerpts=False):
    """Download Report (JSON): the immutable snapshot of the CURRENT run."""
    _require_current(session)
    r = session.run
    p = r.prepared
    b = dict(format=RUN_FORMAT, workspace=WORKSPACE_VERSION, envelope=envelope(session),
             coverage=r.coverage, privacy=privacy_block(include_excerpts),
             input_mode=r.binding['input_mode'], binding=r.binding,
             inputs=redact_inputs(r.inputs, include_excerpts),
             documents=redact_documents(r.documents, include_excerpts),
             integrity=dict(inputs_key=r.key), identities=r.identities(),
             contracts=dict(deal_a=p.version_a.document(), deal_b=p.version_b.document(),
                            timing_a=p.timing_a.document(), timing_b=p.timing_b.document(),
                            change_groups=[dict(id=g.id, label=g.label,
                                                documentation=g.documentation,
                                                changes=[repr(c) for c in g.changes])
                                           for g in p.alt['groups']]),
             risk=dict(deal_a=r.risk_a, deal_b=r.risk_b),
             comparison=r.comparison, comparison_refusal=r.comparison_refusal)
    if attribution is not None:
        b['attribution'] = attribution_record(session, attribution)
    if audits:
        b['path_audits'] = {str(k): v for k, v in audits.items()}
    return scrub(_jsonable(b))


def attribution_record(session, attribution):
    """The backend attribution result, UNCHANGED, inside the run envelope and the
    executed-terms-only label."""
    _require_current(session)
    return dict(envelope=envelope(session), coverage=session.run.coverage,
                attribution_label='attribution of differences in EXECUTED financing '
                                  'provisions only',
                result=attribution)


def audit_record(session, audit):
    """JSON-able single-path audit (both deals) inside the run envelope."""
    _require_current(session)
    out = {}
    for side, a in audit.items():
        r = a['result']
        out[side] = dict(path_id=a['path_id'], outcome=a['outcome'].record(),
                         lender_ledger=[list(x) for x in (a['lender_ledger'] or [])],
                         ledger=[dict(x) for x in r.ledger] if r is not None else None,
                         events=[dict(e) for e in r.events] if r is not None else None,
                         default=r.default if r is not None else None,
                         result_fingerprint=r.fingerprint if r is not None else None)
    return scrub(_jsonable(dict(envelope=envelope(session), coverage=session.run.coverage,
                                audit=out)))


# ------------------------------------------------------------------ restore
def _check_applied(side, rec, ap):
    """A restored applied mapping must agree with its own records: the mapped deal matches
    its recorded identity, belongs to the recorded document, and, while the reviewed
    provisions are unchanged since the mapping, is exactly what the mapping rules derive
    from them (so omitted provisions cannot be edited out of the file)."""
    from .extraction import mapping
    why = None
    if ap.get('document_sha256') != rec['document']['sha256']:
        why = 'the applied mapping belongs to a different document'
    elif fingerprint(deals.identity_view(ap['mapped_deal'])) != ap.get('mapped_deal_digest'):
        why = 'the mapped deal does not match its recorded identity'
    elif mapping.provisions_digest(rec['provisions']) == ap.get('provisions_digest'):
        d, _ = mapping.to_deal(rec['provisions'], ap['mapped_deal']['deal_id'],
                               ap['mapped_deal']['name'], ap['mapped_deal']['source'])
        if fingerprint(deals.identity_view(d)) != ap['mapped_deal_digest']:
            why = 'the mapped deal is not what the reviewed provisions produce'
    if why:
        raise ValueError(f'document {side}: {why}')


def restore_inputs(session, bundle):
    """Replace the WHOLE session with the bundle's content, atomically: everything is
    validated and its identity is recomputed first; on any problem the session is left
    untouched. Previous documents, paths and results are always discarded."""
    from .extraction import schema
    from .state import WorkspaceSession
    if not isinstance(bundle, dict) or bundle.get('format') not in (RUN_FORMAT,
                                                                    ANALYSIS_FORMAT):
        raise ValueError('not a workspace analysis or run file (format not recognised)')
    try:
        i = copy.deepcopy(bundle['inputs'])
        deals.check_deal_shape(i['deal_a'])
        deals.check_deal_shape(i['deal_b'])
        fc.missing_fields(i['forecast'])
        sim.validate(i['settings'])
        new = WorkspaceSession()
        new.forecast, new.deal_a, new.deal_b = i['forecast'], i['deal_a'], i['deal_b']
        new.settings, new.conventions = i['settings'], i['conventions']
        new.resolutions, new.acknowledgements = i['resolutions'], i['acknowledgements']
        new.forecast_confirmation = i.get('forecast_confirmation')
        new.timing_acceptance = i.get('timing_acceptance') or {}
        new.input_mode = bundle['input_mode']
        if new.input_mode not in ('synthetic_example', 'document', 'manual'):
            raise ValueError(f'unknown input mode {new.input_mode!r}')
        new._reset_documents_keep_approvals()
        for side, rec in (bundle.get('documents') or {}).items():
            if side not in ('A', 'B'):
                raise ValueError(f'unknown document side {side!r}')
            bad = [x for p in rec['provisions'] for x in schema.validate(p)]
            if bad:
                raise ValueError('document records are invalid: ' + '; '.join(bad[:3]))
            new.documents[side] = dict(
                side=side, document_meta=rec['document'], method=rec['method'],
                provider=rec['provider'], provisions=rec['provisions'], error=rec['error'],
                rejected=rec['rejected'], omitted=rec.get('omitted', []),
                unrecognized=rec.get('unrecognized', []),
                mapping_report=rec.get('mapping_report'))
            if rec.get('applied'):
                _check_applied(side, rec, rec['applied'])
                new.applied[side] = rec['applied']
            if rec.get('rejected_ack'):
                new.rejected_ack[side] = rec['rejected_ack']
        stored = bundle['integrity']['inputs_key']
        from . import cov_export
        cov_note = cov_export.restore_state(new, bundle.get('covenants'))
    except (KeyError, TypeError, AttributeError, deals.DealError, sim.SimulationError) as e:
        raise ValueError(f'the file is incomplete or invalid: {type(e).__name__}: {e}') from None
    if new.current_key() != stored:
        raise ValueError('integrity check failed: the restored inputs do not reproduce the '
                         'identity recorded in the file (edited or corrupted); nothing was '
                         'restored')
    session.__dict__.clear()
    session.__dict__.update(new.__dict__)
    session.restore_notes = cov_note
    return session


# ------------------------------------------------------------------ CSV
def safe_cell(x):
    """Untrusted text must not execute as a spreadsheet formula; numbers (including
    negatives) are untouched."""
    if isinstance(x, str) and x[:1] in ('=', '+', '-', '@', '\t', '\r'):
        try:
            if math.isfinite(float(x)):
                return x
        except ValueError:
            pass
        return "'" + x
    return x


def _csv(rows, fields, env):
    buf = io.StringIO()
    keys = ['workspace', 'run_id', 'result_status', 'scope', 'data_origin']
    w = csv.DictWriter(buf, fieldnames=keys + fields, extrasaction='ignore')
    w.writeheader()
    head = dict(workspace=env['workspace'], run_id=env['run_id'],
                result_status=env['result_status'],
                scope='executed financing provisions only (not covenants, cures or draw '
                      'conditions)', data_origin=env['data_origin'])
    for r in rows:
        w.writerow({k: safe_cell(v) for k, v in {**head, **r}.items()})
    return buf.getvalue()


def summary_csv(session, rows):
    _require_current(session)
    return _csv(rows, ['metric', 'population', 'unit', 'deal_a', 'deal_b', 'difference',
                       'difference_unit', 'difference_source', 'reason'], envelope(session))


def outcomes_csv(session):
    _require_current(session)
    run = session.run
    rows = []
    for a, b in zip(run.os_a.outcomes, run.os_b.outcomes):
        rows.append(dict(path_id=a.path_id, a_status=a.status, a_default_date=a.default_date,
                         a_default_type=a.default_type, a_borrower_ead=a.borrower_ead,
                         a_claim_loss=a.claim_loss, a_lender_claim_loss=a.lender_claim_loss,
                         a_refusal=a.refusal_reason, b_status=b.status,
                         b_default_date=b.default_date, b_default_type=b.default_type,
                         b_borrower_ead=b.borrower_ead, b_claim_loss=b.claim_loss,
                         b_lender_claim_loss=b.lender_claim_loss, b_refusal=b.refusal_reason))
    return _csv(rows, list(rows[0]) if rows else ['path_id'], envelope(session))
