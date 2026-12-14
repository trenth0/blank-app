"""V065 tranche II, FYE-1: a completed fiscal year's tax is determined from the financing
cost accrued through the year's last day and settled on the first day after it. Targeted
regressions: year-end draws, principal payments, sweeps, PIK, insufficient cash, stub years,
horizon boundaries, no circularity, no look-ahead, no double counting. Synthetic data only."""
import datetime as dt
import unittest

from credit_engine.taxes import TaxLossSettings
from credit_engine.timing.ledger import DatedContract, DatedExecutionRefusal, run_dated
from tests.dated_helpers import (ALL, CLOSED_MARKET, conv, fac_timing, feed, financing, grid, py,
                                 revolver, run, sched, term_loan, timing, version)

D = dt.date
TAX = TaxLossSettings()
DED_365 = 100 * 0.09 * 365 / 360          # 9% on 100 for every day of a 365-day fiscal year


def case(closing='2027-01-01', horizon='2029-01-01', cash=10.0, with_revolver=False, pik=0.0,
         p1=None, p2=None, commit=50.0, sweep=None, amort=0.0, freq=12, min_cash=0.0, years=2):
    """Zero net operating cash (revenue = capex = 40) so that the opening cash is the only
    liquidity; the taxable income is 40 less the financing deductions at 25%."""
    g = grid(closing, horizon)
    p1 = p1 or py(1, revenue=40.0, capex=40.0, tax_rate=0.25)
    p2 = p2 or py(2, revenue=40.0, capex=40.0, tax_rate=0.25)
    stub = [py(1)] if years == 3 else []             # closing on 31 Dec: a one-day first year
    fd = feed(g, stub + [p1, p2], 0.04, opening_cash=cash, minimum_cash=min_cash)
    facs = [term_loan('A', 100.0, spread=0.05, pik=pik, amort=amort, maturity_year=4,
                      repayment_priority=2)]
    s = sched(freq, '2031-12-31', first='short')
    ft = {'A': fac_timing(closing, '2031-12-31', 'ACT/360', s,
                          pik='interest_payment_dates' if pik else None,
                          amortization=s if amort else None)}
    if with_revolver:
        facs.append(revolver('R', commitment=commit, fee=0.0, maturity_year=4))
        ft['R'] = fac_timing(closing, '2031-12-31', 'ACT/360', s)
    fin = financing(facs, sweep=sweep or ('none', 0.0))
    v = version(fin, years)
    t = timing(v, ft, sweep_timing=(12, 1) if sweep else None)
    dc = DatedContract(v, t, g, conv(*ALL))
    return run_dated(dc, fd, g, TAX, CLOSED_MARKET)


class TestConventionAndMap(unittest.TestCase):
    def test_settlement_convention_must_be_accepted(self):
        g = grid('2027-01-01', '2029-01-01')
        fin = financing([term_loan('A', 100.0, maturity_year=4)])
        v = version(fin, 2)
        t = timing(v, {'A': fac_timing('2027-01-01', '2031-12-31', 'ACT/360',
                                       sched(12, '2031-12-31', first='short'))})
        missing = {k: x for k, x in conv('phase_order').items() if k != 'tax_settlement_timing'}
        with self.assertRaises(DatedExecutionRefusal) as cm:
            DatedContract(v, t, g, missing)
        self.assertIn('tax_settlement_timing', str(cm.exception))
        bad = dict(missing, tax_settlement_timing=dict(value='last_day', accepted_by='a',
                                                       reason='b'))
        with self.assertRaises(DatedExecutionRefusal):
            DatedContract(v, t, g, bad)
        ok = DatedContract(v, t, g, conv('phase_order'))
        self.assertTrue(any('tax_settlement_timing' in c for c in ok.conventions_in_force))
        other = DatedContract(v, t, g, dict(conv('phase_order'), tax_settlement_timing=dict(
            value='first_day_after_fiscal_year_end', accepted_by='someone else', reason='x')))
        self.assertNotEqual(ok.fingerprint, other.fingerprint)    # the acceptance is fingerprinted


