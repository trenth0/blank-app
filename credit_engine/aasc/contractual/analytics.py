"""AASC Tranche V-A: analyst-facing analytics over a contractual evaluation record.

Read-only views of an EvaluationRecord (credit_engine.aasc.contractual.record). Nothing here
changes a calculation: every number is either a stored per-path value of the record or a
count / interval over those values, and every view names its population (denominator), whether
it is CONDITIONAL, and the record's authority (live = issued by evaluate() in this process;
historical = restored or not issued here).

- inspect_path      replays ONE path through the canonical engine from the record's own bound
                    baseline, executed financing and recorded stochastic inputs, verifies that the
                    replay reproduces the recorded outcome and lender ledger exactly, and returns
                    the full yearly operating, liquidity, leverage, interest, PIK, default,
                    refinancing and recovery lines plus the facility rows.
- credit_chart_data cumulative default frequency by year with Wilson intervals, EAD / LGD on the
                    default set (CONDITIONAL), per-path loss values over all N paths.
- return_chart_data path IRR (defined IRRs only), NPV (resolved paths), gross multiples and net
                    cash, with the IRR status counts that explain every excluded path.
- hurdle_curve      IRR and NPV-at-hurdle below / at / above counts for a list of hurdle rates,
                    under the reviewed boundary policy (lender.BOUNDARY_POLICY).
- waterfall         contribution waterfall of an exact financing-only Shapley attribution with a
                    reconciliation check (reference + sum of contributions = target).

All outputs are MODEL-IMPLIED for a SYNTHETIC borrower; frequencies are simulated, not
calibrated probabilities of default or ratings.
"""
import importlib
import json
import math

from ...contracts.hashing import canonical_json, sha256
from ...risk.uncertainty import wilson, z_value
from .baseline import AascCreditError
from .lender import DEFINED, BOUNDARY_POLICY, _npv_all, _npv_side, threshold_side
from .mapping import MAPPING

ANALYTICS_VERSION = 'AASC-ANALYTICS-1'
YEAR_KEYS = (
    'year', 'status', 'default_type', 'reference_rate',
    # operating performance
    'revenue', 'ebitda', 'maintenance_capex', 'growth_capex', 'capex', 'working_capital',
    'cash_taxes', 'other_operating_cash_costs', 'cfads', 'free_cash_flow', 'excess_cash_flow',
    # liquidity
    'opening_cash', 'cash', 'available_liquidity', 'undrawn_commitments', 'revolver_draw',
    'revolver_paydown', 'minimum_cash_shortfall', 'funding_gap',
    'unfunded_operating_shortfall',
    # leverage and debt
    'opening_debt', 'debt', 'net_debt', 'gross_leverage', 'net_leverage', 'interest_coverage',
    # interest, fees, PIK and principal
    'cash_interest', 'commitment_fees', 'pik_interest', 'unpaid_interest',
    'scheduled_amortization', 'amortization_paid', 'unpaid_amortization',
    'mandatory_prepayment', 'voluntary_prepayment', 'debt_repayment',
    # maturity and refinancing
    'maturity_due', 'maturity_repaid_from_cash', 'maturity_unpaid', 'maturity_funding_method',
    'refinanced_principal', 'replacement_funding', 'refinancing_rate', 'refinancing_gap',
    # default and recovery
    'enterprise_value', 'distributable_value', 'exposure_at_default', 'recovery_value',
    'claim_loss', 'principal_loss', 'lgd',
    # lender lines (engine, lender share)
    'lender_amount_funded', 'lender_interest_received', 'lender_principal_received',
    'lender_recovery_value', 'lender_exposure', 'lender_exposure_at_default', 'lender_loss')
FACILITY_KEYS = (
    'facility_id', 'year', 'facility_type', 'label', 'lender_share', 'created_year', 'replaces',
    'maturity_year', 'opening_principal', 'draw', 'funding', 'cash_interest', 'all_in_cash_rate',
    'commitment_fee', 'pik_interest', 'unpaid_interest', 'scheduled_amortization',
    'amortization_paid', 'sweep_repayment', 'revolver_paydown', 'maturity_due',
    'maturity_repaid_from_cash', 'maturity_repaid_by_refinancing', 'maturity_unpaid',
    'closing_principal', 'closed', 'exposure_at_default', 'recovery_value', 'claim_loss',
    'lender_amount_funded', 'lender_interest_received', 'lender_principal_received',
    'lender_recovery_value', 'lender_claim_loss')
