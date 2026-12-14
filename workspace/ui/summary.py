"""Post-run result summary and the step navigation footer. Reads the real run only; every
figure comes from the backend-derived report rows, nothing is computed here."""
import json

import streamlit as st

from .. import export, fmt, progress, report

P = progress.PAGES


def goto(page):
    st.session_state['page'] = page


def _cell(row, side, unit=None, diff=False):
    v = row[side]
    if v is None:
        return 'n/a'
    return fmt.by_unit(v, unit or row['unit'], diff)


def _row(rows, prefix):
    return next((x for x in rows if x['metric'].startswith(prefix)), None)


def run_summary(s):
    """Banner + compact summary + buttons to the outputs. Returns True when a current run
    is on screen."""
    err = st.session_state.get('run_error')
    if err:
        st.markdown(f'<div class="ws-banner-bad"><b>The run failed.</b> The backend refused '
                    f'it: {err}. Nothing was produced; fix the inputs above and run again.'
                    '</div>', unsafe_allow_html=True)
    status, why = s.result_status()
    if s.run is None:
        if not err:
            st.info('No results yet. When the readiness check above passes, press '
                    '**Run Analysis**. Results appear here and in sections 5 to 8.')
        return False
    if status != 'current':
        st.markdown(f'<div class="ws-stale"><b>The last results are STALE.</b> {why}. They are '
                    'hidden from this summary and cannot be exported; run again.</div>',
                    unsafe_allow_html=True)
        return False
    r = s.run
    st.markdown(f'<div class="ws-banner-ok"><b>Analysis complete.</b> {r.risk_a["path_count"]:,} '
                f'paths per structure, run in {r.seconds:.1f} s. The detailed outputs are in '
                '<b>5 Risk comparison</b>, <b>6 Attribution</b>, <b>7 Path audit</b> and '
                '<b>8 Report and save</b>.</div>', unsafe_allow_html=True)
    rows = report.summary_rows(r)
    pd_, el = _row(rows, 'Model-implied borrower default frequency'), \
        _row(rows, 'Borrower claim expected loss')
    c = st.columns(5)
    if pd_:
        c[0].metric('Deal A default frequency', _cell(pd_, 'deal_a'))
        c[1].metric('Deal B default frequency', _cell(pd_, 'deal_b'))
    if el:
        c[2].metric('Deal A expected loss (USD m)', _cell(el, 'deal_a'),
                    help='Borrower-claim expected loss, model-implied.')
        c[3].metric('Deal B expected loss (USD m)', _cell(el, 'deal_b'))
    c[4].metric('Paths per structure', f'{r.risk_a["path_count"]:,}')
    parts = []
    for lab, row in (('default frequency', pd_), ('expected loss', el)):
        if row and row['difference'] is not None:
            parts.append(f'{lab} {fmt.by_unit(row["difference"], row["difference_unit"], True)}')
    if r.comparison_refusal:
        st.error('Paired comparison refused by the backend: ' + '; '.join(r.comparison_refusal))
    elif parts:
        st.markdown('**Key difference (Deal B minus Deal A, same paths):** ' + '; '.join(parts))
    st.caption('Model-implied under stated assumptions; not a rating or a calibrated '
               'probability. ' + r.coverage['statement'])
    b = st.columns(4)
    b[0].button('View Risk Comparison', key='goto_results', on_click=goto, args=(P[5],),
                type='primary', width='stretch')
    b[1].button('View Attribution', key='goto_attr', on_click=goto, args=(P[6],),
                width='stretch')
    b[2].button('View Path Audit', key='goto_audit', on_click=goto, args=(P[7],),
                width='stretch')
    b[3].download_button('Download Report', json.dumps(export.run_bundle(
        s, attribution=s.attribution, include_excerpts=False), indent=1),
        file_name='credit_structuring_report.json', mime='application/json',
        key='download_report_run', width='stretch')
    return True


def footer(s, page):
    """Back / Next buttons under every page, in workflow order."""
    i = P.index(page)
    st.divider()
    b, _, n = st.columns([3, 5, 3])
    if i > 0:
        b.button(f'← Back: {P[i - 1]}', key='nav_back', on_click=goto, args=(P[i - 1],))
    if i < len(P) - 1:
        n.button(f'Next: {P[i + 1]} →', key='nav_next', on_click=goto, args=(P[i + 1],),
                 type='primary', width='stretch')
