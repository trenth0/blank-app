"""N4 (CV7 detail): timing intervals and bounds, lead times, stress duration, headroom
(exact vs upper-bound minima), cure and rights, joint tables, unchanged financial risk
(synthetic data only)."""
import datetime as dt
import json
import unittest
from types import SimpleNamespace

from credit_engine.covenants.monitor import monitor_covenant
from credit_engine.covenants.report import build_content
from credit_engine.covenants.report_detail import cure_and_rights, headroom, quantiles, timing
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import observe_verified
from credit_engine.timing.batch import evaluate_contract
from credit_engine.timing.risk import dated_risk
from tests.covenant_helpers import cov, mset, package, quarter, rev
from tests.dated_risk_helpers import batch, recovery, shipped_contract, shipped_grid

Q = ('2027-06-30', '2027-09-30', '2027-12-31', '2028-03-31')
FIRST = dict(first_measurement_date='2027-06-30')
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
CFG = dict(quantiles=[0.0, 0.5, 1.0])


def outcome(status='performing', default=None, kind=None):
    return SimpleNamespace(status=status, default_date=default, default_type=kind,
                           binding=dict(closing='2027-01-01', horizon_end='2029-01-01'))


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dc = shipped_contract(shipped_grid())

    def rec(self, ebitdas, path_end=None, inputs=None, pk=None, **kw):
        kw.setdefault('timing', FIRST)
        p = pk or CovenantPackage(package(cov(**kw)), self.dc)
        snaps = [quarter(m, ebitda=e) for m, e in zip(Q, ebitdas) if e != 'missing']
        return p.covenants[0], monitor_covenant(p.covenants[0], p, mset(snaps, path_end=path_end,
                                                                         horizon='2028-06-01'),
                                                inputs)

    def obs(self, *outs):
        return SimpleNamespace(outcome_set=SimpleNamespace(outcomes=list(outs)))


