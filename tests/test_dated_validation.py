"""V065 tranche III T7b: financial validation of the dated outcome and risk layers.

1. Staged legacy annual-equivalent validation through outcomes, recoveries and risk.
2. Seeded randomized invariant tests over supported structures and stochastic paths.
3. Planted-defect tests: each planted defect must be caught by a check or a reference test.
Synthetic data only. What was actually run is recorded in docs/V065_VALIDATION.md."""
import dataclasses
import random
import unittest
from unittest import mock

from credit_engine import forecast, load_assumptions
from credit_engine.comparison.attribution import ChangeGroup
from credit_engine.contracts.changes import ChangeRequest, ContractChangeError, apply_change
from credit_engine.inputs import build_company, build_market, build_recovery
from credit_engine.paths import generate
from credit_engine.risk import evaluate_contract_outcomes
from credit_engine.timing import outcomes as outcomes_mod
from credit_engine.timing import subannual_paths as sp
from credit_engine.timing.batch import PathBatch, evaluate_contract
from credit_engine.timing.compare import rebind_timing
from credit_engine.timing.errors import IdentityMismatchError
from credit_engine.timing.feed import scenario_feed
from credit_engine.timing.ledger import DatedContract, run_dated
from credit_engine.timing.outcomes import outcome_from_result, validate_recovery_settings
from credit_engine.timing.risk import DatedOutcomeSet, dated_risk
from tests.dated_helpers import ALL, conv, fac_timing, grid, sched, timing, version
from tests.dated_risk_helpers import batch, recovery, shipped_timing
from tests.helpers import SHIPPED_ASSUMPTIONS
from tests.paths_helpers import assumptions, settings
from tests.timing_helpers import base_version

YEARS = 6


def legacy_contract(a, fin):
    g = grid('2027-01-01', f'{2027 + YEARS}-01-02', ledger=12)
    v = version(fin, a['forecast_years'])
    fac = {}
    for f in fin['facilities']:
        mat = f'{2027 + f["maturity_year"]}-01-01'
        fac[f['id']] = fac_timing(
            '2027-01-01', mat, '30E/360_ISDA', sched(12, mat, 'same_day'),
            amortization=sched(12, mat, 'same_day') if f.get('amortization_pct') else None,
            pik='interest_payment_dates' if f.get('pik_rate') else None,
            fee=sched(12, mat, 'same_day') if f.get('commitment_fee') else None)
    t = timing(v, fac, reporting=(12, 0),
               sweep_timing=(12, 1) if fin['cash_sweep']['method'] != 'none' else None)
    return DatedContract(v, t, g, conv(*ALL), phase_map='legacy_annual'), g, v


