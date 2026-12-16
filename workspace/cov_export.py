"""Verified covenant exports and saved-analysis extension (CV11 W6).

Nothing is downloaded as a current result unless (1) the covenant run is current, (2) the
document to download has been RE-DERIVED from the verified observations of this very run and
found identical, and (3) the verification record is bound to the run identity (reused while
that identity is unchanged, never across it). A restored file is untrusted input: its inputs
are restored (safe fallback) and its recorded result identities are only compared with the
deterministic re-run; nothing in a file is accepted as a result because it is self-consistent.
Exports never contain raw documents, credentials or provider metadata; source wording is
redacted to length and SHA-256 unless the exporter opts in."""
import copy
import json

from credit_engine.covenants.attribution import CovenantAttributionError, verify_attribution
from credit_engine.covenants.compare import CovenantComparisonError, verify_comparison
from credit_engine.covenants.report import PATH_CSV_SCHEMA, CovenantReportError
from credit_engine.covenants.report_export import (build_report, path_csv, summary_csv,
                                                   verify_path_csv, verify_report_document)
from credit_engine.timing.identity import canonical, fingerprint

from . import WORKSPACE_VERSION, redaction
from . import covenants as cv
from . import cov_engine

COV_RUN_FORMAT = 'WORKSPACE-COVENANT-RUN-1'
COV_STATE_FORMAT = 'WORKSPACE-COVENANTS-1'


class CovExportRefused(RuntimeError):
    pass


def _require(session):
    r = session.cov_run
    if r is None:
        raise CovExportRefused('there is no covenant run to export: run the analysis first')
    status, why = session.cov_result_status()
    if status != 'current':
        raise CovExportRefused(f'the covenant result is STALE ({why}); it is not exported as a '
                               'current result. Run the analysis again.')
    return r


# ------------------------------------------------------------------ verification
def verification(session):
    """The verification record of the CURRENT covenant run, or None."""
    v = getattr(session, 'cov_verified', None)
    r = session.cov_run
    return v if v and r is not None and v['run_key'] == r.key else None


def verify(session, engine=None):
    """Explicit verification: every report, path CSV and the comparison is re-derived from the
    run's verified observations (not read from any cache) and must equal what would be
    downloaded. Reusable while the run identity is unchanged; counted in ``engine.calls``."""
    r = _require(session)
    got = verification(session)
    if got is not None:
        return got
    cfg, cfp = cov_engine.estimator_config(None)
    out = dict(run_key=r.key, estimator=cfp, sides={}, comparison=None, attribution=None)
    problems = []
    for side, d in r.sides.items():
        try:
            rep = build_report(d['obs'], cfg)                      # fresh, not the cached one
            verify_report_document(json.loads(json.dumps(d['report'].to_document())),
                                   d['obs'], cfg)
            if rep.fingerprint != d['report'].fingerprint:
                raise CovenantReportError('the report on screen differs from its re-derivation')
            verify_path_csv(path_csv(d['obs']), d['obs'])
            out['sides'][side] = dict(report=rep.fingerprint,
                                      path_csv=fingerprint(path_csv(d['obs'])))
        except (CovenantReportError, ValueError) as e:
            problems.append(f'package {side}: {e}')
    if r.comparison is not None and 'A' in r.sides and 'B' in r.sides:
        try:
            verify_comparison(json.loads(json.dumps(r.comparison)), r.sides['A']['obs'],
                              r.sides['B']['obs'], cfg)
            out['comparison'] = r.comparison['fingerprint']
        except CovenantComparisonError as e:
            problems.append('comparison: ' + '; '.join(e.problems))
    if problems:
        raise CovExportRefused('verification failed, nothing is exported: ' + ' | '.join(problems))
    if engine is not None:
        engine.calls['export_verification'] += 1
    session.cov_verified = out
    return out


def verify_attribution_now(session, engine=None):
    """Re-derive the attribution on screen from the verified observations (every coalition is
    recomputed: about as expensive as the attribution run) and record the result."""
    r = _require(session)
    att = getattr(session, 'cov_attribution', None)
    if not att or not att.get('doc'):
        raise CovExportRefused('there is no attribution result to verify')
    v = verify(session, engine)
    if v.get('attribution') and v['attribution']['fingerprint'] == fingerprint(att['doc']):
        return v
    a, b = r.sides['A'], r.sides['B']
    try:
        verify_attribution(json.loads(json.dumps(att['doc'])), a['obs'],
                           session.cov.document('A'), a['contract'], att['groups'], None,
                           alternative=b['obs'])
    except CovenantAttributionError as e:
        raise CovExportRefused('attribution verification failed: ' + '; '.join(e.problems))
    if engine is not None:
        engine.calls['attribution_verification'] += 1
    v['attribution'] = dict(fingerprint=fingerprint(att['doc']))
    return v


