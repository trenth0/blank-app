"""Block 4 adversarial validation of the V0.5 engine (owner instruction, 2026-12-13).

Independent reference calculations, metamorphic properties, randomized inputs and
corruption fuzzing aimed at the new V0.5 mechanics. Complements, and does not
repeat, tests/test_review_v05.py (V05-R01..R03), test_risk_aggregate.py,
test_tax_loss.py, test_availability.py, test_economic_loss.py and
test_randomized_v05.py. Strategy and findings: docs/V05_ADVERSARIAL_VALIDATION.md.
"""
import copy
import dataclasses
import math
import random
import unittest

from credit_engine import forecast
from credit_engine.contracts import financing_to_contract
from credit_engine.paths import generate
from credit_engine.paths.generator import path_id
from credit_engine.risk import aggregate, evaluate_contract_outcomes
from credit_engine.risk.discount import path_economic_loss
from credit_engine.risk.outcome_set import OutcomeSet, outcome_problems
from credit_engine.risk.outcomes import extract_outcome, outcome_from_record, outcome_record
from tests.helpers import revolver, term_loan, v3
from tests.paths_helpers import assumptions, settings
from tests.test_randomized import random_case
from tests.test_randomized_v05 import random_availability, random_tax_loss

OPERATING = ('revenue_growth', 'ebitda_margin', 'maintenance_capex_pct', 'growth_capex_pct',
             'working_capital_pct_incremental_revenue', 'tax_da_pct', 'other_operating_cash_costs')


def random_v05_case(rng):
    a = random_case(rng)
    years = a['forecast_years']
    a['company']['tax_loss_carryforward'] = random_tax_loss(rng, years)
    for f in a['financing']['facilities']:
        if f['type'] == 'revolver':
            f['availability'] = random_availability(rng, years)
            if f['availability']['type'] != 'full_commitment':
                f['replacement']['renew'] = False        # restricted renewal is refused (F2)
    return a


def run(a):
    try:
        return forecast(a, 'test')
    except ValueError:            # random inputs occasionally fail validation by design
        return None


class TestNoLookAheadWholeEngine(unittest.TestCase):
    """Changing operating or market values in years > t must not change any result for
    years <= t, with F1 tax losses and F2 draw stops / limits active."""

    def test_prefix_invariance(self):
        rng = random.Random(1)
        tested = 0
        for n in range(400):
            a = random_v05_case(rng)
            years = a['forecast_years']
            if years < 2:
                continue
            t = rng.randint(1, years - 1)
            b = copy.deepcopy(a)
            op = b['scenarios']['test']['operating']
            for k in OPERATING:
                if isinstance(op.get(k), list):
                    for y in range(t, years):
                        op[k][y] = op[k][y] * rng.uniform(0.5, 1.5) + rng.uniform(-0.02, 0.02)
            if isinstance(op.get('cash_tax_rate'), list):
                for y in range(t, years):
                    op['cash_tax_rate'][y] = min(0.5, op['cash_tax_rate'][y] * rng.uniform(0.5, 1.5))
            rate = b['scenarios']['test']['market']['reference_rate']
            if isinstance(rate, list):
                for y in range(t, years):
                    rate[y] += rng.uniform(-0.02, 0.02)
            ra, rb = run(a), run(b)
            if ra is None or rb is None:
                continue
            tested += 1
            with self.subTest(case=n, t=t):
                self.assertEqual(ra.rows[:t], rb.rows[:t])
                self.assertEqual([f for f in ra.facility_rows if f['year'] <= t],
                                 [f for f in rb.facility_rows if f['year'] <= t])
        self.assertGreater(tested, 100)


