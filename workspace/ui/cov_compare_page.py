"""Covenant comparison and attribution (CV11 W4): eligibility card, paired B - A comparison
and exact attribution of the actual verified Package B. All figures come from the verified
backend documents; the page only selects, labels and explains."""
import altair as alt
import pandas as pd
import streamlit as st

from .. import cov_compare as CC
from .. import cov_views as V
from .. import covenants as cv

MODE_LABEL = {'financing_comparison': 'Financing comparison',
              'covenant_comparison': 'Covenant comparison'}
MIGRATION_NOTE = ('Not-at-risk is kept distinct from compliance; a cell with an unknown on '
                  'either side is an undetermined migration, never a created or avoided event.')


def note(text):
    st.markdown(f'<div class="ws-note">{text}</div>', unsafe_allow_html=True)


def mode_selector(s, prepared):
    """The two labelled analysis modes. The covenant mode is offered only when the backend
    makes it possible (identical financing economics and both packages analysed)."""
    m = cv.comparison_mode(s.cov, prepared)
    st.markdown(f'**Analysis mode available:** {MODE_LABEL.get(m["mode"], "Financing comparison")}')
    st.write(m['explanation'])
    return m


def _pd_text(pd_):
    st_ = pd_['status']
    if st_ == 'complete':
        p = pd_['point']
        return f'{100 * p["value"]:+.1f} pp ({p["numerator"]}/{p["denominator"]} of paths)'
    if st_ == 'bounded':
        lo = pd_['marginal_difference_bounds']['lower']
        hi = pd_['marginal_difference_bounds']['upper']
        return f'between {100 * lo["value"]:+.1f} and {100 * hi["value"]:+.1f} pp (unknown paths)'
    return f'{V.STATUS_LABEL.get(st_, st_)}: {pd_.get("reason", "")}'


def eligibility_card(s):
    el = CC.eligibility(s, s.cov_run)
    st.markdown('##### Eligibility for a paired covenant comparison')
    if not el['available']:
        st.info('; '.join(el['reasons']))
        return el
    st.dataframe(pd.DataFrame(el['checks']), hide_index=True, width='stretch')
    if el['eligible']:
        st.success('Eligible: both packages are observed on the identical verified financial '
                   'outcomes, so the covenant results can be compared path by path (B minus A).')
    else:
        st.error('NOT eligible: ' + '; '.join(el['reasons']) + '. The financial comparison and '
                 'each standalone covenant report remain available; no isolated covenant '
                 'comparison or attribution is possible when the financing differs.')
    if el['outputs']:
        df = pd.DataFrame(el['outputs'])
        st.markdown('**Compared and refused outputs** (refusals are shown, never hidden)')
        st.dataframe(df, hide_index=True, width='stretch')
    return el


