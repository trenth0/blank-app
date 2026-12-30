"""Default remedies (decision RMD-1) on hand-calculated synthetic cases, in both engines."""
import copy
import datetime as _dt
import json
import unittest
from pathlib import Path

from credit_engine import (AssumptionError, build_company, build_financing, forecast,
                           load_assumptions, reconciliation_errors, validate_financing)
from credit_engine.contracts import ContractVersion, contract_to_financing
from credit_engine.contracts.adapter import financing_to_contract
from credit_engine.contracts.changes import ChangeRequest, apply_change
from credit_engine.remedies import new_usage, normalized, problems, shortfall_plan, use

ROOT = Path(__file__).resolve().parents[1]
ALL = dict(payment_grace=dict(days=30),
           pik_toggle=dict(max_months=12, premium=0.01, max_leverage=None),
           principal_deferral=dict(max_months=12, fee_pct=0.02, max_leverage=20.0),
           equity_cure=dict(max_uses=1, max_amount=10.0, max_leverage=20.0),
           maturity_extension=dict(max_uses=1, years=1, fee_pct=0.01, margin=0.02,
                                   max_leverage=20.0))


def annual(remedies=None, ebitda=8.0, years=2, maturity=5, amortization=0.0, refinance=True,
           cash=0.0, share=1.0):
    """100 of debt at 9% cash interest, no tax, no capex: cash flow is EBITDA minus debt service."""
    a = load_assumptions(ROOT / 'assumptions.json')
    a['forecast_years'] = years
    a['company'].update(opening_revenue=100.0, opening_cash=cash, minimum_cash=0.0)
    s = a['scenarios']['base']
    s['operating'].update(revenue_growth=0.0, ebitda_margin=ebitda / 100, maintenance_capex_pct=0.0,
                          growth_capex_pct=0.0, working_capital_pct_incremental_revenue=0.0,
                          cash_tax_rate=0.0, tax_da_pct=0.0, growth_capex_reduction_pct=0.0,
                          other_operating_cash_costs=0.0)
    s['market']['reference_rate'] = 0.04
    s['market']['refinancing'].update(available=refinance)
    a['scenarios'] = dict(base=s)
    f = dict(id='loan', type='term_loan', opening_principal=100.0, cash_spread=0.05,
             maturity_year=maturity, repayment_priority=1, recovery_priority=1, lender_share=share,
             sweep_eligible=False, amortization_pct=amortization)
    a['financing'] = dict(cash_sweep=dict(method='none', pct=0.0), facilities=[f])
    if remedies:
        a['financing']['default_remedies'] = copy.deepcopy(remedies)
    r = forecast(a, 'base')
    return a, r, reconciliation_errors(r, build_company(a), build_financing(a['financing'], years))


def pick(*kinds, **over):
    return {k: dict(ALL[k], **over.get(k, {})) for k in kinds}


class Plan(unittest.TestCase):
    """The rule itself, without an engine."""
    LOANS = dict(senior=(6.0, 1, 3), junior=(2.0, 2, 3))

    def plan(self, remedies, need, usage=None, scheduled=None, debt=100.0, ebitda=10.0, deficit=0.0):
        return shortfall_plan(normalized(remedies), usage or new_usage(), need, self.LOANS,
                              scheduled or {}, debt, ebitda, deficit)

    def test_only_the_amount_needed_and_junior_first(self):
        p = self.plan(pick('pik_toggle'), 3.0)
        self.assertTrue(p['covered'])
        self.assertEqual(p['pik'], dict(junior=2.0, senior=1.0))
        self.assertEqual(p['pik_months'], 3)

    def test_all_or_nothing(self):
        p = self.plan(pick('pik_toggle'), 9.0)                    # only 8 of interest exists
        self.assertFalse(p['covered'])
        self.assertEqual((p['pik'], p['equity']), ({}, 0.0))
        self.assertIn('1.00 would remain unpaid', p['reasons'][-1])

    def test_remedies_combine_in_order(self):
        p = self.plan(pick('pik_toggle', 'principal_deferral', 'equity_cure'), 10.0,
                      scheduled=dict(senior=(1.0, 1, 3)))
        self.assertTrue(p['covered'])
        self.assertAlmostEqual(sum(p['pik'].values()), 8.0)
        self.assertEqual(p['deferred'], dict(senior=1.0))
        self.assertAlmostEqual(p['equity'], 1.0)

    def test_limits_and_conditions_are_enforced(self):
        used = dict(new_usage(), pik_months=12, cures=1)
        self.assertIn('12 months is used up', self.plan(pick('pik_toggle'), 1.0, used)['reasons'][0])
        self.assertIn('uses are spent', self.plan(pick('equity_cure'), 1.0, used)['reasons'][0])
        self.assertIn('above the 10.00 limit', self.plan(pick('equity_cure'), 11.0)['reasons'][0])
        self.assertIn('25.00x is above the 20.00x',
                      self.plan(pick('equity_cure'), 1.0, ebitda=4.0)['reasons'][0])
        self.assertIn('no EBITDA is known',
                      self.plan(pick('equity_cure'), 1.0, ebitda=None)['reasons'][0])
        self.assertIn('not positive', self.plan(pick('equity_cure'), 1.0, ebitda=-1.0)['reasons'][0])
        # a contractual right without a condition does not need EBITDA
        self.assertTrue(self.plan(pick('pik_toggle'), 1.0, ebitda=None)['covered'])

    def test_a_sponsor_also_fills_negative_cash(self):
        self.assertAlmostEqual(self.plan(pick('equity_cure'), 3.0, deficit=2.0)['equity'], 5.0)

    def test_use_counts_months_and_cures(self):
        usage = new_usage()
        use(usage, self.plan(pick('pik_toggle', 'equity_cure'), 9.0))
        self.assertEqual((usage['pik_months'], usage['cures']), (3, 1))


