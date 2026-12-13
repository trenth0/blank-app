"""Reference cases for the PIK policies that V0.4.2 represents but does NOT implement
(docs/PIK_POLICIES_SPEC.md).

1. An independent mini-calculator re-derives every hand-calculated value, so the
   specification's numbers are checked rather than typed.
2. Every policy in the cases is refused by the contract execution gate today.
When a policy is implemented (separately approved milestone), the engine must
reproduce these cases for the owner-decision options it adopts.
"""
import json
import unittest

from credit_engine.contracts import ContractVersion, UnsupportedContractError, contract_to_financing
from credit_engine.contracts.registry import INTEREST_POLICIES
from tests.contract_helpers import minimal
from tests.helpers import REPO_ROOT

CASES = json.loads((REPO_ROOT / 'tests' / 'reference' / 'pik_policy_cases.json').read_text())['cases']
PLACES = 10


def revolver_within(c):
    i, k1 = c['inputs'], c['assumes']['K1']
    drawn, rows = i['opening_drawn'], []
    rate = i['reference_rate'] + i['cash_spread']
    for t, draw_need in enumerate(i['draws_by_year'], start=1):
        row = dict(year=t, cash_interest=drawn * rate,
                   commitment_fee=(i['commitment'] - drawn) * i['commitment_fee'],
                   pik_accrued=drawn * i['pik_rate'])
        if k1 == 'draws_first_then_pik':
            drawn += min(draw_need, i['commitment'] - drawn)
            cap = min(row['pik_accrued'], i['commitment'] - drawn)
            drawn += cap
        else:
            cap = min(row['pik_accrued'], i['commitment'] - drawn)
            drawn += cap
            row['draw_made'] = min(draw_need, i['commitment'] - drawn)
            drawn += row['draw_made']
        row.update(pik_capitalised=cap, pik_paid_in_cash=row['pik_accrued'] - cap, closing_drawn=drawn)
        rows.append(row)
    return rows


def revolver_outside(c):
    i = c['inputs']
    drawn, pik_bal, rows = i['opening_drawn'], 0.0, []
    rate = i['reference_rate'] + i['cash_spread']
    for t, draw in enumerate(i['draws_by_year'], start=1):
        total = drawn + pik_bal
        row = dict(year=t, cash_interest=total * rate,
                   commitment_fee=(i['commitment'] - drawn) * i['commitment_fee'],
                   pik_accrued=total * i['pik_rate'])
        drawn += min(draw, i['commitment'] - drawn)
        pik_bal += row['pik_accrued']
        row.update(closing_drawn=drawn, closing_pik_balance=pik_bal,
                   closing_total_principal=drawn + pik_bal, undrawn_commitment=i['commitment'] - drawn)
        rows.append(row)
    return rows


def term_toggle(c):
    i, a = c['inputs'], c['assumes']
    p, used, rows = i['opening_principal'], 0, []
    all_in = max(i['reference_rate'], i['rate_floor']) + i['cash_spread']
    if 'elections' in i:
        wants = i['elections']
    else:
        wants = [lev > a['value'] for lev in i['prior_year_end_leverage']]
    for t, want in enumerate(wants, start=1):
        toggled = bool(want) and used < a['max_toggle_periods']
        used += toggled
        if toggled:
            row = dict(year=t, toggled=True, cash_interest=0.0, pik_accrued=p * (all_in + a['toggle_premium']))
        else:
            row = dict(year=t, toggled=False, cash_interest=p * all_in, pik_accrued=0.0)
        p += row['pik_accrued']
        row['closing_principal'] = p
        rows.append(row)
    return rows


def term_fallback(c):
    i, a = c['inputs'], c['assumes']
    p, rows = i['opening_principal'], []
    all_in = max(i['reference_rate'], i['rate_floor']) + i['cash_spread']
    for t, lev in enumerate(i['prior_year_end_leverage'], start=1):
        pik = p * i['pik_rate']
        restricted = lev > a['value']
        row = dict(year=t, cash_interest=p * all_in, pik_capitalised=0.0 if restricted else pik,
                   pik_paid_in_cash=pik if restricted else 0.0)
        p += row['pik_capitalised']
        row['closing_principal'] = p
        rows.append(row)
    return rows


CALCULATORS = {'pik_capitalized_within_commitment': revolver_within,
               'pik_capitalized_outside_commitment': revolver_outside,
               'conditional_pik_toggle': term_toggle,
               'pik_with_cash_fallback': term_fallback}


class TestPikReferenceCases(unittest.TestCase):
    def test_hand_calculations_agree_with_independent_calculator(self):
        for case in CASES:
            got = CALCULATORS[case['policy']](case)
            self.assertEqual(len(got), len(case['expected']), case['id'])
            for exp, row in zip(case['expected'], got):
                for k, v in exp.items():
                    with self.subTest(case=case['id'], year=exp['year'], field=k):
                        if isinstance(v, bool):
                            self.assertEqual(row[k], v)
                        else:
                            self.assertAlmostEqual(row[k], v, places=PLACES)

    def test_cases_conserve_pik(self):
        """Accrued PIK is either capitalised or paid in cash, never lost or doubled."""
        for case in CASES:
            for exp in case['expected']:
                if 'pik_capitalised' in exp and 'pik_paid_in_cash' in exp and 'pik_accrued' in exp:
                    self.assertAlmostEqual(exp['pik_capitalised'] + exp['pik_paid_in_cash'],
                                           exp['pik_accrued'], places=PLACES)

    def test_every_case_policy_is_represented_and_refused_today(self):
        params = dict(
            pik_capitalized_within_commitment=dict(when_capacity_exhausted='cash_pay_fallback'),
            pik_capitalized_outside_commitment={},
            conditional_pik_toggle=dict(toggle_condition='borrower_election', max_toggle_periods=2),
            pik_with_cash_fallback=dict(capitalization_restriction='leverage_above'))
        for policy in sorted({c['policy'] for c in CASES}):
            with self.subTest(policy):
                self.assertEqual(INTEREST_POLICIES[policy]['supported_for'], ())
                doc = minimal()
                fac = doc['terms']['facilities'][0]
                if policy == 'pik_capitalized_within_commitment':
                    fac.update(id='rcf', type='revolver',
                               principal=dict(opening_funded=90.0, commitment=100.0))
                fac['interest'].update(policy=policy, pik_rate=0.03, **params[policy])
                version = ContractVersion(doc)
                with self.assertRaises(UnsupportedContractError) as ctx:
                    contract_to_financing(version, 3)
                self.assertIn(f'interest policy {policy}', str(ctx.exception))


if __name__ == '__main__':
    unittest.main()
