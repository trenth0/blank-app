"""Financial baseline binding and the immutable evaluation manifest (AASC-08, attachment 4-5).

`require_current` (Tranche III) binds only an AASC run and its selected marginals. A contractual
evaluation also depends on everything else that feeds the engine: the UNSELECTED forecast
drivers, opening balances, refinancing market, recovery assumptions, tax-loss convention,
financing contract, horizon, periods, currency and units. This module binds all of them.

Strict policy (AASC-T4-D2): the AASC run and the complete financial baseline share ONE forecast
snapshot, and that snapshot must be the CURRENT version of the forecast ledger. Every canonical
operating input for every period comes from that snapshot (stochastic drivers from the run's
paths, every other canonical driver from the snapshot's base value, which is the marginal median
used by the run). Non-operating inputs (opening balances, refinancing market, recovery) are
explicit baseline fields with their source recorded. Nothing is blended, defaulted, interpolated
or substituted: anything missing or inconsistent is refused with the reason.

Fingerprints detect accidental change and inconsistent combinations; they do not authenticate
who produced a document.
"""
import copy
import json
import math

from ..aasc import joint as J
from ..aasc.drivers import DRIVERS, driver_ids
from ..aasc.scenarios import projected_periods, scenario_series
from ..contracts.hashing import canonical_json, sha256

BASELINE_FORMAT = 'AASC-BASELINE-1'
MANIFEST_FORMAT = 'AASC-EVAL-MANIFEST-1'
CURRENCY, MONEY_UNIT, RATE_UNIT, FREQUENCY = 'USD', 'USD millions', 'decimal fraction', 'annual'
PERIOD_CONVENTION = ('annual fiscal periods 1..H; period 0 is the opening balance sheet; '
                     'AASC period_index t maps to engine forecast year t')
BASELINE_KEYS = ('format', 'deal_id', 'forecast_version', 'forecast_fingerprint',
                 'horizon_years', 'periods', 'currency', 'money_unit', 'rate_unit',
                 'period_frequency', 'period_convention', 'company', 'market_refinancing',
                 'recovery', 'operating', 'excluded_drivers', 'accounting',
                 'non_operating_source')
COMPANY_KEYS = ('opening_revenue', 'opening_cash', 'minimum_cash')
MARKET_KEYS = ('max_leverage', 'min_interest_coverage', 'spread', 'term_years', 'available')
RECOVERY_KEYS = ('method', 'multiple', 'restructuring_cost_pct', 'priority_claims')
DERIVED_TOL = 1e-6          # USD m: AASC derived points are recorded to 6 decimals
ACCOUNTING = dict(
    engine='canonical V0.3 contractual engine (credit_engine.forecast / run_structure)',
    revenue='revenue_t = revenue_(t-1) x (1 + revenue_growth_t), revenue_0 = '
            'company.opening_revenue (compounded by the engine, never in the adapter)',
    ebitda='ebitda_t = revenue_t x ebitda_margin_t (engine)',
    capex_working_capital_tax='engine formulas unchanged (METHODOLOGY section 2)',
    opening_debt='opening funded principal of each facility, from the financing contract',
    opening_cash='company.opening_cash; minimum_cash is the operating liquidity floor',
    recovery_timing='recovery received in the default year, undiscounted (F6)',
    default_definition='first payment default or maturity default (engine proxy); paths stop '
                       'at the first default; covenant breach is NOT default')


class AascCreditError(ValueError):
    def __init__(self, problems):
        self.problems = [problems] if isinstance(problems, str) else list(problems)
        super().__init__('; '.join(self.problems))


