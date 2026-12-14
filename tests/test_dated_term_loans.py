"""V065 T4a: dated term-loan ledger - reference cases T1, T2, T3, T5, T13, T14 and
adversarial checks. Synthetic data only."""
import copy
import datetime as dt
import unittest

from credit_engine import forecast, load_assumptions
from credit_engine.inputs import build_company
from credit_engine.taxes import TaxLossSettings
from credit_engine.timing.feed import scenario_feed
from credit_engine.timing.ledger import (DatedContract, DatedExecutionRefusal, NotYetFixedRefusal,
                                         RefinancingInputRefusal, run_dated)
from tests.dated_helpers import (ALL_T4A, CLOSED_MARKET, OPEN_MARKET, conv, fac_timing, feed,
                                 financing, grid, py, run, sched, term_loan, timing, version)
from tests.helpers import SHIPPED_ASSUMPTIONS

D = dt.date


def interest_by_date(r):
    return {e['date']: e['amount'] for e in r.events_of('interest_paid')}


# ------------------------------------------------------------------ T1
def t1(day_count='30E/360_ISDA', opening_cash=200.0):
    g = grid('2026-12-31', '2028-01-01')
    fd = feed(g, [py(1), py(2)], 0.04, opening_cash=opening_cash)
    fin = financing([term_loan(principal=120.0, amort=[0.0, 0.2], maturity_year=2)])
    ft = {'A': fac_timing('2026-12-31', '2027-12-31', day_count, sched(1, '2027-12-31'),
                          amortization=sched(3, '2027-12-31'))}
    return run(fin, 2, ft, g, fd)


class TestT1MonthlyInterestQuarterlyAmortization(unittest.TestCase):
    def test_reference_values(self):
        r = t1()
        self.assertEqual(r.status, 'performing')
        expected = [0.9, 0.9, 0.9, 0.855, 0.855, 0.855, 0.81, 0.81, 0.81, 0.765, 0.765, 0.765]
        got = [v for _, v in sorted(interest_by_date(r).items())]
        for a, b in zip(got, expected):
            self.assertAlmostEqual(a, b, places=12)
        self.assertAlmostEqual(r.total('interest_paid'), 9.99, places=12)
        sched_paid = {e['date']: e['amount'] for e in r.events_of('scheduled_principal_paid')}
        self.assertEqual(sched_paid, {D(2027, 3, 31): 6.0, D(2027, 6, 30): 6.0,
                                      D(2027, 9, 30): 6.0})
        self.assertAlmostEqual(r.total('maturity_principal_paid'), 102.0, places=12)
        fac = r.closing_state['facilities']['A']
        self.assertEqual(fac['principal'], 0.0)
        self.assertTrue(fac['closed'])
        self.assertAlmostEqual(r.closing_state['cash'], 200 - 129.99, places=10)

    def test_must_fail_alternatives(self):
        r = t1()
        self.assertNotAlmostEqual(r.total('interest_paid'), 10.80, places=6)   # opening balance
        act = t1('ACT/360')
        self.assertNotAlmostEqual(act.total('interest_paid'), 9.99, places=6)  # other day count
        # 31 March accrues once, on 114 (not on 120 and 114, not on neither)
        self.assertAlmostEqual(interest_by_date(r)[D(2027, 4, 30)], 114 * 0.09 * 30 / 360)


# ------------------------------------------------------------------ T2
def t2(day_count, floor=0.035, reset=('in_advance', 0), rates=None, tax=None,
       horizon='2028-01-02'):
    g = grid('2027-01-01', horizon)
    rates = rates or {'2027-01': 0.04, '2027-04': 0.045, '2027-07': 0.03, '2027-10': 0.05,
                      None: 0.099}
    fd = feed(g, [py(1), py(2)], rates, opening_cash=50.0)
    fin = financing([term_loan(principal=100.0, spread=0.055, floor=floor, maturity_year=4)])
    ft = {'A': fac_timing('2027-01-01', '2030-01-01', day_count, sched(3, '2030-01-01', 'same_day'),
                          reset=dict(frequency_months=3, convention=reset[0],
                                     lookback_days=reset[1]))}
    kw = {} if tax is None else dict(tax=tax)
    return run(fin, 2, ft, g, fd, conventions=('phase_order', 'segment_allocation_30_360'), **kw)


