"""Analyst forecast workspace and calibration preview (AASC Tranche I).

Four areas: Forecast (bear / base / bull table and editor), Import (template and explicit
workbook mapping), Calibration preview (probability anchors and the illustrative
piecewise-normal preview) and Provenance and versions. The UI collects inputs and displays
results of `credit_engine.aasc`; no calculation happens here. Preview only: nothing on this page
feeds the production simulation or any credit metric.
"""
import hashlib
import json

import altair as alt
import pandas as pd
import streamlit as st

from credit_engine.aasc import AascError, calibration, examples
from credit_engine.aasc import calibration as cal
from credit_engine.aasc import template
from credit_engine.aasc.drivers import DRIVERS, UNITS, driver_ids
from credit_engine.aasc.schema import SCENARIOS

from ..aasc_state import PREVIEW_ONLY, AascWorkspace

TITLE = 'Analyst forecast and calibration preview (AASC, Tranche I)'
SCEN_LABEL = dict(bear='Bear', base='Base', bull='Bull')
ADVERSE = dict(lower='a numerically LOWER value is adverse', higher='a numerically HIGHER value '
               'is adverse', analyst_defined='the adverse direction depends on context (analyst '
               'defined)')


def aasc(s):
    if not hasattr(s, 'aasc'):
        s.aasc = AascWorkspace()
    return s.aasc


def k(name):
    return f'aasc_{name}_{st.session_state.get("aasc_ver", 0)}'


def ks(name):
    """Stable key for selections: they must survive the refresh that follows a save."""
    return f'aasc_s_{name}'


def bump():
    st.session_state['aasc_ver'] = st.session_state.get('aasc_ver', 0) + 1


def analyst():
    return (st.session_state.get('analyst') or '').strip()


def problems(e):
    for p in getattr(e, 'problems', [str(e)]):
        st.error(p)


def name_of(d):
    return DRIVERS[d]['name']


def open_aasc():
    st.session_state['aasc_open'] = True


def close_aasc():
    st.session_state['aasc_open'] = False


def render(s):
    a = aasc(s)
    st.title(TITLE)
    st.warning(PREVIEW_ONLY + ' Synthetic data only. The calibration preview is illustrative '
               'and is not an empirical calibration, a rating or a probability of default.')
    if not analyst():
        st.info('Enter your name in the sidebar: every import, edit, review and approval is '
                'recorded with it.')
    tabs = st.tabs(['Forecast', 'Import', 'Calibration preview', 'Provenance and versions'])
    with tabs[0]:
        forecast_tab(s, a)
    with tabs[1]:
        import_tab(s, a)
    with tabs[2]:
        calibration_tab(s, a)
    with tabs[3]:
        provenance_tab(s, a)


