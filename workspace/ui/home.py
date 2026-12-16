"""Home page and guided navigation. Every control calls the real workspace service."""
import streamlit as st

from .. import progress
from . import analysis_pages, summary


def goto(page):
    st.session_state['page'] = page


def _new_analysis(s):
    s.new_blank_deal()
    st.session_state['ver'] = st.session_state.get('ver', 0) + 1
    st.session_state.pop('audit', None)
    goto(progress.PAGES[2])


def _load_example(s):
    s.load_synthetic_example()
    st.session_state['ver'] = st.session_state.get('ver', 0) + 1
    st.session_state.pop('audit', None)
    goto(progress.PAGE['run'])


def _load_covenant_example(s):
    """Synthetic Covenant Comparison example: one shared financing structure, two stated
    covenant packages (labelled synthetic). Opens the Covenants page for review and confirmation
    (confirming is the analyst's explicit action)."""
    s.load_covenant_example()
    st.session_state['ver'] = st.session_state.get('ver', 0) + 1
    st.session_state.pop('audit', None)
    goto(progress.PAGE['covenants'])


def _card(title, text, label, key, **kw):
    with st.container(border=True):
        st.markdown(f'<div class="ws-card-title">{title}</div>', unsafe_allow_html=True)
        st.caption(text)
        return st.button(label, key=key, width='stretch', **kw)


def render(s):
    st.markdown(
        '<div class="ws-hero"><h1>Credit Structuring Workspace</h1><p>Compare two alternative '
        'financing structures for one borrower on the same simulated economic paths, see what '
        'drives the difference in default and loss risk, and keep a reproducible record. '
        'Everything is done on screen: no code and no files to edit. Results are '
        'model-implied under stated assumptions, not ratings or calibrated probabilities.'
        '</p></div>', unsafe_allow_html=True)
    nxt = progress.next_step(s)
    first = ('<b>Start here:</b> choose how to begin. <b>Load Example</b> is the fastest way '
             'to see a full run on synthetic data; <b>Upload Deal Sheets</b> reads your own '
             'two term sheets; <b>New Analysis</b> starts empty.')
    if nxt is None:
        first = '<b>Every required step is complete.</b> Open the results below.'
    elif s.run is not None or s.input_mode != 'synthetic_example':
        first = f'<b>Next step:</b> {nxt["page"]} - {nxt["detail"]}.'
    st.markdown(f'<div class="ws-first">{first}</div>', unsafe_allow_html=True)
    c = st.columns(4)
    with c[0]:
        _card('New Analysis', 'Start empty: every value is entered by you; nothing is '
              'pre-filled.', 'New Analysis', 'home_new', on_click=_new_analysis, args=(s,))
    with c[1]:
        _card('Load Example', 'Financing comparison: the synthetic borrower and two financing '
              'structures, ready to run.', 'Load Example', 'home_example',
              on_click=_load_example, args=(s,), type='primary')
        st.button('Load Covenant Comparison example', key='home_cov_example',
                  on_click=_load_covenant_example, args=(s,), width='stretch',
                  help='One shared financing structure and two different synthetic covenant '
                       'packages: review, confirm, then run (Quick mode, 200 paths).')
    with c[2]:
        _card('Upload Deal Sheets', 'Read two deal sheets (PDF, Word, Excel or text), review '
              'and confirm the terms.', 'Upload Deal Sheets', 'home_upload', on_click=goto,
              args=(progress.PAGES[1],))
    with c[3]:
        if _card('Open Saved Analysis', 'Restore an analysis you saved earlier (identity is '
                 'verified).', 'Open Saved Analysis', 'home_open_saved'):
            st.session_state['home_open'] = True
    with st.container(border=True):
        st.markdown('<div class="ws-card-title">Analyst forecast and calibration preview '
                    '(AASC, preview only)</div>', unsafe_allow_html=True)
        st.caption('Enter or import your own bear, base and bull forecast, keep every version and '
                   'source cell, and preview what your scenarios imply as a distribution. '
                   'Nothing here changes the simulation or any credit result.')
        from . import aasc_page
        st.button('Open the analyst forecast area', key='home_aasc', on_click=aasc_page.open_aasc)
    if st.session_state.get('home_open'):
        analysis_pages.open_saved_panel(s, key='home_open')
    steps = progress.workflow(s)
    done = sum(1 for x in steps if x['state'] == 'done')
    st.progress(done / len(steps), text=f'{done} of {len(steps)} sections complete '
                '(use the sidebar or the Next button to move between sections)')
    if nxt:
        st.button(f'Continue: {nxt["page"]}', key='home_continue', on_click=goto,
                  args=(nxt['page'],), type='primary')
    if s.run is not None and s.result_status()[0] == 'current':
        st.subheader('Your latest results')
        summary.run_summary(s)
