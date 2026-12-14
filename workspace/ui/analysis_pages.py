"""Attribution, path audit and export pages (display only)."""
import json

import pandas as pd
import streamlit as st

from .. import audit_view, export, fmt, report, service
from .app import note, stale_banner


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
    budget = st.number_input('Evaluation budget (max_evaluations)', 2, 64, min(64, max(n, 2)))
    confirm = st.checkbox(f'I want to run {n} contract evaluations now', value=n <= 8)
    if st.button('Run attribution', type='primary', disabled=not confirm):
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
    cls = service.path_classes(r)
    a, b = st.columns(2)
    label = a.selectbox('Path class', [c for c in CLASSES if cls[CLASSES[c]]] or list(CLASSES))
    ids = cls[CLASSES[label]]
    if not ids:
        st.info('No path in this class.')
        return
    pid = b.selectbox(f'Path ({len(ids)} in class)', ids)
    if st.button('Replay this path under both deals', type='primary'):
        st.session_state['audit'] = (pid, service.audit(r, pid))
    au = st.session_state.get('audit')
    if not au or au[0] not in r.os_a.path_ids:
        return
    pid, res = au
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
                st.json({k_: str(v) for k_, v in rs.items()})
                st.dataframe(pd.DataFrame(audit_view.claims_rows(o)), width='stretch',
                             hide_index=True)
            st.markdown('Lender cash flows (dated; outflows negative)')
            st.dataframe(pd.DataFrame(x['lender_ledger'] or [],
                                      columns=['date', 'facility', 'cohort', 'kind',
                                               'amount']), height=200, width='stretch',
                         hide_index=True)
    st.download_button('Download this path audit (JSON)',
                       json.dumps(export.audit_record(res), indent=1, default=str),
                       file_name=f'path_audit_{pid}.json', mime='application/json')


def export_page(s):
    st.header('Export and reproducibility')
    note('Exports contain inputs, contracts, identities and backend reports. They contain no '
         'credentials, no raw uploaded documents and no provider metadata. Uploaded documents '
         'and generated outputs are not stored in the repository.')
    from .. import deals
    c1, c2 = st.columns(2)
    c1.download_button('Deal A (workspace deal JSON)', json.dumps(deals.export_deal(s.deal_a),
                                                                   indent=1),
                       file_name='deal_a.json', mime='application/json')
    c2.download_button('Deal B (workspace deal JSON)', json.dumps(deals.export_deal(s.deal_b),
                                                                   indent=1),
                       file_name='deal_b.json', mime='application/json')
    bundle = export.run_bundle(s, attribution=s.attribution)
    st.download_button('Complete run bundle (inputs, contracts, identities, reports; JSON)',
                       json.dumps(bundle, indent=1), file_name='workspace_run_bundle.json',
                       mime='application/json', type='primary')
    if s.run is not None:
        status, why = s.result_status()
        if status == 'stale':
            st.warning(f'The run in this bundle is STALE ({why}); the bundle records this.')
        st.download_button('Summary metrics (CSV)', export.summary_csv(report.summary_rows(s.run)),
                           file_name='summary_metrics.csv', mime='text/csv')
        st.download_button('Per-path outcomes, both deals (CSV)', export.outcomes_csv(s.run),
                           file_name='path_outcomes.csv', mime='text/csv')
        st.markdown('**Run identities**')
        st.json(s.run.identities())
    st.subheader('Reproduce a prior run')
    up = st.file_uploader('Load a run bundle (JSON) to restore its inputs', type=['json'])
    if up is not None and st.button('Restore inputs from bundle'):
        try:
            export.restore_inputs(s, json.loads(up.getvalue().decode('utf-8')))
            st.session_state['ver'] = st.session_state.get('ver', 0) + 1
            st.success('Inputs restored. Run on the Simulation page to reproduce; the outcome '
                       'set fingerprints should match the bundle.')
        except (ValueError, KeyError) as e:
            st.error(f'Not restored: {e}')
