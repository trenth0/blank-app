"""Credit Structuring Workspace - Streamlit interface (System B).

The UI only collects inputs, calls workspace services and displays backend results. No
financial calculation happens in this module.
"""
import html
import json

import altair as alt
import pandas as pd

from credit_engine import MODEL_VERSION
from credit_engine.timing.risk import RISK_VERSION

from .. import WORKSPACE_VERSION, deals, export, fmt, report, service
from .. import forecast as fc
from .. import simulation as sim
from ..state import WorkspaceSession

from .. import progress
from . import remedies_panel, summary, theme
from . import kit as st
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


note = st.note


# ------------------------------------------------------------------ header
def header(s):
    """One slim context bar: borrower, the two deals, horizon and the state of the results."""
    f = s.forecast
    status, _ = s.result_status()
    missing = (len(fc.missing_fields(f)) + len(deals.missing_fields(s.deal_a))
               + len(deals.missing_fields(s.deal_b)))
    try:
        horizon = f'{f["closing_date"]} to {fc.horizon_end(f)}'
    except (TypeError, ValueError):
        horizon = 'Not set'
    tag = {'none': ('idle', 'Not Run'), 'current': ('ok', 'Results Current')}.get(
        status, ('warn', 'Results Out of Date'))
    if missing:
        tag = ('warn', f'{missing} Inputs Missing')
    source = 'Synthetic Example' if s.input_mode == 'synthetic_example' else 'User Inputs'

    def item(name, value):
        return (f'<div class="ws-item"><span>{name}</span><b>{html.escape(str(value))}</b></div>')
    st.markdown('<div class="ws-header">'
                + item('Borrower', f.get('borrower') or 'Not entered')
                + item('Baseline', st.title_case(s.deal_a['name']))
                + item('Alternative', st.title_case(s.deal_b['name']))
                + item('Horizon', horizon)
                + f'<div class="ws-tags"><span class="ws-tag">{source}</span>'
                  f'<span class="ws-tag {tag[0]}">{tag[1]}</span></div></div>',
                unsafe_allow_html=True)


# ------------------------------------------------------------------ 1 documents
def page_documents(s):
    from . import documents_page
    documents_page.render(s)


