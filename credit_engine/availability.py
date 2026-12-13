"""Revolver borrowing availability, decision F2 (approved 2026-12-13, V0.5.3).

A revolver's `availability` block (financing input, Layer B) limits NEW draws
only. Commitment, effective borrowing limit, incremental draw capacity and the
outstanding balance are kept separate. A lower availability never cancels the
commitment and never repays outstanding debt (no mandatory prepayment); the
commitment fee is still charged on commitment - principal.

Types:
    absent or {"type": "full_commitment"}
        capacity = max(0, commitment - outstanding)                   (V0.3 rule)
    {"type": "limit_schedule", "limit": number or one per year,
     "deficiency_treatment": "no_new_draws_only"}
        capacity = max(0, min(commitment, limit[t]) - outstanding)
        If outstanding exceeds the limit, the only consequence is that no new
        draws are possible ("no_new_draws_only").
    {"type": "draw_stop",
     "condition": {"metric": m, "operator": op, "threshold": x},
     "observation": "prior_year_end",
     "first_year": {"treatment": "opening_value", "value": v}
                 | {"treatment": "block_new_draws"} | {"treatment": "permit_new_draws"},
     "undefined_metric_treatment": "block_new_draws" | "permit_new_draws"}
        New draws in year t are stopped when `metric op threshold` is TRUE on
        the metric observed at the end of year t-1 (no look-ahead). Year 1 has
        no prior modelled year-end, so the contract must say what applies.
        If the prior metric is undefined (e.g. leverage with EBITDA <= 0), the
        explicit undefined-metric treatment applies.

Metrics (definitions as in the contract registry): gross_leverage and
net_leverage (undefined if EBITDA <= 0), interest_coverage (undefined if cash
interest + fees = 0), minimum_cash (year-end cash), minimum_ebitda (EBITDA).
minimum_liquidity is excluded: liquidity includes availability itself
(circular). Borrowing bases, collateral eligibility, covenant-linked draw stops
and mandatory prepayments are not supported. Revenue or EBITDA is never used
in place of eligible collateral.
"""
from dataclasses import dataclass

FULL_COMMITMENT = 'full_commitment'
LIMIT_SCHEDULE = 'limit_schedule'
DRAW_STOP = 'draw_stop'
NO_NEW_DRAWS_ONLY = 'no_new_draws_only'
PRIOR_YEAR_END = 'prior_year_end'
OPENING_VALUE = 'opening_value'
BLOCK = 'block_new_draws'
PERMIT = 'permit_new_draws'

# metric -> consolidated row field observed at the prior year-end
METRIC_FIELDS = {'gross_leverage': 'gross_leverage', 'net_leverage': 'net_leverage',
                 'interest_coverage': 'interest_coverage', 'minimum_cash': 'cash',
                 'minimum_ebitda': 'ebitda'}
OPERATORS = {'<=': lambda a, b: a <= b, '<': lambda a, b: a < b,
             '>=': lambda a, b: a >= b, '>': lambda a, b: a > b}


@dataclass(frozen=True)
class Availability:
    type: str = FULL_COMMITMENT
    limits: tuple = ()                 # limit_schedule: one limit per forecast year
    metric: str = None                 # draw_stop
    operator: str = None
    threshold: float = None
    first_year_treatment: str = None
    first_year_value: float = None
    undefined_treatment: str = None


FULL = Availability()


def build_availability(block, years):
    """Settings from a validated availability block (or None = full commitment)."""
    if block is None or block['type'] == FULL_COMMITMENT:
        return FULL
    if block['type'] == LIMIT_SCHEDULE:
        limit = block['limit']
        limits = tuple(float(x) for x in limit) if isinstance(limit, list) \
            else (float(limit),) * years
        return Availability(LIMIT_SCHEDULE, limits=limits)
    c, first = block['condition'], block['first_year']
    return Availability(DRAW_STOP, metric=c['metric'], operator=c['operator'],
                        threshold=float(c['threshold']),
                        first_year_treatment=first['treatment'],
                        first_year_value=first.get('value'),
                        undefined_treatment=block['undefined_metric_treatment'])


def observed_metric(av, prior_row):
    """The metric value the draw-stop test uses for this year (None = undefined).

    Only the PRIOR year's row is read; the current year is never consulted."""
    if prior_row is None:
        return av.first_year_value
    return prior_row[METRIC_FIELDS[av.metric]]


def draws_stopped(av, prior_row):
    if av.type != DRAW_STOP:
        return False
    if prior_row is None and av.first_year_treatment != OPENING_VALUE:
        return av.first_year_treatment == BLOCK
    value = observed_metric(av, prior_row)
    if value is None:
        return av.undefined_treatment == BLOCK
    return OPERATORS[av.operator](value, av.threshold)


def borrowing_limit(av, commitment, year):
    """Effective borrowing limit for the year: never above the commitment."""
    if av.type == LIMIT_SCHEDULE:
        return min(commitment, av.limits[year - 1])
    return commitment


def draw_capacity(av, commitment, principal, year, prior_row):
    """(effective limit, incremental capacity for new draws, draws stopped)."""
    limit = borrowing_limit(av, commitment, year)
    stopped = draws_stopped(av, prior_row)
    capacity = 0.0 if stopped else max(0.0, limit - principal)
    return limit, capacity, stopped
