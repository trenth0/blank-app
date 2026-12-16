"""Attribution, path audit and export pages (display only)."""
import json

import pandas as pd
import streamlit as st

from .. import audit_view, export, fmt, report, service
from .app import coverage_banner, note, stale_banner


def attribution(s):
    st.header('Incremental risk attribution (Deal A -> Deal B)')
    note('Uses the accepted V0.6.5 dated attribution: every subset of change groups is a '
         'separately executed contract on the same verified paths; infeasible subsets are '
         'reported, never skipped; exact Shapley only when every subset is executable. '
         'Borrower and lender attribution are reported separately.')
    if not stale_banner(s):
        return
    r = s.run
    p = r.prepared
    coverage_banner(s)
    ok, why = p.attribution_availability()
    groups = p.alt['groups'] if p.alt else []
    st.markdown('**Detected contractual differences (typed change groups)**')
    st.dataframe(pd.DataFrame([dict(group=g.id, label=g.label, changes=len(g.changes),
                                    documentation=g.documentation or '') for g in groups]),
                 width='stretch', hide_index=True)
    if not ok:
        st.error('Attribution unavailable: ' + '; '.join(why))
        return
    n, k_ = service.subset_count(p)
    st.markdown(f'**{k_} groups -> {n} contract evaluations** on {r.risk_a["path_count"]} paths '
                f'(each evaluation executes one complete contract on every path).')
    if n > 16:
        st.warning(f'{n} subset evaluations: this can take a long time. Run explicitly only '
                   'if needed; the first-release default is a small number of groups and a '
                   'screening path count.')
    with st.expander('Advanced: evaluation budget'):
        budget = st.number_input('Maximum contract evaluations', 2, 64, min(64, max(n, 2)),
                                 key='attr_budget')
    confirm = st.checkbox(f'Yes, run {n} contract evaluations now', value=n <= 8,
                          key='attr_confirm')
    if st.button('Calculate Attribution', type='primary', disabled=not confirm,
                 key='calc_attr'):
        with st.spinner('Executing every subset on the same paths'):
            s.attribution = service.attribution(r, max_evaluations=int(budget))
    att = s.attribution
    if not att:
        return
    if att.get('status') in ('unavailable', 'refused'):
        st.error(f'Attribution {att["status"]}: ' + '; '.join(att.get('reasons', [])))
        return
    st.markdown(f'Status: **{att["status"]}** ({att["evaluations"]} evaluations)')
    st.dataframe(pd.DataFrame(att['feasibility']), width='stretch', hide_index=True)
    for lvl, title in (('borrower', 'Borrower claim expected loss'),
                       ('lender', 'Lender expected loss')):
        L = att.get(lvl)
        if not L:
            continue
        st.subheader(f'{title} attribution [USD m]')
        rows = []
        sh = (L.get('shapley') or {}).get('value')
        for gid in [g['id'] for g in att['groups']]:
            oat = L['one_at_a_time'].get(gid) or {}
            rows.append(dict(group=gid, one_at_a_time=oat.get('estimate'),
                             shapley=(sh['components'][gid]['estimate'] if sh else None),
                             shapley_se=(sh['components'][gid].get('standard_error')
                                         if sh else None)))
        st.dataframe(pd.DataFrame(rows), width='stretch', hide_index=True)
        st.caption(f'Total change {fmt.signed(L["total"]["estimate"], 4)}; interaction '
                   f'residual {fmt.signed((L["interaction_residual"] or {}).get("estimate"), 4)}'
                   + ('' if sh else f'; Shapley undefined: {L["shapley"].get("reason")}'))
        pw = L.get('pairwise_interactions') or {}
        if pw:
            st.dataframe(pd.DataFrame([dict(pair=kk, estimate=v.get('estimate'))
                                       for kk, v in pw.items()]), hide_index=True)
    for n_ in att.get('notes', []):
        note(n_)


CLASSES = {'Avoided defaults (A default, B performing)': 'avoided_defaults',
           'New defaults (B only)': 'new_defaults', 'Common defaults': 'common_defaults',
           'Defaulting under Deal A': 'defaulting_a', 'Defaulting under Deal B': 'defaulting_b',
           'Performing under both': 'performing_both', 'Refused paths': 'refused'}


