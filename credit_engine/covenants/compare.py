"""CV8 - verified paired covenant package comparisons (N6). Orientation is always B minus A
(CD31). Paired bounds are computed per path and then aggregated (CD30): KNOWN_EVENT -> [1,1],
KNOWN_NO_EVENT and NOT_AT_RISK -> [0,0] (full-population estimand only), UNKNOWN -> [0,1];
d_i in [b_lo - a_hi, b_hi - a_lo]. Unknowns never cancel; no point difference while any
relevant outcome is unknown. Eligibility (CD16): independently verified observations of the
same financial outcome set, path ids, contract, grid, results and measurements. Different test
calendars give only an explicitly labelled whole-horizon package effect. Observational
packages change no financial outcome: incremental EL is 0 where EL is defined; otherwise only
structural invariance is reported. Synthetic data only."""
from fractions import Fraction

from credit_engine.covenants.monitor import UNKNOWN_TESTS
from credit_engine.covenants.report import CLASSES, estimands
from credit_engine.covenants.report_detail import quantiles, normalise_estimator_config
from credit_engine.covenants.verified import VerifiedCovenantObservations
from credit_engine.timing.identity import canonical, fingerprint, load
from credit_engine.timing.risk import dated_risk

SCHEMA = 'V07-COVENANT-COMPARISON-1'
INTERVAL = {'KNOWN_EVENT': (1, 1), 'KNOWN_NO_EVENT': (0, 0), 'NOT_AT_RISK': (0, 0),
            'UNKNOWN': (0, 1)}


