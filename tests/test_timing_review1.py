"""V065 tranche I, review cycle 1 (PR #12 comment 7682800568): TI-R01 financial
identity and immutability, TI-R02 tax validation and horizon provision state, TI-R03
resolution adequacy. Independent reference values, adversarial regressions and planted
defects for each finding."""
import copy
import json
import unittest
from unittest import mock

from credit_engine.contracts import ContractVersion, financing_to_contract
from credit_engine.inputs import build_operating_path
from credit_engine.taxes import TaxLossSettings, build_tax_loss
from credit_engine.timing import contract_time, operating, taxes
from credit_engine.timing.contract_time import ContractTiming, assess_timing
from credit_engine.timing.errors import (IdentityMismatchError, StaleTaxResultError, TaxInputError,
                                         TimingRefusal, TimingValidationError)
from credit_engine.timing.operating import aggregate_to_grid, allocate_operating, allocate_scenario
from credit_engine.timing.taxes import compute_annual_taxes, rollforward_problems
from credit_engine.timing.time_grid import TimeGrid

from tests.test_timing_operating import close, custom, grid
from tests.timing_helpers import (ROOT, aligned_timing_document, assumptions, base_version, edited,
                                  time_grid_block, timing_document)

NOL20 = dict(mode='carryforward', opening_balance=20.0, utilization_cap_pct=0.5, expiry_years=None)


def timing(doc=None, version=None):
    v = version or base_version()
    return ContractTiming(doc or timing_document(v), v)


def path_with_rates(a, rate):
    path = build_operating_path(a, a['scenarios']['base'])
    return tuple(p.__class__(**dict(p.__dict__, cash_tax_rate=rate)) for p in path)


