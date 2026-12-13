"""V0.5.2 / F1: tax-loss (NOL) carryforward, hand-calculated.

Borrower from tests.helpers.v3: revenue 100 every year, one term loan of 100
at 5% (reference 5%, no spread, no amortisation), so cash interest = 5 and
taxable income = EBITDA - 5. Tax rate 25%.
"""
import copy
import unittest

from credit_engine import forecast
from credit_engine.inputs import build_company
from credit_engine.reconciliation import reconciliation_errors
from credit_engine.taxes import LEGACY, TaxLossSettings, apply_year, build_tax_loss
from credit_engine.validation import AssumptionError, validate_assumptions
from tests.helpers import run, v3

TAX = 0.25


def nol(**block):
    return dict(mode='carryforward', **block)


def borrower(margins, tax_loss=None):
    company = {} if tax_loss is None else {'tax_loss_carryforward': tax_loss}
    return v3(years=len(margins), company=company,
              operating=dict(ebitda_margin=list(margins), cash_tax_rate=TAX))


class TestHandCalculated(unittest.TestCase):
    def test_loss_then_profit_indefinite(self):
        # Year 1: TI = 0 - 5 = -5 -> NOL 5, no tax.
        # Year 2: TI = 35 - 5 = 30; use 5; tax = 25 x 25% = 6.25 (legacy 7.5).
        # Year 3: TI = 30, nothing left; tax 7.5.
        a = borrower([0.0, 0.35, 0.35],
                     nol(opening_balance=0.0, utilization_cap_pct=1.0, expiry_years=None))
        rows = run(self, a).rows
        self.assertEqual([r['nol_generated'] for r in rows], [5.0, 0.0, 0.0])
        self.assertEqual([r['nol_used'] for r in rows], [0.0, 5.0, 0.0])
        self.assertEqual([r['nol_closing'] for r in rows], [5.0, 0.0, 0.0])
        self.assertAlmostEqual(rows[1]['cash_taxes'], 6.25, places=12)
        self.assertAlmostEqual(rows[2]['cash_taxes'], 7.5, places=12)
        self.assertEqual(rows[1]['taxable_income_after_nol'], 25.0)
        legacy = run(self, borrower([0.0, 0.35, 0.35])).rows
        self.assertAlmostEqual(legacy[1]['cash_taxes'], 7.5, places=12)
        # Lower tax flows into cash one for one.
        self.assertAlmostEqual(rows[1]['cfads'] - legacy[1]['cfads'], 1.25, places=12)

    def test_utilization_cap_binds(self):
        # Opening 30, cap 50%: TI = 55 - 5 = 50; use min(30, 25) = 25; tax 6.25; closing 5.
        a = borrower([0.55], nol(opening_balance=30.0, utilization_cap_pct=0.5,
                                 expiry_years=None))
        r = run(self, a).rows[0]
        self.assertEqual(r['nol_opening'], 30.0)
        self.assertAlmostEqual(r['nol_used'], 25.0, places=12)    # EBITDA = 100 x 0.55
        self.assertAlmostEqual(r['nol_closing'], 5.0, places=12)
        self.assertAlmostEqual(r['cash_taxes'], 6.25, places=12)

    def test_balance_binds_below_cap(self):
        # Opening 10, cap 80% of 50 = 40: use 10; tax = 40 x 25% = 10.
        a = borrower([0.55], nol(opening_balance=10.0, utilization_cap_pct=0.8,
                                 expiry_years=None))
        r = run(self, a).rows[0]
        self.assertEqual((r['nol_used'], r['nol_closing']), (10.0, 0.0))
        self.assertAlmostEqual(r['cash_taxes'], 10.0, places=12)

    def test_expiry_oldest_first(self):
        # expiry 2: year -1 loss usable in years 0..1, year 0 loss usable in 1..2.
        # Y1: TI 8-5=3, use 3 of the year -1 vintage (oldest), its 7 left expire.
        # Y2: TI 4-5=-1, no use; year 0 vintage (4) expires; new vintage 1.
        # Y3: TI 25, use 1; tax 24 x 25% = 6.
        a = borrower([0.08, 0.04, 0.30],
                     nol(utilization_cap_pct=1.0, expiry_years=2, utilization_order='oldest_first',
                         opening_vintages=[{'generated_year': 0, 'amount': 4.0},
                                           {'generated_year': -1, 'amount': 10.0}]))
        rows = run(self, a).rows
        self.assertEqual([r['nol_opening'] for r in rows], [14.0, 4.0, 1.0])
        self.assertEqual([r['nol_used'] for r in rows], [3.0, 0.0, 1.0])
        self.assertEqual([r['nol_expired'] for r in rows], [7.0, 4.0, 0.0])
        self.assertEqual([r['nol_generated'] for r in rows], [0.0, 1.0, 0.0])
        self.assertEqual([r['nol_closing'] for r in rows], [4.0, 1.0, 0.0])
        self.assertAlmostEqual(rows[0]['cash_taxes'], 0.0, places=12)
        self.assertAlmostEqual(rows[2]['cash_taxes'], 6.0, places=12)

    def test_forecast_loss_expires_after_its_window(self):
        # expiry 1: the year 1 loss (5) is usable in year 2 only, then expires.
        # Y2: TI 3-5=-2, nothing used, the year 1 vintage (5) expires; new vintage 2.
        # Y3: TI 30, use the year 2 vintage (2); tax = 28 x 25% = 7.
        a = borrower([0.0, 0.03, 0.35],
                     nol(utilization_cap_pct=1.0, expiry_years=1, utilization_order='oldest_first',
                         opening_vintages=[]))
        rows = run(self, a).rows
        for key, expected in (('nol_generated', [5.0, 2.0, 0.0]), ('nol_used', [0.0, 0.0, 2.0]),
                              ('nol_expired', [0.0, 5.0, 0.0]), ('nol_closing', [5.0, 2.0, 0.0])):
            for r, e in zip(rows, expected):
                self.assertAlmostEqual(r[key], e, places=12, msg=key)
        self.assertAlmostEqual(rows[2]['cash_taxes'], 7.0, places=12)

    def test_no_refund_or_carryback(self):
        a = borrower([0.35, 0.0], nol(opening_balance=0.0, utilization_cap_pct=1.0,
                                      expiry_years=None))
        rows = run(self, a).rows
        self.assertAlmostEqual(rows[0]['cash_taxes'], 7.5, places=12)
        self.assertEqual(rows[1]['cash_taxes'], 0.0)       # no refund in the loss year
        self.assertEqual(rows[1]['nol_closing'], 5.0)      # carried forward only


