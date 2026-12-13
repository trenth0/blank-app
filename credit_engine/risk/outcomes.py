"""Per-path credit outcomes extracted from one engine result (V0.5.0).

extract_outcome(path_id, result, horizon_years) is a pure function: no
aggregation, no randomness, no change to the engine result. Every amount is
NOMINAL (USD millions) at the default year-end, read from the V0.3 recovery
waterfall; nothing is re-estimated here.

Definitions (docs/METHODOLOGY.md section 14):
  default_year      first year with a payment or maturity proxy default; None if the
                    path reaches the horizon without one (censored at the horizon)
  ead               exposure at default = principal (incl. capitalised PIK and unpaid
                    scheduled/maturity principal) + unpaid cash interest and fees
  principal_at_default = ead - unpaid cash interest and fees
  claim_loss        ead - recovery value;   principal_loss  (recoveries applied to
                    principal first, METHODOLOGY Q9)
  lender_*          the same, times the lender's share of each facility
  cohort            'original' (in place at closing) or 'replacement' (created at a
                    maturity, <id>_r<year>); participation in a replacement is a NEW
                    lender investment
"""
from dataclasses import dataclass

from ..facilities import TOLERANCE


@dataclass(frozen=True)
class FacilityOutcome:
    facility_id: str
    facility_type: str
    cohort: str                  # 'original' | 'replacement'
    replaces: str                # '' for original facilities
    created_year: int            # 0 = at closing
    closed_year: object          # first year-end at which the facility was closed (repaid), or None
    recovery_priority: int
    lender_share: float
    lender_funded: float         # lender cash invested in this facility over the path (incl. closing)
    ead: float                   # 0.0 unless the borrower defaulted with this facility outstanding
    principal_at_default: float
    recovery_value: float
    claim_loss: float
    principal_loss: float
    lender_ead: float
    lender_principal_at_default: float
    lender_recovery_value: float
    lender_claim_loss: float
    lender_principal_loss: float


@dataclass(frozen=True)
class PathOutcome:
    path_id: str
    horizon_years: int
    last_year: int
    default_year: object         # int or None (censored at the horizon)
    default_type: object         # 'payment_default' | 'maturity_default' | None
    borrower_ead: float
    borrower_principal_at_default: float
    recovery_value: float
    distributable_value: float
    claim_loss: float
    principal_loss: float
    lender_opening_exposure: float          # lender's original positions at closing
    lender_ead: float
    lender_principal_at_default: float
    lender_recovery_value: float
    lender_claim_loss: float
    lender_principal_loss: float
    lender_status: str           # no_position | repaid | outstanding | defaulted
    lender_original_exit_year: object        # year all original lender positions were repaid
    lender_replacement_funded: float         # new investment in replacement facilities
    lender_replacement_entry_year: object    # first year the lender funded a replacement
    facilities: tuple

    @property
    def defaulted(self):
        return self.default_year is not None

    @property
    def lender_exposed_at_default(self):
        return self.defaulted and self.lender_ead > TOLERANCE

    @property
    def lender_loss_positive(self):
        return self.lender_exposed_at_default and self.lender_claim_loss > TOLERANCE


def _num(x):
    return 0.0 if x is None else float(x)


def extract_outcome(path_id, result, horizon_years):
    """PathOutcome for one V0.3 ModelResult (deterministic scenario or stochastic path)."""
    from .. import lender_investment_status
    rows, frows = result.rows, result.facility_rows
    last = rows[-1]
    defaulted = bool(last['default_proxy'])
    by_fac = {}
    for f in frows:
        by_fac.setdefault(f['facility_id'], []).append(f)
    facilities = []
    for fid, fr in by_fac.items():
        first, final = fr[0], fr[-1]
        created = int(first['created_year'])
        share = float(first['lender_share'])
        closed_year = next((f['year'] for f in fr if f['closed']), None)
        funded = sum(_num(f['lender_amount_funded']) for f in fr)
        if created == 0:
            funded += share * float(first['opening_principal'])
        at_default = defaulted and final['year'] == last['year']
        ead = _num(final['exposure_at_default']) if at_default else 0.0
        unpaid = _num(final['unpaid_interest']) if at_default else 0.0
        principal = max(0.0, ead - unpaid)
        get = (lambda k: _num(final[k])) if at_default else (lambda k: 0.0)  # noqa: E731
        facilities.append(FacilityOutcome(
            facility_id=fid, facility_type=first['facility_type'],
            cohort='replacement' if first['replaces'] else 'original',
            replaces=first['replaces'] or '', created_year=created, closed_year=closed_year,
            recovery_priority=int(first['recovery_priority']), lender_share=share,
            lender_funded=funded, ead=ead, principal_at_default=principal,
            recovery_value=get('recovery_value'), claim_loss=get('claim_loss'),
            principal_loss=get('principal_loss'), lender_ead=get('lender_exposure_at_default'),
            lender_principal_at_default=share * principal,
            lender_recovery_value=get('lender_recovery_value'),
            lender_claim_loss=get('lender_claim_loss'),
            lender_principal_loss=get('lender_principal_loss')))
    facilities.sort(key=lambda f: (f.created_year, f.facility_id))
    originals = [f for f in facilities if f.cohort == 'original' and f.lender_share > 0]
    exit_year = None
    if originals and all(f.closed_year is not None for f in originals):
        exit_year = max(f.closed_year for f in originals)
    repl = [f for f in facilities if f.cohort == 'replacement' and f.lender_funded > TOLERANCE]
    total = lambda k: sum(getattr(f, k) for f in facilities)  # noqa: E731
    return PathOutcome(
        path_id=str(path_id), horizon_years=int(horizon_years), last_year=int(last['year']),
        default_year=int(last['year']) if defaulted else None,
        default_type=last['default_type'] if defaulted else None,
        borrower_ead=total('ead'), borrower_principal_at_default=total('principal_at_default'),
        recovery_value=total('recovery_value'),
        distributable_value=_num(last['distributable_value']) if defaulted else 0.0,
        claim_loss=total('claim_loss'), principal_loss=total('principal_loss'),
        lender_opening_exposure=sum(f.lender_share * float(by_fac[f.facility_id][0]['opening_principal'])
                                    for f in facilities if f.created_year == 0),
        lender_ead=total('lender_ead'),
        lender_principal_at_default=total('lender_principal_at_default'),
        lender_recovery_value=total('lender_recovery_value'),
        lender_claim_loss=total('lender_claim_loss'),
        lender_principal_loss=total('lender_principal_loss'),
        lender_status=lender_investment_status(result),
        lender_original_exit_year=exit_year,
        lender_replacement_funded=sum(f.lender_funded for f in repl),
        lender_replacement_entry_year=min((f.created_year for f in repl), default=None),
        facilities=tuple(facilities))


def outcome_record(o):
    """Plain JSON-able record of a PathOutcome (for fingerprints and storage)."""
    from dataclasses import asdict
    return asdict(o)


def outcome_from_record(rec):
    rec = dict(rec)
    rec['facilities'] = tuple(FacilityOutcome(**f) for f in rec['facilities'])
    return PathOutcome(**rec)