class TestLegacyEquivalenceThroughOutcomes(unittest.TestCase):
    def test_deterministic_scenarios_facility_recoveries(self):
        a = load_assumptions(SHIPPED_ASSUMPTIONS)
        dc, g, _ = legacy_contract(a, a['financing'])
        seen = 0
        for scenario in ('base', 'downside', 'severe'):
            fd = scenario_feed(a, scenario, g)
            tax, mk = build_company(a).tax_loss, build_market(a['scenarios'][scenario])
            r = run_dated(dc, fd, g, tax, mk)
            rs = validate_recovery_settings(dict(
                valuation=build_recovery(a['scenarios'][scenario]), recovery_delay_months=0))
            o = outcome_from_result(r, dc, fd, g, tax, mk, rs)
            leg = forecast(a, scenario, a['financing'])
            rows = [x for x in leg.rows if x['default_proxy']]
            if not o.defaulted:
                self.assertTrue(not rows or rows[0]['year'] > YEARS)
                continue
            seen += 1
            yr = rows[0]['year']
            self.assertEqual(o.default_date.year, 2027 + yr)
            for f in o.facilities:
                lr = [x for x in leg.facility_rows if x['year'] == yr
                      and x['facility_id'] == f.facility_id][0]
                for mine, theirs in (('ead', 'exposure_at_default'),
                                     ('recovery', 'recovery_value'), ('claim_loss', 'claim_loss'),
                                     ('principal_loss', 'principal_loss'),
                                     ('lender_claim_loss', 'lender_claim_loss')):
                    self.assertAlmostEqual(getattr(f, mine), lr[theirs], delta=1e-9,
                                           msg=f'{scenario} {f.facility_id} {mine}')
        self.assertEqual(seen, 2)

    def test_stochastic_paths_through_risk(self):
        for anchor in ('base', 'downside'):
            with self.subTest(anchor=anchor):
                self.check_paths(anchor)

    def check_paths(self, anchor):
        a = assumptions()
        ps = generate(a, settings(path_count=30, anchor_scenario=anchor))
        dc, g, v = legacy_contract(a, a['financing'])
        sub = sp.generate_subannual(ps, g, dict(schema_version='V065-PATHS-1', volatility=dict(
            revenue=0.0, ebitda_margin=0.0, reference_rate=0.0)))
        dos = evaluate_contract(dc, PathBatch(ps, sub, g),
                                dict(valuation=ps.recovery, recovery_delay_months=0))
        aos = evaluate_contract_outcomes(ps, v)
        self.assertEqual(dos.counts()['refused'], 0)
        n_def = 0
        el_d = el_a = 0.0
        for o, ao in zip(dos.outcomes, aos.outcomes):
            ay = ao.default_year if ao.default_year and ao.default_year <= YEARS else None
            self.assertEqual(dos.default_bucket(o) if o.defaulted else None, ay, o.path_id)
            if ay:
                n_def += 1
                for mine, theirs in (('borrower_ead', 'borrower_ead'), ('claim_loss', 'claim_loss'),
                                     ('lender_ead', 'lender_ead'),
                                     ('lender_claim_loss', 'lender_claim_loss')):
                    self.assertAlmostEqual(getattr(o, mine), getattr(ao, theirs), delta=1e-9)
                el_d += o.claim_loss
                el_a += ao.claim_loss
        r = dated_risk(dos, dict(bootstrap_resamples=200))
        self.assertEqual(r['borrower_default']['default_count'], n_def)
        self.assertAlmostEqual(r['losses']['value']['borrower']['expected_loss'], el_a / 30,
                               delta=1e-9)
        self.assertAlmostEqual(el_d, el_a, delta=1e-9)


# ------------------------------------------------------------------ randomized invariants
def ch(fid, field, value):
    return ChangeRequest(operation='set_facility_term', facility_id=fid, field=field, value=value,
                         reason='randomized test', requested_by='test')


def random_groups(rng):
    out = []
    for fid in ('revolver', 'first_lien_tl', 'second_lien_tl'):
        out.append(ch(fid, 'interest/cash_spread', round(rng.uniform(0.02, 0.12), 4)))
    out.append(ch('first_lien_tl', 'amortization/pct_of_original_per_year',
                  rng.choice([0.01, 0.05, 0.10])))   # 0 needs other timing terms)
    # PIK changes go through set_interest_provision; the shipped second lien already has 2% PIK
    out.append(ch('second_lien_tl', 'ranking/recovery_priority', rng.choice([1, 2])))  # equal rank
    out.append(ch('revolver', 'principal/commitment', rng.choice([10.0, 25.0, 40.0])))
    out.append(ch('second_lien_tl', 'lender_participation', rng.choice([0.0, 0.25])))
    return [ChangeGroup('random', tuple(out))]


class TestRandomizedInvariants(unittest.TestCase):
    def test_seeded_random_structures_on_stochastic_paths(self):
        rng = random.Random(20261214)
        v0 = base_version()
        cases = [('downside', False), ('severe', False), ('base', True), ('downside', True)]
        checked = defaults = 0
        for k in range(8):
            anchor, nohist = cases[k % len(cases)]
            b = batch(12, anchor_scenario=anchor, hist=not nohist)
            v = v0
            for c in random_groups(rng)[0].changes:
                try:
                    v = apply_change(v, c).after
                except ContractChangeError as e:
                    if 'no effect' not in str(e):
                        raise
            try:
                dc = DatedContract(v, rebind_timing(shipped_timing(v0), v), b.grid, conv(*ALL))
            except Exception as e:                                   # noqa: BLE001
                self.fail(f'random structure {k} not executable: {e}')
            rs = recovery(b, months=rng.choice([0, 6, 12, 18]), rate=rng.choice([None, 0.08]))
            os_ = evaluate_contract(dc, b, rs)
            for o in os_.outcomes:
                o.verify()                                           # invariants re-checked
                checked += 1
                if o.status == 'defaulted':
                    defaults += 1
                    self.assertLessEqual(o.recovery, o.borrower_ead + 1e-9)
                    self.assertGreaterEqual(o.recovery, 0.0)
                    self.assertLessEqual(o.lender_recovery, o.lender_ead + 1e-9)
                    rec = dict(o.valuation_measure)
                    if rec.get('availability_date'):
                        self.assertLessEqual(rec['availability_date'], o.default_date)
                    for f in o.facilities:
                        if f.status_at_end == 'repaid':
                            self.assertEqual(f.lender_claim_loss, 0.0)
                    if o.discount:
                        d = dict(o.discount)
                        self.assertGreaterEqual(d['economic_loss_at_default'] + 1e-9, o.claim_loss)
            r = dated_risk(os_, dict(bootstrap_resamples=100))
            if r['complete_population'] and r['recovery_complete']:
                self.assertTrue(r['losses']['value']['borrower']['identity']['holds'])
        self.assertGreater(defaults, 0)
        self.assertEqual(checked, 8 * 12)


