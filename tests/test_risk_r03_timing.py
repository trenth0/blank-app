"""RISK-R03: timing with actual interval endpoints, first contractual EoD exact / bounded /
unavailable, exports that never present a first confirmed event as exact while an earlier one
is possible, closed-episode durations that are bracketed when an earlier cure was possible,
preserved uncertain event ordering, overflow-safe paired headroom deltas and validated
quantile configuration (synthetic data only)."""
import csv
import datetime as dt
import io
import json
import unittest
from fractions import Fraction

from credit_engine.covenants.compare import (CovenantComparisonError, _delta_quantiles,
                                             compare_packages)
from credit_engine.covenants.monitor import _min_determination_offset, monitor_covenant
from credit_engine.covenants.report import CovenantReportError, build_content
from credit_engine.covenants.report_detail import path_timing, timing, validate_quantiles
from credit_engine.covenants.report_export import PATH_COLUMNS, path_csv, path_rows
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import observe_verified
from tests.covenant_helpers import COVERAGE, cov, mset, quarter
from tests.dated_risk_helpers import batch, recovery, shipped_contract, shipped_grid

TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
CFG = dict(quantiles=[0.0, 0.5, 1.0])
HORIZON = '2027-12-31'


class _Outcome:
    def __init__(self, status='performing', default_date=None, default_type=None):
        self.status, self.default_date, self.default_type = status, default_date, default_type
        self.binding = dict(closing='2027-01-01', horizon_end=HORIZON)


class _Obs:
    class outcome_set:                                           # noqa: N801
        outcomes = [_Outcome()]


DC = None


def dc():
    global DC
    if DC is None:
        DC = shipped_contract(shipped_grid())
    return DC


def monitor(snaps, horizon=HORIZON, **breach):
    b = dict(NO_CLOCKS)
    b.update(breach)
    c = cov(id='L1', threshold=TH(5.0), breach=b, timing=dict(first_measurement_date='2027-06-30'))
    p = CovenantPackage(dict(schema='covenant_package_v2', covenants=[c]), dc())
    return p.covenants[0], monitor_covenant(p.covenants[0], p, mset(snaps, horizon=horizon))


def unknown_q(m):
    return quarter(m, ebitda=None)


def fail_q(m):
    return quarter(m, debt=300.0, ebitda=25.0)


def pass_q(m):
    return quarter(m, debt=100.0, ebitda=25.0)


