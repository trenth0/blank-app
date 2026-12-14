"""V065 tranche III end-to-end dated credit-risk demonstration (synthetic data only).

    python examples/dated_risk_demo.py [--paths 200] [--json examples/dated_risk_demo_output.json]

Every number is printed from the backend (nothing typed by hand). Steps:
  1 analyst assumptions          2 annual stochastic paths        3 intra-year allocation
  4 dated contract preparation   5 dated cash flow and debt        6 default detection
  7 exposure and recovery        8 PD, EAD, LGD and EL             9 paired alternatives
 10 incremental EL attribution  11 audit of one defaulting path (hand-checkable)

Illustrative parameters, NOT empirical calibration: default frequencies are model-implied
under the stated assumptions (no-grace payment/maturity proxy), not ratings or calibrated
PDs.
"""
import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from credit_engine import load_assumptions                                        # noqa: E402
from credit_engine.comparison.attribution import ChangeGroup, _build             # noqa: E402
from credit_engine.contracts import financing_to_contract                       # noqa: E402
from credit_engine.contracts.changes import ChangeRequest                        # noqa: E402
from credit_engine.paths import generate                                         # noqa: E402
from credit_engine.timing import subannual_paths as sp                           # noqa: E402
from credit_engine.timing.batch import PathBatch, audit_path, evaluate_contract  # noqa: E402
from credit_engine.timing.compare import attribute_dated, compare_dated, rebind_timing  # noqa: E402
from credit_engine.timing.contract_time import ContractTiming                   # noqa: E402
from credit_engine.timing.ledger import DatedContract                           # noqa: E402
from credit_engine.timing.risk import dated_risk                                # noqa: E402
from credit_engine.timing.time_grid import TimeGrid                             # noqa: E402

CLOSING, HORIZON = '2027-01-01', '2032-01-01'           # five fiscal years
MATURITY = {'revolver': '2032-01-01', 'first_lien_tl': '2033-01-01',
            'second_lien_tl': '2034-01-01'}
CONVENTIONS = {
    'phase_order': 'V065-P0-P9',
    'amortization_instalments': 'equal_per_regular_period',
    'segment_allocation_30_360': 'cumulative_from_period_start',
    'revolver_cash_management': 'restore_minimum_and_repay_at_ledger_period_ends',
    'replacement_timing': 'inherit_from_replaced_facility',
    'tax_settlement_timing': 'first_day_after_fiscal_year_end'}
ACCEPTED = {k: dict(value=v, accepted_by='demo analyst', reason='synthetic demonstration')
            for k, v in CONVENTIONS.items()}
INTRA_YEAR = dict(schema_version='V065-PATHS-1',
                  volatility=dict(revenue=0.05, ebitda_margin=0.03, reference_rate=0.003),
                  persistence=0.5, correlation='annual_default',
                  description='illustrative intra-year settings (analyst latent inputs)')
# Recovery: last RELEASED LTM EBITDA x 6.5, 5% restructuring cost, 2.0 priority claims,
# recovery 12 months after default, optional 10% ACT/365F discounting (illustrative).
RECOVERY_VALUATION = dict(method='default_year_ebitda', multiple=6.5,
                          restructuring_cost_pct=0.05, priority_claims=2.0)
HISTORY_EBITDA_PER_QUARTER = 7.0    # synthetic pre-closing actuals (28.0 a year)


def ch(fid, field, value, why):
    return ChangeRequest(operation='set_facility_term', facility_id=fid, field=field,
                         value=value, reason=why, requested_by='demo analyst')


