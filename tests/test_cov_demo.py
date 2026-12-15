"""The observational covenant demonstration runs and confirms financial identity (small)."""
import io
import unittest
from contextlib import redirect_stdout

from examples.observational_covenant_demo import demo


class TestDemo(unittest.TestCase):
    def test_demo_runs_and_reports_identity(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            demo(40)
        out = buf.getvalue()
        self.assertIn('-> IDENTICAL', out)
        self.assertIn('LABELLED DETERMINISTIC REFERENCE FIXTURE', out)
        self.assertIn('exercised False', out)
        self.assertNotIn('exercised True', out)


if __name__ == '__main__':
    unittest.main()
