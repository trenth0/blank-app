"""Shared synthetic covenant packages for the V0.7 observational core tests (synthetic data
only)."""
import copy

LEVERAGE = dict(
    id='L1', kind='maintenance', metric='gross_leverage',
    profile=dict(debt_facilities='all', ebitda_window_months=12),
    operator='<=', threshold=dict(schedule=[dict(**{'from': '2027-01-01'}, value=4.5)]),
    timing=dict(first_measurement_date='2027-03-31', frequency_months=3,
                test_date=dict(rule='on_delivery'), measurement_basis='end_of_day'),
    breach=dict(notice_days=6, grace_days=0, cure_days=30, cure_anchor='notice',
                unresolved_is_event_of_default=True, cured_by_subsequent_compliance=False),
    rights=[dict(id='acceleration', trigger='on_eod_determination', termination='none',
                 preconditions='unmodelled'),
            dict(id='draw_stop', trigger='on_failed_test', termination='on_episode_cure',
                 preconditions='unmodelled')],
    equity_cure=dict(allowed=True, max_uses_total=4, max_consecutive=2, max_amount=3.0,
                     mechanic='ebitda_deemed'))

COVERAGE = dict(
    id='C1', kind='maintenance', metric='interest_coverage',
    profile=dict(interest_basis='cash_paid', interest_facilities='all',
                 include_commitment_fees=False, window_months=12),
    operator='>=', threshold=dict(schedule=[dict(**{'from': '2027-01-01'}, value=2.5)]),
    timing=dict(first_measurement_date='2027-12-31', frequency_months=3,
                test_date=dict(rule='on_delivery'), measurement_basis='end_of_day'),
    breach=dict(notice_days=None, grace_days=0, cure_days=0,
                unresolved_is_event_of_default=True, cured_by_subsequent_compliance=False))


def cov(base=LEVERAGE, **changes):
    c = copy.deepcopy(base)
    for k, v in changes.items():
        if v is None:
            c.pop(k, None)
        elif isinstance(v, dict) and isinstance(c.get(k), dict) and k not in ('profile', 'domain'):
            c[k] = {**c[k], **v}
        else:
            c[k] = v
    return c


def package(*covs, conventions=None):
    d = dict(schema='covenant_package_v1', covenants=list(covs) or [cov()])
    if conventions is not None:
        d['conventions'] = conventions
    return d


FAC = ('first_lien_tl', 'revolver', 'second_lien_tl')
FLOW_ITEMS = ('interest_paid', 'interest_due', 'commitment_fee_paid', 'commitment_fee_due',
              'scheduled_principal_due', 'scheduled_principal_paid', 'maturity_principal_due',
              'maturity_principal_paid', 'taxes_paid')


def rev(drawn, commitment=50.0, status='open', reconstruction='verified', fid='revolver'):
    """One synthetic revolver stock entry (CV5 tests)."""
    avail = None if commitment is None else (max(0.0, commitment - drawn) if status == 'open'
                                             else 0.0)
    return {fid: dict(funding_date='2027-01-01', maturity='2032-01-01', replaces=None,
                      closed_on=None, drawn=drawn, reconstruction=reconstruction, reason=None
                      if reconstruction == 'verified' else 'synthetic', status=status,
                      commitment=commitment, effective_limit=commitment,
                      eligible_available=avail, last_commitment_change='2027-01-01',
                      last_principal_change=None)}


def snap(debt=110.0, cash=12.0, ebitda=27.0, flows=None, m='2027-06-30', avail='2027-08-14',
         complete=True, sod=None, revolvers=None, sod_revolvers=None):
    """Synthetic MeasurementSnapshot (all debt and flows on first_lien_tl)."""
    from credit_engine.covenants.measurement import MeasurementSnapshot

    def stock(d, c, day):
        return dict(stock_source_date=day, defined=True, reason=None, cash=c, debt_total=d,
                    principal={'first_lien_tl': d, 'revolver': 0.0, 'second_lien_tl': 0.0})
    sums = {}
    for it in FLOW_ITEMS:
        x = (flows or {}).get(it, 0.0)
        sums[it] = {'first_lien_tl': x, 'revolver': 0.0, 'second_lien_tl': 0.0, '_total': x}
    w = dict(window_start_exclusive='x', complete=complete,
             reason=None if complete else 'window_starts_before_closing',
             sums=sums if complete else None)
    sd = sod or (debt, cash)
    stocks = dict(end_of_day=stock(debt, cash, m), start_of_day=stock(sd[0], sd[1], 'prev'))
    if revolvers is not None:
        stocks['end_of_day']['revolvers'] = revolvers
        stocks['start_of_day']['revolvers'] = sod_revolvers if sod_revolvers is not None \
            else revolvers
    return MeasurementSnapshot(dict(
        schema='V07-MEASUREMENT-3' if revolvers is not None else 'V07-MEASUREMENT-2', measurement_date=m, availability_date=avail, lag_days=45,
        engine_snapshot=dict(debt=debt, cash=cash),
        ebitda_ttm=dict(value=ebitda, reason=None if ebitda is not None else 'insufficient_history',
                        source='test'),
        stocks=stocks, flows={str(n): w for n in (3, 6, 9, 12)}))


