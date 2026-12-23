"""AASC Tranche V-A: integrated analytics and explainability over contractual evaluation records.
Written BEFORE the implementation, with independent references:

- path inspection replays one path through the canonical engine and is checked against a
  hand-built production assumptions document run through the public credit_engine.forecast;
- chart data are checked against hand counts and averages over the stored per-path outcomes;
- the hurdle-achievement curve is checked against an exact par-loan case (IRR = 12% on every
  path) and against the record's own hurdle statistics;
- the Shapley waterfall is checked against a hand two-group Shapley computed from separately
  evaluated contracts;
- editable term sheets accept only canonical, supported financing terms;
- the legacy comparison is checked against hand counts, an independent Newcombe (method 10)
  interval for the difference of independent proportions and a hand Welch standard error.
"""
import copy
import json
import math
import unittest

from credit_engine.aasc.contractual import AascCreditError, attribute_structures, evaluate
from tests.test_aasc_t4_credit import (ASSUMPTIONS, H, SETTINGS, Fixture, contract,
                                       examples, shipped_contract, tl)


def wilson(k, n, z=1.959963984540054):
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return max(0.0, c - h), min(1.0, c + h)


def newcombe(k1, n1, k2, n2, z=1.959963984540054):
    """Newcombe (1998) method 10 hybrid score interval for p1 - p2 (independent samples)."""
    p1, p2 = k1 / n1, k2 / n2
    l1, u1 = wilson(k1, n1, z)
    l2, u2 = wilson(k2, n2, z)
    d = p1 - p2
    return (d - math.sqrt((p1 - l1) ** 2 + (u2 - p2) ** 2),
            d + math.sqrt((u1 - p1) ** 2 + (p2 - l2) ** 2))


