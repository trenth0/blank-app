"""Shipped synthetic scenarios, reconciliation checks and the command-line runner."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import model
from credit_engine import (MATURITY_DEFAULT, PAYMENT_DEFAULT, PERFORMING,
                           build_financing_terms, forecast, reconciliation_errors)
from tests.helpers import SHIPPED_ASSUMPTIONS, shipped


class TestShippedScenarios(unittest.TestCase):
    def setUp(self):
        self.a = shipped()
        self.results = {n: forecast(self.a, s) for n, s in self.a['scenarios'].items()}

    def test_all_scenarios_reconcile(self):
        fin = build_financing_terms(self.a)
        for name, rows in self.results.items():
            self.assertEqual(reconciliation_errors(rows, fin), [], name)

    def test_outcomes(self):
        base, down, severe = (self.results[n][-1] for n in ('base', 'downside', 'severe'))
        self.assertEqual((base['year'], base['status']), (5, PERFORMING))
        self.assertEqual((down['year'], down['status']), (5, MATURITY_DEFAULT))
        self.assertEqual((severe['year'], severe['status']), (3, PAYMENT_DEFAULT))

    def test_regression_against_v0_1(self):
        """Results unchanged from v0.1 except the documented severe-case fixes."""
        base, down, severe = (self.results[n][-1] for n in ('base', 'downside', 'severe'))
        self.assertAlmostEqual(base['debt'], 193.58641525505553, places=9)
        self.assertAlmostEqual(base['cash'], 27.333818949367963, places=9)
        self.assertAlmostEqual(down['refinancing_gap'], 136.49574030806488, places=9)
        self.assertAlmostEqual(down['recovery'], 0.6376469523090547, places=9)
        # v0.1 recovery 0.19368 excluded 2.40988 of unpaid interest from the claim
        self.assertAlmostEqual(severe['funding_gap'], 2.40987625, places=9)
        self.assertAlmostEqual(severe['exposure_at_default'], 277.40987625, places=9)
        self.assertAlmostEqual(severe['recovery'], 53.2622592 / 277.40987625, places=6)

    def test_stress_ordering(self):
        base, down, severe = (self.results[n] for n in ('base', 'downside', 'severe'))
        self.assertLess(severe[0]['ebitda'], down[0]['ebitda'])
        self.assertLess(down[0]['ebitda'], base[0]['ebitda'])


class TestReconciliationCheck(unittest.TestCase):
    def test_detects_tampered_rows(self):
        a = shipped()
        rows = forecast(a, a['scenarios']['base'])
        rows[2]['cash'] += 1.0
        errors = reconciliation_errors(rows, build_financing_terms(a))
        self.assertTrue(any('year 3: ending cash' in e for e in errors))
        self.assertTrue(any('year 4: opening cash' in e for e in errors))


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
            self.assertEqual(names, ['base.csv', 'downside.csv', 'severe.csv', 'summary.json'])
            summary = json.loads((Path(tmp) / 'summary.json').read_text())
            self.assertEqual(summary['model_version'], '0.2')
            self.assertIn('not', summary['note'])  # carries the "not calibrated" caveat
            self.assertEqual(summary['scenarios']['severe']['default_year'], 3)

    def test_invalid_input_fails_cleanly(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / 'bad.json'
            a = shipped()
            a['cash_tax_rate'] = 3
            bad.write_text(json.dumps(a))
            code, _, err = self.run_cli('--input', str(bad), '--output', str(Path(tmp) / 'o'))
            self.assertEqual(code, 1)
            self.assertIn('cash_tax_rate', err)
            self.assertFalse((Path(tmp) / 'o').exists())
            code, _, err = self.run_cli('--input', str(Path(tmp) / 'missing.json'))
            self.assertEqual(code, 1)
            bad.write_text('{not json')
            code, _, err = self.run_cli('--input', str(bad))
            self.assertEqual(code, 1)
            self.assertIn('not valid JSON', err)


if __name__ == '__main__':
    unittest.main()
