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
    """One synthetic path. With `lender_exit` the lender's facility is repaid in that year
    and any later borrower default falls on a second facility in which the lender has
    no share (the only financially consistent reading of an exit before default)."""
    principal = ead if principal is None else principal
    # principal first (credit_engine/recovery.py): principal loss = max(0, principal - recovery)
    ploss = max(0.0, principal - (ead - loss)) if ploss is None else ploss
    d = default_year is not None
    exited = lender_exit is not None and (not d or lender_exit < default_year)
    held = 0.0 if exited else 1.0           # fraction of the default amounts on the lender's facility
    def fac(fid, cohort_, share_, k, closed):
        return FacilityOutcome(
            facility_id=fid, facility_type='term_loan', cohort=cohort_,
            replaces='' if cohort_ == 'original' else 'tl',
            created_year=0 if cohort_ == 'original' else 1, closed_year=closed,
            recovery_priority=1, lender_share=share_,
            lender_funded=share_ * 100.0, ead=k * ead, principal_at_default=k * principal,
            recovery_value=k * (ead - loss), claim_loss=k * loss, principal_loss=k * ploss,
            lender_ead=share_ * k * ead, lender_principal_at_default=share_ * k * principal,
            lender_recovery_value=share_ * k * (ead - loss), lender_claim_loss=share_ * k * loss,
            lender_principal_loss=share_ * k * ploss)
    lender_fid = 'tl' if cohort == 'original' else 'tl_r1'
    facilities = [fac(lender_fid, cohort, share, held, lender_exit if exited else None)]
    if exited:
        facilities.append(fac('other', 'original', 0.0, 1.0, None))
    facilities = tuple(sorted(facilities, key=lambda f: (f.created_year, f.facility_id)))
    lead = share * held * ead
    status = ('no_position' if share == 0 else 'defaulted' if d and lead > 0 else
              'repaid' if exited else 'outstanding')
    orig_held = [f for f in facilities if f.cohort == 'original' and f.lender_share > 0]
    exit_year = (max(f.closed_year for f in orig_held)
                 if orig_held and all(f.closed_year is not None for f in orig_held) else None)
    return PathOutcome(
        path_id=pid, horizon_years=horizon, last_year=default_year or horizon,
        default_year=default_year, default_type=default_type if d else None,
        borrower_ead=ead, borrower_principal_at_default=principal, recovery_value=ead - loss,
        distributable_value=ead - loss, claim_loss=loss, principal_loss=ploss,
        lender_opening_exposure=share * 100.0 if cohort == 'original' else 0.0,
        lender_ead=lead, lender_principal_at_default=share * held * principal,
        lender_recovery_value=share * held * (ead - loss), lender_claim_loss=share * held * loss,
        lender_principal_loss=share * held * ploss, lender_status=status,
        lender_original_exit_year=exit_year,
        lender_replacement_funded=share * 100.0 if cohort == 'replacement' else 0.0,
        lender_replacement_entry_year=1 if cohort == 'replacement' and share > 0 else None,
        facilities=facilities)


def set_metadata(outcomes, horizon=3, opening=100.0, lender_opening=None, deterministic=False,
                 seed=7):
    """Metadata for a synthetic set (outcomes already in canonical order)."""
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
    return meta


def outcome_set(outcomes, horizon=3, opening=100.0, lender_opening=None, deterministic=False,
                seed=7):
    outcomes = [dataclasses.replace(o, path_id=path_id(i)) for i, o in enumerate(outcomes)]
    return OutcomeSet(set_metadata(outcomes, horizon, opening, lender_opening, deterministic, seed),
                      outcomes)
