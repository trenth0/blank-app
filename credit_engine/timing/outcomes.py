"""V065-OUTCOMES-1 (tranche III, T5): dated default outcomes, claims, recovery and losses.

One verified DatedResult (one path, one contract) -> one immutable, fingerprinted
DatedOutcome. Nothing is re-simulated: claims are read from the default record the ledger
wrote at P8, the recovery measure from the snapshots it released before the default.

Claims (TD20, analyst modelling assumption, not a legal determination of allowed claims),
per facility outstanding on the default date D (half-open accrual, D not accrued):
    claim = principal (incl. capitalized PIK and any unpaid scheduled or maturity principal,
            which was never deducted)
          + accrued uncapitalized PIK
          + accrued cash interest of the open period + due-but-unpaid cash interest
          + accrued commitment fees of the open period + due-but-unpaid fees
Undrawn commitments are not funded exposure. No post-default or default interest, no
acceleration premium. Unpaid tax is a separate borrower obligation (reported, never EAD).
Facilities repaid before D have no claim (original lenders that exited keep no exposure).

Recovery valuation (TD21; existing V0.3 valuation, floor and waterfall unchanged):
    EBITDA basis  method default_year_ebitda: the LAST RELEASED LTM EBITDA on D (snapshot
                  availability <= D; snapshots are never taken on or after a P8 default),
                  following the TD36 hierarchy of the snapshot (history, contract value,
                  accepted fallback). None defined -> recovery UNDETERMINED (reason kept),
                  the default still counts. Legacy default-year EBITDA only under the
                  'legacy_annual' validation map. method normalized_ebitda: the analyst value.
    EV            = max(0, EBITDA basis) x multiple (normalized: basis x multiple)
    distributable = max(0, EV x (1 - restructuring cost) + max(0, cash after payments on D
                    - minimum cash) - priority claims)
    waterfall     absolute priority by recovery_priority, pro rata within equal priority,
                  capped at each claim; residual is equity value
    per facility  claim loss = EAD - recovery; principal loss = max(0, principal - recovery)
                  (recoveries applied to principal first); lender amounts x lender share

Timing and discounting (TD22, TD37, TD40): one borrower default date and one recovery date
for every facility. Recovery date = D + recovery_delay_months calendar months, anchored on D
(add_months with the 'eom' roll: a month-end D maps to month-ends, any other day keeps its
day number clipped to the month length). Receipts after the horizon are kept and dated.
Discounting is optional, at one fixed annual rate r, with ACT/365F between actual dates
(leap days counted), independent of any facility day count:
    recovery PV at D     = R / (1 + r)^((R_date - D).days / 365)
    economic loss at D   = EAD - recovery PV at D
    economic loss at C   = economic loss at D / (1 + r)^((D - C).days / 365)   (C = closing)
Nominal loss is primary.
"""
import dataclasses as _dc
import datetime as _dt
import math

from ..facilities import TOLERANCE, allocate
from ..inputs import RECOVERY_DEFAULT_YEAR_EBITDA, RECOVERY_NORMALIZED_EBITDA, RecoveryAssumptions
from ..recovery import distributable_value, enterprise_value
from ..remedies import EVENTS as REMEDY_EVENTS
from ..remedies import KINDS as REMEDY_KINDS
from .calendar import add_months, fiscal_year_label
from .errors import IdentityMismatchError, TimingRefusal
from .identity import fingerprint
from .ledger import DatedResult, run_dated

OUTCOME_VERSION = 'V065-OUTCOMES-1'
STATUSES = ('performing', 'defaulted', 'default_recovery_undetermined', 'refused')
CLAIM_BASIS_NOTE = ('TD20 analyst modelling assumption: principal (incl. capitalized PIK) + '
                    'accrued uncapitalized PIK + accrued and due-unpaid cash interest + accrued '
                    'and due-unpaid fees at the default date; not a legal determination of '
                    'allowed creditor claims; no post-default interest or acceleration.')
RELTOL = 1e-9


class DatedRecoverySettingsError(ValueError):
    pass


