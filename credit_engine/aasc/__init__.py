"""Analyst-Anchored Stochastic Calibration (AASC), Tranche I: analyst forecast foundation.

What this package is: the versioned, validated representation of an analyst's multi-period
bear / base / bull operating forecast, controlled import of that forecast, a probability-anchor
schema with explicit analyst approval, and an ILLUSTRATIVE calibration preview.

What it is not: nothing here feeds production simulation, PD, LGD, EAD, expected loss, lender
IRR, covenants or any other production credit metric (Tranche I; see docs/AASC_TRANCHE_I.md).
Nothing here is an empirical calibration or a rating. Synthetic data only.

The package is deterministic and uses the standard library only (workbook import additionally
needs the optional ``openpyxl`` dashboard dependency and says so when it is missing).
"""
from .canonical import canonical_json, fingerprint
from .drivers import DRIVERS, driver, driver_ids
from .schema import (FREQUENCIES, SCENARIOS, SCHEMA_VERSION, AascError, validate_points,
                     point_warnings)
from .versions import ForecastLedger, ForecastSnapshot
from .calibration import (PiecewiseNormal, AnchorLedger, preview, propose_percentiles,
                          validate_anchor, propose_for_snapshot, calibration_table)

__all__ = ['canonical_json', 'fingerprint', 'DRIVERS', 'driver', 'driver_ids', 'FREQUENCIES',
           'SCENARIOS', 'SCHEMA_VERSION', 'AascError', 'validate_points', 'point_warnings',
           'ForecastLedger', 'ForecastSnapshot', 'PiecewiseNormal', 'AnchorLedger', 'preview',
           'propose_percentiles', 'validate_anchor', 'propose_for_snapshot',
           'calibration_table']
