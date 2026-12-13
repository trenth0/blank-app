"""V0.5.3 / F2 in the contract layer: schema V05-CONTRACT-2.

limit_schedule and metric_draw_stop are executable; V042-CONTRACT-1 documents
are unchanged; everything outside the approved F2 scope is refused.
"""
import copy
import unittest

from credit_engine import forecast
from credit_engine.contracts import ContractVersion
from credit_engine.contracts.adapter import (UnsupportedContractError, contract_to_financing,
                                             financing_to_contract, forecast_contract)
from credit_engine.contracts.schema import ContractValidationError
from tests.helpers import revolver, term_loan, v3

LIMIT = dict(type='limit_schedule', limit=[6.0, 30.0], deficiency_treatment='no_new_draws_only')
STOP = dict(type='draw_stop', condition=dict(metric='gross_leverage', operator='>', threshold=4.0),
            observation='prior_year_end', first_year={'treatment': 'opening_value', 'value': 3.0},
            undefined_metric_treatment='block_new_draws')


def borrower(availability_a=None, availability_b=None):
    a_kw = {} if availability_a is None else {'availability': availability_a}
    b_kw = {} if availability_b is None else {'availability': availability_b}
    return v3(years=2, facilities=[term_loan(), revolver('rcf_a', commitment=40.0, **a_kw),
                                   revolver('rcf_b', **b_kw)],
              company=dict(opening_cash=10.0),
              operating=dict(ebitda_margin=[-0.2, 0.2]))


def contract_doc(a):
    return financing_to_contract(a['financing'], 'avail-001', a['forecast_years']).document()


def set_availability(doc, fid, block):
    d = copy.deepcopy(doc)
    next(f for f in d['terms']['facilities'] if f['id'] == fid)['borrowing_availability'] = block
    return d


class TestSchemaVersions(unittest.TestCase):
    def test_unrestricted_financing_stays_v1(self):
        doc = contract_doc(borrower())
        self.assertEqual(doc['contract_schema_version'], 'V042-CONTRACT-1')
        self.assertNotIn('limit', str(doc['terms']))

    def test_restricted_financing_becomes_v2_and_round_trips(self):
        a = borrower(LIMIT, STOP)
        c = financing_to_contract(a['financing'], 'avail-001', 2)
        self.assertEqual(c.document()['contract_schema_version'], 'V05-CONTRACT-2')
        fac = {f['id']: f for f in c.terms['facilities']}
        self.assertEqual(fac['rcf_a']['borrowing_availability']['type'], 'limit_schedule')
        self.assertEqual(fac['rcf_b']['borrowing_availability']['type'], 'metric_draw_stop')
        back = contract_to_financing(c, 2)
        by_id = {f['id']: f for f in back['facilities']}
        self.assertEqual(by_id['rcf_a']['availability'], LIMIT)
        self.assertEqual(by_id['rcf_b']['availability'], STOP)
        self.assertNotIn('availability', by_id['tl'])

    def test_new_types_need_v2(self):
        doc = set_availability(contract_doc(borrower()), 'rcf_a',
                               dict(type='limit_schedule', limit=5.0,
                                    deficiency_treatment='no_new_draws_only'))
        with self.assertRaises(ContractValidationError) as ctx:
            ContractVersion(doc)
        self.assertIn('requires contract_schema_version "V05-CONTRACT-2"', str(ctx.exception))
        doc['contract_schema_version'] = 'V05-CONTRACT-2'
        self.assertEqual(ContractVersion(doc).unsupported_terms(), [])

    def test_unknown_schema_version_rejected(self):
        doc = contract_doc(borrower())
        doc['contract_schema_version'] = 'V09-CONTRACT-9'
        self.assertRaises(ContractValidationError, ContractVersion, doc)


