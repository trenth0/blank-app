"""Does a higher spread always help the lender? Existing engine, SYNTHETIC deal, identical paths.

Every number is model-implied for an invented borrower; nothing here is a pricing recommendation.
Uses only the cleared public functions (evaluate, edit_contract); changes nothing.

    python docs/aasc_phase2/evidence/spread_probe.py
"""
import math
import os
import sys

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..', '..'))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

from credit_engine.aasc.contractual import evaluate                              # noqa: E402
from tests.test_aasc_t4_credit import SETTINGS, baseline, contract, make, tl     # noqa: E402

N = 1000
P = float(sys.argv[1]) if len(sys.argv) > 1 else 160.0
led, anchors, dl, run = make(n=N)
base = baseline(anchors)
settings = dict(SETTINGS, terminal_claims='unresolved', discount_rate=0.10, hurdle_rate=0.10)
print(f'{N} identical paths; term loan {P:.0f}, maturity year 4, floor 0.5%; NPV and hurdle at 10%')
print('spread  default freq  lender EL  mean cash interest received  lender NPV (se)   P(IRR<10%)')
for spread in (0.03, 0.05, 0.07, 0.09, 0.12, 0.16, 0.20):
    c = contract(tl(P=P, spread=spread, floor=0.005, maturity=4, share=0.1))
    r = evaluate(run, dl, base, c, settings)
    npvs = []
    for p in r.paths:
        npvs.append(math.fsum(x / 1.10 ** t for t, x in enumerate(p['lender']['flows'])))
    m = math.fsum(npvs) / N
    se = math.sqrt(math.fsum((x - m) ** 2 for x in npvs) / (N - 1) / N)
    dflt = sum(1 for p in r.paths if p['outcome']['default_year'] is not None) / N
    paid = math.fsum(math.fsum(p['lender']['components']['cash_interest_and_fees'])
                     if 'components' in p['lender'] else 0.0 for p in r.paths) / N
    el = r.results['credit']['unconditional']['lender_expected_loss']
    below = sum(1 for p in r.paths if p['lender']['irr']['irr'] is not None
                and p['lender']['irr']['irr'] < 0.10) / N
    assert all(p['lender']['resolved'] for p in r.paths)
    print(f'{spread:5.0%}  {dflt:12.3f}  {el:9.3f}  {paid:27.3f}  {m:8.3f} ({se:.3f})  {below:10.3f}')