class CovenantComparisonError(ValueError):
    """The comparison is not eligible (reasons listed)."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('; '.join(self.problems))


def eligibility_problems(a, b):
    p = []
    if not isinstance(a, VerifiedCovenantObservations) or \
            not isinstance(b, VerifiedCovenantObservations):
        return ['comparisons accept only VerifiedCovenantObservations']
    if a.outcome_set.fingerprint != b.outcome_set.fingerprint:
        p.append('different financial outcome sets (economic paths, financing economics, '
                 'horizon or financial methodology differ)')
    for k in ('path_ids', 'path_count', 'path_set', 'contract', 'time_grid', 'monitor',
              'measurement_schema', 'mode'):
        if a.binding[k] != b.binding[k]:
            p.append(f'different {k}')
    if not p:
        for i, (ra, rb) in enumerate(zip(a.records, b.records)):
            ba, bb = ra.binding, rb.binding
            for k in ('path_id', 'outcome', 'result', 'feed', 'measurements'):
                if ba.get(k) != bb.get(k):
                    p.append(f'path {i}: different {k}')
                    break
    return p


def _frac(x):
    return dict(numerator=x.numerator, denominator=x.denominator, value=float(x))


def paired(classes_a, classes_b):
    """Per-path interval differences B - A, aggregated over the common population."""
    n = len(classes_a)
    lo = hi = 0
    for ca, cb in zip(classes_a, classes_b):
        (alo, ahi), (blo, bhi) = INTERVAL[ca], INTERVAL[cb]
        lo += blo - ahi
        hi += bhi - alo
    out = dict(orientation='B minus A', N=n)
    if lo == hi:
        out.update(status='complete', point=_frac(Fraction(lo, n)))
    else:
        out.update(status='bounded', lower=_frac(Fraction(lo, n)), upper=_frac(Fraction(hi, n)),
                   reason='unknown outcomes on at least one side; no point difference')
    ea, eb = estimands(classes_a, [True] * n), estimands(classes_b, [True] * n)
    alo, ahi = _bounds(ea['full_population'])
    blo, bhi = _bounds(eb['full_population'])
    m_lo, m_hi = blo - ahi, bhi - alo
    p_lo, p_hi = Fraction(lo, n), Fraction(hi, n)
    if not (m_lo <= p_lo <= p_hi <= m_hi):
        raise AssertionError('paired bounds outside the marginal bounds')
    out['marginal_difference_bounds'] = dict(lower=_frac(m_lo), upper=_frac(m_hi))
    return out


def _bounds(block):
    if block['status'] == 'complete':
        v = Fraction(block['point']['numerator'], block['point']['denominator'])
        return v, v
    return (Fraction(block['lower']['numerator'], block['lower']['denominator']),
            Fraction(block['upper']['numerator'], block['upper']['denominator']))


def migration(classes_a, classes_b):
    table = {ca: {cb: 0 for cb in CLASSES} for ca in CLASSES}
    for ca, cb in zip(classes_a, classes_b):
        table[ca][cb] += 1
    kn = ('KNOWN_NO_EVENT', 'NOT_AT_RISK')
    out = dict(rows_A_columns_B=table,
               event_creation=sum(table[x]['KNOWN_EVENT'] for x in kn),
               event_avoidance=sum(table['KNOWN_EVENT'][x] for x in kn),
               event_persistence=table['KNOWN_EVENT']['KNOWN_EVENT'],
               undetermined=sum(table[x]['UNKNOWN'] for x in CLASSES) +
               sum(table['UNKNOWN'][x] for x in CLASSES) - table['UNKNOWN']['UNKNOWN'],
               note='not-at-risk is kept distinct from compliance; cells with UNKNOWN on '
                    'either side are undetermined migrations')
    for side, col in (('A', lambda ca, cb: ca), ('B', lambda ca, cb: cb)):
        marg = {c: 0 for c in CLASSES}
        for ca, cb in zip(classes_a, classes_b):
            marg[col(ca, cb)] += 1
        out[f'marginal_{side}'] = marg
    if {k: sum(table[k].values()) for k in CLASSES} != out['marginal_A'] or \
            {k: sum(table[r][k] for r in CLASSES) for k in CLASSES} != out['marginal_B']:
        raise AssertionError('migration table does not reconcile to its marginals')
    return out


def _cov_by_id(pkg):
    return {c['id']: c for c in pkg.covenants}


def _basis(pkg, c):
    return pkg.basis_of(c)


def _same_universe(ca, cb, pa=None, pb=None):
    """Same test calendar AND the same resolved measurement basis (a contract-silent basis is
    resolved by each package's own accepted convention, so equal timing terms alone do not
    make the tests comparable)."""
    if ca['timing'] != cb['timing']:
        return False
    if pa is None:
        return True
    ba, bb = _basis(pa, ca), _basis(pb, cb)
    return ba is not None and ba == bb


def _same_headroom_quantity(ca, cb, pa=None, pb=None):
    same = (ca['metric'], ca['profile'], ca['rounding'], ca['threshold']['keyed_by'],
            ca['operator'][0]) == (cb['metric'], cb['profile'], cb['rounding'],
                                   cb['threshold']['keyed_by'], cb['operator'][0])
    if same and pa is not None:
        same = _basis(pa, ca) == _basis(pb, cb)
    return same


def _rows(obs, cid):
    return [next(c for c in r.covenants if c['covenant_id'] == cid) for r in obs.records]


def _output_names(ca, cb):
    names = ['test_failure', 'contractual_eod', 'uncured_breach']
    if ca.get('activation') is not None and cb.get('activation') is not None:
        names.append('activation')
    common = sorted({r['id'] for r in ca['rights']} & {r['id'] for r in cb['rights']})
    return names + [f'rights.{r}' for r in common]


def _right_trigger(c, rid):
    return next(r['trigger'] for r in c['rights'] if r['id'] == rid)


def _definition_notes(ca, cb, name):
    """Differences in what an output means; the output is compared only where its meaning is
    the same (rights triggers), otherwise the difference is stated next to the numbers."""
    notes = []
    if name in ('contractual_eod', 'uncured_breach') and \
            ca['breach']['eod'] != cb['breach']['eod']:
        notes.append('an unresolved breach is an event of default in one package only: the '
                     'full-population event definitions differ')
    return notes


def _cls(c, name):
    if name.startswith('rights.'):
        return c['outcomes']['rights'][name[7:]]['cls']
    return c['outcomes'][name]['cls']


def _exact_minimum(c):
    hs, complete = [], True
    for t in c['tests']:
        life = t['lifecycle']
        if life in ('PASS', 'FAIL') and t.get('headroom_abs') is not None:
            hs.append(t['headroom_abs'])
        elif life not in ('CENSORED', 'INACTIVE'):
            complete = False
    return min(hs) if (hs and complete) else None


def _fin_float(fr):
    """Finite float of an exact rational, or None when it is not representable."""
    try:
        v = float(fr)
    except OverflowError:
        return None
    return v if v == v and v not in (float('inf'), float('-inf')) else None


def _delta_quantiles(deltas, probs):
    """Nearest-rank quantiles of exact (Fraction) differences; a value that cannot be
    represented as a finite float is reported as None and counted, never as infinity."""
    q = quantiles(deltas, probs)
    if q is None:
        return None, 0
    out = {k: _fin_float(v) for k, v in q.items()}
    return out, sum(1 for v in out.values() if v is None)


def _per_date_compare(ra, rb):
    """Per-date failed-test counts over the COMMON population, with bounds: a path with an
    undetermined test or no test row (financially/monitor refused) is unknown on that date."""
    n = len(ra)
    seqs, maps = {}, []
    for rows in (ra, rb):
        per = []
        for c in rows:
            m = {t['seq']: t for t in c['tests']}
            for t in c['tests']:
                seqs.setdefault(t['seq'], dict(seq=t['seq'], M=t['M'], T=t['T']))
            per.append(m)
        maps.append(per)
    out = []
    for seq in sorted(seqs):
        d = dict(seqs[seq], population=n)
        lo = hi = 0
        for side, per in zip('AB', maps):
            fail = unk = absent = 0
            for m in per:
                t = m.get(seq)
                if t is None:
                    absent += 1
                elif t['lifecycle'] == 'FAIL':
                    fail += 1
                elif t['lifecycle'] in UNKNOWN_TESTS:
                    unk += 1
            d[f'{side}_failed'], d[f'{side}_unknown'], d[f'{side}_absent'] = fail, unk, absent
        for pa, pb in zip(maps[0], maps[1]):
            ia = _state(pa.get(seq))
            ib = _state(pb.get(seq))
            lo += ib[0] - ia[1]
            hi += ib[1] - ia[0]
        d['difference_failed_bounds_B_minus_A'] = dict(lower=lo, upper=hi, of=n)
        d['difference_failed_B_minus_A'] = lo if lo == hi else None
        d['population_complete'] = d['A_absent'] == 0 and d['B_absent'] == 0
        d['complete'] = lo == hi          # the difference is determined (legacy name kept)
        out.append(d)
    return out


def _state(t):
    if t is None or t['lifecycle'] in UNKNOWN_TESTS:
        return (0, 1)
    return (1, 1) if t['lifecycle'] == 'FAIL' else (0, 0)


def compare_covenant(a, b, cid, cfg):
    ca, cb = _cov_by_id(a.package)[cid], _cov_by_id(b.package)[cid]
    ra, rb = _rows(a, cid), _rows(b, cid)
    if any(c['status'] == 'not_executed' for c in ra + rb):
        return dict(status='not_compared', reason='not executed in A or B (no frequency, CD29)')
    if all(c['status'] != 'executed' for c in ra) or all(c['status'] != 'executed' for c in rb):
        return dict(status='not_compared', reason='no path of the covenant was executed in A or '
                                                  'B: nothing is known to compare')
    ia, ib = a.inputs.get(cid), b.inputs.get(cid)
    if ia != ib:
        return dict(status='not_compared', reason='the accepted notice/convention inputs of '
                                                  'this covenant differ between A and B: a '
                                                  'difference would mix package terms with '
                                                  'assumptions')
    universe = _same_universe(ca, cb, a.package, b.package)
    out = dict(status='compared',
               comparison_kind='identical_test_universe' if universe else
               'whole_horizon_package_effect',
               resolved_basis=dict(A=_basis(a.package, ca), B=_basis(b.package, cb)),
               schedule_difference=None if universe else dict(A=_plain(ca['timing']),
                                                              B=_plain(cb['timing'])),
               outputs={})
    for name in _output_names(ca, cb):
        if name.startswith('rights.') and _right_trigger(ca, name[7:]) != _right_trigger(cb,
                                                                                         name[7:]):
            out['outputs'][name] = dict(status='refused', reason='the right has a different '
                                                                 'trigger in A and B')
            continue
        xa, xb = [_cls(c, name) for c in ra], [_cls(c, name) for c in rb]
        out['outputs'][name] = dict(paired_difference=paired(xa, xb), migration=migration(xa, xb))
        notes = _definition_notes(ca, cb, name)
        if notes:
            out['outputs'][name]['definition_notes'] = notes
    if not universe:
        out['per_date'] = dict(status='refused', reason='different test calendars or resolved '
                                                        'measurement bases: per-date outputs '
                                                        'are not comparable')
        out['headroom'] = dict(status='refused', reason='different test calendars or resolved '
                                                        'measurement bases')
        return out
    out['per_date'] = dict(status='compared', population=len(ra), rows=_per_date_compare(ra, rb))
    if not _same_headroom_quantity(ca, cb, a.package, b.package):
        out['headroom'] = dict(status='refused', reason='different metric, definition profile, '
                                                        'rounding, threshold keying or '
                                                        'measurement basis')
        return out
    deltas, excluded = [], 0
    for x, y in zip(ra, rb):
        mx, my = _exact_minimum(x), _exact_minimum(y)
        if mx is None or my is None:
            excluded += 1
        else:
            deltas.append(Fraction(my) - Fraction(mx))       # exact: cannot overflow
    qd, unrep = _delta_quantiles(deltas, cfg['quantiles'])
    out['headroom'] = dict(status='compared', quantity='path minimum absolute headroom (exact '
                                                       'only), B minus A',
                           population=len(ra), paths_compared=len(deltas),
                           paths_excluded_not_exact=excluded, quantiles=qd,
                           unrepresentable_quantiles=unrep)
    return out


def _plain(x):
    if hasattr(x, 'items'):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if hasattr(x, 'isoformat'):
        return x.isoformat()
    return x


FIN_METRICS = ('probability_of_default_horizon', 'conditional_ead_borrower',
               'exposure_at_default_total', 'expected_loss_borrower', 'expected_loss_lender')


def _reported(v, why):
    """A number the existing dated risk report states, else undefined with its reason."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return dict(status='undefined', value=None, reason=why)
    return dict(status='defined', value=v)


