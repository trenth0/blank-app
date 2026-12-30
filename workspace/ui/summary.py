"""Post-run result summary and the step navigation footer. Reads the real run only; every
figure comes from the backend-derived report rows, nothing is computed here."""
import html
import json


from .. import export, fmt, progress, report
from . import kit as st

P = progress.PAGES


def goto(page):
    st.session_state['page'] = page


def _cell(row, side, unit=None, diff=False):
    v = row[side]
    if v is None:
        return 'Not available'
    return fmt.by_unit(v, unit or row['unit'], diff)


def _row(rows, prefix):
    return next((x for x in rows if x['metric'].startswith(prefix)), None)


def _issue_text(i):
    if i['kind'] == 'refused_paths':
        return (f'{i["deal"]}: {i["count"]} of {i["of"]} paths REFUSED by the backend '
                f'({"; ".join(i["reasons"])}). No complete-population default frequency or '
                'expected loss is shown; refused paths are neither excluded nor counted as zero.')
    if i['kind'] == 'recovery_undetermined':
        return (f'{i["deal"]}: some recoveries are undetermined. Default information is kept; '
                'the affected loss estimates are undetermined.')
    return 'Paired comparison refused by the backend: ' + '; '.join(i['reasons'])


def _current_error(s):
    e = getattr(s, 'run_error', None)
    return e if e and e.get('key') == s.current_key() else None


def run_summary(s):
    """Banner + compact summary + buttons to the outputs. Distinguishes a failed attempt, a
    completed evaluation with incomplete risk results, and a complete-population result.
    Returns True when a current run is on screen."""
    err = _current_error(s)
    if err:
        st.markdown('<div class="ws-banner-bad"><b>The latest run attempt failed.</b> The '
                    f'backend refused it: {html.escape(err["message"])}. Nothing was produced by '
                    'this attempt; fix the inputs above and run again.</div>',
                    unsafe_allow_html=True)
    status, why = s.result_status()
    if s.run is None:
        if not err:
            st.info('No results yet. When the readiness check above passes, press '
                    '**Run Analysis**. Results appear here and in sections 5 to 8.')
        return False
    if status != 'current':
        st.markdown('<div class="ws-stale"><b>The last results are STALE.</b> '
                    f'{html.escape(str(why))}. They are hidden from this summary and cannot be '
                    'exported; run again.</div>', unsafe_allow_html=True)
        return False
    r = s.run
    comp = report.completeness(r)
    n = f'{r.risk_a["path_count"]:,}'
    if err:
        st.markdown(f'<div class="ws-banner-warn"><b>Earlier run retained.</b> The results below '
                    f'are from the earlier run of {html.escape(str(r.created))} with identical '
                    'inputs, not from the failed attempt above.</div>', unsafe_allow_html=True)
    elif comp['status'] == 'complete':
        st.markdown(f'<div class="ws-banner-ok"><b>Analysis complete.</b> {n} paths per '
                    f'structure, run in {r.seconds:.1f} s. The detailed outputs are in '
                    '<b>6 Risk comparison</b>, <b>7 Attribution</b>, <b>8 Path audit</b> and '
                    '<b>9 Report and save</b>.</div>', unsafe_allow_html=True)
    else:
        st.markdown(f'<div class="ws-banner-warn"><b>Evaluation finished, but the risk results '
                    f'are INCOMPLETE.</b> {n} paths per structure were evaluated in '
                    f'{r.seconds:.1f} s; the issues below mean not every headline metric exists. '
                    'Diagnostics are in <b>6 Risk comparison</b>, <b>8 Path audit</b> and '
                    '<b>9 Report and save</b>.</div>', unsafe_allow_html=True)
    for i in comp['issues']:
        if i['kind'] == 'comparison_refused':
            st.error(_issue_text(i))
        elif i['kind'] == 'refused_paths':
            st.error(_issue_text(i))
        else:
            st.warning(_issue_text(i))
    for lab, risk in (('Deal A', r.risk_a), ('Deal B', r.risk_b)):
        if risk['scope']['kind'] != 'all_contract_terms_executed':
            st.warning(f'{lab}: PARTIAL-CONTRACT ILLUSTRATION - {risk["scope"]["label"]}; '
                       f'limitations: {"; ".join(risk["scope"]["limitations"])}')
    rows = report.summary_rows(r)
    pd_, el = _row(rows, 'Model-implied borrower default frequency'), \
        _row(rows, 'Borrower claim expected loss')
    c = st.columns(5)
    c[0].metric('Deal A Default Frequency', _cell(pd_, 'deal_a') if pd_ else 'Not available')
    c[1].metric('Deal B Default Frequency', _cell(pd_, 'deal_b') if pd_ else 'Not available')
    c[2].metric('Deal A Borrower-Claim Expected Loss (USD m)',
                _cell(el, 'deal_a') if el else 'Not available',
                help='Borrower-claim expected loss, model-implied. Lender-level losses are in '
                     '6 Risk comparison.')
    c[3].metric('Deal B Borrower-Claim Expected Loss (USD m)',
                _cell(el, 'deal_b') if el else 'Not available')
    c[4].metric('Paths per Structure', n)
    missing = [x['reason'] for x in rows if x['reason'] and x['deal_a'] is None]
    if not pd_ or pd_['deal_a'] is None or not el:
        st.caption('Not available: ' + ('; '.join(sorted(set(missing))) or
                                         'no complete-population estimate exists for this run'))
    parts = []
    for lab, row in (('default frequency', pd_), ('borrower-claim expected loss', el)):
        if row and row['difference'] is not None:
            parts.append(f'{lab} {fmt.by_unit(row["difference"], row["difference_unit"], True)}')
    if r.comparison_refusal:
        st.markdown('**Key difference:** not available - the backend refused the paired '
                    'comparison. Standalone values above are not a paired result.')
    elif parts and not err:
        st.markdown('**Key difference (Deal B minus Deal A, same paths):** ' + '; '.join(parts))
    elif not parts and not err:
        st.markdown('**Key difference:** not available for this run.')
    st.caption('Model-implied under stated assumptions; not a rating or a calibrated '
               'probability. ' + r.coverage['statement'])
    b = st.columns(4)
    b[0].button('View Risk Comparison', key='goto_results', on_click=goto, args=(progress.PAGE['results'],),
                type='primary', width='stretch')
    b[1].button('View Attribution', key='goto_attr', on_click=goto, args=(progress.PAGE['attribution'],),
                width='stretch')
    b[2].button('View Path Audit', key='goto_audit', on_click=goto, args=(progress.PAGE['audit'],),
                width='stretch')
    b[3].download_button('Download Report' + (' (incomplete results)'
                                              if comp['status'] == 'incomplete' else ''),
                         json.dumps(export.run_bundle(s, attribution=s.attribution,
                                                      include_excerpts=False), indent=1),
                         file_name='credit_structuring_report.json', mime='application/json',
                         key='download_report_run', width='stretch')
    return True


def footer(s, page):
    """Back / Next buttons under every page, in workflow order."""
    i = P.index(page)
    st.divider()
    b, _, n = st.columns([3, 5, 3])
    if i > 0:
        b.button(f'← {st.title_case(P[i - 1])}', key='nav_back', on_click=goto, args=(P[i - 1],))
    if i < len(P) - 1:
        n.button(f'{st.title_case(P[i + 1])} →', key='nav_next', on_click=goto, args=(P[i + 1],),
                 type='primary', width='stretch')
