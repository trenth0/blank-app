"""V0.7 observational covenant core - per-path underwriting demonstration (synthetic data only).

    python examples/observational_covenant_demo.py [--paths 200] [--out FILE]

A synthetic middle-market borrower (the shipped illustrative assumptions: first-lien term
loan 200.0, revolver 25.0 commitment, second-lien term loan 50.0) is evaluated on correlated
stochastic "downside" paths with the accepted dated engine. Two covenant packages are then
monitored observationally on the SAME verified paths:

  Package A (more headroom): maximum gross leverage 9.00x, minimum interest coverage 1.50x,
                             minimum LTM EBITDA 18.0 (information covenant: not an EoD)
  Package B (tighter):       maximum gross leverage 7.75x, minimum interest coverage 2.00x,
                             minimum LTM EBITDA 22.0 (information covenant: not an EoD)

Common contract terms (synthetic): quarterly tests on delivery of statements 45 days after
quarter end; notice 5 days after a failed test; grace 5 days, then a 30-day cure period
(serial; for coverage the cure runs 30 days from delivery of notice, concurrently with
grace); an unresolved leverage or coverage breach is an event of default; lender rights:
draw stop on a failed test, acceleration on the event of default (both need lender
instructions that are not modelled); equity cure allowed (cap 5.0, EBITDA deeming) but never
assumed. Notice of a leverage breach is assumed (accepted, labelled) to be delivered 2 days
after identification; notice of a coverage breach is not known (its clocks stay undetermined).

The demonstration is per path: it prints illustrative paths for eight situations and
confirms that both packages leave every financial outcome bit-identical. It reports no
covenant frequencies (CV7) and no attribution (CV8). Nothing here is a calibrated
probability, a real transaction or investment advice.
"""
import argparse
import io
import json
import sys
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from credit_engine.covenants.observe import observe_contract, observe_path  # noqa: E402
from credit_engine.covenants.terms import CovenantPackage  # noqa: E402
from credit_engine.timing.batch import evaluate_contract  # noqa: E402
from tests.covenant_helpers import structure  # noqa: E402
from tests.dated_risk_helpers import batch, recovery  # noqa: E402

SEED = 20261215
MAX_ROWS = 8
BREACH = dict(notice_days=5, grace_days=5, cure_days=30, cure_anchor='grace_end',
              composition='serial', unresolved_is_event_of_default=True,
              cured_by_subsequent_compliance=False, late_notice_rule='silent',
              missing_notice_rule='silent')
RIGHTS = [dict(id='draw_stop', trigger='on_failed_test', termination='on_episode_cure',
               preconditions='unmodelled'),
          dict(id='acceleration', trigger='on_eod_determination', termination='none',
               preconditions='unmodelled')]
CURE = dict(allowed=True, max_uses_total=4, max_consecutive=2, max_amount=5.0,
            mechanic='ebitda_deemed')
TIMING = dict(first_measurement_date='2027-03-31', frequency_months=3,
              test_date=dict(rule='on_delivery'), measurement_basis='end_of_day')
NOTICES = {'LEV': dict(rule='assumed', days=2, accepted=True)}


def package(lev, icr, ebitda):
    th = lambda v: dict(schedule=[{'from': '2027-01-01', 'value': v}])  # noqa: E731
    return dict(schema='covenant_package_v1', covenants=[
        dict(id='LEV', label='maximum gross leverage', kind='maintenance',
             metric='gross_leverage', profile=dict(debt_facilities='all', ebitda_window_months=12),
             operator='<=', threshold=th(lev), timing=TIMING, breach=BREACH, rights=RIGHTS,
             equity_cure=CURE),
        dict(id='ICR', label='minimum interest coverage', kind='maintenance',
             metric='interest_coverage',
             profile=dict(interest_basis='cash_paid', interest_facilities='all',
                          include_commitment_fees=False, window_months=12),
             operator='>=', threshold=th(icr), timing=TIMING,
             breach=dict(BREACH, cure_anchor='notice', composition='concurrent'), rights=RIGHTS,
             equity_cure=CURE),
        dict(id='EBITDA', label='minimum LTM EBITDA (information covenant)', kind='maintenance',
             metric='minimum_ebitda', profile=dict(ebitda_window_months=12), operator='>=',
             threshold=th(ebitda), timing=TIMING,
             breach=dict(BREACH, unresolved_is_event_of_default=False), rights=RIGHTS[:1])])