SYNTHETIC = ('Model-implied results for a SYNTHETIC borrower under stated analyst assumptions: '
             'simulated frequencies, not calibrated probabilities of default, ratings, forecasts '
             'or investment advice.')


def _E():
    return importlib.import_module(__package__ + '.evaluate')


def authority(rec):
    from .record import _is_issued
    if rec.origin == 'restored':
        return 'historical'
    return 'live' if _is_issued(rec) else 'historical'


def _require_complete(rec, what):
    r = rec.results
    if r['status'] != 'complete':
        raise AascCreditError(f'{what} unavailable: the evaluation is not complete '
                              f'({r["status"]}: {r.get("reason", "")})')
    return r


def _z(rec):
    return z_value(rec.manifest['settings']['risk']['confidence'])


def _deterministic(rec):
    return not rec.manifest['mapping']['stochastic']


# ------------------------------------------------------------------ path inspection
def _norm(x):
    """The JSON form in which the record stores its content (tuples become lists)."""
    return json.loads(canonical_json(x))


def inspect_path(rec, path_id):
    """Full replay of one recorded path (see module doc). Raises AascCreditError for an unknown
    path or if the replay does not reproduce the recorded inputs, outcome and lender entry."""
    from ...inputs import build_financing, company_from_block
    from ...risk.outcomes import extract_outcome, outcome_record
    from .lender import lender_ledger
    E = _E()
    m = rec.manifest
    entry = next((p for p in rec.paths if p['path_id'] == path_id), None)
    if entry is None:
        raise AascCreditError(f'path {path_id!r} is not in this evaluation')
    B, fin = m['baseline'], m['financing']
    H = B['horizon_years']
    ops = {d: list(B['operating'][d]) for d in MAPPING}
    ops.update({d: list(v) for d, v in entry['stochastic_inputs'].items()})
    head = dict(path_id=path_id, run_path_index=entry['run_path_index'],
                evaluation_id=rec.evaluation_id, authority=authority(rec),
                stochastic_inputs=entry['stochastic_inputs'], label=SYNTHETIC)
    if sha256(canonical_json(ops)) != entry['inputs_fingerprint']:
        raise AascCreditError(f'{path_id}: the recorded stochastic inputs do not reproduce the '
                              'recorded inputs fingerprint')
    if entry['status'] != 'evaluated':
        return dict(head, verified=False, status=entry['status'], reason=entry.get('reason'),
                    years=[], facilities=[], outcome=None, lender=None)
    company = company_from_block(B['company'])
    result, errs = E.run_operating(B, ops, company, build_financing(fin, H))
    if errs:
        raise AascCreditError([f'{path_id}: the replay was refused by the engine'] + errs)
    outcome = extract_outcome(path_id, result, H)
    led = lender_ledger(result, outcome, H, m['settings']['terminal_claims'])
    if _norm(outcome_record(outcome)) != entry['outcome']:
        raise AascCreditError(f'{path_id}: the replay does not reproduce the recorded outcome')
    if _norm(E.lender_entry(led, H)) != entry['lender']:
        raise AascCreditError(f'{path_id}: the replay does not reproduce the recorded lender '
                              'ledger')
    years = []
    for r in result.rows:
        y = {k: r[k] for k in YEAR_KEYS if k in r}
        y['debt_service'] = r['cash_interest'] + r['commitment_fees'] + r['amortization_paid']
        y['ebitda_margin'] = r['ebitda'] / r['revenue'] if r['revenue'] else None
        years.append(y)
    facilities = [{k: f[k] for k in FACILITY_KEYS if k in f} for f in result.facility_rows]
    return dict(head, verified=True, status='evaluated', years=years, facilities=facilities,
                outcome=entry['outcome'], lender=entry['lender'],
                terminal_treatment=m['settings']['terminal_claims'],
                verification='replayed through the canonical engine (run_operating with the '
                             'recorded baseline, executed financing and stochastic inputs); the '
                             'inputs fingerprint, outcome and lender ledger equal the record '
                             'exactly',
                notes=['the path stops in its default year (no rows after default)',
                       'lender cash flows are period 0 (funding) to the horizon; a terminal book '
                       'mark is a valuation convention, not a repayment',
                       'debt_service = cash interest + commitment fees + amortization paid'])


# ------------------------------------------------------------------ credit charts
def _canon(summary):
    """(fields, reason) of a canonical summary: value(dict(...)) or dict(undefined(reason), ...)."""
    if summary.get('reason') is None and isinstance(summary.get('value'), dict):
        return summary['value'], None
    return {k: v for k, v in summary.items() if k not in ('value', 'reason')}, summary['reason']


