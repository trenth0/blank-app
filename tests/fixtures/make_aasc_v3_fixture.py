"""Generate a Tranche II (format 3) AASC package with the PREDECESSOR implementation (main 3b0937a).

Run from a checkout of commit 3b0937a (e.g. `git worktree add /tmp/pred3 3b0937a`):
    cd /tmp/pred3 && python <this file> <output path>
The output is committed as a fixture so the tests do not need the predecessor code. SYNTHETIC
example forecast; the approvals are explicit synthetic test approvals.
"""
import json
import sys

from credit_engine.aasc import methods as M
from workspace.aasc_state import AascWorkspace

LOW = dict(bear=0.10, base=0.50, bull=0.90)
HIGH = dict(bear=0.90, base=0.50, bull=0.10)


def main(out):
    w = AascWorkspace()
    w.load_example('Ana')
    g = M.default_spec('bounded_piecewise_normal_quantile', support=dict(
        kind='lower', lower=-1.0, upper=None, basis='theoretical'))
    m = M.default_spec('bounded_piecewise_normal_quantile', support=dict(
        kind='upper', lower=None, upper=1.0, basis='theoretical'))
    for p in (1, 2):
        w.anchors.set('revenue_growth', p, LOW, 'Ana', 'synthetic growth view', 'approved', spec=g)
        w.anchors.set('ebitda_margin', p, LOW, 'Ana', 'synthetic margin view', 'approved', spec=m)
        w.anchors.set('reference_rate', p, HIGH, 'Ben', 'synthetic rate view', 'approved')
    doc = w.to_document()
    assert doc['format'] == 'AASC-WORKSPACE-PACKAGE-3', doc['format']
    json.dump(doc, open(out, 'w'), indent=1, sort_keys=True)


if __name__ == '__main__':
    main(sys.argv[1])
