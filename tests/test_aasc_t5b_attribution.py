"""AASC Tranche V-B: comprehensive operating, dependence and financing attribution.
Written BEFORE the implementation, against docs/AASC_TRANCHE_VB.md (validation plan V1-V16).

Independent references: hand Shapley tables; numpy eigen decompositions for the Bures distance
and an alternative square root; random orthogonal rotations; a hand recomputation of one path from
the seeded innovations; the Tranche IV attribute_structures for financing-only coalitions; hand
standard errors from per-path contributions.
"""
import copy
import json
import math
import random
import unittest
from unittest import mock

import numpy as np

from credit_engine.aasc import dependence as D
from credit_engine.aasc import joint as J
from credit_engine.aasc.contractual import AascCreditError, attribute_structures, evaluate
from tests.test_aasc_t4_credit import SETTINGS, baseline, make, shipped_contract

R0 = [[1.0, 0.5, -0.2], [0.5, 1.0, -0.1], [-0.2, -0.1, 1.0]]
R1 = [[1.0, 0.8, -0.2], [0.8, 1.0, -0.1], [-0.2, -0.1, 1.0]]


def C():
    from credit_engine.aasc.contractual import comprehensive
    return comprehensive


# ------------------------------------------------------------------ V1 / V2 Shapley core
class TestShapleyCore(unittest.TestCase):
    def phi(self, K, table):
        per_sub = {k: [v] for k, v in table.items()}
        return [p[0] for p in C().shapley(K, per_sub)['phi']]

    def test_hand_tables(self):
        self.assertEqual(self.phi(1, {(): 2.0, (0,): 5.0}), [3.0])
        a, b = self.phi(2, {(): 0.0, (0,): 1.0, (1,): 2.0, (0, 1): 6.0})
        self.assertAlmostEqual(a, 2.5, places=14)
        self.assertAlmostEqual(b, 3.5, places=14)
        t3 = {(): 0.0, (0,): 1.0, (1,): 2.0, (2,): 3.0, (0, 1): 4.0, (0, 2): 6.0,
              (1, 2): 5.0, (0, 1, 2): 10.0}
        got = self.phi(3, t3)
        for g, want in zip(got, (17 / 6, 17 / 6, 26 / 6)):
            self.assertAlmostEqual(g, want, places=13)
        self.assertAlmostEqual(sum(got), 10.0, places=13)

    def test_efficiency_symmetry_dummy_additivity_per_path(self):
        rng = random.Random(3)
        K, n = 3, 5
        subs = [tuple(i for i in range(K) if m >> i & 1) for m in range(2 ** K)]
        v1 = {s: [rng.uniform(-1, 1) for _ in range(n)] for s in subs}
        # player 2 is a dummy for v2; players 0 and 1 are symmetric in v2
        v2 = {s: [len(set(s) & {0, 1}) * (i + 1) for i in range(n)] for s in subs}
        r1, r2 = C().shapley(K, v1), C().shapley(K, v2)
        rs = C().shapley(K, {s: [x + y for x, y in zip(v1[s], v2[s])] for s in subs})
        for i in range(n):
            tot = v1[(0, 1, 2)][i] - v1[()][i]
            self.assertAlmostEqual(sum(r1['phi'][k][i] for k in range(K)), tot, places=13)
            self.assertEqual(r2['phi'][2][i], 0.0)                       # dummy: exactly 0
            self.assertEqual(r2['phi'][0][i], r2['phi'][1][i])           # symmetry
            for k in range(K):                                           # additivity
                self.assertAlmostEqual(rs['phi'][k][i], r1['phi'][k][i] + r2['phi'][k][i],
                                       places=13)
        self.assertLess(r1['efficiency_max_relative_error'], 1e-12)

    def test_uncertainty_from_per_path_contributions(self):
        z = 1.959963984540054
        xs = [0.1, -0.3, 0.25, 0.0, 0.7]
        u = C().uncertainty(xs, z)
        m = sum(xs) / 5
        se = math.sqrt(sum((x - m) ** 2 for x in xs) / 4 / 5)
        self.assertAlmostEqual(u['estimate'], m, places=15)
        self.assertAlmostEqual(u['standard_error'], se, places=15)
        self.assertAlmostEqual(u['lower'], m - z * se, places=15)
        self.assertAlmostEqual(u['upper'], m + z * se, places=15)
        self.assertFalse(u['distinguishable_from_zero'])
        self.assertEqual(C().uncertainty([0.0] * 4, z)['standard_error'], 0.0)


