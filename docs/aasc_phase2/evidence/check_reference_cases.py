"""Check the hand-worked cases of 11_REFERENCE_CASES.md (synthetic data; audit evidence only).

Three separate steps, so that agreement means something:
  1. ARITHMETIC. Every `name = expression = result` line in the document is recalculated with exact
     fractions. Expressions may hold only numbers and + - * /. No engine code is involved.
  2. IDENTITIES. The cash, debt, service, claim and lender identities of document 05 are applied to
     the hand figures alone. The identity in the first draft of document 05 is applied as well.
  3. ENGINE. Only now is the canonical engine imported and run on spec/reference_case_inputs.json;
     every named hand figure is compared with the engine's own figure.

    python docs/aasc_phase2/evidence/check_reference_cases.py [--write]     (--write: expected JSON)
"""
import ast
import json
import operator
import os
import re
import sys
from fractions import Fraction

HERE = os.path.dirname(os.path.abspath(__file__))
DOC = os.path.join(HERE, '..', '11_REFERENCE_CASES.md')
FUTURE = os.path.join(HERE, '..', '12_LENDER_ECONOMICS.md')      # arithmetic only: no engine support
SPEC = os.path.join(HERE, '..', 'spec')
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv}


def exact(text):
    text = text.strip()

    def go(n):
        if isinstance(n, ast.Expression):
            return go(n.body)
        if isinstance(n, ast.Constant) and type(n.value) in (int, float):
            return Fraction(ast.get_source_segment(text, n))
        if isinstance(n, ast.BinOp) and type(n.op) in OPS:
            return OPS[type(n.op)](go(n.left), go(n.right))
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, ast.USub):
            return -go(n.operand)
        raise ValueError(f'only numbers and + - * / are allowed: {text}')
    return go(ast.parse(text, mode='eval'))


def compare_text(text):
    """`a < b`, `a <= b < c` ... in a check line, when it starts with plain arithmetic."""
    parts = re.split(r'(<=|>=|<|>)', text.split(':')[0])
    tests = {'<': operator.lt, '<=': operator.le, '>': operator.gt, '>=': operator.ge}
    try:
        vals = [exact(re.sub(r'[A-Za-z].*$', '', p)) for p in parts[::2]]
    except (ValueError, SyntaxError):
        return None
    return all(tests[o](a, b) for a, o, b in zip(vals, parts[1::2], vals[1:])) \
        if len(vals) > 1 else None


def parse(doc):
    cases, lines, checks, bad = {}, 0, 0, []
    for block in re.findall(r'```calc\n(.*?)```', doc, re.S):
        cid, t, v = None, 0, {}
        for raw in block.splitlines():
            line = raw.split('#')[0].strip()
            if not line:
                continue
            if line.startswith('case '):
                cid = line[5:]
            elif line.startswith('year '):
                t = int(line[5:])
            elif line.startswith('closing and return'):
                t = 0
            elif line.startswith('check '):
                ok = compare_text(line[6:])
                checks += ok is not None
                if ok is False:
                    bad.append(f'{cid} year {t}: {line}')
            else:
                name, rest = [x.strip() for x in line.split('=', 1)]
                if rest == 'N/A':
                    v[name, t] = None
                    continue
                expr, stated = [x.strip() for x in rest.rsplit('=', 1)]
                lines += 1
                if exact(expr) != exact(stated):
                    bad.append(f'{cid} year {t}: {line} (exact result {exact(expr)})')
                v[name, t] = exact(stated)
        cases[cid] = v
    return cases, lines, checks, bad


