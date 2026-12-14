"""V065 tranche III T5: dated outcomes, TD20 claims, TD21 recovery on released LTM, TD22/TD37
recovery dates and ACT/365F discounting, TD30 lender ledger. Reference cases T3, T8, T8c, T8d,
T10a, T10b from actual dated ledger runs. Synthetic data only."""
import dataclasses
import datetime as dt
import unittest

from credit_engine.inputs import RefinancingMarket
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.ledger import DatedContract, run_dated
from credit_engine.timing.outcomes import (DatedRecoverySettingsError, act365,
                                           evaluate_dated_outcome, lender_ledger,
                                           outcome_from_result, recovery_date,
                                           validate_recovery_settings)
from tests.dated_helpers import (ALL, CLOSED_MARKET, NO_TAX, conv, fac_timing, feed, financing,
                                 grid, py, sched, term_loan, timing, version)

D = dt.date


def rec_settings(method='default_year_ebitda', multiple=6.0, cost=0.05, priority=2.0, months=12,
                 rate=0.10, normalized=0.0):
    return validate_recovery_settings(dict(
        valuation=dict(method=method, multiple=multiple, restructuring_cost_pct=cost,
                       priority_claims=priority, normalized_ebitda=normalized),
        recovery_delay_months=months, discount_rate=rate))


# ------------------------------------------------------------------ T8 fixture
def t8_inputs(cash, history=True, horizon='2028-01-01'):
    m = {'2027': [1.5] * 12}
    op = dict(monthly_forecasts=dict(
        revenue=dict(mode='reconciled_values', values_by_fiscal_year=m),
        other_operating_cash_costs=dict(mode='reconciled_values', values_by_fiscal_year=m)))
    kw = dict(operating=op)
    if history:
        kw['history'] = [dict(metric='ebitda', start=s, end=e, value=4.5,
                              availability_date='2027-01-01')
                         for s, e in (('2026-07-01', '2026-10-01'), ('2026-10-01', '2027-01-01'))]
    g = grid('2027-01-01', horizon, **kw)
    fd = feed(g, [py(1, revenue=18.0, other=18.0)], 0.0, opening_cash=cash)
    fin = financing([term_loan('FL', 100.0, spread=0.09, maturity_year=3, lender_share=0.4,
                               repayment_priority=1, recovery_priority=1),
                     term_loan('SL', 50.0, spread=0.11, maturity_year=3, lender_share=0.0,
                               repayment_priority=2, recovery_priority=2)])
    ft = {k: fac_timing('2027-01-01', '2029-12-31', '30E/360_ISDA',
                        sched(1, '2029-12-31', first='short')) for k in ('FL', 'SL')}
    v = version(fin, 1)
    dc = DatedContract(v, timing(v, ft, reporting=(1, 0)), g, conv(*ALL))
    return dc, fd, g


def t8(history=True, rs=None, keep=False):
    dc, fd, g = t8_inputs(1000.0)
    dry = run_dated(dc, fd, g, NO_TAX, CLOSED_MARKET)
    cash = sum(e['amount'] for e in dry.events_of('interest_paid') if e['date'] < D(2027, 7, 1))
    dc, fd, g = t8_inputs(cash, history)
    return evaluate_dated_outcome(dc, fd, g, NO_TAX, CLOSED_MARKET, rs or rec_settings(),
                                  keep_result=keep)


