"""Run a generated path through the V0.3 deterministic financing engine.

Only per-path evaluation is provided. Aggregation across paths (default
frequencies, PD, EAD/LGD aggregation, expected loss, IRR) is deliberately not
implemented: it belongs to V05-RISK and needs owner-approved methodology,
including open decisions F1-F7 (DECISIONS.md), which V0.3 rules still embody.
"""
from ..inputs import Scenario, build_company, build_financing, build_market, build_recovery
from ..reconciliation import reconciliation_errors
from ..validation import validate_financing
from ..waterfall import run_structure
from .generator import operating_path


class ReconciliationError(RuntimeError):
    pass


def evaluate_path(path_set, path_id, financing):
    """Evaluate one path under a financing block (dict, as in assumptions.json).

    The path set is not modified and no random numbers are drawn. Returns a
    V0.3 ModelResult; raises ReconciliationError if cash or debt fail to
    reconcile in any year.
    """
    rec = path_set.metadata['inputs']
    years = rec['forecast_years']
    validate_financing(financing, years)
    a = dict(forecast_years=years, company=rec['company'])
    definition = rec['anchor_scenario']['definition']
    scenario = Scenario(name=path_id, path=operating_path(path_set, path_set.index_of(path_id)),
                        market=build_market(definition), recovery=build_recovery(definition))
    company = build_company(a)
    structure = build_financing(financing, years)
    result = run_structure(scenario, company, structure)
    errors = reconciliation_errors(result, company, structure)
    if errors:
        raise ReconciliationError(f'path {path_id} failed reconciliation: {errors[:3]}')
    return result
