"""Opt-in AASC underwriting dashboard (Tranche V-A).

Read-only analyst views over contractual evaluation records (credit_engine.aasc.contractual):
1 integrated workflow (forecast, marginal distributions, correlation matrix, persistence,
operating scenarios, contract, lender economics); 2 path inspection (full canonical replay of
one path); 3 credit risk (default frequency with Wilson intervals, EAD / LGD on the default set,
EL); 4 lender economics (IRR, NPV, multiples, hurdle achievement); 5 term-sheet editor with a
same-path comparison; 6 financing-only Shapley waterfall; 7 saved evaluations (workspace
package, CURRENT / HISTORICAL); 8 population-level comparison with the legacy stochastic (V0.4)
pathway. Every chart has a text alternative (data table) and names its population.
Synthetic data only; model-implied results; nothing here changes a calculation.
"""
import json
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

from credit_engine.aasc.contractual import AascCreditError, attribute_structures
from credit_engine.aasc.contractual.analytics import (SYNTHETIC, credit_chart_data, hurdle_curve,
                                                      inspect_path, return_chart_data, waterfall)
from credit_engine.aasc.contractual.compare import compare_records, comparison_status
from credit_engine.aasc.contractual.evaluate import evaluate
from credit_engine.aasc.contractual.legacy import legacy_comparison
from credit_engine.aasc.contractual.terms import EDITABLE_FIELDS, edit_contract, edit_groups
from workspace.aasc_state import AascError

from .aasc_credit_page import show_comparison

ROOT = Path(__file__).resolve().parents[2]
NOTICE = ('UNDERWRITING DASHBOARD (opt-in, Tranche V-A): analyst views of contractual '
          'evaluations of a SYNTHETIC borrower. Simulated frequencies and model-implied returns '
          'under stated assumptions: not calibrated probabilities of default, ratings, forecasts '
          'or investment advice. Nothing here changes a calculation.')
YEAR = alt.X('year:O', axis=alt.Axis(labelAngle=0))
HURDLE_GRID = [round(0.01 * i, 2) for i in range(0, 21)]
WATERFALL_LABELS = dict(lender_expected_loss='Lender expected loss (USD m)',
                        borrower_expected_loss='Borrower expected loss (USD m)',
                        lender_expected_npv='Lender expected NPV (USD m)')


def _k(name):
    return f'aasc_t5_{name}'


def _problems(e):
    for p in getattr(e, 'problems', [str(e)]):
        st.error(p)


def _pct(x):
    return 'n/a' if x is None else f'{100 * x:.2f}%'


def _chart(chart, table, alt_text):
    """A chart plus its text alternative: a caption summarising it and the data table.
    Streamlit fits the WHOLE chart (title and axes included) into the stated height, so heights
    here leave room for them and axis titles stay short."""
    st.altair_chart(chart.properties(description=alt_text), width='stretch')
    st.caption('Chart description: ' + alt_text)
    with st.expander('Data table (text alternative)'):
        st.dataframe(table, hide_index=True)


def _cached(rec, what, fn):
    cache = st.session_state.setdefault(_k('cache'), {})
    key = (rec.evaluation_id, what)
    if key not in cache:
        if len(cache) > 64:
            cache.clear()
        cache[key] = fn()
    return cache[key]


def _status(rec, ctx, a):
    if ctx is None:
        reasons = (['restored record: validated by full replay of its recorded inputs; restoring '
                    'never makes a record current'] if rec.origin == 'restored' else [])
        return dict(status='historical', reasons=reasons + [
            'no current approved run and baseline are selected in the Contractual evaluation '
            'tab'])
    return rec.status(ctx['run'], a.dependence, ctx['b'], ctx['cv'], ctx['settings'])


def _badge(stt):
    if stt['status'] == 'current':
        st.success('CURRENT: issued by evaluate() in this session for the selected run, '
                   'baseline, contract and displayed settings.')
    else:
        st.error('HISTORICAL: ' + ' | '.join(stt['reasons']))