# ====================================================================== TI-R01
class TestOperatingIdentity(unittest.TestCase):
    def setUp(self):
        self.a = assumptions()
        self.g = grid()

    def test_same_flows_different_tax_rates_differ(self):
        p25, p30 = path_with_rates(self.a, 0.25), path_with_rates(self.a, 0.30)
        x = allocate_operating(p25, self.g, 15.0, 5.0)           # basis=None (direct API)
        y = allocate_operating(p30, self.g, 15.0, 5.0)
        self.assertEqual([m.values for m in x.months], [m.values for m in y.months])
        self.assertNotEqual(x.fingerprint, y.fingerprint)
        s = build_tax_loss(None)
        ded = {fy: 10.0 for fy in range(2027, 2034)}
        tx = compute_annual_taxes(x, s, ded, self.g)
        ty = compute_annual_taxes(y, s, ded, self.g)
        self.assertNotEqual(tx.total_taxes_paid(), ty.total_taxes_paid())
        with self.assertRaises(StaleTaxResultError):
            tx.verify_for(y, s, ded, self.g)

    def test_cash_stocks_and_fiscal_mapping_in_identity(self):
        p = path_with_rates(self.a, 0.25)
        base = allocate_operating(p, self.g, 15.0, 5.0)
        self.assertNotEqual(base.fingerprint, allocate_operating(p, self.g, 16.0, 5.0).fingerprint)
        self.assertNotEqual(base.fingerprint, allocate_operating(p, self.g, 15.0, 6.0).fingerprint)
        self.assertEqual(base.fingerprint, allocate_operating(p, self.g, 15.0, 5.0).fingerprint)
        other = grid(accepted_conventions=dict(stub_year_counts_as_vintage_year=True))
        self.assertNotEqual(base.fingerprint, allocate_operating(p, other, 15.0, 5.0).fingerprint)
        self.assertEqual(base.basis['fiscal_year_end_month'], 12)
        self.assertEqual(base.basis['fiscal_years'], '2027,2028,2029,2030,2031,2032,2033')

    def test_read_only_views_and_verify(self):
        al = allocate_scenario(self.a, 'base', self.g)
        for target, key in ((al.basis, 'time_grid'), (al.carried_stocks, 'opening_cash')):
            with self.assertRaises(TypeError):
                target[key] = 'x'
        for name in ('months', 'years', 'basis', 'fingerprint'):
            with self.assertRaises(AttributeError):
                setattr(al, name, None)
        al.verify(self.g)
        object.__setattr__(al, 'conventions', ())                # deliberate tampering
        with self.assertRaises(IdentityMismatchError):
            al.verify()

    def test_time_grid_and_timing_are_alias_free(self):
        block = time_grid_block()
        g = TimeGrid(block)
        fp = g.fingerprint
        block['closing_date'] = '2030-01-01'
        g.block()['closing_date'] = '2030-01-01'
        g._block['ledger_period_months'] = 3
        self.assertEqual((g.closing.isoformat(), g.ledger_period_months), ('2027-01-01', 1))
        self.assertEqual(g.verify().fingerprint, fp)
        v = base_version()
        doc = timing_document(v)
        t = ContractTiming(doc, v)
        tfp = t.fingerprint
        doc['facilities']['revolver']['day_count'] = 'ACT/365F'
        t.document()['facilities']['revolver']['day_count'] = 'ACT/365F'
        t._doc['facilities']['revolver']['day_count'] = 'ACT/365F'
        t._base_terms['facilities'][0]['maturity_year'] = 1
        self.assertEqual(t.resolved()['/facilities/revolver/day_count'][0], 'ACT/360')
        self.assertEqual(t.verify(v).fingerprint, tfp)

    def test_timing_binding_to_base_version(self):
        a = assumptions()
        v1 = financing_to_contract(a['financing'], 'demo', 7)
        v2 = financing_to_contract(a['financing'], 'demo', 7, description='another version')
        self.assertNotEqual(v1.version_fingerprint, v2.version_fingerprint)
        t = ContractTiming(timing_document(v1), v1)
        t.verify(v1)
        with self.assertRaises(IdentityMismatchError):
            t.verify(v2)
        with self.assertRaises(TimingValidationError):
            ContractTiming(timing_document(v1), v2)
        self.assertNotEqual(t.combined_fingerprint, t.fingerprint)

    def test_assessment_identity(self):
        t, g = timing(), grid()
        a = assess_timing(t, g)
        with self.assertRaises(TypeError):
            a.basis['time_grid'] = 'x'
        a.verify(t, g)
        with self.assertRaises(IdentityMismatchError):
            a.verify(t, grid(horizon_end_date='2035-01-01'))
        other = timing(edited(timing_document(), lambda d: d['reporting'].update(lag_days=30)))
        with self.assertRaises(IdentityMismatchError):
            a.verify(other, g)
        self.assertNotEqual(a.fingerprint, assess_timing(other, g).fingerprint)

    def test_aggregation_refuses_other_grids(self):
        al = allocate_scenario(self.a, 'base', self.g)
        aggregate_to_grid(al, self.g)
        for other in (grid(horizon_end_date='2035-01-01'), grid(ledger_period_months=3),
                      grid(accepted_conventions=dict(stub_year_counts_as_vintage_year=True))):
            with self.subTest(other=other.block()), self.assertRaises(IdentityMismatchError):
                aggregate_to_grid(al, other)

    def test_legacy_fingerprints_unchanged(self):
        from credit_engine.economics import assumptions_economic_fingerprint
        a = assumptions()
        before = (assumptions_economic_fingerprint(a, 'base'), base_version().version_fingerprint)
        al = allocate_scenario(a, 'base', grid())
        compute_annual_taxes(al, build_tax_loss(None), {fy: 1.0 for fy in range(2027, 2034)}, grid())
        assess_timing(timing(), grid())
        self.assertEqual(before, (assumptions_economic_fingerprint(assumptions(), 'base'),
                                  base_version().version_fingerprint))