class TestT2FloatingRateResetsAndFloor(unittest.TestCase):
    def test_act_360_and_30e_360(self):
        self.assertAlmostEqual(t2('ACT/360').total('interest_paid'),
                               2.375 + 100 * 0.1 * 91 / 360 + 2.3 + 100 * 0.105 * 92 / 360,
                               places=12)
        self.assertAlmostEqual(t2('ACT/360').total('interest_paid'), 9.886111, places=6)
        self.assertAlmostEqual(t2('30E/360_ISDA').total('interest_paid'), 9.75, places=12)
        q3 = interest_by_date(t2('30E/360_ISDA'))[D(2027, 10, 1)]
        self.assertAlmostEqual(q3, 2.25, places=12)                 # floored at 3.5 %

    def test_must_fail(self):
        self.assertAlmostEqual(t2('30E/360_ISDA', floor=0.0).total('interest_paid'), 9.625,
                               places=12)
        # the payment-date reading is different: the engine reads the observation date
        self.assertNotAlmostEqual(t2('30E/360_ISDA').total('interest_paid'),
                                  100 * 0.25 * (0.045 + 0.055 + 0.035 + 0.055 + 0.05 + 0.055
                                                + 0.099 + 0.055), places=6)

    def test_in_arrears_is_causal(self):
        arrears = {'2027-03': 0.04, '2027-06': 0.045, '2027-09': 0.03, '2027-12': 0.05,
                   None: 0.099}
        r = t2('30E/360_ISDA', reset=('in_arrears', 1), rates=arrears, horizon='2028-01-01')
        self.assertAlmostEqual(r.total('interest_paid'), 2.375 + 2.5 + 2.25, places=12)
        self.assertEqual(r.tax_years, ())        # due on the horizon end: disclosed, unpaid
        self.assertAlmostEqual(r.finalized_tax_liabilities[0]['deductions_used'], 9.75, places=12)
        # the stub fiscal year 2028 would need Q1-2028 interest fixed only on 2028-03-31
        with self.assertRaises(NotYetFixedRefusal):
            t2('30E/360_ISDA', reset=('in_arrears', 1), rates=arrears)
        # observation on the period end itself: the fiscal-year tax would need Q4 interest
        # that is fixed only on 2028-01-01 -> refused, never a future rate
        with self.assertRaises(NotYetFixedRefusal):
            t2('30E/360_ISDA', reset=('in_arrears', 0),
               rates={'2027-04': 0.04, '2027-07': 0.045, '2027-10': 0.03, '2028-01': 0.05,
                      None: 0.099})


# ------------------------------------------------------------------ T3
def t3_feed(g, q2=-1.0):
    rev = {'2026': [0.0] * 12, '2027': [1, 0, 0, 0, 0, 0, 2, 0, 0, 9, 0, 0]}
    oth = {'2026': [0.0] * 12, '2027': [0, 0, 0, -q2, 0, 0, 0, 0, 0, 0, 0, 0]}
    return rev, oth


def t3(q2_loss=1.0, opening_cash=3.0):
    rev = {'2026': [0.0] * 12, '2027': [1, 0, 0, 0, 0, 0, 2, 0, 0, 9, 0, 0]}
    oth = {'2026': [0.0] * 12, '2027': [0, 0, 0, q2_loss, 0, 0, 0, 0, 0, 0, 0, 0]}
    op = dict(monthly_forecasts=dict(
        revenue=dict(mode='reconciled_values', values_by_fiscal_year=rev),
        other_operating_cash_costs=dict(mode='reconciled_values', values_by_fiscal_year=oth)))
    g = grid('2026-12-31', '2028-01-01', operating=op)
    fd = feed(g, [py(1), py(2, revenue=12.0, other=q2_loss)], 0.0, opening_cash=opening_cash)
    fin = financing([term_loan(principal=100.0, spread=0.10, maturity_year=3)])
    ft = {'A': fac_timing('2026-12-31', '2028-12-31', '30E/360_ISDA', sched(3, '2028-12-31'))}
    return run(fin, 2, ft, g, fd, conventions=('phase_order', 'segment_allocation_30_360'))


