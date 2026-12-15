"""N5: immutable covenant risk reports, exports and verification by re-derivation -
round trip, tamper, missing/duplicate records, cross-package substitution, export
reconciliation and completeness labels (synthetic data only)."""
import copy
import csv
import io
import json
import unittest

from credit_engine.covenants.observe import CovenantIntegrityError
from credit_engine.covenants.report import NOTE, CovenantReportError
from credit_engine.covenants.report_export import (CovenantRiskReport, build_report, path_csv,
                                                   summary_csv, verify_path_csv,
                                                   verify_report_document)
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import from_trusted_manifest, observe_verified
from credit_engine.timing.identity import canonical, fingerprint, load
from tests.covenant_helpers import COVERAGE, cov
from tests.dated_risk_helpers import batch, recovery, shipped_contract

TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)


class TestReports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(20, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.rs = recovery(cls.b)
        mk = lambda t: CovenantPackage(dict(schema='covenant_package_v2', covenants=[  # noqa
            cov(threshold=TH(t), breach=NO_CLOCKS), cov(COVERAGE, threshold=TH(1.8))]), cls.dc)
        cls.pa, cls.pb = mk(8.0), mk(7.5)
        cls.oa = observe_verified(cls.dc, cls.b, cls.rs, cls.pa)
        cls.ob = observe_verified(cls.dc, cls.b, cls.rs, cls.pb)
        cls.rep = build_report(cls.oa)

    def test_round_trip_and_immutability(self):
        doc = json.loads(json.dumps(self.rep.to_document()))
        self.assertEqual(verify_report_document(doc, self.oa).fingerprint, self.rep.fingerprint)
        with self.assertRaises(AttributeError):
            self.rep.fingerprint = 'x'
        c = self.rep.content
        c['note'] = 'changed'
        self.assertEqual(self.rep.content['note'], NOTE)
        self.assertEqual(build_report(self.oa).fingerprint, self.rep.fingerprint)   # determinism

    def test_self_rehashed_altered_report_fails(self):
        doc = self.rep.to_document()
        bad = copy.deepcopy(doc)
        out = bad['content']['covenants']['L1']['outputs']['test_failure']
        out['known_event'] -= 1
        out['known_no_event'] += 1
        bad['fingerprint'] = fingerprint(load(canonical(bad['content'])))   # rehashed forgery
        CovenantRiskReport(bad['content'])                                   # well-formed
        with self.assertRaises(CovenantReportError):
            verify_report_document(bad, self.oa)

    def test_cross_package_substitution_fails(self):
        with self.assertRaises(CovenantReportError):
            verify_report_document(self.rep.to_document(), self.ob)

    def test_missing_and_duplicate_records_refused(self):
        docs = [r.to_document() for r in self.oa.records]
        man = self.oa.manifest()
        for bad in (docs[:-1], docs[:5] + [docs[5]] + docs[5:-1]):
            with self.assertRaises(CovenantIntegrityError):
                from_trusted_manifest(bad, self.oa.outcome_set, self.pa, None, man)

    def test_exports_reconcile_and_carry_labels(self):
        text = path_csv(self.oa)
        verify_path_csv(text, self.oa)
        rows = list(csv.DictReader(io.StringIO(text)))
        self.assertEqual(len(rows), 20 * 2)
        rep = self.rep.content
        for cid in ('L1', 'C1'):
            est = rep['covenants'][cid]['outputs']['test_failure']
            got = sum(1 for r in rows if r['covenant_id'] == cid and r['test_failure'] == 'KNOWN_EVENT')
            self.assertEqual(got, est['known_event'])
        with self.assertRaises(CovenantReportError):
            verify_path_csv(text.replace('KNOWN_EVENT', 'KNOWN_NO_EVENT', 1), self.oa)
        s = summary_csv(self.rep)
        self.assertTrue(s.startswith('# ' + NOTE))
        srows = list(csv.DictReader(io.StringIO(s.split('\n', 1)[1])))
        st = {r['full_population_status'] for r in srows}
        self.assertTrue(st <= {'complete', 'bounded'})
        l1 = next(r for r in srows if r['covenant_id'] == 'L1' and r['output'] == 'test_failure')
        self.assertEqual(int(l1['known_event']), rep['covenants']['L1']['outputs']['test_failure']['known_event'])
        self.assertEqual(rep['note'], NOTE)
        self.assertIn('scope', rep['covenants']['L1'])

    def test_unverified_inputs_refused(self):
        with self.assertRaises(CovenantReportError):
            path_csv(dict(records=self.oa.records))
        with self.assertRaises(CovenantReportError):
            verify_report_document(self.rep.to_document(), dict(records=self.oa.records))
        with self.assertRaises(CovenantReportError):
            CovenantRiskReport(dict(schema='other'))


if __name__ == '__main__':
    unittest.main()
