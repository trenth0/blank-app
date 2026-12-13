"""V0.4.1 structured synthetic stress-testing campaign (software and financial
validation, NOT empirical calibration).

    python validation/stress_campaign.py [--configs 120] [--paths 1000] [--reload-sample 100]
                                         [--seed 41] [--output outputs/validation/campaign.json]

Every configuration is built from a fixed seed; the levels of each dimension
are cycled so every level is covered. For each configuration:

  * generate `paths` stochastic paths (V04-PATHS) and save + reload them;
  * evaluate EVERY path under two financing structures (one fixed structure
    cycled from a library, one seeded random multi-facility structure);
  * re-evaluate a sample of paths from the reloaded set and require identical
    results;
  * check invariants on every evaluated path (see check_result below).

Separately it runs zero-volatility equivalence configurations (every path must
equal the deterministic V0.3 forecast exactly) and invalid-input cases (every
one must be rejected). The JSON report counts checks and lists any failures
with a reproducible configuration index. It reports no default rates or other
risk statistics (not approved before V05-RISK).
"""
import argparse
import copy
import json
import math
import platform
import random
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from credit_engine import AssumptionError, forecast, prepare_assumptions  # noqa: E402
from credit_engine.paths import evaluate_path, generate, load, validate_config  # noqa: E402

STATUSES = {'performing', 'liquidity_warning', 'payment_default', 'maturity_default'}
TOL = 1e-6