def _finite(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def excluded_drivers():
    ext = {d: 'extension driver: no validated mapping into the canonical engine (revenue '
              'build-up not authorized); its path values are ignored and never combined with '
              'revenue growth' for d in driver_ids('extension')}
    der = {d: 'derived output: computed by the canonical engine from its primitives; never an '
              'independent input' for d in driver_ids('derived')}
    return dict(extension=ext, derived=der)


def _source_fingerprint(scenario_name, company, market, recovery):
    return sha256(canonical_json(dict(scenario=scenario_name, company=company,
                                      market_refinancing=market, recovery=recovery)))


def baseline_from_assumptions(assumptions, scenario_name, snapshot, horizon=None):
    """Complete financial baseline: operating inputs from the AASC forecast ``snapshot`` (base
    values of EVERY canonical driver, periods 1..H) and the non-operating blocks (company opening
    balances and tax-loss convention, refinancing market, recovery) copied from scenario
    ``scenario_name`` of a production assumptions document. The production scenario's operating
    and reference-rate inputs are NOT used (the forecast snapshot is the only operating source)."""
    from .. import prepare_assumptions
    a = prepare_assumptions(copy.deepcopy(assumptions))
    if scenario_name not in a['scenarios']:
        raise AascCreditError(f'unknown production scenario "{scenario_name}"')
    periods = projected_periods(snapshot)
    H = horizon if horizon is not None else (periods[-1] if periods else 0)
    s = a['scenarios'][scenario_name]
    company = copy.deepcopy(a['company'])
    market = copy.deepcopy(s['market']['refinancing'])
    recovery = copy.deepcopy(s['recovery'])
    series = scenario_series(snapshot, 'base')
    operating = {d: [series.get(d, {}).get(p) for p in range(1, H + 1)]
                 for d in driver_ids('canonical')}
    return dict(
        format=BASELINE_FORMAT, deal_id=_snapshot_deal(snapshot),
        forecast_version=snapshot.version,
        forecast_fingerprint=snapshot.fingerprint, horizon_years=H,
        periods=list(range(1, H + 1)), currency=CURRENCY, money_unit=MONEY_UNIT,
        rate_unit=RATE_UNIT, period_frequency=FREQUENCY, period_convention=PERIOD_CONVENTION,
        company=company, market_refinancing=market, recovery=recovery, operating=operating,
        excluded_drivers=excluded_drivers(), accounting=_accounting(company),
        non_operating_source=dict(
            kind='production_assumptions_scenario', scenario=scenario_name,
            note='opening balances, tax-loss convention, refinancing market and recovery copied '
                 'from this production scenario; its operating and reference-rate inputs are not '
                 'used',
            fingerprint=_source_fingerprint(scenario_name, company, market, recovery)))


def _accounting(company):
    from ..taxes import tax_loss_mode
    return dict(ACCOUNTING, tax_loss_mode=tax_loss_mode(company))


def baseline_fingerprint(baseline):
    return sha256(canonical_json(baseline))


def _snapshot_deal(snapshot):
    c = snapshot.content
    return c.get('deal_id') if isinstance(c, dict) else None


def baseline_problems(baseline, snapshot=None):
    """Every reason the baseline cannot be used (empty list = usable). With ``snapshot``, also
    its binding to that forecast snapshot (identity, every operating value, derived levels)."""
    from ..validation import validate_company, validate_scenario
    b = baseline
    if not isinstance(b, dict):
        return ['the baseline must be an object']
    p = []
    if set(b) != set(BASELINE_KEYS):
        p.append(f'baseline keys differ: missing {sorted(set(BASELINE_KEYS) - set(b))}, '
                 f'unexpected {sorted(set(b) - set(BASELINE_KEYS))}')
        return p
    if b['format'] != BASELINE_FORMAT:
        p.append(f'unsupported baseline format {b["format"]!r}')
    for k, want in (('currency', CURRENCY), ('money_unit', MONEY_UNIT), ('rate_unit', RATE_UNIT),
                    ('period_frequency', FREQUENCY), ('period_convention', PERIOD_CONVENTION)):
        if b[k] != want:
            p.append(f'{k} must be {want!r} (the canonical engine is {CURRENCY}, {MONEY_UNIT}, '
                     f'decimal rates, annual periods; no conversion is performed), got {b[k]!r}')
    H = b['horizon_years']
    if type(H) is not int or H < 1:
        return p + [f'horizon_years must be a whole number >= 1, got {H!r}']
    if b['periods'] != list(range(1, H + 1)):
        p.append('periods must be exactly 1..horizon_years')
    if b['excluded_drivers'] != excluded_drivers():
        p.append('excluded_drivers must be the registry exclusion list (no ad-hoc mapping)')
    for k in COMPANY_KEYS:
        if not _finite((b['company'] or {}).get(k)):
            p.append(f'company.{k} must be a finite number')
    for k in MARKET_KEYS:
        if k not in (b['market_refinancing'] or {}):
            p.append(f'market_refinancing.{k} is required')
    for k in RECOVERY_KEYS:
        if k not in (b['recovery'] or {}):
            p.append(f'recovery.{k} is required')
    op = b['operating']
    canon = driver_ids('canonical')
    if not isinstance(op, dict) or set(op) != set(canon):
        p.append(f'operating must hold exactly the canonical drivers {canon}')
        return p
    for d in canon:
        vals = op[d]
        if not isinstance(vals, list) or len(vals) != H:
            p.append(f'operating.{d} must list {H} values (periods 1..{H})')
            continue
        for i, v in enumerate(vals, 1):
            if v is None:
                p.append(f'operating.{d} period {i} is missing (no default, no interpolation)')
            elif not _finite(v):
                p.append(f'operating.{d} period {i} is not a finite number')
    if p:
        return p
    errors = []
    validate_company(b['company'], H, errors)
    validate_scenario('aasc_baseline', scenario_document(b, b['operating']), H, errors)
    p += [f'engine validation: {e}' for e in errors]
    if b['accounting'] != _accounting(b['company']):
        p.append('accounting conventions do not match the canonical conventions for this company')
    src = b['non_operating_source']
    if not isinstance(src, dict) or not src.get('kind'):
        p.append('non_operating_source must record where the non-operating blocks came from')
    elif src.get('kind') == 'production_assumptions_scenario' and src.get('fingerprint') != \
            _source_fingerprint(src.get('scenario'), b['company'], b['market_refinancing'],
                                b['recovery']):
        p.append('non_operating_source fingerprint does not match the company, market and '
                 'recovery blocks (edited after binding)')
    if snapshot is not None:
        p += snapshot_problems(b, snapshot)
    return p


def snapshot_problems(baseline, snapshot):
    """Binding of the baseline to ONE forecast snapshot (strict policy)."""
    b, p = baseline, []
    if b['deal_id'] != _snapshot_deal(snapshot):
        p.append(f'baseline deal {b["deal_id"]!r} is not the forecast deal '
                 f'{_snapshot_deal(snapshot)!r}')
    if (b['forecast_version'], b['forecast_fingerprint']) != (snapshot.version,
                                                              snapshot.fingerprint):
        p.append(f'baseline forecast {b["forecast_version"]} is not the snapshot '
                 f'{snapshot.version} (strict same-snapshot policy)')
        return p
    H = b['horizon_years']
    have = projected_periods(snapshot)
    if not have or have[-1] < H:
        p.append(f'the forecast snapshot does not project {H} periods')
    series = scenario_series(snapshot, 'base')
    for d in driver_ids('canonical'):
        for t in range(1, H + 1):
            v = series.get(d, {}).get(t)
            if v is None or v != b['operating'][d][t - 1]:
                p.append(f'operating.{d} period {t} = {b["operating"][d][t - 1]!r} is not the '
                         f'snapshot base value {v!r}')
    # derived levels recorded in the forecast must agree with the bound opening revenue
    rev = b['company']['opening_revenue']
    for t in range(1, H + 1):
        rev = rev * (1 + b['operating']['revenue_growth'][t - 1])
        for d, level in (('revenue', rev),
                         ('ebitda', rev * b['operating']['ebitda_margin'][t - 1])):
            rec = series.get(d, {}).get(t)
            if rec is not None and abs(rec - level) > DERIVED_TOL * max(1.0, abs(level)):
                p.append(f'forecast derived {d} period {t} = {rec} disagrees with the baseline '
                         f'(opening revenue {b["company"]["opening_revenue"]} compounded: '
                         f'{level:.6f}); opening balances and forecast are inconsistent')
    return p


def scenario_document(baseline, operating):
    """Canonical V0.3 scenario block for one set of yearly operating values ({driver_id: [H]}),
    with the baseline's refinancing market and recovery. Identity mapping: every engine input
    equals the AASC value (see mapping.MAPPING)."""
    from .mapping import MAPPING
    ops = {m['engine_input']: list(operating[d]) for d, m in MAPPING.items()
           if m['engine_block'] == 'operating'}
    return dict(operating=ops,
                market=dict(reference_rate=list(operating['reference_rate']),
                            refinancing=copy.deepcopy(baseline['market_refinancing'])),
                recovery=copy.deepcopy(baseline['recovery']))


def assumptions_document(baseline, operating, financing, scenario_name='aasc_path'):
    """Complete canonical assumptions document for one path (used by the parity audit through
    the unchanged public entry point credit_engine.contracts.adapter.forecast_contract)."""
    from ..validation import SCHEMA_VERSION
    return dict(schema_version=SCHEMA_VERSION, forecast_years=baseline['horizon_years'],
                company=copy.deepcopy(baseline['company']),
                scenarios={scenario_name: scenario_document(baseline, operating)},
                financing=copy.deepcopy(financing))


def _approval_identity(ledger, seq):
    for e in ledger.history():
        if e['seq'] == seq:
            return dict(seq=seq, by=e['by'], recorded_at=e['recorded_at'],
                        record_fingerprint=e['record_fingerprint'], action=e['action'])
    return None


def evaluation_manifest(run, ledger, baseline, contract_version, settings,
                        acknowledge_unexecuted_covenants=False):
    """(manifest, financing) for one evaluation, or raise AascCreditError with every reason.

    1. ``joint.require_current(run, ledger)`` (integrity, full manifest, approved and current);
    2. the baseline is complete and bound to the run's forecast snapshot, which must be the
       CURRENT forecast version (a later edit of ANY driver, selected or not, refuses);
    3. the run's periods are exactly 1..H of the baseline; every selected driver is canonical or
       an excluded extension driver; each selected cell's base equals the baseline value;
    4. the contract passes the canonical execution gate (unsupported terms refused; covenants
       only with the explicit acknowledgement; economic dependencies never acknowledged)."""
    from .. import MODEL_VERSION
    from ..contracts.adapter import UnsupportedContractError, contract_to_financing, evaluation_trace
    from ..contracts.version import ContractVersion
    from ..risk.decisions import RISK_METHODOLOGY_VERSION
    from .lender import LENDER_METHODOLOGY_VERSION, validate_return_settings
    from .mapping import MAPPING_VERSION, mapping_table
    if type(acknowledge_unexecuted_covenants) is not bool:
        raise AascCreditError('acknowledge_unexecuted_covenants must be true or false')
    try:
        J.require_current(run, ledger)
    except Exception as exc:                               # AascError and integrity errors
        raise AascCreditError(['the AASC run is not executable (require_current refused): '
                               + str(exc)]) from None
    rec = run.record
    anchors = ledger.anchors
    snap = anchors.forecast.snapshot(rec['forecast_version'])
    current = anchors.forecast.snapshot()
    problems = []
    if (current.version, current.fingerprint) != (rec['forecast_version'],
                                                  rec['forecast_fingerprint']):
        problems.append(f'the forecast has changed since the run (run on {rec["forecast_version"]}, '
                        f'current {current.version}): the run and the complete financial baseline '
                        'must share the CURRENT snapshot (strict policy); approve and run again')
    problems += baseline_problems(baseline, snap)
    if problems:
        raise AascCreditError(problems)
    H = baseline['horizon_years']
    if run.periods != list(range(1, H + 1)):
        problems.append(f'run periods {run.periods} must be exactly 1..{H} (the evaluation '
                        'horizon); partial horizons are not padded with deterministic values')
        raise AascCreditError(problems)
    selected = run.drivers + run.fixed_drivers
    for d in selected:
        cls = DRIVERS[d]['classification']
        if cls == 'derived':
            problems.append(f'{d} is a derived output and cannot be a stochastic engine input')
    for d in selected:
        if DRIVERS[d]['engine_key'] is None:
            continue
        for t in run.periods:
            base = run.cell(d, t)['values']['base']
            if base != baseline['operating'][d][t - 1]:
                problems.append(f'{d} period {t}: run base {base} != baseline {baseline["operating"][d][t - 1]}')
    if problems:
        raise AascCreditError(problems)
    s = validate_return_settings(settings)
    if not isinstance(contract_version, ContractVersion):
        raise AascCreditError('contract_version must be a ContractVersion')
    bfp = baseline_fingerprint(baseline)
    try:
        financing = contract_to_financing(contract_version, H, acknowledge_unexecuted_covenants,
                                          False, bfp)
    except UnsupportedContractError as exc:
        raise AascCreditError(['contract refused by the canonical execution gate: ' + str(exc)]) \
            from None
    trace = evaluation_trace(contract_version, acknowledge_unexecuted_covenants, False,
                             mode='aasc_contractual_evaluation', economic_inputs_fingerprint=bfp)
    manifest = dict(
        format=MANIFEST_FORMAT, label=MODEL_IMPLIED,
        deal_id=baseline['deal_id'], baseline=copy.deepcopy(baseline),
        baseline_fingerprint=bfp,
        source_run=dict(run_id=rec['run_id'], path_digest=rec['path_digest'], kind=rec['kind'],
                        format=rec['format'], seed=rec['seed'], n_paths=rec['n_paths'],
                        driver_order=rec['driver_order'], fixed_drivers=rec['fixed_drivers'],
                        periods=rec['periods'], forecast_version=rec['forecast_version'],
                        forecast_fingerprint=rec['forecast_fingerprint'],
                        marginal_calibrations=rec['marginal_calibrations'],
                        dependence_spec_fingerprint=rec['dependence_spec_fingerprint'],
                        approval_seq=rec['approval_seq'],
                        approved_record_fingerprint=rec['approved_record_fingerprint'],
                        anchor_event_count=rec['anchor_event_count'],
                        dependence_event_count=rec['dependence_event_count'],
                        persistence=rec['persistence']),
        approvals=dict(dependence=_approval_identity(ledger, rec['approval_seq']),
                       marginals=[dict(driver_id=m['driver_id'], period_index=m['period_index'],
                                       anchor_seq=m['anchor_seq'])
                                  for m in rec['marginal_calibrations']]),
        mapping=dict(version=MAPPING_VERSION, table=mapping_table(),
                     stochastic=[d for d in run.drivers if DRIVERS[d]['engine_key']],
                     fixed=[d for d in run.fixed_drivers if DRIVERS[d]['engine_key']],
                     unselected_deterministic=[d for d in driver_ids('canonical')
                                               if d not in selected],
                     excluded_from_run=[d for d in selected if DRIVERS[d]['engine_key'] is None]),
        contract=trace, financing=copy.deepcopy(financing),
        versions=dict(engine_model=MODEL_VERSION, risk_methodology=RISK_METHODOLOGY_VERSION,
                      baseline=BASELINE_FORMAT, mapping=MAPPING_VERSION,
                      lender=LENDER_METHODOLOGY_VERSION, manifest=MANIFEST_FORMAT,
                      aasc_run_format=rec['format']),
        settings=s)
    manifest['manifest_fingerprint'] = sha256(canonical_json(manifest))
    return manifest, financing


MODEL_IMPLIED = ('Model-implied simulated results for a SYNTHETIC borrower under stated analyst '
                 'assumptions (AASC operating paths through the canonical contractual engine). '
                 'NOT calibrated probabilities of default, ratings, forecasts or investment advice.')


def dumps(obj):
    return json.dumps(obj, sort_keys=True)
