"""AASC Tranche V-B independent review corrections AASC-VB-R01..R05 (review comment 8017470168 on
fea520c). Reproduction tests written BEFORE the corrections; the reviewed-head results are recorded
in docs/screenshots/aasc_t5b_review/tests_before_corrections.txt.

Real engine where practical. Where a case cannot be reached through the real engine with the
Tranche IV fixture (its horizon is 5 years, so even a discount rate next to -1 gives lender NPVs of
at most ~1e95, below the ~1e154 where squaring overflows), the per-path coalition values are the
review's own NPVs computed by the REAL lender npv, fed through the real aggregation code, and the
expected numbers come from exact rational arithmetic (fractions.Fraction), not from the code under
test.
"""
import copy
import json
import math
import unittest
from fractions import Fraction
from unittest import mock

from credit_engine.aasc.contractual import AascCreditError, evaluate
from credit_engine.comparison.attribution import ChangeGroup
from credit_engine.contracts.changes import ChangeRequest
from tests.test_aasc_t4_credit import SETTINGS, baseline, make, shipped_contract
from tests.test_aasc_t5b_attribution import AMORT, R1, SPREAD, C, _Small

E_MODULE = 'credit_engine.aasc.contractual.evaluate'
R_NEAR_MINUS_ONE = math.nextafter(-1.0, 0.0)


def _emod():
    import importlib
    return importlib.import_module(E_MODULE)


def review_npvs():
    """The two finite NPVs of the review (real lender npv at the smallest permitted rate)."""
    from credit_engine.aasc.contractual.lender import npv
    a = npv([-100.0] + [0.0] * 9 + [50.0], R_NEAR_MINUS_ONE)
    b = npv([-100.0] + [0.0] * 9 + [100.0], R_NEAR_MINUS_ONE)
    return a, b


def exact_mean_se(xs):
    """Exact (rational) mean and sample-variance-based standard error of the mean, as floats."""
    n = len(xs)
    fx = [Fraction(x) for x in xs]
    m = sum(fx) / n
    var = sum((x - m) ** 2 for x in fx) / (n - 1)
    se = math.sqrt(var / n) if var < Fraction(10) ** 300 else \
        math.sqrt(float(var / n / Fraction(10) ** 300)) * 1e150
    return float(m), se


def no_nan_json(obj):
    return json.dumps(obj, allow_nan=False)


def rel(a, b):
    return abs(a - b) / max(abs(b), 1e-300)


# ================================================================== R01 numerical stability
class TestR01Uncertainty(unittest.TestCase):
    def test_review_example_does_not_overflow(self):
        a, b = review_npvs()
        self.assertAlmostEqual(a / 1.7573882009933742e161, 1.0, places=14)
        u = C().uncertainty([a, b], 1.96)
        m, se = exact_mean_se([a, b])
        self.assertLess(rel(u['estimate'], m), 1e-14)
        self.assertLess(rel(u['standard_error'], abs(b - a) / 2.0), 1e-14)
        self.assertLess(rel(u['standard_error'], se), 1e-14)
        self.assertTrue(math.isfinite(u['lower']) and math.isfinite(u['upper']))
        no_nan_json(u)

    def test_ordinary_values_are_bit_identical_to_the_direct_formula(self):
        xs = [0.1, 0.25, -0.05, 0.4, 0.33]
        u = C().uncertainty(xs, 1.96)
        n = len(xs)
        m = math.fsum(xs) / n
        se = math.sqrt(math.fsum((x - m) ** 2 for x in xs) / (n - 1) / n)
        self.assertEqual(u['estimate'], m)
        self.assertEqual(u['standard_error'], se)
        self.assertEqual(u['lower'], m - 1.96 * se)

    def test_unrepresentable_interval_is_reported_not_raised(self):
        big = 1.7e308
        u = C().uncertainty([big, -big], 1.96)
        no_nan_json(u)
        self.assertEqual(u['estimate'], 0.0)
        self.assertIsNone(u['lower'])
        self.assertIsNone(u['upper'])
        self.assertIn('not representable', u['reason'])
        u2 = C().uncertainty([1.0, float('inf')], 1.96)
        no_nan_json(u2)
        self.assertIsNone(u2['estimate'])
        self.assertIn('not finite', u2['reason'])


