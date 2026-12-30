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
    fees.origination_fee_pct                -> upfront_fee_pct (FEE-1, credit_engine/closing.py)
    fees.oid_pct (term loans, V05-CONTRACT-2) -> oid_pct
    terms.closing_costs_paid_from           -> same name
    terms.default_remedies.*                -> same names (RMD-1, credit_engine/remedies.py)
    replacement.*                           -> replacement.* (None values omitted)
    borrowing_availability (V05-CONTRACT-2, F2):
        full_commitment                     -> no availability block (V0.3 rule)
        limit_schedule                      -> availability type limit_schedule
        metric_draw_stop                    -> availability type draw_stop
    terms.cash_sweep.method / pct           -> cash_sweep
    terms.revolver_cash_management.repay_from_excess_cash -> repay_revolver_from_excess_cash
    terms.maturity_funding, maturity_shortfall_treatment  -> same names

EXECUTION GATE (contract_to_financing refuses, listing every reason):
    unsupported interest policies (incl. revolver PIK, decision R1); benchmarks other than
    the scenario reference rate; amendment fees > 0; borrowing bases,
    old-style draw_stop_conditions, mandatory-prepayment or unspecified deficiency
    treatments, liquidity draw stops and renewal of restricted revolvers (F2 scope);
    sweep step-downs; amendment versions (mid-investment changes, V0.8);
    open MATERIAL missing/ambiguous/unsupported issues.
    In addition, every leaf of the terms must be listed in the execution-coverage
    tables below (executed, descriptive, or executable only at a neutral value);
    anything else is refused, never ignored (V042-R01).
    Covenants are never executed before V0.7: evaluating a contract that has covenants
    requires acknowledge_unexecuted_covenants=True. Open dependencies (e.g. sources and
    uses) require acknowledge_dependencies=True. Acknowledgements must be the literal
    booleans (V042-R03), and any run that leaves out a CONTRACTUAL covenant or relies on
    an unresolved dependency is labelled evaluation_scope='partial_contract_illustration'
    in its trace: it is not a complete contract-sensitive underwriting result.

