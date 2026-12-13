"""V042-CONTRACTS: legacy conversion, exact financial equivalence (deterministic and
stochastic), structured change requests, version lineage, preservation of operating
paths, randomized round trips and planted adapter defects. Synthetic data only."""
import copy
import json
import random
import subprocess
import sys
import unittest
from unittest import mock

from credit_engine import build_financing, check_result, forecast, load_assumptions
from credit_engine.contracts import (ChangeRequest, ContractChangeError, ContractVersion,
                                     UnsupportedContractError, apply_change, contract_to_financing,
                                     evaluate_contract_path, financing_to_contract,
                                     forecast_contract, verify_lineage)
from credit_engine.contracts import adapter as adapter_module
from credit_engine.contracts.hashing import canonical_json, sha256
from tests.contract_helpers import minimal, synthetic
from tests.helpers import REPO_ROOT, SHIPPED_ASSUMPTIONS, UNITRANCHE, load as load_json, v3
from validation.stress_campaign import random_structure

V02_EXAMPLE = REPO_ROOT / 'examples' / 'v0_2_assumptions.json'
ACK = dict(acknowledge_unexecuted_covenants=True)


def same(test, r1, r2):
    test.assertEqual(r1.rows, r2.rows)
    test.assertEqual(r1.facility_rows, r2.facility_rows)
    test.assertEqual(r1.scenario, r2.scenario)


class TestLegacyConversionAndEquivalence(unittest.TestCase):
    def cases(self):
        shipped = load_assumptions(SHIPPED_ASSUMPTIONS)
        yield 'shipped', shipped, shipped['financing']
        yield 'unitranche', shipped, load_json(UNITRANCHE)['financing']
        v02 = load_assumptions(V02_EXAMPLE)                 # V0.2 converted by the legacy layer
        yield 'v0.2 example', v02, v02['financing']

    def test_round_trip_is_exact(self):
        for name, a, fin in self.cases():
            with self.subTest(name):
                c = financing_to_contract(fin, f'legacy-{name.replace(" ", "-").replace(".", "")}',
                                          a['forecast_years'])
                back = contract_to_financing(c, a['forecast_years'])
                self.assertEqual(build_financing(back, a['forecast_years']),
                                 build_financing(fin, a['forecast_years']))
                again = financing_to_contract(back, c.contract_id, a['forecast_years'])
                self.assertEqual(again.terms_fingerprint, c.terms_fingerprint)

    def test_deterministic_outcomes_identical_for_every_shipped_scenario(self):
        for name, a, fin in self.cases():
            c = financing_to_contract(fin, 'equivalence-001', a['forecast_years'])
            for scenario in a['scenarios']:
                with self.subTest(case=name, scenario=scenario):
                    direct = forecast(a, scenario, financing=fin)
                    via, trace = forecast_contract(a, scenario, c)
                    same(self, direct, via)
                    self.assertEqual(check_result(a, via, financing=fin), [])
                    self.assertEqual(trace['terms_fingerprint'], c.terms_fingerprint)
                    self.assertEqual(trace['mode'], 'deterministic')

    def test_stochastic_outcomes_identical_and_paths_independent_of_contract(self):
        from credit_engine.paths import evaluate_path, generate
        from tests.paths_helpers import assumptions, settings
        a = assumptions()
        ps = generate(a, settings(path_count=25))
        fingerprint = ps.metadata['path_set_fingerprint']
        for fin in (a['financing'], load_json(UNITRANCHE)['financing']):
            c = financing_to_contract(fin, 'stochastic-equivalence', ps.forecast_years)
            for pid in ps.path_ids:
                direct = evaluate_path(ps, pid, fin)
                via, trace = evaluate_contract_path(ps, pid, c)
                same(self, direct, via)
            self.assertEqual(trace['path_set_fingerprint'], fingerprint)
            self.assertEqual(trace['paths_methodology_version'], ps.metadata['methodology_version'])
        # Path generation never reads financing: a different structure gives the same set.
        other = copy.deepcopy(a)
        other['financing'] = load_json(UNITRANCHE)['financing']
        self.assertEqual(generate(other, settings(path_count=25)).metadata['path_set_fingerprint'],
                         fingerprint)
        self.assertEqual(ps.metadata['path_set_fingerprint'], fingerprint)

    def test_synthetic_contract_executes_supported_terms(self):
        c = synthetic()
        a = v3(years=7)
        a['company'].update(opening_revenue=300.0, opening_cash=30.0, minimum_cash=10.0)
        a['scenarios']['test']['operating']['ebitda_margin'] = 0.25
        fin = contract_to_financing(c, 7, **ACK)
        result, trace = forecast_contract(a, 'test', c, **ACK)
        same(self, result, forecast(a, 'test', financing=fin))
        self.assertEqual(sorted(trace['unexecuted_covenants']),
                         ['internal_leverage_watch', 'min_ebitda_eod', 'net_leverage_maintenance'])
        self.assertTrue(trace['acknowledgements']['unexecuted_covenants'])
        # Hand check, year 1: second-lien PIK = 2% x 50 = 1.0 capitalised; first lien
        # cash interest = (max(5%, 0.5%) + 4.5%) x 200 = 19.0.
        y1 = {f['facility_id']: f for f in result.facility_rows if f['year'] == 1}
        self.assertAlmostEqual(y1['second_lien_tl']['pik_interest'], 1.0, places=12)
        self.assertAlmostEqual(y1['first_lien_tl']['cash_interest'], 19.0, places=12)

    def test_randomized_round_trips(self):
        rng = random.Random(20261213)
        for i in range(150):
            years = rng.randint(1, 8)
            fin = random_structure(rng, years)
            with self.subTest(case=i):
                c = financing_to_contract(fin, f'random-{i:03d}', years)
                back = contract_to_financing(c, years)
                self.assertEqual(build_financing(back, years), build_financing(fin, years))

    def test_contract_layer_does_not_import_numpy(self):
        code = ('import sys; import credit_engine.contracts as c; '
                'from credit_engine import load_assumptions; '
                f'a = load_assumptions({str(SHIPPED_ASSUMPTIONS)!r}); '
                'c.forecast_contract(a, "base", c.financing_to_contract(a["financing"], "x", 7)); '
                'print("numpy" in sys.modules)')
        out = subprocess.run([sys.executable, '-c', code], cwd=REPO_ROOT, capture_output=True,
                             text=True, check=True)
        self.assertEqual(out.stdout.strip(), 'False')

    def test_hashing_matches_path_layer_definition(self):
        from credit_engine.paths.generator import canonical_json as cj, sha256 as sh
        obj = {'b': [1, 2.5, None], 'a': {'z': True, 'y': 'é'}}
        self.assertEqual(canonical_json(obj), cj(obj))
        self.assertEqual(sha256(canonical_json(obj)), sh(cj(obj)))


