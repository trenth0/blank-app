"""V065 tranche III: batch evaluation of verified paths through the dated engine (T6a/T7a).

PathBatch binds ONE verified annual path set, its verified subannual path set and one time
grid. Path feeds (financing-independent operating allocations and reference rates) are
built once per path and reused for every contract (common random numbers); the feed cache
is keyed by the subannual and parent path-set fingerprints, the grid and the path index,
and every cached feed is re-verified before use. Nothing financing-dependent (taxes, NOL,
cash, obligations, defaults, recoveries) is cached: each contract is executed in full on
each path.

Deterministic parallel execution (TD31): paths are split into fixed contiguous chunks by
index; workers (fork start method, so they inherit the verified path arrays and never
regenerate them) return outcomes that are re-verified and put back in canonical path order.
Worker counts 1, 2 and 4 give identical outcomes and fingerprints. Where the fork start
method is unavailable, workers > 1 is refused (no cross-platform claim).

Memory: the feed cache holds one allocation per path (about 0.3 MB each); for very large
batches PathBatch(cache_feeds=False) builds each feed on use from the verified arrays
(workers then build their own chunk's feeds; paths are never regenerated).

Audit (TD32): batches keep only the minimal outcome (audit off). audit_path() reruns one
path with the same verified inputs and returns the full DatedResult and lender ledger; its
outcome must equal the batch outcome bit for bit.
"""
import multiprocessing as _mp
import threading
import time

from .errors import IdentityMismatchError
from .feed import path_feed
from .ledger import run_dated
from .outcomes import evaluate_dated_outcome, lender_ledger, outcome_from_result, \
    validate_recovery_settings
from .risk import DatedOutcomeSet

_WORK = {}
# _WORK is process-global state read by the (forked) workers. evaluate_contract holds this lock
# for its whole run, so simultaneous calls in one process (for example concurrent requests
# from a dashboard) are serialized and can never see each other's contract or batch. This is a
# guard, not a concurrency feature.
_WORK_LOCK = threading.Lock()


class BatchError(ValueError):
    pass


def _deterministic(parent, sub):
    parent.require_verified()
    vol = parent.metadata['inputs']['settings']['volatility']
    annual = all(float(v) == 0.0 for series in vol.values() for v in series)
    intra = all(float(v) == 0.0 for v in sub.metadata['settings']['volatility'].values())
    return annual and intra


class PathBatch:
    """Read-only after construction: the identity attributes cannot be reassigned, and
    verify() re-derives key, deterministic flag and seed from the verified path sets (it
    also catches a bypass of the read-only guard)."""

    def __init__(self, parent, sub, time_grid, cache_feeds=True):
        parent.require_verified()
        sub.verify(parent, time_grid)
        s = object.__setattr__
        s(self, 'parent', parent)
        s(self, 'sub', sub)
        s(self, 'grid', time_grid)
        s(self, 'key', (sub.fingerprint, parent.fingerprint(), time_grid.fingerprint))
        s(self, '_feeds', {})
        s(self, '_feed_fp', {})                # path index -> fingerprint of the feed built
        s(self, 'cache_feeds', bool(cache_feeds))  # False: build each feed on use
        s(self, 'deterministic_sample', _deterministic(parent, sub))
        s(self, 'seed', int(parent.metadata['inputs']['settings']['seed']))
        s(self, '_frozen', True)

    def __setattr__(self, name, value):
        raise BatchError(f'PathBatch is read-only ({name} cannot be reassigned)')

    def verify(self):
        """Re-derive the batch identity from its verified inputs; raises on any drift."""
        self.parent.require_verified()
        key = (self.sub.fingerprint, self.parent.fingerprint(), self.grid.fingerprint)
        if key != self.key:
            raise IdentityMismatchError('path batch identity does not match its path sets/grid')
        if self.deterministic_sample != _deterministic(self.parent, self.sub) or \
                self.seed != int(self.parent.metadata['inputs']['settings']['seed']):
            raise IdentityMismatchError('path batch deterministic flag or seed was altered')
        return self

    @property
    def path_ids(self):
        return tuple(self.parent.path_ids)

    def feed(self, i):
        """The verified feed of path i, built from the verified path arrays. A cached feed
        is used only if its fingerprint equals the canonical fingerprint recorded when the
        batch built it; an entry without a trusted fingerprint is rejected."""
        f = self._feeds.get(i)
        if f is not None and (i not in self._feed_fp or f.fingerprint != self._feed_fp[i]):
            raise IdentityMismatchError('cached feed has no trusted expected fingerprint or is '
                                        'not the feed built for this path')
        if f is None:
            f = path_feed(self.sub, self.parent, self.grid, i)
            f.verify(self.grid)
            self._register_feed_fp(i, f.fingerprint)
            if self.cache_feeds:
                self._feeds[i] = f          # run_dated re-verifies the feed on every use
        prov = dict(f.provenance)
        if prov.get('subannual_path_set') != self.key[0] or \
                prov.get('parent_path_set') != self.key[1] or \
                prov.get('path_id') != self.parent.path_ids[i]:
            raise IdentityMismatchError('cached feed does not belong to this path batch')
        return f

    def _register_feed_fp(self, i, fp):
        """Record the canonical feed fingerprint of path i (only fingerprints are kept, so
        the uncached memory mode stays memory-light)."""
        old = self._feed_fp.setdefault(i, fp)
        if old != fp:
            raise IdentityMismatchError(f'feed identity of path {i} changed')

    def expected_feed_fp(self, i):
        """Canonical feed fingerprint of path i; derived from the verified arrays (the feed
        is built once and discarded when the cache is off) if not yet recorded."""
        if i not in self._feed_fp:
            self.feed(i)
        return self._feed_fp[i]

    def market(self):
        return self.parent.market

    def tax_settings(self):
        return self.parent.company.tax_loss