def dashboard_tab(s, a):
    st.markdown('## Underwriting dashboard')       # h2 under the page h1 (heading order)
    st.warning(NOTICE)
    ctx = st.session_state.get(_k('ctx'))
    latest = st.session_state.get('aasc_t4_rec')
    saved = list(a.evaluations)
    options = (['latest'] if latest is not None else []) + [r.evaluation_id for r in saved]
    if not options:
        st.info('Run a contractual evaluation in the "Contractual evaluation (opt-in)" tab, or '
                'restore a workspace package with saved evaluations, to populate the dashboard.')
        return
    names = {r.evaluation_id: f'saved {r.evaluation_id[:12]} '
                              f'({r.manifest["contract"]["contract_id"]}, {r.origin})'
             for r in saved}
    names['latest'] = 'latest evaluation (Contractual evaluation tab)'
    pick = st.selectbox('Evaluation shown', options, format_func=names.get, key=_k('view'))
    rec = latest if pick == 'latest' else next(r for r in saved if r.evaluation_id == pick)
    stt = _status(rec, ctx, a)
    _badge(stt)
    if rec.results['status'] != 'complete':
        st.error('The evaluation is not complete: ' + rec.results.get('reason', ''))
        return
    _workflow(rec, ctx, a)
    _paths(rec)
    _credit(rec)
    _returns(rec)
    _editor(rec, stt, ctx, a)
    _attribution(stt, ctx, a)
    _saved(rec, ctx, a)
    _legacy(rec, stt, ctx)


# ------------------------------------------------------------------ 1 workflow
def _workflow(rec, ctx, a):
    st.subheader('1. Integrated workflow')
    m = rec.manifest
    src = m['source_run']
    steps = [('Analyst forecast', f'version {m["baseline"]["forecast_version"]} '
                                  f'(`{m["baseline"]["forecast_fingerprint"][:12]}`)'),
             ('Probability distributions', f'{len(src["marginal_calibrations"])} approved '
                                           'marginal calibration(s)'),
             ('Correlation matrix', f'dependence `{src["dependence_spec_fingerprint"][:12]}`'),
             ('Temporal persistence', 'common stationary AR(1)'),
             ('Operating scenarios', f'{src["n_paths"]} joint paths, seed {src["seed"]}'),
             ('Contractual evaluation', f'{m["contract"]["contract_id"]} '
                                        f'v{m["contract"]["contract_version"]} '
                                        f'({m["contract"]["evaluation_scope"]})'),
             ('Lender economics', f'terminal treatment {m["settings"]["terminal_claims"]}')]
    st.dataframe(pd.DataFrame([dict(step=f'{i}. {n}', basis=b)
                               for i, (n, b) in enumerate(steps, 1)]), hide_index=True)
    run = ctx['run'] if ctx and ctx['run'].run_id == src['run_id'] else None
    if run is None:
        run = next((r for r in a.runs if r.run_id == src['run_id']), None)
    if run is not None:
        rr = run.record
        st.markdown('**Correlation matrix** (latent Gaussian; contemporaneous)')
        order = rr['driver_order']
        mat = rr['matrix']
        cells = pd.DataFrame([dict(row=order[i], column=order[j], correlation=mat[i][j])
                              for i in range(len(order)) for j in range(len(order))])
        heat = alt.Chart(cells).mark_rect().encode(
            x=alt.X('column:N', title=None), y=alt.Y('row:N', title=None),
            color=alt.Color('correlation:Q', scale=alt.Scale(domain=[-1, 1], scheme='blueorange')),
            tooltip=['row', 'column', alt.Tooltip('correlation:Q', format='.3f')]
        ).properties(title='Latent correlation matrix', height=280)
        _chart(heat, cells, f'{len(order)} x {len(order)} latent correlation matrix of '
                            + ', '.join(order))
        per = rr['persistence']
        phi = per.get('phi') if isinstance(per, dict) else per
        why = per.get('rationale', '') if isinstance(per, dict) else ''
        st.markdown(f'**Temporal persistence**: phi = {phi} (common stationary AR(1); '
                    f'corr(Z_i,t, Z_j,s) = R_ij phi^|t-s|). Rationale: {why}')
    else:
        st.caption('Correlation matrix and persistence: the source run is not in memory (a '
                   'restored evaluation keeps only fingerprints).')
    st.markdown('**Operating scenarios** (stochastic drivers, P5 / median / P95 across paths, '
                'with the deterministic base forecast)')
    df = _cached(rec, 'fan', lambda: _fan(rec))
    if df.empty:
        st.caption('No stochastic driver: deterministic evaluation.')
        return
    for drv, g in df.groupby('driver'):
        band = alt.Chart(g).mark_area(opacity=0.3).encode(
            x=YEAR, y=alt.Y('p5:Q', title=drv), y2='p95:Q')
        line = alt.Chart(g).mark_line(point=True).encode(x=YEAR, y='median:Q')
        base = alt.Chart(g).mark_line(strokeDash=[4, 3], color='gray').encode(x=YEAR,
                                                                              y='base:Q')
        _chart(alt.layer(band, line, base).properties(title=f'{drv}: path distribution',
                                                       height=260), g,
               f'{drv} by year: shaded P5 to P95 across {rec.manifest["source_run"]["n_paths"]} '
               'paths, solid median, dashed deterministic base')


