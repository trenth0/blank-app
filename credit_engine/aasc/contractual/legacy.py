"""AASC Tranche V-A: population-level comparison of an AASC contractual evaluation with a legacy
stochastic (V0.4 path set) contractual evaluation of the SAME contract version.

Methodological basis (docs/AASC_TRANCHE_VA.md section 6):

- The two path sets come from DIFFERENT operating models (AASC: analyst-calibrated marginals
  joined by a Gaussian copula with AR(1) persistence; V0.4: the three-factor legacy generator)
  under DIFFERENT assumption documents and seeds. There is no path-level correspondence, so the
  comparison is between two INDEPENDENT samples: no pairing, no path-level differences, no
  attribution of the difference to any single assumption.
- Same contract: both evaluations must execute the identical contract version (same version
  fingerprint); otherwise the comparison is refused.
- Common horizon T = min(AASC horizon, legacy horizon). The canonical engine is causal (rows for
  years <= T do not depend on later inputs; tests/test_aasc_t5a_analytics checks this with the
  public forecast), so legacy defaults after year T are not counted and legacy losses on those
  paths are zero within T. Lender returns are NOT compared: their terminal valuation depends on
  the horizon.
- Statistics: cumulative default frequency by year with Wilson intervals on each side and the
  Newcombe (1998, method 10) hybrid score interval for the difference of two independent
  proportions; expected loss with Welch's standard error of the difference (normal
  approximation; the Welch-Satterthwaite degrees of freedom are reported); operating-driver
  marginals (revenue and EBITDA margin) per year.

Simulated frequencies of synthetic models: never calibrated probabilities of default.
"""
import math

from ...risk.aggregate import quantile
from ...risk.uncertainty import wilson, z_value
from .baseline import AascCreditError

LEGACY_COMPARISON_VERSION = 'AASC-LEGACY-CMP-1'


def _wilson(k, n, z, det):
    if det or n == 0:
        return None, None
    w = wilson(k, n, z)['value']
    return w['lower'], w['upper']


def newcombe_independent(k1, n1, k2, n2, z):
    """Newcombe (1998) method 10: interval for p1 - p2 from the two Wilson intervals."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = _wilson(k1, n1, z, False)
    l2, u2 = _wilson(k2, n2, z, False)
    d = p1 - p2
    return (d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2),
            d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2))


def welch(a, b):
    na, nb = len(a), len(b)
    ma, mb = math.fsum(a) / na, math.fsum(b) / nb
    va = math.fsum((x - ma) ** 2 for x in a) / (na - 1) if na > 1 else 0.0
    vb = math.fsum((x - mb) ** 2 for x in b) / (nb - 1) if nb > 1 else 0.0
    se2 = va / na + vb / nb
    se = math.sqrt(se2)
    den = ((va / na) ** 2 / (na - 1) if na > 1 else 0.0) + \
          ((vb / nb) ** 2 / (nb - 1) if nb > 1 else 0.0)
    return ma, mb, se, (se2 * se2 / den if den > 0 else None)


def _marg(vals):
    s = sorted(vals)
    return dict(count=len(s), mean=math.fsum(s) / len(s), p5=quantile(s, 0.05),
                median=quantile(s, 0.5), p95=quantile(s, 0.95))


def binding_problems(m, lm, L, path_set):
    """Every reason the legacy outcome set is not bound to the supplied path set and to the AASC
    record's contract (AASC-VA-R04): the outcome-set metadata must agree with the path set's
    ACTUAL seed, path count, horizon, input fingerprint, methodology and fingerprint, the outcomes
    must be the path set's paths in order, and the contract version and evaluation scope must be
    the record's. Contradictions are refused, never reconciled."""
    p = []
    lc = lm.get('contract') or {}
    if lc.get('version_fingerprint') != m['contract']['version_fingerprint']:
        p.append('different contract versions: the legacy outcomes were evaluated under contract '
                 f'{lc.get("contract_id")!r} v{lc.get("contract_version")} and the AASC record '
                 f'under {m["contract"]["contract_id"]!r} v{m["contract"]["contract_version"]}; '
                 'a model comparison needs the identical contract version')
    elif lc.get('evaluation_scope') != m['contract']['evaluation_scope']:
        p.append(f'contract evaluation scope differs (legacy {lc.get("evaluation_scope")!r}, AASC '
                 f'{m["contract"]["evaluation_scope"]!r})')
    if not path_set.is_verified:
        p.append('the legacy path set is not verified')
    pm = path_set.metadata
    ls = lm.get('path_set') or {}
    if ls.get('path_set_fingerprint') != path_set.fingerprint():
        p.append('the legacy outcomes were not evaluated on the supplied path set (path set '
                 'fingerprint differs)')
    for key, label in (('seed', 'seed'), ('input_fingerprint', 'input fingerprint'),
                       ('methodology_version', 'methodology version'),
                       ('path_count', 'path count')):
        if ls.get(key) != pm.get(key):
            p.append(f'outcome-set {label} {ls.get(key)!r} contradicts the path set '
                     f'({pm.get(key)!r})')
    n = len(path_set.path_ids)
    if not (lm.get('path_count') == pm.get('path_count') == n == len(L)):
        p.append(f'outcome count {len(L)}, outcome-set path count {lm.get("path_count")!r} and '
                 f'path-set count {n} disagree')
    if lm.get('horizon_years') != path_set.forecast_years:
        p.append(f'outcome-set horizon {lm.get("horizon_years")!r} contradicts the path set '
                 f'horizon {path_set.forecast_years}')
    if len(L) == n and [o.path_id for o in L] != list(path_set.path_ids):
        p.append('the outcomes are not the path set\'s paths in path order')
    return p