def _chunks(n, workers):
    size = -(-n // workers)
    return [(k, min(n, k + size)) for k in range(0, n, size)]


def _run_chunk(bounds):
    w = _WORK
    out = []
    for i in range(*bounds):
        f = w['batch'].feed(i)                     # built from the verified arrays
        o, _ = evaluate_dated_outcome(w['contract'], f, w['batch'].grid,
                                      w['tax'], w['market'], w['rs'])
        out.append((o, f.fingerprint))             # identity travels with the outcome
    return out


def evaluate_contract(contract, batch, recovery_settings, workers=1, label=None,
                      tax_settings=None, market=None):
    """DatedOutcomeSet of `contract` on every path of `batch`, canonical order."""
    batch.verify()
    rs = validate_recovery_settings(recovery_settings)     # always re-derived (TIII-R02)
    if contract.basis['time_grid'] != batch.grid.fingerprint:
        raise IdentityMismatchError('contract prepared for a different time grid')
    if type(workers) is not int or workers < 1:
        raise BatchError('workers must be a positive integer')
    tax = tax_settings if tax_settings is not None else batch.tax_settings()
    mkt = market if market is not None else batch.market()
    n = len(batch.parent.path_ids)
    t0 = time.perf_counter()
    with _WORK_LOCK:                 # serialize: _WORK is process-global (see top of module)
        _WORK.update(contract=contract, batch=batch, tax=tax, market=mkt, rs=rs)
        try:
            if workers == 1 or n < 2:
                outcomes = _run_chunk((0, n))
            else:
                if 'fork' not in _mp.get_all_start_methods():
                    raise BatchError('parallel workers need the fork start method (supported '
                                     'environment: Linux); use workers=1')
                if batch.cache_feeds:
                    for i in range(n):
                        batch.feed(i)                   # build feeds once, before forking
                ctx = _mp.get_context('fork')
                with ctx.Pool(workers) as pool:
                    parts = pool.map(_run_chunk, _chunks(n, workers))
                outcomes = [o for part in parts for o in part]
        finally:
            _WORK.clear()
    for i, (o, fp) in enumerate(outcomes):
        o.verify()
        batch._register_feed_fp(i, fp)             # workers' feed identities (bound to the batch)
    outcomes = [o for o, _ in outcomes]
    runtime = dict(workers=workers, seconds=time.perf_counter() - t0)
    return DatedOutcomeSet(outcomes, contract, batch.grid, batch.path_ids,
                           deterministic_sample=batch.deterministic_sample, seed=batch.seed,
                           label=label, runtime=runtime, batch=batch)


def audit_path(contract, batch, recovery_settings, path_id, expected=None,
               tax_settings=None, market=None, ordering_diagnostics=False):
    """Deterministic single-path replay with the full ledger (TD32). If `expected` (the
    batch outcome) is given, the replayed outcome must be identical. With
    ordering_diagnostics=True a SEPARATE diagnostic run is added (its result identity
    differs by its diagnostics only; the outcome is taken from the plain run)."""
    batch.verify()
    rs = validate_recovery_settings(recovery_settings)
    i = batch.path_ids.index(str(path_id))
    tax = tax_settings if tax_settings is not None else batch.tax_settings()
    mkt = market if market is not None else batch.market()
    o, r = evaluate_dated_outcome(contract, batch.feed(i), batch.grid, tax, mkt, rs,
                                  keep_result=True)
    if expected is not None and expected.fingerprint != o.fingerprint:
        raise IdentityMismatchError(f'audit replay of path {path_id} differs from the batch')
    out = dict(path_id=str(path_id), outcome=o, result=r,
               lender_ledger=lender_ledger(r, o) if r is not None else None)
    if ordering_diagnostics and r is not None:
        out['ordering_diagnostics'] = run_dated(contract, batch.feed(i), batch.grid, tax, mkt,
                                                ordering_diagnostics=True).ordering
    return out


__all__ = ['BatchError', 'PathBatch', 'audit_path', 'evaluate_contract', 'outcome_from_result']
