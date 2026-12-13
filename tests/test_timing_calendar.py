"""V065 T0: calendar, grid, schedule and day-count foundations.

Reference values are computed independently (day-by-day enumeration, the ISDA
formulas written out separately) and compared as exact Fractions or integers.
"""
import datetime as dt
import random
import subprocess
import sys
import unittest
from fractions import Fraction

from credit_engine.timing import calendar as cal
from credit_engine.timing.calendar import (Clock, Period, TimingError, accounting_grid,
                                           add_months, coverage_problems, day_count_days,
                                           discount_year_fraction, fiscal_month_index,
                                           fiscal_year_label, fiscal_year_period, grid_adequacy,
                                           investment_year, month_ownership, parse_date,
                                           schedule_dates, schedule_periods, year_fraction)

D = dt.date


# ---------------------------------------------------------------- independent references
def ref_actual_days(a, b):
    n, d = 0, a
    while d < b:
        n += 1
        d += dt.timedelta(days=1)
    return n


def ref_is_last_feb(d):
    return d.month == 2 and (d + dt.timedelta(days=1)).month == 3


def ref_30e_isda(a, b, term):
    d1 = 30 if (a.day == 31 or ref_is_last_feb(a)) else a.day
    d2 = b.day
    if d2 == 31:
        d2 = 30
    elif ref_is_last_feb(b) and b != term:
        d2 = 30
    return (b.year - a.year) * 360 + (b.month - a.month) * 30 + d2 - d1


def ref_bond_basis(a, b):
    d1 = min(a.day, 30)
    d2 = 30 if (b.day == 31 and d1 >= 30) else b.day
    return (b.year - a.year) * 360 + (b.month - a.month) * 30 + d2 - d1


def random_date(rng, lo=D(2020, 1, 1), hi=D(2035, 12, 31)):
    return lo + dt.timedelta(days=rng.randrange((hi - lo).days))


class TestDates(unittest.TestCase):
    def test_parse_valid_and_invalid(self):
        self.assertEqual(parse_date('2028-02-29'), D(2028, 2, 29))
        for bad in ('2027-02-29', '2027-13-01', '2027-1-01', '27-01-01', '2027/01/01', '',
                    None, 20270101, '2027-04-31', dt.datetime(2027, 1, 1)):
            with self.subTest(bad=bad), self.assertRaises(TimingError):
                parse_date(bad)

    def test_add_months_eom_and_clipping(self):
        self.assertEqual(add_months(D(2027, 1, 31), 1, 'eom'), D(2027, 2, 28))
        self.assertEqual(add_months(D(2027, 2, 28), 1, 'eom'), D(2027, 3, 31))
        self.assertEqual(add_months(D(2027, 2, 28), 1, 'same_day'), D(2027, 3, 28))
        self.assertEqual(add_months(D(2028, 1, 31), 1, 'same_day'), D(2028, 2, 29))
        self.assertEqual(add_months(D(2024, 2, 29), 12), D(2025, 2, 28))
        self.assertEqual(add_months(D(2027, 3, 15), -14), D(2026, 1, 15))
        with self.assertRaises(TimingError):
            add_months(D(2027, 1, 1), 1, 'following')

    def test_period_is_half_open(self):
        p = Period(D(2027, 3, 18), D(2027, 3, 31))
        self.assertEqual(p.days, 13)
        self.assertTrue(p.contains(D(2027, 3, 18)))
        self.assertFalse(p.contains(D(2027, 3, 31)))
        for a, b in ((D(2027, 1, 2), D(2027, 1, 2)), (D(2027, 1, 3), D(2027, 1, 2))):
            with self.assertRaises(TimingError):
                Period(a, b)


