"""V065 T1: contract timing schema, time_grid block and the fail-closed gate.
Adversarial: unsupported terms, incorrect acknowledgements, inadequate grids and any
accidental execution of deferred mechanics must be refused."""
import copy
import unittest

from credit_engine import forecast
from credit_engine.contracts import (ContractValidationError, ContractVersion, contract_to_financing,
                                     execution_problems)
from credit_engine.contracts.schema import normalize_document
from credit_engine.timing.contract_time import (ContractTiming, TimingAssessment, assess_timing,
                                                require_subannual_execution)
from credit_engine.timing.errors import (SubannualExecutionUnavailable, TimingRefusal,
                                         TimingValidationError)
from credit_engine.timing.time_grid import TimeGrid, combined_economic_fingerprint
from credit_engine.validation import AssumptionError, validate_assumptions
from credit_engine.economics import assumptions_economic_fingerprint

from tests.timing_helpers import (aligned_timing_document, assumptions, base_version, edited,
                                  time_grid_block, timing_document)


def grid(**kw):
    return TimeGrid(time_grid_block(**kw))


def timing(doc=None, version=None):
    v = version or base_version()
    return ContractTiming(doc or timing_document(v), v)


class TestCompleteRepresentationIsNeverExecutable(unittest.TestCase):
    def test_complete_terms_are_representation_only(self):
        a = assess_timing(timing(), grid())
        self.assertEqual(a.status, 'representation_complete')
        self.assertFalse(a.subannual_executable)
        self.assertEqual(a.problems, ())
        self.assertIn('tranche II', a.not_executable_reason)
        self.assertIn('/facilities/second_lien_tl/pik_capitalization/rule', a.deferred_data_only)
        self.assertIn('/facilities/revolver/rate_reset/convention', a.deferred_data_only)

    def test_execution_entry_point_always_refuses(self):
        with self.assertRaises(SubannualExecutionUnavailable):
            require_subannual_execution(timing(), grid())
        with self.assertRaises(SubannualExecutionUnavailable):
            require_subannual_execution()

    def test_assessment_cannot_be_made_executable(self):
        a = assess_timing(timing(), grid())
        with self.assertRaises(AttributeError):
            a.subannual_executable = True
        with self.assertRaises(AttributeError):
            a.status = 'executable'
        self.assertFalse(TimingAssessment.subannual_executable)

    def test_quarterly_grid_adequate_for_quarter_end_terms(self):
        self.assertEqual(assess_timing(timing(aligned_timing_document()),
                                       grid(ledger_period_months=3)).status,
                         'representation_complete')


class TestLegacyIsolation(unittest.TestCase):
    def test_legacy_validator_refuses_timing_document(self):
        with self.assertRaises(ContractValidationError):
            ContractVersion(timing_document())
        with self.assertRaises(ContractValidationError):
            normalize_document(dict(timing_document(), contract_schema_version='V065-CONTRACT-3'))

    def test_base_contract_fingerprints_and_execution_unchanged(self):
        v = base_version()
        before = (v.version_fingerprint, v.terms_fingerprint, v.provenance_fingerprint)
        fin_before = contract_to_financing(v, 7)
        ContractTiming(timing_document(v), v)
        assess_timing(timing(version=v), grid())
        self.assertEqual(before, (v.version_fingerprint, v.terms_fingerprint,
                                  v.provenance_fingerprint))
        self.assertEqual(contract_to_financing(v, 7), fin_before)
        self.assertEqual(execution_problems(v)[0], [])
        self.assertEqual(base_version().version_fingerprint, before[0])

    def test_assumptions_with_time_grid_refused_by_legacy(self):
        a = assumptions()
        a['time_grid'] = time_grid_block()
        with self.assertRaises(AssumptionError) as cm:
            validate_assumptions(a)
        self.assertIn('time_grid', str(cm.exception))
        with self.assertRaises(AssumptionError):
            forecast(a, 'base')

    def test_economic_fingerprint_unchanged_and_combined_is_distinct(self):
        a = assumptions()
        fp = assumptions_economic_fingerprint(a, 'base')
        g = grid()
        self.assertEqual(assumptions_economic_fingerprint(assumptions(), 'base'), fp)
        combined = combined_economic_fingerprint(fp, g)
        self.assertNotEqual(combined, fp)
        self.assertNotEqual(combined, combined_economic_fingerprint(fp, grid(ledger_period_months=3)))

    def test_no_change_request_can_add_timing_terms(self):
        """No implicit migration: a base-contract change cannot introduce timing terms."""
        from credit_engine.contracts import ChangeRequest, ContractChangeError, apply_change
        v = base_version()
        for fld, val in (('day_count', 'ACT/360'), ('maturity_date', '2031-12-31'),
                         ('interest_payment/frequency_months', 3)):
            with self.subTest(field=fld), self.assertRaises((ContractChangeError,
                                                             ContractValidationError)):
                apply_change(v, ChangeRequest(operation='set_facility_term', facility_id='revolver',
                                              field=fld, value=val, reason='attempted migration',
                                              requested_by='test'))
        with self.assertRaises((ContractChangeError, ContractValidationError)):
            apply_change(v, ChangeRequest(operation='replace_structure', reason='x',
                                          requested_by='t',
                                          payload=dict(v.terms, timing=timing_document(v))))