# ------------------------------------------------------------------ settings
def validate_recovery_settings(s):
    """Dated recovery settings: {'valuation': RecoveryAssumptions | dict,
    'recovery_delay_months': int >= 0, 'discount_rate': None | float in [0, 1]}."""
    if not isinstance(s, dict):
        raise DatedRecoverySettingsError('dated recovery settings must be an object')
    if 'recovery_delay_years' in s:
        raise DatedRecoverySettingsError(
            'recovery_delay_years is the annual F6 setting; the dated engine needs an explicit '
            'integer "recovery_delay_months" (fractional years are not converted, TD22)')
    supplied_fp = s.get('fingerprint')          # a supplied identity is only ever CHECKED
    allowed = {'valuation', 'recovery_delay_months', 'discount_rate', 'fingerprint'}
    if set(s) - allowed or not {'valuation', 'recovery_delay_months'} <= set(s):
        raise DatedRecoverySettingsError(f'dated recovery settings need valuation and '
                                         f'recovery_delay_months (optional discount_rate); got '
                                         f'{sorted(s)}')
    v = s['valuation']
    if isinstance(v, dict):
        try:
            v = RecoveryAssumptions(v['method'], v['multiple'], v.get('normalized_ebitda', 0.0),
                                    v['restructuring_cost_pct'], v.get('priority_claims', 0.0))
        except KeyError as e:
            raise DatedRecoverySettingsError(f'valuation is missing {e}') from None
    if not isinstance(v, RecoveryAssumptions):
        raise DatedRecoverySettingsError('valuation must be a RecoveryAssumptions or an object')
    if v.method not in (RECOVERY_DEFAULT_YEAR_EBITDA, RECOVERY_NORMALIZED_EBITDA):
        raise DatedRecoverySettingsError(f'unknown recovery method {v.method!r}')
    for name in ('multiple', 'normalized_ebitda', 'restructuring_cost_pct', 'priority_claims'):
        x = getattr(v, name)
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) or x < 0:
            raise DatedRecoverySettingsError(f'valuation {name} must be a finite number >= 0')
    if v.restructuring_cost_pct > 1:
        raise DatedRecoverySettingsError('restructuring_cost_pct is a decimal <= 1')
    m = s['recovery_delay_months']
    if type(m) is not int or m < 0:
        raise DatedRecoverySettingsError('recovery_delay_months must be a non-negative integer')
    r = s.get('discount_rate')
    if r is not None and (isinstance(r, bool) or not isinstance(r, (int, float))
                          or not math.isfinite(r) or not 0 <= r <= 1):
        raise DatedRecoverySettingsError('discount_rate must be null or a decimal in [0, 1] '
                                         '(F6 bounds)')
    out = dict(valuation=v, recovery_delay_months=m,
               discount_rate=None if r is None else float(r))
    out['fingerprint'] = fingerprint(dict(
        method=v.method, multiple=repr(float(v.multiple)),
        normalized_ebitda=repr(float(v.normalized_ebitda)),
        restructuring_cost_pct=repr(float(v.restructuring_cost_pct)),
        priority_claims=repr(float(v.priority_claims)), recovery_delay_months=m,
        discount_rate=None if r is None else repr(float(r)), version=OUTCOME_VERSION))
    if supplied_fp is not None and supplied_fp != out['fingerprint']:
        raise DatedRecoverySettingsError('stale or forged recovery settings fingerprint: the '
                                         'settings were changed after validation (re-validate '
                                         'the plain settings)')
    return out


def recovery_date(default_date, months):
    return add_months(default_date, months, 'eom')


def act365(a, b):
    return (b - a).days / 365.0


