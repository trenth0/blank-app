"""V0.6.1 paired risk estimators and default migration; V0.6.2 decompositions.

Every alternative is compared with the baseline path by path on the SAME verified
paths. For path i, A = baseline and B = alternative. Perspectives (V6-D8): LENDER
first (primary), borrower always alongside.

Paired differences (exact identities):
  ΔEL   = mean_i (L_i^B - L_i^A) = EL_B - EL_A   (reconciled against the V0.5 aggregates)
  ΔPD   = (n01 - n10) / N                         (borrower default migration)
Ratio statistics (conditional EAD, exposure-weighted LGD) are not paired path by path
because the default sets differ: Δ = V0.5 value(B) - value(A), null with a reason if
either side is undefined.

Decompositions of ΔEL (V0.6.2; two DIFFERENT questions, kept distinctly labelled):
  path_level (primary): cells of the borrower default migration table
      new defaults      sum_{01} L^B / N
      avoided defaults  -sum_{10} L^A / N
      common defaults   sum_{11} (L^B - L^A) / N, split exactly (symmetric identity) into
                        exposure effect  (EAD^B - EAD^A)(l^A + l^B)/2
                        LGD effect       (l^B - l^A)(EAD^A + EAD^B)/2
                        with l = L / EAD. Where EAD = 0 (loss is then 0) l is set to 0
                        ONLY as an internal computational convention so the identity
                        holds; it is NOT an observed or defined LGD, and such paths are
                        counted and disclosed.
  portfolio_shapley (secondary): EL = PD x conditional EAD x LGD_EW on each side; the
      change is split across the three factors by the Shapley rule (average marginal
      contribution over all 6 orderings). Null with a reason when either side's
      decomposition is undefined (no defaults or zero total default exposure).
"""
from itertools import permutations

from ..facilities import TOLERANCE
from ..risk.aggregate import aggregate, undefined, value

RECONCILE_RTOL = 1e-12
DECOMPOSE_RTOL = 1e-10
LEVELS = ('lender', 'borrower')        # lender is the primary perspective (V6-D8)
FIELDS = {'lender': dict(ead='lender_ead', loss='lender_claim_loss', ploss='lender_principal_loss'),
          'borrower': dict(ead='borrower_ead', loss='claim_loss', ploss='principal_loss')}


class ComparisonInternalError(AssertionError):
    """An exact identity failed: a defect, never a modelling result."""


def _close(a, b, rtol):
    return abs(a - b) <= rtol * max(1.0, abs(a), abs(b))


def vectors(os_):
    outs = os_.outcomes
    v = dict(default=[o.defaulted for o in outs], year=[o.default_year for o in outs],
             type=[o.default_type for o in outs],
             lender_exposed=[o.lender_exposed_at_default for o in outs],
             lender_loss_positive=[o.lender_loss_positive for o in outs])
    for level, f in FIELDS.items():
        for k, attr in f.items():
            v[f'{level}_{k}'] = [getattr(o, attr) for o in outs]
    return v


def migration_table(a, b):
    t = dict(n00=0, n01=0, n10=0, n11=0)
    for x, y in zip(a, b):
        t[f'n{int(bool(x))}{int(bool(y))}'] += 1
    return t


def borrower_migration(va, vb, horizon):
    t = migration_table(va['default'], vb['default'])
    timing = dict(earlier=0, same_year=0, later=0)
    shifts, types = {}, {}
    new_by_year, avoided_by_year = [0] * horizon, [0] * horizon
    for da, db, ya, yb, ta, tb in zip(va['default'], vb['default'], va['year'], vb['year'],
                                      va['type'], vb['type']):
        if da and db:
            timing['earlier' if yb < ya else 'same_year' if yb == ya else 'later'] += 1
            shifts[str(yb - ya)] = shifts.get(str(yb - ya), 0) + 1
            types.setdefault(ta, {})
            types[ta][tb] = types[ta].get(tb, 0) + 1
        elif db:
            new_by_year[yb - 1] += 1
        elif da:
            avoided_by_year[ya - 1] += 1
    return dict(table=t, common_default_timing=timing,
                common_default_year_shift=dict(sorted(shifts.items(), key=lambda kv: int(kv[0]))),
                common_default_type_change=types, new_defaults_by_year=new_by_year,
                avoided_defaults_by_year=avoided_by_year)


