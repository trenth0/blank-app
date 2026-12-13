"""Nominal horizon risk metrics over an OutcomeSet (V0.5.1). Pure Python.

Notation: N simulated paths; D = paths with a borrower proxy default by the horizon
T (including defaults with zero exposure); E = paths where the lender has exposure
at the borrower default.

  annual default frequency      d_t  = #{default in year t} / N
  cumulative                    PD_t = #{default by year t} / N
  conditional annual rate       h_t  = #{default in t} / #{no default before t}  (borrower only)
  conditional EAD               sum_{D} EAD / |D|            (zero-EAD defaults included)
  exposure-weighted LGD         sum_{D} loss / sum_{D} EAD
  simple mean LGD               mean over D with EAD > 0 of loss / EAD (transparency only)
  expected loss (primary)       EL = sum_{all paths} loss / N
  decomposition                 EL = PD_T x conditional EAD x LGD_EW   (exact when sum EAD > 0)

Lender metrics use the lender's share of each facility. Two exact lender
decompositions are reported: on the borrower-default set D and on the
lender-exposed set E. Undefined statistics are {"value": null, "reason": code},
never 0. Lender hazard statistics are deferred (decisions.REPORTING_CONVENTIONS).
"""
from ..facilities import TOLERANCE

QUANTILES = (0.0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0)
RECOVERY_BINS = tuple(i / 10 for i in range(11))
IDENTITY_RTOL = 1e-10


def value(v):
    return {'value': v, 'reason': None}


def undefined(reason):
    return {'value': None, 'reason': reason}


def _ratio(num, den, reason):
    return value(num / den) if den > 0 else undefined(reason)


def quantile(sorted_values, q):
    """Linear-interpolation quantile (NumPy's default 'linear' method)."""
    n = len(sorted_values)
    pos = q * (n - 1)
    lo = int(pos)
    hi = min(lo + 1, n - 1)
    return sorted_values[lo] + (sorted_values[hi] - sorted_values[lo]) * (pos - lo)


def _identity(el, freq, cead, lgd, total_ead):
    if total_ead <= 0:
        return dict(holds=el == 0.0, expected_loss=el, product=undefined('zero_total_default_exposure'),
                    note='identity undefined when total default exposure is zero; EL must be 0')
    product = freq * cead['value'] * lgd['value']
    diff = el - product
    holds = abs(diff) <= IDENTITY_RTOL * max(abs(el), 1e-300)
    return dict(holds=holds, expected_loss=el, product=value(product), difference=diff)


def _level(paths, n, ead_key, loss_key, principal_key, ploss_key):
    """Conditional EAD, LGDs and EL for one level on the default set `paths`."""
    k = len(paths)
    total_ead = sum(getattr(o, ead_key) for o in paths)
    total_loss = sum(getattr(o, loss_key) for o in paths)
    total_principal = sum(getattr(o, principal_key) for o in paths)
    total_ploss = sum(getattr(o, ploss_key) for o in paths)
    positive = [o for o in paths if getattr(o, ead_key) > TOLERANCE]
    no_def = 'no_defaults'
    cead = _ratio(total_ead, k, no_def)
    lgd = (undefined(no_def) if k == 0 else
           _ratio(total_loss, total_ead, 'zero_total_default_exposure'))
    mean_lgd = (value(sum(getattr(o, loss_key) / getattr(o, ead_key) for o in positive) / len(positive))
                if positive else undefined('no_defaults_with_positive_exposure'))
    plgd = (undefined(no_def) if k == 0 else
            _ratio(total_ploss, total_principal, 'zero_total_principal_at_default'))
    el = total_loss / n
    out = dict(default_count=k, defaults_with_positive_exposure=len(positive),
               zero_exposure_defaults=k - len(positive),
               total_exposure_at_default=total_ead, total_claim_loss=total_loss,
               conditional_ead=cead, lgd_exposure_weighted=lgd, lgd_simple_mean=mean_lgd,
               principal_lgd_exposure_weighted=plgd,
               expected_loss=el, expected_principal_loss=total_ploss / n)
    out['identity'] = (_identity(el, k / n, cead, lgd, total_ead) if k else
                       dict(holds=el == 0.0, expected_loss=el, product=undefined(no_def)))
    return out


def _by_year(paths, horizon, pred=lambda o: True):
    counts = [0] * horizon
    for o in paths:
        if o.default_year is not None and pred(o):
            counts[o.default_year - 1] += 1
    return counts


def recovery_distribution(paths, ead_key='borrower_ead', rec_key='recovery_value'):
    rates = sorted(getattr(o, rec_key) / getattr(o, ead_key) for o in paths
                   if getattr(o, ead_key) > TOLERANCE)
    if not rates:
        return undefined('no_defaults_with_positive_exposure')
    hist = [0] * (len(RECOVERY_BINS) - 1)
    for r in rates:
        hist[min(int(r * 10), 9)] += 1   # [0,0.1), ..., [0.9,1.0]
    return value(dict(count=len(rates), mean=sum(rates) / len(rates),
                      quantiles={str(q): quantile(rates, q) for q in QUANTILES},
                      histogram=dict(bin_edges=list(RECOVERY_BINS), counts=hist)))


