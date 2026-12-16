"""RISK-R01: the verified-observation trust boundary - forged but internally rehashed covenant
records, public derived-observation trust escalation, post-verification mutation of inputs and
bindings, missing or extra measurements, legacy-schema relabelling, and genuine manifest
restoration and coalition derivation (synthetic data only). No claim is made against arbitrary
Python runtime code execution."""
import copy
import unittest

from credit_engine.covenants.measurement import MeasurementIntegrityError, MeasurementSet
from credit_engine.covenants.observe import CovenantIntegrityError, CovenantRecord
from credit_engine.covenants.report_export import build_report
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import (_TOKEN, VerifiedCovenantObservations,
                                              derived_observations, from_trusted_manifest,
                                              observe_verified)
from tests.covenant_helpers import cov, with_refused
from tests.dated_risk_helpers import batch, recovery, shipped_contract

TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
ACT = dict(measure='revolver_utilisation', operator='>', threshold=0.3, revolvers='all')


def forge(doc):
    """A record with altered outcomes whose fingerprint is recomputed consistently."""
    bad = copy.deepcopy(doc)
    for c in bad['covenants']:
        c['outcomes']['test_failure'] = dict(cls='KNOWN_NO_EVENT', censored=None, reason=None)
    return CovenantRecord(bad['binding'], bad['covenants'])


