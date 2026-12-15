"""CV4: observational integration on actual dated-engine paths - identity of every financial
output, 1/2/4-worker determinism, replay equivalence, tamper and substitution protection,
scope disclosures (synthetic data only)."""
import copy
import json
import unittest

from credit_engine.covenants.measurement import derive_measurements
from credit_engine.covenants.observe import (SCOPE_LABEL, CovenantIntegrityError, CovenantRecord,
                                             observe_contract, observe_path, observe_result,
                                             replay)
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.timing.batch import evaluate_contract
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.ledger import run_dated
from tests.covenant_helpers import COVERAGE, cov, package
from tests.dated_risk_helpers import batch, recovery, shipped_contract

ZERO = dict(revenue=0.0, ebitda_margin=0.0, reference_rate=0.0)
TIGHT = dict(schedule=[{'from': '2027-01-01', 'value': 8.0}])


def pkg(dc, inputs_rule=True):
    lev = cov(threshold=TIGHT)
    lev2 = cov(id='L2', threshold=dict(schedule=[{'from': '2027-01-01', 'value': 9.0}]),
               breach=dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None))
    cvg = cov(COVERAGE, threshold=dict(schedule=[{'from': '2027-01-01', 'value': 1.6}]),
              timing=dict(first_measurement_date='2027-03-31'))
    return CovenantPackage(package(lev, lev2, cvg), dc)


INPUTS = {'L1': dict(rule='assumed', days=2, accepted=True)}


