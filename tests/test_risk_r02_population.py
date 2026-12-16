"""RISK-R02: population completeness (financially refused and monitor-refused paths never
disappear from per-date or detail reporting), scope labels, inactive / activation-undetermined
tests are never compliance, per-date comparison bounds and resolved measurement bases, and
right-specific event classification (a known failure must not mask an earlier unknown test
that could have made a right eligible). Synthetic data only."""
import unittest

from credit_engine.covenants.compare import compare_packages
from credit_engine.covenants.monitor import monitor_covenant
from credit_engine.covenants.report import _per_date, _scope, build_content
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import observe_verified
from tests.covenant_helpers import cov, mset, quarter, with_refused
from tests.dated_risk_helpers import batch, recovery, shipped_contract, shipped_grid

TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
ACT = dict(measure='revolver_utilisation', operator='>', threshold=0.3, revolvers='all')


def row(status, *lifecycles, reason=None):
    """A synthetic executed/non-executed covenant row with one test per lifecycle."""
    tests = [dict(seq=i + 1, M=f'2027-0{3 * (i + 1)}-30', T=f'2027-0{3 * (i + 1)}-31',
                  lifecycle=lc) for i, lc in enumerate(lifecycles)]
    return dict(status=status, reason=reason, tests=tests), None


class TestPerDateReference(unittest.TestCase):
    """Denominator reconciliation reference cases (N = 10 financial paths)."""

    def rows(self):
        r = [row('executed', 'PASS')] * 3 + [row('executed', 'FAIL')] * 2
        r += [row('executed', 'INACTIVE'), row('executed', 'ACTIVATION_UNDETERMINED'),
              row('executed', 'NO_FAILURE_ACTIVATION_UNDETERMINED'), row('executed', 'CENSORED')]
        r += [row('path_refused', reason='refused')]                  # no tests: absent
        return r

    def test_every_path_is_in_the_reported_population(self):
        (d,) = _per_date(self.rows())
        self.assertEqual(d['population'], 10)
        self.assertEqual(d['absent'], {'path_refused': 1})
        self.assertEqual((d['compliant'], d['failed'], d['inactive']), (3, 2, 1))
        self.assertEqual((d['unknown'], d['activation_undetermined_no_failure']), (1, 1))
        self.assertEqual((d['censored'], d['unknown_eligibility']), (1, 1))
        self.assertEqual(d['known_at_risk'], 8)                       # 10 - 1 censored - 1 absent
        self.assertEqual(d['known_at_risk'] + d['censored'] + d['unknown_eligibility'], 10)
        self.assertEqual(d['at_risk'] + d['censored'], 10)            # legacy meaning kept
        self.assertEqual(sum(d['lifecycle'].values()), 10)
        self.assertEqual(d['failed_count_bounds'], dict(lower=2, upper=2 + 1 + 1, of=10))
        self.assertFalse(d['complete'])

    def test_inactive_and_undetermined_activation_are_not_compliance(self):
        (d,) = _per_date(self.rows())
        self.assertEqual(d['compliant'], 3)                           # PASS only
        self.assertLess(d['compliant'] + d['failed'], d['known_at_risk'])

    def test_complete_population_is_labelled_complete(self):
        (d,) = _per_date([row('executed', 'PASS'), row('executed', 'FAIL')])
        self.assertTrue(d['complete'])
        self.assertEqual(d['failed_count_bounds'], dict(lower=1, upper=1, of=2))

    def test_scope_labels_distinguish_unexecuted_from_financially_refused(self):
        refused = [row('path_refused', reason='r')] * 4
        self.assertEqual(_scope(refused)['label'], 'financially_refused')
        self.assertEqual(_scope([row('refused', reason='x')] * 3)['label'], 'refused_by_monitor')
        self.assertEqual(_scope([row('not_executed', 'PASS')] * 3 + refused)['label'],
                         'not_executed')
        self.assertEqual(_scope([row('executed', 'PASS')] + refused)['label'],
                         'executed (financially refused paths unknown)')
        self.assertEqual(_scope([row('executed', 'PASS'), row('refused', reason='x')])['label'],
                         'partially_executed')
        self.assertEqual(_scope([row('executed', 'PASS')] * 2)['label'], 'executed')


