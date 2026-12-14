"""V065 tranche III T7a: batch architecture - cached vs uncached, batch vs single path,
audit on/off, worker counts, cache invalidation, executability of every alternative.
Synthetic data only."""
import unittest

from credit_engine.paths import generate
from credit_engine.timing import subannual_paths as sp
from credit_engine.timing.batch import BatchError, PathBatch, audit_path, evaluate_contract
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.feed import path_feed
from credit_engine.timing.ledger import DatedContract
from credit_engine.timing.outcomes import evaluate_dated_outcome
from tests.dated_helpers import ALL, conv
from tests.dated_risk_helpers import VOL, batch, recovery, shipped_contract, shipped_grid, \
    shipped_timing
from tests.paths_helpers import assumptions, settings
from tests.timing_helpers import base_version


class TestBatchAgreement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(16, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.os = evaluate_contract(cls.dc, cls.b, recovery(cls.b))

    def test_cached_and_uncached_feeds_agree(self):
        fresh = PathBatch(self.b.parent, self.b.sub, self.b.grid)       # empty cache
        again = evaluate_contract(self.dc, fresh, recovery(self.b))
        self.assertEqual(again.fingerprint, self.os.fingerprint)
        self.assertEqual(evaluate_contract(self.dc, fresh, recovery(self.b)).fingerprint,
                         self.os.fingerprint)                          # warm cache

    def test_batch_equals_single_path_and_audit(self):
        for i in (0, 7, 15):
            fd = path_feed(self.b.sub, self.b.parent, self.b.grid, i)
            o, _ = evaluate_dated_outcome(self.dc, fd, self.b.grid, self.b.tax_settings(),
                                          self.b.market(), recovery(self.b))
            self.assertEqual(o.fingerprint, self.os.outcomes[i].fingerprint)
            a = audit_path(self.dc, self.b, recovery(self.b), self.os.path_ids[i],
                           expected=self.os.outcomes[i])
            self.assertIsNotNone(a['result'])                           # audit on: full ledger

    def test_worker_counts_identical(self):
        for w in (1, 2, 4):
            self.assertEqual(evaluate_contract(self.dc, self.b, recovery(self.b),
                                               workers=w).fingerprint, self.os.fingerprint)
        with self.assertRaises(BatchError):
            evaluate_contract(self.dc, self.b, recovery(self.b), workers=0)

    def test_runtime_metadata_excluded_from_identity(self):
        a = evaluate_contract(self.dc, self.b, recovery(self.b), workers=2)
        self.assertNotEqual(a.runtime['workers'], self.os.runtime['workers'])
        self.assertEqual(a.fingerprint, self.os.fingerprint)


class TestCacheInvalidation(unittest.TestCase):
    def test_economic_change_gives_new_feeds_and_outcomes(self):
        b1 = batch(8)
        b2 = batch(8, anchor_scenario='downside')                      # other economics
        self.assertNotEqual(b1.key, b2.key)
        self.assertNotEqual(b1.feed(0).fingerprint, b2.feed(0).fingerprint)
        g = b1.grid
        o1 = evaluate_contract(shipped_contract(g), b1, recovery(b1))
        o2 = evaluate_contract(shipped_contract(g), b2, recovery(b2))
        self.assertNotEqual(o1.shared_basis['parent_path_set'], o2.shared_basis['parent_path_set'])

    def test_foreign_cached_feed_is_detected(self):
        b1, b2 = batch(8), PathBatch(*(lambda x: (x.parent, x.sub, x.grid))(batch(8)))
        other = batch(8, anchor_scenario='downside')
        b2._feeds[0] = other.feed(0)                                     # planted defect
        with self.assertRaises(IdentityMismatchError):
            b2.feed(0)
        self.assertIsNotNone(b1.feed(0))

    def test_timing_change_reexecutes_without_touching_feeds(self):
        b = batch(8)
        before = b.feed(3).fingerprint
        v = base_version()
        d1 = shipped_contract(b.grid, v)
        d2 = DatedContract(v, shipped_timing(v, lag_days=1), b.grid, conv(*ALL))
        self.assertNotEqual(d1.fingerprint, d2.fingerprint)
        o1 = evaluate_contract(d1, b, recovery(b))
        o2 = evaluate_contract(d2, b, recovery(b))
        self.assertNotEqual(o1.fingerprint, o2.fingerprint)
        self.assertEqual(b.feed(3).fingerprint, before)

    def test_grid_mismatch_refused(self):
        b = batch(8)
        other_grid = shipped_grid(horizon='2031-01-01')
        with self.assertRaises(IdentityMismatchError):
            evaluate_contract(shipped_contract(other_grid), b, recovery(b))
        ps = generate(assumptions(), settings(path_count=4))
        with self.assertRaises(Exception):
            PathBatch(ps, sp.generate_subannual(ps, other_grid, VOL), b.grid)


if __name__ == '__main__':
    unittest.main()