# ====================================================================== TI-R02
class TestTaxValidation(unittest.TestCase):
    def setUp(self):
        self.g = grid(horizon_end_date='2029-01-01')
        self.al = allocate_scenario(custom(tax_loss=NOL20), 'base', self.g)
        self.s = build_tax_loss(NOL20)
        self.ok = {2027: 0.0, 2028: 0.0}

    def test_invalid_deductions_always_rejected_even_after_a_valid_run(self):
        r = compute_annual_taxes(self.al, self.s, self.ok, self.g)
        bad = [{2027: False, 2028: 0.0}, {2027: 0.0, '2027': 0.0, 2028: 0.0},
               {True: 0.0, 2028: 0.0}, {'27': 0.0, 2028: 0.0}, {2027.0: 0.0, 2028: 0.0},
               {2027: '0', 2028: 0.0}, {2027: float('inf'), 2028: 0.0}, {2027: -0.5, 2028: 0.0},
               {2027: 0.0}, {2027: 0.0, 2028: 0.0, 2029: 0.0}]
        for b in bad:
            with self.subTest(b=b):
                with self.assertRaises(TaxInputError):
                    compute_annual_taxes(self.al, self.s, b, self.g)
                with self.assertRaises(TaxInputError):
                    r.verify_for(self.al, self.s, b, self.g)

    def test_wrong_grid_and_settings_rejected(self):
        r = compute_annual_taxes(self.al, self.s, self.ok, self.g)
        other = grid(horizon_end_date='2029-01-01', ledger_period_months=3)
        with self.assertRaises(TaxInputError):
            compute_annual_taxes(self.al, self.s, self.ok, other)
        with self.assertRaises(StaleTaxResultError):
            r.verify_for(self.al, self.s, self.ok, other)
        bad_settings = [dict(NOL20), TaxLossSettings('carryforward', 0.0, None, ((0, 20.0),)),
                        TaxLossSettings('carryforward', 1.5, None, ((0, 20.0),)),
                        TaxLossSettings('carryforward', 0.5, 0, ((0, 20.0),)),
                        TaxLossSettings('carryforward', 0.5, True, ((0, 20.0),)),
                        TaxLossSettings('carryforward', 0.5, None, [(0, 20.0)]),
                        TaxLossSettings('carryforward', 0.5, None, ((0, -1.0),)),
                        TaxLossSettings('legacy_none', 1.0, None, ((0, 5.0),)),
                        TaxLossSettings('other', 1.0, None, ())]
        for s in bad_settings:
            with self.subTest(s=s), self.assertRaises(TaxInputError):
                compute_annual_taxes(self.al, s, self.ok, self.g)
        self.assertFalse(hasattr(taxes, 'TaxResultCache'))

    def test_result_binding_and_tampering(self):
        r = compute_annual_taxes(self.al, self.s, self.ok, self.g)
        with self.assertRaises(TypeError):
            r.binding['deductions'] = 'x'
        with self.assertRaises(AttributeError):
            r.years = ()
        r.verify_for(self.al, self.s, {'2027': 0, '2028': 0}, self.g)
        object.__setattr__(r, 'binding', dict(r.binding, deductions='forged'))
        with self.assertRaises(StaleTaxResultError):
            r.verify_for(self.al, self.s, self.ok, self.g)


