"""Synthetic PathOutcome / OutcomeSet builders for aggregation tests.

Synthetic fixtures pass the SAME validation as evaluated outcome sets (V05-R03):
outcome_set() renumbers the outcomes to the canonical path ids P000001.. in the
given order and uses the current version identifiers."""
import dataclasses

from credit_engine import MODEL_VERSION
from credit_engine.paths.generator import METHODOLOGY_VERSION, path_id
from credit_engine.risk.decisions import (MODEL_IMPLIED_LABEL, RESULT_STATUS,
                                          RISK_METHODOLOGY_VERSION, decisions_in_force)
from credit_engine.risk.outcome_set import FORMAT_VERSION, OutcomeSet
from credit_engine.risk.outcomes import FacilityOutcome, PathOutcome


def outcome(pid, default_year=None, ead=0.0, loss=0.0, share=0.0, horizon=3, ploss=None,
            principal=None, default_type='payment_default', lender_exit=None, cohort='original'):
    principal = ead if principal is None else principal
    ploss = min(loss, principal) if ploss is None else ploss
    d = default_year is not None
    fac = FacilityOutcome(
        facility_id='tl' if cohort == 'original' else 'tl_r1', facility_type='term_loan',
        cohort=cohort, replaces='' if cohort == 'original' else 'tl',
        created_year=0 if cohort == 'original' else 1, closed_year=lender_exit,
        recovery_priority=1, lender_share=share, lender_funded=share * 100.0,
        ead=ead, principal_at_default=principal, recovery_value=ead - loss, claim_loss=loss,
        principal_loss=ploss, lender_ead=share * ead, lender_principal_at_default=share * principal,
        lender_recovery_value=share * (ead - loss), lender_claim_loss=share * loss,
        lender_principal_loss=share * ploss)
    status = ('no_position' if share == 0 else 'defaulted' if d and ead > 0 else
              'repaid' if lender_exit else 'outstanding')
    return PathOutcome(
        path_id=pid, horizon_years=horizon, last_year=default_year or horizon,
        default_year=default_year, default_type=default_type if d else None,
        borrower_ead=ead, borrower_principal_at_default=principal, recovery_value=ead - loss,
        distributable_value=ead - loss, claim_loss=loss, principal_loss=ploss,
        lender_opening_exposure=share * 100.0 if cohort == 'original' else 0.0,
        lender_ead=share * ead, lender_principal_at_default=share * principal,
        lender_recovery_value=share * (ead - loss), lender_claim_loss=share * loss,
        lender_principal_loss=share * ploss, lender_status=status,
        lender_original_exit_year=lender_exit if cohort == 'original' else None,
        lender_replacement_funded=share * 100.0 if cohort == 'replacement' else 0.0,
        lender_replacement_entry_year=1 if cohort == 'replacement' else None,
        facilities=(fac,))


def outcome_set(outcomes, horizon=3, opening=100.0, lender_opening=None, deterministic=False,
                seed=7):
    outcomes = [dataclasses.replace(o, path_id=path_id(i)) for i, o in enumerate(outcomes)]
    lender_opening = (sum(o.lender_opening_exposure for o in outcomes[:1])
                      if lender_opening is None else lender_opening)
    meta = dict(format_version=FORMAT_VERSION, risk_methodology_version=RISK_METHODOLOGY_VERSION,
                result_status=RESULT_STATUS, label=MODEL_IMPLIED_LABEL, horizon_years=horizon,
                path_count=len(outcomes),
                contract=dict(evaluation_scope='all_contract_terms_executed', scope_limitations=[],
                              version_fingerprint='0' * 64, terms_fingerprint='0' * 64,
                              provenance_fingerprint='0' * 64, contract_schema_version='V042-CONTRACT-1',
                              contract_id='synthetic', contract_version=1,
                              unexecuted_covenants=[], acknowledged_dependencies=[]),
                economic_inputs_fingerprint='0' * 64,
                path_set=dict(input_fingerprint='0' * 64, path_set_fingerprint='0' * 64,
                              methodology_version=METHODOLOGY_VERSION, seed=seed, path_count=len(outcomes),
                              lineage=None),
                engine_model_version=MODEL_VERSION, deterministic_sample=deterministic,
                original_facility_maturities={'tl': horizon},
                opening_exposure=dict(borrower=opening, lender=lender_opening),
                decisions_in_force=decisions_in_force('legacy_none'))
    return OutcomeSet(meta, outcomes)
