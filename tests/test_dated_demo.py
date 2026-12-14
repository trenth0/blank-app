"""The tranche II demonstration script is reproducible and its stress case is exact."""
import contextlib
import importlib.util
import io
import unittest

from tests.helpers import REPO_ROOT


def run_demo(*args):
    spec = importlib.util.spec_from_file_location('dated_demo', REPO_ROOT / 'examples' /
                                                  'dated_demo.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        mod.main(list(args))
    return buf.getvalue()


class TestDemo(unittest.TestCase):
    def test_reproducible_and_stress_case_exact(self):
        a = run_demo('--paths', '12')
        self.assertEqual(a, run_demo('--paths', '12'))                       # deterministic
        self.assertIn('payment_default on 2027-06-30 (first missed: interest, unpaid 2.00, '
                      'cash after payments 0.00)', a)
        self.assertIn('= 4.0 at year end', a)                                 # annual view solvent
        self.assertIn('due and paid 2028-01-01', a)                           # FYE-1
        self.assertIn('NOT a calibrated PD', a)


if __name__ == '__main__':
    unittest.main()