class TestHorizonProvisionState(unittest.TestCase):
    def run_case(self, ti, tax_loss=NOL20, horizon='2027-07-01'):
        g = grid(horizon_end_date=horizon)
        al = allocate_scenario(custom(tax_loss=tax_loss), 'base', g)
        pre = al.shareable_components()[0]['pre_financing_taxable_income']
        return compute_annual_taxes(al, build_tax_loss(tax_loss), {2027: pre - ti}, g)

    def test_use_is_provisional_only(self):
        res = self.run_case(10.0)                     # opening 20, cap 0.5 -> provisional use 5
        y = res.years[0]
        self.assertEqual((y.status, y.stub), ('horizon_provision', 'final_stub'))
        self.assertEqual((y.nol_opening, y.nol_used, y.nol_generated, y.nol_expired, y.nol_closing),
                         (20.0, 0.0, 0.0, 0.0, 20.0))
        self.assertTrue(close(y.provisional_nol_used, 5.0))
        self.assertTrue(close(y.provisional_nol_closing, 15.0))
        self.assertTrue(close(y.horizon_tax_provision, 1.25))
        self.assertEqual((y.taxes_paid, y.payment_date), (0.0, None))
        self.assertEqual(res.closing_nol_state, ((0, 20.0),))
        self.assertEqual(rollforward_problems(y), [])

    def test_generation_is_provisional_only(self):
        y = self.run_case(-8.0).years[0]
        self.assertTrue(close(y.provisional_nol_generated, 8.0))
        self.assertTrue(close(y.provisional_nol_closing, 28.0))
        self.assertEqual((y.nol_generated, y.nol_closing, y.horizon_tax_provision), (0.0, 20.0, 0.0))
        self.assertEqual(rollforward_problems(y), [])

    def test_expiry_is_provisional_only(self):
        block = dict(mode='carryforward', utilization_cap_pct=1.0, expiry_years=1,
                     utilization_order='oldest_first',
                     opening_vintages=[dict(generated_year=0, amount=6.0)])
        y = self.run_case(2.0, tax_loss=block).years[0]   # use 2, then vintage 0 expires (0+1<=1)
        self.assertTrue(close(y.provisional_nol_used, 2.0))
        self.assertTrue(close(y.provisional_nol_expired, 4.0))
        self.assertTrue(close(y.provisional_nol_closing, 0.0))
        self.assertEqual((y.nol_expired, y.nol_closing), (0.0, 6.0))
        self.assertEqual(rollforward_problems(y), [])

    def test_finalized_then_provision_reconcile(self):
        g = grid(horizon_end_date='2028-07-01')
        al = allocate_scenario(custom(tax_loss=NOL20), 'base', g)
        pre = [c['pre_financing_taxable_income'] for c in al.shareable_components()]
        res = compute_annual_taxes(al, build_tax_loss(NOL20), {2027: pre[0] - 30.0,
                                                               2028: pre[1] - 20.0}, g)
        y1, y2 = res.years
        self.assertTrue(close(y1.nol_closing, 5.0) and close(y2.nol_opening, 5.0))
        self.assertTrue(close(y2.provisional_nol_used, 5.0))
        self.assertTrue(close(y2.horizon_tax_provision, 3.75))
        for y in res.years:
            self.assertEqual(rollforward_problems(y), [])

    def test_rollforward_check_detects_inconsistency(self):
        y = self.run_case(10.0).years[0]
        bad = y.__class__(**dict(y.__dict__, nol_used=5.0))           # revision-0 style record
        self.assertTrue(rollforward_problems(bad))
        bad2 = y.__class__(**dict(y.__dict__, provisional_nol_closing=20.0))
        self.assertTrue(rollforward_problems(bad2))


# ====================================================================== TI-R03
def risk_example_version():
    return ContractVersion(json.loads((ROOT / 'examples/risk/contract_v1.json').read_text()))


