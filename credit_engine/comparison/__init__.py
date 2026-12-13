"""V06-COMPARE: paired contract comparisons and incremental credit-risk attribution.

All results are model-implied, uncalibrated and horizon-limited (docs/METHODOLOGY.md
section 15). The comparison layer only aggregates V0.5 per-path outcomes evaluated on
the SAME verified paths; it never changes them.
"""
from .basis import ComparisonRefused, comparison_basis
from .attribution import AttributionError, ChangeGroup, attribute
from .output import (FORMAT, ComparisonFileError, compare_outcomes, comparison_problems,
                     load_comparison, save_comparison)
from .paired import ComparisonInternalError, paired_metrics
from .uncertainty import ComparisonSettingsError, newcombe_paired

__all__ = ['FORMAT', 'AttributionError', 'ChangeGroup', 'ComparisonFileError', 'ComparisonInternalError',
           'ComparisonRefused', 'ComparisonSettingsError', 'attribute', 'compare_outcomes',
           'comparison_basis', 'comparison_problems', 'load_comparison', 'newcombe_paired',
           'paired_metrics', 'save_comparison']
