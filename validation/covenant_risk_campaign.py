"""V0.7 covenant risk tranche (CV5, CV7, CV8) - focused seeded validation campaign.
Software and financial validation only; NOT empirical calibration; synthetic data only.

    python validation/covenant_risk_campaign.py [--configs 24] [--paths 200] [--seed 75]
        [--workers 2] [--output outputs/validation/covenant_risk_campaign.json]

Each configuration varies the forecast scenario, horizon, volatility (some deterministic),
opening leverage, financing structure, reporting lag and a pair of covenant packages A/B
(identical financing economics) containing a springing leverage covenant (utilisation
threshold and operator vary), a non-springing leverage covenant, interest coverage, minimum
liquidity (restricted or unrestricted undrawn), notice/cure terms and notice inputs.

Checks per configuration: financial identity (plain engine vs A vs B), verified report build
and re-derivation, path CSV re-derivation, estimand identities, joint-table reconciliation
(raises inside the report), paired comparison (paired within marginal bounds, raises
inside), exact Shapley attribution of a two-group change (efficiency exact or explicit
refusal), worker determinism (every 4th configuration), and adversarial substitutions
(cross-path record swap, cross-package report). Coverage counters record springing states,
failures, unknown tests, EoD with and without financial default, default before
determination and notice uncertainty.
"""
import argparse
import copy
import json
import os
import platform
import random
import sys
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from credit_engine.covenants.attribution import (CovenantAttributionError,  # noqa: E402
                                                 attribute_covenants)
from credit_engine.covenants.compare import compare_packages  # noqa: E402
from credit_engine.covenants.observe import CovenantIntegrityError  # noqa: E402
from credit_engine.covenants.report import CovenantReportError  # noqa: E402
from credit_engine.covenants.report_export import (build_report, path_csv,  # noqa: E402
                                                   verify_path_csv, verify_report_document)
from credit_engine.covenants.terms import CovenantPackage  # noqa: E402
from credit_engine.covenants.verified import (from_trusted_manifest,  # noqa: E402
                                              observe_verified)
from credit_engine.timing.batch import evaluate_contract  # noqa: E402
from validation.covenant_stress_campaign import build  # noqa: E402
from tests.covenant_helpers import STRUCTURES  # noqa: E402
from tests.dated_risk_helpers import recovery  # noqa: E402

SCEN = ('base', 'downside', 'severe')
HOR = ('2030-01-01', '2032-01-01', '2034-01-01')


def th(v):
    return dict(schedule=[{'from': '2027-01-01', 'value': v}])


def timing(rng):
    return dict(first_measurement_date=rng.choice(('2027-03-31', '2027-06-30')),
                frequency_months=3, test_date=dict(rule='on_delivery'),
                measurement_basis=rng.choice(('end_of_day', 'end_of_day', 'start_of_day')))


def breach(rng):
    return rng.choice((
        dict(notice_days=None, grace_days=0, cure_days=0, unresolved_is_event_of_default=True,
             cured_by_subsequent_compliance=False),
        dict(notice_days=5, grace_days=0, cure_days=30, cure_anchor='notice',
             unresolved_is_event_of_default=True, cured_by_subsequent_compliance=False),
        dict(notice_days=None, grace_days=10, cure_days=30, cure_anchor='grace_end',
             composition='serial', unresolved_is_event_of_default=True,
             cured_by_subsequent_compliance=True, same_day_order='test_before_determination')))


RIGHTS = [dict(id='draw_stop', trigger='on_failed_test', termination='on_episode_cure',
               preconditions='unmodelled'),
          dict(id='acceleration', trigger='on_eod_determination', termination='none',
               preconditions='unmodelled')]


