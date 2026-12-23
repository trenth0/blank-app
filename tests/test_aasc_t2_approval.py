"""AASC Tranche II: calibration specifications in the existing approval ledger (extending, not
replacing, the Tranche I authority): provenance, material-change invalidation, no resurrection,
sensitivity isolation, explicit format upgrade, export / restore integrity."""
import copy
import json
import unittest

from credit_engine.aasc import AascError, AnchorLedger, ForecastLedger, examples
from credit_engine.aasc import methods as M
from credit_engine.aasc.calibration import calibration_fingerprint, calibration_table
from credit_engine.aasc.canonical import fingerprint

P = dict(bear=0.1, base=0.5, bull=0.9)


def ledger():
    led = ForecastLedger(examples.DEAL_ID)
    led.import_original(examples.synthetic_points(), 'Ana', 'example', kind='synthetic_example')
    return led


def t_spec(nu=5.0, src='peer default-cycle drawdowns (synthetic)'):
    return M.default_spec('piecewise_student_t_quantile', nu=nu, sources=dict(nu=src))


def edit(led, scenario, driver, period, value):
    led.edit([dict(scenario_id=scenario, driver_id=driver, period_index=period, value=value)],
             'Ana', 'n')


class TestProvenance(unittest.TestCase):
    def test_record_carries_every_required_element(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'one in ten; fatter tails', 'approved', spec=t_spec())
        r = a.get('revenue_growth', 1)
        self.assertEqual(r['spec']['method'], 'piecewise_student_t_quantile')
        self.assertEqual((r['spec']['method_version'], r['spec']['nu']), (1, 5.0))
        self.assertEqual(r['spec']['parameter_sources']['nu'],
                         'peer default-cycle drawdowns (synthetic)')
        self.assertEqual((r['version'], r['forecast_fingerprint']), (1, led.current.fingerprint))
        self.assertEqual(r['percentiles'], P)
        self.assertEqual(r['status'], 'approved')
        self.assertEqual(r['calibration_fingerprint'],
                         calibration_fingerprint(led.deal_id, r))
        self.assertEqual(a.to_document()['deal_id'], led.deal_id)

    def test_deterministic_record_needs_only_the_base(self):
        led = ForecastLedger('D')
        from credit_engine.aasc.schema import new_point
        led.enter_manual([new_point('base', 'cash_tax_rate', 1, 0.25)], 'Ana')
        a = AnchorLedger(led)
        a.set('cash_tax_rate', 1, None, 'Ana', 'statutory rate, no dispersion intended',
              'approved', spec=M.default_spec('deterministic'))
        self.assertEqual(a.status('cash_tax_rate', 1), 'approved')
        row = calibration_table(a)[0]
        self.assertEqual((row['calibration'], row['method']), ('approved', 'deterministic'))
        with self.assertRaises(AascError):
            a.set('cash_tax_rate', 1, P, 'Ana', 'x', 'proposed', spec=M.default_spec('deterministic'))
        led.import_merge([new_point('bull', 'cash_tax_rate', 1, 0.2, source=dict(
            type='template_csv'), provenance=dict(origin='analyst_imported'))], 'Ana', 'add bull')
        self.assertEqual(a.status('cash_tax_rate', 1), 'stale')     # context changed