# ------------------------------------------------------------------ outcome records
@_dc.dataclass(frozen=True)
class FacilityClaim:
    facility_id: str
    cohort: str                      # 'original' | 'replacement'
    replaces: str
    facility_type: str
    recovery_priority: int
    lender_share: float
    lender_entry: object             # date or None (no lender position)
    lender_exit: object              # date the lender's position was repaid, or None
    created_date: object             # funding date (closing, or the replacement's funding date)
    closed_date: object              # date the facility was fully repaid, or None
    status_at_end: str               # 'claim_at_default' | 'repaid' | 'outstanding_at_horizon'
    lender_funded: float             # lender cash invested (funding, draws, replacement)
    opening_principal: float         # funded at closing (0 for replacements)
    principal: float                 # at default: incl. capitalized PIK and unpaid principal
    pik_capitalized_to_date: float   # informational; already inside principal
    accrued_pik: float               # uncapitalized
    accrued_cash_interest: float
    unpaid_cash_interest: float
    accrued_fees: float
    unpaid_fees: float
    unpaid_scheduled_principal: float  # of which (inside principal)
    unpaid_maturity_principal: float   # of which (inside principal)
    ead: float
    recovery: object                 # float, or None if undetermined
    claim_loss: object
    principal_loss: object
    lender_ead: float
    lender_principal: float
    lender_recovery: object
    lender_claim_loss: object
    lender_principal_loss: object


@_dc.dataclass(frozen=True)
class DatedOutcome:
    status: str
    path_id: str
    binding: tuple                   # sorted (key, value) pairs; see identity()
    refusal_reason: object
    default_date: object
    default_type: object
    default_fiscal_year: object
    first_missed_obligation: object  # tuple (kind, facility, amount) or None
    unpaid_tax: float                # separate borrower obligation, never EAD
    cash_after_default: object
    borrower_ead: float
    borrower_principal: float
    recovery_status: object          # 'determined' | 'undetermined' | None
    recovery_reason: object
    valuation_measure: object        # tuple of (key, value) pairs or None
    enterprise_value: object
    distributable_value: object
    residual_equity_value: object
    recovery_date: object
    recovery: object
    claim_loss: object
    principal_loss: object
    lender_opening_exposure: float
    lender_ead: float
    lender_principal: float
    lender_recovery: object
    lender_claim_loss: object
    lender_principal_loss: object
    discount: object                 # tuple of (key, value) pairs or None
    facilities: tuple
    notes: tuple
    fingerprint: str = ''

    # ---- convenience flags (never stored separately)
    @property
    def defaulted(self):
        return self.status in ('defaulted', 'default_recovery_undetermined')

    @property
    def borrower_exposure_positive(self):
        return self.defaulted and self.borrower_ead > TOLERANCE

    @property
    def lender_exposed_at_default(self):
        return self.defaulted and self.lender_ead > TOLERANCE

    @property
    def lender_loss_positive(self):
        """True/False when determinable; None for an undetermined recovery with exposure."""
        if not self.lender_exposed_at_default:
            return False
        if self.lender_claim_loss is None:
            return None
        return self.lender_claim_loss > TOLERANCE

    @property
    def borrower_loss_positive(self):
        if not self.borrower_exposure_positive:
            return False
        if self.claim_loss is None:
            return None
        return self.claim_loss > TOLERANCE

    def identity(self):
        return dict(self.binding)

    def record(self):
        return _record(self)

    def verify(self):
        if _fingerprint(self) != self.fingerprint:
            raise IdentityMismatchError('dated outcome does not match its fingerprint')
        _check_invariants(self)
        return self


def _plain(x):
    if _dc.is_dataclass(x) and not isinstance(x, type):
        return {f.name: _plain(getattr(x, f.name)) for f in _dc.fields(x)}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, _dt.date):
        return x.isoformat()
    if isinstance(x, float):
        return repr(x)
    return x


def _record(o):
    rec = _plain(o)
    rec.pop('fingerprint', None)
    return rec


def _fingerprint(o):
    return fingerprint(_record(o))


def _finish(o):
    _check_invariants(o)
    return _dc.replace(o, fingerprint=_fingerprint(o))


def _close(a, b):
    return abs(a - b) <= RELTOL * max(1.0, abs(a), abs(b))


def _finite(x):
    if isinstance(x, float):
        return math.isfinite(x)
    if _dc.is_dataclass(x) and not isinstance(x, type):
        return all(_finite(getattr(x, f.name)) for f in _dc.fields(x))
    if isinstance(x, (list, tuple)):
        return all(_finite(v) for v in x)
    return True


