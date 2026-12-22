"""Contractual evaluation of an approved AASC run through the canonical engine (AASC-08).

Order (nothing is published unless every step passes):
  1. evaluation_manifest: require_current, complete baseline bound to the current snapshot,
     contract through the canonical execution gate;
  2. deterministic reconciliation: the baseline (every driver at its snapshot base = marginal
     median) evaluated through the ADAPTER equals, row by row, the canonical deterministic
     forecast_contract of the same forecast built by the pre-existing, independent AASC route
     (aasc.scenarios.operating_years), and the engine's operating lines equal hand-computed
     identities; per-comparison tolerances below;
  3. every path: canonical scenario validation (domain refusals kept), canonical run_structure,
     canonical reconciliation_errors, an input-echo check proving the engine used the AASC value
     unchanged (no rescaling, recentring or extra shock), canonical extract_outcome, the lender
     ledger with its identities;
  4. same-path parity: audited paths are re-run through the unchanged public entry point
     contracts.adapter.forecast_contract on a complete assumptions document and must be
     bit-identical (rows, facility rows and outcome);
  5. credit outputs from the UNCHANGED V0.5 functions (risk.aggregate, risk.uncertainty) on an
     adapter, plus distributions, timing, liquidity and trajectories; lender returns;
  6. publication re-validation (AASC-IV-R02): run, approval, forecast, owned inputs and contract
     re-checked after the last path; any change refuses publication.
Steps 2-5 are the deterministic core ``execute``, which restore_record replays (AASC-IV-R01).
Any path refused by the engine's domain validation is reported with its reason; population
credit and return outputs are then refused (never computed on a silently reduced population).
"""
import copy
import math

from ... import MODEL_VERSION
from .. import joint as J
from ..scenarios import operating_years
from ...inputs import build_financing, build_scenario, company_from_block
from ...reconciliation import reconciliation_errors
from ...risk.aggregate import aggregate, quantile, undefined, value
from ...risk.outcomes import extract_outcome, outcome_record
from ...risk.uncertainty import uncertainty, z_value
from ...validation import SCHEMA_VERSION, validate_scenario
from ...waterfall import run_structure
from .baseline import AascCreditError, assumptions_document, evaluation_manifest, scenario_document
from .lender import CASH_COMPONENTS, lender_ledger, return_summary
from .mapping import MAPPING, PathMapper, path_id

# per-comparison tolerances of the deterministic reconciliation (relative to max(1, |x|))
RECON_TOL = dict(revenue=1e-12, ebitda=1e-12, cash_taxes=1e-12, capex=1e-12,
                 working_capital=1e-12, free_cash_flow=1e-12, cfads=1e-12, cash_interest=1e-12,
                 amortization_paid=1e-12, pik_interest=1e-12, debt=1e-12, cash=1e-12,
                 available_liquidity=1e-12, status=0, default_type=0)
ECHO_TOL = 1e-12
TRAJECTORY_KEYS = ('revenue', 'ebitda', 'debt', 'cash', 'available_liquidity', 'gross_leverage',
                   'interest_coverage', 'debt_service', 'cfads')
REFUSED_OUTPUTS = dict(
    covenant_observation='covenant observation runs over the dated engine (METHODOLOGY section '
                         '20-22); AASC annual paths have no validated intra-year allocation, so '
                         'no covenant is observed here (contracts with covenants run only as '
                         'acknowledged partial-contract illustrations, existing gate)',
    oid_and_upfront_fees='not supported by the canonical contract engine (refused at the gate); '
                         'no OID or fee line is assumed',
    dated_timing='the AASC adapter feeds the annual V0.3 engine; dated (sub-annual) default and '
                 'recovery timing is not available for AASC paths',
    operating_or_dependence_attribution='Tranche V (attribution of operating-risk assumptions, '
                                        'dependence and realised path outcomes)')


def _close(a, b, tol):
    if a is None or b is None or isinstance(a, (str, bool)) or isinstance(b, (str, bool)):
        return a == b
    return abs(a - b) <= tol * max(1.0, abs(a), abs(b))