class TestMaterialChanges(unittest.TestCase):
    def test_spec_change_needs_a_new_rationale_even_through_proposals(self):
        a = AnchorLedger(ledger())
        a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        for changed in (t_spec(5.0), M.default_spec(stress=[dict(label='shock', value=-0.4)])):
            a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'proposed', spec=changed)
            with self.assertRaises(AascError) as e:
                a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved', spec=changed)
            self.assertIn('new rationale', ' '.join(e.exception.problems))
        a.set('revenue_growth', 1, P, 'Ana', 'heavier tails per stress review', 'approved',
              spec=t_spec(5.0))
        with self.assertRaises(AascError):          # nu 5 -> 3 is material
            a.set('revenue_growth', 1, P, 'Ana', 'heavier tails per stress review', 'approved',
                  spec=t_spec(3.0))
        self.assertEqual(a.get('revenue_growth', 1)['spec']['nu'], 5.0)

    def test_uncalibratable_specs_can_be_proposed_but_not_approved(self):
        a = AnchorLedger(ledger())
        a.set('customer_retention', 1, P, 'Ana', 'x', 'proposed')        # unbounded: refused
        with self.assertRaises(AascError) as e:
            a.set('customer_retention', 1, P, 'Ana', 'x', 'approved')
        self.assertIn('Use the bounded method', ' '.join(e.exception.problems))
        with self.assertRaises(AascError) as e:                   # anchor on the bound
            a.set('customer_retention', 1, P, 'Ana', 'x', 'approved',
                  spec=M.default_spec('bounded_piecewise_normal_quantile', support=dict(
                      kind='interval', lower=0.0, upper=0.9, basis='practical'),
                      sources=dict(support='x')))
        self.assertIn('cannot be approved', ' '.join(e.exception.problems))
        bounded = M.default_spec('bounded_piecewise_normal_quantile', support=dict(
            kind='interval', lower=0.0, upper=1.0, basis='theoretical'))
        a.set('customer_retention', 1, P, 'Ana', 'gross retention is a fraction', 'approved',
              spec=bounded)
        self.assertEqual(a.status('customer_retention', 1), 'approved')

    def test_forecast_change_stales_and_a_to_b_to_a_does_not_resurrect(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'r', 'approved', spec=t_spec())
        edit(led, 'bull', 'ebitda_margin', 3, 0.31)                         # unrelated
        self.assertEqual(a.status('revenue_growth', 1), 'approved')          # carried forward
        old = led.current.point('bull', 'revenue_growth', 1)['value']
        edit(led, 'bull', 'revenue_growth', 1, 0.25)
        self.assertEqual(a.status('revenue_growth', 1), 'stale')
        edit(led, 'bull', 'revenue_growth', 1, old)
        self.assertEqual(a.status('revenue_growth', 1), 'stale')
        self.assertEqual(a.status('revenue_growth', 1, version=1), 'approved')   # history

    def test_sensitivities_never_touch_the_ledger(self):
        from workspace.aasc_state import AascWorkspace
        w = AascWorkspace()
        w.load_example('Ana')
        w.anchors.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        before = (w.anchors.fingerprint(), w.ledger.current.fingerprint)
        w.add_sensitivity('revenue_growth', 1, 'heavier', P, t_spec(4.0, 'sensitivity'))
        w.add_sensitivity('revenue_growth', 1, 'wider bear', dict(P, bear=0.2), M.default_spec())
        cmp_ = w.comparison('revenue_growth', 1, P, M.default_spec())
        self.assertEqual(before, (w.anchors.fingerprint(), w.ledger.current.fingerprint))
        self.assertEqual(w.anchors.get('revenue_growth', 1)['spec'], M.default_spec())
        rows = {r['label']: r for r in cmp_['rows']}
        self.assertEqual(rows['saved record']['role'], 'saved, approved')
        self.assertEqual(rows['heavier']['changed'], ['distribution family', 'kernel',
                                                      'tail shape (nu)', 'parameter sources'])
        self.assertTrue(rows['heavier']['multiple_changes'])
        self.assertEqual(rows['wider bear']['changed'], ['percentile assignment'])
        self.assertFalse(rows['wider bear']['multiple_changes'])
        self.assertIn('economic support', cmp_['fixed'])
        self.assertIn('no specification is weighted', cmp_['note'])
        for r in cmp_['rows']:                                    # same forecast values held fixed
            self.assertEqual(r['quantiles']['P50'], 0.10)
        self.assertNotIn('weight', json.dumps(cmp_['rows']))
        with self.assertRaises(AascError):
            w.add_sensitivity('revenue_growth', 1, 'heavier', P, t_spec(4.0, 'x'))   # same label


