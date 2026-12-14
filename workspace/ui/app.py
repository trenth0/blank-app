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

PAGES = ('1. Deal documents', '2. Operating forecast', '3. Financing structure',
         '4. Simulation', '5. Risk comparison', '6. Attribution', '7. Path audit',
         '8. Export and reproducibility')

CSS = """
<style>
h1 {font-size: 1.45rem !important; font-weight: 600 !important; margin-bottom: 0.2rem;}
h2 {font-size: 1.15rem !important; font-weight: 600 !important;}
h3 {font-size: 1.0rem !important; font-weight: 600 !important;}
[data-testid="stMetricValue"] {font-size: 1.05rem; font-variant-numeric: tabular-nums;}
[data-testid="stDataFrame"] {font-variant-numeric: tabular-nums;}
.ws-header {border: 1px solid #d6dbe2; background: #f7f8fa; padding: 0.45rem 0.8rem;
            font-size: 0.82rem; line-height: 1.5; margin-bottom: 0.6rem;}
.ws-header b {color: #1f3a5f;}
.ws-tag {display: inline-block; padding: 0 0.35rem; border: 1px solid #9aa5b4;
         font-size: 0.72rem; margin-left: 0.25rem;}
.ws-stale {border-left: 4px solid #b26b00; background: #fff7e8; padding: 0.5rem 0.8rem;}
.ws-note {color: #4a5361; font-size: 0.8rem;}
</style>
"""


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
        f'<span class="ws-tag">{"synthetic example" if s.input_mode == "synthetic_example" else "user inputs"}</span><br>'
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
        st.success(f'Economic inputs valid (economic fingerprint '
                   f'{fmt.short(fc.economic_fingerprint(a_))}).')
        if s.input_mode != 'synthetic_example':
            s.acknowledgements['forecast_confirmed'] = st.checkbox(
                'I confirm this shared operating forecast for BOTH financing structures',
                value=s.acknowledgements.get('forecast_confirmed', False), key=k('fconf'))
    except fc.ForecastError as e:
        st.error('Forecast incomplete or invalid; the backend will not run until fixed:')
        st.write(pd.DataFrame({'problem': e.problems}))


def _num(col, label, value, key):
    v = col.number_input(label, value=None if value is None else float(value), key=key,
                         format='%.4f')
    return None if v is None else float(v)


def _int(col, label, value, key):
    v = col.number_input(label, value=None if value is None else int(value), step=1, key=key)
    return None if v is None else int(v)


# ------------------------------------------------------------------ 3 financing
FAC_COLS = [kk for kk, _, _, _ in deals.FACILITY_FIELDS]


