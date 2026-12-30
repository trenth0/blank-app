"""Lender return on dated cash flows (decision FEE-2). Reads the dated lender ledger; it never
changes a cash flow, an outcome or a fingerprint.

One path: the lender's dated flows (funding out; OID and upfront fees kept at closing, interest, fees,
principal and recovery in) are netted by day. The IRR is the annual effective rate r with
sum c_i (1 + r)^-(days_i / 365) = 0.

Positions still outstanding at the horizon are valued at principal plus accrued PIK owed to the
lender on the horizon date: a stated valuation convention, not a repayment. It flatters a weak
borrower, so the number of such paths is always reported.

When the flows change sign more than once (a revolver lender that funds again, for example) the rate
is reported only if the running total changes sign once, which guarantees one positive rate;
otherwise the path is "undefined" and counted, never forced. A position that is funded and never
receives anything is a complete loss (-100%).
"""
import math

from .batch import audit_path

METHOD = 'FEE-2'
DAYS = 365.0
LOW, HIGH = -0.999999, 1000.0


def net_by_day(flows):
    """[(date, amount)] with same-day flows netted, in date order, float noise removed."""
    days = {}
    for d, x in flows:
        days.setdefault(d, []).append(x)
    out = [(d, math.fsum(v)) for d, v in sorted(days.items())]
    return [(d, x) for d, x in out if abs(x) > 1e-9]


def _changes(values):
    signs = [x > 0 for x in values if x]
    return sum(a != b for a, b in zip(signs, signs[1:]))


def present_value(flows, rate):
    t0 = flows[0][0]
    return math.fsum(x * (1.0 + rate) ** (-(d - t0).days / DAYS) for d, x in flows)


def dated_irr(flows):
    """dict(status, irr). status: unique | complete_loss | no_position | undefined."""
    f = net_by_day(flows)
    if not f:
        return dict(status='no_position', irr=None)
    amounts = [x for _, x in f]
    if all(x < 0 for x in amounts):
        return dict(status='complete_loss', irr=-1.0)
    if all(x > 0 for x in amounts):
        return dict(status='undefined', irr=None)          # fees received, nothing funded
    if amounts[0] > 0 or _changes(amounts) > 1:
        running, total = [], 0.0
        for x in amounts:
            total += x
            running.append(total)
        if amounts[0] > 0 or _changes(running) != 1 or total <= 0:
            return dict(status='undefined', irr=None)
    lo, hi = LOW, HIGH
    if present_value(f, lo) * present_value(f, hi) > 0:
        return dict(status='undefined', irr=None)
    for _ in range(200):
        mid = (lo + hi) / 2.0
        if present_value(f, mid) > 0:
            lo = mid
        else:
            hi = mid
        if hi - lo < 1e-13:
            break
    return dict(status='unique', irr=(lo + hi) / 2.0)


def path_return(audit, horizon):
    """Return of the modelled lender on one audited path (batch.audit_path)."""
    result, outcome = audit['result'], audit['outcome']
    if result is None:
        return dict(status='refused', irr=None, funded=0.0, received=0.0, valued_at_horizon=0.0,
                    defaulted=None)
    flows = [(r[0], r[4]) for r in audit['lender_ledger']]
    kept = math.fsum(r[4] for r in audit['lender_ledger'] if r[3] in ('oid_withheld',
                                                                      'upfront_fee_paid'))
    funded = -math.fsum(x for _, x in flows if x < 0) - kept
    received = math.fsum(x for _, x in flows if x > 0) - kept
    valued = 0.0
    if not outcome.defaulted:
        valued = math.fsum(f['lender_share'] * (f['principal'] + f['accrued_pik'])
                           for f in result.closing_state['facilities'].values()
                           if f['active'] and not f['closed'])
        if valued > 1e-9:
            flows = flows + [(horizon, valued)]
    r = dated_irr(flows)
    return dict(r, funded=funded, received=received, valued_at_horizon=valued,
                defaulted=outcome.defaulted)


def lender_returns(contract, batch, recovery_settings, outcomes, progress=None):
    """Path returns of `contract` on every path of `batch`; each replay must equal its batch
    outcome. Returns dict(paths, summary)."""
    rows = []
    n = len(batch.path_ids)
    for i, pid in enumerate(batch.path_ids):
        rows.append(dict(path_return(audit_path(contract, batch, recovery_settings, pid,
                                                expected=outcomes[i]), batch.grid.horizon_end),
                         path_id=pid))
        if progress and (i % 10 == 0 or i == n - 1):
            progress((i + 1) / n)
    return dict(paths=rows, summary=summarize(rows), method=METHOD)


def _quantile(v, q):
    k = (len(v) - 1) * q
    a, b = math.floor(k), math.ceil(k)
    return v[a] + (v[b] - v[a]) * (k - a)


def summarize(rows):
    """Distribution of the path IRRs that exist, with the count of those that do not."""
    irr = sorted(r['irr'] for r in rows if r['irr'] is not None)
    counts = {}
    for r in rows:
        counts[r['status']] = counts.get(r['status'], 0) + 1
    funded = math.fsum(r['funded'] for r in rows)
    out = dict(paths=len(rows), defined=len(irr), status_counts=counts,
               valued_at_horizon_paths=sum(r['valued_at_horizon'] > 1e-9 for r in rows),
               mean=None, median=None, p5=None, p95=None, negative_share=None,
               multiple=None if funded <= 0 else
               math.fsum(r['received'] + r['valued_at_horizon'] for r in rows) / funded)
    if irr:
        out.update(mean=math.fsum(irr) / len(irr), median=_quantile(irr, 0.5),
                   p5=_quantile(irr, 0.05), p95=_quantile(irr, 0.95),
                   negative_share=sum(x < 0 for x in irr) / len(irr))
    return out


__all__ = ['METHOD', 'dated_irr', 'lender_returns', 'net_by_day', 'path_return', 'present_value',
           'summarize']
