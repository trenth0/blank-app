"""V06 correction cycle 1: V06-R01 (attribution evaluation integrity), V06-R02 (attribution
binding to its comparison), V06-R03 (special-case statistical disclosure)."""
import copy
import dataclasses
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from credit_engine.comparison import (AttributionError, ChangeGroup, ComparisonRefused, attribute,
                                      compare_outcomes)
from credit_engine.comparison.attribution import _build, _check_evaluation
from credit_engine.comparison.binding import attribution_fingerprint, execution_identity_digest
from credit_engine.comparison.uncertainty import difference_stats, incremental_distribution
from credit_engine.contracts import ChangeRequest, apply_change, financing_to_contract
from credit_engine.economics import path_set_economic_fingerprint
from credit_engine.paths.derive import derive_path_set
from credit_engine.paths import generate
from credit_engine.risk import evaluate_contract_outcomes
from tests.comparison_helpers import R1_A, R1_B, synthetic_set
from tests.helpers import REPO_ROOT
from tests.paths_helpers import ZERO_VOL, assumptions, settings

SET = dict(bootstrap_resamples=100)


def ch(fid, field, value):
    return ChangeRequest(operation='set_facility_term', facility_id=fid, field=field, value=value,
                         reason='test', requested_by='analyst')


def resolve(fp, assumption='Extra principal paid to the sponsor; opening cash unchanged.', dep=None):
    return ChangeRequest(operation='resolve_dependency', reason='documented', requested_by='analyst',
                         dependency_id=dep,
                         payload=dict(method='documented_assumption', economic_inputs_fingerprint=fp,
                                      analyst='analyst', reason='synthetic test', assumption=assumption))


