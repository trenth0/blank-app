"""Analyst workspace V0.1 (System B) - service layer: inputs, shared paths, invalidation,
live risk output reconciliation, refusals, undetermined recovery, attribution eligibility,
audit and export. Synthetic data only. Does not need Streamlit."""
import json
import unittest
from pathlib import Path

from credit_engine.contracts import financing_to_contract
from credit_engine.inputs import build_scenario
from workspace import deals, export, report, service
from workspace import forecast as fc
from workspace import simulation as sim
from workspace.audit_view import differences
from workspace.state import WorkspaceSession

REPO = Path(__file__).resolve().parent.parent
FAST = dict(path_count=30, bootstrap_resamples=200)


def session(**kw):
    s = WorkspaceSession()
    s.settings.update(FAST, **kw)
    return s


class TestForecastInputs(unittest.TestCase):
    def test_synthetic_example_is_backend_valid_and_projection_is_backend_derived(self):
        f = fc.synthetic_example()
        a = fc.build_assumptions(f, sim.PLACEHOLDER_FINANCING)
        rows = fc.operating_table(a)
        path = build_scenario(a, fc.SCENARIO).path
        self.assertEqual([r['revenue'] for r in rows], [y.revenue for y in path])
        self.assertEqual([r['ebitda'] for r in rows], [y.ebitda for y in path])
        self.assertEqual(len(rows), 5)

    def test_blank_deal_is_not_filled_from_the_example(self):
        f = fc.blank_forecast(4)
        with self.assertRaises(fc.ForecastError) as e:
            fc.build_assumptions(f, sim.PLACEHOLDER_FINANCING)
        self.assertIn('missing: company opening_revenue', e.exception.problems)
        self.assertTrue(all(v is None for v in f['years'][0].values()))
        g = fc.resize(fc.synthetic_example(5), 7)                  # extra years EMPTY
        self.assertTrue(all(v is None for v in g['years'][6].values()))
        self.assertIn('year 7 Revenue growth', fc.missing_fields(g))

    def test_invalid_values_are_reported_by_the_backend_validator(self):
        f = fc.synthetic_example()
        f['years'][0]['cash_tax_rate'] = 1.5
        with self.assertRaises(fc.ForecastError):
            fc.build_assumptions(f, sim.PLACEHOLDER_FINANCING)

    def test_economic_identity_excludes_financing(self):
        f = fc.synthetic_example()
        a1 = fc.build_assumptions(f, sim.PLACEHOLDER_FINANCING)
        a2 = fc.build_assumptions(f, deals.financing(deals.synthetic_deal_a()))
        self.assertEqual(fc.economic_fingerprint(a1), fc.economic_fingerprint(a2))


