"""PR #19 residual corrections RISK-R02b/R03b/R04b: coverage vs outcome completeness,
unknown-EoD precedence over a later censored episode, PD / conditional EAD definedness with
undetermined recovery, overflow-safe Shapley serialization and estimator-configuration
validation (synthetic data only)."""
import copy
import json
import unittest
from fractions import Fraction
from unittest import mock

from credit_engine.covenants import attribution as attr_mod
from credit_engine.covenants.attribution import (CovenantAttributionError, _num, attribute_covenants,
                                                 verify_attribution)
from credit_engine.covenants.compare import (CovenantComparisonError, compare_packages,
                                             financial_identity, financial_metrics,
                                             verify_comparison)
from credit_engine.covenants.report import (LEGACY_ALIASES, PATH_CSV_SCHEMA, CovenantReportError,
                                            _per_date, build_content)
from credit_engine.covenants.report_detail import QUANTILE_METHOD, timing
from credit_engine.covenants.report_export import build_report, verify_report_document
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import observe_verified
from credit_engine.timing.risk import dated_risk
from tests.covenant_helpers import cov, with_refused, with_undetermined_recovery
from tests.dated_risk_helpers import batch, recovery, shipped_contract
from tests.test_risk_r02_population import row
from tests.test_risk_r03_timing import (_Obs, _Outcome, fail_q, monitor, pass_q, unknown_q)

TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
CFG = dict(quantiles=[0.0, 0.5, 1.0])


class TestCoverageVersusOutcomeCompleteness(unittest.TestCase):
    def test_all_rows_present_but_failure_unknown_is_not_complete(self):
        (d,) = _per_date([row('executed', 'PASS'), row('executed', 'FAIL'),
                          row('executed', 'NOT_TESTABLE'), row('executed', 'DOMAIN_UNDEFINED'),
                          row('executed', 'ACTIVATION_UNDETERMINED')])
        self.assertTrue(d['population_complete'])           # coverage: every path has a row
        self.assertFalse(d['failure_complete'])             # but 3 failure outcomes unknown
        self.assertFalse(d['complete'])                     # legacy alias = failure_complete
        self.assertEqual(d['failed_count_bounds'], dict(lower=1, upper=4, of=5))
        self.assertEqual((d['compliant'], d['failed'], d['unknown']), (1, 1, 3))

    def test_known_nonfailure_with_unknown_activation_keeps_separate_statuses(self):
        (d,) = _per_date([row('executed', 'PASS'), row('executed', 'FAIL'),
                          row('executed', 'NO_FAILURE_ACTIVATION_UNDETERMINED')])
        self.assertTrue(d['population_complete'])
        self.assertTrue(d['failure_complete'])              # no failure whether active or not
        self.assertFalse(d['activation_complete'])          # the activation is undetermined
        self.assertEqual(d['failed_count_bounds'], dict(lower=1, upper=1, of=3))
        self.assertEqual(d['compliant'], 1)                  # never counted as compliance
        self.assertEqual(d['activation_undetermined_no_failure'], 1)

    def test_fully_determined_population_is_complete_on_every_axis(self):
        (d,) = _per_date([row('executed', 'PASS'), row('executed', 'FAIL'),
                          row('executed', 'INACTIVE')])
        self.assertEqual((d['population_complete'], d['failure_complete'],
                          d['activation_complete'], d['complete']), (True,) * 4)

    def test_absent_paths_break_coverage_and_both_completeness_flags(self):
        (d,) = _per_date([row('executed', 'PASS'), row('path_refused', reason='r')])
        self.assertEqual((d['population_complete'], d['failure_complete'],
                          d['activation_complete'], d['complete']), (False,) * 4)

    def test_legacy_aliases_are_defined_in_the_report(self):
        c = build_content(_obs_complete())
        self.assertEqual(c['legacy_aliases'], LEGACY_ALIASES)
        for k in ('at_risk', 'complete', 'pending'):
            self.assertIn(k, c['legacy_aliases'])
        self.assertIn('not a strict', LEGACY_ALIASES['at_risk'])
        self.assertEqual(c['exports']['path_csv_schema'], PATH_CSV_SCHEMA)


class TestUnknownEodPrecedence(unittest.TestCase):
    CLOCKS = dict(grace_days=30, unresolved_is_event_of_default=True,
                  cured_by_subsequent_compliance=False)

    def order(self, first, financial_default):
        c, rec = monitor([first('2027-06-30'), fail_q('2027-09-30')], horizon='2027-12-01',
                         **self.CLOCKS)
        o = _Outcome('defaulted', financial_default, 'payment_default')
        return c, rec, timing(c, [(rec, o)], _Obs(), CFG)['lead_time_to_financial_default'][
            'ordering']

    def test_fixture_has_a_censored_episode(self):
        c, rec, _ = self.order(unknown_q, '2027-11-20')
        self.assertTrue(any(x['eod_state'].startswith('censored') for x in rec['episodes']))

    def test_earlier_unknown_eod_is_not_classified_as_default_before_determination(self):
        _, rec, order = self.order(unknown_q, '2027-11-20')
        self.assertEqual(order, {'uncertain_ordering': 1})

    def test_fully_known_censored_episode_still_defaults_before_determination(self):
        _, rec, order = self.order(pass_q, '2027-11-20')
        self.assertEqual(order, {'default_before_determination': 1})


