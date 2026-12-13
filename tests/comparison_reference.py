"""Independent reference calculation for V0.6 paired comparisons.

Written separately from credit_engine.comparison (plain loops, closed forms, no
shared helpers) so the two implementations check each other. The 3-factor Shapley
split uses its closed form: for f = x1 x2 x3 changing from a to b,
    phi_1 = (b1 - a1) [ (a2 a3 + b2 b3) / 3 + (a2 b3 + b2 a3) / 6 ]   (and cyclically).
"""
import math


def reference(os_a, os_b, level='lender'):
    A, B = os_a.outcomes, os_b.outcomes
    n = len(A)
    loss = (lambda o: o.lender_claim_loss) if level == 'lender' else (lambda o: o.claim_loss)
    ead = (lambda o: o.lender_ead) if level == 'lender' else (lambda o: o.borrower_ead)
    r = dict(n00=0, n01=0, n10=0, n11=0, new=0.0, avoided=0.0, common=0.0, exposure=0.0, lgd=0.0)
    diffs = []
    for a, b in zip(A, B):
        da, db = a.default_year is not None, b.default_year is not None
        la, lb = loss(a), loss(b)
        diffs.append(lb - la)
        if da and db:
            r['n11'] += 1
            r['common'] += lb - la
            ea, eb = ead(a), ead(b)
            ra = la / ea if ea > 1e-9 else 0.0
            rb = lb / eb if eb > 1e-9 else 0.0
            r['exposure'] += (eb - ea) * (ra + rb) / 2
            r['lgd'] += (rb - ra) * (ea + eb) / 2
        elif db:
            r['n01'] += 1
            r['new'] += lb
        elif da:
            r['n10'] += 1
            r['avoided'] -= la
        else:
            r['n00'] += 1
    for k in ('new', 'avoided', 'common', 'exposure', 'lgd'):
        r[k] /= n
    mean = sum(diffs) / n
    r['delta_el'] = mean
    r['delta_pd'] = (r['n01'] - r['n10']) / n
    if n > 1:
        r['se'] = math.sqrt(sum((d - mean) ** 2 for d in diffs) / (n - 1)) / math.sqrt(n)
    r['changed'] = sum(1 for d in diffs if abs(d) > 1e-9)

    def factors(outs):
        D = [o for o in outs if o.default_year is not None]
        if not D:
            return None
        tot_ead = sum(ead(o) for o in D)
        if tot_ead <= 0:
            return None
        return (len(D) / n, tot_ead / len(D), sum(loss(o) for o in D) / tot_ead)
    fa, fb = factors(A), factors(B)
    if fa and fb:
        (a1, a2, a3), (b1, b2, b3) = fa, fb
        r['shapley'] = (
            (b1 - a1) * ((a2 * a3 + b2 * b3) / 3 + (a2 * b3 + b2 * a3) / 6),
            (b2 - a2) * ((a1 * a3 + b1 * b3) / 3 + (a1 * b3 + b1 * a3) / 6),
            (b3 - a3) * ((a1 * a2 + b1 * b2) / 3 + (a1 * b2 + b1 * a2) / 6))
    else:
        r['shapley'] = None
    return r


def from_document(entry, level='lender'):
    e = entry
    t = e['migration']['table']
    d = e['decomposition'][level]['path_level']
    u = e['uncertainty']['expected_loss'][level]
    s = e['decomposition'][level]['portfolio_shapley']['value']
    return dict(n00=t['n00'], n01=t['n01'], n10=t['n10'], n11=t['n11'],
                new=d['new_default_effect'], avoided=d['avoided_default_effect'],
                common=d['common_default_severity_effect'], exposure=d['common_default_exposure_effect'],
                lgd=d['common_default_lgd_effect'], delta_el=e['metrics'][level]['expected_loss']['delta'],
                delta_pd=e['metrics']['borrower']['default_frequency']['delta'],
                se=(u['standard_error']['value'] if 'standard_error' in u else None),
                changed=u['paths_with_material_difference'],
                shapley=(s['pd_effect'], s['conditional_ead_effect'], s['lgd_effect']) if s else None)