class TestPersistence(unittest.TestCase):
    def build(self):
        led = ledger()
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved', spec=t_spec())
        a.set('customer_retention', 2, P, 'Ana', 'fraction', 'approved',
              spec=M.default_spec('bounded_piecewise_normal_quantile', support=dict(
                  kind='interval', lower=0.0, upper=1.0, basis='theoretical')))
        a.set('cash_tax_rate', 1, None, 'Ana', 'fixed rate', 'approved',
              spec=M.default_spec('deterministic'))
        a.remove('cash_tax_rate', 1, 'Ana')
        return led, a

    def test_round_trip_and_tampering(self):
        led, a = self.build()
        doc = json.loads(json.dumps(a.to_document()))
        b = AnchorLedger.from_document(doc, led)
        self.assertEqual(b.history(), a.history())
        mutations = [lambda e: e['spec'].__setitem__('nu', 3.0),
                     lambda e: e['spec']['parameter_sources'].__setitem__('nu', 'other'),
                     lambda e: e.__setitem__('forecast_fingerprint', '0' * 64),
                     lambda e: e.pop('spec'),
                     lambda e: e['spec'].__setitem__('method_version', 2)]
        for mut in mutations:
            d = copy.deepcopy(doc)
            mut(d['events'][0])
            with self.assertRaises(AascError):
                AnchorLedger.from_document(d, led)
        # a forger who also recomputes the calibration fingerprint still hits validation
        d = copy.deepcopy(doc)
        d['events'][0]['spec']['nu'] = 0.5
        d['events'][0]['calibration_fingerprint'] = calibration_fingerprint(led.deal_id,
                                                                            d['events'][0])
        with self.assertRaises(AascError):
            AnchorLedger.from_document(d, led)

    def test_tranche_i_format_needs_an_explicit_upgrade_that_keeps_the_history(self):
        led, a = ledger(), None
        a = AnchorLedger(led)
        a.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        a.set('revenue_growth', 1, dict(P, bear=0.2), 'Ben', 'x', 'proposed')
        v3 = a.to_document()
        from credit_engine.aasc.calibration import ANCHOR_EVENT_KEYS_V2
        v2 = dict(format='AASC-ANCHOR-LEDGER-2', deal_id=led.deal_id,
                  events=[{k: e[k] for k in ANCHOR_EVENT_KEYS_V2} for e in v3['events']])
        with self.assertRaises(AascError) as e:
            AnchorLedger.from_document(v2, led)                    # never silently migrated
        self.assertIn('upgraded explicitly', ' '.join(e.exception.problems))
        up = AnchorLedger.upgrade_v2(v2, led)
        b = AnchorLedger.from_document(up, led)
        h = b.history()
        self.assertEqual([(x['action'], x['by'], x['rationale'], x['percentiles'])
                          for x in h], [(x['action'], x['by'], x['rationale'], x['percentiles'])
                                        for x in v3['events']])
        self.assertEqual(b.status('revenue_growth', 1), 'proposed')
        self.assertIn('Tranche I record', h[0]['spec']['parameter_sources']['method'])

    def test_workspace_package_v2_is_upgraded_with_a_visible_note(self):
        from credit_engine.aasc.calibration import ANCHOR_EVENT_KEYS_V2
        from workspace.aasc_state import AascWorkspace
        w = AascWorkspace()
        w.load_example('Ana')
        w.anchors.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
        doc = w.to_document()
        self.assertEqual(doc['format'], 'AASC-WORKSPACE-PACKAGE-5')    # current (Tranche V-A; was 4)
        anchors_v2 = dict(format='AASC-ANCHOR-LEDGER-2', deal_id=doc['anchors']['deal_id'],
                          events=[{k: e[k] for k in ANCHOR_EVENT_KEYS_V2}
                                  for e in doc['anchors']['events']])
        body = dict(format='AASC-WORKSPACE-PACKAGE-2', ledger=doc['ledger'], anchors=anchors_v2)
        v2pkg = dict(body, fingerprint=fingerprint(body))
        x = AascWorkspace()
        x.restore(v2pkg)
        self.assertTrue(any('UPGRADED' in n for n in x.restore_notes))
        self.assertEqual(x.anchors.status('revenue_growth', 1), 'approved')
        x2 = AascWorkspace()
        x2.restore(json.loads(json.dumps(doc)))
        self.assertFalse(any('UPGRADED' in n for n in x2.restore_notes))
        self.assertEqual(x2.anchors.history(), w.anchors.history())


class TestIsolation(unittest.TestCase):
    def test_production_code_never_imports_the_tranche_ii_modules(self):
        import subprocess
        import sys
        # list modules from the file tree (pkgutil.walk_packages would itself import the aasc
        # package while recursing), import every non-AASC module, then look for AASC modules
        code = ('import sys, importlib, pathlib\n'
                'root = pathlib.Path("credit_engine")\n'
                'for f in sorted(root.rglob("*.py")):\n'
                '    parts = f.with_suffix("").parts\n'
                '    if "aasc" in parts: continue\n'
                '    name = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)\n'
                '    importlib.import_module(name)\n'
                'bad = [n for n in sys.modules if n.startswith("credit_engine.aasc")]\n'
                'print(bad); sys.exit(1 if bad else 0)\n')
        import pathlib
        root = pathlib.Path(__file__).resolve().parent.parent
        r = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, cwd=root)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)


if __name__ == '__main__':
    unittest.main()
