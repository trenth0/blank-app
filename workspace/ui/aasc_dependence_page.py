"""AASC Tranche III dashboard area: joint dependence preview.

Workflow: select eligible calibrated drivers and consecutive periods (ineligible and excluded
drivers listed with reasons); edit the latent correlations as one row per driver pair (so the
matrix is symmetric with a unit diagonal by construction) with source, confidence and
rationale; set the persistence coefficient explicitly; review the complete specification and its
validation; record it as proposed or approve it; generate a reproducible joint preview; inspect
marginal reconciliation, realised dependence, trajectories, joint events and single paths.

The UI collects inputs and displays results of `credit_engine.aasc.joint`; no calculation happens
here. Preview only: nothing here feeds the production simulation or any credit metric.
"""
import json

import altair as alt
import pandas as pd
import streamlit as st

from credit_engine.aasc import AascError
from credit_engine.aasc import dependence as D
from credit_engine.aasc import joint as J
from credit_engine.aasc.drivers import DRIVERS

SIDE_TEXT = dict(below='below or at (X <= x)', above='strictly above (X > x)')


def _k(name):
    return f'aasc_dep_{name}_{st.session_state.get("aasc_ver", 0)}'


def _ks(name):
    return f'aasc_dep_s_{name}'


def _problems(e):
    for p in getattr(e, 'problems', [str(e)]):
        st.error(p)


def _analyst():
    return (st.session_state.get('analyst') or '').strip()


def _periods(a):
    """Projected forecast periods (period 0 and earlier are historical actuals)."""
    return sorted({p['period_index'] for p in a.ledger.snapshot().points
                   if p['period_index'] >= 1})


def dependence_tab(s, a):
    if a.ledger is None:
        st.info('Load or import a forecast and approve marginal calibrations first.')
        return
    st.warning(J.PREVIEW_ONLY)
    st.markdown('**What this does.** The approved marginal distributions of each driver stay '
                'exactly as approved (the base forecast remains the median). A **latent Gaussian '
                'correlation** matrix and an explicit **persistence coefficient** describe how '
                'the uncertainties move together across drivers and over time (Gaussian copula '
                'with a common stationary AR(1)). Latent correlations are not the correlations of '
                'the operating values; both are reported.')
    selection(a)
    if a.dep_draft is None:
        return
    spec, ok = editor(a)
    approval(a, spec, ok)
    st.divider()
    run_controls(a, spec, ok)
    results(a)


# ---- 1-2 selection and exclusions ---------------------------------------------------------
def selection(a):
    st.subheader('1. Drivers and periods')
    all_p = _periods(a)
    periods = st.multiselect('Forecast periods (consecutive)', all_p,
                             default=all_p[:3], key=_ks('periods'))
    cands = a.dependence_candidates(periods)
    eligible = [r['driver_id'] for r in cands if r['eligible']]
    chosen = st.multiselect('Drivers (only drivers eligible in every selected period are offered)',
                            eligible, default=[d for d in st.session_state.get(_ks('drivers_kept'),
                                                                                 [])
                                               if d in eligible],
                            format_func=lambda d: DRIVERS[d]['name'], key=_ks('drivers'))
    with st.expander(f'Excluded or ineligible drivers ({len(cands) - len(eligible)})'):
        st.dataframe(pd.DataFrame([dict(
            Driver=r['name'], Role=r['role'].replace('_', ' '),
            Eligible_periods=', '.join(map(str, r['eligible_periods'])) or '-',
            Deterministic_periods=', '.join(map(str, r['deterministic_periods'])) or '-',
            Reasons=' | '.join(r['reasons']) or '-') for r in cands if not r['eligible']]),
            hide_index=True, width='stretch')
        st.caption('Derived outputs are never randomised; ineligible marginals are never replaced '
                   'by a deterministic value or another distribution.')
    probs = D.selection_problems(chosen)
    for p in probs:
        st.error(p)
    if st.button('Build working specification from this selection', key=_k('build'),
                 disabled=not chosen or bool(probs)):
        try:
            a.dependence_draft(chosen, periods)
            st.session_state[_ks('drivers_kept')] = chosen
            st.session_state['aasc_ver'] = st.session_state.get('aasc_ver', 0) + 1
            st.rerun()
        except AascError as e:
            _problems(e)


