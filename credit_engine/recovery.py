"""Lender recovery at a modeled default.

Method (V0.2, deliberately simple; alternatives in docs/METHODOLOGY.md):

    enterprise value  = max(0, EBITDA in default year) x recovery_multiple x (1 - haircut)
    value available   = enterprise value + cash above minimum_cash
    exposure (EAD)    = debt principal outstanding + interest due but unpaid
    recovery value    = min(EAD, value available)
    recovery rate     = recovery value / EAD          (0% to 100%)
    LGD               = 1 - recovery rate
    lender loss       = EAD - recovery value

The term loan and revolver rank equally (same recovery rate). Negative EBITDA
gives zero enterprise value; it never reduces the value of cash.
"""


def recovery_at_default(ebitda, excess_cash, exposure_at_default, valuation):
    """Return recovery metrics, or None values when there is no exposure."""
    if exposure_at_default <= 0:
        return dict(enterprise_value=None, recovery_value=None, recovery=None,
                    lgd=None, lender_loss=None)
    enterprise_value = (max(0.0, ebitda) * valuation.recovery_multiple
                        * (1 - valuation.recovery_ev_haircut))
    available = enterprise_value + max(0.0, excess_cash)
    recovery_value = min(exposure_at_default, available)
    recovery = recovery_value / exposure_at_default
    return dict(enterprise_value=enterprise_value, recovery_value=recovery_value,
                recovery=recovery, lgd=1 - recovery,
                lender_loss=exposure_at_default - recovery_value)
