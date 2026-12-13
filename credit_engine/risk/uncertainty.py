"""Monte Carlo sampling uncertainty for V0.5 risk metrics (V0.5.1).

All intervals describe SAMPLING uncertainty given the assumptions. They do not
cover model, parameter or calibration uncertainty.

  Wilson score interval        default and event frequencies (well behaved near 0 and 1)
  Monte Carlo standard error   sqrt(p(1-p)/N) for frequencies; sd(L)/sqrt(N) for EL
  seeded bootstrap by path     EL, conditional EAD, exposure-weighted LGD; percentile
                               intervals; random stream = SeedSequence(seed, spawn_key=(2,))
                               (STREAM_BOOTSTRAP); the path-generation stream (key 0) is
                               never touched
  convergence                  running estimates in path order; batch-means standard error
  rare events                  observed event counts always reported; intervals flagged
                               'unreliable_few_events' below the threshold; a zero-width
                               interval is flagged 'zero_width_not_certainty'
  deterministic samples        only when the verified generation settings have zero
                               volatility for every factor (V05-R01): the result is a known
                               deterministic outcome, so intervals are suppressed. Paths that
                               merely coincide (e.g. N = 1) remain a sample
"""
import math
from statistics import NormalDist

import numpy as np

from ..facilities import TOLERANCE
from ..paths.generator import STREAM_BOOTSTRAP, stream
from .aggregate import undefined, value

DEFAULT_SETTINGS = dict(confidence=0.95, bootstrap_resamples=1000, bootstrap_seed=None,
                        rare_event_threshold=20, convergence_points=10, batches=20)


class RiskSettingsError(ValueError):
    pass


def validate_settings(settings):
    s = dict(DEFAULT_SETTINGS)
    unknown = set(settings or {}) - set(DEFAULT_SETTINGS) - {'economic_loss'}
    if unknown:
        raise RiskSettingsError(f'unknown risk settings: {sorted(unknown)}')
    s.update({k: v for k, v in (settings or {}).items() if k != 'economic_loss'})
    if not (isinstance(s['confidence'], float) and 0.5 <= s['confidence'] < 1):
        raise RiskSettingsError('confidence must be a float in [0.5, 1)')
    for k, lo in (('bootstrap_resamples', 100), ('rare_event_threshold', 1),
                  ('convergence_points', 2), ('batches', 2)):
        if type(s[k]) is not int or s[k] < lo:
            raise RiskSettingsError(f'{k} must be an integer >= {lo}')
    if s['bootstrap_seed'] is not None and (type(s['bootstrap_seed']) is not int or s['bootstrap_seed'] < 0):
        raise RiskSettingsError('bootstrap_seed must be null or a non-negative integer')
    return s


def z_value(confidence):
    return NormalDist().inv_cdf(0.5 + confidence / 2)


def wilson(k, n, z):
    if n == 0:
        return undefined('no_paths')
    p = k / n
    den = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / den
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return value(dict(lower=max(0.0, centre - half), upper=min(1.0, centre + half)))


def frequency(k, n, z, deterministic, threshold):
    out = dict(events=k, paths=n, estimate=k / n if n else None,
               standard_error=math.sqrt((k / n) * (1 - k / n) / n) if n else None)
    if deterministic:
        out['interval'] = undefined('deterministic_sample')
        out['note'] = ('zero volatility for every stochastic factor: a known deterministic '
                       'result, not a sample estimate')
        return out
    out['interval'] = wilson(k, n, z)
    flags = []
    if k < threshold:
        flags.append('rare_event_few_observations')
    if k == 0:
        flags.append('zero_events_upper_bound_only')
        out['note'] = ('no events observed in the sample; the true model-implied frequency may '
                       'be positive, up to the interval upper bound')
    if n and k == n:
        flags.append('all_paths_events')
        out['note'] = 'every path has the event; the standard error formula gives 0, which is not certainty'
    out['flags'] = flags
    return out