ALTERNATIVES = [
    ('amortization_5pct', 'first-lien amortization 1% -> 5% a year',
     ch('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05, 'faster deleveraging')),
    ('revolver_40', 'revolver commitment 25 -> 40 (liquidity)',
     ch('revolver', 'principal/commitment', 40.0, 'larger liquidity line')),
    ('second_lien_spread', 'second-lien cash spread 6.5% -> 8.5%',
     ch('second_lien_tl', 'interest/cash_spread', 0.085, 'pricing alternative')),
]


def grid():
    hist = [dict(metric='ebitda', start=f'2026-{m:02d}-01',
                 end=f'2026-{m + 3:02d}-01' if m < 10 else '2027-01-01',
                 value=HISTORY_EBITDA_PER_QUARTER, availability_date='2027-01-01')
            for m in (1, 4, 7, 10)]
    return TimeGrid(dict(time_grid_schema_version='V065-TIME-GRID-1', closing_date=CLOSING,
                         horizon_end_date=HORIZON, fiscal_year_end_month=12,
                         ledger_period_months=1,
                         accrual_convention='start_inclusive_end_exclusive',
                         tax_payment_timing='fiscal_year_end', history=hist))


def timing_terms(v):
    """Quarterly clocks on quarter-start dates; statements released 45 days after quarter
    end; annual excess-cash-flow sweep paid 90 days after fiscal year-end."""
    fac = {}
    for f in v.terms['facilities']:
        fid = f['id']
        q = dict(frequency_months=3, anchor=MATURITY[fid], roll='same_day', first_stub='none',
                 final_stub='none')
        d = dict(funding_date=CLOSING, maturity_date=MATURITY[fid], day_count='ACT/360',
                 interest_payment=q,
                 rate_reset=dict(frequency_months=3, convention='in_advance', lookback_days=0))
        if fid == 'revolver':
            d['fee_payment'] = q
        if fid == 'first_lien_tl':
            d['amortization'] = q
        if fid == 'second_lien_tl':
            d['pik_capitalization'] = dict(rule='interest_payment_dates')
        fac[fid] = d
    doc = dict(timing_schema_version='V065-CONTRACT-3', contract_id=v.contract_id,
               base_version_fingerprint=v.version_fingerprint,
               calendar=dict(business_day_adjustment='unadjusted', holiday_calendar=None),
               facilities=fac, reporting=dict(measurement_frequency_months=3, lag_days=45),
               cash_sweep=dict(measurement_frequency_months=12, payment_lag_days=90))
    return ContractTiming(doc, v)


def pct(x):
    return 'n/a' if x is None else f'{100 * x:.1f}%'


def section(title):
    print(f'\n{title}\n' + '-' * len(title))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--paths', type=int, default=200)
    ap.add_argument('--json')
    args = ap.parse_args(argv)
    a = load_assumptions(REPO / 'assumptions.json')
    sim = json.loads((REPO / 'examples' / 'simulation_example.json').read_text())
    sim.update(path_count=args.paths, anchor_scenario='downside')
    out = dict(demo='V065 tranche III dated credit risk', synthetic=True,
               calibration_note='illustrative parameters; not empirically calibrated')

    section('1. Analyst assumptions')
    fin = a['financing']
    print(f'Borrower: {a["borrower"]}; opening revenue {a["company"]["opening_revenue"]}, '
          f'cash {a["company"]["opening_cash"]} (minimum {a["company"]["minimum_cash"]})')
    for f in fin['facilities']:
        print(f'  {f["id"]:15s} {f["type"]:9s} principal {f["opening_principal"]:6.1f} '
              f'commitment {f.get("commitment", 0):5.1f} spread {pct(f["cash_spread"])} '
              f'PIK {pct(f.get("pik_rate", 0.0))} recovery rank {f["recovery_priority"]} '
              f'lender share {pct(f["lender_share"])}')
    print(f'Anchor forecast: "downside" scenario; {args.paths} paths, seed {sim["seed"]}, annual '
          f'volatility {sim["volatility"]}, persistence {sim["persistence"]}')
    print(f'Intra-year (analyst latent inputs): {INTRA_YEAR["volatility"]}, persistence '
          f'{INTRA_YEAR["persistence"]}; horizon {CLOSING} to {HORIZON}')
    print(f'Recovery: last released LTM EBITDA x {RECOVERY_VALUATION["multiple"]}, cost '
          f'{pct(RECOVERY_VALUATION["restructuring_cost_pct"])}, priority claims '
          f'{RECOVERY_VALUATION["priority_claims"]}, received 12 months after default; '
          '10% ACT/365F discount view')
    out['assumptions'] = dict(financing=fin, simulation=sim, intra_year=INTRA_YEAR,
                              recovery=dict(RECOVERY_VALUATION, recovery_delay_months=12,
                                            discount_rate=0.10),
                              closing=CLOSING, horizon_end=HORIZON)

    section('2. Annual stochastic paths')
    g = grid()
    ps = generate(a, sim)
    rev = [ps.operating_path(i)[0].revenue for i in range(args.paths)]
    print(f'Path set fingerprint {ps.fingerprint()[:16]}; year-1 revenue range '
          f'{min(rev):.1f} to {max(rev):.1f} (mean {sum(rev) / len(rev):.2f})')

    section('3. Intra-year allocation')
    sub = sp.generate_subannual(ps, g, INTRA_YEAR)
    errs = sub.metadata['aggregation_errors']
    print(f'Monthly path set {sub.fingerprint[:16]}, bound to the annual set; largest '
          f'aggregation error vs annual totals: {max(abs(float(x)) for x in errs.values()):.2e}')
    b = PathBatch(ps, sub, g)

    section('4. Dated contract preparation')
    v = financing_to_contract(fin, 'demo', a['forecast_years'])
    t = timing_terms(v)
    dc = DatedContract(v, t, g, ACCEPTED)
    print(f'Dated contract {dc.fingerprint[:16]}; scope: {dc.evaluation_scope[0]}')
    for c in dc.conventions_in_force:
        print(f'  convention: {c[:110]}')
    rs = dict(valuation=RECOVERY_VALUATION, recovery_delay_months=12, discount_rate=0.10)

    section('5-6. Dated execution and default detection (all paths)')
    base = evaluate_contract(dc, b, rs, label='baseline')
    counts = base.counts()
    print(f'Status counts: {counts}')
    rep = dated_risk(base)
    tim = rep['default_timing']
    print(f'Defaults by fiscal year {tim["bucket_basis"]["fiscal_years"]}: '
          f'{tim["default_count_by_fiscal_year"]}; types {tim["default_type_totals"]}')
    out['risk'] = rep

    section('7-8. Exposure, recovery and PD/EAD/LGD/EL')
    bd = rep['borrower_default']
    L = rep['losses']['value']
    bb, ll = L['borrower'], L['lender']
    iv = bd['default_frequency_interval']['interval']['value']
    print(f'Borrower default frequency {pct(bd["default_frequency"])} '
          f'(Wilson {pct(iv["lower"])} to {pct(iv["upper"])}; simulation sampling only)')
    print(f'Conditional EAD {bb["conditional_ead"]["value"]:.2f}; exposure-weighted LGD '
          f'{pct(bb["lgd_exposure_weighted"]["value"])} (simple mean '
          f'{pct(bb["lgd_simple_mean"]["value"])}); EL {bb["expected_loss"]:.3f} '
          f'= PD x CEAD x LGD: {bb["identity"]["holds"]}')
    print(f'Lender (10% of first lien): exposed at default {ll["exposed_at_default_count"]}, '
          f'loss-positive {ll["loss_positive_count"]}, EL {ll["expected_loss"]:.4f} '
          f'({pct(ll["expected_loss_pct_of_opening_exposure"]["value"])} of opening exposure)')
    disc = rep['discounted']['value']
    print(f'Discounted view (10%, ACT/365F): lender economic EL at closing '
          f'{disc["lender"]["expected_economic_loss_at_closing"]:.4f} (nominal is primary)')

    section('9. Paired financing alternatives (same verified paths)')
    alts, labels, alt_versions = [], [], []
    for key, text, change in ALTERNATIVES:
        av = _build(v, [ChangeGroup(key, (change,))], [0])
        adc = DatedContract(av, rebind_timing(t, av), g, ACCEPTED)
        alts.append(evaluate_contract(adc, b, rs, label=key))
        labels.append(key)
        alt_versions.append(av)
    cmp_doc = compare_dated(base, alts, labels)
    out['comparison'] = cmp_doc
    for (key, text, _), e in zip(ALTERNATIVES, cmp_doc['alternatives']):
        m = e['losses']['value']['metrics']
        mig = e['borrower_default_migration']
        print(f'  {text}: dPD {100 * mig["estimate"]:+.1f} pp (avoided {mig["table"]["n10"]}, '
              f'new {mig["table"]["n01"]}); borrower dEL {m["borrower"]["expected_loss"]["delta"]:+.3f}; '
              f'lender dEL {m["lender"]["expected_loss"]["delta"]:+.4f}; timing '
              f'{e["timing_migration"]["earlier"]} earlier / {e["timing_migration"]["later"]} later')

    section('10. Incremental BORROWER expected-loss attribution (exact Shapley; borrower EL, not lender EL)')
    groups = [ChangeGroup(k, (c,), label=txt) for k, txt, c in ALTERNATIVES]
    att = attribute_dated(v, t, groups, b, rs, ACCEPTED)
    out['attribution'] = att
    print(f'Status: {att["status"]}; {att["evaluations"]} separately executed contracts')
    if att['status'] == 'exact_shapley':
        comps = att['borrower']['shapley']['value']['components']
        for k, c in comps.items():
            print(f'  {k:20s} Shapley {c["estimate"]:+.3f}   one-at-a-time '
                  f'{att["borrower"]["one_at_a_time"][k]["estimate"]:+.3f}')
        print(f'  total {att["borrower"]["total"]["estimate"]:+.3f} = sum of Shapley '
              f'{sum(c["estimate"] for c in comps.values()):+.3f}')

    section('11. Audit of one defaulting path (hand-checkable)')
    o = next(x for x in base.outcomes if x.status == 'defaulted')
    aud = audit_path(dc, b, rs, o.path_id, expected=o)
    m = dict(o.valuation_measure)
    print(f'Path {o.path_id}: {o.default_type} on {o.default_date}; first missed '
          f'{o.first_missed_obligation[0]} of {o.first_missed_obligation[1]} '
          f'({o.first_missed_obligation[2]:.4f})')
    for f in o.facilities:
        if f.status_at_end == 'claim_at_default':
            print(f'  {f.facility_id:15s} claim {f.ead:9.4f} = principal {f.principal:.4f} + '
                  f'accrued PIK {f.accrued_pik:.4f} + accrued interest {f.accrued_cash_interest:.4f}'
                  f' + unpaid interest {f.unpaid_cash_interest:.4f} + fees '
                  f'{f.accrued_fees + f.unpaid_fees:.4f}; rank {f.recovery_priority}; recovery '
                  f'{f.recovery:.4f}')
    ev = m['ebitda'] * RECOVERY_VALUATION['multiple']
    print(f'  LTM EBITDA {m["ebitda"]:.4f} (measured {m["measurement_date"]}, released '
          f'{m["availability_date"]}, source {m["source"]})')
    print(f'  EV = {m["ebitda"]:.4f} x 6.5 = {ev:.4f}; distributable = EV x 0.95 + excess cash '
          f'{max(0.0, o.cash_after_default - a["company"]["minimum_cash"]):.4f} - 2.0 = '
          f'{o.distributable_value:.4f}')
    print(f'  borrower claim loss {o.claim_loss:.4f}; recovery received {o.recovery_date}')
    rows = aud['lender_ledger']
    for r in (rows[0], rows[-1]):
        print(f'  lender ledger row: {r[0]} {r[1]} {r[2]} {r[3]} {r[4]:+.4f}')
    print(f'  ({len(rows)} dated lender rows; funding negative, receipts positive)')
    out['audit'] = dict(path_id=o.path_id, outcome=o.record(),
                        lender_ledger=[[r[0].isoformat(), r[1], r[2], r[3], r[4]] for r in rows])
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=1, default=str, sort_keys=True))
        print(f'\nStructured output written to {args.json}')


if __name__ == '__main__':
    main()