def audit(s):
    st.header('Individual path audit (deterministic replay)')
    note('The selected path is re-executed with the same verified inputs; the replayed '
         'outcome must equal the batch outcome bit for bit (backend check). Explanations are '
         'factual comparisons of ledger events, not causal narratives.')
    if not stale_banner(s):
        return
    r = s.run
    coverage_banner(s)
    from . import cov_path_page
    cls = service.path_classes(r)
    ccls = cov_path_page.covenant_classes(s)
    a, b = st.columns(2)
    label = a.selectbox('Path class', [c for c in CLASSES if cls[CLASSES[c]]] + list(ccls)
                        or list(CLASSES))
    ids = ccls[label] if label in ccls else cls[CLASSES[label]]
    if not ids:
        st.info('No path in this class.')
        return
    pid = b.selectbox(f'Path ({len(ids)} in class)', ids)
    if st.button('Inspect Path', type='primary', key='inspect_path'):
        st.session_state['audit'] = (pid, service.audit(r, pid))
    au = st.session_state.get('audit')
    if not au or au[0] not in r.os_a.path_ids:
        return
    pid, res = au
    cov_path_page.render(s, pid)
    st.subheader(f'Path {pid}: factual differences')
    for line in audit_view.differences(res):
        st.markdown(f'- {line}')
    cols = st.columns(2)
    for col, side, lab in ((cols[0], 'deal_a', 'Deal A'), (cols[1], 'deal_b', 'Deal B')):
        x = res[side]
        o, rr = x['outcome'], x['result']
        with col:
            st.markdown(f'**{lab}** - status `{o.status}`')
            if rr is None:
                st.error(f'Refused: {o.refusal_reason}')
                continue
            led = pd.DataFrame(audit_view.ledger_rows(rr))
            st.markdown('Cash ledger (USD m; operating flow, taxes, interest, principal, cash, '
                        'total debt per ledger period)')
            st.dataframe(led, height=260, width='stretch', hide_index=True)
            st.line_chart(led.set_index('date')[['closing_cash', 'debt']], height=180)
            bal, why = audit_view.facility_balances(rr)
            st.markdown('Facility principal balances (running sum of dated balance events, '
                        'reconciled to the ledger debt at every date)')
            if bal is None:
                st.caption(why)
            else:
                bdf = pd.DataFrame(bal)
                st.dataframe(bdf, height=200, width='stretch', hide_index=True)
            st.markdown('Dated events (interest, amortization, revolver draws/repayments, fees, '
                        'PIK, sweeps, taxes, refinancing, default)')
            st.dataframe(pd.DataFrame(audit_view.event_rows(rr)), height=240, width='stretch',
                         hide_index=True)
            st.markdown('Released statements (LTM EBITDA available at each date)')
            st.dataframe(pd.DataFrame(audit_view.snapshot_rows(rr)), height=180,
                         width='stretch', hide_index=True)
            rs = audit_view.recovery_summary(o)
            if rs:
                st.markdown('Recovery valuation and claims')
                st.dataframe(pd.DataFrame(audit_view.claims_rows(o)), width='stretch',
                             hide_index=True)
                with st.expander('Advanced / technical details: valuation record'):
                    st.json({k_: str(v) for k_, v in rs.items()})
            st.markdown('Lender cash flows (dated; outflows negative)')
            st.dataframe(pd.DataFrame(x['lender_ledger'] or [],
                                      columns=['date', 'facility', 'cohort', 'kind',
                                               'amount']), height=200, width='stretch',
                         hide_index=True)
    try:
        st.download_button('Download this path audit (JSON)',
                           json.dumps(export.audit_record(s, res), indent=1, default=str),
                           file_name=f'path_audit_{pid}.json', mime='application/json')
    except export.ExportRefused as e:
        st.caption(f'Download unavailable: {e}')


def export_page(s):
    st.header('Report and saved analyses')
    note('Exports contain inputs, contracts, identities and backend reports, each labelled '
         'with its run, its result status and its scope. They contain no credentials, no raw '
         'uploaded documents and no provider metadata. Uploaded documents and generated '
         'outputs are not stored in the repository.')
    incl = st.checkbox('Include source excerpts and clause text in files (confidential - off '
                       'by default; otherwise only their length and SHA-256 are written)',
                       key='excerpts')
    st.subheader('Save Analysis')
    st.caption('Your current inputs, reviewed document terms and approvals (no results). '
               'Open it later from the Home page.')
    st.download_button('Save Analysis', json.dumps(export.analysis_bundle(s, incl), indent=1),
                       file_name='credit_structuring_analysis.json', mime='application/json',
                       key='save_analysis')
    st.subheader('Download Report')
    status, why = s.result_status()
    if status == 'none':
        st.info('No results yet. Press Run Analysis first.')
    elif status == 'stale':
        st.warning(f'The last run is STALE ({why}). A stale result is not exported as a '
                   'current result: press Run Analysis again to refresh it.')
    else:
        coverage_banner(s)
        st.download_button('Download Report (JSON: scope, inputs, contracts, identities, '
                           'reports)', json.dumps(export.run_bundle(
                               s, attribution=s.attribution, include_excerpts=incl), indent=1),
                           file_name='credit_structuring_report.json',
                           mime='application/json', type='primary', key='download_report')
        c1, c2 = st.columns(2)
        c1.download_button('Summary metrics (CSV)',
                           export.summary_csv(s, report.summary_rows(s.run)),
                           file_name='summary_metrics.csv', mime='text/csv')
        c2.download_button('Per-path outcomes, both deals (CSV)', export.outcomes_csv(s),
                           file_name='path_outcomes.csv', mime='text/csv')
    covenant_exports(s, incl)
    with st.expander('Advanced / technical details'):
        if s.run is not None:
            st.markdown('**Run identities**')
            st.json(s.run.identities())
        c1, c2 = st.columns(2)
        c1.download_button('Deal A (workspace deal JSON)',
                           json.dumps(export.redact_inputs(s.snapshot(), incl)['deal_a'],
                                      indent=1), file_name='deal_a.json',
                           mime='application/json')
        c2.download_button('Deal B (workspace deal JSON)',
                           json.dumps(export.redact_inputs(s.snapshot(), incl)['deal_b'],
                                      indent=1), file_name='deal_b.json',
                           mime='application/json')
    st.subheader('Open a saved analysis')
    open_saved_panel(s, key='export_open')