class AnnualEngine(unittest.TestCase):
    def test_without_remedies_a_missed_payment_is_a_default(self):
        _, r, errors = annual()                                    # 8 of cash, 9 of interest
        self.assertEqual(errors, [])
        self.assertEqual(r.rows[0]['status'], 'payment_default')
        self.assertNotIn('remedy_log', r.rows[0])                  # rows are as before

    def test_pik_toggle_by_hand(self):
        _, r, errors = annual(pick('pik_toggle'))
        self.assertEqual(errors, [])
        y1, y2 = r.rows
        # 1 of 9 interest is paid in kind; premium = 1/9 of the loan x 1%
        self.assertEqual(y1['status'], 'performing')
        self.assertAlmostEqual(y1['cash_interest'], 8.0)
        self.assertAlmostEqual(y1['interest_paid_in_kind'], 1.0)
        self.assertAlmostEqual(y1['debt'], 100 + 1 + 100 / 9 * 0.01)
        self.assertEqual(y2['status'], 'payment_default')           # the 12 months are used up
        self.assertIn('12 months is used up', y2['remedy_log'])

    def test_principal_deferral_by_hand(self):
        _, r, errors = annual(pick('principal_deferral'), ebitda=12.0, amortization=0.05)
        self.assertEqual(errors, [])
        y1 = r.rows[0]                              # 12 pays 9 interest and 3 of 5 principal
        self.assertAlmostEqual(y1['principal_deferred'], 2.0)
        self.assertAlmostEqual(y1['amortization_paid'], 3.0)
        self.assertAlmostEqual(y1['debt'], 100 - 3 + 2 * 0.02)
        self.assertEqual(y1['status'], 'performing')

    def test_equity_cure_by_hand(self):
        _, r, errors = annual(pick('equity_cure'))
        self.assertEqual(errors, [])
        self.assertAlmostEqual(r.rows[0]['equity_contribution'], 1.0)
        self.assertAlmostEqual(r.rows[0]['debt'], 100.0)
        self.assertEqual(r.rows[0]['cash'], 0.0)
        self.assertEqual(r.rows[1]['status'], 'payment_default')     # one use only

    def test_a_sponsor_does_not_support_above_the_leverage_condition(self):
        _, r, _ = annual(pick('equity_cure', equity_cure=dict(max_leverage=10.0)))   # 12.5x
        self.assertEqual(r.rows[0]['status'], 'payment_default')
        self.assertIn('12.50x is above the 10.00x', r.rows[0]['remedy_log'])

    def test_maturity_extension_by_hand(self):
        _, base, _ = annual(ebitda=12.0, maturity=1, refinance=False)
        self.assertEqual(base.rows[0]['status'], 'maturity_default')
        _, r, errors = annual(pick('maturity_extension'), ebitda=13.0, maturity=1, refinance=False)
        self.assertEqual(errors, [])
        y1, y2 = r.rows
        self.assertEqual(y1['status'], 'performing')
        self.assertAlmostEqual(y1['maturity_extended'], 100.0)
        self.assertAlmostEqual(y1['debt'], 101.0)                    # 1% fee added to principal
        self.assertAlmostEqual(y2['cash_interest'], 101 * 0.11)      # 9% + 2% step-up
        self.assertEqual(y2['status'], 'maturity_default')           # one extension only
        self.assertIn('extensions are spent', y2['remedy_log'])

    def test_grace_gives_no_credit_in_the_annual_engine(self):
        _, r, _ = annual(pick('payment_grace'))
        self.assertEqual(r.rows[0]['status'], 'payment_default')

    def test_configured_but_unused_remedies_change_no_number(self):
        _, a, _ = annual(ebitda=20.0)
        _, b, _ = annual(ALL, ebitda=20.0)
        for x, y in zip(a.rows, b.rows):
            self.assertEqual({k: y[k] for k in x}, x)