SPREAD = lambda: ChangeGroup('spread', (ch('second_lien_tl', 'interest/cash_spread', 0.085),))  # noqa: E731
AMORT = lambda: ChangeGroup('amort', (ch('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05),))  # noqa: E731


class Engine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a = assumptions()
        cls.ps = generate(cls.a, settings(path_count=300, anchor_scenario='downside'))
        cls.v1 = financing_to_contract(cls.a['financing'], 'attr', 7)
        cls.fp = path_set_economic_fingerprint(cls.ps)
        cls.base = evaluate_contract_outcomes(cls.ps, cls.v1)

    def alt(self, groups, ps=None):
        v = _build(self.v1, groups, list(range(len(groups))))
        return v, evaluate_contract_outcomes(ps or self.ps, v)


class TestR01EvaluationIntegrity(Engine):
    def churn(self, tail):
        """Upsize, resolve, revert: net terms equal the baseline's, version state differs."""
        return ChangeGroup('churn', (ch('first_lien_tl', 'principal/opening_funded', 220.0), resolve(self.fp),
                                     ch('first_lien_tl', 'principal/opening_funded',
                                        200.0),
                                     *tail),
                           documentation='net-zero funding churn used to test cache identity')

    def test_churn_has_same_terms_as_baseline(self):
        g = self.churn([resolve(self.fp)])
        v = _build(self.v1, [g], [0])
        self.assertEqual(v.terms_fingerprint, self.v1.terms_fingerprint)
        self.assertNotEqual(v.version_fingerprint, self.v1.version_fingerprint)

    def test_unresolved_subset_does_not_inherit_feasible_baseline_evaluation(self):
        """Same terms as the (feasible, cached) baseline, but an open dependency remains:
        the subset must fail the gate, in either group order. Before the fix the terms-only
        cache key let it inherit the baseline's evaluation."""
        for order in (0, 1):
            churn = self.churn([])                    # second dependency left open
            groups = [churn, SPREAD()] if order == 0 else [SPREAD(), churn]
            with self.subTest(order=order), self.assertRaises(AttributionError) as ctx:
                attribute(self.v1, groups, self.ps)
            self.assertIn('V6-D10', str(ctx.exception))

    def test_wrong_fingerprint_resolution_is_infeasible(self):
        bad = ChangeGroup('churn', (ch('first_lien_tl', 'principal/opening_funded', 220.0),
                                    resolve('a' * 64)), documentation='resolution for other economic inputs')
        with self.assertRaises(AttributionError) as ctx:
            attribute(self.v1, [bad, SPREAD()], self.ps)
        self.assertIn('not resolved for these economic inputs', str(ctx.exception))

    def test_valid_resolution_with_same_terms_gets_its_own_evaluation(self):
        churn = self.churn([resolve(self.fp)])
        r = attribute(self.v1, [churn, SPREAD()], self.ps)
        rows = {tuple(x['groups']): x for x in r['feasibility']}
        self.assertTrue(all(x['feasible'] for x in rows.values()))
        base_row, churn_row = rows[()], rows[('churn',)]
        self.assertEqual(base_row['terms_fingerprint'], churn_row['terms_fingerprint'])
        self.assertNotEqual(base_row['version_fingerprint'], churn_row['version_fingerprint'])
        self.assertNotEqual(base_row['evaluation_fingerprint'], churn_row['evaluation_fingerprint'])
        self.assertNotEqual(base_row['outcome_set_fingerprint'], churn_row['outcome_set_fingerprint'])

    def test_every_subset_passes_the_gate_on_its_own_version(self):
        r = attribute(self.v1, [SPREAD(), AMORT()], self.ps)
        for row in r['feasibility']:
            self.assertIn('version_fingerprint', row)

    def test_cached_evaluation_of_another_version_is_refused(self):
        other = _build(self.v1, [SPREAD()], [0])
        with self.assertRaises(AttributionError) as ctx:
            _check_evaluation(self.base, other, self.fp, self.ps.metadata)
        self.assertIn('does not belong', str(ctx.exception))
        _check_evaluation(self.base, self.v1, self.fp, self.ps.metadata)      # its own version: fine

    def test_alternative_must_be_executable_without_acknowledgement(self):
        g = ChangeGroup('upsize', (ch('first_lien_tl', 'principal/opening_funded', 220.0), resolve(self.fp)),
                        documentation='upsize with resolution')
        unresolved = apply_change(self.v1, ch('first_lien_tl', 'principal/opening_funded', 220.0)).after
        full = _build(self.v1, [g], [0])
        self.assertEqual(unresolved.terms_fingerprint, full.terms_fingerprint)     # same terms ...
        with self.assertRaises(AttributionError) as ctx:                           # ... different basis
            attribute(self.v1, [g], self.ps, alternative=unresolved)
        self.assertIn('not executable', str(ctx.exception))
        self.assertTrue(attribute(self.v1, [g], self.ps, alternative=full)['reproduces_alternative'])

    def test_alternative_with_different_documented_assumption_is_refused(self):
        g = ChangeGroup('upsize', (ch('first_lien_tl', 'principal/opening_funded', 220.0), resolve(self.fp)),
                        documentation='upsize with resolution')
        other = _build(self.v1, [ChangeGroup('upsize', (
            ch('first_lien_tl', 'principal/opening_funded', 220.0),
            resolve(self.fp, assumption='A different documented assumption.')),
            documentation='upsize')], [0])
        with self.assertRaises(AttributionError) as ctx:
            attribute(self.v1, [g], self.ps, alternative=other)
        self.assertIn('resolved economic dependencies', str(ctx.exception))

    def test_alternative_of_another_contract_id_is_refused(self):
        spread = _build(self.v1, [SPREAD()], [0])
        other_id = financing_to_contract(self.a['financing'], 'other-id', 7)
        other = apply_change(other_id, ch('second_lien_tl', 'interest/cash_spread', 0.085)).after
        self.assertEqual(spread.terms_fingerprint, other.terms_fingerprint)
        with self.assertRaises(AttributionError) as ctx:
            attribute(self.v1, [SPREAD()], self.ps, alternative=other)
        self.assertIn('different contract id', str(ctx.exception))

    def test_dependencies_are_never_acknowledged(self):
        r = attribute(self.v1, [SPREAD()], self.ps)
        self.assertEqual(r['basis']['acknowledgements'], dict(unexecuted_covenants=False, dependencies=False))


class TestR02Binding(Engine):
    def setUp(self):
        self.groups = [SPREAD(), AMORT()]
        self.v2, self.alt_set = self.alt(self.groups)
        self.att = attribute(self.v1, self.groups, self.ps, alternative=self.v2)

    def attach(self, base, alt, att, label='x', settings_=None):
        return compare_outcomes(base, [alt], [label], settings_ or SET, {label: att})

    def refused(self, *args, **kw):
        with self.assertRaises(ComparisonRefused) as ctx:
            self.attach(*args, **kw)
        return str(ctx.exception)

    def test_matching_attribution_attaches_and_reconciles(self):
        doc = self.attach(self.base, self.alt_set, self.att)
        e = doc['alternatives'][0]
        self.assertEqual(e['attribution']['fingerprint'], self.att['fingerprint'])
        for lvl in ('lender', 'borrower'):
            self.assertAlmostEqual(e['attribution'][lvl]['total']['estimate'],
                                   e['metrics'][lvl]['expected_loss']['delta'], places=10)
        b = self.att['basis']
        self.assertEqual(b['baseline']['version_fingerprint'], self.v1.version_fingerprint)
        self.assertEqual(b['alternative']['terms_fingerprint'], self.v2.terms_fingerprint)
        self.assertEqual(b['path_set']['path_set_fingerprint'], self.ps.metadata['path_set_fingerprint'])

    def test_independent_reference_for_totals_and_endpoints(self):
        """Plain re-computation from the outcome objects (no comparison code)."""
        n = len(self.base.outcomes)
        for level, attr in (('lender', 'lender_claim_loss'), ('borrower', 'claim_loss')):
            ref = sum(getattr(b, attr) - getattr(a, attr)
                      for a, b in zip(self.base.outcomes, self.alt_set.outcomes)) / n
            self.assertAlmostEqual(self.att[level]['total']['estimate'], ref, places=12)
            comps = self.att[level]['shapley']['value']['components']
            self.assertAlmostEqual(sum(c['estimate'] for c in comps.values()), ref, places=10)
        b = self.att['basis']
        self.assertEqual(b['baseline']['outcome_set_fingerprint'], self.base.set_fingerprint)
        self.assertEqual(b['alternative']['execution_identity_digest'],
                         execution_identity_digest(self.alt_set.metadata['contract']))

    def test_unrelated_valid_attribution_is_refused(self):
        msg = self.refused(self.base, self.alt_set, attribute(self.v1, [SPREAD()], self.ps))
        self.assertIn('alternative terms fingerprint differs', msg)

    def test_not_an_attribution_result(self):
        self.assertIn('not an attribution result', self.refused(self.base, self.alt_set, {}))
        self.assertIn('not an attribution result', self.refused(self.base, self.alt_set, {'lender': {}}))

    def test_swapped_baseline_and_alternative(self):
        msg = self.refused(self.alt_set, self.base, self.att)
        self.assertIn('baseline version fingerprint differs', msg)

    def test_swapped_alternatives_between_labels(self):
        other = attribute(self.v1, [SPREAD()], self.ps)
        v_s, set_s = self.alt([SPREAD()])
        doc = compare_outcomes(self.base, [self.alt_set, set_s], ['both', 'spread'], SET,
                               {'both': self.att, 'spread': other})
        self.assertEqual(len(doc['alternatives']), 2)
        with self.assertRaises(ComparisonRefused):
            compare_outcomes(self.base, [self.alt_set, set_s], ['both', 'spread'], SET,
                             {'both': other, 'spread': self.att})

    def test_different_path_set(self):
        ps2 = generate(self.a, settings(path_count=300, anchor_scenario='downside', seed=99))
        base2, alt2 = evaluate_contract_outcomes(ps2, self.v1), evaluate_contract_outcomes(ps2, self.v2)
        msg = self.refused(base2, alt2, self.att)
        self.assertIn('verified path set fingerprint differs', msg)

    def test_different_economic_inputs(self):
        cash = self.ps.metadata['inputs']['company']['opening_cash']
        derived = derive_path_set(self.ps, {'company.opening_cash': cash + 5.0}, reason='test',
                                  analyst='tester')
        base2, alt2 = evaluate_contract_outcomes(derived, self.v1), evaluate_contract_outcomes(derived, self.v2)
        self.assertEqual(compare_outcomes(base2, [alt2], ['x'], SET)['alternatives'][0]['kind'], 'pure_contract')
        msg = self.refused(base2, alt2, self.att)
        self.assertIn('economic inputs (baseline) differs', msg)
        self.assertIn('economic inputs (alternative) differs', msg)
        self.assertIn('path-set input fingerprint differs', msg)
        self.assertIn('does not reconcile', msg)

    def test_different_contract_with_same_id(self):
        fin = copy.deepcopy(self.a['financing'])
        next(f for f in fin['facilities'] if f['id'] == 'first_lien_tl')['amortization_pct'] = 0.04
        v_other = financing_to_contract(fin, 'attr', 7)                  # same contract id, other terms
        base2 = evaluate_contract_outcomes(self.ps, v_other)
        alt2 = evaluate_contract_outcomes(self.ps, _build(v_other, self.groups, [0, 1]))
        msg = self.refused(base2, alt2, self.att)
        self.assertIn('baseline version fingerprint differs', msg)

    def test_incompatible_settings(self):
        self.assertIn('attribution settings differ',
                      self.refused(self.base, self.alt_set, self.att, settings_=dict(SET, confidence=0.9)))
        self.assertIn('attribution settings differ',
                      self.refused(self.base, self.alt_set, self.att,
                                   settings_=dict(SET, rare_event_threshold=30)))

    def test_covenant_acknowledgement_mismatch(self):
        # an attribution computed without acknowledgement cannot attach to an acknowledged run
        # (here: acknowledgement is a recorded part of the execution basis)
        att = copy.deepcopy(self.att)
        att['basis']['acknowledgements']['unexecuted_covenants'] = True
        att['fingerprint'] = attribution_fingerprint(att)
        self.assertIn('covenant acknowledgement differs', self.refused(self.base, self.alt_set, att))

    def test_edited_result_and_inconsistent_totals(self):
        edited = copy.deepcopy(self.att)
        edited['lender']['total']['estimate'] += 1.0
        self.assertIn('fingerprint does not match', self.refused(self.base, self.alt_set, edited))
        edited['fingerprint'] = attribution_fingerprint(edited)        # fingerprint repaired, total still wrong
        self.assertIn('does not reconcile', self.refused(self.base, self.alt_set, edited))
        edited = copy.deepcopy(self.att)
        edited['borrower']['total']['estimate'] += 1.0
        edited['fingerprint'] = attribution_fingerprint(edited)
        self.assertIn('borrower attribution total', self.refused(self.base, self.alt_set, edited))

    def test_economic_or_combined_comparison_still_refused(self):
        other = evaluate_contract_outcomes(self.ps, financing_to_contract(self.a['financing'], 'other', 7))
        with self.assertRaises(ValueError):
            self.attach(self.base, other, self.att)

    def test_cli_mismatched_groups_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sim = REPO_ROOT / 'simulate.py'
            st = json.loads((REPO_ROOT / 'examples' / 'simulation_example.json').read_text())
            st.update(path_count=100, anchor_scenario='downside')
            (tmp / 's.json').write_text(json.dumps(st))
            run = lambda *args: subprocess.run([sys.executable, str(sim), *args], cwd=REPO_ROOT,  # noqa: E731
                                               capture_output=True, text=True)
            self.assertEqual(run('generate', '--settings', str(tmp / 's.json'), '--assumptions',
                                 str(REPO_ROOT / 'examples' / 'risk' / 'economic_inputs.json'),
                                 '--output', str(tmp / 'ps')).returncode, 0)
            from credit_engine.contracts import ContractVersion
            base_path = REPO_ROOT / 'examples' / 'risk' / 'contract_v1.json'
            base = ContractVersion(json.loads(base_path.read_text()))
            spread = dict(operation='set_facility_term', reason='x', requested_by='a',
                          facility_id='second_lien_tl', field='interest/cash_spread', value=0.085)
            amort = dict(operation='set_facility_term', reason='x', requested_by='a',
                         facility_id='first_lien_tl', field='amortization/pct_of_original_per_year', value=0.05)
            alt = apply_change(base, ChangeRequest(**spread)).after
            (tmp / 'alt.json').write_text(json.dumps(alt.document()))
            (tmp / 'wrong.json').write_text(json.dumps([dict(id='amort', changes=[amort])]))
            r = run('compare', '--path-set', str(tmp / 'ps'), '--baseline', str(base_path), '--alternative',
                    f'wider={tmp / "alt.json"}', '--attribution', f'wider={tmp / "wrong.json"}',
                    '--output', str(tmp / 'out'))
            self.assertNotEqual(r.returncode, 0)
            self.assertIn('does not reproduce', r.stderr + r.stdout)
            self.assertFalse((tmp / 'out' / 'comparison.json').exists())


def spec(n, inc=0, dec=0, size=10.0):
    """(baseline, alternative) specs: `inc` paths lose more, `dec` paths lose less."""
    a, b = [], []
    for i in range(n):
        a.append((1, 100.0, 50.0))
        b.append((1, 100.0, 50.0 + size) if i < inc else (1, 100.0, 50.0 - size) if i < inc + dec else (1, 100.0, 50.0))
    return a, b


class TestR03Disclosure(unittest.TestCase):
    def doc(self, a, b, terms=('0', '1'), det=False, n_alts=1, resamples=100):
        A = synthetic_set(a, terms[0], deterministic=det)
        B = synthetic_set(b, terms[1], deterministic=det)
        return compare_outcomes(A, [B] * n_alts, [f'alt{i}' for i in range(n_alts)], dict(bootstrap_resamples=resamples))

    def test_deterministic_nonzero_change_suppresses_sampling_intervals(self):
        a, b = spec(30, inc=30, size=5.0)
        doc = self.doc(a, b, det=True)
        dist = doc['alternatives'][0]['incremental_loss_distribution']['lender']
        self.assertEqual(dist['state'], 'deterministic_sample')
        self.assertEqual(dist['probability_of_increase']['interval']['reason'], 'deterministic_sample')
        self.assertEqual((dist['flags'], dist['probability_of_increase']['flags'],
                          dist['worst_1pct_mean_increase']['flags']), ([], [], []))
        self.assertGreater(dist['mean'], 0)
        self.assertEqual(doc['bootstrap']['reason'], 'deterministic_sample')

    def test_identical_configuration_on_stochastic_paths(self):
        a, _ = spec(40, inc=5)
        doc = self.doc(a, a, terms=('0', '0'), n_alts=1)
        e = doc['alternatives'][0]
        self.assertEqual(e['kind'], 'identical')
        d = e['incremental_loss_distribution']['lender']
        self.assertEqual(d['state'], 'identical_configuration')
        self.assertEqual(d['probability_of_increase']['interval']['reason'], 'identical_comparison')
        self.assertEqual(d['flags'], [])
        for name, iv in doc['bootstrap']['value']['intervals']['alt0'].items():
            self.assertEqual(iv['reason'], 'identical_comparison', name)

    def test_identical_alternative_next_to_a_changed_one_keeps_shared_bootstrap_for_the_changed_one(self):
        a, b = spec(60, inc=25)
        A, B, same = synthetic_set(a, '0'), synthetic_set(b, '1'), synthetic_set(a, '0')
        doc = compare_outcomes(A, [B, same], ['changed', 'same'], dict(bootstrap_resamples=200, bonferroni=True))
        iv = doc['bootstrap']['value']['intervals']
        self.assertIsNotNone(iv['changed']['lender_expected_loss']['value'])
        self.assertEqual(iv['same']['lender_expected_loss']['reason'], 'identical_comparison')
        alone = compare_outcomes(A, [B], ['changed'], dict(bootstrap_resamples=200))
        self.assertEqual(alone['bootstrap']['value']['intervals']['changed']['lender_expected_loss']['value']['lower'],
                         iv['changed']['lender_expected_loss']['value']['lower'])

    def test_zero_observed_differences_in_a_stochastic_sample_is_not_certainty(self):
        a, _ = spec(40)
        doc = self.doc(a, a, terms=('0', '1'))              # different contracts, coincident outcomes
        e = doc['alternatives'][0]
        self.assertEqual(e['kind'], 'pure_contract')
        z = 'zero_observed_differences_not_proof_of_zero_effect'
        self.assertIn(z, e['uncertainty']['expected_loss']['lender']['flags'])
        d = e['incremental_loss_distribution']['lender']
        self.assertEqual(d['state'], 'stochastic_sample')
        self.assertIn(z, d['flags'])
        self.assertIn('unreliable_few_changed_paths', d['quantile_flags'])
        self.assertIsNotNone(d['probability_of_increase']['interval']['value'])
        bs = doc['bootstrap']['value']['intervals']['alt0']['lender_expected_loss']['value']
        self.assertIn('zero_width_not_certainty', bs['flags'])
        self.assertIn(z, bs['flags'])
        fr = e['uncertainty']['frequencies']['borrower_default']
        self.assertIn('no_discordant_paths', fr['flags'])

    def test_rare_increases_with_many_decreases(self):
        a, b = spec(100, inc=3, dec=30)
        d = self.doc(a, b)['alternatives'][0]['incremental_loss_distribution']['lender']
        self.assertIn('unreliable_rare_increases', d['flags'])
        self.assertNotIn('unreliable_few_changed_paths', d['flags'])          # 33 >= 20 paths changed
        self.assertIn('unreliable_rare_increases', d['probability_of_increase']['flags'])
        self.assertNotIn('unreliable_rare_increases', d['quantile_flags'])
        self.assertIn('unreliable_insufficient_loss_increases', d['worst_1pct_mean_increase']['flags'])

    def test_independent_reference_for_distribution_counts(self):
        a, b = spec(100, inc=3, dec=30)
        d = self.doc(a, b)['alternatives'][0]['incremental_loss_distribution']['lender']
        diffs = [0.1 * (y[2] - x[2]) for x, y in zip(a, b)]    # plain lender-share (0.1) loss differences
        self.assertEqual((d['increased'], d['decreased']),
                         (sum(v > 0 for v in diffs), sum(v < 0 for v in diffs)))
        self.assertAlmostEqual(d['mean'], sum(diffs) / len(diffs), places=12)
        self.assertAlmostEqual(d['probability_of_increase']['estimate'], 3 / 100, places=12)

    def test_plenty_of_changes_has_no_rare_flags(self):
        a, b = spec(200, inc=60, dec=60)
        d = self.doc(a, b)['alternatives'][0]['incremental_loss_distribution']['lender']
        self.assertEqual((d['flags'], d['quantile_flags']), ([], []))

    def test_single_path_sample(self):
        a, b = spec(1, inc=1)
        doc = self.doc(a, b)
        d = doc['alternatives'][0]['incremental_loss_distribution']['lender']
        self.assertIn('single_path_sample', d['flags'])
        self.assertIn('unreliable_few_changed_paths', d['flags'])
        self.assertEqual(doc['alternatives'][0]['uncertainty']['expected_loss']['lender']['standard_error']['reason'],
                         'fewer_than_two_paths')

    def test_constant_nonzero_difference_gets_zero_width_flag(self):
        out = difference_stats([2.0] * 30, 0.95, 20)
        self.assertEqual(out['interval']['value']['lower'], out['interval']['value']['upper'])
        self.assertIn('zero_width_interval_not_certainty', out['flags'])
        ok = difference_stats([2.0, 1.0] * 15, 0.95, 20)
        self.assertNotIn('zero_width_interval_not_certainty', ok['flags'])

    def test_direct_special_case_states(self):
        a, b = [0.0] * 30, [1.0] * 30
        self.assertEqual(incremental_distribution(a, b, 0.95, 20, identical=True)['probability_of_increase']
                         ['interval']['reason'], 'identical_comparison')
        self.assertEqual(incremental_distribution(a, b, 0.95, 20, deterministic=True)['probability_of_increase']
                         ['interval']['reason'], 'deterministic_sample')
        self.assertIn('value', incremental_distribution(a, b, 0.95, 20)['probability_of_increase']['interval'])

    def test_real_zero_volatility_engine_comparison(self):
        a = assumptions()
        ps = generate(a, settings(path_count=30, volatility=ZERO_VOL, anchor_scenario='downside'))
        v1 = financing_to_contract(a['financing'], 'z', 7)
        v2 = apply_change(v1, ch('second_lien_tl', 'interest/cash_spread', 0.12)).after
        e = compare_outcomes(evaluate_contract_outcomes(ps, v1), [evaluate_contract_outcomes(ps, v2)],
                             ['wider'], SET)['alternatives'][0]
        d = e['incremental_loss_distribution']['lender']
        self.assertEqual(d['state'], 'deterministic_sample')
        self.assertEqual(d['probability_of_increase']['interval']['reason'], 'deterministic_sample')


if __name__ == '__main__':
    unittest.main()