def _check_invariants(o):
    """Conservation and the TD20/T5b invariants (a failure is a defect, never a result)."""
    bad = []
    if not _finite(o):
        bad.append('a non-finite number in the outcome')
    if o.status not in STATUSES:
        bad.append(f'unknown status {o.status}')
    for f in o.facilities:
        parts = (f.principal + f.accrued_pik + f.accrued_cash_interest + f.unpaid_cash_interest
                 + f.accrued_fees + f.unpaid_fees)
        if f.status_at_end == 'claim_at_default' and not _close(f.ead, parts):
            bad.append(f'{f.facility_id}: EAD does not equal its claim components')
        if f.status_at_end != 'claim_at_default' and f.ead != 0.0:
            bad.append(f'{f.facility_id}: a facility without a claim has EAD')
        if f.ead < -TOLERANCE or f.principal < -TOLERANCE:
            bad.append(f'{f.facility_id}: negative exposure')
        if f.unpaid_scheduled_principal + f.unpaid_maturity_principal > f.principal + TOLERANCE:
            bad.append(f'{f.facility_id}: unpaid principal exceeds outstanding principal')
        if not _close(f.lender_ead, f.ead * f.lender_share):
            bad.append(f'{f.facility_id}: lender EAD is not the lender share of EAD')
        if f.recovery is not None:
            if f.recovery < -TOLERANCE or f.recovery > f.ead + TOLERANCE * max(1.0, f.ead):
                bad.append(f'{f.facility_id}: recovery outside [0, EAD]')
            if not _close(f.claim_loss, f.ead - f.recovery) or \
                    not _close(f.principal_loss, max(0.0, f.principal - f.recovery)):
                bad.append(f'{f.facility_id}: loss identities fail')
            if f.lender_recovery > f.lender_ead + TOLERANCE:
                bad.append(f'{f.facility_id}: lender recovery exceeds lender claim')
    if o.defaulted:
        claims = [f for f in o.facilities if f.status_at_end == 'claim_at_default']
        if not _close(o.borrower_ead, sum(f.ead for f in claims)) or \
                not _close(o.lender_ead, sum(f.lender_ead for f in claims)):
            bad.append('outcome EAD does not reconcile to facility claims')
        if o.recovery is not None:
            alloc = sum(f.recovery for f in claims)
            if not _close(alloc, o.recovery) or \
                    not _close(o.recovery + o.residual_equity_value, o.distributable_value):
                bad.append('facility recoveries do not reconcile to distributable value')
            if not _close(o.claim_loss, o.borrower_ead - o.recovery):
                bad.append('borrower claim loss identity fails')
    else:
        if o.borrower_ead or o.lender_ead or o.recovery is not None:
            bad.append('non-default outcome carries exposure or recovery')
    if bad:
        raise AssertionError('dated outcome invariant failed: ' + '; '.join(bad))


# ------------------------------------------------------------------ binding
def _binding(contract, feed, time_grid, tax_settings, market, recovery_settings, result=None):
    prov = dict(feed.provenance)
    b = dict(
        outcome_methodology=OUTCOME_VERSION,
        path_id=str(prov.get('path_id', prov.get('label', 'custom'))),
        feed_kind=prov.get('kind'),
        parent_path_set=prov.get('parent_path_set'),
        subannual_path_set=prov.get('subannual_path_set'),
        feed=feed.fingerprint,
        allocation=feed.allocation.fingerprint,
        base_contract_version=contract.basis['version'],
        contract_timing=contract.basis['timing'],
        dated_contract=contract.fingerprint,
        execution_conventions=contract.basis['execution_conventions'],
        phase_map=contract.phase_map,
        engine=contract.basis['engine'],
        time_grid=time_grid.fingerprint,
        closing=time_grid.closing.isoformat(),
        horizon_end=time_grid.horizon_end.isoformat(),
        tax_settings=repr(tax_settings),
        market=repr(market),
        recovery_settings=recovery_settings['fingerprint'],
        evaluation_scope=repr(contract.evaluation_scope),
    )
    if result is not None:
        b['dated_result'] = result.fingerprint
    return tuple(sorted(b.items()))


