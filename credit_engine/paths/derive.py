"""Derived verified path sets: reuse arrays after a non-generating economic change (V0.5.4).

Some economic inputs do not enter path generation at all: opening cash, minimum
cash, tax-loss settings (F1), the recovery assumptions and the refinancing-market
assumptions. Changing only these may reuse the SAME verified arrays instead of
regenerating paths, so results under old and new inputs stay paired path by path.

    derived = derive_path_set(path_set, {'company.opening_cash': 35.0}, reason, analyst)

What is proved before anything is built:
  * only the allowed inputs change (anything else is refused, listing every key);
  * the generation inputs are identical: opening revenue, settings (incl. seed and
    path count), anchors re-derived from the new inputs, and the arrays themselves.
The new path set gets a recomputed input fingerprint, the parent's path-set
fingerprint (the arrays are byte-identical) and a `lineage` record: parent input
and path-set fingerprints, the changes, reason and analyst, and the parent's own
lineage (a chain). It is then fully verified like any other PathSet. Nothing is
regenerated silently and the parent is not modified.
"""
import copy

from ..inputs import anchor_series
from .config import FACTORS
from .generator import canonical_json, sha256

# change key -> path inside metadata['inputs']
DERIVABLE = {
    'company.opening_cash': ('company', 'opening_cash'),
    'company.minimum_cash': ('company', 'minimum_cash'),
    'company.tax_loss_carryforward': ('company', 'tax_loss_carryforward'),
    'scenario.recovery': ('anchor_scenario', 'definition', 'recovery'),
    'scenario.market.refinancing': ('anchor_scenario', 'definition', 'market', 'refinancing'),
}
LINEAGE_KEYS = ('parent_input_fingerprint', 'parent_path_set_fingerprint', 'changes', 'reason',
                'analyst', 'parent_lineage')


class DerivationError(ValueError):
    pass


def lineage_problems(meta):
    """Checks on a stored lineage record (empty list = consistent or no lineage)."""
    lineage = meta.get('lineage')
    if lineage is None:
        return []
    if not isinstance(lineage, dict) or set(lineage) != set(LINEAGE_KEYS):
        return [f'lineage must have exactly the fields {", ".join(LINEAGE_KEYS)}']
    p = []
    if lineage['parent_path_set_fingerprint'] != meta.get('path_set_fingerprint'):
        p.append('lineage parent path_set_fingerprint differs from this path set: a derived '
                 'path set must reuse its parent\'s arrays unchanged')
    if lineage['parent_input_fingerprint'] == meta.get('input_fingerprint'):
        p.append('lineage records no change to the economic inputs')
    changes = lineage['changes']
    if not isinstance(changes, dict) or not changes or set(changes) - set(DERIVABLE):
        p.append(f'lineage changes must be a non-empty subset of {", ".join(DERIVABLE)}')
    for key in ('reason', 'analyst'):
        if not (isinstance(lineage[key], str) and lineage[key].strip()):
            p.append(f'lineage {key} must be non-empty text')
    parent = lineage['parent_lineage']
    if parent is not None:
        p.extend('parent ' + x for x in lineage_problems(dict(
            lineage=parent, path_set_fingerprint=meta.get('path_set_fingerprint'),
            input_fingerprint=lineage['parent_input_fingerprint'])))
    return p


def _set(obj, path, value):
    for k in path[:-1]:
        obj = obj[k]
    if value is None and path[-1] == 'tax_loss_carryforward':
        obj.pop(path[-1], None)            # None removes the block (legacy, as if absent)
    else:
        obj[path[-1]] = copy.deepcopy(value)


def derive_path_set(path_set, changes, reason, analyst):
    """A new verified PathSet with the same arrays and changed non-generating inputs."""
    from .pathset import PathSet
    path_set.require_verified()
    if not isinstance(changes, dict) or not changes:
        raise DerivationError('changes must be a non-empty object of allowed input changes')
    refused = sorted(set(changes) - set(DERIVABLE))
    if refused:
        raise DerivationError(f'these inputs cannot change without regenerating paths: '
                              f'{refused}; derivable: {", ".join(DERIVABLE)}')
    for key, text in (('reason', reason), ('analyst', analyst)):
        if not (isinstance(text, str) and text.strip()):
            raise DerivationError(f'{key} must be non-empty text')
    meta = path_set.metadata                      # a private copy
    parent_inputs = meta['inputs']
    inputs = copy.deepcopy(parent_inputs)
    for key, value in changes.items():
        _set(inputs, DERIVABLE[key], value)
    if canonical_json(inputs) == canonical_json(parent_inputs):
        raise DerivationError('the changes leave the economic inputs unchanged')

    # Prove that generation is unaffected (defence in depth: PathSet verification
    # re-derives every array from the innovations and the new inputs as well).
    if inputs['company']['opening_revenue'] != parent_inputs['company']['opening_revenue'] \
            or inputs['settings'] != parent_inputs['settings']:
        raise DerivationError('generation inputs changed')       # unreachable via DERIVABLE
    years = inputs['forecast_years']
    anchors = anchor_series(dict(forecast_years=years, company=inputs['company']),
                            inputs['anchor_scenario']['definition'])
    if any(list(anchors[f]) != parent_inputs['anchors'][f] for f in FACTORS):
        raise DerivationError('the changes would alter the path anchors')

    meta['inputs'] = inputs
    meta['input_fingerprint'] = sha256(canonical_json(inputs))
    parent_meta = path_set.metadata
    meta['lineage'] = dict(parent_input_fingerprint=parent_meta['input_fingerprint'],
                           parent_path_set_fingerprint=meta['path_set_fingerprint'],
                           changes=copy.deepcopy(changes), reason=reason, analyst=analyst,
                           parent_lineage=parent_meta.get('lineage'))
    return PathSet(meta, path_set.arrays, path_set.path_ids)   # fully verified in __init__
