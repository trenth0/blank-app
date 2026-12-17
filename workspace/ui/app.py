"""Credit Structuring Workspace - Streamlit interface (System B).

The UI only collects inputs, calls workspace services and displays backend results. No
financial calculation happens in this module.
"""
import json

import altair as alt
import pandas as pd
import streamlit as st

from credit_engine import MODEL_VERSION
from credit_engine.timing.risk import RISK_VERSION

from .. import WORKSPACE_VERSION, deals, export, fmt, report, service
from .. import forecast as fc
from .. import simulation as sim
from ..state import WorkspaceSession

from .. import progress
from . import summary, theme
PAGES = progress.PAGES

CSS = theme.CSS


def ws():
    if 'ws' not in st.session_state:
        st.session_state['ws'] = WorkspaceSession()
        st.session_state['ver'] = 0
    return st.session_state['ws']


def bump():
    """New widget keys after a programmatic reset, so editors show the new state."""
    st.session_state['ver'] = st.session_state.get('ver', 0) + 1


def k(name):
    return f'{name}_{st.session_state.get("ver", 0)}'


def note(text):
    st.markdown(f'<div class="ws-note">{text}</div>', unsafe_allow_html=True)


# ------------------------------------------------------------------ header
def header(s):
    f = s.forecast
    status, why = s.result_status()
    miss_f = len(fc.missing_fields(f))
    miss_a, miss_b = len(deals.missing_fields(s.deal_a)), len(deals.missing_fields(s.deal_b))
    complete = 'complete' if not (miss_f or miss_a or miss_b) else \
        f'{miss_f + miss_a + miss_b} missing inputs'
    scope = 'not run'
    if s.run is not None:
        scope = 'executed financing provisions only'
        if s.run.coverage['omitted_count']:
            scope += f' ({s.run.coverage["omitted_count"]} document provision(s) NOT executed)'
    sim_status = {'none': 'no results', 'current': 'results current'}.get(status, 'results STALE')
    borrower = f.get('borrower') or '(not entered)'
    try:
        horizon = f'{f["closing_date"]} to {fc.horizon_end(f)} ({f["horizon_years"]} fiscal years)'
    except (TypeError, ValueError):
        horizon = '(invalid)'
    st.markdown(
        f'<div class="ws-header"><b>Credit Structuring Workspace</b>'
        f'<span class="ws-tag">{s.input_mode.replace("_", " ")}</span>'
        f'{"" if s.input_mode == "synthetic_example" else "<span class=ws-tag>user inputs</span>"}<br>'
        f'Borrower: <b>{borrower}</b> &nbsp;|&nbsp; Baseline: <b>{s.deal_a["name"]}</b> '
        f'&nbsp;|&nbsp; Alternative: <b>{s.deal_b["name"]}</b><br>'
        f'Horizon: {horizon} &nbsp;|&nbsp; Simulation: {sim_status} &nbsp;|&nbsp; Inputs: '
        f'{complete} &nbsp;|&nbsp; Evaluation scope: {scope}<br>'
        f'Backend: engine {MODEL_VERSION}, {RISK_VERSION}; workspace {WORKSPACE_VERSION}</div>',
        unsafe_allow_html=True)


# ------------------------------------------------------------------ 1 documents
def page_documents(s):
    from . import documents_page
    documents_page.render(s)


