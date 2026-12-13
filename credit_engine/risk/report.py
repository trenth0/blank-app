"""Risk summary for an OutcomeSet (V0.5.1): nominal metrics, uncertainty, scope,
fingerprints and the decisions in force. Every summary is labelled model-implied
and uncalibrated; a partial-contract illustration carries a prominent notice."""
from ..contracts.hashing import canonical_json, sha256
from .aggregate import aggregate
from .uncertainty import uncertainty, validate_settings

PARTIAL_NOTICE = ('PARTIAL-CONTRACT ILLUSTRATION - NOT a complete contract-sensitive underwriting '
                  'result. Missing contractual mechanics and unresolved economic dependencies: ')


def risk_settings_fingerprint(settings):
    return sha256(canonical_json(settings))


def summarize_risk(outcome_set, settings=None):
    s = validate_settings(settings)
    econ_settings = (settings or {}).get('economic_loss')
    if econ_settings is not None:
        try:
            from .discount import validate_economic_loss_settings
        except ImportError:   # V0.5.5 not implemented yet: refuse, never ignore
            from .uncertainty import RiskSettingsError
            raise RiskSettingsError('economic_loss settings are not supported until V0.5.5') from None
        s['economic_loss'] = validate_economic_loss_settings(econ_settings)
    meta = outcome_set.metadata
    contract = meta['contract']
    nominal = aggregate(outcome_set)
    summary = dict(
        label=meta['label'], result_status=meta['result_status'],
        risk_methodology_version=meta['risk_methodology_version'],
        scope=dict(evaluation_scope=contract['evaluation_scope'],
                   scope_limitations=contract['scope_limitations'],
                   notice=(PARTIAL_NOTICE + '; '.join(contract['scope_limitations'])
                           if contract['evaluation_scope'] != 'all_contract_terms_executed' else None)),
        fingerprints=dict(
            contract_version=contract['version_fingerprint'],
            contract_terms=contract['terms_fingerprint'],
            contract_provenance=contract['provenance_fingerprint'],
            economic_inputs=meta['economic_inputs_fingerprint'],
            path_set_inputs=meta['path_set']['input_fingerprint'],
            path_set_arrays=meta['path_set']['path_set_fingerprint'],
            outcomes=outcome_set.outcomes_fingerprint, outcome_set=outcome_set.set_fingerprint,
            risk_settings=risk_settings_fingerprint(s)),
        versions=dict(engine_model=meta['engine_model_version'],
                      paths_methodology=meta['path_set']['methodology_version'],
                      contract_schema=contract['contract_schema_version'],
                      risk_methodology=meta['risk_methodology_version']),
        contract=dict(contract_id=contract['contract_id'], version=contract['contract_version'],
                      unexecuted_covenants=contract['unexecuted_covenants'],
                      acknowledged_dependencies=contract['acknowledged_dependencies']),
        path_set=meta['path_set'], deterministic_sample=meta['deterministic_sample'],
        settings=s, decisions_in_force=meta['decisions_in_force'],
        nominal=nominal, uncertainty=uncertainty(outcome_set, nominal, s))
    if 'economic_loss' in s:
        from .discount import economic_loss
        summary['economic_loss'] = economic_loss(outcome_set, s['economic_loss'])
    return summary