def _percentile_interval(samples, confidence, events, threshold):
    good = samples[np.isfinite(samples)]
    if good.size == 0:
        return undefined('undefined_in_all_resamples')
    lo, hi = np.quantile(good, [(1 - confidence) / 2, 1 - (1 - confidence) / 2])
    flags = []
    if good.size < samples.size:
        flags.append(f'undefined_in_{samples.size - good.size}_resamples')
    if events < threshold:
        flags.append('unreliable_few_events')
    if hi - lo <= 0:
        flags.append('zero_width_not_certainty')
    return value(dict(lower=float(lo), upper=float(hi), flags=flags))


def bootstrap_index_chunks(seed, n, resamples):
    """Resampled path indices for the bootstrap: yields (slice, indices[m, n]) chunks.

    The ONLY source of bootstrap randomness, from SeedSequence(seed, spawn_key=(2,))
    (STREAM_BOOTSTRAP). V0.5 single-set intervals and V0.6 paired comparisons (decision
    V6-D5) both use it, so the same seed, path count and resample count give the SAME
    resampled paths for the baseline and every alternative."""
    rng = stream(seed, STREAM_BOOTSTRAP)
    chunk = max(1, min(resamples, 2_000_000 // max(n, 1)))
    done = 0
    while done < resamples:
        m = min(chunk, resamples - done)
        yield slice(done, done + m), rng.integers(0, n, size=(m, n))
        done += m


def bootstrap(outcome_set, settings):
    """Seeded nonparametric bootstrap by path (resampling whole paths)."""
    outs = outcome_set.outcomes
    n = len(outs)
    cols = {k: np.array([getattr(o, k) for o in outs], dtype=float) for k in (
        'borrower_ead', 'claim_loss', 'lender_ead', 'lender_claim_loss')}
    dflt = np.array([o.defaulted for o in outs], dtype=float)
    seed = settings['bootstrap_seed']
    if seed is None:
        seed = outcome_set.metadata['path_set']['seed']
    B = settings['bootstrap_resamples']
    stats = {k: np.empty(B) for k in ('borrower_el', 'borrower_cead', 'borrower_lgd', 'lender_el',
                                      'lender_lgd', 'pd')}
    with np.errstate(invalid='ignore', divide='ignore'):
        for s, idx in bootstrap_index_chunks(seed, n, B):
            loss, ead = cols['claim_loss'][idx].sum(1), cols['borrower_ead'][idx].sum(1)
            l_loss, l_ead = cols['lender_claim_loss'][idx].sum(1), cols['lender_ead'][idx].sum(1)
            k = dflt[idx].sum(1)
            stats['borrower_el'][s] = loss / n
            stats['pd'][s] = k / n
            stats['borrower_cead'][s] = np.where(k > 0, ead / k, np.nan)
            stats['borrower_lgd'][s] = np.where(ead > 0, loss / ead, np.nan)
            stats['lender_el'][s] = l_loss / n
            stats['lender_lgd'][s] = np.where(l_ead > 0, l_loss / l_ead, np.nan)
    # Reliability depends on the events that drive each statistic: loss events for EL
    # and LGD, defaults for PD and conditional EAD.
    borrower_losses = int(sum(1 for o in outs if o.claim_loss > TOLERANCE))
    lender_losses = int(sum(1 for o in outs if o.lender_loss_positive))
    events = dict(borrower_el=borrower_losses, borrower_cead=int(dflt.sum()),
                  borrower_lgd=borrower_losses, lender_el=lender_losses,
                  lender_lgd=lender_losses, pd=int(dflt.sum()))
    intervals = {k: _percentile_interval(v, settings['confidence'], events[k],
                                         settings['rare_event_threshold']) for k, v in stats.items()}
    return dict(method='nonparametric bootstrap by path, percentile intervals',
                random_stream=dict(seed=seed, spawn_key=[STREAM_BOOTSTRAP], bit_generator='PCG64'),
                resamples=B, events_underlying=events, intervals=intervals)


def mean_se(values):
    n = len(values)
    if n < 2:
        return undefined('fewer_than_two_paths')
    mu = sum(values) / n
    var = sum((x - mu) ** 2 for x in values) / (n - 1)
    return value(math.sqrt(var / n))


def convergence(outcome_set, settings):
    outs = outcome_set.outcomes
    n = len(outs)
    loss = [o.claim_loss for o in outs]
    dflt = [1.0 if o.defaulted else 0.0 for o in outs]
    points = sorted({max(1, round(n * k / settings['convergence_points']))
                     for k in range(1, settings['convergence_points'] + 1)})
    running = []
    for m in points:
        el = sum(loss[:m]) / m
        pd = sum(dflt[:m]) / m
        running.append(dict(paths=m, expected_loss=el, expected_loss_se=mean_se(loss[:m])['value'],
                            default_frequency=pd,
                            default_frequency_se=math.sqrt(pd * (1 - pd) / m)))
    b = settings['batches']
    if n < 2 * b:
        batch = undefined('too_few_paths_for_batch_means')
    else:
        size = n // b
        means = [sum(loss[i * size:(i + 1) * size]) / size for i in range(b)]
        mu = sum(means) / b
        se = math.sqrt(sum((x - mu) ** 2 for x in means) / (b - 1) / b)
        batch = value(dict(batches=b, batch_size=size, expected_loss_batch_means_se=se,
                           note='paths beyond batches x batch_size are excluded from batch means'))
    return dict(order='path id order (paths are independent draws)', running=running,
                batch_means=batch)


def uncertainty(outcome_set, aggregates, settings):
    meta = outcome_set.metadata
    outs = outcome_set.outcomes
    n = len(outs)
    z = z_value(settings['confidence'])
    det = meta['deterministic_sample']
    thr = settings['rare_event_threshold']
    b, l = aggregates['borrower'], aggregates['lender']
    cumulative_counts = []
    running = 0
    for c in b['annual_default_count']:
        running += c
        cumulative_counts.append(running)
    out = dict(
        confidence=settings['confidence'],
        scope_note='Sampling uncertainty given the assumptions only; excludes model, parameter '
                   'and calibration uncertainty.',
        deterministic_sample=det,
        borrower_horizon_default_frequency=frequency(b['default_count'], n, z, det, thr),
        borrower_annual_default_frequency=[frequency(k, n, z, det, thr) for k in b['annual_default_count']],
        borrower_cumulative_default_frequency=[frequency(k, n, z, det, thr) for k in cumulative_counts],
        borrower_loss_positive_frequency=frequency(b['loss_positive_count'], n, z, det, thr),
        lender_exposed_at_default_frequency=frequency(l['exposed_at_default_count'], n, z, det, thr),
        lender_loss_positive_frequency=frequency(l['loss_positive_count'], n, z, det, thr),
        borrower_expected_loss_se=(undefined('deterministic_sample') if det else
                                   mean_se([o.claim_loss for o in outs])),
        lender_expected_loss_se=(undefined('deterministic_sample') if det else
                                 mean_se([o.lender_claim_loss for o in outs])),
        rare_event_threshold=thr,
        rare_event_warning=_rare_warning(b, l, thr),
    )
    if det:
        out['bootstrap'] = undefined('deterministic_sample')
        out['convergence'] = undefined('deterministic_sample')
    else:
        out['bootstrap'] = bootstrap(outcome_set, settings)
        out['convergence'] = convergence(outcome_set, settings)
    return out


def _rare_warning(b, l, thr):
    msgs = []
    for label, k in (('borrower defaults', b['default_count']),
                     ('borrower loss events', b['loss_positive_count']),
                     ('lender exposed defaults', l['exposed_at_default_count']),
                     ('lender loss events', l['loss_positive_count'])):
        if k < thr:
            msgs.append(f'only {k} {label} observed (< {thr}): estimates and intervals for '
                        'this quantity are unreliable; increase the path count')
    return msgs or None