class TestFirstFailureAndEod(unittest.TestCase):
    def test_exact_interval_and_unknown_first_failure(self):
        c, rec = monitor([pass_q('2027-06-30'), fail_q('2027-09-30')])
        ff = path_timing(rec, _min_determination_offset(c))['first_failed_test']
        self.assertEqual(ff, dict(kind='exact', earliest='2027-11-14', latest='2027-11-14'))
        c, rec = monitor([unknown_q('2027-06-30'), fail_q('2027-09-30')])
        ff = path_timing(rec, _min_determination_offset(c))['first_failed_test']
        self.assertEqual(ff, dict(kind='interval', earliest='2027-08-14', latest='2027-11-14'))
        c, rec = monitor([unknown_q('2027-06-30'), pass_q('2027-09-30')])
        ff = path_timing(rec, _min_determination_offset(c))['first_failed_test']
        self.assertEqual((ff['kind'], ff['earliest'], ff['latest']), ('unknown', '2027-08-14', None))

    def test_first_contractual_eod_exact_bounded_unavailable(self):
        c, rec = monitor([pass_q('2027-06-30'), fail_q('2027-09-30')])
        e = path_timing(rec, _min_determination_offset(c))['first_contractual_eod']
        self.assertEqual((e['kind'], e['earliest'], e['latest']),
                         ('exact', '2027-11-14', '2027-11-14'))
        c, rec = monitor([unknown_q('2027-06-30'), fail_q('2027-09-30')])
        e = path_timing(rec, _min_determination_offset(c))['first_contractual_eod']
        self.assertEqual((e['kind'], e['earliest'], e['latest']),
                         ('bounded', '2027-08-14', '2027-11-14'))   # an earlier EoD is possible
        c, rec = monitor([unknown_q('2027-06-30'), pass_q('2027-09-30')])
        e = path_timing(rec, _min_determination_offset(c))['first_contractual_eod']
        self.assertEqual((e['kind'], e['earliest'], e['latest']), ('unavailable', '2027-08-14', None))
        c, rec = monitor([pass_q('2027-06-30'), pass_q('2027-09-30')])
        self.assertEqual(path_timing(rec, _min_determination_offset(c))[
            'first_contractual_eod']['kind'], 'none')

    def test_report_distributions_keep_exact_and_uncertain_separate(self):
        rows = []
        for snaps in ([pass_q('2027-06-30'), fail_q('2027-09-30')],
                      [unknown_q('2027-06-30'), fail_q('2027-09-30')],
                      [unknown_q('2027-06-30'), pass_q('2027-09-30')],
                      [pass_q('2027-06-30'), pass_q('2027-09-30')]):
            c, rec = monitor(snaps)
            rows.append((rec, _Outcome()))
        t = timing(c, rows, _Obs(), CFG)
        ff, eo = t['first_failed_test'], t['first_contractual_eod']
        self.assertEqual(ff['counts'], dict(exact=1, interval=1, none=1, unknown=1,
                                            not_evaluable=0))
        self.assertEqual(ff['exact_days_from_closing']['quantiles']['0'], 317)
        self.assertEqual(ff['interval_earliest_days']['quantiles']['0'], 225)    # 2027-08-14
        self.assertEqual(ff['interval_latest_days']['quantiles']['0'], 317)      # 2027-11-14
        self.assertEqual(ff['unknown_earliest_days']['quantiles']['0'], 225)
        self.assertEqual((eo['counts']['exact'], eo['counts']['bounded'],
                          eo['counts']['unavailable'], eo['counts']['pending']), (1, 1, 1, 1))
        self.assertEqual(eo['exact_days_from_closing']['count'], 1)
        self.assertEqual(eo['bounded_earliest_days']['quantiles']['0'], 225)
        self.assertEqual(eo['bounded_latest_days']['quantiles']['0'], 317)
        self.assertEqual(eo['unavailable_earliest_days']['count'], 1)

    def test_uncertain_contractual_to_financial_ordering_is_preserved(self):
        c, rec = monitor([pass_q('2027-06-30'), fail_q('2027-09-30')])
        o = _Outcome('defaulted', '2027-11-14', 'payment_default')
        out = timing(c, [(rec, o)], _Obs(), CFG)['lead_time_to_financial_default']
        self.assertEqual(out['ordering'], {'same_day': 1})                      # exact same day
        c, rec = monitor([unknown_q('2027-06-30'), fail_q('2027-09-30')])
        out = timing(c, [(rec, o)], _Obs(), CFG)['lead_time_to_financial_default']
        self.assertEqual(out['ordering'], {'same_day_or_earlier': 1})           # not asserted exact
        self.assertEqual(out['exact_days']['count'], 0)
        self.assertEqual(out['lower_bound_days']['count'], 1)
        c, rec = monitor([unknown_q('2027-06-30'), pass_q('2027-09-30')])
        out = timing(c, [(rec, o)], _Obs(), CFG)['lead_time_to_financial_default']
        self.assertEqual(out['ordering'], {'uncertain_ordering': 1})


class TestClosedEpisodeDuration(unittest.TestCase):
    CURE = dict(cure_days=200, cure_anchor='breach', cured_by_subsequent_compliance=True,
                same_day_order='test_before_determination')

    def test_closed_episode_with_a_possible_earlier_cure_is_bracketed(self):
        # FAIL, then an undetermined test (could have cured), then a PASS that cures
        c, rec = monitor([fail_q('2027-06-30'), unknown_q('2027-09-30'), pass_q('2027-12-31')],
                         horizon='2028-03-31', **self.CURE)
        ep = rec['episodes'][0]
        self.assertIsNotNone(ep['closed'])
        self.assertEqual(ep['compliance_cure_undetermined'], '2027-11-14')
        t = timing(c, [(rec, _Outcome())], _Obs(), CFG)['stress_duration']
        self.assertEqual(t['closed_episodes'], 1)
        self.assertEqual(t['exact_days']['count'], 0)                  # not reported as exact
        self.assertEqual(t['closed_uncertain']['count'], 1)
        b = dt.date(2027, 8, 14)
        self.assertEqual(t['closed_uncertain']['earliest_possible_days']['quantiles']['0'],
                         (dt.date(2027, 11, 14) - b).days)
        self.assertEqual(t['closed_uncertain']['latest_days']['quantiles']['0'],
                         (dt.date(2028, 2, 14) - b).days)

    def test_closed_episode_without_any_earlier_possibility_is_exact(self):
        c, rec = monitor([fail_q('2027-06-30'), pass_q('2027-09-30')], **self.CURE)
        t = timing(c, [(rec, _Outcome())], _Obs(), CFG)['stress_duration']
        self.assertEqual((t['exact_days']['count'], t['closed_uncertain']['count']), (1, 0))
        self.assertEqual(t['exact_days']['quantiles']['0'], 92)