# ------------------------------------------------------------------ 2 forecast
def page_forecast(s):
    st.header('Operating forecast (shared by both structures)')
    note('Editable inputs are in the white tables; calculated figures (grey, read-only) come '
         'from the backend operating projection. Money in USD millions; rates, margins and '
         'percentages are decimals (0.25 = 25%).')
    c1, c2, c3 = st.columns([1, 1, 2])
    if c1.button('Load synthetic example', key='load_example'):
        s.load_synthetic_example()
        bump()
        st.rerun()
    if c2.button('Start a different deal (blank)', key='blank_deal'):
        s.new_blank_deal()
        bump()
        st.rerun()
    c3.caption(f'Input source: {s.forecast.get("source")}. A blank deal starts with every '
               'value missing; nothing is filled from the synthetic borrower.')
    f = s.forecast
    a, b, c, d = st.columns(4)
    f['borrower'] = a.text_input('Borrower', f.get('borrower') or '', key=k('borrower'))
    f['closing_date'] = str(b.date_input('Analysis closing date',
                                         pd.Timestamp(f['closing_date']).date(),
                                         key=k('closing')))
    n = c.number_input('Forecast horizon (fiscal years)', 1, 15, int(f['horizon_years']),
                       key=k('horizon'))
    if n != f['horizon_years']:
        s.forecast = f = fc.resize(f, int(n))
        bump()
        st.rerun()
    d.caption('The horizon is independent of loan maturities.')
    co = f['company']
    a, b, c = st.columns(3)
    co['opening_revenue'] = _num(a, 'Opening revenue [USD m]', co.get('opening_revenue'),
                                 k('rev0'))
    co['opening_cash'] = _num(b, 'Opening cash [USD m]', co.get('opening_cash'), k('cash0'))
    co['minimum_cash'] = _num(c, 'Minimum liquidity / cash [USD m]', co.get('minimum_cash'),
                              k('mincash'))
    st.subheader('Annual forecast inputs (editable)')
    cols = {key: f'{label} [{unit}]' for key, label, unit in fc.YEAR_FIELDS}
    df = pd.DataFrame(f['years'], index=[f'Year {i + 1}' for i in range(len(f['years']))])
    df = df[[key for key, _, _ in fc.YEAR_FIELDS]].rename(columns=cols)
    ed = st.data_editor(df, key=k('years'), width='stretch', column_config={
        c: st.column_config.NumberColumn(c, format='%.4f') for c in df.columns})
    inv = {v: kk for kk, v in cols.items()}
    f['years'] = [{inv[c]: (None if pd.isna(v) else float(v)) for c, v in row.items()}
                  for _, row in ed.iterrows()]
    with st.expander('Refinancing market, recovery valuation, taxes and pre-closing history',
                     expanded=False):
        r = f['refinancing']
        a, b, c, d, e = st.columns(5)
        r['max_leverage'] = _num(a, 'Max leverage [x EBITDA]', r.get('max_leverage'), k('ml'))
        r['min_interest_coverage'] = _num(b, 'Min interest coverage [x]',
                                          r.get('min_interest_coverage'), k('mic'))
        r['spread'] = _num(c, 'Refinancing spread [decimal]', r.get('spread'), k('rsp'))
        r['term_years'] = _int(d, 'Refinancing term [years]', r.get('term_years'), k('rty'))
        r['available'] = e.selectbox('Refinancing market open', [None, True, False],
                                     index=[None, True, False].index(r.get('available')),
                                     key=k('rav'))
        rc = f['recovery']
        a, b, c, d, e = st.columns(5)
        methods = [None, 'default_year_ebitda', 'normalized_ebitda']
        rc['method'] = a.selectbox('Recovery valuation method', methods,
                                   index=methods.index(rc.get('method')), key=k('rm'),
                                   help='default_year_ebitda: the dated engine values the '
                                        'borrower on the last RELEASED LTM EBITDA (TD21).')
        rc['multiple'] = _num(b, 'EV multiple [x]', rc.get('multiple'), k('rmu'))
        rc['restructuring_cost_pct'] = _num(c, 'Restructuring cost [decimal]',
                                            rc.get('restructuring_cost_pct'), k('rrc'))
        rc['priority_claims'] = _num(d, 'Priority claims [USD m]', rc.get('priority_claims'),
                                     k('rpc'))
        rc['normalized_ebitda'] = _num(e, 'Normalized EBITDA [USD m] (normalized method)',
                                       rc.get('normalized_ebitda'), k('rne'))
        tl = co.setdefault('tax_loss', dict(mode='legacy_none'))
        a, b, c = st.columns(3)
        mode = a.selectbox('Tax loss carryforward (F1)', ['legacy_none', 'carryforward'],
                           index=['legacy_none', 'carryforward'].index(tl.get('mode',
                                                                              'legacy_none')),
                           key=k('tlm'))
        if mode == 'carryforward':
            co['tax_loss'] = dict(mode='carryforward', expiry_years=None,
                                  opening_balance=_num(b, 'Opening NOL [USD m]',
                                                       tl.get('opening_balance', 0.0), k('tlo')),
                                  utilization_cap_pct=_num(c, 'Utilization cap [decimal]',
                                                           tl.get('utilization_cap_pct', 0.8),
                                                           k('tlc')))
            note('Indefinite carryforward with an opening balance; vintages/expiry are '
                 'available in the backend file format, not in this V0.1 form.')
        else:
            co['tax_loss'] = dict(mode='legacy_none')
        st.markdown('**Pre-closing EBITDA history** (released statements; used for the '
                    'last-released LTM in the dated engine)')
        hdf = pd.DataFrame(f.get('history') or [],
                           columns=['start', 'end', 'value', 'availability_date'])
        hed = st.data_editor(hdf, num_rows='dynamic', key=k('hist'), width='stretch',
                             column_config={'value': st.column_config.NumberColumn(
                                 'EBITDA [USD m]', format='%.3f')})
        f['history'] = [dict(start=str(r_['start']), end=str(r_['end']), value=float(r_['value']),
                             availability_date=str(r_['availability_date']))
                        for _, r_ in hed.iterrows() if not pd.isna(r_['value'])]
    st.subheader('Resulting operating forecast (backend projection, read-only)')
    try:
        a_ = fc.build_assumptions(f, sim.PLACEHOLDER_FINANCING)
        rows = fc.operating_table(a_)
        t = pd.DataFrame(rows).set_index('year')
        t.columns = ['Revenue [USD m]', 'EBITDA [USD m]', 'EBITDA margin [%]',
                     'Other operating cash costs [USD m]', 'Maintenance capex [USD m]',
                     'Growth capex [USD m]', 'Capex [USD m]', 'Working capital investment [USD m]',
                     'Operating cash flow pre-tax, pre-financing [USD m]',
                     'Reference rate (anchor) [%]']
        t['EBITDA margin [%]'] = t['EBITDA margin [%]'] * 100
        t['Reference rate (anchor) [%]'] = t['Reference rate (anchor) [%]'] * 100
        st.dataframe(t.style.format('{:,.2f}'), width='stretch')
        note('Operating cash flow pre-tax, pre-financing = EBITDA - other operating cash costs '
             '- capex - working capital investment (sum of backend line items). Taxes and debt '
             'service are path- and structure-specific and are computed by the dated engine.')
        st.success('Economic inputs are valid.')
        with st.expander('Advanced / technical details'):
            st.write(f'Economic fingerprint: {fmt.short(fc.economic_fingerprint(a_))}')
        if s.input_mode != 'synthetic_example':
            forecast_confirmation_panel(s)
    except fc.ForecastError as e:
        st.error('Forecast incomplete or invalid; the backend will not run until fixed:')
        st.write(pd.DataFrame({'problem': e.problems}))


