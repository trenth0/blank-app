"""V05-RISK: contract-sensitive stochastic credit risk aggregation.

    from credit_engine.risk import evaluate_contract_outcomes, summarize_risk
    outcomes = evaluate_contract_outcomes(path_set, contract_version)
    summary = summarize_risk(outcomes, risk_settings)

The risk layer only aggregates per-path engine results; it never changes them.
All results are model-implied and uncalibrated (docs/METHODOLOGY.md section 14).
"""
from .decisions import MODEL_IMPLIED_LABEL, RISK_METHODOLOGY_VERSION
from .outcome_set import (OutcomeSet, OutcomeSetIntegrityError, evaluate_contract_outcomes,
                          load_outcome_set)
from .aggregate import aggregate
from .outcomes import FacilityOutcome, PathOutcome, extract_outcome
from .report import summarize_risk
from .uncertainty import RiskSettingsError

__all__ = ['RiskSettingsError', 'aggregate', 'summarize_risk', 'FacilityOutcome', 'MODEL_IMPLIED_LABEL', 'OutcomeSet', 'OutcomeSetIntegrityError',
           'PathOutcome', 'RISK_METHODOLOGY_VERSION', 'evaluate_contract_outcomes',
           'extract_outcome', 'load_outcome_set']
