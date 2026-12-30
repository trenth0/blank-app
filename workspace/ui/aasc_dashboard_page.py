"""Opt-in AASC underwriting dashboard (Tranche V-A).

Read-only analyst views over contractual evaluation records (credit_engine.aasc.contractual):
1 integrated workflow (forecast, marginal distributions, correlation matrix, persistence,
operating scenarios, contract, lender economics); 2 path inspection (full canonical replay of
one path); 3 credit risk (default frequency with Wilson intervals, EAD / LGD on the default set,
EL); 4 lender economics (IRR, NPV, multiples, hurdle achievement); 5 term-sheet editor with a
same-path comparison; 6 financing-only Shapley waterfall; 7 saved evaluations (workspace
package, CURRENT / HISTORICAL); 8 population-level comparison with the legacy stochastic (V0.4)
pathway; 9 opt-in comprehensive (marginal, dependence, persistence and financing) exact Shapley
attribution of SENSITIVITY COUNTERFACTUALS (Tranche V-B). Every chart has a text alternative (data
table) and names its population.
Synthetic data only; model-implied results; nothing here changes a calculation.
"""
import copy
import json
import math
from pathlib import Path

import altair as alt
import pandas as pd

from credit_engine.aasc.contractual import AascCreditError, attribute_structures
from credit_engine.aasc.contractual.analytics import (SYNTHETIC, authority, credit_chart_data,
                                                      hurdle_curve, inspect_path,
                                                      return_chart_data, waterfall)
from credit_engine.aasc.contractual import comprehensive as CMP
from credit_engine.aasc.contractual.compare import compare_records, comparison_status
from credit_engine.aasc.contractual.evaluate import evaluate
from credit_engine.aasc.contractual.legacy import legacy_comparison
from credit_engine.aasc.contractual.terms import EDITABLE_FIELDS, edit_contract, edit_groups
from workspace.aasc_state import AascError

from .aasc_credit_page import show_comparison
from . import kit as st

ROOT = Path(__file__).resolve().parents[2]
NOTICE = ('UNDERWRITING DASHBOARD (opt-in, Tranche V-A): analyst views of contractual '
          'evaluations of a SYNTHETIC borrower. Simulated frequencies and model-implied returns '
          'under stated assumptions: not calibrated probabilities of default, ratings, forecasts '
          'or investment advice. Nothing here changes a calculation.')
YEAR = alt.X('year:O', title='Year', axis=alt.Axis(labelAngle=0))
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
    with st.expander('Data Table'):
        st.caption('Chart description: ' + alt_text)
        st.dataframe(table, hide_index=True)


def _cached(rec, what, fn):
    """Numerical views of an immutable record, keyed by its content id (AASC-VA-R01). Copies with
    the same id (a live record and its restored copy) have identical content, so the numbers are
    shared; AUTHORITY and STATUS are never read from the cache: they are computed from the record
    object and the live context at display time (analytics.authority, _status)."""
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


def _ctx_basis(ctx):
    """The live evaluation basis selected in the Contractual evaluation tab (run, bound baseline,
    contract version, return settings), for binding results computed from it."""
    from credit_engine.aasc.contractual.baseline import baseline_fingerprint
    if ctx is None:
        return None
    return dict(run_id=ctx['run'].run_id, baseline_fingerprint=baseline_fingerprint(ctx['b']),
                contract_fingerprint=ctx['cv'].version_fingerprint,
                settings=json.loads(json.dumps(ctx['settings'])))


BASIS_LABELS = (('run_id', 'AASC run'), ('baseline_fingerprint', 'financial baseline'),
                ('contract_fingerprint', 'contract version'),
                ('settings', 'return settings (terminal treatment, discount or hurdle rate)'))


def _basis_changes(stored, ctx):
    now = _ctx_basis(ctx)
    if now is None:
        return ['no current run, baseline and contract are selected in the Contractual '
                'evaluation tab']
    return [f'the {lab} changed since' for k, lab in BASIS_LABELS if now[k] != stored[k]]


def _badge(stt):
    if stt['status'] == 'current':
        st.success('CURRENT: these results match the inputs selected now.')
    else:
        st.error('HISTORICAL: ' + ' | '.join(stt['reasons']))


def dashboard_tab(s, a):
    st.begin()
    st.markdown('## Underwriting Dashboard')       # h2 under the page h1 (heading order)
    st.disclosure(NOTICE, short=None)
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
    names['latest'] = 'Latest Evaluation'
    pick = st.selectbox('Evaluation Shown', options, format_func=names.get, key=_k('view'))
    rec = latest if pick == 'latest' else next(r for r in saved if r.evaluation_id == pick)
    stt = _status(rec, ctx, a)
    _badge(stt)
    if rec.results['status'] != 'complete':
        st.error('The evaluation is not complete: ' + rec.results.get('reason', ''))
        return
    _headline(rec)
    _credit(rec)
    _returns(rec)
    _paths(rec)
    _workflow(rec, ctx, a)
    _editor(rec, stt, ctx, a)
    _attribution(rec, stt, ctx)
    _saved(rec, ctx, a)
    _legacy(rec, stt, ctx)
    _comprehensive(rec, stt, ctx, a)


# ------------------------------------------------------------------ headline figures
def _headline(rec):
    """The figures a credit reader looks for first. Read from the record, nothing computed."""
    u = rec.results['credit']['unconditional']
    b = rec.results['credit']['v05_aggregate']['borrower']
    ret = rec.results['returns']
    irr = (ret['irr'] or {}).get('value') or {}
    hv = (ret['hurdle'] or {}).get('value') or {}
    below = ((hv.get('probability_irr_below') or {}).get('value') or {}).get('estimate')

    def pct(x):
        return 'n/a' if x is None else f'{100 * x:.1f}%'
    n = rec.manifest['source_run']['n_paths']
    items = [('Default Frequency', pct(u['horizon_default_frequency']), None,
              f'Share of the {n:,} simulated paths that default within the horizon.'),
             ('Loss Given Default', pct(b['lgd_exposure_weighted']['value']), None,
              'Exposure-weighted, on the paths that default.'),
             ('Lender Expected Loss', st.usd(u['lender_expected_loss']), None,
              'Average loss on our position across every path.'),
             ('Median Lender IRR', pct(irr.get('median')), None,
              'Half of the paths return more, half less.')]
    if below is not None:
        items.append((f'Below {100 * hv["rate"]:g}% Hurdle', pct(below), None,
                      'Share of paths whose lender IRR is below the hurdle rate.'))
    st.kpis(items)


