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

from credit_engine.aasc.contractual import (AascCreditError, baseline_from_assumptions,
                                       baseline_problems, mapping_table, restore_record)
from credit_engine.aasc.contractual.compare import compare_records, comparison_status
from credit_engine.aasc.contractual.evaluate import evaluate
from credit_engine.contracts.adapter import financing_to_contract
from . import kit as st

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
    st.session_state['aasc_t5_ctx'] = None          # context shared with the dashboard tab
    if a.ledger is None:
        st.info('Load or import a forecast, approve marginals and generate an approved joint run '
                'first (Joint dependence preview tab).')
        return
    st.begin()
    st.disclosure(NOTICE, short=None)
    runs = [r for r in a.runs if r.record['kind'] == 'approved']
    st.subheader('1. Approved Run')
    rows = [dict(run_id=r.run_id[:16], paths=r.n, drivers=', '.join(r.drivers),
                 periods=str(r.periods), status=a.run_status(r)['status'].upper())
            for r in runs]
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
    current = [r for r in runs if a.run_status(r)['status'] == 'current']
    if not current:
        st.info('No CURRENT approved run: historical, stale, illustrative and independence runs '
                'never enter the contractual engine. Generate an approved run first.')
        _previous_as_historical('no current approved run: the source run of this result is no '
                                'longer current')
        _restore_section()
        return
    ids = [r.run_id for r in current]
    pick = st.selectbox('Current Approved Run', ids, format_func=lambda x: x[:16],
                        key=_k('run'))
    run = current[ids.index(pick)]

    st.subheader('2. Input Mapping')
    mt = mapping_table()
    with st.expander('Driver Mapping'):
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

    st.subheader('3. Baseline Checks')
    with st.expander('Drivers Not Used by the Engine'):
        st.dataframe(pd.DataFrame(mt['excluded']), hide_index=True)
    scen = st.selectbox('Scenario for Opening Balances, Refinancing and Recovery', ['base', 'downside', 'severe'],
                        key=_k('scen'), format_func=st.option)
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
        st.caption(f'✔ Baseline complete, on forecast version {b["forecast_version"]}.')

    st.subheader('4. Contract')
    label = st.selectbox('Structure', list(STRUCTURES), key=_k('contract'), format_func=st.option)
    H = b['horizon_years']
    try:
        cv = _contract(label, H)
    except Exception as e:                       # noqa: BLE001 - shown to the analyst
        _problems(e)
        return
    fin = _financing(label)
    st.dataframe(pd.DataFrame([dict(facility=f['id'], type=f['type'], opening=f['opening_principal'],
                                    spread=f['cash_spread'], floor=f.get('rate_floor', 0.0),
                                    pik=f.get('pik_rate', 0.0), oid=f.get('oid_pct', 0.0),
                                    upfront_fee=f.get('upfront_fee_pct', 0.0), maturity=f['maturity_year'],
                                    lender_share=f['lender_share'])
                               for f in fin['facilities']]), hide_index=True)

    st.subheader('5. Financial Baseline')
    with st.expander('Complete Baseline'):
        st.json(b)

    st.subheader('6. Run the Evaluation')
    term = st.radio('Loans Still Outstanding at the Horizon (Required)',
                    ['unresolved', 'book_value_at_horizon'], index=None, key=_k('terminal'),
                        format_func=st.option)
    use_d = st.checkbox('Report NPV', key=_k('use_d'))
    d = st.number_input('Discount Rate (Annual)', value=0.08, step=0.005, format='%.4f',
                        key=_k('d'), disabled=not use_d)
    use_h = st.checkbox('Report Hurdle Results', key=_k('use_h'))
    h = st.number_input('Hurdle Rate (Annual)', value=0.09, step=0.005, format='%.4f',
                        key=_k('h'), disabled=not use_h)
    settings = dict(terminal_claims=term, discount_rate=float(d) if use_d else None,
                    hurdle_rate=float(h) if use_h else None,
                    risk=dict(bootstrap_resamples=200))
    if not probs:
        st.session_state['aasc_t5_ctx'] = dict(run=run, b=b, cv=cv, label=label,
                                                settings=settings, H=H)
    other = [x for x in STRUCTURES if x != label][0]
    c1, c2 = st.columns(2)
    go = c1.button('Run Contractual Evaluation', key=_k('go'),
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
                    st.session_state[_k('cmp')] = dict(
                        rec2=rec2, other=other,
                        cmp=compare_records(rec, rec2, (label.split(' (')[0],
                                                        other.split(' (')[0])))
        except AascCreditError as e:
            _problems(e)
    rec = st.session_state.get(_k('rec'))
    if rec is not None:
        # status is bound to the run, baseline, contract AND the settings displayed now (R05)
        show_record(rec, rec.status(run, a.dependence, b, cv, settings))
        cm = st.session_state.get(_k('cmp'))
        if cm:
            show_comparison(cm['cmp'], comparison_status(
                cm['cmp'], rec, cm['rec2'], run, a.dependence, b, cv,
                _contract(cm['other'], H), settings))
    _restore_section()


def _previous_as_historical(reason):
    rec = st.session_state.get(_k('rec'))
    if rec is None:
        return
    show_record(rec, dict(status='historical', reasons=[reason]))
    cm = st.session_state.get(_k('cmp'))
    if cm:
        show_comparison(cm['cmp'], dict(status='historical', reasons=[reason]))


def _val(d):
    return d.get('value') if isinstance(d, dict) else None


def _why(d):
    return (d or {}).get('reason') or 'unavailable'


def _scope_label(d):
    return d.get('label', '') if isinstance(d, dict) else ''


def show_record(rec, stt, key_prefix=''):
    if stt['status'] == 'current':
        st.success(f'CURRENT evaluation {rec.evaluation_id[:12]}: matches the inputs selected now')
    else:
        st.error('HISTORICAL evaluation: ' + ' | '.join(stt['reasons']))
    r = rec.results
    v = rec.validation
    sp = v['same_path_parity']
    st.caption(f'Deterministic reconciliation: '
               f'{"passed" if v["deterministic_reconciliation"]["passed"] else "FAILED"}; '
               f'same-path parity: {sp["identical"]} paths identical, coverage: {sp["coverage"]}; '
               f'scope: {r["scope"]["evaluation_scope"]}')
    if r['status'] != 'complete':
        st.error(r['reason'])
        st.dataframe(pd.DataFrame(r['refused_paths']), hide_index=True)
        return
    st.subheader('7. Credit Results')
    c = r['credit']
    u = c['unconditional']
    unc = c['uncertainty']
    rows = []
    for t, (cp, f, hz) in enumerate(zip(u['cumulative_pd'], u['default_frequency_by_year'],
                                        c['conditional']['hazard_by_year']), 1):
        iv = unc['borrower_cumulative_default_frequency'][t - 1]['interval']
        rows.append(dict(year=t, cumulative_defaults=_pct(cp), defaults_in_year=_pct(f),
                         default_rate_of_survivors=_pct(hz['value']),
                         confidence_interval=(f'{_pct(iv["value"]["lower"])} - '
                                              f'{_pct(iv["value"]["upper"])}' if iv['value']
                                              else iv['reason']),
                         liquidity_warning=_pct(u['liquidity_warning_by_year'][t - 1])))
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.markdown(f'Borrower EL **${u["borrower_expected_loss"]:.2f}m**; lender EL '
                f'**${u["lender_expected_loss"]:.2f}m** '
                f'({_pct(u["lender_expected_loss_pct_opening"]["value"])} of opening exposure).')
    st.caption(u['el_note'])
    if c['zero_default_note']:
        # presentation note (AASC-VA-R05): the stored text is kept in the immutable record; the
        # note shown never cites an interval a deterministic sample does not have
        from credit_engine.aasc.contractual.analytics import zero_default_note
        st.info(zero_default_note(rec) or c['zero_default_note'])
    od = c['conditional']['on_default']
    st.caption(f'Conditional on default ({od["count"]} paths): ' + od['note'])
    st.dataframe(pd.DataFrame([dict(measure=k, **(od[k]['value'] or {}))
                               for k in ('borrower_ead', 'lender_ead', 'borrower_lgd',
                                         'lender_lgd', 'default_year') if od[k]['value']]),
                 hide_index=True)
    st.subheader('8. Lender Returns')
    ret = r['returns']
    st.caption(ret['terminal_treatment']['text'])
    pop = ret['population']
    msg = (f'Population: {pop["paths"]} paths; terminal claims resolved on {pop["resolved"]}; '
           f'IRR defined on {pop["irr_defined"]}. ' + pop['note'])
    if pop['conditional']:
        st.warning('CONDITIONAL return statistics: ' + msg + '. They are NOT unconditional '
                   'expected returns of the full population.')
    else:
        st.caption('UNCONDITIONAL return statistics (all paths): ' + msg)
    st.caption('IRR status counts: ' + ', '.join(f'{st.words(k)} {v:,}' for k, v in
                                                 ret['status_counts'].items())
               + '. complete_loss = funded with no receipt at all (gross components); no_position = '
               'nothing funded or received; no_net_inflow / no_net_outflow / no_root = the NETTED '
               'annual IRR has no root although gross receipts or funding exist (not a total '
               'loss). The netted IRR is not the gross receipts-to-horizon multiple.')
    zc = ret['irr_threshold_counts']['zero']
    st.caption(f'IRR vs 0: below {zc["below"]}, at (break-even) {zc["at"]}, above {zc["above"]}; '
               f'net cash below / at / above 0: {ret["net_cash_threshold_counts"]["below"]} / '
               f'{ret["net_cash_threshold_counts"]["at"]} / '
               f'{ret["net_cash_threshold_counts"]["above"]}. ' + ret['boundary_policy'])
    i = _val(ret['irr'])
    g = _val(ret['gross_multiple_receipts_to_horizon'])
    gm = _val(ret['gross_multiple_with_terminal_mark'])
    im = _val(ret['irr_of_mean_cash_flows'])
    nv = _val(ret['npv'])
    dist = _val(nv['distribution']) if nv else None
    figures, notes = [], []

    def add(name, value, basis, note=''):
        figures.append(dict(Measure=name, Result=value, Basis=basis))
        if note:
            notes.append(f'{name}: {note}')
    if i:
        basis = _scope_label(ret['irr'])
        add('Mean IRR', _pct(i['mean']), basis, ret['irr_note'])
        add('Median IRR', _pct(i['median']), basis)
        add('IRR, 5th to 95th Percentile', f'{_pct(i["p5"])} to {_pct(i["p95"])}', basis)
    else:
        st.caption(f'IRR statistics unavailable: {_why(ret["irr"])} '
                   f'({_scope_label(ret["irr"])})')
    if im:
        add('IRR of the Mean Cash Flows', _pct(im['irr']),
            _scope_label(ret['irr_of_mean_cash_flows']), ret['mean_irr_vs_irr_of_mean_note'])
    else:
        st.caption(f'IRR of the mean cash flows unavailable: {_why(ret["irr_of_mean_cash_flows"])}')
    if g:
        add('Cash Received / Cash Funded', f'{g["mean"]:.2f}x',
            _scope_label(ret['gross_multiple_receipts_to_horizon']),
            ret['gross_multiple_receipts_to_horizon']['note'])
    if gm:
        add('Including Value Still Owed', f'{gm["mean"]:.2f}x',
            _scope_label(ret['gross_multiple_with_terminal_mark']),
            'adds the terminal BOOK MARK (valuation convention, not a repayment)')
    if dist:
        add(f'Expected NPV at {_pct(nv["rate"])}', st.usd(dist['mean']), nv['label'])
    else:
        st.caption(f'NPV unavailable: {_why(ret["npv"])}')
    if figures:
        st.dataframe(pd.DataFrame(figures), hide_index=True)
        st.caption('. '.join(notes))
    hv = _val(ret['hurdle'])
    if hv:
        pi, pn = _val(hv['probability_irr_below']), _val(hv['probability_npv_at_hurdle_negative'])
        st.markdown(f'P(IRR < hurdle {_pct(hv["rate"])}): '
                    + (f'{_pct(pi["estimate"])} ({_scope_label(hv["probability_irr_below"])})'
                       if pi else f'unavailable: {_why(hv["probability_irr_below"])}')
                    + '; P(NPV at hurdle < 0): '
                    + (f'{_pct(pn["estimate"])} '
                       f'({_scope_label(hv["probability_npv_at_hurdle_negative"])})'
                       if pn else f'unavailable: {_why(hv["probability_npv_at_hurdle_negative"])}'))
    else:
        st.caption(f'Hurdle statistics: {_why(ret["hurdle"])}')
    paths = rec.paths
    pid = st.selectbox('Inspect One Path',
                       [p['path_id'] for p in paths], key=_k(key_prefix + 'path'),
                           format_func=st.option)
    t = rec.trace(pid)
    p = t['path']
    st.caption(f'Source run {t["source_run"]["run_id"][:16]}, path index '
               f'{t["source_run"]["run_path_index"]}; outcome: default year '
               f'{p["outcome"]["default_year"]}, IRR status {p["lender"]["irr"]["status"]}')
    comp = p['lender']['components']
    st.dataframe(pd.DataFrame({k: v for k, v in comp.items()}).rename_axis('period')
                 .reset_index(), hide_index=True)
    text = rec.to_json()
    st.download_button('Download Evaluation Record (JSON)', text,
                       file_name=f'aasc_evaluation_{rec.evaluation_id[:12]}.json',
                       key=_k(key_prefix + 'dl'))
    from workspace.aasc_state import UPLOAD_LIMIT_BYTES, _mib
    size = len(text.encode('utf-8'))
    (st.warning if size > UPLOAD_LIMIT_BYTES else st.caption)(
        f'Record file {_mib(size)}; the app upload limit is {_mib(UPLOAD_LIMIT_BYTES)}'
        + (': this record is too large to be re-uploaded through the app (the download is kept '
           'as an archive; evaluate with fewer paths for a restorable record).'
           if size > UPLOAD_LIMIT_BYTES else '.'))
    with st.expander('Refused Outputs and Limitations'):
        st.json(r['refused_outputs'])


def show_comparison(c, cst):
    st.subheader('9. Structure Comparison')
    if cst['status'] == 'current':
        st.success('CURRENT comparison ' + ' vs '.join(x[:12] for x in c['evaluation_ids']))
    else:
        st.error('HISTORICAL comparison: ' + ' | '.join(cst['reasons']))
    st.caption(c['label'] + ' Authority: ' + c['authority']['text'])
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
    st.caption(f'Lender-return deltas over {r["paths"]} paths: resolved on both '
               f'{r["resolved_on_both"]}, IRR defined on both {r["irr_defined_on_both"]} '
               '(CONDITIONAL when below the path count).')
    for key, what in (('delta_irr', 'Change in IRR'), ('delta_npv', 'Change in NPV')):
        d = r[key]
        if d.get('estimate') is not None:
            st.markdown(f'{what}: mean '
                        + (f'{100 * d["estimate"]:+.2f} pp' if key == 'delta_irr'
                           else f'{d["estimate"]:+.2f} USD m')
                        + f' over {d.get("denominator"):,} paths'
                        + (' (CONDITIONAL)' if d.get('conditional') else ''))
        else:
            st.caption(f'{what} unavailable: {d.get("reason") or "unavailable"}')
    if r.get('alternative_irr_order_counts'):
        oc = r['alternative_irr_order_counts']
        st.caption(f'Alternative IRR higher / equal / lower on {oc["higher"]} / {oc["equal"]} / '
                   f'{oc["lower"]} paths (equal under the boundary policy).')


def _restore_section():
    st.subheader('Restore a Saved Evaluation')
    up = st.file_uploader('Evaluation Record JSON', type=['json'], key=_k('up'))
    if up is not None:
        try:
            with st.spinner('Validating and replaying the record through the canonical '
                            'engine...'):
                rec = restore_record(up.getvalue().decode('utf-8'))
            st.error(f'HISTORICAL record {rec.evaluation_id[:16]} (restored records never '
                     'become current; re-run the evaluation to obtain a current record). '
                     f'Results status: {rec.results["status"]}; source run '
                     f'{rec.manifest["source_run"]["run_id"][:16]}; contract '
                     f'{rec.manifest["contract"]["contract_id"]}. Validated by replaying its '
                     'recorded inputs through the canonical engine.')
            with st.container():
                show_record(rec, dict(status='historical', reasons=[
                    'restored record (validated replay of recorded inputs; not current)']),
                    key_prefix='restored_')
        except AascCreditError as e:
            _problems(e)
