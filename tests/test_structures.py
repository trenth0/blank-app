"""Layer separation, shipped scenarios, and the command-line runner."""
import contextlib
import copy
import io
import json
import tempfile
import unittest
from pathlib import Path

import model
from credit_engine import load_assumptions
from tests.helpers import SHIPPED_ASSUMPTIONS, UNITRANCHE, V02_ASSUMPTIONS, load, run, term_loan, v3

OPERATING_FIELDS = ('revenue', 'ebitda', 'maintenance_capex', 'growth_capex', 'working_capital',
                    'other_operating_cash_costs', 'reference_rate')


class TestSameOperatingForecastDifferentStructures(unittest.TestCase):
    def test_identical_operating_rows_different_financing(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        original = copy.deepcopy(a)
        alt = load(UNITRANCHE)['financing']
        for name in a['scenarios']:
            base = run(self, a, name)
            other = run(self, a, name, financing=alt)
            for r1, r2 in zip(base.rows, other.rows):
                for k in OPERATING_FIELDS:
                    self.assertEqual(r1[k], r2[k], f'{name} year {r1["year"]} {k}')
        self.assertEqual(a, original)  # inputs never modified

    def test_more_debt_changes_risk_not_operations(self):
        light = v3(years=3, facilities=[term_loan(principal=50.0)])
        heavy = v3(years=3, facilities=[term_loan(principal=250.0)])
        r_light, r_heavy = run(self, light).rows, run(self, heavy).rows
        self.assertEqual([r['ebitda'] for r in r_light], [r['ebitda'] for r in r_heavy])
        self.assertLess(r_light[0]['cash_interest'], r_heavy[0]['cash_interest'])

    def test_deterministic(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        self.assertEqual(run(self, a, 'base'), run(self, a, 'base'))


class TestShippedScenarios(unittest.TestCase):
    def test_outcomes_and_reconciliation(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        outcomes = {n: run(self, a, n).rows[-1] for n in a['scenarios']}
        self.assertEqual((outcomes['base']['year'], outcomes['base']['status']), (7, 'performing'))
        self.assertEqual(outcomes['downside']['status'], 'maturity_default')
        self.assertEqual(outcomes['severe']['status'], 'payment_default')
        self.assertLess(outcomes['severe']['recovery'], outcomes['downside']['recovery'])


class TestCommandLine(unittest.TestCase):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = model.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def test_writes_outputs(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, _, _ = self.run_cli('--input', str(SHIPPED_ASSUMPTIONS), '--output', tmp)
            self.assertEqual(code, 0)
            names = sorted(p.name for p in Path(tmp).iterdir())
            self.assertEqual(names, ['base.csv', 'base_facilities.csv', 'downside.csv',
                                     'downside_facilities.csv', 'severe.csv',
                                     'severe_facilities.csv', 'summary.json'])
            summary = json.loads((Path(tmp) / 'summary.json').read_text())
            self.assertEqual(summary['model_version'], '0.3')
            self.assertIn('not', summary['note'])
            self.assertIn('first_lien_tl', summary['scenarios']['severe']['facilities'])

    def test_financing_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = self.run_cli('--financing', str(UNITRANCHE), '--output', tmp,
                                        '--input', str(SHIPPED_ASSUMPTIONS))
            self.assertEqual(code, 0)
            summary = json.loads(out)
            self.assertEqual(summary['financing_source'], 'override')
            self.assertIn('unitranche_tl', summary['scenarios']['base']['facilities'])

    def test_v02_file_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _ = self.run_cli('--input', str(V02_ASSUMPTIONS), '--output', tmp)
            self.assertEqual(code, 0)
            self.assertAlmostEqual(json.loads(out)['scenarios']['base']['ending_debt'],
                                   193.58641525505553)

    def test_invalid_inputs_fail_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / 'bad.json'
            a = load(SHIPPED_ASSUMPTIONS)
            a['financing']['facilities'][0]['commitment'] = -5
            bad.write_text(json.dumps(a))
            code, _, err = self.run_cli('--input', str(bad), '--output', str(Path(tmp) / 'o'))
            self.assertEqual(code, 1)
            self.assertIn('commitment', err)
            self.assertFalse((Path(tmp) / 'o').exists())
            code, _, err = self.run_cli('--input', str(Path(tmp) / 'missing.json'))
            self.assertEqual(code, 1)
            bad.write_text('{not json')
            code, _, err = self.run_cli('--input', str(bad))
            self.assertIn('not valid JSON', err)
            bad_fin = Path(tmp) / 'fin.json'
            bad_fin.write_text(json.dumps({'financing': {'cash_sweep': {'method': 'weekly'},
                                                         'facilities': []}}))
            code, _, err = self.run_cli('--financing', str(bad_fin), '--input',
                                        str(SHIPPED_ASSUMPTIONS))
            self.assertEqual(code, 1)
            self.assertIn('weekly', err)


if __name__ == '__main__':
    unittest.main()