_CACHE = {}


def _base():
    if not _CACHE:
        b = batch(20, anchor_scenario='downside')
        dc = shipped_contract(b.grid)
        rs = recovery(b)
        doc = dict(schema='covenant_package_v2', covenants=[
            cov(id='L1', threshold=TH(10.0), breach=NO_CLOCKS),
            cov(id='L2', threshold=TH(10.0), breach=NO_CLOCKS)])
        pk = CovenantPackage(doc, dc)
        _CACHE.update(b=b, dc=dc, rs=rs, doc=doc, pk=pk, obs=observe_verified(dc, b, rs, pk))
        _CACHE['alt_doc'] = copy.deepcopy(doc)
        _CACHE['alt_doc']['covenants'][0]['threshold'] = TH(8.0)
        _CACHE['alt'] = observe_verified(dc, b, rs, CovenantPackage(_CACHE['alt_doc'], dc))
        _CACHE['und'] = with_undetermined_recovery(_CACHE['obs'], b, dc)
        _CACHE['alt_und'] = with_undetermined_recovery(_CACHE['alt'], b, dc)
    return _CACHE


def _obs_complete():
    return _base()['obs']


def groups():
    return [dict(id='tight', changes=[dict(op='set_threshold_schedule', covenant_id='L1',
                                           value=TH(8.0)['schedule'])]),
            dict(id='loose', changes=[dict(op='set_threshold_schedule', covenant_id='L2',
                                           value=TH(7.5)['schedule'])])]


class TestFinancialDefinedness(unittest.TestCase):
    def test_complete_population_defines_every_metric(self):
        m = financial_metrics(_base()['obs'].outcome_set)
        r = dated_risk(_base()['obs'].outcome_set)
        k = r['borrower_default']['default_count']
        self.assertGreater(k, 0)
        for name, v in m.items():
            self.assertEqual(v['status'], 'defined', name)
            self.assertIsInstance(v['value'], float, name)
        self.assertEqual(set(m), {'probability_of_default_horizon', 'conditional_ead_borrower',
                                  'exposure_at_default_total', 'expected_loss_borrower',
                                  'expected_loss_lender'})
        self.assertEqual(m['probability_of_default_horizon']['value'], k / 20)
        total = m['exposure_at_default_total']['value']
        self.assertAlmostEqual(m['conditional_ead_borrower']['value'], total / k, places=9)
        self.assertNotEqual(m['conditional_ead_borrower']['value'], total)   # never substituted

    def test_known_defaults_with_incomplete_recovery_keep_pd_and_conditional_ead(self):
        u = _base()['und'].outcome_set
        self.assertEqual(u.counts()['default_recovery_undetermined'], 5)
        r = dated_risk(u)
        self.assertIsNone(r['losses']['value'])
        m = financial_metrics(u)
        self.assertEqual(m['probability_of_default_horizon'], dict(status='defined', value=0.25))
        self.assertEqual(m['conditional_ead_borrower']['status'], 'defined')
        self.assertEqual(m['conditional_ead_borrower']['value'],
                         r['borrower_default']['conditional_ead']['value'])
        # total EAD and EL are not reported without recovery: undefined with the source reason
        for name in ('exposure_at_default_total', 'expected_loss_borrower',
                     'expected_loss_lender'):
            self.assertEqual(m[name]['status'], 'undefined', name)
            self.assertIsNone(m[name]['value'])
            self.assertEqual(m[name]['reason'], 'recovery_undetermined_for_some_defaults')

    def test_refused_population_defines_nothing(self):
        ref = with_refused(_base()['obs'], [1], _base()['b'], _base()['dc'])
        for v in financial_metrics(ref.outcome_set).values():
            self.assertEqual(v['status'], 'undefined')

    def test_comparison_reports_pd_difference_but_no_el_difference(self):
        fi = financial_identity(_base()['und'], _base()['alt_und'])
        self.assertEqual(fi['metrics']['probability_of_default_horizon']['difference_B_minus_A'],
                         0.0)
        self.assertEqual(fi['metrics']['conditional_ead_borrower']['difference_B_minus_A'], 0.0)
        self.assertIsNone(fi['metrics']['expected_loss_borrower']['difference_B_minus_A'])
        self.assertIsNone(fi['incremental_expected_loss_B_minus_A'])
        self.assertIn('no numerical zero', fi['expected_loss_note'])
        self.assertTrue(fi['structural_invariance'])

    def test_attribution_zero_only_for_defined_metrics(self):
        s = _base()
        out = attribute_covenants(s['und'], copy.deepcopy(s['doc']), s['dc'], groups())
        m = out['financial']['metrics']
        for name in ('probability_of_default_horizon', 'conditional_ead_borrower'):
            self.assertEqual(m[name]['contribution_per_group'], {'loose': 0.0, 'tight': 0.0})
        for name in ('exposure_at_default_total', 'expected_loss_borrower',
                     'expected_loss_lender'):
            self.assertEqual(m[name]['status'], 'undefined')
            self.assertIsNone(m[name]['contribution_per_group'])
            self.assertTrue(m[name]['reason'])
        self.assertTrue(out['financial']['attribution'].startswith(
            'exactly zero for the defined metrics'))
        self.assertTrue(out['financial']['structural_invariance'])

    def test_attribution_on_complete_population_asserts_defined_zeros(self):
        s = _base()
        out = attribute_covenants(s['obs'], copy.deepcopy(s['doc']), s['dc'], groups())
        self.assertEqual(out['financial']['attribution'], 'exactly zero for every group')
        self.assertEqual(len(out['financial']['metrics']), 5)
        for name, v in out['financial']['metrics'].items():
            self.assertEqual(v['status'], 'defined', name)
            self.assertEqual(v['contribution_per_group'], {'loose': 0.0, 'tight': 0.0}, name)


