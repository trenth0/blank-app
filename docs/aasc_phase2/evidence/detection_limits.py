"""What workbook checks can and cannot detect, shown on the hand figures of RC-A1 and RC-A3
(synthetic data; supports document 03, section 3.9). Uses no engine code.

    python docs/aasc_phase2/evidence/detection_limits.py
"""
import json
import os
from fractions import Fraction

from check_reference_cases import DOC, SPEC, identities, parse

MONEY_FREE = {'gross_leverage', 'net_leverage', 'interest_coverage', 'debt_service_coverage', 'irr',
              'lgd'}


def scaled(v, inp, k, only=None):
    """Hand figures and inputs with money multiplied by k (all lines, or only the named ones)."""
    out = {(n, t): (x if x is None or n in MONEY_FREE or (only and n not in only) else x * k)
           for (n, t), x in v.items()}
    if only:
        return out, inp
    new = json.loads(json.dumps(inp))
    new['company']['opening_cash'] *= k
    new['scenarios']['base']['operating']['other_operating_cash_costs'] *= k
    for f in new['financing']['facilities']:
        f['opening_principal'] *= k
    return out, new


def ratios_hold(v):
    for (n, t), x in v.items():
        if n == 'gross_leverage' and x != v['debt', t] / v['ebitda', t]:
            return False
    return True


def verdict(v, inp):
    return 'NOT detected' if not identities(v, inp)[0] and ratios_hold(v) else 'detected'


def main():
    cases = parse(open(DOC, encoding='utf-8').read())[0]
    inputs = json.load(open(os.path.join(SPEC, 'reference_case_inputs.json')))
    v, inp = cases['RC-A1'], inputs['RC-A1']['inputs']
    v3 = cases['RC-A3']
    print(f'{"Corruption":56s} {"identities":13s}{"column sum":11s}anchor')
    total = sum(x for (n, t), x in v.items() if n == 'revenue' and t)

    def line(name, w, i, keep_sum, anchor):
        print(f'{name:56s} {verdict(w, i):13s}{keep_sum:11s}{anchor}')

    w, i = scaled(v, inp, 1000)
    line('every money amount and output x 1,000, unit undeclared', w, i, 'recomputed',
         'detected' if w['revenue', 0] != v['revenue', 0] else 'NOT detected')
    w, i = scaled(v, inp, 1000, {'capex'})
    line('one line (capex) x 1,000', w, i, 'changed', 'n/a')
    w = dict(v)
    w['revenue', 1], w['revenue', 2] = v['revenue', 2], v['revenue', 1]
    same = sum(x for (n, t), x in w.items() if n == 'revenue' and t) == total
    line('two revenue periods swapped', w, inp, 'UNCHANGED' if same else 'changed', 'NOT detected')
    line('whole workbook stale but consistent with itself', v, inp, 'UNCHANGED',
         'only if an anchor moved')
    print('\nThe swapped revenue values are caught only by comparing growth, EBITDA and the engine '
          'result:\nrevenue x 40% = EBITDA fails:', w['revenue', 1] * Fraction(2, 5) != w['ebitda', 1])
    g = [v3['revenue', t] for t in (1, 2, 3)]
    print('In a flat forecast the same swap changes nothing and is harmless:', len(set(g)) == 1)


if __name__ == '__main__':
    main()
