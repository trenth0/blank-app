"""V065 tranche III T6b: dated paired comparison (TD25), T12, attribution, resolution
reconciliation. Synthetic data only."""
import datetime as dt
import unittest

from credit_engine.comparison.attribution import ChangeGroup, _build
from credit_engine.comparison.paired import (borrower_migration, migration_table,
                                             path_level_decomposition)
from credit_engine.contracts.changes import ChangeRequest
from credit_engine.risk import evaluate_contract_outcomes
from credit_engine.risk.aggregate import aggregate
from credit_engine.timing.batch import evaluate_contract
from credit_engine.timing.compare import (DatedComparisonRefused, attribute_dated, compare_dated,
                                          rebind_timing, resolution_reconciliation)
from credit_engine.timing.ledger import DatedContract
from credit_engine.timing.outcomes import evaluate_dated_outcome
from credit_engine.timing.risk import dated_risk
from tests.dated_helpers import (ALL, CLOSED_MARKET, NO_TAX, conv, fac_timing, feed, financing,
                                 grid, py, sched, term_loan, timing, version)
from tests.dated_risk_helpers import batch, recovery, shipped_contract, shipped_timing
from tests.test_dated_outcomes import rec_settings
from tests.timing_helpers import base_version

D = dt.date
FAST = dict(bootstrap_resamples=200)


def ch(fid, field, value):
    return ChangeRequest(operation='set_facility_term', facility_id=fid, field=field, value=value,
                         reason='synthetic', requested_by='test analyst')


GROUPS = [ChangeGroup('spread', (ch('second_lien_tl', 'interest/cash_spread', 0.085),)),
          ChangeGroup('amort', (ch('first_lien_tl', 'amortization/pct_of_original_per_year',
                                   0.05),))]


# ------------------------------------------------------------------ T12
def t12_default_quarter(flows, debt_service):
    """Run one T12 path through the dated ledger; returns the default quarter or None."""
    rev = [0.0] * 12
    oth = [0.0] * 12
    for q, f in enumerate(flows):
        (rev if f >= 0 else oth)[3 * q] = abs(f)
    op = dict(monthly_forecasts=dict(
        revenue=dict(mode='reconciled_values', values_by_fiscal_year={'2026': [0.0] * 12,
                                                                      '2027': rev}),
        other_operating_cash_costs=dict(mode='reconciled_values',
                                        values_by_fiscal_year={'2026': [0.0] * 12, '2027': oth})))
    g = grid('2026-12-31', '2028-01-01', operating=op)
    fd = feed(g, [py(1), py(2, revenue=sum(rev), other=sum(oth))], 0.0, opening_cash=2.0)
    fin = financing([term_loan('A', 100.0, spread=debt_service * 4 / 100, maturity_year=3,
                               lender_share=1.0)])
    ft = {'A': fac_timing('2026-12-31', '2028-12-31', '30E/360_ISDA', sched(3, '2028-12-31'))}
    v = version(fin, 2)
    dc = DatedContract(v, timing(v, ft), g, conv('phase_order', 'segment_allocation_30_360'))
    o, _ = evaluate_dated_outcome(dc, fd, g, NO_TAX, CLOSED_MARKET,
                                  rec_settings('normalized_ebitda', normalized=50.0, multiple=1.0,
                                               cost=0.0, priority=0.0, rate=None, months=0))
    return None if not o.defaulted else (o.default_date.month - 1) // 3 + 1


class TestT12(unittest.TestCase):
    PATHS = {'P1': [5, 5, 5, 5], 'P2': [2, -1, 4, 8], 'P3': [6, 6, -4, -6], 'P4': [3, 3, 3, 3]}

    def test_reference_case(self):
        qa = [t12_default_quarter(f, 4.0) for f in self.PATHS.values()]
        qb = [t12_default_quarter(f, 3.0) for f in self.PATHS.values()]
        self.assertEqual(qa, [None, 2, 3, 3])                       # from the dated ledger
        self.assertEqual(qb, [None, 2, 4, None])
        da, db = [q is not None for q in qa], [q is not None for q in qb]
        self.assertEqual(migration_table(da, db), dict(n00=1, n01=0, n10=1, n11=2))
        n = 4
        self.assertEqual((sum(da) / n, sum(db) / n), (0.75, 0.5))
        self.assertEqual((sum(db) - sum(da)) / n, -0.25)
        # illustrative T12 loss: exposure 100, LGD 50% per default (estimator reference)
        va = dict(default=da, year=qa, type=['payment_default' if x else None for x in da],
                  lender_ead=[100.0 * x for x in da], lender_loss=[50.0 * x for x in da])
        vb = dict(default=db, year=qb, type=['payment_default' if x else None for x in db],
                  lender_ead=[100.0 * x for x in db], lender_loss=[50.0 * x for x in db])
        self.assertEqual((sum(va['lender_loss']) / n, sum(vb['lender_loss']) / n), (37.5, 25.0))
        dec = path_level_decomposition(va, vb, 'lender')
        self.assertEqual(dec['total_delta_expected_loss'], -12.5)
        self.assertEqual(dec['avoided_default_effect'], -12.5)
        self.assertEqual((dec['new_default_effect'], dec['common_default_severity_effect']),
                         (0.0, 0.0))
        mig = borrower_migration(va, vb, 4)
        self.assertEqual(mig['common_default_timing'], dict(earlier=0, same_year=1, later=1))