def paired(s):
    r = s.cov_run
    cmpd = r.comparison
    if cmpd is None:
        return
    st.markdown('##### Paired comparison (Package B minus Package A, same paths)')
    st.caption('Differences are B - A. Percentage-point differences are of full-population '
               'frequencies; a bounded difference is a range, never a point.')
    basis = CC.comparison_basis(r)
    cid = st.selectbox('Covenant', list(cmpd['covenants']), key='cmp_cov',
                       format_func=lambda c: f'{c} ({cmpd["covenants"][c]["status"]})')
    e = cmpd['covenants'][cid]
    b = basis.get(cid) or {}
    label = ('whole-horizon comparison (the threshold schedules differ: tests compared on the '
             'identical test dates over the whole horizon)' if b.get('schedule_difference')
             else 'identical-date comparison (same test calendar and thresholds)')
    st.markdown(f'**Basis:** {b.get("kind")} - {label}. Measurement bases: {b.get("basis")}.')
    if e['status'] != 'compared':
        st.warning(f'{cid} is not compared: {e.get("reason", e["status"])}')
        return
    rows = []
    rep_a = r.sides['A']['report'].content['covenants'][cid]['outputs'] or {}
    rep_b = r.sides['B']['report'].content['covenants'][cid]['outputs'] or {}
    for name, o in e['outputs'].items():
        pdif = o['paired_difference']
        mig = o['migration']
        rows.append(dict(
            output=V.OUTPUT_LABEL.get(name, name),
            A=V.estimate_text((rep_a.get(name) or {}).get('full_population')),
            B=V.estimate_text((rep_b.get(name) or {}).get('full_population')),
            B_minus_A=_pd_text(pdif), created=mig['event_creation'],
            avoided=mig['event_avoidance'], persisted=mig['event_persistence'],
            undetermined=mig['undetermined']))
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
    out = st.selectbox('Migration table', list(e['outputs']), key='cmp_out',
                       format_func=lambda n: V.OUTPUT_LABEL.get(n, n))
    mig = e['outputs'][out]['migration']
    st.caption('Rows: Package A class; columns: Package B class (path counts). ' + MIGRATION_NOTE)
    df = pd.DataFrame(mig['rows_A_columns_B']).T
    df.index.name = 'A \\ B'
    st.dataframe(df, width='stretch')
    t1, t2 = st.tabs(['Per test date', 'Headroom (path minimum)'])
    with t1:
        pdr = e['per_date']
        if pdr.get('status') == 'compared':
            st.dataframe(pd.DataFrame([{k: v for k, v in x.items()
                                        if k != 'difference_failed_bounds_B_minus_A'}
                                       for x in pdr['rows']]), hide_index=True, width='stretch')
        else:
            st.info(f'Per-date comparison {pdr.get("status")}: {pdr.get("reason", "")}')
    with t2:
        h = e['headroom']
        if h['status'] == 'compared':
            st.caption(f'{h["quantity"]}: {h["paths_compared"]} paths compared, '
                       f'{h["paths_excluded_not_exact"]} excluded because a path minimum is not '
                       'exact on both sides (never counted as zero).')
            if h['quantiles']:
                st.dataframe(pd.DataFrame([dict(quantile=q, difference=v)
                                           for q, v in h['quantiles'].items()]),
                             hide_index=True)
            else:
                st.info('No path has an exact path-minimum headroom on both sides, so no '
                        'difference distribution exists (not zero).')
        else:
            st.info(f'Headroom comparison {h["status"]}: {h.get("reason", "")}')
    fin = cmpd['financial']
    st.markdown('**Financial outcomes are identical** (structural invariance: ' +
                ('yes' if fin['structural_invariance'] else 'NO') + '). Observational covenants '
                'change no default, recovery or loss; a zero financial attribution is stated '
                'only for metrics that are defined.')
    with st.expander('Comparison identities'):
        st.json(dict(fingerprint=cmpd['fingerprint'], binding=cmpd['binding']))


# ------------------------------------------------------------------ attribution
def _candidates(s):
    doc_a, doc_b = s.cov.document('A'), s.cov.document('B')
    return CC.candidate_changes(doc_a, doc_b)


def attribution_controls(s):
    r = s.cov_run
    st.markdown('##### Attribution of the A -> B covenant differences')
    note('Exact Shapley attribution from Package A to the ACTUAL verified Package B: every '
         'coalition of the typed change groups is a package observed on the same verified '
         'measurements. Financial outcomes are identical in every coalition. This is a '
         'separate action; it is never run automatically.')
    changes, unresolved = _candidates(s)
    if not changes and not unresolved:
        st.info('The two packages have identical executable terms: nothing to attribute.')
        return
    if unresolved:
        st.error('Differences that no supported typed change can express (attribution would not '
                 'reproduce Package B and is blocked):')
        st.dataframe(pd.DataFrame(unresolved), hide_index=True, width='stretch')
    st.markdown('**Detected typed changes (A -> B).** Give changes the same group name to treat '
                'them as one group; a group of several changes needs a rationale. At most 6 '
                'groups (64 coalition evaluations).')
    df = pd.DataFrame([dict(change=c['id'], template=CC.TEMPLATES[c['op']],
                            covenant=c['covenant_id'], to_value=str(c['value']), group=c['id'])
                       for c in changes])
    ed = st.data_editor(df, key='attr_changes', hide_index=True, width='stretch',
                        disabled=['change', 'template', 'covenant', 'to_value'])
    assignment = {row['change']: str(row['group']).strip() or row['change']
                  for _, row in ed.iterrows()}
    multi = sorted({g for g in assignment.values() if list(assignment.values()).count(g) > 1})
    rationales = {}
    for g in multi:
        rationales[g] = st.text_input(f'Rationale for grouping into "{g}"', key=f'rat_{g}')
    groups = CC.build_groups(changes, assignment, rationales)
    if CC.sync_attribution(s, groups):
        st.info('The groups, assignments or rationales changed: the previous attribution no '
                'longer applies and was discarded. The financial and covenant results remain '
                'current.')
    plan = CC.plan_text(r, groups)
    contract = r.sides['A']['contract']
    problems, _ = CC.endpoint_problems(s.cov.document('A'), s.cov.document('B'), groups, contract)
    c = st.columns(4)
    c[0].metric('Paths', plan['paths'])
    c[1].metric('Groups', plan['groups'])
    c[2].metric('Coalition evaluations', plan['coalitions'])
    c[3].metric('Output', 'all eligible')
    last = s.engine.timings.get('attribution_seconds')
    st.caption('Measured runtime: ' + (f'the last attribution took {last:.0f} s for '
                                       f'{s.engine.timings["attribution_coalitions"]} '
                                       'coalitions on this machine' if last else
                                       'not measured yet in this session (about 10 s per '
                                       'coalition at 1,000 paths was measured on the reference '
                                       'machine)'))
    if problems:
        st.error('Cannot start: ' + '; '.join(problems))
    go = st.button(f'Calculate covenant attribution ({plan["coalitions"]} coalitions)',
                   type='primary', disabled=bool(problems) or not groups, key='run_cov_attr')
    if go:
        with st.spinner(f'Observing {plan["coalitions"]} coalition packages on the verified '
                        'measurements'):
            doc, why, dt = CC.run_attribution(s.engine, s, r, groups)
        CC.store_attribution(s, r, doc, why, dt, groups)
    att = CC.current_attribution(s)
    if att is None:
        return
    if att['problems']:
        st.error('Attribution refused: ' + '; '.join(att['problems']))
        return
    show_attribution(s, att['doc'])