# ------------------------------------------------------------------ 2 forecast
def page_forecast(s):
    st.header('Operating Forecast')
    st.caption('Shared by both deals. Money in USD millions.')
    c1, c2, c3 = st.columns([1, 1, 2])
    if c1.button('Load Example', key='load_example'):
        s.load_synthetic_example()
        bump()
        st.rerun()
    if c2.button('Start a Blank Deal', key='blank_deal'):
        s.new_blank_deal()
        bump()
        st.rerun()
    f = s.forecast
    a, b, c = st.columns(3)
    f['borrower'] = a.text_input('Borrower', f.get('borrower') or '', key=k('borrower'))
    f['closing_date'] = str(b.date_input('Analysis Closing Date',
                                         pd.Timestamp(f['closing_date']).date(),
                                         key=k('closing')))
    n = c.number_input('Forecast Horizon (Fiscal Years)', 1, 15, int(f['horizon_years']),
                       key=k('horizon'))
    if n != f['horizon_years']:
        s.forecast = f = fc.resize(f, int(n))
        bump()
        st.rerun()
    co = f['company']
    a, b, c = st.columns(3)
    co['opening_revenue'] = _num(a, 'Opening Revenue ($m)', co.get('opening_revenue'),
                                 k('rev0'))
    co['opening_cash'] = _num(b, 'Opening Cash ($m)', co.get('opening_cash'), k('cash0'))
    co['minimum_cash'] = _num(c, 'Minimum Cash ($m)', co.get('minimum_cash'),
                              k('mincash'))
    st.subheader('Annual Forecast Inputs')
    # shown in percent and converted exactly (decimal arithmetic) in both directions
    pct = {key for key, _, unit in fc.YEAR_FIELDS if unit.startswith('decimal')}
    cols = {key: st.title_case(label) + ('' if '(%' in label else ' (%)' if key in pct
                                         else ' ($m)')
            for key, label, unit in fc.YEAR_FIELDS}
    df = pd.DataFrame(f['years'], index=[f'Year {i + 1}' for i in range(len(f['years']))])
    df = df[[key for key, _, _ in fc.YEAR_FIELDS]]
    for key in pct:
        df[key] = [deals.to_display('sweep_pct', None if pd.isna(v) else v) for v in df[key]]
    df = df.rename(columns=cols)
    ed = st.data_editor(df, key=k('years'), width='stretch', column_config={
        c: st.column_config.NumberColumn(c, format='%.2f') for c in df.columns})
    inv = {v: kk for kk, v in cols.items()}
    f['years'] = [{inv[c]: (None if pd.isna(v) else deals.from_display('sweep_pct', v)
                            if inv[c] in pct else float(v)) for c, v in row.items()}
                  for _, row in ed.iterrows()]
    with st.expander('Refinancing, Recovery, Taxes and EBITDA History',
                     expanded=False):
        r = f['refinancing']
        a, b, c, d, e = st.columns(5)
        r['max_leverage'] = _num(a, 'Max Leverage (x EBITDA)', r.get('max_leverage'), k('ml'))
        r['min_interest_coverage'] = _num(b, 'Min Interest Coverage (x)',
                                          r.get('min_interest_coverage'), k('mic'))
        r['spread'] = _num(c, 'Refinancing Spread (Decimal)', r.get('spread'), k('rsp'))
        r['term_years'] = _int(d, 'Refinancing Term (Years)', r.get('term_years'), k('rty'))
        r['available'] = e.selectbox('Refinancing Market Open', [None, True, False],
                                     index=[None, True, False].index(r.get('available')),
                                     key=k('rav'), format_func=st.option)
        rc = f['recovery']
        a, b, c, d, e = st.columns(5)
        methods = [None, 'default_year_ebitda', 'normalized_ebitda']
        rc['method'] = a.selectbox('Recovery Valuation Method', methods,
                                   index=methods.index(rc.get('method')), key=k('rm'),
                                   help='default_year_ebitda: the dated engine values the '
                                        'borrower on the last RELEASED LTM EBITDA (TD21).',
                                            format_func=st.option)
        rc['multiple'] = _num(b, 'EV / EBITDA Multiple (x)', rc.get('multiple'), k('rmu'))
        rc['restructuring_cost_pct'] = _num(c, 'Restructuring Cost (Decimal)',
                                            rc.get('restructuring_cost_pct'), k('rrc'))
        rc['priority_claims'] = _num(d, 'Priority Claims ($m)', rc.get('priority_claims'),
                                     k('rpc'))
        rc['normalized_ebitda'] = _num(e, 'Normalized EBITDA ($m)',
                                       rc.get('normalized_ebitda'), k('rne'))
        tl = co.setdefault('tax_loss', dict(mode='legacy_none'))
        a, b, c = st.columns(3)
        mode = a.selectbox('Tax Loss Carryforward', ['legacy_none', 'carryforward'],
                           index=['legacy_none', 'carryforward'].index(tl.get('mode',
                                                                              'legacy_none')),
                           key=k('tlm'), format_func=st.option)
        if mode == 'carryforward':
            co['tax_loss'] = dict(mode='carryforward', expiry_years=None,
                                  opening_balance=_num(b, 'Opening NOL ($m)',
                                                       tl.get('opening_balance', 0.0), k('tlo')),
                                  utilization_cap_pct=_num(c, 'Utilization Cap (Decimal)',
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
                                 'EBITDA ($m)', format='%.3f')})
        f['history'] = [dict(start=str(r_['start']), end=str(r_['end']), value=float(r_['value']),
                             availability_date=str(r_['availability_date']))
                        for _, r_ in hed.iterrows() if not pd.isna(r_['value'])]
    st.subheader('Projected Operating Forecast')
    try:
        a_ = fc.build_assumptions(f, sim.PLACEHOLDER_FINANCING)
        rows = fc.operating_table(a_)
        t = pd.DataFrame(rows).set_index('year')
        t.columns = ['Revenue ($m)', 'EBITDA ($m)', 'EBITDA Margin (%)', 'Other Costs ($m)',
                     'Maintenance Capex ($m)', 'Growth Capex ($m)', 'Total Capex ($m)',
                     'Working Capital ($m)', 'Pre-Tax Operating Cash Flow ($m)',
                     'Reference Rate (%)']
        for c in ('EBITDA Margin (%)', 'Reference Rate (%)'):
            t[c] = t[c] * 100
        st.dataframe(t, width='stretch', column_config={
            c: st.column_config.NumberColumn(c, format='%.2f') for c in t.columns})
        note('Operating cash flow pre-tax, pre-financing = EBITDA - other operating cash costs '
             '- capex - working capital investment (sum of backend line items). Taxes and debt '
             'service are path- and structure-specific and are computed by the dated engine.')
        st.caption('✔ Inputs are valid.')
        with st.expander('Technical Details'):
            st.write(f'Economic fingerprint: {fmt.short(fc.economic_fingerprint(a_))}')
        if s.input_mode != 'synthetic_example':
            forecast_confirmation_panel(s)
    except fc.ForecastError as e:
        st.error('Forecast incomplete or invalid; the backend will not run until fixed:')
        st.write(pd.DataFrame({'problem': e.problems}))