class TestT3IntraYearDefault(unittest.TestCase):
    def test_payment_default_before_year_end(self):
        r = t3()
        self.assertEqual(r.status, 'payment_default')
        self.assertEqual(r.default['date'], D(2027, 6, 30))
        self.assertEqual(r.default['type'], 'payment_default')
        self.assertEqual(r.default['first_missed_obligation'],
                         dict(kind='interest', facility='A', amount=2.0))
        self.assertAlmostEqual(r.default['cash_after'], 0.0)
        self.assertEqual(r.default['fiscal_year'], 2027)
        # the annual view would not default: 3 + 11 - 10 = 4 >= 0
        self.assertGreaterEqual(3.0 + 11.0 - 10.0, 0)

    def test_no_default_when_q2_is_not_a_loss(self):
        self.assertEqual(t3(opening_cash=10.0).status, 'performing')


# ------------------------------------------------------------------ T5 (interest part)
class TestT5StubInterest(unittest.TestCase):
    def test_first_stub_period(self):
        g = grid('2027-03-18', '2027-06-01')
        fd = feed(g, [py(1)], 0.04, opening_cash=10.0)
        fin = financing([term_loan(principal=100.0, spread=0.05, maturity_year=3)])
        ft = {'A': fac_timing('2027-03-18', '2028-12-31', 'ACT/360',
                              sched(1, '2028-12-31', first='short'))}
        r = run(fin, 1, ft, g, fd, conventions=('phase_order',))
        got = interest_by_date(r)
        self.assertAlmostEqual(got[D(2027, 3, 31)], 0.325, places=12)       # 13 days
        self.assertAlmostEqual(got[D(2027, 4, 30)], 0.75, places=12)        # 30 days
        self.assertNotAlmostEqual(got[D(2027, 3, 31)], 0.35, places=6)      # not 14 days


# ------------------------------------------------------------------ taxes with actual deductions
def taxed(spread, tax_settings=None, closing='2027-01-01', horizon='2029-01-01', pik=0.0):
    g = grid(closing, horizon)
    fd = feed(g, [py(1, revenue=40.0, tax_rate=0.25), py(2, revenue=40.0, tax_rate=0.25)], 0.04,
              opening_cash=5.0)
    fin = financing([term_loan(principal=100.0, spread=spread, pik=pik, maturity_year=4)])
    ft = {'A': fac_timing(closing, '2031-12-31', 'ACT/360', sched(1, '2031-12-31', first='short'),
                          pik='interest_payment_dates' if pik else None)}
    return run(fin, 2, ft, g, fd, conventions=('phase_order',),
               tax=tax_settings or TaxLossSettings())


class TestTaxesWithActualDeductions(unittest.TestCase):
    def test_hand_values_and_structure_dependence(self):
        r = taxed(0.05)
        y = r.tax_years[0]
        ded = 100 * 0.09 * 365 / 360                  # every owned day of 2027, day L included
        self.assertAlmostEqual(y.financing_deductions, ded, places=10)
        self.assertAlmostEqual(y.taxes_paid, 0.25 * (40 - ded), places=10)
        self.assertEqual(y.payment_date, D(2027, 12, 31))    # T2 reference date (unchanged)
        self.assertEqual(r.tax_settlements[0]['due_date'], D(2028, 1, 1))   # FYE-1 settlement
        self.assertEqual([e['date'] for e in r.events_of('tax_paid')],
                         [D(2028, 1, 1)])
        # FY2028's tax is due on the horizon end: a finalized liability, unpaid, not a default
        self.assertEqual([x['due_date'] for x in r.finalized_tax_liabilities], [D(2029, 1, 1)])
        self.assertEqual(r.status, 'performing')
        other = taxed(0.07)
        self.assertLess(other.tax_years[0].taxes_paid, y.taxes_paid)     # structure-specific

    def test_nol_and_pik_deductions(self):
        s = TaxLossSettings('carryforward', 0.5, None, ((0, 20.0),))
        r = taxed(0.05, s, pik=0.02)
        y = r.tax_years[0]
        ded = 100 * 0.09 * 365 / 360
        self.assertGreater(y.financing_deductions, ded)                   # PIK is deductible
        self.assertAlmostEqual(y.nol_used, min(20.0, 0.5 * (40 - y.financing_deductions)),
                               places=10)
        caps = r.events_of('pik_capitalized')
        self.assertEqual(caps[0]['date'], D(2027, 1, 31))
        self.assertAlmostEqual(caps[0]['amount'], 100 * 0.02 * 30 / 360, places=12)

    def test_horizon_provision_is_noncash(self):
        r = taxed(0.05, horizon='2028-07-01')
        self.assertEqual(len(r.tax_years), 1)
        self.assertEqual(r.horizon_tax_provision.status, 'horizon_provision')
        self.assertEqual(len(r.events_of('tax_paid')), 1)


