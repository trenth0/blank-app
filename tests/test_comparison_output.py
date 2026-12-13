"""V0.6.5: V06-COMPARISON-1 document, save/load integrity, CLI and demo."""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from credit_engine.comparison import (FORMAT, ComparisonFileError, compare_outcomes, comparison_problems,
                                      load_comparison, save_comparison)
from credit_engine.comparison.attribution import groups_from_json
from tests.comparison_helpers import R1_A, R1_B, synthetic_set
from tests.helpers import REPO_ROOT


class TestDocument(unittest.TestCase):
    def setUp(self):
        self.doc = compare_outcomes(synthetic_set(R1_A, '0'), [synthetic_set(R1_B, '1')], ['r1'],
                                    dict(bootstrap_resamples=200))

    def test_layout_and_labels(self):
        d = self.doc
        self.assertEqual(d['format'], FORMAT)
        self.assertIn('uncalibrated', d['label'])
        self.assertIn('Lender economics are the primary', d['perspective'])
        self.assertIn('not simultaneous', d['multiple_comparison_note'])
        e = d['alternatives'][0]
        for key in ('metrics', 'migration', 'decomposition', 'uncertainty', 'incremental_loss_distribution',
                    'contract', 'scope', 'kind'):
            self.assertIn(key, e)
        self.assertEqual(list(e['metrics'])[:2], ['lender', 'borrower'])        # lender first
        self.assertEqual(set(e['decomposition']['lender']), {'path_level', 'portfolio_shapley'})
        self.assertIn('V6-D11', d['decisions_in_force']['comparison'])
        json.dumps(d)                                                          # JSON-able

    def test_save_load_and_tamper(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = save_comparison(self.doc, Path(tmp) / 'c.json')
            self.assertEqual(load_comparison(p), json.loads(p.read_text()))
            doc = json.loads(p.read_text())
            doc['alternatives'][0]['metrics']['lender']['expected_loss']['delta'] = 0.0
            p.write_text(json.dumps(doc))
            with self.assertRaises(ComparisonFileError):
                load_comparison(p)
            doc = json.loads(json.dumps(self.doc))
            doc['comparison_methodology_version'] = 'V06-COMPARE-0'
            self.assertTrue(any('methodology' in x for x in comparison_problems(doc)))
            (Path(tmp) / 'bad.json').write_text('{')
            self.assertRaises(ComparisonFileError, load_comparison, Path(tmp) / 'bad.json')

    def test_groups_from_json(self):
        g = groups_from_json([dict(id='s', changes=[dict(operation='set_facility_term', reason='r',
                                                          requested_by='a', facility_id='x', field='y', value=1)])])
        self.assertEqual(g[0].changes[0].facility_id, 'x')
        from credit_engine.comparison import AttributionError
        for bad in ({}, [dict(id='s', changes=[dict(operation='x', bogus=1)])], [dict(id='s', changes='no')]):
            with self.subTest(bad=bad), self.assertRaises(AttributionError):
                groups_from_json(bad)


class TestCliAndDemo(unittest.TestCase):
    def test_demo_all_six_demonstrations(self):
        sys.path.insert(0, str(REPO_ROOT / 'examples' / 'compare'))
        try:
            import demo
        finally:
            sys.path.pop(0)
        doc, report = demo.run(paths=400, output=None, resamples=100)
        failed = [k for k, c in report['checks'].items() if not c['holds']]
        self.assertEqual(failed, [], report['checks'])
        self.assertEqual(comparison_problems(doc), [])

    def test_cli_compare(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            sim = REPO_ROOT / 'simulate.py'
            settings = json.loads((REPO_ROOT / 'examples' / 'simulation_example.json').read_text())
            settings.update(path_count=150, anchor_scenario='downside')
            (tmp / 's.json').write_text(json.dumps(settings))
            run = lambda *args: subprocess.run([sys.executable, str(sim), *args], cwd=REPO_ROOT,  # noqa: E731
                                               capture_output=True, text=True)
            r = run('generate', '--settings', str(tmp / 's.json'), '--assumptions',
                    str(REPO_ROOT / 'examples' / 'risk' / 'economic_inputs.json'), '--output', str(tmp / 'ps'))
            self.assertEqual(r.returncode, 0, r.stderr)
            base = json.loads((REPO_ROOT / 'examples' / 'risk' / 'contract_v1.json').read_text())
            from credit_engine.contracts import ChangeRequest, ContractVersion, apply_change
            change = dict(operation='set_facility_term', reason='spread', requested_by='a',
                          facility_id='second_lien_tl', field='interest/cash_spread', value=0.085)
            alt = apply_change(ContractVersion(base), ChangeRequest(**change)).after
            (tmp / 'alt.json').write_text(json.dumps(alt.document()))
            (tmp / 'groups.json').write_text(json.dumps([dict(id='spread', changes=[change])]))
            r = run('compare', '--path-set', str(tmp / 'ps'), '--baseline',
                    str(REPO_ROOT / 'examples' / 'risk' / 'contract_v1.json'), '--alternative',
                    f'wider={tmp / "alt.json"}', '--attribution', f'wider={tmp / "groups.json"}',
                    '--output', str(tmp / 'out'))
            self.assertEqual(r.returncode, 0, r.stderr)
            doc = load_comparison(tmp / 'out' / 'comparison.json')
            self.assertEqual(doc['alternatives'][0]['kind'], 'pure_contract')
            self.assertIn('attribution', doc['alternatives'][0])
            r = run('compare', '--path-set', str(tmp / 'ps'), '--baseline', str(tmp / 'alt.json'),
                    '--alternative', 'bad', '--output', str(tmp / 'o2'))
            self.assertNotEqual(r.returncode, 0)


if __name__ == '__main__':
    unittest.main()