# ------------------------------------------------------------------ evaluation
def evaluate_dated_outcome(contract, feed, time_grid, tax_settings, market, recovery_settings,
                           ordering_diagnostics=False, keep_result=False):
    """Run the dated ledger on one feed and build its outcome. An execution refusal
    (TimingRefusal and subclasses) becomes a 'refused' outcome with the reason; integrity
    and input errors propagate. Returns (outcome, result or None)."""
    rs = validate_recovery_settings(recovery_settings)     # unconditional (TIII-R02)
    try:
        result = run_dated(contract, feed, time_grid, tax_settings, market,
                           ordering_diagnostics=ordering_diagnostics)
    except IdentityMismatchError:
        raise
    except TimingRefusal as e:
        binding = _binding(contract, feed, time_grid, tax_settings, market, rs)
        o = _refused(binding, str(e))
        return o, None
    # the result was created by this call and has not left it: its fingerprint was derived
    # from its frozen content a moment ago, so it is not re-verified here (consumers of a
    # stored result call outcome_from_result, which verifies)
    o = outcome_from_result(result, contract, feed, time_grid, tax_settings, market, rs,
                            _fresh=True)
    return o, (result if keep_result else None)


def _refused(binding, reason):
    b = dict(binding)
    return _finish(DatedOutcome(
        status='refused', path_id=b['path_id'], binding=binding, refusal_reason=reason,
        default_date=None, default_type=None, default_fiscal_year=None,
        first_missed_obligation=None, unpaid_tax=0.0, cash_after_default=None,
        borrower_ead=0.0, borrower_principal=0.0, recovery_status=None, recovery_reason=None,
        valuation_measure=None, enterprise_value=None, distributable_value=None,
        residual_equity_value=None, recovery_date=None, recovery=None, claim_loss=None,
        principal_loss=None, lender_opening_exposure=0.0, lender_ead=0.0, lender_principal=0.0,
        lender_recovery=None, lender_claim_loss=None, lender_principal_loss=None, discount=None,
        facilities=(), notes=('execution refused: default status unknown (neither survival '
                              'nor default)',)))