def _fan(rec):
    from credit_engine.risk.aggregate import quantile
    m = rec.manifest
    H = m['baseline']['horizon_years']
    rows = []
    paths = rec.paths
    for d in m['mapping']['stochastic']:
        for t in range(H):
            v = sorted(p['stochastic_inputs'][d][t] for p in paths)
            rows.append(dict(driver=d, year=t + 1, p5=quantile(v, 0.05), median=quantile(v, 0.5),
                             p95=quantile(v, 0.95), base=m['baseline']['operating'][d][t]))
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 2 paths
def _paths(rec):
    st.subheader('2. Path inspection')
    paths = rec.paths
    filt = st.radio('Show paths', ['all', 'defaulted', 'not defaulted'], horizontal=True,
                    key=_k('path_filter'))
    ids = [p['path_id'] for p in paths
           if filt == 'all' or (p.get('outcome') and
                                (p['outcome']['default_year'] is not None) == (filt == 'defaulted'))]
    if not ids:
        st.info('No path in this group.')
        return
    pid = st.selectbox('Path', ids, key=_k('path'))
    try:
        got = _cached(rec, ('path', pid), lambda: inspect_path(rec, pid))
    except AascCreditError as e:
        _problems(e)
        return
    o = got['outcome']
    st.caption(f'{pid} (run path index {got["run_path_index"]}): replay verified = '
               f'{got["verified"]}; authority {got["authority"].upper()}. '
               + got.get('verification', ''))
    if o is None:
        st.error(f'Refused path: {got.get("reason")}')
        return
    st.markdown(f'Default year: **{o["default_year"]}** ({o["default_type"]}); borrower EAD '
                f'{o["borrower_ead"]:.3f}, recovery {o["recovery_value"]:.3f}, claim loss '
                f'{o["claim_loss"]:.3f} USD m; lender IRR status **{got["lender"]["irr"]["status"]}**'
                + (f' ({_pct(got["lender"]["irr"]["irr"])})'
                   if got['lender']['irr']['irr'] is not None else '')
                + f'; terminal claim resolved: {got["lender"]["resolved"]}.')
    y = pd.DataFrame(got['years'])
    long = y.melt(id_vars=['year'], value_vars=['revenue', 'ebitda', 'cash', 'debt',
                                                'available_liquidity'])
    _chart(alt.Chart(long).mark_line(point=True).encode(
        x=YEAR, y=alt.Y('value:Q', title='USD m'), color='variable:N',
        tooltip=['year', 'variable', alt.Tooltip('value:Q', format='.3f')]).properties(
        title=f'{pid}: operating performance, liquidity and debt', height=320),
        long, f'{pid}: revenue, EBITDA, cash, debt and available liquidity by year until '
              'default or the horizon')
    cols = [c for c in ('year', 'status', 'revenue', 'ebitda', 'cfads', 'cash',
                        'available_liquidity', 'revolver_draw', 'debt', 'gross_leverage',
                        'net_leverage', 'interest_coverage', 'cash_interest', 'pik_interest',
                        'commitment_fees', 'amortization_paid', 'debt_service',
                        'refinanced_principal', 'replacement_funding', 'maturity_unpaid',
                        'exposure_at_default', 'recovery_value', 'claim_loss') if c in y]
    st.dataframe(y[cols], hide_index=True)
    fl = got['lender']['flows']
    comp = pd.DataFrame(got['lender']['components'])
    comp.insert(0, 'period', range(len(fl)))
    comp['net_flow'] = fl
    st.markdown('Lender cash flows (period 0 = funding; a terminal book mark is a valuation '
                'convention, not a repayment)')
    st.dataframe(comp, hide_index=True)
    with st.expander('Facility rows (canonical engine)'):
        st.dataframe(pd.DataFrame(got['facilities']), hide_index=True)