class TestDeals(unittest.TestCase):
    def setUp(self):
        self.a = deals.synthetic_deal_a()
        self.va = deals.baseline_version(self.a, 5)

    def test_deal_a_maps_exactly_to_the_shipped_structure(self):
        fin = json.loads((REPO / 'assumptions.json').read_text())['financing']
        self.assertEqual(self.va.terms_fingerprint,
                         financing_to_contract(fin, deals.CONTRACT_ID, 5).terms_fingerprint)

    def test_facility_changes_become_typed_groups(self):
        b = deals.copy_deal(self.a)
        b['facilities'][0]['commitment'] = 40.0
        b['facilities'][2]['cash_spread'] = 0.085
        alt = deals.derive_alternative(self.va, b, 5)
        self.assertTrue(alt['attributable'])
        self.assertEqual([g.id for g in alt['groups']],
                         ['revolver.principal.commitment', 'second_lien_tl.cash_spread'])
        self.assertEqual(alt['version'].document()['version']['parent_version_fingerprint']
                         is not None, True)
        diff = deals.term_differences(self.va, alt['version'])
        self.assertEqual({r['term'] for r in diff},
                         {'/terms/facilities/revolver/principal/commitment',
                          '/terms/facilities/second_lien_tl/interest/cash_spread'})

    def test_pik_change_moves_the_provision_as_a_whole(self):
        b = deals.copy_deal(self.a)
        b['facilities'][2]['pik_rate'] = 0.03
        alt = deals.derive_alternative(self.va, b, 5)
        self.assertEqual([g.id for g in alt['groups']], ['second_lien_tl.interest_policy'])
        self.assertEqual(alt['groups'][0].changes[0].operation, 'set_interest_provision')

    def test_structure_level_change_is_not_attributable(self):
        b = deals.copy_deal(self.a)
        b['structure']['sweep_pct'] = 0.75
        alt = deals.derive_alternative(self.va, b, 5)
        self.assertFalse(alt['attributable'])
        self.assertIn('structure-level', alt['reasons'][0])

    def test_funded_change_needs_an_explicit_resolution(self):
        b = deals.copy_deal(self.a)
        b['facilities'][1]['opening_principal'] = 180.0
        alt = deals.derive_alternative(self.va, b, 5)
        self.assertEqual(len(alt['open_dependencies']), 1)        # nothing adjusted silently
        res = dict(first_lien_tl=dict(method='documented_assumption', analyst='a',
                                      reason='r', assumption='equity funds the difference',
                                      economic_inputs_fingerprint='a' * 64))
        alt2 = deals.derive_alternative(self.va, b, 5, res)
        self.assertEqual(alt2['open_dependencies'], [])
        self.assertIsNotNone(alt2['groups'][0].documentation)

    def test_missing_terms_block(self):
        b = deals.copy_deal(self.a)
        b['facilities'][1]['cash_spread'] = None
        self.assertIn('first_lien_tl: Cash interest spread', deals.missing_fields(b))
        with self.assertRaises(deals.DealError):
            deals.validate(b, 5)

    def test_timing_blocks_follow_the_terms(self):
        t = deals.timing_document(self.a, self.va, '2027-01-01')
        self.assertIn('fee_payment', t['facilities']['revolver'])
        self.assertIn('amortization', t['facilities']['first_lien_tl'])
        self.assertNotIn('amortization', t['facilities']['second_lien_tl'])
        self.assertIn('pik_capitalization', t['facilities']['second_lien_tl'])

    def test_structured_imports(self):
        d = deals.deal_from_json(json.loads((REPO / 'examples/financing_unitranche.json')
                                            .read_text()), 'deal_b', 'B', 5)
        self.assertIn('revolver: Day count', deals.missing_fields(d))   # never defaulted
        with self.assertRaises(deals.DealError):                       # draw-stop: refused
            deals.deal_from_json(json.loads((REPO / 'examples/risk/contract_v1.json')
                                            .read_text()), 'deal_b', 'B', 5)
        again = deals.deal_from_json(deals.export_deal(self.a), 'deal_b', 'B', 5)
        self.assertEqual(again['facilities'], self.a['facilities'])


