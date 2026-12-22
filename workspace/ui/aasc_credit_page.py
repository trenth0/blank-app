"""Opt-in AASC contractual evaluation tab (Tranche IV, AASC-08; minimal analyst workflow).

Distinct from the legacy stochastic workflow (the Simulation pages, V0.4 path sets): this tab
evaluates the paths of an approved, CURRENT AASC joint run through the canonical contractual
engine via credit_engine.aasc.contractual. Steps: 1 select a current approved run; 2 inspect the
mapping; 3 see excluded drivers and baseline problems; 4 select and review the contract; 5 review
the complete financial baseline; 6 run; 7 credit outputs; 8 lender cash flows and returns;
9 compare two structures on identical paths. Records export as JSON; a restored record is
shown as HISTORICAL. Synthetic data only; model-implied results.
"""
import copy
import json
from pathlib import Path

import pandas as pd
import streamlit as st

from credit_engine.aasc.contractual import (AascCreditError, baseline_from_assumptions,
                                       baseline_problems, mapping_table, restore_record)
from credit_engine.aasc.contractual.compare import compare_records
from credit_engine.aasc.contractual.evaluate import evaluate
from credit_engine.contracts.adapter import financing_to_contract

ROOT = Path(__file__).resolve().parents[2]
NOTICE = ('OPT-IN AASC CONTRACTUAL EVALUATION (Tranche IV). Model-implied results for a SYNTHETIC '
          'borrower: AASC operating paths through the canonical contractual engine. Not '
          'calibrated probabilities of default, ratings, forecasts or investment advice. The '
          'default production workflow and the legacy stochastic (V0.4 path set) workflow are '
          'unchanged.')
STRUCTURES = {
    'Shipped synthetic financing (assumptions.json)': ('assumptions.json', 'financing'),
    'Synthetic unitranche (examples/financing_unitranche.json)':
        ('examples/financing_unitranche.json', 'financing'),
}


def _k(name):
    return f'aasc_t4_{name}'


def _problems(e):
    for p in getattr(e, 'problems', [str(e)]):
        st.error(p)


def _assumptions():
    return json.loads((ROOT / 'assumptions.json').read_text())


def _financing(label):
    path, key = STRUCTURES[label]
    return json.loads((ROOT / path).read_text())[key]


def _contract(label, H):
    return financing_to_contract(copy.deepcopy(_financing(label)), 'AASC-' + label.split(' ')[1], H)


def _pct(x):
    return None if x is None else f'{100 * x:.2f}%'