The path generator never sees financing or contracts; evaluation reads a verified
path set without modifying it.
"""
import re

from .. import MODEL_VERSION, forecast, prepare_assumptions
from ..economics import assumptions_economic_fingerprint
from ..remedies import SPEC as REMEDY_SPEC
from ..remedies import normalized as normalized_remedies
from ..validation import validate_financing
from .schema import CONTRACT_SCHEMA_V2, CONTRACT_SCHEMA_VERSION, dependency_resolved, flatten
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
        if f.get('upfront_fee_pct', 0.0) or f.get('oid_pct', 0.0):
            facility['fees'] = dict(facility.get('fees') or {},
                                    origination_fee_pct=f.get('upfront_fee_pct', 0.0),
                                    oid_pct=f.get('oid_pct', 0.0))
        availability = _contract_availability(f.get('availability'))
        if availability is not None:
            facility['borrowing_availability'] = availability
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
    if financing.get('closing_costs_paid_from', 'opening_cash') != 'opening_cash':
        terms['closing_costs_paid_from'] = financing['closing_costs_paid_from']
    if financing.get('default_remedies'):
        terms['default_remedies'] = normalized_remedies(financing['default_remedies'])
    restricted = 'default_remedies' in terms or any('borrowing_availability' in f or f.get('fees', {}).get('oid_pct')
                     for f in facilities)
    return ContractVersion(dict(
        contract_schema_version=CONTRACT_SCHEMA_V2 if restricted else CONTRACT_SCHEMA_VERSION,
        contract_id=contract_id,
        version=dict(number=1, context='origination',
                     description=description or 'Converted from V0.3 financing inputs'),
        terms=terms))


def _contract_availability(block):
    """Engine availability block -> contract borrowing_availability (None = full)."""
    if block is None or block['type'] == 'full_commitment':
        return None
    if block['type'] == 'limit_schedule':
        return dict(type='limit_schedule', limit=block['limit'],
                    deficiency_treatment=block['deficiency_treatment'])
    return dict(type='metric_draw_stop', condition=dict(block['condition']),
                observation=block['observation'], first_year=dict(block['first_year']),
                undefined_metric_treatment=block['undefined_metric_treatment'])


def _engine_availability(ba):
    """Contract borrowing_availability -> engine availability block (None = full)."""
    if ba['type'] == 'full_commitment':
        return None
    if ba['type'] == 'limit_schedule':
        return dict(type='limit_schedule', limit=ba['limit'],
                    deficiency_treatment=ba['deficiency_treatment'])
    return dict(type='draw_stop', condition=dict(ba['condition']),
                observation=ba['observation'], first_year=dict(ba['first_year']),
                undefined_metric_treatment=ba['undefined_metric_treatment'])


class InvalidAcknowledgementError(TypeError):
    """An acknowledgement was not the literal boolean True or False (V042-R03)."""


def _ack(name, value):
    # Only the literal booleans are accepted: 'false', 1, None or objects are refused,
    # so a reduced-scope run can never be enabled by accident.
    if type(value) is not bool:
        raise InvalidAcknowledgementError(
            f'{name} must be the boolean True or False, got {type(value).__name__} {value!r}')
    return value


# ---------------------------------------------------------------- execution coverage
# Every leaf of the normalized terms must be accounted for here, or execution is
# refused (fail closed, V042-R01). A term added to the schema later is therefore
# refused until the adapter is deliberately extended to execute or gate it.
_F = r'/terms/facilities/[^/]+/'
EXECUTED = tuple(re.compile(p) for p in (
    _F + r'(id|type|maturity_year|lender_participation|sweep_eligible)$',
    _F + r'principal/(opening_funded|commitment)$',
    _F + r'ranking/(repayment_priority|recovery_priority)$',
    _F + r'interest/(cash_spread|rate_floor|pik_rate)$',
    _F + r'amortization/pct_of_original_per_year$',
    _F + r'fees/(commitment_fee|origination_fee_pct|oid_pct)$',
    r'/terms/closing_costs_paid_from$',
    r'/terms/default_remedies/(' + '|'.join(
        f'{kind}/({"|".join(spec)})' for kind, spec in REMEDY_SPEC.items()) + r')$',
    _F + r'replacement/(lender_share|renew|commitment|spread|commitment_fee|term_years)$',
    _F + r'borrowing_availability/(limit|limit/\d+|deficiency_treatment|observation|'
         r'undefined_metric_treatment)$',
    _F + r'borrowing_availability/condition/(metric|operator|threshold)$',
    _F + r'borrowing_availability/first_year/(treatment|value)$',
    r'/terms/facility_order$',
    r'/terms/cash_sweep/(method|pct)$',
    r'/terms/revolver_cash_management/repay_from_excess_cash$',
    r'/terms/maturity_funding/(method|cash_contribution)$',
    r'/terms/maturity_shortfall_treatment$',
))
DESCRIPTIVE = tuple(re.compile(p) for p in (      # no financial effect
    _F + r'label$', _F + r'ranking/seniority_label$'))
NEUTRAL = tuple((re.compile(p), ok, why) for p, ok, why in (   # executable only at this value
    (_F + r'interest/reference_rate$', lambda x: x == 'scenario_reference_rate',
     'only the scenario reference rate is executed'),
    (_F + r'interest/policy$', lambda x: x in ('cash_pay_only', 'scheduled_pik'),
     'interest policy not executed'),
    (_F + r'fees/amendment_fee_pct$', lambda x: x == 0,
     'fee is not modeled'),
    (_F + r'borrowing_availability/type$',
     lambda x: x in ('full_commitment', 'limit_schedule', 'metric_draw_stop'),
     'borrowing restriction not executed (outside the approved F2 scope)'),
    (r'/terms/cash_sweep/leverage_step_downs$', lambda x: x == [],
     'sweep step-downs not executed'),
))
COVENANT = re.compile(r'/terms/covenants/')    # gated by acknowledge_unexecuted_covenants


def execution_coverage_problems(terms):
    """Leaves of `terms` the adapter would not faithfully execute (empty = all covered)."""
    problems = []
    for path, value in sorted(flatten(terms).items()):
        if COVENANT.match(path) or any(p.match(path) for p in EXECUTED + DESCRIPTIVE):
            continue
        rule = next(((ok, why) for p, ok, why in NEUTRAL if p.match(path)), None)
        if rule is None:
            problems.append(f'{path} = {value!r}: term is not executed by the engine adapter '
                            '(refused rather than ignored)')
        elif not rule[0](value):
            problems.append(f'{path} = {value!r}: {rule[1]}')
    return problems


def unresolved_dependencies(version, economic_inputs_fingerprint=None):
    """Open dependencies not resolved for THESE economic inputs (V0.5.4)."""
    return [d for d in version.open_dependencies
            if not dependency_resolved(d, economic_inputs_fingerprint)]


def resolved_dependencies(version, economic_inputs_fingerprint=None):
    out = []
    for d in version.open_dependencies:
        if dependency_resolved(d, economic_inputs_fingerprint):
            r = d['resolution']
            out.append(dict(id=d['id'], kind=d['kind'], method=r['method'], analyst=r['analyst'],
                            reason=r['reason'], assumption=r.get('assumption')))
    return out


def execution_problems(version, acknowledge_unexecuted_covenants=False,
                       acknowledge_dependencies=False, economic_inputs_fingerprint=None):
    _ack('acknowledge_unexecuted_covenants', acknowledge_unexecuted_covenants)
    _ack('acknowledge_dependencies', acknowledge_dependencies)
    version.require_valid()
    problems = version.unsupported_terms()
    for p in execution_coverage_problems(version.terms):   # defence in depth
        if p not in problems:
            problems.append(p)
    notes = version.covenant_execution_notes()
    if notes and acknowledge_unexecuted_covenants is not True:
        problems.append(f'{len(notes)} covenant(s) cannot be executed by this engine '
                        f'({", ".join(n["covenant_id"] for n in notes)}); pass '
                        'acknowledge_unexecuted_covenants=True to run a labelled '
                        'partial-contract illustration without covenant mechanics')
    deps = unresolved_dependencies(version, economic_inputs_fingerprint)
    if deps and acknowledge_dependencies is not True:
        problems.append(f'open dependencies {[d["id"] for d in deps]} are not resolved for these '
                        'economic inputs; resolve them (resolve_dependency, bound to the '
                        'economic-input fingerprint) or pass acknowledge_dependencies=True to '
                        'run a labelled partial-contract illustration with the economic inputs '
                        'unchanged')
    return problems, notes, deps


def contract_to_financing(version, forecast_years, acknowledge_unexecuted_covenants=False,
                          acknowledge_dependencies=False, economic_inputs_fingerprint=None):
    """The V0.3 financing block for the SUPPORTED terms of a contract, or raise.
    Dependencies count as resolved only for `economic_inputs_fingerprint`."""
    problems, _, _ = execution_problems(version, acknowledge_unexecuted_covenants,
                                        acknowledge_dependencies, economic_inputs_fingerprint)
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
            availability = _engine_availability(f['borrowing_availability'])
            if availability is not None:
                out['availability'] = availability
        else:
            out['amortization_pct'] = f['amortization']['pct_of_original_per_year']
            if f['fees'].get('oid_pct'):
                out['oid_pct'] = f['fees']['oid_pct']
        if f['fees']['origination_fee_pct']:
            out['upfront_fee_pct'] = f['fees']['origination_fee_pct']
        facilities.append(out)
    financing = dict(
        cash_sweep=dict(method=terms['cash_sweep']['method'], pct=terms['cash_sweep']['pct']),
        repay_revolver_from_excess_cash=terms['revolver_cash_management']['repay_from_excess_cash'],
        maturity_funding=dict(terms['maturity_funding']),
        maturity_shortfall_treatment=terms['maturity_shortfall_treatment'],
        facilities=facilities)
    if 'closing_costs_paid_from' in terms:
        financing['closing_costs_paid_from'] = terms['closing_costs_paid_from']
    if 'default_remedies' in terms:
        financing['default_remedies'] = {k: dict(v) for k, v in terms['default_remedies'].items()}
    validate_financing(financing, forecast_years)   # defence in depth: engine rules
    return financing


COMPLETE = 'all_contract_terms_executed'
PARTIAL = 'partial_contract_illustration'


def evaluation_scope(notes, deps):
    """Scope label for a contract evaluation (owner clarification of C1-C6).

    PARTIAL whenever a CONTRACTUAL covenant (maintenance, incurrence or event of
    default) is not executed, or an open economic dependency was acknowledged rather
    than resolved. Such a run is an illustration of part of the contract, never a
    complete contract-sensitive underwriting result. Unexecuted internal early-warning
    thresholds (not contractual) are listed as a limitation but do not by themselves
    make the run partial. COMPLETE means every contract term was executed by the
    current engine; it is still subject to the engine's documented conventions."""
    contractual = [n['covenant_id'] for n in notes if n['category'] != 'early_warning']
    warnings = [n['covenant_id'] for n in notes if n['category'] == 'early_warning']
    limitations = []
    if contractual:
        limitations.append('contractual covenants and events of default NOT executed: '
                           + ', '.join(contractual))
    if deps:
        limitations.append('unresolved economic dependencies acknowledged, economic inputs '
                           'NOT reconciled: ' + ', '.join(d['id'] for d in deps))
    if warnings:
        limitations.append('internal early-warning thresholds not evaluated: ' + ', '.join(warnings))
    return (PARTIAL if contractual or deps else COMPLETE), limitations


