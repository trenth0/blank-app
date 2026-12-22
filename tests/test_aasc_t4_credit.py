"""AASC Tranche IV (AASC-08): contractual evaluation of approved AASC runs through the canonical
engine. Hand-calculable synthetic references (no self-validation only): par-loan IRR identities
with a binding rate floor, NPV recomputed by hand from the run's stored rates, all-default
single-period IRR and recovery, maturity default, seniority, EL by direct path averaging,
compounding from opening revenue, handoff refusals, baseline binding and legacy isolation."""
import copy
import json
import subprocess
import sys
import unittest
from pathlib import Path

from credit_engine.aasc import AnchorLedger, ForecastLedger, examples
from credit_engine.aasc import joint as J
from credit_engine.aasc.contractual import (AascCreditError, baseline_from_assumptions,
                                       baseline_problems, evaluate)
from credit_engine.aasc.contractual.baseline import evaluation_manifest
from credit_engine.aasc.contractual.mapping import PathMapper
from credit_engine.contracts.adapter import financing_to_contract
from tests.test_aasc_t3_joint import PERS, PROV, SPECS

ROOT = Path(__file__).resolve().parent.parent
ASSUMPTIONS = json.loads((ROOT / 'assumptions.json').read_text())
H = 5
TRIO = ('revenue_growth', 'ebitda_margin', 'reference_rate')
MATRIX3 = [[1.0, 0.5, -0.2], [0.5, 1.0, -0.1], [-0.2, -0.1, 1.0]]
SETTINGS = dict(terminal_claims='book_value_at_horizon', discount_rate=0.08, hurdle_rate=0.09)


def make(drivers=TRIO, matrix=MATRIX3, n=120, seed=11, phi=0.3, edits=None, kind='approved'):
    """(forecast ledger, anchors, dependence ledger, run) for the synthetic AASC example."""
    led = ForecastLedger(examples.DEAL_ID)
    led.import_original(examples.synthetic_points(), 'Ana', 'synthetic', kind='synthetic_example')
    if edits:
        led.edit(edits, 'Ana', 'test edit')
    a = AnchorLedger(led)
    for d in drivers:
        for p in range(1, H + 1):
            pct, sp = SPECS[d]
            a.set(d, p, pct, 'Ana', 'synthetic approval', 'approved', spec=sp)
    s = J.build_spec(a, list(drivers), list(range(1, H + 1)), matrix=matrix,
                     persistence=dict(PERS, phi=phi), independence_rationale='synthetic')
    st = s['drivers']
    s['relationships'] = {J.pair_key(st[i], st[j]): dict(PROV) for i in range(len(st))
                          for j in range(i + 1, len(st))}
    dl = J.DependenceLedger(a)
    dl.record(s, 'Ana', 'synthetic approval', 'approved', J.spec_fingerprint(s))
    run = J.simulate(a, s, seed, n, kind, dl if kind != 'illustrative' else None)
    return led, a, dl, run


def baseline(a, **company):
    asm = copy.deepcopy(ASSUMPTIONS)
    asm['company'].update(company)
    return baseline_from_assumptions(asm, 'base', a.forecast.snapshot())


def tl(fid='tl', P=100.0, spread=0.05, floor=0.0, pik=0.0, amort=0.0, maturity=9, share=1.0,
       rep=1, rec=1, sweep=False):
    f = dict(id=fid, label=fid, type='term_loan', opening_principal=P, cash_spread=spread,
             rate_floor=floor, amortization_pct=amort, maturity_year=maturity,
             repayment_priority=rep, recovery_priority=rec, lender_share=share,
             sweep_eligible=sweep, replacement=dict(lender_share=0.0))
    if pik:
        f['pik_rate'] = pik
    return f


def contract(*facs, sweep='none', pct=0.0, cid='SYNTH-T4'):
    fin = dict(cash_sweep=dict(method=sweep, pct=pct), repay_revolver_from_excess_cash=True,
               maturity_funding=dict(method='refinancing_first'),
               maturity_shortfall_treatment='all_or_nothing', facilities=list(facs))
    return financing_to_contract(fin, cid, H)


def shipped_contract(cid='SYNTH-SHIPPED'):
    return financing_to_contract(copy.deepcopy(ASSUMPTIONS['financing']), cid, H)


