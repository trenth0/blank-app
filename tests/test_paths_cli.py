"""V04-PATHS command line, and the deterministic CLI is unaffected."""
import contextlib
import io
import json
import tempfile
import unittest
from pathlib import Path

import simulate
from tests.helpers import SHIPPED_ASSUMPTIONS, UNITRANCHE
from tests.paths_helpers import EXAMPLE_SETTINGS


def run_cli(*args):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = simulate.main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


class TestSimulateCli(unittest.TestCase):
    def test_generate_then_evaluate_two_structures(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'set'
            code, out, _ = run_cli('generate', '--settings', EXAMPLE_SETTINGS, '--assumptions',
                                   SHIPPED_ASSUMPTIONS, '--output', target, '--paths', 100,
                                   '--seed', 42)
            self.assertEqual(code, 0)
            info = json.loads(out)
            self.assertEqual((info['path_count'], info['seed']), (100, 42))
            self.assertEqual(sorted(p.name for p in target.iterdir()),
                             ['diagnostics.json', 'manifest.json', 'metadata.json', 'paths.npz'])
            for fin, sub in ((SHIPPED_ASSUMPTIONS, 'a'), (UNITRANCHE, 'b')):
                code, out, _ = run_cli('evaluate', '--path-set', target, '--path-id', 'P000100',
                                       '--financing', fin, '--output', Path(tmp) / sub)
                self.assertEqual(code, 0)
                self.assertTrue(json.loads(out)['reconciled'])
                self.assertEqual(json.loads(out)['path_set_fingerprint'], info['path_set_fingerprint'])
                self.assertTrue((Path(tmp) / sub / 'P000100_facilities.csv').exists())
            # generating into a non-empty directory is refused
            code, _, err = run_cli('generate', '--settings', EXAMPLE_SETTINGS, '--assumptions',
                                   SHIPPED_ASSUMPTIONS, '--output', target, '--paths', 10)
            self.assertEqual(code, 1)
            self.assertIn('not empty', err)

    def test_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / 'bad.json'
            settings = json.loads(EXAMPLE_SETTINGS.read_text())
            settings['persistence'] = 1.5
            bad.write_text(json.dumps(settings))
            code, _, err = run_cli('generate', '--settings', bad, '--assumptions',
                                   SHIPPED_ASSUMPTIONS, '--output', Path(tmp) / 'x')
            self.assertEqual(code, 1)
            self.assertIn('persistence', err)
            code, _, err = run_cli('evaluate', '--path-set', Path(tmp) / 'nothing',
                                   '--path-id', 'P000001')
            self.assertEqual(code, 1)
            self.assertIn('missing path set file', err)


if __name__ == '__main__':
    unittest.main()