def _ident(coalition, ref_id=None):
    return dict(coalition=coalition, route='stub', status='feasible', reason=None,
                evaluation_id=ref_id)


class _Stubbed(_Small):
    """Coalition values supplied per (coalition, path); the real aggregation, gates and
    publication run unchanged."""

    def stub(self, npv_of, n=None):
        n = n or self.jr.n
        ref_id = self.ref.evaluation_id
        real = C()._evaluate_coalition

        def fake(ctx, sub, seed=None):
            ids = [ctx['players'][i] for i in sub]
            if seed is not None:
                return real(ctx, sub, seed)
            vec = dict(horizon_default_frequency=[0.0] * n,
                       borrower_expected_loss=[0.1 * (1 + len(sub))] * n,
                       lender_expected_loss=[0.2 + 0.01 * i + 0.05 * len(sub) for i in range(n)],
                       lender_expected_npv=[npv_of(tuple(sub), i) for i in range(n)],
                       npv_reason=None)
            return dict(status='feasible', vectors=vec, returns={},
                        ident=_ident(ids, ref_id if not sub else None))
        return mock.patch.object(C(), '_evaluate_coalition', side_effect=fake)


class TestR01Attribution(_Stubbed, unittest.TestCase):
    def test_high_magnitude_npv_attribution_matches_exact_arithmetic(self):
        a, b = review_npvs()
        spec = self.spec(persistence_phi=0.6, matrix=R1)            # 2 operating players
        table = {(): a, (0,): b, (1,): 1.5 * a, (0, 1): 2.0 * b}

        def npv_of(sub, i):
            return table[sub] * (1.0 + i / 1000.0)
        with self.stub(npv_of):
            att = self.attribute(spec)
        no_nan_json(att)
        self.assertEqual(att['status'], 'complete')
        r = att['shapley']['lender_expected_npv']
        n = self.jr.n
        for k, pid in enumerate(['dependence:matrix', 'persistence:phi']):
            other = 1 - k
            ex = []
            for i in range(n):
                v = {s: Fraction(npv_of(s, i)) for s in table}
                with_k = tuple(sorted((k,)))
                both = (0, 1)
                ex.append(Fraction(1, 2) * (v[with_k] - v[()]) +
                          Fraction(1, 2) * (v[both] - v[(other,)]))
            exact = sum(ex) / n
            self.assertLess(rel(r['contributions'][pid], float(exact)), 1e-12)
            m, se = exact_mean_se([float(x) for x in ex])
            self.assertLess(rel(r['uncertainty'][pid]['standard_error'], se), 1e-9)
        self.assertLessEqual(abs(r['residual']), 1e-9 * abs(r['total_change']))
        for m_ in ('lender_expected_loss', 'borrower_expected_loss'):
            self.assertEqual(att['shapley'][m_]['exact'], True)

    def test_unrepresentable_npv_metric_is_unavailable_and_credit_metrics_kept(self):
        big = 1.7e308
        spec = self.spec(persistence_phi=0.6, matrix=R1)
        table = {(): -big, (0,): 0.0, (1,): 0.0, (0, 1): big}
        with self.stub(lambda s, i: table[s]):
            att = self.attribute(spec)
        no_nan_json(att)
        self.assertEqual(att['status'], 'complete')
        npv = att['shapley']['lender_expected_npv']
        self.assertIsNone(npv['value'])
        self.assertIn('not representable', npv['reason'])
        self.assertTrue(att['shapley']['lender_expected_loss']['exact'])

    def test_aggregate_reconciliation_is_checked_before_publication(self):
        spec = self.spec(persistence_phi=0.6)
        real = C().shapley

        def biased(K, per_sub, *a, **kw):
            out = real(K, per_sub, *a, **kw)
            out['phi'][0] = [x + 1e-3 for x in out['phi'][0]]     # per-path check bypassed
            return out
        with mock.patch.object(C(), 'shapley', side_effect=biased):
            with self.assertRaises(AascCreditError) as cm:
                self.attribute(spec)
        self.assertIn('reconciliation', str(cm.exception))


