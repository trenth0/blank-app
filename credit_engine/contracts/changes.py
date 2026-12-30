"""Structured change requests on contract versions.

Every change:
  * is one typed operation (no free-form edits) with a reason and requester;
  * is applied to a COPY, producing a new immutable child version whose parent is
    the original's version fingerprint (the original never changes);
  * is validated by the full schema, then checked so that ONLY the targeted terms
    changed (the before/after diff must lie under the operation's target);
  * can only touch contract terms: operating forecasts, economic inputs and saved
    path sets are not addressable;
  * records whether it is an ORIGINATION change (deal terms before funding) or a
    contractual AMENDMENT effective during a simulated investment (not executable
    until V0.8);
  * flags economic dependencies (e.g. sources and uses when funded debt or
    origination fees change) as open dependencies instead of silently changing
    opening cash or any saved path set.

Operations:
  set_facility_term(facility_id, field, value)      e.g. field "interest/cash_spread",
                                                    "principal/opening_funded"
  set_interest_provision(facility_id, interest)     replace the interest block (e.g. PIK)
  add_covenant(covenant) / remove_covenant(covenant_id)
  set_covenant_threshold(covenant_id, threshold)
  set_default_remedy(field=remedy, payload)         state, change or (payload None) remove one
                                                    default remedy (RMD-1)
  replace_structure(terms)                          replace the complete deal structure;
                                                    the only way to change facility order
  resolve_dependency(dependency_id, payload)        record how an open economic dependency
                                                    was resolved (V0.5.4): payload =
                                                    {method, economic_inputs_fingerprint,
                                                    analyst, reason, assumption?}. Terms
                                                    do not change; the version moves to
                                                    schema V05-CONTRACT-2.

Facility order (revolver draw order, Q7) appears in every diff as
'/terms/facility_order'. A targeted operation that would change it is refused by the
stray-change guard; a deliberate reorder through replace_structure is disclosed in
the diff and in the change log as 'facility_order_change' (V042-R02).
"""
from dataclasses import dataclass, field as dc_field
from typing import Any

from ..remedies import KINDS as REMEDY_KINDS
from .schema import (CONTRACT_SCHEMA_V2, FACILITY_ORDER_PATH, ContractValidationError, flatten,
                     resolve)
from .version import ContractVersion

OPERATIONS = ('set_facility_term', 'set_interest_provision', 'add_covenant', 'remove_covenant',
              'set_covenant_threshold', 'set_default_remedy', 'replace_structure', 'resolve_dependency')
PROTECTED_FACILITY_FIELDS = ('id', 'type')
# OID and origination fees are executed (FEE-1): terms.closing_costs_paid_from says whether they
# come out of opening cash, so changing them leaves nothing unreconciled.
SOURCES_AND_USES_FIELDS = ('principal/opening_funded',)
OPTIONAL_ZERO_FIELDS = ('fees/oid_pct',)      # absent from normalized terms when zero


class ContractChangeError(ValueError):
    pass


@dataclass(frozen=True)
class ChangeRequest:
    operation: str
    reason: str
    requested_by: str
    context: str = 'origination'          # or 'amendment'
    effective_year: Any = None            # required for amendments
    facility_id: Any = None
    field: Any = None
    value: Any = None
    covenant_id: Any = None
    payload: Any = dc_field(default=None)  # interest block / covenant / terms / resolution
    dependency_id: Any = None              # resolve_dependency


@dataclass(frozen=True)
class ChangeResult:
    before: ContractVersion
    after: ContractVersion
    diff: tuple            # ((path, before_value, after_value), ...) sorted by path
    dependencies: tuple    # new dependency records raised by this change
    change_kind: str       # 'origination' or 'amendment'


def _facility(terms, fid):
    match = [f for f in terms['facilities'] if f['id'] == fid]
    if not match:
        raise ContractChangeError(f'unknown facility {fid!r}')
    return match[0]


def _covenant_index(terms, cid):
    for n, c in enumerate(terms['covenants']):
        if c['id'] == cid:
            return n
    raise ContractChangeError(f'unknown covenant {cid!r}')


