"""AASC Tranche IV independent review corrections AASC-IV-R01..R06 (PR #24, review comment
7938727766 on d1381ae). Reproduction tests written BEFORE the corrections; each names its finding.

R01 record integrity / restore validation / comparison authority; R02 immutable baseline binding
during evaluation; R03 IRR numerical validity; R04 gross lender cash multiple; R05 (engine part)
conditional return statistics and settings-bound status; R06 bounded attribution and honest parity
coverage. Dashboard (AppTest) parts of R05: tests/test_workspace_aasc_t4_review_r1.py."""
import copy
import gc
import json
import math
import random
import unittest
import weakref
from unittest import mock

from credit_engine.aasc.contractual import (AascCreditError, attribute_structures, evaluate, irr,
                                            npv, restore_record)
from credit_engine.aasc.contractual import record as R
from credit_engine.aasc.contractual.compare import compare_records
from credit_engine.aasc.contractual.lender import return_summary, validate_return_settings
from credit_engine.comparison.attribution import ChangeGroup
from credit_engine.contracts.changes import ChangeRequest
from credit_engine.contracts.hashing import canonical_json, sha256
from tests.test_aasc_t4_credit import (ASSUMPTIONS, H, SETTINGS, Fixture, baseline, contract,
                                       financing_to_contract, make, shipped_contract, tl)


def rehash(doc):
    """What an editor would do: recompute the evaluation id over the edited content."""
    body = {k: doc[k] for k in R.RECORD_KEYS}
    doc['evaluation_id'] = sha256(canonical_json(body))
    return json.dumps(doc)


def scaled_residual(flows, r):
    """|sum c_t w_t| / sum |c_t| w_t with w_t = (1 + r)^-t evaluated in log space (no overflow)."""
    L = math.log1p(r)
    ex = [-t * L for t in range(len(flows))]
    m = max(ex)
    w = [math.exp(e - m) for e in ex]
    num = math.fsum(c * x for c, x in zip(flows, w))
    den = math.fsum(abs(c) * x for c, x in zip(flows, w))
    return abs(num) / den


