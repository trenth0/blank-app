"""Observational covenant core: adversarial validation and regression tests for the defects
found in the CV0-CV4 self-review (D1-D5), lifecycle edge cases, integrity attacks and
observational identity across genuinely different financing structures and stress
environments (synthetic data only)."""
import copy
import json
import unittest

from credit_engine.covenants.measurement import derive_measurements
from credit_engine.covenants.monitor import monitor_covenant
from credit_engine.covenants.observe import (CovenantIntegrityError, observe_contract,
                                             observe_path, replay, verify_observation)
from credit_engine.covenants.metrics import evaluate, threshold_for
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.timing.batch import evaluate_contract
from tests.covenant_helpers import (COVERAGE, LEVERAGE, STRUCTURES, cov, mset, package,
                                    quarter, snap, structure)
from tests.dated_risk_helpers import batch, recovery, shipped_contract, shipped_grid

Q = ('2027-06-30', '2027-09-30', '2027-12-31', '2028-03-31', '2028-06-30', '2028-09-30')
FIRST = dict(first_measurement_date='2027-06-30')
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dc = shipped_contract(shipped_grid())

    def c(self, *covs, **kw):
        return CovenantPackage(package(*covs, **kw), self.dc)

    def run1(self, ebitdas, ms_kw=None, inputs=None, **kw):
        kw.setdefault('timing', FIRST)
        p = self.c(cov(**kw))
        snaps = [quarter(m, ebitda=e) for m, e in zip(Q, ebitdas) if e != 'missing']
        return monitor_covenant(p.covenants[0], p, mset(snaps, **(ms_kw or {})), inputs)


class TestDefectRegressions(Base):
    def test_d1_unknown_test_during_cure_by_compliance_window_is_not_a_known_eod(self):
        br = dict(notice_days=None, grace_days=0, cure_days=92, cure_anchor='breach',
                  cured_by_subsequent_compliance=True, same_day_order='test_before_determination')
        r = self.run1([22.5, None], breach=br)
        ep = r['episodes'][0]
        self.assertEqual(ep['compliance_cure_undetermined'], '2027-11-14')
        self.assertEqual(ep['eod_state'], 'undetermined')
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'UNKNOWN')
        r = self.run1([22.5, None, 27.0], breach=dict(br, cure_days=200))
        self.assertEqual(r['episodes'][0]['closed']['date'], '2028-02-14')   # later pass cures
        self.assertEqual(r['episodes'][0]['eod_state'], 'not_reached (cured)')

    def test_d2_unknown_tests_irrelevant_to_eod_do_not_make_it_unknown(self):
        r = self.run1([22.5, None, None], breach=NO_CLOCKS)     # unknowns after a known EoD
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'KNOWN_EVENT')
        self.assertEqual(r['outcomes']['test_failure']['cls'], 'KNOWN_EVENT')
        inp = {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-18'})}
        r = self.run1([22.5, None], inputs=inp, breach=dict(cure_days=200),
                      ms_kw=dict(path_end='2028-01-15'))
        self.assertTrue(r['episodes'][0]['eod_state'].startswith('censored'))
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'KNOWN_NO_EVENT')
        r = self.run1([27.0, None], ms_kw=dict(path_end='2027-12-01'))   # 11-14 + 31 > end
        self.assertEqual(r['outcomes']['test_failure']['cls'], 'UNKNOWN')
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'KNOWN_NO_EVENT')
        r = self.run1([27.0, None], ms_kw=dict(path_end='2028-03-01'))
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'UNKNOWN')

    def test_d3_term_order_does_not_change_results_or_fingerprints(self):
        terms = [dict(item='funded_debt', sign=1), dict(item='cash', sign=-1, cap=dict(amount=5.0)),
                 dict(item='interest_paid', sign=1)]
        mk = lambda t: cov(metric='defined_ratio', domain=dict(  # noqa: E731
            denominator_zero='fail', denominator_negative='fail'), profile=dict(
            numerator=t, denominator=[dict(item='ebitda', sign=1)], direction='maximum'))
        a, b = self.c(mk(terms)), self.c(mk(list(reversed(terms))))
        self.assertEqual(a.fingerprint, b.fingerprint)
        s = snap(debt=0.1, cash=0.3, ebitda=1.0, flows=dict(interest_paid=0.2))
        ra = evaluate(a.covenants[0], s, 'end_of_day', 4.5)
        rb = evaluate(b.covenants[0], s, 'end_of_day', 4.5)
        self.assertEqual(ra['metric'], rb['metric'])

    def test_d4_non_finite_metrics_never_crash_or_leak(self):
        p = self.c(cov(timing=FIRST, breach=NO_CLOCKS))
        r = evaluate(p.covenants[0], snap(ebitda=1e-320), 'end_of_day', 4.5)
        self.assertEqual((r['outcome'], r['metric'], r['headroom_abs']), ('FAIL', None, None))
        self.assertTrue(r['metric_not_finite'])
        cv = self.c(cov(COVERAGE, timing=FIRST)).covenants[0]
        r = evaluate(cv, snap(ebitda=1e10, flows=dict(interest_paid=1e-320, interest_due=1e-320)),
                     'end_of_day', 2.5)
        self.assertEqual(r['outcome'], 'PASS')
        rec = monitor_covenant(p.covenants[0], p, mset([quarter(Q[0], ebitda=1e-320)]))
        json.dumps(rec, allow_nan=False)                         # serialisable, no NaN/inf

    def test_d5_record_binding_and_full_rederivation(self):
        b = batch(16, anchor_scenario='downside')
        dc = shipped_contract(b.grid)
        pk = CovenantPackage(package(cov(threshold=TH(8.0))), dc)
        rs = recovery(b)
        obs = [observe_path(dc, b.feed(i), b.grid, b.tax_settings(), b.market(), rs, pk,
                            b.path_ids[i]) for i in (0, 1)]
        rec = obs[0]['covenants']
        bnd = rec.binding
        self.assertEqual(bnd['path_set'], dict(parent=b.parent.fingerprint(),
                                               subannual=b.sub.fingerprint))
        self.assertEqual(bnd['feed'], b.feed(0).fingerprint)
        self.assertEqual(bnd['reporting_lag_days'], 45)
        kw = dict(result=obs[0]['result'], outcome=obs[0]['outcome'], contract=dc,
                  time_grid=b.grid, package=pk, path_id=b.path_ids[0])
        verify_observation(rec, **kw)
        for bad in (dict(kw, path_id=b.path_ids[1]), dict(kw, inputs={'L1': dict(rule='unknown')}),
                    dict(kw, package=CovenantPackage(package(cov(threshold=TH(8.5))), dc))):
            with self.assertRaises(CovenantIntegrityError):
                verify_observation(rec, **bad)
        with self.assertRaises(CovenantIntegrityError):          # outcome of another path
            verify_observation(rec, **dict(kw, outcome=obs[1]['outcome']))
        with self.assertRaises(CovenantIntegrityError):          # whole record of another path
            verify_observation(obs[1]['covenants'], **kw)