def financial_metrics(outcome_set):
    """Per-metric definedness read from the existing dated risk report; nothing is recomputed
    and nothing is substituted. Default frequency (PD) and the conditional EAD on borrower
    defaults come from `borrower_default`, which the report defines whenever every path's
    default status is known - also when recovery is undetermined. Total EAD and expected loss
    come from `losses`, which exists only when recovery is determined for every default.
    Conditional EAD (per default) and total EAD are separate metrics and never stand in for
    each other. With refused paths nothing is defined."""
    r = dated_risk(outcome_set)
    if r.get('borrower_default') is None:
        why = (r.get('population_estimates') or {}).get('reason', 'not defined for this outcome '
                                                                  'set')
        return {k: dict(status='undefined', value=None, reason=why) for k in FIN_METRICS}
    bd = r['borrower_default']
    cond = bd.get('conditional_ead') or {}
    loss_why = (r.get('losses') or {}).get('reason') or 'not reported for this outcome set'
    out = dict(
        probability_of_default_horizon=_reported(bd.get('default_frequency'),
                                                 'not reported for this outcome set'),
        conditional_ead_borrower=_reported(cond.get('value'), cond.get('reason') or
                                           'not reported for this outcome set'))
    value = (r.get('losses') or {}).get('value')
    bw, ln = ((value or {}).get('borrower') or {}), ((value or {}).get('lender') or {})
    out['exposure_at_default_total'] = _reported(bw.get('total_exposure_at_default'), loss_why)
    out['expected_loss_borrower'] = _reported(bw.get('expected_loss'), loss_why)
    out['expected_loss_lender'] = _reported(ln.get('expected_loss'), loss_why)
    return out