def zero_default_note(rec, cumulative=None):
    """Presentation note when no path defaults (AASC-VA-R05). The stored record keeps its own
    text (records are immutable); this note never cites an interval that does not exist: a
    deterministic sample has none, a stochastic sample cites its actual Wilson upper bound."""
    paths = rec.paths
    if any(p['outcome'] and p['outcome']['default_year'] is not None for p in paths):
        return None
    H = rec.manifest['baseline']['horizon_years']
    if _deterministic(rec):
        return ('deterministic sample: the single operating trajectory does not default within '
                f'the {H}-year horizon; one trajectory carries no sampling uncertainty to quantify, '
                'and no default under it is not a zero probability of default')
    n = len(paths)
    conf = rec.manifest['settings']['risk']['confidence']
    up = (cumulative[-1]['upper'] if cumulative else
          wilson(0, n, _z(rec))['value']['upper'])
    return (f'zero observed defaults in {n} paths is not proof of zero risk: the '
            f'{100 * conf:g}% Wilson upper bound of the cumulative default frequency by year {H} '
            f'is {100 * up:.2f}% (sampling uncertainty only)')


def credit_chart_data(rec):
    from .lender import _dist, _scope
    r = _require_complete(rec, 'credit charts')
    paths = rec.paths
    n = len(paths)
    H = rec.manifest['baseline']['horizon_years']
    z = _z(rec)
    det = _deterministic(rec)
    dy = [p['outcome']['default_year'] for p in paths]
    cum = []
    for t in range(1, H + 1):
        k = sum(1 for d in dy if d is not None and d <= t)
        row = dict(year=t, count=k, denominator=n, estimate=k / n)
        if det:
            row.update(lower=None, upper=None,
                       interval_note='deterministic sample: no sampling interval')
        else:
            w = wilson(k, n, z)['value']
            row.update(lower=w['lower'], upper=w['upper'])
        cum.append(row)
    u = r['credit']['unconditional']
    stored = u['cumulative_pd']
    if any(abs(c['estimate'] - s) > 1e-12 for c, s in zip(cum, stored)):
        raise AascCreditError('internal: cumulative default frequency does not reconcile to the '
                              'record')
    D = [p['outcome'] for p in paths if p['outcome']['default_year'] is not None]
    pos = [o for o in D if o['borrower_ead'] > 0]
    loss = [p['outcome']['claim_loss'] for p in paths]
    lloss = [p['outcome']['lender_claim_loss'] for p in paths]
    if not D:
        lgd_note = 'no defaulted path: EAD and LGD are not available (nothing to condition on)'
    elif not pos:
        lgd_note = (f'no defaulted path with positive EAD ({len(D)} defaulted): LGD is not '
                    'available')
    else:
        lgd_note = (f'LGD = claim loss / EAD on the {len(pos)} defaulted path(s) with positive EAD'
                    f'{f"; {len(D) - len(pos)} with zero EAD excluded" if len(D) > len(pos) else ""}'
                    '; recovery in the default year')
    zeros = sum(1 for x in loss if x == 0)
    return dict(
        label=SYNTHETIC, authority=authority(rec), evaluation_id=rec.evaluation_id,
        deterministic_sample=det, confidence=rec.manifest['settings']['risk']['confidence'],
        cumulative_pd=cum,
        cumulative_pd_note=('share of ALL N paths in default by the end of each year '
                            '(unconditional); ' +
                            ('deterministic sample: no sampling interval' if det else
                             'Wilson score interval for sampling uncertainty only (model and '
                             'assumption uncertainty are not included)')),
        on_default=dict(
            denominator=len(D), paths=n, conditional=True,
            label=f'CONDITIONAL on borrower default within the horizon ({len(D)} of {n} paths)',
            default_year=[o['default_year'] for o in D],
            ead=[o['borrower_ead'] for o in D],
            lender_ead=[o['lender_ead'] for o in D],
            lgd=[o['claim_loss'] / o['borrower_ead'] for o in pos],
            lgd_denominator=len(pos),
            lender_lgd=[o['lender_claim_loss'] / o['lender_ead'] for o in D
                        if o['lender_ead'] > 0],
            lgd_undefined=len(D) - len(pos),
            canonical=r['credit']['conditional'].get('on_default'),
            lgd_note=lgd_note,
            note='LGD = claim loss / EAD on defaulted paths with positive EAD; recovery in the '
                 'default year'),
        loss_all=dict(denominator=n, conditional=False, values=loss, lender_values=lloss,
                      zero_loss_paths=zeros, lender_zero_loss_paths=sum(1 for x in lloss
                                                                        if x == 0),
                      expected_loss=u['borrower_expected_loss'],
                      lender_expected_loss=u['lender_expected_loss'],
                      summary=_dist(loss, z), lender_summary=_dist(lloss, z),
                      label=_scope(n, n, '')['label'] + ' (ALL paths, zero-loss survivors '
                                                        'included)',
                      note='per-path claim loss over ALL N paths (zero on surviving paths); '
                           'EL = mean (the record\'s canonical unconditional EL)'),
        zero_default_note=zero_default_note(rec, cum))


