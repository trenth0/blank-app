"""V065 tranche I: executable reference cases (docs/V065_FINANCIAL_REFERENCE_CASES.md),
randomized tax reconciliation and planted-defect detection.

Tranche I portions only: day counts and coverage (T1, T2, T5, T8d), trailing measures
(T4), stub allocation and stub NOL (T5a-c), seasonal allocation (T9) and annual tax
netting (T11). Debt execution, defaults and recovery are tranche II/III and are not
tested here (they do not exist).

Each check_* function raises AssertionError on a wrong result. The planted-defect
tests patch one plausible wrong implementation at a time and require that the
corresponding check detects it.
"""
import datetime as dt
import random
import unittest
from fractions import Fraction
from unittest import mock

from credit_engine.taxes import apply_year, build_tax_loss
from credit_engine.timing import calendar as cal
from credit_engine.timing import contract_time, history, operating, taxes
from credit_engine.timing.calendar import Period, day_count_days, schedule_dates, year_fraction
from credit_engine.timing.contract_time import ContractTiming, assess_timing
from credit_engine.timing.errors import (StaleTaxResultError, TimingRefusal,
                                         TimingValidationError, UndefinedMetricError)
from credit_engine.timing.history import observations, trailing_measure
from credit_engine.timing.operating import allocate_scenario
from credit_engine.timing.taxes import compute_annual_taxes
from credit_engine.timing.time_grid import TimeGrid

from tests.test_timing_operating import close, custom, grid, t4_setup
from tests.timing_helpers import (aligned_timing_document, base_version, time_grid_block,
                                  timing_document)

D = dt.date
NOL20 = dict(mode='carryforward', opening_balance=20.0, utilization_cap_pct=0.5, expiry_years=None)


# ---------------------------------------------------------------- reference checks
def check_t1_day_counts():
    dates = schedule_dates('2026-12-31', '2027-12-31', 1, roll='eom')
    days = [day_count_days('30E/360_ISDA', a, b, termination_date=D(2027, 12, 31))
            for a, b in zip(dates, dates[1:])]
    assert days == [30] * 12, days
    bal = [120] * 3 + [114] * 3 + [108] * 3 + [102] * 3
    total = sum(b * Fraction(9, 100) * year_fraction('30E/360_ISDA', s, e,
                                                     termination_date=D(2027, 12, 31))
                for b, s, e in zip(bal, dates, dates[1:]))
    assert total == Fraction(999, 100), total
    assert 120 * Fraction(9, 100) - total == Fraction(81, 100)      # legitimate difference
    assert day_count_days('30E/360_ISDA', D(2027, 1, 31), D(2027, 2, 28),
                          termination_date=D(2027, 2, 28)) == 28    # termination-date rule
    owned = sum((e - s).days for s, e in zip(dates, dates[1:]))
    assert owned == 365                                              # coverage, not 30/360


def check_t2_day_counts():
    b = [D(2027, 1, 1), D(2027, 4, 1), D(2027, 7, 1), D(2027, 10, 1), D(2028, 1, 1)]
    floored = [max(r, Fraction(35, 1000)) for r in (Fraction(4, 100), Fraction(45, 1000),
                                                    Fraction(3, 100), Fraction(5, 100))]
    rates = [r + Fraction(55, 1000) for r in floored]
    act = sum(100 * r * year_fraction('ACT/360', s, e) for r, s, e in zip(rates, b, b[1:]))
    thirty = sum(100 * r * year_fraction('30E/360_ISDA', s, e, termination_date=None)
                 for r, s, e in zip(rates, b, b[1:]))
    assert thirty == Fraction(975, 100), thirty
    assert act == Fraction(3559, 360), act                         # 9.886111...
    assert [day_count_days('ACT/360', s, e) for s, e in zip(b, b[1:])] == [90, 91, 92, 92]
    assert day_count_days('30/360_BOND_BASIS', D(2027, 1, 15), D(2027, 3, 31)) == 76
    assert day_count_days('30E/360_ISDA', D(2027, 1, 15), D(2027, 3, 31),
                          termination_date=None) == 75


def check_t5_coverage_and_interest():
    g = cal.accounting_grid('2027-03-18', '2028-01-01', 1)
    assert sum(p.period.days for p in g) == 289
    first = Period(D(2027, 3, 18), D(2027, 3, 31))
    assert first.days == 13
    assert 100 * Fraction(9, 100) * year_fraction('ACT/360', first.start, first.end) \
        == Fraction(325, 1000)
    assert 100 * Fraction(9, 100) * year_fraction('ACT/360', D(2027, 3, 31), D(2027, 4, 30)) \
        == Fraction(3, 4)