# ------------------------------------------------------------------------------ forecast
def forecast_tab(s, a):
    led = a.ledger
    if led is None:
        st.subheader('Start an analyst forecast')
        st.caption('Your forecast stays yours: nothing is estimated or filled in for you.')
        c1, c2 = st.columns(2)
        with c1:
            if st.button('Load the synthetic software-company example', key=k('example'),
                         disabled=not analyst(), type='primary'):
                a.load_example(analyst())
                bump()
                st.rerun()
            st.caption('Invented numbers for a synthetic "Illustrative Software Co.": a '
                       'coherent bear, a base and a bull scenario over five years.')
        with c2:
            deal = st.text_input('Deal identifier for a blank forecast', key=k('blank_deal'))
            periods = st.number_input('Projected years', 1, 10, 5, key=k('blank_periods'))
            if st.button('Start a blank forecast (all values missing)', key=k('blank'),
                         disabled=not (analyst() and deal.strip())):
                try:
                    a.start_blank(deal, analyst(), int(periods))
                    bump()
                    st.rerun()
                except AascError as e:
                    problems(e)
        st.caption('Or import a template or workbook on the Import tab.')
        return
    versions = led.versions
    labels = {v.version: f'v{v.version} · {v.kind.replace("_", " ")} · {v.content["created_by"]}'
              f' · {v.content["label"][:48]}' for v in versions}
    ver = st.selectbox('Forecast version', list(labels), index=len(labels) - 1,
                       format_func=labels.get, key=k('version'))
    snap = led.snapshot(ver)
    latest = ver == versions[-1].version
    syn = any(p['source']['type'] == 'synthetic_example' for p in snap.points)
    st.caption(f'Deal **{led.deal_id}** · version {ver} of {len(versions)} · fingerprint '
               f'`{snap.fingerprint[:16]}` · '
               + ('**SYNTHETIC EXAMPLE DATA**' if syn else 'analyst data')
               + ('' if latest else ' · an earlier version is read-only'))
    shown = st.selectbox('Driver', ['All drivers'] + sorted({p['driver_id'] for p in snap.points}),
                         format_func=lambda d: d if d == 'All drivers' else name_of(d),
                         key=ks('driver_filter'))
    table = [r for r in led.table(ver) if shown == 'All drivers' or r['driver_id'] == shown]
    df = pd.DataFrame([dict(
        Driver=name_of(r['driver_id']), Period=r['period_label'], Bear=r['bear'], Base=r['base'],
        Bull=r['bull'], Units=('USD m' if r['unit'] == 'usd_m' else 'decimal'),
        Source=' / '.join(sorted({x for x in r['source'].values() if x})).replace('_', ' '),
        Approval=r['approval_status'].replace('_', ' ')) for r in table])
    st.caption('Primary forecast table. Decimals are fractions (0.25 = 25%); money is USD '
               'millions. Bear is the analyst\'s adverse scenario: it is NOT required to be '
               'numerically below base (higher borrowing cost or working capital is adverse). '
               'A blank cell is MISSING, not zero. Approval is per row: "approved" only when bear, base '
               'and bull are all present and approved; "incomplete" when one is absent or '
               'missing; "stale" when an approved point changed.')
    edited = st.data_editor(
        df, hide_index=True, width='stretch', key=k(f'grid_{ver}_{shown}'),
        disabled=[c for c in df.columns if c not in ('Bear', 'Base', 'Bull')] if latest else True,
        column_config={c: st.column_config.NumberColumn(c, format='%.6g')
                       for c in ('Bear', 'Base', 'Bull')})
    counts = pd.Series([r['approval_status'] for r in table]).value_counts()
    st.caption(f'Approval of the {len(table)} row(s) shown (version {ver}): '
               + ', '.join(f'{v} {k_}' for k_, v in counts.items()))
    changes = grid_changes(table, edited)
    if changes:
        st.warning(f'{len(changes)} UNSAVED grid edit(s): the table shows values that are not '
                   'saved. Review and approval are blocked until you save them as a new version '
                   'or discard them.')
    if latest:
        note = st.text_input('Reason for the edit (recorded with the new version)',
                             key=k('edit_note'))
        if st.button(f'Save {len(changes)} change(s) as a new version', key=k('save_edits'),
                     disabled=not (changes and analyst())):
            try:
                led.edit(changes, analyst(), note)
                bump()
                st.rerun()
            except AascError as e:
                problems(e)
        if st.button('Discard unsaved grid edits', key=k('discard_edits'), disabled=not changes):
            bump()
            st.rerun()
        single_edit(a, snap)
        approval_controls(a, table, edited, changes, latest, ver)
    scenario_checks(s, a, snap)
    driver_inspector(snap)


def single_edit(a, snap):
    led = a.ledger
    with st.expander('Edit one value (alternative to the table)'):
        drv = st.selectbox('Driver', sorted({p['driver_id'] for p in snap.points}),
                           format_func=name_of, key=ks('e_driver'))
        periods = sorted({p['period_index'] for p in snap.points if p['driver_id'] == drv})
        per = st.selectbox('Period', periods, key=ks('e_period'),
                           format_func=lambda i: f'Y{i}' if i >= 1 else f'historical {i}')
        sc = st.selectbox('Scenario', list(SCENARIOS), format_func=SCEN_LABEL.get,
                          key=ks('e_scenario'))
        cur = snap.point(sc, drv, per)
        st.caption('Current value: ' + ('not present' if cur is None else
                                        'missing' if cur['value'] is None else repr(cur['value'])))
        missing = st.checkbox('Record as MISSING (not zero)', key=k('e_missing'))
        val = st.number_input('New value', value=0.0, format='%.6f', key=k('e_value'),
                              disabled=missing)
        why = st.text_input('Reason', key=k('e_reason'))
        if st.button('Save as new version', key=k('e_save'), disabled=not analyst()):
            try:
                led.edit([dict(scenario_id=sc, driver_id=drv, period_index=per,
                               value=None if missing else float(val))], analyst(), why)
                bump()
                st.rerun()
            except AascError as e:
                problems(e)


def grid_changes(table, edited):
    """Displayed values that differ from the saved table (unsaved grid edits)."""
    out = []
    for i, r in enumerate(table):
        for sc, col in (('bear', 'Bear'), ('base', 'Base'), ('bull', 'Bull')):
            new = edited.iloc[i][col]
            new = None if pd.isna(new) else float(new)
            if new != r[sc]:
                out.append(dict(scenario_id=sc, driver_id=r['driver_id'],
                                period_index=r['period_index'], value=new))
    return out