class TestDayCounts(unittest.TestCase):
    def test_reference_case_t2_act360(self):
        bounds = [D(2027, 1, 1), D(2027, 4, 1), D(2027, 7, 1), D(2027, 10, 1), D(2028, 1, 1)]
        days = [day_count_days('ACT/360', a, b) for a, b in zip(bounds, bounds[1:])]
        self.assertEqual(days, [90, 91, 92, 92])
        rates = [Fraction(95, 1000), Fraction(10, 100), Fraction(9, 100), Fraction(105, 1000)]
        total = sum(100 * r * year_fraction('ACT/360', a, b)
                    for r, a, b in zip(rates, bounds, bounds[1:]))
        self.assertEqual(total, Fraction(100) * (Fraction(95, 1000) * 90 + Fraction(1, 10) * 91
                                                 + Fraction(9, 100) * 92
                                                 + Fraction(105, 1000) * 92) / 360)
        thirty = sum(100 * r * year_fraction('30E/360_ISDA', a, b, termination_date=None)
                     for r, a, b in zip(rates, bounds, bounds[1:]))
        self.assertEqual(thirty, Fraction(975, 100))

    def test_reference_case_t1_30e_isda_month_ends(self):
        dates = schedule_dates('2026-12-31', '2027-12-31', 1, roll='eom')
        self.assertEqual(len(dates), 13)
        days = [day_count_days('30E/360_ISDA', a, b, termination_date=D(2027, 12, 31))
                for a, b in zip(dates, dates[1:])]
        self.assertEqual(days, [30] * 12)
        balances = [120] * 3 + [114] * 3 + [108] * 3 + [102] * 3
        interest = sum(b * Fraction(9, 100) * Fraction(d, 360) for b, d in zip(balances, days))
        self.assertEqual(interest, Fraction(999, 100))

    def test_february_termination_date_in_30e_isda(self):
        a, b = D(2027, 1, 31), D(2027, 2, 28)
        self.assertEqual(day_count_days('30E/360_ISDA', a, b, termination_date=None), 30)
        self.assertEqual(day_count_days('30E/360_ISDA', a, b, termination_date=b), 28)
        self.assertEqual(day_count_days('30E/360_ISDA', D(2028, 1, 31), D(2028, 2, 29),
                                        termination_date=D(2028, 2, 29)), 29)
        with self.assertRaises(TimingError):         # must be explicit
            day_count_days('30E/360_ISDA', a, b)

    def test_bond_basis_vs_30e(self):
        self.assertEqual(day_count_days('30/360_BOND_BASIS', D(2027, 1, 15), D(2027, 3, 31)), 76)
        self.assertEqual(day_count_days('30E/360_ISDA', D(2027, 1, 15), D(2027, 3, 31),
                                        termination_date=None), 75)
        self.assertEqual(day_count_days('30/360_BOND_BASIS', D(2027, 1, 31), D(2027, 3, 31)), 60)

    def test_30_360_is_not_additive_but_coverage_is(self):
        a, m, b = D(2027, 1, 29), D(2027, 1, 31), D(2027, 2, 1)
        split = day_count_days('30/360_BOND_BASIS', a, m) + day_count_days('30/360_BOND_BASIS', m, b)
        whole = day_count_days('30/360_BOND_BASIS', a, b)
        self.assertEqual((split, whole), (3, 2))
        self.assertEqual(day_count_days('ACT/360', a, m) + day_count_days('ACT/360', m, b),
                         day_count_days('ACT/360', a, b))
        self.assertEqual(coverage_problems([Period(a, m), Period(m, b)], Period(a, b)), [])

    def test_randomised_against_references(self):
        rng = random.Random(6501)
        for _ in range(4000):
            a = random_date(rng)
            b = a + dt.timedelta(days=rng.randrange(0, 900))
            term = rng.choice([None, b, a])
            with self.subTest(a=a, b=b, term=term):
                self.assertEqual(day_count_days('ACT/360', a, b), ref_actual_days(a, b))
                self.assertEqual(day_count_days('ACT/365F', a, b), ref_actual_days(a, b))
                self.assertEqual(day_count_days('30E/360_ISDA', a, b, termination_date=term),
                                 ref_30e_isda(a, b, term))
                self.assertEqual(day_count_days('30/360_BOND_BASIS', a, b), ref_bond_basis(a, b))
        # month-end specials, including all February ends 2020-2035
        for y in range(2020, 2036):
            feb = D(y, 3, 1) - dt.timedelta(days=1)
            for a in (D(y, 1, 31), D(y, 1, 30), D(y, 1, 28), feb):
                for b in (feb, D(y, 3, 31), D(y, 3, 30), D(y, 8, 31)):
                    if b < a:
                        continue
                    for term in (None, b):
                        self.assertEqual(day_count_days('30E/360_ISDA', a, b, termination_date=term),
                                         ref_30e_isda(a, b, term))
                    self.assertEqual(day_count_days('30/360_BOND_BASIS', a, b), ref_bond_basis(a, b))

    def test_unspecified_and_unknown_conventions_refused(self):
        for name in ('30/360', '30E/360', 'ACT/ACT', 'ACT/365', 'act/360', 'ACT/364', None):
            with self.subTest(name=name), self.assertRaises(TimingError):
                day_count_days(name, D(2027, 1, 1), D(2027, 2, 1))
        with self.assertRaises(TimingError):
            day_count_days('ACT/360', D(2027, 2, 1), D(2027, 1, 1))

    def test_discount_fraction_t8d(self):
        self.assertEqual(discount_year_fraction(D(2027, 7, 31), D(2028, 7, 31)), Fraction(366, 365))
        self.assertEqual(discount_year_fraction(D(2027, 1, 1), D(2028, 7, 31)), Fraction(577, 365))