def _apply(terms, ch):
    """Mutate a copy of the terms; return the allowed diff prefix."""
    op = ch.operation
    if op == 'set_facility_term':
        f = _facility(terms, ch.facility_id)
        if not isinstance(ch.field, str) or not ch.field:
            raise ContractChangeError('set_facility_term needs a field such as "interest/cash_spread"')
        parts = ch.field.split('/')
        if parts[0] in PROTECTED_FACILITY_FIELDS:
            raise ContractChangeError(f'"{parts[0]}" cannot be changed; replace the structure instead')
        if ch.field == 'interest/policy' or parts[0] == 'interest' and parts[-1] in (
                'policy', 'pik_rate', 'toggle_condition', 'max_toggle_periods',
                'when_capacity_exhausted', 'capitalization_restriction'):
            raise ContractChangeError('PIK and interest-policy terms change only through '
                                      'set_interest_provision (the provision is changed as a whole)')
        found, _ = resolve(terms, f'/terms/facilities/{ch.facility_id}/{ch.field}')
        if not found and ch.field not in OPTIONAL_ZERO_FIELDS:
            raise ContractChangeError(f'facility {ch.facility_id} has no term {ch.field!r}')
        node = f
        for p in parts[:-1]:
            node = node[p]
        node[parts[-1]] = ch.value
        return f'/terms/facilities/{ch.facility_id}/{ch.field}'
    if op == 'set_interest_provision':
        f = _facility(terms, ch.facility_id)
        if not isinstance(ch.payload, dict):
            raise ContractChangeError('set_interest_provision needs the complete interest block')
        f['interest'] = dict(ch.payload)
        return f'/terms/facilities/{ch.facility_id}/interest'
    if op == 'add_covenant':
        if not isinstance(ch.payload, dict) or 'id' not in ch.payload:
            raise ContractChangeError('add_covenant needs a covenant object with an id')
        if any(c['id'] == ch.payload['id'] for c in terms['covenants']):
            raise ContractChangeError(f'covenant {ch.payload["id"]!r} already exists')
        terms['covenants'].append(dict(ch.payload))
        return f'/terms/covenants/{ch.payload["id"]}'
    if op == 'remove_covenant':
        del terms['covenants'][_covenant_index(terms, ch.covenant_id)]
        return f'/terms/covenants/{ch.covenant_id}'
    if op == 'set_covenant_threshold':
        terms['covenants'][_covenant_index(terms, ch.covenant_id)]['threshold'] = ch.value
        return f'/terms/covenants/{ch.covenant_id}/threshold'
    if op == 'set_default_remedy':
        if ch.field not in REMEDY_KINDS:
            raise ContractChangeError(f'unknown remedy {ch.field!r}; known: '
                                      f'{", ".join(REMEDY_KINDS)}')
        block = dict(terms.get('default_remedies') or {})
        if ch.payload is None:
            block.pop(ch.field, None)
        elif isinstance(ch.payload, dict):
            block[ch.field] = dict(ch.payload)
        else:
            raise ContractChangeError('set_default_remedy needs the complete terms of the remedy')
        terms.pop('default_remedies', None)
        if block:
            terms['default_remedies'] = block
        return f'/terms/default_remedies/{ch.field}'
    if op == 'replace_structure':
        if not isinstance(ch.payload, dict):
            raise ContractChangeError('replace_structure needs a complete terms object')
        terms.clear()
        terms.update(ch.payload)
        return '/terms'
    raise ContractChangeError(f'unknown operation {op!r}; supported: {", ".join(OPERATIONS)}')


def _total_funded(terms):
    return sum(f['principal']['opening_funded'] for f in terms['facilities'])


