"""V06-COMPARE demonstration (synthetic data only).

Everything runs on ONE verified path set (heavily stressed 'downside' anchor of
examples/risk/economic_inputs.json), plus one DERIVED path set (same arrays, reconciled
opening cash) for the combined contract + economic-input example. Baseline contract:
examples/risk/contract_v1.json.

  1. identical PD, different EL      second lien made pari passu with the first lien in
                                      recovery: recovery ranking cannot change cash flows,
                                      so default paths are identical BY CONSTRUCTION, yet
                                      the lender's first-lien loss rises (diluted recovery)
  2. lender loss down, PD not down   faster first-lien amortization: the lender's
                                      expected loss falls while the borrower's default
                                      frequency does not fall (it can rise slightly)
  3. interacting provisions          pairwise interactions among spread, amortization and
                                      sweep changes
  4. exact Shapley attribution        the same three change groups
  5. combined contract + economic     first-lien upsize with sources and uses reconciled
                                      (opening cash +20) on a derived path set; labelled
                                      combined, never attributed to the contract alone
  6. refusals                         the upsize WITHOUT a resolved dependency cannot be
                                      attributed (V6-D10); a path set with another seed
                                      cannot be paired (V6-D4)

    python examples/compare/demo.py [--paths 10000] [--output outputs/compare_demo]

All results are model-implied, uncalibrated and horizon-limited.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from credit_engine import load_assumptions  # noqa: E402
from credit_engine.comparison import (AttributionError, ChangeGroup, ComparisonRefused,  # noqa: E402
                                      attribute, compare_outcomes, save_comparison)
from credit_engine.comparison.attribution import _build  # noqa: E402
from credit_engine.contracts import ChangeRequest, ContractVersion, apply_change  # noqa: E402
from credit_engine.economics import path_set_economic_fingerprint  # noqa: E402
from credit_engine.paths import generate  # noqa: E402
from credit_engine.paths.derive import derive_path_set  # noqa: E402
from credit_engine.risk import evaluate_contract_outcomes  # noqa: E402

HERE = Path(__file__).resolve().parent
RISK = ROOT / 'examples' / 'risk'
UPSIZE = 20.0


def term(fid, field, value, reason):
    return ChangeRequest('set_facility_term', reason, 'demo-analyst', facility_id=fid, field=field,
                         value=value)


def package_groups():
    return [ChangeGroup('spread', (term('second_lien_tl', 'interest/cash_spread', 0.085,
                                        'Second-lien cash spread +200 bp'),), 'Second-lien spread +200 bp'),
            ChangeGroup('amortization', (term('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05,
                                              'First-lien amortization 1% -> 5% a year'),),
                        'First-lien amortization 5% a year'),
            ChangeGroup('no_sweep', (term('first_lien_tl', 'sweep_eligible', False,
                                          'First lien excluded from the excess-cash sweep'),),
                        'First lien not swept')]


def upsize_group(economic_fp, method):
    resolution = ChangeRequest(
        'resolve_dependency', 'Sources and uses for the +20 first-lien upsize', 'demo-analyst',
        payload=dict(method=method, economic_inputs_fingerprint=economic_fp, analyst='demo-analyst',
                     reason='Upsize proceeds retained as opening cash',
                     **({} if method == 'economic_inputs_reconciled' else
                        dict(assumption='Upsize proceeds paid out at closing')))
    )
    return ChangeGroup('upsize', (term('first_lien_tl', 'principal/opening_funded', 200.0 + UPSIZE,
                                       'First-lien upsize +20'), resolution),
                       'First-lien upsize +20 with sources and uses',
                       documentation='The upsize opens a sources-and-uses dependency; it is grouped '
                                     'with the resolution that binds it to the evaluated economic inputs.')


def run(paths=10000, output=None, resamples=1000):
    a = load_assumptions(RISK / 'economic_inputs.json')
    st = json.loads((ROOT / 'examples' / 'simulation_example.json').read_text())
    st.update(path_count=paths, anchor_scenario='downside')
    t0 = time.perf_counter()
    ps = generate(a, st)
    v1 = ContractVersion(json.loads((RISK / 'contract_v1.json').read_text()))
    settings = dict(bootstrap_resamples=resamples, bonferroni=True,
                    economic_loss=dict(recovery_delay_years=1.5, discount_rate=0.1))

    amort = apply_change(v1, term('first_lien_tl', 'amortization/pct_of_original_per_year', 0.05,
                                  'First-lien amortization 5% a year')).after
    pari_2l = apply_change(v1, term('second_lien_tl', 'ranking/recovery_priority', 1,
                                    'Second lien ranks pari passu with the first lien in recovery')).after
    groups = package_groups()
    package = _build(v1, groups, [0, 1, 2])
    cash = ps.metadata['inputs']['company']['opening_cash']
    derived = derive_path_set(ps, {'company.opening_cash': cash + UPSIZE},
                              reason='Sources and uses: upsize proceeds retained as cash',
                              analyst='demo-analyst')
    upsized = _build(v1, [upsize_group(path_set_economic_fingerprint(derived),
                                       'economic_inputs_reconciled')], [0])

    base = evaluate_contract_outcomes(ps, v1)
    alts = [evaluate_contract_outcomes(ps, amort), evaluate_contract_outcomes(ps, pari_2l),
            evaluate_contract_outcomes(ps, package), evaluate_contract_outcomes(derived, upsized)]
    labels = ['amortization_5pct', 'second_lien_pari_passu', 'package', 'upsize_reconciled']
    att = attribute(v1, groups, ps, alternative=package, settings=settings)
    doc = compare_outcomes(base, alts, labels, settings, {'package': att})

    refusals = {}
    try:
        attribute(v1, [ChangeGroup('upsize_unresolved', (term('first_lien_tl', 'principal/opening_funded',
                                                                200.0 + UPSIZE, 'Upsize without resolution'),))],
                  ps)
    except AttributionError as exc:
        refusals['unresolved_upsize_attribution'] = exc.reasons
    other = dict(st, seed=st['seed'] + 1)
    try:
        compare_outcomes(base, [evaluate_contract_outcomes(generate(a, other), amort)], ['other_seed'], settings)
    except ComparisonRefused as exc:
        refusals['different_path_set'] = exc.reasons

    e = {x['label']: x for x in doc['alternatives']}
    m = lambda lab, lvl, key: e[lab]['metrics'][lvl][key]['delta']  # noqa: E731
    mig = e['second_lien_pari_passu']['migration']['table']
    L = att['lender']
    checks = dict(
        identical_pd_different_el=dict(
            holds=(mig['n01'] == 0 and mig['n10'] == 0 and
                   abs(m('second_lien_pari_passu', 'lender', 'expected_loss')) > 1e-6),
            new_defaults=mig['n01'], avoided_defaults=mig['n10'],
            lender_delta_el=m('second_lien_pari_passu', 'lender', 'expected_loss'),
            borrower_delta_el=m('second_lien_pari_passu', 'borrower', 'expected_loss')),
        lender_loss_down_pd_not_down=dict(
            holds=(m('amortization_5pct', 'lender', 'expected_loss') < 0 and
                   m('amortization_5pct', 'borrower', 'default_frequency') >= 0),
            lender_delta_el=m('amortization_5pct', 'lender', 'expected_loss'),
            borrower_delta_pd=m('amortization_5pct', 'borrower', 'default_frequency'),
            new_defaults=e['amortization_5pct']['migration']['table']['n01'],
            avoided_defaults=e['amortization_5pct']['migration']['table']['n10']),
        interacting_provisions=dict(
            holds=any(abs(v['estimate'] or 0) > 1e-6 for v in L['pairwise_interactions'].values()),
            pairwise_lender={k: v['estimate'] for k, v in L['pairwise_interactions'].items()},
            interaction_residual_lender=L['interaction_residual']['estimate']),
        exact_shapley=dict(
            holds=att['method'] == 'exact_shapley' and abs(
                sum(c['estimate'] for c in L['shapley']['value']['components'].values()) - L['total']['estimate']) < 1e-9,
            lender_components={k: v['estimate'] for k, v in L['shapley']['value']['components'].items()},
            lender_total=L['total']['estimate']),
        combined_contract_and_economic=dict(
            holds=e['upsize_reconciled']['kind'] == 'contract_and_economic_input'
            and not e['upsize_reconciled']['attribution_eligible'],
            kind=e['upsize_reconciled']['kind'], note=e['upsize_reconciled']['attribution_note']),
        refused_infeasible=dict(holds=len(refusals) == 2, reasons=refusals))
    report = dict(label=doc['label'], paths=paths, seed=st['seed'], anchor='downside (heavily stressed)',
                  seconds=round(time.perf_counter() - t0, 1),
                  comparison_fingerprint=doc['fingerprints']['comparison'], checks=checks)
    if output:
        out = Path(output)
        out.mkdir(parents=True, exist_ok=True)
        save_comparison(doc, out / 'comparison.json')
        (out / 'demo_report.json').write_text(json.dumps(report, indent=2, sort_keys=True) + '\n')
    return doc, report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    p.add_argument('--paths', type=int, default=10000)
    p.add_argument('--resamples', type=int, default=1000)
    p.add_argument('--output', default=str(ROOT / 'outputs' / 'compare_demo'))
    args = p.parse_args(argv)
    doc, report = run(args.paths, args.output, args.resamples)
    print(doc['label'])
    for name, c in report['checks'].items():
        print(f"{'OK ' if c['holds'] else 'NO '} {name}")
    print(json.dumps(report['checks'], indent=1, default=str)[:3000])
    print(f"seconds: {report['seconds']}; wrote {args.output}")
    return 0 if all(c['holds'] for c in report['checks'].values()) else 1


if __name__ == '__main__':
    sys.exit(main())