def _row(r, key):
    if key == 'capex':
        return r['capex']
    if key == 'debt_service':
        return r['cash_interest'] + r['commitment_fees'] + r['amortization_paid']
    return r[key]


def _engine_inputs(baseline, operating):
    """(prepared-assumptions-like dict, scenario doc) for one set of operating values."""
    scen = scenario_document(baseline, operating)
    a = dict(forecast_years=baseline['horizon_years'], company=baseline['company'],
             scenarios={'aasc_path': scen})
    return a, scen


def run_operating(baseline, operating, company, structure):
    """Canonical validation + run_structure for one path. Returns (result, errors)."""
    a, scen = _engine_inputs(baseline, operating)
    errors = []
    validate_scenario('aasc_path', scen, baseline['horizon_years'], errors)
    if errors:
        return None, errors
    return run_structure(build_scenario(a, 'aasc_path'), company, structure), []


def echo_problems(result, operating, baseline):
    """The engine used each AASC value unchanged: hand-computed operating lines from the mapped
    inputs equal the engine rows (revenue compounded from opening revenue, margin, capex,
    working capital, tax D&A, other costs, tax rate and reference rate)."""
    out = []
    prev = baseline['company']['opening_revenue']
    for r in result.rows:
        t = r['year']
        g = lambda d: operating[d][t - 1]  # noqa: E731
        rev = prev * (1 + g('revenue_growth'))
        planned = rev * g('growth_capex_pct')
        want = dict(revenue=rev, ebitda=rev * g('ebitda_margin'),
                    maintenance_capex=rev * g('maintenance_capex_pct'),
                    growth_capex_planned=planned,
                    growth_capex=planned * (1 - g('growth_capex_reduction_pct')),
                    working_capital=(rev - prev) * g('working_capital_pct_incremental_revenue'),
                    tax_d_and_a=rev * g('tax_da_pct'),
                    other_operating_cash_costs=g('other_operating_cash_costs'),
                    reference_rate=g('reference_rate'))
        for k, v in want.items():
            if not _close(r[k], v, ECHO_TOL):
                out.append(f'year {t} {k}: engine {r[k]!r} != mapped input {v!r}')
        prev = rev
    return out


def deterministic_reconciliation(baseline, years, financing, company, structure, canonical):
    """Adapter baseline vs the canonical deterministic forecast of the same forecast. ``years``:
    the snapshot base scenario in engine keys from the INDEPENDENT pre-existing route
    (aasc.scenarios.operating_years) at evaluation; ``canonical(doc, name)``: the canonical
    entry point (forecast_contract at evaluation; the public forecast with the recorded
    financing when a restored record is replayed)."""
    H = baseline['horizon_years']
    adapter_result, errs = run_operating(baseline, baseline['operating'], company, structure)
    checks, problems = [], list(errs)
    if problems:
        return dict(passed=False, problems=problems, checks=checks)
    years = years[:H]
    ops = {k: [y[k] for y in years] for k in years[0]}
    ref_rates = ops.pop('reference_rate')
    doc = dict(schema_version=SCHEMA_VERSION, forecast_years=H,
               company=copy.deepcopy(baseline['company']),
               scenarios=dict(aasc_base=dict(
                   operating=ops,
                   market=dict(reference_rate=ref_rates,
                               refinancing=copy.deepcopy(baseline['market_refinancing'])),
                   recovery=copy.deepcopy(baseline['recovery']))),
               financing=copy.deepcopy(financing))
    ref = canonical(doc, 'aasc_base')
    if len(ref.rows) != len(adapter_result.rows):
        problems.append(f'adapter ran {len(adapter_result.rows)} years, canonical forecast '
                        f'{len(ref.rows)}')
    for ra, rc in zip(adapter_result.rows, ref.rows):
        for k, tol in RECON_TOL.items():
            a, c = _row(ra, k), _row(rc, k)
            ok = _close(a, c, tol)
            checks.append(dict(year=ra['year'], item=k, adapter=a, canonical=c, tolerance=tol,
                               passed=ok))
            if not ok:
                problems.append(f'year {ra["year"]} {k}: adapter {a!r} != canonical {c!r}')
    if adapter_result.rows != ref.rows or adapter_result.facility_rows != ref.facility_rows:
        problems.append('adapter and canonical deterministic results are not identical')
    problems += [f'echo: {x}' for x in echo_problems(adapter_result, baseline['operating'], baseline)]
    problems += [f'engine reconciliation: {x}' for x in
                 reconciliation_errors(adapter_result, company, structure)]
    return dict(passed=not problems, problems=problems, checks=checks,
                base_trajectory=dict(
                    note='the deterministic baseline is every driver at its snapshot BASE value '
                         '(the marginal median of each approved calibration), NOT the mean of '
                         'the paths; the mean path is reported separately',
                    rows=[{k: r[k] for k in ('year', 'status', 'revenue', 'ebitda', 'cfads',
                                              'free_cash_flow', 'debt', 'cash')}
                          for r in adapter_result.rows]),
                outcome=outcome_record(extract_outcome('BASE', adapter_result, H)))


