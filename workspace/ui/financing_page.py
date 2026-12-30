"""Financing structures: spreadsheet-style facility tables in bps and %, add / remove /
duplicate / reset controls, Copy Deal A to Deal B, derived-timing acceptance, execution
conventions and dependency resolution. Display and input only; deals, conversions and
validation live in workspace.deals / workspace.state."""
import json

import pandas as pd

from .. import deals
from .. import forecast as fc
from .. import simulation as sim
from .app import _int, _num, bump, checklist, k, note
from .documents_page import analyst
from . import kit as st
from . import remedies_panel

STRUCT_OPTS = dict(
    sweep_method=['excess_cash_flow', 'cash_balance', 'none'],
    repay_revolver_from_excess_cash=[True, False],
    maturity_funding_method=['refinancing_first', 'cash_first'],
    maturity_shortfall_treatment=['all_or_nothing', 'partial_closing'],
    closing_costs_paid_from=['opening_cash', 'sources_and_uses'])


def _heading(name, unit):
    """Column or field heading with a short unit (bps, %, $m); code units are dropped."""
    unit = {'USD m': '$m', '% of original per year': '% per Year'}.get(unit, unit)
    return st.title_case(name) + (f' ({unit})' if unit in ('bps', '%', '$m', '% per Year', 'years',
                                                           'months', 'days') else '')


def _err(e):
    return '; '.join(getattr(e, 'problems', [str(e)]))


def facility_controls(s, which):
    d = s.deal(which)
    ids = [f['id'] for f in d['facilities']]
    with st.expander('Add, Remove, Duplicate or Reset Facilities', expanded=not ids):
        a, b, c = st.columns([2, 2, 1])
        new_id = a.text_input('New Facility ID', key=k(f'newid{which}'),
                              placeholder='e.g. second_lien_tl', help='Letters, digits, _ or -')
        ftype = b.selectbox('Type', ['term_loan', 'revolver'], key=k(f'newtype{which}'),
            format_func=st.option)
        c.markdown('&nbsp;')
        if c.button('Add Facility', key=f'addfac{which}'):
            try:
                s.add_facility(which, new_id, ftype)
                bump()
                st.rerun()
            except deals.DealError as e:
                st.error(_err(e))
        if ids:
            a, b, c = st.columns([2, 2, 1])
            pick = a.selectbox('Facility', ids, key=k(f'pick{which}'), format_func=st.option)
            if b.button('Duplicate Selected Facility', key=f'dupfac{which}'):
                try:
                    s.duplicate_facility(which, pick)
                    bump()
                    st.rerun()
                except deals.DealError as e:
                    st.error(_err(e))
            if c.button('Remove', key=f'rmfac{which}'):
                s.remove_facility(which, pick)
                bump()
                st.rerun()
        if st.button(f'Reset Deal {which} to its loaded version', key=f'resetdeal{which}'):
            try:
                s.reset_deal(which)
                bump()
                st.rerun()
            except deals.DealError as e:
                st.error(_err(e))
        note('Added facilities start empty: every value must be entered. Removing or editing '
             'a document-mapped deal is recorded as a manual change on the Deal documents '
             'page and in every export.')


