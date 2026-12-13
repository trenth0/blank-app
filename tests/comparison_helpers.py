"""Synthetic baseline/alternative outcome-set pairs for V0.6 comparison tests."""
import dataclasses

from credit_engine.paths.generator import path_id
from credit_engine.risk.outcome_set import OutcomeSet
from tests.risk_helpers import outcome, set_metadata

# docs/V06_COMPARISON_PROPOSAL.md reference case R1 (USD m): (default year, EAD, loss)
R1_A = [None, (2, 100.0, 40.0), None, (1, 120.0, 30.0), (3, 90.0, 0.0), None]
R1_B = [None, (2, 110.0, 55.0), (3, 80.0, 20.0), None, (2, 90.0, 9.0), None]


def synthetic_set(spec, terms='0', share=0.1, horizon=3, cohort='original', contract_id='synthetic',
                  deterministic=False):
    """OutcomeSet from [(year, ead, loss) | None]; `terms` distinguishes contract versions."""
    outs = []
    for i, s in enumerate(spec):
        o = (outcome(path_id(i), share=share, horizon=horizon, cohort=cohort) if s is None else
             outcome(path_id(i), s[0], s[1], s[2], share=share, horizon=horizon, cohort=cohort))
        outs.append(dataclasses.replace(o, path_id=path_id(i)))
    meta = set_metadata(outs, horizon=horizon, opening=300.0, deterministic=deterministic)
    meta['contract']['terms_fingerprint'] = terms * 64
    meta['contract']['version_fingerprint'] = terms * 64
    meta['contract']['contract_id'] = contract_id
    return OutcomeSet(meta, outs)
