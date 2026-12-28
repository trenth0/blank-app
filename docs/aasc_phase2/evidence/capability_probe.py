"""Read-only capability probe for the AASC Phase II proposal (audit evidence, not application code).

Runs the EXISTING public entry points on the shipped SYNTHETIC borrower and prints, per
capability, whether the engine executes it, refuses it (with the reason) or accepts it silently.
Nothing here changes the repository, defines a method or uses transaction data.

    python docs/aasc_phase2/evidence/capability_probe.py
"""
import copy
import io
import json
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

import credit_engine as ce                                                      # noqa: E402
from credit_engine.contracts import ContractVersion, contract_to_financing, financing_to_contract  # noqa: E402

A = json.load(open('assumptions.json'))
H = A['forecast_years']
BASE = financing_to_contract(A['financing'], 'probe', H).document()


IMPORT = False              # section C prints the importer's own status


def show(name, fn):
    try:
        out = fn()
        print(f'[{"IMPORTER" if IMPORT else "EXECUTES"}] {name}: {out}')
    except Exception as exc:                                    # noqa: BLE001 - reported
        msg = ' '.join(str(exc).split())
        print(f'[REFUSED ] {name}: {type(exc).__name__}: {msg[:330]}')


def contract(edit, ack=False):
    d = copy.deepcopy(BASE)
    edit(d)
    v = ContractVersion(d)
    contract_to_financing(v, H, ack)
    return 'accepted by schema and execution gate'


def fac(d, i=1):
    return d['terms']['facilities'][i]


def engine(mutate, pick):
    a = copy.deepcopy(A)
    mutate(a)
    r = ce.forecast(ce.prepare_assumptions(a), 'base')
    return pick(r)


print('== A. Canonical annual engine (deterministic) ==')
show('shipped base case, 7 years', lambda: engine(lambda a: None, lambda r: f'{len(r.rows)} '
     f'years, status {r.rows[-1]["status"]}, closing debt {r.rows[-1]["debt"]:.3f}'))
show('constant scheduled PIK on a term loan', lambda: engine(
    lambda a: a['financing']['facilities'][1].update(pik_rate=0.02),
    lambda r: f'year-1 PIK {r.rows[0]["pik_interest"]:.3f}'))
show('PIK that ends after 2 years (yearly list)', lambda: engine(
    lambda a: a['financing']['facilities'][1].update(pik_rate=[0.02, 0.02, 0, 0, 0, 0, 0]),
    lambda r: 'accepted'))
show('margin that steps down by year (yearly list)', lambda: engine(
    lambda a: a['financing']['facilities'][1].update(cash_spread=[0.045] + [0.0425] * 6),
    lambda r: 'accepted'))
show('facility type delayed_draw_term_loan', lambda: engine(
    lambda a: a['financing']['facilities'][1].update(type='delayed_draw_term_loan'),
    lambda r: 'accepted'))
show('OID field on a facility', lambda: engine(
    lambda a: a['financing']['facilities'][1].update(oid_pct=0.01), lambda r: 'accepted'))
show('tax-loss carryforward (indefinite, 80% cap)', lambda: engine(
    lambda a: a['company'].update(tax_loss_carryforward=dict(
        mode='carryforward', opening_balance=20.0, utilization_cap_pct=0.8, expiry_years=None)),
    lambda r: f'year-1 NOL used {r.rows[0]["nol_used"]:.3f}'))
show('interest-deductibility cap field', lambda: engine(
    lambda a: a['company'].update(interest_deduction_cap_pct_ebitda=0.3), lambda r: 'accepted'))
show('stub / partial first year field', lambda: engine(
    lambda a: a.update(first_period_months=6), lambda r: 'accepted'))
show('maturity beyond the horizon', lambda: engine(
    lambda a: a['financing']['facilities'][1].update(maturity_year=9),
    lambda r: f'debt outstanding at horizon {r.rows[-1]["debt"]:.3f} (no maturity event)'))

