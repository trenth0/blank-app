"""V0.5.3 / F2: revolver borrowing availability, hand-calculated.

Borrower from tests.helpers.v3: revenue 100, no tax, one term loan of 100 at
5% (cash interest 5), minimum cash 10. Negative margins create a cash need
that revolvers fill at year-end.
"""
import unittest

from credit_engine import check_result, forecast
from credit_engine.availability import FULL, LIMIT_SCHEDULE, build_availability, draws_stopped
from credit_engine.validation import AssumptionError, validate_assumptions
from tests.helpers import revolver, run, term_loan, v3


def borrower(margins, revolvers, opening_cash=20.0):
    return v3(years=len(margins), facilities=[term_loan()] + revolvers,
              company=dict(opening_cash=opening_cash),
              operating=dict(ebitda_margin=list(margins)))


def draw_stop(metric='gross_leverage', operator='>', threshold=4.0, first=None,
              undefined='block_new_draws'):
    return dict(type='draw_stop', condition=dict(metric=metric, operator=operator,
                                                 threshold=threshold),
                observation='prior_year_end',
                first_year=first or {'treatment': 'permit_new_draws'},
                undefined_metric_treatment=undefined)


def fac(result, fid, year):
    return next(f for f in result.facility_rows if f['facility_id'] == fid and f['year'] == year)


class TestLimitSchedule(unittest.TestCase):
    def test_two_revolvers_limit_then_full(self):
        # EBITDA -20, interest 5: cash 20 - 25 = -5, need 15 to restore 10.
        # rcf_a: commitment 20, limit 6 -> draws 6; rcf_b (full) draws the other 9.
        limited = revolver('rcf_a', availability=dict(type='limit_schedule', limit=6.0,
                                                      deficiency_treatment='no_new_draws_only'))
        result = run(self, borrower([-0.2], [limited, revolver('rcf_b')]))
        a, b = fac(result, 'rcf_a', 1), fac(result, 'rcf_b', 1)
        self.assertEqual((a['borrowing_limit'], a['draw_capacity'], a['draw']), (6.0, 6.0, 6.0))
        self.assertEqual((b['borrowing_limit'], b['draw_capacity'], b['draw']), (20.0, 20.0, 9.0))
        self.assertEqual(a['commitment'], 20.0)          # commitment is not cancelled
        self.assertEqual(result.rows[0]['draw_capacity'], 26.0)
        self.assertEqual(result.rows[0]['status'], 'performing')

    def test_yearly_limits(self):
        lim = dict(type='limit_schedule', limit=[3.0, 50.0],
                   deficiency_treatment='no_new_draws_only')
        result = run(self, borrower([-0.2, -0.2], [revolver('rcf', commitment=40.0,
                                                            availability=lim)]))
        self.assertEqual(fac(result, 'rcf', 1)['draw'], 3.0)
        self.assertEqual(result.rows[0]['status'], 'payment_default')   # 12 unfunded
        self.assertEqual(len(result.rows), 1)

    def test_deficiency_no_new_draws_only(self):
        # Outstanding 10 above a limit of 8: no new draws, nothing repaid, and the
        # commitment fee base stays commitment - outstanding = 10.
        lim = dict(type='limit_schedule', limit=8.0, deficiency_treatment='no_new_draws_only')
        rcf = revolver('rcf', opening_principal=10.0, commitment_fee=0.01, availability=lim)
        result = run(self, borrower([-0.2], [rcf]))
        f = fac(result, 'rcf', 1)
        self.assertEqual((f['draw_capacity'], f['draw']), (0.0, 0.0))
        self.assertEqual(f['closing_principal'], 10.0)
        self.assertAlmostEqual(f['commitment_fee'], 0.1, places=12)
        self.assertEqual(result.rows[0]['status'], 'payment_default')

    def test_limit_above_commitment_is_capped(self):
        av = build_availability(dict(type='limit_schedule', limit=99.0,
                                     deficiency_treatment='no_new_draws_only'), 1)
        self.assertEqual(av.type, LIMIT_SCHEDULE)
        lim = dict(type='limit_schedule', limit=99.0, deficiency_treatment='no_new_draws_only')
        f = fac(run(self, borrower([-0.2], [revolver('rcf', availability=lim)])), 'rcf', 1)
        self.assertEqual(f['borrowing_limit'], 20.0)