# ---- 3-6 matrix, provenance, persistence, review -------------------------------------------
def pair_rows(spec):
    drv, m, rel = spec['drivers'], spec['matrix'], spec['relationships']
    rows = []
    for i in range(len(drv)):
        for j in range(i + 1, len(drv)):
            r = rel.get(J.pair_key(drv[i], drv[j]), {})
            rows.append(dict(driver_a=drv[i], driver_b=drv[j], latent_correlation=m[i][j],
                             source=r.get('source') or '', confidence=r.get('confidence') or '',
                             rationale=r.get('rationale') or ''))
    return rows


def displayed_spec(draft, rows, indep, phi_text, p_source, p_rationale):
    """The specification exactly as DISPLAYED (unsaved edits included)."""
    spec = json.loads(json.dumps(draft))
    drv = spec['drivers']
    m = D.identity(len(drv))
    rel = {}
    for r in rows:
        i, j = drv.index(r['driver_a']), drv.index(r['driver_b'])
        v = r['latent_correlation']
        v = float(v) if v is not None and v == v else float('nan')
        m[i][j] = m[j][i] = v
        prov = {k_: r[k_] for k_ in ('source', 'confidence', 'rationale') if r.get(k_)}
        if prov:
            rel[J.pair_key(r['driver_a'], r['driver_b'])] = prov
    spec['matrix'], spec['relationships'] = m, rel
    spec['independence_rationale'] = indep
    phi = None
    if str(phi_text).strip():
        try:
            phi = float(phi_text)
        except ValueError:
            phi = str(phi_text)
    spec['persistence'] = dict(method=D.PERSISTENCE_METHOD, version=D.PERSISTENCE_VERSION,
                               phi=phi, source=p_source or None, rationale=p_rationale)
    return spec


def editor(a):
    draft = a.dep_draft
    st.subheader('2. Latent correlation matrix (working copy)')
    st.caption(f'Stochastic drivers, in order: {", ".join(draft["drivers"])}. '
               + (f'Fixed (approved deterministic, no stochastic dimension): '
                  f'{", ".join(draft["fixed_drivers"])}. ' if draft['fixed_drivers'] else '')
               + f'Periods {draft["periods"]}. Edit one row per pair: the matrix is symmetric '
                 'with a unit diagonal by construction; nothing is repaired.')
    rows = pair_rows(draft)
    edited = rows
    if rows:
        df = st.data_editor(pd.DataFrame(rows), key=_k('pairs'), hide_index=True,
                            disabled=['driver_a', 'driver_b'], width='stretch',
                            column_config=dict(
                                latent_correlation=st.column_config.NumberColumn(
                                    'latent correlation', min_value=-1.0, max_value=1.0,
                                    step=0.05, format='%.3f'),
                                source=st.column_config.SelectboxColumn('source',
                                                                        options=list(D.SOURCES)),
                                confidence=st.column_config.SelectboxColumn(
                                    'confidence (designation)', options=list(D.CONFIDENCE))))
        edited = df.to_dict('records')
    indep = st.text_input('Rationale for every pair set to exactly zero (independence is also an '
                          'assumption)', value=draft['independence_rationale'],
                          key=_k('indep'))
    st.subheader('3. Temporal persistence (common stationary AR(1))')
    p = draft['persistence']
    c = st.columns([1, 2, 3])
    phi_text = c[0].text_input('phi in [0, 1); blank = NOT SET', key=_k('phi'),
                               value='' if p.get('phi') is None else repr(p['phi']))
    srcs = [''] + list(D.SOURCES)
    p_source = c[1].selectbox('Persistence source', srcs, key=_k('psrc'),
                              index=srcs.index(p.get('source') or ''))
    p_rationale = c[2].text_input('Persistence rationale', value=p.get('rationale') or '',
                                  key=_k('prat'))
    st.caption('Z_1 = C e_1, Z_t = phi Z_(t-1) + sqrt(1 - phi^2) C e_t (C C\' = R). Every period '
               'keeps standard-normal latent marginals and the contemporaneous matrix R; '
               'corr(Z_(i,t), Z_(j,s)) = R_ij phi^|t-s|. phi = 0 is the explicit '
               'independent-period treatment. No default is applied.')
    spec = displayed_spec(draft, edited, indep, phi_text, p_source, p_rationale)
    return spec, review(a, spec)