class TestFiscalYearEndSettlement(unittest.TestCase):
    def amortizing(self, opening_cash):
        g = grid('2026-12-31', '2029-01-01')
        fd = feed(g, [py(1), py(2, revenue=1.0, tax_rate=0.25), py(3, revenue=1.0, tax_rate=0.25)],
                  0.04, opening_cash=opening_cash)
        fin = financing([term_loan(principal=100.0, amort=0.2, maturity_year=5)])
        ft = {'A': fac_timing('2026-12-31', '2030-12-31', 'ACT/360', sched(3, '2030-12-31'),
                              amortization=sched(3, '2030-12-31'))}
        return run(fin, 3, ft, g, fd)

    def test_scheduled_payment_on_the_last_day_is_consistent(self):
        r = self.amortizing(200.0)
        self.assertEqual(r.status, 'performing')
        dec31 = [e for e in r.events_of('scheduled_principal_paid') if e['date'] == D(2027, 12, 31)]
        self.assertAlmostEqual(dec31[0]['amount'], 5.0)


# ------------------------------------------------------------------ T13 timing fixture
class TestT13ReleasedSnapshots(unittest.TestCase):
    def test_release_dates_and_no_look_ahead(self):
        g = grid('2027-01-01', '2028-01-01')
        fd = feed(g, [py(1, revenue=120.0)], 0.04, opening_cash=50.0)
        fin = financing([term_loan(principal=100.0, maturity_year=3)])
        ft = {'A': fac_timing('2027-01-01', '2029-12-31', 'ACT/360', sched(3, '2029-12-31',
                                                                           first='short'))}
        r = run(fin, 1, ft, g, fd, conventions=('phase_order',), reporting=(1, 45))
        measurement, availability = D(2027, 6, 30), D(2027, 6, 30) + dt.timedelta(days=45)
        self.assertEqual(availability, D(2027, 8, 14))
        snap = r.released_snapshot(availability)
        self.assertEqual(snap.measurement_date, measurement)            # not July (09-14)
        self.assertEqual(r.released_snapshot(availability - dt.timedelta(days=1)).measurement_date,
                         D(2027, 5, 31))
        july = [s for s in r.snapshots if s.measurement_date == D(2027, 7, 31)][0]
        self.assertEqual(july.availability_date, D(2027, 9, 14))
        # insufficient post-closing history: LTM undefined (never 0) before 12 months
        self.assertIsNone(snap.ltm_ebitda)
        self.assertEqual(snap.ltm_reason, 'insufficient_history')
        notice_deadline = availability + dt.timedelta(days=6)
        cure_deadline = D(2027, 8, 18) + dt.timedelta(days=30)               # actual notice + 30
        self.assertEqual((notice_deadline, cure_deadline), (D(2027, 8, 20), D(2027, 9, 17)))
        # a test date creates no payment default; the next interest payment is paid in full
        self.assertEqual(r.status, 'performing')
        self.assertIn(D(2027, 9, 30), interest_by_date(r))