class TestLifecycleEdges(Base):
    def test_multiple_episodes_of_one_covenant(self):
        br = dict(notice_days=None, grace_days=0, cure_days=92, cure_anchor='breach',
                  cured_by_subsequent_compliance=True, same_day_order='test_before_determination')
        r = self.run1([22.5, 27.0, 22.5, 22.5], breach=br)
        eps = r['episodes']
        self.assertEqual([(e['seq'], e['breach_date']) for e in eps],
                         [(1, '2027-08-14'), (2, '2028-02-14')])
        self.assertEqual(eps[0]['eod_state'], 'not_reached (cured)')     # pass 11-14 < D_e 11-15
        self.assertEqual(eps[1]['eod_state'], 'CONTRACTUAL_EVENT_OF_DEFAULT')
        self.assertEqual(eps[1]['continuing_failures'], ['2028-05-15'])

    def test_compliance_does_not_close_episode_unless_contract_says_so(self):
        r = self.run1([22.5, 27.0], breach=dict(cure_days=200),
                      inputs={'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-14'})})
        self.assertIsNone(r['episodes'][0]['closed'])

    def test_unknown_then_determinate(self):
        r = self.run1([None, 22.5], breach=NO_CLOCKS)
        self.assertEqual([t['lifecycle'] for t in r['tests'][:2]], ['NOT_TESTABLE', 'FAIL'])
        self.assertEqual(r['outcomes']['test_failure']['cls'], 'KNOWN_EVENT')
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'KNOWN_EVENT')

    def test_payment_default_before_determination(self):
        inp = {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-18'})}
        r = self.run1([22.5], inputs=inp, ms_kw=dict(path_end='2027-09-10'))
        ep = r['episodes'][0]
        self.assertTrue(ep['eod_state'].startswith('censored'))
        self.assertEqual({x['id']: x['status'] for x in ep['rights']}['acceleration'], 'censored')
        self.assertEqual(r['outcomes']['contractual_eod']['censored'], 'path_ended')

    def test_start_of_day_source_missing_is_not_testable(self):
        p = self.c(cov(timing=dict(FIRST, measurement_basis='start_of_day')))
        s = quarter(Q[0], ebitda=27.0)
        content = dict(json.loads(s._content))
        content['stocks']['start_of_day'] = dict(stock_source_date='2027-06-29', defined=False,
                                                 reason='before_closing')
        from credit_engine.covenants.measurement import MeasurementSnapshot
        rec = monitor_covenant(p.covenants[0], p, mset([MeasurementSnapshot(content)]))
        self.assertEqual(rec['tests'][0]['lifecycle'], 'NOT_TESTABLE')
        self.assertIn('before_closing', rec['tests'][0]['reason'])

    def test_eod_never_creates_financial_consequences(self):
        r = self.run1([22.5, 22.5], breach=NO_CLOCKS)
        text = json.dumps(r)
        for word in ('acceleration_executed', 'default_interest', 'draw_block', 'equity_injected',
                     'payment_default', 'recovery', 'amendment', 'waiver'):
            self.assertNotIn(word, text)
        self.assertFalse(any(x['exercised'] for e in r['episodes'] for x in e['rights']))

    def test_threshold_schedule_edges(self):
        th = dict(schedule=[{'from': '2027-09-01', 'value': 4.5}])
        r = self.run1([22.5, 27.0], threshold=th)
        self.assertEqual(r['tests'][0]['lifecycle'], 'NOT_APPLICABLE')   # no threshold in force
        p = self.c(cov(threshold=dict(schedule=[{'from': '2027-01-01', 'value': 4.5},
                                                {'from': '2027-06-30', 'value': 4.0}])))
        from datetime import date
        self.assertEqual(threshold_for(p.covenants[0], date(2027, 6, 30), date(2027, 8, 14)), 4.0)


class TestAdversarialRecords(Base):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.b = batch(16, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.pk = CovenantPackage(package(cov(threshold=TH(8.0))), cls.dc)
        cls.rs = recovery(cls.b)
        cls.o = observe_path(cls.dc, cls.b.feed(2), cls.b.grid, cls.b.tax_settings(),
                             cls.b.market(), cls.rs, cls.pk, cls.b.path_ids[2])

    def exp(self):
        return dict(result=self.o['result'].fingerprint, path_id=self.b.path_ids[2])

    def test_forged_but_self_consistent_measurements_rejected(self):
        """Recompute every hash after altering the lag, a value or a source date: the set is
        self-consistent, yet replay against independent identities or re-derivation fails."""
        from credit_engine.covenants.measurement import MeasurementSet, MeasurementSnapshot
        doc = self.o['measurements'].to_document()
        for mutate in (lambda d: d['binding'].update(lag_days=30),
                       lambda d: d['binding'].update(result='0' * 64),
                       lambda d: d['snapshots'][3]['ebitda_ttm'].update(value=99.0),
                       lambda d: d['snapshots'][3]['stocks']['end_of_day'].update(
                           stock_source_date='2027-01-01')):
            bad = copy.deepcopy(doc)
            mutate(bad)
            forged = MeasurementSet(bad['binding'], [MeasurementSnapshot(c) for c in bad['snapshots']])
            fdoc = forged.to_document()
            try:
                rec = replay(fdoc, self.pk, self.o['outcome'], None, expected=self.exp())
            except CovenantIntegrityError:
                continue
            with self.assertRaises(CovenantIntegrityError):
                verify_observation(rec, result=self.o['result'], outcome=self.o['outcome'],
                                   contract=self.dc, time_grid=self.b.grid, package=self.pk,
                                   path_id=self.b.path_ids[2])

    def test_record_from_another_structure_rejected(self):
        other = structure(self.b.grid, 'expensive_debt')
        pk2 = CovenantPackage(package(cov(threshold=TH(8.0))), other)
        o2 = observe_path(other, self.b.feed(2), self.b.grid, self.b.tax_settings(),
                          self.b.market(), self.rs, pk2, self.b.path_ids[2])
        with self.assertRaises(CovenantIntegrityError):
            o2['covenants'].verify(dict(contract=self.dc.fingerprint))
        with self.assertRaises(CovenantIntegrityError):
            verify_observation(o2['covenants'], result=self.o['result'], outcome=self.o['outcome'],
                               contract=self.dc, time_grid=self.b.grid, package=self.pk,
                               path_id=self.b.path_ids[2])

    def test_missing_or_reordered_determinations_detected(self):
        from credit_engine.covenants.observe import CovenantRecord
        doc = self.o['covenants'].to_document()
        for mutate in (lambda d: d['covenants'][0]['tests'].pop(2),
                       lambda d: d['covenants'][0]['tests'].reverse(),
                       lambda d: d['binding'].update(monitor='other')):
            bad = copy.deepcopy(doc)
            mutate(bad)
            with self.assertRaises(CovenantIntegrityError):
                CovenantRecord.from_document(bad)
            rebuilt = CovenantRecord(bad['binding'], bad['covenants'])   # self-consistent forgery
            with self.assertRaises(CovenantIntegrityError):
                verify_observation(rebuilt, result=self.o['result'], outcome=self.o['outcome'],
                                   contract=self.dc, time_grid=self.b.grid, package=self.pk,
                                   path_id=self.b.path_ids[2])

    def test_stale_measurements_for_changed_package_still_replay_but_bind_new_package(self):
        pk2 = CovenantPackage(package(cov(threshold=TH(8.5))), self.dc)
        rec = replay(self.o['measurements'].to_document(), pk2, self.o['outcome'], None,
                     expected=self.exp())
        self.assertEqual(rec.binding['package'], pk2.fingerprint)
        with self.assertRaises(CovenantIntegrityError):
            rec.verify(dict(package=self.pk.fingerprint))


class TestIdentityAcrossStructuresAndStress(unittest.TestCase):
    """B3: observational identity on genuinely different financing structures, forecast
    scenarios and stress environments, with covenant packages that produce compliance,
    deteriorating headroom, breaches, covenant EoDs (with and without payment default) and
    undetermined clocks."""

    def test_identity_matrix(self):
        tight = cov(threshold=TH(7.5))
        loose = cov(id='L9', threshold=TH(12.0))
        cvg = cov(COVERAGE, threshold=TH(1.8), timing=dict(first_measurement_date='2027-12-31'))
        seen = set()
        for scen in ('base', 'downside'):
            b = batch(12, anchor_scenario=scen, seed=20261215)
            rs = recovery(b)
            for name in STRUCTURES:
                dc = structure(b.grid, name)
                pk = CovenantPackage(package(tight, loose, cvg), dc)
                plain = evaluate_contract(dc, b, rs)
                os_, recs = observe_contract(dc, b, rs, pk, None)
                self.assertEqual(os_.fingerprint, plain.fingerprint, (scen, name))
                for o, r in zip(plain.outcomes, recs):
                    for c in r.covenants:
                        seen.add((c['outcomes']['contractual_eod']['cls'], o.status))
                        seen.add(('test', c['outcomes']['test_failure']['cls']))
        self.assertIn(('KNOWN_EVENT', 'defaulted'), seen)
        self.assertIn(('KNOWN_EVENT', 'performing'), seen)
        self.assertIn(('test', 'KNOWN_NO_EVENT'), seen)
        self.assertIn(('UNKNOWN', 'performing'), seen)           # unknown notice clocks

    def test_ledger_level_identity_per_structure(self):
        from credit_engine.timing.ledger import run_dated
        b = batch(12, anchor_scenario='downside', seed=20261215)
        for name in STRUCTURES:
            dc = structure(b.grid, name)
            pk = CovenantPackage(package(cov(threshold=TH(7.5))), dc)
            for i in (0, 7):
                f = b.feed(i)
                plain = run_dated(dc, f, b.grid, b.tax_settings(), b.market())
                obs = observe_path(dc, f, b.grid, b.tax_settings(), b.market(), recovery(b),
                                   pk, b.path_ids[i])
                r = obs['result']
                self.assertEqual((r.fingerprint, r.events, r.ledger, r.snapshots, r.default),
                                 (plain.fingerprint, plain.events, plain.ledger,
                                  plain.snapshots, plain.default))
                ms = derive_measurements(r, dc, b.grid, b.path_ids[i])
                self.assertEqual(ms.fingerprint, obs['measurements'].fingerprint)


if __name__ == '__main__':
    unittest.main()
