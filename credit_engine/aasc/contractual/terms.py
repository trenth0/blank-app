"""AASC Tranche V-A: editable alternative term sheets for same-path comparison.

An analyst edits a small, explicit set of facility terms that the canonical contractual engine
already executes and validates. Every edit is a canonical ChangeRequest
(credit_engine.contracts.changes, operation 'set_facility_term', origination context) applied
with apply_change, so the canonical contract validation gate decides validity; nothing is
repaired or clipped here. The resulting ContractVersion is evaluated with evaluate() on the
SAME approved AASC run, so compare_records pairs the two evaluations path by path.

Editable fields (EDITABLE_FIELDS) are limited to executed, validated terms. Excluded on purpose:
amendment and commitment fees, PIK and interest-policy terms
(changed only as a whole provision), principal and sources-and-uses fields (they change the
funding identity), identifiers and facility types, covenants (observation-only in AASC; dated
covenant execution is not validated), and anything the engine does not execute.
"""
import math

from ...comparison.attribution import ChangeGroup
from ...contracts.changes import ChangeRequest, ContractChangeError, apply_change
from .baseline import AascCreditError

EDITABLE_FIELDS = {
    'interest/cash_spread': 'cash spread over the reference rate (decimal, >= 0)',
    'interest/rate_floor': 'floor on the reference rate (decimal, >= 0)',
    'amortization/pct_of_original_per_year': 'scheduled amortization, share of original '
                                             'principal per year (decimal)',
    'maturity_year': 'maturity year (whole number of years after close)',
    'fees/oid_pct': 'original issue discount, share of principal (term loans; decimal)',
    'fees/origination_fee_pct': 'upfront fee paid to lenders, share of principal or, for a '
                                'revolver, of the commitment (decimal)',
    'lender_participation': 'lender share of the facility (decimal, (0, 1])',
}
INTEGER_FIELDS = ('maturity_year',)


def _check(edit):
    if not isinstance(edit, dict) or set(edit) - {'facility_id', 'field', 'value'}:
        raise AascCreditError(f'an edit is {{facility_id, field, value}}, got {edit!r}')
    f, v = edit.get('field'), edit.get('value')
    if f not in EDITABLE_FIELDS:
        raise AascCreditError(f'{f!r} is not an editable term; editable: '
                              + ', '.join(EDITABLE_FIELDS)
                              + ' (other fees, PIK, principal, covenants and identifiers are not '
                                'editable here)')
    if f in INTEGER_FIELDS:
        if type(v) is not int:
            raise AascCreditError(f'{f} must be a whole number, got {v!r}')
    elif not isinstance(v, (int, float)) or isinstance(v, bool) or not math.isfinite(v):
        raise AascCreditError(f'{f} must be a finite number, got {v!r}')
    if not isinstance(edit.get('facility_id'), str) or not edit['facility_id']:
        raise AascCreditError('every edit names a facility_id')


def _request(edit, requested_by, reason):
    return ChangeRequest(operation='set_facility_term', facility_id=edit['facility_id'],
                         field=edit['field'], value=edit['value'], reason=reason,
                         requested_by=requested_by)


def edit_contract(base_version, edits, requested_by, reason):
    """Apply edits in order; return (new ContractVersion, diff) where diff lists
    (path, before, after) over all edits. The base version is never changed."""
    if not (isinstance(requested_by, str) and requested_by.strip()):
        raise AascCreditError('requested_by is required')
    if not (isinstance(reason, str) and reason.strip()):
        raise AascCreditError('a reason is required')
    edits = list(edits)
    if not edits:
        raise AascCreditError('no edits')
    v, diff = base_version, []
    for e in edits:
        _check(e)
        try:
            res = apply_change(v, _request(e, requested_by, reason))
        except ContractChangeError as exc:
            raise AascCreditError(f'the canonical contract gate refused the edit '
                                  f'{e["facility_id"]}/{e["field"]} = {e["value"]!r}: {exc}')
        v = res.after
        diff.extend(tuple(d) for d in res.diff)
    return v, diff


def edit_groups(edits, requested_by, reason):
    """One attribution ChangeGroup per edit (ids g1, g2, ...), for attribute_structures."""
    out = []
    for i, e in enumerate(edits, 1):
        _check(e)
        out.append(ChangeGroup(id=f'g{i}', changes=(_request(e, requested_by, reason),),
                               label=f'{e["facility_id"]} {e["field"]} = {e["value"]}',
                               documentation=reason))
    return out


__all__ = ['EDITABLE_FIELDS', 'edit_contract', 'edit_groups']