def displayed_rows(table, edited):
    """The table rows with the values as DISPLAYED (including unsaved edits)."""
    out = []
    for i, r in enumerate(table):
        d = dict(r)
        for sc, col in (('bear', 'Bear'), ('base', 'Base'), ('bull', 'Bull')):
            v = edited.iloc[i][col]
            d[sc] = None if pd.isna(v) else float(v)
        out.append(d)
    return out


def review_gate(changes, latest):
    """(allowed, reason): review / approval only of the saved, current, unedited table."""
    if not latest:
        return False, 'an earlier version is read-only history'
    if changes:
        return False, (f'{len(changes)} unsaved grid edit(s) are displayed: save or discard '
                       'them before review or approval')
    return True, None


def approval_controls(a, table, edited, changes, latest, ver):
    st.markdown('**Review and approval** of the values shown (bound to each exact value and '
                'its source: a later change makes the approval stale).')
    ok, why = review_gate(changes, latest)
    if not ok:
        st.caption(f'Review and approval disabled: {why}.')
    c = st.columns(3)
    for col, label, status in ((c[0], 'Mark shown values reviewed', 'reviewed'),
                               (c[1], 'Approve shown values', 'approved')):
        if col.button(label, key=k(f'ap_{status}'), disabled=not (analyst() and table and ok)):
            try:
                a.approve_displayed(displayed_rows(table, edited), analyst(), status, ver)
                bump()
                st.rerun()
            except AascError as e:
                problems(e)


def scenario_checks(s, a, snap):
    with st.expander('Check a scenario against the production forecast (read-only)'):
        st.caption('Each original scenario can be inspected and executed independently. This '
                   'does not change the production forecast, run a simulation or compute a '
                   'credit metric.')
        sc = st.radio('Scenario', list(SCENARIOS), format_func=SCEN_LABEL.get, horizontal=True,
                      key=ks('chk_sc'))
        c1, c2 = st.columns(2)
        if c1.button('Reconcile with the operating forecast (page 2)', key=k('recon')):
            rows = a.reconcile(s, sc, snap.version)
            st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
            st.caption(f'{sum(r["status"] == "equal" for r in rows)} of {len(rows)} values equal; '
                       'differences are reported, never changed.')
        if c2.button('Run this scenario through the deterministic operating projection',
                     key=k('proj')):
            r = a.deterministic_projection(s, sc, snap.version)
            if r['status'] == 'ok':
                st.dataframe(pd.DataFrame(r['rows']), hide_index=True, width='stretch')
                st.caption(r['note'])
            elif r['status'] == 'incomplete':
                st.warning('This scenario is incomplete and is not executed: '
                           + ', '.join(r['missing'][:12]))
            else:
                for p in r['problems']:
                    st.error(p)


def driver_inspector(snap):
    with st.expander('Driver definitions and classification'):
        drv = st.selectbox('Inspect a driver', list(DRIVERS), format_func=name_of,
                           key=ks('inspect'))
        d = DRIVERS[drv]
        st.markdown(f'**{d["name"]}** (`{drv}`): {d["definition"]}')
        st.write(dict(unit=UNITS[d['unit']], classification=d['classification'],
                      adverse=ADVERSE[d['adverse_direction']],
                      economic_range=[d['lower_bound'], d['upper_bound']],
                      preview_class=d['preview_class'],
                      production_input=('yes: ' + d['engine_key']) if d['production_mapped']
                      else 'no (extension or derived driver: not mapped into production)'))
        if d['note']:
            st.caption(d['note'])


