"""V065 tranche III T6a: dated risk aggregation (V065-RISK-1), statuses and completeness,
deterministic parallel evaluation and audit replay. Synthetic data only."""
import datetime as dt
import unittest

from credit_engine.timing.batch import audit_path, evaluate_contract
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.outcomes import evaluate_dated_outcome, validate_recovery_settings
from credit_engine.timing.risk import DatedOutcomeSet, dated_risk
from tests.dated_helpers import CLOSED_MARKET, NO_TAX, feed, py
from tests.dated_risk_helpers import batch, recovery, shipped_contract
from tests.test_dated_outcomes import rec_settings, t8_inputs

D = dt.date
FAST = dict(bootstrap_resamples=200)


def custom_set(dc, g, feeds, rs):
    outs = [evaluate_dated_outcome(dc, f, g, NO_TAX, CLOSED_MARKET, rs)[0] for f in feeds]
    return DatedOutcomeSet(outs, dc, g, [o.path_id for o in outs], deterministic_sample=False,
                           seed=7)


class TestCompletenessPolicy(unittest.TestCase):
    def test_refused_path_blocks_population_estimates(self):
        from tests.test_dated_review_fixes import maturity_case  # noqa: F401 (fixture shape)
        from tests.dated_helpers import (ALL, conv, fac_timing, financing, grid, revolver,
                                         sched, term_loan, timing, version)
        from credit_engine.timing.ledger import DatedContract
        g = grid('2027-01-01', '2028-01-01')
        fin = financing([term_loan('A', 100.0, spread=0.0, maturity_year=1, repayment_priority=2),
                         revolver('R', commitment=100.0, spread=0.0, fee=0.0, maturity_year=5)])
        ft = {'A': fac_timing('2027-01-01', '2027-10-01', 'ACT/360',
                              sched(3, '2027-10-01', first='short')),
              'R': fac_timing('2027-01-01', '2031-12-31', 'ACT/360',
                              sched(3, '2031-12-31', first='short'))}
        v = version(fin, 1)
        dc = DatedContract(v, timing(v, ft), g, conv(*ALL))
        feeds = [feed(g, [py(1)], 0.0, opening_cash=c, label=f'p{i}')
                 for i, c in enumerate((200.0, 0.0, 200.0))]
        rs = rec_settings('normalized_ebitda', normalized=50.0, rate=None, months=0)
        os_ = custom_set(dc, g, feeds, rs)
        r = dated_risk(os_, FAST)
        self.assertEqual(r['status_counts'], dict(performing=2, defaulted=0,
                                                  default_recovery_undetermined=0, refused=1))
        self.assertFalse(r['complete_population'])
        self.assertIsNone(r['population_estimates']['value'])
        self.assertEqual(r['refused_paths'][0]['path_id'], 'p1')
        self.assertIn('undrawn availability', r['refused_paths'][0]['reason'])
        self.assertNotIn('borrower_default', r)
        self.assertNotIn('losses', r)
        self.assertIn('PARTIAL', r['partial_diagnostics']['label'])

    def test_undetermined_recovery_keeps_pd_and_nulls_losses(self):
        dc, _, g = t8_inputs(0.0, history=False)
        feeds = [feed(g, [py(1, revenue=18.0, other=18.0)], 0.0, opening_cash=c, label=f'p{i}')
                 for i, c in enumerate((7.209722222222222, 1000.0))]
        os_ = custom_set(dc, g, feeds, rec_settings())
        r = dated_risk(os_, FAST)
        self.assertTrue(r['complete_population'])
        self.assertFalse(r['recovery_complete'])
        self.assertEqual(r['borrower_default']['default_count'], 1)
        self.assertEqual(r['borrower_default']['default_frequency'], 0.5)
        self.assertIsNone(r['losses']['value'])
        self.assertEqual(r['missing_recovery']['count'], 1)
        self.assertAlmostEqual(r['missing_recovery']['affected_lender_ead'], 40.30, places=9)
        self.assertAlmostEqual(r['borrower_default']['conditional_ead']['value'],
                               100.75 + 50 + 50 * 0.11 / 12, places=9)