# ------------------------------------------------------------------ 3 credit
def _credit(rec):
    st.subheader('3. Credit risk (simulated, synthetic)')
    c = _cached(rec, 'credit', lambda: credit_chart_data(rec))
    cum = pd.DataFrame(c['cumulative_pd'])
    band = alt.Chart(cum).mark_area(opacity=0.25).encode(x=YEAR, y=alt.Y('lower:Q', title=
                                                                             'share of paths'),
                                                         y2='upper:Q')
    line = alt.Chart(cum).mark_line(point=True).encode(
        x=YEAR, y='estimate:Q',
        tooltip=['year', 'count', 'denominator', alt.Tooltip('estimate:Q', format='.4f')])
    last = c['cumulative_pd'][-1]
    _chart(alt.layer(band, line).properties(title='Cumulative default frequency', height=280),
           cum, f'Cumulative default frequency by year over all {last["denominator"]} paths; '
                f'{last["count"]} in default by year {last["year"]} ({_pct(last["estimate"])}); '
                f'shaded {int(100 * c["confidence"])}% Wilson interval (sampling only)')
    st.caption(c['cumulative_pd_note'])
    od = c['on_default']
    st.markdown(f'**{od["label"]}**')
    if od['denominator']:
        D = pd.DataFrame(dict(ead=od['ead'], lender_ead=od['lender_ead'],
                              default_year=od['default_year']))
        _chart(alt.Chart(D).mark_bar().encode(x=alt.X('ead:Q', bin=alt.Bin(maxbins=30),
                                                      title='borrower EAD (USD m)'),
                                              y=alt.Y('count():Q', title='paths')).properties(
            title=f'EAD at default (CONDITIONAL, {od["denominator"]} paths)', height=240),
            D, f'Histogram of borrower exposure at default over the {od["denominator"]} '
               'defaulted paths')
        L = pd.DataFrame(dict(lgd=od['lgd']))
        if not L.empty:
            _chart(alt.Chart(L).mark_bar().encode(x=alt.X('lgd:Q', bin=alt.Bin(maxbins=30),
                                                          title='LGD'),
                                                  y=alt.Y('count():Q', title='paths')).properties(
                title=f'Loss given default (CONDITIONAL, {len(od["lgd"])} paths with EAD > 0)',
                height=240), L, f'Histogram of LGD on {len(od["lgd"])} defaulted paths with '
                                f'positive EAD; {od["lgd_undefined"]} with zero EAD excluded')
    else:
        st.info(c['zero_default_note'])
    la = c['loss_all']
    st.markdown(f'Expected loss over ALL {la["denominator"]} paths: borrower '
                f'**{la["expected_loss"]:.4f}**, lender **{la["lender_expected_loss"]:.4f}** '
                'USD m (mean of per-path losses; zero on surviving paths).')