# ------------------------------------------------------------------------------ import
def import_tab(s, a):
    st.subheader('Standardized template')
    pts = a.ledger.current.points if a.ledger else template.blank_points('DEAL-ID', 5)
    deal = a.ledger.deal_id if a.ledger else 'DEAL-ID'
    c = st.columns(3)
    c[0].download_button('Blank CSV template', template.to_csv(template.blank_points(deal, 5),
                                                               deal), 'aasc_forecast_template.csv',
                         'text/csv', key=k('dl_blank_csv'))
    c[1].download_button('Current forecast as CSV', template.to_csv(pts, deal),
                         'aasc_forecast.csv', 'text/csv', key=k('dl_cur_csv'),
                         disabled=a.ledger is None)
    try:
        xl = template.to_xlsx(template.blank_points(deal, 5), deal)
        c[2].download_button('Blank Excel template', xl, 'aasc_forecast_template.xlsx',
                             'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                             key=k('dl_blank_xlsx'))
    except AascError as e:
        c[2].caption(e.problems[0])
    up = st.file_uploader('Upload a filled template (.csv or .xlsx)', type=['csv', 'xlsx'],
                          key=k('tpl_upload'))
    pv = a.import_preview
    if up is not None and pv and pv['kind'] == 'template' and \
            hashlib.sha256(up.getvalue()).hexdigest() != pv['file_sha256']:
        a.discard_preview('a different template file was selected', kind='template')
    if up is None and pv and pv['kind'] == 'template':
        st.info(f'The template uploader is empty: the preview below is still of file '
                f'"{pv["filename"]}" (SHA-256 {pv["file_sha256"][:16]}), uploaded earlier.')
    if up is not None and st.button('Preview the import', key=k('tpl_preview')):
        try:
            a.preview_template(up.name, up.getvalue())
        except AascError as e:
            problems(e)
    st.divider()
    st.subheader('Map an existing underwriting workbook (explicit cells only)')
    st.caption('Supported: you name the sheet, start cell, direction and number of periods for '
               'each driver and scenario and confirm its unit. Not supported: automatic '
               'discovery, formula evaluation, macros, external links, unit / currency / '
               'frequency conversion, text such as "10%". Formula cells are read as CACHED '
               'results only. Workbooks with macros are refused.')
    wbup = st.file_uploader('Upload an .xlsx workbook', type=['xlsx'], key=k('wb_upload'))
    if wbup is not None and a.workbook is not None and \
            hashlib.sha256(wbup.getvalue()).hexdigest() != a.workbook.flags['sha256']:
        a.close_workbook('a different workbook file was selected')
        st.info('A different workbook was selected: the previous workbook and its preview were '
                'closed. Open the new file to continue.')
    if wbup is None and a.workbook is not None:
        st.info(f'The workbook uploader is empty: workbook "{a.workbook.filename}" (SHA-256 '
                f'{a.workbook.flags["sha256"][:16]}), opened earlier, is still the open workbook.')
    if wbup is not None and st.button('Open the workbook safely', key=k('wb_open')):
        try:
            a.open_workbook(wbup.name, wbup.getvalue())
        except AascError as e:
            problems(e)

    if a.workbook is not None:
        mapping_editor(a)
    show_preview(a)


def mapping_editor(a):
    wb = a.workbook
    st.caption(f'Workbook `{wb.filename}` (SHA-256 `{wb.flags["sha256"][:16]}`) · sheets: '
               + ', '.join(f'{x["name"]} ({x["rows"]}×{x["columns"]}'
                           + (', hidden' if x['state'] != 'visible' else '') + ')'
                           for x in wb.sheets)
               + (' · external links present (never followed)' if wb.flags['external_links']
                  else ''))
    c = st.columns(4)
    drv = c[0].selectbox('Driver', list(DRIVERS), format_func=name_of, key=k('m_driver'))
    sc = c[1].selectbox('Scenario', list(SCENARIOS), format_func=SCEN_LABEL.get, key=k('m_sc'))
    sheet = c[2].selectbox('Worksheet', [x['name'] for x in wb.sheets], key=k('m_sheet'))
    cell = c[3].text_input('Start cell (e.g. B5)', key=k('m_cell'))
    c = st.columns(4)
    orient = c[0].radio('Direction', ['row', 'column'], horizontal=True, key=k('m_orient'))
    n = c[1].number_input('Periods', 1, 40, 5, key=k('m_n'))
    first = c[2].number_input('First forecast year', 1, 40, 1, key=k('m_first'))
    label = c[3].text_input('Label cell (optional)', key=k('m_label'))
    d = DRIVERS[drv]
    ok = st.checkbox(f'I confirm the unit is {UNITS[d["unit"]]}'
                     + (f' and the currency {d["currency"]}' if d['currency'] else '')
                     + ' (no conversion is performed)', key=k('m_unit'))
    if st.button('Add this mapping', key=k('m_add'), disabled=not (ok and cell.strip())):
        row = dict(driver_id=drv, scenario_id=sc, sheet=sheet, start_cell=cell.strip(),
                   orientation=orient, periods=int(n), first_period_index=int(first),
                   unit=d['unit'], currency=d['currency'])
        if label.strip():
            row['label_cell'] = label.strip()
        a.add_mapping(row)
        st.rerun()
    if a.mapping_rows:
        st.dataframe(pd.DataFrame(a.mapping_rows), hide_index=True, width='stretch')
        c = st.columns(2)
        if c[0].button('Remove the last mapping', key=k('m_pop')):
            a.remove_last_mapping()
            st.rerun()
        deal = st.text_input('Deal identifier', value=a.ledger.deal_id if a.ledger else '',
                             key=k('m_deal'), disabled=a.ledger is not None)
        target = a.ledger.deal_id if a.ledger else deal.strip()
        a.set_import_deal(target)                 # a changed deal discards the preview (R08)
        if c[1].button('Preview the mapped import', key=k('m_preview'), type='primary',
                       disabled=not target):
            a.preview_mapping(target)


def show_preview(a):
    flash = st.session_state.pop('aasc_flash', None)
    if flash:
        st.success(flash)
    pv = a.import_preview
    if not pv:
        if a.preview_note:
            st.caption(f'The previous import preview was discarded: {a.preview_note}.')
        return
    pid = pv['preview_id']
    st.markdown(f'**Import preview** `{pid}` · {pv["kind"]} · `{pv["filename"]}` · file SHA-256 '
                f'`{pv["file_sha256"][:16]}` · for working version '
                f'{pv["target_version"] or "(none: first import)"}')
    if pv['status'] != 'ready':
        st.error('Blocked: nothing can be imported until these are resolved.')
    for p in pv['problems'] + pv['deal_problems']:
        st.error(p)
    n = len(pv['warnings'])
    if n:
        st.caption(f'All {n} warnings (every one is listed; scroll the table):')
        st.dataframe(pd.DataFrame({'Warning': pv['warnings']}), hide_index=True,
                     width='stretch', height=min(38 + 35 * n, 320))
    if pv.get('cells'):
        counts = pd.Series([c['status'] for c in pv['cells']]).value_counts()
        st.caption('Cells read: ' + ', '.join(f'{v} {k_.replace("_", " ")}'
                                              for k_, v in counts.items()))
        st.dataframe(pd.DataFrame(pv['cells']), hide_index=True, width='stretch', height=240)
    if not pv['points']:
        return
    labels = sorted({(p['period_index'], p['period_label']) for p in pv['points']})
    st.caption(f'{len(pv["points"])} values ready, each with its source reference. Periods: '
               + ', '.join(f'{i} = {lab}' for i, lab in labels) + '.')
    eff = a.import_effect()
    mode = 'replace'
    if eff:
        st.caption(f'Effect of a merge on working version {eff["version"]}: {eff["new"]} new '
                   f'value(s), {eff["changed"]} changed, {eff["unchanged"]} unchanged, '
                   f'{eff["untouched"]} not touched by this import.')
        options = ['merge', 'replace']
        if pv['merge_problems']:
            st.error('This import cannot be merged into the working forecast (only a replacement '
                     'is possible):')
            for p in pv['merge_problems']:
                st.error(p)
            options = ['replace']
        mode = st.radio('How to apply the import', options, key=k(f'imode_{pid}'), format_func={
            'merge': f'Merge: a NEW VERSION of the working forecast (version {eff["version"]} '
                     'with these values laid over it; everything else and every original '
                     'unchanged)',
            'replace': 'Replace: a new ORIGINAL version holding only these values'}.get)
    else:
        st.caption('This first import becomes the original version of the forecast.')
    deal = pv.get('deal_id') or (a.ledger.deal_id if a.ledger else None)
    st.caption(f'You are confirming preview {pid}: deal {deal} · '
               + ({'merge': f'merge into a NEW VERSION of working version {pv["target_version"]}',
                   'replace': 'a new ORIGINAL version'}[mode] if eff else
                  'the first, original version of this deal')
               + f' · file "{pv["filename"]}" (SHA-256 {pv["file_sha256"][:16]})')
    ack = st.checkbox(f'I have read all {n} warning(s) of preview {pid} and confirm this import'
                      if n else f'I confirm the import of preview {pid}', key=k(f'ack_{pid}'))
    if st.button('Confirm and import', key=k(f'confirm_{pid}'), type='primary',
                 disabled=not (analyst() and ack and pv['status'] == 'ready')):
        try:
            snap = a.confirm_import(analyst(), pid, acknowledge_warnings=ack, mode=mode,
                                    expected_deal=deal)
            st.session_state['aasc_flash'] = (
                f'Imported as version {snap.version}: '
                + ('a new version merged over the working forecast (originals unchanged).'
                   if snap.kind == 'import_merge' else 'a new original version.'))
            bump()
            st.rerun()
        except AascError as e:
            problems(e)


# ------------------------------------------------------------------------------ calibration
def calibration_tab(s, a):
    if a.ledger is None:
        st.info('Load or import a forecast first.')
        return
    st.markdown('A deterministic scenario is **not** a probability statement. A scenario becomes a '
                'statistical anchor only when you assign a percentile and approve it. '
                + cal.JOINT_DISCLOSURE)
    rows = a.calibration_table()
    counts = pd.Series([r['calibration'] for r in rows]).value_counts()
    st.caption('Calibration status of every projected primitive driver-period: '
               + ', '.join(f'{v} {k_}' for k_, v in counts.items()))
    c = st.columns([2, 5])
    if c[0].button('Propose default percentiles', key=k('propose'), disabled=not analyst()):
        n = a.propose_defaults(analyst())
        st.success(f'{len(n)} proposal(s) recorded as PROPOSED, not approved.')
    with c[1].expander('Calibration status table'):
        st.dataframe(pd.DataFrame([dict(
            Driver=name_of(r['driver_id']), Period=r['period_index'], Anchors=r['anchor_status'],
            Preview=r['preview_status'] or '-', Calibration=r['calibration']) for r in rows]),
            hide_index=True, width='stretch')
    snap = a.ledger.current
    drivers = sorted({p['driver_id'] for p in snap.points if p['period_index'] >= 1})
    c = st.columns(2)
    drv = c[0].selectbox('Driver', drivers, format_func=name_of, key=ks('c_driver'))
    periods = sorted({p['period_index'] for p in snap.points
                      if p['driver_id'] == drv and p['period_index'] >= 1})
    per = c[1].selectbox('Period', periods, format_func=lambda i: f'Y{i}', key=ks('c_period'))
    d = DRIVERS[drv]
    vals = a.values_for(drv, per)
    rec = a.anchors.get(drv, per)
    prop = cal.propose_percentiles(drv)
    default = rec['percentiles'] if rec else (prop or dict(bear=0.1, base=0.5, bull=0.9))
    st.caption(f'{d["name"]}: {ADVERSE[d["adverse_direction"]]}. '
               + ('Proposal: ' + ', '.join(f'{SCEN_LABEL[x]} {prop[x]:.0%}' for x in SCENARIOS)
                  if prop else 'No default proposal: choose the percentiles yourself.'))
    pc = st.columns(3)
    pct = {}
    for i, sc in enumerate(SCENARIOS):
        v = vals[sc]
        pc[i].metric(f'{SCEN_LABEL[sc]} value', 'missing' if v is None else f'{v:.6g}')
        pct[sc] = pc[i].number_input(f'{SCEN_LABEL[sc]} percentile', 0.001, 0.999,
                                     float(default[sc]), 0.01, format='%.3f',
                                     key=k(f'pct_{sc}_{drv}_{per}'), disabled=sc == 'base')
    pct['base'] = 0.5
    why = st.text_area('Rationale for these percentiles (required to approve)',
                       value=rec['rationale'] if rec else '', key=k(f'why_{drv}_{per}'))
    view = a.calibration_view(drv, per, pct, why)
    status = view['saved_status']
    if rec:
        st.markdown(f'Saved anchors: **{status.replace("_", " ")}** · recorded as '
                    f'{rec["status"]} by {rec["by"]} at forecast version {rec["version"]} · '
                    + ', '.join(f'{SCEN_LABEL[x]} {rec["percentiles"][x]:.3f}' for x in SCENARIOS)
                    + (f' · rationale: "{rec["rationale"]}"' if rec['rationale'] else ''))
    else:
        st.markdown('Saved anchors: **not set**')
    if status == 'stale':
        st.warning('The saved anchors are STALE: a bear, base or bull point of this driver and '
                   'period changed (value, source, label or commentary) since they were recorded. '
                   'They are not applied; review and approve again.')
    if view['draft_differs'] and rec is None:
        st.warning('UNSAVED DRAFT: no anchors are saved for this driver and period. The preview '
                   'below uses the percentiles on screen and is NOT approved.')
    elif view['draft_differs']:
        st.warning('UNSAVED DRAFT: the percentiles or rationale on screen differ from the saved '
                   'record. The preview below uses the values on screen and is NOT approved; the '
                   'saved record is unchanged until you save or approve.')
    b = st.columns(3)
    for col, label, stt in ((b[0], 'Save as proposed', 'proposed'), (b[1], 'Approve anchors',
                                                                     'approved')):
        if col.button(label, key=k(f'save_{stt}'), disabled=not analyst()):
            try:
                a.anchors.set(drv, per, pct, analyst(), why, stt)
                bump()
                st.rerun()
            except AascError as e:
                problems(e)
    if b[2].button('Remove anchors', key=k('remove'), disabled=rec is None or not analyst()):
        a.anchors.remove(drv, per, analyst())
        bump()
        st.rerun()
    show_distribution(view['preview'])


def show_distribution(pv):
    st.markdown(f'#### Preview: {pv["method"]}')
    st.caption(f'Forecast version {pv["forecast_version"]} · fingerprint '
               f'`{(pv["forecast_fingerprint"] or "")[:12]}` · production effect: '
               f'**{pv["production_effect"]}**')
    if pv['status'] in ('incomplete', 'invalid', 'refused_bounded', 'refused_derived'):
        {'incomplete': st.warning, 'invalid': st.error}.get(pv['status'], st.error)(
            pv['status'].replace('_', ' ').upper() + ': ' + ' '.join(pv['problems']))
        if pv['status'] == 'incomplete':
            st.caption('This driver-period is calibration-INCOMPLETE and remains deterministic '
                       'only.')
        return
    (st.success if pv['calibration'] == 'approved' else st.warning)(pv['label'])
    m = st.columns(4)
    m[0].metric('Median (= base)', f'{pv["median"]:.5g}')
    m[1].metric('Implied mean', f'{pv["mean"]:.5g}',
                f'{pv["mean_minus_base"]:+.3g} vs base')
    m[2].metric('Downside scale', f'{pv["downside_scale"]:.5g}')
    m[3].metric('Upside scale', f'{pv["upside_scale"]:.5g}',
                f'ratio {pv["asymmetry_ratio"]:.3g}')
    m = st.columns(4)
    m[0].metric('P1', f'{pv["p01"]:.5g}')
    m[1].metric('P99', f'{pv["p99"]:.5g}')
    m[2].metric('Probability beyond low anchor', f'{pv["probability_beyond_low_anchor"]:.2%}')
    m[3].metric('Probability beyond high anchor', f'{pv["probability_beyond_high_anchor"]:.2%}')
    cv = pd.DataFrame(dict(value=pv['curve']['x'], density=pv['curve']['pdf'],
                           cumulative=pv['curve']['cdf']))
    marks = pd.DataFrame([dict(label=SCEN_LABEL[x['scenario']], value=x['value'])
                          for x in pv['anchors']])
    base = alt.Chart(cv).encode(x=alt.X('value:Q', title='driver value'))
    rules = alt.Chart(marks).mark_rule(strokeDash=[4, 3]).encode(x='value:Q',
                                                                 color=alt.Color('label:N'))
    c = st.columns(2)
    c[0].altair_chart((base.mark_line().encode(y=alt.Y('density:Q', title='density')) + rules)
                      .properties(height=220, title='Density (discontinuous at the median)'),
                      width='stretch')
    c[1].altair_chart((base.mark_line().encode(y=alt.Y('cumulative:Q', title='cumulative '
                                                       'probability')) + rules)
                      .properties(height=220, title='Cumulative distribution'), width='stretch')
    st.dataframe(pd.DataFrame([dict(Percentile=f'{float(u):.1%}', Value=v)
                               for u, v in pv['percentiles'].items()]), hide_index=True,
                 width='stretch')
    b = pv['probability_outside_theoretical_bounds']
    if b['lower_bound'] is not None or b['upper_bound'] is not None:
        st.caption(f'Probability the construction puts beyond the driver\'s theoretical bounds '
                   f'[{b["lower_bound"]}, {b["upper_bound"]}]: below {b["below"]:.3g}, above '
                   f'{b["above"]:.3g} (reported, never clipped).')
    with st.expander('Further excursions beyond the original anchors'):
        st.dataframe(pd.DataFrame(pv['excursions']), hide_index=True, width='stretch')
    with st.expander('Methodology, assumptions and limitations'):
        st.markdown('Piecewise-normal quantile transformation, base = median: Q(u) = base + '
                    'scale x inverse-normal(u), with the downside and upside scales computed '
                    'independently from the lower and upper anchors. See docs/AASC_TRANCHE_I.md.')
        for x in pv['limitations']:
            st.markdown(f'- {x}')


# ------------------------------------------------------------------------------ provenance
def provenance_tab(s, a):
    if a.ledger is None:
        st.info('Nothing to show yet.')
        return
    led = a.ledger
    st.markdown('**Version history** (originals are immutable; edits create new versions).')
    st.caption(f'{len(led.versions)} version(s): ' + ' → '.join(
        f'v{v.version} {v.kind.replace("_", " ")}' for v in led.versions))
    st.dataframe(pd.DataFrame([dict(
        Version=v.version, Kind=v.kind.replace('_', ' '), Parent=v.content['parent_version'],
        By=v.content['created_by'], Label=v.content['label'], Points=len(v.points),
        Fingerprint=v.fingerprint[:16]) for v in led.versions]), hide_index=True,
        width='stretch')
    if len(led.versions) > 1:
        c = st.columns(2)
        va = c[0].selectbox('Compare version', [v.version for v in led.versions], index=0,
                            key=ks('diff_a'))
        vb = c[1].selectbox('with version', [v.version for v in led.versions],
                            index=len(led.versions) - 1, key=ks('diff_b'))
        d = led.diff(va, vb)
        st.caption(f'{len(d)} changed value(s)')
        if d:
            st.dataframe(pd.DataFrame(d), hide_index=True, width='stretch')
    snap = led.current
    st.markdown('**Source inspector** (current version)')
    c = st.columns(3)
    drv = c[0].selectbox('Driver', sorted({p['driver_id'] for p in snap.points}),
                         format_func=name_of, key=ks('pv_driver'))
    sc = c[1].selectbox('Scenario', list(SCENARIOS), format_func=SCEN_LABEL.get, key=ks('pv_sc'))
    rows = []
    for p in snap.points:
        if p['driver_id'] == drv and p['scenario_id'] == sc:
            src = p['source']
            rows.append(dict(
                Period=p['period_label'], Value=p['value'], Status=p['status'],
                Source=src['type'], Workbook=src.get('workbook'), Sheet=src.get('sheet'),
                Cell=src.get('cell'), Formula=src.get('formula_status'),
                ImportedValue=src.get('imported_value'), Origin=p['provenance']['origin'],
                Approval=led.approval_status(p), Commentary=p['commentary']))
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
    srcs = sorted({(r['Source'], r['Workbook'], r['Sheet']) for r in rows})
    cells = [r['Cell'] for r in rows if r['Cell']]
    st.caption('Source(s) of this series: ' + '; '.join(
        f'{t.replace("_", " ")}' + (f' — workbook {w}, sheet {sh}' if w else '')
        for t, w, sh in srcs) + (f'; cells {cells[0]} to {cells[-1]}' if cells else ''))
    with st.expander('Approval and anchor history (append-only)'):
        h = led.approval_history()
        st.caption(f'{len(h)} forecast approval event(s). An approval applies to a later version '
                   'only while the point is unchanged on the version path; otherwise it is '
                   'stale. Earlier versions show the approvals they had at the time.')
        if h:
            st.dataframe(pd.DataFrame([{k_: e[k_] for k_ in (
                'seq', 'action', 'scenario_id', 'driver_id', 'period_index', 'value', 'by',
                'version')} for e in h]), hide_index=True, width='stretch')
        ah = a.anchors.history()
        st.caption(f'{len(ah)} probability-anchor event(s).')
        if ah:
            st.dataframe(pd.DataFrame([dict(
                seq=e['seq'], action=e['action'], driver=e['driver_id'], period=e['period_index'],
                bear=e['percentiles']['bear'], bull=e['percentiles']['bull'], by=e['by'],
                version=e['version'], rationale=e['rationale']) for e in ah]), hide_index=True,
                width='stretch')
    st.markdown('**Save or restore this AASC work** (versions, approvals and anchors).')
    doc = json.dumps(a.to_document(), indent=1)
    st.download_button('Download AASC package (JSON)', doc, f'aasc_{led.deal_id}.json',
                       'application/json', key=k('dl_pkg'))
    up = st.file_uploader('Restore an AASC package', type=['json'], key=k('pkg_up'))
    if up is not None and st.button('Restore package', key=k('pkg_restore')):
        try:
            a.restore(json.loads(up.getvalue().decode('utf-8')))
            bump()
            for n in a.restore_notes:
                st.info(n)
        except (AascError, ValueError) as e:
            problems(e)
    with st.expander('What is implemented in Tranche I and what is not'):
        st.markdown(
            '- Implemented: versioned multi-period forecast, template and explicit-mapping '
            'import with source cells, manual editing, approval, probability-anchor approval '
            'and an illustrative piecewise-normal preview.\n'
            '- Not implemented (later tranches): validated asymmetric production marginals, '
            'tail and bound treatments, correlation and temporal dependence, simulation, credit '
            'outcomes, forecast overlays, attribution and calibration uncertainty.\n'
            '- Preview results never alter production simulations or credit metrics.')