# ------------------------------------------------------------------ T14 ordering
class TestT14Ordering(unittest.TestCase):
    def test_measurement_versus_principal_payment(self):
        g = grid('2026-12-31', '2027-07-01')
        fd = feed(g, [py(1), py(2, revenue=100.0)], 0.04, opening_cash=50.0)
        fin = financing([term_loan(principal=100.0, amort=[0.0, 0.4], maturity_year=3)])
        ft = {'A': fac_timing('2026-12-31', '2029-12-31', 'ACT/360', sched(3, '2029-12-31'),
                              amortization=sched(3, '2029-12-31'))}
        r = run(fin, 2, ft, g, fd, diagnostics=True)
        snap = [s for s in r.snapshots if s.measurement_date == D(2027, 3, 31)][0]
        self.assertAlmostEqual(snap.debt, 90.0)                      # P9: after the payment
        groups = [o for o in r.ordering if o['date'] == D(2027, 3, 31)
                  and o['group'] == 'measurement_vs_payments']
        self.assertEqual(groups[0]['result'], 'ordering_sensitive')
        self.assertEqual(groups[0]['outcomes'], dict(measure_before_payments=100.0,
                                                     measure_after_payments=90.0))
        self.assertTrue(any('phase_order' in c for c in r.conventions_in_force))

    def test_payment_class_order_sensitivity_and_feasibility(self):
        r = taxed(0.05)
        self.assertEqual(r.status, 'performing')
        # a shortfall day: interest and principal due with too little cash
        g = grid('2026-12-31', '2027-07-01')
        fd = feed(g, [py(1), py(2)], 0.04, opening_cash=6.0)
        fin = financing([term_loan('A', 100.0, amort=[0.0, 0.2], maturity_year=3,
                                   repayment_priority=1),
                         term_loan('B', 50.0, maturity_year=3, repayment_priority=2)])
        tl = fac_timing('2026-12-31', '2029-12-31', 'ACT/360', sched(3, '2029-12-31'),
                        amortization=sched(3, '2029-12-31'))
        tb = fac_timing('2026-12-31', '2029-12-31', 'ACT/360', sched(3, '2029-12-31'))
        r = run(fin, 2, {'A': tl, 'B': tb}, g, fd, diagnostics=True)
        self.assertEqual(r.status, 'payment_default')
        groups = [o for o in r.ordering if o['group'] == 'payment_class_order']
        self.assertTrue(groups)
        # every permutation keeps the default check after payments (feasible orders only)
        self.assertTrue(all(len(k.split(',')) == 3 for k in groups[0]['outcomes']))

    def test_input_listing_order_is_irrelevant(self):
        g = grid('2026-12-31', '2027-07-01')
        fd = feed(g, [py(1), py(2)], 0.04, opening_cash=6.0)
        a = term_loan('A', 100.0, amort=[0.0, 0.2], maturity_year=3, repayment_priority=1)
        b = term_loan('B', 50.0, maturity_year=3, repayment_priority=1)
        tl = fac_timing('2026-12-31', '2029-12-31', 'ACT/360', sched(3, '2029-12-31'),
                        amortization=sched(3, '2029-12-31'))
        tb = fac_timing('2026-12-31', '2029-12-31', 'ACT/360', sched(3, '2029-12-31'))
        r1 = run(financing([a, b]), 2, {'A': tl, 'B': tb}, g, fd)
        r2 = run(financing([b, a]), 2, {'A': tl, 'B': tb}, g, fd)
        self.assertEqual(r1.default['unpaid'], r2.default['unpaid'])
        self.assertEqual(r1.default['date'], r2.default['date'])


# ------------------------------------------------------------------ no look-ahead
class TestNoLookAhead(unittest.TestCase):
    def run_with(self, oct_nov, nov_rate):
        rev = {'2027': [10, 10, 10, 10, 10, 10, 10, 10, 10] + oct_nov + [10],
               '2028': [10] * 12}
        op = dict(monthly_forecasts=dict(revenue=dict(mode='reconciled_values',
                                                      values_by_fiscal_year=rev)))
        g = grid('2027-01-01', '2029-01-01', operating=op)
        rates = {'2027-11': nov_rate, None: 0.04}
        fd = feed(g, [py(1, revenue=120.0, tax_rate=0.25), py(2, revenue=120.0, tax_rate=0.25)],
                  rates, opening_cash=2.0)
        fin = financing([term_loan(principal=100.0, maturity_year=4)])
        ft = {'A': fac_timing('2027-01-01', '2030-12-31', 'ACT/360',
                              sched(1, '2030-12-31', first='short'))}
        return run(fin, 2, ft, g, fd, conventions=('phase_order',), reporting=(1, 30))

    def test_future_months_do_not_change_earlier_decisions(self):
        base = self.run_with([10, 10], 0.04)
        moved = self.run_with([1, 19], 0.20)          # same annual total, different future
        cut = D(2027, 10, 1)
        before = [e for e in base.events if e['date'] < cut]
        self.assertEqual(before, [e for e in moved.events if e['date'] < cut])
        self.assertEqual([s for s in base.snapshots if s.availability_date < cut],
                         [s for s in moved.snapshots if s.availability_date < cut])
        self.assertNotEqual(base.events, moved.events)      # the future itself does differ