class TestLegacyIdentity(unittest.TestCase):
    def test_absent_and_explicit_legacy_match(self):
        margins = [0.0, 0.35, -0.1, 0.4]
        absent = run(self, borrower(margins))
        explicit = run(self, borrower(margins, {'mode': 'legacy_none'}))
        self.assertEqual(absent.rows, explicit.rows)
        self.assertEqual(absent.facility_rows, explicit.facility_rows)
        self.assertTrue(all(r['tax_loss_mode'] == 'legacy_none' for r in absent.rows))
        self.assertTrue(all(r['nol_generated'] == 0.0 for r in absent.rows))

    def test_company_block_not_modified(self):
        a = borrower([0.3])
        before = copy.deepcopy(a['company'])
        self.assertIs(build_company(a).tax_loss, LEGACY)
        forecast(a, 'test')
        self.assertEqual(a['company'], before)   # no default inserted (fingerprints unchanged)

    def test_apply_year_legacy_formula(self):
        for ti in (-3.0, 0.0, 12.345):
            taxes, fields, state = apply_year(LEGACY, [], 1, ti, 0.21)
            self.assertEqual(taxes, max(0.0, ti) * 0.21)
            self.assertEqual(fields['taxable_income_after_nol'], ti)
            self.assertEqual(state, [])

    def test_apply_year_does_not_mutate_state(self):
        s = TaxLossSettings('carryforward', 1.0, None, ((0, 10.0),))
        state = [[0, 10.0]]
        apply_year(s, state, 1, 4.0, 0.25)
        self.assertEqual(state, [[0, 10.0]])


class TestReconciliation(unittest.TestCase):
    def test_roll_forward_defect_detected(self):
        a = borrower([0.0, 0.35], nol(opening_balance=2.0, utilization_cap_pct=1.0,
                                      expiry_years=None))
        result = forecast(a, 'test')
        company = build_company(a)
        from credit_engine.inputs import build_financing
        structure = build_financing(a['financing'], 2)
        self.assertEqual(reconciliation_errors(result, company, structure), [])
        result.rows[1]['nol_used'] += 1.0             # planted defect
        errors = reconciliation_errors(result, company, structure)
        self.assertTrue(any('NOL' in e for e in errors), errors)