def aggregate(outcome_set):
    """Nominal metrics (a JSON-able dict) for an OutcomeSet."""
    meta = outcome_set.metadata
    outs = outcome_set.outcomes
    n, horizon = len(outs), meta['horizon_years']
    D = [o for o in outs if o.defaulted]
    E = [o for o in D if o.lender_exposed_at_default]
    L = [o for o in E if o.lender_loss_positive]
    annual = _by_year(outs, horizon)
    cumulative, running = [], 0
    for c in annual:
        running += c
        cumulative.append(running)
    at_risk = [n - (cumulative[t - 1] if t else 0) for t in range(horizon)]
    by_type = {k: _by_year(outs, horizon, lambda o, k=k: o.default_type == k)
               for k in ('payment_default', 'maturity_default')}

    borrower = _level(D, n, 'borrower_ead', 'claim_loss', 'borrower_principal_at_default',
                      'principal_loss')
    borrower.update(
        annual_default_count=annual,
        annual_default_frequency=[c / n for c in annual],
        cumulative_default_frequency=[c / n for c in cumulative],
        conditional_annual_default_rate=[_ratio(annual[t], at_risk[t], 'no_paths_at_risk')
                                         for t in range(horizon)],
        default_type_by_year=by_type,
        default_type_totals={k: sum(v) for k, v in by_type.items()},
        horizon_default_frequency=len(D) / n,
        loss_positive_count=sum(1 for o in D if o.claim_loss > TOLERANCE),
        recovery_rate_distribution=recovery_distribution(D),
        expected_loss_pct_of_opening_exposure=_ratio(
            borrower['expected_loss'], meta['opening_exposure']['borrower'],
            'zero_opening_borrower_exposure'))

    lender_d = _level(D, n, 'lender_ead', 'lender_claim_loss', 'lender_principal_at_default',
                      'lender_principal_loss')
    lender_e = _level(E, n, 'lender_ead', 'lender_claim_loss', 'lender_principal_at_default',
                      'lender_principal_loss')
    exited_first = [o for o in outs if o.lender_original_exit_year is not None and
                    (o.default_year is None or o.lender_original_exit_year < o.default_year)]
    status = {}
    for o in outs:
        status[o.lender_status] = status.get(o.lender_status, 0) + 1
    lender = dict(
        exposed_at_default_count=len(E), loss_positive_count=len(L),
        exposed_at_default_frequency=len(E) / n, loss_positive_frequency=len(L) / n,
        annual_exposed_default_count=_by_year(E, horizon),
        expected_loss=lender_d['expected_loss'],
        expected_principal_loss=lender_d['expected_principal_loss'],
        on_borrower_default_set=lender_d, on_lender_exposed_set=lender_e,
        expected_loss_pct_of_opening_exposure=_ratio(
            lender_d['expected_loss'], meta['opening_exposure']['lender'],
            'zero_opening_lender_exposure'),
        recovery_rate_distribution=recovery_distribution(E, 'lender_ead', 'lender_recovery_value'),
        status_counts=status,
        exited_original_before_default_count=len(exited_first),
        replacement_entry_count=sum(1 for o in outs if o.lender_replacement_entry_year is not None),
        hazard=undefined('deferred_exposure_at_risk_not_established_in_annual_model'))
    lender['cohorts'] = _cohorts(outs, n)
    return dict(path_count=n, horizon_years=horizon, borrower=borrower, lender=lender,
                facilities=_facilities(outs, n, len(D)), horizon=_horizon(meta, outs))


def _cohorts(outs, n):
    out = {}
    for cohort in ('original', 'replacement'):
        fs = [(o, f) for o in outs for f in o.facilities if f.cohort == cohort]
        invested = [f.lender_funded for _, f in fs if f.lender_funded > TOLERANCE]
        out[cohort] = dict(
            paths_with_lender_investment=len({o.path_id for o, f in fs if f.lender_funded > TOLERANCE}),
            total_lender_funded=sum(invested, 0.0),
            lender_exposed_defaults=sum(1 for _, f in fs if f.lender_ead > TOLERANCE),
            lender_expected_loss=sum(f.lender_claim_loss for _, f in fs) / n,
            lender_expected_principal_loss=sum(f.lender_principal_loss for _, f in fs) / n)
    return out


def _facilities(outs, n, default_count):
    groups = {}
    for o in outs:
        for f in o.facilities:
            groups.setdefault(f.facility_id, []).append(f)
    out = {}
    for fid, fs in sorted(groups.items()):
        ead = sum(f.ead for f in fs)
        loss = sum(f.claim_loss for f in fs)
        out[fid] = dict(
            cohort=fs[0].cohort, facility_type=fs[0].facility_type, replaces=fs[0].replaces,
            paths_present=len(fs), defaults_with_exposure=sum(1 for f in fs if f.ead > TOLERANCE),
            conditional_ead_on_borrower_defaults=_ratio(ead, default_count, 'no_defaults'),
            lgd_exposure_weighted=_ratio(loss, ead, 'zero_total_default_exposure'),
            expected_loss=loss / n, lender_expected_loss=sum(f.lender_claim_loss for f in fs) / n)
    return out


def _horizon(meta, outs):
    h = meta['horizon_years']
    later = {k: v for k, v in meta['original_facility_maturities'].items() if v > h}
    return dict(years=h, censored_paths=sum(1 for o in outs if not o.defaulted),
                facilities_maturing_after_horizon=later,
                note=('Default frequencies are horizon-limited: defaults after year '
                      f'{h} are not observed.' + (' Some facilities mature after the horizon, '
                                                  'so their maturity risk is not tested.'
                                                  if later else '')))
