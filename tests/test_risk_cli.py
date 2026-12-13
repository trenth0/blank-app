"""V0.5.6: `simulate.py risk` command and the examples/risk demo (small path counts)."""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

import simulate
from tests.helpers import REPO_ROOT
from tests.paths_helpers import EXAMPLE_SETTINGS

RISK = REPO_ROOT / 'examples' / 'risk'


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = simulate.main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


class TestRiskCli(unittest.TestCase):
    def test_generate_then_risk(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'set'
            code, _, err = run_cli('generate', '--settings', EXAMPLE_SETTINGS, '--assumptions',
                                   RISK / 'economic_inputs.json', '--output', target,
                                   '--paths', 200, '--seed', 5)
            self.assertEqual(code, 0, err)
            code, out, err = run_cli('risk', '--path-set', target, '--contract',
                                     RISK / 'contract_v1.json', '--settings',
                                     RISK / 'risk_settings.json', '--output', Path(tmp) / 'r')
            self.assertEqual(code, 0, err)
            info = json.loads(out)
            self.assertIn('NOT calibrated', info['label'])
            self.assertEqual(info['evaluation_scope'], 'all_contract_terms_executed')
            self.assertEqual(info['path_count'], 200)
            self.assertIsNotNone(info['economic_loss'])
            summary = json.loads((Path(tmp) / 'r' / 'risk_summary.json').read_text())
            self.assertEqual(summary['versions']['contract_schema'], 'V05-CONTRACT-2')
            self.assertEqual(summary['decisions_in_force']['tax_loss_mode'], 'carryforward')
            self.assertTrue((Path(tmp) / 'r' / 'outcomes.json').exists())
            # a contract the engine cannot execute is refused with a clear message
            bad = json.loads((RISK / 'contract_v1.json').read_text())
            bad['terms']['facilities'][0]['borrowing_availability']['condition']['metric'] = \
                'minimum_liquidity'
            (Path(tmp) / 'bad.json').write_text(json.dumps(bad))
            code, _, err = run_cli('risk', '--path-set', target, '--contract',
                                   Path(tmp) / 'bad.json')
            self.assertEqual(code, 1)
            self.assertIn('minimum_liquidity is not supported', err)


class TestDemo(unittest.TestCase):
    def test_demo_runs_pure_contract_comparison(self):
        spec = importlib.util.spec_from_file_location('risk_demo', RISK / 'demo.py')
        demo = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(demo)
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(demo.main(['--paths', '300', '--output', tmp]), 0)
            report = json.loads((Path(tmp) / 'demo_report.json').read_text())
        self.assertEqual(report['comparison_kind'], 'pure_contract')
        self.assertTrue(report['v1']['el_identity_holds'] and report['v2']['el_identity_holds'])


if __name__ == '__main__':
    unittest.main()
