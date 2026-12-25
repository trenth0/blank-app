"""AASC Tranche V-B second independent review corrections AASC-VB-R06..R08 (review comment
8048956974 on 977c988). Reproduction tests written BEFORE the corrections; the reviewed-head
results are recorded in docs/screenshots/aasc_t5b_review2/tests_before_corrections.txt.

Expected values come from exact rational arithmetic (fractions.Fraction) on the actual float
inputs, never from the code under test."""
import copy
import math
import unittest
from fractions import Fraction
from itertools import combinations
from math import factorial
from unittest import mock

from credit_engine.aasc.calibration import AnchorLedger
from credit_engine.aasc.contractual import AascCreditError, evaluate
from credit_engine.aasc.contractual.lender import npv
from credit_engine.comparison.attribution import ChangeGroup
from credit_engine.contracts.changes import ChangeRequest
from tests.test_aasc_t3_joint import SPECS
from tests.test_aasc_t4_credit import (H, SETTINGS, baseline, contract, make, shipped_contract,
                                       tl)
from tests.test_aasc_t5b_attribution import AMORT, SPREAD, C, _Small
from tests.test_aasc_t5b_review import _Fresh, _Shared, _emod, req

R = math.nextafter(-1.0, 0.0)
HUGE = 10 ** 400


def review_pair():
    """The reviewer's exact R06 reproduction (real lender npv, no mocked arithmetic)."""
    a = npv([-100] + [0] * 9 + [50.0], R)
    b = npv([-100] + [0] * 9 + [math.nextafter(50.0, math.inf)], R)
    return a, b


def exact_shapley(K, per_sub, n):
    """Exact rational per-path Shapley values {k: [Fraction] * n}."""
    out = {k: [Fraction(0)] * n for k in range(K)}
    for k in range(K):
        others = [j for j in range(K) if j != k]
        for r in range(K):
            for S in combinations(others, r):
                w = Fraction(factorial(len(S)) * factorial(K - len(S) - 1), factorial(K))
                with_k = tuple(sorted(S + (k,)))
                for i in range(n):
                    out[k][i] += w * (Fraction(per_sub[with_k][i]) - Fraction(per_sub[S][i]))
    return out


def exact_mean(xs):
    return sum(Fraction(x) for x in xs) / len(xs)


