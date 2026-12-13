"""V0.6.3 paired statistical uncertainty (decisions V6-D2, V6-D3, V6-D5, V6-D7, V6-D9).

All intervals describe SAMPLING uncertainty given the assumptions; they exclude model,
parameter and calibration uncertainty. No adaptive stopping, no calibration.

ΔEL (V6-D2). With d_i = L_i^B - L_i^A over the N shared paths:
    paired SE              = sd(d) / sqrt(N)           (sample sd, N - 1)
    independent-sample SE  = sqrt(var(L^A)/N + var(L^B)/N)   (hypothetical, for comparison)
    normal interval        mean(d) +/- z SE, ONLY when at least RARE_EVENT_THRESHOLD (20)
                           paths have a material loss difference |d_i| > TOLERANCE;
                           otherwise no normal interval and the estimate is flagged
                           'unreliable_few_changed_paths'. Zero observed differences do not
                           establish a zero population difference.

ΔPD and other paired frequencies (V6-D3): Newcombe (1998) paired hybrid-score interval,
method 10 ("square-and-add" / MOVER with Wilson limits), Statist. Med. 17:2635-2650.
Paired 2x2 table with r = both events, s = alternative only, t = baseline only,
u = neither; p1 = (r+s)/N (alternative), p2 = (r+t)/N (baseline), D = p1 - p2 = (s-t)/N.
(l1,u1), (l2,u2) are Wilson score limits for p1, p2. Correlation term:
    phi = 0 if any of r+s, t+u, r+t, s+u is 0; otherwise phi = C / sqrt(A) with
    A = (r+s)(t+u)(r+t)(s+u), B = ru - st and Newcombe's correction
    C = B - N/2 if B > N/2;  C = 0 if 0 <= B <= N/2;  C = B if B < 0.
    lower = D - sqrt((p1-l1)^2 - 2 phi (p1-l1)(u2-p2) + (u2-p2)^2)
    upper = D + sqrt((p2-l2)^2 - 2 phi (p2-l2)(u1-p1) + (u1-p1)^2)
Never the difference of marginal Wilson bounds. Reference values reproduced in tests:
CAMIS r,s,t,u = 20,15,6,5 -> (0.002602, 0.369943); ratesci x = (1,1,7,12), corc=TRUE ->
(-0.5069, -0.0256).

Paired bootstrap (V6-D5): resample whole paths with risk.uncertainty.bootstrap_index_chunks
(SeedSequence(seed, spawn_key=(2,))); the SAME indices are applied to the baseline and
every alternative, so marginal resamples equal the V0.5 single-set bootstrap under
identical settings. Percentile intervals; zero width is flagged, never certainty.

Multiple alternatives (V6-D7): intervals are MARGINAL (one per alternative vs the
baseline), not simultaneous. Optional Bonferroni: the family is the K alternative-vs-
baseline comparisons of the same statistic; each interval then uses confidence
1 - (1 - confidence)/K.

Tail (V6-D9): mean of d over the worst 1% of paths, k = ceil(0.01 N) LARGEST d values
(largest loss increases). The mean of the k largest values does not depend on how ties
at the boundary are broken. Flagged unreliable when fewer than max(k, 20) paths have a
loss increase. Descriptive only: not regulatory capital, a calibrated expected
shortfall or a risk limit.
"""
import math
from statistics import NormalDist

import numpy as np

from ..facilities import TOLERANCE
from ..risk.aggregate import QUANTILES, quantile, undefined, value
from ..risk.uncertainty import bootstrap_index_chunks, validate_settings, wilson

TAIL_FRACTION = 0.01
TAIL_LABEL = ('Descriptive statistic only: mean incremental loss over the worst 1% of '
              'simulated paths. NOT regulatory capital, a calibrated expected shortfall or an '
              'approved risk limit.')
MARGINAL_NOTE = ('Intervals are marginal: each describes one alternative versus the baseline. '
                 'They are not simultaneous confidence statements across alternatives.')


class ComparisonSettingsError(ValueError):
    pass