class TestSettlementDateAndDeduction(unittest.TestCase):
    def test_hand_values_with_year_end_day_accrued(self):
        r = case(cash=50.0)
        y = r.tax_years[0]
        self.assertAlmostEqual(y.financing_deductions, DED_365, places=10)   # day L included
        s = r.tax_settlements[0]
        self.assertEqual((s['fiscal_year'], s['due_date']), (2027, D(2028, 1, 1)))
        self.assertAlmostEqual(s['amount_paid'], 0.25 * (40.0 - DED_365), places=10)
        self.assertEqual([e['date'] for e in r.events_of('tax_paid')], [D(2028, 1, 1)])

    def test_no_look_ahead_next_year_inputs_do_not_change_the_tax(self):
        a = case(cash=50.0)
        b = case(cash=50.0, p2=py(2, revenue=400.0, capex=0.0, tax_rate=0.4))
        self.assertEqual(a.tax_years[0].taxes_paid, b.tax_years[0].taxes_paid)
        self.assertEqual(a.tax_settlements[0]['amount_due'], b.tax_settlements[0]['amount_due'])


class TestYearEndFunding(unittest.TestCase):
    def test_revolver_draw_on_the_settlement_day_funds_the_tax(self):
        # interest of 9.1 is paid on 31 Dec, leaving 0.9; the 7.71875 tax on 1 Jan is drawn
        r = case(with_revolver=True)
        self.assertEqual(r.status, 'performing')
        self.assertAlmostEqual(r.tax_years[0].financing_deductions, DED_365, places=10)
        self.assertAlmostEqual(r.tax_years[0].taxes_paid, 7.71875, places=10)
        draws = [e for e in r.events_of('revolver_draw') if e['date'] == D(2028, 1, 1)]
        self.assertAlmostEqual(draws[0]['amount'], 7.71875 - 0.9, places=10)
        self.assertEqual(len(r.events_of('tax_paid')), 1)

    def test_no_circularity_the_tax_does_not_depend_on_the_revolver_size(self):
        small = case(with_revolver=True, commit=10.0)
        large = case(with_revolver=True, commit=500.0)
        self.assertEqual(small.tax_years[0].taxes_paid, large.tax_years[0].taxes_paid)
        self.assertEqual(small.tax_years[0].financing_deductions,
                         large.tax_years[0].financing_deductions)

    def test_the_draw_interest_belongs_to_the_next_fiscal_year(self):
        r = case(with_revolver=True)
        self.assertGreater(r.tax_years[0].financing_deductions, 0.0)
        # the 2028 provision (or tax) includes revolver interest from 1 Jan; 2027 does not
        self.assertAlmostEqual(r.tax_years[0].financing_deductions, DED_365, places=10)

    def test_insufficient_cash_without_a_revolver_is_a_tax_payment_default(self):
        r = case(with_revolver=False)
        self.assertEqual(r.status, 'payment_default')
        self.assertEqual(r.default['date'], D(2028, 1, 1))
        self.assertEqual(r.default['first_missed_obligation']['kind'], 'tax')
        self.assertAlmostEqual(r.default['unpaid'][0]['amount'], 7.71875 - 0.9, places=10)


class TestYearEndPrincipalAndSweeps(unittest.TestCase):
    def test_instalment_on_the_last_day_no_longer_refused(self):
        # 20% a year, one instalment of 20 on 31 Dec 2027, then the tax on 1 Jan 2028
        r = case(closing='2026-12-31', horizon='2029-01-01', cash=100.0, amort=0.2, years=3)
        paid = [e for e in r.events_of('scheduled_principal_paid') if e['date'] == D(2027, 12, 31)]
        self.assertEqual(r.status, 'performing')
        self.assertAlmostEqual(paid[0]['amount'], 20.0, places=10)
        # day L accrues on the balance after that instalment (80), known before the tax
        y = [t for t in r.tax_years if t.fiscal_year == 2027][0]
        self.assertAlmostEqual(y.financing_deductions,
                               100 * 0.09 * 364 / 360 + 80 * 0.09 / 360, places=10)

    def test_unpaid_instalment_on_the_last_day_is_a_payment_default_on_that_day(self):
        r = case(closing='2026-12-31', horizon='2029-01-01', cash=24.0, amort=0.2, years=3)
        self.assertEqual(r.status, 'payment_default')
        self.assertEqual(r.default['date'], D(2027, 12, 31))
        self.assertEqual(r.events_of('tax_paid'), [])

    def test_sweep_on_the_settlement_day_comes_after_the_tax_and_never_changes_it(self):
        base = case(cash=50.0)
        sw = case(cash=50.0, sweep=('excess_cash_flow', 0.5), min_cash=5.0)
        self.assertEqual(sw.status, 'performing')
        tax = sw.events_of('tax_paid')[0]
        self.assertEqual(tax['date'], D(2028, 1, 1))
        for e in sw.events_of('sweep_paid'):
            if e['date'] == tax['date']:
                self.assertGreater(sw.events.index(e), sw.events.index(tax))
        self.assertAlmostEqual(sw.tax_years[0].financing_deductions,
                               base.tax_years[0].financing_deductions, places=10)