# ------------------------------------------------------------------ V5-V7 factor alignment
def bures2(a, b):
    a, b = np.array(a), np.array(b)
    w, v = np.linalg.eigh(a)
    ra = v @ np.diag(np.sqrt(np.clip(w, 0, None))) @ v.T
    m = ra @ b @ ra
    w2 = np.linalg.eigvalsh((m + m.T) / 2)
    return float(np.trace(a) + np.trace(b) - 2 * np.sum(np.sqrt(np.clip(w2, 0, None))))


def rand_orth(n, seed):
    q, r = np.linalg.qr(np.random.default_rng(seed).normal(size=(n, n)))
    return q * np.sign(np.diag(r))


class TestAlignedFactor(unittest.TestCase):
    drivers = ['revenue_growth', 'ebitda_margin', 'reference_rate']

    def test_identity_rule_reproduces_the_reference_factor_exactly(self):
        f = C().aligned_factor(self.drivers, R0, copy.deepcopy(R0))
        self.assertTrue(f['identity'])
        self.assertEqual(f['factor'], D.matrix_report(self.drivers, R0)['factor'])

    def test_reconstruction_optimality_and_bures_distance(self):
        f = C().aligned_factor(self.drivers, R0, R1)
        F = np.array(f['factor'])
        self.assertLess(np.abs(F @ F.T - np.array(R1)).max(), 1e-10)
        self.assertLessEqual(f['orthogonality_error'], 1e-12)
        C0 = np.zeros((3, 3))
        c0 = np.array(D.matrix_report(self.drivers, R0)['factor'])
        C0[:, :c0.shape[1]] = c0
        best = np.linalg.norm(F - C0)
        self.assertAlmostEqual(best, f['procrustes_distance'], places=12)
        for s in range(20):                                              # optimality
            self.assertLessEqual(best, np.linalg.norm(F @ rand_orth(3, s) - C0) + 1e-12)
        self.assertAlmostEqual(best ** 2, bures2(R0, R1), places=9)      # independent

    def test_invariance_to_the_square_root_of_the_alternative(self):
        w, v = np.linalg.eigh(np.array(R1))
        S = v @ np.diag(np.sqrt(w)) @ v.T                                # another root of R1
        C0 = np.zeros((3, 3))
        c0 = np.array(D.matrix_report(self.drivers, R0)['factor'])
        C0[:, :c0.shape[1]] = c0
        other = C().procrustes_align(S.tolist(), C0.tolist())['factor']
        mine = C().aligned_factor(self.drivers, R0, R1)['factor']
        self.assertLess(np.abs(np.array(other) - np.array(mine)).max(), 1e-9)

    def test_singular_reference_and_singular_alternative(self):
        Rs = [[1.0, 1.0, 0.0], [1.0, 1.0, 0.0], [0.0, 0.0, 1.0]]
        self.assertEqual(D.matrix_report(self.drivers, Rs)['rank'], 2)
        f = C().aligned_factor(self.drivers, Rs, R1)                     # rank 2 -> 3
        F = np.array(f['factor'])
        self.assertEqual(F.shape, (3, 3))
        self.assertLess(np.abs(F @ F.T - np.array(R1)).max(), 1e-10)
        self.assertAlmostEqual(f['procrustes_distance'] ** 2, bures2(Rs, R1), places=8)
        g = C().aligned_factor(self.drivers, R1, Rs)                     # rank 3 -> 2
        G = np.array(g['factor'])
        self.assertLess(np.abs(G @ G.T - np.array(Rs)).max(), 1e-10)

    def test_near_reference_continuity(self):
        prev = None
        for eps in (1e-2, 1e-4, 1e-6):
            r = copy.deepcopy(R0)
            r[0][1] = r[1][0] = R0[0][1] + eps
            d = C().aligned_factor(self.drivers, R0, r)['procrustes_distance']
            self.assertLess(d, 10 * eps)
            if prev is not None:
                self.assertLess(d, prev)
            prev = d

    def test_invalid_alternative_is_refused_not_repaired(self):
        bad = [[1.0, 0.95, -0.9], [0.95, 1.0, 0.9], [-0.9, 0.9, 1.0]]
        with self.assertRaises(AascCreditError) as cm:
            C().aligned_factor(self.drivers, R0, bad)
        self.assertIn('positive semidefinite', str(cm.exception))