class TestDrawStop(unittest.TestCase):
    # Year 1: margin m1, cash 10 + 100*m1 - 5. Year 2: EBITDA -50, a large need.
    def two_years(self, m1, availability):
        return run(self, borrower([m1, -0.5], [revolver('rcf', commitment=60.0,
                                                        availability=availability)],
                                  opening_cash=10.0))

    def test_prior_year_metric_permits(self):
        # Year 1 leverage = 100 / 30 = 3.33 <= 4: draws allowed in year 2.
        result = self.two_years(0.30, draw_stop())
        f = fac(result, 'rcf', 2)
        self.assertFalse(f['draws_stopped'])
        self.assertAlmostEqual(f['draw'], 30.0, places=9)   # cash 35 - 55 = -20; need 30
        self.assertEqual(result.rows[1]['status'], 'performing')

    def test_prior_year_metric_stops(self):
        # Year 1 leverage = 100 / 20 = 5 > 4: no new draws in year 2 -> payment default.
        result = self.two_years(0.20, draw_stop())
        f = fac(result, 'rcf', 2)
        self.assertTrue(f['draws_stopped'])
        self.assertEqual((f['draw_capacity'], f['draw']), (0.0, 0.0))
        self.assertEqual(result.rows[1]['status'], 'payment_default')
        self.assertTrue(result.rows[1]['draws_stopped'])

    def test_no_look_ahead(self):
        # Year 2's own leverage is undefined (EBITDA < 0) and undefined means
        # "block". A rule that read the current year would stop the draw; the
        # approved rule reads year 1 (3.33, defined, below 4) and permits it.
        result = self.two_years(0.30, draw_stop(undefined='block_new_draws'))
        self.assertIsNone(result.rows[1]['gross_leverage'])
        self.assertGreater(fac(result, 'rcf', 2)['draw'], 0.0)

    def test_undefined_prior_metric_both_ways(self):
        # Year 1 EBITDA -10 (leverage undefined at year-end 1); year 2 needs a draw.
        for treatment, drawn in (('block_new_draws', False), ('permit_new_draws', True)):
            with self.subTest(treatment=treatment):
                result = run(self, borrower([-0.1, -0.1], [revolver(
                    'rcf', commitment=60.0, availability=draw_stop(undefined=treatment))]))
                self.assertIsNone(result.rows[0]['gross_leverage'])
                f = fac(result, 'rcf', 2)
                self.assertEqual(f['draw'] > 0, drawn)
                self.assertEqual(f['draws_stopped'], not drawn)

    def test_first_year_treatments(self):
        cases = [({'treatment': 'opening_value', 'value': 7.0}, True),
                 ({'treatment': 'opening_value', 'value': 3.0}, False),
                 ({'treatment': 'block_new_draws'}, True),
                 ({'treatment': 'permit_new_draws'}, False)]
        for first, stopped in cases:
            with self.subTest(first=first):
                result = run(self, borrower([-0.2], [revolver(
                    'rcf', availability=draw_stop(first=first))]))
                f = fac(result, 'rcf', 1)
                self.assertEqual(f['draws_stopped'], stopped)
                self.assertEqual(f['draw'], 0.0 if stopped else 15.0)

    def test_cash_metric(self):
        # minimum_cash: stop when prior year-end cash < 15. Year 1 ends at 35.
        av = draw_stop(metric='minimum_cash', operator='<', threshold=15.0)
        self.assertFalse(fac(self.two_years(0.30, av), 'rcf', 2)['draws_stopped'])
        av = draw_stop(metric='minimum_cash', operator='<', threshold=40.0)
        self.assertTrue(fac(self.two_years(0.30, av), 'rcf', 2)['draws_stopped'])

    def test_unit_rule(self):
        av = build_availability(draw_stop(metric='interest_coverage', operator='<',
                                          threshold=2.0, undefined='permit_new_draws'), 2)
        self.assertFalse(draws_stopped(av, {'interest_coverage': None}))
        self.assertTrue(draws_stopped(av, {'interest_coverage': 1.5}))
        self.assertFalse(draws_stopped(av, {'interest_coverage': 2.0}))
        self.assertFalse(draws_stopped(FULL, None))