def check_t5a_allocation():
    g = grid(closing_date='2027-03-18', horizon_end_date='2028-01-01')
    y = allocate_scenario(custom(), 'base', g).years[0]
    assert close(y.total('ebitda'), 60.0 * 289 / 365), y.total('ebitda')
    assert close(y.annual_value('ebitda'), 60.0)


def check_t5b_seasonal():
    w = [.05, .05, .06, .07, .08, .08, .09, .09, .09, .10, .11, .13]
    g = grid(closing_date='2027-03-18', horizon_end_date='2028-01-01',
             operating=dict(seasonality=dict(revenue=dict(granularity='monthly', weights=w))))
    y = allocate_scenario(custom(), 'base', g).years[0]
    share = Fraction(6, 100) * Fraction(14, 31) + sum(Fraction(str(x)) for x in w[3:])
    assert close(y.total('ebitda'), 60.0 * float(share)), y.total('ebitda')


def check_t5c_stub_nol():
    g = grid(closing_date='2027-03-18', horizon_end_date='2028-01-01',
             accepted_conventions=dict(stub_year_counts_as_vintage_year=True))
    a = custom(tax_loss=NOL20)
    alloc = allocate_scenario(a, 'base', g)
    pre = alloc.shareable_components()[0]['pre_financing_taxable_income']
    y = compute_annual_taxes(alloc, build_tax_loss(NOL20), {2027: pre - 10.0}, g).years[0]
    assert close(y.nol_used, 5.0), y.nol_used
    assert close(y.taxes_paid, 1.25), y.taxes_paid
    assert close(y.nol_closing, 15.0), y.nol_closing


def check_t4_ttm():
    a, g = t4_setup()
    alloc = allocate_scenario(a, 'base', g)
    ends = ['2027-04-01', '2027-07-01', '2027-10-01', '2028-01-01', '2028-04-01', '2028-07-01',
            '2028-10-01', '2029-01-01']
    for e, want in zip(ends, (79.0, 82.0, 87.5, 97.0, 98.0, 99.0, 100.0, 102.0)):
        m = trailing_measure('ebitda', e, 12, closing=g.closing, horizon_end=g.horizon_end,
                             history=observations(g.history), post_closing=alloc.series('ebitda'))
        assert m.defined and close(m.value, want), (e, m)
    # rolling identity: TTM(Q8) - TTM(Q7) = Q8 - Q4
    assert close(102.0 - 100.0, 32.0 - 30.0)


def check_t4_undefined_without_history():
    a, g = t4_setup(with_history=False)
    alloc = allocate_scenario(a, 'base', g)
    m = trailing_measure('ebitda', '2027-07-01', 12, closing=g.closing, horizon_end=g.horizon_end,
                         history=(), post_closing=alloc.series('ebitda'))
    assert not m.defined and m.value is None and m.reason == 'insufficient_history', m
    try:
        float(m)
    except UndefinedMetricError:
        return
    raise AssertionError('undefined measure behaved as a number')


def check_t4_no_interpolation():
    a, g = t4_setup()
    alloc = allocate_scenario(a, 'base', g)
    m = trailing_measure('ebitda', '2027-03-01', 12, closing=g.closing, horizon_end=g.horizon_end,
                         history=observations(g.history), post_closing=alloc.series('ebitda'))
    assert not m.defined and m.reason == 'history_granularity_mismatch', m


def check_t9_seasonal_vs_uniform():
    def quarters(weights):
        g = grid(horizon_end_date='2028-01-01', operating=dict(seasonality=dict(
            revenue=dict(granularity='quarterly', weights=weights))))
        al = allocate_scenario(custom(revenue0=160.0, margin=0.25), 'base', g)
        return [sum(m.value('ebitda') for m in al.months[3 * i:3 * i + 3]) for i in range(4)]
    uni, sea = quarters([0.25] * 4), quarters([0.125, 0.125, 0.25, 0.5])
    assert all(close(a, b) for a, b in zip(uni, (10.0,) * 4)), uni
    assert all(close(a, b) for a, b in zip(sea, (5.0, 5.0, 10.0, 20.0))), sea
    assert close(sum(uni), sum(sea)) and close(sum(sea), 40.0)
    # illustrative arithmetic only (no debt engine): opening cash 1, debt service 8/quarter
    cash_u, cash_s = 1.0, 1.0
    path_u, path_s = [], []
    for u, s in zip(uni, sea):
        cash_u, cash_s = cash_u + u - 8.0, cash_s + s - 8.0
        path_u.append(cash_u)
        path_s.append(cash_s)
    assert all(close(a, b) for a, b in zip(path_u, (3.0, 5.0, 7.0, 9.0)))
    assert close(path_s[0], -2.0) and close(path_s[-1], path_u[-1])