class TestSharedPathsAndStaleness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()
        cls.prepared, cls.rr = cls.s.execute()

    def test_both_deals_run_on_one_verified_path_set(self):
        r = self.rr
        self.assertEqual(r.os_a.path_ids, r.os_b.path_ids)
        self.assertEqual(r.os_a.population, r.os_b.population)
        self.assertEqual(r.risk_a['basis']['parent_path_set'], r.risk_b['basis']['parent_path_set'])
        self.assertEqual(r.risk_a['basis']['subannual_path_set'],
                         r.risk_b['basis']['subannual_path_set'])
        self.assertIsNone(r.comparison_refusal)

    def test_financing_only_change_keeps_paths_and_marks_stale(self):
        s = session()
        s.execute()
        pc = s.paths
        s.deal_b['facilities'][0]['commitment'] = 30.0
        self.assertEqual(s.result_status()[0], 'stale')
        self.assertIn('financing', s.result_status()[1])
        s.execute()
        self.assertIs(s.paths, pc)                                  # no regeneration
        self.assertEqual(s.result_status()[0], 'current')

    def test_economic_change_invalidates_paths_and_results(self):
        s = session()
        s.execute()
        pc = s.paths
        s.forecast['years'][0]['ebitda_margin'] = 0.20
        st, why = s.result_status()
        self.assertEqual(st, 'stale')
        self.assertIn('economic', why)
        s.execute()
        self.assertIsNot(s.paths, pc)
        self.assertNotEqual(s.paths.key, pc.key)

    def test_worker_count_does_not_change_results(self):
        s = session(workers=2)
        _, r2 = s.execute()
        self.assertEqual(r2.os_a.fingerprint, self.rr.os_a.fingerprint)
        self.assertEqual(r2.os_b.fingerprint, self.rr.os_b.fingerprint)

    def test_unaccepted_conventions_block_execution(self):
        s = session()
        s.conventions = {}
        p, r = s.execute()
        self.assertIsNone(r)
        self.assertFalse(p.ready)
        self.assertTrue(any(c['status'] == 'blocked' and 'timing' in c['item']
                            for c in p.checklist))


class TestLiveOutputReconciliation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()
        _, cls.r = cls.s.execute()

    def test_summary_values_are_backend_values(self):
        rows = {x['metric']: x for x in report.summary_rows(self.r)}
        pd_ = rows['Model-implied borrower default frequency']
        self.assertEqual(pd_['deal_a'], self.r.risk_a['borrower_default']['default_frequency'])
        mig = self.r.comparison['alternatives'][0]['borrower_default_migration']
        self.assertEqual(pd_['difference'], mig['estimate'])
        el = rows['Borrower claim expected loss']
        self.assertEqual(el['deal_b'],
                         self.r.risk_b['losses']['value']['borrower']['expected_loss'])
        n_def = sum(o.defaulted for o in self.r.os_a.outcomes)
        self.assertAlmostEqual(pd_['deal_a'], n_def / len(self.r.os_a.outcomes), places=15)

    def test_el_reconciliation_holds(self):
        for rk in (self.r.risk_a, self.r.risk_b):
            rec = report.el_reconciliation(rk)
            self.assertTrue(rec['holds'])
            self.assertAlmostEqual(rec['pd'] * rec['conditional_ead'] *
                                   rec['lgd_exposure_weighted'], rec['expected_loss'], places=9)


class TestRefusedAndUndetermined(unittest.TestCase):
    def test_refused_paths_suppress_population_estimates(self):
        s = session()
        s.forecast = fc.synthetic_example(7)        # shipped structure, 7 years: refusals
        _, r = s.execute()
        self.assertGreater(r.risk_a['status_counts']['refused'], 0)
        rows = report.summary_rows(r)
        self.assertEqual(len(rows), 1)
        self.assertIsNone(rows[0]['deal_a'])
        self.assertIn('refused', rows[0]['reason'])
        self.assertIsNotNone(r.comparison_refusal)
        self.assertEqual(len(report.refusals(r.risk_a)), r.risk_a['status_counts']['refused'])

    def test_undetermined_recovery_keeps_default_information(self):
        s = session()
        s.forecast['history'] = []
        s.forecast['company']['opening_cash'] = 10.0
        for y in s.forecast['years']:
            y['ebitda_margin'] = 0.05
        _, r = s.execute()
        self.assertGreater(r.risk_a['status_counts']['default_recovery_undetermined'], 0)
        rows = report.summary_rows(r)
        self.assertIsNotNone(rows[0]['deal_a'])                     # PD kept
        self.assertIsNone(rows[-1]['deal_a'])                       # losses undetermined
        self.assertIn('undetermined', rows[-1]['reason'])