# ------------------------------------------------------------------ envelope
def scope_block(session):
    r = session.cov_run
    return dict(
        execution_scope='OBSERVATIONAL covenants: measurement, tests, breach episodes, notice, '
                        'grace and cure clocks, contractual event-of-default determination and '
                        'conditional-right eligibility are observed on the verified financial '
                        'paths. No acceleration, draw restriction, pricing step-up, equity cure, '
                        'enforcement or waiver is executed; no financial outcome changes.',
        disclosure=cv.DISCLOSURE, methodology='docs/METHODOLOGY.md section 22 and the covenant '
                                              'risk specification',
        data_origin='synthetic example' if r.synthetic else 'analyst-entered or '
                    'document-derived (synthetic data only in this repository)',
        model_implied_note='Frequencies are model-implied under the stated scenario '
                           'assumptions; they are not calibrated probabilities or credit '
                           'ratings.',
        synthetic_assumptions=r.synthetic)


def envelope(session, include_verification=True):
    r = _require(session)
    cfg, cfp = cov_engine.estimator_config(None)
    return dict(workspace=WORKSPACE_VERSION, format=COV_RUN_FORMAT, run_id=r.key[:16],
                inputs_key=r.key, financial_key=r.financial_key, mode=r.mode,
                result_status='current', identities=r.identities(),
                estimator=dict(config=cfg, fingerprint=cfp), scope=scope_block(session),
                verification=verification(session) if include_verification else None,
                denominators={s: len(d['obs'].records) for s, d in r.sides.items()})


# ------------------------------------------------------------------ package files
def _provenance(session, side, include):
    out = {}
    for cid, m in session.cov.package(side)['meta'].items():
        pv = m.get('provenance')
        if pv:
            q = dict(pv)
            if not include:
                q['wording'] = redaction.maybe(pv.get('wording'), False)
            out[cid] = q
    return out


def package_record(session, side, include=False):
    """Confirmed package (refused unless confirmed) with execution coverage and provenance."""
    cw = session.cov
    rec = cw.export_package(side)
    rec.update(side=side, provenance=_provenance(session, side, include),
               execution_coverage=cv.execution_coverage(cw, side,
                                                        session.cov_run.sides[side]['report']
                                                        .content if session.cov_run
                                                        and side in session.cov_run.sides
                                                        else None),
               privacy=('source wording INCLUDED (opt-in)' if include else
                        'source wording REDACTED: length and SHA-256 only'),
               format='WORKSPACE-COVENANT-PACKAGE-1')
    return _clean(rec)


def _clean(x):
    from .export import scrub
    return scrub(json.loads(json.dumps(x, default=str)))


# ------------------------------------------------------------------ downloads
def files(session, include_excerpts=False, attribution=True):
    """name -> text for every covenant download. Verified first; refused when stale."""
    r = _require(session)
    v = verify(session)
    env = envelope(session)
    out = {}
    for side in r.sides:
        out[f'covenant_package_{side}.json'] = json.dumps(
            package_record(session, side, include_excerpts), indent=1)
        out[f'covenant_report_{side}.json'] = json.dumps(
            _clean(dict(envelope=env, package=side,
                        report=r.sides[side]['report'].to_document())), indent=1)
        out[f'covenant_summary_{side}.csv'] = summary_csv(r.sides[side]['report'])
        out[f'covenant_paths_{side}.csv'] = ('# schema ' + PATH_CSV_SCHEMA + '; run '
                                             + r.key[:16] + '; ' + env['scope']['model_implied_note']
                                             + '\n' + path_csv(r.sides[side]['obs']))
    if r.comparison is not None:
        out['covenant_comparison.json'] = json.dumps(
            _clean(dict(envelope=env, comparison=r.comparison)), indent=1)
    att = getattr(session, 'cov_attribution', None)
    if attribution and att and att.get('doc') and v.get('attribution') and \
            v['attribution']['fingerprint'] == fingerprint(att['doc']):
        out['covenant_attribution.json'] = json.dumps(
            _clean(dict(envelope=env, attribution=att['doc'], groups=att['groups'])), indent=1)
    return out


def bundle(session, include_excerpts=False):
    """Complete covenant bundle (one JSON): envelope, packages, reports, comparison and
    attribution when verified. Every part was verified before being included."""
    f = files(session, include_excerpts)
    r = session.cov_run
    b = dict(format=COV_RUN_FORMAT, envelope=envelope(session),
             packages={s: json.loads(f[f'covenant_package_{s}.json']) for s in r.sides},
             reports={s: json.loads(f[f'covenant_report_{s}.json'])['report'] for s in r.sides},
             comparison=r.comparison,
             attribution=json.loads(f['covenant_attribution.json'])
             if 'covenant_attribution.json' in f else None,
             included_files=sorted(f))
    return _clean(b)