def forecast_confirmation_panel(s):
    from .documents_page import analyst
    st.subheader('Confirm the shared forecast')
    f = s.forecast
    if s.forecast_is_confirmed():
        c = s.forecast_confirmation
        st.success(f'Confirmed by {c["by"]} for borrower "{f["borrower"]}", closing '
                   f'{f["closing_date"]}. Any later change to the forecast withdraws this '
                   'confirmation.')
        return
    if s.forecast_confirmation:
        st.warning('The forecast changed after it was confirmed: the confirmation was '
                   'withdrawn. Confirm it again.')
    note('Uploaded or manual deals are never paired with the example forecast silently. '
         'State the borrower this forecast describes (field above); in document mode it must '
         'match the borrower confirmed in both deal sheets, and the closing date must match.')
    if st.button('Confirm this forecast for both deals', key='confirm_forecast',
                 type='primary'):
        if not analyst():
            st.error('Enter your name in the sidebar first.')
        else:
            s.confirm_forecast(analyst())
            st.rerun()


def _num(col, label, value, key):
    v = col.number_input(label, value=None if value is None else float(value), key=key,
                         format='%.4f')
    return None if v is None else float(v)


def _int(col, label, value, key):
    v = col.number_input(label, value=None if value is None else int(value), step=1, key=key)
    return None if v is None else int(v)


# ------------------------------------------------------------------ 3 financing
def page_covenants(s):
    from . import covenants_page
    covenants_page.render(s)


def page_financing(s):
    from . import financing_page
    financing_page.render(s)


def checklist(prepared):
    st.subheader('Pre-execution checklist')
    df = pd.DataFrame(prepared.checklist)
    st.dataframe(df, width='stretch', hide_index=True)
    if prepared.ready:
        st.success('Ready for execution on the Simulation page.')
    else:
        st.error('Execution blocked until the blocked items are resolved.')