class DatedEngine(unittest.TestCase):
    @staticmethod
    def run_pair(remedies, paths=60, **settings):
        from workspace.state import WorkspaceSession
        s = WorkspaceSession()
        s.settings.update(path_count=paths, bootstrap_resamples=200)
        s.deal_b = copy.deepcopy(s.deal_a)
        s.deal_b['structure']['default_remedies'] = copy.deepcopy(remedies)
        ok, run = s.execute()
        return s, run

    @staticmethod
    def events(run, i, side='deal_b'):
        from workspace import service
        return service.audit(run, run.os_a.path_ids[i])[side]['result']

    def test_each_remedy_against_the_same_borrower_without_it(self):
        from workspace import service
        wide = dict(max_leverage=100.0)
        cases = {
            'pik_toggle': pick('pik_toggle'),
            'equity_cure': pick('equity_cure', equity_cure=dict(wide, max_uses=4, max_amount=50.0)),
            'principal_deferral': pick('principal_deferral', principal_deferral=wide),
            'payment_grace': pick('payment_grace', payment_grace=dict(days=90)),
        }
        for kind, block in cases.items():
            with self.subTest(kind):
                _, run = self.run_pair(block)
                n = 0
                for a, b in zip(run.os_a.outcomes, run.os_b.outcomes):
                    self.assertNotEqual(b.status, 'refused')
                    if b.defaulted:                      # a remedy never creates or hastens one
                        self.assertTrue(a.defaulted)
                        self.assertGreaterEqual(b.default_date, a.default_date)
                    if not a.defaulted:                  # untouched borrower: same economics
                        self.assertFalse([x for x in b.notes if isinstance(x, tuple)])
                    n += any(isinstance(x, tuple) and x[1] == kind for x in b.notes)
                self.assertGreater(n, 0)
                data = service.remedy_summary(run)
                self.assertEqual(data['deal_a']['configured'], [])
                self.assertEqual(data['deal_b']['by_remedy'][kind]['paths'], n)

    def test_pik_toggle_ledger(self):
        _, run = self.run_pair(pick('pik_toggle'))
        i = next(i for i, o in enumerate(run.os_b.outcomes)
                 if any(isinstance(x, tuple) for x in o.notes))
        result = self.events(run, i)
        e = result.events_of('interest_paid_in_kind')[0]
        d, fid = e['date'], e['facility']
        due = next(x['amount'] for x in result.events_of('interest_due', fid) if x['date'] == d)
        paid = sum(x['amount'] for x in result.events_of('interest_paid', fid) if x['date'] == d)
        self.assertAlmostEqual(due, paid + e['amount'], places=9)
        # premium: 1% a year on the share of the balance whose interest was not paid in cash;
        # the quarter has 90 to 92 days on ACT/360
        self.assertGreater(e['premium'], 0)
        row = next(r for r in result.ledger if r['date'] == d)
        self.assertAlmostEqual(row['closing_cash'], 0.0, places=9)     # only the missing amount

    def test_grace_ends_in_payment_or_default_on_the_last_day(self):
        _, run = self.run_pair(pick('payment_grace'), paths=80)
        seen = 0
        for i, o in enumerate(run.os_b.outcomes):
            if not any(isinstance(x, tuple) for x in o.notes):
                continue
            result = self.events(run, i)
            for e in result.events_of('grace_started'):
                seen += 1
                self.assertEqual(e['last_day'], e['date'] + _dt.timedelta(days=30))
                cured = [x['date'] for x in result.events_of('grace_cured', e['facility'])
                         if x['date'] > e['date']]
                if cured:
                    self.assertLessEqual(min(cured), e['last_day'])
                elif o.defaulted:
                    self.assertLessEqual(o.default_date, e['last_day'])
        self.assertGreater(seen, 0)

    def test_extension_moves_the_maturity_and_settles_interest(self):
        from workspace.state import WorkspaceSession
        s = WorkspaceSession()
        s.settings.update(path_count=30, bootstrap_resamples=200)
        for f in s.deal_a['facilities']:
            f['maturity_years'] = 4
        s.deal_b = copy.deepcopy(s.deal_a)
        s.deal_b['structure']['default_remedies'] = pick(
            'maturity_extension', maturity_extension=dict(max_leverage=100.0))
        _, run = s.execute()
        self.assertIsNotNone(run, [c for c in s.prepare().checklist if c['status'] != 'ok'])
        kinds = [o.default_type for o in run.os_a.outcomes]
        self.assertIn('maturity_default', kinds)
        i = kinds.index('maturity_default')
        o, result = run.os_b.outcomes[i], self.events(run, i)
        moved = result.events_of('maturity_extended')
        self.assertTrue(moved)
        self.assertTrue(all(e['maturity'] == _dt.date(2032, 1, 1) for e in moved
                            if e['date'] == _dt.date(2031, 1, 1)))
        for e in moved:
            self.assertAlmostEqual(e['fee'], 0.01 * e['amount'], places=9)
        self.assertTrue(o.status == 'performing' or o.default_date > moved[0]['date'])

    def test_attribution_has_one_change_per_remedy(self):
        s, run = self.run_pair(ALL, paths=2)
        self.assertEqual({g.id for g in run.prepared.alt['groups']},
                         {f'default_remedies.{k}' for k in ALL})

    def test_remedies_cannot_run_without_their_terms(self):
        s, run = self.run_pair(dict(equity_cure=dict(max_uses=1, max_amount=None,
                                                     max_leverage=5.0)), paths=2)
        self.assertIsNone(run)
        self.assertTrue(any('"max_amount" must be stated' in c['detail']
                            for c in s.prepare().checklist))