class TestAdequacyClocks(unittest.TestCase):
    q = dict(ledger_period_months=3)

    def reasons(self, doc, version=None, **grid_kw):
        try:
            assess_timing(timing(doc, version), grid(**grid_kw))
        except TimingRefusal as e:
            return ' | '.join(e.reasons)
        return ''

    def test_valid_aligned_control(self):
        self.assertEqual(self.reasons(aligned_timing_document(), **self.q), '')
        self.assertEqual(self.reasons(timing_document()), '')          # monthly: dated scheduler

    def test_mid_quarter_release_refused_on_quarterly_grid(self):
        r = self.reasons(edited(aligned_timing_document(),
                                lambda d: d['reporting'].update(lag_days=45)), **self.q)
        self.assertIn('reporting release', r)
        self.assertIn('2027-05-15', r)                     # 31 Mar + 45 days

    def test_reset_observation_and_lookback(self):
        r = self.reasons(edited(aligned_timing_document(), lambda d: d['facilities']['revolver']
                                ['rate_reset'].update(lookback_days=2)), **self.q)
        self.assertIn('revolver rate reset observation', r)
        arrears = edited(aligned_timing_document(), lambda d: d['facilities']['revolver']
                         ['rate_reset'].update(convention='in_arrears'))
        self.assertEqual(self.reasons(arrears, **self.q), '')
        diff = edited(timing_document(), lambda d: d['facilities']['revolver']['rate_reset']
                      .update(frequency_months=1))
        self.assertIn('reset observation dates cannot be derived', self.reasons(diff))
        missing = edited(timing_document(), lambda d: d['facilities']['revolver']['rate_reset']
                         .pop('lookback_days'))
        self.assertIn('/facilities/revolver/rate_reset/lookback_days', self.reasons(missing))

    def test_sweep_clocks(self):
        missing = edited(timing_document(), lambda d: d.pop('cash_sweep'))
        self.assertIn('/cash_sweep/measurement_frequency_months', self.reasons(missing))
        late = edited(aligned_timing_document(), lambda d: d['cash_sweep']
                      .update(payment_lag_days=90))
        self.assertIn('cash sweep payment', self.reasons(late, **self.q))
        a = assess_timing(timing(), grid())
        self.assertIn('/cash_sweep/payment_lag_days', a.deferred_data_only)
        for bad in (dict(payment_lag_days=-1, measurement_frequency_months=12),
                    dict(payment_lag_days=400, measurement_frequency_months=12),
                    dict(payment_lag_days=0, measurement_frequency_months=2),
                    dict(payment_lag_days=0, measurement_frequency_months=12, method='x')):
            with self.subTest(bad=bad), self.assertRaises(TimingValidationError):
                timing(edited(timing_document(), lambda d: d.update(cash_sweep=bad)))
        a2 = assumptions()
        fin = copy.deepcopy(a2['financing'])
        fin['cash_sweep'] = dict(method='none')
        v = financing_to_contract(fin, 'demo', 7)
        with self.assertRaises(TimingValidationError):
            ContractTiming(timing_document(v), v)
        nosweep = edited(timing_document(v), lambda d: d.pop('cash_sweep'))
        self.assertEqual(assess_timing(ContractTiming(nosweep, v), grid()).status,
                         'representation_complete')

    def test_restricted_availability_fails_closed(self):
        v = risk_example_version()
        r = self.reasons(timing_document(v), v)
        self.assertIn('/facilities/revolver/borrowing_availability', r)
        self.assertIn('metric_draw_stop', r)
        a = assess_timing(timing(timing_document(v), v), grid(),
                          acknowledge_partial_illustration=True)
        self.assertEqual(a.status, 'partial_contract_illustration')
        self.assertFalse(a.subannual_executable)

    def test_accepted_schedule_pik_rule_requires_schedule_fields(self):
        def conv(d):
            d['facilities']['second_lien_tl']['pik_capitalization'] = {}
            d['accepted_conventions'] = [dict(term='/facilities/second_lien_tl/pik_capitalization/rule',
                                              value='schedule', accepted_by='analyst',
                                              reason='agreement silent')]
        r = self.reasons(edited(timing_document(), conv))
        self.assertIn('/facilities/second_lien_tl/pik_capitalization/schedule/frequency_months', r)

        def full(d):
            conv(d)
            d['facilities']['second_lien_tl']['pik_capitalization']['schedule'] = dict(
                frequency_months=12, anchor='2033-12-31', roll='eom', first_stub='short',
                final_stub='none')
        doc = edited(timing_document(), full)
        self.assertEqual(self.reasons(doc), '')
        self.assertEqual(self.reasons(edited(doc, lambda d: d['reporting'].update(lag_days=0)
                                             or d['cash_sweep'].update(payment_lag_days=0)),
                                      **self.q), '')
        monthly = edited(doc, lambda d: d['facilities']['second_lien_tl']['pik_capitalization']
                         ['schedule'].update(frequency_months=1))
        self.assertIn('pik_capitalization/schedule', self.reasons(edited(
            monthly, lambda d: d['reporting'].update(lag_days=0)
            or d['cash_sweep'].update(payment_lag_days=0)), **self.q))

    def test_pik_on_interest_dates_uses_interest_schedule(self):
        clocks, _ = contract_time.contract_clocks(timing(), grid())
        pik = next(c for c in clocks if c.name == 'second_lien_tl pik capitalisation')
        self.assertIn('2027-03-31', [str(d) for d in pik.dates])
        self.assertEqual(pik.frequency_months, 3)


# ====================================================================== planted defects
def _old_allocation_identity(self):          # revision-0 fingerprint: basis + months only
    return operating.fingerprint(dict(basis=dict(self.basis), months=[
        [m.month_start.isoformat(), [[k, repr(v)] for k, v in m.values]] for m in self.months]))


def _lenient_deductions(d, years):            # normalise before validating (revision 0 cache)
    return {int(k): float(v) for k, v in d.items()}


def _old_provision(y, pre, deduction, ti, opening, state, settings):
    taxes_, f, _ = taxes.apply_year(settings, copy.deepcopy(state), y.forecast_year, ti,
                                    y.cash_tax_rate)
    return taxes.TaxYear(y.fiscal_year, y.forecast_year, y.stub, 'horizon_provision', pre,
                         deduction, ti, y.cash_tax_rate, 0.0, None, taxes_, f['nol_opening'],
                         f['nol_used'], f['nol_generated'], f['nol_expired'], opening)