def show_attribution(s, doc):
    st.success('Attribution complete: the all-groups coalition is bound to the actual verified '
               f'Package B ({doc["alternative_endpoint"]["status"]}).')
    rows = CC.attribution_rows(doc)
    att = [x for x in rows if x['status'] == 'attributed']
    ref = [x for x in rows if x['status'] != 'attributed']
    names = [f'{x["covenant"]} - {x["output"]}' for x in att]
    if att:
        pick = st.selectbox('Output', names, key='attr_out')
        x = att[names.index(pick)]
        pp = x['output'] != 'headroom_median_exact_minimum'
        unit = 'percentage points' if pp else 'metric units'
        scale = 100 if pp else 1
        if not x['representable']:
            st.warning('Some exact values are not representable as floating-point numbers; '
                       'they are shown in the exact table only and never plotted as zero or '
                       'infinity.')
        else:
            c = st.columns(3)
            c[0].metric('Package A (baseline)', f'{scale * x["baseline"]:.2f}' +
                        (' %' if pp else ''))
            c[1].metric('Package B (alternative)', f'{scale * x["alternative"]:.2f}' +
                        (' %' if pp else ''))
            c[2].metric('B - A', f'{scale * x["total"]:+.2f}' + (' pp' if pp else ''))
            df = pd.DataFrame([dict(group=g, contribution=scale * v)
                               for g, v in x['contributions'].items()])
            ch = alt.Chart(df).mark_bar().encode(
                y=alt.Y('group:N', sort='-x', title=None),
                x=alt.X('contribution:Q', title=f'Shapley contribution ({unit})'),
                color=alt.condition(alt.datum.contribution > 0, alt.value('#8b7cf6'),
                                    alt.value('#4f9dff')),
                tooltip=['group', alt.Tooltip('contribution:Q', format='.3f')]).properties(
                height=40 * max(len(df), 3) + 40)
            st.altair_chart(ch, width='stretch')
            st.caption(f'Contributions sum exactly to B - A (efficiency '
                       f'{"exact" if x["efficiency_exact"] else "NOT exact"}). Positive values '
                       'move the output toward more events; the sign is a change in an '
                       'observed frequency or headroom, not a credit improvement.')
    if ref:
        with st.expander(f'Refused outputs ({len(ref)})', expanded=True):
            st.dataframe(pd.DataFrame([dict(covenant=x['covenant'], output=x['output'],
                                            reason=x['reason']) for x in ref]), hide_index=True,
                         width='stretch')
    st.markdown('**Financial attribution:** ' + doc['financial']['attribution'] + '. ' +
                'Coalitions with an unknown outcome refuse the affected output; they are never '
                'treated as zero.')
    with st.expander('Coalition identities'):
        st.json(dict(fingerprint=doc['fingerprint'], coalitions=doc['coalitions_evaluated'],
                     estimator=doc['estimator']))


def render(s, prepared=None):
    """Covenant comparison mode content."""
    if s.cov_run is None:
        st.info('Run the analysis with both covenant packages confirmed to compare them.')
        return
    status, why = s.cov_result_status()
    if status == 'stale':
        st.markdown(f'<div class="ws-stale"><b>STALE COVENANT RESULTS.</b> {why}. Run again.'
                    '</div>', unsafe_allow_html=True)
        return
    el = eligibility_card(s)
    if el['eligible']:
        paired(s)
        attribution_controls(s)