def validate_comparison_settings(settings):
    settings = dict(settings or {})
    bonferroni = settings.pop('bonferroni', False)
    if type(bonferroni) is not bool:
        raise ComparisonSettingsError('bonferroni must be true or false')
    econ = settings.pop('economic_loss', None)
    s = validate_settings(settings)
    s['bonferroni'] = bonferroni
    if econ is not None:
        from ..risk.discount import validate_economic_loss_settings
        s['economic_loss'] = validate_economic_loss_settings(econ)
    return s


def z_for(confidence):
    return NormalDist().inv_cdf(0.5 + confidence / 2)


def _sd(x):
    n = len(x)
    mu = sum(x) / n
    return math.sqrt(sum((v - mu) ** 2 for v in x) / (n - 1))


def paired_mean(a, b, confidence, threshold, deterministic=False, identical=False,
                family_size=1, bonferroni=False):
    """Paired ΔEL statistics for per-path values a (baseline) and b (alternative)."""
    n = len(a)
    out = difference_stats([y - x for x, y in zip(a, b)], confidence, threshold, deterministic,
                           identical, family_size, bonferroni)
    if 'standard_error' in out and out['standard_error']['value'] is not None and not identical:
        va, vb = _sd(a) ** 2, _sd(b) ** 2
        out['independent_standard_error'] = value(math.sqrt(va / n + vb / n))
        out['correlation'] = (value(_cov(a, b) / math.sqrt(va * vb)) if va > 0 and vb > 0
                              else undefined('zero_variance_on_a_side'))
    return out


def difference_stats(d, confidence, threshold, deterministic=False, identical=False,
                     family_size=1, bonferroni=False):
    """Mean, paired SE and (when >= threshold paths change materially) a normal interval
    for per-path differences d (V6-D2). Also used for attribution components."""
    n = len(d)
    mean = sum(d) / n
    changed = sum(1 for v in d if abs(v) > TOLERANCE)
    out = dict(estimate=mean, paths=n, paths_with_material_difference=changed,
               increased=sum(1 for v in d if v > TOLERANCE),
               decreased=sum(1 for v in d if v < -TOLERANCE))
    if identical:
        out.update(standard_error=value(0.0), interval=undefined('identical_comparison'),
                   note='identical configurations: the difference is zero by construction')
        return out
    if deterministic:
        out.update(standard_error=undefined('deterministic_sample'),
                   interval=undefined('deterministic_sample'),
                   note='zero volatility for every stochastic factor: a known deterministic '
                        'difference, not a sample estimate')
        return out
    if n < 2:
        out.update(standard_error=undefined('fewer_than_two_paths'),
                   interval=undefined('fewer_than_two_paths'), flags=['unreliable_few_changed_paths'])
        return out
    se = _sd(d) / math.sqrt(n)
    out['standard_error'] = value(se)
    flags = []
    if changed < threshold:
        flags.append('unreliable_few_changed_paths')
        out['interval'] = undefined(f'fewer_than_{threshold}_paths_with_material_difference')
    else:
        z = z_for(confidence)
        out['interval'] = value(dict(lower=mean - z * se, upper=mean + z * se, method='normal',
                                     confidence=confidence))
        if se <= 0:
            flags.append('zero_width_interval_not_certainty')
        if bonferroni and family_size > 1:
            adj = 1 - (1 - confidence) / family_size
            za = z_for(adj)
            out['bonferroni_interval'] = value(dict(lower=mean - za * se, upper=mean + za * se,
                                                    method='normal', confidence=adj,
                                                    family_size=family_size))
    if changed == 0:
        flags.append('zero_observed_differences_not_proof_of_zero_effect')
        out['note'] = ('no path changed materially in this stochastic sample: the zero standard error '
                       'is a sample result, not certainty of a zero population difference')
    out['flags'] = flags
    return out