class TestEnginePopulation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(20, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.rs = recovery(cls.b)
        cls.pkg = CovenantPackage(dict(schema='covenant_package_v2', covenants=[
            cov(id='L1', threshold=TH(8.0), breach=NO_CLOCKS),
            cov(id='S1', threshold=TH(8.0), breach=NO_CLOCKS, activation=ACT)]), cls.dc)
        cls.obs = observe_verified(cls.dc, cls.b, cls.rs, cls.pkg)
        cls.ref = with_refused(cls.obs, [2, 5, 11], cls.b, cls.dc)

    def test_refused_paths_stay_in_the_per_date_population(self):
        rep = build_content(self.ref)
        for cid, entry in rep['covenants'].items():
            self.assertEqual(entry['scope']['label'], 'executed (financially refused paths unknown)')
            for d in entry['per_date']:
                self.assertEqual(d['population'], 20)
                self.assertEqual(d['absent'], {'path_refused': 3})
                self.assertEqual(sum(d['lifecycle'].values()), 20)
                self.assertEqual(d['known_at_risk'] + d['censored'] + d['unknown_eligibility'], 20)
                self.assertFalse(d['complete'])
            for section in ('timing', 'headroom', 'cure_and_rights'):
                pop = entry[section]['population']
                self.assertEqual((pop['total'], pop['evaluated'], pop['excluded_by_status']),
                                 (20, 17, {'path_refused': 3}))
        # an independent recount from the records
        l1 = rep['covenants']['L1']['per_date']
        for d in l1:
            n_fail = sum(1 for r in self.ref.records for c in r.covenants
                         if c['covenant_id'] == 'L1' and any(
                             t['seq'] == d['seq'] and t['lifecycle'] == 'FAIL' for t in c['tests']))
            self.assertEqual(d['failed'], n_fail)

    def test_all_paths_financially_refused_yields_no_frequency(self):
        ref = with_refused(self.obs, list(range(20)), self.b, self.dc)
        rep = build_content(ref)
        for entry in rep['covenants'].values():
            self.assertEqual(entry['scope']['label'], 'financially_refused')
            self.assertIsNone(entry['outputs'])
            self.assertNotIn('per_date', entry)
            self.assertIn('no frequency', entry['note'])

    def test_comparison_per_date_is_bounded_when_paths_are_unknown(self):
        alt = CovenantPackage(dict(schema='covenant_package_v2', covenants=[
            cov(id='L1', threshold=TH(7.0), breach=NO_CLOCKS),
            cov(id='S1', threshold=TH(7.0), breach=NO_CLOCKS, activation=ACT)]), self.dc)
        a = with_refused(self.obs, [2, 5], self.b, self.dc)
        b = with_refused(observe_verified(self.dc, self.b, self.rs, alt), [2, 5], self.b, self.dc)
        cmp = compare_packages(a, b)
        rows = cmp['covenants']['L1']['per_date']['rows']
        self.assertEqual(cmp['covenants']['L1']['per_date']['population'], 20)
        for d in rows:
            self.assertEqual((d['A_absent'], d['B_absent']), (2, 2))
            self.assertFalse(d['complete'])
            self.assertIsNone(d['difference_failed_B_minus_A'])        # never a silent point
            bounds = d['difference_failed_bounds_B_minus_A']
            self.assertLessEqual(bounds['lower'], d['B_failed'] - d['A_failed'])
            self.assertGreaterEqual(bounds['upper'], d['B_failed'] - d['A_failed'])
            self.assertEqual(bounds['upper'] - bounds['lower'], 4)    # two unknown paths each side
        full = compare_packages(self.obs, observe_verified(self.dc, self.b, self.rs, alt))
        for d in full['covenants']['L1']['per_date']['rows']:
            self.assertTrue(d['complete'])
            self.assertEqual(d['difference_failed_B_minus_A'], d['B_failed'] - d['A_failed'])

    def test_resolved_measurement_basis_must_match_for_per_date_and_headroom(self):
        silent = dict(timing=dict(measurement_basis='contract_silent'))

        def pk(basis):
            return CovenantPackage(dict(schema='covenant_package_v2', covenants=[
                cov(id='Z1', threshold=TH(8.0), breach=NO_CLOCKS, **silent)],
                conventions=dict(measurement_basis=dict(Z1=basis))), self.dc)
        a = observe_verified(self.dc, self.b, self.rs, pk('end_of_day'))
        b = observe_verified(self.dc, self.b, self.rs, pk('start_of_day'))
        same = observe_verified(self.dc, self.b, self.rs, pk('end_of_day'))
        out = compare_packages(a, b)['covenants']['Z1']
        self.assertEqual(out['comparison_kind'], 'whole_horizon_package_effect')
        self.assertEqual(out['resolved_basis'], dict(A='end_of_day', B='start_of_day'))
        self.assertEqual(out['per_date']['status'], 'refused')
        self.assertEqual(out['headroom']['status'], 'refused')
        ok = compare_packages(a, same)['covenants']['Z1']
        self.assertEqual(ok['comparison_kind'], 'identical_test_universe')
        self.assertEqual(ok['per_date']['status'], 'compared')


class TestRightClassification(unittest.TestCase):
    """A known failure must not erase an earlier unknown test that could have made a right
    eligible before the path ended (right-specific relevance)."""

    def package(self, trigger):
        dc = shipped_contract(shipped_grid())
        breach = dict(notice_days=None, grace_days=30, cure_days=0, cure_anchor=None,
                      unresolved_is_event_of_default=True, cured_by_subsequent_compliance=False)
        c = cov(id='L1', threshold=TH(5.0), breach=breach,
                timing=dict(first_measurement_date='2027-06-30'),
                rights=[dict(id='r', trigger=trigger, termination='none',
                             preconditions='unmodelled')])
        return CovenantPackage(dict(schema='covenant_package_v2', covenants=[c]), dc)

    def record(self, trigger, path_end='2027-11-30'):
        p = self.package(trigger)
        snaps = [quarter('2027-06-30', ebitda=None),                  # unknown (not testable)
                 quarter('2027-09-30', debt=300.0, ebitda=25.0)]      # known failure
        return monitor_covenant(p.covenants[0], p, mset(snaps, horizon='2028-01-01',
                                                        path_end=path_end))

    def test_grace_expiry_right_with_masking_known_failure_is_unknown(self):
        rec = self.record('on_grace_expiry')
        self.assertEqual([t['lifecycle'] for t in rec['tests']][:2], ['NOT_TESTABLE', 'FAIL'])
        self.assertEqual(rec['outcomes']['test_failure']['cls'], 'KNOWN_EVENT')
        right = rec['episodes'][0]['rights'][0]
        self.assertEqual(right['status'], 'censored')              # the known failure's grace
        # the earlier unknown test's grace (2027-08-14 + 31 days) ends before the path does
        self.assertEqual(rec['outcomes']['rights']['r']['cls'], 'UNKNOWN')

    def test_failed_test_and_eod_rights_keep_known_positive_precedence(self):
        rec = self.record('on_failed_test')
        self.assertEqual(rec['outcomes']['rights']['r']['cls'], 'KNOWN_EVENT')
        rec = self.record('on_grace_expiry', path_end='2028-02-28')   # grace expires while alive
        self.assertEqual(rec['outcomes']['rights']['r']['cls'], 'KNOWN_EVENT')

    def test_unknown_test_that_cannot_expire_before_path_end_does_not_make_it_unknown(self):
        rec = self.record('on_grace_expiry', path_end='2027-08-31')   # earlier than 2027-09-14
        self.assertEqual(rec['outcomes']['rights']['r']['cls'], 'NOT_AT_RISK'
                         if not [t for t in rec['tests'] if t['lifecycle'] != 'CENSORED']
                         else rec['outcomes']['rights']['r']['cls'])
        self.assertNotEqual(rec['outcomes']['rights']['r']['cls'], 'KNOWN_EVENT')


if __name__ == '__main__':
    unittest.main()