# ------------------------------------------------------------------ 4 returns
def _returns(rec):
    st.subheader('4. Lender economics')
    r = _cached(rec, 'returns', lambda: return_chart_data(rec))
    st.caption(f'Terminal treatment: {r["terminal_treatment"]}; {r["unresolved"]} of '
               f'{r["paths"]} paths unresolved at the horizon. IRR status counts: '
               + ', '.join(f'{k} {v}' for k, v in r['irr']['status_counts'].items()))
    irr = r['irr']
    lab = 'CONDITIONAL' if irr['conditional'] else 'all paths'
    if irr['values']:
        I = pd.DataFrame(dict(irr=irr['values']))
        _chart(alt.Chart(I).mark_bar().encode(x=alt.X('irr:Q', bin=alt.Bin(maxbins=40),
                                                      title='path IRR'),
                                              y=alt.Y('count():Q', title='paths')).properties(
            title=f'Lender IRR ({lab}: {irr["denominator"]} of {r["paths"]} paths)', height=260),
            I, f'Histogram of lender path IRR over the {irr["denominator"]} paths with a defined '
               f'IRR; excluded: {irr["excluded"] or "none"}')
    else:
        st.caption('No path with a defined IRR.')
    npv = r['npv']
    if npv.get('values'):
        N = pd.DataFrame(dict(npv=npv['values']))
        _chart(alt.Chart(N).mark_bar().encode(x=alt.X('npv:Q', bin=alt.Bin(maxbins=40),
                                                      title='path NPV (USD m)'),
                                              y=alt.Y('count():Q', title='paths')).properties(
            title=f'Lender NPV at {_pct(npv["rate"])} ({npv["denominator"]} resolved paths)',
            height=260), N, f'Histogram of lender path NPV at {_pct(npv["rate"])} over '
                            f'{npv["denominator"]} resolved paths; mean '
                            f'{sum(npv["values"]) / len(npv["values"]):.4f} USD m')
    else:
        st.caption(f'NPV unavailable: {npv.get("reason")}')
    mt = r['multiples']
    rows = []
    for key, d in mt.items():
        v = d['values']
        rows.append(dict(multiple=key, denominator=d['denominator'],
                         mean=sum(v) / len(v) if v else None,
                         population='CONDITIONAL' if d['conditional'] else 'all paths',
                         note=d['note']))
    st.markdown('**Gross cash multiples**')
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    st.markdown('**Hurdle achievement**')
    hc = _cached(rec, 'hurdle', lambda: hurdle_curve(rec, HURDLE_GRID))
    H = pd.DataFrame([dict(hurdle=x['rate'], at_or_above=x['irr_share_at_or_above'],
                           irr_below=x['irr']['below'], irr_at=x['irr']['at'],
                           irr_above=x['irr']['above'], irr_denominator=x['irr_denominator'],
                           npv_below=x['npv']['below'], npv_at=x['npv']['at'],
                           npv_above=x['npv']['above'], npv_denominator=x['npv_denominator'])
                      for x in hc])
    if irr['denominator']:
        _chart(alt.Chart(H).mark_line(point=True).encode(
            x=alt.X('hurdle:Q', axis=alt.Axis(format='%')),
            y=alt.Y('at_or_above:Q', title='share at or above',
                    scale=alt.Scale(domain=[0, 1])),
            tooltip=['hurdle', 'irr_below', 'irr_at', 'irr_above']).properties(
            title=f'Hurdle achievement ({lab}: {irr["denominator"]} paths with a defined IRR)',
            height=280), H, 'Share of paths whose IRR is at or above each hurdle from 0% to 20%; '
                            'AT counts follow the boundary policy')
    st.caption(r['boundary_policy'])


