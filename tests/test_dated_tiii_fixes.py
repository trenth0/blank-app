"""V065 tranche III correction cycle 1 (TIII-R01..R03): targeted regression tests.
Synthetic data only."""
import copy
import dataclasses as dc
import threading
import unittest

from credit_engine.timing.batch import BatchError, PathBatch, audit_path, evaluate_contract
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.feed import PathFeed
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


# ------------------------------------------------------------------ R03
from credit_engine.comparison.attribution import ChangeGroup, _build            # noqa: E402
from credit_engine.timing import compare as cmp_mod                              # noqa: E402
from credit_engine.timing.compare import (DatedComparisonRefused, attribute_dated,  # noqa: E402
                                          compare_dated, rebind_timing,
                                          resolution_reconciliation)
from credit_engine.timing.ledger import DatedContract                            # noqa: E402
from tests.dated_helpers import ALL, conv                                        # noqa: E402
from tests.dated_risk_helpers import shipped_timing                              # noqa: E402
from tests.test_dated_compare import GROUPS, ch                                  # noqa: E402
from tests.timing_helpers import base_version                                    # noqa: E402

FAST = dict(bootstrap_resamples=200)


class TestR03Attribution(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(12)                                    # mild paths
        cls.v = base_version()
        cls.t = shipped_timing(cls.v)
        cls.rs = recovery(cls.b)
        full_v = _build(cls.v, GROUPS, [0, 1])
        cls.full_dc = DatedContract(full_v, rebind_timing(cls.t, full_v), cls.b.grid, conv(*ALL))
        cls.full = evaluate_contract(cls.full_dc, cls.b, cls.rs)

    def run_attr(self, groups, **kw):
        return attribute_dated(self.v, self.t, groups, self.b, self.rs, conv(*ALL),
                               settings=FAST, **kw)

    def test_same_term_different_values_is_refused(self):
        g = [ChangeGroup('s1', (ch('second_lien_tl', 'interest/cash_spread', 0.085),)),
             ChangeGroup('s2', (ch('second_lien_tl', 'interest/cash_spread', 0.095),))]
        with self.assertRaises(DatedComparisonRefused) as e:
            self.run_attr(g)
        self.assertIn('change the same terms', ' '.join(e.exception.reasons))

    def test_parent_child_overlap_is_refused(self):
        g = [ChangeGroup('child', (ch('second_lien_tl', 'interest/cash_spread', 0.085),)),
             ChangeGroup('parent', (ch('second_lien_tl', 'interest',
                                       {'cash_spread': 0.09}),))]
        with self.assertRaises(DatedComparisonRefused):
            self.run_attr(g)

    def test_grouping_and_budget_validation(self):
        two = (ch('second_lien_tl', 'interest/cash_spread', 0.085),
               ch('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05))
        with self.assertRaises(DatedComparisonRefused):          # undocumented multi-change group
            self.run_attr([ChangeGroup('bundle', two)])
        for bad in (1, 'x', 2.5, True):
            with self.assertRaises(DatedComparisonRefused):
                self.run_attr(GROUPS, max_evaluations=bad)
        with self.assertRaises(DatedComparisonRefused) as e:     # 4 subsets > 3
            self.run_attr(GROUPS, max_evaluations=3)
        self.assertIsNotNone(e.exception.basis)
        with self.assertRaises(DatedComparisonRefused):
            self.run_attr([])
        with self.assertRaises(DatedComparisonRefused):
            self.run_attr([GROUPS[0], ChangeGroup('spread', GROUPS[1].changes)])   # duplicate id

    def test_no_full_enumeration_above_the_limit(self):
        old = cmp_mod.MAX_SHAPLEY_GROUPS
        cmp_mod.MAX_SHAPLEY_GROUPS = 1
        try:
            doc = self.run_attr(GROUPS)
        finally:
            cmp_mod.MAX_SHAPLEY_GROUPS = old
        self.assertEqual(doc['evaluations'], 4)                  # empty, full, 2 singles
        self.assertTrue(doc['status'].startswith('partial'))

    def test_valid_attribution_carries_full_basis(self):
        doc = self.run_attr(GROUPS, alternative=self.full)
        self.assertEqual(doc['status'], 'exact_shapley')
        for k in ('groups_fingerprint', 'baseline_version', 'timing', 'path_batch',
                  'economic_inputs', 'recovery_settings', 'conventions', 'settings',
                  'max_evaluations', 'supplied_alternative'):
            self.assertIn(k, doc['basis'])
        self.assertEqual(doc['basis']['supplied_alternative'], self.full.fingerprint)

    def test_refusal_document_carries_basis(self):
        upsize = ChangeGroup('upsize', (ch('first_lien_tl', 'principal/opening_funded', 220.0),))
        doc = self.run_attr([upsize])
        self.assertEqual(doc['status'], 'refused')
        self.assertIn('recovery_settings', doc['basis'])
        self.assertTrue(any(not r['feasible'] for r in doc['feasibility']))

    def test_alternative_with_coincident_losses_but_wrong_basis(self):
        zeros = [o.lender_claim_loss for o in self.full.adapter().outcomes]
        # (a) other recovery settings, identical (zero) losses
        wrong_rs = evaluate_contract(self.full_dc, self.b, recovery(self.b, months=3))
        if any(zeros) or wrong_rs.fingerprint == self.full.fingerprint:
            self.skipTest('fixture has defaults; coincident losses need a no-default batch')
        with self.assertRaises(DatedComparisonRefused) as e:
            self.run_attr(GROUPS, alternative=wrong_rs)
        self.assertIsNotNone(e.exception.basis)
        # (b) a different contract (only the spread change) with the same zero losses
        v1 = _build(self.v, GROUPS, [0])
        dc1 = DatedContract(v1, rebind_timing(self.t, v1), self.b.grid, conv(*ALL))
        other = evaluate_contract(dc1, self.b, self.rs)
        with self.assertRaises(DatedComparisonRefused):
            self.run_attr(GROUPS, alternative=other)
        # (c) not an outcome set
        with self.assertRaises(DatedComparisonRefused):
            self.run_attr(GROUPS, alternative=[0.0] * 12)

    def test_truncated_alternative_is_rejected(self):
        t = evaluate_contract(self.full_dc, self.b, self.rs)
        _set(t, 'outcomes', t.outcomes[:-1])
        with self.assertRaises(DatedComparisonRefused):
            self.run_attr(GROUPS, alternative=t)


class TestR03Comparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(12)
        cls.dc = shipped_contract(cls.b.grid)
        cls.base = evaluate_contract(cls.dc, cls.b, recovery(cls.b))

    def test_labels_and_collections_are_validated(self):
        with self.assertRaises(DatedComparisonRefused):
            compare_dated(self.base, [])
        with self.assertRaises(DatedComparisonRefused):
            compare_dated(self.base, [self.base, self.base], labels=['only_one'])
        with self.assertRaises(DatedComparisonRefused):
            compare_dated(self.base, [self.base, self.base], labels=['a', 'a'])
        with self.assertRaises(DatedComparisonRefused):
            compare_dated(self.base, [self.base], labels=[''])

    def test_every_alternative_is_verified(self):
        t = evaluate_contract(self.dc, self.b, recovery(self.b))
        _set(t, 'outcomes', t.outcomes[:-1])
        _set(t, 'path_ids', t.path_ids[:-1])
        with self.assertRaises(DatedComparisonRefused):
            compare_dated(self.base, [t])

    def test_custom_reference_and_batch_populations_never_compare(self):
        c = DatedOutcomeSet(self.base.outcomes, self.dc, self.b.grid, self.base.path_ids,
                            self.b.deterministic_sample, self.b.seed)
        with self.assertRaises(DatedComparisonRefused):
            compare_dated(self.base, [c])

    def test_reconciliation_is_labelled_unverified(self):
        annual = dict(borrower=dict(horizon_default_frequency=0.0, expected_loss=0.0,
                                    annual_default_count=[]))
        rep = resolution_reconciliation(annual, dated_risk(self.base))
        self.assertEqual(rep['verification']['status'], 'unverified_side_by_side')
        self.assertIn('UNVERIFIED', rep['label'])


class TestR01bFeedIdentity(unittest.TestCase):
    """Exact per-path feed identity in cached and uncached execution."""

    @classmethod
    def setUpClass(cls):
        cls.b0 = batch(12, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b0.grid)
        cls.good = evaluate_contract(cls.dc, cls.b0, recovery(cls.b0)).fingerprint

    def fresh(self, cache):
        return PathBatch(self.b0.parent, self.b0.sub, self.b0.grid, cache_feeds=cache)

    def forged_feed(self, b, i):
        foreign = batch(12, anchor_scenario='severe').feed(i)    # valid but different economics
        f = PathFeed(foreign.allocation, foreign.rate_months, b.grid,
                     dict(b.feed(i).provenance))                  # valid feed, copied labels
        assert f.fingerprint != b.feed(i).fingerprint
        return foreign, f

    def test_cold_cache_insertion_is_rejected(self):
        b = self.fresh(True)
        _, forged = self.forged_feed(self.fresh(True), 0)
        b._feeds[0] = forged                                      # no trusted fingerprint
        with self.assertRaises(IdentityMismatchError):
            b.feed(0)

    def test_uncached_full_population_substitution_is_rejected(self):
        b = self.fresh(False)
        os_ = evaluate_contract(self.dc, b, recovery(b))
        self.assertEqual(os_.fingerprint, self.good)
        self.assertEqual(b._feeds, {})                            # memory option preserved
        ref = self.fresh(True)
        _, forged = self.forged_feed(ref, 3)
        o = evaluate_dated_outcome(self.dc, forged, b.grid, b.tax_settings(), b.market(),
                                   recovery(b))[0]
        outs = list(os_.outcomes)
        outs[3] = o
        fresh_uncached = self.fresh(False)                        # nothing recorded yet
        with self.assertRaises(IdentityMismatchError):
            DatedOutcomeSet(outs, self.dc, b.grid, os_.path_ids, b.deterministic_sample,
                            b.seed, batch=fresh_uncached)
        with self.assertRaises(IdentityMismatchError):            # also on a used batch
            DatedOutcomeSet(outs, self.dc, b.grid, os_.path_ids, b.deterministic_sample,
                            b.seed, batch=b)

    def test_positive_controls_uncached_parallel_and_public_construction(self):
        for cache, workers in ((False, 1), (False, 2), (True, 2)):
            b = self.fresh(cache)
            os_ = evaluate_contract(self.dc, b, recovery(b), workers=workers)
            self.assertEqual(os_.fingerprint, self.good)
            self.assertEqual(len(b._feed_fp), 12)                 # only fingerprints kept
            if not cache:
                self.assertEqual(b._feeds, {})
        b = self.fresh(False)                                     # genuine public construction
        again = DatedOutcomeSet(os_.outcomes, self.dc, b.grid, os_.path_ids,
                                b.deterministic_sample, b.seed, batch=b)
        self.assertEqual(again.fingerprint, self.good)


if __name__ == '__main__':
    unittest.main()