def evaluation_trace(version, acknowledge_unexecuted_covenants=False,
                     acknowledge_dependencies=False, **extra):
    """Trace record for an evaluation that has already passed the execution gate
    (used by the V0.5 risk engine for whole path sets)."""
    fp = extra.get('economic_inputs_fingerprint')
    _, notes, deps = execution_problems(version, True, True, fp)
    return _trace(version, notes, deps,
                  dict(unexecuted_covenants=_ack('acknowledge_unexecuted_covenants',
                                                 acknowledge_unexecuted_covenants),
                       dependencies=_ack('acknowledge_dependencies', acknowledge_dependencies)),
                  extra, resolved_dependencies(version, fp))


def _trace(version, notes, deps, acks, extra, resolved=()):
    scope, limitations = evaluation_scope(notes, deps)
    return dict(
        evaluation_scope=scope, scope_limitations=limitations,
        contract_id=version.contract_id, contract_version=version.version_number,
        contract_schema_version=version.document()['contract_schema_version'],
        terms_fingerprint=version.terms_fingerprint,
        version_fingerprint=version.version_fingerprint,
        provenance_fingerprint=version.provenance_fingerprint,
        engine_model_version=MODEL_VERSION,
        acknowledgements=acks,
        unexecuted_covenants=[n['covenant_id'] for n in notes],
        acknowledged_dependencies=[d['id'] for d in deps],
        resolved_dependencies=list(resolved),
        **extra)