def deal_editor(s, which):
    d = s.deal(which)
    st.markdown('**Facilities**')
    st.caption('Spreads, floors, PIK and fees in basis points (450 = 4.50%). OID and upfront fees in %.')
    facility_controls(s, which)
    cols = [deals.table_header(kk) for kk, _, _, _ in deals.FACILITY_FIELDS]
    heading = {deals.table_header(kk): _heading(lab, deals.display_unit(kk, unit))
               for kk, lab, unit, _ in deals.FACILITY_FIELDS}
    if not d['facilities']:
        st.info('No facilities yet. Use "Add facility" above.')
    else:
        df = pd.DataFrame(deals.to_table(d), columns=cols)
        cfg = {}
        for kk, _, unit, _ in deals.FACILITY_FIELDS:
            h = deals.table_header(kk)
            if kk in deals.DISPLAY:
                cfg[h] = st.column_config.NumberColumn(h, format='%.2f', min_value=0.0)
            elif unit == 'USD m':
                cfg[h] = st.column_config.NumberColumn(h, format='%.2f', min_value=0.0)
            elif unit in ('years', 'months', 'rank'):
                cfg[h] = st.column_config.NumberColumn(h, format='%d', step=1, min_value=1)
            elif kk == 'day_count':
                cfg[h] = st.column_config.SelectboxColumn(h, options=list(deals.DAY_COUNTS))
            elif unit == 'bool':
                cfg[h] = st.column_config.CheckboxColumn(h)
        for h in cols:                       # the column KEY keeps its exact name and unit
            cfg[h] = dict(cfg.get(h) or {}, label=heading[h])
        ed = st.data_editor(df, key=k(f'fac{which}'), width='stretch', column_config=cfg,
                            hide_index=True, num_rows='fixed',
                            disabled=[deals.table_header('id'), deals.table_header('type')])
        try:
            d['facilities'] = deals.from_table(ed.to_dict('records'))
        except deals.DealError as e:
            st.error('A table value is not valid and was not applied: ' + _err(e))
    st.markdown('**Structure Terms**')
    cols_ = st.columns(len(deals.STRUCTURE_FIELDS))
    for col, (kk, lab, unit) in zip(cols_, deals.STRUCTURE_FIELDS):
        if kk in STRUCT_OPTS:
            optional = kk in deals.OPTIONAL_FIELDS       # its first choice is the default
            opts = STRUCT_OPTS[kk] if optional else [None] + STRUCT_OPTS[kk]
            cur = d['structure'].get(kk)
            got = col.selectbox(st.title_case(lab), opts, index=opts.index(cur) if cur in opts
                                else 0, key=k(f'{which}{kk}'), format_func=st.option)
            if optional and got == opts[0]:
                d['structure'].pop(kk, None)
            else:
                d['structure'][kk] = got
        else:
            shown = deals.to_display(kk, d['structure'].get(kk))
            v = _num(col, _heading(lab, deals.display_unit(kk, unit)), shown, k(f'{which}{kk}'))
            try:
                d['structure'][kk] = deals.from_display(kk, v)
            except deals.DealError as e:
                col.error(_err(e))
    remedies_panel.editor(d, lambda name: k(f'{which}{name}'))
    st.markdown('**Reporting and Sweep Timing**')
    cols_ = st.columns(len(deals.TIMING_FIELDS))
    for col, (kk, lab, unit) in zip(cols_, deals.TIMING_FIELDS):
        d['timing'][kk] = _int(col, _heading(lab, unit), d['timing'].get(kk), k(f'{which}{kk}'))
    info = d.get('information_only') or []
    if info:
        st.markdown('**Provisions represented for information only (NOT executed)**')
        st.dataframe(pd.DataFrame([dict(provision=x['provision'], facility=x['facility'],
                                        source=x['source'], executed=False) for x in info]),
                     width='stretch', hide_index=True)
    with st.expander('Advanced: Import a Structured Contract File'):
        note('For technical users who already hold a workspace deal export, a financing block '
             'or a contract schema file. Nothing here is required for normal use.')
        up = st.file_uploader(f'Structured file for Deal {which} (JSON)', type=['json'],
                              key=k(f'up{which}'))
        detach_ok = True
        if s.input_mode == 'document':
            detach_ok = st.checkbox(
                'I understand this replaces the document-derived analysis: both deal-sheet '
                'records, their confirmations and every approval are discarded and the '
                'analysis becomes manual.', key=k(f'detach{which}'))
        if up is not None and st.button(f'Import into Deal {which}', key=k(f'imp{which}'),
                                        disabled=not detach_ok):
            try:
                new = deals.deal_from_json(json.loads(up.getvalue().decode('utf-8')),
                                           'deal_a' if which == 'A' else 'deal_b', d['name'],
                                           int(s.forecast['horizon_years']))
                s.import_structured(which, new)
                bump()
                st.rerun()
            except (deals.DealError, ValueError) as e:
                st.error('Import refused: ' + _err(e))
    miss = deals.missing_fields(d)
    if miss:
        st.warning(f'Deal {which}: {len(miss)} required input(s) still missing: '
                   + '; '.join(miss[:10]) + (' ...' if len(miss) > 10 else ''))