class _Rec(Fixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cv = shipped_contract()
        cls.rec = evaluate(cls.jr, cls.dl, cls.b, cls.cv, SETTINGS)
        cls.doc = json.loads(cls.rec.to_json())

    def edited(self):
        return copy.deepcopy(self.doc)


# ------------------------------------------------------------------ R01
class TestR01RecordIntegrity(_Rec, unittest.TestCase):
    def test_rehashed_displayed_expected_loss_is_refused(self):
        d = self.edited()
        d['results']['credit']['unconditional']['lender_expected_loss'] += 0.25
        with self.assertRaises(AascCreditError):
            restore_record(rehash(d))

    def test_rehashed_conditional_and_uncertainty_outputs_are_refused(self):
        for path in (('credit', 'conditional', 'on_default', 'count'),
                     ('credit', 'unconditional', 'liquidity_warning_by_year')):
            d = self.edited()
            tgt = d['results']
            for k in path[:-1]:
                tgt = tgt[k]
            v = tgt[path[-1]]
            tgt[path[-1]] = (v + 1) if isinstance(v, int) else [x + 0.01 for x in v]
            with self.assertRaises(AascCreditError, msg=path):
                restore_record(rehash(d))

    def test_changed_irr_with_recomputed_return_summary_is_refused(self):
        d = self.edited()
        p = next(p for p in d['paths'] if p['lender']['irr']['irr'] is not None)
        p['lender']['irr']['irr'] += 0.05                 # IRR no longer solves the flows
        d['results']['returns'] = R.recompute_results(d)['returns']
        with self.assertRaises(AascCreditError):
            restore_record(rehash(d))

    def test_changed_stochastic_inputs_keeping_the_fingerprint_are_refused(self):
        d = self.edited()
        d['paths'][3]['stochastic_inputs']['ebitda_margin'][0] += 0.01
        with self.assertRaises(AascCreditError):
            restore_record(rehash(d))

    def test_reordered_and_truncated_paths_are_refused(self):
        d = self.edited()
        d['paths'][0], d['paths'][1] = d['paths'][1], d['paths'][0]
        with self.assertRaises(AascCreditError):
            restore_record(rehash(d))
        d = self.edited()
        d['paths'] = d['paths'][:-5]
        again = R.recompute_results(d)
        d['results']['credit']['v05_aggregate'] = again['v05_aggregate']
        d['results']['returns'] = again['returns']
        with self.assertRaises(AascCreditError):
            restore_record(rehash(d))

    def test_invalid_refusal_state_is_refused(self):
        d = self.edited()
        d['results'] = dict(status='refused_paths', reason='x', refused_paths=[],
                            refused_outputs=d['results']['refused_outputs'],
                            scope=d['results']['scope'])
        with self.assertRaises(AascCreditError):
            restore_record(rehash(d))
        d = self.edited()
        d['paths'][2] = dict(path_id=d['paths'][2]['path_id'], run_path_index=2,
                             inputs_fingerprint=d['paths'][2]['inputs_fingerprint'],
                             stochastic_inputs=d['paths'][2]['stochastic_inputs'],
                             status='refused', reason='invented refusal')
        with self.assertRaises(AascCreditError):
            restore_record(rehash(d))

    def test_malformed_documents_give_aasc_errors(self):
        for edit in (lambda d: d['manifest'].pop('settings'),
                     lambda d: d['paths'].__setitem__(0, 5),
                     lambda d: d['results']['credit'].pop('unconditional'),
                     lambda d: d['paths'][0]['lender'].__setitem__('flows', None),
                     lambda d: d.__setitem__('validation', [])):
            d = self.edited()
            edit(d)
            with self.assertRaises(AascCreditError):
                restore_record(rehash(d))

    def test_fabricated_evaluated_origin_is_refused(self):
        d = self.edited()
        d['results']['credit']['unconditional']['lender_expected_loss'] = 0.0
        body = {k: d[k] for k in R.RECORD_KEYS}
        with self.assertRaises((TypeError, AascCreditError)):
            R.EvaluationRecord(body, 'evaluated')
        with self.assertRaises((TypeError, AascCreditError)):
            R.EvaluationRecord(body, 'restored')

    def test_legitimate_round_trip_and_reproduction(self):
        r = restore_record(self.rec.to_json())
        self.assertEqual(r.evaluation_id, self.rec.evaluation_id)
        self.assertEqual(r.origin, 'restored')
        new, same = R.reproduce(r, self.jr, self.dl, self.b, self.cv)
        self.assertTrue(same)

    def test_comparison_of_restored_records_is_historical(self):
        r = restore_record(self.rec.to_json())
        c = compare_records(r, r)
        self.assertEqual(c['authority']['status'], 'historical')
        c = compare_records(self.rec, self.rec)
        self.assertEqual(c['authority']['status'], 'live')
        with self.assertRaises(AascCreditError):
            compare_records(self.rec, json.loads(self.rec.to_json()))


# ------------------------------------------------------------------ R02
class TestR02BaselineBinding(Fixture, unittest.TestCase):
    def test_callback_mutating_the_callers_baseline_has_no_effect(self):
        cv = shipped_contract()
        ref = evaluate(self.jr, self.dl, self.b, cv, SETTINGS)
        b = copy.deepcopy(self.b)

        def cb(k, n):
            if k == 1:
                b['recovery']['multiple'] = 1.0
                b['market_refinancing']['max_leverage'] = 0.5
                b['company']['opening_cash'] = 0.0
        got = evaluate(self.jr, self.dl, b, cv, SETTINGS, progress=cb)
        self.assertEqual(got.evaluation_id, ref.evaluation_id)
        self.assertEqual(got.manifest['baseline']['recovery']['multiple'], 8.0)

    def test_withdrawal_during_the_run_refuses_publication(self):
        led, a, dl, run = make(n=20)

        def cb(k, n):
            if k == 2:
                dl.withdraw('Ana')
        with self.assertRaises(AascCreditError):
            evaluate(run, dl, baseline(a), shipped_contract(), SETTINGS, progress=cb)

    def test_forecast_edit_during_the_run_refuses_publication(self):
        led, a, dl, run = make(n=20)

        def cb(k, n):
            if k == 2:
                led.edit([dict(scenario_id='base', driver_id='tax_da_pct', period_index=2,
                               value=0.06)], 'Ana', 'mid-run edit')
        with self.assertRaises(AascCreditError):
            evaluate(run, dl, baseline(a), shipped_contract(), SETTINGS, progress=cb)


# ------------------------------------------------------------------ R03
class TestR03IrrNumerics(unittest.TestCase):
    def test_tiny_real_receipt_is_not_complete_loss(self):
        r = irr([-100.0, 1e-11])
        self.assertNotEqual(r['status'], 'complete_loss')
        self.assertIn(r['status'], ('unique', 'numerical_failure'))
        if r['status'] == 'unique':
            self.assertLess(scaled_residual([-100.0, 1e-11], r['irr']), 1e-9)

    def test_huge_rate_is_accurate(self):
        r = irr([-1.0, 1e11])
        self.assertEqual(r['status'], 'unique')
        self.assertAlmostEqual(r['irr'] / 99999999999.0, 1.0, delta=1e-12)

    def test_unrepresentable_rate_near_minus_one_is_not_claimed(self):
        f = [-1e11, 1.0]
        r = irr(f)
        if r['status'] in ('unique', 'unique_nonconventional'):
            self.assertLess(scaled_residual(f, r['irr']), 1e-9)
        else:
            self.assertEqual(r['status'], 'numerical_failure')

    def test_boundary_and_scaled_analytic_cases(self):
        r = irr([-1.0, 1e-6])
        self.assertEqual(r['status'], 'unique')
        self.assertAlmostEqual((1 + r['irr']) / 1e-6, 1.0, delta=1e-6)
        for s in (1e-6, 1e-3, 1.0, 1e3, 1e6, 1e9):
            self.assertAlmostEqual(irr([-s, 0.0, 1.21 * s])['irr'], 0.10, delta=1e-12)
            self.assertAlmostEqual(irr([-s, 0.1 * s, 0.1 * s, 1.1 * s])['irr'], 0.10, delta=1e-12)
            m = irr([-s, 2.3 * s, -1.32 * s])
            self.assertEqual(m['status'], 'multiple_roots')
            self.assertAlmostEqual(m['roots'][0], 0.10, delta=1e-9)
            self.assertAlmostEqual(m['roots'][1], 0.20, delta=1e-9)

    def test_every_reported_rate_passes_the_residual_check(self):
        rng = random.Random(8)
        for _ in range(400):
            T = rng.randint(1, 10)
            scale = 10 ** rng.uniform(-4, 8)
            c = [-scale * rng.uniform(0.1, 1)] + [scale * rng.uniform(-0.8, 1.2) for _ in range(T)]
            got = irr(c)
            for root in got['roots']:
                self.assertLess(scaled_residual(c, root), 1e-9, (c, got))
            if got['irr'] is not None and got['status'] != 'complete_loss':
                self.assertLess(scaled_residual(c, got['irr']), 1e-9, (c, got))

    def test_numerical_failures_are_counted_in_the_population(self):
        flows = ([-100.0, 10.0, 110.0], [-1e11, 1.0, 0.0])
        L = [dict(flows=list(f), resolved=True, irr=irr(f)) for f in flows]
        for x, f in zip(L, flows):
            x['gross_multiple'] = dict(receipts_to_horizon=None, with_terminal_mark=None)
            x['moic'] = None
        s = validate_return_settings(dict(terminal_claims='unresolved'))
        out = return_summary(L, s, 1.96, False)
        self.assertEqual(sum(out['status_counts'].values()), 2)
        self.assertEqual(out['irr_defined_count'], 1)

    def test_npv_never_returns_a_non_finite_value(self):
        try:
            v = npv([-1.0] + [1.0] * 400, -0.9)
        except (ValueError, OverflowError, AascCreditError):
            return
        self.assertTrue(math.isfinite(v))


# ------------------------------------------------------------------ R04
class TestR04GrossMultiple(Fixture, unittest.TestCase):
    def test_gross_multiple_reviewer_example(self):
        from credit_engine.aasc.contractual.lender import gross_multiples
        comp = dict(initial_funding=[-100.0, 0.0, 0.0], additional_funding=[0.0, -100.0, 0.0],
                    cash_interest_and_fees=[0.0, 10.0, 0.0], principal_received=[0.0, 100.0, 100.0],
                    recovery=[0.0, 0.0, 0.0], terminal_book_mark=[0.0, 0.0, 0.0])
        g = gross_multiples(comp)
        self.assertAlmostEqual(g['receipts_to_horizon'], 210.0 / 200.0, places=14)
        comp['terminal_book_mark'][2] = 50.0
        g = gross_multiples(comp)
        self.assertAlmostEqual(g['with_terminal_mark'], 260.0 / 200.0, places=14)
        self.assertAlmostEqual(g['receipts_to_horizon'], 210.0 / 200.0, places=14)
        zero = {k: [0.0] * 3 for k in comp}
        self.assertIsNone(gross_multiples(zero)['receipts_to_horizon'])

    def test_gross_multiple_on_revolver_paths_uses_component_totals(self):
        fx = self
        fin = copy.deepcopy(ASSUMPTIONS['financing'])
        fin['facilities'][0]['lender_share'] = 0.5
        rec = evaluate(fx.jr, fx.dl, fx.b, financing_to_contract(fin, 'REV', H), SETTINGS)
        checked = 0
        for p in rec.paths:
            c = p['lender']['components']
            funded = -sum(c['initial_funding']) - sum(c['additional_funding'])
            got = sum(c['cash_interest_and_fees']) + sum(c['principal_received']) + \
                sum(c['recovery'])
            g = p['lender']['gross_multiple']
            self.assertAlmostEqual(g['receipts_to_horizon'], got / funded, places=12)
            if any(x < 0 for x in c['additional_funding']):
                checked += 1
        self.assertGreater(checked, 0)


# ------------------------------------------------------------------ R05 (engine part)
class TestR05ConditionalReturns(Fixture, unittest.TestCase):
    def test_all_unresolved_with_rates_reports_unavailable_not_a_value(self):
        rec = evaluate(self.jr, self.dl, self.b, contract(tl(P=50.0)),
                       dict(SETTINGS, terminal_claims='unresolved'))
        ret = rec.results['returns']
        self.assertIsNone(ret['npv']['value'])
        self.assertIn('no resolved path', ret['npv']['reason'])
        self.assertIsNone(ret['hurdle']['value']['probability_npv_at_hurdle_negative']['value'])

    def test_conditional_statistics_are_labelled(self):
        rec = evaluate(self.jr, self.dl, self.b, shipped_contract(),
                       dict(SETTINGS, terminal_claims='unresolved'))
        ret = rec.results['returns']
        self.assertLess(ret['resolved_path_count'], self.jr.n)
        self.assertGreater(ret['resolved_path_count'], 0)
        self.assertTrue(ret['population']['conditional'])
        self.assertIn('CONDITIONAL', ret['npv']['value']['label'])
        self.assertEqual(ret['npv']['value']['denominator'], ret['resolved_path_count'])

    def test_status_is_bound_to_the_displayed_settings(self):
        rec = evaluate(self.jr, self.dl, self.b, shipped_contract(), SETTINGS)
        st = rec.status(self.jr, self.dl, self.b, shipped_contract(), settings=SETTINGS)
        self.assertEqual(st['status'], 'current')
        st = rec.status(self.jr, self.dl, self.b, shipped_contract(),
                        settings=dict(SETTINGS, discount_rate=0.05))
        self.assertEqual(st['status'], 'historical')


# ------------------------------------------------------------------ R06
def ch(fid, field, v):
    return ChangeRequest(operation='set_facility_term', facility_id=fid, field=field, value=v,
                         reason='synthetic', requested_by='Ana')


GROUPS = [ChangeGroup('spread', (ch('tl', 'interest/cash_spread', 0.07),)),
          ChangeGroup('amort', (ch('tl', 'amortization/pct_of_original_per_year', 0.05),))]


class TestR06Attribution(Fixture, unittest.TestCase):
    def test_budget_is_checked_before_any_evaluation(self):
        import sys
        E = sys.modules['credit_engine.aasc.contractual.evaluate']
        with mock.patch.object(E, 'evaluate', side_effect=AssertionError('evaluated')):
            with self.assertRaises(AascCreditError) as cm:
                attribute_structures(self.jr, self.dl, self.b, contract(tl(P=180.0)), GROUPS,
                                     SETTINGS, max_path_evaluations=100)
        self.assertIn('budget', str(cm.exception))

    def test_full_records_are_not_retained(self):
        import sys
        E = sys.modules['credit_engine.aasc.contractual.evaluate']
        real = E.evaluate
        alive, peak = [], [0]

        def tracked(*a, **k):
            gc.collect()
            live = [w for w in alive if w() is not None]
            peak[0] = max(peak[0], len(live))
            r = real(*a, **k)
            alive.append(weakref.ref(r))
            return r
        with mock.patch.object(E, 'evaluate', tracked):
            att = attribute_structures(self.jr, self.dl, self.b, contract(tl(P=180.0)), GROUPS,
                                       SETTINGS)
        self.assertEqual(att['status'], 'complete')
        self.assertLessEqual(peak[0], 1)
        self.assertEqual(len(att['coalitions']), 4)
        for c in att['coalitions']:
            self.assertEqual(len(c['evaluation_id']), 64)
            self.assertEqual(c['parity']['identical'], self.jr.n)

    def test_reduced_parity_audit_is_labelled_with_the_tested_population(self):
        rec = evaluate(self.jr, self.dl, self.b, shipped_contract(),
                       dict(SETTINGS, parity_audit=3))
        p = rec.validation['same_path_parity']
        self.assertEqual(p['identical'], 3)
        self.assertEqual(p['audited_paths'], 3)
        self.assertFalse(p['all_evaluated_paths'])
        self.assertIn('3 of', p['coverage'])

    def test_refused_paths_are_not_counted_as_parity_audited(self):
        edits = [dict(scenario_id='bear', driver_id='working_capital_pct_incremental_revenue',
                      period_index=t, value=0.9) for t in range(1, H + 1)]
        led, a, dl, run = make(drivers=('revenue_growth', 'working_capital_pct_incremental_revenue'),
                               matrix=[[1.0, 0.0], [0.0, 1.0]], n=60, edits=edits)
        rec = evaluate(run, dl, baseline(a), contract(tl()), SETTINGS)
        p = rec.validation['same_path_parity']
        evaluated = sum(1 for x in rec.paths if x['status'] == 'evaluated')
        self.assertLess(evaluated, run.n)
        self.assertEqual(p['audited_paths'], evaluated)
        self.assertEqual(p['identical'], evaluated)


if __name__ == '__main__':
    unittest.main()


# ------------------------------------------------------------------ additional regression tests
class TestR01Additional(_Rec, unittest.TestCase):
    def test_restored_record_with_refused_paths_round_trips(self):
        edits = [dict(scenario_id='bear', driver_id='working_capital_pct_incremental_revenue',
                      period_index=t, value=0.9) for t in range(1, H + 1)]
        led, a, dl, run = make(drivers=('revenue_growth', 'working_capital_pct_incremental_revenue'),
                               matrix=[[1.0, 0.0], [0.0, 1.0]], n=40, edits=edits)
        rec = evaluate(run, dl, baseline(a), contract(tl()), SETTINGS)
        self.assertEqual(rec.results['status'], 'refused_paths')
        r = restore_record(rec.to_json())
        self.assertEqual(r.evaluation_id, rec.evaluation_id)
        d = json.loads(rec.to_json())
        d['results']['refused_paths'] = d['results']['refused_paths'][1:]
        with self.assertRaises(AascCreditError):
            restore_record(rehash(d))

    def test_comparison_status_and_authority(self):
        from credit_engine.aasc.contractual.compare import comparison_status
        cv2 = contract(tl(P=150.0))
        b2 = evaluate(self.jr, self.dl, self.b, cv2, SETTINGS)
        c = compare_records(self.rec, b2)
        st = comparison_status(c, self.rec, b2, self.jr, self.dl, self.b, self.cv, cv2, SETTINGS)
        self.assertEqual(st['status'], 'current')
        st = comparison_status(c, self.rec, b2, self.jr, self.dl, self.b, self.cv, cv2,
                               dict(SETTINGS, hurdle_rate=0.12))
        self.assertEqual(st['status'], 'historical')
        st = comparison_status(c, b2, self.rec, self.jr, self.dl, self.b, cv2, self.cv, SETTINGS)
        self.assertEqual(st['status'], 'historical')        # not built from these two records
        r = restore_record(self.rec.to_json())
        c2 = compare_records(r, b2)
        st = comparison_status(c2, r, b2, self.jr, self.dl, self.b, self.cv, cv2, SETTINGS)
        self.assertEqual(st['status'], 'historical')

    def test_older_record_formats_are_refused(self):
        d = self.edited()
        d['format'] = 'AASC-EVAL-RECORD-1'
        with self.assertRaises(AascCreditError) as cm:
            restore_record(rehash(d))
        self.assertIn('unsupported record format', str(cm.exception))


class TestR04Additional(Fixture, unittest.TestCase):
    def test_zero_participation_is_no_position_not_a_multiple(self):
        rec = evaluate(self.jr, self.dl, self.b, contract(tl(P=50.0, share=0.0)), SETTINGS)
        ret = rec.results['returns']
        self.assertEqual(ret['status_counts'], {'no_position': self.jr.n})
        self.assertIsNone(ret['gross_multiple_receipts_to_horizon']['value'])
        self.assertTrue(ret['gross_multiple_receipts_to_horizon']['conditional'])
        for p in rec.paths:
            self.assertIsNone(p['lender']['gross_multiple']['receipts_to_horizon'])

    def test_book_mark_is_not_a_receipt(self):
        rec = evaluate(self.jr, self.dl, self.b, contract(tl(P=40.0, spread=0.02, floor=0.10)),
                       SETTINGS)
        g = rec.paths[0]['lender']['gross_multiple']
        self.assertAlmostEqual(g['receipts_to_horizon'], 40.0 * 0.12 * H / 40.0, places=12)
        self.assertAlmostEqual(g['with_terminal_mark'], (40.0 * 0.12 * H + 40.0) / 40.0,
                               places=12)
        self.assertAlmostEqual(g['terminal_book_mark'], 40.0, places=12)
