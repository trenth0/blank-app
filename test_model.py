import json
import unittest
from pathlib import Path
from model import forecast


class TestCreditModel(unittest.TestCase):
    def setUp(self):
        self.a = json.loads(Path('assumptions.json').read_text())

    def test_debt_roll_forward(self):
        for s in self.a['scenarios'].values():
            debt = self.a['opening_debt']
            for row in forecast(self.a, s):
                self.assertAlmostEqual(row['debt'], debt + row['revolver_draw'] - row['debt_repayment'])
                self.assertGreaterEqual(row['debt'], 0)
                self.assertLessEqual(row['revolver'], self.a['revolver_limit'])
                debt = row['debt']

    def test_cash_flow_and_recovery(self):
        for s in self.a['scenarios'].values():
            for row in forecast(self.a, s):
                self.assertAlmostEqual(row['free_cash_flow'], row['cfads'] - row['cash_interest'])
                if row['recovery'] is not None:
                    self.assertTrue(row['default_proxy'])
                    self.assertAlmostEqual(row['recovery'] + row['lgd'], 1)
                    self.assertTrue(0 <= row['recovery'] <= 1)

    def test_stress(self):
        base = forecast(self.a, self.a['scenarios']['base'])
        severe = forecast(self.a, self.a['scenarios']['severe'])
        self.assertLess(severe[0]['ebitda'], base[0]['ebitda'])
        self.assertTrue(severe[-1]['default_proxy'])
        self.assertFalse(base[-1]['default_proxy'])

if __name__ == '__main__':
    unittest.main()