def outcome_from_result(result, contract, feed, time_grid, tax_settings, market, rs, _fresh=False):
    """DatedOutcome of a verified DatedResult; the result must have been produced from
    exactly these inputs (checked against its basis)."""
    if not isinstance(result, DatedResult):
        raise TypeError('a DatedResult is required')
    rs = validate_recovery_settings(rs)                    # unconditional (TIII-R02)
    if not _fresh:
        result.verify()
    basis = dict(result.basis)
    expect = dict(contract=contract.fingerprint, feed=feed.fingerprint,
                  time_grid=time_grid.fingerprint, tax_settings=repr(tax_settings),
                  market=repr(market))
    for k, v in expect.items():
        if basis.get(k) != v:
            raise IdentityMismatchError(f'dated result was produced with a different {k}')
    binding = _binding(contract, feed, time_grid, tax_settings, market, rs, result)
    cs = result.closing_state
    struct = contract.structure()
    opening = {f.id: f.opening_principal for f in struct.facilities}
    min_cash = float(feed.allocation.carried_stocks['minimum_cash'])
    lender_opening = sum(f.opening_principal * f.lender_share for f in struct.facilities)
    d = result.default
    facs_at_default = dict(d['facilities']) if d else {}
    unpaid_by = {}
    if d:
        for u in d['unpaid']:
            unpaid_by[(u['kind'], u['facility'])] = u['amount']
    claims = []
    for fid, f in sorted(cs['facilities'].items()):
        if not f['active'] and not f['closed']:
            continue                                       # never funded
        share = float(f['lender_share'])
        cohort = 'replacement' if f['replaces'] else 'original'
        funded = share * (f['funded'] + f['draws'])
        created = next((e['date'] for e in result.events if e['facility'] == fid
                        and e['kind'] in ('funding', 'replacement_funding')), time_grid.closing)
        closed = next((e['date'] for e in result.events if e['facility'] == fid
                       and e['kind'] == 'facility_closed'), None)
        common = dict(facility_id=fid, cohort=cohort, replaces=f['replaces'] or '',
                      facility_type=_ftype(struct, fid, f), recovery_priority=_prio(
                          struct, contract, fid, f, result),
                      lender_share=share,
                      lender_entry=f['lender_entry'], lender_exit=f['lender_exit'],
                      created_date=created, closed_date=closed,
                      lender_funded=funded, opening_principal=float(opening.get(fid, 0.0)),
                      pik_capitalized_to_date=float(f['pik_capitalized']))
        if fid in facs_at_default:
            a = facs_at_default[fid]
            principal = float(a['principal'])
            parts = dict(accrued_pik=float(a['accrued_pik']),
                         accrued_cash_interest=float(a['accrued_cash_interest']),
                         unpaid_cash_interest=float(a['unpaid_interest']),
                         accrued_fees=float(a['accrued_fees']), unpaid_fees=float(a['unpaid_fees']))
            ead = principal + sum(parts.values())
            claims.append(dict(common, status_at_end='claim_at_default', principal=principal,
                               unpaid_scheduled_principal=float(unpaid_by.get(('scheduled', fid), 0.0)),
                               unpaid_maturity_principal=float(unpaid_by.get(('maturity', fid), 0.0)),
                               ead=ead, lender_ead=ead * share, lender_principal=principal * share,
                               **parts))
        else:
            status = 'repaid' if f['closed'] else 'outstanding_at_horizon'
            claims.append(dict(common, status_at_end=status, principal=0.0,
                               unpaid_scheduled_principal=0.0, unpaid_maturity_principal=0.0,
                               ead=0.0, lender_ead=0.0, lender_principal=0.0, accrued_pik=0.0,
                               accrued_cash_interest=0.0, unpaid_cash_interest=0.0,
                               accrued_fees=0.0, unpaid_fees=0.0))
    base = dict(path_id=dict(binding)['path_id'], binding=binding, refusal_reason=None,
                lender_opening_exposure=lender_opening,
                notes=(CLAIM_BASIS_NOTE,) + remedy_notes(result, struct))
    if d is None:
        facilities = tuple(FacilityClaim(**c, recovery=None, claim_loss=None, principal_loss=None,
                                         lender_recovery=None, lender_claim_loss=None,
                                         lender_principal_loss=None) for c in claims)
        return _finish(DatedOutcome(
            status='performing', default_date=None, default_type=None, default_fiscal_year=None,
            first_missed_obligation=None, unpaid_tax=0.0, cash_after_default=None,
            borrower_ead=0.0, borrower_principal=0.0, recovery_status=None, recovery_reason=None,
            valuation_measure=None, enterprise_value=None, distributable_value=None,
            residual_equity_value=None, recovery_date=None, recovery=None, claim_loss=None,
            principal_loss=None, lender_ead=0.0, lender_principal=0.0, lender_recovery=None,
            lender_claim_loss=None, lender_principal_loss=None, discount=None,
            facilities=facilities, **base))
    D = d['date']
    fmo = d['first_missed_obligation']
    at_default = [c for c in claims if c['status_at_end'] == 'claim_at_default']
    measure, reason = _valuation_measure(result, contract, feed, time_grid, rs, D)
    v = rs['valuation']
    common_out = dict(
        default_date=D, default_type=d['type'],
        default_fiscal_year=d['fiscal_year'],
        first_missed_obligation=(fmo['kind'], fmo['facility'], float(fmo['amount'])),
        unpaid_tax=float(unpaid_by.get(('tax', None), 0.0)), cash_after_default=float(d['cash_after']),
        borrower_ead=sum(c['ead'] for c in at_default),
        borrower_principal=sum(c['principal'] for c in at_default),
        lender_ead=sum(c['lender_ead'] for c in at_default),
        lender_principal=sum(c['lender_principal'] for c in at_default),
        recovery_date=recovery_date(D, rs['recovery_delay_months']),
        valuation_measure=None if measure is None else tuple(sorted(measure.items())), **base)
    if measure is None:
        facilities = tuple(FacilityClaim(**c, recovery=None, claim_loss=None, principal_loss=None,
                                         lender_recovery=None, lender_claim_loss=None,
                                         lender_principal_loss=None) for c in claims)
        return _undetermined(common_out, facilities, reason)
    ev = enterprise_value(measure['ebitda'], v)
    dist = distributable_value(ev, d['cash_after'] - min_cash, v)
    paid = allocate(dist, [(c['facility_id'], c['recovery_priority'], c['ead']) for c in at_default])
    facilities = []
    for c in claims:
        if c['status_at_end'] == 'claim_at_default':
            rec = paid[c['facility_id']]
            sh = c['lender_share']
            pl = max(0.0, c['principal'] - rec)
            facilities.append(FacilityClaim(**c, recovery=rec, claim_loss=c['ead'] - rec,
                                            principal_loss=pl, lender_recovery=rec * sh,
                                            lender_claim_loss=(c['ead'] - rec) * sh,
                                            lender_principal_loss=pl * sh))
        else:
            facilities.append(FacilityClaim(**c, recovery=0.0, claim_loss=0.0, principal_loss=0.0,
                                            lender_recovery=0.0, lender_claim_loss=0.0,
                                            lender_principal_loss=0.0))
    facilities = tuple(facilities)
    claimed = [f for f in facilities if f.status_at_end == 'claim_at_default']
    rec_total = sum(f.recovery for f in claimed)
    out = dict(common_out, status='defaulted', recovery_status='determined', recovery_reason=None,
               enterprise_value=ev, distributable_value=dist,
               residual_equity_value=max(0.0, dist - rec_total), recovery=rec_total,
               claim_loss=sum(f.claim_loss for f in claimed),
               principal_loss=sum(f.principal_loss for f in claimed),
               lender_recovery=sum(f.lender_recovery for f in claimed),
               lender_claim_loss=sum(f.lender_claim_loss for f in claimed),
               lender_principal_loss=sum(f.lender_principal_loss for f in claimed),
               facilities=facilities)
    out['discount'] = _discount(out, rs, time_grid.closing)
    return _finish(DatedOutcome(**out))


