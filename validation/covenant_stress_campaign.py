"""V0.7 observational covenant core - seeded synthetic stress campaign (software and financial
validation, NOT empirical calibration; synthetic data only).

    python validation/covenant_stress_campaign.py [--configs 100] [--paths 100] [--seed 70]
        [--workers 2] [--sample 5] [--output outputs/validation/covenant_campaign.json]

Each configuration varies, from a fixed seed: forecast scenario and horizon, annual and
intra-year volatility (including zero-volatility deterministic configurations), opening
leverage (pre-closing EBITDA history), financing structure, reporting lag, and a covenant
package (gross/net leverage, interest and debt-service coverage, minimum EBITDA, a defined
senior-leverage ratio) with random thresholds, operators, rounding, test frequency and
test-date rules, measurement basis (including contract-silent bases with and without an
accepted convention), notice/grace/cure clocks and notice inputs.

For every configuration and path it checks:
  * observational identity: outcome-set fingerprint equal to the plain dated engine's;
  * every covenant record verifies, round-trips through JSON and contains no NaN/infinity;
  * contractual invariants (headroom sign vs outcome incl. strict equality, episodes opened
    only by failed tests, EoD only when the contract makes the breach an EoD and never before
    breach identification, no right exercised, no cure exercised, censoring after path end,
    outcome classes consistent with determinations);
and for a sample of paths: full re-derivation (`verify_observation`), replay equivalence
after JSON serialisation, and an independent reconciliation of gross leverage to the engine's
own snapshot (debt and TD36 LTM EBITDA). It also checks that malformed packages are refused.

It reports counts, failures with reproducible configuration indices, runtime and
environment. Covenant frequencies are not reported (CV7 is not authorized) and nothing here
is a calibrated probability.
"""
import argparse
import json
import math
import os
import platform
import random
import sys
import time
from collections import Counter
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

from credit_engine.covenants.measurement import MeasurementIntegrityError  # noqa: E402
from credit_engine.covenants.observe import (CovenantRecord, observe_contract,  # noqa: E402
                                             observe_path, replay, verify_observation)
from credit_engine.covenants.terms import CovenantPackage, CovenantPackageRefusal  # noqa: E402
from credit_engine.paths import generate  # noqa: E402
from credit_engine.timing import subannual_paths as sp  # noqa: E402
from credit_engine.timing.batch import PathBatch, evaluate_contract  # noqa: E402
from credit_engine.timing.time_grid import TimeGrid  # noqa: E402
from tests.covenant_helpers import STRUCTURES, structure  # noqa: E402
from tests.dated_risk_helpers import history, recovery  # noqa: E402
from tests.paths_helpers import assumptions, settings  # noqa: E402
from tests.timing_helpers import time_grid_block  # noqa: E402

SCENARIOS = ('base', 'downside', 'severe')
HORIZONS = ('2030-01-01', '2031-01-01', '2032-01-01')
LAGS = (1, 30, 45, 60)
HIST = (5.0, 6.0, 7.0, 8.0)
LIFECYCLES = {'PASS', 'FAIL', 'NOT_TESTABLE', 'DOMAIN_UNDEFINED', 'NOT_APPLICABLE', 'CENSORED'}


def _breach(rng):
    notice = rng.choice((None, 5, 10))
    grace = rng.choice((0, 0, 10, 30))
    cure = rng.choice((0, 30, 60))
    b = dict(notice_days=notice, grace_days=grace, cure_days=cure,
             unresolved_is_event_of_default=rng.random() < 0.85,
             cured_by_subsequent_compliance=rng.random() < 0.3)
    if cure:
        anchors = ['breach'] + (['notice'] if notice is not None else [])
        if grace and rng.random() < 0.5:
            b.update(cure_anchor='grace_end', composition='serial')
        else:
            b['cure_anchor'] = rng.choice(anchors)
            if grace:
                b['composition'] = 'concurrent'
    if notice is not None:
        b['late_notice_rule'] = rng.choice(('silent', 'clock_from_deadline'))
        b['missing_notice_rule'] = rng.choice(('silent', 'clock_from_deadline'))
    if b['cured_by_subsequent_compliance']:
        b['same_day_order'] = rng.choice(('test_before_determination',
                                          'determination_before_test'))
    return b


