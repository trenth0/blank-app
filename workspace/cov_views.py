"""Display view models of the covenant risk report (CV11 W3). No calculation: every number is
read from the verified report content; this module only chooses labels and keeps the
statuses apart (Complete, Bounded, Conditional, Undefined, Not applicable, Not executed,
Refused, Stale). An unknown is never shown as zero, an inactive test never as compliant, a
censored path never as known survival, a conditional frequency never as a full-population one."""
from credit_engine.covenants.compare import financial_metrics

STATUS_LABEL = {
    'complete': 'Complete', 'bounded': 'Bounded', 'conditional': 'Conditional',
    'undefined': 'Undefined', 'not_applicable': 'Not applicable', 'refused': 'Refused',
    'not_executed': 'Not executed', 'stale': 'Stale', 'executed': 'Executed',
    'refused_by_monitor': 'Refused', 'financially_refused': 'Not executed (no completed path)',
    'partially_executed': 'Partially executed',
    'executed (financially refused paths unknown)': 'Executed (refused paths unknown)'}
STATUS_ICON = {'complete': '●', 'bounded': '◐', 'conditional': '◑', 'undefined': '○',
               'not_applicable': '–', 'refused': '✖', 'not_executed': '⊘', 'stale': '⚠'}
OUTPUT_LABEL = {'test_failure': 'Covenant test failure', 'uncured_breach': 'Uncured breach',
                'contractual_eod': 'Contractual event of default (observed, not enforced)'}
UNITS = {'x': 'x', 'USD m': 'USD m'}


def pct(x, digits=1):
    return 'n/a' if x is None else f'{100 * x:.{digits}f}%'


def status_text(status):
    return f'{STATUS_ICON.get(status, "")} {STATUS_LABEL.get(status, status)}'.strip()


def estimate_text(est):
    """One estimand as text with its denominator. Bounded values show the range and the count
    of unknown paths; undefined / refused / not-applicable show the reason, never a number."""
    if est is None:
        return 'n/a'
    st = est.get('status')
    if st in ('complete', 'conditional'):
        p = est['point']
        return f'{pct(p["value"])} ({p["numerator"]} of {p["denominator"]})'
    if st == 'bounded':
        lo, hi = est['lower'], est['upper']
        return (f'{pct(lo["value"])} to {pct(hi["value"])} ({lo["numerator"]}-{hi["numerator"]} '
                f'of {lo["denominator"]}; {hi["numerator"] - lo["numerator"]} unknown)')
    return f'{STATUS_LABEL.get(st, st)}: {est.get("reason", "")}'.strip(': ')


def threshold_text(cov_doc):
    sched = (cov_doc.get('threshold') or {}).get('schedule') or []
    if not sched:
        return 'n/a'
    unit = 'x' if cov_doc.get('metric') in ('gross_leverage', 'net_leverage', 'interest_coverage',
                                           'debt_service_coverage', 'defined_ratio') else 'USD m'
    steps = [f'{s["value"]:g}{unit} from {s.get("from") or s.get("start")}' for s in sched]
    return f'{cov_doc.get("operator", "?")} ' + '; '.join(steps)


def package_index(package):
    return {c['id']: c for c in package.covenants}


# ------------------------------------------------------------------ summary table
def summary_rows(report, package):
    """One row per covenant x output, with every denominator class visible."""
    docs = package_index(package)
    rows = []
    for cid, e in report['covenants'].items():
        base = dict(covenant=cid, metric=e['metric'], terms=threshold_text(docs.get(cid, {})),
                    springing=bool(e['springing']), execution=status_text(
                        'executed' if e['scope']['label'] == 'executed' else e['scope']['label']))
        if e['outputs'] is None:
            rows.append(dict(base, output='(none)', events=None, non_events=None, unknown=None,
                             not_at_risk=None, censored=None, full_population=e['note'],
                             at_risk='n/a', conditional='n/a'))
            continue
        for name, o in e['outputs'].items():
            label = OUTPUT_LABEL.get(name, name.replace('rights.', 'Conditional right: '))
            rows.append(dict(base, output=label, events=o['known_event'],
                             non_events=o['known_no_event'], unknown=o['unknown'],
                             not_at_risk=o['not_at_risk'], censored=o.get('censored'),
                             full_population=estimate_text(o['full_population']),
                             at_risk=estimate_text(o['at_risk']),
                             conditional=estimate_text(o['conditional_known'])))
    return rows


def headline(report, name='test_failure'):
    """The covenant-level headline estimate used on the executive summary."""
    out = {}
    for cid, e in report['covenants'].items():
        o = (e['outputs'] or {}).get(name)
        out[cid] = None if o is None else dict(
            full=estimate_text(o['full_population']), status=o['full_population']['status'],
            conditional=estimate_text(o['conditional_known']))
    return out


