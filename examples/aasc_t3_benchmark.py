"""AASC Tranche III joint preview benchmark (synthetic example; prints measured numbers only).

Usage: python examples/aasc_t3_benchmark.py
Measures path generation (gate + sampler + per-draw validation) and the main diagnostics for
4 stochastic drivers (bounded log, bounded upper-log, normal, Student-t nu = 5) x 5 periods.
"""
import platform
import sys
import time
import tracemalloc
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from credit_engine.aasc import AnchorLedger, ForecastLedger, examples          # noqa: E402
from credit_engine.aasc import joint as J                                       # noqa: E402
from credit_engine.aasc import methods as M                                     # noqa: E402

LOW, HIGH = dict(bear=0.1, base=0.5, bull=0.9), dict(bear=0.9, base=0.5, bull=0.1)
SPECS = dict(
    revenue_growth=(LOW, M.default_spec('bounded_piecewise_normal_quantile', support=dict(
        kind='lower', lower=-1.0, upper=None, basis='theoretical'))),
    ebitda_margin=(LOW, M.default_spec('bounded_piecewise_normal_quantile', support=dict(
        kind='upper', lower=None, upper=1.0, basis='theoretical'))),
    reference_rate=(HIGH, M.default_spec()),
    working_capital_pct_incremental_revenue=(HIGH, M.default_spec(
        'piecewise_student_t_quantile', nu=5.0, sources=dict(nu='synthetic benchmark'))))


def main():
    led = ForecastLedger(examples.DEAL_ID)
    led.import_original(examples.synthetic_points(), 'bench', 'synthetic',
                        kind='synthetic_example')
    a = AnchorLedger(led)
    periods = [1, 2, 3, 4, 5]
    for d, (pct, sp) in SPECS.items():
        for p in periods:
            a.set(d, p, pct, 'bench', 'synthetic benchmark approval', 'approved', spec=sp)
    drivers = list(SPECS)
    m = [[1, .5, -.3, -.2], [.5, 1, -.2, -.3], [-.3, -.2, 1, .1], [-.2, -.3, .1, 1]]
    spec = J.build_spec(a, drivers, periods, matrix=m, independence_rationale='none',
                        persistence=dict(method='common_ar1', version=1, phi=0.5,
                                         source='analyst_judgment', rationale='synthetic'))
    print(f'Python {platform.python_version()} on {platform.machine()}; 4 drivers x 5 periods')
    for n in (1000, 10000):
        tracemalloc.start()
        t = time.perf_counter()
        run = J.simulate(a, spec, 1, n, 'illustrative')
        gen = time.perf_counter() - t
        peak = tracemalloc.get_traced_memory()[1] / 1e6
        tracemalloc.stop()
        t = time.perf_counter()
        J.marginal_reconciliation(run)
        J.correlation_diagnostics(run)
        J.temporal_diagnostics(run)
        ev = dict(kind='all', conditions=[dict(driver_id=d, period_index=1,
                                               side=J.adverse_side(d),
                                               threshold=dict(scenario='bear'))
                                          for d in drivers[:2]])
        J.evaluate_event(run, ev)
        diag = time.perf_counter() - t
        print(f'{n:6d} paths ({n * 20:7d} draws): generation {gen:6.2f} s, peak traced memory '
              f'{peak:6.1f} MB, diagnostics {diag:6.2f} s')


if __name__ == '__main__':
    main()
