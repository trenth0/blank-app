"""Refinancing capacity at maturity.

Total debt the market would support after the maturity date:

    leverage capacity = max(0, EBITDA) x max_leverage
    coverage capacity = max(0, EBITDA) / (min_interest_coverage x refinancing rate)
    refinancing rate  = max(reference rate, 0) + refinancing spread
    total capacity    = min(leverage capacity, coverage capacity)      (0 if market closed)

Debt that is not maturing stays outstanding and uses capacity first:

    new-money capacity = max(0, total capacity - non-maturing debt)

Capacity is a modeled estimate. It does not guarantee market access; the
analyst controls access with `available`. The coverage test applies the
refinancing rate to all debt (a simplification), and ignores fees, new
amortisation and covenants on the refinanced debt.
"""
import math


def refinancing_rate(reference_rate, market):
    return max(reference_rate, 0.0) + market.spread


def refinancing_capacity(ebitda, reference_rate, market):
    """Return dict of leverage, coverage and total debt capacity (USD m)."""
    eligible = max(0.0, ebitda)
    rate = refinancing_rate(reference_rate, market)
    leverage_cap = eligible * market.max_leverage
    if market.min_interest_coverage > 0 and rate > 0:
        coverage_cap = eligible / (market.min_interest_coverage * rate)
    else:
        coverage_cap = math.inf  # no coverage constraint
    total = min(leverage_cap, coverage_cap) if market.available else 0.0
    return dict(rate=rate, leverage_capacity=leverage_cap,
                coverage_capacity=coverage_cap if math.isfinite(coverage_cap) else None,
                total_capacity=total)