def _parity(canonical, baseline, operating, financing, result, outcome, pid, H):
    ref = canonical(assumptions_document(baseline, operating, financing), 'aasc_path')
    return (ref.rows == result.rows and ref.facility_rows == result.facility_rows and
            outcome_record(extract_outcome(pid, ref, H)) == outcome_record(outcome))


class _Adapter:
    """Object with .outcomes and .metadata in the V0.5 OutcomeSet shape (as the dated engine
    does, METHODOLOGY 18.3): lets the UNCHANGED V0.5 aggregate / uncertainty / paired functions
    run on AASC outcomes without claiming to be a V0.4 path set."""

    def __init__(self, outcomes, metadata):
        self.outcomes = list(outcomes)
        self.metadata = metadata


def adapter_metadata(manifest, deterministic):
    fin = manifest['financing']
    return dict(horizon_years=manifest['baseline']['horizon_years'],
                opening_exposure=dict(
                    borrower=sum(f['opening_principal'] for f in fin['facilities']),
                    lender=sum(f['opening_principal'] * f['lender_share']
                               for f in fin['facilities'])),
                original_facility_maturities={f['id']: f['maturity_year']
                                              for f in fin['facilities']},
                deterministic_sample=deterministic,
                path_set=dict(seed=manifest['source_run']['seed']))


def _qs(vals):
    if not vals:
        return undefined('no_values')
    s = sorted(vals)
    return value(dict(count=len(s), mean=math.fsum(s) / len(s), p5=quantile(s, 0.05),
                      median=quantile(s, 0.5), p95=quantile(s, 0.95), min=s[0], max=s[-1]))


