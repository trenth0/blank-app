"""Home page and guided navigation. Every control calls the real workspace service."""

from .. import progress
from . import analysis_pages, summary
from . import kit as st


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
        '<div class="ws-hero"><h1>Credit Structuring Workspace</h1><p>Compare financing '
        'structures for one borrower on identical simulated paths: default risk, recovery and '
        'lender return.</p></div>', unsafe_allow_html=True)
    nxt = progress.next_step(s)
    first = '<b>Start here.</b> Load Example shows a full run in under a minute.'
    if nxt is None:
        first = '<b>Every required step is complete.</b> Open the results below.'
    elif s.run is not None or s.input_mode != 'synthetic_example':
        first = f'<b>Next step:</b> {st.title_case(nxt["page"])}. {nxt["detail"].capitalize()}.'
    st.markdown(f'<div class="ws-first">{first}</div>', unsafe_allow_html=True)
    c = st.columns(4)
    with c[0]:
        _card('New Analysis', 'Enter your own deal.', 'New Analysis', 'home_new', on_click=_new_analysis, args=(s,))
    with c[1]:
        _card('Load Example', 'See a full synthetic run.', 'Load Example', 'home_example',
              on_click=_load_example, args=(s,), type='primary')
        st.button('Load Covenant Example', key='home_cov_example',
                  on_click=_load_covenant_example, args=(s,), width='stretch',
                  help='One shared financing structure and two different synthetic covenant '
                       'packages: review, confirm, then run (Quick mode, 200 paths).')
    with c[2]:
        _card('Upload Deal Sheets', 'Read terms from files.', 'Upload Deal Sheets', 'home_upload', on_click=goto,
              args=(progress.PAGES[1],))
    with c[3]:
        if _card('Open Saved Analysis', 'Pick up where you left off.', 'Open Saved Analysis', 'home_open_saved'):
            st.session_state['home_open'] = True
    with st.container(border=True):
        st.markdown('<div class="ws-card-title">Analyst Forecast Workspace</div>', unsafe_allow_html=True)
        st.caption('Turn bear, base and bull forecasts into thousands of paths, then see risk and '
                   'lender returns.')
        from . import aasc_page
        st.button('Open Forecast Workspace', key='home_aasc', on_click=aasc_page.open_aasc)
    if st.session_state.get('home_open'):
        analysis_pages.open_saved_panel(s, key='home_open')
    steps = progress.workflow(s)
    done = sum(1 for x in steps if x['state'] == 'done')
    st.progress(done / len(steps), text=f'{done} of {len(steps)} sections complete')
    if nxt:
        st.button(f'Continue: {st.title_case(nxt["page"])}', key='home_continue', on_click=goto,
                  args=(nxt['page'],), type='primary')
    if s.run is not None and s.result_status()[0] == 'current':
        st.subheader('Your Latest Results')
        summary.run_summary(s)
