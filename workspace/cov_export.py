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
from . import cov_compare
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
def _canon(x):
    return json.loads(json.dumps(x, default=str))


def live_manifest(session):
    """Content identities of what WOULD be exported now, computed from the actual objects
    held by the run (never from a claimed fingerprint field): every report document, every
    path CSV, the comparison, the estimator configuration, the execution scope and the
    observation identities. Cheap (hashing, no re-derivation)."""
    r = _require(session)
    _, cfp = cov_engine.estimator_config(None)
    sides = {}
    for side, d in r.sides.items():
        sides[side] = dict(observation=cov_engine._obs_identity(d['obs']),
                           package=d['package'].fingerprint,
                           report=fingerprint(_canon(d['report'].to_document())),
                           paths=fingerprint(path_csv(d['obs'])))
    return dict(run_key=r.key, estimator=cfp, scope=fingerprint(scope_block(session)),
                sides=sides,
                comparison=fingerprint(_canon(r.comparison)) if r.comparison is not None
                else None)


def verification(session):
    """The verification record, only while the CURRENT content still equals the content that
    was verified (a report or comparison modified after verification is not covered)."""
    v = getattr(session, 'cov_verified', None)
    r = session.cov_run
    if not v or r is None or v['manifest']['run_key'] != r.key:
        return None
    if session.cov_result_status()[0] != 'current':
        return None
    return v if live_manifest(session) == v['manifest'] else None


def verify(session, engine=None):
    """Explicit verification: every report, path CSV and the comparison is re-derived from the
    run's verified observations (not read from any cache) and must equal the live content.
    The verified content is stored as an immutable snapshot (serialised text) and the
    downloads are built FROM that snapshot. Reused only while the live content still equals
    the verified manifest; otherwise it is re-derived (and refused if the live content
    differs from its re-derivation). Counted in ``engine.calls``."""
    r = _require(session)
    got = verification(session)
    if got is not None:
        return got
    cfg, cfp = cov_engine.estimator_config(None)
    manifest = live_manifest(session)
    snap = dict(reports={}, summary={}, paths={}, comparison=None)
    problems = []
    for side, d in r.sides.items():
        try:
            rep = build_report(d['obs'], cfg)                      # fresh, not the cached one
            doc = _canon(d['report'].to_document())
            verify_report_document(doc, d['obs'], cfg)
            if canonical(doc) != canonical(_canon(rep.to_document())):
                raise CovenantReportError('the report held by the run differs from its '
                                          're-derivation from the verified observations')
            csv = path_csv(d['obs'])
            verify_path_csv(csv, d['obs'])
            snap['reports'][side] = json.dumps(doc, sort_keys=True)
            snap['summary'][side] = summary_csv(rep)
            snap['paths'][side] = csv
        except (CovenantReportError, ValueError) as e:
            problems.append(f'package {side}: {e}')
    if r.comparison is not None and 'A' in r.sides and 'B' in r.sides:
        try:
            cdoc = _canon(r.comparison)
            verify_comparison(cdoc, r.sides['A']['obs'], r.sides['B']['obs'], cfg)
            snap['comparison'] = json.dumps(cdoc, sort_keys=True)
        except CovenantComparisonError as e:
            problems.append('comparison: ' + '; '.join(e.problems))
    if problems:
        raise CovExportRefused('verification failed, nothing is exported: ' + ' | '.join(problems))
    if engine is not None:
        engine.calls['export_verification'] += 1
    out = dict(manifest=manifest, estimator=cfp, snapshot=snap, attribution=None)
    session.cov_verified = out
    return out


def attribution_verified(session, v=None):
    v = v if v is not None else verification(session)
    att = cov_compare.current_attribution(session)
    rec = (v or {}).get('attribution')
    if not v or att is None or not rec:
        return None
    return att if rec['binding'] == att['binding'] and rec['content'] == att['content'] else None


def verify_attribution_now(session, engine=None):
    """Re-derive the CURRENT attribution (bound to this run, the actual verified Package B, the
    current group definitions and its evaluation budget) from the verified observations (every
    coalition is recomputed: about as expensive as the attribution run) and record the result.
    Reused only while the binding and the actual content are unchanged."""
    r = _require(session)
    att = cov_compare.current_attribution(session)
    if att is None or not att.get('doc'):
        raise CovExportRefused('there is no current attribution result to verify (it was never '
                               'calculated for this run and these groups, or it is stale)')
    v = verify(session, engine)
    if attribution_verified(session, v) is not None:
        return v
    a, b = r.sides['A'], r.sides['B']
    try:
        verify_attribution(_canon(att['doc']), a['obs'], session.cov.document('A'),
                           a['contract'], att['groups'], None,
                           max_evaluations=att['max_evaluations'], alternative=b['obs'])
    except CovenantAttributionError as e:
        raise CovExportRefused('attribution verification failed: ' + '; '.join(e.problems))
    if engine is not None:
        engine.calls['attribution_verification'] += 1
    v['attribution'] = dict(binding=att['binding'], content=att['content'],
                            doc=json.dumps(_canon(att['doc']), sort_keys=True),
                            groups=json.dumps(_canon(att['groups']), sort_keys=True))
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
                verification=(verification(session) or {}).get('manifest') if include_verification else None,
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
    """Confirmed package (refused unless confirmed) with provenance and the execution coverage
    of the CURRENT VERIFIED report (never a borrowed or stale one)."""
    cw = session.cov
    v = verify(session)
    rec = cw.export_package(side)
    rep = json.loads(v['snapshot']['reports'][side])['content']
    rec.update(side=side, provenance=_provenance(session, side, include),
               execution_coverage=cv.execution_coverage(cw, side, rep, False),
               privacy=('source wording INCLUDED (opt-in)' if include else
                        'source wording REDACTED: length and SHA-256 only'),
               format='WORKSPACE-COVENANT-PACKAGE-1')
    return _clean(rec)