def financial_identity(a, b):
    """Structural invariance of the financial outcome set, and a numerical B - A change per
    metric only where the metric is defined for both sets; no numerical zero is manufactured
    for an undefined metric."""
    ra, rb = dated_risk(a.outcome_set), dated_risk(b.outcome_set)
    same = canonical(ra) == canonical(rb)
    out = dict(outcome_set_A=a.outcome_set.fingerprint, outcome_set_B=b.outcome_set.fingerprint,
               structural_invariance=same and a.outcome_set.fingerprint ==
               b.outcome_set.fingerprint)
    ma, mb = financial_metrics(a.outcome_set), financial_metrics(b.outcome_set)
    out['metrics'] = {}
    for k in FIN_METRICS:
        if ma[k]['status'] == 'defined' and mb[k]['status'] == 'defined':
            out['metrics'][k] = dict(status='defined', A=ma[k]['value'], B=mb[k]['value'],
                                     difference_B_minus_A=mb[k]['value'] - ma[k]['value'])
        else:
            out['metrics'][k] = dict(status='undefined', difference_B_minus_A=None,
                                     reason=ma[k].get('reason') or mb[k].get('reason'))
    out['incremental_expected_loss_B_minus_A'] = \
        out['metrics']['expected_loss_borrower']['difference_B_minus_A']
    if out['incremental_expected_loss_B_minus_A'] is None:
        out['expected_loss_note'] = ('expected loss is undefined for this outcome set (e.g. '
                                     'refused paths); no numerical zero is manufactured; only '
                                     'structural invariance of the outcome set is asserted')
    return out


