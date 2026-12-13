"""Seeded coverage experiments for V0.6 paired intervals (V0.6.6).

Synthetic paired populations with KNOWN true differences. Per path: U ~ Uniform(0,1),
baseline default A = 1{U < pA}, alternative default B = 1{U < pB} (the same uniform, so
the pairs are strongly correlated as on shared simulated paths), severity
S ~ Exponential(mean 50), losses L_A = S·A and L_B = k·S·B. True values:
    ΔEL = 50 (k pB - pA),   ΔPD = pB - pA.
Each replication draws N paths and computes the library intervals:
    delta_el_normal     paired SE normal interval (only produced when >= 20 paths change)
    delta_el_bootstrap  shared-index paired bootstrap percentile interval
    delta_pd_newcombe   Newcombe (1998) paired hybrid-score interval
Coverage is reported with its Monte Carlo standard error sqrt(c(1-c)/m) and, for the
normal interval, the fraction of replications in which an interval was produced.

The 93-97% target is a diagnostic for regular populations, not a guarantee. The
per-path loss differences are strongly skewed (mostly zeros plus exponential tails), so
the normal ΔEL interval under-covers in smaller samples (about 93% at N = 500, converging
towards 95% by N = 2,000-8,000); this is reported, not corrected. Rare-event
and degenerate populations are reported, not tuned: discrete outcomes and few events can
give coverage far from nominal, or no interval at all.

    python validation/coverage_v06.py [--reps 1000] [--bootstrap-reps 200]
"""
import argparse
import json
import math
import sys
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from credit_engine.comparison.uncertainty import (paired_bootstrap, paired_frequency,  # noqa: E402
                                                  paired_mean)

POPULATIONS = {
    'regular': dict(pA=0.30, pB=0.36, k=1.15, n=2000),
    'regular_small_sample': dict(pA=0.30, pB=0.36, k=1.15, n=500),
    'rare': dict(pA=0.003, pB=0.005, k=1.10, n=2000),
    'degenerate': dict(pA=0.20, pB=0.20, k=1.00, n=500),     # identical structures
}
MEAN_SEVERITY = 50.0


def truth(p):
    return MEAN_SEVERITY * (p['k'] * p['pB'] - p['pA']), p['pB'] - p['pA']


def _cov(hits, m):
    if m == 0:
        return dict(coverage=None, mc_standard_error=None, replications_with_interval=0)
    c = hits / m
    return dict(coverage=c, mc_standard_error=math.sqrt(c * (1 - c) / m) if 0 < c < 1 else 0.0,
                replications_with_interval=m)


def experiment(name, reps=1000, seed=7, bootstrap=True, bootstrap_reps=200, resamples=200):
    p = POPULATIONS[name]
    true_el, true_pd = truth(p)
    rng = np.random.default_rng(seed)
    hits = dict(normal=0, newcombe=0, boot=0)
    made = dict(normal=0, newcombe=0, boot=0)
    for r in range(reps):
        u = rng.random(p['n'])
        s = rng.exponential(MEAN_SEVERITY, p['n'])
        a = u < p['pA']
        b = u < p['pB']
        la, lb = (s * a).tolist(), (p['k'] * s * b).tolist()
        pm = paired_mean(la, lb, 0.95, 20)
        iv = pm['interval']['value']
        if iv is not None:
            made['normal'] += 1
            hits['normal'] += iv['lower'] <= true_el <= iv['upper']
        table = dict(n11=int(np.sum(a & b)), n01=int(np.sum(~a & b)), n10=int(np.sum(a & ~b)),
                     n00=int(np.sum(~a & ~b)))
        f = paired_frequency(table, 0.95, 20)['interval']['value']
        if f is not None:
            made['newcombe'] += 1
            hits['newcombe'] += f['lower'] <= true_pd <= f['upper']
        if bootstrap and r < bootstrap_reps:
            va = dict(lender_loss=la, borrower_loss=la, default=a.tolist())
            vb = dict(lender_loss=lb, borrower_loss=lb, default=b.tolist())
            st = dict(bootstrap_resamples=resamples, confidence=0.95, rare_event_threshold=20)
            bi = paired_bootstrap(va, [vb], seed * 100003 + r, st, ['b'])['intervals']['b']
            ival = bi['lender_expected_loss']['value']
            made['boot'] += 1
            hits['boot'] += ival['lower'] <= true_el <= ival['upper']
    out = dict(population=name, parameters=p, true_delta_el=true_el, true_delta_pd=true_pd,
               replications=reps,
               delta_el_normal=dict(_cov(hits['normal'], made['normal']),
                                    interval_produced_fraction=made['normal'] / reps),
               delta_pd_newcombe=_cov(hits['newcombe'], made['newcombe']))
    if bootstrap:
        out['delta_el_bootstrap'] = dict(_cov(hits['boot'], made['boot']), resamples=resamples)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--reps', type=int, default=2000)
    ap.add_argument('--bootstrap-reps', type=int, default=300)
    ap.add_argument('--seed', type=int, default=7)
    args = ap.parse_args(argv)
    results = [experiment(n, args.reps, args.seed, True, args.bootstrap_reps) for n in POPULATIONS]
    print(json.dumps(results, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