def review(a, spec):
    st.subheader('4. Review: validation and provenance')
    try:
        view = J.spec_view(spec)
    except (AascError, TypeError, ValueError) as e:
        _problems(e)
        return False
    rep = view['matrix']
    st.caption(f'Displayed specification fingerprint `{view["fingerprint"][:16]}`')
    cur = a.dependence.current()
    if cur is None:
        st.info('No dependence specification has been recorded yet.')
    elif cur['spec_fingerprint'] != view['fingerprint']:
        st.warning(f'UNSAVED: the displayed specification differs from the recorded '
                   f'{cur["action"].upper()} one (`{cur["spec_fingerprint"][:16]}`). The recorded '
                   'one is what an approved run uses.')
    else:
        st.success(f'The displayed specification IS the recorded {cur["action"].upper()} one.')
    drv = spec['drivers']
    if rep['status'] == 'ok' or rep['eigenvalues']:
        hm = [dict(a=drv[i], b=drv[j], v=spec['matrix'][i][j]) for i in range(len(drv))
              for j in range(len(drv))]
        base = alt.Chart(pd.DataFrame(hm)).encode(x=alt.X('a:N', sort=drv, title=None),
                                                  y=alt.Y('b:N', sort=drv, title=None))
        st.altair_chart((base.mark_rect().encode(color=alt.Color(
            'v:Q', scale=alt.Scale(domain=[-1, 1], scheme='redblue'), title='latent corr'))
            + base.mark_text().encode(text=alt.Text('v:Q', format='.2f'))).properties(
            height=60 + 40 * len(drv), title='Displayed latent correlation matrix'),
            width='stretch')
    if rep['eigenvalues']:
        st.caption('Eigenvalues: ' + ', '.join(f'{x:.4g}' for x in rep['eigenvalues'])
                   + (f'; rank {rep["rank"]}; reconstruction error '
                      f'{rep["reconstruction_error"]:.2e}' if rep['rank'] is not None else ''))
    for w in rep['warnings']:
        st.warning(w)
    for inc in rep.get('incompatible') or []:
        st.error('Incompatible relationship: ' + inc['text'])
    for p in view['draft_problems']:
        st.error(p)
    missing = [p for p in view['approval_problems'] if p not in view['draft_problems']]
    if missing:
        with st.expander(f'Still needed before approval ({len(missing)})', expanded=True):
            for p in missing:
                st.write('- ' + p)
    with st.expander('Marginal identities bound by this specification'):
        st.dataframe(pd.DataFrame([dict(Driver=m['driver_id'], Period=m['period_index'],
                                        Method=m['method'], Deterministic=m['deterministic'],
                                        Calibration=m['calibration_fingerprint'][:16])
                                   for m in spec['marginals']]), hide_index=True)
    return not view['draft_problems']


def approval(a, spec, ok):
    st.subheader('5. Record or approve the displayed specification')
    st_ = a.dependence_status()
    msg = f'Current dependence status: **{st_["status"].upper()}**'
    (st.warning if st_['status'] == 'stale' else st.caption)(msg)
    for r in st_['reasons']:
        st.warning(r)
    rep = D.matrix_report(spec['drivers'], spec['matrix']) if ok else None
    rationale = st.text_input('Approval rationale', key=_k('dep_rat'))
    ack = False
    if rep and rep['singular']:
        ack = st.checkbox(f'I acknowledge the matrix is singular (rank {rep["rank"]}): an exact '
                          'linear dependence between drivers', key=_k('ack'))
    c = st.columns(2)
    for col, status in zip(c, ('proposed', 'approved')):
        label = 'Record as PROPOSED' if status == 'proposed' else 'APPROVE displayed specification'
        if col.button(label, key=_k(f'dep_{status}'), disabled=not (_analyst() and ok)):
            try:
                a.record_dependence(spec, _analyst(), rationale, status,
                                    J.spec_fingerprint(spec), acknowledge_singular=ack)
                st.session_state['aasc_ver'] = st.session_state.get('aasc_ver', 0) + 1
                st.session_state[_ks('flash')] = f'Dependence specification recorded as {status}.'
                st.rerun()
            except AascError as e:
                _problems(e)
    if st.session_state.get(_ks('flash')):
        st.success(st.session_state.pop(_ks('flash')))
    with st.expander('Dependence approval history (never rewritten)'):
        st.dataframe(pd.DataFrame([dict(Seq=e['seq'], Action=e['action'], By=e['by'],
                                        Rationale=e['rationale'],
                                        Spec=e['spec_fingerprint'][:16],
                                        Forecast_version=e['forecast_version'])
                                   for e in a.dependence.history()]), hide_index=True)