def forecast_confirmation_panel(s):
    from .documents_page import analyst
    st.subheader('Confirm the Shared Forecast')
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
    if st.button('Confirm This Forecast for Both Deals', key='confirm_forecast',
                 type='primary'):
        if not analyst():
            st.error('Enter your name in the sidebar first.')
        else:
            s.confirm_forecast(analyst())
            st.rerun()


def _num(col, label, value, key):
    v = col.number_input(label, value=None if value is None else float(value), key=key,
                         format=st.num(label))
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
    st.subheader('Pre-Execution Checklist')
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
    st.header('Simulation and Run')
    note(sim.PRESET_NOTE)
    st_ = s.settings
    cur = next((n for n, c in sim.PRESETS.items() if c == st_['path_count']), 'Custom')
    names = list(sim.PRESETS) + ['Custom']
    preset = st.radio('How Many Simulated Paths?', names, index=names.index(cur), horizontal=True,
                      key=k('preset'), format_func=st.option)
    if preset != 'Custom':
        st_['path_count'] = sim.PRESETS[preset]
        st.caption(sim.PRESET_TEXT[preset])
    else:
        st_['path_count'] = int(st.number_input('Path Count (2 to 20,000)', 2, 20000,
                                                int(st_['path_count']), key=k('pcount')))
    st.markdown('**Forecast Uncertainty**')
    a, b, c, d = st.columns(4)
    v = st_['volatility']
    v['revenue'] = _slider(a, 'Revenue Volatility', 0.0, 0.5, v['revenue'], 0.005, k('vr'),
                           'Annual revenue log-volatility (decimal; 0.10 = 10%).')
    v['ebitda_margin'] = _slider(b, 'EBITDA Margin Volatility', 0.0, 0.2, v['ebitda_margin'],
                                 0.0025, k('vm'), 'Annual shock to the margin, absolute decimal.',
                                 '%.4f')
    v['reference_rate'] = _slider(c, 'Reference Rate Volatility', 0.0, 0.05,
                                  v['reference_rate'], 0.0005, k('vx'),
                                  'Annual shock to the reference rate, absolute decimal.',
                                  '%.4f')
    st_['persistence'] = _slider(d, 'Persistence', 0.0, 0.95, st_['persistence'], 0.05, k('rho'),
                                 'How much of a shock carries into the next year '
                                 '(AR(1) coefficient).', '%.2f')
    st.markdown('**Correlation**')
    cm = st_['correlation']
    a, b, c = st.columns(3)
    r_rm = _slider(a, 'Revenue and Margin', -0.95, 0.95, cm[0][1], 0.05, k('crm'), None, '%.2f')
    r_rr = _slider(b, 'Revenue and Rate', -0.95, 0.95, cm[0][2], 0.05, k('crr'), None, '%.2f')
    r_mr = _slider(c, 'Margin and Rate', -0.95, 0.95, cm[1][2], 0.05, k('cmr'), None, '%.2f')
    st_['correlation'] = [[1.0, r_rm, r_rr], [r_rm, 1.0, r_mr], [r_rr, r_mr, 1.0]]
    with st.expander('Advanced Settings'):
        a, b, c, d = st.columns(4)
        st_['seed'] = int(a.number_input('Random Seed', 0, 2 ** 31 - 1, int(st_['seed']),
                                         key=k('seed'), help='Same seed and inputs reproduce '
                                                             'the same paths exactly.'))
        st_['workers'] = b.selectbox('Parallel Workers', [1, 2, 4],
                                     index=[1, 2, 4].index(st_['workers']), key=k('workers'),
                                     help='Deterministic: results do not depend on this.',
                                         format_func=st.option)
        st_['ledger_period_months'] = c.selectbox('Ledger Resolution (Months)', [1, 3],
                                                  index=[1, 3].index(
                                                      st_['ledger_period_months']),
                                                  key=k('ledger'), format_func=st.option)
        st_['bootstrap_resamples'] = int(d.number_input('Bootstrap Resamples', 100, 5000,
                                                        int(st_['bootstrap_resamples']),
                                                        key=k('boot')))
        st.markdown('Intra-year shocks')
        a, b, c, d = st.columns(4)
        iv = st_['intra_year']['volatility']
        iv['revenue'] = _slider(a, 'Intra-Year Revenue Volatility', 0.0, 0.3, iv['revenue'],
                                0.005, k('ivr'))
        iv['ebitda_margin'] = _slider(b, 'Intra-Year Margin Volatility', 0.0, 0.2,
                                      iv['ebitda_margin'], 0.0025, k('ivm'), None, '%.4f')
        iv['reference_rate'] = _slider(c, 'Intra-Year Rate Volatility', 0.0, 0.05,
                                       iv['reference_rate'], 0.0005, k('ivx'), None, '%.4f')
        st_['intra_year']['persistence'] = _slider(d, 'Intra-Year Persistence', 0.0, 0.95,
                                                   st_['intra_year']['persistence'], 0.05,
                                                   k('irho'), None, '%.2f')
        a, b = st.columns(2)
        st_['recovery_delay_months'] = int(a.number_input('Recovery Delay (Months)', 0, 120,
                                                          int(st_['recovery_delay_months']),
                                                          key=k('rdel')))
        disc = b.number_input('Discount Rate for Recoveries (%, 0 = None)', 0.0, 100.0,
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
    with st.expander('Readiness Checklist', expanded=not prepared.ready):
        checklist(prepared)
    with st.expander('Technical Details'):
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
    st.disclosure('**EXECUTED FINANCING PROVISIONS ONLY.** ' + cov['statement'] + '\n\n'
                  + service.MODEL_NOTE,
                  'Synthetic data. Model estimates, not ratings. Covenants are not simulated here.')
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


def results_kpis(r):
    """Headline figures of the run on screen (read from the backend-derived report rows)."""
    rows = {x['metric']: x for x in report.summary_rows(r)}

    def pick(prefix):
        return next((x for m, x in rows.items() if m.startswith(prefix)), None)

    items = []
    for title, prefix in (('Default Frequency', 'Model-implied borrower default frequency'),
                          ('Loss Given Default', 'Exposure-weighted LGD'),
                          ('Borrower Expected Loss', 'Borrower claim expected loss'),
                          ('Lender Expected Loss', 'Lender expected loss')):
        x = pick(prefix)
        if x is None:
            continue
        unit = '' if x['unit'] == '%' else '$'
        end = '' if x['unit'] == '%' else 'm'
        a, b = (('n/a' if x[k_] is None else unit + fmt.by_unit(x[k_], x['unit']) + end)
                for k_ in ('deal_a', 'deal_b'))
        d = None if x['difference'] is None else \
            fmt.by_unit(x['difference'], x['difference_unit'], True) + ' vs Deal A'
        items.append((title, b, d, f'Deal B is shown. Deal A: {a}.'))
    if items:
        st.kpis(items)
    n = r.risk_a['path_count']
    done = [f'{lab}: {risk["status_counts"].get("defaulted", 0):,} of {n:,} paths defaulted'
            for lab, risk in (('Deal A', r.risk_a), ('Deal B', r.risk_b))]
    st.caption('Figures are Deal B, with the change from Deal A.')
    st.caption(' · '.join(done))


def lender_return_section(r):
    """Lender IRR of both deals, OID and upfront fees included. On request: it replays every path."""
    st.subheader('Lender Return')
    n = r.risk_a['path_count']
    if getattr(r, 'returns', None) is None:
        st.caption(f'Replays all {n:,} paths for both deals, about {max(1, round(n * 0.05)):,} '
                   'seconds.')
        if not st.button('Calculate Lender IRR', key='calc_irr', type='primary'):
            return
        bar = st.progress(0.0, text='Replaying paths')
        service.lender_returns(r, progress=lambda p: bar.progress(min(1.0, p)))
        st.rerun()                                 # redraw the page with the result
    ret = service.lender_returns(r)
    a, b = ret['deal_a']['summary'], ret['deal_b']['summary']

    def change(key):
        return None if a[key] is None or b[key] is None else \
            fmt.pp(b[key] - a[key], 2) + ' vs Deal A'
    st.kpis([('Median IRR', fmt.pct(b['median'], 2), change('median'),
              f'Deal B is shown. Deal A: {fmt.pct(a["median"], 2)}.'),
             ('Average IRR', fmt.pct(b['mean'], 2), change('mean'),
              f'Deal B is shown. Deal A: {fmt.pct(a["mean"], 2)}.'),
             ('Worst 5% of Paths', fmt.pct(b['p5'], 2), change('p5'),
              f'IRR at the 5th percentile. Deal A: {fmt.pct(a["p5"], 2)}.'),
             ('Chance of a Loss', fmt.pct(b['negative_share'], 1), change('negative_share'),
              f'Share of paths with a negative IRR. Deal A: {fmt.pct(a["negative_share"], 1)}.')])
    df = pd.DataFrame([dict(deal=lab, irr=x['irr']) for lab, k_ in (('Deal A', 'deal_a'),
                                                                    ('Deal B', 'deal_b'))
                       for x in ret[k_]['paths'] if x['irr'] is not None])
    if len(df):
        ch = alt.Chart(df).mark_bar(opacity=0.65).encode(
            x=alt.X('irr:Q', bin=alt.Bin(maxbins=45), title='Lender IRR',
                    axis=alt.Axis(format='.0%')),
            y=alt.Y('count():Q', stack=None, title='Paths'),
            color=alt.Color('deal:N', title=None, scale=alt.Scale(range=['#6b7694', '#4f9dff'])))
        st.altair_chart(ch.properties(height=240))
    st.dataframe(pd.DataFrame([dict(
        deal=lab, multiple=x['multiple'], irr_defined=x['defined'],
        no_single_irr=x['paths'] - x['defined'],
        valued_at_horizon=x['valued_at_horizon_paths']) for lab, x in (('Deal A', a),
                                                                       ('Deal B', b))]),
        hide_index=True)
    note('Annual effective IRR on dated cash flows (actual days over 365), after OID and upfront '
         'fees. Loans still outstanding at the horizon are valued at the principal owed: a '
         'valuation convention, not a repayment, and it flatters a weak borrower.')


def page_results(s):
    st.header('Risk Comparison: Deal A vs Deal B')
    if not stale_banner(s):
        return
    r = s.run
    results_kpis(r)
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
    if r.comparison_refusal:
        st.error('Paired comparison refused by the backend: ' + '; '.join(r.comparison_refusal))
    rows = report.summary_rows(r)
    df = pd.DataFrame([dict(
        Metric=x['metric'], Population=x['population'], Unit=x['unit'],
        **{'Deal A': fmt.by_unit(x['deal_a'], x['unit']),
           'Deal B': fmt.by_unit(x['deal_b'], x['unit']),
           'Difference (B - A)': fmt.by_unit(x['difference'], x['difference_unit'], True)})
        for x in rows])
    st.subheader('Summary')
    st.dataframe(df, width='stretch', hide_index=True)
    source = {x['metric']: x['difference_source'] if x['difference'] is not None else x['reason']
              for x in rows}
    note('Where each difference comes from: ' + '; '.join(f'{m}: {t}' for m, t in source.items()
                                                          if t) + '.')
    remedies_panel.results(r)
    lender_return_section(r)
    st.subheader('Expected Loss Breakdown')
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
        x=alt.X(f'{x}:O', title='Fiscal Year'),
        y=alt.Y(f'{y}:Q', title=title, axis=alt.Axis(format=yfmt) if yfmt else alt.Axis()),
        color=alt.Color(f'{color}:N', title=None, scale=alt.Scale(range=['#6b7694', '#4f9dff'])),
        tooltip=[x, color, alt.Tooltip(y, format=yfmt or ',.3f')])
    return ch.properties(height=240)