HORIZONS = (1, 3, 5, 7, 10)
REVENUE_VOL = {'low': 0.03, 'medium': 0.10, 'high': 0.35}
PERSISTENCE = (0.0, 0.5, 0.9)
CORRELATIONS = {
    'positive': [[1, 0.6, 0.3], [0.6, 1, 0.2], [0.3, 0.2, 1]],
    'zero': [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
    'negative': [[1, -0.5, -0.3], [-0.5, 1, 0.1], [-0.3, 0.1, 1]],
    'singular_plus': [[1, 1, 0], [1, 1, 0], [0, 0, 1]],
    'singular_minus': [[1, -1, 0.2], [-1, 1, -0.2], [0.2, -0.2, 1]],
}
MARGINS = {  # anchor, margin volatility, bounds
    'healthy': (0.30, 0.04, [-0.5, 0.6]),
    'thin': (0.08, 0.06, [-0.5, 0.6]),
    'negative': (-0.05, 0.08, [-0.6, 0.5]),
}
RATES = {  # anchor, rate volatility, bounds
    'normal': (0.04, 0.01, [0.0, 0.2]),
    'zero_floor': (0.0, 0.01, [0.0, 0.3]),
    'high': (0.18, 0.03, [0.0, 0.35]),
    'negative': (-0.005, 0.005, [-0.02, 0.2]),
}
RECOVERY = (
    dict(method='default_year_ebitda', multiple=6.0, restructuring_cost_pct=0.05, priority_claims=0.0),
    dict(method='normalized_ebitda', multiple=5.0, normalized_ebitda=20.0,
         restructuring_cost_pct=0.10, priority_claims=3.0),
    dict(method='default_year_ebitda', multiple=0.0, restructuring_cost_pct=0.0, priority_claims=0.0),
    dict(method='default_year_ebitda', multiple=12.0, restructuring_cost_pct=0.3, priority_claims=10.0),
)


def fixed_structures(years):
    """Library of hand-written structures; maturities scaled to the horizon."""
    m = lambda k: max(1, min(years, k))  # noqa: E731
    return {
        'three_tranche': dict(
            cash_sweep=dict(method='excess_cash_flow', pct=0.5),
            maturity_funding=dict(method='refinancing_first'),
            facilities=[
                dict(id='rcf', type='revolver', opening_principal=0.0, commitment=25.0,
                     cash_spread=0.04, commitment_fee=0.00375, maturity_year=m(5),
                     repayment_priority=1, recovery_priority=1, lender_share=0.0,
                     replacement=dict(renew=True, lender_share=0.0)),
                dict(id='tl1', type='term_loan', opening_principal=200.0, cash_spread=0.045,
                     rate_floor=0.005, amortization_pct=0.01, maturity_year=m(6),
                     repayment_priority=2, recovery_priority=1, lender_share=0.10),
                dict(id='tl2', type='term_loan', opening_principal=50.0, cash_spread=0.065,
                     pik_rate=0.02, maturity_year=m(7), repayment_priority=3,
                     recovery_priority=2, lender_share=0.25, sweep_eligible=False)]),
        'unitranche_partial': dict(
            cash_sweep=dict(method='cash_balance', pct=0.25),
            maturity_funding=dict(method='cash_first'),
            maturity_shortfall_treatment='partial_closing',
            facilities=[
                dict(id='rcf', type='revolver', opening_principal=5.0, commitment=15.0,
                     cash_spread=0.045, maturity_year=m(4), repayment_priority=1,
                     recovery_priority=1, lender_share=0.0),
                dict(id='uni', type='term_loan', opening_principal=250.0, cash_spread=0.0575,
                     rate_floor=0.0075, amortization_pct=0.02, maturity_year=m(7),
                     repayment_priority=2, recovery_priority=2, lender_share=0.2,
                     replacement=dict(lender_share=0.1))]),
        'light_bullet': dict(
            cash_sweep=dict(method='none'),
            maturity_funding=dict(method='specified_cash', cash_contribution=5.0),
            facilities=[
                dict(id='tl', type='term_loan', opening_principal=60.0, cash_spread=0.03,
                     maturity_year=m(3), repayment_priority=1, recovery_priority=1,
                     lender_share=1.0)]),
    }


def random_structure(rng, years):
    facilities = []
    for i in range(rng.randint(1, 4)):
        common = dict(repayment_priority=rng.randint(1, 3), recovery_priority=rng.randint(1, 3),
                      lender_share=rng.choice([0.0, round(rng.random(), 3)]),
                      maturity_year=rng.randint(1, years + 2))
        if rng.random() < 0.3:
            commitment = round(rng.uniform(0, 40), 3)
            facilities.append(dict(id=f'r{i}', type='revolver', commitment=commitment,
                                   opening_principal=round(rng.uniform(0, commitment), 3),
                                   cash_spread=round(rng.uniform(0, 0.08), 4),
                                   commitment_fee=round(rng.uniform(0, 0.01), 4),
                                   replacement=dict(renew=rng.random() < 0.6,
                                                    lender_share=rng.choice([0.0, 0.5])),
                                   **common))
        else:
            facilities.append(dict(
                id=f't{i}', type='term_loan', opening_principal=round(rng.uniform(0, 200), 3),
                cash_spread=round(rng.uniform(0, 0.1), 4), rate_floor=round(rng.uniform(0, 0.02), 4),
                pik_rate=rng.choice([0.0, round(rng.uniform(0, 0.06), 4)]),
                amortization_pct=rng.choice([0.0, round(rng.uniform(0, 0.2), 4)]),
                sweep_eligible=rng.random() < 0.8,
                replacement=dict(lender_share=rng.choice([0.0, round(rng.random(), 3)])), **common))
    return dict(cash_sweep=dict(method=rng.choice(['excess_cash_flow', 'cash_balance', 'none']),
                                pct=round(rng.random(), 3)),
                repay_revolver_from_excess_cash=rng.random() < 0.5,
                maturity_funding=dict(method=rng.choice(['refinancing_first', 'cash_first',
                                                         'specified_cash']),
                                      cash_contribution=round(rng.uniform(0, 30), 2)),
                maturity_shortfall_treatment=rng.choice(['all_or_nothing', 'partial_closing']),
                facilities=facilities)


DIMENSIONS = None  # filled by assign_levels()


def assign_levels(n_configs, seed):
    """Balanced, independent level assignment: each dimension gets its levels
    repeated evenly across the configurations, shuffled with its own seed."""
    dims = dict(horizon=HORIZONS, revenue_volatility=tuple(REVENUE_VOL), persistence=PERSISTENCE,
                correlation=tuple(CORRELATIONS), margin=tuple(MARGINS), rate=tuple(RATES),
                recovery=tuple(range(len(RECOVERY))),
                fixed_structure=('three_tranche', 'unitranche_partial', 'light_bullet'))
    plan = {}
    for k, (name, levels) in enumerate(sorted(dims.items())):
        column = [levels[i % len(levels)] for i in range(n_configs)]
        random.Random(seed * 7919 + k).shuffle(column)
        plan[name] = column
    return plan


def configuration(index, seed, plan=None):
    """Deterministic configuration `index` from the level plan (or a standalone one)."""
    plan = plan or assign_levels(index + 1, seed)
    years = plan['horizon'][index]
    vol_name = plan['revenue_volatility'][index]
    rho = plan['persistence'][index]
    corr_name = plan['correlation'][index]
    margin_name = plan['margin'][index]
    rate_name = plan['rate'][index]
    recovery = plan['recovery'][index]
    fixed_name = plan['fixed_structure'][index]
    rng = random.Random(seed * 100_003 + index)
    m_anchor, m_vol, m_bounds = MARGINS[margin_name]
    r_anchor, r_vol, r_bounds = RATES[rate_name]
    growth = [round(rng.uniform(-0.05, 0.12), 4) for _ in range(years)]
    assumptions = {
        'schema_version': '0.3', 'borrower': f'Stress config {index} (synthetic)',
        'forecast_years': years,
        'company': dict(opening_revenue=100.0, opening_cash=round(rng.uniform(5, 40), 2),
                        minimum_cash=round(rng.uniform(0, 10), 2)),
        'financing': fixed_structures(years)[fixed_name],
        'scenarios': {'anchor': {
            'operating': dict(revenue_growth=growth, ebitda_margin=m_anchor,
                              maintenance_capex_pct=0.02, growth_capex_pct=0.015,
                              growth_capex_reduction_pct=rng.choice([0.0, 0.5]),
                              working_capital_pct_incremental_revenue=0.05,
                              other_operating_cash_costs=rng.choice([0.0, 2.0]),
                              cash_tax_rate=0.25, tax_da_pct=0.03),
            'market': dict(reference_rate=r_anchor, refinancing=dict(
                max_leverage=rng.choice([3.0, 5.0]),
                min_interest_coverage=rng.choice([0.0, 2.0]), spread=0.05, term_years=5,
                available=rng.random() < 0.75)),
            'recovery': RECOVERY[recovery]}},
    }
    settings = {
        'schema_version': 'V04-PATHS-1', 'anchor_scenario': 'anchor', 'seed': seed + index,
        'path_count': 0,  # filled in by caller
        'volatility': dict(revenue=REVENUE_VOL[vol_name], ebitda_margin=m_vol, reference_rate=r_vol),
        'correlation': CORRELATIONS[corr_name], 'persistence': rho,
        'bounds': dict(ebitda_margin=m_bounds, reference_rate=r_bounds),
    }
    label = dict(index=index, horizon=years, revenue_volatility=vol_name, persistence=rho,
                 correlation=corr_name, margin=margin_name, rate=rate_name,
                 recovery=RECOVERY[recovery]['method'] + f'/x{RECOVERY[recovery]["multiple"]}',
                 fixed_structure=fixed_name)
    return label, assumptions, settings, random_structure(rng, years)


EDGE_CORRELATIONS = {
    'near_singular': [[1, 0.999, 0.0], [0.999, 1, 0.0], [0, 0, 1]],
    'rank1_all_plus': [[1, 1, 1], [1, 1, 1], [1, 1, 1]],
    'rank1_mixed': [[1, -1, 1], [-1, 1, -1], [1, -1, 1]],
    'strong_negative': [[1, -0.7, -0.6], [-0.7, 1, 0.3], [-0.6, 0.3, 1]],
    'identity': [[1, 0, 0], [0, 1, 0], [0, 0, 1]],
}


def edge_structure(rng, years):
    """Larger and more extreme structures than random_structure()."""
    facilities = []
    for i in range(rng.randint(3, 8)):
        common = dict(repayment_priority=rng.randint(1, 5), recovery_priority=rng.randint(1, 5),
                      lender_share=rng.choice([0.0, 1.0, round(rng.random(), 3)]),
                      maturity_year=rng.choice([1, years, years + 5, rng.randint(1, years)]))
        kind = rng.random()
        if kind < 0.35:
            commitment = rng.choice([0.0, round(rng.uniform(0, 60), 3)])
            facilities.append(dict(id=f'r{i}', type='revolver', commitment=commitment,
                                   opening_principal=rng.choice([0.0, commitment]),
                                   cash_spread=round(rng.uniform(0, 0.12), 4),
                                   rate_floor=rng.choice([0.0, 0.02]),
                                   commitment_fee=round(rng.uniform(0, 0.02), 4),
                                   replacement=dict(renew=rng.random() < 0.5,
                                                    commitment=rng.choice([0.0, 10.0, 80.0]),
                                                    term_years=rng.choice([1, 2]),
                                                    lender_share=rng.choice([0.0, 1.0])),
                                   **common))
        else:
            facilities.append(dict(
                id=f't{i}', type='term_loan',
                opening_principal=rng.choice([0.0, round(rng.uniform(0, 400), 3)]),
                cash_spread=round(rng.uniform(0, 0.15), 4), rate_floor=rng.choice([0.0, 0.03]),
                pik_rate=rng.choice([0.0, round(rng.uniform(0, 0.15), 4)]),
                amortization_pct=rng.choice([0.0, 1.0, [round(rng.uniform(0, 0.5), 3) for _ in range(years)]]),
                sweep_eligible=rng.random() < 0.5,
                replacement=dict(lender_share=rng.choice([0.0, 1.0, 0.5])), **common))
    return dict(cash_sweep=dict(method=rng.choice(['excess_cash_flow', 'cash_balance', 'none']),
                                pct=rng.choice([0.0, 1.0, round(rng.random(), 3)])),
                repay_revolver_from_excess_cash=rng.random() < 0.5,
                maturity_funding=dict(method=rng.choice(['refinancing_first', 'cash_first', 'specified_cash']),
                                      cash_contribution=rng.choice([0.0, 1e6, round(rng.uniform(0, 50), 2)])),
                maturity_shortfall_treatment=rng.choice(['all_or_nothing', 'partial_closing']),
                facilities=facilities)


def edge_configuration(index, seed):
    """Previously untested combinations (V0.4.1 correction cycle 1)."""
    rng = random.Random(seed * 1_000_003 + index)
    years = rng.choice([1, 2, 12, 20, 30])
    yearly = lambda lo, hi: [round(rng.uniform(lo, hi), 4) for _ in range(years)]  # noqa: E731
    corr_name = rng.choice(sorted(EDGE_CORRELATIONS))
    margin_anchor = rng.choice([0.6, 0.25, 0.02, -0.2])
    margin_bounds = rng.choice([[-1.0, 1.0], [margin_anchor - 0.01, margin_anchor + 0.01]])
    rate_anchor = rng.choice([0.0, 0.25, -0.01, 0.05])
    rate_bounds = rng.choice([[-0.05, 0.4], [min(rate_anchor, 0.0), rate_anchor + 0.005]])
    rev_vol = rng.choice([0.0, 0.6, 1.0, yearly(0.0, 0.5)])
    assumptions = {
        'schema_version': '0.3', 'borrower': f'Edge config {index} (synthetic)',
        'forecast_years': years,
        'company': dict(opening_revenue=rng.choice([0.5, 100.0, 10_000.0]),
                        opening_cash=rng.choice([0.0, 5.0, 500.0]),
                        minimum_cash=rng.choice([0.0, 2.0, 300.0])),
        'financing': edge_structure(rng, years),
        'scenarios': {'anchor': {
            'operating': dict(revenue_growth=yearly(-0.6, 0.8), ebitda_margin=margin_anchor,
                              maintenance_capex_pct=rng.choice([0.0, 0.2]),
                              growth_capex_pct=rng.choice([0.0, 0.1]),
                              growth_capex_reduction_pct=yearly(0, 1),
                              working_capital_pct_incremental_revenue=rng.choice([-0.5, 0.0, 0.5]),
                              other_operating_cash_costs=yearly(0, 20),
                              cash_tax_rate=rng.choice([0.0, 0.5, 1.0]), tax_da_pct=rng.choice([0.0, 0.1])),
            'market': dict(reference_rate=rate_anchor, refinancing=dict(
                max_leverage=rng.choice([0.0, 2.0, 8.0]),
                min_interest_coverage=rng.choice([0.0, 1.0, 6.0]),
                spread=rng.choice([0.0, 0.2]), term_years=rng.choice([1, 2, 10]),
                available=rng.random() < 0.7)),
            'recovery': rng.choice([
                dict(method='normalized_ebitda', multiple=5.0, normalized_ebitda=0.0,
                     restructuring_cost_pct=1.0, priority_claims=0.0),
                dict(method='default_year_ebitda', multiple=50.0, restructuring_cost_pct=0.0,
                     priority_claims=1e5),
                dict(method='default_year_ebitda', multiple=4.0, restructuring_cost_pct=0.2,
                     priority_claims=0.0)])}},
    }
    settings = {
        'schema_version': 'V04-PATHS-1', 'anchor_scenario': 'anchor', 'seed': seed + index,
        'path_count': 0,
        'volatility': dict(revenue=rev_vol, ebitda_margin=rng.choice([0.0, 0.3, yearly(0, 0.2)]),
                           reference_rate=rng.choice([0.0, 0.05, yearly(0, 0.03)])),
        'correlation': EDGE_CORRELATIONS[corr_name],
        'persistence': rng.choice([0.0, 0.95, 0.99]),
        'bounds': dict(ebitda_margin=margin_bounds, reference_rate=rate_bounds),
    }
    label = dict(index=index, profile='edge', horizon=years, correlation=corr_name,
                 persistence=settings['persistence'], margin_anchor=margin_anchor,
                 tight_margin_bounds=margin_bounds[1] - margin_bounds[0] < 0.1,
                 rate_anchor=rate_anchor, tight_rate_bounds=rate_bounds[1] - rate_bounds[0] < 0.1,
                 yearly_revenue_vol=isinstance(rev_vol, list),
                 revenue_vol=rev_vol if not isinstance(rev_vol, list) else 'yearly',
                 facilities=len(assumptions['financing']['facilities']))
    return label, assumptions, settings, random_structure(rng, years)


def _numbers(row):
    for k, v in row.items():
        if isinstance(v, float):
            yield k, v


def check_result(result, problems, where):
    """Invariants on one evaluated path (reconciliation already enforced by evaluate_path)."""
    rows, frows = result.rows, result.facility_rows
    for r in rows + frows:
        for k, v in _numbers(r):
            if not math.isfinite(v):
                problems.append(f'{where}: non-finite {k}={v} in year {r["year"]}')
    for r in rows[:-1]:
        if r['default_proxy']:
            problems.append(f'{where}: path continued after default in year {r["year"]}')
    for r in rows:
        if r['status'] not in STATUSES:
            problems.append(f'{where}: unknown status {r["status"]}')
        if r['debt'] < -TOL or r['cash'] < -TOL:
            problems.append(f'{where}: negative debt or cash in year {r["year"]}')
    closed_before = set()
    for f in frows:
        if f['closing_principal'] < -TOL:
            problems.append(f'{where}: negative principal {f["facility_id"]} y{f["year"]}')
        if f['facility_type'] == 'revolver' and not f['closed'] and \
                f['closing_principal'] > f['commitment'] + TOL:
            problems.append(f'{where}: revolver above commitment {f["facility_id"]}')
        if f['facility_id'] in closed_before and (f['closing_principal'] > TOL
                                                   or f['exposure_at_default'] is not None):
            problems.append(f'{where}: exited facility {f["facility_id"]} has exposure later')
        if f['closed']:
            closed_before.add(f['facility_id'])
    last = rows[-1]
    if last['default_proxy']:
        final = [f for f in frows if f['year'] == last['year']]
        recovered = sum(f['recovery_value'] or 0.0 for f in final)
        if last['exposure_at_default']:
            if abs(recovered + last['residual_equity_value'] - last['distributable_value']) > TOL:
                problems.append(f'{where}: recovery value not conserved')
        tiers = {}
        for f in final:
            if f['recovery'] is not None:
                if not -TOL <= f['recovery'] <= 1 + TOL:
                    problems.append(f'{where}: recovery outside 0-100%')
                if f['recovery_value'] > f['exposure_at_default'] + TOL:
                    problems.append(f'{where}: recovery above exposure')
                tiers.setdefault(f['recovery_priority'], []).append(f['recovery'])
        # Absolute priority: a junior rank may recover anything only if every
        # more senior rank is repaid in full.
        ranks = sorted(tiers)
        for i, senior in enumerate(ranks):
            if min(tiers[senior]) < 1 - 1e-9 and any(
                    max(tiers[junior]) > 1e-9 for junior in ranks[i + 1:]):
                problems.append(f'{where}: absolute priority violated')
        if not last['lender_affected_by_default'] and (last['lender_loss'] or 0) > TOL:
            problems.append(f'{where}: lender loss without lender exposure at default')
        if (last['lender_loss'] or 0) > (last['lender_exposure_at_default'] or 0) + TOL:
            problems.append(f'{where}: lender loss above lender exposure')


def invalid_cases(base_assumptions, base_settings):
    """Settings and assumptions that must be rejected."""
    s = lambda **kw: dict(copy.deepcopy(base_settings), **kw)  # noqa: E731
    settings_cases = {
        'not PSD': s(correlation=[[1, .9, .9], [.9, 1, -.9], [.9, -.9, 1]]),
        'singular inconsistent': s(correlation=[[1, 1, .5], [1, 1, .4], [.5, .4, 1]]),
        'asymmetric': s(correlation=[[1, .5, 0], [.4, 1, 0], [0, 0, 1]]),
        'diagonal not 1': s(correlation=[[1, 0, 0], [0, .99, 0], [0, 0, 1]]),
        'coefficient > 1': s(correlation=[[1, 1.01, 0], [1.01, 1, 0], [0, 0, 1]]),
        'NaN in matrix': s(correlation=[[1, 0, 0], [0, 1, float('nan')], [0, float('nan'), 1]]),
        'persistence = 1': s(persistence=1.0),
        'negative volatility': s(volatility=dict(base_settings['volatility'], revenue=-0.01)),
        'infinite volatility': s(volatility=dict(base_settings['volatility'], reference_rate=float('inf'))),
        'anchor outside bounds': s(bounds=dict(base_settings['bounds'], ebitda_margin=[0.5, 0.6])),
        'zero paths': s(path_count=0),
    }
    rejected = []
    for name, cfg in settings_cases.items():
        try:
            validate_config(cfg, base_assumptions)
            rejected.append((name, False))
        except AssumptionError:
            rejected.append((name, True))
    a = lambda fn: (lambda d: (fn(d), d)[1])(copy.deepcopy(base_assumptions))  # noqa: E731
    assumption_cases = {
        'negative opening principal': a(lambda d: d['financing']['facilities'][0].update(opening_principal=-1)),
        'revolver drawn above commitment': a(lambda d: d['financing']['facilities'][0].update(
            opening_principal=99, commitment=10)),
        'PIK on a revolver (V0.4.1 edge-campaign finding)': a(
            lambda d: d['financing']['facilities'][0].update(pik_rate=0.03)),
        'tax rate 150%': a(lambda d: d['scenarios']['anchor']['operating'].update(cash_tax_rate=1.5)),
        'revenue growth -100%': a(lambda d: d['scenarios']['anchor']['operating'].update(revenue_growth=-1.0)),
        'reference rate 100%': a(lambda d: d['scenarios']['anchor']['market'].update(reference_rate=1.0)),
    }
    for name, d in assumption_cases.items():
        try:
            prepare_assumptions(d)
            rejected.append((name, False))
        except AssumptionError:
            rejected.append((name, True))
    return rejected


def run(n_configs, n_paths, reload_sample, seed, verbose=False, profile='standard'):
    started = time.perf_counter()
    report = dict(configs=[], failures=[], counts=dict(configurations=0, paths_generated=0,
                                                       path_evaluations=0, reload_comparisons=0,
                                                       structure_pairs_compared=0,
                                                       zero_vol_configurations=0,
                                                       zero_vol_paths_exact=0, invalid_cases=0,
                                                       invalid_rejected=0),
                  timing=dict(generate=0.0, save_load=0.0, evaluate=0.0))
    counts, timing = report['counts'], report['timing']
    plan = assign_levels(n_configs, seed)
    for index in range(n_configs):
        if profile == 'edge':
            label, assumptions, settings, rand_structure = edge_configuration(index, seed)
            # include single-path sets in the edge profile
            settings['path_count'] = 1 if index % 10 == 0 else n_paths
        else:
            label, assumptions, settings, rand_structure = configuration(index, seed, plan)
            settings['path_count'] = n_paths
        problems = []
        a = prepare_assumptions(assumptions)
        t0 = time.perf_counter()
        ps = generate(a, settings)
        timing['generate'] += time.perf_counter() - t0
        t0 = time.perf_counter()
        with tempfile.TemporaryDirectory() as tmp:
            ps.save(tmp)
            reloaded = load(tmp)
        timing['save_load'] += time.perf_counter() - t0
        for name in ('revenue', 'ebitda_margin', 'reference_rate', 'ebitda', 'revenue_growth'):
            if not np.isfinite(ps.arrays[name]).all():
                problems.append(f'config {index}: non-finite {name} in paths')
        structures = {'fixed': a['financing'], 'random': rand_structure}
        t0 = time.perf_counter()
        first_rows = {}
        for sname, fin in structures.items():
            try:
                prepare_assumptions(dict(copy.deepcopy(assumptions), financing=fin))
            except AssumptionError as exc:
                problems.append(f'config {index}: generated structure {sname} invalid: {exc.errors[:2]}')
                continue
            for pid in ps.path_ids:
                where = f'config {index} {sname} {pid}'
                try:
                    result = evaluate_path(ps, pid, fin)
                except Exception as exc:  # reconciliation or unexpected error
                    problems.append(f'{where}: {type(exc).__name__}: {str(exc)[:200]}')
                    continue
                counts['path_evaluations'] += 1
                check_result(result, problems, where)
                ops = [(r['revenue'], r['ebitda'], r['reference_rate'], r['capex'],
                        r['working_capital']) for r in result.rows]
                if pid in first_rows:
                    n = min(len(ops), len(first_rows[pid]))
                    counts['structure_pairs_compared'] += 1
                    if ops[:n] != first_rows[pid][:n]:
                        problems.append(f'{where}: operating path differs across structures')
                else:
                    first_rows[pid] = ops
                if sname == 'fixed' and ps.index_of(pid) < reload_sample:
                    again = evaluate_path(reloaded, pid, fin)
                    counts['reload_comparisons'] += 1
                    if again.rows != result.rows or again.facility_rows != result.facility_rows:
                        problems.append(f'{where}: reloaded path set gives different results')
        timing['evaluate'] += time.perf_counter() - t0
        if ps.fingerprint() != ps.metadata['path_set_fingerprint']:
            problems.append(f'config {index}: path set changed during evaluation')
        counts['configurations'] += 1
        counts['paths_generated'] += settings['path_count']
        report['configs'].append(dict(label, random_structure_facilities=len(rand_structure['facilities']),
                                      path_set_fingerprint=ps.metadata['path_set_fingerprint'][:16],
                                      problems=len(problems)))
        report['failures'].extend(problems[:20])
        if verbose:
            print(f'config {index:3d} {json.dumps(label)} problems={len(problems)}', flush=True)

    # zero-volatility equivalence: every path equals the deterministic forecast exactly
    zero_plan = assign_levels(10, seed + 1)
    for index in range(10):
        label, assumptions, settings, _ = configuration(index, seed + 1, zero_plan)
        settings.update(path_count=50, volatility=dict(revenue=0.0, ebitda_margin=0.0, reference_rate=0.0))
        a = prepare_assumptions(assumptions)
        ps = generate(a, settings)
        deterministic = forecast(a, 'anchor')
        counts['zero_vol_configurations'] += 1
        for pid in ps.path_ids:
            try:
                r = evaluate_path(ps, pid, a['financing'])
            except Exception as exc:  # record, never crash the campaign
                report['failures'].append(f'zero-vol config {index} (seed {seed + 1}) {pid}: '
                                          f'{type(exc).__name__}: {str(exc)[:200]}')
                continue
            if r.rows == deterministic.rows and r.facility_rows == deterministic.facility_rows:
                counts['zero_vol_paths_exact'] += 1
            else:
                report['failures'].append(f'zero-vol config {index} (seed {seed + 1}) {pid}: differs from deterministic')

    _, base_a, base_s, _ = configuration(0, seed)
    base_s['path_count'] = 10
    for name, ok in invalid_cases(prepare_assumptions(base_a), base_s):
        counts['invalid_cases'] += 1
        counts['invalid_rejected'] += ok
        if not ok:
            report['failures'].append(f'invalid input accepted: {name}')

    timing = {k: round(v, 2) for k, v in timing.items()}
    timing['total'] = round(time.perf_counter() - started, 2)
    report['timing'] = timing
    report['environment'] = dict(python=sys.version.split()[0], numpy=np.__version__,
                                 platform=platform.platform())
    report['settings'] = dict(configs=n_configs, paths=n_paths, reload_sample=reload_sample, seed=seed,
                              profile=profile)
    return report


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--configs', type=int, default=120)
    parser.add_argument('--paths', type=int, default=1000)
    parser.add_argument('--reload-sample', type=int, default=100)
    parser.add_argument('--seed', type=int, default=41)
    parser.add_argument('--profile', choices=('standard', 'edge'), default='standard')
    parser.add_argument('--output', default='outputs/validation/campaign.json')
    args = parser.parse_args()
    report = run(args.configs, args.paths, args.reload_sample, args.seed, verbose=True,
                 profile=args.profile)
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(dict(counts=report['counts'], timing=report['timing'],
                          failures=len(report['failures'])), indent=2))
    return 1 if report['failures'] else 0


if __name__ == '__main__':
    sys.exit(main())