# ------------------------------------------------------------------ fixtures
class _Small:
    """40-path synthetic run (5 periods, 3 stochastic drivers, phi 0.3)."""
    N = 40

    @classmethod
    def setUpClass(cls):
        cls.led, cls.a, cls.dl, cls.jr = make(n=cls.N)
        cls.b = baseline(cls.a)
        cls.cv = shipped_contract()
        cls.ref = evaluate(cls.jr, cls.dl, cls.b, cls.cv, SETTINGS)

    def spec(self, **alts):
        return C().counterfactual_spec(self.jr, self.dl, by='Ana', rationale='sensitivity test',
                                       **alts)

    def wider(self, driver):
        return C().uniform_marginal(self.jr, self.dl, driver,
                                    percentiles=dict(bear=0.25, base=0.5, bull=0.75))

    def groups(self, *edits_by_group):
        return [C().financing_group(f'f{i + 1}', f'financing group {i + 1}', edits, 'Ana',
                                    'sensitivity test') for i, edits in enumerate(edits_by_group)]

    def attribute(self, spec, groups=(), **kw):
        return C().attribute_comprehensive(self.ref, self.jr, self.dl, self.b, self.cv, spec,
                                           list(groups), SETTINGS,
                                           acknowledge_sensitivity_counterfactual=True, **kw)


SPREAD = dict(facility_id='first_lien_tl', field='interest/cash_spread', value=0.06)
AMORT = dict(facility_id='first_lien_tl', field='amortization/pct_of_original_per_year',
             value=0.03)


# ------------------------------------------------------------------ V3 / V9 generation
class TestCounterfactualGeneration(_Small, unittest.TestCase):
    def test_generator_reproduces_the_approved_run_digest(self):
        g = C().generate(self.jr, self.dl, self.spec(), players=())
        self.assertEqual(g['path_digest'], self.jr.record['path_digest'])

    def test_one_path_by_hand_with_alternative_phi_matrix_and_marginal(self):
        spec = self.spec(matrix=R1, persistence_phi=0.7,
                         marginals=dict(revenue_growth=self.wider('revenue_growth')))
        g = C().generate(self.jr, self.dl, spec,
                         players=('marginal:revenue_growth', 'dependence:matrix',
                                  'persistence:phi'))
        F = C().aligned_factor(self.jr.drivers, R0, R1)['factor']
        rng = D.LatentRng(self.jr.record['seed'])
        N, T = 3, 5
        a = math.sqrt(1.0 - 0.7 * 0.7)
        dists = C().alternative_cells(self.jr, self.dl, spec)['revenue_growth']
        prev = None
        for k in range(2):                       # path index 1 consumes after path 0
            for t in range(T):
                e = [rng.normal() for _ in range(N)]
                w = [math.fsum(F[i][q] * e[q] for q in range(len(F[0]))) for i in range(N)]
                z = w if t == 0 else [0.7 * prev[i] + a * w[i] for i in range(N)]
                prev = z
                if k == 1:
                    x = D.latent_value(dists[t + 1], z[0])
                    self.assertEqual(g['values'][(k * T + t) * N + 0], x)
                    self.assertEqual(g['latent'][(k * T + t) * N + 2], z[2])
            prev = None


