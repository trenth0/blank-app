"""AASC Tranche IV targeted re-review corrections AASC-IV-R07..R10 (PR #24, re-review comment
7954325484 on 2ca713e). Reproduction tests written BEFORE the corrections.

R07 record creation boundary and provenance validation on restore; R08 multiple-root IRR
solver robustness and explicit break-even / hurdle boundary policy; R09 overflow-safe return
aggregation and paired comparison; R10 economic classification of complete loss / no position
from gross components and correct gross-multiple denominators. Dashboard rendering of nested
unavailable reasons: tests/test_workspace_aasc_t4_review_r2.py."""
import copy
import json
import math
import random
import unittest
from unittest import mock

from credit_engine.aasc.contractual import AascCreditError, evaluate, irr, restore_record
from credit_engine.aasc.contractual import record as R
from credit_engine.aasc.contractual.compare import compare_records
from credit_engine.aasc.contractual.lender import return_summary, validate_return_settings
from credit_engine.contracts.hashing import canonical_json, sha256
from tests.test_aasc_t4_credit import SETTINGS, Fixture, contract, shipped_contract, tl
from tests.test_aasc_t4_review_r1 import scaled_residual


def rehash(doc, manifest=True):
    """An editor's rewrite: recompute the manifest fingerprint and the evaluation id."""
    if manifest:
        m = doc['manifest']
        m['manifest_fingerprint'] = sha256(canonical_json(
            {k: v for k, v in m.items() if k != 'manifest_fingerprint'}))
    doc['evaluation_id'] = sha256(canonical_json({k: doc[k] for k in R.RECORD_KEYS}))
    return json.dumps(doc)


def ledger(flows, funded=None, receipts=None, resolved=True, mark=0.0):
    """Minimal ledger entry for return_summary: status and multiples as the ledger would give."""
    from credit_engine.aasc.contractual import lender as Lm
    comp = dict(initial_funding=[0.0] * len(flows), additional_funding=[0.0] * len(flows),
                cash_interest_and_fees=[0.0] * len(flows), principal_received=[0.0] * len(flows),
                recovery=[0.0] * len(flows), terminal_book_mark=[0.0] * len(flows))
    for t, c in enumerate(flows):
        if c < 0:
            (comp['initial_funding'] if t == 0 else comp['additional_funding'])[t] = c
        else:
            comp['principal_received'][t] = c
    comp['terminal_book_mark'][-1] = mark
    if hasattr(Lm, 'classify'):
        status = Lm.classify(comp, flows, resolved)
    else:
        status = irr(flows) if resolved else dict(status='unresolved_terminal_claim', irr=None)
    return dict(flows=list(flows), resolved=resolved, irr=status,
                gross_multiple=Lm.gross_multiples(comp, resolved), noise_zeroed=dict(periods=[]))


S0 = validate_return_settings(dict(terminal_claims='book_value_at_horizon', hurdle_rate=0.05,
                                   discount_rate=0.05))


