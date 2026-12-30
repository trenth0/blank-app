"""OID and upfront fees (decision FEE-1), on synthetic hand cases.

FX-1 (docs/aasc_phase2/12_LENDER_ECONOMICS.md): one-year loan of 100 at 9%. With a 2% OID the
lender puts in 98 and receives 109: IRR = 109 / 98 - 1 = 11.2245%, against a 9% rate.
"""
import copy
import datetime as _dt
import json
import math
import unittest
from pathlib import Path

from credit_engine import (AssumptionError, build_company, build_financing, forecast,
                           load_assumptions, reconciliation_errors, validate_financing)
from credit_engine.aasc.contractual.lender import irr, lender_ledger, npv
from credit_engine.closing import closing_charges, starting_cash
from credit_engine.contracts import ContractVersion, contract_to_financing
from credit_engine.contracts.adapter import financing_to_contract
from credit_engine.contracts.changes import ChangeRequest, apply_change
from credit_engine.risk.outcomes import extract_outcome
from credit_engine.timing.returns import dated_irr

ROOT = Path(__file__).resolve().parents[1]


def one_loan(**terms):
    """100 loan, one year, 9% all in, comfortably covered and refinanced at maturity."""
    a = load_assumptions(ROOT / 'assumptions.json')
    a['forecast_years'] = 1
    s = a['scenarios']['base']
    s['operating'] = dict(revenue_growth=0.0, ebitda_margin=0.40, maintenance_capex_pct=0.0,
                          growth_capex_pct=0.0, working_capital_pct_incremental_revenue=0.0,
                          cash_tax_rate=0.0, tax_da_pct=0.0)
    s['market']['reference_rate'] = 0.04
    a['scenarios'] = dict(base=s)
    loan = dict(id='loan', type='term_loan', opening_principal=100.0, cash_spread=0.05,
                maturity_year=1, repayment_priority=1, recovery_priority=1, lender_share=0.5,
                sweep_eligible=False)
    paid = terms.pop('closing_costs_paid_from', None)
    loan.update(terms)
    a['financing'] = dict(cash_sweep=dict(method='none'), facilities=[loan])
    if paid:
        a['financing']['closing_costs_paid_from'] = paid
    return a


def ledger(a, years=1):
    r = forecast(a, 'base')
    return r, lender_ledger(r, extract_outcome('P1', r, years), years, 'book_value_at_horizon')


class HandCases(unittest.TestCase):
    def test_oid_raises_the_yield_above_the_rate(self):
        _, par = ledger(one_loan())
        self.assertAlmostEqual(par['irr']['irr'], 0.09, places=12)
        r, led = ledger(one_loan(oid_pct=0.02))
        self.assertEqual(led['flows'], [-49.0, 54.5])             # half of -98 and 109
        self.assertAlmostEqual(led['irr']['irr'], 109 / 98 - 1, places=12)
        self.assertAlmostEqual(led['gross_multiple']['receipts_to_horizon'], 109 / 98, places=12)
        self.assertEqual(r.rows[-1]['status'], 'performing')

    def test_a_fee_and_an_oid_of_the_same_size_give_the_lender_the_same_return(self):
        _, a = ledger(one_loan(oid_pct=0.02))
        _, b = ledger(one_loan(upfront_fee_pct=0.02))
        self.assertEqual(a['flows'], b['flows'])
        _, c = ledger(one_loan(oid_pct=0.01, upfront_fee_pct=0.01))
        self.assertAlmostEqual(c['irr']['irr'], a['irr']['irr'], places=12)

    def test_the_borrower_owes_full_principal_and_pays_from_cash(self):
        par, _ = ledger(one_loan())
        r, _ = ledger(one_loan(oid_pct=0.02, upfront_fee_pct=0.01))
        self.assertEqual(r.rows[0]['cash_interest'], par.rows[0]['cash_interest'])   # on 100
        self.assertEqual(r.rows[0]['opening_debt'], 100.0)
        self.assertAlmostEqual(r.rows[0]['opening_cash'], par.rows[0]['opening_cash'] - 3.0)
        self.assertAlmostEqual(r.rows[0]['cash'], par.rows[0]['cash'] - 3.0)

    def test_sources_and_uses_leaves_the_borrower_unchanged(self):
        par, _ = ledger(one_loan())
        r, led = ledger(one_loan(oid_pct=0.02, closing_costs_paid_from='sources_and_uses'))
        self.assertEqual(r.rows, par.rows)
        self.assertAlmostEqual(led['irr']['irr'], 109 / 98 - 1, places=12)

    def test_npv_at_the_coupon_equals_the_discount(self):
        _, led = ledger(one_loan(oid_pct=0.02))
        self.assertAlmostEqual(npv(led['flows'], 0.09), 1.0, places=12)       # half of 2.0
        self.assertAlmostEqual(irr(led['flows'])['irr'], led['irr']['irr'], places=15)

    def test_revolver_fee_is_on_the_commitment(self):
        a = load_assumptions(ROOT / 'assumptions.json')
        a['financing']['facilities'][0].update(upfront_fee_pct=0.01)
        s = build_financing(a['financing'], a['forecast_years'])
        self.assertEqual(closing_charges(s), {'revolver': dict(oid=0.0, upfront_fee=0.25)})


