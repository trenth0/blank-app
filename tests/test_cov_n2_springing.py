"""N2 (CV5): springing activation and minimum liquidity, S1-S10 at the clarified executable
scope, zero commitment, unknown activation, deactivation with an open breach, and
actual-engine identity and reconciliation (synthetic data only)."""
import datetime as dt
import unittest
from fractions import Fraction

from credit_engine.covenants.metrics import activation, evaluate
from credit_engine.covenants.monitor import monitor_covenant
from credit_engine.covenants.observe import observe_contract, observe_path
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.timing.batch import evaluate_contract
from tests.covenant_helpers import cov, mset, quarter, rev, snap
from tests.dated_risk_helpers import batch, recovery, shipped_contract, shipped_grid

TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731
ACT = dict(measure='revolver_utilisation', operator='>', threshold=0.35, revolvers='all')
FIRST = dict(first_measurement_date='2027-06-30')
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
LIQ = dict(include_undrawn='eligible_available', revolvers='all',
           undrawn_permitted_use='unrestricted', effective_limit='commitment')


def pkg(dc, *covs):
    return CovenantPackage(dict(schema='covenant_package_v2', covenants=list(covs)), dc)


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dc = shipped_contract(shipped_grid())

    def spring(self, act=None, **kw):
        kw.setdefault('threshold', TH(5.0))
        kw.setdefault('timing', FIRST)
        return pkg(self.dc, cov(activation=dict(ACT, **(act or {})), **kw))

    def ev(self, p, s, basis='end_of_day'):
        c = p.covenants[0]
        a = activation(c, s, basis)
        return a, evaluate(c, s, basis, 5.0)


class TestActivationS1toS4(Base):
    def test_s1_active_pass(self):
        a, e = self.ev(self.spring(), snap(debt=120.0, ebitda=25.0, revolvers=rev(20.0)))
        self.assertEqual((a['state'], e['outcome']), ('ACTIVE', 'PASS'))
        self.assertAlmostEqual(a['utilisation'], 0.4, places=12)
        self.assertAlmostEqual(e['headroom_abs'], 0.2, places=12)

    def test_s2_inactive_is_not_compliance(self):
        p = self.spring()
        rec = monitor_covenant(p.covenants[0], p, mset([quarter(
            '2027-06-30', debt=110.0, ebitda=25.0, revolvers=rev(10.0))], horizon='2027-09-30'))
        t = rec['tests'][0]
        self.assertEqual((t['lifecycle'], t['outcome'], t['headroom_abs']), ('INACTIVE', None, None))
        self.assertAlmostEqual(t['shadow']['metric'], 4.4, places=12)       # diagnostic only
        self.assertEqual(rec['outcomes']['activation']['cls'], 'KNOWN_NO_EVENT')
        self.assertEqual(rec['outcomes']['test_failure']['cls'], 'KNOWN_NO_EVENT')

    def test_s3_exact_threshold_decimal(self):
        s = snap(debt=117.5, ebitda=25.0, revolvers=rev(17.5))
        self.assertEqual(self.ev(self.spring(), s)[0]['state'], 'INACTIVE')
        a, e = self.ev(self.spring(dict(operator='>=')), s)
        self.assertEqual((a['state'], e['outcome']), ('ACTIVE', 'PASS'))
        # binary trap: 0.35 * 50.0 == 17.5 in floats, but e.g. 0.3 * 3.0 != 0.9 -> decimal rule
        s2 = snap(debt=10.0, ebitda=25.0, revolvers=rev(0.9, commitment=3.0))
        self.assertEqual(self.ev(self.spring(dict(operator='>=', threshold=0.3)), s2)[0]['state'],
                         'ACTIVE')

    def test_s4_active_failing_with_cure_record(self):
        p = self.spring(equity_cure=dict(allowed=True, max_uses_total=4, max_consecutive=2,
                                         max_amount=5.0, mechanic='ebitda_deemed'))
        a, e = self.ev(p, snap(debt=130.0, ebitda=25.0, revolvers=rev(30.0)))
        self.assertEqual((a['state'], e['outcome']), ('ACTIVE', 'FAIL'))
        self.assertAlmostEqual(e['cure_required']['boundary_amount'], 1.0, places=12)

    def test_drawn_amount_measure(self):
        p = self.spring(dict(measure='revolver_drawn', operator='>=', threshold=20.0))
        self.assertEqual(self.ev(p, snap(revolvers=rev(20.0)))[0]['state'], 'ACTIVE')
        self.assertEqual(self.ev(p, snap(revolvers=rev(19.99)))[0]['state'], 'INACTIVE')