def _clean(x):
    from .export import scrub
    return scrub(json.loads(json.dumps(x, default=str)))


# ------------------------------------------------------------------ downloads
def files(session, include_excerpts=False, attribution=True):
    """name -> text for every covenant download, built from the immutable verified snapshots
    (WS-CV-R02): content modified after verification can never reach a file, and a result
    that is not current is refused."""
    r = _require(session)
    v = verify(session)
    snap = v['snapshot']
    env = envelope(session)
    out = {}
    for side in r.sides:
        out[f'covenant_package_{side}.json'] = json.dumps(
            package_record(session, side, include_excerpts), indent=1)
        out[f'covenant_report_{side}.json'] = json.dumps(
            _clean(dict(envelope=env, package=side,
                        report=json.loads(snap['reports'][side]))), indent=1)
        out[f'covenant_summary_{side}.csv'] = snap['summary'][side]
        out[f'covenant_paths_{side}.csv'] = ('# schema ' + PATH_CSV_SCHEMA + '; run '
                                             + r.key[:16] + '; ' + env['scope']['model_implied_note']
                                             + '\n' + snap['paths'][side])
    if snap['comparison'] is not None:
        out['covenant_comparison.json'] = json.dumps(
            _clean(dict(envelope=env, comparison=json.loads(snap['comparison']))), indent=1)
    att = attribution_verified(session, v) if attribution else None
    if att is not None:
        out['covenant_attribution.json'] = json.dumps(
            _clean(dict(envelope=env, attribution=json.loads(v['attribution']['doc']),
                        groups=json.loads(v['attribution']['groups']),
                        binding=att['binding'], max_evaluations=att['max_evaluations'])),
            indent=1)
    return out


def bundle(session, include_excerpts=False):
    """Complete covenant bundle (one JSON): envelope, packages, reports, comparison and
    attribution when verified. Every part comes from the verified snapshot."""
    f = files(session, include_excerpts)
    r = session.cov_run
    b = dict(format=COV_RUN_FORMAT, envelope=envelope(session),
             packages={s: json.loads(f[f'covenant_package_{s}.json']) for s in r.sides},
             reports={s: json.loads(f[f'covenant_report_{s}.json'])['report'] for s in r.sides},
             comparison=json.loads(f['covenant_comparison.json'])['comparison']
             if 'covenant_comparison.json' in f else None,
             attribution=json.loads(f['covenant_attribution.json'])
             if 'covenant_attribution.json' in f else None,
             included_files=sorted(f))
    return _clean(b)


def audit_record(session, path_id):
    """The selected path's covenant observation records (both packages) in the run envelope."""
    r = _require(session)
    v = verify(session)                    # bound to the verified content; reused when unchanged
    out = {}
    for side, d in r.sides.items():
        ids = list(d['obs'].outcome_set.path_ids)
        if str(path_id) not in ids:
            raise CovExportRefused(f'path {path_id} is not in the verified run')
        i = ids.index(str(path_id))
        out[side] = dict(record=d['obs'].records[i].to_document(),
                         financial_outcome=d['obs'].outcome_set.outcomes[i].record(),
                         observation=v['manifest']['sides'][side]['observation'])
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


PACKAGE_KEYS = {'label': str, 'covenants': list, 'conventions': dict, 'convention_meta': dict,
                'notice': dict, 'notice_meta': dict, 'info_only': list, 'meta': dict,
                'source': str}