# ------------------------------------------------------------------ 4 simulation
def _slider(col, label, lo, hi, value, step, key, help_=None, fmt_='%.3f'):
    return float(col.slider(label, lo, hi, float(min(max(value, lo), hi)), step, key=key,
                            help=help_, format=fmt_))


def page_simulation(s):
    st.header('Simulation and run')
    note(sim.PRESET_NOTE)
    st_ = s.settings
    cur = next((n for n, c in sim.PRESETS.items() if c == st_['path_count']), 'Custom')
    names = list(sim.PRESETS) + ['Custom']
    preset = st.radio('How many simulated paths?', names, index=names.index(cur), horizontal=True,
                      key=k('preset'))
    if preset != 'Custom':
        st_['path_count'] = sim.PRESETS[preset]
        st.caption(sim.PRESET_TEXT[preset])
    else:
        st_['path_count'] = int(st.number_input('Path count (2 to 20,000)', 2, 20000,
                                                int(st_['path_count']), key=k('pcount')))
    st.markdown('**Uncertainty of the operating forecast**')
    a, b, c, d = st.columns(4)
    v = st_['volatility']
    v['revenue'] = _slider(a, 'Revenue volatility', 0.0, 0.5, v['revenue'], 0.005, k('vr'),
                           'Annual revenue log-volatility (decimal; 0.10 = 10%).')
    v['ebitda_margin'] = _slider(b, 'EBITDA margin volatility', 0.0, 0.2, v['ebitda_margin'],
                                 0.0025, k('vm'), 'Annual shock to the margin, absolute decimal.',
                                 '%.4f')
    v['reference_rate'] = _slider(c, 'Reference rate volatility', 0.0, 0.05,
                                  v['reference_rate'], 0.0005, k('vx'),
                                  'Annual shock to the reference rate, absolute decimal.',
                                  '%.4f')
    st_['persistence'] = _slider(d, 'Persistence', 0.0, 0.95, st_['persistence'], 0.05, k('rho'),
                                 'How much of a shock carries into the next year '
                                 '(AR(1) coefficient).', '%.2f')
    st.markdown('**Correlation between shocks** (how revenue, margin and rate move together)')
    cm = st_['correlation']
    a, b, c = st.columns(3)
    r_rm = _slider(a, 'Revenue - margin', -0.95, 0.95, cm[0][1], 0.05, k('crm'), None, '%.2f')
    r_rr = _slider(b, 'Revenue - rate', -0.95, 0.95, cm[0][2], 0.05, k('crr'), None, '%.2f')
    r_mr = _slider(c, 'Margin - rate', -0.95, 0.95, cm[1][2], 0.05, k('cmr'), None, '%.2f')
    st_['correlation'] = [[1.0, r_rm, r_rr], [r_rm, 1.0, r_mr], [r_rr, r_mr, 1.0]]
    with st.expander('Advanced: detailed stochastic configuration'):
        a, b, c, d = st.columns(4)
        st_['seed'] = int(a.number_input('Random seed', 0, 2 ** 31 - 1, int(st_['seed']),
                                         key=k('seed'), help='Same seed and inputs reproduce '
                                                             'the same paths exactly.'))
        st_['workers'] = b.selectbox('Parallel workers', [1, 2, 4],
                                     index=[1, 2, 4].index(st_['workers']), key=k('workers'),
                                     help='Deterministic: results do not depend on this.')
        st_['ledger_period_months'] = c.selectbox('Ledger resolution [months]', [1, 3],
                                                  index=[1, 3].index(
                                                      st_['ledger_period_months']),
                                                  key=k('ledger'))
        st_['bootstrap_resamples'] = int(d.number_input('Bootstrap resamples', 100, 5000,
                                                        int(st_['bootstrap_resamples']),
                                                        key=k('boot')))
        st.markdown('Intra-year shocks')
        a, b, c, d = st.columns(4)
        iv = st_['intra_year']['volatility']
        iv['revenue'] = _slider(a, 'Intra-year revenue volatility', 0.0, 0.3, iv['revenue'],
                                0.005, k('ivr'))
        iv['ebitda_margin'] = _slider(b, 'Intra-year margin volatility', 0.0, 0.2,
                                      iv['ebitda_margin'], 0.0025, k('ivm'), None, '%.4f')
        iv['reference_rate'] = _slider(c, 'Intra-year rate volatility', 0.0, 0.05,
                                       iv['reference_rate'], 0.0005, k('ivx'), None, '%.4f')
        st_['intra_year']['persistence'] = _slider(d, 'Intra-year persistence', 0.0, 0.95,
                                                   st_['intra_year']['persistence'], 0.05,
                                                   k('irho'), None, '%.2f')
        a, b = st.columns(2)
        st_['recovery_delay_months'] = int(a.number_input('Recovery delay [months]', 0, 120,
                                                          int(st_['recovery_delay_months']),
                                                          key=k('rdel')))
        disc = b.number_input('Discount rate for recoveries [%; 0 = none]', 0.0, 100.0,
                              float((st_['discount_rate'] or 0.0) * 100), format='%.2f',
                              key=k('disc'))
        st_['discount_rate'] = None if disc == 0.0 else deals.from_display('sweep_pct', disc)
        st.markdown('Exact settings passed to the backend')
        try:
            st.json(dict(annual=sim.annual_settings(st_), intra_year=sim.intra_settings(st_),
                         ledger_period_months=st_['ledger_period_months'],
                         recovery=service.recovery_settings(s.forecast, st_),
                         workers=st_['workers']))
        except (KeyError, TypeError, ValueError):
            st.info('Recovery valuation inputs are incomplete (Operating forecast page).')
    if st_['path_count'] >= 5000:
        st.warning('Large run: roughly 33 s per 1,000 paths per structure on one worker.')
    status, why = s.result_status()
    if status == 'stale':
        st.markdown(f'<div class="ws-stale">Previous results are STALE: {why}.</div>',
                    unsafe_allow_html=True)
    try:
        prepared = s.prepare()
    except (fc.ForecastError, sim.SimulationError) as e:
        st.error('Cannot prepare: ' + '; '.join(getattr(e, 'problems', [str(e)])))
        return
    except ValueError as e:
        st.error(f'The backend refused the economic inputs: {e}')
        return
    blocked = [c['item'] for c in prepared.checklist if c['status'] == 'blocked']
    if prepared.ready:
        st.markdown('<div class="ws-ready go"><b>Ready to run.</b> Every required check '
                    'passed. Press Run Analysis.</div>', unsafe_allow_html=True)
    else:
        st.markdown(f'<div class="ws-ready stop"><b>Not ready.</b> {len(blocked)} check(s) '
                    f'blocked: {", ".join(blocked[:4])}. Details in the checklist below.</div>',
                    unsafe_allow_html=True)
    from . import covenants_page
    covenants_page.run_status(s, prepared)
    if st.button('Run Analysis', type='primary', disabled=not prepared.ready, key='run'):
        bar = st.progress(0.0, text='Starting')
        try:
            _, run = s.execute(progress=lambda p, t: bar.progress(p, text=t))
            bar.progress(1.0, text=f'Done in {run.seconds:.1f} s')
            s.run_error = None
        except Exception as e:                       # backend refusals shown verbatim
            s.run_error = dict(message=str(e), key=s.current_key())
    summary.run_summary(s)
    covenants_page.run_report(s)
    with st.expander('Readiness checklist', expanded=not prepared.ready):
        checklist(prepared)
    with st.expander('Advanced / technical details (identities)'):
        st.json(dict(paths=s.paths.identities() if s.paths else None,
                     contracts=prepared.identities()))