class Terms(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(problems(ALL), [])
        for bad, words in ((dict(waiver={}), 'unknown remedy'),
                           (dict(payment_grace=dict(days=120)), 'between 1 and 90'),
                           (dict(payment_grace=dict(days=2.5)), 'whole number'),
                           (dict(equity_cure=dict(max_uses=1, max_amount=5.0)), '"max_leverage" must'),
                           (dict(payment_grace=dict(days=5, note='x')), 'unknown field')):
            self.assertIn(words, ' '.join(problems(bad)))
        a, _, _ = annual()
        a['financing']['default_remedies'] = dict(payment_grace=dict(days=0))
        with self.assertRaises(AssumptionError):
            validate_financing(a['financing'], 2)

    def test_contract_round_trip_and_identity(self):
        a, _, _ = annual(ALL)
        v = financing_to_contract(a['financing'], 'deal', 2)
        self.assertEqual(contract_to_financing(v, 2)['default_remedies'], normalized(ALL))
        again = ContractVersion(json.loads(json.dumps(v.document())))
        self.assertEqual(again.terms_fingerprint, v.terms_fingerprint)
        plain = annual()[0]['financing']
        self.assertNotIn('default_remedies', financing_to_contract(plain, 'deal', 2).terms)

    def test_typed_change_adds_and_removes_a_remedy(self):
        v = financing_to_contract(annual()[0]['financing'], 'deal', 2)

        def change(version, payload):
            return apply_change(version, ChangeRequest(
                operation='set_default_remedy', field='equity_cure', payload=payload,
                reason='test', requested_by='analyst')).after
        w = change(v, ALL['equity_cure'])
        self.assertEqual(w.terms['default_remedies'], normalized(pick('equity_cure')))
        self.assertEqual(change(w, None).terms_fingerprint, v.terms_fingerprint)


class LenderReturn(unittest.TestCase):
    def test_deferred_cash_reaches_the_lender_return(self):
        from credit_engine.aasc.contractual.lender import lender_ledger
        from credit_engine.risk.outcomes import extract_outcome
        _, r, _ = annual(pick('pik_toggle'), years=1)
        led = lender_ledger(r, extract_outcome('P1', r, 1), 1,
                            'book_value_at_horizon')
        # 8 of cash interest, and the larger principal owed at the horizon
        self.assertAlmostEqual(led['flows'][1], 8 + 101 + 100 / 9 * 0.01, places=9)


try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class Workspace(unittest.TestCase):
    def test_editor_and_results(self):
        from workspace import progress
        P = progress.PAGES
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=240).run()
        ws = at.session_state['ws']
        ws.settings.update(path_count=60, bootstrap_resamples=200)
        ws.deal_b = copy.deepcopy(ws.deal_a)
        at.sidebar.radio[0].set_value(P[3]).run()
        self.assertFalse(at.exception)
        self.assertTrue(any('any missed payment is a default' in c.value for c in at.caption))
        self.assertNotIn('default_remedies', ws.deal_b['structure'])       # opening changes nothing
        box = [c for c in at.checkbox if c.label == 'PIK Toggle'][1]           # Deal B
        box.check().run()
        self.assertFalse(at.exception)
        self.assertEqual(at.session_state['ws'].deal_b['structure']['default_remedies'],
                         dict(pik_toggle=dict(max_months=12, premium=0.0075, max_leverage=None)))
        self.assertNotIn('default_remedies', at.session_state['ws'].deal_a['structure'])
        at.session_state['ws'].execute()
        at.sidebar.radio[0].set_value(P[6]).run()
        self.assertFalse(at.exception)
        self.assertIn('Default Remedies', [h.value for h in at.subheader])
        tables = [d.value for d in at.dataframe if 'remedy' in d.value.columns]
        self.assertEqual(set(tables[0]['remedy']), {'PIK toggle'})


