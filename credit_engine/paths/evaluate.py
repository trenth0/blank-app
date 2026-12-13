"""Run generated paths through the V0.3 deterministic financing engine.

Only per-path evaluation is provided. Aggregation across paths (default
frequencies, PD, EAD/LGD aggregation, expected loss, IRR) is deliberately not
implemented: it belongs to V05-RISK and needs owner-approved methodology,
including open decisions F1-F7 (DECISIONS.md), which V0.3 rules still embody.

Integrity: a PathSet is verified in full when it is loaded and at the start
and end of every evaluate_paths() batch. Single-path evaluation does not
re-hash the arrays (they are immutable in memory); it uses the path set's
private input snapshot, so neither the caller's financing dict nor any copy
of the metadata can change the operating path or economic assumptions.
"""
from ..inputs import Scenario, build_financing
from ..reconciliation import reconciliation_errors
from ..validation import validate_financing
from ..waterfall import run_structure


class ReconciliationError(RuntimeError):
    pass


def _structure(path_set, financing):
    validate_financing(financing, path_set.forecast_years)
    return build_financing(financing, path_set.forecast_years)  # immutable copy of the terms


def _run(path_set, path_id, structure):
    scenario = Scenario(name=path_id, path=path_set.operating_path(path_set.index_of(path_id)),
                        market=path_set.market, recovery=path_set.recovery)
    result = run_structure(scenario, path_set.company, structure)
    errors = reconciliation_errors(result, path_set.company, structure)
    if errors:
        raise ReconciliationError(f'path {path_id} failed reconciliation: {errors[:3]}')
    return result


def evaluate_path(path_set, path_id, financing):
    """Evaluate one path under a financing block (dict, as in assumptions.json).

    No random numbers are drawn and nothing in the path set is modified.
    Returns a V0.3 ModelResult; raises ReconciliationError if cash or debt
    fail to reconcile in any year.
    """
    return _run(path_set, path_id, _structure(path_set, financing))


def evaluate_paths(path_set, financing, path_ids=None):
    """Evaluate many paths under one structure: full integrity verification
    before and after the batch; yields (path_id, ModelResult) pairs."""
    path_set.verify()
    structure = _structure(path_set, financing)
    for pid in (path_set.path_ids if path_ids is None else path_ids):
        yield pid, _run(path_set, pid, structure)
    path_set.verify()
