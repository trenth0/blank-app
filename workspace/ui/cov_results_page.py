"""Covenant risk results (CV11 W3): executive summary, covenant summary, headroom, springing
activation, timing, cure, rights and joint contractual x financial tables. Everything shown
is read from the verified covenant report of the run on screen; nothing is recomputed."""
import pandas as pd
import streamlit as st

from .. import cov_views as V
from .. import covenants as cv
from .. import fmt, report

LEGEND = ('**Reading the statuses:** ● Complete (every path determined) · ◐ Bounded (some paths '
          'unknown: a range, not a point) · ◑ Conditional (only paths with a known outcome) · '
          '○ Undefined · – Not applicable · ✖ Refused · ⊘ Not executed. Unknown is never zero, '
          'inactive is never compliant, censored is never survival.')


def note(text):
    st.markdown(f'<div class="ws-note">{text}</div>', unsafe_allow_html=True)


def banner(s):
    """Stale / blocked / error banners. Returns True when a covenant run exists."""
    for r in s.cov_blocked:
        st.warning('Covenant analysis was not executed: ' + r)
    if s.cov_error:
        st.error('The covenant observation was refused: ' + s.cov_error)
    if s.cov_run is None:
        if not s.cov_blocked and not s.cov_error:
            st.info('No covenant results: no covenant package was analysed in the current run '
                    '(define and confirm packages on step 4, then run again).')
        return False
    status, why = s.cov_result_status()
    if status == 'stale':
        st.markdown(f'<div class="ws-stale"><b>STALE COVENANT RESULTS.</b> {why}. The figures '
                    'below belong to the previous covenant inputs; run again before relying on '
                    'them. They are not exported as current.</div>', unsafe_allow_html=True)
    return True


def executive(s, side):
    d = s.cov_run.sides[side]
    st.markdown(f'##### Package {side}: executive summary')
    st.caption('Financial metrics come from the unchanged financial analysis of this deal '
               '(model-implied, synthetic). Covenant frequencies are observations on those same '
               'paths; they change no financial figure.')
    wanted = ('Model-implied borrower default frequency', 'Conditional EAD (borrower claim)',
              'Exposure-weighted LGD (borrower claim)', 'Borrower claim expected loss',
              'Lender expected loss')
    fin = {x['metric']: x for x in report.summary_rows(s.run) if x['metric'] in wanted}
    cols = st.columns(len(wanted))
    key = 'deal_a' if side == 'A' else 'deal_b'
    for col, name in zip(cols, wanted):
        x = fin.get(name)
        with col:
            if x is None or x[key] is None:
                col.metric(name, 'Undefined')
                col.caption((x or {}).get('reason') or 'not defined for this outcome set')
            else:
                col.metric(name, fmt.by_unit(x[key], x['unit']))
    rows = V.summary_rows(d['report'].content, d['package'])
    heads = [r for r in rows if r['output'] in (V.OUTPUT_LABEL['test_failure'],
                                                V.OUTPUT_LABEL['uncured_breach'],
                                                V.OUTPUT_LABEL['contractual_eod'])]
    if heads:
        st.markdown('**Covenant observation frequencies** (full financial population as the '
                    'denominator unless stated)')
        df = pd.DataFrame(heads)[['covenant', 'output', 'execution', 'full_population',
                                  'conditional']]
        df.columns = ['Covenant', 'Output', 'Execution', 'Full population', 'Conditional on '
                                                                           'known outcomes']
        st.dataframe(df, hide_index=True, width='stretch')
    cov_rows = cv.execution_coverage(s.cov, side, d['report'].content, s.cov_result_status()[0] != 'current')
    cnt = {}
    for r in cov_rows:
        cnt[cv.EXECUTION_STATES[r['status']]] = cnt.get(cv.EXECUTION_STATES[r['status']], 0) + 1
    st.caption('Execution coverage: ' + '; '.join(f'{k} {v}' for k, v in sorted(cnt.items())))