def _config(config):
    try:
        return normalise_estimator_config(config)
    except ValueError as e:
        raise CovenantComparisonError([f'invalid estimator configuration: {e}']) from e


def compare_packages(a, b, config=None):
    """Verified paired comparison of covenant package B against A (B minus A). The content
    (methodology, both observation bindings with trust, estimator configuration, financial
    identity and every compared output) is deterministic and carries its own fingerprint;
    `verify_comparison` re-derives it from independently verified observations."""
    problems = eligibility_problems(a, b)
    if problems:
        raise CovenantComparisonError(problems)
    cfg = _config(config)
    ida, idb = _cov_by_id(a.package), _cov_by_id(b.package)
    covs = {cid: compare_covenant(a, b, cid, cfg) for cid in sorted(set(ida) & set(idb))}
    content = dict(schema=SCHEMA, methodology=SCHEMA, orientation='B minus A',
                   binding=dict(A=dict(a.binding, trust=a.trust), B=dict(b.binding, trust=b.trust),
                                config=cfg),
                   financial=financial_identity(a, b),
                   unmatched=dict(only_A=sorted(set(ida) - set(idb)),
                                  only_B=sorted(set(idb) - set(ida))),
                   covenants=covs,
                   note='covenant frequencies are model-implied under synthetic assumptions, '
                        'not calibrated probabilities; observational covenant packages change no '
                        'financial outcome')
    content['fingerprint'] = fingerprint(content)
    return content


def verify_comparison(document, a, b, config=None):
    """Accept a stored comparison only if it equals the deterministic re-derivation from the
    independently verified observations (a self-rehashed altered document fails)."""
    if not isinstance(document, dict):
        raise CovenantComparisonError(['comparison document must be an object'])
    supplied = _config(config) if config is not None else None
    stored = (document.get('binding') or {}).get('config')
    if supplied is not None and stored != supplied:
        raise CovenantComparisonError(['the stored estimator configuration differs from the '
                                       'independently supplied one'])
    fresh = compare_packages(a, b, supplied if supplied is not None else stored)
    if canonical(document) != canonical(load(canonical(fresh))):
        raise CovenantComparisonError(['comparison does not equal its re-derivation from the '
                                       'verified observations (altered, stale or bound to '
                                       'other observations)'])
    return fresh


__all__ = ['CovenantComparisonError', 'compare_packages', 'eligibility_problems',
           'financial_identity', 'financial_metrics', 'migration', 'paired',
           'verify_comparison']