def deal_editor(s, which):
    d = s.deal_a if which == 'A' else s.deal_b
    labels = {kk: f'{lab} [{unit}]' for kk, lab, unit, _ in deals.FACILITY_FIELDS}
    df = pd.DataFrame(d['facilities'], columns=FAC_COLS).rename(columns=labels)
    cfg = {labels['type']: st.column_config.SelectboxColumn(labels['type'],
                                                            options=['term_loan', 'revolver']),
           labels['day_count']: st.column_config.SelectboxColumn(labels['day_count'],
                                                                 options=list(deals.DAY_COUNTS))}
    for kk, _, unit, _ in deals.FACILITY_FIELDS:
        if unit in ('decimal',):
            cfg[labels[kk]] = st.column_config.NumberColumn(labels[kk], format='%.5f')
        elif unit == 'USD m':
            cfg[labels[kk]] = st.column_config.NumberColumn(labels[kk], format='%.2f')
    st.markdown(f'**Facilities** (rows can be added or removed; facility type and id are '
                f'fixed per row). Source: {d.get("source")}')
    ed = st.data_editor(df, num_rows='dynamic', key=k(f'fac{which}'), width='stretch',
                        column_config=cfg, hide_index=True)
    inv = {v: kk for kk, v in labels.items()}
    rows = []
    for _, r in ed.iterrows():
        row = {}
        for c, v in r.items():
            kk = inv[c]
            if v is None or (not isinstance(v, str) and pd.isna(v)):
                row[kk] = None
            elif kk in ('maturity_years', 'repayment_priority', 'recovery_priority',
                        'interest_frequency_months', 'reset_frequency_months',
                        'replacement_term_years'):
                row[kk] = int(v)
            elif kk in ('sweep_eligible', 'replacement_renew'):
                row[kk] = bool(v)
            elif kk in ('id', 'label', 'type', 'day_count'):
                row[kk] = str(v)
            else:
                row[kk] = float(v)
        rows.append(row)
    d['facilities'] = rows
    st.markdown('**Structure-level terms**')
    cols = st.columns(len(deals.STRUCTURE_FIELDS))
    opts = dict(sweep_method=[None, 'excess_cash_flow', 'cash_balance', 'none'],
                repay_revolver_from_excess_cash=[None, True, False],
                maturity_funding_method=[None, 'refinancing_first', 'cash_first'],
                maturity_shortfall_treatment=[None, 'all_or_nothing', 'partial_closing'])
    for col, (kk, lab, unit) in zip(cols, deals.STRUCTURE_FIELDS):
        if kk in opts:
            cur = d['structure'].get(kk)
            d['structure'][kk] = col.selectbox(lab, opts[kk], index=opts[kk].index(cur)
                                               if cur in opts[kk] else 0, key=k(f'{which}{kk}'))
        else:
            d['structure'][kk] = _num(col, f'{lab} [{unit}]', d['structure'].get(kk),
                                      k(f'{which}{kk}'))
    st.markdown('**Dated reporting and sweep timing**')
    cols = st.columns(len(deals.TIMING_FIELDS))
    for col, (kk, lab, unit) in zip(cols, deals.TIMING_FIELDS):
        d['timing'][kk] = _int(col, f'{lab} [{unit}]', d['timing'].get(kk), k(f'{which}{kk}'))
    info = d.get('information_only') or []
    if info:
        st.markdown('**Provisions represented for information only (NOT executed by V0.6.5)**')
        st.dataframe(pd.DataFrame(info), width='stretch', hide_index=True)
    up = st.file_uploader(f'Load a structured contract file into Deal {which} (workspace deal '
                          'export, financing block or contract schema JSON)', type=['json'],
                          key=k(f'up{which}'))
    if up is not None and st.button(f'Import into Deal {which}', key=k(f'imp{which}')):
        try:
            new = deals.deal_from_json(json.loads(up.getvalue().decode('utf-8')),
                                       'deal_a' if which == 'A' else 'deal_b', d['name'],
                                       int(s.forecast['horizon_years']))
            if which == 'A':
                s.deal_a = new
            else:
                s.deal_b = new
            s.input_mode = 'manual'
            bump()
            st.rerun()
        except (deals.DealError, ValueError) as e:
            st.error('Import refused: ' + '; '.join(getattr(e, 'problems', [str(e)])))
    miss = deals.missing_fields(d)
    if miss:
        st.warning(f'Deal {which}: {len(miss)} required input(s) missing: ' + '; '.join(miss[:10]))