# ---- 8 runs -------------------------------------------------------------------------------
def run_controls(a, spec, ok):
    st.subheader('6. Generate a reproducible joint preview')
    c = st.columns(4)
    seed = int(c[0].number_input('Seed (recorded)', min_value=0, value=20261217, step=1,
                                 key=_ks('seed')))
    n = int(c[1].selectbox('Paths', [500, 1000, 2000, 5000, 10000], index=2, key=_ks('n')))
    kind = c[2].radio('Specification', ['approved', 'illustrative'], key=_ks('kind'),
                      format_func=lambda x: dict(
                          approved='Current APPROVED specification',
                          illustrative='Displayed, UNAPPROVED (illustrative)')[x])
    with_ind = c[3].checkbox('Also run explicitly defined independence (same seed: common '
                             'random numbers)', value=True, key=_ks('ind'))
    if st.button('Generate joint preview', key=_k('gen'), disabled=not ok):
        try:
            use = a.dependence.approved_spec() if kind == 'approved' else spec
            runs = [a.joint_run(use, seed, n, kind, 'approved' if kind == 'approved' else
                                'illustrative')]
            if with_ind:
                runs.append(a.joint_run(use, seed, n, 'independence', 'independence'))
            st.session_state[_ks('run_ids')] = [r.record['run_id'] for r in runs]
            st.success(f'Generated {len(runs)} run(s): {n} paths each, seed {seed}.')
        except AascError as e:
            _problems(e)


def _current_runs(a):
    ids = st.session_state.get(_ks('run_ids')) or []
    return [r for r in a.runs if r.record['run_id'] in ids]


# ---- 9 results ----------------------------------------------------------------------------
def status_banner(a, run):
    """Conspicuous CURRENT / HISTORICAL / COMPARISON status of a run (AASC-III-R05)."""
    stt = a.run_status(run)
    if stt['status'] == 'current':
        st.success('CURRENT: an intact approved run of the current approved dependence '
                   'specification over the current marginals.')
    elif stt['status'] == 'historical':
        st.error('HISTORICAL / STALE RUN: kept for the record, NOT executable and not for any '
                 'downstream use. ' + ' | '.join(stt['reasons']))
    elif stt['status'] == 'comparison':
        st.info('COMPARISON RUN (never executable): ' + ' | '.join(stt['reasons']))
    else:
        st.error('INVALID RUN (integrity check failed): ' + ' | '.join(stt['reasons']))
    return stt


def results(a):
    runs = _current_runs(a)
    if not runs:
        st.caption('No joint preview generated in this session yet.')
        return
    run = runs[0]
    rec = run.record
    stt = a.run_status(run)
    st.subheader(f'7. Results: {rec["kind"].upper()} run `{rec["run_id"][:16]}` '
                 f'({stt["status"].upper()})')
    status_banner(a, run)
    st.caption(f'{rec["n_paths"]} paths, seed {rec["seed"]}, drivers {rec["driver_order"]}, '
               f'periods {rec["periods"]}, phi {rec["persistence"]["phi"]}, forecast version '
               f'{rec["forecast_version"]}. {rec["validation"]["per_draw"]}; latent draws beyond '
               f'the validated grid: {rec["validation"]["latent_beyond_validated_grid"]}.')
    for note in J.layout_notes(run):
        st.caption('Layout: ' + note)
    with st.expander('Run record (everything needed to reproduce it)'):
        st.json({k_: v for k_, v in rec.items() if k_ != 'dependence_spec'})
    tabs = st.tabs(['Marginals', 'Dependence', 'Trajectories', 'Joint events', 'Persistence',
                    'Path inspection', 'Limitations'])
    with tabs[0]:
        marginal_panel(run)
    with tabs[1]:
        dependence_panel(run)
    with tabs[2]:
        trajectory_panel(run)
    with tabs[3]:
        events_panel(runs)
    with tabs[4]:
        persistence_panel(run)
    with tabs[5]:
        path_panel(run)
    with tabs[6]:
        st.markdown(LIMITATIONS)