class Fixture:
    @classmethod
    def setUpClass(cls):
        cls.led, cls.a, cls.dl, cls.jr = make()
        cls.b = baseline(cls.a)


# ------------------------------------------------------------------ handoff and baseline
class TestHandoffAndBaseline(Fixture, unittest.TestCase):
    def test_baseline_is_complete_and_bound(self):
        self.assertEqual(baseline_problems(self.b, self.a.forecast.snapshot()), [])
        self.assertEqual(sorted(self.b['operating']), sorted(
            ['revenue_growth', 'ebitda_margin', 'maintenance_capex_pct', 'growth_capex_pct',
             'growth_capex_reduction_pct', 'working_capital_pct_incremental_revenue',
             'other_operating_cash_costs', 'cash_tax_rate', 'tax_da_pct', 'reference_rate']))
        self.assertEqual(self.b['operating']['tax_da_pct'], [0.05] * 5)          # unselected
        self.assertEqual(self.b['company']['opening_cash'], 15.0)

    def test_manifest_binds_everything(self):
        m, fin = evaluation_manifest(self.jr, self.dl, self.b, shipped_contract(), SETTINGS)
        self.assertEqual(m['source_run']['run_id'], self.jr.run_id)
        self.assertEqual(m['source_run']['path_digest'], self.jr.record['path_digest'])
        self.assertEqual(m['baseline']['forecast_version'], self.jr.record['forecast_version'])
        self.assertEqual(m['mapping']['stochastic'], list(TRIO))
        self.assertIn('tax_da_pct', m['mapping']['unselected_deterministic'])
        self.assertEqual(m['approvals']['dependence']['by'], 'Ana')
        self.assertEqual(m['contract']['contract_id'], 'SYNTH-SHIPPED')
        self.assertEqual(len(m['manifest_fingerprint']), 64)

    def test_stale_illustrative_and_withdrawn_runs_refused(self):
        _, a2, dl2, ill = make(kind='illustrative', n=20)
        with self.assertRaises(AascCreditError) as cm:
            evaluate(ill, dl2, baseline(a2), shipped_contract(), SETTINGS)
        self.assertIn('require_current', str(cm.exception))
        _, a3, dl3, ind = make(kind='independence', n=20)
        with self.assertRaises(AascCreditError):
            evaluate(ind, dl3, baseline(a3), shipped_contract(), SETTINGS)
        _, a4, dl4, run4 = make(n=20)
        dl4.withdraw('Ana')
        with self.assertRaises(AascCreditError) as cm:
            evaluate(run4, dl4, baseline(a4), shipped_contract(), SETTINGS)
        self.assertIn('not executable', str(cm.exception))

    def test_edit_of_an_unselected_driver_refuses(self):
        led, a, dl, run = make(n=20)
        b = baseline(a)
        led.edit([dict(scenario_id='base', driver_id='tax_da_pct', period_index=3, value=0.06)],
                 'Ana', 'unselected driver edit')
        with self.assertRaises(AascCreditError) as cm:
            evaluate(run, dl, b, shipped_contract(), SETTINGS)
        msg = str(cm.exception)
        self.assertTrue('forecast has changed' in msg or 'require_current' in msg, msg)

    def test_baseline_edits_refused(self):
        snap = self.a.forecast.snapshot()
        for path, val, needle in ((('company', 'opening_cash'), 99.0, 'fingerprint'),
                                  (('currency',), 'EUR', 'currency'),
                                  (('money_unit',), 'USD thousands', 'money_unit'),
                                  (('operating', 'tax_da_pct'), [0.05, 0.05, 0.07, 0.05, 0.05],
                                   'snapshot base value'),
                                  (('operating', 'cash_tax_rate'), [0.21, None, 0.21, 0.21, 0.21],
                                   'missing')):
            b = copy.deepcopy(self.b)
            tgt = b
            for k in path[:-1]:
                tgt = tgt[k]
            tgt[path[-1]] = val
            probs = ' | '.join(baseline_problems(b, snap))
            self.assertIn(needle, probs, path)
            with self.assertRaises(AascCreditError):
                evaluate(self.jr, self.dl, b, shipped_contract(), SETTINGS)

    def test_opening_revenue_inconsistent_with_forecast_refused(self):
        b = baseline(self.a, opening_revenue=120.0)
        probs = ' | '.join(baseline_problems(b, self.a.forecast.snapshot()))
        self.assertIn('derived revenue period 1', probs)

    def test_horizon_and_period_mapping(self):
        b = copy.deepcopy(self.b)
        b = baseline_from_assumptions(ASSUMPTIONS, 'base', self.a.forecast.snapshot(), horizon=4)
        with self.assertRaises(AascCreditError) as cm:
            evaluate(self.jr, self.dl, b, financing_to_contract(
                copy.deepcopy(ASSUMPTIONS['financing']), 'X', 4), SETTINGS)
        self.assertIn('must be exactly 1..4', str(cm.exception))

    def test_terminal_treatment_must_be_explicit(self):
        with self.assertRaises(AascCreditError) as cm:
            evaluate(self.jr, self.dl, self.b, shipped_contract(), dict(discount_rate=0.08))
        self.assertIn('terminal_claims must be stated explicitly', str(cm.exception))
        with self.assertRaises(AascCreditError):
            evaluate(self.jr, self.dl, self.b, shipped_contract(),
                     dict(SETTINGS, discount_rate=float('nan')))

    def test_unsupported_contract_terms_still_refused(self):
        fin = copy.deepcopy(ASSUMPTIONS['financing'])
        fin['facilities'][0]['pik_rate'] = 0.01               # revolver PIK: refused (R1)
        with self.assertRaises(Exception):
            evaluate(self.jr, self.dl, self.b, financing_to_contract(fin, 'X', H), SETTINGS)