DEFINITIONS = {'gross_leverage': 'funded debt (all facilities, incl. capitalised PIK) at end of '
                                 'day M / TD36 LTM EBITDA to M',
               'interest_coverage': 'TD36 LTM EBITDA / cash interest paid in (M - 12 months, M]',
               'minimum_ebitda': 'TD36 LTM EBITDA to M (level test)'}


def f(x, nd=3):
    if x is None:
        return '-'
    if isinstance(x, str):
        return x
    return f'{x:.{nd}f}'


def show_path(title, label, rec, outcome, cov_id=None):
    print(f'\n### {title}\nPackage {label}, path {outcome.path_id}: financial outcome '
          f'{outcome.status}' + (f' ({outcome.default_type} on {outcome.default_date})'
                                 if outcome.default_date else '') +
          f'; lender (10% first-lien participation) principal loss '
          f'{f(outcome.lender_principal_loss) if outcome.default_date else "none"}')
    for c in rec.covenants:
        if cov_id and c['covenant_id'] != cov_id:
            continue
        print(f'  {c["covenant_id"]} ({DEFINITIONS[c["metric"]]})')
        print('    M           R           T           numerator    denom.     metric   '
              'threshold headroom  determination')
        shown = [t for t in c['tests'] if t['lifecycle'] != 'CENSORED']
        for t in shown[:MAX_ROWS]:
            print(f'    {t["M"]}  {t["R"]}  {t["T"]}  {f(t.get("numerator")):>10} '
                  f'{f(t.get("denominator")):>9} {f(t.get("metric")):>8} '
                  f'{f(t.get("threshold"), 2):>8} {f(t.get("headroom_abs")):>8}  '
                  f'{t["lifecycle"]}' + (f' ({t["reason"]})' if t.get('reason') and
                                         t['lifecycle'] != 'PASS' and t['lifecycle'] != 'FAIL'
                                         else ''))
        if len(shown) > MAX_ROWS:
            print(f'    ... {len(shown) - MAX_ROWS} later test(s) omitted (all are in the record)')
        for ep in c['episodes'][:2]:
            print(f'    breach episode {ep["seq"]}: identified {ep["breach_date"]}; notice '
                  f'{[(n["date"], n["state"]) for n in ep["notice"]]} ({ep["notice_basis"]})')
            print(f'      clocks {[(k["date"], k["clock"], k["state"]) for k in ep["clocks"]]}')
            cr = ep['cure_right']
            if cr:
                req = cr['required'] or {}
                print(f'      cure right (record only): eligible {cr["eligible_at"]}; window '
                      f'{cr["window"]["state"]} {cr["window"]["opens"]} to '
                      f'{cr["window"]["last"]}; boundary amount {f(req.get("boundary_amount"))}, '
                      f'within cap {req.get("amount_within_cap")}; exercised {cr["exercised"]}')
            print(f'      contractual determination {ep["determination_date"]}: {ep["eod_state"]}'
                  + (f'; continuing failures {ep["continuing_failures"]}'
                     if ep['continuing_failures'] else ''))
            for r in ep['rights']:
                print(f'      right {r["id"]}: {r["status"]}, eligible since {r["eligible_since"]},'
                      f' exercisable {r["exercisable"]}, exercised {r["exercised"]}')
        o = c['outcomes']
        print(f'    outcome classes: test failure {o["test_failure"]["cls"]}, contractual EoD '
              f'{o["contractual_eod"]["cls"]}' + (f' (censored: {o["contractual_eod"]["censored"]})'
                                                  if o['contractual_eod']['censored'] else ''))


def pick(recs, outs, pred):
    for r, o in zip(recs, outs):
        if pred(r, o):
            return r, o
    return None, None