def packages(rng):
    tm, br = timing(rng), breach(rng)
    lev = rng.uniform(6.5, 10.5)
    act = dict(measure='revolver_utilisation', operator=rng.choice(('>', '>=')),
               threshold=rng.choice((0.1, 0.2, 0.35, 0.5)), revolvers='all',
               on_deactivation='breach_persists')

    def mk(tight):
        f = 0.85 if tight else 1.0
        return dict(schema='covenant_package_v2', covenants=[
            dict(id='SPR', kind='maintenance', metric='gross_leverage',
                 profile=dict(debt_facilities='all', ebitda_window_months=12), operator='<=',
                 threshold=th(round(lev * f, 2)), timing=tm, breach=br, rights=RIGHTS,
                 activation=dict(act, threshold=round(act['threshold'] * (0.5 if tight else 1),
                                                      3))),
            dict(id='LEV', kind='maintenance', metric='gross_leverage',
                 profile=dict(debt_facilities='all', ebitda_window_months=12), operator='<=',
                 threshold=th(round((lev + 1) * f, 2)), timing=tm, breach=br, rights=RIGHTS),
            dict(id='ICR', kind='maintenance', metric='interest_coverage',
                 profile=dict(interest_basis='cash_paid', interest_facilities='all',
                              include_commitment_fees=False, window_months=12), operator='>=',
                 threshold=th(round(rng.uniform(1.2, 2.2) / f, 2)), timing=tm, breach=br,
                 rights=RIGHTS),
            dict(id='LIQ', kind='maintenance', metric='minimum_liquidity',
                 profile=dict(include_undrawn='eligible_available', revolvers='all',
                              undrawn_permitted_use=rng.choice(('unrestricted', 'restricted')),
                              effective_limit='commitment'), operator='>=',
                 threshold=th(round(rng.uniform(4.0, 20.0) / f, 1)), timing=tm, breach=br,
                 rights=RIGHTS)])
    return mk(False), mk(True)