class TestMissingAndConventions(unittest.TestCase):
    def doc_without_day_count(self):
        return edited(timing_document(), lambda d: d['facilities']['revolver'].pop('day_count'))

    def test_missing_term_refused(self):
        with self.assertRaises(TimingRefusal) as cm:
            assess_timing(timing(self.doc_without_day_count()), grid())
        self.assertTrue(any('revolver/day_count' in r for r in cm.exception.reasons))

    def test_accepted_convention_resolves_and_is_disclosed(self):
        doc = self.doc_without_day_count()
        doc['accepted_conventions'] = [dict(term='/facilities/revolver/day_count', value='ACT/360',
                                            accepted_by='analyst A', reason='agreement silent')]
        a = assess_timing(timing(doc), grid())
        self.assertEqual(a.status, 'representation_complete')
        self.assertEqual(len(a.conventions_in_force), 1)
        self.assertIn('accepted analyst convention', a.conventions_in_force[0])
        self.assertNotEqual(timing(doc).fingerprint, timing().fingerprint)

    def test_incorrect_acknowledgements_rejected(self):
        bad = [
            dict(term='/facilities/revolver/day_count', value='ACT/365F', accepted_by='a',
                 reason='override'),                                   # term is stated
            dict(term='/facilities/nope/day_count', value='ACT/360', accepted_by='a', reason='x'),
            dict(term='/calendar/business_day_adjustment', value='unadjusted', accepted_by='a',
                 reason='x'),
            dict(term='/facilities/revolver/day_count', value='ACT/360', accepted_by='',
                 reason='x'),
        ]
        for c in bad:
            with self.subTest(c=c), self.assertRaises(TimingValidationError):
                timing(edited(timing_document(), lambda d: d.update(accepted_conventions=[c])))
        missing = self.doc_without_day_count()
        for value in ('30/360', None, 'ACT/364', 360):
            missing['accepted_conventions'] = [dict(term='/facilities/revolver/day_count',
                                                    value=value, accepted_by='a', reason='x')]
            with self.subTest(value=value), self.assertRaises(TimingValidationError):
                timing(missing)
        dup = self.doc_without_day_count()
        dup['accepted_conventions'] = [dict(term='/facilities/revolver/day_count', value='ACT/360',
                                            accepted_by='a', reason='x')] * 2
        with self.assertRaises(TimingValidationError):
            timing(dup)

    def test_unspecified_30_360_needs_named_variant(self):
        doc = edited(timing_document(),
                     lambda d: d['facilities']['revolver'].update(day_count='30/360'))
        with self.assertRaises(TimingRefusal):
            assess_timing(timing(doc), grid())
        doc['accepted_conventions'] = [dict(term='/facilities/revolver/day_count',
                                            value='30/360_BOND_BASIS', accepted_by='a',
                                            reason='variant confirmed by counsel note')]
        self.assertEqual(assess_timing(timing(doc), grid()).status, 'representation_complete')
        doc['accepted_conventions'][0]['value'] = 'ACT/360'        # not a refinement
        with self.assertRaises(TimingValidationError):
            timing(doc)