def credit_outputs(outcomes, rows_by_path, manifest, deterministic):
    s = manifest['settings']['risk']
    A = _Adapter(outcomes, adapter_metadata(manifest, deterministic))
    g = aggregate(A)
    u = uncertainty(A, g, s)
    z = z_value(s['confidence'])
    n = len(outcomes)
    H = manifest['baseline']['horizon_years']
    D = [o for o in outcomes if o.defaulted]
    lgd = [o.claim_loss / o.borrower_ead for o in D if o.borrower_ead > 0]
    llgd = [o.lender_claim_loss / o.lender_ead for o in D if o.lender_ead > 0]
    liq_any = sum(1 for rows in rows_by_path if any(r['status'] == 'liquidity_warning'
                                                     for r in rows))
    liq_year = [sum(1 for rows in rows_by_path for r in rows
                    if r['year'] == t and r['status'] == 'liquidity_warning')
                for t in range(1, H + 1)]
    draws_any = sum(1 for rows in rows_by_path if any(r['revolver_draw'] > 0 for r in rows))
    traj = {}
    for k in TRAJECTORY_KEYS:
        per = []
        for t in range(1, H + 1):
            vals, undef = [], 0
            for rows in rows_by_path:
                if len(rows) >= t:
                    v = _row(rows[t - 1], k)
                    if v is None:
                        undef += 1
                    else:
                        vals.append(v)
            per.append(dict(year=t, reached=sum(1 for rows in rows_by_path if len(rows) >= t),
                            undefined=undef, stats=_qs(vals)))
        traj[k] = per
    from ...risk.uncertainty import frequency
    return dict(
        label=manifest['label'],
        default_definition=manifest['baseline']['accounting']['default_definition'],
        denominators=dict(paths=n, horizon_years=H,
                          note='unconditional statistics divide by all N paths; conditional '
                               'statistics name their conditioning set and count'),
        unconditional=dict(
            cumulative_pd=g['borrower']['cumulative_default_frequency'],
            default_frequency_by_year=g['borrower']['annual_default_frequency'],
            default_count_by_year=g['borrower']['annual_default_count'],
            horizon_default_frequency=g['borrower']['horizon_default_frequency'],
            borrower_expected_loss=g['borrower']['expected_loss'],
            borrower_expected_loss_pct_opening=g['borrower']['expected_loss_pct_of_opening_exposure'],
            lender_expected_loss=g['lender']['expected_loss'],
            lender_expected_loss_pct_opening=g['lender']['expected_loss_pct_of_opening_exposure'],
            liquidity_warning_any_year=frequency(liq_any, n, z, deterministic,
                                                 s['rare_event_threshold']),
            liquidity_warning_by_year=[k / n for k in liq_year],
            revolver_draw_any_year=draws_any / n,
            el_note='EL = sum of path losses / N (path level, not a product of averages); '
                    'EL = PD x conditional EAD x exposure-weighted LGD is checked by the V0.5 '
                    'aggregate'),
        conditional=dict(
            hazard_by_year=g['borrower']['conditional_annual_default_rate'],
            on_default=dict(count=len(D),
                            borrower_ead=_qs([o.borrower_ead for o in D]),
                            lender_ead=_qs([o.lender_ead for o in D]),
                            borrower_lgd=_qs(lgd), lender_lgd=_qs(llgd),
                            borrower_recovery_rate=g['borrower']['recovery_rate_distribution'],
                            lender_recovery_rate=g['lender']['recovery_rate_distribution'],
                            default_year=_qs([o.default_year for o in D]),
                            note='conditional on borrower default within the horizon; recovery '
                                 'is received in the default year (timing = default year)'),
            trajectories=traj,
            trajectory_note='per year, over paths that REACHED that year (paths stop at '
                            'default): conditional on survival to the start of the year; '
                            'leverage and coverage undefined when the denominator is <= 0'),
        zero_default_note=('zero observed defaults is not proof of zero risk: see the interval '
                           'upper bound' if not D else None),
        v05_aggregate=g, uncertainty=u)


def evaluate(run, ledger, baseline, contract_version, settings,
             acknowledge_unexecuted_covenants=False, progress=None):
    """Evaluate every path of an approved, current AASC run under one contract. Returns an
    EvaluationRecord (credit_engine.aasc.contractual.record). Raises AascCreditError if any gate,
    the deterministic reconciliation, the same-path parity or the publication re-validation
    fails.

    Binding (AASC-IV-R02): after the manifest is built, ONLY the manifest's owned deep copies of
    the baseline, settings and executed financing are used (the caller's objects, which a
    progress callback could change, are never read again); at publication the run, the
    dependence approval, the current forecast snapshot, the contract version and the owned
    inputs are re-validated and any change refuses publication."""
    from ...contracts.adapter import forecast_contract
    from .record import build_record
    ack = acknowledge_unexecuted_covenants
    manifest, _ = evaluation_manifest(run, ledger, baseline, contract_version, settings, ack)
    B = copy.deepcopy(manifest['baseline'])
    fin = copy.deepcopy(manifest['financing'])
    H = B['horizon_years']
    snapshot = ledger.anchors.forecast.snapshot(B['forecast_version'])
    years, missing = operating_years(snapshot, 'base')
    if missing or years is None:
        raise AascCreditError(['independent route: snapshot base scenario incomplete'] +
                              list(missing or []))
    mapper = PathMapper(run, B)

    def canonical(doc, name):
        return forecast_contract(doc, name, contract_version, ack, False)[0]
    paths, validation, results = execute(manifest, B, fin, mapper.inputs, run.n, years[:H],
                                         canonical, progress)
    publication_problems(run, ledger, manifest, contract_version, ack, B, fin)
    return build_record(manifest, paths, validation, results)


