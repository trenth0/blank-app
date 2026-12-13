"""Adapter between contract versions and the V0.3 financing inputs.

    financing_to_contract(financing, contract_id, forecast_years)  legacy -> contract
    contract_to_financing(version, forecast_years, ...)            contract -> engine input
    forecast_contract(assumptions, scenario, version, ...)         deterministic evaluation
    evaluate_contract_path(path_set, path_id, version, ...)        stochastic evaluation

Field mapping (contract term -> V0.3 financing facility):
    id, type, label                         -> id, type, label
    principal.opening_funded                -> opening_principal
    principal.commitment (revolvers)        -> commitment
    ranking.repayment_priority / recovery_priority -> same names
    lender_participation                    -> lender_share
    interest.cash_spread / rate_floor       -> cash_spread / rate_floor
    interest.policy cash_pay_only           -> pik_rate 0
    interest.policy scheduled_pik (term)    -> pik_rate
    amortization.pct_of_original_per_year   -> amortization_pct
    maturity_year, sweep_eligible           -> same names
    fees.commitment_fee (revolvers)         -> commitment_fee
    replacement.*                           -> replacement.* (None values omitted)
    terms.cash_sweep.method / pct           -> cash_sweep
    terms.revolver_cash_management.repay_from_excess_cash -> repay_revolver_from_excess_cash
    terms.maturity_funding, maturity_shortfall_treatment  -> same names

EXECUTION GATE (contract_to_financing refuses, listing every reason):
    unsupported interest policies (incl. revolver PIK, decision R1); benchmarks other than
    the scenario reference rate; origination or amendment fees > 0; borrowing bases or
    draw stops (F2); sweep step-downs; amendment versions (mid-investment changes, V0.8);
    open MATERIAL missing/ambiguous/unsupported issues.
    Covenants are never executed before V0.7: evaluating a contract that has covenants
    requires acknowledge_unexecuted_covenants=True, and the trace lists them.
    Open dependencies (e.g. sources and uses) require acknowledge_dependencies=True.

The path generator never sees financing or contracts; evaluation reads a verified
path set without modifying it.
"""
from .. import MODEL_VERSION, forecast, prepare_assumptions
from ..paths.generator import canonical_json, sha256
from ..validation import validate_financing
from .schema import CONTRACT_SCHEMA_VERSION
from .version import ContractVersion


class UnsupportedContractError(ValueError):
    """The contract cannot be executed by the current engine. `.reasons` lists why."""

    def __init__(self, reasons):
        self.reasons = list(reasons)
        super().__init__('contract cannot be executed:\n  - ' + '\n  - '.join(self.reasons))


def financing_to_contract(financing, contract_id, forecast_years, description=''):
    """Convert a V0.3 financing block into a version-1 origination contract."""
    validate_financing(financing, forecast_years)
    facilities = []
    for f in financing['facilities']:
        is_rev = f['type'] == 'revolver'
        pik = f.get('pik_rate', 0.0)
        interest = dict(reference_rate='scenario_reference_rate', cash_spread=f['cash_spread'],
                        rate_floor=f.get('rate_floor', 0.0),
                        policy='scheduled_pik' if pik > 0 else 'cash_pay_only')
        if pik > 0:
            interest['pik_rate'] = pik
        rep_in = f.get('replacement', {})
        replacement = dict(lender_share=rep_in.get('lender_share', 0.0))
        if is_rev:
            replacement['renew'] = rep_in.get('renew', False)
            for k in ('commitment', 'spread', 'commitment_fee', 'term_years'):
                if k in rep_in:
                    replacement[k] = rep_in[k]
        principal = dict(opening_funded=f['opening_principal'])
        if is_rev:
            principal['commitment'] = f['commitment']
        facility = dict(
            id=f['id'], type=f['type'], label=f.get('label', ''), principal=principal,
            ranking=dict(repayment_priority=f['repayment_priority'],
                         recovery_priority=f['recovery_priority']),
            lender_participation=f['lender_share'], interest=interest,
            amortization=dict(pct_of_original_per_year=f.get('amortization_pct', 0.0)),
            maturity_year=f['maturity_year'], sweep_eligible=f.get('sweep_eligible', True),
            replacement=replacement)
        if is_rev:
            facility['fees'] = dict(commitment_fee=f.get('commitment_fee', 0.0))
        facilities.append(facility)
    funding = financing.get('maturity_funding', {})
    terms = dict(
        facilities=facilities,
        cash_sweep=dict(method=financing['cash_sweep']['method'],
                        pct=financing['cash_sweep'].get('pct', 0.0)),
        revolver_cash_management=dict(
            repay_from_excess_cash=financing.get('repay_revolver_from_excess_cash', True)),
        maturity_funding=dict(method=funding.get('method', 'refinancing_first'),
                              cash_contribution=funding.get('cash_contribution', 0.0)),
        maturity_shortfall_treatment=financing.get('maturity_shortfall_treatment', 'all_or_nothing'))
    return ContractVersion(dict(
        contract_schema_version=CONTRACT_SCHEMA_VERSION, contract_id=contract_id,
        version=dict(number=1, context='origination',
                     description=description or 'Converted from V0.3 financing inputs'),
        terms=terms))


