"""Read-only extraction of backend report values into display tables.

No credit-risk quantity is computed here: values are read from the V065-RISK-1 reports and
the V065-COMPARISON-1 document. Where a delta is not provided by the backend comparison,
the B - A difference of the two backend values is shown and labelled as such. Undefined
backend values are passed through as None with the backend's reason (never zero).
"""


def _v(x):
    """Backend value/undefined wrapper -> (value, reason)."""
    if isinstance(x, dict) and set(x) >= {'value', 'reason'}:
        return x['value'], x['reason']
    return x, None


def _get(d, *path):
    for k in path:
        if not isinstance(d, dict) or k not in d:
            return None
        d = d[k]
    return d


def _losses(risk):
    v, reason = _v(risk.get('losses'))
    return v, reason


def summary_rows(run):
    """Baseline, alternative and difference for the headline metrics."""
    ra, rb = run.risk_a, run.risk_b
    la, ra_reason = _losses(ra)
    lb, rb_reason = _losses(rb)
    cmp_entry = (run.comparison or {}).get('alternatives', [None])[0]
    cm = _get(cmp_entry, 'losses', 'value', 'metrics') if cmp_entry else None
    rows = []

    def add(metric, population, unit, a, b, delta=None, delta_unit=None, delta_source=None,
            reason=None):
        if delta is None and a is not None and b is not None and delta_source is None:
            delta, delta_source = b - a, 'B - A of the two backend values'
        rows.append(dict(metric=metric, population=population, unit=unit, deal_a=a, deal_b=b,
                         difference=delta, difference_unit=delta_unit or unit,
                         difference_source=delta_source or 'backend paired comparison',
                         reason=reason))

    complete = ra.get('complete_population') and rb.get('complete_population')
    if not complete:
        add('Model-implied borrower default frequency', 'all paths', '%', None, None,
            reason='refused paths present: no complete-population PD/EL (backend policy)')
        return rows
    pa, pb = _get(ra, 'borrower_default', 'default_frequency'), \
        _get(rb, 'borrower_default', 'default_frequency')
    mig = _get(cmp_entry, 'borrower_default_migration') if cmp_entry else None
    add('Model-implied borrower default frequency', 'all paths', '%', pa, pb,
        mig['estimate'] if mig else None, 'pp', None if mig else '')
    if la is None or lb is None:
        add('Expected loss', 'all paths', 'USD m', None, None,
            reason=ra_reason or rb_reason or 'recovery undetermined')
        return rows
    ba, bb = la['borrower'], lb['borrower']
    cead_a, _ = _v(ba['conditional_ead'])
    cead_b, _ = _v(bb['conditional_ead'])
    d = _v(_get(cm, 'borrower', 'conditional_ead_on_borrower_defaults', 'delta'))[0] if cm else None
    add('Conditional EAD (borrower claim)', 'borrower-default paths', 'USD m', cead_a, cead_b, d)
    lgd_a, _ = _v(ba['lgd_exposure_weighted'])
    lgd_b, _ = _v(bb['lgd_exposure_weighted'])
    d = _v(_get(cm, 'borrower', 'lgd_exposure_weighted', 'delta'))[0] if cm else None
    add('Exposure-weighted LGD (borrower claim)', 'borrower-default paths', '%', lgd_a, lgd_b,
        d, 'pp')
    add('Borrower claim expected loss', 'all paths', 'USD m', ba['expected_loss'],
        bb['expected_loss'], _get(cm, 'borrower', 'expected_loss', 'delta'))
    add('Borrower EL / opening borrower debt', 'all paths', '%',
        _v(ba['expected_loss_pct_of_opening_exposure'])[0],
        _v(bb['expected_loss_pct_of_opening_exposure'])[0], delta_unit='pp')
    lla, llb = la['lender'], lb['lender']
    add('Lender expected loss', 'all paths (lender positions)', 'USD m', lla['expected_loss'],
        llb['expected_loss'], _get(cm, 'lender', 'expected_loss', 'delta'))
    add('Lender EL / lender opening exposure', 'all paths', '%',
        _v(lla['expected_loss_pct_of_opening_exposure'])[0],
        _v(llb['expected_loss_pct_of_opening_exposure'])[0], delta_unit='pp')
    add('Lender exposure-positive (exposed at default) frequency', 'all paths', '%',
        lla['exposed_at_default_frequency'], llb['exposed_at_default_frequency'],
        delta_unit='pp')
    add('Lender loss-positive frequency', 'all paths', '%', lla['loss_positive_frequency'],
        llb['loss_positive_frequency'], delta_unit='pp')
    da, _ = _v(ra.get('discounted'))
    db, _ = _v(rb.get('discounted'))
    if da and db:
        add(f'Lender discounted economic loss at closing ({100 * da["rate"]:.1f}% ACT/365F)',
            'all paths', 'USD m', da['lender']['expected_economic_loss_at_closing'],
            db['lender']['expected_economic_loss_at_closing'])
    return rows