# ------------------------------------------------------------------ refusals
class TestRefusals(unittest.TestCase):
    def setUp(self):
        self.g = grid('2026-12-31', '2028-01-01')
        self.fin = financing([term_loan(principal=100.0, amort=0.1, maturity_year=3)])
        self.v = version(self.fin, 2)
        self.ft = {'A': fac_timing('2026-12-31', '2029-12-31', '30E/360_ISDA',
                                   sched(3, '2029-12-31'), amortization=sched(3, '2029-12-31'))}

    def prepare(self, conventions=ALL_T4A, ft=None, fin=None, **kw):
        v = version(fin, 2) if fin else self.v
        return DatedContract(v, timing(v, ft or self.ft, **kw), self.g, conv(*conventions))

    def test_conventions_must_be_explicit(self):
        self.prepare()
        for missing in ALL_T4A:
            if missing == 'tax_settlement_timing':
                continue                 # conv() always adds it; refused directly below
            with self.subTest(missing=missing), self.assertRaises(DatedExecutionRefusal):
                self.prepare(tuple(c for c in ALL_T4A if c != missing))
        no_tax = {k: v for k, v in conv(*ALL_T4A).items() if k != 'tax_settlement_timing'}
        with self.assertRaises(DatedExecutionRefusal):
            DatedContract(self.v, timing(self.v, self.ft), self.g, no_tax)
        with self.assertRaises(DatedExecutionRefusal):
            DatedContract(self.v, timing(self.v, self.ft), self.g,
                          dict(phase_order=dict(value='other', accepted_by='x', reason='y')))
        with self.assertRaises(DatedExecutionRefusal):
            DatedContract(self.v, timing(self.v, self.ft), self.g,
                          dict(unknown=dict(value='x', accepted_by='x', reason='y')))

    def test_unsupported_terms(self):
        rev = dict(id='R', type='revolver', label='R', opening_principal=0.0, commitment=10.0,
                   cash_spread=0.04, commitment_fee=0.005, maturity_year=3, repayment_priority=1,
                   recovery_priority=1, lender_share=0.0, replacement=dict(lender_share=0.0))
        fin = financing([term_loan(principal=100.0, amort=0.1, maturity_year=3), rev])
        ft = dict(self.ft, R=fac_timing('2026-12-31', '2029-12-31', '30E/360_ISDA',
                                        sched(3, '2029-12-31'), fee=sched(3, '2029-12-31')))
        with self.assertRaises(DatedExecutionRefusal):    # revolver timing must be accepted
            self.prepare(fin=fin, ft=ft)
        self.prepare(fin=fin, ft=ft, conventions=ALL_T4A + ('revolver_cash_management',))
        with self.assertRaises(DatedExecutionRefusal):    # a same-day sweep reads an open day
            self.prepare(fin=financing(self.fin['facilities'], sweep=('excess_cash_flow', 0.5)),
                         sweep_timing=(12, 0))
        self.prepare(fin=financing(self.fin['facilities'], sweep=('excess_cash_flow', 0.5)),
                     sweep_timing=(12, 90))
        order = ['P1_funding', 'P0_contract_version', 'P2_operating_flows', 'P3_accrual_close',
                 'P4_obligations', 'P5_funding_sources', 'P6_payments', 'P7_pik_capitalisation',
                 'P8_default_checks', 'P9_observations']
        with self.assertRaises(DatedExecutionRefusal):             # non-default contract order
            self.prepare(event_order=order)
        lookback = copy.deepcopy(self.ft)
        lookback['A']['rate_reset']['lookback_days'] = 5          # pre-closing observation
        with self.assertRaises(DatedExecutionRefusal):
            self.prepare(ft=lookback)
        irregular = copy.deepcopy(self.ft)
        irregular['A']['amortization'] = sched(3, '2029-11-30', first='short', final='short')
        irregular['A']['funding_date'] = '2026-12-31'
        with self.assertRaises(DatedExecutionRefusal):             # irregular instalment period
            self.prepare(ft=irregular)

    def test_refinancing_needs_a_released_ltm(self):
        g = grid('2027-01-01', '2028-01-01')
        fd = feed(g, [py(1)], 0.04, opening_cash=500.0)
        fin = financing([term_loan(principal=100.0, maturity_year=1)])
        ft = {'A': fac_timing('2027-01-01', '2027-12-31', 'ACT/360', sched(3, '2027-12-31',
                                                                           first='short'))}
        with self.assertRaises(RefinancingInputRefusal):          # no released LTM (TD26)
            run(fin, 1, ft, g, fd, conventions=('phase_order',), market=OPEN_MARKET)
        r = run(fin, 1, ft, g, fd, conventions=('phase_order',), market=CLOSED_MARKET)
        self.assertAlmostEqual(r.total('maturity_principal_paid'), 100.0)

    def test_immutability(self):
        r = t1()
        with self.assertRaises(AttributeError):
            r.status = 'x'
        dc = self.prepare()
        with self.assertRaises(AttributeError):
            dc.phase_map = 'legacy_annual'