class TestAttributionAuditExport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()
        _, cls.r = cls.s.execute()

    def test_attribution_uses_the_accepted_interface(self):
        att = service.attribution(self.r)
        self.assertEqual(att['status'], 'exact_shapley')
        self.assertTrue(att['reproduces_alternative'])
        for lvl in ('borrower', 'lender'):
            comps = att[lvl]['shapley']['value']['components']
            self.assertAlmostEqual(sum(c['estimate'] for c in comps.values()),
                                   att[lvl]['total']['estimate'], places=9)
        cmp = self.r.comparison['alternatives'][0]['losses']['value']['metrics']
        self.assertAlmostEqual(att['lender']['total']['estimate'],
                               cmp['lender']['expected_loss']['delta'], places=9)
        self.assertEqual(service.subset_count(self.r.prepared), (4, 2))

    def test_attribution_unavailable_is_explained(self):
        s = session()
        s.deal_b['structure']['sweep_pct'] = 0.75
        _, r = s.execute()
        att = service.attribution(r)
        self.assertEqual(att['status'], 'unavailable')
        self.assertIn('structure-level', att['reasons'][0])
        s2 = session()
        s2.deal_b['facilities'][2].update(interest_frequency_months=6,
                                          reset_frequency_months=6)   # timing differs
        _, r2 = s2.execute()
        att2 = service.attribution(r2)
        self.assertEqual(att2['status'], 'unavailable')
        self.assertIn('timing', ' '.join(att2['reasons']))

    def test_path_audit_replays_and_states_facts(self):
        cls_ = service.path_classes(self.r)
        self.assertEqual(sum(len(cls_[k]) for k in ('performing_both', 'avoided_defaults',
                                                    'new_defaults', 'common_defaults',
                                                    'refused')), 30)
        pid = (cls_['avoided_defaults'] or cls_['defaulting_a'] or self.r.os_a.path_ids)[0]
        au = service.audit(self.r, pid)
        i = self.r.os_a.path_ids.index(pid)
        self.assertEqual(au['deal_a']['outcome'].fingerprint,
                         self.r.os_a.outcomes[i].fingerprint)
        lines = differences(au)
        self.assertTrue(lines[0].startswith('Deal A:'))
        rec = export.audit_record(self.s, au)
        self.assertIn('ledger', rec['audit']['deal_a'])
        self.assertEqual(rec['envelope']['scope'], 'executed_financing_provisions_only')
        from workspace.audit_view import facility_balances
        for side in ('deal_a', 'deal_b'):
            rows, why = facility_balances(au[side]['result'])
            self.assertIsNone(why)
            led = au[side]['result'].ledger
            self.assertEqual(len(rows), len(led))
            for row, lr in zip(rows, led):
                self.assertAlmostEqual(sum(v for k_, v in row.items()
                                           if k_ not in ('date', 'total_debt')), lr['debt'],
                                       places=6)

    def test_export_has_no_secrets_and_reproduces(self):
        b = export.run_bundle(self.s)
        def keys(o):
            if isinstance(o, dict):
                for k, v in o.items():
                    yield str(k).lower()
                    yield from keys(v)
            elif isinstance(o, list):
                for v in o:
                    yield from keys(v)
        for k_ in keys(b):
            self.assertFalse(any(h in k_ for h in export.SECRET_HINTS), k_)
        self.assertEqual(export.scrub({'api_key': 'x', 'a': {'Token': 1, 'b': 2}}),
                         {'a': {'b': 2}})
        s2 = WorkspaceSession()
        export.restore_inputs(s2, b)
        _, r2 = s2.execute()
        self.assertEqual(r2.os_a.fingerprint, b['identities']['outcome_sets']['deal_a'])
        self.assertEqual(r2.os_b.fingerprint, b['identities']['outcome_sets']['deal_b'])
        self.assertIn('metric', export.summary_csv(self.s, report.summary_rows(self.r))
                      .splitlines()[0])
        self.assertEqual(len(export.outcomes_csv(self.s).strip().splitlines()), 31)


if __name__ == '__main__':
    unittest.main()