class TestIdentityAndChecks(unittest.TestCase):
    def test_explicit_full_commitment_identical(self):
        margins = [-0.2, 0.3, -0.4]
        base = forecast(borrower(margins, [revolver('rcf', commitment=60.0)]), 'test')
        explicit = forecast(borrower(margins, [revolver(
            'rcf', commitment=60.0, availability={'type': 'full_commitment'})]), 'test')
        self.assertEqual(base.rows, explicit.rows)
        self.assertEqual(base.facility_rows, explicit.facility_rows)

    def test_planted_over_draw_detected(self):
        a = borrower([-0.2], [revolver('rcf', availability=dict(
            type='limit_schedule', limit=20.0, deficiency_treatment='no_new_draws_only'))])
        result = forecast(a, 'test')
        self.assertEqual(check_result(a, result), [])
        f = fac(result, 'rcf', 1)
        f['draw_capacity'] = f['draw'] - 1.0              # planted defect
        self.assertTrue(any('exceeds draw capacity' in e for e in check_result(a, result)))
        f['draw_capacity'], f['draws_stopped'] = 20.0, True
        self.assertTrue(any('stopped' in e for e in check_result(a, result)))


class TestValidation(unittest.TestCase):
    def errors(self, availability, **rcf):
        with self.assertRaises(AssumptionError) as ctx:
            validate_assumptions(borrower([0.3], [revolver('rcf', availability=availability,
                                                           **rcf)]))
        return ' | '.join(ctx.exception.errors)

    def test_invalid(self):
        good_lim = dict(type='limit_schedule', limit=5.0, deficiency_treatment='no_new_draws_only')
        cases = [
            (dict(type='borrowing_base'), 'not supported'),
            (dict(type='full_commitment', limit=5.0), 'unknown input'),
            (dict(type='limit_schedule', limit=5.0), 'deficiency_treatment'),
            (dict(type='limit_schedule', limit=5.0, deficiency_treatment='mandatory_prepayment'),
             'must be one of'),
            (dict(type='limit_schedule', limit=-1.0, deficiency_treatment='no_new_draws_only'),
             '>= 0'),
            (dict(type='limit_schedule', limit=[1.0, 2.0],
                  deficiency_treatment='no_new_draws_only'), 'yearly values'),
            ({**draw_stop(), 'observation': 'current_year'}, 'must be one of'),
            ({k: v for k, v in draw_stop().items() if k != 'undefined_metric_treatment'},
             'undefined_metric_treatment'),
            ({k: v for k, v in draw_stop().items() if k != 'first_year'}, 'first_year'),
            (draw_stop(metric='minimum_liquidity'), 'must be one of'),
            (draw_stop(operator='=='), 'must be one of'),
            (draw_stop(first={'treatment': 'opening_value'}), 'needs "value"'),
            (draw_stop(first={'treatment': 'block_new_draws', 'value': 1.0}), 'applies only'),
        ]
        for availability, message in cases:
            with self.subTest(availability=availability):
                self.assertIn(message, self.errors(availability))
        self.assertIn('renewal of a revolver with restricted availability',
                      self.errors(good_lim, replacement={'renew': True}))

    def test_term_loan_refused(self):
        a = v3(facilities=[term_loan(availability={'type': 'full_commitment'})])
        with self.assertRaises(AssumptionError) as ctx:
            validate_assumptions(a)
        self.assertIn('revolvers only', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