class TestSchedules(unittest.TestCase):
    def test_stub_kinds(self):
        short = schedule_dates('2027-03-18', '2028-03-31', 3, anchor='2027-03-31', roll='eom',
                               first_stub='short')
        self.assertEqual(short, [D(2027, 3, 18), D(2027, 3, 31), D(2027, 6, 30), D(2027, 9, 30),
                                 D(2027, 12, 31), D(2028, 3, 31)])
        long = schedule_dates('2027-03-18', '2028-03-31', 3, anchor='2027-03-31', roll='eom',
                              first_stub='long')
        self.assertEqual(long, [D(2027, 3, 18)] + short[2:])
        final = schedule_dates('2027-01-15', '2027-12-01', 3, final_stub='short')
        self.assertEqual(final[-2:], [D(2027, 10, 15), D(2027, 12, 1)])
        final_long = schedule_dates('2027-01-15', '2027-12-01', 3, final_stub='long')
        self.assertEqual(final_long[-2:], [D(2027, 7, 15), D(2027, 12, 1)])

    def test_undeclared_stub_refused(self):
        with self.assertRaises(TimingError):
            schedule_dates('2027-03-18', '2028-03-31', 3, anchor='2027-03-31', roll='eom')
        with self.assertRaises(TimingError):
            schedule_dates('2027-01-15', '2027-12-01', 3)

    def test_no_drift_from_anchor(self):
        dates = schedule_dates('2027-01-31', '2028-01-31', 1, roll='same_day')
        self.assertEqual(dates[2], D(2027, 3, 31))        # not 28th after February
        self.assertEqual(dates[1], D(2027, 2, 28))
        eom = schedule_dates('2027-02-28', '2028-02-29', 1, roll='eom')
        self.assertTrue(all(cal.is_month_end(d) for d in eom))
        same = schedule_dates('2027-02-28', '2028-02-28', 1, roll='same_day')
        self.assertEqual(same[1], D(2027, 3, 28))

    def test_invalid_inputs(self):
        for args in (('2027-01-01', '2027-01-01', 1), ('2027-02-01', '2027-01-01', 1),
                     ('2027-01-01', '2028-01-01', 5), ('2027-01-01', '2028-01-01', 0)):
            with self.subTest(args=args), self.assertRaises(TimingError):
                schedule_dates(*args)
        with self.assertRaises(TimingError):
            schedule_dates('2027-01-01', '2028-01-01', 1, first_stub='medium')

    def test_randomised_schedules_cover_span_exactly(self):
        rng = random.Random(6502)
        for _ in range(600):
            eff = random_date(rng)
            term = eff + dt.timedelta(days=rng.randrange(20, 3000))
            freq = rng.choice(cal.FREQUENCY_MONTHS)
            roll = rng.choice(cal.ROLL_RULES)
            fs, ls = rng.choice(('short', 'long')), rng.choice(('short', 'long'))
            anchor = rng.choice([None, eff, term])
            with self.subTest(eff=eff, term=term, freq=freq, roll=roll, fs=fs, ls=ls, anchor=anchor):
                dates = schedule_dates(eff, term, freq, anchor=anchor, roll=roll,
                                       first_stub=fs, final_stub=ls)
                self.assertEqual(dates[0], eff)
                self.assertEqual(dates[-1], term)
                periods = schedule_periods(dates)
                self.assertEqual(coverage_problems(periods, Period(eff, term)), [])
                self.assertEqual(sum(p.days for p in periods), ref_actual_days(eff, term))
                self.assertEqual(len(set(dates)), len(dates))


class TestFiscalAndInvestmentYears(unittest.TestCase):
    def test_fiscal_labels_and_periods(self):
        self.assertEqual(fiscal_year_label(D(2027, 6, 30), 6), 2027)
        self.assertEqual(fiscal_year_label(D(2027, 7, 1), 6), 2028)
        self.assertEqual(fiscal_year_period(2028, 6), Period(D(2027, 7, 1), D(2028, 7, 1)))
        self.assertEqual(fiscal_year_period(2028, 12), Period(D(2028, 1, 1), D(2029, 1, 1)))
        self.assertEqual(fiscal_year_period(2028, 12).days, 366)
        self.assertEqual(fiscal_month_index(D(2027, 7, 15), 6), 1)
        self.assertEqual(fiscal_month_index(D(2027, 6, 15), 6), 12)
        with self.assertRaises(TimingError):
            fiscal_year_label(D(2027, 1, 1), 13)

    def test_investment_years(self):
        self.assertEqual(investment_year('2027-03-18', '2027-03-18'), 1)
        self.assertEqual(investment_year('2028-03-17', '2027-03-18'), 1)
        self.assertEqual(investment_year('2028-03-18', '2027-03-18'), 2)
        self.assertEqual(investment_year('2025-02-28', '2024-02-29'), 2)   # clipped anniversary
        self.assertEqual(investment_year('2028-02-28', '2024-02-29'), 4)
        self.assertEqual(investment_year('2028-02-29', '2024-02-29'), 5)
        with self.assertRaises(TimingError):
            investment_year('2027-01-01', '2027-03-18')