def page_financing(s):
    st.header('Financing structures')
    note('Deal A is the baseline; Deal B the alternative. Both run on the same verified '
         'economic paths. Terms map to the backend contract schema; Deal B is a child version '
         'of Deal A built with typed change requests. Unsupported provisions are shown as '
         'information and never executed.')
    c1, c2, c3 = st.columns(3)
    if c1.button('Copy Deal A to Deal B', key='copyab'):
        s.copy_a_to_b()
        bump()
        st.rerun()
    if c2.button('Reset both to the synthetic demonstration', key='resetfin'):
        s.deal_a = deals.synthetic_deal_a()
        s.load_synthetic_example()
        bump()
        st.rerun()
    ta, tb, tc, td = st.tabs(['Deal A - baseline', 'Deal B - alternative',
                              'Differences (A vs B)', 'Conventions and dependencies'])
    with ta:
        deal_editor(s, 'A')
    with tb:
        deal_editor(s, 'B')
    prepared = None
    try:
        prepared = s.prepare()
    except (fc.ForecastError, sim.SimulationError) as e:
        st.info('Prepare the forecast and simulation settings first: ' + str(e)[:300])
    with tc:
        if prepared and prepared.version_a and prepared.version_b:
            rows = deals.term_differences(prepared.version_a, prepared.version_b)
            if rows:
                st.dataframe(pd.DataFrame(rows), width='stretch', hide_index=True)
            else:
                st.info('Deal B has the same contract terms as Deal A.')
            ok, why = prepared.attribution_availability()
            if prepared.alt:
                st.markdown('**Typed change groups (used by attribution):** ' + ', '.join(
                    g.id for g in prepared.alt['groups']) if prepared.alt['groups'] else
                    'none')
            if not ok:
                st.caption('Attribution availability: ' + '; '.join(why))
        else:
            st.info('Differences appear once both deals validate.')
    with td:
        conventions_panel(s)
        dependency_panel(s, prepared)
    if prepared:
        checklist(prepared)


def conventions_panel(s):
    st.markdown('**Execution conventions** (modelling conventions the contract does not '
                'state; each must be explicitly accepted, never assumed). Shared by both deals '
                '(a paired comparison needs identical conventions).')
    for c in deals.convention_catalogue():
        cur = s.conventions.get(c['key'])
        a, b, cc = st.columns([3, 1, 2])
        a.markdown(f'`{c["key"]}` = `{c["value"]}`  \n<span class="ws-note">{c["text"]}</span>',
                   unsafe_allow_html=True)
        acc = b.checkbox('Accepted', value=cur is not None, key=k(f'conv{c["key"]}'))
        who = cc.text_input('Accepted by / reason', value=(f'{cur["accepted_by"]} / '
                                                         f'{cur["reason"]}' if cur else ''),
                            key=k(f'convw{c["key"]}'))
        if acc and who.strip():
            by, _, why = who.partition('/')
            s.conventions[c['key']] = dict(value=c['value'], accepted_by=by.strip() or 'analyst',
                                           reason=why.strip() or 'accepted in workspace')
        elif acc:
            cc.caption('Enter "name / reason" to record the acceptance.')
            s.conventions.pop(c['key'], None)
        else:
            s.conventions.pop(c['key'], None)


def dependency_panel(s, prepared):
    st.markdown('**Economic dependencies** (raised by the backend when funded debt changes; '
                'opening cash, equity and uses are never adjusted automatically)')
    deps = prepared.alt['open_dependencies'] if prepared and prepared.alt else []
    changed = [g for g in (prepared.alt['groups'] if prepared and prepared.alt else [])
               if g.id.endswith('principal.opening_funded')]
    need = [g.id.split('.')[0] for g in changed]
    if not need and not deps:
        st.caption('No open dependency.')
    for fid in need or (['__structure__'] if deps else []):
        cur = s.resolutions.get(fid)
        st.markdown(f'Dependency for `{fid}` (sources and uses): '
                    + ('**resolved**' if cur else '**open**'))
        a, b, c, d = st.columns(4)
        method = a.selectbox('Method', ['documented_assumption', 'economic_inputs_reconciled'],
                             key=k(f'depm{fid}'))
        analyst = b.text_input('Analyst', value=(cur or {}).get('analyst', ''), key=k(f'depa{fid}'))
        reason = c.text_input('Reason', value=(cur or {}).get('reason', ''), key=k(f'depr{fid}'))
        assumption = d.text_input('Documented assumption (required for that method)',
                                  value=(cur or {}).get('assumption', ''), key=k(f'depx{fid}'))
        if st.button(f'Record resolution for {fid}', key=k(f'depb{fid}')):
            if not analyst.strip() or not reason.strip() or (
                    method == 'documented_assumption' and not assumption.strip()):
                st.error('Analyst, reason and (for a documented assumption) the assumption '
                         'are required.')
            else:
                res = dict(method=method, analyst=analyst.strip(), reason=reason.strip(),
                           economic_inputs_fingerprint=s.path_context().economic_fingerprint)
                if method == 'documented_assumption':
                    res['assumption'] = assumption.strip()
                s.resolutions[fid] = res
                st.rerun()
    s.acknowledgements['dependencies'] = st.checkbox(
        'Acknowledge open dependencies instead of resolving them (results become a labelled '
        'partial-contract illustration)', value=s.acknowledgements.get('dependencies', False),
        key=k('ackdep'))