# ------------------------------------------------------------------ 5 editor
def _editor(rec, stt, ctx, a):
    st.subheader('5. Term-sheet editor (same-path comparison)')
    st.caption('Edit terms the canonical engine executes and validates: '
               + '; '.join(f'{k}: {v}' for k, v in EDITABLE_FIELDS.items())
               + '. Fees, OID, PIK, principal, covenants and identifiers are not editable here.')
    if ctx is None or stt['status'] != 'current' or \
            st.session_state.get('aasc_t4_rec') is not rec:
        st.info('Show the CURRENT latest evaluation to edit its term sheet (saved and restored '
                'evaluations are read-only).')
        return
    cv = ctx['cv']
    edits = st.session_state.setdefault(_k('edits'), [])
    fac = [f['id'] for f in cv.terms['facilities']]
    c1, c2, c3 = st.columns(3)
    f = c1.selectbox('Facility', fac, key=_k('edit_facility'))
    field = c2.selectbox('Term', list(EDITABLE_FIELDS), key=_k('edit_field'))
    v = c3.number_input('New value', value=0.0, step=0.0025, format='%.4f',
                        key=_k('edit_value'))
    b1, b2, b3, b4 = st.columns(4)
    if b1.button('Add edit', key=_k('edit_add')):
        val = int(v) if field == 'maturity_year' and float(v).is_integer() else float(v)
        edits.append(dict(facility_id=f, field=field, value=val))
        st.session_state[_k('result')] = None
        st.session_state[_k('att')] = None
    if b2.button('Clear edits', key=_k('edit_clear')):
        edits.clear()
        st.session_state[_k('result')] = None
        st.session_state[_k('att')] = None
    if edits:
        st.dataframe(pd.DataFrame(edits), hide_index=True)
    who = st.session_state.get('analyst') or 'analyst'
    if b3.button('Evaluate and compare on the same paths', key=_k('compare'),
                 disabled=not edits):
        try:
            with st.spinner('Evaluating the edited term sheet on the identical paths...'):
                alt_cv, diff = edit_contract(cv, edits, who, 'dashboard alternative term sheet')
                rec2 = evaluate(ctx['run'], a.dependence, ctx['b'], alt_cv, ctx['settings'])
                st.session_state[_k('result')] = dict(
                    alt=alt_cv, diff=diff, rec2=rec2, base=rec,
                    cmp=compare_records(rec, rec2, ('selected', 'edited')))
        except AascCreditError as e:
            _problems(e)
    if b4.button('Attribute the change (exact Shapley)', key=_k('attribute'),
                 disabled=not edits):
        try:
            with st.spinner('Evaluating every coalition of edits on the identical paths...'):
                st.session_state[_k('att')] = dict(
                    base=rec.evaluation_id,
                    att=attribute_structures(ctx['run'], a.dependence, ctx['b'], cv,
                                             edit_groups(edits, who, 'dashboard attribution'),
                                             ctx['settings']))
        except AascCreditError as e:
            _problems(e)
    res = st.session_state.get(_k('result'))
    if res and res['base'] is rec:
        st.markdown('Changed terms: ' + '; '.join(f'`{p}` {b} -> {x}' for p, b, x in res['diff']))
        st.caption('Both evaluations use the identical operating paths (mapped path-set '
                   f'fingerprint `{res["cmp"]["basis"]["mapped_path_set_fingerprint"][:16]}`, '
                   f'{res["cmp"]["basis"]["paths"]} paths): differences isolate the financing '
                   'terms.')
        show_comparison(res['cmp'], comparison_status(
            res['cmp'], rec, res['rec2'], ctx['run'], a.dependence, ctx['b'], ctx['cv'],
            res['alt'], ctx['settings']))
        if st.button('Save the edited evaluation to the workspace', key=_k('save_alt')):
            try:
                a.save_evaluation(res['rec2'])
                _saved_rerun()
            except AascError as e:
                _problems(e)


