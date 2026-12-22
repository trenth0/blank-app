"""AASC Tranche IV: same-path term-sheet comparison (paired identity, hand-computed deltas,
pairing refusals), financing-structure Shapley attribution (hand two-factor Shapley,
efficiency, limits) and immutable evaluation records (reproducibility, export / restore as
historical, tamper detection, current versus historical status, trace)."""
import json
import math
import pickle
import unittest
from unittest import mock

from credit_engine.aasc.contractual import (AascCreditError, attribute_structures,
                                       compare_structures, evaluate, npv, restore_record)
from credit_engine.aasc.contractual.compare import compare_records
from credit_engine.aasc.contractual.record import reproduce
from credit_engine.comparison.attribution import ChangeGroup
from credit_engine.contracts.changes import ChangeRequest
from tests.test_aasc_t4_credit import (SETTINGS, Fixture, baseline, contract, make,
                                       shipped_contract, tl)


def ch(fid, field, v):
    return ChangeRequest(operation='set_facility_term', facility_id=fid, field=field, value=v,
                         reason='synthetic', requested_by='Ana')


class TestPairedComparison(Fixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.A = evaluate(cls.jr, cls.dl, cls.b, contract(tl(P=180.0, spread=0.04)), SETTINGS)
        cls.B = evaluate(cls.jr, cls.dl, cls.b, contract(tl(P=180.0, spread=0.07)), SETTINGS)

    def test_identical_configuration_is_zero(self):
        c = compare_records(self.A, self.A)
        self.assertEqual(c['kind'], 'identical_terms')
        self.assertEqual(c['credit']['lender']['expected_loss']['delta'], 0.0)
        self.assertEqual(c['returns']['delta_npv']['estimate'], 0.0)

    def test_deltas_equal_hand_path_averages(self):
        c = compare_records(self.A, self.B)
        self.assertEqual(c['kind'], 'financing_terms_differ')
        self.assertEqual(c['contract_relation'], 'same_contract')
        n = self.jr.n
        hand_el = sum(pb['outcome']['lender_claim_loss'] - pa['outcome']['lender_claim_loss']
                      for pa, pb in zip(self.A.paths, self.B.paths)) / n
        self.assertAlmostEqual(c['credit']['lender']['expected_loss']['delta'], hand_el, places=10)
        d = [npv(pb['lender']['flows'], 0.08) - npv(pa['lender']['flows'], 0.08)
             for pa, pb in zip(self.A.paths, self.B.paths)]
        self.assertAlmostEqual(c['returns']['delta_npv']['estimate'], sum(d) / n, places=10)
        mu = sum(d) / n
        se = math.sqrt(sum((x - mu) ** 2 for x in d) / (n - 1) / n)
        self.assertAlmostEqual(c['returns']['delta_npv']['standard_error']['value'], se, places=10)
        da = [pa['outcome']['default_year'] is not None for pa in self.A.paths]
        db = [pb['outcome']['default_year'] is not None for pb in self.B.paths]
        self.assertAlmostEqual(c['credit_uncertainty']['borrower_default']['estimate'],
                               (sum(db) - sum(da)) / n, places=12)
        self.assertEqual(c['basis']['mapped_path_set_fingerprint'],
                         self.A.validation['mapped_path_set_fingerprint'])

    def test_pairing_refusals(self):
        _, a2, dl2, run2 = make(n=self.jr.n, seed=99)
        other = evaluate(run2, dl2, baseline(a2), contract(tl(P=180.0, spread=0.07)), SETTINGS)
        with self.assertRaises(AascCreditError) as cm:
            compare_records(self.A, other)
        self.assertIn('source_run differs', str(cm.exception))
        other = evaluate(self.jr, self.dl, self.b, contract(tl(P=180.0, spread=0.07)),
                         dict(SETTINGS, discount_rate=0.05))
        with self.assertRaises(AascCreditError) as cm:
            compare_records(self.A, other)
        self.assertIn('settings differs', str(cm.exception))

    def test_different_contract_ids_and_compare_structures(self):
        a, b, c = compare_structures(self.jr, self.dl, self.b, shipped_contract('X1'),
                                     contract(tl(P=250.0, spread=0.05), cid='UNI'), SETTINGS,
                                     labels=('shipped', 'unitranche'))
        self.assertEqual(c['contract_relation'], 'different_contracts')
        self.assertEqual([x['label'] for x in c['contracts']], ['shipped', 'unitranche'])
        self.assertEqual(c['basis']['paths'], self.jr.n)


class TestAttribution(Fixture, unittest.TestCase):
    def test_two_group_shapley_by_hand_and_efficiency(self):
        base = contract(tl(P=180.0, spread=0.04))
        groups = [ChangeGroup('spread', (ch('tl', 'interest/cash_spread', 0.07),)),
                  ChangeGroup('amort', (ch('tl', 'amortization/pct_of_original_per_year', 0.05),))]
        att = attribute_structures(self.jr, self.dl, self.b, base, groups, SETTINGS)
        self.assertEqual(att['status'], 'complete')
        v = {}
        for key, c in (((), base), (('s',), contract(tl(P=180.0, spread=0.07))),
                       (('a',), contract(tl(P=180.0, spread=0.04, amort=0.05))),
                       (('s', 'a'), contract(tl(P=180.0, spread=0.07, amort=0.05)))):
            r = evaluate(self.jr, self.dl, self.b, c, SETTINGS)
            v[key] = sum(p['outcome']['lender_claim_loss'] for p in r.paths) / self.jr.n
        phi_s = 0.5 * ((v[('s',)] - v[()]) + (v[('s', 'a')] - v[('a',)]))
        phi_a = 0.5 * ((v[('a',)] - v[()]) + (v[('s', 'a')] - v[('s',)]))
        res = att['shapley']['lender_expected_loss']
        self.assertAlmostEqual(res['contributions']['spread'], phi_s, places=10)
        self.assertAlmostEqual(res['contributions']['amort'], phi_a, places=10)
        self.assertAlmostEqual(res['total_change'], v[('s', 'a')] - v[()], places=10)
        self.assertLess(res['efficiency_max_relative_error'], 1e-9)
        self.assertIn('Tranche V', att['scope'])

    def test_infeasible_coalition_gives_no_decomposition(self):
        base = contract(tl(P=180.0, spread=0.04))
        groups = [ChangeGroup('spread', (ch('tl', 'interest/cash_spread', 0.07),)),
                  ChangeGroup('amort', (ch('tl', 'amortization/pct_of_original_per_year', 0.05),))]
        import sys
        E = sys.modules['credit_engine.aasc.contractual.evaluate']
        real = E.evaluate
        calls = []

        def flaky(run, ledger, b, version, settings, ack=False):
            calls.append(1)
            if len(calls) == 4:
                raise AascCreditError('synthetic refusal of one coalition')
            return real(run, ledger, b, version, settings, ack)
        with mock.patch.object(E, 'evaluate', flaky):
            att = attribute_structures(self.jr, self.dl, self.b, base, groups, SETTINGS)
        self.assertEqual(att['status'], 'partial (no complete decomposition)')
        self.assertIsNone(att['shapley'])
        self.assertEqual(len(att['infeasible']), 1)

    def test_too_many_groups_refused(self):
        groups = [ChangeGroup(f'g{i}', (ch('tl', 'interest/cash_spread', 0.05 + i / 1000),))
                  for i in range(7)]
        with self.assertRaises(AascCreditError):
            attribute_structures(self.jr, self.dl, self.b, contract(tl()), groups, SETTINGS)


class TestRecords(Fixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cv = shipped_contract()
        cls.rec = evaluate(cls.jr, cls.dl, cls.b, cls.cv, SETTINGS)

    def test_reproducible_identity(self):
        again = evaluate(self.jr, self.dl, self.b, self.cv, SETTINGS)
        self.assertEqual(again.evaluation_id, self.rec.evaluation_id)

    def test_export_restore_is_historical_and_reproducible(self):
        r = restore_record(self.rec.to_json())
        self.assertEqual(r.evaluation_id, self.rec.evaluation_id)
        self.assertEqual(self.rec.status(self.jr, self.dl, self.b, self.cv)['status'], 'current')
        st = r.status(self.jr, self.dl, self.b, self.cv)
        self.assertEqual(st['status'], 'historical')
        self.assertIn('restored record', st['reasons'][0])
        new, same = reproduce(r, self.jr, self.dl, self.b, self.cv)
        self.assertTrue(same)
        self.assertEqual(new.status(self.jr, self.dl, self.b, self.cv)['status'], 'current')

    def test_tampering_refused(self):
        doc = json.loads(self.rec.to_json())
        doc['results']['credit']['unconditional']['lender_expected_loss'] += 1.0
        with self.assertRaises(AascCreditError) as cm:
            restore_record(json.dumps(doc))
        self.assertIn('evaluation id does not match', str(cm.exception))
        from credit_engine.aasc.contractual.record import EvaluationRecord
        doc = json.loads(self.rec.to_json())
        doc['paths'][0]['outcome']['claim_loss'] += 5.0           # rewritten, id recomputed
        body = {k: v for k, v in doc.items() if k != 'evaluation_id'}
        doc['evaluation_id'] = EvaluationRecord(body, 'restored').evaluation_id
        with self.assertRaises(AascCreditError) as cm:
            restore_record(json.dumps(doc))
        self.assertIn('semantic checks', str(cm.exception))
        doc = json.loads(self.rec.to_json())
        doc['paths'][0]['lender']['flows'][1] += 1.0             # ledger rewritten, id recomputed
        body = {k: v for k, v in doc.items() if k != 'evaluation_id'}
        doc['evaluation_id'] = EvaluationRecord(body, 'restored').evaluation_id
        with self.assertRaises(AascCreditError):
            restore_record(json.dumps(doc))
        doc = json.loads(self.rec.to_json())
        doc['results']['credit']['v05_aggregate']['lender']['expected_loss'] *= 0.5
        body = {k: v for k, v in doc.items() if k != 'evaluation_id'}
        doc['evaluation_id'] = EvaluationRecord(body, 'restored').evaluation_id
        with self.assertRaises(AascCreditError) as cm:
            restore_record(json.dumps(doc))
        self.assertIn('not reproduced', str(cm.exception))
        with self.assertRaises(AascCreditError):
            restore_record('not json')

    def test_historical_after_forecast_edit_and_other_inputs(self):
        led, a, dl, run = make(n=20)
        b = baseline(a)
        rec = evaluate(run, dl, b, self.cv, SETTINGS)
        self.assertEqual(rec.status(run, dl, b, self.cv)['status'], 'current')
        self.assertEqual(rec.status(run, dl, b, contract(tl()))['status'], 'historical')
        led.edit([dict(scenario_id='base', driver_id='tax_da_pct', period_index=2, value=0.04)],
                 'Ana', 'edit')
        st = rec.status(run, dl, b, self.cv)
        self.assertEqual(st['status'], 'historical')

    def test_trace_and_immutability(self):
        t = self.rec.trace('AP000005')
        self.assertEqual(t['source_run']['run_path_index'], 4)
        self.assertEqual(t['path']['stochastic_inputs']['ebitda_margin'],
                         [self.jr.value(4, 'ebitda_margin', p) for p in range(1, 6)])
        self.assertEqual(t['deterministic_inputs']['tax_da_pct'], [0.05] * 5)
        with self.assertRaises(AttributeError):
            self.rec._id = 'x'
        with self.assertRaises(TypeError):
            pickle.dumps(self.rec)
        c = self.rec.content
        c['results']['status'] = 'edited'
        self.assertEqual(self.rec.results['status'], 'complete')
        self.assertIn('SYNTHETIC', self.rec.content['notice'])


if __name__ == '__main__':
    unittest.main()