def cov(rec, cid):
    return next(c for c in rec.covenants if c['covenant_id'] == cid)


def fixture_case_7(dc):
    """Labelled deterministic reference fixture (reference case C7 timing): failed leverage
    test 2027-08-14 (110.0 / 22.5 = 4.889x > 4.50x), notice delivered 2027-08-18, cure period
    to 2027-09-17, but a payment default ends the path on 2027-09-10."""
    from credit_engine.covenants.monitor import monitor_covenant
    from tests.covenant_helpers import LEVERAGE, cov, mset, package as pkg, quarter
    p = CovenantPackage(pkg(cov(LEVERAGE, timing=dict(first_measurement_date='2027-06-30'))), dc)
    rec = monitor_covenant(p.covenants[0], p, mset([quarter('2027-06-30', ebitda=22.5)],
                                                   path_end='2027-09-10'),
                           {'L1': dict(rule='dated', deliveries={'2027-08-14': '2027-08-18'})})
    t, ep = rec['tests'][0], rec['episodes'][0]
    print('\n### 7. Payment default before the contractual determination (censored clock)\n'
          'LABELLED DETERMINISTIC REFERENCE FIXTURE (not a simulated path; this configuration '
          'produced no such path). Synthetic: debt 110.0, LTM EBITDA 22.5, maximum 4.50x, '
          'notice 6 days, cure 30 days after notice; payment default on 2027-09-10.')
    print(f'  test M {t["M"]} R {t["R"]} T {t["T"]}: {f(t["numerator"])} / {f(t["denominator"])}'
          f' = {f(t["metric"])}x vs {f(t["threshold"], 2)}x -> {t["lifecycle"]}')
    print(f'  notice {[(n["date"], n["state"]) for n in ep["notice"]]}; clocks '
          f'{[(k["date"], k["clock"], k["state"]) for k in ep["clocks"]]}')
    print(f'  determination would be {ep["determination_date"]} but the path ended first: '
          f'{ep["eod_state"]}; rights {[(r["id"], r["status"]) for r in ep["rights"]]}')
    print(f'  outcome classes: EoD {rec["outcomes"]["contractual_eod"]}')