def timing_panel(s):
    """Derived dated-timing assumptions: shown and accepted explicitly for any deal that is
    not the labelled synthetic example (WS-R03)."""
    if s.input_mode == 'synthetic_example':
        st.caption('Synthetic example: its dated timing terms are the labelled illustrative '
                   'demonstration terms (no acceptance needed).')
        return
    st.markdown('**Derived timing assumptions** - the engine needs exact payment and maturity '
                'dates. They are DERIVED from the tenor and frequencies above (not separate '
                'inputs and not stated by a document unless it says so). Review and accept '
                'them for each deal.')
    for side in ('A', 'B'):
        d = s.deal(side)
        miss = deals.missing_fields(d)
        with st.expander(f'Deal {side}: derived timing terms'
                         + (' - ACCEPTED' if s.timing_is_accepted(side) else ' - needs acceptance'),
                         expanded=not s.timing_is_accepted(side)):
            if miss:
                st.info('Complete the deal inputs first.')
                continue
            rows = s.timing_terms(side)
            st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
            if any(str(r['value']).startswith('REFUSED') for r in rows):
                st.error('A maturity date cannot be derived (see REFUSED row): fix the '
                         'closing date or tenor.')
                continue
            c = (s.timing_acceptance or {}).get(side)
            if s.timing_is_accepted(side):
                st.success(f'Accepted by {c["by"]}.')
            elif st.button(f'Accept derived timing terms for Deal {side}',
                           key=f'acctime{side}'):
                try:
                    s.accept_timing(side, analyst())
                    st.rerun()
                except Exception as e:
                    st.error('Enter your name in the sidebar first.' if not analyst()
                             else _err(e))


def conventions_panel(s):
    st.markdown('**Execution conventions** - modelling conventions the contract does not '
                'state. Each must be explicitly accepted; they are shared by both deals so '
                'the comparison is like for like.')
    cat = deals.convention_catalogue()
    missing = [c for c in cat if c['key'] not in s.conventions]
    if missing and st.button('Accept All Conventions as Described', key='accept_conv'):
        if not analyst():
            st.error('Enter your name in the sidebar first.')
        else:
            for c in missing:
                s.conventions[c['key']] = dict(value=c['value'], accepted_by=analyst(),
                                               reason='accepted as described in the workspace')
            bump()
            st.rerun()
    for c in cat:
        cur = s.conventions.get(c['key'])
        a, b = st.columns([5, 2])
        a.markdown(f'**{c["key"].replace("_", " ")}**  \n<span class="ws-note">{c["text"]}'
                   '</span>', unsafe_allow_html=True)
        b.markdown(('✔ accepted by ' + cur['accepted_by']) if cur else '○ not accepted')
    with st.expander('Accept or Withdraw Individual Conventions'):
        for c in cat:
            cur = s.conventions.get(c['key'])
            acc = st.checkbox(f'{c["key"]}', value=cur is not None, key=k(f'conv{c["key"]}'))
            if acc and cur is None:
                if analyst():
                    s.conventions[c['key']] = dict(value=c['value'], accepted_by=analyst(),
                                                   reason='accepted in the workspace')
                    st.rerun()
                else:
                    st.error('Enter your name in the sidebar to accept a convention.')
            elif not acc and cur is not None:
                s.conventions.pop(c['key'], None)
                st.rerun()