class TestPlantedAdapterDefects(unittest.TestCase):
    """Mutations of the adapter must be caught by the equivalence checks above."""

    @staticmethod
    def cases():
        """Shipped inputs plus a low-rate case in which the floors bind."""
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        yield a, a['financing']
        low = v3(years=3, reference_rate=0.0)
        low['financing']['facilities'][0].update(rate_floor=0.01, cash_spread=0.04)
        yield low, low['financing']

    def detected(self, patch_fn):
        original = adapter_module.contract_to_financing

        def mutated(*args, **kw):
            fin = original(*args, **kw)
            patch_fn(fin)
            return fin
        for a, fin in self.cases():
            c = financing_to_contract(fin, 'mutation-001', a['forecast_years'])
            for scenario in a['scenarios']:
                direct = forecast(a, scenario, financing=fin)
                with mock.patch.object(adapter_module, 'contract_to_financing', mutated):
                    via, _ = adapter_module.forecast_contract(a, scenario, c)
                if via.rows != direct.rows or via.facility_rows != direct.facility_rows:
                    return True
        return False

    def test_harness_does_not_flag_a_correct_adapter(self):
        self.assertFalse(self.detected(lambda fin: None))

    def test_mutations_detected(self):
        def drop_floor(fin):
            for f in fin['facilities']:
                f['rate_floor'] = 0.0

        def swap_priorities(fin):
            fs = fin['facilities']
            fs[0]['repayment_priority'], fs[-1]['repayment_priority'] = \
                fs[-1]['repayment_priority'], fs[0]['repayment_priority']

        def drop_pik(fin):
            for f in fin['facilities']:
                f['pik_rate'] = 0.0

        def halve_sweep(fin):
            fin['cash_sweep']['pct'] /= 2

        def reverse_order(fin):
            fin['facilities'].reverse()
        mutations = {'drop_pik': drop_pik, 'halve_sweep': halve_sweep,
                     'swap_priorities': swap_priorities, 'drop_floor': drop_floor}
        shipped = load_assumptions(SHIPPED_ASSUMPTIONS)['financing']
        if sum(f['type'] == 'revolver' for f in shipped['facilities']) > 1:
            mutations['reverse_order'] = reverse_order
        for name, fn in mutations.items():
            with self.subTest(name):
                self.assertTrue(self.detected(fn), f'{name} not detected')


