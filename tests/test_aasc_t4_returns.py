"""AASC Tranche IV lender returns: IRR root classification against analytic roots and an
independent NumPy polynomial solver, NPV, the mean-of-IRRs versus IRR-of-mean distinction,
complete loss, undefined and multiple IRRs, revolver draws (non-conventional flows), ledger
identities, and population statistics with explicit denominators."""
import math
import random
import unittest

import numpy as np

from credit_engine.aasc.contractual import AascCreditError, evaluate, irr, npv
from credit_engine.aasc.contractual.lender import return_summary, validate_return_settings
from tests.test_aasc_t4_credit import (ASSUMPTIONS, H, SETTINGS, Fixture, contract, copy,
                                       financing_to_contract, tl)


def _numpy_rates(flows):
    """Independent reference: real roots v > 0 of sum c_t v^t via numpy.roots."""
    c = list(flows)
    while c and c[-1] == 0:
        c.pop()
    roots = np.roots(c[::-1])
    out = sorted(1 / r.real - 1 for r in roots if abs(r.imag) < 1e-9 and r.real > 0)
    return out


class TestIrrReference(unittest.TestCase):
    def test_analytic_cases(self):
        self.assertAlmostEqual(irr([-100, 10, 110])['irr'], 0.10, places=13)
        self.assertAlmostEqual(irr([-100, 0, 0, 133.1])['irr'], 0.10, places=13)
        r = irr([-100, 230, -132])                          # (1.1)(1.2) roots: 10% and 20%
        self.assertEqual(r['status'], 'multiple_roots')
        self.assertIsNone(r['irr'])
        self.assertEqual(len(r['roots']), 2)
        self.assertAlmostEqual(r['roots'][0], 0.10, places=12)
        self.assertAlmostEqual(r['roots'][1], 0.20, places=12)
        r = irr([-1, 3, -2.25])                             # double root at v = 2/3: r = 50%
        self.assertEqual(r['status'], 'unique_nonconventional')
        self.assertAlmostEqual(r['irr'], 0.5, places=6)
        self.assertEqual(irr([-1, 1, -1])['status'], 'no_root')
        # AASC-IV-R10: irr() sees only the netted pattern; complete loss / no position come from the
        # gross components (lender.classify)
        self.assertEqual(irr([-100, 0, 0])['status'], 'no_net_inflow')
        self.assertIsNone(irr([-100, 0, 0])['irr'])
        self.assertEqual(irr([0, 0, 0])['status'], 'no_flows')
        self.assertEqual(irr([0, 5, 5])['status'], 'no_net_outflow')
        from credit_engine.aasc.contractual.lender import classify
        comp = dict(initial_funding=[-100.0, 0.0, 0.0], additional_funding=[0.0] * 3,
                    cash_interest_and_fees=[0.0] * 3, principal_received=[0.0] * 3,
                    recovery=[0.0] * 3, terminal_book_mark=[0.0] * 3)
        cl = classify(comp, [-100.0, 0.0, 0.0], True)
        self.assertEqual((cl['status'], cl['irr']), ('complete_loss', -1.0))
        zero = {k: [0.0] * 3 for k in comp}
        self.assertEqual(classify(zero, [0.0] * 3, True)['status'], 'no_position')
        self.assertEqual(irr([-1, float('inf')])['status'], 'numerical_failure')
        self.assertEqual(irr([-1, float('nan')])['status'], 'numerical_failure')
        self.assertAlmostEqual(irr([-100, 50])['irr'], -0.5, places=13)       # partial loss
        self.assertAlmostEqual(irr([0, -100, 0, 121])['irr'], 0.10, places=13)  # deferred start

    def test_random_flows_against_numpy(self):
        rng = random.Random(4)
        for _ in range(300):
            T = rng.randint(1, 8)
            c = [-rng.uniform(1, 100)] + [rng.uniform(-60, 80) for _ in range(T)]
            got = irr(c)
            ref = _numpy_rates(c)
            if got['status'] in ('unique', 'unique_nonconventional'):
                self.assertEqual(len(ref), 1, (c, got, ref))
                self.assertAlmostEqual(got['irr'], ref[0], delta=1e-7 * max(1, abs(ref[0])))
                self.assertAlmostEqual(npv(c, got['irr']), 0.0,
                                       delta=1e-8 * max(abs(x) for x in c))
            elif got['status'] == 'multiple_roots':
                self.assertEqual(len(got['roots']), len(ref), (c, got, ref))
                for a, b in zip(got['roots'], ref):
                    self.assertAlmostEqual(a, b, delta=1e-6 * max(1, abs(b)))
            elif got['status'] == 'no_root':
                self.assertEqual(ref, [], (c, ref))

    def test_npv(self):
        self.assertAlmostEqual(npv([-100, 60, 60], 0.1), -100 + 60 / 1.1 + 60 / 1.21, places=12)
        self.assertEqual(npv([-100, 110], 0.0), 10.0)
        with self.assertRaises(ValueError):
            npv([-1, 2], -1.0)

    def test_mean_of_irrs_is_not_irr_of_mean_cash_flows(self):
        L = [dict(flows=[-100.0, 0.0, 144.0], resolved=True,
                  gross_multiple=dict(receipts_to_horizon=1.44, with_terminal_mark=1.44)),
             dict(flows=[-100.0, 0.0, 64.0], resolved=True,
                  gross_multiple=dict(receipts_to_horizon=0.64, with_terminal_mark=0.64))]
        for x in L:
            x['irr'] = irr(x['flows'])
        s = validate_return_settings(dict(terminal_claims='unresolved', hurdle_rate=0.05,
                                          discount_rate=0.1))
        out = return_summary(L, s, 1.96, False)
        self.assertAlmostEqual(out['irr']['value']['mean'], 0.0, places=12)    # (20% - 20%) / 2
        self.assertAlmostEqual(out['irr_of_mean_cash_flows']['value']['irr'],
                               math.sqrt(1.04) - 1, places=12)
        self.assertEqual(out['probability_irr_negative']['value']['events'], 1)
        self.assertEqual(out['hurdle']['value']['probability_irr_below']['value']['events'], 1)
        self.assertEqual(out['hurdle']['value']['probability_npv_at_hurdle_negative']['value']
                         ['events'], 1)
        self.assertAlmostEqual(out['npv']['value']['distribution']['value']['mean'],
                               -100 + (144 + 64) / 2 / 1.21, places=10)

    def test_undefined_irr_paths_counted_with_reason(self):
        L = [dict(flows=f, resolved=True, irr=irr(f),
                  gross_multiple=dict(receipts_to_horizon=None, with_terminal_mark=None))
             for f in ([-100, 230, -132], [-100, 110, 0], [-100, 100, -100])]
        L.append(dict(flows=[-100, 0, 0], resolved=False,
                      gross_multiple=dict(receipts_to_horizon=0.0, with_terminal_mark=None),
                      irr=dict(status='unresolved_terminal_claim', irr=None)))
        out = return_summary(L, validate_return_settings(dict(terminal_claims='unresolved')),
                             1.96, False)
        self.assertEqual(out['status_counts'], {'multiple_roots': 1, 'no_root': 1, 'unique': 1,
                                                'unresolved_terminal_claim': 1})
        self.assertEqual(out['irr_defined_count'], 1)
        self.assertEqual(out['excluded_from_irr_statistics'],
                         {'multiple_roots': 1, 'no_root': 1, 'unresolved_terminal_claim': 1})
        self.assertEqual(out['resolved_path_count'], 3)
        self.assertEqual(out['npv']['reason'], 'not_requested: no discount rate entered')

    def test_settings(self):
        with self.assertRaises(AascCreditError):
            validate_return_settings(dict(terminal_claims='par'))
        with self.assertRaises(AascCreditError):
            validate_return_settings(dict(terminal_claims='unresolved', hurdle_rate=True))
        with self.assertRaises(AascCreditError):
            validate_return_settings(dict(terminal_claims='unresolved', extra=1))
        with self.assertRaises(AascCreditError):
            validate_return_settings(dict(terminal_claims='unresolved', risk=dict(confidence=2.0)))