def remedy_notes(result, structure):
    """One ('remedy', kind, dates used, amount) entry per default remedy used on the path (RMD-1);
    empty when the terms contain none, so outcomes without remedies keep their identity."""
    if not structure.default_remedies:
        return ()
    used = {}
    for e in result.events:
        kind = REMEDY_EVENTS.get(e['kind'])
        if kind:
            dates, amount = used.get(kind, (set(), 0.0))
            used[kind] = (dates | {e['date']}, amount + e['amount'])
    late = sum(a['amount'] for a in result.closing_state['arrears']) if result.default is None \
        else 0.0
    out = tuple(('remedy', k, len(used[k][0]), float(used[k][1])) for k in REMEDY_KINDS if k in used)
    return out + ((('remedy', 'late_at_horizon', 1, float(late)),) if late > TOLERANCE else ())


def _undetermined(common_out, facilities, reason):
    notes = common_out['notes'] + ('known borrower default with undetermined recovery: counted '
                                   'in default frequency; loss is undetermined (never 0, never '
                                   'full loss)',)
    return _finish(DatedOutcome(
        status='default_recovery_undetermined', recovery_status='undetermined',
        recovery_reason=reason, enterprise_value=None, distributable_value=None,
        residual_equity_value=None, recovery=None, claim_loss=None, principal_loss=None,
        lender_recovery=None, lender_claim_loss=None, lender_principal_loss=None,
        discount=None, facilities=facilities, **dict(common_out, notes=notes)))


def _ftype(struct, fid, f):
    for x in struct.facilities:
        if x.id == fid:
            return x.type
    return 'revolver' if f['commitment'] or fid.split('_r')[0] in {
        x.id for x in struct.facilities if x.type == 'revolver'} else 'term_loan'


def _prio(struct, contract, fid, f, result):
    for x in struct.facilities:
        if x.id == fid:
            return int(x.recovery_priority)
    ev = [e for e in result.events if e['kind'] == 'replacement_funding' and e['facility'] == fid]
    base = f['replaces']
    while base:
        for x in struct.facilities:
            if x.id == base:
                return int(x.recovery_priority)      # make_replacement keeps the priority
        base = result.closing_state['facilities'].get(base, {}).get('replaces')
    raise AssertionError(f'recovery priority of {fid} not found ({len(ev)} funding events)')


