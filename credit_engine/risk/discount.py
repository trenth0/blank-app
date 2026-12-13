"""Optional discounted economic loss, decision F6 (approved 2026-12-13, V0.5.5).

Nominal expected loss stays the PRIMARY measure. This module adds an optional
economic view using two analyst assumptions (not calibrated, not market data):

    recovery_delay_years  δ >= 0   years from the default year-end to recovery
    discount_rate         r >= 0   one fixed annual rate (no floating-rate curve)

For each path with a borrower proxy default in year τ, EAD and nominal recovery
R taken unchanged from the V0.3 recovery waterfall:

    PV recovery at default          R_PV   = R / (1 + r)^δ
    economic loss at default        L_D    = EAD - R_PV          (>= nominal loss)
    PV at the analysis date (t=0)   L_0    = L_D / (1 + r)^τ

Aggregates (N = all paths, D = borrower-default paths):
    economic LGD (exposure-weighted) = Σ_D L_D / Σ_D EAD
    expected economic loss at default = Σ L_D / N = PD × conditional EAD × economic LGD
    expected PV economic loss         = Σ L_0 / N

No double counting: EAD contains only unpaid interest accrued BEFORE the default
year-end; no post-default interest is added to the claim, so discounting is the
only allowance for the time value of the workout. Dated recovery cash flows
(several recovery dates) and floating contractual discount rates are deferred.
The same formulas are applied to the lender's share (lender EAD and recovery).
Hand example (docs/V05_RISK_PROPOSAL.md §4): EAD 100, R 60, δ 2, r 10%:
R_PV 49.587, L_D 50.413, economic LGD 50.41%; τ 3: L_0 37.88.
"""
import math

from .aggregate import IDENTITY_RTOL, undefined, value
from .uncertainty import RiskSettingsError

ECONOMIC_LOSS_KEYS = ('recovery_delay_years', 'discount_rate')
NOTES = (
    'Optional economic view; nominal expected loss remains the primary measure.',
    'Recovery delay and discount rate are analyst assumptions, not calibrated or market data.',
    'One recovery date per default (no dated recovery cash flows); one fixed discount rate.',
    'No post-default interest is added to exposure; discounting is the only time-value '
    'allowance for the workout period (no double counting).',
)


def validate_economic_loss_settings(s):
    if not isinstance(s, dict):
        raise RiskSettingsError('economic_loss must be an object with recovery_delay_years '
                                'and discount_rate')
    unknown = sorted(set(s) - set(ECONOMIC_LOSS_KEYS))
    missing = sorted(set(ECONOMIC_LOSS_KEYS) - set(s))
    if unknown or missing:
        raise RiskSettingsError(f'economic_loss needs exactly {", ".join(ECONOMIC_LOSS_KEYS)}'
                                f' (unknown: {unknown}, missing: {missing})')
    out = {}
    for k in ECONOMIC_LOSS_KEYS:
        v = s[k]
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) \
                or v < 0:
            raise RiskSettingsError(f'economic_loss {k} must be a finite number >= 0, got {v!r}')
        out[k] = float(v)
    if out['discount_rate'] > 1:
        raise RiskSettingsError('economic_loss discount_rate is a decimal (0.10 = 10%); '
                                f'got {out["discount_rate"]}')
    return out


def path_economic_loss(ead, recovery, default_year, delay, rate):
    """(PV recovery at default, economic loss at default, PV loss at t=0) for one path."""
    pv_recovery = recovery / (1.0 + rate) ** delay
    at_default = ead - pv_recovery
    return pv_recovery, at_default, at_default / (1.0 + rate) ** default_year


def _level(defaults, n, ead_key, rec_key, loss_key, s):
    delay, rate = s['recovery_delay_years'], s['discount_rate']
    total_ead = total_pv_rec = total_d = total_0 = total_nominal = 0.0
    for o in defaults:
        ead, rec = getattr(o, ead_key), getattr(o, rec_key)
        pv_rec, l_d, l_0 = path_economic_loss(ead, rec, o.default_year, delay, rate)
        total_ead += ead
        total_pv_rec += pv_rec
        total_d += l_d
        total_0 += l_0
        total_nominal += getattr(o, loss_key)
    k = len(defaults)
    lgd = (undefined('no_defaults') if k == 0 else
           value(total_d / total_ead) if total_ead > 0 else
           undefined('zero_total_default_exposure'))
    el_d = total_d / n
    if total_ead > 0:
        product = (k / n) * (total_ead / k) * lgd['value']
        identity = dict(holds=abs(el_d - product) <= IDENTITY_RTOL * max(abs(el_d), 1e-300),
                        expected_loss=el_d, product=value(product), difference=el_d - product)
    else:
        identity = dict(holds=el_d == 0.0, expected_loss=el_d,
                        product=undefined('no_defaults' if k == 0 else
                                          'zero_total_default_exposure'))
    return dict(default_count=k, total_exposure_at_default=total_ead,
                total_pv_recovery_at_default=total_pv_rec,
                total_economic_loss_at_default=total_d,
                economic_lgd_exposure_weighted=lgd,
                expected_economic_loss_at_default=el_d,
                expected_pv_economic_loss=total_0 / n,
                nominal_expected_loss=total_nominal / n,
                identity=identity)


def economic_loss(outcome_set, s):
    """Economic-loss metrics (JSON-able) for an OutcomeSet under validated settings `s`."""
    outs = outcome_set.outcomes
    n = len(outs)
    defaults = [o for o in outs if o.defaulted]
    return dict(
        settings=dict(s), notes=list(NOTES),
        borrower=_level(defaults, n, 'borrower_ead', 'recovery_value', 'claim_loss', s),
        lender=_level(defaults, n, 'lender_ead', 'lender_recovery_value', 'lender_claim_loss', s))