# ------------------------------------------------------------------ mapping
class TestMapping(Fixture, unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.rec = evaluate(cls.jr, cls.dl, cls.b, contract(tl(P=100.0)), SETTINGS)

    def test_growth_compounds_from_opening_revenue_and_values_are_unchanged(self):
        for p in self.rec.paths[:40]:
            k = p['run_path_index']
            rev = 100.0
            for t, y in enumerate(p['years'], 1):
                rev *= 1 + self.jr.value(k, 'revenue_growth', t)       # hand compounding
                self.assertAlmostEqual(y['revenue'], rev, delta=1e-10 * rev)
                self.assertAlmostEqual(y['ebitda'], rev * self.jr.value(k, 'ebitda_margin', t),
                                       delta=1e-10 * rev)
            self.assertEqual(p['stochastic_inputs']['reference_rate'],
                             [self.jr.value(k, 'reference_rate', t) for t in range(1, H + 1)])

    def test_deterministic_drivers_identical_across_paths_no_double_shock(self):
        m = PathMapper(self.jr, self.b)
        for k in range(self.jr.n):
            ins = m.inputs(k)
            for d in ('tax_da_pct', 'cash_tax_rate', 'maintenance_capex_pct',
                      'working_capital_pct_incremental_revenue'):
                self.assertEqual(ins[d], self.b['operating'][d])
            for d in TRIO:
                self.assertEqual(ins[d], [self.jr.value(k, d, t) for t in range(1, H + 1)])

    def test_base_is_the_median_trajectory_not_the_mean(self):
        base = self.rec.validation['deterministic_reconciliation']['base_trajectory']['rows']
        rev = 100.0
        for t, r in enumerate(base, 1):
            rev *= 1 + examples._BASE['revenue_growth'][t - 1]
            self.assertAlmostEqual(r['revenue'], rev, places=9)
        mean5 = sum(p['years'][-1]['revenue'] for p in self.rec.paths
                    if len(p['years']) == H) / self.jr.n
        self.assertNotAlmostEqual(mean5, base[-1]['revenue'], places=3)

    def test_extension_driver_excluded(self):
        led, a, dl, run = make(drivers=('ebitda_margin', 'customer_retention'),
                               matrix=[[1.0, 0.6], [0.6, 1.0]], n=30)
        rec = evaluate(run, dl, baseline(a), contract(tl()), SETTINGS)
        m = rec.manifest['mapping']
        self.assertEqual(m['excluded_from_run'], ['customer_retention'])
        self.assertEqual(m['stochastic'], ['ebitda_margin'])
        for p in rec.paths:
            self.assertEqual(sorted(p['stochastic_inputs']), ['ebitda_margin'])
            self.assertEqual(p['years'][0]['revenue'], 100.0 * 1.10)   # base growth, no retention

    def test_reconciliation_and_parity_recorded(self):
        v = self.rec.validation
        self.assertTrue(v['deterministic_reconciliation']['passed'])
        self.assertEqual(v['same_path_parity']['identical'], self.jr.n)
        items = {c['item'] for c in v['deterministic_reconciliation']['checks']}
        for k in ('revenue', 'ebitda', 'cash_taxes', 'capex', 'working_capital', 'free_cash_flow',
                  'cfads', 'cash_interest', 'amortization_paid', 'pik_interest', 'debt', 'cash',
                  'available_liquidity', 'status'):
            self.assertIn(k, items)

    def test_independent_canonical_run_of_one_path(self):
        """Path 7 rebuilt by hand as a production assumptions document and run through the
        public credit_engine.forecast: identical outcome."""
        from credit_engine import forecast
        from credit_engine.risk.outcomes import extract_outcome, outcome_record
        k = 7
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
        res = forecast(doc, 'p')
        self.assertEqual(json.loads(json.dumps(outcome_record(extract_outcome('AP000008', res, H)))),
                         self.rec.paths[k]['outcome'])


# ------------------------------------------------------------------ hand references
class TestHandReferences(Fixture, unittest.TestCase):
    def test_no_default_par_loan_irr_equals_coupon_and_npv_by_hand(self):
        rates = [self.jr.value(k, 'reference_rate', t) for k in range(self.jr.n)
                 for t in range(1, H + 1)]
        self.assertLess(max(rates), 0.10)                     # the floor binds on every path
        rec = evaluate(self.jr, self.dl, self.b, contract(tl(P=40.0, spread=0.02, floor=0.10)),
                       SETTINGS)
        r = rec.results
        self.assertEqual(r['status'], 'complete')
        self.assertEqual(r['credit']['unconditional']['cumulative_pd'], [0.0] * H)
        self.assertEqual(r['credit']['unconditional']['lender_expected_loss'], 0.0)
        self.assertIsNotNone(r['credit']['zero_default_note'])
        for p in rec.paths:
            f = p['lender']['flows']
            self.assertAlmostEqual(f[0], -40.0, places=12)
            for t in range(1, H):
                self.assertAlmostEqual(f[t], 4.8, places=10)            # 40 x (10% + 2%)
            self.assertAlmostEqual(f[H], 44.8, places=10)               # coupon + book claim
            self.assertEqual(p['lender']['irr']['status'], 'unique')
            self.assertAlmostEqual(p['lender']['irr']['irr'], 0.12, places=12)
        ret = r['returns']
        self.assertAlmostEqual(ret['irr']['value']['mean'], 0.12, places=12)
        npv_hand = -40 + sum(4.8 / 1.08 ** t for t in range(1, H + 1)) + 40 / 1.08 ** H
        self.assertAlmostEqual(ret['npv']['value']['distribution']['value']['mean'], npv_hand,
                               places=9)
        self.assertEqual(ret['probability_irr_negative']['value']['events'], 0)
        self.assertEqual(ret['hurdle']['value']['probability_irr_below']['value']['events'], 0)

    def test_floating_rate_npv_by_hand_from_the_stored_rates(self):
        rec = evaluate(self.jr, self.dl, self.b, contract(tl(P=80.0, spread=0.03)), SETTINGS)
        tot = 0.0
        for p in rec.paths:
            k = p['run_path_index']
            hand = -80.0 + sum(80.0 * (max(self.jr.value(k, 'reference_rate', t), 0.0) + 0.03)
                               / 1.08 ** t for t in range(1, H + 1)) + 80.0 / 1.08 ** H
            from credit_engine.aasc.contractual import npv
            self.assertAlmostEqual(npv(p['lender']['flows'], 0.08), hand, places=9)
            tot += hand
        self.assertAlmostEqual(rec.results['returns']['npv']['value']['distribution']['value']['mean'],
                               tot / self.jr.n, places=9)

    def test_pik_is_not_cash_and_par_irr_includes_pik(self):
        rec = evaluate(self.jr, self.dl, self.b,
                       contract(tl(P=40.0, spread=0.02, floor=0.10, pik=0.02)), SETTINGS)
        p = rec.paths[0]
        comp = p['lender']['components']
        for t in range(1, H + 1):
            bal = 40.0 * 1.02 ** (t - 1)
            self.assertAlmostEqual(comp['cash_interest_and_fees'][t], bal * 0.12, places=10)
            self.assertAlmostEqual(comp['pik_capitalised_memo'][t], bal * 0.02, places=10)
            self.assertEqual(comp['principal_received'][t], 0.0)
        self.assertAlmostEqual(comp['terminal_claim_value'][H], 40.0 * 1.02 ** H, places=9)
        self.assertAlmostEqual(p['lender']['irr']['irr'], 0.14, places=11)     # 10% + 2% + 2%

    def test_amortising_participation(self):
        rec = evaluate(self.jr, self.dl, self.b,
                       contract(tl(P=60.0, spread=0.02, floor=0.10, amort=0.1, share=0.5)),
                       SETTINGS)
        p = rec.paths[3]
        f = p['lender']['flows']
        self.assertAlmostEqual(f[0], -30.0, places=12)
        for t in range(1, H + 1):
            bal_open = 30.0 * (1 - 0.1 * (t - 1))
            want = bal_open * 0.12 + 3.0 + (30.0 * (1 - 0.1 * H) if t == H else 0.0)
            self.assertAlmostEqual(f[t], want, places=10)
        self.assertAlmostEqual(p['lender']['irr']['irr'], 0.12, places=11)
        fac = p['lender']['facilities']['tl']
        self.assertEqual(fac['lender_share'], 0.5)

    def test_every_path_defaults_year_one_with_hand_recovery_and_irr(self):
        rec = evaluate(self.jr, self.dl, self.b,
                       contract(tl(P=2000.0, spread=0.05, floor=0.0)),
                       dict(SETTINGS, terminal_claims='unresolved'))
        r = rec.results
        self.assertEqual(r['credit']['unconditional']['cumulative_pd'], [1.0] * H)
        self.assertEqual(r['credit']['unconditional']['default_count_by_year'],
                         [self.jr.n, 0, 0, 0, 0])
        losses = []
        for p in rec.paths:
            k, o = p['run_path_index'], p['outcome']
            self.assertEqual((o['default_year'], o['default_type']), (1, 'payment_default'))
            ebitda = 100 * (1 + self.jr.value(k, 'revenue_growth', 1)) * \
                self.jr.value(k, 'ebitda_margin', 1)
            ev = max(0.0, ebitda) * 8.0
            self.assertAlmostEqual(o['distributable_value'], ev * 0.95, delta=1e-9 * ev)
            self.assertAlmostEqual(o['recovery_value'], min(o['borrower_ead'], ev * 0.95),
                                   delta=1e-9 * ev)
            due = 2000.0 * (max(self.jr.value(k, 'reference_rate', 1), 0.0) + 0.05)
            paid = p['lender']['components']['cash_interest_and_fees'][1]
            self.assertAlmostEqual(o['borrower_ead'], 2000.0 + (due - paid), delta=1e-8)
            irr_hand = (paid + o['recovery_value']) / 2000.0 - 1
            self.assertAlmostEqual(p['lender']['irr']['irr'], irr_hand, places=11)
            losses.append(o['borrower_ead'] - o['recovery_value'])
        self.assertAlmostEqual(r['credit']['unconditional']['borrower_expected_loss'],
                               sum(losses) / len(losses), places=8)
        self.assertEqual(r['returns']['resolved_path_count'], self.jr.n)  # defaults resolve
        self.assertEqual(r['returns']['probability_irr_negative']['value']['events'], self.jr.n)

    def test_seniority_waterfall_all_default(self):
        rec = evaluate(self.jr, self.dl, self.b, contract(
            tl('senior', P=150.0, rec=1, rep=1), tl('junior', P=1850.0, rec=2, rep=2)),
            dict(SETTINGS, terminal_claims='unresolved'))
        for p in rec.paths[:30]:
            o = p['outcome']
            fac = {f['facility_id']: f for f in o['facilities']}
            d = o['distributable_value']
            s_rec = min(fac['senior']['ead'], d)
            self.assertAlmostEqual(fac['senior']['recovery_value'], s_rec, places=9)
            self.assertAlmostEqual(fac['junior']['recovery_value'],
                                   min(fac['junior']['ead'], d - s_rec), places=9)

    def test_maturity_default_without_refinancing(self):
        asm = copy.deepcopy(ASSUMPTIONS)
        asm['scenarios']['base']['market']['refinancing']['available'] = False
        b = baseline_from_assumptions(asm, 'base', self.a.forecast.snapshot())
        rec = evaluate(self.jr, self.dl, b, contract(tl(P=150.0, maturity=3)),
                       dict(SETTINGS, terminal_claims='unresolved'))
        for p in rec.paths:
            o = p['outcome']
            if o['default_type'] == 'maturity_default':
                self.assertEqual(o['default_year'], 3)
        types = rec.results['credit']['v05_aggregate']['borrower']['default_type_totals']
        self.assertGreater(types['maturity_default'], 0)

    def test_unresolved_terminal_claims_are_counted_not_dropped(self):
        rec = evaluate(self.jr, self.dl, self.b, contract(tl(P=100.0)),
                       dict(SETTINGS, terminal_claims='unresolved'))
        ret = rec.results['returns']
        self.assertEqual(ret['status_counts'], {'unresolved_terminal_claim': self.jr.n})
        self.assertEqual(ret['irr_defined_count'], 0)
        self.assertIsNone(ret['irr']['value'])
        self.assertEqual(ret['path_count'], self.jr.n)


# ------------------------------------------------------------------ invalid states
class TestRefusedPaths(unittest.TestCase):
    def test_engine_domain_refusal_is_reported_never_dropped(self):
        edits = [dict(scenario_id='bear', driver_id='working_capital_pct_incremental_revenue',
                      period_index=t, value=0.9) for t in range(1, H + 1)]
        led, a, dl, run = make(drivers=('revenue_growth', 'working_capital_pct_incremental_revenue'),
                               matrix=[[1.0, 0.0], [0.0, 1.0]], n=60, edits=edits)
        rec = evaluate(run, dl, baseline(a), contract(tl()), SETTINGS)
        r = rec.results
        self.assertEqual(r['status'], 'refused_paths')
        self.assertNotIn('credit', r)
        self.assertNotIn('returns', r)
        refused = [p for p in rec.paths if p['status'] == 'refused']
        self.assertEqual(len(refused), len(r['refused_paths']))
        self.assertGreater(len(refused), 0)
        self.assertEqual(len(rec.paths), run.n)
        self.assertIn('working_capital_pct_incremental_revenue', refused[0]['reason'])


# ------------------------------------------------------------------ legacy isolation
class TestLegacyIsolation(unittest.TestCase):
    def test_no_production_module_imports_the_adapter(self):
        hits = []
        for f in list((ROOT / 'credit_engine').rglob('*.py')) + [ROOT / 'model.py',
                                                              ROOT / 'simulate.py']:
            if 'contractual' in f.parts:
                continue
            txt = f.read_text()
            if 'aasc.contractual' in txt or 'aasc import contractual' in txt:
                hits.append(str(f.relative_to(ROOT)))
        self.assertEqual(hits, [])
        out = subprocess.run([sys.executable, '-c', 'import credit_engine, credit_engine.aasc, '
                              'credit_engine.paths, credit_engine.risk, sys; '
                              'print("credit_engine.aasc.contractual" in sys.modules)'],
                             cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), 'False')

    def test_production_forecast_unchanged_by_an_evaluation(self):
        from credit_engine import forecast
        before = forecast(copy.deepcopy(ASSUMPTIONS), 'base')
        led, a, dl, run = make(n=20)
        evaluate(run, dl, baseline(a), shipped_contract(), SETTINGS)
        after = forecast(copy.deepcopy(ASSUMPTIONS), 'base')
        self.assertEqual(before.rows, after.rows)
        self.assertEqual(before.facility_rows, after.facility_rows)


if __name__ == '__main__':
    unittest.main()
