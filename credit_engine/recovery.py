"""Recovery at a modeled default: valuation and creditor waterfall.

    enterprise value (EV)  = EBITDA basis x recovery multiple
        EBITDA basis: max(0, default-year EBITDA)   (method default_year_ebitda)
                      analyst normalized EBITDA      (method normalized_ebitda)
    distributable value    = max(0, EV x (1 - restructuring_cost_pct)
                                    + cash above minimum - priority claims)

Distributable value is paid to facilities by recovery_priority (1 first).
Facilities with the same priority share pro rata to their claims. Anything
left over is residual equity value.

Claims (exposure at default, EAD) per facility = principal outstanding
(including capitalised PIK and any principal that fell due but was not paid)
+ cash interest and fees due but unpaid. Accrued interest appears once only.

Per facility:
    recovery rate  = recovery / EAD
    LGD            = 1 - recovery rate
    claim loss     = EAD - recovery                    (includes unpaid interest)
    principal loss = max(0, principal - recovery)      (recoveries applied to
                                                        principal first)
    lender amounts = facility amounts x lender_share

This is a simplified absolute-priority model with one common pool of value.
It ignores separate collateral pools, guarantees, structural subordination,
plan negotiations and the time value of a workout. See docs/METHODOLOGY.md.
"""
from .facilities import allocate
from .inputs import RECOVERY_NORMALIZED_EBITDA


def enterprise_value(ebitda, recovery):
    if recovery.method == RECOVERY_NORMALIZED_EBITDA:
        basis = recovery.normalized_ebitda
    else:
        basis = max(0.0, ebitda)
    return basis * recovery.multiple


def distributable_value(ev, excess_cash, recovery):
    return max(0.0, ev * (1 - recovery.restructuring_cost_pct) + max(0.0, excess_cash)
               - recovery.priority_claims)


def distribute(value, claims):
    """Absolute-priority waterfall.

    claims: list of dicts with keys id, recovery_priority, principal,
    unpaid_interest, lender_share. Returns (per-facility results, residual equity).
    """
    eads = {c['id']: c['principal'] + c['unpaid_interest'] for c in claims}
    paid = allocate(value, [(c['id'], c['recovery_priority'], eads[c['id']]) for c in claims])
    results = {}
    for c in claims:
        ead, rec, share = eads[c['id']], paid[c['id']], c['lender_share']
        rate = rec / ead if ead > 0 else None
        principal_loss = max(0.0, c['principal'] - rec)
        results[c['id']] = dict(
            exposure_at_default=ead, recovery_value=rec, recovery=rate,
            lgd=1 - rate if rate is not None else None,
            claim_loss=ead - rec, principal_loss=principal_loss,
            lender_exposure_at_default=ead * share, lender_recovery_value=rec * share,
            lender_claim_loss=(ead - rec) * share, lender_principal_loss=principal_loss * share)
    residual = max(0.0, value - sum(paid.values()))
    return results, residual