# ------------------------------------------------------------------ annual-equivalent configuration
def annual_equivalent(assumptions, scenario, fin, compare_years):
    a = copy.deepcopy(assumptions)
    years = a['forecast_years']
    g = grid('2027-01-01', f'{2027 + compare_years}-01-02', ledger=12)
    v = version(fin, years)
    fac = {}
    for f in fin['facilities']:
        mat = f'{2027 + f["maturity_year"]}-01-01'
        fac[f['id']] = fac_timing('2027-01-01', mat, '30E/360_ISDA', sched(12, mat, 'same_day'),
                                  amortization=sched(12, mat, 'same_day')
                                  if f.get('amortization_pct') else None,
                                  pik='interest_payment_dates' if f.get('pik_rate') else None)
    t = timing(v, fac, reporting=(12, 0))
    dc = DatedContract(v, t, g, conv(*ALL_T4A), phase_map='legacy_annual')
    sub = copy.deepcopy(a)
    sub['forecast_years'] = years
    fd = scenario_feed(sub, scenario, g)
    company = build_company(a)
    from credit_engine.inputs import build_market
    market = build_market(a['scenarios'][scenario])
    dated = run_dated(dc, fd, g, company.tax_loss, market)
    legacy = forecast(a, scenario, fin)
    return dated, legacy