class TestDeactivationS5S6(Base):
    def episode(self, breach, act=None, drawn=(30.0, 5.0), ebitda=(25.0, 25.0)):
        p = self.spring(act, breach=breach)
        snaps = [quarter(m, debt=130.0, ebitda=e, revolvers=rev(d))
                 for m, d, e in zip(('2027-06-30', '2027-09-30'), drawn, ebitda)]
        return monitor_covenant(p.covenants[0], p, mset(snaps))

    def test_breach_persists_by_default(self):
        r = self.episode(dict(notice_days=None, grace_days=0, cure_days=120, cure_anchor='breach'))
        self.assertEqual([t['lifecycle'] for t in r['tests'][:2]], ['FAIL', 'INACTIVE'])
        ep = r['episodes'][0]
        self.assertIsNone(ep['closed'])
        self.assertEqual((ep['eod_state'], ep['eod_date']),
                         ('CONTRACTUAL_EVENT_OF_DEFAULT', '2027-12-13'))

    def test_cure_on_deactivation_before_determination(self):
        br = dict(notice_days=None, grace_days=0, cure_days=120, cure_anchor='breach',
                  same_day_order='test_before_determination')
        r = self.episode(br, dict(on_deactivation='cure_on_deactivation'))
        ep = r['episodes'][0]
        self.assertEqual((ep['closed']['date'], ep['closed']['reason']),
                         ('2027-11-14', 'cured_by_deactivation'))
        self.assertEqual(ep['eod_state'], 'not_reached (cured)')

    def test_deactivation_after_determination_does_not_cure(self):
        br = dict(notice_days=None, grace_days=0, cure_days=30, cure_anchor='breach',
                  same_day_order='test_before_determination')
        r = self.episode(br, dict(on_deactivation='cure_on_deactivation'))
        ep = r['episodes'][0]
        self.assertEqual((ep['eod_state'], ep['eod_date']),
                         ('CONTRACTUAL_EVENT_OF_DEFAULT', '2027-09-14'))
        self.assertIsNone(ep['closed'])

    def test_unknown_activation_cannot_cure(self):
        br = dict(notice_days=None, grace_days=0, cure_days=120, cure_anchor='breach',
                  same_day_order='test_before_determination')
        p = self.spring(dict(on_deactivation='cure_on_deactivation'), breach=br)
        snaps = [quarter('2027-06-30', debt=130.0, ebitda=25.0, revolvers=rev(30.0)),
                 quarter('2027-09-30', debt=130.0, ebitda=25.0)]       # legacy: no revolvers
        r = monitor_covenant(p.covenants[0], p, mset(snaps))
        t = r['tests'][1]
        self.assertEqual(t['lifecycle'], 'ACTIVATION_UNDETERMINED')
        self.assertIn('no revolver stocks', t['activation']['reason'])
        ep = r['episodes'][0]
        self.assertIsNone(ep['closed'])
        self.assertEqual(ep['compliance_cure_undetermined'], '2027-11-14')
        self.assertEqual(ep['eod_state'], 'undetermined')
        self.assertEqual(r['outcomes']['contractual_eod']['cls'], 'UNKNOWN')
        self.assertEqual(r['outcomes']['activation']['cls'], 'KNOWN_EVENT')   # Q2 was active