class TestObservationalIdentity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(16, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.pk = pkg(cls.dc)
        cls.rs = recovery(cls.b)
        cls.plain = evaluate_contract(cls.dc, cls.b, cls.rs)
        cls.os, cls.recs = observe_contract(cls.dc, cls.b, cls.rs, cls.pk, INPUTS)

    def test_outcome_set_identical_to_plain_engine(self):
        self.assertEqual(self.os.fingerprint, self.plain.fingerprint)
        for a, b in zip(self.os.outcomes, self.plain.outcomes):
            self.assertEqual(a.fingerprint, b.fingerprint)
            self.assertEqual((a.status, dict(a.binding)['evaluation_scope']),
                             (b.status, dict(b.binding)['evaluation_scope']))

    def test_records_are_material_and_separate_from_defaults(self):
        eods = [c for r in self.recs for c in r.covenants
                if c['outcomes']['contractual_eod']['cls'] == 'KNOWN_EVENT']
        self.assertTrue(eods, 'the fixture must contain covenant events of default')
        statuses = {o.status for o in self.os.outcomes}
        self.assertIn('defaulted', statuses)
        for r, o in zip(self.recs, self.os.outcomes):
            self.assertEqual(r.binding['outcome'], o.fingerprint)
            self.assertEqual(r.binding['scope_label'], SCOPE_LABEL)
            for c in r.covenants:
                for ep in c['episodes']:
                    self.assertTrue(all(not x['exercised'] for x in ep['rights']))
                    if ep['cure_right']:
                        self.assertFalse(ep['cure_right']['exercised'])

    def test_result_ledger_and_fingerprint_identical_per_path(self):
        for i in (0, 5, 11):
            f = self.b.feed(i)
            plain = run_dated(self.dc, f, self.b.grid, self.b.tax_settings(), self.b.market())
            obs = observe_path(self.dc, f, self.b.grid, self.b.tax_settings(), self.b.market(),
                               self.rs, self.pk, self.b.path_ids[i], INPUTS)
            self.assertEqual(obs['result'].fingerprint, plain.fingerprint)
            self.assertEqual(obs['result'].events, plain.events)
            self.assertEqual(obs['result'].ledger, plain.ledger)
            self.assertEqual(obs['covenants'].fingerprint, self.recs[i].fingerprint)

    def test_worker_determinism(self):
        for w in (2, 4):
            os_w, recs_w = observe_contract(self.dc, self.b, self.rs, self.pk, INPUTS, workers=w)
            self.assertEqual(os_w.fingerprint, self.plain.fingerprint)
            self.assertEqual([r.fingerprint for r in recs_w], [r.fingerprint for r in self.recs])

    def test_replay_equivalence(self):
        for i in (0, 3, 9, 15):
            obs = observe_path(self.dc, self.b.feed(i), self.b.grid, self.b.tax_settings(),
                               self.b.market(), self.rs, self.pk, self.b.path_ids[i], INPUTS)
            doc = json.loads(json.dumps(obs['measurements'].to_document()))
            rec = replay(doc, self.pk, obs['outcome'], INPUTS,
                         trusted_measurements=obs['measurements'].fingerprint)
            self.assertEqual(rec.fingerprint, self.recs[i].fingerprint)

    def test_contract_scope_and_disclosures_unchanged(self):
        self.assertEqual(self.dc.evaluation_scope, shipped_contract(self.b.grid).evaluation_scope)
        self.assertEqual(dict(self.os.outcomes[0].binding)['evaluation_scope'],
                         dict(self.plain.outcomes[0].binding)['evaluation_scope'])


class TestDeterministicPaths(unittest.TestCase):
    def test_identity_on_deterministic_sample(self):
        b = batch(3, vol=dict(schema_version='V065-PATHS-1', volatility=ZERO), volatility=ZERO)
        self.assertTrue(b.deterministic_sample)
        dc = shipped_contract(b.grid)
        pk = pkg(dc)
        plain = evaluate_contract(dc, b, recovery(b))
        os_, recs = observe_contract(dc, b, recovery(b), pk, INPUTS)
        self.assertEqual(os_.fingerprint, plain.fingerprint)
        self.assertEqual(len({r.covenants[0]['outcomes']['test_failure']['cls'] for r in recs}), 1)


class TestIntegrity(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(16, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.pk = pkg(cls.dc)
        cls.rs = recovery(cls.b)
        cls.p = [observe_path(cls.dc, cls.b.feed(i), cls.b.grid, cls.b.tax_settings(),
                              cls.b.market(), cls.rs, cls.pk, cls.b.path_ids[i], INPUTS)
                 for i in (0, 1)]

    def expected(self, k):
        return dict(path_id=self.b.path_ids[k], outcome=self.p[k]['outcome'].fingerprint,
                    result=self.p[k]['result'].fingerprint, contract=self.dc.fingerprint,
                    package=self.pk.fingerprint)

    def test_round_trip_and_verification(self):
        rec = self.p[0]['covenants']
        doc = json.loads(json.dumps(rec.to_document()))
        again = CovenantRecord.from_document(doc, self.expected(0), self.p[0]['measurements'])
        self.assertEqual(again.fingerprint, rec.fingerprint)
        with self.assertRaises(AttributeError):
            rec.fingerprint = 'x'
        c = rec.covenants
        c[0]['status'] = 'tampered'                        # reads are fresh copies
        self.assertNotEqual(rec.covenants[0]['status'], 'tampered')

    def test_tampered_record_detected(self):
        doc = self.p[0]['covenants'].to_document()
        for mutate in (lambda d: d['covenants'][0]['tests'][1].update(lifecycle='PASS'),
                       lambda d: d['covenants'].reverse(),
                       lambda d: d['binding'].update(inputs='x')):
            bad = copy.deepcopy(doc)
            mutate(bad)
            with self.assertRaises(CovenantIntegrityError):
                CovenantRecord.from_document(bad)

    def test_whole_record_substitution_detected(self):
        other = self.p[1]['covenants']                     # self-consistent record of path 1
        other.verify()
        with self.assertRaises(CovenantIntegrityError):
            other.verify(self.expected(0))
        with self.assertRaises(CovenantIntegrityError):
            self.p[0]['covenants'].verify(measurements=self.p[1]['measurements'])

    def test_substituted_or_altered_measurements_rejected_on_replay(self):
        doc = self.p[0]['measurements'].to_document()
        bad = copy.deepcopy(doc)
        bad['snapshots'][2]['ebitda_ttm']['value'] = 1.0
        trusted = self.p[0]['measurements'].fingerprint
        with self.assertRaises(CovenantIntegrityError):
            replay(bad, self.pk, self.p[0]['outcome'], INPUTS, trusted_measurements=trusted)
        other = self.p[1]['measurements'].to_document()
        with self.assertRaises(CovenantIntegrityError):
            replay(other, self.pk, self.p[0]['outcome'], INPUTS, trusted_measurements=trusted)
        with self.assertRaises(CovenantIntegrityError):     # a trusted digest is mandatory
            replay(doc, self.pk, self.p[0]['outcome'], INPUTS, trusted_measurements=None)

    def test_inputs_and_package_bound(self):
        a = self.p[0]['covenants'].fingerprint
        ms = self.p[0]['measurements']
        o = self.p[0]['outcome']
        r = self.p[0]['result']
        _, rec = observe_result(r, o, self.dc, self.b.grid, self.pk, self.b.path_ids[0], None)
        self.assertNotEqual(rec.fingerprint, a)
        self.assertEqual(derive_measurements(r, self.dc, self.b.grid,
                                             self.b.path_ids[0]).fingerprint, ms.fingerprint)
        other = shipped_contract(self.b.grid, lag_days=1)
        with self.assertRaises(IdentityMismatchError):
            observe_result(r, o, other, self.b.grid, self.pk, 'p', INPUTS)

    def test_refused_path_records_unknown(self):
        from credit_engine.timing.outcomes import _refused
        ref = _refused(self.p[0]['outcome'].binding, 'synthetic refusal for the test')
        _, rec = observe_result(None, ref, self.dc, self.b.grid, self.pk,
                                self.b.path_ids[0], INPUTS)
        self.assertTrue(all(c['outcomes']['contractual_eod']['cls'] == 'UNKNOWN'
                            for c in rec.covenants))


if __name__ == '__main__':
    unittest.main()
