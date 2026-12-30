"""Check that spec/field_inventory.csv accounts for EVERY input the canonical engine and the
contract gate accept (specification evidence only; reads code tables, changes nothing).

    python docs/aasc_phase2/evidence/check_field_inventory.py
"""
import csv
import json
import os
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = os.path.join(HERE, '..', 'spec')
sys.path.insert(0, os.path.abspath(os.path.join(HERE, '..', '..', '..')))
from credit_engine import validation as V                                        # noqa: E402

STATUSES = {'supported', 'conditional', 'unsupported', 'deferred'}


def rows():
    with open(os.path.join(SPEC, 'field_inventory.csv'), encoding='utf-8') as f:
        return list(csv.DictReader(f))


def expected():
    """Every leaf the engine's own validation tables accept."""
    out = {'forecast_years', 'borrower'}
    out |= {f'company.{k}' for k in V.COMPANY if k != 'tax_loss_carryforward'}
    out |= {f'company.tax_loss_carryforward.{k}' for k in V.TAX_LOSS}
    out |= {f'cash_sweep.{k}' for k in V.CASH_SWEEP}
    out |= {f'maturity_funding.{k}' for k in V.MATURITY_FUNDING}
    out |= {k for k in V.FINANCING if k not in ('cash_sweep', 'maturity_funding', 'facilities')}
    out |= {f'facilities.{k}' for k in V.FACILITY if k not in ('replacement', 'availability')}
    out |= {f'facilities.replacement.{k}' for k in V.REPLACEMENT}
    for spec in V.AVAILABILITY.values():
        out |= {f'facilities.availability.{k}' for k in spec}
    out |= {f'operating.{k}' for k in V.OPERATING}
    out |= {'market.reference_rate'} | {f'refinancing.{k}' for k in V.REFINANCING}
    out |= {f'recovery.{k}' for k in V.RECOVERY}
    return out


def targets(inv):
    got = set()
    for r in inv:
        prefix = ''
        for part in r['engine_target'].split(';'):
            part = part.strip()
            if part.startswith('.'):
                part = prefix + part
            else:
                prefix = part.rsplit('.', 1)[0]
            got.add(part)
    return got


def main():
    inv, bad = rows(), []
    paths = [r['path'] for r in inv]
    if len(set(paths)) != len(paths):
        bad.append('duplicate paths')
    bad += [f'{r["path"]}: status {r["status_p2_1"]}' for r in inv
            if r['status_p2_1'] not in STATUSES]
    bad += [f'{r["path"]}: empty column' for r in inv if not all(r.values())]
    want, got = expected(), targets(inv)
    missing = sorted(want - got)
    print(f'{len(inv)} fields: {dict(Counter(r["status_p2_1"] for r in inv))}')
    print(f'canonical engine inputs: {len(want)}; not accounted for: {missing or "none"}')
    pkg = os.path.join(SPEC, 'example_deal_package.json')
    if os.path.exists(pkg):
        doc = json.load(open(pkg, encoding='utf-8'))
        have = set(doc['field_index'])
        need = {r['path'] for r in inv if r['requirement'] in ('required', 'declaration')}
        print(f'example package: {len(have)} indexed fields; required but absent: '
              f'{sorted(need - have) or "none"}; unknown: {sorted(have - set(paths)) or "none"}')
        bad += sorted(need - have) + sorted(have - set(paths))
    print('problems:', bad + missing or 'none')
    return 1 if bad or missing else 0


if __name__ == '__main__':
    sys.exit(main())
