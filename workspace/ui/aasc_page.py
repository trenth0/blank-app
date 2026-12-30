"""Analyst forecast workspace and calibration preview (AASC Tranche I).

Five areas: Forecast (bear / base / bull table and editor), Import (template and explicit
workbook mapping), Calibration preview (probability anchors and the illustrative
piecewise-normal preview), Joint dependence preview (Tranche III, aasc_dependence_page) and
Provenance and versions. The UI collects inputs and displays
results of `credit_engine.aasc`; no calculation happens here. Preview only: nothing on this page
feeds the production simulation or any credit metric.
"""
import hashlib
import json

import altair as alt
import pandas as pd

from credit_engine.aasc import AascError, calibration, examples
from credit_engine.aasc import calibration as cal
from credit_engine.aasc import methods as M
from credit_engine.aasc import template
from credit_engine.aasc.drivers import DRIVERS, UNITS, driver_ids
from credit_engine.aasc.schema import SCENARIOS

from ..aasc_state import PREVIEW_ONLY, AascWorkspace
from .aasc_credit_page import credit_tab
from .aasc_dashboard_page import dashboard_tab
from .aasc_dependence_page import dependence_tab
from . import kit as st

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
    st.title('Analyst Forecast Workspace')
    st.disclosure(PREVIEW_ONLY + ' Synthetic data only. The calibration preview is illustrative '
               'and is not an empirical calibration, a rating or a probability of default. '
               'Exception: the explicitly opt-in "Contractual evaluation" tab (Tranche IV) runs '
               'approved, current AASC paths through the canonical contractual engine for '
               'model-implied credit and lender-return outputs, analysed in the opt-in '
               '"Underwriting dashboard" tab (Tranche V-A); neither changes production '
               'results.')
    if not analyst():
        st.info('Enter your name in the sidebar: every import, edit, review and approval is '
                'recorded with it.')
    tabs = st.tabs(['Forecast', 'Import', 'Distributions', 'Correlation and Paths',
                    'Provenance and Versions', 'Contractual Evaluation',
                    'Underwriting Dashboard'])
    with tabs[0]:
        st.begin()
        forecast_tab(s, a)
    with tabs[1]:
        st.begin()
        import_tab(s, a)
    with tabs[2]:
        st.begin()
        calibration_tab(s, a)
    with tabs[3]:
        st.begin()
        dependence_tab(s, a)
    with tabs[4]:
        st.begin()
        provenance_tab(s, a)
    with tabs[5]:
        st.begin()
        credit_tab(s, a)
    with tabs[6]:
        st.begin()
        dashboard_tab(s, a)