class _Recs(Fixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.cv = shipped_contract()
        cls.rec = evaluate(cls.jr, cls.dl, cls.b, cls.cv, SETTINGS)


# ------------------------------------------------------------------ path inspection
class TestPathInspection(_Recs, unittest.TestCase):
    def test_inspected_path_equals_an_independent_public_forecast(self):
        from credit_engine import forecast
        from credit_engine.aasc.contractual.analytics import inspect_path
        k = 11
        got = inspect_path(self.rec, f'AP{k + 1:06d}')
        self.assertTrue(got['verified'])
        g = lambda d: [self.jr.value(k, d, t) for t in range(1, H + 1)]  # noqa: E731
        ops = {d: list(examples._BASE[d]) for d in (
            'maintenance_capex_pct', 'growth_capex_pct', 'growth_capex_reduction_pct',
            'working_capital_pct_incremental_revenue', 'other_operating_cash_costs',
            'cash_tax_rate', 'tax_da_pct')}
        ops.update(revenue_growth=g('revenue_growth'), ebitda_margin=g('ebitda_margin'))
        doc = dict(schema_version='0.3', forecast_years=H, company=ASSUMPTIONS['company'],
                   scenarios=dict(p=dict(operating=ops, market=dict(
                       reference_rate=g('reference_rate'),
                       refinancing=ASSUMPTIONS['scenarios']['base']['market']['refinancing']),
                       recovery=ASSUMPTIONS['scenarios']['base']['recovery'])),
                   financing=self.rec.manifest['financing'])
        ref = forecast(doc, 'p')
        self.assertEqual(len(got['years']), len(ref.rows))
        for y, r in zip(got['years'], ref.rows):
            for key in ('revenue', 'ebitda', 'cash', 'available_liquidity', 'debt', 'cash_interest',
                        'pik_interest', 'commitment_fees', 'amortization_paid', 'status',
                        'refinanced_principal', 'replacement_funding', 'recovery_value',
                        'exposure_at_default', 'gross_leverage', 'interest_coverage'):
                self.assertEqual(y[key], r[key], key)
            self.assertAlmostEqual(y['debt_service'], r['cash_interest'] + r['commitment_fees']
                                   + r['amortization_paid'], places=12)
        rev = 100.0
        for t, y in enumerate(got['years'], 1):
            rev *= 1 + self.jr.value(k, 'revenue_growth', t)
            self.assertAlmostEqual(y['revenue'], rev, places=9)
        self.assertEqual(got['lender'], self.rec.paths[k]['lender'])
        self.assertEqual(got['outcome'], self.rec.paths[k]['outcome'])
        self.assertEqual({f['facility_id'] for f in got['facilities']},
                         {'revolver', 'first_lien_tl', 'second_lien_tl'})

    def test_defaulted_path_shows_default_and_recovery(self):
        from credit_engine.aasc.contractual.analytics import inspect_path
        p = next(p for p in self.rec.paths if p['outcome']['default_year'] is not None)
        got = inspect_path(self.rec, p['path_id'])
        last = got['years'][-1]
        self.assertEqual(last['year'], p['outcome']['default_year'])
        self.assertIn(last['status'], ('payment_default', 'maturity_default'))
        self.assertEqual(last['recovery_value'], p['outcome']['recovery_value'])

    def test_unknown_path_and_restored_record(self):
        from credit_engine.aasc.contractual import restore_record
        from credit_engine.aasc.contractual.analytics import inspect_path
        with self.assertRaises(AascCreditError):
            inspect_path(self.rec, 'AP999999')
        r = restore_record(self.rec.to_json())
        self.assertEqual(inspect_path(r, 'AP000003')['years'],
                         inspect_path(self.rec, 'AP000003')['years'])
        self.assertEqual(inspect_path(r, 'AP000003')['authority'], 'historical')


# ------------------------------------------------------------------ chart data
class TestChartData(_Recs, unittest.TestCase):
    def test_credit_chart_data_matches_hand_counts(self):
        from credit_engine.aasc.contractual.analytics import credit_chart_data
        c = credit_chart_data(self.rec)
        n = self.jr.n
        dy = [p['outcome']['default_year'] for p in self.rec.paths]
        for row in c['cumulative_pd']:
            k = sum(1 for d in dy if d is not None and d <= row['year'])
            self.assertEqual(row['count'], k)
            self.assertEqual(row['denominator'], n)
            self.assertAlmostEqual(row['estimate'], k / n, places=15)
            lo, hi = wilson(k, n)
            self.assertAlmostEqual(row['lower'], lo, places=9)
            self.assertAlmostEqual(row['upper'], hi, places=9)
        D = [p for p in self.rec.paths if p['outcome']['default_year'] is not None]
        self.assertEqual(c['on_default']['denominator'], len(D))
        self.assertTrue(c['on_default']['conditional'])
        self.assertEqual(sorted(c['on_default']['ead']), sorted(p['outcome']['borrower_ead']
                                                                for p in D))
        loss = [p['outcome']['claim_loss'] for p in self.rec.paths]
        self.assertEqual(len(c['loss_all']['values']), n)
        self.assertAlmostEqual(sum(c['loss_all']['values']) / n,
                               self.rec.results['credit']['unconditional']['borrower_expected_loss'],
                               places=10)
        self.assertAlmostEqual(sum(loss) / n, sum(c['loss_all']['values']) / n, places=12)

    def test_return_chart_data_preserves_statuses_and_populations(self):
        from credit_engine.aasc.contractual.analytics import return_chart_data
        r = return_chart_data(self.rec)
        ret = self.rec.results['returns']
        self.assertEqual(len(r['irr']['values']), ret['irr_defined_count'])
        self.assertEqual(r['irr']['status_counts'], ret['status_counts'])
        self.assertEqual(r['irr']['denominator'], ret['irr_defined_count'])
        self.assertEqual(r['npv']['denominator'], ret['resolved_path_count'])
        self.assertAlmostEqual(sum(r['npv']['values']) / len(r['npv']['values']),
                               ret['npv']['value']['distribution']['value']['mean'], places=9)
        self.assertEqual(r['terminal_treatment'], 'book_value_at_horizon')


# ------------------------------------------------------------------ hurdle curve
class TestHurdleCurve(Fixture, unittest.TestCase):
    def test_par_loan_curve_is_exact(self):
        from credit_engine.aasc.contractual.analytics import hurdle_curve
        rates = [self.jr.value(k, 'reference_rate', t) for k in range(self.jr.n)
                 for t in range(1, H + 1)]
        self.assertLess(max(rates), 0.10)
        rec = evaluate(self.jr, self.dl, self.b, contract(tl(P=40.0, spread=0.02, floor=0.10)),
                       SETTINGS)
        curve = hurdle_curve(rec, [0.05, 0.12, 0.15])
        n = self.jr.n
        self.assertEqual(curve[0]['irr'], dict(below=0, at=0, above=n))
        self.assertEqual(curve[1]['irr'], dict(below=0, at=n, above=0))
        self.assertEqual(curve[2]['irr'], dict(below=n, at=0, above=0))
        self.assertEqual(curve[1]['npv'], dict(below=0, at=n, above=0))
        self.assertEqual(curve[0]['irr_denominator'], n)

    def test_curve_matches_the_record_hurdle_statistics(self):
        from credit_engine.aasc.contractual.analytics import hurdle_curve
        rec = evaluate(self.jr, self.dl, self.b, shipped_contract(), SETTINGS)
        h = rec.results['returns']['hurdle']['value']
        point = hurdle_curve(rec, [SETTINGS['hurdle_rate']])[0]
        self.assertEqual(point['irr'], rec.results['returns']['irr_threshold_counts']['hurdle'])
        self.assertEqual(point['npv'], h['npv_at_hurdle_counts'])
        with self.assertRaises(AascCreditError):
            hurdle_curve(rec, [-1.0])


# ------------------------------------------------------------------ term-sheet editing
class TestTermEditing(Fixture, unittest.TestCase):
    def test_only_supported_terms_are_editable(self):
        from credit_engine.aasc.contractual.terms import EDITABLE_FIELDS, edit_contract
        base = shipped_contract()
        for field, value in (('fees/origination_fee_pct', 0.02), ('interest/pik_rate', 0.03),
                             ('interest/policy', 'pik_toggle'), ('principal/opening_funded', 1.0),
                             ('id', 'x'), ('interest/cash_spread', -0.01),
                             ('interest/cash_spread', 'a'), ('maturity_year', 0),
                             ('lender_participation', 1.5)):
            with self.assertRaises(AascCreditError, msg=field):
                edit_contract(base, [dict(facility_id='first_lien_tl', field=field,
                                          value=value)], 'Ana', 'test')
        self.assertIn('interest/cash_spread', EDITABLE_FIELDS)
        v, diff = edit_contract(base, [dict(facility_id='first_lien_tl',
                                            field='interest/cash_spread', value=0.06)],
                                'Ana', 'wider spread')
        self.assertEqual(v.terms['facilities'][1]['interest']['cash_spread'], 0.06)
        self.assertEqual(base.terms['facilities'][1]['interest']['cash_spread'], 0.045)
        self.assertTrue(any('cash_spread' in d[0] for d in diff))

    def test_edited_structure_runs_on_the_identical_paths(self):
        from credit_engine.aasc.contractual.compare import compare_records
        from credit_engine.aasc.contractual.terms import edit_contract
        base = contract(tl(P=180.0, spread=0.04))
        alt, _ = edit_contract(base, [dict(facility_id='tl', field='interest/cash_spread',
                                           value=0.07),
                                      dict(facility_id='tl',
                                           field='amortization/pct_of_original_per_year',
                                           value=0.05)], 'Ana', 'alternative')
        a = evaluate(self.jr, self.dl, self.b, base, SETTINGS)
        b = evaluate(self.jr, self.dl, self.b, alt, SETTINGS)
        self.assertEqual(a.validation['mapped_path_set_fingerprint'],
                         b.validation['mapped_path_set_fingerprint'])
        c = compare_records(a, b)
        hand = sum(pb['outcome']['lender_claim_loss'] - pa['outcome']['lender_claim_loss']
                   for pa, pb in zip(a.paths, b.paths)) / self.jr.n
        self.assertAlmostEqual(c['credit']['lender']['expected_loss']['delta'], hand, places=10)


# ------------------------------------------------------------------ waterfall
class TestWaterfall(Fixture, unittest.TestCase):
    def test_waterfall_reconciles_and_matches_hand_shapley(self):
        from credit_engine.aasc.contractual.analytics import waterfall
        from credit_engine.aasc.contractual.terms import edit_contract, edit_groups
        base = contract(tl(P=180.0, spread=0.04))
        edits = [dict(facility_id='tl', field='interest/cash_spread', value=0.07),
                 dict(facility_id='tl', field='amortization/pct_of_original_per_year',
                      value=0.05)]
        groups = edit_groups(edits, 'Ana', 'attribution')
        att = attribute_structures(self.jr, self.dl, self.b, base, groups, SETTINGS)
        v = {}
        for key, sub in (((), []), (('s',), edits[:1]), (('a',), edits[1:]), (('s', 'a'), edits)):
            c = edit_contract(base, sub, 'Ana', 'x')[0] if sub else base
            r = evaluate(self.jr, self.dl, self.b, c, SETTINGS)
            v[key] = sum(p['outcome']['lender_claim_loss'] for p in r.paths) / self.jr.n
        w = waterfall(att, 'lender_expected_loss')
        self.assertAlmostEqual(w['reference'], v[()], places=10)
        self.assertAlmostEqual(w['target'], v[('s', 'a')], places=10)
        steps = {s['group']: s['contribution'] for s in w['steps']}
        phi_s = 0.5 * ((v[('s',)] - v[()]) + (v[('s', 'a')] - v[('a',)]))
        self.assertAlmostEqual(steps[groups[0].id], phi_s, places=10)
        self.assertAlmostEqual(w['steps'][-1]['end'], w['target'], places=10)
        self.assertLess(abs(w['reconciliation']['residual']), 1e-9)
        self.assertTrue(w['reconciliation']['passed'])
        self.assertEqual(w['steps'][0]['start'], w['reference'])

    def test_partial_attribution_gives_no_waterfall(self):
        from credit_engine.aasc.contractual.analytics import waterfall
        with self.assertRaises(AascCreditError):
            waterfall(dict(status='partial (no complete decomposition)', shapley=None),
                      'lender_expected_loss')


# ------------------------------------------------------------------ legacy comparison
class TestLegacyComparison(Fixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        from credit_engine.paths import generate
        from credit_engine.risk.outcome_set import evaluate_contract_outcomes
        from tests.paths_helpers import assumptions, settings
        cls.cv = shipped_contract()
        cls.rec = evaluate(cls.jr, cls.dl, cls.b, cls.cv, SETTINGS)
        cls.ps = generate(assumptions(), settings(path_count=150, seed=5))
        cls.os = evaluate_contract_outcomes(cls.ps, cls.cv)

    def test_population_comparison_against_hand_statistics(self):
        from credit_engine.aasc.contractual.legacy import legacy_comparison
        c = legacy_comparison(self.rec, self.os, self.ps)
        self.assertEqual(c['common_horizon'], H)
        self.assertFalse(c['paired'])
        self.assertIn('not paired', c['label'])
        na, nl = self.jr.n, len(self.os.outcomes)
        for row in c['cumulative_pd']:
            t = row['year']
            ka = sum(1 for p in self.rec.paths if p['outcome']['default_year'] is not None
                     and p['outcome']['default_year'] <= t)
            kl = sum(1 for o in self.os.outcomes if o.default_year is not None
                     and o.default_year <= t)
            self.assertEqual((row['aasc']['count'], row['aasc']['denominator']), (ka, na))
            self.assertEqual((row['legacy']['count'], row['legacy']['denominator']), (kl, nl))
            lo, hi = newcombe(ka, na, kl, nl)
            self.assertAlmostEqual(row['difference']['estimate'], ka / na - kl / nl, places=14)
            self.assertAlmostEqual(row['difference']['lower'], lo, places=9)
            self.assertAlmostEqual(row['difference']['upper'], hi, places=9)
        la = [p['outcome']['claim_loss'] for p in self.rec.paths]
        ll = [o.claim_loss if o.default_year is not None and o.default_year <= H else 0.0
              for o in self.os.outcomes]
        ma, ml = sum(la) / na, sum(ll) / nl
        va = sum((x - ma) ** 2 for x in la) / (na - 1)
        vl = sum((x - ml) ** 2 for x in ll) / (nl - 1)
        el = c['expected_loss']['borrower']
        self.assertAlmostEqual(el['aasc'], ma, places=10)
        self.assertAlmostEqual(el['legacy'], ml, places=10)
        self.assertAlmostEqual(el['difference'], ma - ml, places=10)
        self.assertAlmostEqual(el['welch_standard_error'], math.sqrt(va / na + vl / nl), places=10)
        self.assertEqual(len(c['operating']['revenue']), H)

    def test_common_horizon_rows_are_causal(self):
        """Basis of the common-horizon truncation: public forecast rows for years <= 5 are
        identical whether the forecast runs 7 years or is truncated to 5."""
        from pathlib import Path
        from credit_engine import forecast
        a = json.loads((Path(__file__).resolve().parent.parent / 'assumptions.json').read_text())
        n7 = a['forecast_years']

        def trunc(x, h):
            if isinstance(x, dict):
                return {k: trunc(v, h) for k, v in x.items()}
            if isinstance(x, list) and len(x) == n7 and all(isinstance(v, (int, float))
                                                             for v in x):
                return x[:h]
            return x
        for sc in a['scenarios']:
            b = copy.deepcopy(a)
            b['forecast_years'] = 5
            b['scenarios'] = trunc(b['scenarios'], 5)
            r7, r5 = forecast(a, sc).rows, forecast(b, sc).rows
            self.assertEqual(r5, r7[:len(r5)], sc)

    def test_basis_refusals(self):
        from credit_engine.aasc.contractual.legacy import legacy_comparison
        from credit_engine.risk.outcome_set import evaluate_contract_outcomes
        other = evaluate_contract_outcomes(self.ps, contract(tl(P=150.0)))
        with self.assertRaises(AascCreditError) as cm:
            legacy_comparison(self.rec, other, self.ps)
        self.assertIn('contract', str(cm.exception))


if __name__ == '__main__':
    unittest.main()