class TestShapleySerialization(unittest.TestCase):
    def test_num_never_raises_or_emits_nonfinite(self):
        huge = Fraction(10 ** 400, 3)
        n = _num(huge)
        self.assertIsNone(n['value'])
        self.assertFalse(n['float_representable'])
        self.assertEqual(Fraction(n['numerator'], n['denominator']), huge)   # exact preserved
        self.assertEqual(_num(Fraction(1, 4)), dict(numerator=1, denominator=4, value=0.25,
                                                    float_representable=True))
        json.dumps(n, allow_nan=False)

    def test_overflowing_difference_and_contribution_are_labelled_not_emitted(self):
        s = _base()
        big = Fraction(1.7e308)

        def fake(obs, cid, name):
            if name != 'test_failure':
                return None, 'unused'
            return (-big if obs.package.fingerprint == s['pk'].fingerprint else big), None
        with mock.patch.object(attr_mod, '_value', fake):
            out = attribute_covenants(s['obs'], copy.deepcopy(s['doc']), s['dc'], groups()[:1])
            r = out['outputs']['L1.test_failure']
            self.assertEqual(r['status'], 'attributed')
            self.assertFalse(r['total_change']['float_representable'])     # 3.4e308 overflows
            self.assertIsNone(r['total_change']['value'])
            self.assertEqual(Fraction(r['total_change']['numerator'],
                                      r['total_change']['denominator']), 2 * big)
            self.assertTrue(r['efficiency_exact'])
            self.assertEqual(r['contributions']['tight'], r['total_change'])
            json.dumps(out, allow_nan=False)
            verify_attribution(out, s['obs'], copy.deepcopy(s['doc']), s['dc'], groups()[:1])


class TestEstimatorConfiguration(unittest.TestCase):
    def test_unsupported_quantile_method_is_refused_everywhere(self):
        s = _base()
        bad = dict(quantile_method='linear interpolation')
        with self.assertRaises(CovenantReportError) as cm:
            build_content(s['obs'], bad)
        self.assertIn('unsupported quantile_method', str(cm.exception))
        with self.assertRaises(CovenantComparisonError):
            compare_packages(s['obs'], s['alt'], bad)
        for good in (None, dict(quantile_method=QUANTILE_METHOD)):
            build_content(s['obs'], good)

    def test_independently_supplied_configuration_is_verified(self):
        s = _base()
        rep = build_report(s['obs'], CFG)
        doc = json.loads(json.dumps(rep.to_document()))
        verify_report_document(doc, s['obs'])                          # from its own binding
        verify_report_document(doc, s['obs'], CFG)                     # as supplied
        with self.assertRaises(CovenantReportError):
            verify_report_document(doc, s['obs'], dict(quantiles=[0.0, 1.0]))
        with self.assertRaises(CovenantReportError):
            verify_report_document(doc, s['obs'], dict(quantile_method='x'))
        cmp = compare_packages(s['obs'], s['alt'], CFG)
        verify_comparison(cmp, s['obs'], s['alt'], CFG)
        with self.assertRaises(CovenantComparisonError):
            verify_comparison(cmp, s['obs'], s['alt'], dict(quantiles=[0.0, 1.0]))
        with self.assertRaises(CovenantComparisonError):
            verify_comparison(cmp, s['obs'], s['alt'], dict(quantile_method='x'))


if __name__ == '__main__':
    unittest.main()