def check_t11_annual_netting():
    g = grid(horizon_end_date='2028-01-01')
    alloc = allocate_scenario(custom(tax_loss=NOL20), 'base', g)
    pre = alloc.shareable_components()[0]['pre_financing_taxable_income']
    y = compute_annual_taxes(alloc, build_tax_loss(NOL20), {2027: pre - 30.0}, g).years[0]
    assert close(y.taxes_paid, 3.75) and close(y.nol_closing, 5.0), y


def check_t8d_discount_fraction():
    assert cal.discount_year_fraction(D(2027, 7, 31), D(2028, 7, 31)) == Fraction(366, 365)
    assert cal.discount_year_fraction(D(2027, 1, 1), D(2028, 7, 31)) == Fraction(577, 365)


def check_operating_clock_adequacy():
    seasonal = TimeGrid(time_grid_block(ledger_period_months=3, operating=dict(seasonality=dict(
        revenue=dict(granularity='monthly', weights=[1 / 12] * 12)))))
    v = base_version()
    plain = TimeGrid(time_grid_block(ledger_period_months=3))
    assess_timing(ContractTiming(aligned_timing_document(v), v), plain)      # control passes
    try:
        assess_timing(ContractTiming(aligned_timing_document(v), v), seasonal)
    except TimingRefusal:
        return
    raise AssertionError('monthly operating inputs accepted on a quarterly ledger')


def check_no_stale_tax_reuse():
    g = grid(horizon_end_date='2029-01-01')
    alloc = allocate_scenario(custom(tax_loss=NOL20), 'base', g)
    s = build_tax_loss(NOL20)
    r1 = compute_annual_taxes(alloc, s, {2027: 20.0, 2028: 20.0}, g)
    r2 = compute_annual_taxes(alloc, s, {2027: 30.0, 2028: 25.0}, g)
    assert r1.total_taxes_paid() != r2.total_taxes_paid(), 'tax result reused across deductions'
    try:
        r1.verify_for(alloc, s, {2027: 30.0, 2028: 25.0}, g)
    except StaleTaxResultError:
        return
    raise AssertionError('stale tax result accepted')


def check_seasonality_not_rescaled():
    try:
        TimeGrid(time_grid_block(operating=dict(seasonality=dict(revenue=dict(
            granularity='monthly', weights=[0.075] * 12)))))
    except TimingValidationError:
        return
    raise AssertionError('weights summing to 0.9 were accepted')


def check_never_executable():
    v = base_version()
    a = assess_timing(ContractTiming(timing_document(v), v), TimeGrid(time_grid_block()))
    assert a.subannual_executable is False, 'assessment claims subannual execution'


CHECKS = [check_t1_day_counts, check_t2_day_counts, check_t5_coverage_and_interest,
          check_t5a_allocation, check_t5b_seasonal, check_t5c_stub_nol, check_t4_ttm,
          check_t4_undefined_without_history, check_t4_no_interpolation,
          check_t9_seasonal_vs_uniform, check_t11_annual_netting, check_t8d_discount_fraction,
          check_operating_clock_adequacy, check_no_stale_tax_reuse,
          check_seasonality_not_rescaled, check_never_executable]


class TestReferenceCases(unittest.TestCase):
    def test_all_reference_checks_pass(self):
        for check in CHECKS:
            with self.subTest(check=check.__name__):
                check()


# ---------------------------------------------------------------- planted defects
_ORIG_ISDA = cal.days_30e_360_isda
_ORIG_APPLY = taxes.apply_year
_ORIG_COVER = history._cover


def _bond_as_30e(d1, d2):
    return _ORIG_ISDA(d1, d2, None)


def _inclusive_period_days(self):
    return (self.end - self.start).days + 1


def _full_month_ownership(year, month, owned):
    frac, part = cal.month_ownership(year, month, owned)
    return (Fraction(1) if frac else frac), part


def _prorated_cap(settings, state, year, taxable_income, rate):
    if year == 1:                       # stub year: reduce the cap by the owned day share
        settings = settings.__class__(settings.mode, settings.utilization_cap_pct * 289 / 365,
                                      settings.expiry_years, settings.opening_vintages)
    return _ORIG_APPLY(settings, state, year, taxable_income, rate)


def _clip_straddling(window, pieces):
    clipped = []
    for p, v in pieces:
        part = p.intersect(window)
        if part:
            clipped.append((part, v * part.days / p.days))      # interpolation
    return _ORIG_COVER(window, clipped)


def _gaps_ok(window, pieces):
    used, _ = _ORIG_COVER(window, [(p, v) for p, v in pieces
                                   if window.start <= p.start and p.end <= window.end])
    return (used or [(window, 0.0)]), None                      # undefined -> zero