# ------------------------------------------------------------------ 6 attribution
def _attribution(stt, ctx, a):
    st.subheader('6. Financing attribution (exact Shapley, financing terms only)')
    at = st.session_state.get(_k('att'))
    latest = st.session_state.get('aasc_t4_rec')
    if not at or latest is None or at['base'] != latest.evaluation_id:
        st.caption('Add edits in section 5 and press "Attribute the change". Attribution of '
                   'operating assumptions, correlations and persistence is NOT implemented '
                   '(see the methodology proposal, docs/AASC_TRANCHE_VA_SHAPLEY_PROPOSAL.md).')
        return
    att = at['att']
    st.caption(att['scope'] + f'; {att["coalitions_evaluated"]} of {att["coalitions_total"]} '
               f'coalitions evaluated; budget {att["budget"]["path_evaluations"]} path '
               'evaluations.')
    if att['status'] != 'complete':
        st.error('No complete decomposition: ' + '; '.join(
            f'{x["coalition"]}: {x["reason"]}' for x in att['infeasible']))
        return
    for metric, title in WATERFALL_LABELS.items():
        try:
            w = waterfall(att, metric)
        except AascCreditError as e:
            st.caption(f'{title}: {e}')
            continue
        rows = [dict(step='reference', start=0.0, end=w['reference'], contribution=w['reference'],
                     one_at_a_time=None, interaction=None)]
        rows += [dict(step=f'{s["group"]}: {s["label"]}', start=s['start'], end=s['end'],
                      contribution=s['contribution'], one_at_a_time=s['one_at_a_time'],
                      interaction=s['interaction']) for s in w['steps']]
        rows.append(dict(step='target', start=0.0, end=w['target'], contribution=w['target'],
                         one_at_a_time=None, interaction=None))
        D = pd.DataFrame(rows).rename(columns=dict(start='level_from', end='level_to'))
        # neutral colours: an increase is not "good" or "bad" in itself (EL vs NPV)
        D['bar'] = ['level'] + ['increase' if x['contribution'] >= 0 else 'decrease'
                                for x in rows[1:-1]] + ['level']
        chart = alt.Chart(D).mark_bar().encode(
            y=alt.Y('step:N', sort=list(D['step']), title=None,
                    axis=alt.Axis(labelLimit=420)),
            x=alt.X('level_from:Q', title=title), x2='level_to:Q',
            color=alt.Color('bar:N', title=None,
                            scale=alt.Scale(domain=['level', 'increase', 'decrease'],
                                            range=['#8b93a7', '#4f9dff', '#f2b84b'])),
            tooltip=['step', alt.Tooltip('contribution:Q', format='.5f')]).properties(
            title=f'{title}: contribution waterfall', height=48 * len(D) + 120)
        rc = w['reconciliation']
        _chart(chart, D, f'{title}: from the reference level {w["reference"]:.5f} through '
                         f'{len(w["steps"])} change group(s) to the target {w["target"]:.5f}')
        (st.success if rc['passed'] else st.error)(
            f'Reconciliation {"passed" if rc["passed"] else "FAILED"}: reference + sum of '
            f'contributions - target = {rc["residual"]:.3e}; per-path efficiency max relative '
            f'error {rc["efficiency_max_relative_error"]:.2e}.')
        st.caption(w['interaction_note'])


# ------------------------------------------------------------------ 7 saved
def _saved_rerun():
    """Rerun so that every tab drawn earlier in this run (the package download in the
    Provenance tab) includes the newly saved evaluation."""
    st.session_state[_k('flash')] = True
    st.rerun()


def _saved(rec, ctx, a):
    st.subheader('7. Saved evaluations (workspace package)')
    st.caption('Saved evaluations are written into the workspace package (Provenance and '
               'versions tab). On restore each is validated and replayed in full and is shown '
               'HISTORICAL; re-run the evaluation for a current result.')
    if st.session_state.pop(_k('flash'), None):
        st.success('Saved. The workspace package (Provenance and versions tab) now includes it.')
    if st.button('Save the shown evaluation to the workspace', key=_k('save')):
        try:
            a.save_evaluation(rec)
            _saved_rerun()
        except AascError as e:
            _problems(e)
    rows = []
    for r in a.evaluations:
        stt = _status(r, ctx, a)
        rows.append(dict(evaluation=r.evaluation_id[:16], origin=r.origin,
                         contract=f'{r.manifest["contract"]["contract_id"]} '
                                  f'v{r.manifest["contract"]["contract_version"]}',
                         status=stt['status'].upper(), reasons=' | '.join(stt['reasons'])))
    if rows:
        st.dataframe(pd.DataFrame(rows), hide_index=True)
        rm = st.selectbox('Remove a saved evaluation', [''] + [r.evaluation_id for r in
                                                               a.evaluations],
                          format_func=lambda x: x[:16] or '(none)', key=_k('rm'))
        if rm and st.button('Remove', key=_k('rm_go')):
            a.remove_evaluation(rm)
            st.rerun()
    else:
        st.caption('No saved evaluation.')