def el_reconciliation(risk):
    """EL = PD x conditional EAD x exposure-weighted LGD with the backend's own numbers."""
    L, reason = _losses(risk)
    if L is None:
        return dict(available=False, reason=reason)
    b = L['borrower']
    ident = b['identity']
    return dict(available=True, pd=risk['borrower_default']['default_frequency'],
                conditional_ead=_v(b['conditional_ead'])[0],
                lgd_exposure_weighted=_v(b['lgd_exposure_weighted'])[0],
                product=_v(ident['product'])[0], expected_loss=ident['expected_loss'],
                difference=ident['difference'], holds=ident['holds'])


def timing_series(risk):
    t = risk.get('default_timing') or {}
    fys = _get(t, 'bucket_basis', 'fiscal_years') or []
    L, _ = _losses(risk)
    cum = _get(L, 'borrower', 'cumulative_default_frequency') if L else None
    return dict(fiscal_years=fys, count=t.get('default_count_by_fiscal_year'),
                cumulative_count=t.get('cumulative_default_count'),
                cumulative_frequency=cum,
                payment=_get(t, 'default_type_by_fiscal_year', 'payment_default'),
                maturity=_get(t, 'default_type_by_fiscal_year', 'maturity_default'))


def facility_rows(risk, deal):
    L, _ = _losses(risk)
    if not L:
        return []
    rows = []
    for fid, f in L['facilities'].items():
        rows.append(dict(deal=deal, facility=fid, cohort=f.get('cohort'),
                         conditional_ead=_v(f['conditional_ead_on_borrower_defaults'])[0],
                         lgd_exposure_weighted=_v(f['lgd_exposure_weighted'])[0],
                         expected_loss=f['expected_loss'],
                         lender_expected_loss=f['lender_expected_loss'],
                         defaults_with_exposure=f['defaults_with_exposure']))
    return rows


def intervals(risk):
    """Simulation sampling intervals where the backend defines them."""
    out = []
    bd = risk.get('borrower_default', {})
    iv, reason = _v(_get(bd, 'default_frequency_interval', 'interval'))
    out.append(dict(metric='borrower default frequency (Wilson)', estimate=bd.get('default_frequency'),
                    lower=(iv or {}).get('lower'), upper=(iv or {}).get('upper'), reason=reason))
    boot = _get(risk, 'uncertainty', 'bootstrap')
    if isinstance(boot, dict) and 'intervals' in boot:
        for k, x in boot['intervals'].items():
            v, r = _v(x)
            out.append(dict(metric=f'{k} (bootstrap percentile)', estimate=None,
                            lower=(v or {}).get('lower'), upper=(v or {}).get('upper'), reason=r))
    return out


def completeness(run):
    """Labelling only (no calculation): is this a complete-population result, or did the
    backend refuse paths / leave recoveries undetermined / refuse the paired comparison?"""
    issues = []
    for lab, risk in (('Deal A', run.risk_a), ('Deal B', run.risk_b)):
        ref = refusals(risk)
        if ref:
            issues.append(dict(kind='refused_paths', deal=lab, count=len(ref),
                               of=risk['path_count'],
                               reasons=sorted({str(x['reason'])[:200] for x in ref})[:5]))
        if not risk.get('recovery_complete', True):
            issues.append(dict(kind='recovery_undetermined', deal=lab))
    if run.comparison_refusal:
        issues.append(dict(kind='comparison_refused',
                           reasons=[str(x)[:200] for x in run.comparison_refusal]))
    return dict(status='incomplete' if issues else 'complete', issues=issues)


def refusals(risk):
    return [dict(path_id=x['path_id'], reason=x['reason']) for x in risk.get('refused_paths', [])]