class TestR01Crn(_Stubbed, unittest.TestCase):
    def test_crn_with_high_magnitude_values_matches_exact_arithmetic(self):
        a, b = review_npvs()
        spec = self.spec(persistence_phi=0.6)
        n = self.jr.n
        shared = [a * (1 + i / 997.0) for i in range(n)]
        indep = [b * (1 + i / 991.0) for i in range(n)]
        real = C()._evaluate_coalition

        def fake(ctx, sub, seed=None):
            r = real(ctx, sub, seed)
            if r['status'] == 'feasible':
                r['vectors']['lender_expected_npv'] = shared if seed is None else indep
            return r
        with mock.patch.object(C(), '_evaluate_coalition', side_effect=fake):
            out = C().crn_variance_study(self.ref, self.jr, self.dl, self.b, self.cv, spec, [],
                                         SETTINGS, coalition=['persistence:phi'],
                                         independent_seed=self.jr.record['seed'] + 1,
                                         acknowledge_sensitivity_counterfactual=True)
        no_nan_json({k: v for k, v in out.items() if k != 'metrics'})
        m = out['metrics']['lender_expected_npv']
        refv = m['vectors']['reference']
        d = [x - y for x, y in zip(shared, refv)]
        _, paired = exact_mean_se(d)
        _, se_i = exact_mean_se(indep)
        _, se_r = exact_mean_se(refv)
        self.assertLess(rel(m['paired_standard_error'], paired), 1e-9)
        self.assertLess(rel(m['independent_standard_error'], math.hypot(se_i, se_r)), 1e-9)


class TestR01RealEngineHighMagnitude(unittest.TestCase):
    """Real engine at the smallest permitted discount rate: NPVs ~1e80 (5-year horizon)."""

    @classmethod
    def setUpClass(cls):
        cls.led, cls.a, cls.dl, cls.jr = make(n=30)
        cls.b, cls.cv = baseline(cls.a), shipped_contract()
        cls.s = dict(SETTINGS, discount_rate=R_NEAR_MINUS_ONE)
        cls.ref = evaluate(cls.jr, cls.dl, cls.b, cls.cv, cls.s)

    def test_attribution_and_crn_are_finite_and_reconcile(self):
        spec = C().counterfactual_spec(self.jr, self.dl, 'Ana', 'high magnitude',
                                       persistence_phi=0.6)
        att = C().attribute_comprehensive(self.ref, self.jr, self.dl, self.b, self.cv, spec, [],
                                          self.s, acknowledge_sensitivity_counterfactual=True)
        no_nan_json(att)
        self.assertEqual(att['status'], 'complete')
        r = att['shapley']['lender_expected_npv']
        if r.get('value', 0) is not None:
            from credit_engine.aasc.contractual.lender import npv
            per = [npv(p['lender']['flows'], R_NEAR_MINUS_ONE) for p in self.ref.paths]
            self.assertEqual(r['reference_value'], math.fsum(per) / len(per))
            self.assertGreater(abs(r['reference_value']), 1e60)
            self.assertLessEqual(abs(r['residual']), 1e-9 * max(1.0, abs(r['total_change'])))
        out = C().crn_variance_study(self.ref, self.jr, self.dl, self.b, self.cv, spec, [],
                                     self.s, coalition=['persistence:phi'],
                                     independent_seed=self.jr.record['seed'] + 1,
                                     acknowledge_sensitivity_counterfactual=True)
        for m in out['metrics'].values():
            for k in ('paired_standard_error', 'independent_standard_error'):
                self.assertTrue(m[k] is None or math.isfinite(m[k]))


# ================================================================== R02 ownership / authority
def _fixture(o, n=24):
    o.led, o.a, o.dl, o.jr = make(n=n)
    o.b, o.cv = baseline(o.a), shipped_contract()
    o.s = dict(SETTINGS)
    o.ref = evaluate(o.jr, o.dl, o.b, o.cv, o.s)
    o.spec = C().counterfactual_spec(o.jr, o.dl, 'Ana', 'review', persistence_phi=0.6)


