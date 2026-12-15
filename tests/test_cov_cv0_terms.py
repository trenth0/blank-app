"""CV0: executable covenant package, definition profiles and refusal gate (synthetic)."""
import unittest

from credit_engine.covenants.terms import CovenantPackage, CovenantPackageRefusal
from tests.covenant_helpers import COVERAGE, LEVERAGE, cov, package
from tests.dated_risk_helpers import shipped_contract, shipped_grid


class TestCV0(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dc = shipped_contract(shipped_grid())

    def ok(self, *covs, **kw):
        return CovenantPackage(package(*covs, **kw), self.dc)

    def refused(self, *covs, match='', **kw):
        with self.assertRaises(CovenantPackageRefusal) as e:
            CovenantPackage(package(*covs, **kw), self.dc)
        self.assertIn(match, str(e.exception))
        return e.exception

    def test_valid_package_is_immutable_and_bound(self):
        p = self.ok(cov(), cov(COVERAGE))
        self.assertEqual([c['id'] for c in p.covenants], ['C1', 'L1'])   # never input order
        self.assertEqual(p.contract_fingerprint, self.dc.fingerprint)
        with self.assertRaises(AttributeError):
            p.fingerprint = 'x'
        with self.assertRaises(TypeError):
            p.covenants[0]['metric'] = 'net_leverage'
        self.assertEqual(self.ok(cov(COVERAGE), cov()).fingerprint, p.fingerprint)

    def test_fingerprint_changes_with_terms(self):
        a = self.ok(cov()).fingerprint
        b = self.ok(cov(threshold=dict(schedule=[{'from': '2027-01-01', 'value': 4.25}]))).fingerprint
        self.assertNotEqual(a, b)

    def test_refusals(self):
        cases = [
            (cov(activation_condition={'condition': 'always'}), 'springing'),
            (cov(consequences=[{'action': 'pricing_step_up'}]), 'consequences'),
            (cov(metric='minimum_liquidity'), 'CV5'),
            (cov(metric='fixed_charge_coverage'), 'capex'),
            (cov(kind='incurrence'), 'CD19'),
            (cov(operator='>='), 'operator'),                         # max test with >=
            (cov(COVERAGE, operator='<='), 'operator'),
            (cov(threshold=dict(schedule=[{'from': '2027-01-01', 'value': 0.0}])), '> 0'),
            (cov(rounding=dict(decimals=2)), 'method'),
            (cov(timing=dict(period_unit='business_days')), 'business-day'),
            (cov(breach=dict(period_unit='business_days')), 'business-day'),
            (cov(timing=dict(measurement_basis='intermediate')), 'intermediate'),
            (cov(breach=dict(grace_days=10, cure_days=30, cure_anchor='breach')), 'composition'),
            (cov(breach=dict(grace_days=10, cure_anchor='breach', composition='serial')),
             'serial composition requires'),
            (cov(breach=dict(cured_by_subsequent_compliance=True)), 'same_day_order'),
            (cov(profile=dict(debt_facilities='all', ebitda_window_months=6)), '12 months'),
            (cov(profile=dict(debt_facilities=['nope'], ebitda_window_months=12)), 'unknown facility'),
            (cov(rights=[dict(id='x', trigger='on_eod_determination', termination='none',
                              preconditions='none')],
                 breach=dict(unresolved_is_event_of_default=False)), 'not an event of default'),
            (cov(rights=[dict(id='x', termination='none', preconditions='none')]), 'trigger'),
            (cov(metric='defined_ratio', profile=dict(
                numerator=[dict(item='funded_debt', sign=1)],
                denominator=[dict(item='ebitda', sign=1)], direction='maximum')),
             'domain outcome'),
            (cov(metric='defined_level', operator='>=', profile=dict(
                value=[dict(item='capex', sign=1)], direction='minimum')), 'capex'),
            (cov(metric='defined_level', operator='>=', profile=dict(
                value=[dict(item='interest_accrued', sign=1)], direction='minimum')), 'accrued'),
            (cov(early_warning={'threshold': 4.0}), 'CD21'),
        ]
        for c, m in cases:
            with self.subTest(m=m):
                self.refused(c, match=m)

    def test_expressions_are_never_evaluated(self):
        self.refused(cov(threshold=dict(schedule=[{'from': '2027-01-01', 'value': '4.5*1'}])),
                     match='finite number')
        self.refused(cov(metric='defined_level', operator='>=', profile=dict(
            value=[dict(item='__import__("os")', sign=1)], direction='minimum')), match='item')

    def test_defined_metrics_with_caps(self):
        c = cov(metric='defined_ratio', domain=dict(denominator_zero='fail',
                                                    denominator_negative='fail'),
                profile=dict(numerator=[dict(item='funded_debt', sign=1, facilities=['first_lien_tl']),
                                        dict(item='cash', sign=-1, cap=dict(amount=10.0))],
                             denominator=[dict(item='ebitda', sign=1)], direction='maximum'))
        self.ok(c)
        bad = cov(c, profile=dict(c['profile'], numerator=[dict(item='cash', sign=-1, cap=dict(
            percent=0.1, of=[dict(item='cash', sign=1, cap=dict(amount=1.0))]))]))
        self.refused(bad, match='recursion')

    def test_contract_silent_basis_and_conventions(self):
        silent = cov(timing=dict(measurement_basis='contract_silent'))
        p = self.ok(silent)
        self.assertIsNone(p.basis_of(p.covenants[0]))                   # not executed
        p2 = self.ok(silent, conventions=dict(measurement_basis={'L1': 'end_of_day'}))
        self.assertEqual(p2.basis_of(p2.covenants[0]), 'end_of_day')
        self.assertNotEqual(p.fingerprint, p2.fingerprint)
        self.refused(cov(), conventions=dict(measurement_basis={'L1': 'start_of_day'}),
                     match='states its basis')

    def test_existing_contract_and_gate_unchanged(self):
        fp = self.dc.fingerprint
        self.ok(cov())
        self.assertEqual(self.dc.fingerprint, fp)
        self.assertEqual(self.dc.evaluation_scope[0], 'all_contract_terms_executed')


if __name__ == '__main__':
    unittest.main()