# ------------------------------------------------------------------ V12 specification
class TestSpecification(_Small, unittest.TestCase):
    def test_refusals(self):
        cases = [
            (dict(matrix=[[1.0, 0.95, -0.9], [0.95, 1.0, 0.9], [-0.9, 0.9, 1.0]]),
             'positive semidefinite'),
            (dict(persistence_phi=1.0), 'phi'),
            (dict(persistence_phi=-0.1), 'phi'),
        ]
        for kw, needle in cases:
            with self.assertRaises(AascCreditError, msg=str(kw)) as cm:
                self.spec(**kw)
            self.assertIn(needle, str(cm.exception))

    def test_marginal_rules(self):
        with self.assertRaises(AascCreditError) as cm:                   # not a run driver
            C().uniform_marginal(self.jr, self.dl, 'cash_tax_rate',
                                 percentiles=dict(bear=0.2, base=0.5, bull=0.8))
        self.assertIn('not a stochastic driver of the run', str(cm.exception))
        with self.assertRaises(AascCreditError) as cm:                   # layout change
            self.spec(marginals=dict(revenue_growth=C().uniform_marginal(
                self.jr, self.dl, 'revenue_growth', percentiles=None,
                spec_changes=dict(method='deterministic', kernel=None,
                                  support=dict(kind='unbounded', lower=None, upper=None,
                                               basis=None)))))
        self.assertIn('layout', str(cm.exception))
        with self.assertRaises(AascCreditError) as cm:                   # economically ineligible
            self.spec(marginals=dict(revenue_growth=C().uniform_marginal(
                self.jr, self.dl, 'revenue_growth',
                spec_changes=dict(method='piecewise_normal_quantile',
                                  support=dict(kind='unbounded', lower=None, upper=None,
                                               basis=None)))))
        self.assertIn('economic', str(cm.exception))

    def test_spec_is_labelled_and_never_approved(self):
        events, hist = self.a.event_count(), len(self.dl.history())
        s = self.spec(persistence_phi=0.6,
                      marginals=dict(ebitda_margin=self.wider('ebitda_margin')))
        self.assertEqual(s['label'], 'SENSITIVITY COUNTERFACTUAL')
        self.assertEqual(s['format'], 'AASC-COUNTERFACTUAL-SPEC-1')
        self.assertEqual(s['fingerprint'], C().spec_fingerprint(s))
        att = self.attribute(s)
        self.assertEqual(att['status'], 'complete')
        self.assertEqual((self.a.event_count(), len(self.dl.history())), (events, hist))
        self.assertEqual(J.run_status(self.jr, self.dl)['status'], 'current')