def checklist(prepared):
    st.subheader('Pre-execution checklist')
    df = pd.DataFrame(prepared.checklist)
    st.dataframe(df, width='stretch', hide_index=True)
    if prepared.ready:
        st.success('Ready for execution on the Simulation page.')
    else:
        st.error('Execution blocked until the blocked items are resolved.')


# ------------------------------------------------------------------ 4 simulation
def page_simulation(s):
    st.header('Stochastic simulation configuration')
    note(sim.PRESET_NOTE)
    st_ = s.settings
    a, b, c, d = st.columns(4)
    preset = a.selectbox('Preset', ['(custom)'] + list(sim.PRESETS), key=k('preset'))
    if preset != '(custom)' and sim.PRESETS[preset] != st_['path_count']:
        st_['path_count'] = sim.PRESETS[preset]
    st_['path_count'] = int(b.number_input('Path count', 2, 20000, int(st_['path_count']),
                                           key=k(f'pc{st_["path_count"]}')))
    st_['seed'] = int(c.number_input('Random seed', 0, 2 ** 31 - 1, int(st_['seed']),
                                     key=k('seed')))
    st_['workers'] = d.selectbox('Workers (deterministic chunks)', [1, 2, 4],
                                 index=[1, 2, 4].index(st_['workers']), key=k('workers'))
    if st_['path_count'] >= 5000:
        st.warning('Large run: about 18 s per 1,000 paths per structure on one worker was '
                   'measured in the backend benchmarks (docs/V065_BENCHMARKS.md).')
    st.markdown('**Annual latent shocks** (decimals: revenue log-volatility, margin and rate '
                'shocks in absolute decimal units)')
    a, b, c, d = st.columns(4)
    v = st_['volatility']
    v['revenue'] = a.number_input('Revenue volatility', 0.0, 2.0, float(v['revenue']),
                                  format='%.4f', key=k('vr'))
    v['ebitda_margin'] = b.number_input('EBITDA margin volatility', 0.0, 1.0,
                                        float(v['ebitda_margin']), format='%.4f', key=k('vm'))
    v['reference_rate'] = c.number_input('Reference rate volatility', 0.0, 0.5,
                                         float(v['reference_rate']), format='%.4f', key=k('vx'))
    st_['persistence'] = d.number_input('Persistence (AR(1) rho)', 0.0, 0.99,
                                        float(st_['persistence']), format='%.3f', key=k('rho'))
    corr = pd.DataFrame(st_['correlation'], index=['revenue', 'margin', 'rate'],
                        columns=['revenue', 'margin', 'rate'])
    st.caption('Correlation of latent shocks (symmetric, unit diagonal, positive '
               'semidefinite; validated by the backend, never repaired)')
    ce = st.data_editor(corr, key=k('corr'))
    st_['correlation'] = [[float(x) for x in row] for row in ce.values.tolist()]
    st.markdown('**Intra-year shocks** (V065-PATHS-1)')
    a, b, c, d = st.columns(4)
    iv = st_['intra_year']['volatility']
    iv['revenue'] = a.number_input('Intra-year revenue volatility', 0.0, 1.0, float(iv['revenue']),
                                   format='%.4f', key=k('ivr'))
    iv['ebitda_margin'] = b.number_input('Intra-year margin volatility', 0.0, 1.0,
                                         float(iv['ebitda_margin']), format='%.4f', key=k('ivm'))
    iv['reference_rate'] = c.number_input('Intra-year rate volatility', 0.0, 0.5,
                                          float(iv['reference_rate']), format='%.4f', key=k('ivx'))
    st_['intra_year']['persistence'] = d.number_input(
        'Intra-year persistence', 0.0, 0.99, float(st_['intra_year']['persistence']),
        format='%.3f', key=k('irho'))
    st.markdown('**Execution, recovery timing and reporting**')
    a, b, c, d = st.columns(4)
    st_['ledger_period_months'] = a.selectbox('Ledger resolution [months]', [1, 3],
                                              index=[1, 3].index(st_['ledger_period_months']),
                                              key=k('ledger'))
    st_['recovery_delay_months'] = int(b.number_input('Recovery delay [months]', 0, 120,
                                                      int(st_['recovery_delay_months']),
                                                      key=k('rdel')))
    disc = c.number_input('Fixed discount rate [decimal; 0 = none shown]', 0.0, 1.0,
                          float(st_['discount_rate'] or 0.0), format='%.4f', key=k('disc'))
    st_['discount_rate'] = None if disc == 0.0 else float(disc)
    st_['bootstrap_resamples'] = int(d.number_input('Bootstrap resamples', 100, 5000,
                                                    int(st_['bootstrap_resamples']),
                                                    key=k('boot')))
    with st.expander('Chosen settings (exact values passed to the backend)'):
        try:
            st.json(dict(annual=sim.annual_settings(st_), intra_year=sim.intra_settings(st_),
                         ledger_period_months=st_['ledger_period_months'],
                         recovery=service.recovery_settings(s.forecast, st_),
                         workers=st_['workers']))
        except (KeyError, TypeError, ValueError):
            st.info('Recovery valuation inputs are incomplete (Operating forecast page); the '
                    'settings are shown once they are entered.')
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
        st.error(f'Backend refused the economic inputs: {e}')
        return
    checklist(prepared)
    with st.expander('Advanced provenance (actual fingerprints)'):
        st.json(dict(paths=s.paths.identities() if s.paths else None,
                     contracts=prepared.identities()))
    if st.button('Run both structures on the same paths', type='primary',
                 disabled=not prepared.ready, key='run'):
        bar = st.progress(0.0, text='Starting')
        try:
            _, run = s.execute(progress=lambda p, t: bar.progress(p, text=t))
            bar.progress(1.0, text=f'Done in {run.seconds:.1f} s')
            st.success('Live backend run complete. Open "5. Risk comparison".')
        except Exception as e:                       # backend refusals shown verbatim
            st.error(f'Backend refused the run: {e}')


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


