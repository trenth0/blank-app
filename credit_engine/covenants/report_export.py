"""CV7 reports and exports (N5): immutable `CovenantRiskReport` (canonical JSON, schema
V07-COVENANT-RISK-1), path-level and summary CSV, and verification by deterministic
re-derivation from independently verified observations. A report document whose content was
altered and rehashed does not pass: its content must equal the re-derivation byte for byte.
Every report carries the scope envelope and the model-implied, not-calibrated note.
Synthetic data only."""
import csv
import io

from credit_engine.covenants.report import (NOTE, SCHEMA, CovenantReportError, build_content)
from credit_engine.covenants.monitor import _min_determination_offset
from credit_engine.covenants.report_detail import normalise_estimator_config, path_timing
from credit_engine.covenants.verified import VerifiedCovenantObservations
from credit_engine.timing.identity import canonical, fingerprint, load

PATH_COLUMNS = ('path_id', 'covenant_id', 'covenant_status', 'test_failure', 'contractual_eod',
                'uncured_breach', 'activation', 'censored', 'first_failed_test_kind',
                'first_failed_test_earliest', 'first_failed_test_latest',
                'first_contractual_eod_kind', 'first_contractual_eod_earliest',
                'first_contractual_eod_latest', 'financial_status', 'default_type',
                'default_date', 'min_headroom', 'min_headroom_kind')
SUMMARY_COLUMNS = ('covenant_id', 'scope', 'output', 'N', 'known_event', 'known_no_event',
                   'unknown', 'not_at_risk', 'full_population_status', 'full_lower',
                   'full_upper', 'conditional_status', 'conditional', 'at_risk_status',
                   'at_risk_lower', 'at_risk_upper', 'censored')


class CovenantRiskReport:
    """Immutable covenant risk report; reads return fresh copies."""

    def __init__(self, content):
        if content.get('schema') != SCHEMA or content.get('note') != NOTE:
            raise CovenantReportError('not a V07-COVENANT-RISK-1 report with its scope note')
        object.__setattr__(self, '_text', canonical(content))
        object.__setattr__(self, 'fingerprint', fingerprint(load(self._text)))

    @property
    def content(self):
        return load(self._text)

    def to_document(self):
        return dict(content=load(self._text), fingerprint=self.fingerprint)

    def __setattr__(self, name, value):
        raise AttributeError('CovenantRiskReport is immutable')


def build_report(obs, config=None):
    return CovenantRiskReport(build_content(obs, config))


def verify_report_document(doc, obs, config=None):
    """Accept a stored report only if it equals the deterministic re-derivation from the
    independently verified observations (same estimator configuration)."""
    if not isinstance(obs, VerifiedCovenantObservations):
        raise CovenantReportError('reports are verified only against VerifiedCovenantObservations')
    content = doc.get('content') or {}
    stored = (content.get('binding') or {}).get('config')
    if config is not None:
        try:
            supplied = normalise_estimator_config(config)
        except ValueError as e:
            raise CovenantReportError(f'invalid estimator configuration: {e}') from e
        if stored != supplied:
            raise CovenantReportError('the stored estimator configuration differs from the '
                                      'independently supplied one')
        stored = supplied
    fresh = build_report(obs, stored)
    if canonical(content) != fresh._text or doc.get('fingerprint') != fresh.fingerprint:
        raise CovenantReportError('report does not equal its re-derivation from the verified '
                                  'observations (altered, stale or bound to other observations)')
    return fresh


