"""Versioned operating-path mapping AASC -> canonical engine inputs (AASC-08, attachment 6-7).

AASC-MAP-1 is an IDENTITY mapping for the ten canonical operating drivers: each AASC driver id
has exactly one canonical engine input of the same unit, currency and period, so the engine input
for path k, period t is the AASC value of path k, period t, unchanged (no rescaling, recentring,
re-randomisation, clipping or extra shock). Revenue and EBITDA LEVELS are not mapped: the engine
compounds revenue from the baseline opening revenue (R_t = R_(t-1) x (1 + g_t)) and applies the
margin, exactly as for every deterministic forecast. Extension drivers (retention, bookings,
pricing) and derived outputs are excluded (no validated revenue build-up; never combined with
revenue growth). Anything else is refused, never inferred.

Values per path: a STOCHASTIC driver of the run takes the run's stored value for that path and
period (JointRun.value); a FIXED (deterministic-method) driver of the run and every UNSELECTED
canonical driver take the bound baseline value (the snapshot base) for every path.
"""
from ..aasc.drivers import DRIVERS, driver_ids
from ..contracts.hashing import canonical_json, sha256

MAPPING_VERSION = 'AASC-MAP-1'
PERIOD = 'AASC period_index t -> engine forecast year t (annual; year 0 = opening)'
BASELINE_TREATMENT = ('base value of the bound forecast snapshot (the marginal median of an '
                      'approved calibration); used on every path when the driver is unselected '
                      'or deterministic')

_SPEC = dict(
    revenue_growth=('operating', 'revenue_growth', '(-1, inf) (engine validation)',
                    'year-over-year growth of revenue; the engine compounds the level from '
                    'opening revenue', 'growth <= -100% refused by the engine (path refused)'),
    ebitda_margin=('operating', 'ebitda_margin', '(-inf, 1]', 'EBITDA / revenue of the same year',
                   'margin > 100% refused by the engine'),
    maintenance_capex_pct=('operating', 'maintenance_capex_pct', '[0, 1]',
                           'maintenance capex / revenue of the same year', 'outside [0, 1] refused'),
    growth_capex_pct=('operating', 'growth_capex_pct', '[0, 1]',
                      'planned growth capex / revenue of the same year', 'outside [0, 1] refused'),
    growth_capex_reduction_pct=('operating', 'growth_capex_reduction_pct', '[0, 1]',
                                'fraction of planned growth capex not spent',
                                'outside [0, 1] refused'),
    working_capital_pct_incremental_revenue=(
        'operating', 'working_capital_pct_incremental_revenue', '[-1, 1]',
        'working-capital investment / (revenue_t - revenue_(t-1))',
        'outside [-1, 1] refused by the engine (an unbounded AASC tail draw can be refused)'),
    other_operating_cash_costs=('operating', 'other_operating_cash_costs', '[0, inf) USD m',
                                'cash costs below EBITDA, tax deductible', 'negative refused'),
    cash_tax_rate=('operating', 'cash_tax_rate', '[0, 1]', 'cash tax rate on taxable income',
                   'outside [0, 1] refused'),
    tax_da_pct=('operating', 'tax_da_pct', '[0, 1]', 'tax D&A / revenue of the same year',
                'outside [0, 1] refused'),
    reference_rate=('market', 'reference_rate', '(-1, 1)',
                    'benchmark rate for floating interest (max(rate, floor) + spread) and '
                    'refinancing', 'outside (-1, 1) refused'),
)

MAPPING = {}
for _d, (_blk, _key, _dom, _interp, _unsup) in _SPEC.items():
    _r = DRIVERS[_d]
    assert _r['engine_key'] == _key, _d          # registry and mapping must agree
    MAPPING[_d] = dict(aasc_id=_d, engine_block=_blk, engine_input=_key,
                       units='USD millions' if _r['unit'] == 'usd_m' else 'decimal fraction',
                       currency=_r['currency'], period=PERIOD,
                       conversion='identity: engine input = AASC value (no rescaling)',
                       interpretation=_interp, domain=_dom,
                       deterministic_baseline=BASELINE_TREATMENT, unsupported=_unsup)
assert sorted(MAPPING) == sorted(driver_ids('canonical'))


def mapping_table():
    """JSON-able mapping table: canonical rows plus the excluded drivers with their reason."""
    from .baseline import excluded_drivers
    ex = excluded_drivers()
    return dict(version=MAPPING_VERSION,
                mapped=[dict(MAPPING[d]) for d in driver_ids('canonical')],
                excluded=[dict(aasc_id=d, kind=k, reason=r) for k in ('extension', 'derived')
                          for d, r in ex[k].items()],
                derived_by_engine=dict(
                    revenue='revenue_t = revenue_(t-1) x (1 + revenue_growth_t), revenue_0 = '
                            'baseline company.opening_revenue',
                    ebitda='ebitda_t = revenue_t x ebitda_margin_t'))


class PathMapper:
    """Mapped canonical inputs of every path of one run under one bound baseline."""

    def __init__(self, run, baseline):
        self.H = baseline['horizon_years']
        self.n = run.n
        self._run = run
        self._stochastic = [d for d in run.drivers if d in MAPPING]
        self._base = {d: list(v) for d, v in baseline['operating'].items()}
        # one pass over the stored values: per stochastic driver, per period, all paths
        self._cols = {(d, t): run.column('values', d, t) for d in self._stochastic
                      for t in range(1, self.H + 1)}

    def inputs(self, k):
        """{driver_id: [value period 1..H]} for path index k (0-based)."""
        out = {}
        for d in MAPPING:
            if d in self._stochastic:
                out[d] = [self._cols[(d, t)][k] for t in range(1, self.H + 1)]
            else:
                out[d] = list(self._base[d])
        return out

    def path_fingerprint(self, k):
        return sha256(canonical_json(self.inputs(k)))

    def mapped_set_fingerprint(self):
        """Fingerprint of every mapped path's inputs, in path order."""
        return sha256(canonical_json([self.path_fingerprint(k) for k in range(self.n)]))


def path_id(k):
    """AASC contractual path id for run path index k (0-based): AP000001, ..."""
    return f'AP{k + 1:06d}'
