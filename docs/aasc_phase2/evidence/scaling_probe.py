"""Read-only scaling measurements for the AASC Phase II proposal (audit evidence only).

Times the EXISTING engine on synthetic inputs: (1) the canonical annual engine per path versus the
number of facilities and the horizon; (2) the full AASC evaluation (parity on every path) versus
paths and facilities, with the exported record size. Single process; machine-dependent.

    python docs/aasc_phase2/evidence/scaling_probe.py
"""
import copy
import json
import os
import platform
import sys
import time

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import credit_engine as ce                                                      # noqa: E402
from credit_engine.aasc.contractual import evaluate                              # noqa: E402
from tests.test_aasc_t4_credit import SETTINGS, baseline, contract, make, tl     # noqa: E402

A = json.load(open('assumptions.json'))


def best(fn, repeat=3):
    ts = []
    for _ in range(repeat):
        t = time.perf_counter()
        out = fn()
        ts.append(time.perf_counter() - t)
    return min(ts), out


def annual(facs, years, runs=200):
    a = copy.deepcopy(A)
    a['forecast_years'] = years
    s = a['scenarios'] = {'base': a['scenarios']['base']}
    for k, v in s['base']['operating'].items():
        if isinstance(v, list):
            s['base']['operating'][k] = (v + [v[-1]] * years)[:years]
    rr = s['base']['market']['reference_rate']
    s['base']['market']['reference_rate'] = (rr + [rr[-1]] * years)[:years]
    a['financing']['facilities'] = [tl(f'f{i}', 200.0 / facs, maturity=years + 2, rep=i + 1,
                                       rec=1) for i in range(facs)]
    p = ce.prepare_assumptions(a)
    t, _ = best(lambda: [ce.forecast(p, 'base') for _ in range(runs)])
    return 1000 * t / runs


print(f'Python {platform.python_version()}, {os.cpu_count()} cores')
print('\n1. canonical annual engine, ms per deterministic path (minimum of 3)')
for years in (5, 7, 10):
    print(f'  horizon {years:2d}: ' + ', '.join(f'{f} facilities {annual(f, years):.3f}'
                                               for f in (1, 3, 6)))
print('\n2. AASC evaluation (5 years, full parity on every path)')
for n in (250, 500, 1000):
    led, anchors, dl, run = make(n=n)
    b = baseline(anchors)
    for f in (1, 3, 6):
        cv = contract(*[tl(f'f{i}', 300.0 / f, maturity=7, share=0.1, rep=i + 1)
                        for i in range(f)])
        t, rec = best(lambda: evaluate(run, dl, b, cv, SETTINGS), 1)
        mib = len(rec.to_json().encode()) / 2 ** 20
        print(f'  N {n:5d}, facilities {f}: {t:6.2f} s ({1000 * t / n:.2f} ms/path), record '
              f'{mib:.2f} MiB')