def legacy_comparison(rec, outcome_set, path_set):
    """See module doc. ``outcome_set``: credit_engine.risk.outcome_set.evaluate_contract_outcomes
    of ``path_set`` (a verified V0.4 PathSet) under the same contract version as ``rec``."""
    r = rec.results
    if r['status'] != 'complete':
        raise AascCreditError(f'the AASC evaluation is not complete ({r["status"]})')
    m = rec.manifest
    lm = outcome_set.metadata
    L = list(outcome_set.outcomes)
    p = binding_problems(m, lm, L, path_set)
    if p:
        raise AascCreditError(['legacy comparison refused'] + p)
    lc = lm['contract']
    Ha, Hl = m['baseline']['horizon_years'], lm['horizon_years']
    T = min(Ha, Hl)
    z = z_value(m['settings']['risk']['confidence'])
    det_a = not m['mapping']['stochastic']
    det_l = bool(lm.get('deterministic_sample'))
    A = [x['outcome'] for x in rec.paths]
    na, nl = len(A), len(L)
    cum = []
    for t in range(1, T + 1):
        ka = sum(1 for o in A if o['default_year'] is not None and o['default_year'] <= t)
        kl = sum(1 for o in L if o.default_year is not None and o.default_year <= t)
        la, ua = _wilson(ka, na, z, det_a)
        ll, ul = _wilson(kl, nl, z, det_l)
        diff = dict(estimate=ka / na - kl / nl)
        if det_a or det_l:
            diff.update(lower=None, upper=None, note='a deterministic side: no sampling interval')
        else:
            diff['lower'], diff['upper'] = newcombe_independent(ka, na, kl, nl, z)
        cum.append(dict(year=t,
                        aasc=dict(count=ka, denominator=na, estimate=ka / na, lower=la, upper=ua),
                        legacy=dict(count=kl, denominator=nl, estimate=kl / nl, lower=ll,
                                    upper=ul),
                        difference=diff))

    def within(o_year, loss):
        return loss if o_year is not None and o_year <= T else 0.0
    el = {}
    for lvl, ka_, kl_ in (('borrower', 'claim_loss', 'claim_loss'),
                          ('lender', 'lender_claim_loss', 'lender_claim_loss')):
        va = [within(o['default_year'], o[ka_]) for o in A]
        vl = [within(o.default_year, getattr(o, kl_)) for o in L]
        ma, ml, se, df = welch(va, vl)
        el[lvl] = dict(aasc=ma, legacy=ml, difference=ma - ml, welch_standard_error=se,
                       welch_df=df,
                       lower=None if (det_a and det_l) else ma - ml - z * se,
                       upper=None if (det_a and det_l) else ma - ml + z * se,
                       denominators=dict(aasc=na, legacy=nl))
    # operating marginals (full operating paths, independent of default)
    B = m['baseline']
    rev0 = B['company']['opening_revenue']
    a_rev, a_mar = [[] for _ in range(T)], [[] for _ in range(T)]
    for x in rec.paths:
        g = x['stochastic_inputs'].get('revenue_growth', B['operating']['revenue_growth'])
        mg = x['stochastic_inputs'].get('ebitda_margin', B['operating']['ebitda_margin'])
        rev = rev0
        for t in range(T):
            rev *= 1 + g[t]
            a_rev[t].append(rev)
            a_mar[t].append(mg[t])
    arr = path_set.arrays
    l_rev = [[float(arr['revenue'][i][t]) for i in range(nl)] for t in range(T)]
    l_mar = [[float(arr['ebitda_margin'][i][t]) for i in range(nl)] for t in range(T)]
    operating = dict(
        revenue=[dict(year=t + 1, aasc=_marg(a_rev[t]), legacy=_marg(l_rev[t])) for t in range(T)],
        ebitda_margin=[dict(year=t + 1, aasc=_marg(a_mar[t]), legacy=_marg(l_mar[t]))
                       for t in range(T)],
        opening_revenue=dict(aasc=rev0, legacy=path_set.company.opening_revenue))
    return dict(
        version=LEGACY_COMPARISON_VERSION,
        label='Population-level comparison of two DIFFERENT synthetic operating models under the '
              'same contract version: independent samples, not paired; differences mix every '
              'assumption difference and sampling noise. Simulated frequencies, not calibrated '
              'probabilities of default.',
        paired=False, common_horizon=T, horizons=dict(aasc=Ha, legacy=Hl),
        confidence=m['settings']['risk']['confidence'],
        basis=dict(
            contract=dict(contract_id=m['contract']['contract_id'],
                          version=m['contract']['contract_version'],
                          version_fingerprint=m['contract']['version_fingerprint'],
                          scope_aasc=m['contract']['evaluation_scope'],
                          scope_legacy=lc.get('evaluation_scope')),
            aasc=dict(evaluation_id=rec.evaluation_id, run_id=m['source_run']['run_id'],
                      paths=na, seed=m['source_run']['seed'], horizon=Ha,
                      baseline_fingerprint=m['baseline_fingerprint'],
                      settings=m['settings'],
                      operating_model='AASC analyst-calibrated marginals, Gaussian copula, '
                                      'common AR(1) persistence'),
            legacy=dict(path_set_fingerprint=path_set.fingerprint(), paths=nl,
                        seed=path_set.metadata['seed'], horizon=path_set.forecast_years,
                        input_fingerprint=path_set.metadata['input_fingerprint'],
                        methodology=path_set.metadata['methodology_version'],
                        operating_model='V0.4 three-factor legacy generator'),
            differences=['different operating models and assumption documents',
                         'independent random draws (no common random numbers, no pairing)',
                         f'horizon truncated to the common {T} years (engine is causal)',
                         'lender returns not compared (terminal valuation depends on horizon)']),
        cumulative_pd=cum,
        expected_loss=el,
        expected_loss_note=f'loss of paths that default within the common {T}-year horizon, over '
                           'ALL paths of each sample; Welch standard error; normal interval',
        operating=operating)


__all__ = ['legacy_comparison', 'binding_problems', 'newcombe_independent', 'welch', 'LEGACY_COMPARISON_VERSION']