def forecast_contract(assumptions, scenario_name, version, acknowledge_unexecuted_covenants=False,
                      acknowledge_dependencies=False):
    """Deterministic V0.3 forecast under a contract. Returns (ModelResult, trace)."""
    a = prepare_assumptions(assumptions)
    fp = assumptions_economic_fingerprint(a, scenario_name)
    financing = contract_to_financing(version, a['forecast_years'],
                                      acknowledge_unexecuted_covenants, acknowledge_dependencies, fp)
    _, notes, deps = execution_problems(version, True, True, fp)
    result = forecast(a, scenario_name, financing=financing)
    trace = _trace(version, notes, deps,
                   dict(unexecuted_covenants=acknowledge_unexecuted_covenants,
                        dependencies=acknowledge_dependencies),
                   dict(mode='deterministic', scenario=scenario_name,
                        economic_inputs_fingerprint=fp),
                   resolved_dependencies(version, fp))
    return result, trace


def evaluate_contract_path(path_set, path_id, version, acknowledge_unexecuted_covenants=False,
                           acknowledge_dependencies=False):
    """One verified stochastic path under a contract. Returns (ModelResult, trace)."""
    from ..economics import path_set_economic_fingerprint
    from ..paths import evaluate_path
    path_set.require_verified()
    fp = path_set_economic_fingerprint(path_set)
    financing = contract_to_financing(version, path_set.forecast_years,
                                      acknowledge_unexecuted_covenants, acknowledge_dependencies, fp)
    _, notes, deps = execution_problems(version, True, True, fp)
    result = evaluate_path(path_set, path_id, financing)
    meta = path_set.metadata
    trace = _trace(version, notes, deps,
                   dict(unexecuted_covenants=acknowledge_unexecuted_covenants,
                        dependencies=acknowledge_dependencies),
                   dict(mode='stochastic_path', path_id=path_id,
                        paths_methodology_version=meta['methodology_version'],
                        path_set_input_fingerprint=meta['input_fingerprint'],
                        path_set_fingerprint=meta['path_set_fingerprint'],
                        economic_inputs_fingerprint=fp),
                   resolved_dependencies(version, fp))
    return result, trace