def credit_tab(s, a):
    if a.ledger is None:
        st.info('Load or import a forecast, approve marginals and generate an approved joint run '
                'first (Joint dependence preview tab).')
        return
    st.warning(NOTICE)
    runs = [r for r in a.runs if r.record['kind'] == 'approved']
    st.subheader('1. Approved AASC run')
    rows = [dict(run_id=r.run_id[:16], paths=r.n, drivers=', '.join(r.drivers),
                 periods=str(r.periods), status=a.run_status(r)['status'].upper())
            for r in runs]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    current = [r for r in runs if a.run_status(r)['status'] == 'current']
    if not current:
        st.info('No CURRENT approved run: historical, stale, illustrative and independence runs '
                'never enter the contractual engine. Generate an approved run first.')
        _restore_section()
        return
    ids = [r.run_id for r in current]
    pick = st.selectbox('Current approved run', ids, format_func=lambda x: x[:16],
                        key=_k('run'))
    run = current[ids.index(pick)]

    st.subheader('2. Mapping (AASC-MAP-1, identity)')
    mt = mapping_table()
    st.dataframe(pd.DataFrame([dict(driver=m['aasc_id'], engine_input=m['engine_input'],
                                    units=m['units'], conversion=m['conversion'],
                                    domain=m['domain'],
                                    on_this_run=('stochastic' if m['aasc_id'] in run.drivers else
                                                 'deterministic (fixed)' if m['aasc_id'] in
                                                 run.fixed_drivers else
                                                 'unselected: snapshot base value'))
                               for m in mt['mapped']]), hide_index=True)
    st.caption('Revenue and EBITDA levels are computed by the engine: '
               + mt['derived_by_engine']['revenue'] + '; ' + mt['derived_by_engine']['ebitda'])

    st.subheader('3. Excluded drivers and baseline problems')
    st.dataframe(pd.DataFrame(mt['excluded']), hide_index=True)
    scen = st.selectbox('Non-operating inputs (opening balances, refinancing market, recovery) '
                        'from production scenario', ['base', 'downside', 'severe'],
                        key=_k('scen'))
    snap = a.anchors.forecast.snapshot(run.record['forecast_version'])
    try:
        b = baseline_from_assumptions(_assumptions(), scen, snap, horizon=len(run.periods))
    except AascCreditError as e:
        _problems(e)
        return
    probs = baseline_problems(b, snap)
    cur = a.anchors.forecast.snapshot()
    if cur.version != snap.version:
        probs.append(f'the forecast has changed since this run (run on version {snap.version}, '
                     f'current {cur.version}): the run and the complete financial baseline must '
                     'share the CURRENT snapshot (strict policy). Approve and generate a new run.')
    if probs:
        for p in probs:
            st.error(p)
    else:
        st.success('Baseline complete and bound to forecast version '
                   f'{b["forecast_version"]} (strict same-snapshot policy).')

    st.subheader('4. Contract')
    label = st.selectbox('Structure', list(STRUCTURES), key=_k('contract'))
    H = b['horizon_years']
    try:
        cv = _contract(label, H)
    except Exception as e:                       # noqa: BLE001 - shown to the analyst
        _problems(e)
        return
    fin = _financing(label)
    st.dataframe(pd.DataFrame([dict(id=f['id'], type=f['type'], opening=f['opening_principal'],
                                    spread=f['cash_spread'], floor=f.get('rate_floor', 0.0),
                                    pik=f.get('pik_rate', 0.0), maturity=f['maturity_year'],
                                    lender_share=f['lender_share'])
                               for f in fin['facilities']]), hide_index=True)

    st.subheader('5. Financial baseline')
    with st.expander('Complete baseline (operating inputs from the forecast snapshot; '
                     'non-operating blocks from the selected production scenario)'):
        st.json(b)

    st.subheader('6. Run the evaluation')
    term = st.radio('Treatment of claims still outstanding at the horizon (required, no default)',
                    ['unresolved', 'book_value_at_horizon'], index=None, key=_k('terminal'))
    use_d = st.checkbox('Report NPV at an explicit discount rate', key=_k('use_d'))
    d = st.number_input('Discount rate (annual)', value=0.08, step=0.005, format='%.4f',
                        key=_k('d'), disabled=not use_d)
    use_h = st.checkbox('Report probabilities against an explicit hurdle rate', key=_k('use_h'))
    h = st.number_input('Hurdle rate (annual)', value=0.09, step=0.005, format='%.4f',
                        key=_k('h'), disabled=not use_h)
    settings = dict(terminal_claims=term, discount_rate=float(d) if use_d else None,
                    hurdle_rate=float(h) if use_h else None,
                    risk=dict(bootstrap_resamples=200))
    other = [x for x in STRUCTURES if x != label][0]
    c1, c2 = st.columns(2)
    go = c1.button('Run contractual evaluation', key=_k('go'),
                   disabled=term is None or bool(probs))
    go2 = c2.button(f'Compare with: {other} (same paths)', key=_k('go2'),
                    disabled=term is None or bool(probs))
    if go or go2:
        try:
            with st.spinner('Evaluating every path through the canonical engine...'):
                rec = evaluate(run, a.dependence, b, cv, settings)
                st.session_state[_k('rec')] = rec
                st.session_state[_k('cmp')] = None
                if go2:
                    rec2 = evaluate(run, a.dependence, b, _contract(other, H), settings)
                    st.session_state[_k('cmp')] = (rec2, compare_records(
                        rec, rec2, (label.split(' (')[0], other.split(' (')[0])))
        except AascCreditError as e:
            _problems(e)
    rec = st.session_state.get(_k('rec'))
    if rec is not None:
        stt = rec.status(run, a.dependence, b, cv)
        show_record(rec, stt)
        cmp_ = st.session_state.get(_k('cmp'))
        if cmp_:
            show_comparison(cmp_[1])
    _restore_section()