class Behaviour(unittest.TestCase):
    def setUp(self):
        self.a = load_assumptions(ROOT / 'assumptions.json')

    def test_no_fee_terms_changes_nothing(self):
        for name in self.a['scenarios']:
            base = forecast(self.a, name)
            b = copy.deepcopy(self.a)
            for f in b['financing']['facilities']:
                f['upfront_fee_pct'] = 0.0
                if f['type'] == 'term_loan':
                    f['oid_pct'] = 0.0
            b['financing']['closing_costs_paid_from'] = 'opening_cash'
            again = forecast(b, name)
            self.assertEqual((base.rows, base.facility_rows), (again.rows, again.facility_rows))
            self.assertEqual(again.closing, {})

    def test_every_scenario_reconciles_with_fees(self):
        self.a['financing']['facilities'][1].update(oid_pct=0.02)
        self.a['financing']['facilities'][2].update(oid_pct=0.03, upfront_fee_pct=0.005)
        s = build_financing(self.a['financing'], self.a['forecast_years'])
        for name in self.a['scenarios']:
            r = forecast(self.a, name)
            self.assertEqual(reconciliation_errors(r, build_company(self.a), s), [])
            self.assertAlmostEqual(r.rows[0]['opening_cash'], 15.0 - 4.0 - 1.75)

    def test_reconciliation_catches_a_lost_fee(self):
        self.a['financing']['facilities'][1].update(oid_pct=0.02)
        r = forecast(self.a, 'base')
        r.closing.clear()
        s = build_financing(self.a['financing'], self.a['forecast_years'])
        self.assertTrue(any('OID' in e for e in
                            reconciliation_errors(r, build_company(self.a), s)))

    def test_refusals(self):
        def bad(i, **kw):
            fin = copy.deepcopy(self.a['financing'])
            fin['facilities'][i].update(kw)
            with self.assertRaises(AssumptionError):
                validate_financing(fin, self.a['forecast_years'])
        bad(0, oid_pct=0.01)                                 # OID on a revolver
        bad(1, oid_pct=1.0)
        bad(1, oid_pct=-0.01)
        bad(1, oid_pct=0.6, upfront_fee_pct=0.5)
        s = build_financing(dict(self.a['financing'], facilities=[
            dict(self.a['financing']['facilities'][1], oid_pct=0.10)]), 7)
        with self.assertRaises(ValueError):
            starting_cash(15.0, s)                           # 20 of OID, 15 of cash

    def test_contract_round_trip_and_fingerprints(self):
        plain = financing_to_contract(self.a['financing'], 'c', 7)
        fin = copy.deepcopy(self.a['financing'])
        fin['facilities'][1].update(oid_pct=0.02, upfront_fee_pct=0.01)
        fin['closing_costs_paid_from'] = 'sources_and_uses'
        v = financing_to_contract(fin, 'c', 7)
        out = contract_to_financing(v, 7)
        self.assertEqual((out['facilities'][1]['oid_pct'], out['facilities'][1]['upfront_fee_pct'],
                          out['closing_costs_paid_from']), (0.02, 0.01, 'sources_and_uses'))
        self.assertNotIn('oid_pct', json.dumps(plain.document()))
        self.assertNotIn('closing_costs', json.dumps(plain.document()))
        ContractVersion(json.loads(json.dumps(v.document())))

    def test_editing_fees_is_a_tracked_change_with_nothing_left_open(self):
        plain = financing_to_contract(self.a['financing'], 'c', 7)
        for field in ('fees/oid_pct', 'fees/origination_fee_pct'):
            res = apply_change(plain, ChangeRequest(
                operation='set_facility_term', facility_id='first_lien_tl', field=field,
                value=0.02, reason='test', requested_by='t'))
            self.assertEqual(res.after.open_dependencies, plain.open_dependencies)
            fac = contract_to_financing(res.after, 7)['facilities'][1]
            self.assertEqual(fac.get('oid_pct', 0) + fac.get('upfront_fee_pct', 0), 0.02)

    def test_longer_life_spreads_the_discount(self):
        """The same 2% OID is worth less per year on a longer loan."""
        gains = []
        for n in (1, 3):
            pays = [-98.0] + [9.0] * (n - 1) + [109.0]
            gains.append(irr(pays)['irr'] - 0.09)
        self.assertGreater(gains[0], gains[1])
        self.assertTrue(all(math.isfinite(x) and x > 0 for x in gains))


