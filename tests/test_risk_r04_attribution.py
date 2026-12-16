"""RISK-R04: attribution and comparison identity - the same immutable notice inputs as the
verified baseline, empty-coalition baseline identity, alternative-endpoint identity, complete
integrity envelopes verified by deterministic re-derivation, structural invariance (not a
fabricated zero) where PD/EL are undefined, and comparable estimands only (synthetic data)."""
import copy
import unittest

from credit_engine.covenants.attribution import (CovenantAttributionError, attribute_covenants,
                                                 verify_attribution)
from credit_engine.covenants.compare import (CovenantComparisonError, compare_packages,
                                             verify_comparison)
from credit_engine.covenants.terms import CovenantPackage
from credit_engine.covenants.verified import observe_verified
from credit_engine.timing.identity import fingerprint
from tests.covenant_helpers import cov, with_refused
from tests.dated_risk_helpers import batch, recovery, shipped_contract

TH = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])   # noqa: E731
NO_CLOCKS = dict(notice_days=None, grace_days=0, cure_days=0, cure_anchor=None)
INPUTS = {'L1': dict(rule='assumed', days=2, accepted=True)}
OTHER = {'L1': dict(rule='assumed', days=9, accepted=True)}


def groups():
    return [dict(id='tight', changes=[dict(op='set_threshold_schedule', covenant_id='L1',
                                           value=TH(8.0)['schedule'])]),
            dict(id='loose', changes=[dict(op='set_threshold_schedule', covenant_id='L2',
                                           value=TH(7.5)['schedule'])])]


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(16, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.rs = recovery(cls.b)
        cls.doc = dict(schema='covenant_package_v2', covenants=[
            cov(id='L1', threshold=TH(10.0)),
            cov(id='L2', threshold=TH(10.0), breach=NO_CLOCKS)])
        cls.pk = CovenantPackage(cls.doc, cls.dc)
        cls.obs = observe_verified(cls.dc, cls.b, cls.rs, cls.pk, INPUTS)

    def attribute(self, **kw):
        kw.setdefault('inputs', INPUTS)
        return attribute_covenants(self.obs, copy.deepcopy(self.doc), self.dc, groups(), **kw)

    def alternative_package(self):
        d = copy.deepcopy(self.doc)
        d['covenants'][0]['threshold'] = TH(8.0)
        d['covenants'][1]['threshold'] = TH(7.5)
        return CovenantPackage(d, self.dc)


class TestAttributionIdentity(Base):
    def test_notice_inputs_default_to_the_verified_baseline(self):
        out = self.attribute(inputs=None)
        self.assertEqual(out['binding']['inputs'], fingerprint(INPUTS))
        self.assertEqual(out['coalitions'][0]['inputs'], fingerprint(INPUTS))
        self.assertEqual(out, self.attribute())

    def test_mismatched_notice_inputs_are_refused(self):
        for bad in (OTHER, {}, {'L1': dict(rule='assumed', days=2, accepted=False)}):
            with self.assertRaises(CovenantAttributionError) as cm:
                self.attribute(inputs=bad)
            self.assertIn('inputs differ', str(cm.exception))

    def test_empty_coalition_reproduces_the_verified_baseline(self):
        out = self.attribute()
        empty = out['coalitions'][0]
        self.assertEqual(empty['members'], [])
        self.assertEqual(empty['records'], self.obs.binding['records'])
        self.assertEqual(empty['package'], self.pk.fingerprint)
        self.assertEqual(out['coalitions'][0]['members'], [])

    def test_alternative_endpoint_identity(self):
        out = self.attribute()
        self.assertIn('not bound', out['alternative_endpoint']['status'])
        alt = observe_verified(self.dc, self.b, self.rs, self.alternative_package(), INPUTS)
        bound = self.attribute(alternative=alt)
        self.assertIn('independently verified', bound['alternative_endpoint']['status'])
        self.assertEqual(bound['alternative_endpoint']['alternative_records'],
                         alt.binding['records'])
        self.assertEqual(bound['outputs'], out['outputs'])         # same numbers, firmer binding
        self.assertEqual(bound['alternative_package'], alt.package.fingerprint)
        # a different package, different inputs or different records are refused
        d = copy.deepcopy(self.doc)
        d['covenants'][0]['threshold'] = TH(8.0)
        d['covenants'][1]['threshold'] = TH(7.5)
        d['covenants'][0]['threshold'] = TH(8.5)
        wrong = observe_verified(self.dc, self.b, self.rs, CovenantPackage(d, self.dc), INPUTS)
        with self.assertRaises(CovenantAttributionError):
            self.attribute(alternative=wrong)
        other_in = observe_verified(self.dc, self.b, self.rs, self.alternative_package(), OTHER)
        with self.assertRaises(CovenantAttributionError):
            self.attribute(alternative=other_in)
        with self.assertRaises(CovenantAttributionError):
            self.attribute(alternative=dict(fake=True))

    def test_envelope_carries_identities_estimator_and_methodology(self):
        out = self.attribute()
        self.assertEqual(out['schema'], 'V07-COVENANT-ATTRIBUTION-1')
        self.assertTrue(out['methodology'])
        self.assertEqual(len(out['coalitions']), 4)
        self.assertEqual([c['members'] for c in out['coalitions']],
                         [[], ['loose'], ['tight'], ['loose', 'tight']])
        self.assertEqual(out['estimator']['max_groups'], 6)
        self.assertEqual(out['group_definitions'][0]['id'], 'loose')
        body = {k: v for k, v in out.items() if k != 'fingerprint'}
        self.assertEqual(out['fingerprint'], fingerprint(body))

    def test_forged_envelope_fails_deterministic_reverification(self):
        out = self.attribute()
        self.assertEqual(verify_attribution(out, self.obs, copy.deepcopy(self.doc), self.dc,
                                            groups(), INPUTS), out)
        forged = copy.deepcopy(out)
        forged['outputs']['L1.test_failure']['contributions']['tight']['numerator'] += 1
        for rehash in (False, True):
            f = copy.deepcopy(forged)
            if rehash:
                f.pop('fingerprint')
                f['fingerprint'] = fingerprint(f)
            with self.assertRaises(CovenantAttributionError):
                verify_attribution(f, self.obs, copy.deepcopy(self.doc), self.dc, groups(), INPUTS)
        for field, value in (('methodology', 'x'), ('alternative_package', 'x'),
                             ('coalitions', []), ('estimator', {}), ('financial', {})):
            f = copy.deepcopy(out)
            f[field] = value
            f.pop('fingerprint')
            f['fingerprint'] = fingerprint(f)
            with self.assertRaises(CovenantAttributionError, msg=field):
                verify_attribution(f, self.obs, copy.deepcopy(self.doc), self.dc, groups(), INPUTS)
        with self.assertRaises(CovenantAttributionError):               # wrong groups
            verify_attribution(out, self.obs, copy.deepcopy(self.doc), self.dc, groups()[:1],
                               INPUTS)
        with self.assertRaises(CovenantAttributionError):
            verify_attribution('not a document', self.obs, copy.deepcopy(self.doc), self.dc,
                               groups(), INPUTS)

    def test_shape_and_budget_validation(self):
        for bad in (0, -1, True, 1.5, None, '64'):
            with self.assertRaises(CovenantAttributionError, msg=repr(bad)):
                self.attribute(max_evaluations=bad)
        with self.assertRaises(CovenantAttributionError):
            attribute_covenants(self.obs, copy.deepcopy(self.doc), self.dc, 'x')
        with self.assertRaises(CovenantAttributionError):
            attribute_covenants(self.obs, copy.deepcopy(self.doc), self.dc,
                                [dict(id='a', changes='none')])
        many = [dict(id=f'g{i}', changes=[dict(op='set_threshold_schedule', covenant_id='L2',
                                               value=TH(7.0 + i)['schedule'])]) for i in range(7)]
        with self.assertRaises(CovenantAttributionError):
            attribute_covenants(self.obs, copy.deepcopy(self.doc), self.dc, many)


class TestFinancialPopulation(Base):
    def test_defined_metrics_report_zero_and_invariance(self):
        fin = self.attribute()['financial']
        self.assertTrue(fin['structural_invariance'])
        for m in fin['metrics'].values():
            if m['status'] == 'defined':
                self.assertEqual(m['contribution_per_group'], {'loose': 0.0, 'tight': 0.0})
        if all(m['status'] == 'defined' for m in fin['metrics'].values()):
            self.assertEqual(fin['attribution'], 'exactly zero for every group')

    def test_financially_refused_population_is_not_a_numerical_zero(self):
        ref = with_refused(self.obs, [1, 4], self.b, self.dc)
        out = attribute_covenants(ref, copy.deepcopy(self.doc), self.dc, groups())
        fin = out['financial']
        self.assertTrue(fin['structural_invariance'])
        undefined = [k for k, m in fin['metrics'].items() if m['status'] == 'undefined']
        self.assertTrue(undefined)
        for k in undefined:
            self.assertIsNone(fin['metrics'][k]['contribution_per_group'])
            self.assertTrue(fin['metrics'][k]['reason'])
        self.assertTrue(fin['attribution'].startswith('structural invariance only'))
        # the refused paths stay in the covenant outputs' population
        for entry in out['coalitions']:
            self.assertEqual(entry['inputs'], ref.binding['inputs'])


class TestComparisonIdentity(Base):
    def test_verify_comparison_accepts_the_rederivation_and_rejects_forgeries(self):
        alt = observe_verified(self.dc, self.b, self.rs, self.alternative_package(), INPUTS)
        cmp = compare_packages(self.obs, alt)
        self.assertEqual(verify_comparison(cmp, self.obs, alt), cmp)
        for edit in (lambda d: d['covenants']['L1'].update(comparison_kind='forged_kind'),
                     lambda d: d.update(methodology='altered'),
                     lambda d: d['binding'].update(A=d['binding']['B'])):
            f = copy.deepcopy(cmp)
            edit(f)
            f.pop('fingerprint', None)
            f['fingerprint'] = fingerprint(f)
            with self.assertRaises(CovenantComparisonError):
                verify_comparison(f, self.obs, alt)
        with self.assertRaises(CovenantComparisonError):
            verify_comparison(cmp, self.obs, self.obs)               # other observations
        with self.assertRaises(CovenantComparisonError):
            verify_comparison([], self.obs, alt)

    def test_different_notice_assumptions_are_not_compared(self):
        other = observe_verified(self.dc, self.b, self.rs, self.pk, OTHER)
        out = compare_packages(self.obs, other)['covenants']['L1']
        self.assertEqual(out['status'], 'not_compared')
        self.assertIn('input', str(out).lower())

    def test_incompatible_definitions_refuse_outputs(self):
        d = copy.deepcopy(self.doc)
        d['covenants'][0]['rights'] = [dict(id='r', trigger='on_failed_test', termination='none',
                                            preconditions='unmodelled')]
        a = observe_verified(self.dc, self.b, self.rs, CovenantPackage(d, self.dc), INPUTS)
        d2 = copy.deepcopy(d)
        d2['covenants'][0]['rights'][0]['trigger'] = 'on_eod_determination'
        b = observe_verified(self.dc, self.b, self.rs, CovenantPackage(d2, self.dc), INPUTS)
        out = compare_packages(a, b)['covenants']['L1']
        right = [v for k, v in out['outputs'].items() if 'r' in k and 'right' in k]
        for r in right:
            self.assertIn(r['status'], ('refused', 'not_comparable'))

    def test_comparison_of_a_refused_population_is_flagged(self):
        a = with_refused(self.obs, [3], self.b, self.dc)
        out = compare_packages(a, a)
        row = out['covenants']['L1']['per_date']['rows'][0]
        self.assertFalse(row['complete'])
        statuses = {m['status'] for m in out['financial']['metrics'].values()}
        self.assertIn('undefined', statuses)


if __name__ == '__main__':
    unittest.main()