# ------------------------------------------------------------------ R07
class TestR07RecordAuthority(Fixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cv = shipped_contract()
        cls.rec = evaluate(cls.jr, cls.dl, cls.b, cls.cv, SETTINGS)

    def test_no_public_factory_confers_evaluated_authority(self):
        c = self.rec.content
        c['results']['credit']['unconditional']['lender_expected_loss'] = 0.0
        made = []
        for name in dir(R):
            if name.startswith('_'):
                continue
            f = getattr(R, name)
            if not callable(f) or name in ('restore_record', 'reproduce', 'content_id',
                                          'recompute_results', 'manifest_problems',
                                          'assemble', 'EvaluationRecord'):
                continue
            try:
                out = f(c['manifest'], c['paths'], c['validation'], c['results'])
            except Exception:                       # noqa: BLE001 - refusal is the point
                continue
            if isinstance(out, R.EvaluationRecord):
                made.append((name, out))
        for name, out in made:
            self.assertNotEqual(out.status(self.jr, self.dl, self.b, self.cv, SETTINGS)['status'],
                                'current', name)
            self.assertNotEqual(compare_records(out, out)['authority']['status'], 'live', name)
        with self.assertRaises((TypeError, AascCreditError)):
            R.EvaluationRecord(c, 'evaluated')

    def _refused(self, edit):
        d = json.loads(self.rec.to_json())
        edit(d)
        with self.assertRaises(AascCreditError):
            restore_record(rehash(d))

    def test_contradictory_provenance_claims_are_refused(self):
        self._refused(lambda d: d['manifest']['source_run'].__setitem__('kind', 'illustrative'))
        self._refused(lambda d: d['manifest']['source_run'].__setitem__('kind', 'independence'))

        def fmt(d):
            d['manifest']['source_run']['format'] = 'AASC-JOINT-RUN-99'
            d['manifest']['versions']['aasc_run_format'] = 'AASC-JOINT-RUN-99'
        self._refused(fmt)
        self._refused(lambda d: d['manifest']['source_run'].__setitem__('extra', 1))
        self._refused(lambda d: d['manifest']['source_run'].__setitem__('seed', 'x'))
        self._refused(lambda d: d['manifest']['source_run'].__setitem__('approval_seq', 7))
        self._refused(lambda d: d['manifest']['approvals']['dependence'].__setitem__(
            'action', 'withdrawn'))
        self._refused(lambda d: d['manifest']['approvals']['marginals'].pop())
        self._refused(lambda d: d['manifest']['source_run']['marginal_calibrations'].pop())
        self._refused(lambda d: d['manifest']['contract'].__setitem__('evaluation_scope',
                                                                       'invented_scope'))
        self._refused(lambda d: d['manifest']['contract'].__setitem__(
            'economic_inputs_fingerprint', '0' * 64))
        self._refused(lambda d: d['manifest']['contract'].__setitem__('mode', 'other'))

    def test_restored_records_state_unverified_live_provenance(self):
        r = restore_record(self.rec.to_json())
        st = r.status(self.jr, self.dl, self.b, self.cv, SETTINGS)
        self.assertEqual(st['status'], 'historical')
        self.assertIn('unverified', ' '.join(st['reasons']))
        self.assertEqual(r.provenance['live_source_run'], 'unverified')
        self.assertEqual(r.provenance['contract_gate'], 'unverified')
        self.assertTrue(r.provenance['replayed'])


# ------------------------------------------------------------------ R08
class TestR08IrrRootsAndBoundaries(unittest.TestCase):
    def test_three_roots_with_a_root_at_the_geometric_split(self):
        r = irr([-100.0, 400.0, -400.0, 100.0])
        self.assertEqual(r['status'], 'multiple_roots')
        self.assertEqual(len(r['roots']), 3)
        phi = (1 + math.sqrt(5)) / 2
        for got, want in zip(r['roots'], (1 / phi ** 2 - 1, 0.0, phi ** 2 - 1)):
            self.assertAlmostEqual(got, want, delta=1e-9)

    def test_widely_separated_and_clustered_roots_never_raise(self):
        def poly(vs, lead=1.0):
            c = [lead]
            for v in vs:
                c = [0.0] + c
                for i in range(len(c) - 1):
                    c[i] -= v * c[i + 1]
            return c                               # ascending coefficients of prod (x - v)
        cases = [poly([1e-6, 1.0, 1e6]), poly([0.5, 1.0, 2.0, 4.0]), poly([1.0, 1.0 + 1e-9]),
                 poly([0.25, 0.5, 1.0, 2.0, 4.0, 8.0]), poly([1e-12, 1e12])]
        for c in cases:
            c = [-x for x in c] if c[0] > 0 else c
            r = irr(c)
            self.assertIn(r['status'], ('unique', 'unique_nonconventional', 'multiple_roots',
                                        'no_root', 'numerical_failure'), (c, r))
            for root in r['roots']:
                self.assertLess(scaled_residual(c, root), 1e-9)

    def test_random_multi_sign_change_flows_never_raise(self):
        rng = random.Random(21)
        for _ in range(400):
            T = rng.randint(2, 9)
            c = [-rng.uniform(0.1, 10) * 10 ** rng.uniform(-3, 6)]
            for _t in range(T):
                c.append(rng.choice((-1, 1)) * rng.uniform(0, 10) * 10 ** rng.uniform(-3, 6))
            r = irr(c)
            self.assertIn('status', r)

    def test_exact_break_even_is_not_negative(self):
        out = return_summary([ledger([-100.0, 50.0, 50.0])], S0, 1.96, False)
        self.assertEqual(out['probability_irr_negative']['value']['events'], 0)
        self.assertEqual(out['irr_threshold_counts']['zero']['at'], 1)
        out = return_summary([ledger([-100.0, 100.0])], S0, 1.96, False)
        self.assertEqual(out['probability_net_cash_negative']['value']['events'], 0)

    def test_exact_hurdle_is_not_below(self):
        out = return_summary([ledger([-100.0, 105.0])], S0, 1.96, False)
        h = out['hurdle']['value']
        self.assertEqual(h['probability_irr_below']['value']['events'], 0)
        self.assertEqual(h['probability_npv_at_hurdle_negative']['value']['events'], 0)
        self.assertEqual(out['irr_threshold_counts']['hurdle']['at'], 1)

    def test_genuinely_off_threshold_cases_are_classified(self):
        out = return_summary([ledger([-100.0, 104.9]), ledger([-100.0, 105.1]),
                              ledger([-100.0, 99.9])], S0, 1.96, False)
        h = out['hurdle']['value']
        self.assertEqual(h['probability_irr_below']['value']['events'], 2)
        self.assertEqual(out['probability_irr_negative']['value']['events'], 1)
        self.assertEqual(out['irr_threshold_counts']['hurdle'], dict(below=2, at=0, above=1))


# ------------------------------------------------------------------ R09
class TestR09Overflow(Fixture, unittest.TestCase):
    def test_large_representable_npvs_do_not_crash_the_distribution(self):
        d = math.nextafter(-1.0, 0.0)
        s = validate_return_settings(dict(terminal_claims='book_value_at_horizon', discount_rate=d))
        L = [ledger([-100.0] + [0.0] * 9 + [100.0]), ledger([-100.0] + [0.0] * 9 + [200.0])]
        out = return_summary(L, s, 1.96, False)
        npv = out['npv']
        if npv['value'] is not None:
            dist = npv['value']['distribution']
            if dist['value'] is not None:
                self.assertTrue(math.isfinite(dist['value']['mean']))
                self.assertGreater(dist['value']['mean'], 1e161)
            else:
                self.assertIn('numerical', dist['reason'])
        else:
            self.assertIn('numerical', npv['reason'])

    def test_paired_return_deltas_unavailable_but_credit_comparison_preserved(self):
        import credit_engine.aasc.contractual.compare as C
        a = evaluate(self.jr, self.dl, self.b, contract(tl(P=100.0)), SETTINGS)
        b = evaluate(self.jr, self.dl, self.b, contract(tl(P=120.0)), SETTINGS)
        huge = iter([1e300 * (1 if i % 2 else -1) for i in range(10 ** 5)])
        with mock.patch.object(C, 'npv', lambda flows, rate: next(huge)):
            c = compare_records(a, b)
        self.assertIn('expected_loss', c['credit']['lender'])
        dn = c['returns']['delta_npv']
        self.assertIsNone(dn.get('value', None) if 'estimate' not in dn else 'x')
        self.assertIn('numerical', dn['reason'])


# ------------------------------------------------------------------ R10
class TestR10EconomicClassification(Fixture, unittest.TestCase):
    def test_net_negative_periods_with_gross_receipts_are_not_complete_loss(self):
        r = irr([-100.0, -10.0])
        self.assertNotEqual(r['status'], 'complete_loss')
        from credit_engine.aasc.contractual.lender import classify
        comp = dict(initial_funding=[-100.0, 0.0], additional_funding=[0.0, -20.0],
                    cash_interest_and_fees=[0.0, 10.0], principal_received=[0.0, 0.0],
                    recovery=[0.0, 0.0], terminal_book_mark=[0.0, 0.0])
        st = classify(comp, [-100.0, -10.0], True)
        self.assertEqual(st['status'], 'no_net_inflow')
        self.assertIsNone(st['irr'])
        comp['cash_interest_and_fees'][1] = 0.0
        st = classify(comp, [-100.0, -20.0], True)
        self.assertEqual(st['status'], 'complete_loss')
        self.assertEqual(st['irr'], -1.0)

    def test_net_positive_periods_with_funding_are_not_no_position(self):
        from credit_engine.aasc.contractual.lender import classify
        comp = dict(initial_funding=[0.0, 0.0], additional_funding=[0.0, -50.0],
                    cash_interest_and_fees=[0.0, 2.0], principal_received=[0.0, 58.0],
                    recovery=[0.0, 0.0], terminal_book_mark=[0.0, 0.0])
        st = classify(comp, [0.0, 10.0], True)
        self.assertEqual(st['status'], 'no_net_outflow')
        zero = {k: [0.0, 0.0] for k in comp}
        self.assertEqual(classify(zero, [0.0, 0.0], True)['status'], 'no_position')

    def test_tiny_receipt_below_the_netting_tolerance_is_not_complete_loss(self):
        from credit_engine.aasc.contractual.lender import classify
        comp = dict(initial_funding=[-100.0, 0.0], additional_funding=[0.0, 0.0],
                    cash_interest_and_fees=[0.0, 1e-12], principal_received=[0.0, 0.0],
                    recovery=[0.0, 0.0], terminal_book_mark=[0.0, 0.0])
        st = classify(comp, [-100.0, 0.0], True)              # receipt zeroed as netting noise
        self.assertNotEqual(st['status'], 'complete_loss')

    def test_terminal_mark_denominator_is_funded_and_resolved(self):
        rec = evaluate(self.jr, self.dl, self.b, contract(tl(P=50.0, share=0.0)), SETTINGS)
        g = rec.results['returns']['gross_multiple_with_terminal_mark']
        self.assertEqual(g['denominator'], 0)
        self.assertIn(f'0 of {self.jr.n}', g['label'])

    def test_mixed_funding_and_resolution_denominators(self):
        L = [ledger([-100.0, 110.0]), ledger([-100.0, 0.0], mark=105.0),
             ledger([0.0, 0.0]), ledger([-100.0, 5.0], resolved=False)]
        s = validate_return_settings(dict(terminal_claims='unresolved'))
        out = return_summary(L, s, 1.96, False)
        self.assertEqual(out['gross_multiple_receipts_to_horizon']['denominator'], 3)
        self.assertEqual(out['gross_multiple_with_terminal_mark']['denominator'], 2)
        self.assertEqual(out['status_counts']['no_position'], 1)


if __name__ == '__main__':
    unittest.main()
