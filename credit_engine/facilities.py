"""Per-facility balances and priority-based cash allocation.

FacilityTerms (inputs.py) never change. FacilityState holds what changes over
time: principal, the current maturity and pricing (which change after a
refinancing), and whether the facility has been repaid and closed.
"""
from dataclasses import dataclass

from .inputs import REVOLVER, TERM_LOAN

TOLERANCE = 1e-9  # USD millions


@dataclass
class FacilityState:
    terms: object          # FacilityTerms
    principal: float       # funded principal incl. capitalised PIK
    commitment: float      # revolver commitment (0 once closed)
    maturity_year: int
    cash_spread: float
    pik_rate: float
    amortizing: bool       # scheduled amortisation stops after a refinancing
    refinanced: bool = False
    closed: bool = False

    @property
    def id(self):
        return self.terms.id

    @property
    def is_revolver(self):
        return self.terms.type == REVOLVER

    def copy(self):
        return FacilityState(**self.__dict__)


def opening_states(structure):
    return [FacilityState(terms=f, principal=f.opening_principal,
                          commitment=f.commitment if f.type == REVOLVER else 0.0,
                          maturity_year=f.maturity_year, cash_spread=f.cash_spread,
                          pik_rate=f.pik_rate, amortizing=f.type == TERM_LOAN)
            for f in structure.facilities]


def allocate(amount, claims):
    """Pay up to `amount` across claims in priority order.

    `claims` is a list of (key, priority, amount_owed). Lower priority numbers
    are paid first; claims with the same priority share pro rata. Returns
    {key: amount_paid}. Never pays more than owed or more than `amount`.
    """
    paid = {key: 0.0 for key, _, _ in claims}
    remaining = max(0.0, amount)
    for priority in sorted({p for _, p, _ in claims}):
        tier = [(k, owed) for k, p, owed in claims if p == priority and owed > 0]
        owed_total = sum(owed for _, owed in tier)
        if owed_total <= 0:
            continue
        share = min(1.0, remaining / owed_total)
        for k, owed in tier:
            paid[k] = owed * share
        remaining -= owed_total * share
        if remaining <= TOLERANCE:
            break
    return paid