def _delta(a, b):
    if a['value'] is None:
        return undefined(f'undefined_on_baseline:{a["reason"]}')
    if b['value'] is None:
        return undefined(f'undefined_on_alternative:{b["reason"]}')
    return value(b['value'] - a['value'])


def paired_metrics(os_a, os_b, ga=None, gb=None):
    """Δ metrics, migration tables and reconciliation for one alternative."""
    ga = ga or aggregate(os_a)
    gb = gb or aggregate(os_b)
    va, vb = vectors(os_a), vectors(os_b)
    n = len(va['default'])
    out = {}
    for level in LEVELS:
        la, lb = va[f'{level}_loss'], vb[f'{level}_loss']
        pa, pb = va[f'{level}_ploss'], vb[f'{level}_ploss']
        d_el = sum(y - x for x, y in zip(la, lb)) / n
        d_pl = sum(y - x for x, y in zip(pa, pb)) / n
        if level == 'lender':
            ref_a, ref_b = ga['lender'], gb['lender']
            sets_a = ref_a['on_borrower_default_set']
            sets_b = ref_b['on_borrower_default_set']
        else:
            ref_a = ref_b = None
            sets_a, sets_b = ga['borrower'], gb['borrower']
        el_a = ga[level]['expected_loss']
        el_b = gb[level]['expected_loss']
        reconciled = _close(d_el, el_b - el_a, RECONCILE_RTOL) and _close(
            d_pl, gb[level]['expected_principal_loss'] - ga[level]['expected_principal_loss'],
            RECONCILE_RTOL)
        if not reconciled:
            raise ComparisonInternalError(f'{level}: paired ΔEL does not reconcile to the V0.5 EL difference')
        m = dict(expected_loss=dict(baseline=el_a, alternative=el_b, delta=d_el),
                 expected_principal_loss=dict(baseline=ga[level]['expected_principal_loss'],
                                              alternative=gb[level]['expected_principal_loss'],
                                              delta=d_pl),
                 conditional_ead_on_borrower_defaults=dict(
                     baseline=sets_a['conditional_ead'], alternative=sets_b['conditional_ead'],
                     delta=_delta(sets_a['conditional_ead'], sets_b['conditional_ead'])),
                 lgd_exposure_weighted=dict(
                     baseline=sets_a['lgd_exposure_weighted'], alternative=sets_b['lgd_exposure_weighted'],
                     delta=_delta(sets_a['lgd_exposure_weighted'], sets_b['lgd_exposure_weighted'])),
                 reconciled_with_v05_aggregates=True)
        if level == 'lender':
            ea, eb = ref_a['on_lender_exposed_set'], ref_b['on_lender_exposed_set']
            m['conditional_ead_on_lender_exposed_defaults'] = dict(
                baseline=ea['conditional_ead'], alternative=eb['conditional_ead'],
                delta=_delta(ea['conditional_ead'], eb['conditional_ead']))
            for key, flag in (('exposed_at_default_frequency', 'lender_exposed'),
                              ('loss_positive_frequency', 'lender_loss_positive')):
                t = migration_table(va[flag], vb[flag])
                m[key] = dict(baseline=ref_a[key], alternative=ref_b[key],
                              delta=(t['n01'] - t['n10']) / n, migration=t)
        else:
            t = migration_table(va['default'], vb['default'])
            m['default_frequency'] = dict(baseline=ga['borrower']['horizon_default_frequency'],
                                          alternative=gb['borrower']['horizon_default_frequency'],
                                          delta=(t['n01'] - t['n10']) / n)
        out[level] = m
    out['borrower_migration'] = borrower_migration(va, vb, ga['horizon_years'])
    return out, va, vb, ga, gb


