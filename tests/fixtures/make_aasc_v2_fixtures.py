"""Generate Tranche I (format 2) AASC packages with the PREDECESSOR implementation (main 3023a84).

Run from a checkout of commit 3023a84 (e.g. `git worktree add /tmp/pred 3023a84`):
    cd /tmp/pred && python <this file> <output directory>
The outputs are committed as fixtures so the tests do not need the predecessor code.
"""
import json
import sys

from credit_engine.aasc.schema import new_point
from workspace.aasc_state import AascWorkspace

P = dict(bear=0.1, base=0.5, bull=0.9)


def save(w, path):
    doc = w.to_document()
    assert doc['format'] == 'AASC-WORKSPACE-PACKAGE-2', doc['format']
    json.dump(doc, open(path, 'w'), indent=1, sort_keys=True)


def main(out):
    # 1. normal valid history plus a bounded driver (retention) and a non-negative amount
    #    (other operating costs) approved under Tranche I although their previews were refused
    w = AascWorkspace()
    w.load_example('Ana')
    w.anchors.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
    w.anchors.set('customer_retention', 1, P, 'Ana', 'retention view', 'approved')
    w.anchors.set('other_operating_cash_costs', 2, dict(bear=0.9, base=0.5, bull=0.1), 'Ben',
                  'costs higher is adverse', 'approved')
    w.anchors.set('ebitda_margin', 1, P, 'Ana', '', 'proposed')
    save(w, f'{out}/aasc_v2_bounded_and_normal.json')
    # 2. withdrawn / removed and stale records
    w = AascWorkspace()
    w.load_example('Ana')
    w.anchors.set('revenue_growth', 1, P, 'Ana', 'one in ten', 'approved')
    w.anchors.set('customer_retention', 2, P, 'Ana', 'retention', 'approved')
    w.anchors.remove('customer_retention', 2, 'Ana')
    w.anchors.set('ebitda_margin', 2, P, 'Ana', 'margins', 'approved')
    w.ledger.edit([dict(scenario_id='bull', driver_id='ebitda_margin', period_index=2,
                        value=0.33)], 'Ana', 'makes the margin anchor stale')
    w.ledger.approve('base', 'revenue_growth', 1, 'Ana')
    save(w, f'{out}/aasc_v2_removed_and_stale.json')
    # 3. derived driver: try to approve anchors (record whether Tranche I allowed it)
    w = AascWorkspace()
    w.load_example('Ana')
    try:
        w.anchors.set('revenue', 1, P, 'Ana', 'derived', 'approved')
        derived = 'accepted'
    except Exception as e:                              # noqa: BLE001
        derived = f'refused: {type(e).__name__}: {getattr(e, "problems", e)}'
    w.anchors.set('reference_rate', 1, dict(bear=0.9, base=0.5, bull=0.1), 'Ana',
                  'rates higher is adverse', 'approved')
    save(w, f'{out}/aasc_v2_derived_attempt.json')
    print('derived driver under Tranche I:', derived)


if __name__ == '__main__':
    main(sys.argv[1])
