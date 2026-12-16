"""CV11 W3 regression (final review of PR #19): a springing covenant whose test row is
NOT_TESTABLE because no usable balance snapshot exists carries NO activation determination, so
it must not be reported as a complete activation determination; a covenant without an
activation shows activation as not applicable."""
import unittest

from credit_engine.covenants.monitor import monitor_covenant
from credit_engine.covenants.report import _per_date
from credit_engine.covenants.terms import CovenantPackage
from tests.covenant_helpers import cov, mset, quarter
from tests.dated_risk_helpers import shipped_contract, shipped_grid
from tests.test_risk_r02_population import row

TH = dict(schedule=[{'from': '2027-01-01', 'value': 5.0}])
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
ACT = dict(measure='revolver_utilisation', operator='>', threshold=0.35, revolvers='all',
           zero_commitment='inactive', on_deactivation='breach_persists')


def monitored(activation, snaps):
    kw = dict(id='L1', threshold=TH, breach=dict(NO_CLOCKS),
              timing=dict(first_measurement_date='2027-03-31'))
    if activation:
        kw['activation'] = dict(ACT)
    c = cov(**kw)
    dc = shipped_contract(shipped_grid())
    p = CovenantPackage(dict(schema='covenant_package_v2', covenants=[c]), dc)
    return monitor_covenant(p.covenants[0], p, mset(snaps, horizon='2028-01-01'))


class TestSpringingNotTestable(unittest.TestCase):
    def test_synthetic_rows(self):
        (d,) = _per_date([row('executed', 'NOT_TESTABLE'), row('executed', 'PASS')],
                         springing=True)
        self.assertTrue(d['population_complete'])
        self.assertFalse(d['failure_complete'])
        self.assertFalse(d['activation_complete'])
        self.assertEqual(d['activation_undetermined_not_testable'], 1)
        self.assertTrue(d['activation_applicable'])

    def test_a_non_springing_not_testable_row_leaves_activation_not_applicable(self):
        (d,) = _per_date([row('executed', 'NOT_TESTABLE'), row('executed', 'PASS')])
        self.assertFalse(d['activation_applicable'])
        self.assertEqual(d['activation_undetermined_not_testable'], 0)
        self.assertTrue(d['activation_complete'])            # vacuously: nothing to determine
        self.assertFalse(d['failure_complete'])              # the failure outcome IS unknown

    def test_real_monitor_row_with_missing_snapshot_and_no_activation_object(self):
        rec = monitored(True, [quarter('2027-06-30', debt=100.0, ebitda=25.0)])   # 2027-03-31 absent
        first = rec['tests'][0]
        self.assertEqual(first['lifecycle'], 'NOT_TESTABLE')
        self.assertNotIn('activation', first)                # no activation determination exists
        (d, *_) = _per_date([(rec, None)], springing=True)
        self.assertEqual(d['lifecycle'].get('NOT_TESTABLE'), 1)
        self.assertFalse(d['activation_complete'])
        self.assertEqual(d['activation_undetermined_not_testable'], 1)
        (e, *_) = _per_date([(monitored(False, [quarter('2027-06-30', debt=100.0,
                                                        ebitda=25.0)]), None)])
        self.assertFalse(e['activation_applicable'])

    def test_determined_activation_stays_complete(self):
        (d,) = _per_date([row('executed', 'INACTIVE'), row('executed', 'PASS')], springing=True)
        self.assertTrue(d['activation_complete'])
        self.assertEqual(d['activation_undetermined_not_testable'], 0)


if __name__ == '__main__':
    unittest.main()