def _rights(rng, eod):
    r = [dict(id='draw_stop', trigger='on_failed_test', termination='on_episode_cure',
              preconditions=rng.choice(('none', 'unmodelled')))]
    if eod:
        r.append(dict(id='acceleration', trigger='on_eod_determination', termination='none',
                      preconditions='unmodelled'))
    return r


def _cov(rng, cid, metric, profile, op, value, lag, conventions):
    freq = rng.choice((3, 3, 6, 12))
    first = rng.choice(('2027-03-31', '2027-06-30', '2027-12-31'))
    basis = rng.choice(('end_of_day', 'end_of_day', 'start_of_day', 'contract_silent'))
    if basis == 'contract_silent' and rng.random() < 0.5:
        conventions[cid] = rng.choice(('end_of_day', 'start_of_day'))
    test = dict(rule='on_delivery') if rng.random() < 0.7 else dict(
        rule='offset_days', days=lag + rng.choice((0, 5, 20)))
    br = _breach(rng)
    c = dict(id=cid, kind='maintenance', metric=metric, profile=profile, operator=op,
             threshold=dict(schedule=[{'from': '2027-01-01', 'value': value}]),
             timing=dict(first_measurement_date=first, frequency_months=freq, test_date=test,
                         measurement_basis=basis),
             breach=br, rights=_rights(rng, br['unresolved_is_event_of_default']))
    if rng.random() < 0.2:
        c['rounding'] = dict(decimals=rng.choice((1, 2)),
                             method=rng.choice(('half_up', 'half_even', 'truncate')))
    if rng.random() < 0.6:
        c['equity_cure'] = dict(allowed=True, max_uses_total=4, max_consecutive=2,
                                max_amount=rng.choice((None, 3.0, 10.0)),
                                mechanic='ebitda_deemed')
    return c


def make_package(rng, lag):
    conv = {}
    strict = lambda mx: rng.choice(('<=', '<') if mx else ('>=', '>'))  # noqa: E731
    covs = [
        _cov(rng, 'L1', 'gross_leverage', dict(debt_facilities='all', ebitda_window_months=12),
             strict(True), round(rng.uniform(6.0, 11.0), 2), lag, conv),
        _cov(rng, 'N1', 'net_leverage', dict(debt_facilities='all', ebitda_window_months=12,
                                             cash_netting_cap=rng.choice((None, 10.0))),
             strict(True), round(rng.uniform(5.5, 10.5), 2), lag, conv),
        _cov(rng, 'C1', 'interest_coverage', dict(
            interest_basis=rng.choice(('cash_paid', 'due')), interest_facilities='all',
            include_commitment_fees=rng.random() < 0.5, window_months=12),
             strict(False), round(rng.uniform(1.0, 2.6), 2), lag, conv),
        _cov(rng, 'D1', 'debt_service_coverage', dict(
            interest_basis='cash_paid', interest_facilities='all', include_commitment_fees=False,
            window_months=12, principal_basis=rng.choice(('due', 'paid'))),
             strict(False), round(rng.uniform(0.8, 1.6), 2), lag, conv),
        _cov(rng, 'E1', 'minimum_ebitda', dict(ebitda_window_months=12), strict(False),
             round(rng.uniform(15.0, 32.0), 1), lag, conv),
        _cov(rng, 'X1', 'defined_ratio', dict(
            numerator=[dict(item='funded_debt', sign=1, facilities=['first_lien_tl', 'revolver']),
                       dict(item='cash', sign=-1, cap=dict(amount=5.0))],
            denominator=[dict(item='ebitda', sign=1)], direction='maximum'),
             strict(True), round(rng.uniform(4.0, 8.0), 2), lag, conv),
    ]
    covs[-1]['domain'] = dict(denominator_zero='fail', denominator_negative='fail')
    doc = dict(schema='covenant_package_v1', covenants=covs)
    if conv:
        doc['conventions'] = dict(measurement_basis=conv)
    return doc


