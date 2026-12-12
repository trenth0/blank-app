"""Per-facility balances, replacement facilities and priority-based allocation.

FacilityTerms (inputs.py) never change. FacilityState holds what changes over
time: funded principal, commitment and whether the facility is closed.

Refinancing never re-prices or extends an existing facility. The original
facility is repaid (from replacement proceeds and/or cash) and closed, so its
lenders exit at par. The replacement is a NEW facility with its own terms,
maturity and lender share (default 0%: our lender does not automatically
invest in the replacement).
"""
from dataclasses import dataclass, replace

from .inputs import REVOLVER, TERM_LOAN

TOLERANCE = 1e-9  # USD millions


@dataclass
class FacilityState:
    terms: object          # FacilityTerms
    principal: float       # funded principal incl. capitalised PIK
    commitment: float      # revolver commitment (0 once closed)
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
                          commitment=f.commitment if f.type == REVOLVER else 0.0)
            for f in structure.facilities]


def can_be_replaced(state, market):
    """Whether replacement financing is available for this facility at all."""
    if not market.available:
        return False
    if state.is_revolver:
        return state.terms.replacement.renew
    return True


def replacement_commitment(state):
    r = state.terms.replacement
    return r.commitment if r.commitment is not None else state.terms.commitment


def make_replacement(state, year, funded, market, forecast_years):
    """New FacilityState replacing `state` at the end of `year`.

    Seniority, repayment priority, rate floor and sweep eligibility are
    inherited. Pricing and tenor: term loans use the market refinancing
    spread and term; revolvers use their renewal assumptions (defaulting to
    the market). No PIK and no scheduled amortisation on replacements.
    """
    t, r = state.terms, state.terms.replacement
    if state.is_revolver:
        commitment = replacement_commitment(state)
        spread = r.spread if r.spread is not None else market.spread
        fee = r.commitment_fee if r.commitment_fee is not None else t.commitment_fee
        term = r.term_years if r.term_years is not None else market.term_years
    else:
        commitment, spread, fee, term = funded, market.spread, 0.0, market.term_years
    terms = replace(
        t, id=f'{t.id}_r{year}', label=f'Replacement for {t.id} (year {year})',
        opening_principal=funded, commitment=commitment, cash_spread=spread, pik_rate=0.0,
        amortization_pct=(0.0,) * forecast_years, maturity_year=year + term,
        commitment_fee=fee, lender_share=r.lender_share, replaces=t.id, created_year=year,
        replacement=replace(r, lender_share=0.0))  # later replacements: lender opts in again
    return FacilityState(terms=terms, principal=funded,
                         commitment=commitment if state.is_revolver else 0.0)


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


__all__ = ['FacilityState', 'TERM_LOAN', 'REVOLVER', 'TOLERANCE', 'allocate', 'can_be_replaced',
           'make_replacement', 'opening_states', 'replacement_commitment']
