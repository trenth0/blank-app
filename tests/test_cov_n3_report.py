"""N3 (CV7): verified observations and population reporting - the approved estimands, the
reference cases, engine-level reconciliation and the trust boundary (synthetic data only)."""
import copy
import json
import unittest
from fractions import Fraction

from credit_engine.covenants.observe import CovenantIntegrityError, CovenantRecord
from credit_engine.covenants.report import CovenantReportError, build_content, estimands
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import (VerifiedCovenantObservations,
                                              from_trusted_manifest, observe_verified, reverify)
from tests.covenant_helpers import COVERAGE, cov
from tests.dated_risk_helpers import batch, recovery, shipped_contract

E, N, U, R = 'KNOWN_EVENT', 'KNOWN_NO_EVENT', 'UNKNOWN', 'NOT_AT_RISK'
TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731


def reference(classes, elig):
    """Independent reference calculation (exact fractions)."""
    n = len(classes)
    kp, km, u, nar = (classes.count(x) for x in (E, N, U, R))
    full = (Fraction(kp, n), Fraction(kp + u, n))
    cond = None if kp + km == 0 else Fraction(kp, kp + km)
    if not all(elig):
        ar = 'refused'
    elif n - nar == 0:
        ar = 'not_applicable'
    else:
        ar = (Fraction(kp, n - nar), Fraction(kp + u, n - nar))
    return full, cond, ar


def lohi(block):
    if block['status'] == 'complete':
        v = Fraction(block['point']['numerator'], block['point']['denominator'])
        return (v, v)
    return (Fraction(block['lower']['numerator'], block['lower']['denominator']),
            Fraction(block['upper']['numerator'], block['upper']['denominator']))


class TestEstimands(unittest.TestCase):
    def check(self, classes, elig=None):
        elig = elig or [True] * len(classes)
        got = estimands(classes, elig)
        full, cond, ar = reference(classes, elig)
        self.assertTrue(got['identity_holds'])
        self.assertEqual(lohi(got['full_population']), full)
        if cond is None:
            self.assertEqual(got['conditional_known']['status'], 'undefined')
        else:
            p = got['conditional_known']['point']
            self.assertEqual(Fraction(p['numerator'], p['denominator']), cond)
        if isinstance(ar, str):
            self.assertEqual(got['at_risk']['status'], ar)
        else:
            self.assertEqual(lohi(got['at_risk']), ar)
        return got

    def test_reference_cases(self):
        g = self.check([E, E, N, N])                                     # 1 all known
        self.assertEqual(g['full_population']['status'], 'complete')
        g = self.check([U] * 4)                                          # 2 all unknown
        self.assertEqual(g['full_population']['status'], 'bounded')
        self.check([U, U, R])                                            # 3 zero conditional den.
        g = self.check([R] * 3)                                          # 4 no at-risk paths
        self.assertEqual(g['at_risk']['status'], 'not_applicable')
        self.check([E] * 3 + [N] * 5 + [U] * 2)                          # 5 mixed (G16)
        g = self.check([E, N, U], elig=[True, True, False])              # 6 refused path
        self.assertEqual(g['at_risk']['status'], 'refused')
        g = self.check([E] + [R] * 9)                                    # 12 one event, nine NAR
        self.assertEqual(g['full_population']['point']['value'], 0.1)
        self.assertEqual(g['conditional_known']['point']['value'], 1.0)
        self.assertEqual(g['at_risk']['point']['value'], 1.0)

    def test_g16_and_30_50_20(self):
        g = self.check([E] * 3 + [N] * 5 + [U] * 2)
        self.assertEqual((g['full_population']['lower']['value'],
                          g['full_population']['upper']['value']), (0.3, 0.5))
        self.assertEqual(g['conditional_known']['point']['value'], 0.375)
        eod = self.check([E] + [N] * 6 + [U] * 3)
        self.assertEqual((eod['full_population']['lower']['value'],
                          eod['full_population']['upper']['value']), (0.1, 0.4))
        g = self.check([E] * 30 + [N] * 50 + [U] * 20)
        self.assertEqual(g['full_population']['status'], 'bounded')       # never a 30% point
        self.assertNotIn('point', g['full_population'])
        self.assertEqual((g['full_population']['lower']['value'],
                          g['full_population']['upper']['value']), (0.3, 0.5))

    def test_unknown_class_refused(self):
        with self.assertRaises(CovenantReportError):
            estimands([E, 'COMPLIANT'], [True, True])


class EngineBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(30, horizon='2034-01-01')        # contains a financially refused path
        cls.dc = shipped_contract(cls.b.grid)
        cls.rs = recovery(cls.b)
        cls.pk = CovenantPackage(dict(schema='covenant_package_v2', covenants=[
            cov(threshold=TH(7.0)),
            cov(id='S1', threshold=TH(7.0), activation=dict(
                measure='revolver_utilisation', operator='>', threshold=0.2, revolvers='all')),
            cov(COVERAGE, threshold=TH(1.8)),
            cov(id='Z9', timing=dict(measurement_basis='contract_silent'))]), cls.dc)
        cls.obs = observe_verified(cls.dc, cls.b, cls.rs, cls.pk, None, workers=2)
        cls.rep = build_content(cls.obs)