# ------------------------------------------------------------------------------ forecast
def forecast_tab(s, a):
    led = a.ledger
    if led is None:
        st.subheader('Start an Analyst Forecast')
        st.caption('Your forecast stays yours: nothing is estimated or filled in for you.')
        c1, c2 = st.columns(2)
        with c1:
            if st.button('Load the Example Company', key=k('example'),
                         disabled=not analyst(), type='primary'):
                a.load_example(analyst())
                bump()
                st.rerun()
            st.caption('Invented numbers for a synthetic "Illustrative Software Co.": a '
                       'coherent bear, a base and a bull scenario over five years.')
        with c2:
            deal = st.text_input('Deal Identifier for a Blank Forecast', key=k('blank_deal'))
            periods = st.number_input('Projected Years', 1, 10, 5, key=k('blank_periods'))
            if st.button('Start a Blank Forecast', key=k('blank'),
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
    ver = st.selectbox('Forecast Version', list(labels), index=len(labels) - 1,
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
        note = st.text_input('Reason for the Edit',
                             key=k('edit_note'))
        if st.button(f'Save {len(changes)} change(s) as a new version', key=k('save_edits'),
                     disabled=not (changes and analyst())):
            try:
                led.edit(changes, analyst(), note)
                bump()
                st.rerun()
            except AascError as e:
                problems(e)
        if st.button('Discard Unsaved Grid Edits', key=k('discard_edits'), disabled=not changes):
            bump()
            st.rerun()
        single_edit(a, snap)
        approval_controls(a, table, edited, changes, latest, ver)
    scenario_checks(s, a, snap)
    driver_inspector(snap)


def single_edit(a, snap):
    led = a.ledger
    with st.expander('Edit One Value'):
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
        missing = st.checkbox('Record as Missing', key=k('e_missing'))
        val = st.number_input('New Value', value=0.0, format='%.6f', key=k('e_value'),
                              disabled=missing)
        why = st.text_input('Reason', key=k('e_reason'))
        if st.button('Save as New Version', key=k('e_save'), disabled=not analyst()):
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
    with st.expander('Check a Scenario'):
        st.caption('Each original scenario can be inspected and executed independently. This '
                   'does not change the production forecast, run a simulation or compute a '
                   'credit metric.')
        sc = st.radio('Scenario', list(SCENARIOS), format_func=SCEN_LABEL.get, horizontal=True,
                      key=ks('chk_sc'))
        c1, c2 = st.columns(2)
        if c1.button('Reconcile with Operating Forecast', key=k('recon')):
            rows = a.reconcile(s, sc, snap.version)
            st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
            st.caption(f'{sum(r["status"] == "equal" for r in rows)} of {len(rows)} values equal; '
                       'differences are reported, never changed.')
        if c2.button('Run This Scenario',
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
    with st.expander('Driver Definitions and Classification'):
        drv = st.selectbox('Inspect a Driver', list(DRIVERS), format_func=name_of,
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
    st.subheader('Standardized Template')
    pts = a.ledger.current.points if a.ledger else template.blank_points('DEAL-ID', 5)
    deal = a.ledger.deal_id if a.ledger else 'DEAL-ID'
    c = st.columns(3)
    c[0].download_button('Blank CSV Template', template.to_csv(template.blank_points(deal, 5),
                                                               deal), 'aasc_forecast_template.csv',
                         'text/csv', key=k('dl_blank_csv'))
    c[1].download_button('Current Forecast as CSV', template.to_csv(pts, deal),
                         'aasc_forecast.csv', 'text/csv', key=k('dl_cur_csv'),
                         disabled=a.ledger is None)
    try:
        xl = template.to_xlsx(template.blank_points(deal, 5), deal)
        c[2].download_button('Blank Excel Template', xl, 'aasc_forecast_template.xlsx',
                             'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                             key=k('dl_blank_xlsx'))
    except AascError as e:
        c[2].caption(e.problems[0])
    up = st.file_uploader('Upload a Filled Template (CSV or Excel)', type=['csv', 'xlsx'],
                          key=k('tpl_upload'))
    pv = a.import_preview
    if up is not None and pv and pv['kind'] == 'template' and \
            hashlib.sha256(up.getvalue()).hexdigest() != pv['file_sha256']:
        a.discard_preview('a different template file was selected', kind='template')
    if up is None and pv and pv['kind'] == 'template':
        st.info(f'The template uploader is empty: the preview below is still of file '
                f'"{pv["filename"]}" (SHA-256 {pv["file_sha256"][:16]}), uploaded earlier.')
    if up is not None and st.button('Preview the Import', key=k('tpl_preview')):
        try:
            a.preview_template(up.name, up.getvalue())
        except AascError as e:
            problems(e)
    st.divider()
    st.subheader('Map an Underwriting Workbook')
    st.caption('Supported: you name the sheet, start cell, direction and number of periods for '
               'each driver and scenario and confirm its unit. Not supported: automatic '
               'discovery, formula evaluation, macros, external links, unit / currency / '
               'frequency conversion, text such as "10%". Formula cells are read as CACHED '
               'results only. Workbooks with macros are refused.')
    wbup = st.file_uploader('Upload an Excel Workbook', type=['xlsx'], key=k('wb_upload'))
    if wbup is not None and a.workbook is not None and \
            hashlib.sha256(wbup.getvalue()).hexdigest() != a.workbook.flags['sha256']:
        a.close_workbook('a different workbook file was selected')
        st.info('A different workbook was selected: the previous workbook and its preview were '
                'closed. Open the new file to continue.')
    if wbup is None and a.workbook is not None:
        st.info(f'The workbook uploader is empty: workbook "{a.workbook.filename}" (SHA-256 '
                f'{a.workbook.flags["sha256"][:16]}), opened earlier, is still the open workbook.')
    if wbup is not None and st.button('Open the Workbook Safely', key=k('wb_open')):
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
    sheet = c[2].selectbox('Worksheet', [x['name'] for x in wb.sheets], key=k('m_sheet'),
        format_func=st.option)
    cell = c[3].text_input('Start Cell (e.g. B5)', key=k('m_cell'))
    c = st.columns(4)
    orient = c[0].radio('Direction', ['row', 'column'], horizontal=True, key=k('m_orient'),
        format_func=st.option)
    n = c[1].number_input('Periods', 1, 40, 5, key=k('m_n'))
    first = c[2].number_input('First Forecast Year', 1, 40, 1, key=k('m_first'))
    label = c[3].text_input('Label Cell (Optional)', key=k('m_label'))
    d = DRIVERS[drv]
    ok = st.checkbox(f'I confirm the unit is {UNITS[d["unit"]]}'
                     + (f' and the currency {d["currency"]}' if d['currency'] else '')
                     + ' (no conversion is performed)', key=k('m_unit'))
    if st.button('Add This Mapping', key=k('m_add'), disabled=not (ok and cell.strip())):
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
        if c[0].button('Remove the Last Mapping', key=k('m_pop')):
            a.remove_last_mapping()
            st.rerun()
        deal = st.text_input('Deal Identifier', value=a.ledger.deal_id if a.ledger else '',
                             key=k('m_deal'), disabled=a.ledger is not None)
        target = a.ledger.deal_id if a.ledger else deal.strip()
        a.set_import_deal(target)                 # a changed deal discards the preview (R08)
        if c[1].button('Preview the Mapped Import', key=k('m_preview'), type='primary',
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
        mode = st.radio('How to Apply the Import', options, key=k(f'imode_{pid}'), format_func={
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
    if st.button('Confirm and Import', key=k(f'confirm_{pid}'), type='primary',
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
    st.caption('A deterministic scenario is **not** a probability statement. A scenario becomes a '
                'statistical anchor only when you assign a percentile and approve it. '
                + cal.JOINT_DISCLOSURE)
    rows = a.calibration_table()
    counts = pd.Series([r['calibration'] for r in rows]).value_counts()
    st.caption('Calibration status of every projected primitive driver-period: '
               + ', '.join(f'{v} {k_}' for k_, v in counts.items()))
    c = st.columns([2, 5])
    if c[0].button('Propose Default Percentiles', key=k('propose'), disabled=not analyst()):
        n = a.propose_defaults(analyst())
        st.success(f'{len(n)} proposal(s) recorded as PROPOSED, not approved.')
    with c[1].expander('Calibration Status Table'):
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
    saved_spec = rec['spec'] if rec else M.default_spec()
    st.caption(f'{d["name"]}: {ADVERSE[d["adverse_direction"]]}.')
    spec, spec_errors = spec_controls(drv, per, saved_spec)
    dom = M.domain_report(drv, spec)
    fmt_b = lambda b: '(' + ('-inf' if b['lower'] is None else f'{b["lower"]:g}') + ', ' + (
        '+inf' if b['upper'] is None else f'{b["upper"]:g}') + ')'
    st.caption(f'Hard economic domain: {fmt_b(dom["hard"])} · schema validation bounds: '
               f'{fmt_b(dom["schema"])} · practical bounds of this specification: '
               + (fmt_b(dom['practical']) if dom['practical'] else 'none') + f'. {dom["note"]}.')
    det = spec['method'] == 'deterministic'
    pc = st.columns(3)
    pct = {}
    default = (rec['percentiles'] if rec and rec['percentiles'] else
               (prop or dict(bear=0.1, base=0.5, bull=0.9)))
    for i, sc in enumerate(SCENARIOS):
        v = vals[sc]
        pc[i].metric(f'{SCEN_LABEL[sc]} value', 'missing' if v is None else f'{v:.6g}')
        pct[sc] = pc[i].number_input(f'{SCEN_LABEL[sc]} percentile', 0.001, 0.999,
                                     float(default[sc]), 0.01, format='%.3f',
                                     key=k(f'pct_{sc}_{drv}_{per}'),
                                     disabled=sc == 'base' or det)
    pct['base'] = 0.5
    if det:
        pct = None
        st.caption('Deterministic treatment: no percentiles; bear and bull stay deterministic, '
                   'unweighted scenarios.')
    elif not rec:
        st.caption('Proposal: ' + ', '.join(f'{SCEN_LABEL[x]} {prop[x]:.0%}' for x in SCENARIOS)
                   if prop else 'No default proposal: choose the percentiles yourself.')
    why = st.text_area('Rationale (Required to Approve)',
                       value=rec['rationale'] if rec else '', key=k(f'why_{drv}_{per}'))
    thr = st.number_input('Severe outcome threshold (optional): probability and conditional '
                          'average beyond it', value=None, format='%.6f',
                          key=ks(f'thr_{drv}_{per}'))
    view = a.calibration_view(drv, per, pct, why, spec,
                              thresholds=[('analyst threshold', thr)] if thr is not None else (),
                              draft_errors=spec_errors)
    status = view['saved_status']
    if rec:
        st.markdown(f'Saved calibration: **{status.replace("_", " ")}** · recorded as '
                    f'{rec["status"]} by {rec["by"]} at forecast version {rec["version"]} · '
                    f'{spec_summary(rec["spec"], rec["percentiles"])}'
                    + (f' · rationale: "{rec["rationale"]}"' if rec['rationale'] else '')
                    + f' · calibration fingerprint `{rec["calibration_fingerprint"][:12]}`')
    else:
        st.markdown('Saved calibration: **not set**')
    eligibility_panel(a, drv, per, rec, spec, pct, vals, view)
    if status == 'stale':
        st.warning('The saved calibration is STALE: a bear, base or bull point of this driver and '
                   'period changed (value, source, label or commentary) since it was recorded. '
                   'It is not applied; review and approve again.')
    if view['draft_differs'] and rec is None:
        st.warning('UNSAVED DRAFT: no calibration is saved for this driver and period. The '
                   'preview below uses the assumptions on screen and is NOT approved.')
    elif view['mode'] == 'invalid_draft':
        st.warning('INVALID DRAFT: some inputs on screen cannot be read (listed below). No '
                   'preview is computed from a partially read specification, nothing on screen '
                   'is approved, and the saved record is unchanged.')
    elif view['draft_differs']:
        st.warning('UNSAVED DRAFT: the assumptions or rationale on screen differ from the saved '
                   'record. The preview below uses the values on screen and is NOT approved; the '
                   'saved record is unchanged until you save or approve.')
    for e in spec_errors:
        st.error(e)
    b = st.columns(3)
    for col, label, stt in ((b[0], 'Save as Proposed', 'proposed'),
                            (b[1], 'Approve', 'approved')):
        if col.button(label, key=k(f'save_{stt}'), disabled=not analyst() or bool(spec_errors)):
            try:
                a.anchors.set(drv, per, pct, analyst(), why, stt, spec=spec)
                bump()
                st.rerun()
            except AascError as e:
                problems(e)
    if b[2].button('Remove Calibration', key=k('remove'), disabled=rec is None or not analyst()):
        a.anchors.remove(drv, per, analyst())
        bump()
        st.rerun()
    show_distribution(view['preview'])
    comparison_panel(a, drv, per, pct, spec, spec_errors)


def eligibility_panel(a, drv, per, rec, spec, pct, vals, view):
    """AASC-II-R05: approval and eligibility for any FUTURE joint or production simulation are
    shown separately. Nothing in Tranche II samples these distributions."""
    if rec is not None and not view['draft_differs']:
        e = a.anchors.eligibility(drv, per)
        who = 'The saved calibration'
    else:
        e = M.eligibility(drv, vals, pct, spec, 'unsaved draft')
        who = 'The on-screen draft'
    if e['joint_simulation_eligible']:
        st.info(f'{who} is ELIGIBLE for future joint simulation (approved, inside the hard '
                'economic domain, finite moments).')
    else:
        st.error(f'{who} is NOT ELIGIBLE for future joint or production simulation: '
                 + '; '.join(e['reasons']) + '. It remains an illustrative preview.')


def parse_stress(text):
    out, errs = [], []
    for n, line in enumerate((text or '').splitlines(), 1):
        if not line.strip():
            continue
        lab, sep, val = line.rpartition(':')
        try:
            if not sep or not lab.strip():
                raise ValueError
            out.append(dict(label=lab.strip(), value=float(val)))
        except ValueError:
            errs.append(f'stress line {n} "{line.strip()}" is not "label: number" (not used; '
                        'fix it before saving)')
    return out, errs


def spec_controls(drv, per, saved):
    """The analyst's statistical assumptions for this driver-period."""
    methods = list(M.METHODS)
    c = st.columns([3, 2])
    meth = c[0].selectbox('Distribution Methodology', methods,
                          index=methods.index(saved['method']),
                          format_func=lambda m: M.METHODS[m]['name'], key=k(f'meth_{drv}_{per}'))
    info = M.METHODS[meth]
    c[1].caption(f'Tails: {info["tails"]}. Moments: {info["moments"]}.')
    sources, nu, support = {}, None, None
    if info['kernel'] == 'student_t':
        cc = st.columns([1, 3])
        nu = cc[0].number_input('Tail Shape (Degrees of Freedom)', min_value=1.0,
                                max_value=1000.0, value=saved['nu'] if saved['method'] == meth
                                else None, step=1.0, format='%.2f', key=k(f'nu_{drv}_{per}'))
        src = cc[1].text_input('Reason for the Tail Shape',
                               value=saved['parameter_sources'].get('nu', '')
                               if saved['method'] == meth else '', key=k(f'nusrc_{drv}_{per}'))
        if src.strip():
            sources['nu'] = src.strip()
        st.caption('nu is an ASSUMPTION: three anchors cannot identify it, so there is no default. '
                   'Smaller nu = heavier tails; the anchors are reproduced exactly for every nu.')
    if info['bounded']:
        th = M.SUPPORT_REVIEW[drv]
        opts = (['theoretical'] if th['kind'] != 'unbounded' else []) + ['practical']
        prev = saved['support'] if saved['method'] == meth else None
        cc = st.columns(4)
        basis = cc[0].radio('Bounds', opts, index=opts.index(prev['basis'])
                            if prev and prev['basis'] in opts else 0,
                            key=k(f'basis_{drv}_{per}'),
                            format_func={'theoretical': f'theoretical {M._fmt_support(th)}',
                                         'practical': 'practical (analyst-imposed)'}.get)
        if basis == 'theoretical':
            support = dict(kind=th['kind'], lower=th['lower'], upper=th['upper'],
                           basis='theoretical')
        else:
            kinds = ['lower', 'upper', 'interval']
            kind = cc[1].selectbox('Bounded Side', kinds, index=kinds.index(prev['kind'])
                                   if prev and prev['kind'] in kinds else 2,
                                   key=k(f'skind_{drv}_{per}'), format_func=st.option)
            lo = cc[2].number_input('Lower Bound', value=prev['lower'] if prev else th['lower'],
                                    format='%.6f', key=k(f'slo_{drv}_{per}'),
                                    disabled=kind == 'upper')
            hi = cc[3].number_input('Upper Bound', value=prev['upper'] if prev else th['upper'],
                                    format='%.6f', key=k(f'shi_{drv}_{per}'),
                                    disabled=kind == 'lower')
            support = dict(kind=kind, lower=None if kind == 'upper' else lo,
                           upper=None if kind == 'lower' else hi, basis='practical')
            src = st.text_input('Reason for the Bounds',
                                value=saved['parameter_sources'].get('support', '')
                                if prev else '', key=k(f'ssrc_{drv}_{per}'))
            if src.strip():
                sources['support'] = src.strip()
    stress_txt = st.text_area('Unweighted stress scenarios (optional, one per line as '
                              '"label: value"; no probability is assigned to them)',
                              value='\n'.join(f'{x["label"]}: {x["value"]}'
                                              for x in saved['stress']),
                              key=k(f'stress_{drv}_{per}'), height=68)
    stress, errs = parse_stress(stress_txt)
    if 'method' in saved['parameter_sources'] and saved['method'] == meth:
        sources['method'] = saved['parameter_sources']['method']
    spec = M.default_spec(meth, nu=nu, support=support, sources=sources, stress=stress)
    return spec, errs


def spec_summary(spec, pct):
    parts = [M.METHODS[spec['method']]['name']]
    if spec['nu'] is not None:
        parts.append(f'nu {spec["nu"]:g}')
    if spec['support']['kind'] != 'unbounded':
        parts.append(f'{spec["support"]["basis"]} support '
                     f'{M._fmt_support(spec["support"])}')
    if pct:
        parts.append(', '.join(f'{SCEN_LABEL[x]} {pct[x]:.3f}' for x in SCENARIOS))
    return ' · '.join(parts)


def comparison_panel(a, drv, per, pct, spec, spec_errors):
    with st.expander('Calibration sensitivity: compare alternative assumptions (nothing is saved '
                     'or approved here)'):
        st.caption('The forecast values stay fixed. Differences BETWEEN rows are uncertainty about '
                   'the statistical assumptions; the spread WITHIN a row is the randomness the '
                   'chosen distribution generates. No row is given a probability weight.')
        c = st.columns([2, 2, 2, 1])
        lab = c[0].text_input('Label for the On-Screen Assumptions', key=k(f'altlab_{drv}_{per}'))
        if c[1].button('Add On-Screen Assumptions as an Alternative', key=k('alt_add'),
                       disabled=not lab.strip() or bool(spec_errors)):
            try:
                a.add_sensitivity(drv, per, lab, pct, spec)
            except AascError as e:
                problems(e)
        tail_alts, tail_why = M.tail_shape_alternatives(spec)
        if c[2].button('Add Tail-Shape Alternatives',
                       key=k('alt_tails'), disabled=pct is None or not tail_alts or
                       bool(spec_errors)):
            for alt_spec in tail_alts:
                try:
                    a.add_sensitivity(drv, per, f'Student-t nu {alt_spec["nu"]:g}', pct, alt_spec)
                except AascError:
                    pass                      # already present
        if c[3].button('Clear', key=k('alt_clear')):
            a.clear_sensitivities(drv, per)
        if tail_why:
            c[2].caption(tail_why)
        cmp_ = a.comparison(drv, per, pct, spec)
        if not cmp_:
            st.caption('Nothing to compare yet.')
            return
        st.caption('Held fixed: ' + '; '.join(cmp_['fixed']) + '. ' + cmp_['note'])
        rows = []
        for r in cmp_['rows']:
            q = r.get('quantiles') or {}
            rows.append({'Label': r['label'], 'Role': r['role'],
                         'Changed vs reference': ', '.join(r['changed']) or '-',
                         'Several changes': 'yes' if r['multiple_changes'] else '',
                         'Method': M.METHODS[r['method']]['name'] if r['method'] in M.METHODS
                         else r['method'], 'nu': r['nu'],
                         'Status': r['status'], 'P1': q.get('P1'), 'P5': q.get('P5'),
                         'P50': q.get('P50'), 'P95': q.get('P95'), 'P99': q.get('P99'),
                         'P99.9': q.get('P99.9'), 'Mean': r.get('mean'), 'SD': r.get('sd'),
                         'P(more adverse than bear)': r.get('adverse_beyond_bear'),
                         'P(more favourable than bull)': r.get('favourable_beyond_bull'),
                         'P(X <= bear)': r.get('p_le_bear'), 'P(X > bear)': r.get('p_gt_bear'),
                         'P(X <= bull)': r.get('p_le_bull'), 'P(X > bull)': r.get('p_gt_bull')})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
        defs = {r.get('adverse_definition') for r in cmp_['rows'] if r.get('adverse_definition')}
        st.caption('Direction: ' + '; '.join(sorted(defs)) + '. ' + ' '.join(
            f'"{r["label"]}": {r["attribution_note"]}.' for r in cmp_['rows']
            if r['multiple_changes']) + ' Roles: ' + '; '.join(
            f'"{r["label"]}" = {r["role"]}' for r in cmp_['rows']))
        pts = [dict(label=r['label'], level=float(u), value=r['quantiles'][name])
               for r in cmp_['rows'] if r.get('quantiles')
               for u, name in M.QUANTILE_LEVELS]
        if pts:
            st.altair_chart(alt.Chart(pd.DataFrame(pts)).mark_line(point=True).encode(
                x=alt.X('level:Q', title='percentile level'), y=alt.Y('value:Q', title='value'),
                color='label:N').properties(height=240, title='Quantile function per '
                                                              'specification'), width='stretch')


def numerical_error_text(ne):
    """Quadrature disclosure (AASC-II-R07): the Richardson ESTIMATE, the rigorous omitted-tail
    BOUND and the propagated mean term are shown separately, never summed into one 'bound'."""
    m, v = ne['mean'], ne['variance']
    return (f' Quadrature error ESTIMATE (Richardson, not a rigorous bound): mean '
            f'{m["estimate"]:.1e}, variance {v["estimate"]:.1e}. Rigorous omitted-tail bound: '
            f'mean {m["omitted_tail_bound"]:.1e}, variance {v["omitted_tail_bound"]:.1e} '
            f'(units of X^2). Mean-error term carried into the variance: '
            f'{v["propagated_mean_term"]:.1e}.')


def unit_of(pv):
    """True for a driver in money or another absolute unit (not a decimal fraction)."""
    d = DRIVERS.get(pv.get('driver_id')) or {}
    return d.get('unit') != 'decimal'


def show_distribution(pv):
    st.markdown(f'#### Preview: {pv["method"] or "not available"}')
    st.caption(f'Forecast version {pv["forecast_version"]} · fingerprint '
               f'`{(pv["forecast_fingerprint"] or "")[:12]}` · production effect: '
               f'**{pv["production_effect"]}** · not a probability of default')
    if pv['status'] != 'ok':
        (st.warning if pv['status'] == 'incomplete' else st.error)(
            pv['status'].replace('_', ' ').upper() + ': ' + ' '.join(pv['problems']))
        if pv['status'] == 'incomplete':
            st.caption('This driver-period is calibration-INCOMPLETE and remains deterministic '
                       'only.')
        return
    (st.success if pv['calibration'] == 'approved' else st.warning)(pv['label'])
    det = bool(pv['point_masses'])

    def f(x):
        return 'undefined' if x is None else f'{x:,.4g}'

    def g(x):                                   # a rate, margin or share is shown in percent
        return f(x) if x is None or unit_of(pv) else f'{100 * x:.2f}%'
    m = st.columns(4)
    m[0].metric('Median (= Base)', g(pv['median']))
    m[1].metric('Implied Mean', g(pv['mean']), None if pv['mean_minus_base'] is None
                else (f'{pv["mean_minus_base"]:+.3g}' if unit_of(pv) else
                      f'{100 * pv["mean_minus_base"]:+.2f} pp') + ' vs Base')
    m[2].metric('Standard Deviation', g(pv['sd']))
    m[3].metric('Mode', g(pv['mode']))
    ms = pv['moment_status']
    st.caption(f'Mean: {ms["mean"]}. Variance: {ms["variance"]}. Mode: {ms["mode"]}.'
               + (numerical_error_text(pv['numerical_error']) if pv.get('numerical_error')
                  else ''))
    if not det:
        m = st.columns(4)
        m[0].metric('Downside Scale' + (' (Transformed)' if pv.get('scales_note') else ''),
                    f(pv['downside_scale']))
        m[1].metric('Upside Scale' + (' (Transformed)' if pv.get('scales_note') else ''),
                    f(pv['upside_scale']), f'ratio {pv["asymmetry_ratio"]:.3g}'
                    if pv['asymmetry_ratio'] else None)
        m[2].metric('Probability Beyond Low Anchor', f'{pv["probability_beyond_low_anchor"]:.2%}')
        m[3].metric('Probability Beyond High Anchor',
                    f'{pv["probability_beyond_high_anchor"]:.2%}')
    if det:
        mass = pv['point_masses'][0]
        st.info(f'Point mass: probability {mass["mass"]:.0%} at {mass["value"]:.6g}. There is no '
                'density to draw.')
    else:
        rows = []
        for n_, seg in enumerate(pv['segments']):
            rows += [dict(value=x, density=y, cumulative=c_, segment=f'{"below" if n_ == 0 else "above"} median')
                     for x, y, c_ in zip(seg['x'], seg['pdf'], seg['cdf'])]
        cv = pd.DataFrame(rows)
        marks = pd.DataFrame([dict(label=SCEN_LABEL[x['scenario']], value=x['value'])
                              for x in pv['anchors']])
        base = alt.Chart(cv).encode(x=alt.X('value:Q', title='Value'),
                                    detail='segment:N')
        rules = alt.Chart(marks).mark_rule(strokeDash=[4, 3]).encode(
            x='value:Q', color=alt.Color('label:N'))
        bnd = [dict(label='support bound', value=v) for v in
               (pv['support']['lower'], pv['support']['upper']) if v is not None and
               abs(v) != float('inf')]
        layers_d = base.mark_line().encode(y=alt.Y('density:Q', title='Density')) + rules
        layers_c = base.mark_line().encode(y=alt.Y('cumulative:Q', title='Probability')) + rules
        if bnd:
            br = alt.Chart(pd.DataFrame(bnd)).mark_rule(color='gray').encode(x='value:Q')
            layers_d, layers_c = layers_d + br, layers_c + br
        c = st.columns(2)
        st.altair_chart(at=c[0], chart=layers_d.properties(height=220, title='Density'),
                          width='stretch')
        st.altair_chart(at=c[1], chart=layers_c.properties(height=220, title='Cumulative Probability'),
                          width='stretch')
    st.dataframe(pd.DataFrame([dict(Quantile=k_, Value=v)
                               for k_, v in pv['quantile_table'].items()]).set_index('Quantile').T,
                 width='stretch')
    st.caption('Quantiles: ' + ', '.join(f'{k_} {v:.5g}' for k_, v in pv['quantile_table'].items()))
    t = pv['tail']
    if t['scenarios']:
        st.caption('Original scenarios under this calibration: ' + '; '.join(
            f'{SCEN_LABEL[r["scenario"]]} {r["value"]:.6g}: P(X <= value) '
            f'{r["probability_below"]:.3%}, P(X > value) {r["probability_above"]:.3%}'
            + (f', P(X = value) {r["probability_at"]:.0%}' if r['probability_at'] else '')
            for r in t['scenarios']))
    if t['thresholds']:
        st.dataframe(pd.DataFrame([{
            'Threshold': r['threshold'], 'Side': r['direction'],
            'Adverse side': {True: 'yes', False: 'no', None: 'analyst defined'}[r['adverse']],
            'Probability': r['probability'],
            'Average beyond (conditional)': r['conditional_mean'],
            'Computed': r['conditional_mean_kind']} for r in t['thresholds']]),
            hide_index=True, width='stretch')
        st.caption(f'Convention: {t["convention"]}. Beyond the threshold: ' + '; '.join(
            ('X <= ' if r['direction'] == 'below' else 'X > ') + f'{r["threshold"]:.6g}'
            f'{" (adverse side)" if r["adverse"] else ""}: probability {r["probability"]:.3%}, '
            'average beyond ' + ('undefined' if r['conditional_mean'] is None else
                                 f'{r["conditional_mean"]:.5g}') + f' ({r["conditional_mean_kind"]})'
            for r in t['thresholds']))
    if t['stress']:
        st.caption('Unweighted stress scenarios (no probability is assigned to them): ' + '; '.join(
            (f'{r["label"]} {r["value"]:.6g}: calibrated P(X <= value) '
             f'{r["probability_below"]:.3%}' if r['feasible'] else
             f'{r["label"]} {r["value"]:.6g}: {r["note"]}') for r in t['stress']))
        st.dataframe(pd.DataFrame([{'Stress scenario': r['label'], 'Value': r['value'],
                                    'Calibrated P(below)': r['probability_below'],
                                    'Calibrated P(above)': r['probability_above']}
                                   for r in t['stress']]), hide_index=True, width='stretch')
    b = pv['probability_outside_theoretical_bounds']
    if not det and (b['lower_bound'] is not None or b['upper_bound'] is not None):
        st.caption(f'Probability beyond the registry bounds [{b["lower_bound"]}, '
                   f'{b["upper_bound"]}]: below {b["below"]:.3g}, above {b["above"]:.3g} '
                   '(reported, never clipped).')
    with st.expander('Parameters, Methodology and Limitations'):
        st.markdown('**Derived from the approved anchors:** ' + ', '.join(
            f'{k_} = {v:.6g}' if isinstance(v, float) else f'{k_}: {v}'
            for k_, v in pv['derived_parameters'].items()) if pv['derived_parameters'] else
            '**Derived from the anchors:** none')
        st.markdown(f'**Additional assumptions:** nu = {pv["assumptions"]["nu"]}, support = '
                    f'{pv["assumptions"]["support"]}, sources = {pv["assumptions"]["sources"]}')
        meth = M.METHODS[pv['spec']['method']]
        st.markdown(f'**Definition:** {meth["definition"]} **Support:** {meth["support"]}. '
                    f'**Refused when:** {meth["refuse_when"]}. See docs/AASC_TRANCHE_II.md.')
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
        va = c[0].selectbox('Compare Version', [v.version for v in led.versions], index=0,
                            key=ks('diff_a'), format_func=st.option)
        vb = c[1].selectbox('With Version', [v.version for v in led.versions],
                            index=len(led.versions) - 1, key=ks('diff_b'), format_func=st.option)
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
    with st.expander('Approval History'):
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
                method=e.get('spec', {}).get('method'), nu=e.get('spec', {}).get('nu'),
                bear=(e['percentiles'] or {}).get('bear'), bull=(e['percentiles'] or {}).get('bull'),
                by=e['by'], version=e['version'], rationale=e['rationale'],
                calibration_fingerprint=(e.get('calibration_fingerprint') or '')[:12])
                for e in ah]), hide_index=True, width='stretch')
    st.markdown('**Save or restore this AASC work** (versions, approvals and anchors, joint run '
                'records and saved contractual evaluations).')
    if a.evaluations:
        st.caption(f'{len(a.evaluations)} saved contractual evaluation(s) are included (each '
                   'with all its paths). On restore each is validated and replayed in full and '
                   'is HISTORICAL. Package format 5; formats 2-4 are upgraded explicitly.')
    from workspace.aasc_state import _mib, package_text
    doc = package_text(a.to_document())
    size = len(doc.encode('utf-8'))
    too_big = size > a.max_package_bytes
    st.download_button('Download AASC Package (JSON)', doc, f'aasc_{led.deal_id}.json',
                       'application/json', key=k('dl_pkg'), disabled=too_big)
    (st.error if too_big else st.caption)(
        f'Package {_mib(size)}; upload limit {_mib(a.max_package_bytes)}'
        + (': too large to be restored through the app, so the download is disabled; remove a '
           'saved evaluation in the Underwriting dashboard.' if too_big else '.'))
    up = st.file_uploader('Restore an AASC Package', type=['json'], key=k('pkg_up'))
    for n in st.session_state.pop('aasc_restore_notes', []):
        st.info(n)
    if up is not None and st.button('Restore Package', key=k('pkg_restore')):
        try:
            a.restore(json.loads(up.getvalue().decode('utf-8')))
            bump()
            # rerun so that every tab (drawn earlier in this run) shows the restored state
            st.session_state['aasc_restore_notes'] = list(a.restore_notes)
            st.rerun()
        except (AascError, ValueError) as e:
            problems(e)
    with st.expander('Feature Scope'):
        st.markdown(
            '- Implemented: versioned multi-period forecast, template and explicit-mapping '
            'import with source cells, manual editing, approval, probability-anchor approval, '
            'the Tranche II marginal methods (asymmetric, heavy-tailed and bounded) with '
            'eligibility, and the Tranche III joint operating-driver PREVIEW (Gaussian copula, '
            'common AR(1) persistence, joint events).\n'
            '- Not implemented (later tranches): production integration of joint paths, '
            'financial statements and credit outcomes from them, Student-t copulas, regime '
            'switching, boundary masses, forecast overlays and attribution.\n'
            '- Preview results never alter production simulations or credit metrics.')
