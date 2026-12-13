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

This only classifies; paired-comparison statistics are V0.6 (not approved).
"""


class PairingError(ValueError):
    pass


PURE_CONTRACT = 'pure_contract'
CONTRACT_AND_ECONOMIC = 'contract_and_economic_input'
ECONOMIC = 'economic_input'
IDENTICAL = 'identical'


def classify_comparison(a, b):
    """Classify the comparison of OutcomeSets `a` and `b`; raise PairingError if they
    are not on the same verified arrays and path ids."""
    ma, mb = a.metadata, b.metadata
    pa, pb = ma['path_set'], mb['path_set']
    if pa['path_set_fingerprint'] != pb['path_set_fingerprint']:
        raise PairingError('outcome sets use different path arrays (path-set fingerprints '
                           'differ): a paired comparison is not possible; evaluate both on the '
                           'same verified path set, or on a derived path set with lineage')
    if ma['path_count'] != mb['path_count'] or ma['horizon_years'] != mb['horizon_years']:
        raise PairingError('outcome sets differ in path count or horizon')
    terms = ma['contract']['terms_fingerprint'] != mb['contract']['terms_fingerprint']
    economic = ma['economic_inputs_fingerprint'] != mb['economic_inputs_fingerprint']
    kind = (CONTRACT_AND_ECONOMIC if terms and economic else PURE_CONTRACT if terms
            else ECONOMIC if economic else IDENTICAL)
    return dict(
        kind=kind, path_set_fingerprint=pa['path_set_fingerprint'],
        contract_terms_changed=terms, economic_inputs_changed=economic,
        lineage=dict(a=pa.get('lineage'), b=pb.get('lineage')),
        scopes=dict(a=ma['contract']['evaluation_scope'], b=mb['contract']['evaluation_scope']))