class TestNolIndependentReference(unittest.TestCase):
    """Taxes and the tax-loss roll-forward recomputed by a separate pool algorithm."""

    def test_random_borrowers(self):
        rng = random.Random(2)
        checked = 0
        for n in range(400):
            a = random_v05_case(rng)
            cfg = a['company']['tax_loss_carryforward']
            if cfg['mode'] == 'legacy_none':
                continue
            r = run(a)
            if r is None:
                continue
            checked += 1
            rates = a['scenarios']['test']['operating']['cash_tax_rate']
            n_exp = cfg.get('expiry_years')
            pool = ([[v['generated_year'], v['amount']] for v in cfg['opening_vintages']] if n_exp
                    else [[0, cfg['opening_balance']]])
            for row in r.rows:
                t, ti = row['year'], row['taxable_income']
                rate = rates[t - 1] if isinstance(rates, list) else rates
                use = min(sum(x for _, x in pool), cfg['utilization_cap_pct'] * max(0.0, ti))
                left = use
                for v in pool:                                    # oldest first
                    take = min(v[1], left)
                    v[1] -= take
                    left -= take
                tax = max(0.0, ti - use) * rate
                if ti < 0:
                    pool.append([t, -ti])
                expired = 0.0
                if n_exp:
                    for v in pool:
                        if v[0] + n_exp <= t and v[1] > 0:
                            expired += v[1]
                            v[1] = 0.0
                with self.subTest(case=n, year=t):
                    for key, want in (('nol_used', use), ('cash_taxes', tax), ('nol_expired', expired),
                                      ('nol_closing', sum(x for _, x in pool))):
                        self.assertAlmostEqual(row[key], want, delta=1e-7 * max(1.0, abs(want)))
        self.assertGreater(checked, 150)


class TestBorrowingRestrictions(unittest.TestCase):
    def test_draw_capacity_independent_reference(self):
        rng = random.Random(3)
        checked = 0
        for n in range(400):
            r = run(random_v05_case(rng))
            if r is None:
                continue
            for f in r.facility_rows:
                if f['facility_type'] != 'revolver' or f['closed'] or f['draw_capacity'] is None:
                    continue
                checked += 1
                limit = f['borrowing_limit'] if f['borrowing_limit'] is not None else f['commitment']
                want = 0.0 if f['draws_stopped'] else max(0.0, min(f['commitment'], limit)
                                                          - f['opening_principal'])
                with self.subTest(case=n, year=f['year'], facility=f['facility_id']):
                    self.assertAlmostEqual(f['draw_capacity'], want, delta=1e-9)
                    self.assertLessEqual(f['draw'], f['draw_capacity'] + 1e-9)
                    # restricted capacity never exceeds the commitment-based undrawn amount
                    self.assertLessEqual(f['draw_capacity'],
                                         max(0.0, f['commitment'] - f['opening_principal']) + 1e-9)
        self.assertGreater(checked, 300)

    def test_restriction_alone_never_repays_outstanding(self):
        """A limit below the outstanding balance (deficiency) only stops new draws: with
        no draws needed, every cash flow equals the full-commitment run."""
        def case(availability):
            rcf = revolver('rcf', 30.0, 0.04, opening_principal=20.0, maturity_year=5)
            if availability:
                rcf['availability'] = availability
                rcf['replacement'] = dict(renew=False)
            return v3(years=3, facilities=[rcf, term_loan('tl', 50.0, 0.05)],
                      company=dict(opening_cash=40.0, minimum_cash=5.0), operating=dict(ebitda_margin=0.4))
        full = forecast(case(None), 'test')
        limited = forecast(case(dict(type='limit_schedule', limit=5.0,
                                     deficiency_treatment='no_new_draws_only')), 'test')
        keys = ('opening_principal', 'closing_principal', 'draw', 'scheduled_principal', 'cash_interest')
        for a, b in zip(full.facility_rows, limited.facility_rows):
            for k in keys:
                if k in a:
                    self.assertAlmostEqual(a[k], b[k], msg=f'{a["facility_id"]} y{a["year"]} {k}')
        self.assertTrue(any(f['borrowing_limit'] == 5.0 and f['opening_principal'] > 5.0
                            for f in limited.facility_rows))      # the deficiency is real
        for a, b in zip(full.rows, limited.rows):
            self.assertAlmostEqual(a['cash'], b['cash'])
            self.assertAlmostEqual(a['debt'], b['debt'])


class TestDiscountingReference(unittest.TestCase):
    def test_independent_formula_and_monotonicity(self):
        rng = random.Random(4)
        for _ in range(500):
            ead = rng.uniform(0, 300)
            rec = rng.uniform(0, ead)
            year = rng.randint(1, 10)
            delay, rate = rng.uniform(0, 5), rng.uniform(0, 0.25)
            pv_rec, at_default, at_analysis = path_economic_loss(ead, rec, year, delay, rate)
            self.assertAlmostEqual(pv_rec, rec * math.exp(-delay * math.log1p(rate)), delta=1e-9)
            self.assertAlmostEqual(at_default, ead - pv_rec, delta=1e-9)
            self.assertAlmostEqual(at_analysis, at_default / (1 + rate) ** year, delta=1e-9)
            self.assertGreaterEqual(at_default, ead - rec - 1e-12)        # >= nominal loss
            self.assertLessEqual(at_analysis, at_default + 1e-12)
            longer = path_economic_loss(ead, rec, year, delay + 1.0, rate)[1]
            higher = path_economic_loss(ead, rec, year, delay, rate + 0.01)[1]
            self.assertGreaterEqual(longer, at_default - 1e-12)
            self.assertGreaterEqual(higher, at_default - 1e-12)


