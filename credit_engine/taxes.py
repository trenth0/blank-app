"""Tax-loss (NOL) carryforward, decision F1 (approved 2026-12-13, V0.5.2).

Tax assumptions are ECONOMIC inputs (company block), not contract terms. They
are synthetic, jurisdiction-neutral modelling assumptions, not tax advice.

Modes (company.tax_loss_carryforward):
    absent or {"mode": "legacy_none"}
        No carryforward: taxes = max(0, taxable income) x rate, exactly as V0.3.
    {"mode": "carryforward", "opening_balance": x, "utilization_cap_pct": c,
     "expiry_years": null}
        Indefinite carryforward. Opening balance x >= 0 is available from year 1.
    {"mode": "carryforward", "utilization_cap_pct": c, "expiry_years": n,
     "opening_vintages": [{"generated_year": v <= 0, "amount": a >= 0}, ...],
     "utilization_order": "oldest_first"}
        Losses expire. A loss generated in year v can be used in years
        v+1 .. v+n and expires at the end of year v+n after that year's use.

Each year (carryforward mode), on the path's own history:
    taxable income   = as in V0.3 (EBITDA - other cash costs - tax D&A
                       - cash interest - fees - PIK)
    NOL used         = min(NOL available, c x max(0, taxable income)),
                       oldest vintage first
    taxable after NOL = taxable income - NOL used
    taxes            = max(0, taxable after NOL) x rate
    a negative taxable income adds a new vintage (generated year = this year)
    no refunds and no carryback.
Roll-forward: closing = opening + generated - used - expired.

Interest-deductibility limits and PIK tax timing are deferred (PIK is deducted
when accrued, K7).
"""
from dataclasses import dataclass

LEGACY_NONE = 'legacy_none'
CARRYFORWARD = 'carryforward'
OLDEST_FIRST = 'oldest_first'


@dataclass(frozen=True)
class TaxLossSettings:
    mode: str = LEGACY_NONE
    utilization_cap_pct: float = 1.0
    expiry_years: int = None              # None = indefinite
    opening_vintages: tuple = ()          # ((generated_year, amount), ...), oldest first


LEGACY = TaxLossSettings()


def build_tax_loss(block):
    """Settings from a validated company.tax_loss_carryforward block (or None)."""
    if block is None or block['mode'] == LEGACY_NONE:
        return LEGACY
    if block.get('expiry_years') is None:
        vintages = ((0, float(block['opening_balance'])),)
    else:
        vintages = tuple(sorted((v['generated_year'], float(v['amount']))
                                for v in block['opening_vintages']))
    return TaxLossSettings(CARRYFORWARD, float(block['utilization_cap_pct']),
                           block.get('expiry_years'), vintages)


def tax_loss_mode(company_block):
    """The mode recorded in a stored company block ('legacy_none' if absent)."""
    return (company_block.get('tax_loss_carryforward') or {}).get('mode', LEGACY_NONE)


def opening_state(settings):
    """Per-path NOL state: list of [generated_year, remaining], oldest first."""
    return [[v, a] for v, a in settings.opening_vintages]


def apply_year(settings, state, year, taxable_income, rate):
    """One year of tax. Returns (taxes, NOL fields dict, new state).

    `state` is not modified. Legacy mode reproduces the V0.3 calculation exactly.
    """
    if settings.mode == LEGACY_NONE:
        fields = dict(nol_opening=0.0, nol_generated=0.0, nol_used=0.0, nol_expired=0.0,
                      nol_closing=0.0, taxable_income_after_nol=taxable_income)
        return max(0.0, taxable_income) * rate, fields, state
    vintages = [list(v) for v in state]
    opening = sum(a for _, a in vintages)
    limit = settings.utilization_cap_pct * max(0.0, taxable_income)
    used = 0.0
    for v in vintages:                     # oldest first
        take = min(v[1], limit - used)
        if take <= 0.0:
            break
        v[1] -= take
        used += take
    after = taxable_income - used
    taxes = max(0.0, after) * rate
    expired = 0.0
    if settings.expiry_years is not None:
        keep = []
        for v in vintages:
            if v[0] + settings.expiry_years <= year:
                expired += v[1]
            else:
                keep.append(v)
        vintages = keep
    vintages = [v for v in vintages if v[1] > 0.0]
    generated = max(0.0, -taxable_income)
    if generated > 0.0:
        vintages.append([year, generated])
    fields = dict(nol_opening=opening, nol_generated=generated, nol_used=used,
                  nol_expired=expired, nol_closing=sum(a for _, a in vintages),
                  taxable_income_after_nol=after)
    return taxes, fields, vintages