class DatedReturns(unittest.TestCase):
    D = [_dt.date(2027, 1, 1), _dt.date(2028, 1, 1), _dt.date(2028, 12, 31)]     # 365-day years

    def test_dated_irr_equals_the_annual_irr(self):
        flows = [(self.D[0], -100.0), (self.D[0], 2.0), (self.D[1], 9.0), (self.D[2], 109.0)]
        self.assertAlmostEqual(dated_irr(flows)['irr'], irr([-98.0, 9.0, 109.0])['irr'], places=10)

    def test_statuses(self):
        a, b, c = self.D
        self.assertEqual(dated_irr([(a, -5.0)]), dict(status='complete_loss', irr=-1.0))
        self.assertEqual(dated_irr([])['status'], 'no_position')
        self.assertEqual(dated_irr([(a, 1.0), (b, 2.0)])['status'], 'undefined')
        self.assertEqual(dated_irr([(a, -100.0), (b, 230.0), (c, -132.0)])['status'], 'undefined')
        self.assertEqual(dated_irr([(a, -100.0), (b, 50.0)])['status'], 'unique')
        self.assertAlmostEqual(dated_irr([(a, -100.0), (b, 50.0)])['irr'], -0.5, places=9)

    def test_oid_raises_the_deal_b_return_in_the_workspace(self):
        from workspace import service
        from workspace.state import WorkspaceSession
        s = WorkspaceSession()
        s.settings['path_count'] = 6
        s.deal_b = copy.deepcopy(s.deal_a)
        s.deal_b['facilities'][1]['oid_pct'] = 0.02
        s.deal_b['structure']['closing_costs_paid_from'] = 'sources_and_uses'
        _, run = s.execute()
        ret = service.lender_returns(run)
        pairs = list(zip(ret['deal_a']['paths'], ret['deal_b']['paths']))
        self.assertEqual(len(pairs), 6)
        for a, b in pairs:                       # same borrower, same paths: only the price moved
            self.assertEqual(a['defaulted'], b['defaulted'])
            self.assertAlmostEqual(a['funded'] - b['funded'], 0.4, places=9)      # 2% of our 20
            self.assertAlmostEqual(a['received'], b['received'], places=9)
            self.assertGreater(b['irr'], a['irr'])

    def test_deal_b_fees_are_typed_attributable_changes(self):
        from workspace.state import WorkspaceSession
        s = WorkspaceSession()
        s.settings['path_count'] = 2
        s.deal_b = copy.deepcopy(s.deal_a)
        s.deal_b['facilities'][1].update(oid_pct=0.02, upfront_fee_pct=0.01)
        p = s.prepare()
        self.assertTrue(p.ready)
        self.assertEqual({g.id for g in p.alt['groups']},
                         {'first_lien_tl.fees.oid_pct', 'first_lien_tl.fees.origination_fee_pct'})
        self.assertEqual(p.alt['open_dependencies'], [])


class DocumentTerms(unittest.TestCase):
    def test_oid_is_read_as_a_discount_or_an_issue_price(self):
        from workspace.extraction.offline import _oid
        for text, want in (('2.00%', 0.02), ('98.00% of par', 0.02), ('98.0', 0.02), ('Par', 0.0),
                           ('None', 0.0)):
            self.assertEqual(_oid(text)[0][1], want, text)
        for text, state in (('1% - 2%', 'ambiguous'), ('101%', 'unsupported'),
                            ('to be agreed', 'ambiguous')):
            self.assertEqual((_oid(text)[0][1], _oid(text)[0][2]), (None, state), text)

    def test_a_stated_term_is_cited_confirmed_and_mapped_and_never_ignored(self):
        from workspace.extraction import mapping, offline
        from workspace.extraction.documents import from_pasted_text
        text = (ROOT / 'examples' / 'deal_sheets' / 'deal_sheet_A.txt').read_text()
        text = text.replace('Amortization: 1.00%', 'Original Issue Discount: 2.00%\n'
                            'Upfront Fee: 1% to 2%\nAmortization: 1.00%', 1)
        props = offline.extract(from_pasted_text(text, 'a.txt'))
        mapping.confirm_unambiguous(props, 'analyst')
        oid = next(p for p in props if p['field'] == 'oid_pct')
        self.assertEqual((oid['value'], oid['facility']), (0.02, 'first_lien_tl'))
        self.assertIn('Original Issue Discount', oid['original_text'])
        left = mapping.unconfirmed_optional(props)               # the fee range is not a value
        self.assertEqual([x['field'] for x in left], ['upfront_fee_pct'])
        fee = next(p for p in props if p['field'] == 'upfront_fee_pct')
        mapping.supply(fee, 0.015, 'analyst', 'middle of the range')
        self.assertEqual(mapping.unconfirmed_optional(props), [])
        deal, _ = mapping.to_deal(props, 'deal_a', 'A', 'doc')
        loan = next(f for f in deal['facilities'] if f['id'] == 'first_lien_tl')
        self.assertEqual((loan['oid_pct'], loan['upfront_fee_pct']), (0.02, 0.015))


if __name__ == '__main__':
    unittest.main()
