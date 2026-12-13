"""Validated registries for contract terms (V042-CONTRACTS).

Contracts may only reference entries in these registries: no arbitrary code,
formulas or free-form expressions from uploaded documents are ever executed.
Each entry states whether the current engine can EXECUTE it. Unsupported
entries can be represented (so extraction is faithful) but are refused for
execution, never approximated.
"""
ENGINE_TIME_RESOLUTION = 'annual'  # the V0.3 engine steps whole years

# ------------------------------------------------------------ interest policies
# Distinct contractual treatments; never interchangeable.
INTEREST_POLICIES = {
    'cash_pay_only': dict(
        description='All interest paid in cash; no PIK.',
        parameters=(), supported_for=('term_loan', 'revolver')),
    'scheduled_pik': dict(
        description='A fixed PIK rate accrues every period and is capitalised into principal '
                    'at year-end, in addition to cash interest (V0.3 behaviour).',
        parameters=('pik_rate',), supported_for=('term_loan',)),   # revolvers: owner decision R1
    'conditional_pik_toggle': dict(
        description='Borrower (or a condition) may elect to pay some or all interest in kind '
                    'for limited periods; elections and limits follow the agreement.',
        parameters=('pik_rate', 'toggle_condition', 'max_toggle_periods'), supported_for=()),
    'pik_capitalized_within_commitment': dict(
        description='PIK is capitalised but counts against the facility commitment; the '
                    'agreement must say what happens when capacity is exhausted.',
        parameters=('pik_rate', 'when_capacity_exhausted'), supported_for=()),
    'pik_capitalized_outside_commitment': dict(
        description='PIK is capitalised without reducing drawing capacity (the commitment '
                    'limits drawings only).',
        parameters=('pik_rate',), supported_for=()),
    'pik_with_cash_fallback': dict(
        description='PIK is capitalised unless a stated restriction applies, in which case '
                    'that period\'s PIK interest becomes payable in cash.',
        parameters=('pik_rate', 'capitalization_restriction'), supported_for=()),
}
WHEN_CAPACITY_EXHAUSTED = ('cash_pay_fallback', 'event_of_default', 'not_specified')
TOGGLE_CONDITIONS = ('borrower_election', 'leverage_above', 'liquidity_below')
CAPITALIZATION_RESTRICTIONS = ('commitment_exhausted', 'leverage_above', 'not_specified')

# ------------------------------------------------------------ other provisions
REFERENCE_RATES = {'scenario_reference_rate': True}          # True = executable
# Borrowing availability (F2, approved for V0.5). Each type declares exactly which
# parameters it takes; anything else is invalid. full_commitment takes NONE: a draw
# stop or a borrowing base must be submitted as its own type, never attached to
# full_commitment where the engine would ignore it (review finding V042-R01).
# `min_schema`: the contract schema version that introduced the type.
BORROWING_AVAILABILITY = {
    'full_commitment': dict(supported=True, required=(), optional=(),
                            min_schema='V042-CONTRACT-1'),
    'borrowing_base': dict(supported=False, required=('advance_rate', 'base_metric'),
                           optional=('cap',), min_schema='V042-CONTRACT-1'),
    'draw_stop_conditions': dict(supported=False, required=('draw_stop_condition',),
                                 optional=('value',), min_schema='V042-CONTRACT-1'),
    # V0.5.3 (F2): executable, mapped to credit_engine/availability.py
    'limit_schedule': dict(supported=True, required=('limit', 'deficiency_treatment'),
                           optional=(), min_schema='V05-CONTRACT-2'),
    'metric_draw_stop': dict(supported=True,
                             required=('condition', 'observation', 'first_year',
                                       'undefined_metric_treatment'),
                             optional=(), min_schema='V05-CONTRACT-2'),
}
# What happens when outstanding exceeds the borrowing limit. Only the first is
# executable; the others are represented faithfully and refused.
DEFICIENCY_TREATMENTS = {'no_new_draws_only': True, 'mandatory_prepayment': False,
                         'not_specified': False}
DRAW_STOP_OBSERVATIONS = ('prior_year_end',)
FIRST_YEAR_TREATMENTS = ('opening_value', 'block_new_draws', 'permit_new_draws')
UNDEFINED_METRIC_TREATMENTS = ('block_new_draws', 'permit_new_draws')
# Metrics a metric draw stop may reference (subset of METRICS). minimum_liquidity is
# represented but refused: liquidity includes availability itself (circular).
DRAW_STOP_METRICS = {'gross_leverage': True, 'net_leverage': True, 'interest_coverage': True,
                     'minimum_cash': True, 'minimum_ebitda': True, 'minimum_liquidity': False}
BASE_METRICS = ('eligible_receivables', 'eligible_inventory', 'revenue', 'ebitda')
DRAW_STOP_CONDITIONS = {            # condition -> required parameters
    'leverage_above': ('value',),
    'interest_coverage_below': ('value',),
    'liquidity_below': ('value',),
    'covenant_breach': (),
    'event_of_default': (),
}
SWEEP_METHODS = ('excess_cash_flow', 'cash_balance', 'none')
MATURITY_FUNDING_METHODS = ('refinancing_first', 'cash_first', 'specified_cash')
SHORTFALL_TREATMENTS = ('all_or_nothing', 'partial_closing')

# ------------------------------------------------------------ covenant registries
# Metrics map to quantities the engine already computes each year.
METRICS = {
    'gross_leverage': dict(definition='Total debt (all facilities, incl. capitalised PIK) / EBITDA '
                                      'for the test year; undefined if EBITDA <= 0.',
                           engine_field='gross_leverage'),
    'net_leverage': dict(definition='(Total debt - cash) / EBITDA; undefined if EBITDA <= 0.',
                         engine_field='net_leverage'),
    'interest_coverage': dict(definition='EBITDA / (cash interest + commitment fees); '
                                         'undefined if the denominator is 0.',
                              engine_field='interest_coverage'),
    'minimum_cash': dict(definition='Year-end cash balance.', engine_field='cash'),
    'minimum_liquidity': dict(definition='Year-end cash + undrawn available revolver commitments.',
                              engine_field='available_liquidity'),
    'minimum_ebitda': dict(definition='EBITDA for the test year.', engine_field='ebitda'),
}
OPERATORS = ('<=', '<', '>=', '>')
TEST_FREQUENCIES = {'annual': 1, 'semi_annual': 2, 'quarterly': 4, 'monthly': 12}
ACTIVATION_CONDITIONS = {
    'always': (),
    'revolver_utilisation_above': ('value',),      # springing covenant, value in [0, 1]
}
COVENANT_CATEGORIES = ('early_warning', 'maintenance_covenant', 'incurrence_covenant',
                       'event_of_default')
CONSEQUENCES = {
    'notify_only': (),                          # internal early-warning signal only
    'pricing_step_up': ('bps',),
    'borrowing_block': (),
    'cash_sweep_increase': ('pct',),
    'default_interest': ('bps',),
    'event_of_default': (),
}
REMEDIES = {
    'waiver': (), 'waiver_with_fee': ('fee_pct',), 'covenant_reset': (),
    'pricing_amendment': ('bps',), 'maturity_extension': ('years',),
    'additional_collateral': (), 'equity_cure': (),
}
COVENANT_EXECUTION_MILESTONE = 'V0.7'   # no covenant executes before V07-COVENANTS is approved


def policy_supported(policy, facility_type):
    return facility_type in INTEREST_POLICIES[policy]['supported_for']