print('\n== B. Contract schema and execution gate ==')
show('shipped structure', lambda: contract(lambda d: None))
show('origination fee 2%', lambda: contract(
    lambda d: fac(d).setdefault('fees', {}).update(origination_fee_pct=0.02)))
show('PIK toggle (borrower election, max 2 periods)', lambda: contract(
    lambda d: fac(d)['interest'].update(policy='conditional_pik_toggle', pik_rate=0.0225,
                                        toggle_condition='borrower_election',
                                        max_toggle_periods=2)))
show('revolver scheduled PIK', lambda: contract(
    lambda d: fac(d, 0)['interest'].update(policy='scheduled_pik', pik_rate=0.02)))
show('other benchmark', lambda: contract(
    lambda d: fac(d)['interest'].update(reference_rate='other_benchmark')))
show('cash-sweep leverage step-downs', lambda: contract(
    lambda d: d['terms']['cash_sweep'].update(
        leverage_step_downs=[dict(leverage_at_or_below=7.75, pct=0.25)])))
show('leverage-based margin grid (unknown key)', lambda: contract(
    lambda d: fac(d)['interest'].update(margin_grid=[dict(leverage_at_or_below=7.5,
                                                          cash_spread=0.0425)])))
show('delayed-draw facility type', lambda: contract(
    lambda d: fac(d).update(type='delayed_draw_term_loan')))
show('undrawn (commitment) fee on a revolver', lambda: contract(
    lambda d: fac(d, 0)['fees'].update(commitment_fee=0.005)))


def add_cov(d):
    ex = json.load(open('examples/contracts/synthetic_deal_contract.json'))
    d['terms']['covenants'] = [ex['terms']['covenants'][0]]


show('covenant without acknowledgement', lambda: contract(add_cov))
show('covenant with acknowledgement', lambda: contract(add_cov, True))

print('\n== C. Existing Excel / CSV import (AASC Tranche I) ==')
from openpyxl import Workbook as X                                               # noqa: E402
from credit_engine.aasc import workbook as W                                     # noqa: E402
from credit_engine.aasc.schema import SCHEMA_VERSION                             # noqa: E402


def book(vals, fmt=None, title='Model'):
    wb = X()
    ws = wb.active
    ws.title = title
    for i, v in enumerate(vals):
        c = ws.cell(row=5, column=3 + i, value=v)
        if fmt:
            c.number_format = fmt
    b = io.BytesIO()
    wb.save(b)
    return b.getvalue()


def imp(vals, driver='revenue_growth', unit='decimal', cur=None, fmt=None):
    rows = [dict(driver_id=driver, scenario_id='base', sheet='Model', start_cell='C5',
                 orientation='row', periods=len(vals), first_period_index=1, unit=unit,
                 currency=cur)]
    res = W.preview_mapping(W.Workbook(book(vals, fmt), 'probe.xlsx'), rows, 'PROBE')
    return (f'status {res["status"]}; values '
            f'{[p["value"] for p in res["points"]]}; problems {res["problems"][:2]}; warnings '
            f'{[w[:110] for w in res["warnings"][:3]]}')


print('forecast schema', SCHEMA_VERSION)
IMPORT = True
show('typed decimals', lambda: imp([0.10, 0.09, 0.08]))
show('formula without cached value', lambda: imp(['=0.1*1', 0.09, 0.08]))
show('text percentage', lambda: imp(['10%', 0.09, 0.08]))
show('#REF! error value', lambda: imp(['#REF!', 0.09, 0.08]))
show('percent typed as whole number (10 for 10%)', lambda: imp([10, 9, 8]))
show('growth typed as 2 meaning 2%', lambda: imp([2.0, 2.0, 2.0]))
show('money line in USD thousands declared as USD m', lambda: imp(
    [2500.0, 2600.0, 2700.0], 'other_operating_cash_costs', 'usd_m', 'USD'))