# ------------------------------------------------------------------ 5 results
def stale_banner(s):
    status, why = s.result_status()
    if status == 'none':
        st.info('No results yet. Configure and run on the Simulation page.')
        return False
    if status == 'stale':
        st.markdown(f'<div class="ws-stale"><b>STALE RESULTS.</b> {why}. The figures below '
                    'belong to the previous inputs; re-run before relying on them.</div>',
                    unsafe_allow_html=True)
    return True


def coverage_banner(s):
    """The mandatory partial-coverage disclosure of the run on screen (D-WS1). It comes from
    the run's own coverage envelope, so it is the same text that every export carries."""
    cov = s.run.coverage
    omitted = cov['omitted_provisions']
    st.warning('**EXECUTED FINANCING PROVISIONS ONLY.** ' + cov['statement'])
    if omitted:
        ack = 'acknowledged' if cov['omitted_acknowledged'] else 'NOT acknowledged'
        with st.expander(f'{len(omitted)} document provision(s) not executed ({ack})',
                         expanded=False):
            st.dataframe(pd.DataFrame([dict(deal=x['deal'], provision=x['provision'],
                                            facility=x['facility'], source=x['source'],
                                            state=x['state'], executed=False)
                                       for x in omitted]), hide_index=True, width='stretch')
    if cov['omitted_differences']:
        st.error('Provisions that differ between the deals but are NOT analysed or '
                 'attributed: ' + '; '.join(f'{d["provision"]}'
                                            f'{" / " + d["facility"] if d["facility"] else ""}'
                                            f' ({d["difference"]})'
                                            for d in cov['omitted_differences']))


