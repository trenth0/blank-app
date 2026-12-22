"""AASC Tranche IV (AASC-08): explicitly opt-in contractual evaluation of approved AASC runs.

This package is a SEPARATE adapter. It feeds the operating-driver paths of an approved, current
AASC joint run (credit_engine.aasc.joint, Tranche III) into the EXISTING canonical V0.3
contractual engine (credit_engine.forecast through the contract execution gate) one path at a
time, and reuses the existing V0.5 outcome extraction, aggregation and uncertainty functions.
It creates no competing financial model, changes no default production behaviour, no V0.4 path
generation, no contractual semantics, no unsupported-clause refusal and no canonical credit metric
definition. Nothing outside this package imports it, except the opt-in workspace tab.

Modules:
  baseline   complete financial baseline binding and the immutable evaluation manifest
  mapping    versioned operating-path mapping (AASC driver -> canonical engine input)
  evaluate   deterministic reconciliation, same-path parity, path execution, credit outputs
  lender     lender cash-flow ledger, IRR / NPV with explicit root and terminal-claim handling
  compare    same-path term-sheet comparison and contract change-group attribution
  record     immutable evaluation record, export / restore (restored = historical), trace

All outputs are MODEL-IMPLIED results for a SYNTHETIC borrower under stated analyst
assumptions: not calibrated probabilities of default, ratings, forecasts or investment advice.
See docs/AASC_TRANCHE_IV.md and docs/METHODOLOGY.md section 26.
"""
from .baseline import (BASELINE_FORMAT, AascCreditError, baseline_fingerprint,
                       baseline_from_assumptions, baseline_problems, evaluation_manifest)
from .mapping import MAPPING_VERSION, mapping_table
from .evaluate import evaluate
from .lender import LENDER_METHODOLOGY_VERSION, irr, npv
from .compare import attribute_structures, compare_structures
from .record import EvaluationRecord, restore_record

__all__ = ['BASELINE_FORMAT', 'MAPPING_VERSION', 'LENDER_METHODOLOGY_VERSION', 'AascCreditError',
           'baseline_from_assumptions', 'baseline_problems', 'baseline_fingerprint',
           'evaluation_manifest', 'mapping_table', 'evaluate', 'irr', 'npv',
           'compare_structures', 'attribute_structures', 'EvaluationRecord', 'restore_record']