def publication_problems(run, ledger, manifest, contract_version, ack, B, fin):
    """Fail closed if any authority or input changed while the paths were being evaluated."""
    from ...contracts.adapter import contract_to_financing
    from ...contracts.hashing import canonical_json, sha256
    from .baseline import baseline_fingerprint
    p = []
    try:
        J.require_current(run, ledger)
    except Exception as exc:                               # noqa: BLE001 - reported
        p.append(f'the AASC run stopped being executable during the evaluation: {exc}')
    cur = ledger.anchors.forecast.snapshot()
    if (cur.version, cur.fingerprint) != (B['forecast_version'], B['forecast_fingerprint']):
        p.append(f'the forecast changed during the evaluation (bound {B["forecast_version"]}, '
                 f'current {cur.version})')
    if baseline_fingerprint(B) != manifest['baseline_fingerprint']:
        p.append('the bound baseline changed during the evaluation')
    body = {k: v for k, v in manifest.items() if k != 'manifest_fingerprint'}
    if sha256(canonical_json(body)) != manifest['manifest_fingerprint']:
        p.append('the evaluation manifest changed during the evaluation')
    if contract_version.version_fingerprint != manifest['contract']['version_fingerprint']:
        p.append('the contract version changed during the evaluation')
    elif contract_to_financing(contract_version, B['horizon_years'], ack, False,
                               manifest['baseline_fingerprint']) != fin:
        p.append('the contract no longer executes to the recorded financing')
    if p:
        raise AascCreditError(['nothing is published'] + p)


