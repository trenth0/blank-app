"""Shared contract test inputs (synthetic only)."""
import copy
import json

from credit_engine.contracts import ContractVersion
from tests.helpers import REPO_ROOT

CONTRACT_DIR = REPO_ROOT / 'examples' / 'contracts'
SYNTHETIC_CONTRACT = CONTRACT_DIR / 'synthetic_deal_contract.json'
DOCUMENT_FILES = {'ca-2026-001': CONTRACT_DIR / 'synthetic_credit_agreement.md',
                  'ds-2026-001': CONTRACT_DIR / 'synthetic_deal_sheet.md'}


def synthetic_document():
    return json.loads(SYNTHETIC_CONTRACT.read_text())


def synthetic():
    return ContractVersion(synthetic_document())


def minimal(**facility_overrides):
    """One term loan, no covenants, no provenance."""
    fac = dict(id='tl', type='term_loan', principal=dict(opening_funded=100.0),
               ranking=dict(repayment_priority=1, recovery_priority=1),
               lender_participation=1.0,
               interest=dict(reference_rate='scenario_reference_rate', cash_spread=0.05,
                             policy='cash_pay_only'),
               maturity_year=10)
    for k, v in facility_overrides.items():
        fac[k] = v
    return dict(contract_schema_version='V042-CONTRACT-1', contract_id='minimal-001',
                version=dict(number=1, context='origination'),
                terms=dict(facilities=[fac], cash_sweep=dict(method='none'),
                           maturity_funding=dict(method='refinancing_first'),
                           maturity_shortfall_treatment='all_or_nothing'))


def with_terms(doc, fn):
    d = copy.deepcopy(doc)
    fn(d)
    return d
