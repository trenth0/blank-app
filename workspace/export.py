"""Export and reproducibility (JSON and CSV), without credentials or raw documents.

A run bundle carries every analyst input, the contract and timing documents, every
backend identity (path sets, grid, contracts, outcome sets, recovery settings) and the
backend reports. ``restore_inputs`` loads a bundle's inputs into a session; re-running
reproduces the same fingerprints (deterministic, tested).
"""
import copy
import csv
import io
import json

from . import WORKSPACE_VERSION

SECRET_HINTS = ('api_key', 'apikey', 'secret', 'token', 'password', 'authorization',
                'credential')
BUNDLE_FORMAT = 'WORKSPACE-RUN-1'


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


def provenance_records(session):
    """Extracted document provenance: document identity (name, type, SHA-256, size),
    extraction method and per-provision source records. Raw document bytes and full text
    are NOT included."""
    out = {}
    for side, rec in (session.documents or {}).items():
        out[side] = dict(document=rec.get('document_meta'), method=rec.get('method'),
                         provisions=rec.get('provisions', []),
                         mapping=rec.get('mapping_report'))
    return out


def run_bundle(session, attribution=None, audits=None):
    r = session.run
    b = dict(format=BUNDLE_FORMAT, workspace=WORKSPACE_VERSION, synthetic_data_only=True,
             inputs=session.snapshot(), input_mode=session.input_mode,
             document_provenance=provenance_records(session))
    if r is not None:
        p = r.prepared
        status, why = session.result_status()
        b.update(result_status=dict(status=status, reason=why), identities=r.identities(),
                 contracts=dict(deal_a=p.version_a.document(), deal_b=p.version_b.document(),
                                timing_a=p.timing_a.document(), timing_b=p.timing_b.document(),
                                change_groups=[dict(id=g.id, label=g.label,
                                                    documentation=g.documentation,
                                                    changes=[repr(c) for c in g.changes])
                                               for g in p.alt['groups']]),
                 risk=dict(deal_a=r.risk_a, deal_b=r.risk_b),
                 comparison=r.comparison, comparison_refusal=r.comparison_refusal)
    if attribution is not None:
        b['attribution'] = attribution
    if audits:
        b['path_audits'] = audits
    return scrub(_jsonable(b))


def restore_inputs(session, bundle):
    if bundle.get('format') != BUNDLE_FORMAT:
        raise ValueError('not a workspace run bundle')
    i = copy.deepcopy(bundle['inputs'])
    session.forecast, session.deal_a, session.deal_b = i['forecast'], i['deal_a'], i['deal_b']
    session.settings, session.conventions = i['settings'], i['conventions']
    session.resolutions, session.acknowledgements = i['resolutions'], i['acknowledgements']
    session.paths = session.run = session.attribution = None
    session.input_mode = bundle.get('input_mode', 'manual')


def _csv(rows, fields):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fields, extrasaction='ignore')
    w.writeheader()
    for r in rows:
        w.writerow(r)
    return buf.getvalue()


def summary_csv(rows):
    return _csv(rows, ['metric', 'population', 'unit', 'deal_a', 'deal_b', 'difference',
                       'difference_unit', 'difference_source', 'reason'])


def outcomes_csv(run):
    rows = []
    for a, b in zip(run.os_a.outcomes, run.os_b.outcomes):
        rows.append(dict(path_id=a.path_id, a_status=a.status, a_default_date=a.default_date,
                         a_default_type=a.default_type, a_borrower_ead=a.borrower_ead,
                         a_claim_loss=a.claim_loss, a_lender_claim_loss=a.lender_claim_loss,
                         a_refusal=a.refusal_reason, b_status=b.status,
                         b_default_date=b.default_date, b_default_type=b.default_type,
                         b_borrower_ead=b.borrower_ead, b_claim_loss=b.claim_loss,
                         b_lender_claim_loss=b.lender_claim_loss, b_refusal=b.refusal_reason))
    return _csv(rows, list(rows[0]) if rows else ['path_id'])


def audit_record(audit):
    """JSON-able single-path audit (both deals)."""
    out = {}
    for side, a in audit.items():
        r = a['result']
        out[side] = dict(path_id=a['path_id'], outcome=a['outcome'].record(),
                         lender_ledger=[list(x) for x in (a['lender_ledger'] or [])],
                         ledger=[dict(x) for x in r.ledger] if r is not None else None,
                         events=[dict(e) for e in r.events] if r is not None else None,
                         default=r.default if r is not None else None,
                         result_fingerprint=r.fingerprint if r is not None else None)
    return scrub(_jsonable(out))