show('revenue LEVEL (derived driver)', lambda: imp([110.0, 119.9, 129.5], 'revenue', 'usd_m',
                                                   'USD'))


def macro():
    W.scan_zip(b'PK', 'model.xlsm')


show('macro-enabled workbook', macro)
IMPORT = False

print('\n== D. AASC contractual route, end to end (synthetic, 200 paths) ==')
from credit_engine.aasc.contractual import AascCreditError, baseline_problems, evaluate  # noqa: E402
from credit_engine.aasc.contractual import analytics                             # noqa: E402
from credit_engine.aasc.contractual.baseline import assumptions_document         # noqa: E402
from credit_engine.aasc.scenarios import operating_years                         # noqa: E402
from credit_engine.contracts.adapter import forecast_contract                    # noqa: E402
from tests.test_aasc_t4_credit import SETTINGS, baseline, contract as mk, make, tl  # noqa: E402

led, anchors, dl, run = make(n=200)
b = baseline(anchors)


def ev(cv, settings=SETTINGS, bb=None, ack=False):
    return evaluate(run, dl, bb or b, cv, settings, ack)


LONG = mk(tl(P=300.0, spread=0.045, floor=0.005, maturity=7, share=0.1))
SHORT = mk(tl(P=300.0, spread=0.045, floor=0.005, maturity=4, share=0.1))


def summary(rec):
    c, r = rec.results['credit']['unconditional'], rec.results['returns']
    return (f'status {rec.results["status"]}; N {r["path_count"]}; lender EL '
            f'{c["lender_expected_loss"]:.4f}; IRR defined on {r["irr_defined_count"]}; NPV '
            f'{"available" if r["npv"]["value"] else r["npv"]["reason"]}')


show('evaluation, maturity inside the horizon', lambda: summary(ev(SHORT)))
show('evaluation, maturity BEYOND the horizon, book-value terminal convention',
     lambda: summary(ev(LONG)))
show('evaluation, maturity BEYOND the horizon, terminal claims unresolved',
     lambda: summary(ev(LONG, dict(SETTINGS, terminal_claims='unresolved'))))


def unresolved_population():
    rec = ev(LONG, dict(SETTINGS, terminal_claims='unresolved'))
    npv = rec.results['returns']['npv']['value']
    dflt = sum(1 for p in rec.paths if p['outcome']['default_year'] is not None)
    return (f'{dflt} of 200 paths default; the return metrics are defined on {npv["denominator"]} '
            f'paths (labelled conditional: {npv["conditional"]})')


show('who is in the unresolved-terminal return population', unresolved_population)
show('path inspection by canonical replay', lambda: sorted(
    analytics.inspect_path(ev(LONG), 'AP000001'))[:8])


def det(scn):
    yrs, missing = operating_years(led.snapshot(), scn)
    ops = {d: [y[d] for y in yrs] for d in b['operating']}
    a = assumptions_document(b, ops, copy.deepcopy(A['financing']), scn)
    r, _ = forecast_contract(a, scn, LONG)
    return f'missing {missing}; final status {r.rows[-1]["status"]}, cash {r.rows[-1]["cash"]:.2f}'


for scn in ('bear', 'base', 'bull'):
    show(f'deterministic {scn} case through the contract engine (existing functions, no UI)',
         lambda scn=scn: det(scn))


def bad_opening():
    x = baseline(anchors, opening_revenue=101.0)
    p = baseline_problems(x, anchors.forecast.snapshot())
    raise AascCreditError(p[:2]) if p else AssertionError('accepted')


show('opening revenue inconsistent with recorded revenue levels', bad_opening)
show('stale forecast (edited after the run)', lambda: (
    led.edit([dict(scenario_id='base', driver_id='tax_da_pct', period_index=1, value=0.06)],
             'Ana', 'late edit'), summary(ev(LONG)))[1])
print('\nlabel carried by every record:', ev.__module__ and
      __import__('credit_engine.aasc.contractual.baseline', fromlist=['x']).MODEL_IMPLIED[:90].strip())