class TestT8ClaimsAndWaterfall(unittest.TestCase):
    def setUp(self):
        self.o, self.r = t8(keep=True)
        self.f = {f.facility_id: f for f in self.o.facilities}

    def test_default_and_claims(self):
        o = self.o
        self.assertEqual((o.status, o.default_date, o.default_type),
                         ('defaulted', D(2027, 7, 31), 'payment_default'))
        self.assertAlmostEqual(self.f['FL'].ead, 100.75, places=9)
        self.assertAlmostEqual(self.f['SL'].ead, 50 + 50 * 0.11 / 12, places=9)
        self.assertAlmostEqual(self.f['FL'].unpaid_cash_interest, 0.75, places=9)
        self.assertEqual(self.f['FL'].accrued_cash_interest, 0.0)   # 31 July not accrued

    def test_valuation_on_last_released_ltm(self):
        m = dict(self.o.valuation_measure)
        self.assertAlmostEqual(m['ebitda'], 18.0, places=9)
        self.assertEqual(m['measurement_date'], D(2027, 6, 30))    # never Dec-2027, never 31 Jul
        self.assertLessEqual(m['availability_date'], self.o.default_date)
        self.assertAlmostEqual(self.o.distributable_value, 100.6, places=9)

    def test_absolute_priority_and_lender_amounts(self):
        fl, sl = self.f['FL'], self.f['SL']
        self.assertAlmostEqual(fl.recovery, 100.6, places=9)
        self.assertEqual(sl.recovery, 0.0)                           # not pro rata across liens
        self.assertAlmostEqual(fl.lender_ead, 40.30, places=9)
        self.assertAlmostEqual(fl.lender_recovery, 40.24, places=9)
        self.assertAlmostEqual(self.o.lender_claim_loss, 0.06, places=9)
        self.assertAlmostEqual(self.o.lender_principal_loss, 0.0, places=12)
        self.assertTrue(self.o.lender_exposed_at_default and self.o.lender_loss_positive)
        self.assertAlmostEqual(self.o.claim_loss, 100.75 + 50 + 50 * 0.11 / 12 - 100.6, places=9)
        self.assertAlmostEqual(self.o.principal_loss, 50.0, places=9)

    def test_t8d_recovery_date_and_act365_discounting(self):
        self.assertEqual(self.o.recovery_date, D(2028, 7, 31))     # after the horizon: kept
        d = dict(self.o.discount)
        self.assertEqual((d['default_to_recovery_days'], d['closing_to_recovery_days']), (366, 577))
        self.assertAlmostEqual(d['lender_recovery_pv_at_default'], 36.572267, places=6)
        self.assertAlmostEqual(d['lender_recovery_pv_at_closing'], 34.611746, places=6)
        self.assertAlmostEqual(d['lender_economic_loss_at_default'], 40.30 - 36.572267, places=6)
        self.assertAlmostEqual(d['lender_economic_loss_at_closing'],
                               (40.30 - 40.24 / 1.1 ** (366 / 365)) / 1.1 ** (211 / 365), places=9)
        self.assertAlmostEqual(act365(D(2027, 7, 31), D(2028, 7, 31)), 1.002740, places=6)

    def test_immutable_fingerprinted_and_bound(self):
        o = self.o
        o.verify()
        with self.assertRaises(dataclasses.FrozenInstanceError):
            o.recovery = 0.0
        b = o.identity()
        for k in ('dated_result', 'feed', 'dated_contract', 'base_contract_version',
                  'contract_timing', 'time_grid', 'recovery_settings', 'tax_settings', 'engine'):
            self.assertIn(k, b)
        self.assertEqual(b['dated_result'], self.r.fingerprint)
        object.__setattr__(o, 'lender_recovery', 1.0)
        with self.assertRaises(IdentityMismatchError):
            o.verify()

    def test_lender_ledger_includes_post_horizon_recovery(self):
        rows = lender_ledger(self.r, self.o)
        rec = [r for r in rows if r[3] == 'recovery']
        self.assertEqual(rec, [(D(2028, 7, 31), 'FL', 'original', 'recovery', rec[0][4])])
        self.assertAlmostEqual(rec[0][4], 40.24, places=9)
        self.assertAlmostEqual(rows[0][4], -40.0)                    # funding is an outflow

    def test_result_from_other_inputs_is_refused(self):
        dc, fd, g = t8_inputs(5.0)
        with self.assertRaises(IdentityMismatchError):
            outcome_from_result(self.r, dc, fd, g, NO_TAX, CLOSED_MARKET, rec_settings())


class TestT8cMissingHistory(unittest.TestCase):
    def test_default_counted_and_recovery_undetermined(self):
        o, _ = t8(history=False)
        self.assertEqual(o.status, 'default_recovery_undetermined')
        self.assertTrue(o.defaulted)
        self.assertIn('insufficient_history', o.recovery_reason)
        self.assertIsNone(o.claim_loss)
        self.assertIsNone(o.lender_loss_positive)                    # undetermined, not False
        self.assertAlmostEqual(o.lender_ead, 40.30, places=9)          # exposure still known


class TestT3DatedOutcome(unittest.TestCase):
    def test_intra_year_default_outcome(self):
        from tests.test_dated_term_loans import t3
        r = t3()
        o = outcome_from_result(r, *_t3_inputs(), NO_TAX, CLOSED_MARKET, rec_settings())
        self.assertEqual((o.default_date, o.status), (D(2027, 6, 30), 'default_recovery_undetermined'))
        self.assertEqual(o.first_missed_obligation, ('interest', 'A', 2.0))
        self.assertAlmostEqual(o.borrower_ead, 102.0, places=9)


def _t3_inputs():
    from tests.dated_helpers import conv as cv
    rev = {'2026': [0.0] * 12, '2027': [1, 0, 0, 0, 0, 0, 2, 0, 0, 9, 0, 0]}
    oth = {'2026': [0.0] * 12, '2027': [0, 0, 0, 1.0, 0, 0, 0, 0, 0, 0, 0, 0]}
    op = dict(monthly_forecasts=dict(
        revenue=dict(mode='reconciled_values', values_by_fiscal_year=rev),
        other_operating_cash_costs=dict(mode='reconciled_values', values_by_fiscal_year=oth)))
    g = grid('2026-12-31', '2028-01-01', operating=op)
    fd = feed(g, [py(1), py(2, revenue=12.0, other=1.0)], 0.0, opening_cash=3.0)
    fin = financing([term_loan(principal=100.0, spread=0.10, maturity_year=3)])
    ft = {'A': fac_timing('2026-12-31', '2028-12-31', '30E/360_ISDA', sched(3, '2028-12-31'))}
    v = version(fin, 2)
    return DatedContract(v, timing(v, ft), g, cv('phase_order', 'segment_allocation_30_360')), fd, g


