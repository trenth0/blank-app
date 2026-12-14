"""The tranche III end-to-end demonstration runs from the backend and is reproducible."""
import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

from tests.helpers import REPO_ROOT


def run(*args):
    spec = importlib.util.spec_from_file_location('dated_risk_demo', REPO_ROOT / 'examples' /
                                                  'dated_risk_demo.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        mod.main(list(args))
    return buf.getvalue()


class TestDatedRiskDemo(unittest.TestCase):
    def test_runs_reproducibly_with_structured_output(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / 'out.json'
            text = run('--paths', '40', '--json', str(p))
            doc = json.loads(p.read_text())
            self.assertEqual(text, run('--paths', '40', '--json', str(p)))
        for step in ('1. Analyst', '2. Annual', '3. Intra-year', '4. Dated contract', '5-6.',
                     '7-8.', '9. Paired', '10. Incremental', '11. Audit'):
            self.assertIn(step, text)
        self.assertTrue(doc['synthetic'])
        self.assertIn('not empirically calibrated', doc['calibration_note'])
        self.assertTrue(doc['risk']['complete_population'])
        self.assertEqual(doc['attribution']['status'], 'exact_shapley')
        self.assertIn('lender_ledger', doc['audit'])


if __name__ == '__main__':
    unittest.main()