def exact_se(xs):
    """Exact-variance standard error of the mean of rationals, returned as float."""
    n = len(xs)
    m = sum(xs) / n
    q = sum((x - m) ** 2 for x in xs) / (n - 1) / n
    if q == 0:
        return 0.0
    e = (q.numerator.bit_length() - q.denominator.bit_length()) // 2 * 2
    return math.ldexp(math.sqrt(float(q / Fraction(2) ** e)), e // 2)


def rel(a, b):
    b = float(b)
    return abs(a - b) / max(abs(b), 5e-324)


def published_residual(r):
    """|reference + sum contributions - target| from the PUBLISHED values, exactly."""
    t = Fraction(r['reference_value']) + sum(Fraction(x) for x in r['contributions'].values()) \
        - Fraction(r['target_value'])
    return abs(float(t))


def metric(per_sub, K, n):
    return C()._metric_result('lender_expected_npv', per_sub, K, [f'p{k}' for k in range(K)],
                              n, 1.96)


# ================================================================== R06 precision
class TestR06Precision(unittest.TestCase):
    def check_exact(self, per_sub, K, n, tol=1e-14):
        r = metric(per_sub, K, n)
        self.assertTrue(r.get('exact'), r)
        full = tuple(range(K))
        tot = exact_mean(per_sub[full]) - exact_mean(per_sub[()])
        self.assertLessEqual(rel(r['total_change'], tot), tol, ('total', r['total_change'],
                                                                 float(tot)))
        ex = exact_shapley(K, per_sub, n)
        for k in range(K):
            mk = sum(ex[k]) / n
            got = r['contributions'][f'p{k}']
            if mk == 0:
                self.assertEqual(got, 0.0)
            else:
                self.assertLessEqual(rel(got, mk), tol, (k, got, float(mk)))
            se = r['uncertainty'][f'p{k}']['standard_error']
            want = exact_se(ex[k])
            if want == 0.0:
                self.assertEqual(se, 0.0)
            else:
                self.assertLessEqual(rel(se, want), 1e-12, (k, se, want))
        # the PUBLISHED numbers reconcile under the documented criterion
        self.assertLessEqual(published_residual(r),
                             1e-9 * max(1.0, abs(r['total_change'])))
        return r

    def test_reviewer_reproduction_nearby_npvs(self):
        a, b = review_pair()
        self.assertEqual((a, b), (1.7573882009933742e161, 1.7573882009933744e161))
        r = self.check_exact({(): [a, a], (0,): [b, b]}, 1, 2)
        d = float(Fraction(b) - Fraction(a))
        self.assertEqual(d, 2.497398840252794e145)
        self.assertEqual(r['total_change'], d)
        self.assertEqual(r['contributions']['p0'], d)

    def test_nearby_values_at_1e151(self):
        x = 1e151
        y = math.nextafter(x, math.inf)
        r = self.check_exact({(): [x, x, x], (0,): [y, y, y]}, 1, 3)
        self.assertEqual(r['total_change'], float(Fraction(y) - Fraction(x)))

    def test_signed_cancellation_two_players(self):
        base = 3.3e200
        n = 4
        u = [math.nextafter(base, math.inf) for _ in range(n)]
        per = {(): [base, -base, base, -base],
               (0,): [u[0], -base, math.nextafter(base, 0), -u[1]],
               (1,): [base, math.nextafter(-base, 0), base, -base],
               (0, 1): [u[0], math.nextafter(-base, 0), base, math.nextafter(-base, -math.inf)]}
        self.check_exact(per, 2, n)

    def test_mixed_scales(self):
        n = 4
        big = 7.1e250
        per = {(): [1.0, 2.0, big, -big],
               (0,): [1.25, 2.0, math.nextafter(big, math.inf), -big],
               (1,): [1.0, 2.5, big, math.nextafter(-big, 0)],
               (0, 1): [1.5, 2.5, math.nextafter(big, math.inf), math.nextafter(-big, 0)]}
        r = self.check_exact(per, 2, n, tol=1e-13)
        self.assertNotEqual(r['contributions']['p0'], 0.0)

    def test_zero_difference(self):
        x = 9.9e300
        r = metric({(): [x, -x], (0,): [x, -x]}, 1, 2)
        self.assertEqual((r['total_change'], r['contributions']['p0'], r['residual']),
                         (0.0, 0.0, 0.0))

    def test_unrepresentable_total_is_unavailable(self):
        big = 1.7e308
        r = metric({(): [-big, -big], (0,): [big, big]}, 1, 2)
        self.assertIsNone(r['value'])
        self.assertIn('not representable', r['reason'])

    def test_ordinary_values_unchanged(self):
        """Direct-range results equal the original formulas exactly (levels, contributions,
        one-at-a-time, uncertainty)."""
        per = {(): [0.1, 0.2, 0.35], (0,): [0.15, 0.22, 0.31], (1,): [0.12, 0.25, 0.4],
               (0, 1): [0.2, 0.21, 0.33]}
        r = metric(per, 2, 3)
        sh = C().shapley(2, per)
        for k in range(2):
            self.assertEqual(r['contributions'][f'p{k}'], math.fsum(sh['phi'][k]) / 3)
            self.assertEqual(r['uncertainty'][f'p{k}']['standard_error'],
                             C().uncertainty(sh['phi'][k], 1.96)['standard_error'])
        self.assertEqual(r['reference_value'], math.fsum(per[()]) / 3)
        self.assertEqual(r['target_value'], math.fsum(per[(0, 1)]) / 3)
        self.assertEqual(r['one_at_a_time']['p1'], math.fsum(per[(1,)]) / 3 -
                         math.fsum(per[()]) / 3)

    def test_levels_too_coarse_for_the_change_are_not_claimed_exact(self):
        """Added with the correction: with 7 paths the published mean of [y]*7 rounds away from
        y (fsum([y]*7)/7 != y), so the published levels cannot carry a one-ulp change; the
        metric must be unavailable with a numerical_limitation reason, not claimed exact."""
        x = 1e151
        y = math.nextafter(x, math.inf)
        self.assertNotEqual(math.fsum([y] * 7) / 7, y)
        r = metric({(): [x] * 7, (0,): [y] * 7}, 1, 7)
        self.assertIsNone(r['value'])
        self.assertIn('numerical_limitation', r['reason'])

    def test_published_residual_is_the_published_numbers(self):
        a, b = review_pair()
        r = metric({(): [a, a], (0,): [b, b]}, 1, 2)
        self.assertEqual(r['residual'], math.fsum([r['reference_value'],
                                                   r['contributions']['p0'],
                                                   -r['target_value']]))


class TestR06CrnAndMeans(unittest.TestCase):
    def test_mean_difference_of_nearby_large_values(self):
        a, b = review_pair()
        got = C()._mean_difference([b, b, b], [a, a, a])
        self.assertEqual(got, float(Fraction(b) - Fraction(a)))

    def test_crn_metric_nearby_large_values(self):
        a, b = review_pair()
        n = 5
        A = [a] * n
        B = [b if i % 2 else math.nextafter(b, math.inf) for i in range(n)]
        Cc = [math.nextafter(a, math.inf)] * (n - 1) + [b]
        out = C()._crn_metric(A, B, Cc)
        d = [Fraction(x) - Fraction(y) for x, y in zip(B, A)]
        self.assertLessEqual(rel(out['mean_difference_shared'], sum(d) / n), 1e-14)
        self.assertLessEqual(rel(out['paired_standard_error'], exact_se(d)), 1e-12)
        fa, fc = [Fraction(x) for x in A], [Fraction(x) for x in Cc]
        self.assertLessEqual(rel(out['mean_difference_independent'],
                                 exact_mean(Cc) - exact_mean(A)), 1e-14)
        want = math.hypot(exact_se(fc), exact_se(fa))
        self.assertLessEqual(rel(out['independent_standard_error'], want), 1e-12)

    def test_uncertainty_of_nearby_large_values(self):
        a, b = review_pair()
        xs = [a, b, b, a]
        u = C().uncertainty(xs, 1.96)
        self.assertLessEqual(rel(u['estimate'], exact_mean(xs)), 1e-15)
        self.assertLessEqual(rel(u['standard_error'], exact_se([Fraction(x) for x in xs])),
                             1e-12)


class TestR06Dashboard(unittest.TestCase):
    """The dashboard uses the backend reconciliation criterion and shows uncertainty reasons."""

    def test_dashboard_reconciliation_uses_the_backend_total_change_criterion(self):
        from workspace.ui import aasc_dashboard_page as P
        r = dict(reference_value=1000.0, target_value=1000.001, total_change=0.001,
                 contributions=dict(p=0.0005), residual=-0.0005,
                 efficiency_max_relative_error=0.0)
        ok, residual = P.reconciliation_check(r)
        self.assertFalse(ok)               # 5e-4 > 1e-9 x max(1, 1e-3), though < 1e-9 x 1000
        self.assertEqual(residual, C().published_residual(r))
        r2 = dict(r, contributions=dict(p=0.001), residual=0.0)
        self.assertEqual(P.reconciliation_check(r2)[0],
                         C().reconciliation_passes(r2))

    def test_uncertainty_reason_is_displayed(self):
        from workspace.ui import aasc_dashboard_page as P
        cell = P.uncertainty_note(dict(standard_error=None, reason='numerical_failure: x'))
        self.assertIn('numerical_failure', cell)


class TestR06RealEngineCrn(_Shared):
    """Added with the correction: a real-engine CRN study through the corrected arithmetic
    agrees with exact rational statistics of its own returned vectors."""

    def test_crn_matches_exact_statistics(self):
        out = C().crn_variance_study(self.ref, self.jr, self.dl, self.b, self.cv, self.spec, [],
                                     self.s, coalition=['persistence:phi'],
                                     independent_seed=self.jr.record['seed'] + 1,
                                     acknowledge_sensitivity_counterfactual=True)
        for name, m in out['metrics'].items():
            v = m['vectors']
            d = [Fraction(x) - Fraction(y) for x, y in zip(v['alternative'], v['reference'])]
            with self.subTest(metric=name):
                self.assertLessEqual(abs(m['mean_difference_shared'] - float(sum(d) / len(d))),
                                     1e-15 * max(1.0, abs(float(sum(d) / len(d)))))
                want = exact_se(d)
                if want:
                    self.assertLessEqual(rel(m['paired_standard_error'], want), 1e-12)


# ================================================================== R07 authority and status
def refused_fixture():
    edits = [dict(scenario_id='bear', driver_id='working_capital_pct_incremental_revenue',
                  period_index=t, value=0.9) for t in range(1, H + 1)]
    led, a, dl, run = make(drivers=('revenue_growth', 'working_capital_pct_incremental_revenue'),
                           matrix=[[1.0, 0.0], [0.0, 1.0]], n=60, edits=edits)
    cv = contract(tl())
    rec = evaluate(run, dl, baseline(a), cv, SETTINGS)
    return led, a, dl, run, cv, rec


class TestR07IncompleteReference(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.led, cls.a, cls.dl, cls.jr, cls.cv, cls.ref = refused_fixture()
        cls.b = baseline(cls.a)

    def test_the_fixture_is_a_current_issued_refused_paths_evaluation(self):
        self.assertEqual(self.ref.results['status'], 'refused_paths')
        st = self.ref.status(self.jr, self.dl, self.b, self.cv, SETTINGS)
        self.assertEqual(st['status'], 'current')

    def test_attribution_refused_before_any_work(self):
        spec = C().counterfactual_spec(self.jr, self.dl, 'Ana', 'r07', persistence_phi=0.6)
        boom = AssertionError('work started')
        with mock.patch.object(C(), '_gate_generator', side_effect=boom), \
                mock.patch.object(C(), '_evaluate_coalition', side_effect=boom):
            with self.assertRaises(AascCreditError) as cm:
                C().attribute_comprehensive(self.ref, self.jr, self.dl, self.b, self.cv, spec,
                                            [], SETTINGS,
                                            acknowledge_sensitivity_counterfactual=True)
        self.assertIn('complete', str(cm.exception))

    def test_crn_refused_before_any_work(self):
        spec = C().counterfactual_spec(self.jr, self.dl, 'Ana', 'r07', persistence_phi=0.6)
        boom = AssertionError('work started')
        with mock.patch.object(C(), '_evaluate_coalition', side_effect=boom), \
                mock.patch.object(C(), '_vectors', side_effect=boom):
            with self.assertRaises(AascCreditError) as cm:
                C().crn_variance_study(self.ref, self.jr, self.dl, self.b, self.cv, spec, [],
                                       SETTINGS, coalition=['persistence:phi'],
                                       independent_seed=self.jr.record['seed'] + 1,
                                       acknowledge_sensitivity_counterfactual=True)
        self.assertIn('complete', str(cm.exception))


class TestR07GroupStatus(_Shared):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.g = C().financing_group('f1', 'spread', [SPREAD], 'Ana', 'review')
        cls.att = C().attribute_comprehensive(cls.ref, cls.jr, cls.dl, cls.b, cls.cv, cls.spec,
                                              [cls.g], cls.s,
                                              acknowledge_sensitivity_counterfactual=True)

    def status(self, groups):
        return C().attribution_status(self.att, self.ref, self.jr, self.dl, self.b, self.cv,
                                      self.s, self.spec, groups)

    def variant(self, **kw):
        c = self.g.changes[0]
        d = dict(operation=c.operation, facility_id=c.facility_id, field=c.field,
                 value=c.value, reason=c.reason, requested_by=c.requested_by)
        d.update(kw)
        return [ChangeGroup(id='f1', changes=(ChangeRequest(**d),), label=self.g.label,
                            documentation=self.g.documentation)]

    def test_unchanged_group_is_current(self):
        self.assertEqual(self.status([self.g])['status'], 'current')
        self.assertEqual(self.status(self.variant())['status'], 'current')

    def test_out_of_scope_variants_are_not_current(self):
        for kw in (dict(payload=dict(x=1)), dict(context='amendment', effective_year=2),
                   dict(covenant_id='c1'), dict(dependency_id='d1'), dict(effective_year=1)):
            with self.subTest(**{k: str(v) for k, v in kw.items()}):
                st = self.status(self.variant(**kw))
                self.assertNotEqual(st['status'], 'current', st)
                self.assertTrue(any('financing' in r for r in st['reasons']), st)

    def test_non_group_live_inputs_are_not_current(self):
        for bad in ([dict(id='f1')], 'f1', [ChangeGroup(id='f1', changes=[], label='x')]):
            with self.subTest(bad=repr(bad)[:40]):
                self.assertNotEqual(self.status(bad)['status'], 'current')

    def test_legitimate_multi_edit_group(self):
        g2 = ChangeGroup(id='both', changes=(req(SPREAD), req(AMORT)), label='both',
                         documentation='negotiated together')
        att = C().attribute_comprehensive(self.ref, self.jr, self.dl, self.b, self.cv,
                                          self.spec, [g2], self.s,
                                          acknowledge_sensitivity_counterfactual=True)
        same = ChangeGroup(id='both', changes=(req(SPREAD), req(AMORT)), label='both',
                           documentation='negotiated together')
        st = C().attribution_status(att, self.ref, self.jr, self.dl, self.b, self.cv, self.s,
                                    self.spec, [same])
        self.assertEqual(st['status'], 'current')


def same_count_other_history(led):
    """An AnchorLedger over the same forecast with the same number of events but different
    contents (another rationale)."""
    a2 = AnchorLedger(led)
    for d in ('revenue_growth', 'ebitda_margin', 'reference_rate'):
        for p in range(1, H + 1):
            pct, sp = SPECS[d]
            a2.set(d, p, pct, 'Ana', 'a different rationale', 'approved', spec=sp)
    return a2


class TestR07LedgerIdentity(_Fresh):
    def setUp(self):
        super().setUp()
        from credit_engine.aasc.contractual.baseline import evaluation_manifest
        self.ctx = C()._prepare(self.ref, self.jr, self.dl, self.b, self.cv, self.spec, [],
                                self.s, True, C().MAX_PATH_EVALUATIONS)
        self.m, _ = evaluation_manifest(self.jr, self.dl, copy.deepcopy(self.b), self.cv,
                                        self.ctx['settings'], False)

    def both(self):
        m, B, fin = (copy.deepcopy(self.m), copy.deepcopy(self.m['baseline']),
                     copy.deepcopy(self.m['financing']))
        out = []
        for f in (lambda: _emod().publication_problems(self.jr, self.dl, m, self.cv, False, B,
                                                       fin),
                  lambda: C()._publication_guard(self.ctx, m, self.cv, False, B, fin)):
            try:
                f()
                out.append('ok')
            except AascCreditError:
                out.append('refused')
        return out

    def test_same_count_different_history_is_distinguished(self):
        a2 = same_count_other_history(self.led)
        self.assertEqual(a2.event_count(), self.a.event_count())
        self.assertNotEqual(a2.fingerprint(), self.a.fingerprint())
        t1 = C()._ledger_token(self.jr, self.dl)
        self.dl.anchors = a2
        try:
            self.assertNotEqual(C()._ledger_token(self.jr, self.dl), t1)
        finally:
            self.dl.anchors = self.a

    def test_rebinding_the_anchor_ledger_refuses_both(self):
        self.dl.anchors = same_count_other_history(self.led)
        self.assertEqual(self.both(), ['refused', 'refused'])

    def test_rebinding_the_forecast_ledger_refuses_both(self):
        led2, _, _, _ = make(n=6, edits=[dict(scenario_id='base', driver_id='tax_da_pct',
                                                period_index=2, value=0.06)])
        self.a.forecast = led2
        self.assertEqual(self.both(), ['refused', 'refused'])

    def test_unchanged_still_passes_both(self):
        self.assertEqual(self.both(), ['ok', 'ok'])


# ================================================================== R08 typed refusals
class TestR08OversizedNumbers(unittest.TestCase):
    def test_helpers_do_not_raise(self):
        p = C().matrix_input_problems([[1, HUGE], [HUGE, 1]], ['a', 'b'])
        self.assertTrue(p and all('float range' in x or 'finite' in x for x in p), p)
        self.assertTrue(C().persistence_input_problems(HUGE))
        self.assertTrue(C().persistence_input_problems(-HUGE))


class TestR08SpecInputs(_Small, unittest.TestCase):
    N = 24

    def refused(self, **kw):
        with self.assertRaises(AascCreditError) as cm:
            C().counterfactual_spec(self.jr, self.dl, 'Ana', 'r08', **kw)
        return str(cm.exception)

    def test_oversized_integers(self):
        self.assertIn('matrix', self.refused(matrix=[[1, HUGE, 0], [HUGE, 1, 0], [0, 0, 1]]))
        self.assertIn('persistence', self.refused(persistence_phi=HUGE))
        good = self.wider('revenue_growth')
        one = next(iter(good))
        bad = dict(good, **{one: dict(good[one], percentiles=dict(bear=HUGE, base=0.5,
                                                                  bull=0.75))})
        self.assertIn('marginal', self.refused(marginals=dict(revenue_growth=bad)))

    def nested(self, **spec_changes):
        good = self.wider('revenue_growth')
        bad = {t: dict(e, spec=dict(e['spec'], **spec_changes)) for t, e in good.items()}
        return self.refused(marginals=dict(revenue_growth=bad))

    def test_malformed_nested_calibration_specs(self):
        sup = self.wider('revenue_growth')
        sup = next(iter(sup.values()))['spec']['support']
        cases = [dict(method=[]), dict(method={}), dict(method=None), dict(method=7),
                 dict(kernel={}), dict(kernel=[]), dict(nu=HUGE), dict(nu='3'),
                 dict(method_version=[]), dict(interpretation=[]),
                 dict(parameter_sources=[]), dict(parameter_sources={'a': []}),
                 dict(stress={}), dict(stress=[dict(label='x', value=HUGE)]),
                 dict(support=[]), dict(support=dict(sup, kind=[])),
                 dict(support=dict(sup, kind={})), dict(support=dict(sup, lower=HUGE)),
                 dict(support=dict(sup, upper='1')), dict(support=dict(sup, basis=[]))]
        for c in cases:
            with self.subTest(case=repr(c)[:60]):
                self.assertIn('marginal', self.nested(**c))


class TestR08ChangeRequests(_Small, unittest.TestCase):
    N = 24

    def refused_before_work(self, changes):
        spec = self.spec(persistence_phi=0.6)
        boom = AssertionError('coalition work started')
        g = [ChangeGroup(id='g', changes=changes, label='malformed')]
        with mock.patch.object(C(), '_gate_generator', side_effect=boom), \
                mock.patch.object(C(), '_evaluate_coalition', side_effect=boom):
            with self.assertRaises(AascCreditError):
                self.attribute(spec, g)

    def test_malformed_change_request_fields(self):
        cases = {
            'unhashable field': req(SPREAD, field=[]),
            'dict field': req(SPREAD, field={}),
            'oversized value': req(dict(SPREAD, value=HUGE)),
            'oversized negative value': req(dict(SPREAD, value=-HUGE)),
            'oversized maturity': req(dict(facility_id='first_lien_tl', field='maturity_year',
                                           value=HUGE)),
            'unhashable facility': req(dict(SPREAD, facility_id=[])),
            'unhashable operation': req(SPREAD, operation=[]),
            'list context': req(SPREAD, context=[]),
            'string effective year': req(SPREAD, effective_year='1'),
            'numeric reason': req(SPREAD, reason=5),
            'list requester': req(SPREAD, requested_by=['Ana']),
        }
        for name, c in cases.items():
            with self.subTest(case=name):
                self.refused_before_work((c,))

    def test_in_range_absurd_maturity_keeps_the_contract_refusal(self):
        """Added with the correction (preservation): an in-range whole-number maturity passes
        the type boundary and is refused, as before, by the contract validation as an
        infeasible coalition with its reason (no crash, no Shapley values)."""
        g = C().financing_group('f', 'm', [dict(facility_id='first_lien_tl',
                                               field='maturity_year', value=10 ** 300)],
                                'Ana', 'r')
        att = self.attribute(self.spec(persistence_phi=0.6), [g])
        self.assertIsNone(att['shapley'])
        self.assertTrue(any('invalid contract' in (c.get('reason') or '')
                            for c in att['coalitions']))

    def test_helper_with_oversized_value(self):
        with self.assertRaises(AascCreditError):
            C().financing_group('f', 'x', [dict(SPREAD, value=HUGE)], 'Ana', 'r')
        with self.assertRaises(AascCreditError):
            C().financing_group('f', 'x', [dict(SPREAD, field=[])], 'Ana', 'r')

    def test_scope_problems_never_raise(self):
        for c in (req(SPREAD, field=[]), req(dict(SPREAD, value=HUGE)),
                  req(dict(SPREAD, facility_id={}))):
            with self.subTest(c=repr(c)[:60]):
                p = C().financing_scope_problems([ChangeGroup(id='g', changes=(c,), label='x')],
                                                 shipped_contract())
                self.assertTrue(p)


if __name__ == '__main__':
    unittest.main()