def mset(snaps, horizon='2029-01-01', path_end=None, lag=45):
    """Synthetic MeasurementSet for replay-mode monitor tests."""
    from credit_engine.covenants.measurement import MeasurementSet
    return MeasurementSet(dict(schema='V07-MEASUREMENT-2', path_id='p0', result='r', lag_days=lag,
                               contract='c', feed='f', time_grid='g', closing='2027-01-01',
                               horizon_end=horizon, path_end=path_end, status='performing',
                               facilities=['first_lien_tl', 'revolver', 'second_lien_tl']), snaps)


def quarter(m, **kw):
    import datetime as dt
    avail = (dt.date.fromisoformat(m) + dt.timedelta(days=kw.pop('lag', 45))).isoformat()
    return snap(m=m, avail=avail, **kw)


STRUCTURES = {
    'base': [],
    'fast_amortization': [('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05)],
    'large_revolver': [('revolver', 'principal/commitment', 40.0)],
    'expensive_debt': [('first_lien_tl', 'interest/cash_spread', 0.075),
                       ('second_lien_tl', 'interest/cash_spread', 0.095)],
}


def structure(grid, name, lag_days=None):
    """Synthetic dated contract variants of the shipped three-facility structure."""
    from credit_engine.contracts.changes import ChangeRequest, apply_change
    from credit_engine.timing.ledger import DatedContract
    from tests.dated_helpers import ALL, conv
    from tests.dated_risk_helpers import shipped_timing
    from tests.timing_helpers import base_version
    v = base_version()
    for fid, field, value in STRUCTURES[name]:
        r = apply_change(v, ChangeRequest(operation='set_facility_term', facility_id=fid,
                                          field=field, value=value, reason='synthetic variant',
                                          requested_by='covenant validation'))
        v = r.after
    return DatedContract(v, shipped_timing(v, lag_days), grid, conv(*ALL))


def with_refused(obs, indices, b, dc, reason='synthetic refusal for the test'):
    """TEST HELPER: the verified observations `obs` re-built with the paths at `indices`
    financially refused by the dated engine (a synthetic refused outcome, a None measurement
    set and an independently built refused-path record), so refused-population handling can be
    exercised on a stochastic batch. Uses the module-private construction token deliberately."""
    from credit_engine.covenants.observe import _record
    from credit_engine.covenants.verified import _TOKEN, VerifiedCovenantObservations
    from credit_engine.timing.outcomes import _refused
    from credit_engine.timing.risk import DatedOutcomeSet
    outs = list(obs.outcome_set.outcomes)
    recs, mss = list(obs.records), list(obs.measurements)
    for i in indices:
        outs[i] = _refused(outs[i].binding, reason)
        mss[i] = None
        recs[i] = _record(obs.package, None, outs[i], obs.inputs,
                          'path refused by the dated engine', path_id=str(outs[i].path_id))
    os_ = DatedOutcomeSet(outs, dc, b.grid, b.path_ids, deterministic_sample=b.deterministic_sample,
                          seed=b.seed, label=None, runtime=dict(workers=1, seconds=0.0), batch=b)
    return VerifiedCovenantObservations(_TOKEN, os_, obs.package, obs.inputs, recs, mss,
                                        'derived')


def with_undetermined_recovery(obs, b, dc):
    """TEST HELPER: `obs` re-built so that every defaulted path is a known default whose recovery
    is undetermined (the dated engine's `default_recovery_undetermined` status: counted in the
    default frequency and the exposure, loss never imputed). Records are re-derived from the
    kept measurement sets against the new outcomes. Uses the private construction token."""
    import dataclasses
    from credit_engine.covenants.observe import _record
    from credit_engine.covenants.verified import _TOKEN, VerifiedCovenantObservations
    from credit_engine.timing.outcomes import _finish
    from credit_engine.timing.risk import DatedOutcomeSet
    none_fields = dict(enterprise_value=None, distributable_value=None, residual_equity_value=None,
                       recovery=None, claim_loss=None, principal_loss=None, lender_recovery=None,
                       lender_claim_loss=None, lender_principal_loss=None, discount=None)
    outs, recs = list(obs.outcome_set.outcomes), list(obs.records)
    for i, o in enumerate(outs):
        if o.status != 'defaulted':
            continue
        fac = tuple(dataclasses.replace(f, recovery=None, claim_loss=None, principal_loss=None,
                                        lender_recovery=None, lender_claim_loss=None,
                                        lender_principal_loss=None) for f in o.facilities)
        outs[i] = _finish(dataclasses.replace(
            o, status='default_recovery_undetermined', recovery_status='undetermined',
            recovery_reason='insufficient_history: synthetic test fixture', facilities=fac,
            **none_fields))
        recs[i] = _record(obs.package, obs.measurements[i], outs[i], obs.inputs)
    os_ = DatedOutcomeSet(outs, dc, b.grid, b.path_ids, deterministic_sample=b.deterministic_sample,
                          seed=b.seed, label=None, runtime=dict(workers=1, seconds=0.0), batch=b)
    return VerifiedCovenantObservations(_TOKEN, os_, obs.package, obs.inputs, recs,
                                        obs.measurements, 'derived')