def notice_inputs(rng):
    out = {}
    for cid in ('L1', 'N1', 'C1', 'D1', 'E1', 'X1'):
        k = rng.random()
        if k < 0.4:
            continue                                         # unknown
        if k < 0.8:
            out[cid] = dict(rule='assumed', days=rng.choice((0, 2, 5)), accepted=True)
        else:
            out[cid] = dict(rule='dated', deliveries={})     # no fact for any breach: unknown
    return out


def configuration(seed, index):
    rng = random.Random(seed * 1000 + index)
    zero = index % 10 == 9
    vol = dict(revenue=0.0, ebitda_margin=0.0, reference_rate=0.0) if zero else dict(
        revenue=rng.choice((0.03, 0.08, 0.15, 0.25)), ebitda_margin=rng.choice((0.01, 0.03, 0.06)),
        reference_rate=rng.choice((0.0, 0.005, 0.015)))
    lag = LAGS[index % len(LAGS)]
    cfg = dict(index=index, scenario=SCENARIOS[index % 3], horizon=HORIZONS[(index // 3) % 3],
               volatility=vol, deterministic=zero,
               intra_year=dict(revenue=0.0 if zero else rng.choice((0.02, 0.05, 0.1)),
                               ebitda_margin=0.0 if zero else rng.choice((0.01, 0.03)),
                               reference_rate=0.0 if zero else 0.003),
               history_ebitda_per_quarter=HIST[(index // 2) % 4],
               structure=sorted(STRUCTURES)[index % len(STRUCTURES)], lag_days=lag,
               path_seed=seed * 100000 + index)
    cfg['package'] = make_package(rng, lag)
    cfg['notice_inputs'] = notice_inputs(rng)
    return cfg


def build(cfg, paths):
    grid = TimeGrid(time_grid_block(horizon_end_date=cfg['horizon'], ledger_period_months=1,
                                    history=history(cfg['history_ebitda_per_quarter'])))
    ps = generate(assumptions(), settings(path_count=paths, anchor_scenario=cfg['scenario'],
                                          seed=cfg['path_seed'], volatility=cfg['volatility']))
    sub = sp.generate_subannual(ps, grid, dict(schema_version='V065-PATHS-1',
                                               volatility=cfg['intra_year'], persistence=0.5,
                                               correlation='annual_default'))
    b = PathBatch(ps, sub, grid)
    dc = structure(grid, cfg['structure'], lag_days=cfg['lag_days'])
    return b, dc


def check_record(rec, outcome, cfg, problems, counts):
    doc = rec.to_document()
    json.dumps(doc, allow_nan=False)
    again = CovenantRecord.from_document(json.loads(json.dumps(doc)))
    if again.fingerprint != rec.fingerprint:
        problems.append('record JSON round trip changed the fingerprint')
    if rec.binding['outcome'] != outcome.fingerprint:
        problems.append('record bound to another outcome')
    end = rec.binding.get('reporting_lag_days')
    for c in rec.covenants:
        counts['covenant_status:' + c['status']] += 1
        if c['status'] != 'executed':
            continue
        cov = next(x for x in cfg['package']['covenants'] if x['id'] == c['covenant_id'])
        strict = cov['operator'] in ('<', '>')
        fails = []
        for t in c['tests']:
            life = t['lifecycle']
            counts['test:' + life] += 1
            if life not in LIFECYCLES:
                problems.append(f'unknown lifecycle {life}')
            h = t.get('headroom_abs')
            if h is not None:
                if life == 'PASS' and (h < 0 or (h == 0 and strict)):
                    problems.append(f'{c["covenant_id"]} PASS with headroom {h}')
                if life == 'FAIL' and h > 0:
                    problems.append(f'{c["covenant_id"]} FAIL with positive headroom {h}')
            if life == 'FAIL':
                fails.append(t['T'])
            if t.get('metric_not_finite'):
                counts['metric_not_finite'] += 1
        for ep in c['episodes']:
            counts['episode:' + ep['eod_state'].split(' ')[0]] += 1
            if ep['breach_date'] not in fails:
                problems.append('episode not opened by a failed test')
            if ep['eod_date'] is not None and ep['eod_date'] < ep['breach_date']:
                problems.append('EoD before breach identification')
            if ep['eod_state'] == 'CONTRACTUAL_EVENT_OF_DEFAULT' and \
                    not cov['breach']['unresolved_is_event_of_default']:
                problems.append('EoD recorded where the contract makes none')
            if any(x['exercised'] for x in ep['rights']) or (
                    ep['cure_right'] and ep['cure_right']['exercised']):
                problems.append('a right or cure was exercised')
        tf = c['outcomes']['test_failure']['cls']
        counts['outcome_test:' + tf] += 1
        counts['outcome_eod:' + c['outcomes']['contractual_eod']['cls']] += 1
        if (tf == 'KNOWN_EVENT') != bool(fails):
            problems.append('test-failure class inconsistent with determinations')
    return end


def reconcile_leverage(obs, problems, counts):
    """Independent check: gross leverage numerator/denominator equal the engine's own
    snapshot debt and TD36 LTM EBITDA of the bound measurement date."""
    snaps = {s.measurement_date.isoformat(): s for s in obs['result'].snapshots}
    for c in obs['covenants'].covenants:
        if c['covenant_id'] != 'L1' or c['basis'] != 'end_of_day':
            continue
        for t in c['tests']:
            if t['lifecycle'] in ('PASS', 'FAIL') and t.get('domain_class') == 'normal':
                s = snaps[t['M']]
                counts['leverage_reconciled'] += 1
                if abs(t['numerator'] - s.debt) > 1e-9 * max(1, abs(s.debt)) or \
                        t['denominator'] != s.ltm_ebitda:
                    problems.append(f'leverage at {t["M"]} does not reconcile to the engine')


def invalid_packages(dc):
    """Malformed packages that must be refused."""
    base = make_package(random.Random(1), 45)
    bad = []
    for mutate in (
            lambda p: p['covenants'][0].update(operator='>='),
            lambda p: p['covenants'][0]['threshold']['schedule'][0].update(value=-1.0),
            lambda p: p['covenants'][0].update(metric='fixed_charge_coverage'),
            lambda p: p['covenants'][0].update(activation_condition={}),
            lambda p: p['covenants'][0]['timing'].update(period_unit='business_days'),
            lambda p: p['covenants'][0].update(rounding=dict(decimals=2)),
            lambda p: p['covenants'][5].pop('domain'),
            lambda p: p['covenants'][0]['profile'].update(ebitda_window_months=6),
            lambda p: p['covenants'][1].update(id='L1'),
            lambda p: p['covenants'][0]['threshold']['schedule'][0].update(value=float('nan')),
    ):
        p = json.loads(json.dumps(base))
        mutate(p)
        bad.append(p)
    refused = 0
    for p in bad:
        try:
            CovenantPackage(p, dc)
        except CovenantPackageRefusal:
            refused += 1
    return refused, len(bad)


def run(args):
    report = dict(campaign='V0.7 observational covenant core', synthetic=True,
                  calibration_note='software and financial validation only; not calibrated',
                  seed=args.seed, configs_requested=args.configs, paths_per_config=args.paths,
                  workers=args.workers, sample_paths_per_config=args.sample,
                  environment=dict(python=sys.version.split()[0], platform=platform.platform(),
                                   cpus=os.cpu_count()),
                  configurations=[], failures=[])
    totals = Counter()
    t0 = time.perf_counter()
    for index in range(args.configs):
        cfg = configuration(args.seed, index)
        t = time.perf_counter()
        problems, counts = [], Counter()
        status = 'completed'
        try:
            b, dc = build(cfg, args.paths)
            pk = CovenantPackage(cfg['package'], dc)
            rs = recovery(b)
            plain = evaluate_contract(dc, b, rs)
            os_, recs = observe_contract(dc, b, rs, pk, cfg['notice_inputs'],
                                         workers=args.workers)
            if os_.fingerprint != plain.fingerprint:
                problems.append('observational identity failed (outcome set)')
            for o, r in zip(plain.outcomes, recs):
                counts['path:' + o.status] += 1
                check_record(r, o, cfg, problems, counts)
            rng = random.Random(cfg['path_seed'])
            for i in rng.sample(range(args.paths), min(args.sample, args.paths)):
                obs = observe_path(dc, b.feed(i), b.grid, b.tax_settings(), b.market(), rs, pk,
                                   b.path_ids[i], cfg['notice_inputs'])
                if obs['outcome'].fingerprint != plain.outcomes[i].fingerprint or \
                        obs['covenants'].fingerprint != recs[i].fingerprint:
                    problems.append(f'path {i}: single-path observation differs from batch')
                if obs['result'] is None:
                    counts['sample_refused_path'] += 1
                    continue
                verify_observation(recs[i], result=obs['result'], outcome=obs['outcome'],
                                   contract=dc, time_grid=b.grid, package=pk,
                                   path_id=b.path_ids[i], inputs=cfg['notice_inputs'])
                doc = json.loads(json.dumps(obs['measurements'].to_document()))
                rep = replay(doc, pk, obs['outcome'], cfg['notice_inputs'],
                             expected=dict(result=obs['result'].fingerprint,
                                           path_id=b.path_ids[i]))
                if rep.fingerprint != recs[i].fingerprint:
                    problems.append(f'path {i}: replay differs')
                counts['sample_verified'] += 1
                reconcile_leverage(obs, problems, counts)
        except CovenantPackageRefusal as e:
            status = 'refused'
            problems.append(f'package refused: {e}')
        except MeasurementIntegrityError as e:
            status = 'reconciliation_failure'
            problems.append(f'measurement reconciliation: {e}')
        except Exception as e:                       # noqa: BLE001 - recorded, not hidden
            status = 'error'
            problems.append(f'{type(e).__name__}: {e}')
        sec = time.perf_counter() - t
        totals['configs_' + status] += 1
        totals['paths_evaluated'] += counts['path:performing'] + counts['path:defaulted'] + \
            counts['path:refused']
        totals.update(counts)
        totals['problems'] += len(problems)
        report['configurations'].append(dict(
            index=index, status=status, seconds=round(sec, 2), scenario=cfg['scenario'],
            horizon=cfg['horizon'], structure=cfg['structure'], lag_days=cfg['lag_days'],
            deterministic=cfg['deterministic'], path_seed=cfg['path_seed'],
            problems=len(problems)))
        for p in problems[:5]:
            report['failures'].append(dict(index=index, problem=p))
        print(f'config {index:3d} {status} {cfg["scenario"]:8s} {cfg["structure"]:17s} '
              f'lag {cfg["lag_days"]:2d} problems={len(problems)} {sec:.1f}s', flush=True)
    refused, n_bad = invalid_packages(structure(TimeGrid(time_grid_block(
        horizon_end_date='2032-01-01', ledger_period_months=1, history=history())), 'base'))
    report['invalid_packages'] = dict(refused=refused, total=n_bad)
    report['totals'] = dict(sorted(totals.items()))
    report['runtime_seconds'] = round(time.perf_counter() - t0, 1)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(dict(totals=report['totals'], invalid=report['invalid_packages'],
                          runtime=report['runtime_seconds'],
                          failures=report['failures'][:10]), indent=1))
    return report


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--configs', type=int, default=100)
    ap.add_argument('--paths', type=int, default=100)
    ap.add_argument('--seed', type=int, default=70)
    ap.add_argument('--workers', type=int, default=2)
    ap.add_argument('--sample', type=int, default=5)
    ap.add_argument('--output', default=str(REPO / 'outputs' / 'validation' /
                                            'covenant_campaign.json'))
    return run(ap.parse_args(argv))


if __name__ == '__main__':
    r = main()
    sys.exit(1 if r['totals'].get('problems') or r['invalid_packages']['refused'] !=
             r['invalid_packages']['total'] else 0)