def _valuation_measure(result, contract, feed, time_grid, rs, D):
    v = rs['valuation']
    if v.method == RECOVERY_NORMALIZED_EBITDA:
        return dict(ebitda=float(v.normalized_ebitda), source='analyst_normalized_ebitda',
                    measurement_date=None, availability_date=None), None
    if contract.phase_map == 'legacy_annual':
        fy = fiscal_year_label(D - _dt.timedelta(days=1), time_grid.fiscal_year_end_month)
        yr = next(y for y in feed.allocation.years if y.fiscal_year == fy)
        return dict(ebitda=float(yr.total('ebitda')),
                    source='legacy_default_year_ebitda (validation configuration only)',
                    measurement_date=None, availability_date=None, fiscal_year=fy), None
    snap = result.released_snapshot(D)
    if snap is None:
        return None, 'insufficient_history: no reporting snapshot released by the default date'
    if snap.ltm_ebitda is None:
        return None, f'insufficient_history: last released LTM undefined ({snap.ltm_reason})'
    if snap.availability_date > D or snap.measurement_date >= D:
        raise AssertionError('a snapshot not released before the default was used')
    return dict(ebitda=float(snap.ltm_ebitda), source=snap.ltm_source,
                measurement_date=snap.measurement_date,
                availability_date=snap.availability_date), None


def _discount(out, rs, closing):
    r = rs['discount_rate']
    if r is None:
        return None
    D, R = out['default_date'], out['recovery_date']
    t_rec, t_def = act365(D, R), act365(closing, D)
    df_rec, df_def = (1.0 + r) ** t_rec, (1.0 + r) ** t_def
    res = dict(rate=r, day_count='ACT/365F', default_to_recovery_days=(R - D).days,
               closing_to_default_days=(D - closing).days,
               closing_to_recovery_days=(R - closing).days,
               recovery_pv_at_default=out['recovery'] / df_rec,
               lender_recovery_pv_at_default=out['lender_recovery'] / df_rec)
    res['economic_loss_at_default'] = out['borrower_ead'] - res['recovery_pv_at_default']
    res['lender_economic_loss_at_default'] = out['lender_ead'] - res['lender_recovery_pv_at_default']
    res['economic_loss_at_closing'] = res['economic_loss_at_default'] / df_def
    res['lender_economic_loss_at_closing'] = res['lender_economic_loss_at_default'] / df_def
    res['lender_recovery_pv_at_closing'] = out['lender_recovery'] / (1.0 + r) ** act365(closing, R)
    return tuple(sorted(res.items()))


# ------------------------------------------------------------------ lender ledger (TD30)
LENDER_LEDGER_NOTE = ('Sparse dated lender cash flows: funding and additional investment are '
                      'outflows (negative); interest, fees, principal, refinancing proceeds '
                      'received by exiting lenders and recoveries are inflows. Original and '
                      'replacement positions are separate; post-horizon recovery receipts are '
                      'kept. No IRR or return measure.')


def lender_ledger(result, outcome):
    """Optional ledger for one path (does not change any outcome). Rows:
    (date, facility, cohort, kind, amount)."""
    result.verify()
    outcome.verify()
    if dict(outcome.binding).get('dated_result') != result.fingerprint:
        raise IdentityMismatchError('lender ledger: outcome and result do not match')
    cohort = {f.facility_id: f.cohort for f in outcome.facilities}
    rows = [(dte, fid, cohort.get(fid, 'original'), kind, amt)
            for dte, fid, kind, amt in result.lender_cash_flows()]
    if outcome.status == 'defaulted':
        for f in outcome.facilities:
            if f.lender_recovery and f.lender_recovery > 0:
                rows.append((outcome.recovery_date, f.facility_id, f.cohort, 'recovery',
                             f.lender_recovery))
    rows.sort(key=lambda r: (r[0], r[1], r[3]))
    return tuple(rows)


__all__ = ['CLAIM_BASIS_NOTE', 'DatedOutcome', 'DatedRecoverySettingsError', 'FacilityClaim',
           'LENDER_LEDGER_NOTE', 'OUTCOME_VERSION', 'STATUSES', 'act365',
           'evaluate_dated_outcome', 'lender_ledger', 'outcome_from_result', 'recovery_date',
           'validate_recovery_settings']