# ------------------------------------------------------------------ T10
def t10_outcome(share):
    from tests.test_dated_full_structures import monthly
    hist = [dict(metric='ebitda', start=f'2026-{m:02d}-01', end=f'2026-{m + 3:02d}-01'
                 if m < 10 else '2027-01-01', value=10.0,
                 availability_date='2027-01-01') for m in (4, 7, 10)]
    g = grid('2027-01-01', '2028-01-01', operating=monthly([0.0] * 12), history=hist)
    fd = feed(g, [py(1)], 0.04, opening_cash=0.725 + 0.75 * 8, minimum_cash=0.0)
    f1 = term_loan('F1', 100.0, spread=0.05, maturity_year=1, lender_share=0.5)
    f1['replacement'] = dict(lender_share=share)
    ft = {'F1': fac_timing('2027-01-01', '2027-06-30', '30E/360_ISDA',
                           sched(1, '2027-06-30', first='short'))}
    v = version(financing([f1]), 1)
    dc = DatedContract(v, timing(v, ft, reporting=(3, 0)), g, conv(*ALL))
    market = RefinancingMarket(4.0, 0.0, 0.05, 5, True)
    rs = rec_settings('normalized_ebitda', multiple=1.0, cost=0.0, priority=0.0, months=0,
                      rate=None, normalized=0.6 * 100.75)
    return evaluate_dated_outcome(dc, fd, g, NO_TAX, market, rs, keep_result=True)


class TestT10LenderPositions(unittest.TestCase):
    def test_10a_exited_lender_has_no_loss(self):
        o, r = t10_outcome(0.0)
        self.assertEqual((o.status, o.default_date), ('defaulted', D(2027, 10, 31)))
        f = {x.facility_id: x for x in o.facilities}
        self.assertEqual((f['F1'].status_at_end, f['F1'].lender_exit), ('repaid', D(2027, 6, 30)))
        self.assertEqual(f['F1'].lender_ead, 0.0)
        self.assertEqual(o.lender_ead, 0.0)
        self.assertFalse(o.lender_exposed_at_default)
        self.assertFalse(o.lender_loss_positive)                     # borrower default only
        self.assertTrue(o.borrower_exposure_positive)
        june = [x for x in lender_ledger(r, o) if x[0] == D(2027, 6, 30)]
        self.assertAlmostEqual(sum(x[4] for x in june), 50.375, places=9)

    def test_10b_replacement_investment_loss(self):
        o, r = t10_outcome(0.3)
        f = {x.facility_id: x for x in o.facilities}
        rep = f['F1_r1']
        self.assertEqual((rep.cohort, rep.replaces, rep.lender_entry),
                         ('replacement', 'F1', D(2027, 6, 30)))
        self.assertAlmostEqual(rep.lender_funded, 30.0, places=9)
        self.assertAlmostEqual(o.lender_ead, 30.225, places=9)
        self.assertAlmostEqual(o.lender_recovery, 18.135, places=9)
        self.assertAlmostEqual(o.lender_claim_loss, 12.090, places=9)
        self.assertAlmostEqual(o.lender_principal_loss, 11.865, places=9)
        self.assertEqual(f['F1'].lender_claim_loss, 0.0)            # original position repaid
        self.assertEqual(o.recovery_date, o.default_date)            # zero-month delay
        rows = lender_ledger(r, o)
        june = [x for x in rows if x[0] == D(2027, 6, 30)]
        self.assertAlmostEqual(sum(x[4] for x in june), 20.375, places=9)
        self.assertIn((D(2027, 6, 30), 'F1_r1', 'replacement', 'replacement_funding', -30.0), rows)


class TestSettingsAndDates(unittest.TestCase):
    def test_annual_delay_years_refused_and_validation(self):
        base = dict(valuation=dict(method='default_year_ebitda', multiple=5.0,
                                   restructuring_cost_pct=0.1), recovery_delay_months=6)
        validate_recovery_settings(base)
        for bad in (dict(base, recovery_delay_years=1.5), dict(base, recovery_delay_months=1.5),
                    dict(base, recovery_delay_months=True), dict(base, discount_rate=float('nan')),
                    dict(base, discount_rate=2.0)):
            with self.subTest(bad=bad), self.assertRaises(DatedRecoverySettingsError):
                validate_recovery_settings(bad)

    def test_anchored_month_roll(self):
        self.assertEqual(recovery_date(D(2027, 1, 31), 1), D(2027, 2, 28))
        self.assertEqual(recovery_date(D(2027, 2, 28), 12), D(2028, 2, 29))   # month-end anchor
        self.assertEqual(recovery_date(D(2027, 3, 15), 0), D(2027, 3, 15))
        self.assertEqual(recovery_date(D(2027, 1, 30), 1), D(2027, 2, 28))


if __name__ == '__main__':
    unittest.main()