class _Fresh(unittest.TestCase):
    """A fresh fixture per test (the tests withdraw approvals and edit forecasts)."""

    def setUp(self):
        _fixture(self)

    def attribute(self, spec=None, b=None, s=None, groups=()):
        return C().attribute_comprehensive(self.ref, self.jr, self.dl, b or self.b, self.cv,
                                           spec or self.spec, list(groups), s or self.s,
                                           acknowledge_sensitivity_counterfactual=True)

    def after_execute(self, call, action):
        """Patch evaluate.execute: run the real one, then ``action`` after call number ``call``."""
        E = _emod()
        real = E.execute
        count = dict(n=0)

        def wrapped(*a, **kw):
            out = real(*a, **kw)
            count['n'] += 1
            if count['n'] == call:
                action()
            return out
        return mock.patch.object(E, 'execute', side_effect=wrapped)


class TestR02LateAuthorityChanges(_Fresh):
    def test_withdrawal_after_the_final_coalition_refuses_publication(self):
        with self.after_execute(2, lambda: self.dl.withdraw('Ana')):
            with self.assertRaises(AascCreditError):
                self.attribute()

    def test_forecast_edit_after_the_final_coalition_refuses_publication(self):
        def edit():
            self.led.edit([dict(scenario_id='base', driver_id='tax_da_pct', period_index=2,
                                value=0.06)], 'Ana', 'late edit')
        with self.after_execute(2, edit):
            with self.assertRaises(AascCreditError):
                self.attribute()

    def test_withdrawal_during_the_crn_study_refuses_publication(self):
        with self.after_execute(2, lambda: self.dl.withdraw('Ana')):
            with self.assertRaises(AascCreditError):
                C().crn_variance_study(self.ref, self.jr, self.dl, self.b, self.cv, self.spec,
                                       [], self.s, coalition=['persistence:phi'],
                                       independent_seed=self.jr.record['seed'] + 1,
                                       acknowledge_sensitivity_counterfactual=True)

    def test_partial_result_is_also_guarded(self):
        from credit_engine.aasc.contractual import comprehensive as CM
        spec = C().counterfactual_spec(
            self.jr, self.dl, 'Ana', 'extreme', marginals=dict(reference_rate=C().uniform_marginal(
                self.jr, self.dl, 'reference_rate',
                percentiles=dict(bear=0.9, base=0.5, bull=0.499))))
        real = CM._evaluate_coalition

        def late(ctx, sub, seed=None):
            r = real(ctx, sub, seed)
            if sub:
                self.dl.withdraw('Ana')
            return r
        with mock.patch.object(CM, '_evaluate_coalition', side_effect=late):
            with self.assertRaises(AascCreditError):
                self.attribute(spec)

    def test_missing_or_foreign_reference_is_refused(self):
        for bad in (None, json.loads(self.ref.to_json()), 'x'):
            with self.assertRaises(AascCreditError):
                C().attribute_comprehensive(bad, self.jr, self.dl, self.b, self.cv, self.spec, [],
                                            self.s, acknowledge_sensitivity_counterfactual=True)


class _Shared(_Fresh):
    """One fixture per class for tests that never change the ledgers (attributions do not)."""

    @classmethod
    def setUpClass(cls):
        _fixture(cls)

    def setUp(self):
        pass


class TestR02Ownership(_Shared):
    def test_spec_mutation_during_the_run_has_no_effect(self):
        clean = self.attribute(copy.deepcopy(self.spec))
        doc = copy.deepcopy(self.spec)

        def mutate():
            doc['persistence_phi'] = 0.95                 # fingerprint left unchanged
        with self.after_execute(1, mutate):
            got = self.attribute(doc)
        self.assertEqual(got['basis']['alternative_persistence_phi'], 0.6)
        self.assertEqual(got['shapley'], clean['shapley'])

    def test_settings_mutation_during_the_run_has_no_effect(self):
        clean = self.attribute()
        s = copy.deepcopy(self.s)
        with self.after_execute(1, lambda: s.__setitem__('discount_rate', 0.2)):
            got = self.attribute(s=s)
        self.assertEqual(got['shapley'], clean['shapley'])

    def test_baseline_mutation_during_the_run_has_no_effect(self):
        clean = self.attribute()
        b = copy.deepcopy(self.b)

        def mutate():
            b['recovery']['multiple'] = 1.0
            b['company']['opening_cash'] = 0.0
        with self.after_execute(1, mutate):
            got = self.attribute(b=b)
        self.assertEqual(got['shapley'], clean['shapley'])

    def test_unchanged_basis_reproduces_exactly_and_is_current(self):
        a1, a2 = self.attribute(), self.attribute()
        self.assertEqual(a1, a2)
        st = C().attribution_status(a1, self.ref, self.jr, self.dl, self.b, self.cv, self.s,
                                    self.spec, [])
        self.assertEqual(st, dict(status='current', reasons=[]))