def identities(v, inp):
    """Document 05 identities on hand figures. Returns (failures, year -> first-draft cash error)."""
    out, draft = [], {}
    years = sorted({t for _, t in v if t > 0})
    g = lambda k, t, d=0: v.get((k, t), d)                                       # noqa: E731
    cash0 = Fraction(str(inp['company']['opening_cash']))
    debt0 = sum(Fraction(str(f['opening_principal'])) for f in inp['financing']['facilities'])
    for t in years:
        other = inp['scenarios']['base']['operating']['other_operating_cash_costs']
        build = (g('ebitda', t) - Fraction(str(other)) - g('cash_taxes', t) - g('capex', t)
                 - g('working_capital', t))
        if build != g('cfads', t):
            out.append(f'year {t} CFADS {build} != {g("cfads", t)}')
        due = g('cash_interest', t) + g('commitment_fees', t)
        if g('cfads', t) - due != g('free_cash_flow', t):
            out.append(f'year {t} free cash flow')
        paid = due - g('unpaid_interest', t)
        amort = g('amortization_paid', t, g('scheduled_amortization', t))
        out_cash = (paid + amort + g('revolver_paydown', t) + g('mandatory_prepayment', t)
                    + g('maturity_repaid_from_cash', t))
        want = (cash0 + g('cfads', t) + g('revolver_draw', t) - out_cash
                + g('unfunded_operating_shortfall', t))
        if want != g('cash', t):
            out.append(f'year {t} cash {want} != {g("cash", t)}')
        # first draft: contractual free cash flow, ACTUAL principal, plus the whole funding gap
        first = (cash0 + g('free_cash_flow', t) + g('revolver_draw', t)
                 - (out_cash - paid) + g('funding_gap', t))
        if first != g('cash', t):
            draft[t] = first - g('cash', t)
        gap = g('unpaid_interest', t) + g('unpaid_amortization', t) \
            + g('unfunded_operating_shortfall', t)
        if gap != g('funding_gap', t):
            out.append(f'year {t} funding gap {gap}')
        debt = (debt0 + g('revolver_draw', t) + g('pik_interest', t)
                + g('replacement_funding', t, g('refinanced_principal', t)) - amort
                - g('revolver_paydown', t) - g('mandatory_prepayment', t)
                - g('maturity_repaid_from_cash', t) - g('refinanced_principal', t))
        if debt != g('debt', t):
            out.append(f'year {t} debt {debt} != {g("debt", t)}')
        if ('exposure_at_default', t) in v:
            if v['exposure_at_default', t] != g('debt', t) + g('unpaid_interest', t):
                out.append(f'year {t} EAD')
            if v['recovery_value', t] + v['claim_loss', t] != v['exposure_at_default', t]:
                out.append(f'year {t} recovery + loss != EAD')
        facs = inp['financing']['facilities']
        if len(facs) == 1 and ('lender_flow', t) in v and facs[0]['maturity_year'] >= t:
            share = Fraction(str(facs[0]['lender_share']))
            got = share * (out_cash + g('refinanced_principal', t) + g('recovery_value', t))
            if got != v['lender_flow', t]:
                out.append(f'year {t} lender flow {got} != {v["lender_flow", t]}')
        cash0, debt0 = g('cash', t), g('debt', t)
    return out, draft


PLANTED = (  # fixture, case, line, year, change: document 11, section 11.4
    ('DF-03', 'RC-A1', 'capex', 1, lambda x: -x),
    ('DF-06', 'RC-A3', 'debt', 2, lambda x: x - Fraction('9.75609375')),
    ('DF-07', 'RC-A4a', 'lender_flow', 1, lambda x: x + 5),
    ('DF-08', 'RC-A4a', 'cash', 1, lambda x: x + 10),
    ('DF-11', 'RC-A7', 'lender_flow', 1, lambda x: x + 4))


ALIASES = {'debt_service_coverage': lambda r: r['cfads'] / (
    r['cash_interest'] + r['commitment_fees'] + r['scheduled_amortization'])}
INTERNAL = {'pre_service_cash', 'interest_paid', 'cash_before_draw', 'excess_cash', 'rank1_due',
            'rank1_paid', 'second_lien_paid', 'cash_before_maturity', 'cash_needed',
            'cash_above_minimum', 'balance_before_sweep', 'npv_check', 'terminal_claim',
            'terminal_book_mark', 'receipts_multiple', 'irr_with_book_mark', 'irr', 'lender_flow'}