# ------------------------------------------------------------------ return charts
def _irr_unavailable(ret):
    return ('no path has a defined IRR (status counts: '
            + ', '.join(f'{k} {v}' for k, v in ret['status_counts'].items()) + ')')


def return_chart_data(rec):
    """Chart data whose populations, labels and summary statistics are the record's CANONICAL
    return summary (lender.return_summary); per-path values are taken only for histograms, from
    the same population, and must reconcile to it."""
    from .lender import _scope
    r = _require_complete(rec, 'return charts')
    ret = r['returns']
    s = rec.manifest['settings']
    L = [p['lender'] for p in rec.paths]
    n = len(L)
    resolved = [x for x in L if x['resolved']]
    defined = [x for x in resolved if x['irr']['status'] in DEFINED]
    if len(defined) != ret['irr_defined_count'] or len(resolved) != ret['resolved_path_count']:
        raise AascCreditError('internal: IRR / resolved populations do not reconcile to the '
                              'record')
    out = dict(label=SYNTHETIC, authority=authority(rec), evaluation_id=rec.evaluation_id,
               terminal_treatment=s['terminal_claims'], paths=n,
               boundary_policy=BOUNDARY_POLICY, population=ret['population'])
    irr_f, irr_reason = _canon(ret['irr'])
    out['irr'] = dict(values=[x['irr']['irr'] for x in defined], denominator=len(defined),
                      conditional=len(defined) < n, label=_scope(len(defined), n,
                                                                 'IRR defined')['label'],
                      status_counts=ret['status_counts'],
                      excluded=ret['excluded_from_irr_statistics'],
                      summary=None if irr_reason else irr_f,
                      unavailable=_irr_unavailable(ret) if not defined else None,
                      note='path IRRs over paths with a DEFINED IRR only; complete_loss counts '
                           'as -100%; every excluded path is listed by status')
    f, reason = _canon(ret['npv'])
    if reason:
        out['npv'] = dict(values=None, reason=reason, rate=f.get('rate', s['discount_rate']),
                          denominator=f.get('denominator', len(resolved)),
                          conditional=f.get('conditional', len(resolved) < n),
                          label=f.get('label', _scope(len(resolved), n,
                                                      'terminal claims resolved')['label']))
    else:
        vals, failed = _npv_all(resolved, f['rate'])
        dist, dreason = _canon(f['distribution'])
        if failed:
            raise AascCreditError('internal: path NPVs do not reconcile to the record')
        out['npv'] = dict(values=vals, rate=f['rate'], denominator=f['denominator'],
                          conditional=f['conditional'], label=f['label'],
                          summary=None if dreason else dist, reason=dreason)
    mult = {}
    for key, canon_key, src in (
            ('receipts_to_horizon', 'gross_multiple_receipts_to_horizon', L),
            ('with_terminal_mark', 'gross_multiple_with_terminal_mark', resolved)):
        c = ret[canon_key]
        vals = [x['gross_multiple'][key] for x in src if x['gross_multiple'][key] is not None]
        dist, dreason = _canon(c)
        mult[key] = dict(values=vals, denominator=c['denominator'], conditional=c['conditional'],
                         label=c['label'], note=c['note'],
                         summary=None if dreason else dist, reason=dreason)
    out['multiples'] = mult
    nc, ncr = _canon(ret['net_cash'])
    out['net_cash'] = dict(values=[math.fsum(x['flows']) for x in resolved],
                           denominator=ret['net_cash']['denominator'],
                           conditional=ret['net_cash']['conditional'],
                           label=ret['net_cash']['label'], summary=None if ncr else nc,
                           reason=ncr)
    out['unresolved'] = n - len(resolved)
    return out