class TestAccountingGrids(unittest.TestCase):
    def test_stub_ownership_t5(self):
        grid = accounting_grid('2027-03-18', '2028-01-01', 1)
        self.assertEqual(grid[0].period, Period(D(2027, 3, 18), D(2027, 4, 1)))
        self.assertEqual(grid[0].kind, 'first_stub')
        self.assertEqual(sum(p.period.days for p in grid), 289)
        frac, part = month_ownership(2027, 3, Period(D(2027, 3, 18), D(2028, 1, 1)))
        self.assertEqual((frac, part.days), (Fraction(14, 31), 14))

    def test_grid_kinds_and_fiscal_alignment(self):
        g = accounting_grid('2026-08-15', '2028-02-10', 3, fiscal_year_end_month=6)
        self.assertEqual(g[0].kind, 'first_stub')
        self.assertEqual(g[0].period.end, D(2026, 10, 1))          # fiscal Q1 = Jul-Sep
        self.assertEqual(g[-1].kind, 'final_stub')
        self.assertEqual({p.fiscal_year for p in g}, {2027, 2028})
        single = accounting_grid('2027-03-18', '2027-03-25', 1)
        self.assertEqual([p.kind for p in single], ['single_stub'])
        exact = accounting_grid('2027-01-01', '2029-01-01', 12)
        self.assertEqual([p.kind for p in exact], ['regular', 'regular'])

    def test_randomised_grids_partition_horizon_within_fiscal_years(self):
        rng = random.Random(6503)
        for _ in range(500):
            start = random_date(rng)
            end = start + dt.timedelta(days=rng.randrange(1, 4000))
            g_m, fye = rng.choice(cal.GRID_MONTHS), rng.randrange(1, 13)
            with self.subTest(start=start, end=end, grid=g_m, fye=fye):
                grid = accounting_grid(start, end, g_m, fye)
                self.assertEqual(coverage_problems([p.period for p in grid], Period(start, end)), [])
                for p in grid:
                    fy = fiscal_year_period(p.fiscal_year, fye)
                    self.assertIsNotNone(fy.intersect(p.period))
                    self.assertEqual(fy.intersect(p.period), p.period)     # never crosses a FY
                    self.assertLessEqual(p.period.end, add_months(p.period.start, g_m))
                self.assertTrue(all(p.kind == 'regular' for p in grid[1:-1]))

    def test_invalid_grid(self):
        for g in (2, 4, 0, 24):
            with self.assertRaises(TimingError):
                accounting_grid('2027-01-01', '2028-01-01', g)
        with self.assertRaises(TimingError):
            accounting_grid('2027-01-01', '2027-01-01', 1)


class TestAdequacy(unittest.TestCase):
    def test_monthly_clock_on_quarterly_grid_refused(self):
        ok, reasons = grid_adequacy(3, [Clock('A', 'interest_payment', 1)])
        self.assertFalse(ok)
        self.assertIn('finer', reasons[0])
        self.assertTrue(grid_adequacy(1, [Clock('A', 'interest_payment', 1)])[0])

    def test_non_multiple_and_sub_monthly_refused(self):
        self.assertFalse(grid_adequacy(3, [Clock('A', 'fee', 4)])[0])
        self.assertFalse(grid_adequacy(1, [Clock('A', 'daily', None, sub_monthly=True)])[0])
        self.assertFalse(grid_adequacy(5, [])[0])

    def test_dates_must_sit_on_coarse_boundaries(self):
        q_end = Clock('A', 'interest_payment', 3, dates=(D(2027, 3, 31), D(2027, 6, 30)))
        self.assertTrue(grid_adequacy(3, [q_end])[0])
        mid = Clock('A', 'maturity', None, dates=(D(2027, 5, 15),))
        self.assertFalse(grid_adequacy(3, [mid])[0])
        self.assertTrue(grid_adequacy(1, [mid])[0])          # placed by the dated scheduler later


class TestLegacyIsolation(unittest.TestCase):
    def test_legacy_engine_does_not_import_timing(self):
        code = ('import sys, credit_engine, credit_engine.contracts, credit_engine.waterfall;'
                'print(any(m.startswith("credit_engine.timing") for m in sys.modules))')
        out = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), 'False')


if __name__ == '__main__':
    unittest.main()