_ORIG_CATALOGUE = contract_time.term_catalogue


def _raw_rule_catalogue(doc, base_terms):
    return _ORIG_CATALOGUE(dict(doc, accepted_conventions=[]), base_terms) + [
        (c['term'], None, 'deferred') for c in doc.get('accepted_conventions', [])
        if c['term'] not in {p for p, _, _ in _ORIG_CATALOGUE(dict(doc, accepted_conventions=[]),
                                                              base_terms)}]


def check_tax_rate_identity():
    a, g = assumptions(), grid()
    x = allocate_operating(path_with_rates(a, 0.25), g, 15.0, 5.0)
    y = allocate_operating(path_with_rates(a, 0.30), g, 15.0, 5.0)
    assert x.fingerprint != y.fingerprint, 'tax rates missing from the allocation identity'


def check_grid_mismatch_refused():
    al = allocate_scenario(assumptions(), 'base', grid())
    try:
        # same span and coverage, different identity: only the grid binding can refuse it
        aggregate_to_grid(al, grid(accepted_conventions=dict(stub_year_counts_as_vintage_year=True)))
    except IdentityMismatchError:
        return
    raise AssertionError('allocation aggregated on another grid')


def check_invalid_deductions_rejected():
    g = grid(horizon_end_date='2029-01-01')
    al = allocate_scenario(custom(), 'base', g)
    try:
        compute_annual_taxes(al, build_tax_loss(None), {2027: False, 2028: 0.0}, g)
    except TaxInputError:
        return
    raise AssertionError('boolean deduction accepted')


def check_invalid_settings_rejected():
    g = grid(horizon_end_date='2029-01-01')
    al = allocate_scenario(custom(), 'base', g)
    try:
        compute_annual_taxes(al, TaxLossSettings('carryforward', 1.5, None, ((0, 1.0),)),
                             {2027: 0.0, 2028: 0.0}, g)
    except TaxInputError:
        return
    raise AssertionError('invalid settings accepted')


def check_horizon_provision_state():
    g = grid(horizon_end_date='2027-07-01')
    al = allocate_scenario(custom(tax_loss=NOL20), 'base', g)
    pre = al.shareable_components()[0]['pre_financing_taxable_income']
    try:
        y = compute_annual_taxes(al, build_tax_loss(NOL20), {2027: pre - 10.0}, g).years[0]
    except TaxInputError as e:
        raise AssertionError(f'roll-forward rejected: {e}') from None
    assert y.nol_used == 0.0 and y.nol_closing == 20.0, y
    assert close(y.provisional_nol_closing, 15.0), y


def check_release_dates_counted():
    try:
        assess_timing(timing(), grid(ledger_period_months=3))
    except TimingRefusal as e:
        assert any('reporting release' in r for r in e.reasons), e.reasons
        return
    raise AssertionError('45-day release accepted on a quarterly ledger')


def check_resolved_pik_schedule():
    def conv(d):
        d['facilities']['second_lien_tl']['pik_capitalization'] = {}
        d['accepted_conventions'] = [dict(term='/facilities/second_lien_tl/pik_capitalization/rule',
                                          value='schedule', accepted_by='a', reason='x')]
    try:
        assess_timing(timing(edited(timing_document(), conv)), grid())
    except TimingRefusal:
        return
    except TimingValidationError:
        raise AssertionError('accepted PIK rule not resolved') from None
    raise AssertionError('missing PIK schedule fields accepted')


def check_restricted_availability():
    v = risk_example_version()
    try:
        assess_timing(timing(timing_document(v), v), grid())
    except TimingRefusal:
        return
    raise AssertionError('restricted availability treated as representable')