def _cov(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (n - 1)


def newcombe_paired(r, s, t, u, confidence):
    """Newcombe (1998) method 10 interval for D = p1 - p2 (see module doc)."""
    n = r + s + t + u
    if n == 0:
        return undefined('no_paths')
    z = z_for(confidence)
    p1, p2 = (r + s) / n, (r + t) / n
    w1, w2 = wilson(r + s, n, z)['value'], wilson(r + t, n, z)['value']
    l1, u1, l2, u2 = w1['lower'], w1['upper'], w2['lower'], w2['upper']
    if 0 in (r + s, t + u, r + t, s + u):
        phi = 0.0
    else:
        a = (r + s) * (t + u) * (r + t) * (s + u)
        b = r * u - s * t
        c = b - n / 2 if b > n / 2 else (0.0 if b >= 0 else b)
        phi = c / math.sqrt(a)
    d = p1 - p2
    lower = d - math.sqrt(max(0.0, (p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2))
    upper = d + math.sqrt(max(0.0, (p2 - l2) ** 2 - 2 * phi * (p2 - l2) * (u1 - p1) + (u1 - p1) ** 2))
    return value(dict(lower=max(-1.0, lower), upper=min(1.0, upper), phi=phi,
                      method='Newcombe (1998) paired hybrid score, method 10', confidence=confidence))


def paired_frequency(table, confidence, threshold, deterministic=False, identical=False,
                     family_size=1, bonferroni=False):
    r, s, t, u = table['n11'], table['n01'], table['n10'], table['n00']
    n = r + s + t + u
    out = dict(estimate=(s - t) / n, baseline=(r + t) / n, alternative=(r + s) / n,
               discordant_paths=s + t, table=dict(table))
    if identical:
        out.update(interval=undefined('identical_comparison'),
                   note='identical configurations: zero by construction')
        return out
    if deterministic:
        out.update(interval=undefined('deterministic_sample'))
        return out
    out['interval'] = newcombe_paired(r, s, t, u, confidence)
    if bonferroni and family_size > 1:
        out['bonferroni_interval'] = newcombe_paired(r, s, t, u, 1 - (1 - confidence) / family_size)
    flags = []
    if s + t < threshold:
        flags.append('unreliable_few_discordant_paths')
    if s + t == 0:
        flags.append('no_discordant_paths')
        out['note'] = ('no path changed status: the difference is 0 on this sample; the interval '
                       'reflects sampling uncertainty, and 0 observed changes is not proof of no effect')
    if r + s == 0 and r + t == 0:
        flags.append('zero_events_on_both_sides')
    out['flags'] = flags
    return out


def incremental_distribution(a, b, confidence, threshold, deterministic=False, identical=False):
    """Distribution of per-path differences d = b - a (alternative minus baseline).

    Special cases (V6-D2, review V06-R03): `identical` configurations are zero by
    construction and `deterministic` samples (zero volatility for every stochastic factor)
    carry a known difference; neither has a sampling interval or rare-event flags.
    Stochastic samples keep the Wilson interval and flag few changed paths, few increases
    (rare events) and zero observed differences, which are not proof of a zero effect."""
    n = len(a)
    d = [y - x for x, y in zip(a, b)]
    srt = sorted(d)
    inc = [v for v in d if v > TOLERANCE]
    dec = [v for v in d if v < -TOLERANCE]
    k = max(1, math.ceil(TAIL_FRACTION * n))
    worst = srt[-k:]
    lo, hi = srt[0], srt[-1]
    bins = 20
    width = (hi - lo) / bins if hi > lo else 0.0
    counts = [0] * bins
    if width > 0:
        for v in d:
            counts[min(int((v - lo) / width), bins - 1)] += 1
    changed = len(inc) + len(dec)
    flags, tail_flags, prob = [], [], dict(estimate=len(inc) / n)
    if identical:
        state = 'identical_configuration'
        prob.update(interval=undefined('identical_comparison'),
                    note='identical configurations: zero by construction')
    elif deterministic:
        state = 'deterministic_sample'
        prob.update(interval=undefined('deterministic_sample'),
                    note='zero-volatility sample: a known deterministic difference, not a sample estimate')
    else:
        state = 'stochastic_sample'
        prob['interval'] = wilson(len(inc), n, z_for(confidence))
        if n < 2:
            flags.append('single_path_sample')
        if changed < threshold:
            flags.append('unreliable_few_changed_paths')
        if len(inc) < threshold:
            flags.append('unreliable_rare_increases')
        if changed == 0:
            flags.append('zero_observed_differences_not_proof_of_zero_effect')
        if len(inc) < max(k, threshold):
            tail_flags.append('unreliable_insufficient_loss_increases')
    prob['flags'] = [f for f in flags if f != 'unreliable_few_changed_paths']
    return dict(
        state=state, flags=flags,
        quantile_flags=[f for f in flags if f != 'unreliable_rare_increases'],
        paths=n, increased=len(inc), decreased=len(dec), unchanged=n - len(inc) - len(dec),
        mean=sum(d) / n, median=quantile(srt, 0.5),
        quantiles={str(q): quantile(srt, q) for q in (0.01, 0.05) + QUANTILES[1:-1] + (0.95, 0.99)},
        mean_increase_where_increased=(value(sum(inc) / len(inc)) if inc else undefined('no_increases')),
        mean_decrease_where_decreased=(value(sum(dec) / len(dec)) if dec else undefined('no_decreases')),
        probability_of_increase=prob,
        histogram=(value(dict(bin_edges=[lo + i * width for i in range(bins + 1)], counts=counts))
                   if width > 0 else undefined('all_differences_equal')),
        worst_1pct_mean_increase=dict(
            value=sum(worst) / k, paths_in_tail=k,
            convention=('k = ceil(0.01 N) largest path differences (largest loss increases); '
                        'mean of those k values; ties at the boundary do not change the value'),
            flags=tail_flags, label=TAIL_LABEL))


def paired_bootstrap(vectors_baseline, vectors_alternatives, seed, settings, labels, identical=None):
    """Shared-index paired bootstrap of ΔEL (lender, borrower) and ΔPD for every alternative.
    Returns per-alternative intervals plus the marginal resample means (for the V0.5
    consistency check)."""
    n = len(vectors_baseline['default'])
    B = settings['bootstrap_resamples']
    conf = settings['confidence']
    q = [(1 - conf) / 2, 1 - (1 - conf) / 2]
    sides = [vectors_baseline] + list(vectors_alternatives)
    arrays = [dict(lender=np.array(v['lender_loss'], dtype=float),
                   borrower=np.array(v['borrower_loss'], dtype=float),
                   pd=np.array(v['default'], dtype=float)) for v in sides]
    stats = [{k: np.empty(B) for k in ('lender', 'borrower', 'pd')} for _ in sides]
    for sl, idx in bootstrap_index_chunks(seed, n, B):
        for arr, st in zip(arrays, stats):
            for k in ('lender', 'borrower', 'pd'):
                st[k][sl] = arr[k][idx].sum(1) / n
    out = {}
    thr = settings['rare_event_threshold']
    identical = list(identical) if identical is not None else [False] * len(labels)
    for label, st, arr, same in zip(labels, stats[1:], arrays[1:], identical):
        res = {}
        if same:      # structurally identical: zero by construction, no sampling interval
            for name in ('lender_expected_loss', 'borrower_expected_loss', 'borrower_default_frequency'):
                res[name] = undefined('identical_comparison')
            out[label] = res
            continue
        for k, name in (('lender', 'lender_expected_loss'), ('borrower', 'borrower_expected_loss'),
                        ('pd', 'borrower_default_frequency')):
            diff = st[k] - stats[0][k]
            lo, hi = np.quantile(diff, q)
            changed = int(np.sum(np.abs(arr[k] - arrays[0][k]) > TOLERANCE))
            flags = ['zero_width_not_certainty'] if hi - lo <= 0 else []
            if changed < thr:
                flags.append('unreliable_few_changed_paths')
            if changed == 0:
                flags.append('zero_observed_differences_not_proof_of_zero_effect')
            res[name] = value(dict(lower=float(lo), upper=float(hi), method='paired bootstrap '
                                   'percentile (shared path indices)', confidence=conf,
                                   paths_changed=changed, flags=flags))
            if settings.get('bonferroni') and len(labels) > 1:
                adj = (1 - conf) / len(labels)
                blo, bhi = np.quantile(diff, [adj / 2, 1 - adj / 2])
                res[name]['value']['bonferroni'] = dict(lower=float(blo), upper=float(bhi),
                                                        confidence=1 - adj, family_size=len(labels))
        out[label] = res
    return dict(method='paired nonparametric bootstrap by path with shared indices',
                random_stream=dict(seed=seed, spawn_key=[2], bit_generator='PCG64'),
                resamples=B, intervals=out,
                marginal_resample_means=dict(
                    baseline={k: stats[0][k] for k in ('lender', 'borrower')},
                    alternatives={lab: {k: st[k] for k in ('lender', 'borrower')}
                                  for lab, st in zip(labels, stats[1:])}))