def page_results(s):
    st.header('Risk comparison: Deal A vs Deal B (same verified paths)')
    if not stale_banner(s):
        return
    r = s.run
    note(service.MODEL_NOTE)
    coverage_banner(s)
    for label, risk in (('Deal A', r.risk_a), ('Deal B', r.risk_b)):
        if risk['scope']['kind'] != 'all_contract_terms_executed':
            st.warning(f'{label}: PARTIAL-CONTRACT ILLUSTRATION - '
                       f'{risk["scope"]["label"]}; limitations: '
                       f'{"; ".join(risk["scope"]["limitations"])}')
        refused = report.refusals(risk)
        if refused:
            st.error(f'{label}: {len(refused)} of {risk["path_count"]} paths REFUSED by the '
                     'backend. No complete-population PD or EL is shown; refused paths are '
                     'neither excluded nor counted as zero.')
            st.dataframe(pd.DataFrame(refused), width='stretch', hide_index=True)
            pdg = risk.get('partial_diagnostics')
            if pdg:
                st.caption(pdg['label'] + f": {pdg}")
        if not risk.get('recovery_complete', True):
            st.warning(f'{label}: some recoveries are undetermined; default information is '
                       'kept and the affected loss estimates are undetermined.')
    c = r.risk_a['status_counts'], r.risk_b['status_counts']
    st.caption(f'Paths {r.risk_a["path_count"]} | Deal A status {c[0]} | Deal B status {c[1]} '
               f'| run {r.seconds:.1f} s at {r.created}')
    if r.comparison_refusal:
        st.error('Paired comparison refused by the backend: ' + '; '.join(r.comparison_refusal))
    rows = report.summary_rows(r)
    df = pd.DataFrame([dict(
        Metric=x['metric'], Population=x['population'], Unit=x['unit'],
        **{'Deal A': fmt.by_unit(x['deal_a'], x['unit']),
           'Deal B': fmt.by_unit(x['deal_b'], x['unit']),
           'Difference (B - A)': fmt.by_unit(x['difference'], x['difference_unit'], True),
           'Difference source': x['difference_source'] if x['difference'] is not None else
           (x['reason'] or '')}) for x in rows])
    st.subheader('Summary (borrower-level and lender-level metrics)')
    st.dataframe(df, width='stretch', hide_index=True)
    st.subheader('EL reconciliation (backend values)')
    rec = [dict(deal=lab, **report.el_reconciliation(rk)) for lab, rk in
           (('Deal A', r.risk_a), ('Deal B', r.risk_b))]
    st.dataframe(pd.DataFrame(rec), width='stretch', hide_index=True)
    note('Borrower claim EL = default frequency x conditional EAD x exposure-weighted LGD, '
         'checked by the backend (holds = True).')
    charts(r)
    from . import cov_results_page
    cov_results_page.render(s)


def _line(df, x, y, color, title, yfmt=None):
    ch = alt.Chart(df).mark_line(point=True).encode(
        x=alt.X(f'{x}:O', title='Fiscal year'),
        y=alt.Y(f'{y}:Q', title=title, axis=alt.Axis(format=yfmt) if yfmt else alt.Axis()),
        color=alt.Color(f'{color}:N', scale=alt.Scale(range=['#8b7cf6', '#4f9dff'])),
        tooltip=[x, color, alt.Tooltip(y, format=yfmt or ',.3f')])
    return ch.properties(height=240)