DEFECTS = [
    ('allocation identity omits tax rates', mock.patch.object(
        operating.OperatingAllocation, '_derive', _old_allocation_identity), check_tax_rate_identity),
    ('aggregation ignores the grid binding', mock.patch.object(
        operating.OperatingAllocation, 'verify', lambda self, time_grid=None: self),
     check_grid_mismatch_refused),
    ('deductions normalised before validation', mock.patch.object(
        taxes, 'validate_deductions', _lenient_deductions), check_invalid_deductions_rejected),
    ('tax settings not validated', mock.patch.object(taxes, 'validate_settings', lambda s: s),
     check_invalid_settings_rejected),
    ('provision written into finalized NOL movements', mock.patch.object(
        taxes, '_provision_record', _old_provision), check_horizon_provision_state),
    ('release dates ignored', mock.patch.object(contract_time, '_within', lambda dates, g: ()),
     check_release_dates_counted),
    ('PIK schedule resolved from the raw rule only', mock.patch.object(
        contract_time, 'term_catalogue', _raw_rule_catalogue), check_resolved_pik_schedule),
    ('restricted availability ignored', mock.patch.object(
        contract_time, 'availability_problems', lambda bf: []), check_restricted_availability),
]


class TestReview1PlantedDefects(unittest.TestCase):
    def test_each_defect_detected(self):
        for name, patcher, check in DEFECTS:
            with self.subTest(defect=name):
                check()
                with patcher, self.assertRaises(AssertionError):
                    check()
                check()


class TestOpeningVintageContract(TestTaxValidation):
    """TI-R02b: the public T2 boundary enforces the F1 opening-vintage contract."""

    def test_noncontract_vintages_refused(self):
        bad = {
            'expired (reviewer case)': ((-3, 20.0),),         # -3 + 2 < 1
            'future vintage': ((2, 20.0),),
            'generated year 1': ((1, 20.0),),
            'older than -100': ((-101, 20.0),),
            'duplicate': ((-1, 5.0), (-1, 6.0)),
            'unsorted': ((0, 5.0), (-1, 6.0)),
            'indefinite with extra vintage': None,
        }
        for name, v in bad.items():
            n = 2 if v is not None else None
            v = v if v is not None else ((0, 5.0), (-1, 6.0))
            with self.subTest(name), self.assertRaises(TaxInputError):
                compute_annual_taxes(self.al, TaxLossSettings('carryforward', 0.5, n, v),
                                     self.ok, self.g)
        with self.assertRaises(TaxInputError):               # indefinite, not (0, balance)
            taxes.validate_settings(TaxLossSettings('carryforward', 0.5, None, ((-1, 5.0),)))
        with self.assertRaises(TaxInputError):               # indefinite, no vintage at all
            taxes.validate_settings(TaxLossSettings('carryforward', 0.5, None, ()))
        with self.assertRaises(TaxInputError):               # expiry above 100
            taxes.validate_settings(TaxLossSettings('carryforward', 0.5, 101, ((0, 1.0),)))

    def test_expired_loss_is_not_used_hand_reference(self):
        # Reviewer example: year-1 income 10, tax 0.25, cap 0.5, expired opening loss 20.
        # Using it would give 5 of loss and cash tax 1.25; the contract refuses it instead.
        s = TaxLossSettings('carryforward', 0.5, 2, ((-3, 20.0),))
        with self.assertRaises(TaxInputError):
            compute_annual_taxes(self.al, s, self.ok, self.g)

    def test_valid_oldest_first_control_and_builder_output(self):
        for s in (TaxLossSettings('carryforward', 0.5, 3, ((-2, 4.0), (-1, 6.0), (0, 10.0))),
                  TaxLossSettings('carryforward', 0.5, 2, ((-1, 4.0), (0, 10.0))),
                  TaxLossSettings('carryforward', 0.5, 1, ()),
                  build_tax_loss(NOL20), TaxLossSettings()):
            with self.subTest(s=s):
                self.assertIs(taxes.validate_settings(s), s)
                compute_annual_taxes(self.al, s, self.ok, self.g)
        # builder sorts a shuffled F1 block into the accepted oldest-first order
        blk = {'mode': 'carryforward', 'utilization_cap_pct': 0.5, 'expiry_years': 3,
               'utilization_order': 'oldest_first',
               'opening_vintages': [{'generated_year': 0, 'amount': 1.0},
                                    {'generated_year': -2, 'amount': 2.0}]}
        built = build_tax_loss(blk)
        self.assertEqual(built.opening_vintages, ((-2, 2.0), (0, 1.0)))
        taxes.validate_settings(built)


if __name__ == '__main__':
    unittest.main()