# ------------------------------------------------------------------ planted defects
class TestPlantedDefects(unittest.TestCase):
    def setUp(self):
        from tests.test_dated_outcomes import t8
        self.t8 = t8
        self.o, self.r = t8(keep=True)

    def plant(self, **changes):
        fl = next(f for f in self.o.facilities if f.facility_id == 'FL')
        bad = dataclasses.replace(fl, **changes)
        facs = tuple(bad if f is fl else f for f in self.o.facilities)
        return dataclasses.replace(self.o, facilities=facs)

    def test_double_counted_pik_and_principal_only_ead_fail_invariants(self):
        with self.assertRaises(AssertionError):
            outcomes_mod._check_invariants(self.plant(ead=self.o.facilities[0].ead + 1.0))
        with self.assertRaises(AssertionError):                       # principal-only EAD
            outcomes_mod._check_invariants(self.plant(ead=100.0, lender_ead=40.0))

    def test_future_or_post_default_snapshot_is_refused(self):
        from credit_engine.timing.ledger import Snapshot
        import datetime as dt
        late = Snapshot(dt.date(2027, 12, 31), dt.date(2027, 7, 31), 0.0, 0.0, 30.0, None, 'x')
        with mock.patch.object(type(self.r), 'released_snapshot', lambda s, d: late):
            with self.assertRaises(AssertionError):
                outcomes_mod._valuation_measure(self.r, _C(), None, None, _RS,
                                                dt.date(2027, 7, 31))

    def test_pro_rata_across_ranks_is_caught_by_t8(self):
        def pro_rata(value, claims):
            tot = sum(c for _, _, c in claims)
            return {k: value * c / tot for k, _, c in claims}
        with mock.patch.object(outcomes_mod, 'allocate', pro_rata):
            o, _ = self.t8()
        lender = o.lender_recovery
        self.assertNotAlmostEqual(lender, 40.24, places=6)            # T8 expectation would fail

    def test_wrong_discount_day_count_is_caught_by_t8d(self):
        with mock.patch.object(outcomes_mod, 'act365', lambda a, b: (b - a).days / 360.0):
            o, _ = self.t8()
        self.assertNotAlmostEqual(dict(o.discount)['lender_recovery_pv_at_default'], 36.572267,
                                  places=6)

    def test_silently_dropped_refused_path_is_rejected(self):
        b = batch(12, anchor_scenario='downside')
        from tests.dated_risk_helpers import shipped_contract
        os_ = evaluate_contract(shipped_contract(b.grid), b, recovery(b))
        with self.assertRaises(IdentityMismatchError):
            DatedOutcomeSet(os_.outcomes[1:], os_.contract, os_.grid, os_.path_ids, False, 1)

    def test_exposure_weighted_not_simple_mean_lgd(self):
        b = batch(40, anchor_scenario='severe')
        from tests.dated_risk_helpers import shipped_contract
        r = dated_risk(evaluate_contract(shipped_contract(b.grid), b, recovery(b)),
                       dict(bootstrap_resamples=100))
        bb = r['losses']['value']['borrower']
        self.assertNotAlmostEqual(bb['lgd_exposure_weighted']['value'],
                                  bb['lgd_simple_mean']['value'], places=6)
        self.assertAlmostEqual(bb['lgd_exposure_weighted']['value'],
                               bb['total_claim_loss'] / bb['total_exposure_at_default'], places=12)


class _C:
    phase_map = 'default'


_RS = validate_recovery_settings(dict(valuation=dict(method='default_year_ebitda', multiple=6.0,
                                                     restructuring_cost_pct=0.05),
                                      recovery_delay_months=0))


if __name__ == '__main__':
    unittest.main()