def engine(cases, inputs):
    root = os.path.abspath(os.path.join(HERE, '..', '..', '..'))
    sys.path.insert(0, root)
    import credit_engine as ce
    from credit_engine.aasc.contractual.lender import lender_ledger
    from credit_engine.inputs import build_financing, build_scenario, company_from_block
    from credit_engine.risk.outcomes import extract_outcome
    from credit_engine.reconciliation import reconciliation_errors
    from credit_engine.waterfall import run_structure
    worst, n, bad = 0.0, 0, []

    def near(where, hand, got):
        nonlocal worst, n
        n += 1
        if hand is None or got is None:
            if hand is not got:
                bad.append(f'{where}: hand {hand}, engine {got}')
            return
        d = abs(float(hand) - got)
        worst = max(worst, d)
        if d > 1e-9 * max(1.0, abs(got)):
            bad.append(f'{where}: hand {float(hand)}, engine {got}')

    for cid, v in cases.items():
        a = ce.prepare_assumptions(inputs[cid]['inputs'])
        H = a['forecast_years']
        company = company_from_block(a['company'])
        fin = build_financing(a['financing'], H)
        res = run_structure(build_scenario(a, 'base'), company, fin)
        errs = reconciliation_errors(res, company, fin)
        if errs:
            bad.append(f'{cid}: engine reconciliation {errs}')
        rows = {r['year']: r for r in res.rows}
        facs = {(r['facility_id'], r['year']): r for r in res.facility_rows}
        kind = ('payment default' if res.rows[-1]['default_type'] == 'payment_default' else
                'maturity default' if res.rows[-1]['default_type'] else
                'stressed, solvent' if res.rows[-1]['status'] == 'liquidity_warning' else
                'performing')
        if kind != inputs[cid]['expected_outcome']:
            bad.append(f'{cid}: outcome {kind}')
        if sorted({t for _, t in v if t}) != sorted(rows):
            bad.append(f'{cid}: years differ')
        for (k, t), x in v.items():
            if t == 0 or k in INTERNAL:
                continue
            if '.' in k:
                fid, key = k.split('.')
                got = facs[fid, t][key]
            elif (k, t) in facs:
                got = facs[k, t]['closing_principal']
            else:
                got = ALIASES[k](rows[t]) if k in ALIASES else rows[t][k]
            near(f'{cid} year {t} {k}', x, got)
        out = extract_outcome(cid, res, H)
        for policy, name in (('unresolved', 'irr'), ('book_value_at_horizon', 'irr_with_book_mark')):
            led = lender_ledger(res, out, H, policy)
            if (name, 0) in v:
                near(f'{cid} {name}', v[name, 0], led['irr']['irr'])
            if policy == 'unresolved':
                for t in range(H + 1):
                    if ('lender_flow', t) in v:
                        near(f'{cid} lender flow {t}', v['lender_flow', t], led['flows'][t])
                if ('receipts_multiple', 0) in v:
                    near(f'{cid} multiple', v['receipts_multiple', 0],
                         led['gross_multiple']['receipts_to_horizon'])
    return n, worst, bad


def main():
    cases, lines, checks, bad = parse(open(DOC, encoding='utf-8').read())
    future = parse(open(FUTURE, encoding='utf-8').read())
    print(f'1. arithmetic: {len(cases)} cases, {lines} lines recalculated exactly, '
          f'{checks} inequality checks; errors: {bad or "none"}')
    print(f'   future-feature fixtures (document 12): {len(future[0])} cases, {future[1]} lines; '
          f'errors: {future[3] or "none"}')
    bad = bad + future[3]
    inputs = json.load(open(os.path.join(SPEC, 'reference_case_inputs.json')))
    fails = 0
    drafts = {}
    for cid, v in cases.items():
        out, draft = identities(v, inputs[cid]['inputs'])
        fails += len(out)
        for x in out:
            print('   IDENTITY FAILS', cid, x)
        drafts.update({f'{cid} year {t}': str(d) for t, d in draft.items()})
    print(f'2. identities on hand figures: failures {fails}')
    print(f'   first-draft cash identity is wrong by (USD m): {drafts}')
    missed = [f for f, cid, k, t, change in PLANTED if not identities(
        cases[cid] | {(k, t): change(cases[cid][k, t])}, inputs[cid]['inputs'])[0]]
    print(f'   planted source-model errors {[p[0] for p in PLANTED]}: not detected '
          f'{missed or "none"}')
    fails += len(missed)
    if '--write' in sys.argv:
        doc = {cid: {f'{k}@{t}': (None if x is None else str(x)) for (k, t), x in v.items()}
               for cid, v in cases.items()}
        json.dump(doc, open(os.path.join(SPEC, 'reference_case_expected.json'), 'w'), indent=1)
    n, worst, wrong = engine(cases, inputs)
    print(f'3. engine: {n} figures compared, largest difference {worst:.1e}; '
          f'disagreements: {len(wrong)}')
    for x in wrong:
        print('  ', x)
    return 1 if bad or fails or wrong else 0


if __name__ == '__main__':
    sys.exit(main())