# ------------------------------------------------------------------ 1 workflow
def _workflow(rec, ctx, a):
    st.subheader('4. Model Inputs')
    m = rec.manifest
    src = m['source_run']
    steps = [('Analyst Forecast', f'version {m["baseline"]["forecast_version"]} '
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
        order = rr['driver_order']
        mat = rr['matrix']
        cells = pd.DataFrame([dict(row=st.label(order[i]), column=st.label(order[j]), correlation=mat[i][j])
                              for i in range(len(order)) for j in range(len(order))])
        heat = alt.Chart(cells).mark_rect().encode(
            x=alt.X('column:N', title=None), y=alt.Y('row:N', title=None),
            color=alt.Color('correlation:Q', scale=alt.Scale(domain=[-1, 1], scheme='blueorange')),
            tooltip=['row', 'column', alt.Tooltip('correlation:Q', format='.3f')]
        ).properties(title='Correlation Matrix', height=280)
        _chart(heat, cells, f'{len(order)} x {len(order)} latent correlation matrix of '
                            + ', '.join(order))
        per = rr['persistence']
        phi = per.get('phi') if isinstance(per, dict) else per
        why = per.get('rationale', '') if isinstance(per, dict) else ''
        st.markdown(f'**Persistence:** {phi}')
        st.caption(f'Persistence phi = {phi} (common stationary AR(1); '
                    f'corr(Z_i,t, Z_j,s) = R_ij phi^|t-s|). Rationale: {why}')
    else:
        st.caption('Correlation matrix and persistence: the source run is not in memory (a '
                   'restored evaluation keeps only fingerprints).')
    st.markdown('**Simulated Operating Ranges**')
    df = _cached(rec, 'fan', lambda: _fan(rec))
    if df.empty:
        st.caption('No stochastic driver: deterministic evaluation.')
        return
    for drv, g in df.groupby('driver'):
        band = alt.Chart(g).mark_area(opacity=0.3).encode(
            x=YEAR, y=alt.Y('p5:Q', title=st.label(drv), axis=alt.Axis(format='.1%')), y2='p95:Q')
        line = alt.Chart(g).mark_line(point=True).encode(x=YEAR, y='median:Q')
        base = alt.Chart(g).mark_line(strokeDash=[4, 3], color='gray').encode(x=YEAR,
                                                                              y='base:Q')
        _chart(alt.layer(band, line, base).properties(title=f'{st.label(drv)}: Median and 90% Range',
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
    st.subheader('3. Path Inspection')
    paths = rec.paths
    filt = st.radio('Show Paths', ['all', 'defaulted', 'not defaulted'], horizontal=True,
                    key=_k('path_filter'), format_func=st.option)
    ids = [p['path_id'] for p in paths
           if filt == 'all' or (p.get('outcome') and
                                (p['outcome']['default_year'] is not None) == (filt == 'defaulted'))]
    if not ids:
        st.info('No path in this group.')
        return
    pid = st.selectbox('Path', ids, key=_k('path'), format_func=st.option)
    try:
        got = _cached(rec, ('path', pid), lambda: inspect_path(rec, pid))
    except AascCreditError as e:
        _problems(e)
        return
    o = got['outcome']
    st.caption(f'{pid} (run path index {got["run_path_index"]}): replay verified = '
               f'{got["verified"]}; authority {authority(rec).upper()}. '
               + got.get('verification', ''))
    if o is None:
        st.error(f'Refused path: {got.get("reason")}')
        return
    irr = got['lender']['irr']
    st.kpis([('Outcome', 'Performing' if o['default_year'] is None else
              f'{st.words(o["default_type"])}'),
             ('Default Year', 'None' if o['default_year'] is None else str(o['default_year'])),
             ('Owed at Default', f'${o["borrower_ead"]:,.1f}m'),
             ('Recovered', f'${o["recovery_value"]:,.1f}m'),
             ('Lender IRR', 'n/a' if irr['irr'] is None else f'{100 * irr["irr"]:.1f}%', None,
              f'IRR status: {st.words(irr["status"])}. Terminal claim resolved: '
              f'{"yes" if got["lender"]["resolved"] else "no"}.')])
    y = pd.DataFrame(got['years'])
    long = y.melt(id_vars=['year'], value_vars=['revenue', 'ebitda', 'cash', 'debt',
                                                'available_liquidity'])
    long['variable'] = [st.label(v) for v in long['variable']]
    _chart(alt.Chart(long).mark_line(point=True).encode(
        x=YEAR, y=alt.Y('value:Q', title='$m'), color=alt.Color('variable:N', title=None),
        tooltip=['year', 'variable', alt.Tooltip('value:Q', format=',.2f')]).properties(
        title='Performance, Liquidity and Debt', height=320),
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
    st.markdown('**Lender Cash Flows ($m)**')
    st.caption('Period 0 is the funding. A terminal book mark is a valuation convention, not a '
               'repayment: no cash is received for it.')
    st.dataframe(comp, hide_index=True)
    with st.expander('Facility Detail'):
        st.dataframe(pd.DataFrame(got['facilities']), hide_index=True)


# ------------------------------------------------------------------ 3 credit
def _hist(values, field, title, axis, height, alt_text, fmt=',.2f'):
    D = pd.DataFrame({field: values})
    _chart(alt.Chart(D).mark_bar().encode(
        x=alt.X(f'{field}:Q', bin=alt.Bin(maxbins=40), title=axis,
                axis=alt.Axis(format=fmt, labelOverlap=True)),
        y=alt.Y('count():Q', title='Paths'),
        tooltip=[alt.Tooltip(f'{field}:Q', bin=alt.Bin(maxbins=40), title=axis, format=fmt),
                 alt.Tooltip('count():Q', title='Paths', format=',')]).properties(
        title=title, height=height), D, alt_text)


def _summ(sm, fmt='{:.4f}'):
    if not sm:
        return 'summary unavailable'
    return ', '.join(f'{k} {fmt.format(sm[k])}' for k in ('mean', 'median', 'p5', 'p95')
                     if sm.get(k) is not None)


def _credit(rec):
    st.subheader('1. Credit Risk')
    c = _cached(rec, 'credit', lambda: credit_chart_data(rec))
    cum = pd.DataFrame(c['cumulative_pd'])
    last = c['cumulative_pd'][-1]
    line = alt.Chart(cum).mark_line(point=True).encode(
        x=YEAR, y=alt.Y('estimate:Q', title='Share of Paths', axis=alt.Axis(format='.0%')),
        tooltip=['year', 'count', 'denominator', alt.Tooltip('estimate:Q', format='.4f')])
    if c['deterministic_sample']:
        chart, band_text = line, 'deterministic sample: no sampling interval'
    else:
        band = alt.Chart(cum).mark_area(opacity=0.25).encode(x=YEAR, y='lower:Q', y2='upper:Q')
        chart = alt.layer(band, line)
        band_text = f'shaded {c["confidence"] * 100:g}% Wilson interval (sampling only)'
    _chart(chart.properties(title='Cumulative Default Frequency', height=280),
           cum, f'Cumulative default frequency by year over ALL {last["denominator"]} paths '
                f'(unconditional); {last["count"]} in default by year {last["year"]} '
                f'({_pct(last["estimate"])}); {band_text}')
    st.caption(c['cumulative_pd_note'])
    od = c['on_default']
    st.caption(od['label'])
    if od['denominator']:
        _hist(od['ead'], 'ead', f'Exposure at Default ({od["denominator"]:,} Defaulted Paths)',
              'Borrower EAD ($m)', 240,
              f'Histogram of borrower exposure at default, CONDITIONAL on default: '
              f'{od["denominator"]} of {od["paths"]} paths')
    if od['lgd']:
        _hist(od['lgd'], 'lgd', f'Loss Given Default ({od["lgd_denominator"]:,} Defaulted Paths)',
              'LGD', 240,
              f'Histogram of LGD, CONDITIONAL on default with positive EAD: '
              f'{od["lgd_denominator"]} of {od["paths"]} paths; {od["lgd_undefined"]} defaulted '
              'path(s) with zero EAD excluded', '.0%')
    st.caption(od['lgd_note'])
    if c['zero_default_note']:
        st.info(c['zero_default_note'])
    la = c['loss_all']
    n = la['denominator']
    _hist(la['values'], 'loss', f'Loss per Path (All {n:,} Paths)', 'Borrower Loss ($m)', 260,
          f'Loss per path over ALL {n} paths, including the {la["zero_loss_paths"]} zero-loss '
          f'paths (surviving paths lose nothing); borrower EL {la["expected_loss"]:.4f} USD m '
          f'(the record\'s unconditional EL); {_summ((la["summary"] or {}).get("value"))}')
    ls = (la['lender_summary'] or {}).get('value') or {}
    st.table(pd.DataFrame([
        dict(measure='Borrower', expected_loss=la['expected_loss'],
             p95=((la['summary'] or {}).get('value') or {}).get('p95'),
             zero_loss_paths=la['zero_loss_paths']),
        dict(measure='Lender', expected_loss=la['lender_expected_loss'], p95=ls.get('p95'),
             zero_loss_paths=la['lender_zero_loss_paths'])]), hide_index=True,
        column_config=dict(measure='Loss ($m)',
                           p95=st.column_config.NumberColumn('Worst 5% at Least',
                                                             format='%.2f')))


# ------------------------------------------------------------------ 4 returns
def _returns(rec):
    st.subheader('2. Lender Economics')
    r = _cached(rec, 'returns', lambda: return_chart_data(rec))
    n = r['paths']
    st.caption(f'Terminal treatment: {r["terminal_treatment"]}; {r["unresolved"]} of {n} paths '
               'unresolved at the horizon. IRR status counts: '
               + ', '.join(f'{k} {v}' for k, v in r['irr']['status_counts'].items()))
    irr = r['irr']
    if irr['values']:
        _hist(irr['values'], 'irr', 'Lender IRR by Path', 'IRR', 260,
              f'Lender path IRR, {irr["label"]}; excluded by status: '
              f'{irr["excluded"] or "none"}; {_summ(irr["summary"])}', '.0%')
    else:
        st.info(f'IRR statistics unavailable: {irr["unavailable"]}.')
    npv = r['npv']
    if npv.get('values'):
        head = f'Lender NPV at {_pct(npv["rate"])} ({npv["label"].split(";")[0]})'
        _hist(npv['values'], 'npv', f'Lender NPV by Path at {_pct(npv["rate"])}', 'NPV ($m)', 260,
              f'{head}: histogram of path NPV; canonical summary {_summ(npv["summary"])} USD m')
        if npv['conditional']:
            st.caption(npv['label'])
    else:
        st.info(f'NPV unavailable: {npv.get("reason")} ({npv.get("label", "")}).')
    rows = []
    for key, d in r['multiples'].items():
        sm = d['summary'] or {}
        rows.append(dict(multiple=key, population=d['label'], denominator=d['denominator'],
                         mean=sm.get('mean'), median=sm.get('median'),
                         unavailable=d['reason'], note=d['note']))
    nc = r['net_cash']
    st.markdown('**Cash Multiples**')
    st.dataframe(pd.DataFrame(rows + [dict(multiple='net cash (USD m)', population=nc['label'],
                                           denominator=nc['denominator'],
                                           mean=(nc['summary'] or {}).get('mean'),
                                           median=(nc['summary'] or {}).get('median'),
                                           unavailable=nc['reason'], note='sum of net flows')]),
                 hide_index=True)
    st.markdown('**Hurdle Achievement**')
    hc = _cached(rec, 'hurdle', lambda: hurdle_curve(rec, HURDLE_GRID))
    H = pd.DataFrame([dict(hurdle=x['rate'], irr_at_or_above=x['irr_share_at_or_above'],
                           irr_below=x['irr']['below'], irr_at=x['irr']['at'],
                           irr_above=x['irr']['above'], irr_denominator=x['irr_denominator'],
                           npv_at_or_above=x['npv_share_at_or_above'],
                           npv_below=x['npv']['below'], npv_at=x['npv']['at'],
                           npv_above=x['npv']['above'], npv_denominator=x['npv_denominator'])
                      for x in hc])
    h0 = hc[0]
    if h0['irr_unavailable']:
        st.info(f'IRR hurdle curve unavailable: {h0["irr_unavailable"]}.')
    else:
        _chart(alt.Chart(H).mark_line(point=True).encode(
            x=alt.X('hurdle:Q', title='Hurdle Rate', axis=alt.Axis(format='.0%')),
            y=alt.Y('irr_at_or_above:Q', title='Share of Paths', axis=alt.Axis(format='.0%'),
                    scale=alt.Scale(domain=[0, 1])),
            tooltip=['hurdle', 'irr_below', 'irr_at', 'irr_above']).properties(
            title='Share of Paths Meeting Each IRR Hurdle', height=280),
            H[['hurdle', 'irr_at_or_above', 'irr_below', 'irr_at', 'irr_above',
               'irr_denominator']],
            f'Share of paths whose IRR is at or above each hurdle from 0% to 20%, '
            f'{h0["irr_label"]}; AT counts follow the boundary policy')
    st.caption(f'NPV at each hurdle ({h0["npv_label"].split(";")[0]}): defined for every '
               'resolved path, including paths without a defined IRR.')
    if h0['npv_unavailable']:
        st.info(f'NPV-at-hurdle counts unavailable: {h0["npv_unavailable"]}.')
    else:
        _chart(alt.Chart(H).mark_line(point=True).encode(
            x=alt.X('hurdle:Q', title='Hurdle Rate', axis=alt.Axis(format='.0%')),
            y=alt.Y('npv_at_or_above:Q', title='Share of Paths', axis=alt.Axis(format='.0%'), scale=alt.Scale(domain=[0, 1])),
            tooltip=['hurdle', 'npv_below', 'npv_at', 'npv_above']).properties(
            title='Share of Paths with Positive NPV at Each Hurdle', height=280),
            H[['hurdle', 'npv_at_or_above', 'npv_below', 'npv_at', 'npv_above',
               'npv_denominator']],
            f'Share of resolved paths whose NPV discounted at each hurdle from 0% to 20% is at or '
            f'above zero, {h0["npv_label"]}')
    st.caption(r['boundary_policy'])


# ------------------------------------------------------------------ 5 editor
def _editor(rec, stt, ctx, a):
    st.subheader('5. Term Sheet Editor')
    st.caption('Edit terms the canonical engine executes and validates: '
               + '; '.join(f'{k}: {v}' for k, v in EDITABLE_FIELDS.items())
               + '. Commitment fees, PIK, principal, covenants and identifiers are not editable here.')
    if ctx is None or stt['status'] != 'current' or \
            st.session_state.get('aasc_t4_rec') is not rec:
        st.info('Show the CURRENT latest evaluation to edit its term sheet (saved and restored '
                'evaluations are read-only).')
        return
    cv = ctx['cv']
    edits = st.session_state.setdefault(_k('edits'), [])
    fac = [f['id'] for f in cv.terms['facilities']]
    c1, c2, c3 = st.columns(3)
    f = c1.selectbox('Facility', fac, key=_k('edit_facility'), format_func=st.option)
    field = c2.selectbox('Term', list(EDITABLE_FIELDS), key=_k('edit_field'), format_func=st.option)
    v = c3.number_input('New Value', value=0.0, step=0.0025, format='%.4f',
                        key=_k('edit_value'))
    b1, b2, b3, b4 = st.columns(4)
    if b1.button('Add Edit', key=_k('edit_add')):
        val = int(v) if field == 'maturity_year' and float(v).is_integer() else float(v)
        edits.append(dict(facility_id=f, field=field, value=val))
    if b2.button('Clear Edits', key=_k('edit_clear')):
        edits.clear()
    if edits:
        st.dataframe(pd.DataFrame(edits), hide_index=True)
    who = st.session_state.get('analyst') or 'analyst'
    if b3.button('Evaluate and Compare', key=_k('compare'),
                 disabled=not edits):
        try:
            with st.spinner('Evaluating the edited term sheet on the identical paths...'):
                alt_cv, diff = edit_contract(cv, edits, who, 'dashboard alternative term sheet')
                rec2 = evaluate(ctx['run'], a.dependence, ctx['b'], alt_cv, ctx['settings'])
                st.session_state[_k('result')] = dict(
                    alt=alt_cv, diff=diff, rec2=rec2, base_id=rec.evaluation_id,
                    edits=copy.deepcopy(edits),
                    cmp=compare_records(rec, rec2, ('selected', 'edited')))
        except AascCreditError as e:
            _problems(e)
    if b4.button('Attribute the Change', key=_k('attribute'),
                 disabled=not edits):
        try:
            with st.spinner('Evaluating every coalition of edits on the identical paths...'):
                att = attribute_structures(ctx['run'], a.dependence, ctx['b'], cv,
                                           edit_groups(edits, who, 'dashboard attribution'),
                                           ctx['settings'])
                st.session_state[_k('att')] = dict(record_id=rec.evaluation_id,
                                                   edits=copy.deepcopy(edits),
                                                   basis=_ctx_basis(ctx), att=att)
        except AascCreditError as e:
            _problems(e)
    res = st.session_state.get(_k('result'))
    if res and res['base_id'] == rec.evaluation_id:
        if res['edits'] != edits:
            st.warning('The edits changed after this comparison: it shows the earlier edits '
                       + '; '.join(f'{e["facility_id"]} {e["field"]} = {e["value"]}'
                                   for e in res['edits']) + '. Evaluate again for the new edits.')
        st.markdown('**Changed terms:** ' + '; '.join(
            f'{st.words(p.split("/")[3])} {st.words("/".join(p.split("/")[4:]))} {b} → {x}'
            if p.count('/') >= 4 else f'{p} {b} → {x}' for p, b, x in res['diff']))
        st.caption('Both evaluations use the identical operating paths (mapped path-set '
                   f'fingerprint `{res["cmp"]["basis"]["mapped_path_set_fingerprint"][:16]}`, '
                   f'{res["cmp"]["basis"]["paths"]} paths): differences isolate the financing '
                   'terms.')
        cst = comparison_status(
            res['cmp'], rec, res['rec2'], ctx['run'], a.dependence, ctx['b'], ctx['cv'],
            res['alt'], ctx['settings'])
        show_comparison(res['cmp'], edited_comparison_status(cst, res['edits'], edits))
        if st.button('Save the Edited Evaluation to the Workspace', key=_k('save_alt')):
            try:
                a.save_evaluation(res['rec2'])
                _saved_rerun()
            except AascError as e:
                _problems(e)


# ------------------------------------------------------------------ 6 attribution
def _attribution(rec, stt, ctx):
    """The attribution is shown only for the evaluation it was computed from (its empty
    coalition must be that evaluation), with its OWN status: CURRENT only while that evaluation
    is current and the run, baseline, contract, settings and edits are unchanged; otherwise
    HISTORICAL with every reason, still under its original basis (AASC-VA-R01)."""
    st.subheader('6. Financing Attribution')
    at = st.session_state.get(_k('att'))
    if not at:
        st.caption('Add edits in section 5 and press "Attribute the change". This section '
                   'attributes financing terms only; attribution of operating assumptions, the '
                   'correlation matrix and persistence (as sensitivity counterfactuals) is in the '
                   'opt-in section 9 (docs/AASC_TRANCHE_VB.md).')
        return
    if at['record_id'] != rec.evaluation_id:
        st.info(f'An attribution exists, but it belongs to evaluation {at["record_id"][:12]}, '
                f'not to the evaluation shown ({rec.evaluation_id[:12]}): it is not displayed.')
        return
    att = at['att']
    empty = next((c for c in att.get('coalitions', []) if c['coalition'] == []), None)
    if empty is None or empty['evaluation_id'] != rec.evaluation_id:
        st.error('The attribution\'s reference (empty) coalition is not the evaluation shown: '
                 'basis mismatch, not displayed.')
        return
    reasons = []
    if stt['status'] != 'current':
        reasons.append('the attributed evaluation is HISTORICAL (' + ' | '.join(stt['reasons'])
                       + ')')
    reasons += [x + ' the attribution' for x in _basis_changes(at['basis'], ctx)]
    if st.session_state.get(_k('edits'), []) != at['edits']:
        reasons.append('the edits in section 5 changed since the attribution')
    edits_text = '; '.join(f'{e["facility_id"]} {e["field"]} = {e["value"]}' for e in at['edits'])
    if reasons:
        st.error('Attribution status: HISTORICAL: ' + '; '.join(reasons) + '. Shown under its '
                 'original basis.')
    else:
        st.success('Attribution status: CURRENT (the attributed evaluation is current and the run, '
                   'baseline, contract, settings and edits are unchanged).')
    b = at['basis']
    st.caption(f'Basis: evaluation {at["record_id"][:12]} (= the empty coalition), run '
               f'{b["run_id"][:12]}, contract {b["contract_fingerprint"][:12]}, settings '
               f'{json.dumps(b["settings"], sort_keys=True)}; edits: {edits_text}.')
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


def edited_comparison_status(cst, compared_edits, current_edits):
    """The comparison's display status after the term-sheet edits changed: HISTORICAL with the
    reason (it compares the earlier edits), in addition to any record reasons. Display only:
    the records keep their own authority (V-A review comment 7996745711)."""
    if compared_edits == current_edits:
        return cst
    return dict(status='historical',
                reasons=['the term-sheet edits changed since this comparison (it compares the '
                         'earlier edits; evaluate again for the new edits)'] + list(cst['reasons']))


def package_size_key(a):
    """Cache key of the informational package-size display: the workspace object's identity
    and its content (evaluation ids, run ids, ledger versions, anchor and dependence events), so
    a same-count workspace replacement refreshes it. The export/save cap is computed
    independently and stays authoritative (V-A review comment 7996745711)."""
    return (id(a), tuple(r.evaluation_id for r in a.evaluations),
            tuple(r.get('run_id') for r in a.run_records),
            tuple(v.fingerprint for v in a.ledger.versions), a.anchors.event_count(),
            len(a.dependence.history()))


def _package_size(a):
    """Serialized package size, cached on the workspace identity and content."""
    key = package_size_key(a)
    c = st.session_state.get(_k('pkg_size'))
    if not c or c[0] != key:
        c = (key, a.package_bytes())
        st.session_state[_k('pkg_size')] = c
    return c[1]


def _saved(rec, ctx, a):
    st.subheader('7. Saved Evaluations')
    st.caption('Saved evaluations are written into the workspace package (Provenance and '
               'versions tab). On restore each is validated and replayed in full and is shown '
               'HISTORICAL; re-run the evaluation for a current result.')
    from workspace.aasc_state import MAX_SAVED_EVALUATIONS, _mib
    size = _package_size(a)
    st.caption(f'Package size limit {_mib(a.max_package_bytes)} (the app\'s upload limit, so that '
               f'every saved package can be restored); current package {_mib(size)}; at most '
               f'{MAX_SAVED_EVALUATIONS} evaluations. A save that would exceed the limit is '
               'refused with the sizes; nothing is truncated.')
    if st.session_state.pop(_k('flash'), None):
        st.success('Saved. The workspace package (Provenance and versions tab) now includes it.')
    if st.button('Save the Shown Evaluation to the Workspace', key=_k('save')):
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
        rm = st.selectbox('Remove a Saved Evaluation', [''] + [r.evaluation_id for r in
                                                               a.evaluations],
                          format_func=lambda x: x[:16] or '(none)', key=_k('rm'))
        if rm and st.button('Remove', key=_k('rm_go')):
            a.remove_evaluation(rm)
            st.rerun()
    else:
        st.caption('No saved evaluation.')


# ------------------------------------------------------------------ 8 legacy
def _legacy(rec, stt, ctx):
    """A legacy comparison is bound to the evaluation, the live basis, the legacy controls and
    the actual path set it used; it is shown with that basis and labelled HISTORICAL once any of
    them changes or a later request fails. New comparisons need the CURRENT latest evaluation of
    the selected contract (AASC-VA-R04)."""
    st.subheader('8. Volatility-Route Comparison')
    st.caption('Compares this evaluation with the legacy stochastic pathway (V0.4 path set, '
               'three-factor generator, shipped assumptions) under the SAME contract version: '
               'two independent samples from different operating models; no pairing, no '
               'path-level differences, no attribution. Common horizon = the shorter horizon.')
    latest = st.session_state.get('aasc_t4_rec')
    c1, c2 = st.columns(2)
    n = c1.number_input('Paths', min_value=50, max_value=5000, value=500, step=50,
                        key=_k('legacy_n'))
    seed = c2.number_input('Seed', min_value=0, value=20261212, step=1,
                           key=_k('legacy_seed'))
    why_not = []
    if latest is not rec:
        why_not.append('the evaluation shown is not the latest evaluation')
    if stt['status'] != 'current':
        why_not.append('the evaluation shown is HISTORICAL')
    if ctx is None:
        why_not.append('no current run, baseline and contract are selected')
    elif ctx['cv'].version_fingerprint != rec.manifest['contract']['version_fingerprint']:
        why_not.append('the selected contract is not the evaluated contract')
    if why_not:
        st.info('A new legacy comparison needs the CURRENT latest evaluation of the selected '
                'contract: ' + '; '.join(why_not) + '.')
    if st.button('Generate Paths and Compare', key=_k('legacy'),
                 disabled=bool(why_not)) and not why_not:
        from credit_engine import load_assumptions
        from credit_engine import paths as P
        from credit_engine.risk.outcome_set import evaluate_contract_outcomes
        seq = st.session_state.get(_k('legacy_seq'), 0) + 1
        st.session_state[_k('legacy_seq')] = seq
        requested = dict(paths=int(n), seed=int(seed))
        try:
            with st.spinner('Generating and evaluating legacy paths...'):
                cfg = json.loads((ROOT / 'examples' / 'simulation_example.json').read_text())
                cfg.update(path_count=int(n), seed=int(seed))
                ps = P.generate(load_assumptions(ROOT / 'assumptions.json'), cfg)
                os_ = evaluate_contract_outcomes(ps, ctx['cv'])
                st.session_state[_k('legacy_res')] = dict(
                    base=rec.evaluation_id, seq=seq, requested=requested,
                    ctx_basis=_ctx_basis(ctx), cmp=legacy_comparison(rec, os_, ps))
        except Exception as e:                   # noqa: BLE001 - shown to the analyst
            st.session_state[_k('legacy_err')] = dict(base=rec.evaluation_id, seq=seq,
                                                      requested=requested, message=str(e))
    err = st.session_state.get(_k('legacy_err'))
    lr = st.session_state.get(_k('legacy_res'))
    if err and err['base'] == rec.evaluation_id and (not lr or err['seq'] > lr['seq']):
        st.error(f'Legacy comparison request failed (seed {err["requested"]["seed"]}, '
                 f'{err["requested"]["paths"]} legacy paths): {err["message"]}. No new comparison '
                 'was produced; a comparison shown below comes from an earlier request.')
    if not lr:
        return
    if lr['base'] != rec.evaluation_id:
        st.caption(f'A legacy comparison exists for evaluation {lr["base"][:12]}, not for the '
                   'evaluation shown: it is not displayed.')
        return
    reasons = []
    if lr['requested'] != dict(paths=int(n), seed=int(seed)):
        reasons.append(f'the legacy controls changed since (now seed {int(seed)}, {int(n)} '
                       'paths)')
    if stt['status'] != 'current':
        reasons.append('the AASC evaluation is HISTORICAL')
    reasons += [x + ' the comparison' for x in _basis_changes(lr['ctx_basis'], ctx)]
    if err and err['base'] == rec.evaluation_id and err['seq'] > lr['seq']:
        reasons.append('the latest comparison request failed')
    if reasons:
        st.error('Legacy comparison status: HISTORICAL: ' + '; '.join(reasons) + '. Shown under '
                 'its original basis.')
    else:
        st.success('Legacy comparison status: CURRENT (computed from the current evaluation, '
                   'basis and legacy controls).')
    b = lr['cmp']['basis']
    st.caption(f'Basis: AASC evaluation {b["aasc"]["evaluation_id"][:12]} ({b["aasc"]["paths"]} '
               f'paths, run {b["aasc"]["run_id"][:12]}, run seed {b["aasc"]["seed"]}, horizon '
               f'{b["aasc"]["horizon"]}); legacy seed {b["legacy"]["seed"]}, '
               f'{b["legacy"]["paths"]} legacy paths, horizon {b["legacy"]["horizon"]}, '
               f'{b["legacy"]["methodology"]}, input fingerprint '
               f'{b["legacy"]["input_fingerprint"][:12]}; contract {b["contract"]["contract_id"]} '
               f'v{b["contract"]["version"]} (scope {b["contract"]["scope_aasc"]}); common horizon '
               f'{lr["cmp"]["common_horizon"]} years.')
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
        'estimate:Q', title='Cumulative Default Frequency'), color='model:N')
    _chart(alt.layer(band, line).properties(title='Cumulative Default Frequency: AASC vs Legacy',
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
    with st.expander('Operating Marginals (Revenue, EBITDA Margin)'):
        for k in ('revenue', 'ebitda_margin'):
            st.dataframe(pd.DataFrame([dict(year=r['year'], aasc_median=r['aasc']['median'],
                                            legacy_median=r['legacy']['median'],
                                            aasc_p5=r['aasc']['p5'], legacy_p5=r['legacy']['p5'],
                                            aasc_p95=r['aasc']['p95'],
                                            legacy_p95=r['legacy']['p95'])
                                       for r in c['operating'][k]]), hide_index=True)


__all__ = ['dashboard_tab', 'SYNTHETIC']


# ------------------------------------------------------------------ 9 comprehensive (V-B)
def _k5b(name):
    return f'aasc_t5b_{name}'


def _toward_median(p):
    """Default alternative percentile: halfway from the reference percentile to 0.5."""
    return round(0.5 + (p - 0.5) / 2.0, 4)


def _cf_inputs(rec, ctx, a):
    """Draw the counterfactual inputs and return (spec doc or None, problems, groups, edits)."""
    run = ctx['run']
    who = st.session_state.get('analyst') or 'analyst'
    marginals, problems = {}, []
    st.markdown('**Marginal distributions** (one player per driver, all periods; the approved '
                'forecast values, anchors and stochastic/fixed layout are kept; only the '
                'percentile assignment changes)')
    for d in run.drivers:
        ref = run.cell(d, run.periods[0])['percentiles']
        if not st.checkbox(f'{d}: alternative percentile assignment', key=_k5b(f'm_{d}')):
            continue
        if not ref:
            problems.append(f'{d}: the reference calibration has no percentiles to change')
            continue
        cols = st.columns(3)
        pct = {sc: float(cols[i].number_input(
            f'{d} {sc} percentile (reference {ref[sc]})', min_value=0.001, max_value=0.999,
            value=_toward_median(ref[sc]), step=0.01, format='%.3f', key=_k5b(f'p_{d}_{sc}')))
            for i, sc in enumerate(('bear', 'base', 'bull'))}
        try:
            marginals[d] = CMP.uniform_marginal(run, a.dependence, d, percentiles=pct)
        except AascCreditError as e:
            problems += e.problems if hasattr(e, 'problems') else [str(e)]
    phi0 = run.spec['persistence']['phi']
    c1, c2 = st.columns(2)
    use_phi = c1.checkbox(f'Alternative common persistence (reference phi {phi0})',
                          key=_k5b('use_phi'))
    phi = c2.number_input('Alternative Persistence (0 to 1)', min_value=0.0, max_value=0.99,
                          value=float(phi0), step=0.05, format='%.3f', key=_k5b('phi'))
    mtxt = st.text_area('Alternative correlation matrix (JSON list of rows, driver order '
                        f'{", ".join(run.drivers)}; empty = unchanged). The whole matrix is one '
                        'player and is validated without repair.', value='', key=_k5b('matrix'))
    matrix = None
    if mtxt.strip():
        try:
            matrix = json.loads(mtxt)
        except ValueError as exc:
            problems.append(f'the matrix is not valid JSON ({exc})')
        else:
            if matrix is None:
                problems.append('the matrix JSON is null: leave the box empty to keep the '
                                'reference matrix (null is not read as "unchanged")')
    use_fin = st.checkbox('Include the section 5 term-sheet edits (one financing player per '
                          'edit)', key=_k5b('use_fin'))
    edits = copy.deepcopy(st.session_state.get(_k('edits'), [])) if use_fin else []
    groups = []
    try:
        groups = _financing_players(edits, who)
    except AascCreditError as e:
        problems += e.problems if hasattr(e, 'problems') else [str(e)]
    doc = None
    if not problems:
        try:
            doc = CMP.counterfactual_spec(run, a.dependence, who, 'dashboard sensitivity '
                                          'counterfactual', marginals=marginals or None,
                                          matrix=matrix,
                                          persistence_phi=float(phi) if use_phi else None)
        except AascCreditError as e:
            problems += e.problems if hasattr(e, 'problems') else [str(e)]
    return doc, problems, groups, edits


def _financing_players(edits, who):
    """One financing player per section 5 edit (the Tranche IV edit groups, validated)."""
    return [CMP.financing_group(f'f{i}', f'{e["facility_id"]} {e["field"]} = {e["value"]}',
                                [e], who, 'dashboard comprehensive attribution')
            for i, e in enumerate(edits, 1)]


def reconciliation_check(r):
    """(passed, published residual) with the BACKEND criterion (AASC-VB-R06): the residual is
    recomputed exactly from the published numbers and compared with 1e-9 x max(1, |total
    change|); per-path efficiency must also be within 1e-9."""
    return CMP.reconciliation_passes(r), CMP.published_residual(r)


def uncertainty_note(u):
    """Text for a standard-error cell: the reason when it is unavailable."""
    if u.get('standard_error') is None:
        return f'standard error unavailable: {u.get("reason") or "not computed"}'
    return u.get('reason') or ''


def _comprehensive_status(att, held, rec, ctx, a, doc, groups, can_compute):
    """Display status of a held attribution (AASC-VB-R05): computed by attribution_status against
    the live context (live inputs when new calculations are possible, otherwise the attribution's
    own specification and groups); HISTORICAL with the reasons when there is no live context;
    'invalid' when the artifact fails its integrity checks."""
    bad = CMP.artifact_problems(att)
    if bad:
        return dict(status='invalid', reasons=bad)
    if ctx is None:
        return dict(status='historical', reasons=list(_status(rec, ctx, a)['reasons']))
    if not can_compute:
        doc, groups = att['counterfactual_spec'], held.get('groups', [])
    return CMP.attribution_status(att, rec, ctx['run'], a.dependence, ctx['b'], ctx['cv'],
                                  ctx['settings'], doc, groups)


def _comprehensive(rec, stt, ctx, a):
    st.subheader('9. Comprehensive Attribution')
    st.caption(CMP.NOTICE + ' Exact Shapley over every coalition of the chosen players on the '
               'identical random innovations (at most 7 players, 128 coalitions, 128,000 path '
               'evaluations, enforced before computing). Alternatives are SENSITIVITY '
               'COUNTERFACTUALS: never calibrations, never approvals, never written to a ledger.')
    # AASC-VB-R05: eligibility to COMPUTE is separate from eligibility to INSPECT
    can_compute = ctx is not None and stt['status'] == 'current' and \
        st.session_state.get('aasc_t4_rec') is rec
    doc, groups = None, []
    if can_compute:
        optin = st.checkbox('I understand: the alternatives are sensitivity counterfactuals, not '
                            'calibrations or approvals, and the results are model-implied, not '
                            'causal', key=_k5b('optin'))
        doc, problems, groups, edits = _cf_inputs(rec, ctx, a)
        if problems:
            _problems(AascCreditError(['the counterfactual inputs are refused'] + problems))
        if st.button('Run the Comprehensive Attribution', key=_k5b('run'),
                     disabled=not optin or doc is None):
            try:
                with st.spinner('Evaluating every coalition on the identical innovations...'):
                    att = CMP.attribute_comprehensive(
                        rec, ctx['run'], a.dependence, ctx['b'], ctx['cv'], doc, groups,
                        ctx['settings'], acknowledge_sensitivity_counterfactual=True)
                st.session_state[_k5b('att')] = dict(record_id=rec.evaluation_id, att=att,
                                                     edits=edits, groups=list(groups))
            except AascCreditError as e:
                _problems(e)
    else:
        why = ('no current approved run, baseline and contract are selected in the Contractual '
               'evaluation tab' if ctx is None else
               'the evaluation shown is not CURRENT' if stt['status'] != 'current' else
               'only the latest evaluation of the Contractual evaluation tab can be the '
               'reference (saved and restored evaluations are read-only)')
        st.info(f'New comprehensive attributions are disabled: {why}. An existing attribution of '
                'this evaluation is still shown below, read-only, with its status.')
    held = st.session_state.get(_k5b('att'))
    if not held:
        return
    att = held['att']
    basis = att.get('basis') if isinstance(att, dict) else None
    ref_id = basis.get('reference_evaluation_id') if isinstance(basis, dict) else None
    if held['record_id'] != rec.evaluation_id or ref_id != rec.evaluation_id:
        st.info(f'A comprehensive attribution exists for evaluation {held["record_id"][:12]}, '
                'not the evaluation shown: it is not displayed under this evaluation.')
        return
    cst = _comprehensive_status(att, held, rec, ctx, a, doc, groups, can_compute)
    if cst['status'] == 'invalid':
        st.error('Comprehensive attribution status: INVALID (nothing is displayed or exported): '
                 + '; '.join(cst['reasons']))
        return
    if cst['status'] == 'current':
        st.success('Comprehensive attribution status: CURRENT (reference evaluation current; '
                   'counterfactual specification, financing players and methodology unchanged).')
    else:
        st.error('Comprehensive attribution status: HISTORICAL: ' + '; '.join(cst['reasons'])
                 + '. Shown read-only under its original basis.')
    st.warning(att['notice'])                     # the notice opens with the label
    b = att['basis']
    st.caption(f'Basis: reference evaluation {b["reference_evaluation_id"][:12]} (= the empty '
               f'coalition, bit-for-bit), run {b["run_id"][:12]}, seed {b["seed"]}, '
               f'{b["n_paths"]} paths, generator {b["rng"]}, counterfactual specification '
               f'{b["counterfactual_spec_fingerprint"][:12]}, coupling '
               f'{b["methodology"]["coupling"]}. Scope: {att["scope"]}.')
    st.dataframe(pd.DataFrame([{k: (json.dumps(v) if isinstance(v, (dict, list)) else v)
                                for k, v in r.items()} for r in att['players']]),
                 hide_index=True)
    st.markdown('**Coalition feasibility** '
                f'({att["coalitions_feasible"]} of {att["coalitions_total"]} feasible; '
                f'{att["budget"]["path_evaluations"]} path evaluations of at most '
                f'{att["budget"]["max_path_evaluations"]})')
    st.dataframe(pd.DataFrame([dict(coalition=' + '.join(c['coalition']) or '(reference)',
                                    status=c['status'], route=c.get('route'),
                                    evaluation_id=(c.get('evaluation_id') or '')[:12],
                                    reason=c.get('reason') or '')
                               for c in att['coalitions']]), hide_index=True)
    st.download_button(f'Download the attribution evidence (JSON; issued artifact, status '
                       f'{cst["status"].upper()} as shown)',
                       json.dumps(att, sort_keys=True, indent=1, allow_nan=False),
                       file_name=f'aasc_comprehensive_{b["reference_evaluation_id"][:12]}.json',
                       mime='application/json', key=_k5b('download'))
    if att['status'] != 'complete':
        st.error('No exact Shapley attribution (no partial results): ' + '; '.join(
            f'{" + ".join(x["coalition"]) or "(reference)"}: {x["reason"]}'
            for x in att['infeasible']))
        return
    z_note = f'{att["confidence"]:.0%} intervals'
    for metric, r in att['shapley'].items():
        if r.get('value', 0) is None:
            st.caption(f'{metric}: unavailable: {r["reason"]}')
            continue
        players = list(r['contributions'])
        rows, level = [], r['reference_value']
        rows.append(dict(step='reference', level_from=0.0, level_to=level,
                         contribution=level, standard_error=None, lower=None, upper=None,
                         uncertainty_note='', one_at_a_time=None, interaction=None,
                         bar='level'))
        for pid in players:
            c, u = r['contributions'][pid], r['uncertainty'][pid]
            nxt = level + c if level is not None else None
            nxt = nxt if nxt is not None and math.isfinite(nxt) else None
            rows.append(dict(step=pid, level_from=level, level_to=nxt, contribution=c,
                             standard_error=u['standard_error'], lower=u['lower'],
                             upper=u['upper'], uncertainty_note=uncertainty_note(u),
                             one_at_a_time=r['one_at_a_time'][pid],
                             interaction=r['interactions'][pid],
                             bar='increase' if c >= 0 else 'decrease'))
            level = nxt
        tu = r['total_uncertainty']
        rows.append(dict(step='target', level_from=0.0, level_to=r['target_value'],
                         contribution=r['target_value'], standard_error=tu['standard_error'],
                         lower=None, upper=None,
                         uncertainty_note=('total change: ' + uncertainty_note(tu))
                         if uncertainty_note(tu) else '',
                         one_at_a_time=None, interaction=None, bar='level'))
        D = pd.DataFrame(rows)
        chart = alt.Chart(D).mark_bar().encode(
            y=alt.Y('step:N', sort=list(D['step']), title=None, axis=alt.Axis(labelLimit=420)),
            x=alt.X('level_from:Q', title=r['label']), x2='level_to:Q',
            color=alt.Color('bar:N', title=None,
                            scale=alt.Scale(domain=['level', 'increase', 'decrease'],
                                            range=['#8b93a7', '#4f9dff', '#f2b84b'])),
            tooltip=['step', alt.Tooltip('contribution:Q', format='.5f'),
                     alt.Tooltip('standard_error:Q', format='.5f')]).properties(
            title=f'{r["label"]}: contribution waterfall', height=48 * len(D) + 120)
        _chart(chart, D, f'{r["label"]}: from the reference level {r["reference_value"]:.5f} '
                         f'through {len(players)} player(s) to the target '
                         f'{r["target_value"]:.5f}; contributions with standard error and '
                         f'{z_note}, one-at-a-time effects and interactions (Shapley minus '
                         'one-at-a-time)')
        ok, res = reconciliation_check(r)
        (st.success if ok else st.error)(
            f'Reconciliation {"passed" if ok else "FAILED"}: reference + sum of contributions - '
            f'target (published numbers, exact) = '
            + (f'{res:.3e}' if res is not None else 'not representable')
            + ' against 1e-9 x max(1, |total change|); per-path efficiency max relative error '
            f'{r["efficiency_max_relative_error"]:.2e} over {r["efficiency_paths_checked"]} '
            f'paths. Total change {r["total_change"]:.6g} (standard error '
            + (f'{tu["standard_error"]:.3g}' if tu['standard_error'] is not None else
               f'unavailable: {tu["reason"]}') + ').')
    st.caption('Sampling uncertainty: each contribution is the mean of per-path Shapley values '
               'on common random numbers; the standard error and interval describe Monte Carlo '
               'sampling only, not model or parameter uncertainty. "one-at-a-time" is the '
               'change from adding the player alone to the reference; the interaction column is '
               'the Shapley contribution minus it.')
    ret = att['returns']

    def _irr(x):
        v = ((x or {}).get('irr') or {})
        if v.get('value') is None:
            return f'unavailable ({v.get("reason") or "not computed"})'
        return (f'mean {v["value"]["mean"]:.4%}, median {v["value"]["median"]:.4%} over '
                f'{v.get("denominator")} paths ({v.get("label")})')
    st.caption(f'Lender path IRR (shown separately, NOT attributed): reference '
               f'{_irr(ret["reference"])}; target {_irr(ret["target"])}. {ret["note"]}.')