class TestChangeRequests(unittest.TestCase):
    def setUp(self):
        self.v1 = synthetic()

    def change(self, version=None, **kw):
        kw.setdefault('reason', 'Synthetic negotiation scenario')
        kw.setdefault('requested_by', 'synthetic-analyst-1')
        return apply_change(version or self.v1, ChangeRequest(**kw))

    def test_change_spread(self):
        r = self.change(operation='set_facility_term', facility_id='first_lien_tl',
                        field='interest/cash_spread', value=0.0475)
        self.assertEqual(r.diff, (('/terms/facilities/first_lien_tl/interest/cash_spread', 0.045, 0.0475),))
        self.assertEqual(r.dependencies, ())
        v2 = r.after
        self.assertEqual(v2.version_number, 2)
        self.assertEqual(v2.parent_version_fingerprint, self.v1.version_fingerprint)
        self.assertEqual(self.v1.terms['facilities'][1]['interest']['cash_spread'], 0.045)   # untouched
        self.assertEqual(v2.document()['version']['change_log'][-1]['changed_paths'],
                         ['/terms/facilities/first_lien_tl/interest/cash_spread'])
        self.assertEqual(verify_lineage([self.v1, v2]), [])
        # Provenance for the changed term is kept and marked superseded; others untouched.
        recs = {p['id']: p for p in v2.document()['provenance']}
        self.assertEqual(recs['p04']['superseded_in_version'], 2)
        self.assertIsNone(recs['p02'].get('superseded_in_version'))
        self.assertEqual(len(recs), len(self.v1.document()['provenance']))

    def test_change_opening_amount_flags_sources_and_uses(self):
        r = self.change(operation='set_facility_term', facility_id='first_lien_tl',
                        field='principal/opening_funded', value=220.0)
        self.assertEqual([d['kind'] for d in r.dependencies], ['sources_and_uses'])
        self.assertEqual(r.after.open_dependencies[0]['id'], 'v2-sources-and-uses')
        with self.assertRaises(UnsupportedContractError) as ctx:
            contract_to_financing(r.after, 7, **ACK)
        self.assertIn('open dependencies', str(ctx.exception))
        fin = contract_to_financing(r.after, 7, acknowledge_dependencies=True, **ACK)
        self.assertEqual(fin['facilities'][1]['opening_principal'], 220.0)

    def test_operating_paths_and_forecasts_never_change(self):
        from credit_engine.paths import generate
        from tests.paths_helpers import assumptions, settings
        a = assumptions()
        a_before = copy.deepcopy(a)
        ps = generate(a, settings(path_count=8))
        fp = ps.metadata['path_set_fingerprint']
        v1 = financing_to_contract(a['financing'], 'paths-preserved', 7)
        fid = v1.terms['facilities'][-1]['id']
        v2 = apply_change(v1, ChangeRequest(
            operation='set_facility_term', facility_id=fid, field='principal/opening_funded',
            value=v1.terms['facilities'][-1]['principal']['opening_funded'] + 10.0,
            reason='Larger tranche', requested_by='synthetic-analyst-1')).after
        for v in (v1, v2):
            for pid in ps.path_ids:
                evaluate_contract_path(ps, pid, v, acknowledge_dependencies=True)
            forecast_contract(a, 'base', v, acknowledge_dependencies=True)
        self.assertEqual(ps.metadata['path_set_fingerprint'], fp)
        self.assertEqual(a, a_before)
        r1, t1 = evaluate_contract_path(ps, ps.path_ids[0], v1)
        r2, t2 = evaluate_contract_path(ps, ps.path_ids[0], v2, acknowledge_dependencies=True)
        self.assertEqual(t1['path_set_fingerprint'], t2['path_set_fingerprint'])
        self.assertNotEqual(t1['terms_fingerprint'], t2['terms_fingerprint'])
        self.assertEqual([r['revenue'] for r in r1.rows], [r['revenue'] for r in r2.rows])
        self.assertEqual(t2['acknowledged_dependencies'], ['v2-sources-and-uses'])

    def test_modify_pik_provision(self):
        r = self.change(operation='set_interest_provision', facility_id='second_lien_tl',
                        payload=dict(reference_rate='scenario_reference_rate', cash_spread=0.065,
                                     rate_floor=0.005, policy='scheduled_pik', pik_rate=0.03))
        self.assertEqual(r.diff, (('/terms/facilities/second_lien_tl/interest/pik_rate', 0.02, 0.03),))
        self.assertEqual(contract_to_financing(r.after, 7, **ACK)['facilities'][2]['pik_rate'], 0.03)
        toggle = self.change(operation='set_interest_provision', facility_id='second_lien_tl',
                             payload=dict(reference_rate='scenario_reference_rate', cash_spread=0.065,
                                          rate_floor=0.005, policy='conditional_pik_toggle',
                                          pik_rate=0.03, toggle_condition='borrower_election',
                                          max_toggle_periods=2))
        self.assertTrue(toggle.after.is_valid)                      # representable
        self.assertRaises(UnsupportedContractError, contract_to_financing, toggle.after, 7, **ACK)
        with self.assertRaises(ContractChangeError):                # not via a single field
            self.change(operation='set_facility_term', facility_id='second_lien_tl',
                        field='interest/pik_rate', value=0.03)

    def test_covenant_add_remove_threshold(self):
        cov = dict(id='min_liquidity', category='maintenance_covenant', metric='minimum_liquidity',
                   operator='>=', threshold=10.0, test_frequency='annual',
                   consequences=[dict(action='borrowing_block')])
        added = self.change(operation='add_covenant', payload=cov)
        self.assertTrue(all(p.startswith('/terms/covenants/min_liquidity') for p, _, _ in added.diff))
        self.assertRaises(ContractChangeError, self.change, version=added.after,
                          operation='add_covenant', payload=cov)
        thr = self.change(version=added.after, operation='set_covenant_threshold',
                          covenant_id='net_leverage_maintenance', value=6.5)
        self.assertEqual(thr.diff, (('/terms/covenants/net_leverage_maintenance/threshold/schedule',
                                     [dict(from_year=1, value=7.0)], [dict(from_year=1, value=6.5)]),))
        removed = self.change(version=thr.after, operation='remove_covenant', covenant_id='min_ebitda_eod')
        self.assertNotIn('min_ebitda_eod', [c['id'] for c in removed.after.terms['covenants']])
        self.assertEqual(verify_lineage([self.v1, added.after, thr.after, removed.after]), [])
        self.assertRaises(ContractChangeError, self.change, operation='remove_covenant', covenant_id='nope')
        bad = dict(cov, id='bad', metric='custom_formula')
        self.assertRaises(ContractChangeError, self.change, operation='add_covenant', payload=bad)

    def test_replace_structure(self):
        new_terms = ContractVersion(minimal()).terms
        r = self.change(operation='replace_structure', payload=new_terms)
        self.assertEqual(r.after.terms_fingerprint, ContractVersion(minimal()).terms_fingerprint)
        self.assertEqual([d['kind'] for d in r.dependencies], ['sources_and_uses'])
        superseded = [p for p in r.after.document()['provenance'] if p.get('superseded_in_version')]
        self.assertEqual(len(superseded), len(self.v1.document()['provenance']))
        self.assertEqual(r.after.document()['overrides'], [])
        self.assertEqual(len(r.after.document()['version']['change_log'][-1]['superseded_overrides']), 1)
        issues = {i['id']: i for i in r.after.document()['issues']}
        self.assertEqual(issues['i01']['superseded_in_version'], 2)   # kept, not resolved
        self.assertEqual(issues['i01']['status'], 'open')

    def test_superseded_material_issue_still_blocks(self):
        doc = self.v1.document()
        doc['issues'][0]['material'] = True
        v1 = ContractVersion(doc)
        r = self.change(version=v1, operation='remove_covenant', covenant_id='net_leverage_maintenance')
        issue = r.after.document()['issues'][0]
        self.assertEqual((issue['status'], issue['superseded_in_version']), ('open', 2))
        with self.assertRaises(UnsupportedContractError) as ctx:
            contract_to_financing(r.after, 7, **ACK)
        self.assertIn('open material ambiguous issue i01', str(ctx.exception))

    def test_guards(self):
        bad = [
            dict(operation='set_facility_term', facility_id='first_lien_tl', field='id', value='x'),
            dict(operation='set_facility_term', facility_id='first_lien_tl', field='type', value='revolver'),
            dict(operation='set_facility_term', facility_id='nope', field='maturity_year', value=5),
            dict(operation='set_facility_term', facility_id='first_lien_tl', field='no_such_term', value=1),
            dict(operation='set_facility_term', facility_id='first_lien_tl', field='maturity_year', value=6),
            dict(operation='set_facility_term', facility_id='first_lien_tl', field='maturity_year', value=-1),
            dict(operation='set_facility_term', facility_id='first_lien_tl', field='maturity_year',
                 value=7, reason=' '),
            dict(operation='set_facility_term', facility_id='first_lien_tl', field='maturity_year',
                 value=7, requested_by=''),
            dict(operation='set_facility_term', facility_id='first_lien_tl', field='maturity_year',
                 value=7, context='amendment'),
            dict(operation='delete_everything'),
        ]
        for kw in bad:
            with self.subTest(kw):
                self.assertRaises(ContractChangeError, self.change, **kw)

    def test_stray_change_guard(self):
        """A change whose effect leaks outside its declared target is refused."""
        import credit_engine.contracts.changes as changes
        original = changes._apply

        def leaky(terms, ch):
            prefix = original(terms, ch)
            terms['cash_sweep']['pct'] = 0.75           # unrelated term silently altered
            return prefix
        with mock.patch.object(changes, '_apply', leaky):
            with self.assertRaises(ContractChangeError) as ctx:
                self.change(operation='set_facility_term', facility_id='first_lien_tl',
                            field='interest/cash_spread', value=0.05)
        self.assertIn('/terms/cash_sweep/pct', str(ctx.exception))

    def test_amendment_is_versioned_but_not_executed(self):
        r = self.change(operation='set_facility_term', facility_id='first_lien_tl',
                        field='interest/cash_spread', value=0.055, context='amendment',
                        effective_year=3, reason='Synthetic covenant-reset amendment')
        self.assertEqual(r.change_kind, 'amendment')
        self.assertEqual(r.after.context, 'amendment')
        with self.assertRaises(UnsupportedContractError) as ctx:
            contract_to_financing(r.after, 7, **ACK)
        self.assertIn('mid-investment amendments', str(ctx.exception))
        with self.assertRaises(ContractChangeError):
            self.change(version=r.after, operation='set_facility_term', facility_id='first_lien_tl',
                        field='maturity_year', value=7)

    def test_lineage_detects_breaks(self):
        v2 = self.change(operation='set_facility_term', facility_id='first_lien_tl',
                         field='interest/cash_spread', value=0.05).after
        v2b = self.change(operation='set_facility_term', facility_id='first_lien_tl',
                          field='interest/cash_spread', value=0.06).after
        v3_ = self.change(version=v2, operation='set_facility_term', facility_id='first_lien_tl',
                          field='maturity_year', value=7).after
        self.assertEqual(verify_lineage([self.v1, v2, v3_]), [])
        self.assertIn('version 3 does not point to version 2', verify_lineage([self.v1, v2b, v3_]))
        self.assertTrue(verify_lineage([v2, v3_]))
        other = financing_to_contract(load_assumptions(SHIPPED_ASSUMPTIONS)['financing'], 'other', 7)
        self.assertIn('version 2 belongs to another contract', verify_lineage([other, v2]))

    def test_change_requests_are_deterministic(self):
        kw = dict(operation='set_facility_term', facility_id='first_lien_tl',
                  field='interest/cash_spread', value=0.05)
        self.assertEqual(self.change(**kw).after.version_fingerprint,
                         self.change(**kw).after.version_fingerprint)
        self.assertEqual(json.dumps(self.change(**kw).after.document(), sort_keys=True),
                         json.dumps(self.change(**kw).after.document(), sort_keys=True))


if __name__ == '__main__':
    unittest.main()