def apply_change(version, change):
    """Apply one ChangeRequest; return a ChangeResult (the original is unchanged)."""
    version.require_valid()
    if change.operation not in OPERATIONS:
        raise ContractChangeError(f'unknown operation {change.operation!r}')
    if not (isinstance(change.reason, str) and change.reason.strip()):
        raise ContractChangeError('every change needs a reason')
    if not (isinstance(change.requested_by, str) and change.requested_by.strip()):
        raise ContractChangeError('every change needs requested_by')
    if change.context not in ('origination', 'amendment'):
        raise ContractChangeError('context must be "origination" or "amendment"')
    if change.context == 'amendment' and not (isinstance(change.effective_year, int)
                                              and change.effective_year >= 1):
        raise ContractChangeError('an amendment needs effective_year (the year it takes effect '
                                  'during the simulated investment)')
    if change.context == 'origination' and change.effective_year is not None:
        raise ContractChangeError('origination changes have no effective_year')
    if version.context == 'amendment' and change.context == 'origination':
        raise ContractChangeError('cannot apply an origination change on top of an amendment; '
                                  'branch from the origination version instead')

    if change.operation == 'resolve_dependency':
        return _resolve_dependency(version, change)

    doc = version.document()
    before_terms = doc['terms']
    new_terms = version.terms
    prefix = _apply(new_terms, change)
    n = version.version_number + 1

    before_flat, after_flat = flatten(before_terms), flatten(new_terms)
    changed_paths = sorted(p for p in set(before_flat) | set(after_flat)
                           if before_flat.get(p, '<absent>') != after_flat.get(p, '<absent>'))

    dependencies = []
    try:
        funded_changed = _total_funded(new_terms) != _total_funded(before_terms)
    except (KeyError, TypeError):
        funded_changed = False   # invalid terms: rejected by validation below
    if funded_changed or any(p.endswith(f) for p in changed_paths for f in SOURCES_AND_USES_FIELDS):
        dependencies.append(dict(
            id=f'v{n}-sources-and-uses', kind='sources_and_uses', change=n,
            description=('Funded debt changed. The opening cash, transaction '
                         'sources and uses and any saved path set were NOT changed. Confirm whether '
                         'the change alters opening cash or other economic inputs before relying '
                         'on results.')))

    doc['terms'] = new_terms
    if new_terms.get('default_remedies') or any(
            (f.get('fees') or {}).get('oid_pct') for f in new_terms.get('facilities') or []
           if isinstance(f, dict)):
        doc['contract_schema_version'] = CONTRACT_SCHEMA_V2     # need the newer schema
    ver = doc['version']
    ver.update(number=n, parent_version_fingerprint=version.version_fingerprint,
               context=change.context, effective_year=change.effective_year,
               description=change.reason)
    ver['change_log'].append(dict(
        version=n, operation=change.operation, target=prefix, reason=change.reason,
        requested_by=change.requested_by, context=change.context,
        effective_year=change.effective_year, changed_paths=changed_paths))
    if FACILITY_ORDER_PATH in changed_paths:      # draw order is economic (Q7, V042-R02)
        ver['change_log'][-1]['facility_order_change'] = dict(
            before=before_flat.get(FACILITY_ORDER_PATH), after=after_flat.get(FACILITY_ORDER_PATH))
    ver['open_dependencies'] = ver['open_dependencies'] + dependencies
    # Provenance stays attached to the source document; records for changed terms are
    # kept but marked superseded. Overrides of changed terms are superseded by the change.
    for p in doc['provenance']:
        if p.get('superseded_in_version') is None and any(
                p['term_path'] == c or p['term_path'].startswith(c + '/') or c.startswith(p['term_path'] + '/')
                for c in changed_paths):
            p['superseded_in_version'] = n
    for i in doc['issues']:
        if i.get('superseded_in_version') is None and any(
                i['term_path'] == c or i['term_path'].startswith(c + '/') or c.startswith(i['term_path'] + '/')
                for c in changed_paths):
            i['superseded_in_version'] = n     # kept; never auto-resolved
    kept, superseded = [], []
    for o in doc['overrides']:
        (superseded if o['term_path'] in changed_paths else kept).append(o)
    doc['overrides'] = kept
    if superseded:
        ver['change_log'][-1]['superseded_overrides'] = superseded

    try:
        after = ContractVersion(doc)
    except ContractValidationError as exc:
        raise ContractChangeError(f'the change would produce an invalid contract: {exc.errors}') from None

    after_flat = flatten(after.document()['terms'])
    diff = tuple((p, before_flat.get(p), after_flat.get(p))
                 for p in sorted(set(before_flat) | set(after_flat))
                 if before_flat.get(p, '<absent>') != after_flat.get(p, '<absent>'))
    if not diff:
        raise ContractChangeError('the change has no effect on the contract terms')
    stray = [p for p, _, _ in diff if not (p == prefix or p.startswith(prefix + '/'))]
    if stray:
        raise ContractChangeError(f'the change altered terms outside its target {prefix}: {stray}')
    return ChangeResult(before=version, after=after, diff=diff,
                        dependencies=tuple(dependencies), change_kind=change.context)


def _resolve_dependency(version, change):
    """Record a dependency resolution. Contract terms are unchanged (empty diff); the
    resolution is bound to the economic-input fingerprint it was made for, so it does
    not carry over to other economic inputs. Analyst identity is recorded, not
    authenticated (authentication must live outside the document; future work)."""
    if change.context != 'origination':
        raise ContractChangeError('dependency resolutions are recorded on origination versions')
    if not isinstance(change.payload, dict):
        raise ContractChangeError('resolve_dependency needs a resolution object as payload')
    doc = version.document()
    ver = doc['version']
    match = [d for d in ver['open_dependencies'] if d['id'] == change.dependency_id]
    if not match:
        raise ContractChangeError(f'unknown dependency {change.dependency_id!r}')
    if 'resolution' in match[0]:
        raise ContractChangeError(f'dependency {change.dependency_id!r} is already resolved; '
                                  'a new resolution needs a new dependency record')
    match[0]['resolution'] = dict(change.payload)
    n = version.version_number + 1
    doc['contract_schema_version'] = CONTRACT_SCHEMA_V2
    ver.update(number=n, parent_version_fingerprint=version.version_fingerprint,
               context='origination', effective_year=None, description=change.reason)
    ver['change_log'].append(dict(
        version=n, operation='resolve_dependency',
        target=f'/version/open_dependencies/{change.dependency_id}', reason=change.reason,
        requested_by=change.requested_by, context='origination', effective_year=None,
        changed_paths=[]))
    try:
        after = ContractVersion(doc)
    except ContractValidationError as exc:
        raise ContractChangeError(f'invalid resolution: {exc.errors}') from None
    if after.terms_fingerprint != version.terms_fingerprint:
        raise ContractChangeError('resolving a dependency must not change contract terms')
    return ChangeResult(before=version, after=after, diff=(), dependencies=(),
                        change_kind='origination')