class TestR02StatusIntegrity(_Shared):
    def status(self, att, doc=None):
        return C().attribution_status(att, self.ref, self.jr, self.dl, self.b, self.cv, self.s,
                                      self.spec if doc is None else doc, [])

    def test_forged_copied_spec_fingerprint_is_not_current(self):
        att = self.attribute()
        doc = copy.deepcopy(self.spec)
        doc['persistence_phi'] = 0.95                     # keeps the old fingerprint string
        st = self.status(att, doc)
        self.assertNotEqual(st['status'], 'current')
        self.assertTrue(any('specification' in r for r in st['reasons']), st)

    def test_edited_artifact_cannot_stay_current(self):
        att = self.attribute()
        bad = copy.deepcopy(att)
        c = bad['shapley']['lender_expected_loss']['contributions']
        c['persistence:phi'] += 1.0
        st = self.status(bad)
        self.assertNotEqual(st['status'], 'current')
        self.assertTrue(any('altered' in r for r in st['reasons']), st)

    def test_re_hashed_forged_artifact_is_not_issued(self):
        from credit_engine.contracts.hashing import canonical_json, sha256
        att = self.attribute()
        bad = copy.deepcopy(att)
        bad['shapley']['lender_expected_loss']['contributions']['persistence:phi'] += 1.0
        integ = bad.get('integrity') or {}
        body = {k: v for k, v in bad.items() if k != 'integrity'}
        bad['integrity'] = dict(integ, digest=sha256(canonical_json(body)))
        st = self.status(bad)
        self.assertNotEqual(st['status'], 'current')
        self.assertTrue(any('issued' in r for r in st['reasons']), st)

    def test_artifact_spec_copy_must_match_its_fingerprint(self):
        att = self.attribute()
        bad = copy.deepcopy(att)
        bad['counterfactual_spec']['persistence_phi'] = 0.95
        self.assertNotEqual(self.status(bad, bad['counterfactual_spec'])['status'], 'current')


class TestR02PublicationGuardEquivalence(_Fresh):
    """Added with the correction (not a reproduction): the counterfactual post-execution guard
    refuses exactly when the verbatim Tranche IV guard (evaluate.publication_problems) refuses."""

    def setUp(self):
        super().setUp()
        from credit_engine.aasc.contractual.baseline import evaluation_manifest
        self.ctx = C()._prepare(self.ref, self.jr, self.dl, self.b, self.cv, self.spec, [],
                                self.s, True, C().MAX_PATH_EVALUATIONS)
        self.m, _ = evaluation_manifest(self.jr, self.dl, copy.deepcopy(self.b), self.cv,
                                        self.ctx['settings'], False)

    def both(self, m, B, fin, version=None):
        v = version or self.cv
        out = []
        for f in (lambda: _emod().publication_problems(self.jr, self.dl, m, v, False, B, fin),
                  lambda: C()._publication_guard(self.ctx, m, v, False, B, fin)):
            try:
                f()
                out.append('ok')
            except AascCreditError:
                out.append('refused')
        return out

    def parts(self):
        return copy.deepcopy(self.m), copy.deepcopy(self.m['baseline']), \
            copy.deepcopy(self.m['financing'])

    def test_unchanged_passes_both(self):
        self.assertEqual(self.both(*self.parts()), ['ok', 'ok'])

    def test_each_publication_condition_refuses_both(self):
        from credit_engine.aasc.contractual.terms import edit_contract
        m, B, fin = self.parts()
        B['recovery']['multiple'] = 1.0
        self.assertEqual(self.both(m, B, fin), ['refused', 'refused'])
        m, B, fin = self.parts()
        m['label'] = 'changed'
        self.assertEqual(self.both(m, B, fin), ['refused', 'refused'])
        m, B, fin = self.parts()
        fin['facilities'][0]['cash_spread'] = 0.5
        self.assertEqual(self.both(m, B, fin), ['refused', 'refused'])
        other, _ = edit_contract(self.cv, [SPREAD], 'Ana', 'other version')
        self.assertEqual(self.both(*self.parts(), version=other), ['refused', 'refused'])

    def test_ledger_changes_refuse_both(self):
        self.led.edit([dict(scenario_id='base', driver_id='tax_da_pct', period_index=2,
                            value=0.06)], 'Ana', 'edit')
        self.assertEqual(self.both(*self.parts()), ['refused', 'refused'])

    def test_withdrawal_refuses_both(self):
        self.dl.withdraw('Ana')
        self.assertEqual(self.both(*self.parts()), ['refused', 'refused'])