class TestMetamorphicAggregation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        a = assumptions()
        ps = generate(a, settings(path_count=300, anchor_scenario='downside'))
        cls.os = evaluate_contract_outcomes(ps, financing_to_contract(a['financing'], 'm', 7))

    def rebuild(self, outs, scale=1.0):
        meta = self.os.metadata
        meta['path_count'] = len(outs)
        meta['path_set'] = dict(meta['path_set'], path_count=len(outs))
        if scale != 1.0:
            meta['opening_exposure'] = {k: v * scale for k, v in meta['opening_exposure'].items()}
            outs = [scale_outcome(o, scale) for o in outs]
        return OutcomeSet(meta, [dataclasses.replace(o, path_id=path_id(i)) for i, o in enumerate(outs)])

    def headline(self, g):
        b, l = g['borrower'], g['lender']
        return (b['horizon_default_frequency'], b['expected_loss'], b['conditional_ead']['value'],
                b['lgd_exposure_weighted']['value'], b['lgd_simple_mean']['value'], l['expected_loss'])

    def test_order_duplication_and_scale(self):
        base = self.headline(aggregate(self.os))
        outs = list(self.os.outcomes)
        shuffled = outs[:]
        random.Random(5).shuffle(shuffled)
        for label, outs2, scale in (('shuffled', shuffled, 1.0), ('duplicated', outs + outs, 1.0),
                                    ('scaled', outs, 3.0)):
            got = self.headline(aggregate(self.rebuild(outs2, scale)))
            want = base if scale == 1.0 else (base[0], base[1] * scale, base[2] * scale, base[3],
                                              base[4], base[5] * scale)
            for g, w in zip(got, want):
                with self.subTest(label):
                    self.assertTrue(math.isclose(g, w, rel_tol=1e-12, abs_tol=1e-12), (label, g, w))


def scale_outcome(o, c):
    money = ('borrower_ead', 'borrower_principal_at_default', 'recovery_value', 'distributable_value',
             'claim_loss', 'principal_loss', 'lender_opening_exposure', 'lender_ead',
             'lender_principal_at_default', 'lender_recovery_value', 'lender_claim_loss',
             'lender_principal_loss', 'lender_replacement_funded')
    fmoney = ('lender_funded', 'ead', 'principal_at_default', 'recovery_value', 'claim_loss',
              'principal_loss', 'lender_ead', 'lender_principal_at_default', 'lender_recovery_value',
              'lender_claim_loss', 'lender_principal_loss')
    facs = tuple(dataclasses.replace(f, **{k: getattr(f, k) * c for k in fmoney}) for f in o.facilities)
    return dataclasses.replace(o, facilities=facs, **{k: getattr(o, k) * c for k in money})


# Fields that semantic validation deliberately does not constrain, with the reason.
UNCONSTRAINED = {
    'facility.lender_funded': 'lender cash funded into an ORIGINAL facility depends on the '
                              'path (revolver draws); checking it needs re-evaluation of the '
                              'path, which the outcome boundary does not do. It is reported, '
                              'not used in any loss or EL figure.',
    'distributable_value': 'only bounded BELOW when creditors recover in full (recovery = EAD '
                           '<= distributable value); the excess that goes to equity needs '
                           're-evaluation to check. A decrease below recovery, or any change on '
                           'a loss-making default, is rejected. Not used in any loss figure.',
}


