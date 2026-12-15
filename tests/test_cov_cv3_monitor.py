"""CV3: covenant calendar, lifecycle, breach episodes, notice/grace/cure clocks, contractual
EoD, rights and cure-right records (replay over synthetic measurement sets). Reproduces C1,
C2, C5, C6, C7, C8, C9, C12 and G9-G15 (synthetic data only)."""
import datetime as dt
import unittest

from credit_engine.covenants.monitor import monitor_covenant, monitor_path, status_on
from credit_engine.covenants.terms import CovenantPackage
from tests.covenant_helpers import COVERAGE, LEVERAGE, cov, mset, package, quarter
from tests.dated_risk_helpers import shipped_contract, shipped_grid

Q = ('2027-06-30', '2027-09-30', '2027-12-31', '2028-03-31', '2028-06-30')
FIRST = dict(first_measurement_date='2027-06-30')
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dc = shipped_contract(shipped_grid())

    def run_cov(self, ebitdas, inputs=None, ms_kw=None, conventions=None, **kw):
        kw.setdefault('timing', FIRST)
        p = CovenantPackage(package(cov(**kw), conventions=conventions), self.dc)
        snaps = [quarter(m, ebitda=e) for m, e in zip(Q, ebitdas) if e != 'missing']
        return monitor_covenant(p.covenants[0], p, mset(snaps, **(ms_kw or {})), inputs)