def path_level_decomposition(va, vb, level):
    n = len(va['default'])
    ead_a, ead_b = va[f'{level}_ead'], vb[f'{level}_ead']
    la, lb = va[f'{level}_loss'], vb[f'{level}_loss']
    new = avoided = common = exposure = lgd = 0.0
    zero_ead = 0
    for i in range(n):
        da, db = va['default'][i], vb['default'][i]
        if da and db:
            common += lb[i] - la[i]
            ea, eb = ead_a[i], ead_b[i]
            if ea <= TOLERANCE or eb <= TOLERANCE:
                zero_ead += 1
            ra = la[i] / ea if ea > TOLERANCE else 0.0     # internal convention, see module doc
            rb = lb[i] / eb if eb > TOLERANCE else 0.0
            exposure += (eb - ea) * (ra + rb) / 2
            lgd += (rb - ra) * (ea + eb) / 2
        elif db:
            new += lb[i]
        elif da:
            avoided -= la[i]
    total = sum(y - x for x, y in zip(la, lb)) / n
    parts = dict(new_default_effect=new / n, avoided_default_effect=avoided / n,
                 common_default_severity_effect=common / n,
                 common_default_exposure_effect=exposure / n, common_default_lgd_effect=lgd / n)
    if not _close(parts['new_default_effect'] + parts['avoided_default_effect']
                  + parts['common_default_severity_effect'], total, DECOMPOSE_RTOL) or \
            not _close(parts['common_default_exposure_effect'] + parts['common_default_lgd_effect'],
                       parts['common_default_severity_effect'], DECOMPOSE_RTOL):
        raise ComparisonInternalError(f'{level}: path-level decomposition does not reconcile')
    return dict(perspective='path_level (primary)', total_delta_expected_loss=total, **parts,
                common_defaults_with_zero_exposure_on_a_side=zero_ead,
                note=('Exposure/LGD split on common defaults uses l = loss / EAD; where EAD = 0 '
                      'the loss is 0 and l = 0 is an internal computational convention only, '
                      'not an observed or defined LGD.' if zero_ead else None),
                reconciled=True)


def portfolio_shapley(ga, gb, level):
    """Shapley split of ΔEL across PD, conditional EAD and LGD_EW (on the borrower-default set)."""
    def factors(g):
        s = g['lender']['on_borrower_default_set'] if level == 'lender' else g['borrower']
        n = g['path_count']
        if s['default_count'] == 0:
            return None, 'no_defaults'
        if s['lgd_exposure_weighted']['value'] is None:
            return None, s['lgd_exposure_weighted']['reason']
        return (s['default_count'] / n, s['conditional_ead']['value'],
                s['lgd_exposure_weighted']['value']), None
    fa, ra = factors(ga)
    fb, rb = factors(gb)
    if fa is None or fb is None:
        return undefined(f'portfolio decomposition undefined on '
                         f'{"baseline" if fa is None else "alternative"}: {ra or rb}')
    prod = lambda f: f[0] * f[1] * f[2]  # noqa: E731
    phi = [0.0, 0.0, 0.0]
    for order in permutations(range(3)):
        cur = list(fa)
        for k in order:
            before = prod(cur)
            cur[k] = fb[k]
            phi[k] += (prod(cur) - before) / 6
    total = prod(fb) - prod(fa)
    el_delta = gb[level]['expected_loss'] - ga[level]['expected_loss']
    if not _close(sum(phi), total, DECOMPOSE_RTOL) or not _close(total, el_delta, 1e-9):
        raise ComparisonInternalError(f'{level}: portfolio Shapley decomposition does not reconcile')
    return value(dict(perspective='portfolio_shapley (secondary)',
                      pd_effect=phi[0], conditional_ead_effect=phi[1], lgd_effect=phi[2],
                      total_delta_expected_loss=total,
                      factors=dict(baseline=dict(zip(('pd', 'conditional_ead', 'lgd_exposure_weighted'), fa)),
                                   alternative=dict(zip(('pd', 'conditional_ead', 'lgd_exposure_weighted'), fb))),
                      note='Answers a different question from the path-level split; the two '
                           'exposure effects can have opposite signs.'))