class TestUnsupportedTerms(unittest.TestCase):
    def test_business_day_adjustment_refused_or_partial(self):
        doc = edited(timing_document(),
                     lambda d: d['calendar'].update(business_day_adjustment='modified_following'))
        with self.assertRaises(TimingRefusal) as cm:
            assess_timing(timing(doc), grid())
        self.assertIn('business-day', ' '.join(cm.exception.reasons))
        a = assess_timing(timing(doc), grid(), acknowledge_partial_illustration=True)
        self.assertEqual(a.status, 'partial_contract_illustration')
        self.assertFalse(a.subannual_executable)
        self.assertTrue(a.unsupported)

    def test_holiday_calendar_refused(self):
        doc = edited(timing_document(), lambda d: d['calendar'].update(holiday_calendar='TARGET'))
        with self.assertRaises(TimingRefusal):
            assess_timing(timing(doc), grid())

    def test_acknowledgement_must_be_literal_true(self):
        doc = edited(timing_document(), lambda d: d['calendar'].update(holiday_calendar='TARGET'))
        for ack in ('true', 1, 'yes', None):
            with self.subTest(ack=ack), self.assertRaises(TypeError):
                assess_timing(timing(doc), grid(), acknowledge_partial_illustration=ack)

    def test_invalid_documents_cannot_be_acknowledged(self):
        v = base_version()
        cases = [
            lambda d: d.update(base_version_fingerprint='0' * 64),
            lambda d: d.update(contract_id='other'),
            lambda d: d['facilities'].pop('revolver'),
            lambda d: d['facilities'].update(extra=dict()),
            lambda d: d['facilities']['first_lien_tl'].update(fee_payment=d['facilities']['revolver']['fee_payment']),
            lambda d: d['facilities']['revolver'].update(maturity_date='2031-02-30'),
            lambda d: d['facilities']['revolver']['interest_payment'].update(frequency_months=5),
            lambda d: d['facilities']['revolver']['interest_payment'].update(roll='following'),
            lambda d: d['facilities']['revolver']['rate_reset'].update(convention='in_between'),
            lambda d: d.update(event_order=['P1_funding']),
            lambda d: d.update(timing_schema_version='V05-CONTRACT-2'),
            lambda d: d.update(surprise=True),
            lambda d: d['reporting'].update(lag_days=-1),
            lambda d: d.update(pre_history=[dict(metric='ebitda', window_end='2027-01-01',
                                                 months=12, value=10.0)]),
        ]
        for n, fn in enumerate(cases):
            with self.subTest(case=n), self.assertRaises(TimingValidationError):
                ContractTiming(edited(timing_document(v), fn), v)


class TestGridAdequacy(unittest.TestCase):
    def test_monthly_interest_on_quarterly_grid_refused(self):
        def monthly(d):
            d['facilities']['revolver']['interest_payment']['frequency_months'] = 1
            d['facilities']['revolver']['rate_reset']['frequency_months'] = 1
        doc = edited(aligned_timing_document(), monthly)
        self.assertEqual(assess_timing(timing(doc), grid()).status, 'representation_complete')
        with self.assertRaises(TimingRefusal) as cm:
            assess_timing(timing(doc), grid(ledger_period_months=3))
        self.assertIn('finer than the 3-month ledger', ' '.join(cm.exception.reasons))

    def test_mid_quarter_dates_refused_on_quarterly_grid(self):
        def mid(d):
            for f in d['facilities'].values():
                f['maturity_date'] = f['maturity_date'][:5] + '11-15'
                for blk in ('interest_payment', 'fee_payment', 'amortization'):
                    if blk in f:
                        f[blk]['anchor'] = f['maturity_date']
                        f[blk]['roll'] = 'same_day'
                        f[blk]['first_stub'] = 'short'
        doc = edited(timing_document(), mid)
        self.assertEqual(assess_timing(timing(doc), grid()).status, 'representation_complete')
        with self.assertRaises(TimingRefusal) as cm:
            assess_timing(timing(doc), grid(ledger_period_months=3))
        self.assertIn('not on a 3-month ledger boundary', ' '.join(cm.exception.reasons))

    def test_operating_and_reporting_clocks_count(self):
        seasonal = time_grid_block(ledger_period_months=3, operating=dict(seasonality=dict(
            revenue=dict(granularity='monthly', weights=[1 / 12] * 12))))
        with self.assertRaises(TimingRefusal):
            assess_timing(timing(), TimeGrid(seasonal))
        doc = edited(aligned_timing_document(),
                     lambda d: d['reporting'].update(measurement_frequency_months=1))
        with self.assertRaises(TimingRefusal) as cm:
            assess_timing(timing(doc), grid(ledger_period_months=3))
        self.assertIn('reporting measurement', ' '.join(cm.exception.reasons))

    def test_reset_and_fee_clocks_count(self):
        for blk in ('rate_reset', 'fee_payment'):
            doc = edited(aligned_timing_document(),
                         lambda d: d['facilities']['revolver'][blk].update(frequency_months=1))
            with self.subTest(blk=blk), self.assertRaises(TimingRefusal) as cm:
                assess_timing(timing(doc), grid(ledger_period_months=3))
            self.assertIn('finer than the 3-month ledger', ' '.join(cm.exception.reasons))

    def test_undeclared_stub_and_funding_mismatch_refused(self):
        doc = edited(timing_document(), lambda d: d['facilities']['revolver']['interest_payment']
                     .update(anchor='2027-02-15', roll='same_day'))
        with self.assertRaises(TimingRefusal) as cm:
            assess_timing(timing(doc), grid())
        self.assertIn('schedule cannot be generated', ' '.join(cm.exception.reasons))
        late = edited(timing_document(),
                      lambda d: d['facilities']['revolver'].update(funding_date='2027-02-01'))
        with self.assertRaises(TimingRefusal):
            assess_timing(timing(late), grid())

    def test_legacy_mapping_notes_are_informational(self):
        doc = edited(timing_document(),
                     lambda d: d['facilities']['second_lien_tl'].update(maturity_date='2034-06-30'))
        a = assess_timing(timing(doc), grid(horizon_end_date='2035-01-01'))
        self.assertEqual(a.status, 'representation_complete')
        self.assertTrue(any('second_lien_tl' in n for n in a.legacy_mapping_notes))