def marginal_panel(run):
    st.caption('Marginal quantile reconciliation: the empirical CDF at each ANALYTIC quantile '
               'should be within a few binomial standard errors of its probability (z column). '
               'A quantile that is not a finite number is labelled unavailable, never shown.')
    st.dataframe(pd.DataFrame([dict(Driver=r['driver_id'], Period=r['period_index'],
                                    Probability=r['probability'], Analytic=r['analytic'],
                                    Empirical=r['empirical'],
                                    Empirical_CDF=r['empirical_cdf_at_analytic'],
                                    z=None if r['z'] is None else round(r['z'], 2),
                                    Status=r['status'])
                               for r in J.marginal_reconciliation(run)]), hide_index=True)
    st.caption('Breach of the ORIGINAL bear value in the adverse direction, against the approved '
               'tail probability of that anchor.')
    st.dataframe(pd.DataFrame([dict(Driver=r['driver_id'], Period=r['period_index'],
                                    Bear=r['bear'], Event=('X <= bear' if r['side'] == 'below'
                                                           else 'X > bear' if r['side'] else '-'),
                                    Approved=r.get('approved_probability'),
                                    Simulated=r.get('frequency'),
                                    Wilson_95=_ci(r['wilson_95']) if 'wilson_95' in r else None,
                                    Status=r['status'])
                               for r in J.scenario_breaches(run)]), hide_index=True)


def _ci(t):
    return f'[{t[0]:.4f}, {t[1]:.4f}]'


def dependence_panel(run):
    rows = J.correlation_diagnostics(run)
    st.caption('Input latent correlation, realised latent correlation, the Gaussian-copula '
               'reference for the rank (Spearman) correlation of the operating values, the '
               'realised Spearman, and the realised Pearson correlation of the operating values '
               '(depends on the marginals; NOT specified by the matrix). Operating diagnostics are '
               'not applicable where a driver is deterministic in that period.')
    st.dataframe(pd.DataFrame([dict(Pair=' / '.join(r['pair']), Period=r['period_index'],
                                    Input_latent=r['input_latent'],
                                    Realised_latent=r['realised_latent'],
                                    Latent_SE=r['latent_se'],
                                    Spearman_reference=r['spearman_reference'],
                                    Realised_Spearman=r['realised_spearman_values'],
                                    Realised_Pearson_values=r['realised_pearson_values'],
                                    Operating_status=r['operating_status'])
                               for r in rows]), hide_index=True)
    if run.N >= 2:
        c = st.columns(3)
        x = c[0].selectbox('Scatter: driver x', run.drivers, key=_ks('sx'))
        y = c[1].selectbox('driver y', [d for d in run.drivers if d != x], key=_ks('sy'))
        p = c[2].selectbox('period', run.periods, key=_ks('sp'))
        if run.cells[(x, p)]['deterministic'] or run.cells[(y, p)]['deterministic']:
            st.info('Scatter not applicable: a driver is deterministic in this period (constant '
                    'operating value).')
            return
        m = min(run.n, 2000)
        df = pd.DataFrame(dict(x=run.column('values', x, p)[:m],
                               y=run.column('values', y, p)[:m]))
        bx, by = run.cells[(x, p)]['values'], run.cells[(y, p)]['values']
        lines = pd.DataFrame([dict(v=bx[s_], s=s_) for s_ in ('bear', 'base', 'bull')
                              if bx[s_] is not None])
        linesy = pd.DataFrame([dict(v=by[s_], s=s_) for s_ in ('bear', 'base', 'bull')
                               if by[s_] is not None])
        ch = alt.Chart(df).mark_circle(size=8, opacity=0.4).encode(
            x=alt.X('x:Q', title=x, scale=alt.Scale(zero=False)),
            y=alt.Y('y:Q', title=y, scale=alt.Scale(zero=False)))
        ch = ch + alt.Chart(lines).mark_rule(strokeDash=[4, 3]).encode(
            x='v:Q', color=alt.Color('s:N', title='original scenario')) + alt.Chart(
            linesy).mark_rule(strokeDash=[4, 3]).encode(y='v:Q', color='s:N')
        st.altair_chart(ch.properties(height=320, title=f'Operating values, period {p} (first '
                                                        f'{m} paths)'), width='stretch')


