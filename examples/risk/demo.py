"""V05-RISK demonstration (synthetic data only).

1. Generate ONE verified path set from examples/risk/economic_inputs.json
   (shipped borrower + tax-loss carryforward, F1).
2. Evaluate contract version 1 (examples/risk/contract_v1.json: revolver with a
   prior-year leverage draw stop, F2) over every path.
3. Derive contract version 2 with one supported term changed through a typed change
   request (the draw stop's first-year treatment: permit -> block new draws in year 1,
   when no prior modelled year-end exists), and evaluate it on the SAME path set.
4. Classify the comparison (pure contract: same arrays, same economic inputs) and
   print nominal and economic (F6) metrics for both versions.

    python examples/risk/demo.py [--paths 10000] [--output outputs/risk_demo]

All results are model-implied, uncalibrated and horizon-limited. They are NOT
probabilities of default, ratings or forecasts.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from credit_engine import load_assumptions  # noqa: E402
from credit_engine.contracts import ContractVersion  # noqa: E402
from credit_engine.contracts.changes import ChangeRequest, apply_change  # noqa: E402
from credit_engine.paths import generate  # noqa: E402
from credit_engine.risk import evaluate_contract_outcomes, summarize_risk  # noqa: E402
from credit_engine.risk.compare import classify_comparison  # noqa: E402

HERE = Path(__file__).resolve().parent


def headline(summary):
    b, l = summary['nominal']['borrower'], summary['nominal']['lender']
    e = summary.get('economic_loss', {}).get('borrower', {})
    return dict(
        horizon_default_frequency=b['horizon_default_frequency'],
        default_count=b['default_count'],
        conditional_ead=b['conditional_ead']['value'],
        lgd_exposure_weighted=b['lgd_exposure_weighted']['value'],
        expected_loss=b['expected_loss'],
        el_identity_holds=b['identity']['holds'],
        lender_expected_loss=l['expected_loss'],
        economic_lgd=e.get('economic_lgd_exposure_weighted', {}).get('value'),
        expected_pv_economic_loss=e.get('expected_pv_economic_loss'))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--paths', type=int, default=10000)
    p.add_argument('--output', default=str(ROOT / 'outputs' / 'risk_demo'))
    args = p.parse_args(argv)
    out = Path(args.output)
    out.mkdir(parents=True, exist_ok=True)

    a = load_assumptions(HERE / 'economic_inputs.json')
    settings = json.loads((ROOT / 'examples' / 'simulation_example.json').read_text())
    settings['path_count'] = args.paths
    risk_settings = json.loads((HERE / 'risk_settings.json').read_text())

    t0 = time.perf_counter()
    path_set = generate(a, settings)
    t_gen = time.perf_counter() - t0

    v1 = ContractVersion(json.loads((HERE / 'contract_v1.json').read_text()))
    v2 = apply_change(v1, ChangeRequest(
        'set_facility_term', 'Demo: no revolver draws in year 1 (first-year draw stop)',
        'demo-analyst', facility_id='revolver',
        field='borrowing_availability/first_year/treatment', value='block_new_draws')).after

    results, timings = {}, {}
    for name, version in (('v1', v1), ('v2', v2)):
        t0 = time.perf_counter()
        outcomes = evaluate_contract_outcomes(path_set, version)
        timings[name] = time.perf_counter() - t0
        summary = summarize_risk(outcomes, risk_settings)
        (out / f'risk_summary_{name}.json').write_text(json.dumps(summary, indent=2, sort_keys=True))
        results[name] = (outcomes, summary)

    comparison = classify_comparison(results['v1'][0], results['v2'][0])
    report = dict(
        label=results['v1'][1]['label'], result_status=results['v1'][1]['result_status'],
        path_count=args.paths, seed=settings['seed'],
        path_set_fingerprint=path_set.metadata['path_set_fingerprint'],
        comparison_kind=comparison['kind'],
        liquidity_note=('available_liquidity and undrawn_commitments in engine rows are '
                        'commitment-based and OVERSTATE usable funds under a draw stop or '
                        'borrowing limit; usable new-draw capacity is draw_capacity '
                        '(METHODOLOGY section 3.2)'),
        v1=headline(results['v1'][1]), v2=headline(results['v2'][1]),
        seconds=dict(generate=round(t_gen, 2), evaluate_v1=round(timings['v1'], 2),
                     evaluate_v2=round(timings['v2'], 2)))
    (out / 'demo_report.json').write_text(json.dumps(report, indent=2, sort_keys=True))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
