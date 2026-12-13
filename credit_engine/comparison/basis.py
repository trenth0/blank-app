"""V0.6.0 comparison admissibility and basis (decisions V6-D4, V6-D6).

One BASELINE OutcomeSet and one or more ALTERNATIVE OutcomeSets are comparable only
on the same verified stochastic basis. Each baseline-alternative pair must pass the
V0.5 pairing rules (credit_engine.risk.compare.classify_comparison):
  * identical path arrays (path-set fingerprint) and identical ordered path ids;
  * identical outcome format, risk methodology, engine model and path methodology
    versions, horizon and path count (V6-D4: otherwise refuse, re-evaluate);
  * same economic inputs -> identical path-set INPUT fingerprints;
  * different economic inputs -> derived path sets linked by recorded lineage.
Every refusal reason for every alternative is collected and reported together.

Classification per alternative (V6-D6): pure_contract, contract_and_economic_input,
economic_input or identical. Combined effects are never attributed to individual
contractual provisions (attribution requires pure_contract; V0.6.4).

Scope: if the baseline or any alternative is a partial-contract illustration, the
whole comparison is labelled partial and every side's limitations are kept.

Risk settings are applied identically to all sides inside one comparison run, so
they cannot differ between baseline and alternatives; they are fingerprinted in the
output (V0.6.5).
"""
from ..risk.compare import (CONTRACT_AND_ECONOMIC, ECONOMIC, IDENTICAL, PURE_CONTRACT,
                            PairingError, classify_comparison)

COMPLETE = 'all_contract_terms_executed'
PARTIAL_NOTICE = ('PARTIAL-CONTRACT COMPARISON - at least one side is a partial-contract '
                  'illustration; differences exclude unexecuted contractual mechanics and/or '
                  'rely on unresolved economic dependencies. NOT a complete contract-sensitive '
                  'comparison.')
KINDS = (PURE_CONTRACT, CONTRACT_AND_ECONOMIC, ECONOMIC, IDENTICAL)


class ComparisonRefused(ValueError):
    """The comparison is not admissible. `.reasons` lists every reason."""

    def __init__(self, reasons):
        self.reasons = list(reasons)
        super().__init__('comparison refused:\n  - ' + '\n  - '.join(self.reasons))


def _side(role, os_, label):
    m = os_.metadata
    c = m['contract']
    return dict(role=role, label=label, contract_id=c['contract_id'],
                contract_version=c['contract_version'],
                terms_fingerprint=c['terms_fingerprint'],
                version_fingerprint=c['version_fingerprint'],
                evaluation_scope=c['evaluation_scope'],
                scope_limitations=list(c['scope_limitations']),
                economic_inputs_fingerprint=m['economic_inputs_fingerprint'],
                path_set_input_fingerprint=m['path_set']['input_fingerprint'],
                lineage=m['path_set'].get('lineage'),
                outcome_set_fingerprint=os_.set_fingerprint)


def comparison_basis(baseline, alternatives, labels=None):
    """Validate a baseline and alternatives; return the comparison basis record.

    baseline: OutcomeSet; alternatives: list of OutcomeSets; labels: optional list of
    names for the alternatives. Raises ComparisonRefused with every reason."""
    if not alternatives:
        raise ComparisonRefused(['at least one alternative is required'])
    labels = list(labels) if labels is not None else [f'alternative_{i + 1}' for i in range(len(alternatives))]
    if len(labels) != len(alternatives) or len(set(labels)) != len(labels) or \
            any(not isinstance(x, str) or not x.strip() for x in labels):
        raise ComparisonRefused(['alternative labels must be unique non-empty strings, one per alternative'])
    reasons, pairs = [], []
    for label, alt in zip(labels, alternatives):
        try:
            pairs.append(classify_comparison(baseline, alt))
        except PairingError as exc:
            reasons.append(f'{label}: {exc}')
    if reasons:
        raise ComparisonRefused(reasons)
    m = baseline.metadata
    sides = [_side('baseline', baseline, 'baseline')] + [
        _side('alternative', alt, label) for label, alt in zip(labels, alternatives)]
    limitations = [f'{s["label"]}: {x}' for s in sides for x in s['scope_limitations']]
    partial = any(s['evaluation_scope'] != COMPLETE for s in sides)
    for side, pair in zip(sides[1:], pairs):
        side['kind'] = pair['kind']
        side['contract_relation'] = ('same_contract' if side['contract_id'] == sides[0]['contract_id']
                                     else 'different_contracts')
        side['attribution_eligible'] = (pair['kind'] == PURE_CONTRACT and
                                        side['contract_relation'] == 'same_contract')
        if pair['kind'] != PURE_CONTRACT:
            side['attribution_note'] = {
                IDENTICAL: 'identical configuration: every difference is zero by construction',
                ECONOMIC: 'economic-input change only: no contractual attribution',
                CONTRACT_AND_ECONOMIC: 'combined contractual and economic-input change: effects '
                                       'are joint and are NOT attributed to individual contractual '
                                       'provisions (V6-D6)'}[pair['kind']]
        elif side['contract_relation'] != 'same_contract':
            side['attribution_note'] = ('competing structure under a different contract id: no '
                                        'change-by-change lineage, total difference only')
    return dict(
        path_set_fingerprint=m['path_set']['path_set_fingerprint'],
        path_count=m['path_count'], horizon_years=m['horizon_years'],
        versions=dict(outcome_format=m['format_version'],
                      risk_methodology=m['risk_methodology_version'],
                      engine_model=m['engine_model_version'],
                      paths_methodology=m['path_set']['methodology_version']),
        deterministic_sample=m['deterministic_sample'],
        seed=m['path_set']['seed'],
        scope=dict(evaluation_scope='partial_contract_illustration' if partial else 'complete',
                   notice=PARTIAL_NOTICE if partial else None, limitations=limitations),
        sides=sides)
