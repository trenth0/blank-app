"""Seeded randomized checks: hundreds of random (valid) borrowers and capital
structures must always reconcile and respect basic financial invariants.

Deterministic: the same seed produces the same cases on every run.
"""
import random
import unittest

from credit_engine import check_result, forecast
from tests.helpers import revolver, term_loan, v3

SEED = 20261212
CASES = 300


def random_case(rng):
    years = rng.randint(1, 8)
    yearly = lambda lo, hi: [round(rng.uniform(lo, hi), 4) for _ in range(years)]  # noqa: E731
    facilities = []
    for i in range(rng.randint(1, 4)):
        common = dict(repayment_priority=rng.randint(1, 3), recovery_priority=rng.randint(1, 3),
                      lender_share=rng.choice([0.0, rng.random()]),
                      maturity_year=rng.randint(1, 10))
        if rng.random() < 0.3:
            commitment = rng.uniform(0, 40)
            renewal = dict(renew=rng.random() < 0.6, lender_share=rng.choice([0.0, rng.random()]))
            if rng.random() < 0.5:
                renewal.update(commitment=rng.uniform(0, 40), spread=rng.uniform(0, 0.06),
                               term_years=rng.randint(1, 5))
            facilities.append(revolver(f'r{i}', commitment, rng.uniform(0, 0.08),
                                       opening_principal=rng.uniform(0, commitment),
                                       commitment_fee=rng.uniform(0, 0.01), replacement=renewal,
                                       **common))
        else:
            facilities.append(term_loan(
                f't{i}', rng.uniform(0, 200), rng.uniform(0, 0.1), rate_floor=rng.uniform(0, 0.02),
                pik_rate=rng.choice([0.0, rng.uniform(0, 0.06)]),
                amortization_pct=rng.choice([0.0, rng.uniform(0, 0.3), yearly(0, 0.3)]),
                sweep_eligible=rng.random() < 0.8,
                replacement=dict(lender_share=rng.choice([0.0, rng.random()])), **common))
    a = v3(
        years=years, facilities=facilities,
        sweep=(rng.choice(['excess_cash_flow', 'cash_balance', 'none']), rng.random()),
        repay_revolver=rng.random() < 0.5,
        company=dict(opening_revenue=rng.uniform(10, 200), opening_cash=rng.uniform(0, 50),
                     minimum_cash=rng.uniform(0, 20)),
        operating=dict(revenue_growth=yearly(-0.3, 0.3), ebitda_margin=yearly(-0.2, 0.5),
                       maintenance_capex_pct=yearly(0, 0.05), growth_capex_pct=yearly(0, 0.05),
                       growth_capex_reduction_pct=yearly(0, 1),
                       working_capital_pct_incremental_revenue=yearly(-0.2, 0.2),
                       other_operating_cash_costs=yearly(0, 5), cash_tax_rate=yearly(0, 0.4),
                       tax_da_pct=yearly(0, 0.05)),
        reference_rate=yearly(-0.01, 0.08),
        refinancing=dict(max_leverage=rng.uniform(0, 7),
                         min_interest_coverage=rng.choice([0.0, rng.uniform(1, 3)]),
                         spread=rng.uniform(0, 0.08), term_years=rng.randint(1, 7),
                         available=rng.random() < 0.8),
        recovery=dict(method=rng.choice(['default_year_ebitda', 'normalized_ebitda']),
                      normalized_ebitda=rng.uniform(0, 40), multiple=rng.uniform(0, 10),
                      restructuring_cost_pct=rng.uniform(0, 0.3), priority_claims=rng.uniform(0, 20)))
    a['financing']['maturity_funding'] = {
        'method': rng.choice(['refinancing_first', 'cash_first', 'specified_cash']),
        'cash_contribution': rng.uniform(0, 40)}
    a['financing']['maturity_shortfall_treatment'] = rng.choice(['all_or_nothing',
                                                                 'partial_closing'])
    return a


class TestRandomizedInvariants(unittest.TestCase):
    def test_invariants(self):
        rng = random.Random(SEED)
        outcomes = set()
        for n in range(CASES):
            a = random_case(rng)
            res = forecast(a, 'test')
            with self.subTest(case=n):
                self.assertEqual(check_result(a, res), [])
                last = res.rows[-1]
                outcomes.add(last['status'])
                final = [f for f in res.facility_rows if f['year'] == last['year']]
                # an investment that has exited can never show a loss
                if last['default_proxy'] and not last['lender_affected_by_default']:
                    self.assertAlmostEqual(last['lender_loss'] or 0.0, 0.0, places=9)
                    self.assertAlmostEqual(last['lender_exposure_at_default'] or 0.0, 0.0,
                                           places=9)
                for f in final:
                    if f['closed']:
                        self.assertIsNone(f['exposure_at_default'])
                if last['default_proxy']:
                    self.assertLessEqual(last['lender_loss'], last['lender_exposure_at_default']
                                         + 1e-9)
                    # value is conserved: recoveries + residual equity = distributable value
                    recovered = sum(f['recovery_value'] or 0.0 for f in final)
                    self.assertAlmostEqual(recovered + last['residual_equity_value'],
                                           last['distributable_value'], places=6)
                    # absolute priority: a junior rank recovers anything only if every
                    # more senior rank is repaid in full (V0.4.1: strengthened from a
                    # weaker "senior % >= junior %" check that missed pro-rata errors)
                    tiers = {}
                    for f in final:
                        if f['recovery'] is not None:
                            tiers.setdefault(f['recovery_priority'], []).append(f['recovery'])
                    ranks = sorted(tiers)
                    for i, senior in enumerate(ranks):
                        if any(max(tiers[j]) > 1e-9 for j in ranks[i + 1:]):
                            self.assertGreaterEqual(min(tiers[senior]), 1 - 1e-9)
                    for f in final:
                        if f['exposure_at_default']:
                            self.assertGreaterEqual(f['claim_loss'], -1e-9)
                            self.assertLessEqual(f['principal_loss'], f['claim_loss'] + 1e-9)
        # the random cases exercise every kind of outcome
        self.assertEqual(outcomes, {'performing', 'liquidity_warning', 'payment_default',
                                    'maturity_default'})


if __name__ == '__main__':
    unittest.main()