def show_record(rec, stt):
    if stt['status'] == 'current':
        st.success(f'CURRENT evaluation {rec.evaluation_id[:16]}')
    else:
        st.error('HISTORICAL evaluation: ' + ' | '.join(stt['reasons']))
    r = rec.results
    v = rec.validation
    st.caption(f'Deterministic reconciliation: {"passed" if v["deterministic_reconciliation"]["passed"] else "FAILED"}; '
               f'same-path parity: {v["same_path_parity"]["identical"]} / '
               f'{v["same_path_parity"]["audited_paths"]} paths identical; scope: '
               f'{r["scope"]["evaluation_scope"]}')
    if r['status'] != 'complete':
        st.error(r['reason'])
        st.dataframe(pd.DataFrame(r['refused_paths']), hide_index=True)
        return
    st.subheader('7. Credit outputs (model-implied, synthetic)')
    c = r['credit']
    u = c['unconditional']
    unc = c['uncertainty']
    rows = []
    for t, (cp, f, hz) in enumerate(zip(u['cumulative_pd'], u['default_frequency_by_year'],
                                        c['conditional']['hazard_by_year']), 1):
        iv = unc['borrower_cumulative_default_frequency'][t - 1]['interval']
        rows.append(dict(year=t, cumulative_pd=_pct(cp), default_frequency=_pct(f),
                         hazard_conditional=_pct(hz['value']),
                         cumulative_interval=(f'{_pct(iv["value"]["lower"])} - '
                                              f'{_pct(iv["value"]["upper"])}' if iv['value']
                                              else iv['reason']),
                         liquidity_warning=_pct(u['liquidity_warning_by_year'][t - 1])))
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.markdown(f'Borrower EL **{u["borrower_expected_loss"]:.3f}** USD m; lender EL '
                f'**{u["lender_expected_loss"]:.4f}** USD m '
                f'({_pct(u["lender_expected_loss_pct_opening"]["value"])} of opening exposure). '
                + u['el_note'])
    if c['zero_default_note']:
        st.info(c['zero_default_note'])
    od = c['conditional']['on_default']
    st.caption(f'Conditional on default ({od["count"]} paths): ' + od['note'])
    st.dataframe(pd.DataFrame([dict(measure=k, **(od[k]['value'] or {}))
                               for k in ('borrower_ead', 'lender_ead', 'borrower_lgd',
                                         'lender_lgd', 'default_year') if od[k]['value']]),
                 hide_index=True)
    st.subheader('8. Lender cash flows and returns')
    ret = r['returns']
    st.caption(ret['terminal_treatment']['text'])
    st.write(dict(status_counts=ret['status_counts'], irr_defined=ret['irr_defined_count'],
                  resolved=ret['resolved_path_count'], paths=ret['path_count']))
    if ret['irr']['value']:
        i = ret['irr']['value']
        st.markdown(f'IRR over {i["count"]} defined paths: mean **{_pct(i["mean"])}**, median '
                    f'**{_pct(i["median"])}**, P5 {_pct(i["p5"])}, P95 {_pct(i["p95"])}. '
                    + ret['irr_note'])
    if ret['irr_of_mean_cash_flows']['value']:
        st.markdown(f'IRR of the mean cash flows: '
                    f'{_pct(ret["irr_of_mean_cash_flows"]["value"]["irr"])} '
                    f'({ret["irr_of_mean_cash_flows"]["value"]["status"]}). '
                    + ret['mean_irr_vs_irr_of_mean_note'])
    if ret['npv']['value']:
        st.markdown(f'Expected NPV at {_pct(ret["npv"]["value"]["rate"])}: '
                    f'**{ret["npv"]["value"]["distribution"]["value"]["mean"]:.4f}** USD m')
    else:
        st.caption('NPV: ' + ret['npv']['reason'])
    if ret['hurdle']['value']:
        hv = ret['hurdle']['value']
        st.markdown(f'P(IRR < hurdle {_pct(hv["rate"])}): '
                    f'{_pct((hv["probability_irr_below"]["value"] or {}).get("estimate"))}; '
                    f'P(NPV at hurdle < 0): '
                    f'{_pct((hv["probability_npv_at_hurdle_negative"]["value"] or {}).get("estimate"))}')
    paths = rec.paths
    pid = st.selectbox('Inspect one path (trace to the AASC run path)',
                       [p['path_id'] for p in paths], key=_k('path'))
    t = rec.trace(pid)
    p = t['path']
    st.caption(f'Source run {t["source_run"]["run_id"][:16]}, path index '
               f'{t["source_run"]["run_path_index"]}; outcome: default year '
               f'{p["outcome"]["default_year"]}, IRR status {p["lender"]["irr"]["status"]}')
    comp = p['lender']['components']
    st.dataframe(pd.DataFrame({k: v for k, v in comp.items()}).rename_axis('period'))
    st.download_button('Download evaluation record (JSON)', rec.to_json(),
                       file_name=f'aasc_evaluation_{rec.evaluation_id[:12]}.json',
                       key=_k('dl'))
    with st.expander('Refused outputs and limitations'):
        st.json(r['refused_outputs'])


def show_comparison(c):
    st.subheader('9. Two structures on identical paths')
    st.caption(c['label'])
    rows = []
    for lvl in ('borrower', 'lender'):
        e = c['credit'][lvl]['expected_loss']
        rows.append(dict(measure=f'{lvl} expected loss', **{c['labels'][0]: e['baseline'],
                                                           c['labels'][1]: e['alternative'],
                                                           'delta': e['delta']}))
    bd = c['credit']['borrower']['default_frequency']
    rows.append(dict(measure='default frequency', **{c['labels'][0]: bd['baseline'],
                                                    c['labels'][1]: bd['alternative'],
                                                    'delta': bd['delta']}))
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    r = c['returns']
    st.write(dict(paths=r['paths'], resolved_on_both=r['resolved_on_both'],
                  irr_defined_on_both=r['irr_defined_on_both'],
                  delta_irr_mean=r['delta_irr'].get('estimate'),
                  delta_npv_mean=r['delta_npv'].get('estimate')))


def _restore_section():
    st.subheader('Restore an exported evaluation record (shown as HISTORICAL)')
    up = st.file_uploader('Evaluation record JSON', type=['json'], key=_k('up'))
    if up is not None:
        try:
            rec = restore_record(up.getvalue().decode('utf-8'))
            st.error(f'HISTORICAL record {rec.evaluation_id[:16]} (restored records never '
                     'become current; re-run the evaluation to obtain a current record). '
                     f'Results status: {rec.results["status"]}; source run '
                     f'{rec.manifest["source_run"]["run_id"][:16]}; contract '
                     f'{rec.manifest["contract"]["contract_id"]}.')
        except AascCreditError as e:
            _problems(e)