class TestCorruptionFuzz(unittest.TestCase):
    """Every single numeric field change in a path or facility record (hashes recomputed,
    so only the semantic checks can catch it) is rejected, except the documented fields."""

    @classmethod
    def setUpClass(cls):
        a = assumptions()
        cls.sets = []
        for anchor in ('downside', 'base'):
            ps = generate(a, settings(path_count=60, anchor_scenario=anchor))
            cls.sets.append(evaluate_contract_outcomes(ps, financing_to_contract(a['financing'], 'f', 7)))

    def test_single_field_corruptions(self):
        accepted = set()
        tried = 0
        for os_ in self.sets:
            meta, outs = os_.metadata, list(os_.outcomes)
            picks = [next((i for i, o in enumerate(outs) if o.claim_loss > 0), None),
                     next((i for i, o in enumerate(outs) if o.defaulted), None),
                     next((i for i, o in enumerate(outs) if not o.defaulted), None)]
            for idx in [i for i in picks if i is not None]:
                rec = outcome_record(outs[idx])
                mutations = []
                for k, v in rec.items():
                    if isinstance(v, (int, float)) and not isinstance(v, bool):
                        mutations += [(k, None, v + 1.0), (k, None, v - 0.5 * abs(v) - 1.0)]
                for fi, f in enumerate(rec['facilities']):
                    for k, v in f.items():
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            mutations += [(k, fi, v + 1.0)]
                for key, fi, new in mutations:
                    r2 = copy.deepcopy(rec)
                    if fi is None:
                        r2[key] = new
                    else:
                        r2['facilities'][fi][key] = new
                    try:
                        o2 = outcome_from_record(r2)
                    except (TypeError, ValueError):
                        continue
                    tried += 1
                    if not outcome_problems(meta, tuple(outs[:idx] + [o2] + outs[idx + 1:])):
                        accepted.add(('facility.' if fi is not None else '') + key)
        self.assertGreater(tried, 200)
        self.assertEqual(accepted - set(UNCONSTRAINED), set())


class TestTargetedBoundaryChecks(unittest.TestCase):
    """Checks that the fuzz above cannot isolate (found by validation/risk_mutations.py)."""

    @classmethod
    def setUpClass(cls):
        a = assumptions()
        ps = generate(a, settings(path_count=60))
        cls.os = evaluate_contract_outcomes(ps, financing_to_contract(a['financing'], 't', 7))

    def corrupt(self, pick, change):
        meta, outs = self.os.metadata, list(self.os.outcomes)
        i = next(i for i, o in enumerate(outs) if pick(o))
        rec = outcome_record(outs[i])
        change(rec)
        return outcome_problems(meta, tuple(outs[:i] + [outcome_from_record(rec)] + outs[i + 1:]))

    def test_recovery_above_distributable_on_full_recovery_default(self):
        problems = self.corrupt(lambda o: o.defaulted and o.claim_loss == 0 and o.recovery_value > 1,
                                lambda r: r.update(distributable_value=r['recovery_value'] - 1.0))
        self.assertTrue(any('recovery exceeds distributable value' in p for p in problems), problems)

    def test_closed_facility_cannot_carry_exposure(self):
        def close_exposed(r):
            f = next(f for f in r['facilities'] if f['ead'] > 0)
            f['closed_year'] = r['last_year']
        problems = self.corrupt(lambda o: o.defaulted and o.borrower_ead > 0, close_exposed)
        self.assertTrue(any('closed (repaid) facility has exposure' in p for p in problems), problems)


class TestLenderChains(unittest.TestCase):
    def test_replacement_of_a_replacement_is_disclosed_and_consistent(self):
        """tl (40%) -> tl_r1 (lender takes 25%) -> tl_r1_r3 (V0.3 convention: the lender's
        replacement share applies to the first replacement only); default in year 5."""
        a = v3(years=5, facilities=[term_loan('tl', 100.0, 0.05, maturity_year=1, lender_share=0.4,
                                              replacement=dict(lender_share=0.25))],
               operating=dict(ebitda_margin=[0.4, 0.4, 0.4, -0.6, -0.6]),
               refinancing=dict(max_leverage=10.0, term_years=2))
        o = extract_outcome('P', forecast(a, 'test'), 5)
        chain = {f.facility_id: f for f in o.facilities}
        self.assertEqual(set(chain), {'tl', 'tl_r1', 'tl_r1_r3'})
        self.assertEqual((chain['tl'].closed_year, chain['tl_r1'].closed_year), (1, 3))
        self.assertAlmostEqual(chain['tl_r1'].lender_funded, 25.0)
        self.assertEqual(chain['tl_r1_r3'].lender_share, 0.0)
        self.assertEqual((o.default_year, o.lender_ead, o.lender_status), (5, 0.0, 'repaid'))
        self.assertEqual((o.lender_original_exit_year, o.lender_replacement_entry_year), (1, 1))
        self.assertEqual(outcome_problems_for([o], 5), [])


def outcome_problems_for(outs, horizon):
    from tests.risk_helpers import outcome_set
    os_ = outcome_set(outs, horizon=horizon)
    return outcome_problems(os_.metadata, os_.outcomes)


if __name__ == '__main__':
    unittest.main()