def demo(paths):
    print('V0.7 observational covenant core - per-path underwriting demonstration')
    print('Synthetic borrower and paths; illustrative only; not calibrated; not a real deal.\n')
    b = batch(paths, anchor_scenario='downside', seed=SEED)
    dc = structure(b.grid, 'base')
    rs = recovery(b)
    pa = CovenantPackage(package(9.00, 1.50, 18.0), dc)
    pb = CovenantPackage(package(7.75, 2.00, 22.0), dc)
    plain = evaluate_contract(dc, b, rs)
    oa, ra = observe_contract(dc, b, rs, pa, NOTICES)
    ob, rb = observe_contract(dc, b, rs, pb, NOTICES)
    print(f'Paths: {paths} correlated downside paths, seed {SEED}; dated contract '
          f'{dc.fingerprint[:12]}; package A {pa.fingerprint[:12]}, package B {pb.fingerprint[:12]}')
    print('Financial identity: outcome-set fingerprint plain / A / B = '
          f'{plain.fingerprint[:12]} / {oa.fingerprint[:12]} / {ob.fingerprint[:12]} -> '
          f'{"IDENTICAL" if plain.fingerprint == oa.fingerprint == ob.fingerprint else "DIFFERENT"}')
    outs = plain.outcomes
    cases = []

    def lev(r):
        return cov(r, 'LEV')

    r, o = pick(ra, outs, lambda r, o: all(cov(r, c)['outcomes']['test_failure']['cls'] ==
                                           'KNOWN_NO_EVENT' for c in ('LEV', 'EBITDA'))
                and o.status == 'performing')
    cases.append(('1. Compliant borrower (leverage covenant)', 'A', r, o, 'LEV'))

    def deteriorating(r, o):
        hs = [t['headroom_abs'] for t in lev(r)['tests'] if t['lifecycle'] == 'PASS']
        return len(hs) >= 4 and not lev(r)['episodes'] and hs[-1] < 0.5 * hs[0] and \
            o.status == 'performing'
    r, o = pick(ra, outs, deteriorating)
    cases.append(('2. Deteriorating leverage headroom without breach', 'A', r, o, 'LEV'))
    r, o = pick(rb, outs, lambda r, o: any(t['lifecycle'] == 'FAIL' for t in lev(r)['tests']))
    cases.append(('3. Failed covenant test (with notice, grace and cure clocks)', 'B', r, o, 'LEV'))
    r, o = pick(rb, outs, lambda r, o: any(e['eod_state'] == 'UNRESOLVED_BREACH'
                                           for e in cov(r, 'EBITDA')['episodes']))
    cases.append(('4. Unresolved contractual breach that is not an event of default', 'B', r, o,
                  'EBITDA'))
    r, o = pick(rb, outs, lambda r, o: o.status == 'performing' and
                lev(r)['outcomes']['contractual_eod']['cls'] == 'KNOWN_EVENT')
    cases.append(('5. Contractual event of default without payment default (rights available, '
                  'unexercised)', 'B', r, o, 'LEV'))
    r, o = pick(rb, outs, lambda r, o: o.default_date is not None and any(
        e['eod_date'] and e['eod_date'] < o.default_date.isoformat() for e in lev(r)['episodes']))
    cases.append(('6. Contractual event of default preceding a payment default', 'B', r, o, 'LEV'))
    r, o = pick(rb, outs, lambda r, o: o.default_date is not None and any(
        e['eod_state'].startswith('censored') for e in lev(r)['episodes']))
    cases.append(('7. Payment default before the contractual determination (censored clock)',
                  'B', r, o, 'LEV'))
    r, o = pick(rb, outs, lambda r, o: any(e['eod_state'] == 'undetermined'
                                           for e in cov(r, 'ICR')['episodes']))
    cases.append(('8. Undetermined test or contractual clock (first-year coverage windows '
                  'incomplete; coverage notice not known, so the cure clock is undetermined)',
                  'B', r, o, 'ICR'))
    for title, label, r, o, cid in cases:
        if r is None and title.startswith('7.'):
            fixture_case_7(dc)
            continue
        if r is None:
            print(f'\n### {title}\nNo path in this configuration shows this situation; see the '
                  'labelled deterministic fixtures in tests/test_cov_cv3_monitor.py.')
            continue
        show_path(title, label, r, o, cid)
        if label == 'B':
            twin = ra[outs.index(o)]
            print(f'  same path under package A: leverage test failures '
                  f'{lev(twin)["outcomes"]["test_failure"]["cls"]}; financial outcome identical '
                  f'({oa.outcomes[outs.index(o)].fingerprint == o.fingerprint})')
    i = outs.index(cases[4][3]) if cases[4][3] is not None else 0
    single = observe_path(dc, b.feed(i), b.grid, b.tax_settings(), b.market(), rs, pb,
                          b.path_ids[i], NOTICES)
    print('\nAudit: single-path re-run of the case-5 path reproduces the batch record exactly: '
          f'{single["covenants"].fingerprint == rb[i].fingerprint}; record bound to outcome '
          f'{single["covenants"].binding["outcome"][:12]}, measurements '
          f'{single["covenants"].binding["measurements"][:12]}')
    print('\nWhy a breach is not a loss: a covenant breach or contractual event of default only '
          'creates conditional lender rights. In this model they are recorded, never exercised; '
          'the lender loses principal only if the borrower actually misses a payment or cannot '
          'repay at maturity and recovery falls short. Case 5 is such a path: an event of '
          'default with every payment made and zero principal loss.')


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--paths', type=int, default=200)
    ap.add_argument('--out')
    args = ap.parse_args(argv)
    buf = io.StringIO()
    with redirect_stdout(buf):
        demo(args.paths)
    text = buf.getvalue()
    print(text, end='')
    if args.out:
        Path(args.out).write_text(text)


if __name__ == '__main__':
    main()