class TestTrustBoundary(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(16, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.rs = recovery(cls.b)
        doc = dict(schema='covenant_package_v2', covenants=[
            cov(id='L1', threshold=TH(8.0), breach=NO_CLOCKS),
            cov(id='S1', threshold=TH(8.0), breach=NO_CLOCKS, activation=ACT)])
        cls.pkg = CovenantPackage(doc, cls.dc)
        cls.inputs = {'L1': dict(rule='assumed', days=2, accepted=True)}
        cls.obs = observe_verified(cls.dc, cls.b, cls.rs, cls.pkg, cls.inputs)
        cls.alt = CovenantPackage(dict(schema='covenant_package_v2', covenants=[
            cov(id='L1', threshold=TH(7.0), breach=NO_CLOCKS),
            cov(id='S1', threshold=TH(7.0), breach=NO_CLOCKS, activation=ACT)]), cls.dc)

    def test_forged_rehashed_record_is_refused_everywhere(self):
        o = self.obs
        forged = forge(o.records[0].to_document())
        self.assertNotEqual(forged.fingerprint, o.records[0].fingerprint)
        self.assertEqual(forged.verify().fingerprint, forged.fingerprint)    # self-consistent
        recs = (forged,) + o.records[1:]
        with self.assertRaises(CovenantIntegrityError):                       # direct build
            VerifiedCovenantObservations(_TOKEN, o.outcome_set, self.pkg, self.inputs, recs,
                                         o.measurements, 'trusted_manifest')
        man = o.manifest()
        docs = [r.to_document() for r in o.records]
        docs[0] = forged.to_document()
        with self.assertRaises(CovenantIntegrityError):                       # trusted manifest
            from_trusted_manifest(docs, o.outcome_set, self.pkg, self.inputs, man,
                                  [None if m is None else m.to_document()
                                   for m in o.measurements])
        # a manifest computed from the forged documents themselves is not independent, but even
        # then the record is re-derived from the measurement sets and refused
        man2 = dict(man, records=[CovenantRecord.from_document(d).fingerprint for d in docs])
        with self.assertRaises(CovenantIntegrityError):
            from_trusted_manifest(docs, o.outcome_set, self.pkg, self.inputs, man2,
                                  [None if m is None else m.to_document()
                                   for m in o.measurements])

    def test_derived_observations_cannot_escalate_arbitrary_records(self):
        with self.assertRaises(TypeError):                # the record parameter no longer exists
            derived_observations(self.obs, self.alt, list(self.obs.records), {})
        with self.assertRaises(TypeError):
            derived_observations(self.obs, self.alt, records=list(self.obs.records))
        d = derived_observations(self.obs, self.alt)
        self.assertEqual(d.trust, 'derived_from_verified_measurements')
        self.assertEqual(d.binding['inputs'], self.obs.binding['inputs'])
        # the records are those a fresh, independent observation of the alternative produces
        fresh = observe_verified(self.dc, self.b, self.rs, self.alt, self.inputs)
        self.assertEqual([r.fingerprint for r in d.records], [r.fingerprint for r in fresh.records])
        self.assertEqual(build_report(d).content['covenants'],
                         build_report(fresh).content['covenants'])
        # not derivable without measurement sets or from unverified objects
        with self.assertRaises(CovenantIntegrityError):
            derived_observations(object(), self.alt)
        bare = from_trusted_manifest([r.to_document() for r in self.obs.records],
                                     self.obs.outcome_set, self.pkg, self.inputs,
                                     self.obs.manifest())
        with self.assertRaises(CovenantIntegrityError):
            derived_observations(bare, self.alt)

    def test_direct_construction_needs_the_internal_token(self):
        o = self.obs
        with self.assertRaises(CovenantIntegrityError):
            VerifiedCovenantObservations(object(), o.outcome_set, self.pkg, self.inputs,
                                         o.records, o.measurements, 'derived')

    def test_refused_path_records_are_independently_reconstructed(self):
        o = with_refused(self.obs, [2, 5], self.b, self.dc)
        self.assertEqual([x.status for x in o.outcome_set.outcomes].count('refused'), 2)
        d = derived_observations(o, self.alt)                    # refused paths included
        self.assertEqual([c['status'] for c in d.records[2].covenants], ['path_refused'] * 2)
        doc = o.records[2].to_document()
        for c in doc['covenants']:
            c['outcomes']['test_failure'] = dict(cls='KNOWN_NO_EVENT', censored=None, reason=None)
        bad = CovenantRecord(doc['binding'], doc['covenants'])    # forged, rehashed
        recs = list(o.records)
        recs[2] = bad
        with self.assertRaises(CovenantIntegrityError):
            VerifiedCovenantObservations(_TOKEN, o.outcome_set, self.pkg, self.inputs, recs,
                                         o.measurements, 'derived')
        # a measurement set smuggled in for a refused path is refused
        ms = list(self.obs.measurements)
        with self.assertRaises(CovenantIntegrityError):
            VerifiedCovenantObservations(_TOKEN, o.outcome_set, self.pkg, self.inputs,
                                         o.records, ms, 'derived')

    def test_inputs_and_binding_are_private_copies(self):
        inputs = {'L1': dict(rule='assumed', days=2, accepted=True)}
        o = observe_verified(self.dc, self.b, self.rs, self.pkg, inputs)
        manifest, binding_fp = o.manifest(), o.binding['inputs']
        inputs['L1']['days'] = 30                    # caller keeps and mutates its own dict
        inputs['L2'] = dict(rule='assumed', days=9, accepted=True)
        self.assertEqual(o.inputs, {'L1': dict(rule='assumed', days=2, accepted=True)})
        self.assertEqual(o.manifest(), manifest)
        self.assertEqual(o.binding['inputs'], binding_fp)
        o.inputs['L1']['days'] = 99                  # mutating a read copy changes nothing
        o.binding['inputs'] = 'x'
        o.binding['package'] = 'y'
        self.assertEqual(o.inputs['L1']['days'], 2)
        self.assertEqual(o.binding['package'], self.pkg.fingerprint)
        d = derived_observations(o, self.alt)        # still derives under the original inputs
        self.assertEqual(d.binding['inputs'], binding_fp)
        with self.assertRaises(AttributeError):
            o.inputs = {}
        with self.assertRaises(AttributeError):
            o.binding = {}

    def test_missing_or_extra_measurements_refused(self):
        o = self.obs
        ms = list(o.measurements)
        with self.assertRaises(CovenantIntegrityError):                  # missing
            VerifiedCovenantObservations(_TOKEN, o.outcome_set, self.pkg, self.inputs, o.records,
                                         ms[:-1], 'derived')
        with self.assertRaises(CovenantIntegrityError):                  # extra
            VerifiedCovenantObservations(_TOKEN, o.outcome_set, self.pkg, self.inputs, o.records,
                                         ms + [ms[0]], 'derived')
        with self.assertRaises(CovenantIntegrityError):                  # substituted order
            VerifiedCovenantObservations(_TOKEN, o.outcome_set, self.pkg, self.inputs, o.records,
                                         [ms[1], ms[0]] + ms[2:], 'derived')
        with self.assertRaises(CovenantIntegrityError):                  # not a measurement set
            VerifiedCovenantObservations(_TOKEN, o.outcome_set, self.pkg, self.inputs, o.records,
                                         [dict(binding={})] + ms[1:], 'derived')
        with self.assertRaises(CovenantIntegrityError):                  # a hole for a live path
            VerifiedCovenantObservations(_TOKEN, o.outcome_set, self.pkg, self.inputs, o.records,
                                         [None] + ms[1:], 'derived')

    def test_measurement_content_and_schema_identities(self):
        o = self.obs
        doc = o.measurements[0].to_document()
        doc['snapshots'][0]['stocks'] = {}                                # altered content
        with self.assertRaises(MeasurementIntegrityError):
            MeasurementSet.from_document(doc)
        doc = o.measurements[0].to_document()
        doc['schema'] = 'V07-MEASUREMENT-2'                               # relabelled schema
        with self.assertRaises(MeasurementIntegrityError):
            MeasurementSet.from_document(doc)
        doc = o.measurements[0].to_document()
        doc['schema'] = 'V07-MEASUREMENT-9'
        with self.assertRaises(MeasurementIntegrityError):
            MeasurementSet.from_document(doc)
        self.assertEqual(o.binding['measurement_schema'], 'V07-MEASUREMENT-3')
        bare = from_trusted_manifest([r.to_document() for r in o.records], o.outcome_set,
                                     self.pkg, self.inputs, o.manifest())
        self.assertEqual(bare.binding['measurement_schema'], 'not_loaded')    # never claimed

    def test_genuine_manifest_restoration_and_coalition_derivation(self):
        o = self.obs
        mdocs = [None if m is None else m.to_document() for m in o.measurements]
        back = from_trusted_manifest([r.to_document() for r in o.records], o.outcome_set,
                                     self.pkg, dict(self.inputs), o.manifest(), mdocs)
        self.assertEqual(back.trust, 'trusted_manifest')
        self.assertEqual(back.binding['records'], o.binding['records'])
        self.assertEqual(back.binding['measurement_set'], o.binding['measurement_set'])
        self.assertEqual(build_report(back).content['covenants'],
                         build_report(o).content['covenants'])
        self.assertEqual(build_report(back).content['binding']['trust'], 'trusted_manifest')
        d_back = derived_observations(back, self.alt)
        d_fresh = derived_observations(o, self.alt)
        self.assertEqual(d_back.binding['records'], d_fresh.binding['records'])
        with self.assertRaises(CovenantIntegrityError):                   # other inputs
            from_trusted_manifest([r.to_document() for r in o.records], o.outcome_set, self.pkg,
                                  {}, o.manifest(), mdocs)


if __name__ == '__main__':
    unittest.main()
