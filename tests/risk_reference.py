"""Independent reference calculation of the nominal risk aggregation.

Written separately from credit_engine.risk.aggregate (plain dictionaries and
explicit loops, no shared helpers) so that the two implementations can check each
other. Returns a flat dict of numbers (None where undefined)."""


def reference(outcome_set):
    recs = [dict(year=o.default_year, ead=o.borrower_ead, loss=o.claim_loss,
                 principal=o.borrower_principal_at_default, ploss=o.principal_loss,
                 lead=o.lender_ead, lloss=o.lender_claim_loss) for o in outcome_set.outcomes]
    n = len(recs)
    horizon = outcome_set.metadata['horizon_years']
    out = {}
    defaults = 0
    for t in range(1, horizon + 1):
        in_year = 0
        for r in recs:
            if r['year'] == t:
                in_year += 1
        at_risk = n - defaults
        out[f'd_{t}'] = in_year / n
        out[f'h_{t}'] = in_year / at_risk if at_risk else None
        defaults += in_year
        out[f'PD_{t}'] = defaults / n
    sum_ead = sum_loss = sum_p = sum_pl = sum_lead = sum_lloss = 0.0
    ratios = []
    for r in recs:
        if r['year'] is None:
            continue
        sum_ead += r['ead']
        sum_loss += r['loss']
        sum_p += r['principal']
        sum_pl += r['ploss']
        sum_lead += r['lead']
        sum_lloss += r['lloss']
        if r['ead'] > 1e-9:
            ratios.append(r['loss'] / r['ead'])
    out['EL'] = sum(r['loss'] for r in recs) / n
    out['EL_principal'] = sum(r['ploss'] for r in recs) / n
    out['lender_EL'] = sum(r['lloss'] for r in recs) / n
    out['cEAD'] = sum_ead / defaults if defaults else None
    out['LGD_EW'] = sum_loss / sum_ead if defaults and sum_ead > 0 else None
    out['LGD_mean'] = sum(ratios) / len(ratios) if ratios else None
    out['PLGD_EW'] = sum_pl / sum_p if defaults and sum_p > 0 else None
    out['lender_cEAD_D'] = sum_lead / defaults if defaults else None
    out['lender_LGD_EW'] = sum_lloss / sum_lead if defaults and sum_lead > 0 else None
    exposed = [r for r in recs if r['year'] is not None and r['lead'] > 1e-9]
    out['lender_exposed'] = len(exposed)
    out['lender_cEAD_E'] = sum(r['lead'] for r in exposed) / len(exposed) if exposed else None
    return out


def from_aggregate(g):
    b, l = g['borrower'], g['lender']
    out = {}
    for t, (d, pd, h) in enumerate(zip(b['annual_default_frequency'],
                                       b['cumulative_default_frequency'],
                                       b['conditional_annual_default_rate']), start=1):
        out[f'd_{t}'], out[f'PD_{t}'], out[f'h_{t}'] = d, pd, h['value']
    out.update(EL=b['expected_loss'], EL_principal=b['expected_principal_loss'],
               lender_EL=l['expected_loss'], cEAD=b['conditional_ead']['value'],
               LGD_EW=b['lgd_exposure_weighted']['value'], LGD_mean=b['lgd_simple_mean']['value'],
               PLGD_EW=b['principal_lgd_exposure_weighted']['value'],
               lender_cEAD_D=l['on_borrower_default_set']['conditional_ead']['value'],
               lender_LGD_EW=l['on_borrower_default_set']['lgd_exposure_weighted']['value'],
               lender_exposed=l['exposed_at_default_count'],
               lender_cEAD_E=l['on_lender_exposed_set']['conditional_ead']['value'])
    return out