def path_rows(obs):
    """One row per path and covenant (strings; empty cells are unknown/not applicable).
    Timing columns carry the kind and both endpoints: `exact` (earliest = latest), `interval`
    or `bounded` (the event may be earlier than the latest = first confirmed date),
    `unknown`/`unavailable` (no confirmed date; earliest is only a lower bound) or `none`;
    a first confirmed date is never labelled exact when an earlier event remains possible."""
    cov_by_id = {c['id']: c for c in obs.package.covenants}
    rows = []
    for r, o in zip(obs.records, obs.outcome_set.outcomes):
        for c in r.covenants:
            oc = c['outcomes']
            executed = c['status'] == 'executed'
            pt = path_timing(c, _min_determination_offset(cov_by_id[c['covenant_id']])) \
                if executed else None
            f = pt['first_failed_test'] if pt else dict(kind='not_evaluable', earliest=None,
                                                        latest=None)
            e = pt['first_contractual_eod'] if pt else dict(kind='not_evaluable', earliest=None,
                                                            latest=None)
            hs = [t['headroom_abs'] for t in c['tests'] if t['lifecycle'] in ('PASS', 'FAIL')
                  and t.get('headroom_abs') is not None]
            complete = all(t['lifecycle'] in ('PASS', 'FAIL', 'INACTIVE', 'CENSORED')
                           and (t['lifecycle'] not in ('PASS', 'FAIL')
                                or t.get('headroom_abs') is not None) for t in c['tests'])
            rows.append(dict(
                path_id=str(o.path_id), covenant_id=c['covenant_id'], covenant_status=c['status'],
                test_failure=oc['test_failure']['cls'], contractual_eod=oc['contractual_eod']['cls'],
                uncured_breach=oc['uncured_breach']['cls'],
                activation=(oc.get('activation') or {}).get('cls', ''),
                censored=oc['test_failure'].get('censored') or '',
                first_failed_test_kind=f['kind'], first_failed_test_earliest=f['earliest'] or '',
                first_failed_test_latest=f['latest'] or '',
                first_contractual_eod_kind=e['kind'],
                first_contractual_eod_earliest=e['earliest'] or '',
                first_contractual_eod_latest=e['latest'] or '',
                financial_status=o.status, default_type=o.default_type or '',
                default_date=str(o.default_date) if o.default_date else '',
                min_headroom=repr(min(hs)) if hs else '',
                min_headroom_kind=('' if not hs else 'exact' if complete else 'upper_bound')))
    return rows


def _csv(rows, columns):
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=columns, lineterminator='\n')
    w.writeheader()
    for r in rows:
        w.writerow({k: r.get(k, '') for k in columns})
    return buf.getvalue()


def path_csv(obs):
    if not isinstance(obs, VerifiedCovenantObservations):
        raise CovenantReportError('exports accept only VerifiedCovenantObservations')
    return _csv(path_rows(obs), PATH_COLUMNS)


def summary_rows(report):
    content = report.content
    rows = []
    for cid, entry in content['covenants'].items():
        if entry['outputs'] is None:
            rows.append(dict(covenant_id=cid, scope=entry['scope']['label'], output='(none)'))
            continue
        for name, e in entry['outputs'].items():
            f, a = e['full_population'], e['at_risk']
            cond = e['conditional_known']
            rows.append(dict(
                covenant_id=cid, scope=entry['scope']['label'], output=name, N=e['N'],
                known_event=e['known_event'], known_no_event=e['known_no_event'],
                unknown=e['unknown'], not_at_risk=e['not_at_risk'],
                full_population_status=f['status'],
                full_lower=(f.get('point') or f.get('lower') or {}).get('value', ''),
                full_upper=(f.get('point') or f.get('upper') or {}).get('value', ''),
                conditional_status=cond['status'],
                conditional=(cond.get('point') or {}).get('value', ''),
                at_risk_status=a['status'],
                at_risk_lower=(a.get('point') or a.get('lower') or {}).get('value', ''),
                at_risk_upper=(a.get('point') or a.get('upper') or {}).get('value', ''),
                censored=e.get('censored', '')))
    return rows


def summary_csv(report):
    return '# ' + NOTE + '\n' + _csv(summary_rows(report), SUMMARY_COLUMNS)


def verify_path_csv(text, obs):
    if text != path_csv(obs):
        raise CovenantReportError('path CSV does not equal its re-derivation')
    return True


__all__ = ['CovenantRiskReport', 'build_report', 'path_csv', 'path_rows', 'summary_csv',
           'summary_rows', 'verify_path_csv', 'verify_report_document']