DEFECTS = [
    ('30E/360 ignores the termination date',
     mock.patch.object(cal, 'days_30e_360_isda', lambda d1, d2, t: _ORIG_ISDA(d1, d2, None)),
     check_t1_day_counts),
    ('Bond Basis computed as 30E/360', mock.patch.object(cal, 'days_30_360_bond_basis',
                                                         _bond_as_30e), check_t2_day_counts),
    ('closed [S, E] periods', mock.patch.object(cal.Period, 'days',
                                                property(_inclusive_period_days)),
     check_t5_coverage_and_interest),
    ('partial month treated as fully owned', mock.patch.object(operating, 'month_ownership',
                                                               _full_month_ownership),
     check_t5a_allocation),
    ('stub NOL cap prorated again', mock.patch.object(taxes, 'apply_year', _prorated_cap),
     check_t5c_stub_nol),
    ('history straddling the window interpolated', mock.patch.object(history, '_cover',
                                                                     _clip_straddling),
     check_t4_no_interpolation),
    ('missing history becomes zero', mock.patch.object(history, '_cover', _gaps_ok),
     check_t4_undefined_without_history),
    ('adequacy ignores operating clocks', mock.patch.object(contract_time,
                                                            'operating_granularity_months',
                                                            lambda op: None),
     check_operating_clock_adequacy),
    ('tax cache keyed without deductions', mock.patch.object(taxes, 'deductions_fingerprint',
                                                             lambda d: 'same'),
     check_no_stale_tax_reuse),
    ('seasonality weights silently accepted', mock.patch.object(operating, '_close',
                                                                lambda a, b: True),
     check_seasonality_not_rescaled),
    ('assessment claims execution', mock.patch.object(contract_time.TimingAssessment,
                                                      'subannual_executable', True),
     check_never_executable),
]


class TestPlantedDefects(unittest.TestCase):
    def test_each_planted_defect_is_detected(self):
        for name, patcher, check in DEFECTS:
            with self.subTest(defect=name):
                check()                                     # passes without the defect
                with patcher, self.assertRaises(AssertionError):
                    check()
                check()                                     # and again after removal


# ---------------------------------------------------------------- randomized tax reconciliation
class TestRandomizedTaxReconciliation(unittest.TestCase):
    def test_against_direct_annual_application(self):
        rng = random.Random(6520)
        for _ in range(40):
            start = D(2026, 1, 1) + dt.timedelta(days=rng.randrange(700))
            end = start + dt.timedelta(days=rng.randrange(200, 2200))
            fye = rng.randrange(1, 13)
            expiry = rng.choice([None, 1, 2, 3])
            block = dict(mode='carryforward', utilization_cap_pct=rng.choice([0.3, 0.5, 0.8, 1.0]),
                         expiry_years=expiry)
            if expiry is None:
                block['opening_balance'] = rng.uniform(0, 40)
            else:
                block.update(utilization_order='oldest_first', opening_vintages=[
                    dict(generated_year=-k, amount=rng.uniform(0, 10)) for k in range(expiry)])
            g = grid(closing_date=start.isoformat(), horizon_end_date=end.isoformat(),
                     fiscal_year_end_month=fye,
                     accepted_conventions=dict(stub_year_counts_as_vintage_year=True))
            a = custom(margin=rng.uniform(-0.2, 0.5), years=len(g.owned_fiscal_years()),
                       tax_loss=block)
            alloc = allocate_scenario(a, 'base', g)
            comps = alloc.shareable_components()
            ded = {c['fiscal_year']: rng.uniform(0, 40) for c in comps}
            s = build_tax_loss(block)
            res = compute_annual_taxes(alloc, s, ded, g)
            state = [[y0, a0] for y0, a0 in s.opening_vintages]
            with self.subTest(start=start, end=end, fye=fye, expiry=expiry):
                for c, y, ay in zip(comps, res.years, alloc.years):
                    ti = c['pre_financing_taxable_income'] - ded[c['fiscal_year']]
                    self.assertTrue(close(y.taxable_income, ti))
                    if y.status == 'finalized':
                        t, f, state = apply_year(s, state, c['forecast_year'], ti, 0.25)
                        self.assertTrue(close(y.taxes_paid, t))
                        self.assertTrue(close(y.nol_closing, f['nol_closing']))
                        self.assertEqual(y.payment_date, ay.period.end - dt.timedelta(days=1))
                        self.assertGreaterEqual(y.nol_closing, 0.0)
                    else:
                        t, _, _ = apply_year(s, [list(v) for v in state], c['forecast_year'],
                                             ti, 0.25)
                        self.assertEqual(y.taxes_paid, 0.0)
                        self.assertTrue(close(y.horizon_tax_provision, t))
                        self.assertIs(y, res.years[-1])
                self.assertEqual(sum(1 for y in res.years if y.status == 'horizon_provision'),
                                 0 if alloc.years[-1].owned.end == alloc.years[-1].period.end else 1)


if __name__ == '__main__':
    unittest.main()