def execution_problems(version, acknowledge_unexecuted_covenants=False,
                       acknowledge_dependencies=False):
    version.require_valid()
    problems = version.unsupported_terms()
    notes = version.covenant_execution_notes()
    if notes and not acknowledge_unexecuted_covenants:
        problems.append(f'{len(notes)} covenant(s) cannot be executed by this engine '
                        f'({", ".join(n["covenant_id"] for n in notes)}); pass '
                        'acknowledge_unexecuted_covenants=True to evaluate without covenant mechanics')
    deps = version.open_dependencies
    if deps and not acknowledge_dependencies:
        problems.append(f'open dependencies {[d["id"] for d in deps]} must be reviewed; pass '
                        'acknowledge_dependencies=True to evaluate with the economic inputs unchanged')
    return problems, notes, deps


def contract_to_financing(version, forecast_years, acknowledge_unexecuted_covenants=False,
                          acknowledge_dependencies=False):
    """The V0.3 financing block for the SUPPORTED terms of a contract, or raise."""
    problems, _, _ = execution_problems(version, acknowledge_unexecuted_covenants,
                                        acknowledge_dependencies)
    if problems:
        raise UnsupportedContractError(problems)
    terms = version.terms
    facilities = []
    for f in terms['facilities']:
        is_rev = f['type'] == 'revolver'
        out = dict(id=f['id'], type=f['type'], label=f['label'],
                   opening_principal=f['principal']['opening_funded'],
                   cash_spread=f['interest']['cash_spread'], rate_floor=f['interest']['rate_floor'],
                   pik_rate=f['interest']['pik_rate'],
                   maturity_year=f['maturity_year'],
                   repayment_priority=f['ranking']['repayment_priority'],
                   recovery_priority=f['ranking']['recovery_priority'],
                   lender_share=f['lender_participation'], sweep_eligible=f['sweep_eligible'],
                   replacement={k: v for k, v in f['replacement'].items() if v is not None})
        if is_rev:
            out['commitment'] = f['principal']['commitment']
            out['commitment_fee'] = f['fees']['commitment_fee']
        else:
            out['amortization_pct'] = f['amortization']['pct_of_original_per_year']
        facilities.append(out)
    financing = dict(
        cash_sweep=dict(method=terms['cash_sweep']['method'], pct=terms['cash_sweep']['pct']),
        repay_revolver_from_excess_cash=terms['revolver_cash_management']['repay_from_excess_cash'],
        maturity_funding=dict(terms['maturity_funding']),
        maturity_shortfall_treatment=terms['maturity_shortfall_treatment'],
        facilities=facilities)
    validate_financing(financing, forecast_years)   # defence in depth: engine rules
    return financing


def _trace(version, notes, deps, acks, extra):
    from ..paths.generator import METHODOLOGY_VERSION as PATHS_METHODOLOGY
    return dict(
        contract_id=version.contract_id, contract_version=version.version_number,
        contract_schema_version=CONTRACT_SCHEMA_VERSION,
        terms_fingerprint=version.terms_fingerprint,
        version_fingerprint=version.version_fingerprint,
        provenance_fingerprint=version.provenance_fingerprint,
        engine_model_version=MODEL_VERSION, paths_methodology_version=PATHS_METHODOLOGY,
        acknowledgements=acks,
        unexecuted_covenants=[n['covenant_id'] for n in notes],
        acknowledged_dependencies=[d['id'] for d in deps] if acks['dependencies'] else [],
        **extra)


def forecast_contract(assumptions, scenario_name, version, acknowledge_unexecuted_covenants=False,
                      acknowledge_dependencies=False):
    """Deterministic V0.3 forecast under a contract. Returns (ModelResult, trace)."""
    a = prepare_assumptions(assumptions)
    financing = contract_to_financing(version, a['forecast_years'],
                                      acknowledge_unexecuted_covenants, acknowledge_dependencies)
    _, notes, deps = execution_problems(version, True, True)
    result = forecast(a, scenario_name, financing=financing)
    economic = dict(forecast_years=a['forecast_years'], company=a['company'],
                    scenario=a['scenarios'][scenario_name])
    trace = _trace(version, notes, deps,
                   dict(unexecuted_covenants=acknowledge_unexecuted_covenants,
                        dependencies=acknowledge_dependencies),
                   dict(mode='deterministic', scenario=scenario_name,
                        economic_inputs_fingerprint=sha256(canonical_json(economic))))
    return result, trace


def evaluate_contract_path(path_set, path_id, version, acknowledge_unexecuted_covenants=False,
                           acknowledge_dependencies=False):
    """One verified stochastic path under a contract. Returns (ModelResult, trace)."""
    from ..paths import evaluate_path
    path_set.require_verified()
    financing = contract_to_financing(version, path_set.forecast_years,
                                      acknowledge_unexecuted_covenants, acknowledge_dependencies)
    _, notes, deps = execution_problems(version, True, True)
    result = evaluate_path(path_set, path_id, financing)
    meta = path_set.metadata
    trace = _trace(version, notes, deps,
                   dict(unexecuted_covenants=acknowledge_unexecuted_covenants,
                        dependencies=acknowledge_dependencies),
                   dict(mode='stochastic_path', path_id=path_id,
                        path_set_input_fingerprint=meta['input_fingerprint'],
                        path_set_fingerprint=meta['path_set_fingerprint']))
    return result, trace