def charts(r):
    ta, tb = report.timing_series(r.risk_a), report.timing_series(r.risk_b)
    st.subheader('Default Timing')
    c1, c2 = st.columns(2)
    if ta['cumulative_frequency'] and tb['cumulative_frequency']:
        df = pd.DataFrame([dict(fy=fy, deal=lab, cum=v) for lab, t in (('Deal A', ta),
                                                                       ('Deal B', tb))
                           for fy, v in zip(t['fiscal_years'], t['cumulative_frequency'])])
        st.altair_chart(at=c1, chart=_line(df, 'fy', 'cum', 'deal', 'Cumulative Default Frequency', '.0%'),
                        width='stretch')
    if ta['count'] is not None:
        df = pd.DataFrame([dict(fy=fy, deal=lab, kind=kind.title(), n=v) for lab, t in
                           (('Deal A', ta), ('Deal B', tb))
                           for kind in ('payment', 'maturity')
                           for fy, v in zip(t['fiscal_years'], t[kind] or [])])
        ch = alt.Chart(df).mark_bar().encode(
            x=alt.X('fy:O', title='Fiscal Year'), y=alt.Y('n:Q', title='Defaults'),
            color=alt.Color('kind:N', title='Default Type',
                            scale=alt.Scale(range=['#6b7694', '#4f9dff'])),
            column=alt.Column('deal:N', title=None), tooltip=['deal', 'fy', 'kind', 'n'])
        st.altair_chart(at=c2, chart=ch.properties(height=200, width=150))
    e = (r.comparison or {}).get('alternatives', [None])[0]
    if e:
        st.subheader('Default Migration')
        mig = e['borrower_default_migration']
        t = mig['table']
        a, b = st.columns([1, 2])
        st.dataframe(at=a, df=pd.DataFrame([[t['n00'], t['n01']], [t['n10'], t['n11']]],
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
            st.subheader('Change in Loss, Deal B Less Deal A')
            cols = st.columns(2)
            for col, lvl in zip(cols, ('borrower', 'lender')):
                d = losses['incremental_loss_distribution'][lvl]
                h = (d.get('histogram') or {}).get('value')
                if h:
                    edges, counts = h['bin_edges'], h['counts']
                    df = pd.DataFrame(dict(lo=edges[:-1], hi=edges[1:], n=counts))
                    ch = alt.Chart(df).mark_bar(color='#8b7cf6').encode(
                        x=alt.X('lo:Q', bin='binned', title=f'{lvl.title()} Loss Change ($m)'),
                        x2='hi:Q', y=alt.Y('n:Q', title='Paths'))
                    st.altair_chart(at=col, chart=ch.properties(height=200), width='stretch')
                col.caption(f'{lvl.title()} loss rose on {d.get("increased")} paths and fell on '
                            f'{d.get("decreased")}.')
            unc = losses['uncertainty']
            urow = []
            for kk in ('borrower_expected_loss', 'lender_expected_loss'):
                u = unc[kk]
                iv = (u.get('interval') or {}).get('value') or {}
                urow.append(dict(metric=kk.replace('_', ' '), estimate=u['estimate'],
                                 lower=iv.get('lower'), upper=iv.get('upper'),
                                 method=iv.get('method')))
            st.markdown('**Confidence Interval for the Change in Expected Loss**')
            st.dataframe(pd.DataFrame(urow), width='stretch', hide_index=True)
    st.subheader('Facility Results')
    fr = report.facility_rows(r.risk_a, 'Deal A') + report.facility_rows(r.risk_b, 'Deal B')
    if fr:
        st.dataframe(pd.DataFrame(fr), width='stretch', hide_index=True)
        note('conditional_ead on borrower-default paths (USD m); expected_loss = borrower claim '
             'EL of the facility; lender_expected_loss = lender share only.')
    st.subheader('Simulation Uncertainty')
    iv = [dict(deal=lab, **x) for lab, rk in (('Deal A', r.risk_a), ('Deal B', r.risk_b))
          for x in report.intervals(rk)]
    for x in iv:                                # default and loss RATES are shown in percent
        share = any(t in x['metric'] for t in ('frequency', 'lgd', 'pd '))
        for c in ('estimate', 'lower', 'upper'):
            x[c] = None if x.get(c) is None else (fmt.pct if share else fmt.money)(x[c])
    st.dataframe(pd.DataFrame(iv), width='stretch', hide_index=True)


# ------------------------------------------------------------------ 6 attribution
def page_attribution(s):
    from . import analysis_pages, cov_compare_page
    from .. import covenants as cv
    has_cov = s.cov.has_covenants('A') or s.cov.has_covenants('B')
    if s.run is not None and has_cov:
        m = cv.comparison_mode(s.cov, s.run.prepared)
        modes = ['Financing comparison', 'Covenant comparison']
        st.header('Comparison and Attribution')
        mode = st.radio('Analysis Mode', modes, horizontal=True, key='cmp_mode',
                        index=1 if m['isolated_covenant_comparison'] else 0, format_func=st.option)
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
        st.text_input('Your Name', key='analyst')
        st.radio('Section', PAGES, key='page', label_visibility='collapsed',
                 format_func=lambda p: st.title_case(p) + (f'  {marks[p]}' if p in marks else ''),
                 on_change=lambda: st.session_state.update(aasc_open=False))
        from . import aasc_page
        st.button('Analyst Forecast Workspace', key='sidebar_aasc',
                  on_click=aasc_page.open_aasc, width='stretch', disabled=aasc_open,
                  help='Preview-only area: versioned bear / base / bull forecast, import, '
                       'probability anchors. Does not change any result.')
        st.caption('✔ Done  ○ To Do  ⚠ Review  – Optional')
        with st.expander('About'):
            st.caption(f'Engine {MODEL_VERSION}, {RISK_VERSION}. Workspace {WORKSPACE_VERSION}. '
                       'Results are model-implied under stated assumptions; not ratings or '
                       'calibrated probabilities.')