class TestValidation(unittest.TestCase):
    def errors(self, block):
        with self.assertRaises(AssumptionError) as ctx:
            validate_assumptions(borrower([0.3], block))
        return ' | '.join(ctx.exception.errors)

    def test_valid_blocks(self):
        for block in ({'mode': 'legacy_none'},
                      nol(opening_balance=0.0, utilization_cap_pct=1.0, expiry_years=None),
                      nol(utilization_cap_pct=0.8, expiry_years=5, utilization_order='oldest_first',
                          opening_vintages=[{'generated_year': -2, 'amount': 3.0}])):
            validate_assumptions(borrower([0.3], block))
            build_tax_loss(block)

    def test_invalid_blocks(self):
        cases = [
            ({'mode': 'refund'}, 'must be one of'),
            ({'mode': 'legacy_none', 'opening_balance': 1.0}, 'does not apply'),
            (nol(opening_balance=1.0, expiry_years=None), 'needs utilization_cap_pct'),
            (nol(opening_balance=1.0, utilization_cap_pct=0.0, expiry_years=None), '> 0'),
            (nol(opening_balance=1.0, utilization_cap_pct=1.5, expiry_years=None), '<= 1'),
            (nol(opening_balance=-1.0, utilization_cap_pct=1.0, expiry_years=None), '>= 0'),
            (nol(opening_balance=1.0, utilization_cap_pct=1.0), 'needs expiry_years'),
            (nol(utilization_cap_pct=1.0, expiry_years=None), 'needs opening_balance'),
            (nol(utilization_cap_pct=1.0, expiry_years=0, opening_vintages=[],
                 utilization_order='oldest_first'), 'expiry_years must be'),
            (nol(utilization_cap_pct=1.0, expiry_years=2.5, opening_vintages=[],
                 utilization_order='oldest_first'), 'expiry_years must be'),
            (nol(utilization_cap_pct=1.0, expiry_years=3, utilization_order='oldest_first'),
             'opening_vintages is required'),
            (nol(utilization_cap_pct=1.0, expiry_years=3, opening_vintages=[]),
             'utilization_order'),
            (nol(utilization_cap_pct=1.0, expiry_years=3, opening_balance=1.0,
                 opening_vintages=[], utilization_order='oldest_first'),
             'instead of opening_balance'),
            (nol(utilization_cap_pct=1.0, expiry_years=3, utilization_order='oldest_first',
                 opening_vintages=[{'generated_year': 1, 'amount': 1.0}]), '<= 0'),
            (nol(utilization_cap_pct=1.0, expiry_years=3, utilization_order='oldest_first',
                 opening_vintages=[{'generated_year': -3, 'amount': 1.0}]),
             'before the forecast starts'),
            (nol(utilization_cap_pct=1.0, expiry_years=3, utilization_order='oldest_first',
                 opening_vintages=[{'generated_year': 0, 'amount': 1.0},
                                   {'generated_year': 0, 'amount': 2.0}]), 'duplicate'),
            (nol(utilization_cap_pct=1.0, expiry_years=None, opening_balance=1.0,
                 opening_vintages=[]), 'applies only when expiry_years'),
            (nol(utilization_cap_pct=1.0, expiry_years=None, opening_balance=1.0,
                 carryback=True), 'unknown input'),
        ]
        for block, message in cases:
            with self.subTest(block=block):
                self.assertIn(message, self.errors(block))


class TestStochasticPaths(unittest.TestCase):
    """Per-path state: each path starts from the opening balance."""

    def test_order_independent_and_recorded(self):
        from credit_engine.paths.evaluate import evaluate_path
        from credit_engine.paths.generator import generate
        from tests.paths_helpers import settings
        a = borrower([0.05, 0.25, 0.3, 0.3], nol(opening_balance=3.0, utilization_cap_pct=0.8,
                                                  expiry_years=None))
        ps = generate(a, settings(anchor_scenario='test', path_count=20, seed=11))
        self.assertEqual(ps.metadata['inputs']['company']['tax_loss_carryforward']['mode'],
                         'carryforward')
        ids = ps.path_ids
        forward = {p: evaluate_path(ps, p, a['financing']).rows for p in ids}
        backward = {p: evaluate_path(ps, p, a['financing']).rows for p in reversed(ids)}
        self.assertEqual(forward, backward)
        self.assertTrue(all(rows[0]['nol_opening'] == 3.0 for rows in forward.values()))
        self.assertTrue(any(r['nol_used'] > 0 for rows in forward.values() for r in rows))


if __name__ == '__main__':
    unittest.main()