def open_saved_panel(s, key):
    """Upload + restore (atomic, identity-checked). Replaces the whole session."""
    up = st.file_uploader('Saved analysis or report file', type=['json'], key=f'{key}_up')
    if up is not None and st.button('Open Saved Analysis', key=f'{key}_btn'):
        try:
            export.restore_inputs(s, json.loads(up.getvalue().decode('utf-8')))
            st.session_state['ver'] = st.session_state.get('ver', 0) + 1
            st.session_state.pop('audit', None)
            st.success('Analysis restored (identity verified). Press Run Analysis to '
                       'reproduce the results.')
            for n in (getattr(s, 'restore_notes', None) or {}).get('notes', []):
                st.warning(n)
            if not (getattr(s, 'restore_notes', None) or {}).get('restored', True):
                st.info(s.restore_notes['reason'])
        except (ValueError, KeyError) as e:
            st.error(f'Not opened (nothing was changed): {e}')


def covenant_exports(s, incl):
    """Covenant downloads: every file is re-derived from the verified observations first."""
    from .. import cov_export as CE
    st.subheader('Covenant results (observational)')
    status, why = s.cov_result_status()
    if status == 'none':
        st.caption('No covenant results (covenants are optional).')
        return
    if status == 'stale':
        st.warning(f'The covenant results are STALE ({why}). They are not exported as current '
                   'results: run the analysis again.')
        return
    v = CE.verification(s)
    st.caption('Each file below is re-derived from this run\'s verified observations and must '
               'equal the result on screen before it is offered. Verification is reused while '
               'the run identity is unchanged. Exports carry the execution scope, identities, '
               'denominators and the synthetic / model-implied disclosures; source wording is '
               'redacted unless the option above is on.')
    c1, c2 = st.columns(2)
    if c1.button('Verify covenant results' if v is None else 'Covenant results verified',
                 key='cov_verify', disabled=v is not None):
        try:
            CE.verify(s, s.engine)
            st.rerun()
        except CE.CovExportRefused as e:
            st.error(str(e))
    att = getattr(s, 'cov_attribution', None)
    if att and att.get('doc') and att.get('run_key') == s.cov_run.key:
        done = bool(v and v.get('attribution'))
        if c2.button('Verify attribution (re-derives every coalition; about as slow as the '
                     'attribution run)' if not done else 'Attribution verified',
                     key='cov_verify_att', disabled=done):
            try:
                CE.verify_attribution_now(s, s.engine)
                st.rerun()
            except CE.CovExportRefused as e:
                st.error(str(e))
    if v is None:
        st.info('Verify the covenant results to enable the covenant downloads.')
        return
    try:
        files = CE.files(s, incl)
    except CE.CovExportRefused as e:
        st.error(str(e))
        return
    st.download_button('Download covenant bundle (JSON)', json.dumps(CE.bundle(s, incl),
                                                                     indent=1),
                       file_name='covenant_bundle.json', mime='application/json',
                       key='dl_cov_bundle', type='primary')
    cols = st.columns(3)
    for i, (name, text) in enumerate(sorted(files.items())):
        cols[i % 3].download_button(name, text, file_name=name,
                                    mime='text/csv' if name.endswith('.csv') else
                                    'application/json', key=f'dl_{name}')
    if 'covenant_attribution.json' not in files and att and att.get('doc'):
        st.caption('The attribution file is offered after the attribution is verified.')
    r = CE.reproduction(s)
    if r['status'] in ('reproduced', 'differs'):
        (st.success if r['status'] == 'reproduced' else st.error)(
            'Reproduction of the restored file: ' + r['detail'])
