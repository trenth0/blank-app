"""Seeded randomized checks for V0.5 inputs: random tax-loss settings (F1) and
revolver availability rules (F2) on the V0.3 random borrowers. Every case must
reconcile (including the NOL roll-forward and draw-capacity checks), and the
first year must compare correctly with the legacy / full-commitment run on the
same inputs. Economic loss (F6) is never below nominal loss.
"""
import copy
import random
import unittest

from credit_engine import check_result, forecast
from credit_engine.risk.discount import path_economic_loss
from tests.test_randomized import random_case

SEED = 20261213
CASES = 300


def random_tax_loss(rng, years):
    kind = rng.choice(['legacy', 'indefinite', 'expiry'])
    if kind == 'legacy':
        return {'mode': 'legacy_none'}
    cap = rng.choice([1.0, rng.uniform(0.05, 1.0)])
    if kind == 'indefinite':
        return dict(mode='carryforward', opening_balance=rng.choice([0.0, rng.uniform(0, 50)]),
                    utilization_cap_pct=cap, expiry_years=None)
    n = rng.randint(1, 6)
    vintages = [dict(generated_year=g, amount=rng.uniform(0, 20))
                for g in sorted(rng.sample(range(1 - n, 1), rng.randint(0, n)))]
    return dict(mode='carryforward', utilization_cap_pct=cap, expiry_years=n,
                utilization_order='oldest_first', opening_vintages=vintages)


def random_availability(rng, years):
    kind = rng.choice(['full', 'limit', 'stop'])
    if kind == 'full':
        return {'type': 'full_commitment'}
    if kind == 'limit':
        limit = rng.choice([rng.uniform(0, 40), [rng.uniform(0, 40) for _ in range(years)]])
        return dict(type='limit_schedule', limit=limit, deficiency_treatment='no_new_draws_only')
    metric = rng.choice(['gross_leverage', 'net_leverage', 'interest_coverage', 'minimum_cash',
                         'minimum_ebitda'])
    first = rng.choice([{'treatment': 'opening_value', 'value': rng.uniform(-5, 10)},
                        {'treatment': 'block_new_draws'}, {'treatment': 'permit_new_draws'}])
    return dict(type='draw_stop',
                condition=dict(metric=metric, operator=rng.choice(['<', '<=', '>', '>=']),
                               threshold=rng.uniform(-5, 10)),
                observation='prior_year_end', first_year=first,
                undefined_metric_treatment=rng.choice(['block_new_draws', 'permit_new_draws']))


class TestRandomizedV05(unittest.TestCase):
    def test_invariants(self):
        rng = random.Random(SEED)
        seen = dict(nol_used=0, nol_expired=0, stopped=0, limited=0)
        for n in range(CASES):
            a = random_case(rng)
            years = a['forecast_years']
            legacy = copy.deepcopy(a)
            a['company']['tax_loss_carryforward'] = random_tax_loss(rng, years)
            for f in a['financing']['facilities']:
                if f['type'] == 'revolver':
                    av = random_availability(rng, years)
                    f['availability'] = av
                    if av['type'] != 'full_commitment':
                        f['replacement']['renew'] = False     # restricted renewal is refused
                        legacy['financing']['facilities'][
                            a['financing']['facilities'].index(f)]['replacement']['renew'] = False
            res = forecast(a, 'test')
            base = forecast(legacy, 'test')
            with self.subTest(case=n):
                self.assertEqual(check_result(a, res), [])
                r1, b1 = res.rows[0], base.rows[0]
                # Same year-1 inputs: a carryforward can only lower year-1 taxes, and
                # an availability rule can only lower year-1 draws.
                self.assertLessEqual(r1['cash_taxes'], b1['cash_taxes'] + 1e-9)
                if r1['cash_interest'] == b1['cash_interest']:
                    self.assertLessEqual(r1['revolver_draw'], b1['revolver_draw'] + 1e-9)
                for r in res.rows:
                    self.assertGreaterEqual(r['cash_taxes'], 0.0)
                    seen['nol_used'] += r['nol_used'] > 0
                    seen['nol_expired'] += r['nol_expired'] > 0
                    seen['stopped'] += bool(r['draws_stopped'])
                for f in res.facility_rows:
                    if f['borrowing_limit'] is not None and f['borrowing_limit'] < f['commitment']:
                        seen['limited'] += 1
                last = res.rows[-1]
                if last['default_proxy'] and last['exposure_at_default']:
                    _, econ, _ = path_economic_loss(last['exposure_at_default'],
                                                    last['recovery_value'], last['year'],
                                                    rng.uniform(0, 3), rng.uniform(0, 0.2))
                    self.assertGreaterEqual(econ, last['claim_loss'] - 1e-9)
        # the random cases exercise every new mechanism
        self.assertTrue(all(v > 0 for v in seen.values()), seen)


if __name__ == '__main__':
    unittest.main()