def charts(r):
    ta, tb = report.timing_series(r.risk_a), report.timing_series(r.risk_b)
    st.subheader('Default timing')
    c1, c2 = st.columns(2)
    if ta['cumulative_frequency'] and tb['cumulative_frequency']:
        df = pd.DataFrame([dict(fy=fy, deal=lab, cum=v) for lab, t in (('Deal A', ta),
                                                                       ('Deal B', tb))
                           for fy, v in zip(t['fiscal_years'], t['cumulative_frequency'])])
        c1.altair_chart(_line(df, 'fy', 'cum', 'deal', 'Cumulative default frequency', '.0%'),
                        width='stretch')
    if ta['count'] is not None:
        df = pd.DataFrame([dict(fy=fy, deal=lab, kind=kind, n=v) for lab, t in
                           (('Deal A', ta), ('Deal B', tb))
                           for kind in ('payment', 'maturity')
                           for fy, v in zip(t['fiscal_years'], t[kind] or [])])
        ch = alt.Chart(df).mark_bar().encode(
            x=alt.X('fy:O', title='Fiscal year'), y=alt.Y('n:Q', title='Defaults (count)'),
            color=alt.Color('kind:N', title='Default type',
                            scale=alt.Scale(range=['#8b7cf6', '#4f9dff'])),
            column=alt.Column('deal:N', title=None), tooltip=['deal', 'fy', 'kind', 'n'])
        c2.altair_chart(ch.properties(height=200, width=150))
    e = (r.comparison or {}).get('alternatives', [None])[0]
    if e:
        st.subheader('Paired default migration (same paths)')
        mig = e['borrower_default_migration']
        t = mig['table']
        a, b = st.columns([1, 2])
        a.dataframe(pd.DataFrame([[t['n00'], t['n01']], [t['n10'], t['n11']]],
                                 index=['A performing', 'A default'],
                                 columns=['B performing', 'B default']))
        iv = (mig.get('interval') or {}).get('value') or {}
        b.markdown(f'Default frequency change: **{fmt.pp(mig["estimate"])}** '
                   f'({mig.get("discordant_paths")} discordant paths; '
                   f'{iv.get("method", "interval undefined")}: '
                   f'{fmt.pp(iv.get("lower"))} to {fmt.pp(iv.get("upper"))}).  \n'
                   f'Avoided defaults (A default, B performing): {t["n10"]}; new defaults: '
                   f'{t["n01"]}. Timing of common defaults: {e["timing_migration"]["earlier"]} '
                   f'earlier, {e["timing_migration"]["same_date"]} same date, '
                   f'{e["timing_migration"]["later"]} later under Deal B.')
        losses = (e.get('losses') or {}).get('value')
        if losses:
            st.subheader('Incremental loss distribution (path-level B - A)')
            cols = st.columns(2)
            for col, lvl in zip(cols, ('borrower', 'lender')):
                d = losses['incremental_loss_distribution'][lvl]
                h = (d.get('histogram') or {}).get('value')
                if h:
                    edges, counts = h['bin_edges'], h['counts']
                    df = pd.DataFrame(dict(lo=edges[:-1], hi=edges[1:], n=counts))
                    ch = alt.Chart(df).mark_bar(color='#8b7cf6').encode(
                        x=alt.X('lo:Q', bin='binned', title=f'{lvl} loss change [USD m]'),
                        x2='hi:Q', y=alt.Y('n:Q', title='Paths'))
                    col.altair_chart(ch.properties(height=200), width='stretch')
                col.caption(f'{lvl}: increased on {d.get("increased")} paths, decreased on '
                            f'{d.get("decreased")}.')
            unc = losses['uncertainty']
            urow = []
            for kk in ('borrower_expected_loss', 'lender_expected_loss'):
                u = unc[kk]
                iv = (u.get('interval') or {}).get('value') or {}
                urow.append(dict(metric=kk.replace('_', ' '), estimate=u['estimate'],
                                 lower=iv.get('lower'), upper=iv.get('upper'),
                                 method=iv.get('method')))
            st.markdown('**Paired sampling intervals for the EL change** (simulation '
                        'uncertainty given the assumptions)')
            st.dataframe(pd.DataFrame(urow), width='stretch', hide_index=True)
    st.subheader('Facility-level exposure, recovery and lender losses')
    fr = report.facility_rows(r.risk_a, 'Deal A') + report.facility_rows(r.risk_b, 'Deal B')
    if fr:
        st.dataframe(pd.DataFrame(fr), width='stretch', hide_index=True)
        note('conditional_ead on borrower-default paths (USD m); expected_loss = borrower claim '
             'EL of the facility; lender_expected_loss = lender share only.')
    st.subheader('Simulation uncertainty intervals (where defined)')
    iv = [dict(deal=lab, **x) for lab, rk in (('Deal A', r.risk_a), ('Deal B', r.risk_b))
          for x in report.intervals(rk)]
    st.dataframe(pd.DataFrame(iv), width='stretch', hide_index=True)


