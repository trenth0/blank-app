"""V065 tranche II correction cycle 1 (TII-R01, TII-R02): immutable feed and result,
non-finite rejection, maturity funding interaction, no discretionary paydown after an
unpaid maturity, no post-default snapshots. Synthetic data only."""
import datetime as dt
import unittest

from credit_engine.timing.errors import IdentityMismatchError, OperatingInputError
from credit_engine.timing.feed import custom_feed
from credit_engine.timing.ledger import DatedExecutionRefusal
from tests.dated_helpers import (ALL, fac_timing, feed, financing, grid, py, revolver, run, sched,
                                 term_loan)
from tests.test_dated_term_loans import t3

D = dt.date


def maturity_case(revolver_drawn, cash, september_receipts=0.0):
    rev = {'2027': [0.0] * 8 + [september_receipts] + [0.0] * 3}
    op = dict(monthly_forecasts=dict(revenue=dict(mode='reconciled_values',
                                                  values_by_fiscal_year=rev)))
    g = grid('2027-01-01', '2028-01-01', operating=op)
    fd = feed(g, [py(1, revenue=september_receipts)], 0.0, opening_cash=cash, minimum_cash=0.0)
    fin = financing([term_loan('A', 100.0, spread=0.0, maturity_year=1, repayment_priority=2),
                     revolver('R', commitment=100.0, spread=0.0, fee=0.0, drawn=revolver_drawn,
                              maturity_year=5)])
    ft = {'A': fac_timing('2027-01-01', '2027-10-01', 'ACT/360',
                          sched(3, '2027-10-01', first='short')),
          'R': fac_timing('2027-01-01', '2031-12-31', 'ACT/360',
                          sched(3, '2031-12-31', first='short'))}
    return run(fin, 1, ft, g, fd, conventions=ALL)


class TestFeedImmutabilityAndFiniteRates(unittest.TestCase):
    def test_rate_mapping_cannot_be_edited_and_verify_catches_drift(self):
        g = grid('2027-01-01', '2028-01-01')
        fd = feed(g, [py(1)], 0.04, opening_cash=1.0)
        with self.assertRaises(TypeError):
            fd._rates[D(2027, 1, 1)] = 0.5
        fd.verify(g)

    def test_nonfinite_bool_and_text_rates_are_rejected(self):
        g = grid('2027-01-01', '2028-01-01')
        alloc = feed(g, [py(1)], 0.04).allocation
        months = [(D(2027, m, 1), 0.04) for m in range(1, 13)]
        for bad in (float('nan'), float('inf'), True, '0.04', None):
            m = list(months)
            m[3] = (m[3][0], bad)
            with self.subTest(bad=bad), self.assertRaises(OperatingInputError):
                custom_feed(alloc, m, g, 'x')


class TestResultImmutabilityAndFingerprint(unittest.TestCase):
    def setUp(self):
        self.r = t3(opening_cash=10.0)
        self.d = t3()                                   # a default result

    def test_nested_content_is_read_only_and_views_are_not_aliased(self):
        for obj in (self.r.events[0], self.r.closing_state, self.r.closing_state['facilities'],
                    self.d.default, self.d.default['first_missed_obligation']):
            with self.assertRaises(TypeError):
                obj['amount'] = 1.0
        with self.assertRaises(TypeError):
            self.r.events_of('interest_paid')[0]['amount'] = 0.0
        with self.assertRaises(AttributeError):
            self.r.events.append(1)
        self.r.verify()

    def test_fingerprint_covers_snapshots_taxes_and_conventions(self):
        base = self.r.fingerprint
        p = self.r._payload()
        for key in ('snapshots', 'tax_years', 'tax_settlements', 'finalized_tax_liabilities',
                    'horizon_tax_provision', 'deficits', 'ordering', 'conventions_in_force',
                    'ledger'):
            self.assertIn(key, p)
        self.assertTrue(p['snapshots'])
        self.assertEqual(self.r.verify().fingerprint, base)

    def test_a_changed_financial_field_fails_verification(self):
        object.__setattr__(self.r, 'tax_settlements', ({'amount_due': 9.0},))
        with self.assertRaises(IdentityMismatchError):
            self.r.verify()


class TestMaturityFundingInteraction(unittest.TestCase):
    def test_gap_with_undrawn_nonmaturing_revolver_is_refused_not_defaulted(self):
        with self.assertRaises(DatedExecutionRefusal) as cm:
            maturity_case(revolver_drawn=0.0, cash=0.0)
        self.assertIn('R', str(cm.exception))

    def test_gap_without_availability_is_a_maturity_default(self):
        r = maturity_case(revolver_drawn=100.0, cash=0.0)
        self.assertEqual(r.status, 'maturity_default')
        self.assertAlmostEqual(r.default['maturity_gap'], 100.0)

    def test_no_discretionary_revolver_repayment_after_an_unpaid_maturity(self):
        r = maturity_case(revolver_drawn=100.0, cash=0.0, september_receipts=50.0)
        self.assertEqual(r.status, 'maturity_default')
        self.assertEqual(r.events_of('revolver_repayment'), [])
        self.assertAlmostEqual(r.default['cash_after'], 50.0)   # residual cash untouched


class TestNoPostDefaultSnapshot(unittest.TestCase):
    def test_default_on_a_measurement_date_releases_nothing_from_that_date(self):
        r = t3()                                        # payment default on 2027-06-30
        self.assertEqual(r.default['date'], D(2027, 6, 30))
        self.assertTrue(all(s.measurement_date < D(2027, 6, 30) for s in r.snapshots))
        self.assertIsNone(r.released_snapshot(D(2027, 12, 31)) if not r.snapshots else None)
        self.assertEqual(r.events_of('sweep_measurement'), [])


if __name__ == '__main__':
    unittest.main()