# ================================================================== R03 malformed inputs
class TestR03MalformedSpec(_Small, unittest.TestCase):
    N = 24

    def refused(self, **kw):
        with self.assertRaises(AascCreditError) as cm:
            C().counterfactual_spec(self.jr, self.dl, 'Ana', 'malformed', **kw)
        return str(cm.exception)

    def test_malformed_matrices_get_typed_refusals(self):
        good = [[1.0, 0.8, -0.2], [0.8, 1.0, -0.1], [-0.2, -0.1, 1.0]]
        cases = [1, 'x', True, {'a': 1}, [], [[]], [1, 2, 3], [[1.0, 0.8], [0.8, 1.0]],
                 [[1.0, '0.8', -0.2], [0.8, 1.0, -0.1], [-0.2, -0.1, 1.0]],
                 [[True, 0.8, -0.2], [0.8, 1.0, -0.1], [-0.2, -0.1, 1.0]],
                 [[1.0, float('nan'), -0.2], [0.8, 1.0, -0.1], [-0.2, -0.1, 1.0]],
                 [[1.0, None, -0.2], [0.8, 1.0, -0.1], [-0.2, -0.1, 1.0]],
                 [good[0], good[1], 'row']]
        for m in cases:
            with self.subTest(matrix=repr(m)):
                self.assertIn('matrix', self.refused(matrix=m))

    def test_numeric_strings_and_booleans_are_not_coerced(self):
        msg = self.refused(matrix=[[1, '0.8', -0.2], [0.8, 1, -0.1], [-0.2, -0.1, 1]])
        self.assertIn('real number', msg)
        self.assertIn('persistence', self.refused(persistence_phi='0.5'))
        self.assertIn('persistence', self.refused(persistence_phi=True))

    def test_malformed_persistence(self):
        for phi in ('0.5', True, [0.5], {'phi': 0.5}, float('nan'), float('inf'), 1.0, -0.1):
            with self.subTest(phi=repr(phi)):
                self.assertIn('persistence', self.refused(persistence_phi=phi))

    def test_malformed_marginals(self):
        good = self.wider('revenue_growth')
        one = next(iter(good))
        cases = [5, 'revenue_growth', ['revenue_growth'], {'revenue_growth': 5},
                 {'revenue_growth': {one: 5}}, {'revenue_growth': dict(good, **{one: 'x'})},
                 {'revenue_growth': dict(good, **{one: dict(good[one], percentiles='wide')})},
                 {'revenue_growth': dict(good, **{one: dict(good[one], spec=7)})},
                 {'revenue_growth': dict(good, **{one: dict(
                     good[one], percentiles=dict(bear='0.25', base=0.5, bull=0.75))})},
                 {'revenue_growth': dict(good, **{one: dict(
                     good[one], percentiles=dict(bear=True, base=0.5, bull=0.75))})},
                 {7: good}]
        for m in cases:
            with self.subTest(marginals=repr(m)[:80]):
                self.assertIn('marginal', self.refused(marginals=m))

    def test_malformed_documents_passed_directly(self):
        doc = copy.deepcopy(self.spec(persistence_phi=0.6))
        for k, v in (('marginals', 5), ('matrix', 1), ('persistence_phi', '0.6')):
            bad = dict(doc, **{k: v})
            bad['fingerprint'] = C().spec_fingerprint(bad)
            with self.subTest(field=k):
                with self.assertRaises(AascCreditError):
                    C().attribute_comprehensive(self.ref, self.jr, self.dl, self.b, self.cv, bad,
                                                [], SETTINGS,
                                                acknowledge_sensitivity_counterfactual=True)


