"""Home page and guided navigation. Every control calls the real workspace service."""
import streamlit as st

from .. import progress
from . import analysis_pages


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
    goto(progress.PAGES[4])


def render(s):
    st.header('Credit Structuring Workspace')
    st.markdown('Compare two alternative financing structures for one borrower on the same '
                'simulated paths, see what drives the difference in default and loss risk, '
                'and keep a reproducible record. Everything is done on screen: no code, no '
                'files to edit.')
    c = st.columns(4)
    with c[0]:
        st.markdown('**New Analysis**')
        st.caption('Start empty: every value is entered by you; nothing is pre-filled.')
        st.button('New Analysis', key='home_new', on_click=_new_analysis, args=(s,),
                  width='stretch')
    with c[1]:
        st.markdown('**Load Example**')
        st.caption('The synthetic demonstration borrower and two structures, ready to run.')
        st.button('Load Example', key='home_example', on_click=_load_example, args=(s,),
                  width='stretch')
    with c[2]:
        st.markdown('**Upload Deal Sheets**')
        st.caption('Read two deal sheets (PDF, Word, Excel or text), review and confirm terms.')
        st.button('Upload Deal Sheets', key='home_upload', on_click=goto,
                  args=(progress.PAGES[1],), width='stretch')
    with c[3]:
        st.markdown('**Open Saved Analysis**')
        st.caption('Restore an analysis you saved earlier (identity is verified).')
        if st.button('Open Saved Analysis', key='home_open_saved', width='stretch'):
            st.session_state['home_open'] = True
    if st.session_state.get('home_open'):
        analysis_pages.open_saved_panel(s, key='home_open')
    st.subheader('Your progress')
    steps = progress.workflow(s)
    for stp in steps:
        a, b, d = st.columns([3, 6, 2])
        a.markdown(f'{stp["mark"]} **{stp["page"]}**')
        b.caption(stp['detail'])
        d.button('Open', key=f'home_go_{stp["page"][0]}', on_click=goto, args=(stp['page'],))
    nxt = progress.next_step(s)
    if nxt:
        st.info(f'Next step: **{nxt["page"]}** - {nxt["detail"]}.')
    else:
        st.success('Every required step is complete.')
    st.caption('✔ done   ○ to do   ⚠ needs attention   – optional.  Results are model-implied '
               'under stated assumptions: not credit ratings and not calibrated probabilities.')