class TestEngineReport(EngineBase):
    def test_reconciliation_against_independent_recount(self):
        statuses = [o.status for o in self.obs.outcome_set.outcomes]
        self.assertIn('refused', statuses)
        for cid, entry in self.rep['covenants'].items():
            if entry['outputs'] is None:
                continue
            for name, est in entry['outputs'].items():
                classes, elig = [], []
                for r in self.obs.records:
                    c = next(x for x in r.covenants if x['covenant_id'] == cid)
                    o = c['outcomes']['rights'][name[7:]] if name.startswith('rights.') \
                        else c['outcomes'][name]
                    classes.append(o['cls'])
                    elig.append(c['status'] not in ('path_refused', 'refused', 'not_executed'))
                full, cond, ar = reference(classes, elig)
                self.assertEqual(lohi(est['full_population']), full, (cid, name))
                self.assertEqual(est['at_risk']['status'], 'refused')    # refused path present
            for d in entry['per_date']:
                self.assertEqual(sum(d['lifecycle'].values()), d['population'])
                self.assertEqual(d['at_risk'] + d['censored'], d['population'])

    def test_scope_unexecuted_inactive_and_refused(self):
        z = self.rep['covenants']['Z9']
        self.assertEqual((z['scope']['label'], z['outputs']), ('not_executed', None))
        s = self.rep['covenants']['S1']
        self.assertIn('activation', s['outputs'])
        inactive = sum(d['lifecycle'].get('INACTIVE', 0) for d in s['per_date'])
        self.assertGreater(inactive, 0)
        self.assertEqual(s['scope']['label'], 'executed (financially refused paths unknown)')
        self.assertGreater(s['outputs']['test_failure']['unknown'], 0)   # refused path unknown
        json.dumps(self.rep, allow_nan=False)


class TestTrustBoundary(EngineBase):
    def docs(self):
        return [r.to_document() for r in self.obs.records]

    def test_direct_construction_refused(self):
        with self.assertRaises(CovenantIntegrityError):
            VerifiedCovenantObservations(object(), self.obs.outcome_set, self.pk, None,
                                         self.obs.records, None, 'derived')
        with self.assertRaises(CovenantReportError):
            build_content(dict(records=self.obs.records))

    def test_trusted_manifest_route(self):
        man = self.obs.manifest()
        ok = from_trusted_manifest(self.docs(), self.obs.outcome_set, self.pk, None, man)
        self.assertEqual(build_content(ok)['covenants'], self.rep['covenants'])
        forged = self.docs()
        forged[3]['covenants'][0]['tests'][0]['lifecycle'] = 'PASS'
        rec = CovenantRecord(forged[3]['binding'], forged[3]['covenants'])   # rehashed
        forged[3] = rec.to_document()
        with self.assertRaises(CovenantIntegrityError):
            from_trusted_manifest(forged, self.obs.outcome_set, self.pk, None, man)
        docs = self.docs()
        for mutate in (lambda d: d.pop(5), lambda d: d.insert(2, copy.deepcopy(d[2])),
                       lambda d: d.__setitem__(slice(0, 2), [d[1], d[0]])):
            bad = copy.deepcopy(docs)
            mutate(bad)
            with self.assertRaises(CovenantIntegrityError):
                from_trusted_manifest(bad, self.obs.outcome_set, self.pk, None, man)
        other = CovenantPackage(dict(schema='covenant_package_v2', covenants=[
            cov(threshold=TH(7.5))]), self.dc)
        with self.assertRaises(CovenantIntegrityError):
            from_trusted_manifest(self.docs(), self.obs.outcome_set, other, None, man)

    def test_self_rehashed_forgery_with_its_own_manifest_still_unbound(self):
        """Even if an attacker supplies a manifest computed from forged documents, a record
        re-bound to another path or package fails the population reconciliation."""
        docs = self.docs()
        swapped = copy.deepcopy(docs)
        swapped[0], swapped[1] = docs[1], docs[0]
        man = dict(self.obs.manifest(),
                   records=[CovenantRecord.from_document(d).fingerprint for d in swapped])
        with self.assertRaises(CovenantIntegrityError):
            from_trusted_manifest(swapped, self.obs.outcome_set, self.pk, None, man)

    def test_reverify_route(self):
        b = batch(4, anchor_scenario='downside')
        dc = shipped_contract(b.grid)
        pk = CovenantPackage(dict(schema='covenant_package_v2', covenants=[cov(threshold=TH(8.0))]),
                             dc)
        obs = observe_verified(dc, b, recovery(b), pk, None)
        docs = [r.to_document() for r in obs.records]
        again = reverify(docs, obs.outcome_set, dc, b, recovery(b), pk)
        self.assertEqual(again.trust, 'reverified')
        self.assertEqual(build_content(again)['covenants'], build_content(obs)['covenants'])
        forged = copy.deepcopy(docs)
        forged[1]['covenants'][0]['status'] = 'refused'
        forged[1] = CovenantRecord(forged[1]['binding'], forged[1]['covenants']).to_document()
        with self.assertRaises(CovenantIntegrityError):
            reverify(forged, obs.outcome_set, dc, b, recovery(b), pk)


if __name__ == '__main__':
    unittest.main()
