"""V065 tranche III correction cycle 1 (TIII-R01..R03): targeted regression tests.
Synthetic data only."""
import copy
import dataclasses as dc
import threading
import unittest

from credit_engine.timing.batch import BatchError, PathBatch, audit_path, evaluate_contract
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.outcomes import (DatedRecoverySettingsError, _finish,
                                           evaluate_dated_outcome, outcome_from_result,
                                           validate_recovery_settings)
from credit_engine.timing.risk import DatedOutcomeSet, dated_risk
from credit_engine.timing.taxes import TaxInputError, compute_annual_taxes
from tests.dated_risk_helpers import batch, recovery, shipped_contract, shipped_grid

_set = object.__setattr__


class TestR01OutcomePopulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(12, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.os = evaluate_contract(cls.dc, cls.b, recovery(cls.b))

    def test_reassignment_is_refused(self):
        with self.assertRaises(AttributeError):
            self.os.outcomes = tuple(o for o in self.os.outcomes if o.status != 'refused')
        with self.assertRaises(AttributeError):
            self.os.deterministic_sample = True
        with self.assertRaises(TypeError):
            self.os.shared_basis['recovery_settings'] = 'x'

    def test_bypassed_truncation_or_flag_change_fails_verification(self):
        o = evaluate_contract(self.dc, self.b, recovery(self.b))
        _set(o, 'outcomes', o.outcomes[1:])                      # dropped path, same fingerprint
        with self.assertRaises(IdentityMismatchError):
            dated_risk(o)
        p = evaluate_contract(self.dc, self.b, recovery(self.b))
        _set(p, 'deterministic_sample', not p.deterministic_sample)
        with self.assertRaises(IdentityMismatchError):
            p.verify()
        q = evaluate_contract(self.dc, self.b, recovery(self.b))
        _set(q, 'shared_basis', dict(q.shared_basis, recovery_settings='forged'))
        with self.assertRaises(IdentityMismatchError):
            dated_risk(q)

    def test_constructor_rejects_empty_duplicate_and_subset_populations(self):
        g, outs, ids = self.b.grid, self.os.outcomes, self.os.path_ids
        with self.assertRaises(IdentityMismatchError):
            DatedOutcomeSet([], self.dc, g, [], False, 1)
        with self.assertRaises(IdentityMismatchError):
            DatedOutcomeSet([outs[0], outs[0]], self.dc, g, [ids[0], ids[0]], False, 1)
        with self.assertRaises(IdentityMismatchError):               # caller-chosen subset
            DatedOutcomeSet(outs[:5], self.dc, g, ids[:5], self.b.deterministic_sample,
                            self.b.seed, batch=self.b)
        with self.assertRaises(IdentityMismatchError):               # misordered
            DatedOutcomeSet(outs[::-1], self.dc, g, ids[::-1], self.b.deterministic_sample,
                            self.b.seed, batch=self.b)
        with self.assertRaises(IdentityMismatchError):               # flag/seed disagree
            DatedOutcomeSet(outs, self.dc, g, ids, not self.b.deterministic_sample,
                            self.b.seed, batch=self.b)
        with self.assertRaises(IdentityMismatchError):
            DatedOutcomeSet(outs, self.dc, g, ids, self.b.deterministic_sample,
                            self.b.seed + 1, batch=self.b)

    def test_outcomes_of_another_batch_are_not_accepted_for_this_batch(self):
        other = batch(12, anchor_scenario='severe')
        oo = evaluate_contract(shipped_contract(other.grid), other, recovery(other))
        with self.assertRaises(IdentityMismatchError):
            DatedOutcomeSet(oo.outcomes, shipped_contract(other.grid), other.grid, oo.path_ids,
                            other.deterministic_sample, other.seed, batch=self.b)

    def test_batch_and_custom_populations_are_distinct(self):
        c = DatedOutcomeSet(self.os.outcomes, self.dc, self.b.grid, self.os.path_ids,
                            self.b.deterministic_sample, self.b.seed)
        self.assertEqual(c.population['kind'], 'custom_reference')
        self.assertEqual(self.os.population['kind'], 'verified_batch')
        self.assertNotEqual(c.fingerprint, self.os.fingerprint)

    def test_substituted_feed_is_detected(self):
        b2 = PathBatch(self.b.parent, self.b.sub, self.b.grid)
        b2.feed(0)
        foreign = batch(12, anchor_scenario='severe').feed(0)
        forged = copy.copy(foreign)
        _set(forged, 'provenance', b2.feed(0).provenance)               # same labels
        b2._feeds[0] = forged
        with self.assertRaises(IdentityMismatchError):
            b2.feed(0)

    def test_batch_is_read_only_and_verified(self):
        with self.assertRaises(BatchError):
            self.b.seed = 99
        with self.assertRaises(BatchError):
            self.b.deterministic_sample = True
        b = PathBatch(self.b.parent, self.b.sub, self.b.grid)
        _set(b, 'seed', b.seed + 1)
        with self.assertRaises(IdentityMismatchError):
            evaluate_contract(self.dc, b, recovery(self.b))

    def test_simultaneous_calls_do_not_cross_contaminate(self):
        b2 = batch(8, anchor_scenario='severe')
        d2 = shipped_contract(b2.grid)
        want = (self.os.fingerprint, evaluate_contract(d2, b2, recovery(b2)).fingerprint)
        got = {}

        def run(k, c, bb):
            got[k] = evaluate_contract(c, bb, recovery(bb)).fingerprint
        ts = [threading.Thread(target=run, args=(0, self.dc, self.b)),
              threading.Thread(target=run, args=(1, d2, b2))]
        [t.start() for t in ts]
        [t.join() for t in ts]
        self.assertEqual((got[0], got[1]), want)

    def test_worker_determinism_preserved(self):
        self.assertEqual(evaluate_contract(self.dc, self.b, recovery(self.b), workers=2)
                         .fingerprint, self.os.fingerprint)


class TestR02Validation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(6, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)

    def _stale(self):
        rs = validate_recovery_settings(recovery(self.b))
        rs['recovery_delay_months'] = rs['recovery_delay_months'] + 6   # edited after validation
        return rs

    def test_stale_fingerprint_rejected_everywhere(self):
        rs = self._stale()
        with self.assertRaises(DatedRecoverySettingsError):
            validate_recovery_settings(rs)
        with self.assertRaises(DatedRecoverySettingsError):
            evaluate_dated_outcome(self.dc, self.b.feed(0), self.b.grid, self.b.tax_settings(),
                                   self.b.market(), rs)
        with self.assertRaises(DatedRecoverySettingsError):
            evaluate_contract(self.dc, self.b, rs)
        with self.assertRaises(DatedRecoverySettingsError):
            audit_path(self.dc, self.b, rs, self.b.path_ids[0])
        good = validate_recovery_settings(recovery(self.b))
        _, r = evaluate_dated_outcome(self.dc, self.b.feed(0), self.b.grid,
                                      self.b.tax_settings(), self.b.market(), good,
                                      keep_result=True)
        if r is not None:
            with self.assertRaises(DatedRecoverySettingsError):
                outcome_from_result(r, self.dc, self.b.feed(0), self.b.grid,
                                    self.b.tax_settings(), self.b.market(), rs)

    def test_revalidated_settings_are_accepted_and_discount_edit_detected(self):
        good = validate_recovery_settings(recovery(self.b))
        self.assertEqual(validate_recovery_settings(good)['fingerprint'], good['fingerprint'])
        forged = dict(good, discount_rate=0.5)
        with self.assertRaises(DatedRecoverySettingsError):
            validate_recovery_settings(forged)
        with self.assertRaises(DatedRecoverySettingsError):
            validate_recovery_settings(dict(good, discount_rate=float('nan')))

    def test_public_tax_computation_verifies_the_grid(self):
        alloc = self.b.feed(0).allocation
        other_grid = shipped_grid('2031-01-01')
        with self.assertRaises(TaxInputError):
            compute_annual_taxes(alloc, self.b.tax_settings(),
                                 {fy: 0.0 for fy in self.dc.fiscal_years}, other_grid)
        with self.assertRaises(TypeError):                         # no public bypass keyword
            compute_annual_taxes(alloc, self.b.tax_settings(),
                                 {fy: 0.0 for fy in self.dc.fiscal_years}, self.b.grid,
                                 allocation_verified=True)

    def test_nonfinite_outcome_is_rejected(self):
        o = evaluate_contract(self.dc, self.b, recovery(self.b)).outcomes[0]
        with self.assertRaises(AssertionError):
            _finish(dc.replace(o, unpaid_tax=float('nan')))


if __name__ == '__main__':
    unittest.main()