class TestBindingAndEdges(Base):
    def test_activation_reads_bound_snapshot_not_later_balances(self):
        p = self.spring(timing=dict(FIRST, test_date=dict(rule='offset_days', days=143)),
                        breach=NO_CLOCKS)
        snaps = [quarter('2027-06-30', debt=130.0, ebitda=25.0, revolvers=rev(30.0)),
                 quarter('2027-09-30', debt=105.0, ebitda=25.0, revolvers=rev(5.0))]
        r = monitor_covenant(p.covenants[0], p, mset(snaps))
        t = r['tests'][0]
        self.assertEqual((t['T'], t['activation']['state'], t['lifecycle']),
                         ('2027-11-20', 'ACTIVE', 'FAIL'))     # 09-30 also released by 11-20

    def test_s10_same_date_basis(self):
        s = snap(debt=101.0, ebitda=25.0, revolvers=rev(6.0, commitment=20.0),
                 sod_revolvers=rev(0.0, commitment=20.0), sod=(100.0, 4.0))
        p = self.spring(dict(threshold=0.25))
        self.assertEqual(activation(p.covenants[0], s, 'end_of_day')['state'], 'ACTIVE')
        self.assertEqual(activation(p.covenants[0], s, 'start_of_day')['state'], 'INACTIVE')

    def test_zero_commitment(self):
        p = self.spring()
        a = activation(p.covenants[0], snap(revolvers=rev(0.0, commitment=0.0, status='closed')),
                       'end_of_day')
        self.assertEqual(a['state'], 'UNDETERMINED')
        self.assertIn('0/0', a['reason'])
        pz = self.spring(dict(zero_commitment='inactive'))
        self.assertEqual(activation(pz.covenants[0], snap(revolvers=rev(
            0.0, commitment=0.0, status='closed')), 'end_of_day')['state'], 'INACTIVE')
        a = activation(pz.covenants[0], snap(revolvers=rev(5.0, commitment=0.0)), 'end_of_day')
        self.assertEqual(a['state'], 'UNDETERMINED')            # never silently divided
        self.assertIn('zero commitment', a['reason'])

    def test_unsupported_or_missing_selected_revolver(self):
        p = self.spring(dict(revolvers=['revolver']))
        a = activation(p.covenants[0], snap(revolvers=rev(10.0, fid='revolver_r6')), 'end_of_day')
        self.assertEqual(a['state'], 'UNDETERMINED')            # never replaced by "all"
        a = activation(p.covenants[0], snap(revolvers=rev(10.0, commitment=None,
                                                         reconstruction='unsupported')),
                       'end_of_day')
        self.assertEqual(a['state'], 'UNDETERMINED')

    def test_undetermined_activation_with_passing_metric_is_a_known_non_failure(self):
        p = self.spring(breach=NO_CLOCKS)
        r = monitor_covenant(p.covenants[0], p, mset([quarter('2027-06-30', debt=100.0,
                                                              ebitda=25.0)], horizon='2027-09-30'))
        self.assertEqual(r['tests'][0]['lifecycle'], 'NO_FAILURE_ACTIVATION_UNDETERMINED')
        self.assertEqual(r['outcomes']['test_failure']['cls'], 'KNOWN_NO_EVENT')
        self.assertEqual(r['outcomes']['activation']['cls'], 'UNKNOWN')