def activation_rows(entry):
    """Per-date population and completeness flags, kept separate (never one 'complete')."""
    rows = []
    for d in entry.get('per_date') or []:
        rows.append(dict(
            test=d['seq'], measured=d['M'], tested=d['T'], paths=d['population'],
            known_at_risk=d['known_at_risk'], failed=d['failed'],
            passed=d['compliant'], inactive=d['inactive'], unknown=d['unknown'],
            censored=d['censored'], unknown_eligibility=d['unknown_eligibility'],
            activation_undetermined=(d['activation_undetermined_no_failure']
                                     + d.get('activation_undetermined_not_testable', 0)
                                     + d['lifecycle'].get('ACTIVATION_UNDETERMINED', 0)),
            failed_range=(f'{d["failed_count_bounds"]["lower"]}'
                          if d['failed_count_bounds']['lower'] == d['failed_count_bounds']['upper']
                          else f'{d["failed_count_bounds"]["lower"]}-'
                               f'{d["failed_count_bounds"]["upper"]}'),
            population_complete='yes' if d['population_complete'] else 'no',
            failure_complete='yes' if d['failure_complete'] else 'no',
            activation=('not applicable' if not d.get('activation_applicable') else
                        'complete' if d['activation_complete'] else 'undetermined')))
    return rows


# ------------------------------------------------------------------ headroom
def headroom_rows(entry):
    """Per-date headroom quantiles in the metric's own units. A date with no active test has
    no headroom (an excluded count is shown, never a zero)."""
    h = entry['headroom']
    rows = []
    for d in h['per_date']:
        a, r = d['absolute'], d['relative']
        row = dict(measured=d['M'], active_tests=a['count'],
                   excluded=', '.join(f'{k} {v}' for k, v in sorted(d['excluded'].items()))
                   or '-')
        for q, v in sorted((a['quantiles'] or {}).items(), key=lambda kv: float(kv[0])):
            row[f'abs q{float(q):g}'] = v
        for q, v in sorted((r['quantiles'] or {}).items(), key=lambda kv: float(kv[0])):
            row[f'rel q{float(q):g}'] = v
        rows.append(row)
    return rows


def path_minimum(entry):
    h = entry['headroom']
    return dict(exact=h['path_minimum_exact'], upper_bound=h['path_minimum_upper_bound'],
                unavailable=h['paths_unavailable'], without_active_test=h['paths_without_active_test'],
                units=h['units'], keyed_by=h.get('threshold_keyed_by'),
                population=h['population'])


# ------------------------------------------------------------------ timing, cure, rights, joint
def timing_rows(entry):
    t = entry['timing']
    rows = []
    for name, label in (('first_failed_test', 'First failed test'),
                        ('first_contractual_eod', 'First contractual event of default'),
                        ('stress_duration', 'Stress duration'),
                        ('lead_time_to_financial_default', 'Lead time to financial default')):
        x = t.get(name)
        if not isinstance(x, dict):
            continue
        counts = x.get('counts') or {k: x[k] for k in ('known', 'unavailable', 'none')
                                     if k in x and not isinstance(x[k], dict)}
        rows.append(dict(measure=label, **{k: v for k, v in counts.items()
                                           if not isinstance(v, dict)}))
    return rows


def timing_detail(entry, name):
    return (entry.get('timing') or {}).get(name)


def rights_rows(entry):
    r = entry['cure_and_rights']['rights']
    return [dict(right=rid, eligible=v.get('eligible'), exercised=v.get('exercised', 0),
                 exercisable_true=v.get('exercisable_true'),
                 exercisable_undetermined=v.get('exercisable_undetermined'))
            for rid, v in r.items()]


def joint_tables(entry):
    """Contractual class x financial status tables; every cell is a count of paths."""
    out = {}
    for name, table in (entry['joint'].get('tables') or {}).items():
        rows = []
        for cls, cells in table.items():
            rows.append(dict(contractual_class=cls, **cells, total=sum(cells.values())))
        out[name] = rows
    return out


# ------------------------------------------------------------------ financial block
def financial_summary(outcome_set):
    """Defined / undefined financial headline metrics of one outcome set, as in the backend."""
    fm = financial_metrics(outcome_set)
    return {k: dict(status=v['status'], value=v.get('value'), reason=v.get('reason'))
            for k, v in fm.items()}


__all__ = ['OUTPUT_LABEL', 'STATUS_LABEL', 'activation_rows', 'estimate_text',
           'financial_summary', 'headline', 'headroom_rows', 'joint_tables', 'package_index',
           'path_minimum', 'pct', 'rights_rows', 'status_text', 'summary_rows', 'threshold_text',
           'timing_detail', 'timing_rows']