class TestTiming(Base):
    def test_first_failure_exact_and_interval(self):
        c, r1 = self.rec([22.5, 22.5], breach=NO_CLOCKS)
        _, r2 = self.rec([None, 22.5], breach=NO_CLOCKS)
        o = outcome()
        t = timing(c, [(r1, o), (r2, o)], self.obs(o), CFG)
        ff = t['first_failed_test']
        self.assertEqual((ff['counts']['exact'], ff['counts']['interval']), (1, 1))
        self.assertEqual(ff['exact_days_from_closing']['quantiles']['0'], 225)   # 2027-08-14

    def test_eod_exact_bounded_and_lead_times(self):
        c, exact = self.rec([22.5], breach=NO_CLOCKS, path_end='2027-09-30')
        _, bounded = self.rec([None, 22.5], breach=NO_CLOCKS, path_end='2028-01-31')
        _, perf = self.rec([22.5], breach=NO_CLOCKS)
        rows = [(exact, outcome('defaulted', '2027-09-30', 'payment_default')),
                (bounded, outcome('defaulted', '2028-01-31', 'maturity_default')),
                (perf, outcome())]
        t = timing(c, rows, self.obs(*[o for _, o in rows]), CFG)
        self.assertEqual(t['first_contractual_eod']['counts']['exact'], 2)
        self.assertEqual(t['first_contractual_eod']['counts']['bounded'], 1)
        lt = t['lead_time_to_financial_default']
        self.assertEqual(lt['ordering'], {'eod_before_maturity_default': 1,
                                          'eod_before_payment_default': 1,
                                          'eod_without_financial_default': 1})
        self.assertEqual(lt['exact_days']['quantiles']['0'], 47)              # 08-14 -> 09-30
        self.assertEqual(lt['lower_bound_days']['quantiles']['0'], 78)        # 11-14 -> 01-31

    def test_default_before_determination_and_uncertain_ordering(self):
        inp = {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-18'})}
        c, cens = self.rec([22.5], inputs=inp, path_end='2027-09-01')
        _, unk = self.rec([22.5], path_end='2028-01-01')                     # notice unknown
        rows = [(cens, outcome('defaulted', '2027-09-01', 'payment_default')),
                (unk, outcome('defaulted', '2028-01-01', 'payment_default'))]
        t = timing(c, rows, self.obs(*[o for _, o in rows]), CFG)
        self.assertEqual(t['lead_time_to_financial_default']['ordering'],
                         {'default_before_determination': 1, 'uncertain_ordering': 1})

    def test_stress_duration_exact_lower_and_uncertain(self):
        br = dict(notice_days=None, grace_days=0, cure_days=92, cure_anchor='breach',
                  cured_by_subsequent_compliance=True, same_day_order='test_before_determination')
        c, closed = self.rec([22.5, 27.0], breach=br)
        _, unc = self.rec([22.5, None], breach=br)
        _, opened = self.rec([22.5, 22.5], breach=NO_CLOCKS, path_end='2027-12-31')
        rows = [(closed, outcome()), (unc, outcome()),
                (opened, outcome('defaulted', '2027-12-31', 'payment_default'))]
        sd = timing(c, rows, self.obs(*[o for _, o in rows]), CFG)['stress_duration']
        self.assertEqual(sd['exact_days']['quantiles']['0'], 92)              # 08-14 -> 11-14
        self.assertEqual(sd['uncertain'], 1)
        self.assertEqual(sd['lower_bound_days']['quantiles']['0'], 140)       # 08-14..12-31


class TestHeadroomCureRights(Base):
    def test_exact_and_upper_bound_minima_not_pooled(self):
        c, full = self.rec([27.0, 25.0, 26.0, 26.0])
        _, part = self.rec([27.0, None, 26.0, 26.0])
        h = headroom(c, [(full, outcome()), (part, outcome())], None, CFG)
        self.assertEqual(h['units'], 'turns of EBITDA')
        self.assertEqual(h['path_minimum_exact']['count'], 1)
        self.assertEqual(h['path_minimum_upper_bound']['count'], 1)
        self.assertAlmostEqual(h['path_minimum_exact']['quantiles']['0'], 4.5 - 110 / 25, places=12)
        self.assertEqual(h['per_date'][1]['excluded'], {'not_testable': 1})

    def test_inactive_excluded_and_counted(self):
        pk = CovenantPackage(dict(schema='covenant_package_v2', covenants=[cov(
            timing=FIRST, activation=dict(measure='revolver_utilisation', operator='>',
                                          threshold=0.35, revolvers='all'))]), self.dc)
        p = pk.covenants[0]
        snaps = [quarter('2027-06-30', ebitda=27.0, revolvers=rev(10.0)),
                 quarter('2027-09-30', ebitda=27.0, revolvers=rev(30.0))]
        r = monitor_covenant(p, pk, mset(snaps, horizon='2027-12-01'))
        h = headroom(p, [(r, outcome())], None, CFG)
        self.assertEqual(h['per_date'][0]['excluded'], {'inactive': 1})
        self.assertEqual(h['path_minimum_exact']['count'], 1)                 # inactive is known

    def test_cure_requirements_and_rights_never_exercised(self):
        c, r = self.rec([22.5], inputs={'L1': dict(rule='dated',
                                                   deliveries={'2027-08-14': '2027-08-18'})})
        cr = cure_and_rights(c, [(r, outcome())], None, CFG)
        self.assertEqual(cr['cure_requirements']['sufficient'], 1)
        self.assertEqual(cr['cure_windows']['states']['determined'], 1)
        self.assertEqual(cr['rights']['draw_stop']['exercisable_undetermined'], 1)
        self.assertEqual(sum(x['exercised'] for x in cr['rights'].values()), 0)
        c2, r2 = self.rec([22.5], operator='<')
        cr = cure_and_rights(c2, [(r2, outcome())], None, CFG)
        self.assertEqual(cr['cure_requirements']['infimum'], 1)    # strict: boundary not enough

    def test_quantiles_nearest_rank(self):
        self.assertEqual(quantiles([5, 1, 3, 2, 4], [0, 0.2, 0.5, 0.9, 1.0]),
                         {'0': 1, '0.2': 1, '0.5': 3, '0.9': 5, '1': 5})
        self.assertIsNone(quantiles([], [0.5]))


class TestEngineDetail(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(30, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.rs = recovery(cls.b)
        th = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])  # noqa: E731
        cls.pk = CovenantPackage(dict(schema='covenant_package_v2', covenants=[
            cov(id='L0', threshold=th(7.5), breach=NO_CLOCKS),
            cov(id='L1', threshold=th(8.0))]), cls.dc)
        cls.obs = observe_verified(cls.dc, cls.b, cls.rs, cls.pk,
                                   {'L1': dict(rule='assumed', days=2, accepted=True)})
        cls.rep = build_content(cls.obs)

    def test_joint_margins_and_financial_risk_unchanged(self):
        plain = evaluate_contract(self.dc, self.b, self.rs)
        self.assertEqual(self.rep['financial']['outcome_set'], plain.fingerprint)
        self.assertEqual(json.dumps(self.rep['financial']['dated_risk'], sort_keys=True),
                         json.dumps(dated_risk(plain), sort_keys=True))
        for cid in ('L0', 'L1'):
            j = self.rep['covenants'][cid]['joint']
            self.assertEqual(sum(j['financial_margins'].values()), 30)
            for t in j['tables'].values():
                self.assertEqual(sum(sum(r.values()) for r in t.values()), 30)
        order = self.rep['covenants']['L0']['timing']['lead_time_to_financial_default']['ordering']
        self.assertTrue(any(k.startswith('eod_before') for k in order), order)
        json.dumps(self.rep, allow_nan=False)


if __name__ == '__main__':
    unittest.main()