def _structure_problems(state):
    """Structural validation of a restored covenant section (WS-CV-R04). Returns problems;
    anything malformed refuses the whole covenant section (nothing is restored)."""
    out = []
    if not isinstance(state, dict) or not isinstance(state.get('packages'), dict):
        return ['the covenant section has no packages']
    if sorted(state['packages']) != sorted(cv.SIDES):
        return [f'the covenant section must hold exactly the packages {list(cv.SIDES)}']
    if state.get('example') not in (None, 'covenant_comparison'):
        out.append('unknown covenant example marker')
    for side, p in state['packages'].items():
        if not isinstance(p, dict):
            out.append(f'package {side} is not an object')
            continue
        for k, t in PACKAGE_KEYS.items():
            if not isinstance(p.get(k), t):
                out.append(f'package {side}: "{k}" is missing or not a {t.__name__}')
        if out:
            continue
        ids = [c.get('id') if isinstance(c, dict) else None for c in p['covenants']]
        if any(not isinstance(i, str) or not i for i in ids) or len(set(ids)) != len(ids):
            out.append(f'package {side}: covenants need unique non-empty text ids')
        if not isinstance(p['conventions'].get('measurement_basis'), dict):
            out.append(f'package {side}: conventions.measurement_basis must be an object')
        for k in ('notice', 'notice_meta', 'meta'):
            if any(not isinstance(i, str) or not isinstance(v, dict) for i, v in p[k].items()):
                out.append(f'package {side}: "{k}" entries must be objects keyed by text ids')
        if any(not isinstance(x, dict) or not isinstance(x.get('id'), str)
               or not isinstance(x.get('reason'), str) for x in p['info_only']):
            out.append(f'package {side}: information-only entries need an id and a reason')
        c = p.get('confirmation')
        if c is not None and not (isinstance(c, dict) and isinstance(c.get('by'), str)
                                  and c['by'].strip() and isinstance(c.get('digest'), str)):
            out.append(f'package {side}: the confirmation record is malformed')
    return out


def restore_state(session, saved):
    """Restore covenant inputs (safe fallback: inputs only; atomic).

    * a malformed section is refused as a whole and nothing is restored;
    * a confirmation is kept only if the restored package content recomputes to the confirmed
      digest AND its source wording has not been redacted (a redacted source can no longer be
      checked, so the package must be reconfirmed);
    * a kept confirmation is a SELF-CONSISTENT record in the uploaded file, not independently
      authenticated: anyone able to edit the file can write one (disclosed in the result)."""
    if saved is None:
        return dict(restored=False, reason='no covenant section in the file (older bundle): '
                                           'covenant packages are empty and unconfirmed')
    if not isinstance(saved, dict) or saved.get('format') != COV_STATE_FORMAT:
        raise ValueError('covenant section not recognised')
    if saved.get('schema') != 2:
        raise ValueError('covenant section schema is not supported; the covenant packages '
                         'must be entered again')
    problems = _structure_problems(saved.get('state'))
    if problems:
        raise ValueError('covenant section invalid: ' + '; '.join(problems[:4]))
    new = cv.CovenantWorkspace()
    try:
        new.restore(copy.deepcopy(saved['state']))
        for side in cv.SIDES:
            if new.has_covenants(side):
                new.document(side)
            new.digest(side)
    except (KeyError, TypeError, AttributeError, ValueError, cv.CovenantInputError) as e:
        raise ValueError(f'covenant section incomplete or invalid: {type(e).__name__}: {e}')
    notes = []
    top = saved.get('confirmations')
    for side in cv.SIDES:
        c = new.packages[side].get('confirmation')
        if not c:
            continue
        redacted = any(redaction.is_redacted((m.get('provenance') or {}).get('wording'))
                       for m in new.packages[side]['meta'].values() if m.get('provenance'))
        if isinstance(top, dict) and top.get(side) != c:
            new.packages[side]['confirmation'] = None
            notes.append(f'package {side}: the two confirmation records in the file disagree; '
                         'confirmation withdrawn, reconfirm')
        elif redacted:
            new.packages[side]['confirmation'] = None
            notes.append(f'package {side}: its source wording is redacted in the file, so the '
                         'confirmation cannot be checked; reconfirm')
        elif c.get('digest') != new.digest(side):
            new.packages[side]['confirmation'] = None
            notes.append(f'package {side}: its content does not match the recorded '
                         'confirmation; confirmation withdrawn')
    kept = [s for s in cv.SIDES if new.packages[s].get('confirmation')]
    if kept:
        notes.append('confirmations kept for package(s) ' + ', '.join(kept) + ' are the file\'s '
                     'own self-consistent records, NOT independently authenticated')
    session.cov = new
    session.cov_excluded = bool(saved.get('excluded'))
    session.reset_covenant_results()
    session.cov_verified = None
    ident = saved.get('recorded_identities')
    session.cov_recorded_identities = ident if isinstance(ident, dict) else None
    return dict(restored=True, notes=notes, authenticated=False)


def reproduction(session):
    """Compare the freshly derived identities with those recorded in the restored file, over
    the union of the saved and the current package sets (a package present on only one side
    is a difference, not a pass)."""
    rec = getattr(session, 'cov_recorded_identities', None)
    r = session.cov_run
    if not rec:
        return dict(status='no_record', detail='the file recorded no covenant result identities')
    if r is None or session.cov_result_status()[0] != 'current':
        return dict(status='not_run', detail='run the analysis to re-derive the results')
    cur = r.identities()
    diff = [k for k in ('key', 'financial_key', 'mode') if cur.get(k) != rec.get(k)]
    cs, rs = cur.get('sides') or {}, rec.get('sides') or {}
    for s in sorted(set(cs) | set(rs)):
        if s not in rs:
            diff.append(f'package {s} (not in the saved record)')
        elif s not in cs:
            diff.append(f'package {s} (saved, not in the current run)')
        elif cs[s] != rs[s]:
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