def execute(manifest, B, fin, inputs_of, n, years, canonical, progress=None):
    """Deterministic core shared by evaluate and by restore_record's replay: (paths, validation,
    results) as a pure function of the manifest, the owned baseline / financing, the mapped
    inputs of every path, the independent base scenario and the canonical entry point."""
    from ...contracts.hashing import canonical_json, sha256
    H = B['horizon_years']
    s = manifest['settings']
    company = company_from_block(B['company'])
    structure = build_financing(fin, H)
    recon = deterministic_reconciliation(B, years, fin, company, structure, canonical)
    if not recon['passed']:
        raise AascCreditError(['deterministic reconciliation failed; nothing is published']
                              + recon['problems'][:20])
    stochastic = manifest['mapping']['stochastic']
    audit_k = None if s['parity_audit'] == 'all' else s['parity_audit']
    paths, outcomes, rows_by_path, ledgers, refused, fps = [], [], [], [], [], []
    parity_ok = 0
    for k in range(n):
        pid = path_id(k)
        ops = inputs_of(k)
        fp = sha256(canonical_json(ops))
        fps.append(fp)
        result, errs = run_operating(B, ops, company, structure)
        entry = dict(path_id=pid, run_path_index=k, inputs_fingerprint=fp,
                     stochastic_inputs={d: ops[d] for d in stochastic})
        if errs:
            entry.update(status='refused', reason='; '.join(errs))
            refused.append(entry)
            paths.append(entry)
            if progress:
                progress(k + 1, n)
            continue
        problems = [f'engine reconciliation: {x}' for x in
                    reconciliation_errors(result, company, structure)]
        problems += echo_problems(result, ops, B)
        if problems:
            raise AascCreditError([f'{pid}: internal consistency failure'] + problems[:10])
        outcome = extract_outcome(pid, result, H)
        if audit_k is None or parity_ok < audit_k:
            if not _parity(canonical, B, ops, fin, result, outcome, pid, H):
                raise AascCreditError(f'{pid}: same-path parity with the canonical entry point '
                                      'failed; nothing is published')
            parity_ok += 1
        led = lender_ledger(result, outcome, H, s['terminal_claims'])
        entry.update(status='evaluated', outcome=outcome_record(outcome),
                     lender=dict(flows=led['flows'], components=led['components'],
                                 resolved=led['resolved'], irr=led['irr'],
                                 gross_multiple=led['gross_multiple'],
                                 noise_zeroed=led['noise_zeroed'],
                                 terminal_claim_outstanding=led['terminal_claim_outstanding'],
                                 facilities={f: dict(lender_share=v['lender_share'],
                                                     cohort=v['cohort'],
                                                     created_year=v['created_year'],
                                                     facility_total_flows=[
                                                         math.fsum(v['total'][c][t] for c in
                                                                   CASH_COMPONENTS)
                                                         for t in range(H + 1)],
                                                     flows=[math.fsum(v['lender'][c][t] for c in
                                                                      CASH_COMPONENTS)
                                                            for t in range(H + 1)])
                                             for f, v in led['facilities'].items()}),
                     years=[{k2: r[k2] for k2 in ('year', 'status', 'revenue', 'ebitda', 'debt',
                                                   'cash', 'cfads')} for r in result.rows])
        paths.append(entry)
        outcomes.append(outcome)
        rows_by_path.append(result.rows)
        ledgers.append(led)
        if progress:
            progress(k + 1, n)
    deterministic = not stochastic
    m_eval = n - len(refused)
    validation = dict(
        deterministic_reconciliation=recon,
        same_path_parity=dict(
            audited_paths=parity_ok, identical=parity_ok, evaluated_paths=m_eval,
            refused_paths_not_executed=len(refused),
            all_evaluated_paths=parity_ok == m_eval,
            coverage=(f'all {m_eval} evaluated paths' if parity_ok == m_eval else
                      f'first {parity_ok} of {m_eval} evaluated paths (parity_audit reduced '
                      'explicitly; the other evaluated paths were NOT parity-audited)')
            + (f'; {len(refused)} refused path(s) were not executed and are not audited'
               if refused else ''),
            method='bit-identical rows, facility rows and outcome versus the canonical entry '
                   'point (forecast_contract at evaluation; the public forecast with the '
                   'recorded financing on replay)'),
        engine_reconciliation='credit_engine.reconciliation.reconciliation_errors empty on every '
                              'evaluated path',
        input_echo='engine operating lines equal hand-computed identities of the mapped AASC '
                   'inputs on every evaluated path (no rescaling, recentring or extra shock)',
        lender_ledger_identities='lender = share x facility per component and period; recovery '
                                 'and per-year lender totals equal the engine; principal '
                                 'roll-forward; initial funding = lender opening exposure',
        mapped_path_set_fingerprint=sha256(canonical_json(fps)))
    if refused:
        results = dict(status='refused_paths',
                       reason=f'{len(refused)} of {n} paths were refused by the canonical '
                              'engine domain validation; population credit and return outputs '
                              'are not computed on a reduced population',
                       refused_paths=[dict(path_id=e['path_id'], reason=e['reason'])
                                      for e in refused])
    else:
        z = z_value(s['risk']['confidence'])
        results = dict(status='complete',
                       credit=credit_outputs(outcomes, rows_by_path, manifest, deterministic),
                       returns=return_summary(ledgers, s, z, deterministic))
    results['refused_outputs'] = dict(REFUSED_OUTPUTS)
    results['scope'] = dict(evaluation_scope=manifest['contract']['evaluation_scope'],
                            limitations=manifest['contract']['scope_limitations'])
    return paths, validation, results


__all__ = ['evaluate', 'execute', 'publication_problems', 'deterministic_reconciliation', 'echo_problems', 'run_operating',
           'credit_outputs', 'adapter_metadata', 'MODEL_VERSION', 'MAPPING']
