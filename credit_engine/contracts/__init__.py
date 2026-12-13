"""Versioned contract schema (V042-CONTRACTS): the stable interface between future
deal ingestion (System B) and the quantitative engine (System A).

    from credit_engine.contracts import ContractVersion, financing_to_contract, \\
        contract_to_financing, forecast_contract, apply_change, ChangeRequest

See docs/CONTRACT_SCHEMA.md. Only supported terms execute; everything else is
represented, flagged and refused - never approximated. Importing this package
does not require NumPy unless a stochastic path is evaluated.
"""
from .adapter import (UnsupportedContractError, contract_to_financing, evaluate_contract_path,
                      execution_problems, financing_to_contract, forecast_contract)
from .changes import OPERATIONS, ChangeRequest, ChangeResult, ContractChangeError, apply_change
from .schema import (CONTRACT_SCHEMA_VERSION, ContractValidationError, flatten, normalize_document,
                     resolve)
from .version import ContractVersion, document_hash_problems, verify_lineage

__all__ = ['CONTRACT_SCHEMA_VERSION', 'OPERATIONS', 'ChangeRequest', 'ChangeResult',
           'ContractChangeError', 'ContractValidationError', 'ContractVersion',
           'UnsupportedContractError', 'apply_change', 'document_hash_problems', 'contract_to_financing',
           'evaluate_contract_path', 'execution_problems', 'financing_to_contract', 'flatten',
           'forecast_contract', 'normalize_document', 'resolve', 'verify_lineage']