def _line(df, x, y, color, title, yfmt=None):
    ch = alt.Chart(df).mark_line(point=True).encode(
        x=alt.X(f'{x}:O', title='Fiscal year'),
        y=alt.Y(f'{y}:Q', title=title, axis=alt.Axis(format=yfmt) if yfmt else alt.Axis()),
        color=alt.Color(f'{color}:N', scale=alt.Scale(range=['#1f3a5f', '#b26b00'])),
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
                            scale=alt.Scale(range=['#1f3a5f', '#9aa5b4'])),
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
                    ch = alt.Chart(df).mark_bar(color='#1f3a5f').encode(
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
    from . import analysis_pages
    analysis_pages.attribution(s)


def page_audit(s):
    from . import analysis_pages
    analysis_pages.audit(s)


def page_export(s):
    from . import analysis_pages
    analysis_pages.export_page(s)


def main():
    st.set_page_config(page_title='Credit Structuring Workspace', layout='wide')
    st.markdown(CSS, unsafe_allow_html=True)
    s = ws()
    with st.sidebar:
        st.markdown('**Credit Structuring Workspace**')
        page = st.radio('Section', PAGES, key='page', label_visibility='collapsed')
        st.caption('Analyst workspace V0.1 on the accepted V0.6.5 backend. Synthetic data only. '
                   'Results are model-implied under stated assumptions; not ratings or '
                   'calibrated probabilities.')
    header(s)
    {PAGES[0]: page_documents, PAGES[1]: page_forecast, PAGES[2]: page_financing,
     PAGES[3]: page_simulation, PAGES[4]: page_results, PAGES[5]: page_attribution,
     PAGES[6]: page_audit, PAGES[7]: page_export}[page](s)