class TestDatedRiskOnStochasticPaths(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(60, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.os = evaluate_contract(cls.dc, cls.b, recovery(cls.b))
        cls.r = dated_risk(cls.os, FAST)

    def test_identities_and_counts(self):
        r, os_ = self.r, self.os
        self.assertTrue(r['complete_population'] and r['recovery_complete'])
        k = sum(1 for o in os_.outcomes if o.defaulted)
        self.assertGreater(k, 0)
        n = len(os_.outcomes)
        b = r['losses']['value']['borrower']
        self.assertEqual(b['default_count'], k)
        self.assertAlmostEqual(r['borrower_default']['default_frequency'], k / n)
        self.assertTrue(b['identity']['holds'])
        self.assertTrue(r['losses']['value']['lender']['on_borrower_default_set']['identity']['holds'])
        el = sum(o.claim_loss or 0.0 for o in os_.outcomes) / n
        self.assertAlmostEqual(b['expected_loss'], el, places=10)
        lgd = sum(o.claim_loss for o in os_.outcomes if o.defaulted) / \
            sum(o.borrower_ead for o in os_.outcomes if o.defaulted)
        self.assertAlmostEqual(b['lgd_exposure_weighted']['value'], lgd, places=12)
        self.assertEqual(sum(r['default_timing']['default_count_by_fiscal_year']), k)
        self.assertEqual(sum(r['default_timing']['default_type_totals'].values()), k)
        self.assertEqual(sum(r['default_timing']['default_count_by_calendar_month'].values()), k)
        self.assertIsNotNone(r['uncertainty']['bootstrap'])
        self.assertEqual(r['scope']['kind'], self.dc.evaluation_scope[0])

    def test_deterministic_workers_and_audit_replay(self):
        fps = {w: evaluate_contract(self.dc, self.b, recovery(self.b), workers=w).fingerprint
               for w in (2, 4)}
        self.assertEqual(set(fps.values()), {self.os.fingerprint})
        o = next(x for x in self.os.outcomes if x.defaulted)
        a = audit_path(self.dc, self.b, recovery(self.b), o.path_id, expected=o)
        self.assertEqual(a['outcome'].fingerprint, o.fingerprint)
        self.assertEqual(a['result'].default['date'], o.default_date)
        self.assertTrue(any(row[3] == 'recovery' for row in a['lender_ledger'])
                        or o.lender_recovery == 0)

    def test_set_identity_is_checked(self):
        outs = list(self.os.outcomes)
        with self.assertRaises(IdentityMismatchError):
            DatedOutcomeSet(outs[::-1], self.dc, self.b.grid, self.os.path_ids, False, 1)
        other = evaluate_dated_outcome(self.dc, self.b.feed(0), self.b.grid,
                                       self.b.tax_settings(), self.b.market(),
                                       recovery(self.b, months=3))[0]
        with self.assertRaises(IdentityMismatchError):
            DatedOutcomeSet([other] + outs[1:], self.dc, self.b.grid, self.os.path_ids, False, 1)


class TestDeterministicSample(unittest.TestCase):
    def test_zero_volatility_suppresses_intervals(self):
        zero = dict(schema_version='V065-PATHS-1',
                    volatility=dict(revenue=0.0, ebitda_margin=0.0, reference_rate=0.0))
        b = batch(3, vol=zero, volatility=dict(revenue=0.0, ebitda_margin=0.0,
                                                reference_rate=0.0))
        self.assertTrue(b.deterministic_sample)
        r = dated_risk(evaluate_contract(shipped_contract(b.grid), b, recovery(b)), FAST)
        self.assertTrue(r['deterministic_sample'])
        self.assertIsNone(r['uncertainty']['bootstrap']['value'])
        b2 = batch(3)
        self.assertFalse(b2.deterministic_sample)


if __name__ == '__main__':
    unittest.main()