def trajectory_panel(run):
    rows = J.percentile_trajectories(run)
    d = st.selectbox('Driver', run.drivers + run.fixed_drivers, key=_ks('traj'))
    sel = [r for r in rows if r['driver_id'] == d]
    long = []
    for r in sel:
        for kname in ('P10', 'P50', 'P90'):
            long.append(dict(period=r['period_index'], value=r[kname], series=f'simulated {kname}'))
        for s_ in ('bear', 'base', 'bull'):
            if r[s_] is not None:
                long.append(dict(period=r['period_index'], value=r[s_], series=f'original {s_}'))
    st.altair_chart(alt.Chart(pd.DataFrame(long)).mark_line(point=True).encode(
        x=alt.X('period:O'), y=alt.Y('value:Q', scale=alt.Scale(zero=False)),
        color='series:N', strokeDash=alt.condition(alt.FieldOneOfPredicate(
            'series', ['original bear', 'original base', 'original bull']), alt.value([4, 3]),
            alt.value([1, 0]))).properties(height=300, title=f'{d}: simulated percentiles and '
                                                             'original scenarios'),
        width='stretch')
    st.dataframe(pd.DataFrame(sel), hide_index=True)


def events_panel(runs):
    run = runs[0]
    st.caption('Each event is a set of explicit inequalities (convention: below means X <= x, '
               'inclusive; above means X > x, strict). The probability of an exact continuous '
               'value (such as "exactly the bear case") is zero and is never reported; a coherent '
               'deterministic bear case is not automatically a joint P10 event.')
    presets = J.preset_events(run)
    labels = [p_['label'] for p_ in presets] + ['Custom (edit the table)']
    which = st.selectbox('Event', labels, key=_ks('event'))
    pre = next((p_ for p_ in presets if p_['label'] == which), None)
    if pre is not None:
        if pre['event'] is None:
            st.info(f'This preset is unavailable for this run: {pre["unavailable"]}.')
            return
        ev = pre['event']
    else:
        c = st.columns(2)
        kind = c[0].selectbox('Combine conditions', list(J.EVENT_KINDS), key=_ks('ekind'))
        kk = int(c[1].number_input('k (at least / consecutive)', min_value=1, value=2,
                                   key=_ks('ek')))
        base_rows = [dict(driver_id=run.drivers[0], period_index=run.periods[0], side='below',
                          threshold='bear')]
        df = st.data_editor(pd.DataFrame(base_rows), num_rows='dynamic', key=_k('econds'),
                            column_config=dict(
                                driver_id=st.column_config.SelectboxColumn(
                                    options=run.drivers + run.fixed_drivers),
                                period_index=st.column_config.SelectboxColumn(
                                    options=run.periods),
                                side=st.column_config.SelectboxColumn(options=['below',
                                                                               'above']),
                                threshold=st.column_config.TextColumn(
                                    help='bear, base, bull or a number')))
        conds = []
        for r in df.to_dict('records'):
            th = str(r.get('threshold') or '').strip()
            try:
                th = dict(scenario=th) if th in ('bear', 'base', 'bull') else float(th)
            except ValueError:
                th = th or None
            conds.append(dict(driver_id=r.get('driver_id'), period_index=r.get('period_index'),
                              side=r.get('side'), threshold=th))
        ev = dict(name='custom', kind=kind, k=kk if kind in ('at_least', 'consecutive') else None,
                  conditions=conds)
    probs = J.event_problems(ev, run)
    for p in probs:
        st.error(p)
    if probs:
        return
    rows = J.compare_event(runs, ev)
    st.markdown('**Event:** ' + ev['kind'] + (f' (k = {ev.get("k")})' if ev.get('k') else '')
                + '<br>' + '<br>'.join(rows[0]['inequalities']), unsafe_allow_html=True)
    st.dataframe(pd.DataFrame([dict(
        Run=r['label'], Paths=r['n'], Count=r['count'], Frequency=r['frequency'],
        Std_error=r['standard_error'], Wilson_95=_ci(r['wilson_95']),
        Independence_exact=r.get('independence_reference'),
        Copula_reference=r.get('copula_reference'),
        Paired_difference=r.get('difference_vs_first'), Paired_SE=r.get('paired_se'),
        Matched=r['matched_event'], Pairing=r['pairing_reason'])
        for r in rows]), hide_index=True)
    for r in rows:
        if r.get('note'):
            st.info(f'{r["label"]}: {r["note"]}')
        for e in r.get('deterministic_equality', []):
            st.info(e)
        if r.get('copula_reference_status', 'ok') != 'ok':
            st.info(f'{r["label"]}: copula reference {r["copula_reference_status"]}')
    st.caption('Independence_exact: product of the approved marginal tail probabilities (exact). '
               'Copula_reference: a numerical bivariate-normal reference under the run\'s own '
               'matrix and persistence (two conditions only; shown only when its accuracy checks '
               'pass). A paired difference is shown only for runs matched with the first one '
               '(same seed, paths, generator, driver and period layout, marginal identities and '
               'thresholds); common random numbers do not make the operating paths identical '
               'when the dependence differs.')