# ------------------------------------------------------------------ 8 legacy
def _legacy(rec, stt, ctx):
    st.subheader('8. Legacy stochastic comparison (population level, not paired)')
    st.caption('Compares this evaluation with the legacy stochastic pathway (V0.4 path set, '
               'three-factor generator, shipped assumptions) under the SAME contract version: '
               'two independent samples from different operating models; no pairing, no '
               'path-level differences, no attribution. Common horizon = the shorter horizon.')
    if ctx is None or st.session_state.get('aasc_t4_rec') is not rec:
        st.info('Available for the latest evaluation (its contract version is needed).')
        return
    c1, c2 = st.columns(2)
    n = c1.number_input('Legacy paths', min_value=50, max_value=5000, value=500, step=50,
                        key=_k('legacy_n'))
    seed = c2.number_input('Legacy seed', min_value=0, value=20261212, step=1,
                           key=_k('legacy_seed'))
    if st.button('Generate legacy paths and compare', key=_k('legacy')):
        from credit_engine import load_assumptions
        from credit_engine.paths import generate
        from credit_engine.risk.outcome_set import evaluate_contract_outcomes
        try:
            with st.spinner('Generating and evaluating legacy paths...'):
                cfg = json.loads((ROOT / 'examples' / 'simulation_example.json').read_text())
                cfg.update(path_count=int(n), seed=int(seed))
                ps = generate(load_assumptions(ROOT / 'assumptions.json'), cfg)
                os_ = evaluate_contract_outcomes(ps, ctx['cv'])
                st.session_state[_k('legacy_res')] = dict(
                    base=rec.evaluation_id, cmp=legacy_comparison(rec, os_, ps))
        except Exception as e:                   # noqa: BLE001 - shown to the analyst
            _problems(e)
    lr = st.session_state.get(_k('legacy_res'))
    if not lr or lr['base'] != rec.evaluation_id:
        return
    c = lr['cmp']
    st.caption(c['label'])
    rows = []
    for r in c['cumulative_pd']:
        for side in ('aasc', 'legacy'):
            rows.append(dict(year=r['year'], model=side, estimate=r[side]['estimate'],
                             lower=r[side]['lower'], upper=r[side]['upper'],
                             count=r[side]['count'], denominator=r[side]['denominator']))
    D = pd.DataFrame(rows)
    band = alt.Chart(D).mark_area(opacity=0.2).encode(x=YEAR, y='lower:Q', y2='upper:Q',
                                                      color='model:N')
    line = alt.Chart(D).mark_line(point=True).encode(x=YEAR, y=alt.Y(
        'estimate:Q', title='cumulative default frequency'), color='model:N')
    _chart(alt.layer(band, line).properties(title='Cumulative default frequency: AASC vs legacy',
                                            height=300), D,
           f'Cumulative default frequency by year to the common horizon {c["common_horizon"]} '
           'for the AASC evaluation and the legacy path set, with Wilson intervals')
    st.dataframe(pd.DataFrame([dict(year=r['year'], difference=r['difference']['estimate'],
                                    lower=r['difference']['lower'],
                                    upper=r['difference']['upper'])
                               for r in c['cumulative_pd']]), hide_index=True)
    st.caption('Difference AASC - legacy with the Newcombe (method 10) interval for independent '
               'samples.')
    st.dataframe(pd.DataFrame([dict(level=k, **{x: v[x] for x in ('aasc', 'legacy', 'difference',
                                                                    'welch_standard_error',
                                                                    'lower', 'upper')})
                               for k, v in c['expected_loss'].items()]), hide_index=True)
    st.caption(c['expected_loss_note'])
    st.markdown('Basis differences: ' + '; '.join(c['basis']['differences']))
    with st.expander('Operating marginals (revenue, EBITDA margin)'):
        for k in ('revenue', 'ebitda_margin'):
            st.dataframe(pd.DataFrame([dict(year=r['year'], aasc_median=r['aasc']['median'],
                                            legacy_median=r['legacy']['median'],
                                            aasc_p5=r['aasc']['p5'], legacy_p5=r['legacy']['p5'],
                                            aasc_p95=r['aasc']['p95'],
                                            legacy_p95=r['legacy']['p95'])
                                       for r in c['operating'][k]]), hide_index=True)


__all__ = ['dashboard_tab', 'SYNTHETIC']