class Documents(unittest.TestCase):
    CLAUSES = ('Payment Grace Period: 5 days for interest and fees\n'
               'PIK Toggle: up to 12 months of interest at a premium of 0.75%\n'
               'Sponsor Equity Contribution: up to 2 times, at most USD 5.0 million each\n')

    def provisions(self, clauses):
        from workspace.extraction import offline
        from workspace.extraction.documents import from_pasted_text
        text = (ROOT / 'examples' / 'deal_sheets' / 'deal_sheet_A.txt').read_text()
        text = text.replace('Maturity Funding:', clauses + 'Maturity Funding:', 1)
        return offline.extract(from_pasted_text(text, 'a.txt'))

    def test_terms_are_read_cited_and_mapped_after_confirmation(self):
        from workspace import deals
        from workspace.extraction import mapping
        props = self.provisions(self.CLAUSES)
        mapping.confirm_unambiguous(props, 'analyst')
        # the sheet does not say when the sponsor would pay: the analyst must
        left = mapping.unconfirmed_optional(props)
        self.assertEqual([x['field'] for x in left], ['equity_cure_max_leverage'])
        p = next(p for p in props if p['field'] == 'equity_cure_max_leverage')
        self.assertIn('Sponsor Equity Contribution', p['original_text'])
        mapping.supply(p, 7.0, 'analyst', 'sponsor support assumption')
        deal, _ = mapping.to_deal(props, 'deal_a', 'A', 'doc')
        got = deal['structure']['default_remedies']
        self.assertEqual(got, dict(payment_grace=dict(days=5),
                                   pik_toggle=dict(max_months=12, premium=0.0075),
                                   equity_cure=dict(max_uses=2, max_amount=5.0, max_leverage=7.0)))
        deal['structure']['maturity_shortfall_treatment'] = 'all_or_nothing'
        self.assertEqual(deals.validate(deal, 5)['default_remedies'], got)

    def test_a_covenant_cure_is_not_a_payment_remedy(self):
        props = self.provisions('')                       # the sheet has "Equity Cure: up to 2 cures"
        cure = [p for p in props if p['field'] == 'cure_provision']
        self.assertEqual([p['support'] for p in cure], ['information_only'])
        self.assertFalse([p for p in props if p['field'].startswith('equity_cure_')])

    def test_unclear_terms_have_no_value(self):
        from workspace.extraction.offline import GENERAL_LABELS
        read = lambda label, v: {f: (x, s) for f, x, s, _ in GENERAL_LABELS[label](v)}  # noqa: E731
        self.assertEqual(read('payment grace period', '5 business days'),
                         dict(payment_grace_days=(None, 'ambiguous')))
        self.assertEqual(read('pik toggle', 'up to 6 months, premium 50 bps, subject to consent')
                         ['pik_toggle_max_leverage'], (None, 'ambiguous'))


if __name__ == '__main__':
    unittest.main()
