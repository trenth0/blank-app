"""V0.6.6 integrated validation: independent reference on >= 200 randomized synthetic
comparison pairs and on engine pairs; migration identities; antisymmetry; multi-
alternative; seeded coverage diagnostics (regular population only is asserted)."""
import math
import random
import unittest

from credit_engine.comparison import compare_outcomes
from credit_engine.contracts import ChangeRequest, apply_change, financing_to_contract
from credit_engine.paths import generate
from credit_engine.risk import evaluate_contract_outcomes
from tests.comparison_helpers import synthetic_set
from tests.comparison_reference import from_document, reference
from tests.helpers import UNITRANCHE, load as load_json
from tests.paths_helpers import assumptions, settings

SETTINGS = dict(bootstrap_resamples=100)


def random_pair(rng):
    horizon = rng.randint(1, 5)
    n = rng.randint(2, 60)
    spec_a, spec_b = [], []
    for _ in range(n):
        def side():
            if rng.random() < 0.45:
                ead = rng.choice([0.0, rng.uniform(1, 300)])
                return (rng.randint(1, horizon), ead, rng.uniform(0, ead))
            return None
        a = side()
        b = a if rng.random() < 0.3 else side()
        if b is not None and a is not None and rng.random() < 0.3:
            b = (b[0], a[1] * rng.uniform(0.8, 1.2), 0.0)
            b = (b[0], b[1], rng.uniform(0, b[1]))
        spec_a.append(a)
        spec_b.append(b)
    return (synthetic_set(spec_a, '0', share=rng.choice([0.0, 0.1, 0.5]), horizon=horizon),
            synthetic_set(spec_b, '1', share=rng.choice([0.0, 0.1, 0.5]), horizon=horizon))


def assert_match(test, doc_entry, ref, level):
    ours = from_document(doc_entry, level)
    for k in ('n00', 'n01', 'n10', 'n11', 'changed'):
        test.assertEqual(ours[k], ref[k], k)
    for k in ('new', 'avoided', 'common', 'exposure', 'lgd', 'delta_el', 'delta_pd'):
        test.assertAlmostEqual(ours[k], ref[k], delta=1e-10 * max(1.0, abs(ref[k])), msg=k)
    if 'se' in ref and ours['se'] is not None:
        test.assertAlmostEqual(ours['se'], ref['se'], delta=1e-10 * max(1.0, ref['se']))
    if ref['shapley'] is None:
        test.assertIsNone(ours['shapley'])
    else:
        for x, y in zip(ours['shapley'], ref['shapley']):
            test.assertAlmostEqual(x, y, delta=1e-9 * max(1.0, abs(y)))
        test.assertAlmostEqual(sum(ours['shapley']), ref['delta_el'], delta=1e-9 * max(1.0, abs(ref['delta_el'])))


class TestRandomizedReference(unittest.TestCase):
    def test_250_random_synthetic_pairs(self):
        rng = random.Random(20261213)
        for case in range(250):
            a, b = random_pair(rng)
            doc = compare_outcomes(a, [b], ['b'], SETTINGS)
            with self.subTest(case=case):
                for level in ('lender', 'borrower'):
                    assert_match(self, doc['alternatives'][0], reference(a, b, level), level)
                # antisymmetry
                rev = compare_outcomes(b, [a], ['a'], SETTINGS)['alternatives'][0]
                fwd = doc['alternatives'][0]
                self.assertAlmostEqual(rev['metrics']['lender']['expected_loss']['delta'],
                                       -fwd['metrics']['lender']['expected_loss']['delta'], places=12)
                t, u = fwd['migration']['table'], rev['migration']['table']
                self.assertEqual((t['n01'], t['n10']), (u['n10'], u['n01']))
                # migration identities
                n = len(a)
                self.assertEqual(sum(t.values()), n)
                self.assertAlmostEqual(fwd['metrics']['borrower']['default_frequency']['baseline'],
                                       (t['n10'] + t['n11']) / n)

    def test_engine_pairs_and_multi_alternative(self):
        a = assumptions()
        for anchor, fin in (('downside', a['financing']), ('severe', load_json(UNITRANCHE)['financing']),
                            ('base', a['financing'])):
            ps = generate(a, settings(path_count=250, anchor_scenario=anchor))
            v1 = financing_to_contract(fin, 'ref', 7)
            alts = []
            for i, f in enumerate(v1.terms['facilities'][:2]):
                alts.append(apply_change(v1, ChangeRequest(
                    operation='set_facility_term', facility_id=f['id'], field='interest/cash_spread',
                    value=f['interest']['cash_spread'] + 0.02 * (i + 1), reason='t', requested_by='a')).after)
            A = evaluate_contract_outcomes(ps, v1)
            Bs = [evaluate_contract_outcomes(ps, v) for v in alts]
            doc = compare_outcomes(A, Bs, ['x', 'y'], dict(SETTINGS, bonferroni=True))
            for entry, B in zip(doc['alternatives'], Bs):
                for level in ('lender', 'borrower'):
                    with self.subTest(anchor=anchor, alt=entry['label'], level=level):
                        assert_match(self, entry, reference(A, B, level), level)
                single = compare_outcomes(A, [B], [entry['label']], SETTINGS)['alternatives'][0]
                self.assertEqual(single['metrics'], entry['metrics'])     # multi = independent pairs


class TestCoverageDiagnostics(unittest.TestCase):
    """Seeded coverage on the REGULAR population (N = 2000; the only asserted case). The
    small-sample, rare and degenerate populations are reported by validation/coverage_v06.py
    and docs/V06_VALIDATION.md, not asserted: their coverage can legitimately differ from
    nominal (finite-sample skew, few events, discreteness)."""

    def test_regular_population(self):
        import sys
        from tests.helpers import REPO_ROOT
        sys.path.insert(0, str(REPO_ROOT / 'validation'))
        try:
            import coverage_v06
        finally:
            sys.path.pop(0)
        res = coverage_v06.experiment('regular', reps=600, seed=11, bootstrap=False)
        for key in ('delta_el_normal', 'delta_pd_newcombe'):
            cov, se = res[key]['coverage'], res[key]['mc_standard_error']
            with self.subTest(key):
                self.assertLessEqual(abs(cov - 0.95), 3.5 * se, (cov, se))


if __name__ == '__main__':
    unittest.main()
