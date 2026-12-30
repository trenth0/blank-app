"""Closing economics: original issue discount (OID) and upfront fees (decision FEE-1).

    OID           term loans. The lender funds principal x (1 - OID); the borrower owes full
                  principal, pays interest on it and repays it.
    upfront fee   any facility. Paid to the lenders in cash at closing: % of funded principal for a
                  term loan, % of the COMMITMENT for a revolver.

Both are the lender's economics at period 0, shared by lender_share like every other cash flow. To
the lender a 2% OID and a 2% fee are the same cash: 98 out, 100 owed.

Who pays (``closing_costs_paid_from``):
    opening_cash        (default) the borrower's opening cash falls by the OID and the fees;
    sources_and_uses    the opening cash entered is already after them (for example the sponsor
                        funded them), so only the lender's return changes.

Not modelled: the borrower's tax deduction for amortized OID and fees (none is taken, which slightly
overstates tax), fees to arrangers or advisers (a use of cash, not lender income: put them in opening
cash), OID or fees on replacement facilities, and any reduction of the claim for unamortized OID in
an insolvency (the claim is full principal). Exposure, LGD and expected loss stay on principal owed.
"""
from .inputs import CLOSING_FROM_CASH, REVOLVER


def facility_charges(terms):
    """(OID, upfront fee) in USD millions for 100% of one original facility."""
    base = terms.commitment if terms.type == REVOLVER else terms.opening_principal
    return terms.opening_principal * terms.oid_pct, base * terms.upfront_fee_pct


def closing_charges(structure):
    """{facility id: dict(oid, upfront_fee)} for facilities that have either; {} when none do."""
    out = {}
    for f in structure.facilities:
        oid, fee = facility_charges(f)
        if oid or fee:
            out[f.id] = dict(oid=oid, upfront_fee=fee)
    return out


def total_charges(structure):
    return sum(x['oid'] + x['upfront_fee'] for x in closing_charges(structure).values())


def cash_paid(structure):
    """Cash that leaves the borrower's opening balance at closing (0 under sources_and_uses)."""
    return total_charges(structure) if structure.closing_costs_paid_from == CLOSING_FROM_CASH else 0.0


def starting_cash(opening_cash, structure):
    """Opening cash after closing costs. Refused, never clipped, when the cash is not there."""
    paid = cash_paid(structure)
    if not paid:
        return opening_cash
    if paid > opening_cash:
        raise ValueError(f'OID and upfront fees of {paid:.4f} USD m exceed opening cash of '
                         f'{opening_cash:.4f} USD m: raise opening cash, lower the fees or set '
                         'closing_costs_paid_from to sources_and_uses')
    return opening_cash - paid
