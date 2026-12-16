"""Integrated path inspection (CV11 W5): covenant context of the selected verified path."""
import pandas as pd
import streamlit as st

from .. import cov_path as CP


def covenant_classes(s):
    """Covenant path classes of the current covenant run ({} when none or stale)."""
    r = s.cov_run
    if r is None or s.cov_result_status()[0] != 'current':
        return {}
    a = r.sides.get('A') or r.sides.get('B')
    b = r.sides.get('B') if 'A' in r.sides and 'B' in r.sides and r.comparison else None
    cl = CP.classes(a['obs'], b['obs'] if b else None)
    return {f'Covenant: {CP.CLASS_LABELS[k]}': v for k, v in cl.items() if v}


def render(s, pid):
    r = s.cov_run
    if r is None:
        return
    status, why = s.cov_result_status()
    st.subheader(f'Covenant context of path {pid} (observational)')
    if status == 'stale':
        st.markdown(f'<div class="ws-stale">Covenant results are STALE: {why}. The panels below '
                    'are hidden until the analysis is run again.</div>', unsafe_allow_html=True)
        return
    st.caption('Read from the verified covenant observations of this very path. A covenant '
               'event is an observation: it is not a missed payment, not a realized loss and '
               'nothing is enforced. An unavailable test or date is shown as unavailable, '
               'never as failed or zero.')
    sides = list(r.sides)
    tabs = st.tabs(['Timeline'] + [f'Package {x}' for x in sides] +
                   (['A vs B'] if len(sides) == 2 else []))
    first = r.sides[sides[0]]
    i = first['obs'].outcome_set.path_ids.index(str(pid))
    with tabs[0]:
        for x in sides:
            d = r.sides[x]
            o = d['obs'].outcome_set.outcomes[i]
            fc = CP.financial_context(o)
            st.markdown(f'**Package {x}** - financial status `{fc["status"]}`' +
                        (f', default {fc["default_date"]} ({fc["default_type"]})'
                         if fc['defaulted'] else ', no default'))
            rows = CP.timeline(d['obs'], o, i, d['package'])
            if rows:
                df = pd.DataFrame(rows)
                df['same date as previous'] = df.pop('same_date_as_previous')
                st.dataframe(df, hide_index=True, width='stretch')
            else:
                st.caption('No financial default and no covenant event on this path.')
        st.caption('Chronological order of dates only. Items on the same date are marked: '
                   'their relative order is the contract\'s test-versus-determination rule '
                   'within one covenant and is otherwise not determined. The order implies no '
                   'cause.')
    for tab, x in zip(tabs[1:1 + len(sides)], sides):
        d = r.sides[x]
        rec = d['obs'].records[i]
        with tab:
            for c in rec.covenants:
                cid = c['covenant_id']
                with st.expander(f'{cid} ({c["metric"]}) - status {c["status"]}',
                                 expanded=bool(c['episodes'])):
                    if c['status'] != 'executed':
                        st.warning(f'Not executed on this path: {c.get("reason")}')
                        continue
                    st.dataframe(pd.DataFrame(CP.test_rows(c)), hide_index=True, width='stretch')
                    ep = CP.episode_rows(c)
                    if ep:
                        st.markdown('**Breach episodes, notice, cure and rights**')
                        st.dataframe(pd.DataFrame(ep), hide_index=True, width='stretch')
                        ck = CP.clock_rows(c)
                        if ck:
                            st.markdown('Grace / cure clocks')
                            st.dataframe(pd.DataFrame(ck), hide_index=True, width='stretch')
                    o = c['outcomes']
                    st.caption('Outcome classes: ' + ', '.join(
                        f'{k} {v.get("cls")}' for k, v in o.items() if isinstance(v, dict)
                        and 'cls' in v))
    if len(sides) == 2:
        with tabs[-1]:
            rows = CP.ab_rows(r.sides['A']['obs'], r.sides['B']['obs'], i)
            st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
            st.caption('Both packages observe the same verified path and financial outcome. '
                       '"Earlier in" compares the first failed-test dates only: an earlier '
                       'observed protection does not mean a lower loss, and no loss is changed.')
    from .. import cov_export as CE
    import json
    if CE.verification(s) is None:
        st.caption('Verify the covenant results on page 9 to enable the covenant path record '
                   'download.')
        return
    try:
        st.download_button('Download this path\'s covenant observation record (JSON)',
                           json.dumps(CE.audit_record(s, pid), indent=1),
                           file_name=f'covenant_path_{pid}.json', mime='application/json',
                           key=f'dl_cov_path_{pid}')
    except CE.CovExportRefused as e:
        st.caption(str(e))
