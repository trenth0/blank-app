"""V06-COMPARE: paired contract comparisons and incremental credit-risk attribution.

All results are model-implied, uncalibrated and horizon-limited (docs/METHODOLOGY.md
section 15). The comparison layer only aggregates V0.5 per-path outcomes evaluated on
the SAME verified paths; it never changes them.
"""
from .basis import ComparisonRefused, comparison_basis
from .paired import ComparisonInternalError, paired_metrics

__all__ = ['ComparisonInternalError', 'ComparisonRefused', 'comparison_basis', 'paired_metrics']