class TestExports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(20, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.rs = recovery(cls.b)
        cls.obs = observe_verified(cls.dc, cls.b, cls.rs, CovenantPackage(dict(
            schema='covenant_package_v2', covenants=[
                cov(threshold=TH(7.0), breach=NO_CLOCKS), cov(COVERAGE, threshold=TH(1.8), timing=dict(first_measurement_date='2027-03-31'))]),
            cls.dc))

    def test_path_columns_carry_kind_and_both_endpoints(self):
        self.assertNotIn('first_contractual_eod', PATH_COLUMNS)
        self.assertNotIn('first_failed_test', PATH_COLUMNS)
        rows = path_rows(self.obs)
        seen = set()
        for r in rows:
            seen.add(r['first_failed_test_kind'])
            k = r['first_failed_test_kind']
            if k == 'exact':
                self.assertEqual(r['first_failed_test_earliest'], r['first_failed_test_latest'])
            if k == 'interval':
                self.assertLess(r['first_failed_test_earliest'], r['first_failed_test_latest'])
            if k in ('unknown', 'none'):
                self.assertEqual(r['first_failed_test_latest'], '')
            e = r['first_contractual_eod_kind']
            if e == 'bounded':
                self.assertLess(r['first_contractual_eod_earliest'],
                                r['first_contractual_eod_latest'])
            if e == 'unavailable':
                self.assertEqual(r['first_contractual_eod_latest'], '')
        self.assertIn('interval', seen)                       # the coverage covenant's early tests
        self.assertIn('exact', seen)

    def test_exact_kind_agrees_with_an_independent_scan_of_the_records(self):
        for row, (r, o) in zip(path_rows(self.obs), [(r, o) for r in self.obs.records
                                                     for o in [None] * len(r.covenants)]):
            pass
        recs = {(str(o.path_id), c['covenant_id']): c
                for r, o in zip(self.obs.records, self.obs.outcome_set.outcomes)
                for c in r.covenants}
        for row in path_rows(self.obs):
            c = recs[(row['path_id'], row['covenant_id'])]
            fails = [t for t in c['tests'] if t['lifecycle'] == 'FAIL']
            if row['first_failed_test_kind'] == 'exact':
                first = fails[0]
                earlier_unknown = [t for t in c['tests'] if t['T'] < first['T'] and t['lifecycle']
                                   in ('NOT_TESTABLE', 'DOMAIN_UNDEFINED',
                                       'ACTIVATION_UNDETERMINED')]
                self.assertEqual(earlier_unknown, [])
            elif row['first_failed_test_kind'] == 'interval':
                self.assertEqual(row['first_failed_test_latest'], fails[0]['T'])

    def test_csv_round_trips_and_is_finite(self):
        text = path_csv(self.obs)
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows), 20 * 2)
        self.assertEqual(tuple(rows[0]), PATH_COLUMNS)
        json.dumps(build_content(self.obs), allow_nan=False)


class TestNumericAndConfig(unittest.TestCase):
    def test_paired_headroom_difference_cannot_overflow(self):
        big = 1.7e308
        deltas = [Fraction(big) - Fraction(-big), Fraction(1.5) - Fraction(1.0)]
        q, unrep = _delta_quantiles(deltas, [0.0, 0.5, 1.0])
        self.assertEqual(q['0'], 0.5)
        self.assertIsNone(q['1'])                          # not representable: never infinity
        self.assertGreaterEqual(unrep, 1)
        self.assertEqual(float(big) - float(-big), float('inf'))     # what float arithmetic did
        json.dumps(q, allow_nan=False)

    def test_quantile_configuration_is_validated(self):
        for bad in ([], [1.5], [-0.1], [float('nan')], [float('inf')], ['0.5'], [True],
                    [0.5, 0.5], 'abc', None, [0.1234567, 0.1234568]):
            with self.assertRaises(ValueError, msg=repr(bad)):
                validate_quantiles(bad)
        self.assertEqual(validate_quantiles([0, 0.5, 1]), [0.0, 0.5, 1.0])
        b = batch(8, anchor_scenario='downside')
        d = shipped_contract(b.grid)
        o = observe_verified(d, b, recovery(b), CovenantPackage(dict(
            schema='covenant_package_v2', covenants=[cov(threshold=TH(7.0), breach=NO_CLOCKS)]),
            d))
        for bad in (dict(quantiles=[2.0]), dict(quantiles=[]), dict(unknown_key=1)):
            with self.assertRaises(CovenantReportError):
                build_content(o, bad)
            with self.assertRaises(CovenantComparisonError):
                compare_packages(o, o, bad)
        self.assertEqual(build_content(o, dict(quantiles=[0, 1]))['binding']['config'][
            'quantiles'], [0.0, 1.0])


if __name__ == '__main__':
    unittest.main()
