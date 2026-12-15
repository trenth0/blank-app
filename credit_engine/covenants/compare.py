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

from credit_engine.covenants.report import CLASSES, estimands
from credit_engine.covenants.report_detail import quantiles
from credit_engine.covenants.verified import VerifiedCovenantObservations
from credit_engine.timing.identity import canonical, fingerprint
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


def _same_universe(ca, cb):
    return ca['timing'] == cb['timing']


def _same_headroom_quantity(ca, cb):
    return (ca['metric'], ca['profile'], ca['rounding'], ca['threshold']['keyed_by'],
            ca['operator'][0]) == (cb['metric'], cb['profile'], cb['rounding'],
                                   cb['threshold']['keyed_by'], cb['operator'][0])


def _rows(obs, cid):
    return [next(c for c in r.covenants if c['covenant_id'] == cid) for r in obs.records]


def _output_names(ca, cb):
    names = ['test_failure', 'contractual_eod', 'uncured_breach']
    if ca.get('activation') is not None and cb.get('activation') is not None:
        names.append('activation')
    common = sorted({r['id'] for r in ca['rights']} & {r['id'] for r in cb['rights']})
    return names + [f'rights.{r}' for r in common]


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


def compare_covenant(a, b, cid, cfg):
    ca, cb = _cov_by_id(a.package)[cid], _cov_by_id(b.package)[cid]
    ra, rb = _rows(a, cid), _rows(b, cid)
    if any(c['status'] == 'not_executed' for c in ra + rb):
        return dict(status='not_compared', reason='not executed in A or B (no frequency, CD29)')
    universe = _same_universe(ca, cb)
    out = dict(status='compared',
               comparison_kind='identical_test_universe' if universe else
               'whole_horizon_package_effect',
               schedule_difference=None if universe else dict(A=_plain(ca['timing']),
                                                              B=_plain(cb['timing'])),
               outputs={})
    for name in _output_names(ca, cb):
        xa, xb = [_cls(c, name) for c in ra], [_cls(c, name) for c in rb]
        out['outputs'][name] = dict(paired_difference=paired(xa, xb), migration=migration(xa, xb))
    if not universe:
        out['per_date'] = dict(status='refused', reason='different test calendars: per-date '
                                                        'outputs are not comparable')
        out['headroom'] = dict(status='refused', reason='different test calendars')
        return out
    seqs = {}
    for side, rows in (('A', ra), ('B', rb)):
        for c in rows:
            for t in c['tests']:
                d = seqs.setdefault(t['seq'], dict(seq=t['seq'], M=t['M'], A_failed=0,
                                                   B_failed=0, A_unknown=0, B_unknown=0))
                if t['lifecycle'] == 'FAIL':
                    d[f'{side}_failed'] += 1
                if t['lifecycle'] in ('NOT_TESTABLE', 'DOMAIN_UNDEFINED',
                                      'ACTIVATION_UNDETERMINED'):
                    d[f'{side}_unknown'] += 1
    for d in seqs.values():
        d['difference_failed_B_minus_A'] = d['B_failed'] - d['A_failed'] if not (
            d['A_unknown'] or d['B_unknown']) else None
    out['per_date'] = dict(status='compared', rows=[seqs[k] for k in sorted(seqs)])
    if not _same_headroom_quantity(ca, cb):
        out['headroom'] = dict(status='refused', reason='different metric, definition profile, '
                                                        'rounding or threshold keying')
        return out
    deltas, excluded = [], 0
    for x, y in zip(ra, rb):
        mx, my = _exact_minimum(x), _exact_minimum(y)
        if mx is None or my is None:
            excluded += 1
        else:
            deltas.append(my - mx)
    out['headroom'] = dict(status='compared', quantity='path minimum absolute headroom (exact '
                                                       'only), B minus A',
                           paths_compared=len(deltas), paths_excluded_not_exact=excluded,
                           quantiles=quantiles(deltas, cfg['quantiles']))
    return out


def _plain(x):
    if hasattr(x, 'items'):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if hasattr(x, 'isoformat'):
        return x.isoformat()
    return x


def financial_identity(a, b):
    ra, rb = dated_risk(a.outcome_set), dated_risk(b.outcome_set)
    same = canonical(ra) == canonical(rb)
    out = dict(outcome_set_A=a.outcome_set.fingerprint, outcome_set_B=b.outcome_set.fingerprint,
               structural_invariance=same and a.outcome_set.fingerprint ==
               b.outcome_set.fingerprint)
    la = ((ra.get('losses') or {}).get('value') or {}).get('borrower') or {}
    lb = ((rb.get('losses') or {}).get('value') or {}).get('borrower') or {}
    if 'expected_loss' in la and 'expected_loss' in lb:
        out['incremental_expected_loss_B_minus_A'] = lb['expected_loss'] - la['expected_loss']
    else:
        out['incremental_expected_loss_B_minus_A'] = None
        out['expected_loss_note'] = ('expected loss is undefined for this outcome set (e.g. '
                                     'refused paths); no numerical zero is manufactured')
    return out


def compare_packages(a, b, config=None):
    """Verified paired comparison of covenant package B against A (B minus A)."""
    problems = eligibility_problems(a, b)
    if problems:
        raise CovenantComparisonError(problems)
    cfg = dict(quantiles=[0.0, 0.05, 0.25, 0.5, 0.75, 0.95, 1.0])
    cfg.update(config or {})
    ida, idb = _cov_by_id(a.package), _cov_by_id(b.package)
    covs = {cid: compare_covenant(a, b, cid, cfg) for cid in sorted(set(ida) & set(idb))}
    content = dict(schema=SCHEMA, orientation='B minus A',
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


__all__ = ['CovenantComparisonError', 'compare_packages', 'eligibility_problems', 'migration',
           'paired']
