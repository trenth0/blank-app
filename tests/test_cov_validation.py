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
        """CORE-R01: recompute every hash after altering the lag, a value or a source date.
        The forged set is self-consistent, yet verified replay refuses it BEFORE producing any
        record, because its fingerprint is not the independently trusted one."""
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
            forged.verify()                                      # internally consistent
            with self.assertRaises(CovenantIntegrityError):
                replay(fdoc, self.pk, self.o['outcome'], None,
                       trusted_measurements=self.o['measurements'].fingerprint)
        # a forged binding is refused even if the caller wrongly trusts the forgery's digest,
        # because the verified outcome fixes the expected result, path, feed and grid
        bad = copy.deepcopy(doc)
        bad['binding'].update(result='0' * 64)
        forged = MeasurementSet(bad['binding'], [MeasurementSnapshot(c) for c in bad['snapshots']])
        with self.assertRaises(CovenantIntegrityError):
            replay(forged.to_document(), self.pk, self.o['outcome'], None,
                   trusted_measurements=forged.fingerprint)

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
                     trusted_measurements=self.o['measurements'].fingerprint)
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


class TestCoreR01PathIdentity(unittest.TestCase):
    """CORE-R01: caller-supplied path identity and result coherence are checked against the
    verified financial outcome itself, not against a previously correct record."""

    @classmethod
    def setUpClass(cls):
        from credit_engine.timing.outcomes import evaluate_dated_outcome
        cls.b = batch(4, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.pk = CovenantPackage(package(cov(threshold=TH(8.0))), cls.dc)
        rs = recovery(cls.b)
        cls.runs = [evaluate_dated_outcome(cls.dc, cls.b.feed(i), cls.b.grid, cls.b.tax_settings(),
                                           cls.b.market(), rs, keep_result=True) for i in (0, 1)]

    def obs(self, result, outcome, path_id, contract=None):
        from credit_engine.covenants.observe import observe_result
        return observe_result(result, outcome, contract or self.dc, self.b.grid, self.pk, path_id)

    def test_wrong_path_id_refused(self):
        (o0, r0), _ = self.runs
        self.obs(r0, o0, self.b.path_ids[0])
        with self.assertRaises(CovenantIntegrityError):
            self.obs(r0, o0, self.b.path_ids[1])
        with self.assertRaises(CovenantIntegrityError):
            observe_path(self.dc, self.b.feed(0), self.b.grid, self.b.tax_settings(),
                         self.b.market(), recovery(self.b), self.pk, self.b.path_ids[3])

    def test_result_of_another_path_or_missing_result_refused(self):
        (o0, r0), (o1, r1) = self.runs
        with self.assertRaises(CovenantIntegrityError):
            self.obs(r1, o0, self.b.path_ids[0])
        with self.assertRaises(CovenantIntegrityError):        # non-refused outcome, no result
            self.obs(None, o0, self.b.path_ids[0])

    def test_refused_path_identity_checked(self):
        from credit_engine.timing.outcomes import _refused
        (o0, r0), _ = self.runs
        ref = _refused(o0.binding, 'synthetic refusal for the test')
        _, rec = self.obs(None, ref, self.b.path_ids[0])
        self.assertTrue(all(c['status'] == 'path_refused' for c in rec.covenants))
        with self.assertRaises(CovenantIntegrityError):
            self.obs(None, ref, self.b.path_ids[1])
        with self.assertRaises(CovenantIntegrityError):        # result for a refused path
            self.obs(r0, ref, self.b.path_ids[0])

    def test_contract_grid_coherence(self):
        (o0, r0), _ = self.runs
        other = shipped_contract(self.b.grid, lag_days=1)
        pk2 = CovenantPackage(package(cov(threshold=TH(8.0))), other)
        from credit_engine.covenants.observe import observe_result
        with self.assertRaises(CovenantIntegrityError):
            observe_result(r0, o0, other, self.b.grid, pk2, self.b.path_ids[0])
        with self.assertRaises(CovenantIntegrityError):
            verify_observation(self.obs(r0, o0, self.b.path_ids[0])[1], result=r0, outcome=o0,
                               contract=self.dc, time_grid=self.b.grid, package=self.pk,
                               path_id=self.b.path_ids[1])


class TestCoreR02CureWindowsAndCensoring(Base):
    """CORE-R02: cure windows from the actual contractual anchor; eligibility separate from
    the window; earliest-possible determinations after path end are censored, not unknown;
    unknowns that could have mattered while alive stay unknown."""

    def cr(self, r):
        return r['episodes'][0]['cure_right']

    def test_breach_anchor_window_opens_on_breach(self):
        r = self.run1([22.5], breach=dict(notice_days=None, cure_anchor='breach'))
        w = self.cr(r)['window']
        self.assertEqual((w['state'], w['opens'], w['last']), ('determined', '2027-08-14', '2027-09-13'))

    def test_serial_grace_window_opens_after_grace(self):
        r = self.run1([22.5], breach=dict(notice_days=None, grace_days=10, cure_anchor='grace_end',
                                          composition='serial'))
        cr = self.cr(r)
        self.assertEqual(cr['eligible_at'], '2027-08-14')
        self.assertEqual((cr['window']['opens'], cr['window']['last']), ('2027-08-25', '2027-09-23'))

    def test_pending_notice_window_not_open_while_alive(self):
        inp = {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-18'})}
        r = self.run1([22.5], inputs=inp, ms_kw=dict(path_end='2027-08-16'))
        cr, ep = self.cr(r), r['episodes'][0]
        self.assertEqual(cr['window']['opens'], '2027-08-18')
        self.assertFalse(cr['window_open_while_alive'])
        self.assertEqual([n['state'] for n in ep['notice']], ['PENDING'])   # never revised
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'KNOWN_NO_EVENT')

    def test_late_notice_rules(self):
        late = {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-22'})}
        r = self.run1([22.5], inputs=late, breach=dict(late_notice_rule='clock_from_deadline'))
        w = self.cr(r)['window']
        self.assertEqual((w['opens'], w['last']), ('2027-08-21', '2027-09-19'))
        r = self.run1([22.5], inputs=late)                                   # contract silent
        self.assertEqual(self.cr(r)['window']['state'], 'undetermined')
        self.assertIsNone(self.cr(r)['window_open_while_alive'])

    def test_no_cure_period_is_not_a_window(self):
        r = self.run1([22.5], breach=NO_CLOCKS)
        cr = self.cr(r)
        self.assertEqual(cr['window']['state'], 'no_cure_period')
        self.assertFalse(cr['window_open_while_alive'])

    def test_unknown_clock_with_earliest_determination_after_path_end(self):
        r = self.run1([22.5], ms_kw=dict(path_end='2027-08-20'))          # reviewer's example
        ep = r['episodes'][0]
        self.assertEqual(ep['eod_state'], 'censored (earliest possible determination after path end)')
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'KNOWN_NO_EVENT')
        self.assertEqual(r['outcomes']['contractual_eod']['censored'], 'path_ended')
        self.assertEqual(self.cr(r)['window']['state'], 'undetermined')     # still visible
        r = self.run1([22.5], ms_kw=dict(path_end='2027-09-14'))            # could determine
        self.assertEqual(r['episodes'][0]['eod_state'], 'undetermined')
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'UNKNOWN')

    def test_possible_cure_cannot_make_a_post_end_determination_unknown(self):
        br = dict(notice_days=None, grace_days=0, cure_days=92, cure_anchor='breach',
                  cured_by_subsequent_compliance=True, same_day_order='test_before_determination')
        r = self.run1([22.5, None], breach=br, ms_kw=dict(path_end='2027-11-14'))
        ep = r['episodes'][0]
        self.assertEqual(ep['compliance_cure_undetermined'], '2027-11-14')   # unknown kept visible
        self.assertEqual(ep['eod_state'], 'censored (determination after path end)')
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'KNOWN_NO_EVENT')
        r = self.run1([22.5, None], breach=br)                               # alive: unknown
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'UNKNOWN')