def persistence_panel(run):
    rows = J.temporal_diagnostics(run)
    st.caption('Lag-1 latent autocorrelation. Each transition uses independent paths (standard '
               'error (1 - phi^2) / sqrt(n)). The pooled estimate uses pairs that are dependent '
               'within a path: its standard error is a jackknife over groups of whole paths.')
    st.dataframe(pd.DataFrame([dict(Driver=r['driver_id'], phi=r['phi'],
                                    Transition=f'{t["from_period"]} -> {t["to_period"]}',
                                    Estimate=t['estimate'], SE=t['se'])
                               for r in rows for t in r['per_transition']]
                              + [dict(Driver=r['driver_id'], phi=r['phi'], Transition='pooled',
                                      Estimate=r['realised_lag1'], SE=r['pooled_se'])
                                 for r in rows]), hide_index=True)
    st.dataframe(pd.DataFrame([dict(
        Driver=r['driver_id'], Status=r['status'],
        P_breach_next_given_breach=r['conditional'], Unconditional=r['unconditional'],
        Longest_consecutive_breaches=(json.dumps(r['longest_run_distribution'])
                                      if r['longest_run_distribution'] else None))
        for r in J.persistence_diagnostics(run)]), hide_index=True)
    st.caption('A breach means beyond the ORIGINAL bear value in the adverse direction. Persistent '
               'latent deviations are not mechanically compounded financial outcomes and not a '
               'permanent impairment model.')


def path_panel(run):
    k_ = int(st.number_input(f'Path (0 to {run.n - 1})', min_value=0, max_value=run.n - 1,
                             value=0, key=_ks('path')))
    st.dataframe(pd.DataFrame(J.path_table(run, k_)), hide_index=True)
    st.caption('Latent standard-normal shock and the operating value it maps to through the '
               'approved marginal of that driver and period (fixed in a deterministic period). '
               'Not a financial statement.')


LIMITATIONS = """
- **Preview only.** Joint operating-driver paths; no financial statements, no production
  simulation, no PD / LGD / EAD / expected loss / lender IRR / covenant result.
- **Gaussian copula.** Zero asymptotic tail dependence for |rho| < 1. Whether that understates
  actual joint extremes is an empirical question that synthetic runs cannot settle. Student-t
  copulas, regime switching, boundary masses and new marginal families are candidate extensions,
  not available here.
- **Historical runs.** A run made under an earlier approval or earlier marginals stays visible
  with a HISTORICAL label; it is never executable and is not for downstream use.
- **Common persistence.** One coefficient phi for all drivers; driver-specific persistence needs
  Q = R - A R A' to be positive semidefinite and is not executable in this tranche.
- **Sampling uncertainty.** Frequencies carry binomial standard errors and Wilson 95% intervals; a
  zero count is not proof of impossibility. No importance sampling.
- **Assumptions, not estimates.** Correlations are analyst assumptions with stated sources and
  confidence designations; nothing here is an empirical validation or a rating.
- **Memory.** Paths are held in memory (at most 600,000 driver-period cells per run); runs are
  recorded by their parameters and a path digest and can be regenerated exactly.
"""