def configuration(seed, i):
    rng = random.Random(seed * 1000 + i)
    zero = i % 8 == 7
    cfg = dict(index=i, scenario=SCEN[i % 3], horizon=HOR[(i // 3) % 3], deterministic=zero,
               volatility=dict(revenue=0.0, ebitda_margin=0.0, reference_rate=0.0) if zero else
               dict(revenue=rng.choice((0.05, 0.12, 0.2)), ebitda_margin=rng.choice((0.02, 0.05)),
                    reference_rate=rng.choice((0.0, 0.01))),
               intra_year=dict(revenue=0.0 if zero else 0.05, ebitda_margin=0.0 if zero else 0.02,
                               reference_rate=0.0 if zero else 0.003),
               history_ebitda_per_quarter=rng.choice((5.0, 6.0, 7.0, 8.0)),
               structure=sorted(STRUCTURES)[i % len(STRUCTURES)],
               lag_days=rng.choice((30, 45, 60)), path_seed=seed * 100000 + i)
    cfg['package_A'], cfg['package_B'] = packages(rng)
    cfg['inputs'] = {k: dict(rule='assumed', days=2, accepted=True)
                     for k in ('SPR', 'LEV', 'ICR', 'LIQ') if rng.random() < 0.5}
    return cfg


def coverage(obs, counts):
    for r, o in zip(obs.records, obs.outcome_set.outcomes):
        counts['path:' + o.status] += 1
        for c in r.covenants:
            for t in c['tests']:
                counts['test:' + t['lifecycle']] += 1
                if t.get('activation'):
                    counts['activation:' + t['activation']['state']] += 1
            oc = c['outcomes']['contractual_eod']['cls']
            if oc == 'KNOWN_EVENT':
                counts['eod_' + ('without_default' if o.status == 'performing'
                                 else 'with_default')] += 1
            for e in c['episodes']:
                if e['eod_state'].startswith('censored') and o.default_date:
                    counts['default_before_determination'] += 1
                if any(n['state'] == 'UNKNOWN' for n in e['notice']):
                    counts['notice_unknown'] += 1


def run(args):
    report = dict(campaign='V0.7 covenant risk (CV5/CV7/CV8)', synthetic=True,
                  calibration_note='software and financial validation only; not calibrated',
                  seed=args.seed, configs=args.configs, paths_per_config=args.paths,
                  workers=args.workers, environment=dict(python=sys.version.split()[0],
                                                         platform=platform.platform(),
                                                         cpus=os.cpu_count()),
                  configurations=[], failures=[])
    totals = Counter()
    t0 = time.perf_counter()
    for i in range(args.configs):
        cfg = configuration(args.seed, i)
        problems, counts = [], Counter()
        t = time.perf_counter()
        try:
            b, dc = build(cfg, args.paths)
            rs = recovery(b)
            pa = CovenantPackage(cfg['package_A'], dc)
            pb = CovenantPackage(cfg['package_B'], dc)
            plain = evaluate_contract(dc, b, rs)
            oa = observe_verified(dc, b, rs, pa, cfg['inputs'], workers=args.workers)
            ob = observe_verified(dc, b, rs, pb, cfg['inputs'], workers=args.workers)
            if not plain.fingerprint == oa.outcome_set.fingerprint == ob.outcome_set.fingerprint:
                problems.append('financial identity failed')
            coverage(oa, counts)
            for obs in (oa, ob):
                rep = build_report(obs)
                verify_report_document(json.loads(json.dumps(rep.to_document())), obs)
                verify_path_csv(path_csv(obs), obs)
                for cid, e in rep.content['covenants'].items():
                    for name, est in (e['outputs'] or {}).items():
                        if not est['identity_holds']:
                            problems.append(f'{cid}.{name}: K identity failed')
                        counts['estimand:' + est['full_population']['status']] += 1
            cmp = compare_packages(oa, ob)
            if not cmp['financial']['structural_invariance']:
                problems.append('structural invariance failed')
            for cid, c in cmp['covenants'].items():
                counts['comparison:' + c.get('comparison_kind', c['status'])] += 1
            try:
                att = attribute_covenants(oa, copy.deepcopy(cfg['package_A']), dc, [
                    dict(id='lev', changes=[dict(op='set_threshold_schedule', covenant_id='LEV',
                                                 value=cfg['package_B']['covenants'][1][
                                                     'threshold']['schedule'])]),
                    dict(id='spring', changes=[dict(
                        op='set_activation_threshold', covenant_id='SPR',
                        value=cfg['package_B']['covenants'][0]['activation']['threshold'])])],
                    inputs=cfg['inputs'])
                for name, r in att['outputs'].items():
                    counts['attribution:' + r['status']] += 1
                    if r['status'] == 'attributed' and r.get('efficiency_exact') is False \
                            and abs(r['efficiency_gap']) > 1e-12:
                        problems.append(f'{name}: efficiency gap {r["efficiency_gap"]}')
                if not att['financial']['identical_across_coalitions']:
                    problems.append('attribution coalitions changed the outcome set')
            except CovenantAttributionError as e:
                counts['attribution_refused_whole'] += 1
                report['failures'].append(dict(index=i, note=f'attribution refused: {e}'[:200]))
            if i % 4 == 0 and args.workers > 1:
                o1 = observe_verified(dc, b, rs, pa, cfg['inputs'], workers=1)
                if [r.fingerprint for r in o1.records] != [r.fingerprint for r in oa.records]:
                    problems.append('worker determinism failed')
                counts['determinism_checked'] += 1
            docs = [r.to_document() for r in oa.records]
            docs[0], docs[1] = docs[1], docs[0]
            try:
                from_trusted_manifest(docs, oa.outcome_set, pa, cfg['inputs'], oa.manifest())
                problems.append('cross-path record swap accepted')
            except CovenantIntegrityError:
                counts['attack_refused'] += 1
            try:
                verify_report_document(build_report(oa).to_document(), ob)
                problems.append('cross-package report accepted')
            except CovenantReportError:
                counts['attack_refused'] += 1
        except Exception as e:                     # noqa: BLE001 - recorded
            problems.append(f'{type(e).__name__}: {e}'[:300])
        sec = time.perf_counter() - t
        totals.update(counts)
        totals['problems'] += len(problems)
        totals['configs_completed' if not problems else 'configs_with_problems'] += 1
        report['configurations'].append(dict(index=i, scenario=cfg['scenario'],
                                             horizon=cfg['horizon'], structure=cfg['structure'],
                                             deterministic=cfg['deterministic'],
                                             path_seed=cfg['path_seed'], seconds=round(sec, 1),
                                             problems=len(problems)))
        report['failures'] += [dict(index=i, problem=p) for p in problems[:5]]
        print(f'config {i:2d} {cfg["scenario"]:8s} {cfg["structure"]:17s} problems={len(problems)}'
              f' {sec:.1f}s', flush=True)
    report['totals'] = dict(sorted(totals.items()))
    report['runtime_seconds'] = round(time.perf_counter() - t0, 1)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(dict(totals=report['totals'], runtime=report['runtime_seconds'],
                          failures=report['failures'][:8]), indent=1))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--configs', type=int, default=24)
    ap.add_argument('--paths', type=int, default=200)
    ap.add_argument('--seed', type=int, default=75)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--output', default=str(REPO / 'outputs' / 'validation' /
                                            'covenant_risk_campaign.json'))
    return run(ap.parse_args(argv))


if __name__ == '__main__':
    r = main()
    sys.exit(1 if r['totals'].get('problems') else 0)