class TestR03OptionalRates(unittest.TestCase):
    def test_omitted_discount_and_hurdle_rates_keep_credit_attribution(self):
        led, a, dl, jr = make(n=24)
        b, cv = baseline(a), shipped_contract()
        s = dict(terminal_claims='book_value_at_horizon')
        ref = evaluate(jr, dl, b, cv, s)
        spec = C().counterfactual_spec(jr, dl, 'Ana', 'no rates', persistence_phi=0.6)
        att = C().attribute_comprehensive(ref, jr, dl, b, cv, spec, [], s,
                                          acknowledge_sensitivity_counterfactual=True)
        self.assertEqual(att['status'], 'complete')
        self.assertTrue(att['shapley']['lender_expected_loss']['exact'])
        npv = att['shapley']['lender_expected_npv']
        self.assertIsNone(npv['value'])
        self.assertIn('not requested', npv['reason'])


# ================================================================== R04 financing scope
def req(edit, **kw):
    d = dict(operation='set_facility_term', facility_id=edit['facility_id'], field=edit['field'],
             value=edit['value'], reason='review', requested_by='Ana')
    d.update(kw)
    return ChangeRequest(**d)


class TestR04FinancingScope(_Small, unittest.TestCase):
    N = 24

    def refused_before_work(self, groups):
        spec = self.spec(persistence_phi=0.6)
        boom = AssertionError('coalition work started')
        with mock.patch.object(C(), '_gate_generator', side_effect=boom), \
                mock.patch.object(C(), '_evaluate_coalition', side_effect=boom):
            with self.assertRaises(AascCreditError) as cm:
                self.attribute(spec, groups)
        return str(cm.exception)

    def test_generic_groups_outside_the_five_fields_are_refused(self):
        cases = {
            'unsupported field': req(dict(facility_id='first_lien_tl', field='opening_principal',
                                          value=50.0)),
            'pik field': req(dict(facility_id='first_lien_tl', field='pik_rate', value=0.02)),
            'other operation': ChangeRequest(operation='set_interest_provision',
                                             facility_id='first_lien_tl', reason='r',
                                             requested_by='Ana',
                                             payload=dict(kind='fixed', rate=0.1)),
            'replace structure': ChangeRequest(operation='replace_structure', reason='r',
                                               requested_by='Ana', payload={}),
            'alternate payload': req(SPREAD, payload=dict(x=1)),
            'covenant id': req(SPREAD, covenant_id='c1'),
            'dependency id': req(SPREAD, dependency_id='d1'),
            'string value': req(dict(SPREAD, value='0.06')),
            'boolean value': req(dict(SPREAD, value=True)),
            'non-integer maturity': req(dict(facility_id='first_lien_tl', field='maturity_year',
                                             value=6.5)),
            'unknown facility': req(dict(SPREAD, facility_id='nope')),
            'no reason': req(SPREAD, reason=''),
            'no requester': req(SPREAD, requested_by=' '),
        }
        for name, c in cases.items():
            with self.subTest(case=name):
                self.refused_before_work([ChangeGroup(id='g', changes=(c,), label=name)])

    def test_non_change_request_payloads_are_refused(self):
        self.refused_before_work([ChangeGroup(id='g', changes=(dict(SPREAD),), label='dict')])
        self.refused_before_work([ChangeGroup(id='g', changes=[req(SPREAD)], label='list')])
        self.refused_before_work([dict(id='g', changes=[SPREAD])])

    def test_helper_requires_provenance(self):
        with self.assertRaises(AascCreditError):
            C().financing_group('f', 'x', [SPREAD], '', 'reason')
        with self.assertRaises(AascCreditError):
            C().financing_group('f', 'x', [SPREAD], 'Ana', '  ')

    def test_valid_generic_multi_edit_group_is_accepted(self):
        g = ChangeGroup(id='both', changes=(req(SPREAD), req(AMORT)), label='spread and amort',
                        documentation='negotiated together')
        att = self.attribute(self.spec(persistence_phi=0.6), [g])
        self.assertEqual(att['status'], 'complete')
        self.assertEqual([p['id'] for p in att['players']],
                         ['persistence:phi', 'financing:both'])


if __name__ == '__main__':
    unittest.main()
