"""What kind of comparison two OutcomeSets support (V0.5.4).

Paired comparisons need the SAME operating and market paths: two outcome sets on
different arrays are refused, because path-by-path differences would mix sampling
noise with the effect being studied. On the same arrays:

    pure_contract                 same economic inputs, different contract terms:
                                  differences are caused by the contract alone
    contract_and_economic_input   both changed (e.g. more debt AND reconciled
                                  opening cash): differences are joint effects
    economic_input                same terms, different non-generating economic
                                  inputs (a derived path set, e.g. new recovery
                                  assumptions)
    identical                     nothing differs

Pairing rules (V05-R02); anything else raises PairingError:
  * same path arrays (path-set fingerprint) and the same ordered path ids;
  * the same outcome format, risk methodology, engine model, path methodology,
    horizon and path count;
  * same economic inputs  -> the path-set INPUT fingerprints must also be equal
    (same arrays generated from different inputs, e.g. another anchor scenario
    identity, are refused);
  * different economic inputs -> the path-set input fingerprints must differ AND be
    linked by recorded derivation lineage (one derived from the other, or both from
    a common verified parent), proving the same generation basis.

This only classifies; paired-comparison statistics are V0.6 (not approved).
"""


class PairingError(ValueError):
    pass


PURE_CONTRACT = 'pure_contract'
CONTRACT_AND_ECONOMIC = 'contract_and_economic_input'
ECONOMIC = 'economic_input'
IDENTICAL = 'identical'


VERSION_KEYS = ('format_version', 'risk_methodology_version', 'engine_model_version',
                'horizon_years', 'path_count')


def _ancestors(path_set_meta):
    """Input fingerprints of every recorded ancestor (derivation lineage chain)."""
    out, lineage = set(), path_set_meta.get('lineage')
    while lineage:
        out.add(lineage['parent_input_fingerprint'])
        lineage = lineage.get('parent_lineage')
    return out


def _linked(pa, pb):
    fa, fb = pa['input_fingerprint'], pb['input_fingerprint']
    anc_a, anc_b = _ancestors(pa), _ancestors(pb)
    return fb in anc_a or fa in anc_b or bool(anc_a & anc_b)


def classify_comparison(a, b):
    """Classify the comparison of OutcomeSets `a` and `b`; raise PairingError unless
    they are compatible and on the same verified generation basis (see module doc)."""
    ma, mb = a.metadata, b.metadata
    pa, pb = ma['path_set'], mb['path_set']
    if pa['path_set_fingerprint'] != pb['path_set_fingerprint']:
        raise PairingError('outcome sets use different path arrays (path-set fingerprints '
                           'differ): a paired comparison is not possible; evaluate both on the '
                           'same verified path set, or on a derived path set with lineage')
    mismatched = [k for k in VERSION_KEYS if ma[k] != mb[k]]
    if pa['methodology_version'] != pb['methodology_version']:
        mismatched.append('path_set.methodology_version')
    if mismatched:
        raise PairingError(f'outcome sets are not compatible: {mismatched} differ')
    if [o.path_id for o in a.outcomes] != [o.path_id for o in b.outcomes]:
        raise PairingError('outcome sets do not have the same ordered path ids')
    terms = ma['contract']['terms_fingerprint'] != mb['contract']['terms_fingerprint']
    economic = ma['economic_inputs_fingerprint'] != mb['economic_inputs_fingerprint']
    same_inputs = pa['input_fingerprint'] == pb['input_fingerprint']
    if not economic and not same_inputs:
        raise PairingError('same economic inputs but different path-set input fingerprints: '
                           'the arrays were not produced from the same recorded generation '
                           'inputs; a pure-contract comparison is not established')
    if economic and same_inputs:
        raise PairingError('economic inputs differ although the path-set inputs are identical '
                           '(inconsistent outcome metadata)')
    if economic and not _linked(pa, pb):
        raise PairingError('economic inputs differ but the path sets are not linked by recorded '
                           'derivation lineage; use derive_path_set to change economic inputs '
                           'on the same verified paths')
    kind = (CONTRACT_AND_ECONOMIC if terms and economic else PURE_CONTRACT if terms
            else ECONOMIC if economic else IDENTICAL)
    return dict(
        kind=kind, path_set_fingerprint=pa['path_set_fingerprint'],
        path_set_input_fingerprints=dict(a=pa['input_fingerprint'], b=pb['input_fingerprint']),
        contract_terms_changed=terms, economic_inputs_changed=economic,
        lineage=dict(a=pa.get('lineage'), b=pb.get('lineage')),
        scopes=dict(a=ma['contract']['evaluation_scope'], b=mb['contract']['evaluation_scope']))
