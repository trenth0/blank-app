"""Command-line tool for analyst-anchored stochastic paths (V04-PATHS). Needs NumPy.

Generate a reusable path set (independent of any financing structure):

    python simulate.py generate --settings examples/simulation_example.json \\
        --output outputs/paths/base_1000 [--assumptions assumptions.json] [--paths N] [--seed S]

Evaluate one path through the V0.3 financing engine (any structure, same path):

    python simulate.py evaluate --path-set outputs/paths/base_1000 --path-id P000001 \\
        [--financing assumptions.json | examples/financing_unitranche.json] [--output DIR]

Contract-sensitive credit risk over a whole verified path set (V05-RISK):

    python simulate.py risk --path-set outputs/paths/base_1000 \
        --contract examples/risk/contract_v1.json [--settings examples/risk/risk_settings.json] \
        [--acknowledge-unexecuted-covenants] [--acknowledge-dependencies] [--output DIR]

Outputs are synthetic and illustrative: model-implied, uncalibrated, horizon-limited
estimates under stated assumptions, NOT probabilities of default or ratings.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

from credit_engine import AssumptionError, load_assumptions
from credit_engine.paths import (PathSetError, ReconciliationError, compute_diagnostics,
                                 evaluate_path, generate, load)


def _write_csv(path, rows):
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def cmd_generate(args):
    a = load_assumptions(args.assumptions)
    settings = json.loads(Path(args.settings).read_text())
    if args.paths is not None:
        settings['path_count'] = args.paths
    if args.seed is not None:
        settings['seed'] = args.seed
    path_set = generate(a, settings)
    diagnostics = compute_diagnostics(path_set)
    out = path_set.save(args.output, diagnostics=diagnostics, overwrite=args.overwrite)
    meta = path_set.metadata
    print(json.dumps(dict(
        output=str(out), path_count=meta['path_count'], forecast_years=meta['forecast_years'],
        seed=meta['seed'], anchor_scenario=meta['inputs']['settings']['anchor_scenario'],
        input_fingerprint=meta['input_fingerprint'],
        path_set_fingerprint=meta['path_set_fingerprint'],
        undefined_diagnostics=diagnostics['undefined']), indent=2))
    return 0


def cmd_evaluate(args):
    path_set = load(args.path_set)
    data = json.loads(Path(args.financing).read_text())
    financing = data.get('financing', data) if isinstance(data, dict) else data
    result = evaluate_path(path_set, args.path_id, financing)
    out = Path(args.output or Path(args.path_set) / f'evaluation_{args.path_id}')
    out.mkdir(parents=True, exist_ok=True)
    _write_csv(out / f'{args.path_id}.csv', result.rows)
    _write_csv(out / f'{args.path_id}_facilities.csv', result.facility_rows)
    last = result.rows[-1]
    print(json.dumps(dict(
        output=str(out), path_id=args.path_id,
        path_set_fingerprint=path_set.metadata['path_set_fingerprint'],
        last_year=last['year'], status=last['status'], reconciled=True,
        note=('Single synthetic path under V0.3 rules (open issues F1-F7 apply). '
              'Not a probability or risk estimate.')), indent=2))
    return 0


def cmd_risk(args):
    from credit_engine.contracts import ContractVersion
    from credit_engine.risk import evaluate_contract_outcomes, summarize_risk
    path_set = load(args.path_set)
    version = ContractVersion(json.loads(Path(args.contract).read_text()))
    settings = json.loads(Path(args.settings).read_text()) if args.settings else None
    outcomes = evaluate_contract_outcomes(
        path_set, version, acknowledge_unexecuted_covenants=bool(args.acknowledge_unexecuted_covenants),
        acknowledge_dependencies=bool(args.acknowledge_dependencies))
    summary = summarize_risk(outcomes, settings)
    out = Path(args.output or Path(args.path_set) / f'risk_{version.contract_id}_v{version.version_number}')
    out.mkdir(parents=True, exist_ok=True)
    (out / 'risk_summary.json').write_text(json.dumps(summary, indent=2, sort_keys=True) + '\n')
    outcomes.save(out / 'outcomes.json')
    b, l = summary['nominal']['borrower'], summary['nominal']['lender']
    print(json.dumps(dict(
        output=str(out), label=summary['label'], result_status=summary['result_status'],
        evaluation_scope=summary['scope']['evaluation_scope'], notice=summary['scope']['notice'],
        path_count=summary['nominal']['path_count'],
        horizon_years=summary['nominal']['horizon_years'],
        borrower_horizon_default_frequency=b['horizon_default_frequency'],
        borrower_expected_loss=b['expected_loss'], lender_expected_loss=l['expected_loss'],
        economic_loss=summary.get('economic_loss', {}).get('borrower', {}).get(
            'expected_pv_economic_loss'),
        fingerprints=summary['fingerprints']), indent=2))
    return 0


def cmd_compare(args):
    """Paired comparison of contract versions on ONE verified path set (V0.6)."""
    from credit_engine.comparison import compare_outcomes, save_comparison
    from credit_engine.comparison.attribution import attribute, groups_from_json
    from credit_engine.contracts import ContractVersion
    from credit_engine.risk import evaluate_contract_outcomes
    path_set = load(args.path_set)
    settings = json.loads(Path(args.settings).read_text()) if args.settings else {}
    acks = dict(acknowledge_unexecuted_covenants=args.acknowledge_unexecuted_covenants,
                acknowledge_dependencies=args.acknowledge_dependencies)
    baseline_version = ContractVersion(json.loads(Path(args.baseline).read_text()))
    baseline = evaluate_contract_outcomes(path_set, baseline_version, **acks)
    labels, alternatives, versions = [], [], {}
    for spec in args.alternative:
        label, _, file = spec.partition('=')
        if not file:
            raise SystemExit(f'--alternative must be LABEL=CONTRACT.json, got {spec!r}')
        version = ContractVersion(json.loads(Path(file).read_text()))
        labels.append(label)
        versions[label] = version
        alternatives.append(evaluate_contract_outcomes(path_set, version, **acks))
    attributions = {}
    for spec in args.attribution or []:
        label, _, file = spec.partition('=')
        if label not in versions or not file:
            raise SystemExit(f'--attribution must be LABEL=GROUPS.json for a listed alternative, got {spec!r}')
        groups = groups_from_json(json.loads(Path(file).read_text()))
        attributions[label] = attribute(
            baseline_version, groups, path_set, alternative=versions[label], settings=settings,
            acknowledge_unexecuted_covenants=args.acknowledge_unexecuted_covenants,
            progress=lambda i, n, g: print(f'  attribution {label}: {i}/{n} subsets', flush=True))
    doc = compare_outcomes(baseline, alternatives, labels, settings, attributions)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)
    save_comparison(doc, out / 'comparison.json')
    print(doc['label'])
    if doc['basis']['scope']['notice']:
        print(doc['basis']['scope']['notice'])
    for e in doc['alternatives']:
        m = e['metrics']
        print(f"{e['label']}: kind={e['kind']}  lender dEL={m['lender']['expected_loss']['delta']:+.6f}  "
              f"borrower dEL={m['borrower']['expected_loss']['delta']:+.6f}  "
              f"borrower dPD={m['borrower']['default_frequency']['delta']:+.4f}")
    print(f'wrote {out / "comparison.json"}')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    g = sub.add_parser('generate', help='generate and save a path set')
    g.add_argument('--settings', required=True)
    g.add_argument('--assumptions', default='assumptions.json')
    g.add_argument('--output', required=True)
    g.add_argument('--paths', type=int)
    g.add_argument('--seed', type=int)
    g.add_argument('--overwrite', action='store_true')
    e = sub.add_parser('evaluate', help='run one saved path through the V0.3 engine')
    e.add_argument('--path-set', required=True)
    e.add_argument('--path-id', required=True)
    e.add_argument('--financing', default='assumptions.json')
    e.add_argument('--output')
    r = sub.add_parser('risk', help='contract-sensitive risk over a verified path set (V0.5)')
    r.add_argument('--path-set', required=True)
    r.add_argument('--contract', required=True)
    r.add_argument('--settings')
    r.add_argument('--acknowledge-unexecuted-covenants', action='store_true')
    r.add_argument('--acknowledge-dependencies', action='store_true')
    r.add_argument('--output')
    c = sub.add_parser('compare', help='paired comparison of contract versions on one verified path set (V0.6)')
    c.add_argument('--path-set', required=True)
    c.add_argument('--baseline', required=True, help='baseline contract JSON')
    c.add_argument('--alternative', action='append', required=True, help='LABEL=CONTRACT.json (repeatable)')
    c.add_argument('--attribution', action='append', help='LABEL=CHANGE_GROUPS.json (repeatable)')
    c.add_argument('--settings', help='risk/comparison settings JSON (confidence, bootstrap, bonferroni, economic_loss)')
    c.add_argument('--acknowledge-unexecuted-covenants', action='store_true')
    c.add_argument('--acknowledge-dependencies', action='store_true')
    c.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    from credit_engine.contracts import ContractValidationError
    from credit_engine.contracts.adapter import UnsupportedContractError
    from credit_engine.comparison import (AttributionError, ComparisonRefused,
                                          ComparisonSettingsError)
    from credit_engine.risk import RiskSettingsError
    try:
        return dict(generate=cmd_generate, evaluate=cmd_evaluate, risk=cmd_risk,
                    compare=cmd_compare)[args.command](args)
    except FileNotFoundError as exc:
        print(f'Error: file not found: {exc.filename}', file=sys.stderr)
    except json.JSONDecodeError as exc:
        print(f'Error: invalid JSON: {exc}', file=sys.stderr)
    except (AssumptionError, PathSetError, ReconciliationError, ContractValidationError,
            UnsupportedContractError, RiskSettingsError, ComparisonRefused, AttributionError,
            ComparisonSettingsError) as exc:
        print(f'Error: {exc}', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