def audit_record(session, path_id):
    """The selected path's covenant observation records (both packages) in the run envelope."""
    r = _require(session)
    out = {}
    for side, d in r.sides.items():
        ids = list(d['obs'].outcome_set.path_ids)
        if str(path_id) not in ids:
            raise CovExportRefused(f'path {path_id} is not in the verified run')
        i = ids.index(str(path_id))
        out[side] = dict(record=d['obs'].records[i].to_document(),
                         financial_outcome=d['obs'].outcome_set.outcomes[i].record())
    return _clean(dict(envelope=envelope(session), path_id=str(path_id), packages=out))


# ------------------------------------------------------------------ saved analysis
def saved_state(session, include_excerpts=False):
    """Covenant section of Save Analysis: package inputs, conventions, notice assumptions
    (with their labelled sources), confirmations, provenance and the covenant simulation
    scope. Results are NOT stored; recorded identities allow reproduction to be checked."""
    st = session.cov.state()
    for p in st['packages'].values():
        for m in p['meta'].values():
            pv = m.get('provenance')
            if pv and not include_excerpts:
                pv['wording'] = redaction.maybe(pv.get('wording'), False)
    ident = None
    if session.cov_run is not None and session.cov_result_status()[0] == 'current':
        ident = session.cov_run.identities()
    return _clean(dict(format=COV_STATE_FORMAT, schema=2, state=st,
                       excluded=bool(session.cov_excluded),
                       confirmations={s: session.cov.packages[s]['confirmation']
                                      for s in cv.SIDES},
                       recorded_identities=ident,
                       note='Inputs only. Restoring recreates the unconfirmed-until-verified '
                            'inputs; results are reproduced by running again and are accepted '
                            'only if the re-derived identities equal the recorded ones.'))


def restore_state(session, saved):
    """Restore covenant inputs (safe fallback: inputs only). Confirmations are kept only if
    each package digest recomputes to the recorded one (a changed package is unconfirmed)."""
    if saved is None:
        return dict(restored=False, reason='no covenant section in the file (older bundle): '
                                           'covenant packages are empty and unconfirmed')
    if not isinstance(saved, dict) or saved.get('format') != COV_STATE_FORMAT:
        raise ValueError('covenant section not recognised')
    new = cv.CovenantWorkspace()
    try:
        new.restore(copy.deepcopy(saved['state']))
    except (KeyError, TypeError, AttributeError) as e:
        raise ValueError(f'covenant section incomplete or invalid: {type(e).__name__}: {e}')
    notes = []
    for side in cv.SIDES:
        c = new.packages[side].get('confirmation')
        if c and c.get('digest') != new.digest(side):
            new.packages[side]['confirmation'] = None
            notes.append(f'package {side}: its content does not match the recorded '
                         'confirmation; confirmation withdrawn')
    session.cov = new
    session.cov_excluded = bool(saved.get('excluded'))
    session.reset_covenant_results()
    session.cov_verified = None
    session.cov_recorded_identities = saved.get('recorded_identities')
    return dict(restored=True, notes=notes)


def reproduction(session):
    """Compare the freshly derived identities with those recorded in the restored file."""
    rec = getattr(session, 'cov_recorded_identities', None)
    r = session.cov_run
    if not rec:
        return dict(status='no_record', detail='the file recorded no covenant result identities')
    if r is None or session.cov_result_status()[0] != 'current':
        return dict(status='not_run', detail='run the analysis to re-derive the results')
    cur = r.identities()
    diff = [k for k in ('key', 'financial_key', 'mode') if cur.get(k) != rec.get(k)]
    for s, d in (cur.get('sides') or {}).items():
        want = (rec.get('sides') or {}).get(s)
        if not want or want != d:
            diff.append(f'package {s}')
    if cur.get('comparison') != rec.get('comparison'):
        diff.append('comparison')
    return dict(status='reproduced' if not diff else 'differs', differences=diff,
                detail='every recorded identity equals its re-derivation' if not diff else
                'the re-derived results differ from the recorded identities in: '
                + ', '.join(diff))


__all__ = ['COV_RUN_FORMAT', 'COV_STATE_FORMAT', 'CovExportRefused', 'audit_record', 'bundle',
           'envelope', 'files', 'package_record', 'reproduction', 'restore_state',
           'saved_state', 'scope_block', 'verification', 'verify', 'verify_attribution_now']