class TestLifecycleAndEpisodes(Base):
    def test_c1_awaiting_report_then_compliant(self):
        r = self.run_cov([27.0])
        t = r['tests'][0]
        self.assertEqual((t['M'], t['R'], t['T'], t['lifecycle']),
                         ('2027-06-30', '2027-08-14', '2027-08-14', 'PASS'))
        self.assertEqual(status_on(r, '2027-08-10')['tests'][0], (1, 'AWAITING_REPORT'))
        self.assertIsNone(status_on(r, '2027-08-13')['compliance_status'])
        self.assertEqual(status_on(r, '2027-08-14')['compliance_status'], 'COMPLIANT')
        self.assertEqual(status_on(r, '2027-06-01')['tests'][0], (1, 'SCHEDULED'))

    def test_c2_failed_no_clocks_eod_same_day_rights_not_exercised(self):
        r = self.run_cov([22.5, 22.5], breach=NO_CLOCKS)
        ep = r['episodes'][0]
        self.assertEqual((ep['breach_date'], ep['eod_state'], ep['eod_date']),
                         ('2027-08-14', 'CONTRACTUAL_EVENT_OF_DEFAULT', '2027-08-14'))
        rights = {x['id']: x for x in ep['rights']}
        self.assertEqual(rights['acceleration']['eligible_since'], '2027-08-14')
        self.assertFalse(any(x['exercised'] for x in ep['rights']))
        self.assertEqual(ep['continuing_failures'], ['2027-11-14'])      # no new episode
        self.assertEqual(len(r['episodes']), 1)
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'KNOWN_EVENT')

    def test_c6_c7_notice_cure_window_rights_and_cure_record(self):
        inp = {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-18'})}
        r = self.run_cov([22.5], inputs=inp)
        ep = r['episodes'][0]
        self.assertEqual([(n['date'], n['state']) for n in ep['notice']],
                         [('2027-08-14', 'PENDING'), ('2027-08-18', 'DELIVERED')])
        cure = [c for c in ep['clocks'] if c['clock'] == 'cure']
        self.assertEqual([(c['date'], c['state']) for c in cure],
                         [('2027-08-14', 'NOT_STARTED'), ('2027-08-18', 'RUNNING'),
                          ('2027-09-18', 'EXPIRED')])
        self.assertEqual(cure[1]['last_day'], '2027-09-17')
        self.assertEqual((ep['determination_date'], ep['eod_date']), ('2027-09-18', '2027-09-18'))
        rights = {x['id']: x for x in ep['rights']}
        self.assertEqual(rights['draw_stop']['eligible_since'], '2027-08-14')
        self.assertIsNone(rights['draw_stop']['exercisable'])          # lender instruction
        self.assertEqual(rights['acceleration']['eligible_since'], '2027-09-18')
        cr = ep['cure_right']
        self.assertEqual(cr['eligible_at'], '2027-08-14')                  # eligibility at B
        self.assertEqual((cr['window']['opens'], cr['window']['last']), ('2027-08-18', '2027-09-17'))
        self.assertTrue(cr['window_open_while_alive'])
        self.assertAlmostEqual(cr['required']['boundary_amount'], 1.944444444444, places=10)
        self.assertFalse(cr['exercised'])
        self.assertEqual(status_on(r, '2027-09-17')['open_episodes'], [1])

    def test_c9_independent_covenants_ordered_by_id(self):
        p = CovenantPackage(package(cov(timing=FIRST, breach=NO_CLOCKS),
                                    cov(COVERAGE, timing=FIRST)), self.dc)
        snaps = [quarter('2027-06-30', ebitda=22.5, flows=dict(interest_paid=11.0,
                                                                interest_due=11.0))]
        recs = monitor_path(p, mset(snaps))
        self.assertEqual([x['covenant_id'] for x in recs], ['C1', 'L1'])
        self.assertTrue(all(x['episodes'][0]['breach_date'] == '2027-08-14' for x in recs))

    def test_c12_step_down_by_measurement_date(self):
        th = dict(schedule=[{'from': '2027-01-01', 'value': 4.5}, {'from': '2027-12-31', 'value': 4.25}])
        r = self.run_cov([25.0, 25.0, 25.0], threshold=th, breach=NO_CLOCKS)
        self.assertEqual([t['lifecycle'] for t in r['tests'][:3]], ['PASS', 'PASS', 'FAIL'])
        self.assertEqual(r['episodes'][0]['breach_date'], '2028-02-14')

    def test_later_tests_never_overwrite_an_open_episode(self):
        inp = {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-18'})}
        r = self.run_cov([22.5, None, 27.0], inputs=inp,
                         breach=dict(cure_days=200))                 # still open at later tests
        self.assertEqual([t['lifecycle'] for t in r['tests'][:3]],
                         ['FAIL', 'NOT_TESTABLE', 'PASS'])
        ep = r['episodes'][0]
        self.assertIsNone(ep['closed'])                              # no cure-by-compliance
        self.assertEqual(ep['eod_state'], 'CONTRACTUAL_EVENT_OF_DEFAULT')


class TestCalendarAndBinding(Base):
    def test_g9_late_fixed_test_date_binds_own_snapshot(self):
        r = self.run_cov([22.5, 30.0], timing=dict(FIRST, test_date=dict(rule='offset_days', days=143)),
                         breach=NO_CLOCKS)
        t = r['tests'][0]
        self.assertEqual((t['M'], t['T'], t['lifecycle']), ('2027-06-30', '2027-11-20', 'FAIL'))

    def test_g10_missing_snapshot_never_substituted(self):
        r = self.run_cov([27.0, 27.0, 27.0], timing=dict(first_measurement_date='2027-06-15'))
        self.assertEqual({t['lifecycle'] for t in r['tests'] if t['lifecycle'] != 'CENSORED'},
                         {'NOT_TESTABLE'})
        self.assertEqual(r['tests'][0]['reason'], 'missing_snapshot')
        self.assertEqual(r['outcomes']['test_failure']['cls'], 'UNKNOWN')

    def test_g11_after_horizon_censored(self):
        r = self.run_cov([27.0, 27.0, 27.0], ms_kw=dict(horizon='2028-01-01'))
        self.assertEqual([(t['M'], t['lifecycle']) for t in r['tests']],
                         [('2027-06-30', 'PASS'), ('2027-09-30', 'PASS'),
                          ('2027-12-31', 'CENSORED')])
        self.assertEqual(r['tests'][2]['reason'], 'after_horizon')
        self.assertEqual(r['outcomes']['test_failure'],
                         dict(cls='KNOWN_NO_EVENT', censored='after_horizon', reason=None))

    def test_lag_below_one_day_and_t_before_r_refused(self):
        r = self.run_cov([27.0], ms_kw=dict(lag=0))
        self.assertEqual(r['status'], 'refused')
        self.assertEqual(r['outcomes']['test_failure']['cls'], 'UNKNOWN')
        r = self.run_cov([27.0], timing=dict(test_date=dict(rule='offset_days', days=30)))
        self.assertIn('T < R', r['reason'])

    def test_contract_silent_basis_not_executed_until_convention(self):
        silent = dict(FIRST, measurement_basis='contract_silent')
        self.assertEqual(self.run_cov([27.0], timing=silent)['status'], 'not_executed')
        r = self.run_cov([27.0], timing=silent,
                         conventions=dict(measurement_basis={'L1': 'end_of_day'}))
        self.assertEqual((r['status'], r['basis']), ('executed', 'end_of_day'))


class TestClocks(Base):
    def de(self, **breach):
        return self.run_cov([22.5], breach=breach)['episodes'][0]

    def test_g12_serial_vs_concurrent(self):
        base = dict(notice_days=None, grace_days=10, cure_days=30)
        s = self.de(**base, cure_anchor='grace_end', composition='serial')
        c = self.de(**base, cure_anchor='breach', composition='concurrent')
        self.assertEqual((s['determination_date'], c['determination_date']),
                         ('2027-09-24', '2027-09-14'))

    def test_g13_zero_and_grace_only(self):
        self.assertEqual(self.de(**NO_CLOCKS)['determination_date'], '2027-08-14')
        g = self.de(notice_days=None, grace_days=5, cure_days=0, cure_anchor=None)
        self.assertEqual(g['determination_date'], '2027-08-20')
        self.assertEqual(g['rights'][0]['eligible_since'], '2027-08-20')   # acceleration at D_e

    def test_g15_notice_states(self):
        r = self.run_cov([22.5])                                      # no input: UNKNOWN
        ep = r['episodes'][0]
        self.assertEqual([(n['date'], n['state']) for n in ep['notice']],
                         [('2027-08-14', 'PENDING'), ('2027-08-21', 'UNKNOWN')])
        self.assertEqual((ep['eod_state'], ep['determination_date']), ('undetermined', None))
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'UNKNOWN')
        self.assertEqual({x['id']: x['status'] for x in ep['rights']}['acceleration'],
                         'undetermined')
        late = {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-22'})}
        ep = self.run_cov([22.5], inputs=late)['episodes'][0]
        self.assertEqual([(n['date'], n['state']) for n in ep['notice']],
                         [('2027-08-14', 'PENDING'), ('2027-08-21', 'NOT_DELIVERED_BY_DEADLINE'),
                          ('2027-08-22', 'LATE')])
        self.assertEqual(ep['eod_state'], 'undetermined')               # contract silent
        ep = self.run_cov([22.5], inputs=late, breach=dict(late_notice_rule='clock_from_deadline')
                          )['episodes'][0]
        self.assertEqual(ep['determination_date'], '2027-09-20')
        for k, exp in ((0, '2027-09-14'), (6, '2027-09-20')):
            inp = {'L1': dict(rule='assumed', days=k, accepted=True)}
            self.assertEqual(self.run_cov([22.5], inputs=inp)['episodes'][0]['determination_date'],
                             exp)
        missing = {'L1': dict(rule='dated', deliveries={'2027-08-14': 'none'})}
        ep = self.run_cov([22.5], inputs=missing)['episodes'][0]
        self.assertEqual(ep['notice'][-1]['state'], 'MISSING')

    def test_invalid_notice_inputs_refused(self):
        for inp in ({'L1': dict(rule='assumed', days=7, accepted=True)},
                    {'L1': dict(rule='assumed', days=2)},
                    {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-10'})}):
            r = self.run_cov([22.5], inputs=inp)
            self.assertEqual(r['status'], 'refused')
            self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'UNKNOWN')

    def test_cure_by_subsequent_compliance_and_same_day_order(self):
        base = dict(notice_days=None, grace_days=0, cure_anchor='breach',
                    cured_by_subsequent_compliance=True)
        r = self.run_cov([22.5, 27.0], breach=dict(base, cure_days=92,
                                                   same_day_order='determination_before_test'))
        ep = r['episodes'][0]
        self.assertEqual((ep['closed']['date'], ep['eod_state']), ('2027-11-14', 'not_reached (cured)'))
        self.assertEqual({x['id']: x for x in ep['rights']}['draw_stop']['terminated_on'],
                         '2027-11-14')
        for order, exp in (('test_before_determination', 'not_reached (cured)'),
                           ('determination_before_test', 'CONTRACTUAL_EVENT_OF_DEFAULT')):
            r = self.run_cov([22.5, 27.0], breach=dict(base, cure_days=91, same_day_order=order))
            self.assertEqual(r['episodes'][0]['determination_date'], '2027-11-14')
            self.assertEqual(r['episodes'][0]['eod_state'], exp, order)

    def test_censoring_never_erases_unknowns_and_known_pending(self):
        r = self.run_cov([None, 27.0], ms_kw=dict(path_end='2027-10-01'))
        self.assertEqual([t['lifecycle'] for t in r['tests'][:2]], ['NOT_TESTABLE', 'CENSORED'])
        self.assertEqual(r['outcomes']['test_failure']['cls'], 'UNKNOWN')
        self.assertEqual(r['outcomes']['test_failure']['censored'], 'path_ended')
        inp = {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-18'})}
        r = self.run_cov([22.5], inputs=inp, ms_kw=dict(path_end='2027-09-01'))
        ep = r['episodes'][0]
        self.assertTrue(ep['eod_state'].startswith('censored'))
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'KNOWN_NO_EVENT')
        self.assertEqual(r['outcomes']['contractual_eod']['censored'], 'path_ended')
        self.assertTrue(all(c['date'] <= '2027-09-01' for c in ep['clocks']))
        self.assertEqual(r['outcomes']['test_failure']['cls'], 'KNOWN_EVENT')


if __name__ == '__main__':
    unittest.main()