def dependency_panel(s, prepared):
    st.markdown('**Economic dependencies** - raised when funded debt differs between the deals '
                '(opening cash, equity and uses are never adjusted automatically).')
    deps = prepared.alt['open_dependencies'] if prepared and prepared.alt else []
    changed = [g for g in (prepared.alt['groups'] if prepared and prepared.alt else [])
               if g.id.endswith('principal.opening_funded')]
    need = [g.id.split('.')[0] for g in changed]
    if not need and not deps:
        st.caption('No open dependency.')
    for fid in need or (['__structure__'] if deps else []):
        cur = s.resolutions.get(fid)
        st.markdown(f'Dependency for `{fid}` (sources and uses): '
                    + ('**resolved**' if cur else '**open**'))
        a, b, c = st.columns(3)
        method = a.selectbox('Method', ['documented_assumption', 'economic_inputs_reconciled'],
                             key=k(f'depm{fid}'), format_func=st.option)
        reason = b.text_input('Reason', value=(cur or {}).get('reason', ''), key=k(f'depr{fid}'))
        assumption = c.text_input('Documented Assumption (For That Method)',
                                  value=(cur or {}).get('assumption', ''), key=k(f'depx{fid}'))
        if st.button(f'Record resolution for {fid}', key=k(f'depb{fid}')):
            if not analyst() or not reason.strip() or (
                    method == 'documented_assumption' and not assumption.strip()):
                st.error('Your name (sidebar), a reason and, for a documented assumption, the '
                         'assumption are required.')
            else:
                res = dict(method=method, analyst=analyst(), reason=reason.strip(),
                           economic_inputs_fingerprint=s.path_context().economic_fingerprint)
                if method == 'documented_assumption':
                    res['assumption'] = assumption.strip()
                s.resolutions[fid] = res
                st.rerun()
    s.acknowledgements['dependencies'] = st.checkbox(
        'Acknowledge open dependencies instead of resolving them (results become a labelled '
        'partial-contract illustration)', value=s.acknowledgements.get('dependencies', False),
        key=k('ackdep'))


def render(s):
    st.header('Financing Structures')
    note('Deal A is the baseline; Deal B the alternative. Both run on the same verified '
         'economic paths. Deal B is built from Deal A as typed contract changes. Provisions '
         'the engine cannot execute are shown as information and never executed.')
    c1, c2, c3 = st.columns(3)
    if c1.button('Copy Deal A to Deal B', key='copyab'):
        s.copy_a_to_b()
        bump()
        st.rerun()
    ta, tb, tc, td = st.tabs(['Deal A - Baseline', 'Deal B - Alternative',
                              'Differences (A vs B)', 'Approvals and Dependencies'])
    with ta:
        deal_editor(s, 'A')
    with tb:
        deal_editor(s, 'B')
    prepared = None
    try:
        prepared = s.prepare()
    except (fc.ForecastError, sim.SimulationError) as e:
        st.info('Complete the forecast and simulation settings first: ' + _err(e)[:300])
    with tc:
        if prepared and prepared.version_a and prepared.version_b:
            rows = deals.term_differences(prepared.version_a, prepared.version_b)
            if rows:
                st.dataframe(pd.DataFrame(rows), width='stretch', hide_index=True)
            else:
                st.info('Deal B has the same contract terms as Deal A.')
            ok, why = prepared.attribution_availability()
            if prepared.alt and prepared.alt['groups']:
                st.markdown('**Changes that attribution can analyse:** ' + ', '.join(
                    g.label for g in prepared.alt['groups']))
            if not ok:
                st.caption('Attribution is not available for these two deals: '
                           + '; '.join(why))
        else:
            st.info('Differences appear once both deals validate.')
    with td:
        timing_panel(s)
        conventions_panel(s)
        dependency_panel(s, prepared)
    if prepared:
        checklist(prepared)