def hurdle_curve(rec, rates):
    """For each rate: IRR below / at / above counts over paths with a defined IRR and NPV-at-rate
    below / at / above counts over resolved paths (the boundary policy of the record). The NPV
    side is defined for every resolved path, so it is reported even when no IRR is defined; an
    empty population is reported unavailable with its reason, never as zero counts alone."""
    from .lender import _scope
    r = _require_complete(rec, 'hurdle curve')
    ret = r['returns']
    rates = list(rates)
    for h in rates:
        if not isinstance(h, (int, float)) or isinstance(h, bool) or not math.isfinite(h) \
                or h <= -1 or h > 10:
            raise AascCreditError(f'hurdle rate {h!r} must be a finite number in (-1, 10]')
    L = [p['lender'] for p in rec.paths]
    n = len(L)
    resolved = [x for x in L if x['resolved']]
    defined = [x for x in resolved if x['irr']['status'] in DEFINED]
    irr_label = _scope(len(defined), n, 'IRR defined')['label']
    npv_label = _scope(len(resolved), n, 'terminal claims resolved within the horizon')['label']
    out = []
    for h in rates:
        irr_c = dict(below=0, at=0, above=0)
        for x in defined:
            irr_c[threshold_side(x['flows'], x['irr'], h)] += 1
        npv_c = dict(below=0, at=0, above=0)
        for x in resolved:
            npv_c[_npv_side(x['flows'], h)] += 1
        out.append(dict(rate=h, irr=irr_c, irr_denominator=len(defined), irr_label=irr_label,
                        irr_unavailable=_irr_unavailable(ret) if not defined else None,
                        npv=npv_c, npv_denominator=len(resolved), npv_label=npv_label,
                        npv_unavailable=(f'no resolved path (0 of {n}): every path has a claim '
                                         'outstanding at the horizon' if not resolved else None),
                        paths=n,
                        irr_share_at_or_above=((irr_c['at'] + irr_c['above']) / len(defined)
                                               if defined else None),
                        npv_share_at_or_above=((npv_c['at'] + npv_c['above']) / len(resolved)
                                               if resolved else None),
                        conditional=len(defined) < n or len(resolved) < n))
    return out


# ------------------------------------------------------------------ attribution waterfall
WATERFALL_METRICS = ('lender_expected_loss', 'borrower_expected_loss', 'lender_expected_npv')
RECONCILIATION_TOL = 1e-9


def waterfall(attribution, metric):
    """Waterfall steps from an attribute_structures() result: reference level, one step per
    change group (its exact Shapley contribution, in group order), target level; plus the
    one-at-a-time change of each group for comparison and a reconciliation check."""
    if metric not in WATERFALL_METRICS:
        raise AascCreditError(f'unknown metric {metric!r}')
    if attribution.get('status') != 'complete' or not attribution.get('shapley'):
        raise AascCreditError('no waterfall: the attribution is not a complete decomposition '
                              f'({attribution.get("status")}); infeasible coalitions are listed '
                              'in the attribution')
    res = attribution['shapley'][metric]
    if res.get('total_change') is None or res.get('reference_value') is None:
        raise AascCreditError(f'no waterfall for {metric}: {res.get("reason", "not available")}')
    ref, tgt = res['reference_value'], res['target_value']
    steps, level = [], ref
    for g in attribution['groups']:
        c = res['contributions'][g['id']]
        steps.append(dict(group=g['id'], label=g['label'], start=level, contribution=c,
                          end=level + c, one_at_a_time=res['one_at_a_time'][g['id']],
                          interaction=c - res['one_at_a_time'][g['id']]))
        level += c
    total = math.fsum(s['contribution'] for s in steps)
    residual = (ref + total) - tgt
    scale = max(1.0, abs(ref), abs(tgt))
    return dict(metric=metric, reference=ref, target=tgt, total_change=res['total_change'],
                steps=steps,
                reconciliation=dict(sum_of_contributions=total, residual=residual,
                                    relative_residual=residual / scale,
                                    passed=abs(residual) <= RECONCILIATION_TOL * scale,
                                    efficiency_max_relative_error=res[
                                        'efficiency_max_relative_error'],
                                    note='reference + sum of exact Shapley contributions = '
                                         'target (efficiency); checked per path in the '
                                         'attribution and in aggregate here'),
                interaction_note='interaction = Shapley contribution - one-at-a-time change '
                                 '(non-zero when groups interact)',
                scope=attribution['scope'], label=SYNTHETIC)


__all__ = ['inspect_path', 'credit_chart_data', 'zero_default_note', 'return_chart_data', 'hurdle_curve', 'waterfall',
           'authority', 'ANALYTICS_VERSION']
