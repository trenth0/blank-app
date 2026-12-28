"""Measure where test time goes (P2-0 planning evidence; changes no test and no product code).

Runs the ordinary unittest suite in one process, in the ordinary order, and records for every test
class: fixture time (setUpClass / setUpModule), test time, and the calls to the two expensive AASC
entry points with a fingerprint of their results, so that repeated identical work can be counted.
The wrappers only observe: arguments and results pass through unchanged.

    python docs/aasc_phase2/evidence/profile_tests.py OUTPUT.json [pattern]
"""
import collections
import hashlib
import importlib
import json
import os
import platform
import sys
import time
import unittest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

NOW = {'class': None}
CALLS = []


def observe(module, name, key):
    inner = getattr(module, name)

    def wrapper(*a, **k):
        t = time.perf_counter()
        out = None
        try:
            out = inner(*a, **k)
            return out
        finally:
            dt = time.perf_counter() - t
            try:
                ident = hashlib.sha256(repr(key(out, *a, **k)).encode()).hexdigest()[:16]
            except Exception:                                    # identity is best effort
                ident = None
            CALLS.append((name, ident, NOW['class'], dt))
    setattr(module, name, wrapper)


class Suite(unittest.TestSuite):
    """Times class and module fixtures, which unittest's own durations leave out."""
    fixture = collections.Counter()

    def _handleClassSetUp(self, test, result):
        cls = f'{type(test).__module__}.{type(test).__qualname__}'
        NOW['class'] = cls
        t = time.perf_counter()
        super()._handleClassSetUp(test, result)
        Suite.fixture[cls] += time.perf_counter() - t

    def _handleModuleFixture(self, test, result):
        t = time.perf_counter()
        super()._handleModuleFixture(test, result)
        Suite.fixture[f'{type(test).__module__} (module)'] += time.perf_counter() - t


class Result(unittest.TextTestResult):
    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.times = []

    def startTest(self, test):
        NOW['class'] = f'{type(test).__module__}.{type(test).__qualname__}'
        self._t = time.perf_counter()
        super().startTest(test)

    def stopTest(self, test):
        self.times.append((test.id(), time.perf_counter() - self._t))
        super().stopTest(test)


def main(out, pattern='test*.py'):
    from credit_engine.aasc import joint
    ev = importlib.import_module('credit_engine.aasc.contractual.evaluate')
    # identical path outcomes and results = the same work done again
    observe(ev, 'execute', lambda out, *a, **k: json.dumps(out[:3], sort_keys=True))
    observe(joint, 'simulate', lambda out, *a, **k: out.record['path_digest'])
    loader = unittest.TestLoader()
    loader.suiteClass = Suite
    t = time.perf_counter()
    suite = loader.discover('tests', pattern=pattern, top_level_dir=ROOT)
    load = time.perf_counter() - t
    runner = unittest.TextTestRunner(resultclass=Result, verbosity=0, stream=open(os.devnull, 'w'))
    t = time.perf_counter()
    r = runner.run(suite)
    wall = time.perf_counter() - t
    json.dump(dict(python=platform.python_version(), cores=os.cpu_count(), load_s=load, wall_s=wall,
                   tests=r.testsRun, skipped=len(r.skipped), failures=len(r.failures),
                   errors=[str(e[0]) for e in r.errors + r.failures],
                   times=r.times, fixtures=dict(Suite.fixture), calls=CALLS), open(out, 'w'))
    print(r.testsRun, len(r.skipped), len(r.failures), len(r.errors), round(wall, 1))


if __name__ == '__main__':
    main(*sys.argv[1:])