class TestAnnualEquivalentConfiguration(unittest.TestCase):
    def setUp(self):
        self.a = load_assumptions(SHIPPED_ASSUMPTIONS)

    def compare(self, a, scenario, fin, years):
        dated, legacy = annual_equivalent(a, scenario, fin, years)
        rows = legacy.rows
        for t in range(1, years + 1):
            row = rows[t - 1]
            settle = D(2027 + t, 1, 1)
            led = [x for x in dated.ledger if x['date'] == settle]
            if dated.default and dated.default['date'] <= settle:
                self.assertEqual(row['default_type'], dated.default['type'])
                self.assertEqual(dated.default['date'], settle)
                return dated, legacy
            self.assertFalse(row['default_proxy'], f'legacy defaults in year {t}')
            ty = [y for y in dated.tax_years if y.fiscal_year == 2026 + t][0]
            self.assertAlmostEqual(ty.taxes_paid, row['cash_taxes'], delta=1e-9)
            self.assertAlmostEqual(ty.nol_closing, row['nol_closing'], delta=1e-9)
            self.assertAlmostEqual(led[0]['closing_cash'], row['cash'], delta=1e-9)
            self.assertAlmostEqual(led[0]['debt'], row['debt'], delta=1e-9)
            interest = sum(e['amount'] for e in dated.events_of('interest_paid')
                           if e['date'] == settle)
            self.assertAlmostEqual(interest, row['cash_interest'], delta=1e-9)
        return dated, legacy

    def test_term_loan_structures_reproduce_legacy(self):
        fin = financing([term_loan('first_lien_tl', 200.0, spread=0.045, floor=0.005, amort=0.01,
                                   maturity_year=8, repayment_priority=2, lender_share=0.1),
                         term_loan('second_lien_tl', 50.0, spread=0.065, floor=0.005, pik=0.02,
                                   maturity_year=9, repayment_priority=3, recovery_priority=2)])
        for scenario in ('base', 'downside'):
            with self.subTest(scenario=scenario):
                self.compare(self.a, scenario, fin, 6)

    def test_with_tax_losses_and_maturity_from_cash(self):
        a = copy.deepcopy(self.a)
        a['company']['tax_loss_carryforward'] = dict(mode='carryforward', utilization_cap_pct=0.8,
                                                     expiry_years=None, opening_balance=60.0)
        a['scenarios']['base']['market']['refinancing']['available'] = False
        fin = financing([term_loan('tl', 40.0, spread=0.05, floor=0.01, amort=[0.05] * 7,
                                   maturity_year=3, lender_share=0.2),
                         term_loan('hold', 30.0, spread=0.08, pik=0.03, maturity_year=9,
                                   repayment_priority=2)])
        dated, _ = self.compare(a, 'base', fin, 6)
        self.assertEqual(dated.status, 'performing')
        self.assertTrue(any(e['facility'] == 'tl' for e in dated.events_of('facility_closed')))

    def test_default_year_and_type_match(self):
        a = copy.deepcopy(self.a)
        a['scenarios']['severe']['market']['refinancing']['available'] = False
        fin = financing([term_loan('tl', 600.0, spread=0.06, floor=0.01, amort=0.05,
                                   maturity_year=8)])
        dated, legacy = self.compare(a, 'severe', fin, 6)
        self.assertNotEqual(dated.status, 'performing')
        self.assertTrue(any(r['default_proxy'] for r in legacy.rows))


if __name__ == '__main__':
    unittest.main()


class TestCommonPathsAcrossStructures(unittest.TestCase):
    """T12 (paths part): two structures evaluated on identical saved subannual paths."""

    def test_same_arrays_and_feeds_for_every_structure(self):
        from credit_engine.paths import generate
        from credit_engine.timing import subannual_paths as sp
        from credit_engine.timing.feed import path_feed
        from tests.paths_helpers import assumptions, settings
        ps = generate(assumptions(), settings(path_count=12))
        g = grid('2027-01-01', '2030-01-01')
        sub = sp.generate_subannual(ps, g, dict(
            schema_version='V065-PATHS-1', volatility=dict(revenue=0.05, ebitda_margin=0.03,
                                                           reference_rate=0.003),
            persistence=0.5, correlation='annual_default'))
        before = sub.fingerprint

        def structure(spread):
            fin = financing([term_loan('tl', 300.0, spread=spread, floor=0.005, maturity_year=6)])
            v = version(fin, 3)
            t = timing(v, {'tl': fac_timing('2027-01-01', '2033-01-01', 'ACT/360',
                                            sched(3, '2033-01-01', 'same_day'))})
            return DatedContract(v, t, g, conv('phase_order'))
        a, b = structure(0.04), structure(0.09)
        company = ps.company
        outcomes = []
        for i in range(12):
            fa, fb = path_feed(sub, ps, g, i), path_feed(sub, ps, g, i)
            self.assertEqual(fa.fingerprint, fb.fingerprint)          # common random numbers
            ra = run_dated(a, fa, g, company.tax_loss, ps.market)
            rb = run_dated(b, fb, g, company.tax_loss, ps.market)
            self.assertEqual(ra.basis['feed'], rb.basis['feed'])
            outcomes.append((ra.status, rb.status))
        self.assertEqual(sub.fingerprint, before)
        sub.verify(ps, g)                                              # arrays untouched
        # a cheaper structure never defaults where the dearer one survives on the same path
        self.assertFalse(any(sa != 'performing' and sb == 'performing' for sa, sb in outcomes))