def detail(s, side):
    d = s.cov_run.sides[side]
    rep = d['report'].content
    ids = list(rep['covenants'])
    cid = st.selectbox('Covenant detail', ids, key=f'covdetail_{side}',
                       format_func=lambda c: f'{c} - {rep["covenants"][c]["metric"]}')
    e = rep['covenants'][cid]
    doc = V.package_index(d['package'])[cid]
    st.markdown(f'**{cid}** - {cv.formula(dict(doc, profile=doc["profile"]))}')
    st.caption(cv.activation_text(doc))
    scope = e['scope']
    if scope['label'] != 'executed':
        st.warning(f'Execution: {V.status_text(scope["label"])}. '
                   + ('; '.join(scope['reasons']) or e.get('note', '')))
        if e['outputs'] is None:
            return
    t1, t2, t3, t4, t5 = st.tabs(['Per-date population', 'Headroom', 'Timing', 'Cure and rights',
                                  'Joint with financial status'])
    with t1:
        rows = V.activation_rows(e)
        if rows:
            st.caption('Population, failure and activation completeness are separate. A '
                       'springing covenant counts as inactive (never compliant) when its '
                       'trigger does not hold.' if e['springing'] else
                       'Activation: not applicable (the covenant is always tested).')
            st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
        st.caption(' · '.join(f'**{k}**: {v}' for k, v in rep['legacy_aliases'].items()))
    with t2:
        pm = V.path_minimum(e)
        unit = pm['units']
        st.caption(f'Headroom is in the metric\'s own units ({unit}); zero is the covenant '
                   'boundary (negative = failed test). A date without an active test has no '
                   'headroom, never a zero.')
        hr = V.headroom_rows(e)
        if hr:
            df = pd.DataFrame(hr)
            st.dataframe(df, hide_index=True, width='stretch')
            ab = [c for c in df.columns if c.startswith('abs q')]
            if ab and df[ab].notna().any().any():
                st.line_chart(df.set_index('measured')[ab], height=240)
        c1, c2 = st.columns(2)
        for col, key, lab in ((c1, 'exact', 'Path-minimum headroom (every at-risk test determined)'),
                              (c2, 'upper_bound', 'Upper bound of path-minimum headroom '
                                                  '(some tests unknown; NOT pooled with the '
                                                  'exact distribution)')):
            x = pm[key]
            with col:
                st.markdown(f'**{lab}**')
                if x and x.get('quantiles'):
                    st.dataframe(pd.DataFrame([dict(quantile=q, headroom=v)
                                               for q, v in x['quantiles'].items()]),
                                 hide_index=True)
                    st.caption(f'{x["count"]} paths')
                else:
                    st.caption('no paths in this class')
        st.caption(f'Not available: {pm["unavailable"]} paths; without an active test: '
                   f'{pm["without_active_test"]}. Population: {pm["population"]}.')
    with t3:
        tr = V.timing_rows(e)
        if tr:
            st.dataframe(pd.DataFrame(tr).fillna(''), hide_index=True, width='stretch')
        for name, lab in (('first_failed_test', 'First failed test (days from closing)'),
                          ('first_contractual_eod', 'First contractual event of default (days '
                                                    'from closing)')):
            x = V.timing_detail(e, name)
            if x and x.get('counts'):
                st.markdown(f'**{lab}**: ' + ', '.join(f'{k} {v}' for k, v in
                                                       x['counts'].items()))
                for k in ('exact_days_from_closing', 'interval_earliest_days',
                          'interval_latest_days'):
                    if x.get(k) and x[k].get('quantiles'):
                        st.caption(x[k]['label'])
                        st.dataframe(pd.DataFrame([dict(quantile=q, days=v) for q, v in
                                                   x[k]['quantiles'].items()]), hide_index=True)
        st.caption(e['timing'].get('note', ''))
    with t4:
        cr = e['cure_and_rights']
        st.caption(cr.get('note', ''))
        rr = V.rights_rows(e)
        if rr:
            st.markdown('**Conditional rights: eligibility is observed; no right is exercised**')
            st.dataframe(pd.DataFrame(rr), hide_index=True)
        for k in ('cure_windows', 'cure_requirements'):
            if cr.get(k):
                st.markdown(f'**{k.replace("_", " ").capitalize()}**')
                st.json(cr[k])
    with t5:
        for name, rows in V.joint_tables(e).items():
            st.markdown(f'**{V.OUTPUT_LABEL.get(name, name)} x financial status**')
            st.dataframe(pd.DataFrame(rows), hide_index=True)
        st.caption(e['joint'].get('note', ''))
    with st.expander('Audit identities'):
        st.json(dict(report_fingerprint=d['report'].fingerprint, binding=rep['binding'],
                     trust=d['obs'].trust))


def render(s):
    st.subheader('Covenant risk (observational)')
    note(cv.DISCLOSURE)
    if not banner(s):
        return
    st.caption(LEGEND)
    if s.cov_run.synthetic:
        st.warning('This run uses a SYNTHETIC notice assumption (visibly labelled on the '
                   'Covenants step). It is illustrative and must not be read as a real notice '
                   'practice.')
    tabs = st.tabs([f'Package {x}' for x in s.cov_run.sides])
    for tab, side in zip(tabs, s.cov_run.sides):
        with tab:
            executive(s, side)
            st.markdown('##### Covenant summary')
            rows = V.summary_rows(s.cov_run.sides[side]['report'].content,
                                  s.cov_run.sides[side]['package'])
            st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
            st.markdown('##### Covenant detail')
            detail(s, side)