class TestLiquidityS7toS9(Base):
    def liq(self, **profile):
        return pkg(self.dc, cov(id='Q1', metric='minimum_liquidity', operator='>=',
                                threshold=TH(15.0), timing=FIRST, profile=dict(LIQ, **profile)))

    def test_s7_s8_arithmetic_only_and_engine_limit_refused(self):
        # effective limit = commitment in the dated engine; reduced F2 limits are refused
        # (N1 test) and S7/S8 remain arithmetic fixtures (tests/test_v07_reference_cases.py)
        e = evaluate(self.liq().covenants[0], snap(cash=4.0, revolvers=rev(10.0)), 'end_of_day', 15.0)
        self.assertEqual((e['outcome'], e['numerator']), ('PASS', 44.0))

    def test_s9_restricted_and_none(self):
        e = evaluate(self.liq(undrawn_permitted_use='restricted').covenants[0],
                     snap(cash=4.0, revolvers=rev(10.0)), 'end_of_day', 15.0)
        self.assertEqual((e['outcome'], e['numerator']), ('FAIL', 4.0))
        self.assertEqual(e['liquidity']['excluded_undrawn'], 40.0)
        self.assertIn('CD26', e['liquidity']['excluded_reason'])
        e = evaluate(self.liq(include_undrawn='none').covenants[0],
                     snap(cash=4.0, revolvers=rev(10.0)), 'end_of_day', 15.0)
        self.assertEqual(e['numerator'], 4.0)

    def test_closed_revolver_gives_no_liquidity_and_legacy_schema_not_testable(self):
        e = evaluate(self.liq().covenants[0], snap(cash=4.0, revolvers=rev(
            0.0, commitment=0.0, status='closed')), 'end_of_day', 15.0)
        self.assertEqual(e['numerator'], 4.0)
        e = evaluate(self.liq().covenants[0], snap(cash=4.0), 'end_of_day', 15.0)
        self.assertEqual(e['status'], 'not_testable')
        self.assertIn('no revolver stocks', e['reason'])


class TestEngineSpringingAndLiquidity(unittest.TestCase):
    """Actual dated-engine paths: activation and liquidity reconcile independently to the
    bound measurement snapshot; financial outcomes are bit-identical."""

    @classmethod
    def setUpClass(cls):
        cls.b = batch(24, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.pk = pkg(cls.dc,
                     cov(id='S1', threshold=TH(8.5), activation=dict(ACT, threshold=0.3)),
                     cov(id='S2', threshold=TH(8.5), activation=dict(ACT, threshold=0.3,
                                                                    operator='>=')),
                     cov(id='Q1', metric='minimum_liquidity', operator='>=', threshold=TH(10.0),
                         profile=LIQ))
        cls.rs = recovery(cls.b)

    def test_identity_and_independent_reconciliation(self):
        plain = evaluate_contract(self.dc, self.b, self.rs)
        os_, recs = observe_contract(self.dc, self.b, self.rs, self.pk, None, workers=2)
        self.assertEqual(os_.fingerprint, plain.fingerprint)
        seen = set()
        for i in (0, 3, 7, 11, 19):
            obs = observe_path(self.dc, self.b.feed(i), self.b.grid, self.b.tax_settings(),
                               self.b.market(), self.rs, self.pk, self.b.path_ids[i])
            self.assertEqual(obs['covenants'].fingerprint, recs[i].fingerprint)
            ms = obs['measurements']
            for c in obs['covenants'].covenants:
                for t in c['tests']:
                    if 'snapshot_hash' not in t:
                        continue
                    s, _ = ms.snapshot_for(dt.date.fromisoformat(t['M']), dt.date(2099, 1, 1))
                    r = s.stock('end_of_day')['revolvers']['revolver']
                    if c['covenant_id'] in ('S1', 'S2'):
                        drawn, com = Fraction(r['drawn']), Fraction(r['commitment'])
                        ref = Fraction(3, 10) * com
                        on = drawn > ref if c['covenant_id'] == 'S1' else drawn >= ref
                        self.assertEqual(t['activation']['state'], 'ACTIVE' if on else 'INACTIVE')
                        seen.add(t['activation']['state'])
                    else:
                        cash = s.stock('end_of_day')['cash']
                        self.assertAlmostEqual(t['numerator'], cash + max(0.0, 25.0 - r['drawn']),
                                               places=9)
        self.assertEqual(seen, {'ACTIVE', 'INACTIVE'})


if __name__ == '__main__':
    unittest.main()
