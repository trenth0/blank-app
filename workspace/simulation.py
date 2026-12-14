"""Stochastic simulation settings (analyst controls) and the shared economic path context.

Presets are INTERFACE presets for runtime, not claims of statistical sufficiency. One
verified annual path set and one verified subannual extension are generated per economic
input set and reused, unchanged, by both financing structures; a financing change never
regenerates paths. Settings use the backend's own validators.
"""
import copy

from credit_engine.paths import generate
from credit_engine.timing import subannual_paths as sp
from credit_engine.timing.batch import PathBatch
from credit_engine.timing.identity import fingerprint
from credit_engine.timing.time_grid import TimeGrid

from .forecast import SCENARIO, build_assumptions, economic_fingerprint, horizon_end

PRESETS = {
    'Quick': 200,
    'Standard': 1000,
    'Detailed': 10000,
}
PRESET_TEXT = {
    'Quick': '200 paths: a fast screen, about 10 seconds for both deals.',
    'Standard': '1,000 paths: about 35 seconds for both deals (measured: about 33 s per '
                '1,000 paths on one worker).',
    'Detailed': '10,000 paths: several minutes; use for a considered view. Uses the '
                'memory-efficient path mode.'}
PRESET_NOTE = ('Presets choose run time; they are not statements that a path count is '
               'statistically sufficient. Intervals report simulation sampling uncertainty.')

# economic paths never read financing; the backend validator needs a financing block, so a
# neutral placeholder is used for validation and is excluded from every fingerprint (tested)
PLACEHOLDER_FINANCING = dict(cash_sweep=dict(method='none', pct=0.0), facilities=[dict(
    id='placeholder', type='term_loan', opening_principal=0.0, cash_spread=0.0,
    maturity_year=1, repayment_priority=1, recovery_priority=1, lender_share=0.0)])


def default_settings():
    return dict(
        path_count=200, seed=20261212,
        volatility=dict(revenue=0.10, ebitda_margin=0.04, reference_rate=0.01),
        correlation=[[1.0, 0.6, -0.2], [0.6, 1.0, -0.2], [-0.2, -0.2, 1.0]],
        persistence=0.5, bounds=dict(ebitda_margin=[-0.5, 0.6], reference_rate=[0.0, 0.2]),
        intra_year=dict(volatility=dict(revenue=0.05, ebitda_margin=0.03,
                                        reference_rate=0.003),
                        persistence=0.5, correlation='annual_default'),
        ledger_period_months=1, recovery_delay_months=12, discount_rate=0.10, workers=1,
        bootstrap_resamples=1000)


class SimulationError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('simulation settings are not valid:\n  - ' + '\n  - '.join(self.problems))


def validate(settings):
    p = []
    s = settings
    if type(s.get('path_count')) is not int or not 2 <= s['path_count'] <= 20000:
        p.append('path count must be a whole number from 2 to 20,000')
    if type(s.get('seed')) is not int or s['seed'] < 0:
        p.append('seed must be a non-negative whole number')
    if s.get('ledger_period_months') not in (1, 3):
        p.append('ledger resolution must be monthly (1) or quarterly (3)')
    if type(s.get('recovery_delay_months')) is not int or s['recovery_delay_months'] < 0:
        p.append('recovery delay must be a whole number of months >= 0 (TD22)')
    r = s.get('discount_rate')
    if r is not None and not (isinstance(r, (int, float)) and 0 <= r <= 1):
        p.append('discount rate must be empty or a decimal in [0, 1]')
    if s.get('workers') not in (1, 2, 4):
        p.append('workers must be 1, 2 or 4 (deterministic chunking, TD31)')
    if type(s.get('bootstrap_resamples')) is not int or s['bootstrap_resamples'] < 100:
        p.append('bootstrap resamples must be a whole number >= 100')
    if p:
        raise SimulationError(p)
    return s


def annual_settings(settings):
    s = settings
    return dict(schema_version='V04-PATHS-1', anchor_scenario=SCENARIO, seed=s['seed'],
                path_count=s['path_count'], volatility=dict(s['volatility']),
                correlation=copy.deepcopy(s['correlation']), persistence=s['persistence'],
                bounds=copy.deepcopy(s['bounds']))


def intra_settings(settings):
    i = settings['intra_year']
    return dict(schema_version='V065-PATHS-1', volatility=dict(i['volatility']),
                persistence=i['persistence'], correlation=i['correlation'],
                description='analyst intra-year latent settings (workspace)')


def time_grid(forecast, settings):
    hist = [dict(metric='ebitda', start=h['start'], end=h['end'], value=float(h['value']),
                 availability_date=h['availability_date']) for h in forecast.get('history', [])]
    block = dict(time_grid_schema_version='V065-TIME-GRID-1',
                 closing_date=forecast['closing_date'], horizon_end_date=horizon_end(forecast),
                 fiscal_year_end_month=12, ledger_period_months=settings['ledger_period_months'],
                 accrual_convention='start_inclusive_end_exclusive',
                 tax_payment_timing='fiscal_year_end')
    if hist:
        block['history'] = hist
    return TimeGrid(block)


def economic_key(forecast, settings):
    """Identity of everything the economic paths depend on (not financing, not recovery
    timing/discounting, not workers)."""
    a = build_assumptions(forecast, PLACEHOLDER_FINANCING)
    g = time_grid(forecast, settings)
    return fingerprint(dict(economic=economic_fingerprint(a), annual=annual_settings(settings),
                            intra=intra_settings(settings), grid=g.fingerprint))


class PathContext:
    """One verified annual path set + subannual extension + time grid + batch."""

    def __init__(self, forecast, settings):
        validate(settings)
        self.assumptions = build_assumptions(forecast, PLACEHOLDER_FINANCING)
        self.key = economic_key(forecast, settings)
        self.grid = time_grid(forecast, settings)
        self.parent = generate(self.assumptions, annual_settings(settings))
        self.sub = sp.generate_subannual(self.parent, self.grid, intra_settings(settings))
        self.batch = PathBatch(self.parent, self.sub, self.grid,
                               cache_feeds=settings['path_count'] <= 2000)
        self.economic_fingerprint = economic_fingerprint(self.assumptions)

    def identities(self):
        return dict(economic_key=self.key, economic_inputs=self.economic_fingerprint,
                    annual_path_set=self.parent.fingerprint(),
                    subannual_path_set=self.sub.fingerprint, time_grid=self.grid.fingerprint,
                    path_count=len(self.parent.path_ids), seed=self.batch.seed,
                    deterministic_sample=self.batch.deterministic_sample)