# ------------------------------------------------------------------ comparisons on real paths
class TestDatedComparison(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(40, anchor_scenario='downside')
        cls.v = base_version()
        cls.dc = shipped_contract(cls.b.grid, cls.v)
        cls.base = evaluate_contract(cls.dc, cls.b, recovery(cls.b), label='base')
        alt_v = _build(cls.v, GROUPS, [0, 1])
        cls.alt_dc = DatedContract(alt_v, rebind_timing(shipped_timing(cls.v), alt_v),
                                   cls.b.grid, conv(*ALL))
        cls.alt = evaluate_contract(cls.alt_dc, cls.b, recovery(cls.b), label='alt')

    def test_paired_metrics_and_identities(self):
        doc = compare_dated(self.base, [self.alt], ['alt'], FAST)
        e = doc['alternatives'][0]
        m = e['losses']['value']['metrics']
        for lvl in ('lender', 'borrower'):
            el_a = sum(o.claim_loss if lvl == 'borrower' else o.lender_claim_loss
                       for o in self.base.outcomes if o.defaulted) / 40
            self.assertAlmostEqual(m[lvl]['expected_loss']['baseline'], el_a, places=10)
            dec = e['losses']['value']['decomposition'][lvl]['path_level']
            self.assertTrue(dec['reconciled'])
        t = e['borrower_default_migration']['table']
        self.assertEqual(sum(t.values()), 40)
        tm = e['timing_migration']
        self.assertEqual(tm['earlier'] + tm['same_date'] + tm['later'], tm['common_defaults'])
        self.assertIsNotNone(doc['bootstrap']['value'])

    def test_identical_comparison_is_zero(self):
        doc = compare_dated(self.base, [self.base], ['same'], FAST)
        m = doc['alternatives'][0]['losses']['value']['metrics']
        self.assertEqual(m['lender']['expected_loss']['delta'], 0.0)

    def test_refusals(self):
        other = batch(41, anchor_scenario='downside')               # different path set
        os2 = evaluate_contract(shipped_contract(other.grid), other, recovery(other))
        with self.assertRaises(DatedComparisonRefused):
            compare_dated(self.base, [os2])
        os3 = evaluate_contract(self.dc, self.b, recovery(self.b, months=6))
        with self.assertRaises(DatedComparisonRefused) as cm:
            compare_dated(self.base, [os3])
        self.assertIn('recovery_settings', str(cm.exception))
        annual = evaluate_contract_outcomes(self.b.parent, self.v)
        with self.assertRaises(DatedComparisonRefused) as cm:
            compare_dated(self.base, [annual])
        self.assertIn('cross-resolution', str(cm.exception))

    def test_attribution_exact_shapley(self):
        doc = attribute_dated(self.v, shipped_timing(self.v), GROUPS, self.b, recovery(self.b),
                              conv(*ALL), alternative=self.alt, settings=FAST)
        self.assertEqual(doc['status'], 'exact_shapley')
        self.assertTrue(doc['reproduces_alternative'])
        self.assertEqual(doc['evaluations'], 4)
        for lvl in ('lender', 'borrower'):
            comps = doc[lvl]['shapley']['value']['components']
            self.assertAlmostEqual(sum(c['estimate'] for c in comps.values()),
                                   doc[lvl]['total']['estimate'], places=10)
        delta = compare_dated(self.base, [self.alt], settings=FAST)['alternatives'][0]
        self.assertAlmostEqual(doc['lender']['total']['estimate'],
                               delta['losses']['value']['metrics']['lender']['expected_loss']
                               ['delta'], places=10)

    def test_infeasible_subset_is_reported_not_skipped(self):
        upsize = ChangeGroup('upsize', (ch('first_lien_tl', 'principal/opening_funded', 220.0),))
        doc = attribute_dated(self.v, shipped_timing(self.v), [GROUPS[0], upsize], self.b,
                              recovery(self.b), conv(*ALL), settings=FAST)
        self.assertNotEqual(doc['status'], 'exact_shapley')
        bad = [r for r in doc['feasibility'] if not r['feasible']]
        self.assertTrue(bad and all(r['reason'] for r in bad))

    def test_resolution_reconciliation_is_labelled(self):
        annual = evaluate_contract_outcomes(self.b.parent, self.v)
        rep = resolution_reconciliation(aggregate(annual), dated_risk(self.base, FAST))
        self.assertIn('not a paired comparison', rep['label'])
        self.assertIn('difference_default_frequency', rep)
        self.assertEqual(len(rep['possible_sources_of_difference']), 7)


if __name__ == '__main__':
    unittest.main()