# ------------------------------------------------------------------ V3 / V8 / V16 integration
class TestComprehensive(_Small, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        s = C().counterfactual_spec(
            cls.jr, cls.dl, by='Ana', rationale='sensitivity test', matrix=R1,
            persistence_phi=0.6,
            marginals=dict(revenue_growth=C().uniform_marginal(
                cls.jr, cls.dl, 'revenue_growth',
                percentiles=dict(bear=0.25, base=0.5, bull=0.75))))
        cls.s = s
        cls.g = [C().financing_group('f1', 'wider spread', [SPREAD], 'Ana', 'test')]
        cls.att = C().attribute_comprehensive(cls.ref, cls.jr, cls.dl, cls.b, cls.cv, s, cls.g,
                                              SETTINGS,
                                              acknowledge_sensitivity_counterfactual=True)

    def test_complete_with_four_players_and_sixteen_coalitions(self):
        a = self.att
        self.assertEqual(a['status'], 'complete')
        self.assertEqual([p['id'] for p in a['players']],
                         ['marginal:revenue_growth', 'dependence:matrix', 'persistence:phi',
                          'financing:f1'])
        self.assertEqual(a['coalitions_total'], 16)
        self.assertEqual(a['budget']['path_evaluations'], 16 * self.N)

    def test_empty_coalition_is_the_reference_bit_for_bit(self):
        a = self.att
        empty = next(c for c in a['coalitions'] if c['coalition'] == [])
        self.assertEqual(empty['evaluation_id'], self.ref.evaluation_id)
        self.assertTrue(a['gates']['generator_equivalence'])
        self.assertTrue(a['gates']['empty_coalition_identity'])
        r = a['shapley']['lender_expected_loss']
        # the reference level is EXACTLY the correctly rounded mean (math.fsum / N, the Tranche IV
        # attribute_structures convention) of the reference record's own per-path values
        per_path = [p['outcome']['lender_claim_loss'] for p in self.ref.paths]
        self.assertEqual(r['reference_value'], math.fsum(per_path) / len(per_path))
        # the canonical aggregate reduces the same per-path values with builtin sum(), whose
        # float rounding is Python-version dependent (compensated from 3.12, naive on 3.10): it
        # agrees to a few ulp, not necessarily bit for bit (CI on 3.10 showed a 1-ulp difference)
        canon = self.ref.results['credit']['unconditional']['lender_expected_loss']
        self.assertLessEqual(abs(r['reference_value'] - canon), 4 * math.ulp(canon))

    def test_efficiency_reconciliation_and_explainability_fields(self):
        for metric in ('horizon_default_frequency', 'borrower_expected_loss',
                       'lender_expected_loss', 'lender_expected_npv'):
            r = self.att['shapley'][metric]
            self.assertLessEqual(r['efficiency_max_relative_error'], 1e-9, metric)
            tot = math.fsum(r['contributions'].values())
            self.assertAlmostEqual(r['reference_value'] + tot, r['target_value'], places=10)
            self.assertAlmostEqual(r['total_change'], r['target_value'] - r['reference_value'],
                                   places=12)
            for p in self.att['players']:
                pid = p['id']
                self.assertAlmostEqual(r['interactions'][pid],
                                       r['contributions'][pid] - r['one_at_a_time'][pid],
                                       places=14)
                u = r['uncertainty'][pid]
                self.assertGreaterEqual(u['standard_error'], 0.0)
                self.assertAlmostEqual(u['estimate'], r['contributions'][pid], places=14)
        pd0 = self.att['shapley']['horizon_default_frequency']['reference_value']
        self.assertEqual(pd0, self.ref.results['credit']['unconditional']['cumulative_pd'][-1])

    def test_artifact_binds_every_basis_element(self):
        bs = self.att['basis']
        rr = self.jr.record
        self.assertEqual(bs['reference_evaluation_id'], self.ref.evaluation_id)
        self.assertEqual((bs['run_id'], bs['path_digest'], bs['seed'], bs['n_paths']),
                         (rr['run_id'], rr['path_digest'], rr['seed'], rr['n_paths']))
        self.assertEqual(bs['rng'], D.RNG_IMPL)
        self.assertEqual(bs['approvals'], self.ref.manifest['approvals'])
        self.assertEqual(bs['dependence_spec_fingerprint'], rr['dependence_spec_fingerprint'])
        self.assertEqual(bs['counterfactual_spec_fingerprint'], self.s['fingerprint'])
        self.assertEqual(bs['base_contract'], self.cv.version_fingerprint)
        self.assertEqual(bs['settings'], self.ref.manifest['settings'])
        self.assertEqual(set(bs['methodology']),
                         {'attribution', 'coupling', 'generator', 'engine_model'})
        self.assertIn('alternative_factor', bs)
        self.assertEqual(len(bs['alternative_calibrations']), 5)          # 5 periods
        json.dumps(self.att)                                             # JSON-able

    def test_status_transitions(self):
        st = C().attribution_status(self.att, self.ref, self.jr, self.dl, self.b, self.cv,
                                    SETTINGS, self.s, self.g)
        self.assertEqual(st['status'], 'current', st['reasons'])
        s2 = dict(SETTINGS, discount_rate=0.09)
        self.assertEqual(C().attribution_status(self.att, self.ref, self.jr, self.dl, self.b,
                                                self.cv, s2, self.s, self.g)['status'],
                         'historical')
        other = self.spec(persistence_phi=0.5)
        st = C().attribution_status(self.att, self.ref, self.jr, self.dl, self.b, self.cv,
                                    SETTINGS, other, self.g)
        self.assertEqual(st['status'], 'historical')
        self.assertTrue(any('counterfactual specification' in r for r in st['reasons']))
        g2 = [C().financing_group('f1', 'wider spread', [AMORT], 'Ana', 'test')]
        st = C().attribution_status(self.att, self.ref, self.jr, self.dl, self.b, self.cv,
                                    SETTINGS, self.s, g2)
        self.assertTrue(any('financing' in r for r in st['reasons']))
        led, a, dl, jr = make(n=self.N)                                   # withdrawal
        ref = evaluate(jr, dl, baseline(a), self.cv, SETTINGS)
        att = C().attribute_comprehensive(ref, jr, dl, baseline(a), self.cv,
                                          C().counterfactual_spec(jr, dl, by='Ana',
                                                                  rationale='x',
                                                                  persistence_phi=0.5),
                                          [], SETTINGS,
                                          acknowledge_sensitivity_counterfactual=True)
        dl.withdraw('Ana')
        st = C().attribution_status(att, ref, jr, dl, baseline(a), self.cv, SETTINGS,
                                    att['counterfactual_spec'], [])
        self.assertEqual(st['status'], 'historical')

    def test_lender_returns_reported_not_attributed(self):
        rt = self.att['returns']
        self.assertIn('reference', rt)
        self.assertIn('target', rt)
        self.assertNotIn('lender_irr', self.att['shapley'])


class TestDummyPlayers(_Small, unittest.TestCase):
    def test_identical_alternatives_contribute_exactly_zero(self):
        ref_cells = C().uniform_marginal(self.jr, self.dl, 'ebitda_margin')   # unchanged
        s = self.spec(matrix=copy.deepcopy(R0), persistence_phi=0.3,
                      marginals=dict(ebitda_margin=ref_cells))
        att = self.attribute(s, self.groups([SPREAD]))
        self.assertEqual(att['status'], 'complete')
        for metric, r in att['shapley'].items():
            if r.get('value', 0) is None:
                continue
            for pid in ('marginal:ebitda_margin', 'dependence:matrix', 'persistence:phi'):
                self.assertEqual(r['contributions'][pid], 0.0, (metric, pid))
                self.assertEqual(r['uncertainty'][pid]['standard_error'], 0.0)


class TestFinancingOnlyParity(_Small, unittest.TestCase):
    def test_reconciles_to_tranche_iv_attribution(self):
        groups = self.groups([SPREAD], [AMORT])
        att = self.attribute(self.spec(), groups)
        t4 = attribute_structures(self.jr, self.dl, self.b, self.cv, groups, SETTINGS)
        self.assertEqual(
            sorted(c['evaluation_id'] for c in att['coalitions']),
            sorted(c['evaluation_id'] for c in t4['coalitions']))
        for metric in ('lender_expected_loss', 'borrower_expected_loss', 'lender_expected_npv'):
            a, b = att['shapley'][metric], t4['shapley'][metric]
            self.assertEqual(a['reference_value'], b['reference_value'])
            self.assertEqual(a['target_value'], b['target_value'])
            for g in ('f1', 'f2'):
                self.assertAlmostEqual(a['contributions'][f'financing:{g}'],
                                       b['contributions'][g], places=12)
                self.assertEqual(a['one_at_a_time'][f'financing:{g}'], b['one_at_a_time'][g])


class TestInfeasibleAndBudget(_Small, unittest.TestCase):
    def extreme_rate(self):
        # calibratable and economically eligible (reference rate is unbounded), but with the
        # upper anchor at P50.1 the upper scale is ~4 per unit z: some paths reach rates >= 100%,
        # which the canonical engine refuses (domain), so those coalitions are infeasible
        return C().uniform_marginal(self.jr, self.dl, 'reference_rate',
                                    percentiles=dict(bear=0.9, base=0.5, bull=0.499))

    def test_infeasible_coalitions_are_listed_and_no_shapley_is_published(self):
        s = self.spec(persistence_phi=0.6, marginals=dict(reference_rate=self.extreme_rate()))
        att = self.attribute(s)
        self.assertEqual(att['status'], 'partial (no exact Shapley)')
        self.assertIsNone(att['shapley'])
        bad = [c for c in att['coalitions'] if c['status'] == 'infeasible']
        self.assertTrue(bad)
        self.assertTrue(all('marginal:reference_rate' in c['coalition'] for c in bad))
        self.assertTrue(all('refused' in c['reason'] for c in bad))
        self.assertIsNone(att['total'])                       # the full coalition is infeasible

    def test_budget_and_limits_refused_before_any_evaluation(self):
        from credit_engine.aasc.contractual import comprehensive as M
        s = self.spec(matrix=R1, persistence_phi=0.6,
                      marginals={d: self.wider(d) for d in ('revenue_growth', 'ebitda_margin')})
        g = self.groups([SPREAD], [AMORT], [dict(facility_id='first_lien_tl',
                                                 field='interest/rate_floor', value=0.02)])
        with mock.patch.object(M, '_evaluate_coalition') as ev:
            with self.assertRaises(AascCreditError) as cm:     # K = 7: 128 x N > budget
                self.attribute(s, g, max_path_evaluations=128 * self.N - 1)
            self.assertIn('budget', str(cm.exception))
            with self.assertRaises(AascCreditError):
                self.attribute(s, g, max_path_evaluations=128_001)
            g8 = g + [C().financing_group(
                'f4', 'x', [dict(facility_id='revolver', field='interest/cash_spread',
                                 value=0.05)], 'Ana', 'test')]
            with self.assertRaises(AascCreditError) as cm:               # K = 8
                self.attribute(s, g8)
            self.assertIn('at most 7', str(cm.exception))
            with self.assertRaises(AascCreditError) as cm:
                C().attribute_comprehensive(self.ref, self.jr, self.dl, self.b, self.cv, s, g,
                                            dict(SETTINGS, parity_audit=10),
                                            acknowledge_sensitivity_counterfactual=True)
            self.assertIn('parity', str(cm.exception))
            with self.assertRaises(AascCreditError) as cm:
                C().attribute_comprehensive(self.ref, self.jr, self.dl, self.b, self.cv, s, g,
                                            SETTINGS)
            self.assertIn('acknowledge', str(cm.exception))
            ev.assert_not_called()

    def test_authority_of_the_reference(self):
        from credit_engine.aasc.contractual import restore_record
        restored = restore_record(self.ref.to_json())
        with self.assertRaises(AascCreditError) as cm:
            C().attribute_comprehensive(restored, self.jr, self.dl, self.b, self.cv, self.spec(),
                                        [], SETTINGS, acknowledge_sensitivity_counterfactual=True)
        self.assertIn('reference', str(cm.exception))
        with self.assertRaises(AascCreditError):                           # historical basis
            C().attribute_comprehensive(self.ref, self.jr, self.dl, self.b, self.cv, self.spec(),
                                        [], dict(SETTINGS, discount_rate=0.1),
                                        acknowledge_sensitivity_counterfactual=True)


class TestSevenPlayers(unittest.TestCase):
    """K = 7 (128 coalitions) at the maximum: 3 marginals, matrix, persistence, 2 financing."""

    def test_seven_players_exact(self):
        led, a, dl, jr = make(n=12)
        b = baseline(a)
        cv = shipped_contract()
        ref = evaluate(jr, dl, b, cv, SETTINGS)
        w = dict(bear=0.25, base=0.5, bull=0.75)
        s = C().counterfactual_spec(
            jr, dl, by='Ana', rationale='K=7', matrix=R1, persistence_phi=0.6,
            marginals={d: C().uniform_marginal(jr, dl, d, percentiles=dict(
                w, bear=0.75, bull=0.25) if d == 'reference_rate' else w)
                for d in jr.drivers})
        g = [C().financing_group('f1', 's', [SPREAD], 'Ana', 't'),
             C().financing_group('f2', 'a', [AMORT], 'Ana', 't')]
        att = C().attribute_comprehensive(ref, jr, dl, b, cv, s, g, SETTINGS,
                                          acknowledge_sensitivity_counterfactual=True)
        self.assertEqual(att['coalitions_total'], 128)
        self.assertEqual(att['status'], 'complete', att.get('infeasible'))
        r = att['shapley']['lender_expected_loss']
        self.assertAlmostEqual(r['reference_value'] + math.fsum(r['contributions'].values()),
                               r['target_value'], places=10)


class TestNpvAvailability(_Small, unittest.TestCase):
    def test_unresolved_population_gives_no_npv_attribution(self):
        s2 = dict(SETTINGS, terminal_claims='unresolved')
        ref = evaluate(self.jr, self.dl, self.b, self.cv, s2)
        att = C().attribute_comprehensive(ref, self.jr, self.dl, self.b, self.cv,
                                          self.spec(persistence_phi=0.6), [], s2,
                                          acknowledge_sensitivity_counterfactual=True)
        r = att['shapley']['lender_expected_npv']
        self.assertIsNone(r['value'])
        self.assertIn('resolved', r['reason'])
        self.assertIsNotNone(att['shapley']['lender_expected_loss']['contributions'])


class TestCrnStudy(_Small, unittest.TestCase):
    def test_paired_and_independent_standard_errors(self):
        s = self.spec(persistence_phi=0.6, marginals=dict(
            revenue_growth=self.wider('revenue_growth')))
        st = C().crn_variance_study(self.ref, self.jr, self.dl, self.b, self.cv, s, [],
                                    SETTINGS, coalition=('marginal:revenue_growth',
                                                         'persistence:phi'),
                                    independent_seed=self.jr.record['seed'] + 1,
                                    acknowledge_sensitivity_counterfactual=True)
        for metric, r in st['metrics'].items():
            ref_v, alt_v, ind_v = r['vectors']['reference'], r['vectors']['alternative'], \
                r['vectors']['independent_alternative']
            n = len(ref_v)
            d = [x - y for x, y in zip(alt_v, ref_v)]
            md = sum(d) / n
            paired = math.sqrt(sum((x - md) ** 2 for x in d) / (n - 1) / n)

            def var(v):
                m = sum(v) / n
                return sum((x - m) ** 2 for x in v) / (n - 1)
            indep = math.sqrt(var(ind_v) / n + var(ref_v) / n)
            self.assertAlmostEqual(r['paired_standard_error'], paired, places=12)
            self.assertAlmostEqual(r['independent_standard_error'], indep, places=12)
            if indep > 0:
                self.assertAlmostEqual(r['ratio'], paired / indep, places=12)
        self.assertIn('empirical', st['note'])


if __name__ == '__main__':
    unittest.main()
