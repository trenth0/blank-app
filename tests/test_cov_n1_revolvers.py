"""N1: revolver measurement extension (V07-MEASUREMENT-3): commitment histories, draws,
repayments, closure, maturity, replacement, zero commitment, reconciliation, legacy schema
and tampering (synthetic data only)."""
import copy
import datetime as dt
import unittest

from credit_engine.covenants.measurement import (MeasurementIntegrityError, MeasurementSet,
                                                 derive_measurements)
from credit_engine.timing.outcomes import evaluate_dated_outcome
from tests.dated_risk_helpers import batch, recovery, shipped_contract

D = dt.date.fromisoformat


class _View:
    """Read-only duck-typed DatedResult with substituted parts (tests only)."""

    def __init__(self, r, events=None, closing_state=None):
        for k in ('basis', 'fingerprint', 'default', 'status', 'ledger', 'snapshots'):
            setattr(self, k, getattr(r, k))
        self.events = tuple(events if events is not None else r.events)
        self.closing_state = closing_state if closing_state is not None else r.closing_state

    def verify(self):
        return self


def run(b, dc, i):
    return evaluate_dated_outcome(dc, b.feed(i), b.grid, b.tax_settings(), b.market(),
                                  recovery(b), keep_result=True)


class TestRevolverMeasurement(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(30, horizon='2034-01-01')                   # base scenario
        cls.dc = shipped_contract(cls.b.grid)
        cls.o0, cls.r0 = run(cls.b, cls.dc, 0)                     # revolver renewed 2032-01-01
        cls.ms0 = derive_measurements(cls.r0, cls.dc, cls.b.grid, cls.b.path_ids[0])
        cls.o2, cls.r2 = run(cls.b, cls.dc, 2)                     # same-day draw + repayment
        cls.ms2 = derive_measurements(cls.r2, cls.dc, cls.b.grid, cls.b.path_ids[2])

    def rv(self, ms, m, basis='end_of_day'):
        s, _ = ms.snapshot_for(D(m), D('2099-01-01'))
        return s.stock(basis)['revolvers']

    def test_ordinary_commitment_draws_and_availability(self):
        for s in self.ms2.snapshots[:8]:
            r = s.stock('end_of_day')['revolvers']['revolver']
            self.assertEqual((r['status'], r['commitment'], r['effective_limit']), ('open', 25.0, 25.0))
            self.assertEqual(r['drawn'], s.stock('end_of_day')['principal']['revolver'])
            self.assertAlmostEqual(r['eligible_available'], max(0.0, 25.0 - r['drawn']), places=12)
            self.assertEqual(r['reconstruction'], 'verified')

    def test_same_day_draw_and_repayment_netted_at_end_of_day(self):
        kinds = {e['kind'] for e in self.r2.events
                 if e['date'] == D('2027-04-01') and e['facility'] == 'revolver'}
        self.assertTrue({'revolver_draw', 'revolver_repayment'} <= kinds)
        exp = sum((e['amount'] if e['kind'] in ('funding', 'revolver_draw') else -e['amount'])
                  for e in self.r2.events if e['facility'] == 'revolver' and
                  e['date'] <= D('2027-06-30') and e['kind'] in ('funding', 'revolver_draw',
                                                                 'revolver_repayment', 'sweep_paid'))
        self.assertAlmostEqual(self.rv(self.ms2, '2027-06-30')['revolver']['drawn'], exp, places=9)

    def test_maturity_closure_and_supported_replacement(self):
        before = self.rv(self.ms0, '2031-12-31')
        after = self.rv(self.ms0, '2032-03-31')
        self.assertEqual(before['revolver']['status'], 'open')
        self.assertEqual(before['revolver_r6']['status'], 'not_funded')
        a = after['revolver']
        self.assertEqual((a['status'], a['closed_on'], a['commitment'], a['eligible_available']),
                         ('closed', '2032-01-01', 0.0, 0.0))             # no artificial liquidity
        r6 = after['revolver_r6']
        self.assertEqual((r6['status'], r6['replaces'], r6['reconstruction']),
                         ('open', 'revolver', 'verified'))
        self.assertEqual(r6['commitment'], self.r0.closing_state['facilities']['revolver_r6']['commitment'])

    def test_start_of_day_basis_on_closure_date_boundary(self):
        s = self.rv(self.ms0, '2031-12-31', 'start_of_day')['revolver']
        self.assertEqual(s['status'], 'open')

    def test_unsupported_replacement_not_inferred(self):
        cs = dict(self.r0.closing_state)
        cs['facilities'] = {k: dict(v) for k, v in cs['facilities'].items()}
        cs['facilities']['revolver_r6']['closed'] = True
        ms = derive_measurements(_View(self.r0, closing_state=cs), self.dc, self.b.grid,
                                 self.b.path_ids[0])
        r6 = self.rv(ms, '2032-03-31')['revolver_r6']
        self.assertEqual((r6['reconstruction'], r6['commitment'], r6['eligible_available']),
                         ('unsupported', None, None))
        self.assertIn('not inferred', r6['reason'])

    def test_draw_above_commitment_or_after_closure_refused(self):
        ev = list(self.r2.events)
        i = next(k for k, e in enumerate(ev) if e['kind'] == 'revolver_draw')
        ev[i] = dict(ev[i], amount=ev[i]['amount'] + 30.0)
        with self.assertRaises(MeasurementIntegrityError):
            derive_measurements(_View(self.r2, events=ev), self.dc, self.b.grid, 'p')
        ev = list(self.r0.events)
        j = next(k for k, e in enumerate(ev) if e['kind'] == 'facility_closed'
                 and e['facility'] == 'revolver')
        ev.insert(j + 1, dict(date=D('2032-01-01'), phase='P6', kind='revolver_draw',
                              facility='revolver', amount=1.0))  # positive drawn, zero commitment
        with self.assertRaises(MeasurementIntegrityError):
            derive_measurements(_View(self.r0, events=ev), self.dc, self.b.grid, 'p')

    def test_legacy_v2_documents_readable_and_tampering_detected(self):
        doc = self.ms2.to_document()
        self.assertEqual(doc['schema'], 'V07-MEASUREMENT-3')
        self.assertEqual(MeasurementSet.from_document(doc).fingerprint, self.ms2.fingerprint)
        legacy = copy.deepcopy(doc)
        legacy['schema'] = legacy['binding']['schema'] = 'V07-MEASUREMENT-2'
        for c in legacy['snapshots']:
            c['schema'] = 'V07-MEASUREMENT-2'
            for basis in ('end_of_day', 'start_of_day'):
                c['stocks'][basis].pop('revolvers', None)
        from credit_engine.covenants.measurement import MeasurementSnapshot
        old = MeasurementSet(legacy['binding'], [MeasurementSnapshot(c) for c in legacy['snapshots']])
        ldoc = old.to_document()
        self.assertEqual(ldoc['schema'], 'V07-MEASUREMENT-2')
        self.assertEqual(MeasurementSet.from_document(ldoc).fingerprint, old.fingerprint)
        bad = copy.deepcopy(doc)
        bad['snapshots'][1]['stocks']['end_of_day']['revolvers']['revolver']['commitment'] = 99.0
        with self.assertRaises(MeasurementIntegrityError):
            MeasurementSet.from_document(bad)

    def test_legacy_economic_results_unchanged(self):
        o, r = run(self.b, self.dc, 2)
        self.assertEqual((o.fingerprint, r.fingerprint), (self.o2.fingerprint, self.r2.fingerprint))


if __name__ == '__main__':
    unittest.main()


class TestPackageV2Schema(unittest.TestCase):
    """N1: covenant_package_v2 (activation blocks, minimum_liquidity), explicit migration,
    unchanged v1 identities, refusals."""

    @classmethod
    def setUpClass(cls):
        from tests.dated_risk_helpers import shipped_grid
        cls.dc = shipped_contract(shipped_grid())

    def pkg(self, *covs, schema='covenant_package_v2'):
        from credit_engine.covenants.terms import CovenantPackage
        return CovenantPackage(dict(schema=schema, covenants=list(covs)), self.dc)

    def spring(self, **act):
        from tests.covenant_helpers import cov
        a = dict(measure='revolver_utilisation', operator='>', threshold=0.35, revolvers='all')
        a.update(act)
        return cov(activation=a)

    LIQ = dict(include_undrawn='eligible_available', revolvers='all',
               undrawn_permitted_use='unrestricted', effective_limit='commitment')

    def liq(self, **profile):
        from tests.covenant_helpers import cov
        return cov(id='Q1', metric='minimum_liquidity', operator='>=',
                   threshold=dict(schedule=[{'from': '2027-01-01', 'value': 15.0}]),
                   profile=dict(self.LIQ, **profile))

    def refused(self, c, match, schema='covenant_package_v2'):
        from credit_engine.covenants.terms import CovenantPackageRefusal
        with self.assertRaises(CovenantPackageRefusal) as e:
            self.pkg(c, schema=schema)
        self.assertIn(match, str(e.exception))

    def test_v1_fingerprints_unchanged(self):
        """The v1 demo packages must keep the fingerprints printed by the merged CV0-CV4
        code in the committed demonstration output."""
        import re
        from pathlib import Path
        from examples.observational_covenant_demo import package as demo_pkg
        from credit_engine.covenants.terms import CovenantPackage
        from tests.covenant_helpers import structure
        from tests.dated_risk_helpers import batch as mk
        text = Path(__file__).resolve().parent.parent.joinpath(
            'examples', 'observational_covenant_demo_output.txt').read_text()
        fa, fb = re.search(r'package A (\w+), package B (\w+)', text).groups()
        dc = structure(mk(2, anchor_scenario='downside', seed=20261215).grid, 'base')
        self.assertTrue(CovenantPackage(demo_pkg(9.00, 1.50, 18.0), dc).fingerprint.startswith(fa))
        self.assertTrue(CovenantPackage(demo_pkg(7.75, 2.00, 22.0), dc).fingerprint.startswith(fb))

    def test_v2_constructs_and_migration(self):
        from credit_engine.covenants.terms import migrate_package_v1_to_v2
        from tests.covenant_helpers import cov, package
        p = self.pkg(self.spring(), self.liq())
        self.assertEqual(p.schema, 'covenant_package_v2')
        self.assertEqual(p.covenants[0]['activation']['on_deactivation'], 'breach_persists')
        v1 = package(cov())
        m = migrate_package_v1_to_v2(v1)
        self.assertEqual((v1['schema'], m['schema']), ('covenant_package_v1', 'covenant_package_v2'))
        self.assertNotEqual(self.pkg(*m['covenants']).fingerprint,
                            self.pkg(*v1['covenants'], schema='covenant_package_v1').fingerprint)
        from credit_engine.covenants.terms import CovenantPackageRefusal
        with self.assertRaises(CovenantPackageRefusal):
            migrate_package_v1_to_v2(m)

    def test_refusals(self):
        self.refused(self.spring(), 'require covenant_package_v2', schema='covenant_package_v1')
        self.refused(self.liq(), 'require covenant_package_v2', schema='covenant_package_v1')
        self.refused(self.liq(effective_limit={'stated_limit': 30.0}), 'CD25')
        self.refused(self.liq(revolvers=['first_lien_tl']), 'not a revolving facility')
        self.refused(self.liq(revolvers=['nope']), 'not a revolving facility')
        self.refused(self.spring(operator=None), 'must be stated')
        self.refused(self.spring(threshold=1.2), 'fraction')
        self.refused(self.spring(revolvers=[]), 'non-empty')
        self.refused(self.spring(on_deactivation='cure_on_deactivation'), 'same_day_order')