# ------------------------------------------------------------------ 6 attribution
def page_attribution(s):
    from . import analysis_pages, cov_compare_page
    from .. import covenants as cv
    has_cov = s.cov.has_covenants('A') or s.cov.has_covenants('B')
    if s.run is not None and has_cov:
        m = cv.comparison_mode(s.cov, s.run.prepared)
        modes = ['Financing comparison', 'Covenant comparison']
        st.header('Comparison and attribution')
        mode = st.radio('Analysis mode', modes, horizontal=True, key='cmp_mode',
                        index=1 if m['isolated_covenant_comparison'] else 0)
        st.caption(m['explanation'])
        if mode == 'Covenant comparison':
            if not m['isolated_covenant_comparison']:
                st.error('Covenant comparison is unavailable for these deals (see the '
                         'explanation above). The financial comparison and the standalone '
                         'covenant reports remain available.')
            else:
                cov_compare_page.render(s)
                return
    analysis_pages.attribution(s)


def page_audit(s):
    from . import analysis_pages
    analysis_pages.audit(s)


def page_export(s):
    from . import analysis_pages
    analysis_pages.export_page(s)


def page_home(s):
    from . import home
    home.render(s)


def main():
    st.set_page_config(page_title='Credit Structuring Workspace', layout='wide')
    theme.inject()
    s = ws()
    page = st.session_state.setdefault('page', PAGES[0])
    top = st.empty()                    # step indicator, filled after the page has run
    header(s)
    aasc_open = bool(st.session_state.get('aasc_open'))
    if aasc_open:                       # AASC preview area: a separate section, not a workflow page
        from . import aasc_page
        aasc_page.render(s)
    else:
        {PAGES[0]: page_home, PAGES[1]: page_documents, PAGES[2]: page_forecast,
         PAGES[3]: page_financing, PAGES[4]: page_covenants, PAGES[5]: page_simulation,
         PAGES[6]: page_results, PAGES[7]: page_attribution, PAGES[8]: page_audit,
         PAGES[9]: page_export}[page](s)
    if page != PAGES[0] and not aasc_open:
        summary.footer(s, page)
    # The navigation is drawn AFTER the page so its completion marks always reflect the
    # state the page has just produced (a run, an edit, an approval).
    try:
        steps = progress.workflow(s)
        marks = {x['page']: x['mark'] for x in steps}
    except Exception:                                   # status is advisory; never block
        steps, marks = [], {}
    if steps and page != PAGES[0] and not aasc_open:
        with top.container():
            theme.stepper(steps, st.session_state.get('page', page))
    with st.sidebar:
        st.markdown('### Credit Structuring Workspace')
        st.text_input('Your name (recorded with every confirmation)', key='analyst')
        st.radio('Section', PAGES, key='page', label_visibility='collapsed',
                 format_func=lambda p: f'{marks[p]} {p}' if p in marks else p,
                 on_change=lambda: st.session_state.update(aasc_open=False))
        from . import aasc_page
        st.button('Analyst forecast and calibration preview (AASC)', key='sidebar_aasc',
                  on_click=aasc_page.open_aasc, width='stretch', disabled=aasc_open,
                  help='Preview-only area: versioned bear / base / bull forecast, import, '
                       'probability anchors. Does not change any result.')
        st.caption('✔ done  ○ to do  ⚠ attention  – optional')
        st.caption('Analyst workspace V0.1 on the accepted V0.6.5 backend. Results are '
                   'model-implied under stated assumptions; not ratings or calibrated '
                   'probabilities.')