class TestTimeGridBlock(unittest.TestCase):
    def test_valid(self):
        g = grid()
        self.assertEqual(g.owned_fiscal_years(), list(range(2027, 2034)))
        self.assertEqual(TimeGrid(time_grid_block()).fingerprint, g.fingerprint)
        with self.assertRaises(AttributeError):
            g.fingerprint = 'x'

    def test_invalid_blocks(self):
        cases = [
            dict(accrual_convention='through_payment_date'),
            dict(tax_payment_timing='installments'),
            dict(tax_payment_timing='quarterly'),
            dict(ledger_period_months=2),
            dict(ledger_period_months=True),
            dict(fiscal_year_end_month=0),
            dict(closing_date='2027-02-30'),
            dict(horizon_end_date='2026-12-31'),
            dict(time_grid_schema_version='V1'),
            dict(business_day_calendar='NY'),
            dict(accepted_conventions=dict(stub_year_counts_as_vintage_year='yes')),
            dict(accepted_conventions=dict(something_else=True)),
            dict(history=[dict(metric='ebitda', start='2026-01-01', end='2027-02-01', value=1.0,
                               availability_date='2027-02-01')]),          # crosses closing
            dict(history=[dict(metric='ebitda', start='2026-01-01', end='2026-07-01', value=1.0,
                               availability_date='2026-08-01'),
                          dict(metric='ebitda', start='2026-06-01', end='2026-09-01', value=1.0,
                               availability_date='2026-10-01')]),          # overlap
            dict(history_fallbacks=[dict(metric='ebitda', window_end='2027-04-01', months=12,
                                         value=1.0, label='x', accepted=False,
                                         kind='analyst_fallback')]),
            dict(operating=dict(seasonality=dict(revenue=dict(granularity='monthly',
                                                              weights=[0.1] * 12)))),
            dict(operating=dict(seasonality=dict(ebitda=dict(granularity='monthly',
                                                             weights=[1 / 12] * 12)))),
        ]
        for n, kw in enumerate(cases):
            with self.subTest(case=n, kw=kw), self.assertRaises(TimingValidationError):
                TimeGrid(time_grid_block(**kw))

    def test_instalment_refusal_message(self):
        with self.assertRaises(TimingValidationError) as cm:
            TimeGrid(time_grid_block(tax_payment_timing='installments'))
        self.assertIn('instalment', str(cm.exception))

    def test_block_is_not_mutated(self):
        b = time_grid_block()
        snap = copy.deepcopy(b)
        TimeGrid(b)
        self.assertEqual(b, snap)


if __name__ == '__main__':
    unittest.main()