class TestLedger(Fixture, unittest.TestCase):
    def test_shipped_structure_ledger_identities_and_revolver(self):
        fin = copy.deepcopy(ASSUMPTIONS['financing'])
        fin['facilities'][0]['lender_share'] = 0.5          # lender in the revolver too
        rec = evaluate(self.jr, self.dl, self.b, financing_to_contract(fin, 'REV', H), SETTINGS)
        drew = 0
        for p in rec.paths:
            led = p['lender']
            comp = led['components']
            for t in range(H + 1):
                tot = sum(comp[k][t] for k in ('initial_funding', 'additional_funding',
                                                'cash_interest_and_fees', 'principal_received',
                                                'recovery', 'terminal_book_mark'))
                self.assertAlmostEqual(led['flows'][t], tot, places=9)
                self.assertAlmostEqual(led['flows'][t], sum(f['flows'][t] for f in
                                                            led['facilities'].values()), places=9)
                self.assertLessEqual(comp['additional_funding'][t], 0.0)
                for f in led['facilities'].values():         # perspectives
                    self.assertAlmostEqual(f['flows'][t],
                                           f['lender_share'] * f['facility_total_flows'][t],
                                           places=9)
            self.assertAlmostEqual(comp['initial_funding'][0], -0.1 * 200.0, places=12)
            if any(x < 0 for x in comp['additional_funding']):
                drew += 1
                self.assertIn(led['irr']['status'], ('unique', 'unique_nonconventional',
                                                     'multiple_roots', 'no_root',
                                                     'complete_loss'))
            if p['outcome']['default_year'] is not None:
                self.assertEqual(comp['terminal_book_mark'], [0.0] * (H + 1))
        self.assertGreater(drew, 0)
        ret = rec.results['returns']
        self.assertEqual(sum(ret['status_counts'].values()), self.jr.n)
        self.assertEqual(ret['path_count'], self.jr.n)

    def test_no_oid_or_fee_line_is_assumed(self):
        rec = evaluate(self.jr, self.dl, self.b, contract(tl()), SETTINGS)
        self.assertIn('oid_and_upfront_fees', rec.results['refused_outputs'])
        comp = rec.paths[0]['lender']['components']
        self.assertNotIn('oid', ' '.join(comp))
        self.assertAlmostEqual(comp['initial_funding'][0], -100.0, places=12)   # par funding


if __name__ == '__main__':
    unittest.main()