class TestExecution(unittest.TestCase):
    def test_contract_equals_engine(self):
        a = borrower(LIMIT, STOP)
        c = financing_to_contract(a['financing'], 'avail-001', 2)
        via_contract, trace = forecast_contract(a, 'test', c)
        direct = forecast(a, 'test')
        self.assertEqual(via_contract.rows, direct.rows)
        self.assertEqual(via_contract.facility_rows, direct.facility_rows)
        self.assertEqual(trace['contract_schema_version'], 'V05-CONTRACT-2')
        self.assertEqual(trace['evaluation_scope'], 'all_contract_terms_executed')

    def test_restriction_changes_results(self):
        # Year 1: EBITDA -20, cash 10 - 25 = -15, need 25. rcf_a limited to 6 in
        # year 1, so rcf_b draws 19; without the limit rcf_a draws all 25.
        full = forecast(borrower(), 'test')
        limited, _ = forecast_contract(borrower(LIMIT), 'test', financing_to_contract(
            borrower(LIMIT)['financing'], 'avail-001', 2))
        draw = lambda r, fid: next(f['draw'] for f in r.facility_rows  # noqa: E731
                                   if f['facility_id'] == fid and f['year'] == 1)
        self.assertEqual((draw(full, 'rcf_a'), draw(full, 'rcf_b')), (25.0, 0.0))
        self.assertEqual((draw(limited, 'rcf_a'), draw(limited, 'rcf_b')), (6.0, 19.0))


class TestRefused(unittest.TestCase):
    def assertRefused(self, doc, fragment):
        c = ContractVersion(doc)
        with self.assertRaises(UnsupportedContractError) as ctx:
            contract_to_financing(c, 2)
        self.assertIn(fragment, str(ctx.exception))

    def v2(self, fid, block, **replacement):
        doc = set_availability(contract_doc(borrower()), fid, block)
        doc['contract_schema_version'] = 'V05-CONTRACT-2'
        if replacement:
            next(f for f in doc['terms']['facilities']
                 if f['id'] == fid)['replacement'].update(replacement)
        return doc

    def test_unsupported_variants(self):
        for treatment in ('mandatory_prepayment', 'not_specified'):
            with self.subTest(treatment=treatment):
                self.assertRefused(self.v2('rcf_a', dict(type='limit_schedule', limit=5.0,
                                                         deficiency_treatment=treatment)),
                                   f'deficiency treatment {treatment} is not supported')
        stop = dict(type='metric_draw_stop',
                    condition=dict(metric='minimum_liquidity', operator='<', threshold=5.0),
                    observation='prior_year_end', first_year={'treatment': 'permit_new_draws'},
                    undefined_metric_treatment='block_new_draws')
        self.assertRefused(self.v2('rcf_a', stop), 'minimum_liquidity is not supported')
        self.assertRefused(self.v2('rcf_a', dict(type='limit_schedule', limit=5.0,
                                                 deficiency_treatment='no_new_draws_only'),
                                   renew=True), 'renewal of a revolver with restricted')
        self.assertRefused(self.v2('rcf_a', dict(type='borrowing_base', advance_rate=0.8,
                                                 base_metric='eligible_receivables')),
                           'outside the approved F2 scope')

    def test_invalid_shapes(self):
        base = dict(type='metric_draw_stop',
                    condition=dict(metric='gross_leverage', operator='>', threshold=4.0),
                    observation='prior_year_end', first_year={'treatment': 'opening_value'},
                    undefined_metric_treatment='block_new_draws')
        cases = [
            (base, 'opening_value needs "value"'),
            ({**base, 'first_year': {'treatment': 'permit_new_draws', 'value': 1.0}},
             'applies only to opening_value'),
            ({**base, 'observation': 'current_year_end'}, 'observation'),
            ({**base, 'first_year': {'treatment': 'permit_new_draws'}, 'undefined_metric_treatment': None},
             'undefined_metric_treatment'),
            ({**base, 'first_year': {'treatment': 'permit_new_draws'}, 'extra': 1}, 'not allowed'),
            (dict(type='limit_schedule', limit=[], deficiency_treatment='no_new_draws_only'),
             'empty list'),
            (dict(type='limit_schedule', limit=-1.0, deficiency_treatment='no_new_draws_only'),
             'limit'),
        ]
        for block, fragment in cases:
            with self.subTest(fragment=fragment):
                with self.assertRaises(ContractValidationError) as ctx:
                    ContractVersion(self.v2('rcf_a', block))
                self.assertIn(fragment, str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