class TestCoreR03NumericalBoundaries(Base):
    """CORE-R03: finite inputs whose later calculations overflow never emit NaN/infinity;
    the determination is kept when only a diagnostic is unrepresentable; overflowing
    components make the test explicitly not testable."""

    def ev(self, c, s, th):
        r = evaluate(c, s, 'end_of_day', th)
        json.dumps(r, allow_nan=False)                            # serialisable, no NaN/inf
        return r

    def test_tiny_ratio_threshold_keeps_determination(self):
        c = self.c(cov(threshold=TH(1e-320))).covenants[0]
        r = self.ev(c, snap(debt=100.0, ebitda=25.0), 1e-320)
        self.assertEqual((r['status'], r['outcome']), ('determined', 'FAIL'))
        self.assertIsNotNone(r['headroom_abs'])
        self.assertIsNone(r['headroom_rel'])
        self.assertIn('headroom_rel', r['unrepresentable'])
        self.assertIsNone(r['cure_required']['boundary_amount'])  # 100 / 1e-320 overflows
        self.assertIn('not finite', r['cure_required']['reason'])

    def test_large_metric_with_stated_rounding(self):
        c = self.c(cov(rounding=dict(decimals=2, method='half_up'))).covenants[0]
        r = self.ev(c, snap(debt=1e30, ebitda=1.0), 4.5)
        self.assertEqual((r['outcome'], r['compared_metric']), ('FAIL', 1e30))
        c6 = self.c(cov(rounding=dict(decimals=6, method='half_even'))).covenants[0]
        r = self.ev(c6, snap(debt=1.7e308, ebitda=1.0), 4.5)
        self.assertEqual(r['outcome'], 'FAIL')

    def test_overflowing_headroom_is_a_diagnostic_only(self):
        c = self.c(cov(metric='defined_ratio', threshold=TH(1.7e308),
                       domain=dict(denominator_zero='fail', denominator_negative='fail'),
                       profile=dict(numerator=[dict(item='cash', sign=-1)],
                                    denominator=[dict(item='ebitda', sign=1)],
                                    direction='maximum'))).covenants[0]
        r = self.ev(c, snap(cash=1.7e308, ebitda=1.0), 1.7e308)
        self.assertEqual(r['outcome'], 'PASS')                    # -1.7e308 <= 1.7e308
        self.assertIsNone(r['headroom_abs'])
        self.assertIn('headroom_abs', r['unrepresentable'])

    def test_overflowing_signed_or_capped_sums_not_testable(self):
        lvl = lambda terms: self.c(cov(metric='defined_level', operator='>=',  # noqa: E731
                                       threshold=TH(1.0), profile=dict(
                                           value=terms, direction='minimum'))).covenants[0]
        s = snap(debt=1.5e308, ebitda=25.0, flows=dict(interest_paid=1.5e308))
        r = self.ev(lvl([dict(item='funded_debt', sign=1), dict(item='interest_paid', sign=1)]),
                    s, 1.0)
        self.assertEqual(r['status'], 'not_testable')
        self.assertIn('overflow', r['reason'])
        r = self.ev(lvl([dict(item='ebitda', sign=1, cap=dict(percent=10.0, of=[
            dict(item='funded_debt', sign=1), dict(item='interest_paid', sign=1)]))]), s, 1.0)
        self.assertEqual(r['status'], 'not_testable')

    def test_monitor_records_stay_serialisable(self):
        p = self.c(cov(timing=FIRST, threshold=TH(1e-320)))
        rec = monitor_covenant(p.covenants[0], p, mset([quarter(Q[0], ebitda=25.0)]))
        json.dumps(rec, allow_nan=False)
        self.assertEqual(rec['tests'][0]['lifecycle'], 'FAIL')