class TestYearEndPik(unittest.TestCase):
    def test_pik_capitalized_on_the_last_day_is_deducted_once(self):
        r = case(cash=50.0, pik=0.02)
        cap = [e for e in r.events_of('pik_capitalized') if e['date'] == D(2027, 12, 31)]
        self.assertEqual(len(cap), 1)
        self.assertAlmostEqual(cap[0]['amount'], 100 * 0.02 * 364 / 360, places=10)
        # 364 days on 100 (cash 9% + PIK 2%), then day L on the capitalized balance
        ded = 100 * 0.11 * 364 / 360 + (100 + cap[0]['amount']) * 0.11 / 360
        self.assertAlmostEqual(r.tax_years[0].financing_deductions, ded, places=9)


class TestStubYearsAndHorizonBoundaries(unittest.TestCase):
    def test_first_stub_year_deducts_only_owned_days(self):
        r = case(closing='2027-07-01', cash=50.0)
        self.assertAlmostEqual(r.tax_years[0].financing_deductions, 100 * 0.09 * 184 / 360,
                               places=10)
        self.assertEqual(r.tax_settlements[0]['due_date'], D(2028, 1, 1))

    def test_horizon_end_the_day_after_the_year_pays_the_tax_inside(self):
        r = case(horizon='2028-01-02', cash=50.0)
        self.assertEqual([e['date'] for e in r.events_of('tax_paid')], [D(2028, 1, 1)])
        self.assertEqual(r.finalized_tax_liabilities, ())

    def test_horizon_end_on_the_settlement_day_is_a_disclosed_unpaid_liability(self):
        r = case(horizon='2028-01-01', cash=9.6)          # 0.5 left after interest: the tax is unfunded
        self.assertEqual(r.status, 'performing')
        self.assertEqual(r.events_of('tax_paid'), [])
        self.assertEqual(r.tax_years, ())
        self.assertIsNone(r.horizon_tax_provision)
        (liab,) = r.finalized_tax_liabilities
        self.assertEqual((liab['fiscal_year'], liab['due_date']), (2027, D(2028, 1, 1)))
        self.assertFalse(liab['paid_in_simulation'])
        self.assertAlmostEqual(liab['amount'], 0.25 * (40.0 - DED_365), places=10)
        self.assertAlmostEqual(liab['deductions_used'], DED_365, places=10)

    def test_horizon_end_inside_the_year_is_a_noncash_provision_not_a_liability(self):
        r = case(horizon='2027-12-31', cash=50.0)
        self.assertEqual(r.finalized_tax_liabilities, ())
        self.assertEqual(r.events_of('tax_paid'), [])
        self.assertEqual(r.horizon_tax_provision.status, 'horizon_provision')

    def test_three_treatments_are_disjoint_and_the_liability_is_not_double_counted(self):
        r = case(horizon='2029-01-01', cash=60.0)
        settled = {s['fiscal_year'] for s in r.tax_settlements}
        liabs = {x['fiscal_year'] for x in r.finalized_tax_liabilities}
        self.assertEqual(settled, {2027})
        self.assertEqual(liabs, {2028})
        self.assertFalse(settled & liabs)
        self.assertEqual(sum(e['amount'] for e in r.events_of('tax_paid')),
                         r.closing_state['taxes_paid'])      # only the settled tax is cash


if __name__ == '__main__':
    unittest.main()
