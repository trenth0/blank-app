"""Deal documents: upload, labelled extraction, confirmation by checkbox, explicit choice
between duplicate sources, deterministic mapping. Display and input only; extraction,
reconciliation and mapping live in workspace.extraction and workspace.state."""
from pathlib import Path

import pandas as pd

from .. import deals
from ..extraction import mapping, provider
from ..extraction.schema import CONFIRMED_STATES, FIELDS, NOT_EXECUTED_NOTE, ExtractionSchemaError
from . import kit as st

SAMPLES = Path(__file__).resolve().parents[2] / 'examples' / 'deal_sheets'
SAMPLE_FILES = {'A': 'deal_sheet_A.pdf', 'B': 'deal_sheet_B.docx'}
NEEDS_VALUE = ('not_found', 'ambiguous', 'conflicting', 'unsupported')
STATE_TEXT = {
    'extracted': 'found in the document', 'explicitly_absent': 'document says none',
    'not_found': 'NOT in the document - enter a value', 'ambiguous': 'UNCLEAR - enter a value',
    'conflicting': 'document contradicts itself - choose', 'unsupported': 'not executable',
    'analyst_supplied': 'value entered by you', 'analyst_confirmed': 'confirmed by you'}


def _note(text):
    st.markdown(f'<div class="ws-note">{text}</div>', unsafe_allow_html=True)


def analyst():
    return (st.session_state.get('analyst') or '').strip()


def _secrets():
    try:
        return {k: st.secrets[k] for k in st.secrets}     # local, git-ignored secrets file
    except Exception:                                    # no secrets file
        return {}


# ------------------------------------------------------------------ display of values
def show(field, value):
    """A value in the units an analyst reads (bps, %, USD m, years...)."""
    if value is None:
        return ''
    unit = deals.display_unit(field)
    if unit:
        v = deals.to_display(field, value)
        return f'{v:g} {unit}'
    u = FIELDS[field][1]
    if u in ('USD m',):
        return f'{value:g} USD m'
    if u in ('years', 'months', 'days'):
        return f'{value} {u}'
    if isinstance(value, bool):
        return 'yes' if value else 'no'
    return str(value)


def parse_shown(field, unit, text):
    """What the analyst typed -> schema value. bps/% fields are typed in their display unit."""
    t = text.strip()
    if unit == 'bool':
        return {'yes': True, 'true': True, 'no': False, 'false': False}.get(t.lower(), t)
    if unit in ('years', 'months', 'days', 'rank', 'uses'):
        return int(t)
    if unit in ('decimal', 'USD m', 'x'):
        return deals.from_display(field, t) if field in deals.DISPLAY else float(t)
    return t


def typed_unit(field):
    d = deals.display_unit(field)
    return d or {'USD m': 'USD m', 'years': 'years', 'months': 'months', 'days': 'days',
                 'uses': 'times', 'x': 'x EBITDA', 'rank': 'rank (1 = first)', 'bool': 'yes / no'}.get(FIELDS[field][1], '')


# ------------------------------------------------------------------ extraction panels
def provider_panel():
    live = provider.configured_live(secrets=_secrets())
    with st.expander('Extraction Modes and Optional AI Extraction'):
        rows = [dict(mode='Offline deterministic extraction', what='Rule-based reading of the '
                     'supported deal-sheet layout. NOT AI. Always available.', available='yes'),
                dict(mode='Live AI extraction', what='Sends the document text to a configured '
                     'LLM provider only after your explicit authorization; every answer is '
                     'validated. Never automatic.',
                     available=(f'configured: {live[0]} / {live[1]}' if live else
                                'not configured (no credentials)'))]
        st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
        if not live:
            st.markdown(
                'Live extraction is optional and off. To enable it an administrator sets '
                'environment variables before launching the app (WORKSPACE_LLM_PROVIDER, '
                'WORKSPACE_LLM_MODEL and the provider key); see docs/WORKSPACE_GUIDE.md. The '
                'key is never displayed, logged or exported. Live extraction was not tested '
                'with a real provider.')
    return live


def extract_panel(s, side, live):
    st.markdown(f'**Deal Sheet {side}** ({"baseline" if side == "A" else "alternative"})')
    up = st.file_uploader(f'Upload Deal Sheet {side} (PDF, Word, Excel or text)',
                          type=['pdf', 'docx', 'xlsx', 'txt'], key=f'docup{side}')
    use_sample = st.checkbox(f'Use the synthetic sample sheet ({SAMPLE_FILES[side]})',
                             key=f'sample{side}')
    with st.expander('...Or Paste the Sheet Text'):
        pasted = st.text_area(f'Deal sheet {side} text', key=f'paste{side}', height=90)
    modes = ['Offline deterministic extraction (not AI)'] + \
        ([f'Live AI extraction ({live[0]} / {live[1]})'] if live else [])
    mode = st.radio('Extraction Mode', modes, key=f'mode{side}', horizontal=True,
        format_func=st.option) \
        if len(modes) > 1 else modes[0]
    name, data = None, None
    if up is not None:
        name, data = up.name, up.getvalue()
    elif pasted.strip():
        name, data = f'pasted deal sheet {side}.txt', pasted.encode('utf-8')
    elif use_sample:
        name, data = SAMPLE_FILES[side], (SAMPLES / SAMPLE_FILES[side]).read_bytes()
    auth = None
    if name and mode.startswith('Live'):
        st.warning(f'The text of "{name}" will be sent to {live[0]} ({live[1]}). Uploaded '
                   'content is treated as untrusted data; responses are validated.')
        ckey = provider.consent_key(side, data, live[0], live[1])
        for old in [k for k in st.session_state if k.startswith(f'auth{side}_') and k != ckey]:
            del st.session_state[old]           # consent for another file/model is void
        ok = st.checkbox(f'I authorize sending "{name}" (SHA-256 '
                         f'{ckey.split("_")[1][:8]}...) to {live[0]} / {live[1]} for this '
                         'extraction only', key=ckey)
        auth = provider.authorization_for(data, live[0], live[1], analyst(), ok)
        if ok and auth is None:
            st.error('Enter your name in the sidebar first.')
    disabled = name is None or (mode.startswith('Live') and auth is None)
    if st.button(f'Read and Extract Deal Sheet {side}', key=f'extract{side}',
                 disabled=disabled, type='primary'):
        if mode.startswith('Live'):
            ex = provider.LiveLLMExtractor(*provider.configured_live(secrets=_secrets()))
        else:
            ex = provider.OfflineDeterministicExtractor()
        s.ingest(side, name, data, ex, auth)
        for old in [k for k in st.session_state if k.startswith(f'auth{side}_')]:
            del st.session_state[old]           # consent is consumed by this extraction
        st.rerun()
    rec = s.documents.get(side)
    if not rec:
        return
    m = rec['document_meta']
    st.caption(f'{m["name"]} | {m["file_type"].upper()} | {m["size"]:,} bytes | '
               f'{m["segments"]} text segments | {rec["provider"]}')
    for msg in m['messages']:
        st.warning(msg)
    if rec['error']:
        st.error(f'Extraction failed (nothing was substituted): {rec["error"]}')
    if rec['rejected']:
        st.error(f'{len(rec["rejected"])} proposed item(s) were REJECTED by validation and are '
                 'not used (never repaired). Review the reasons, then acknowledge.')
        with st.expander('Why They Were Rejected'):
            for r in rec['rejected']:
                st.markdown(f'- item {r.get("index")}: ' + '; '.join(r.get('reasons') or []))
        if s.rejected_ack.get(side):
            st.caption(f'Rejected items reviewed by {s.rejected_ack[side]}.')
        elif st.button(f'I have reviewed the rejected items of Deal Sheet {side}',
                       key=f'rejack{side}'):
            if analyst():
                s.acknowledge_rejected(side, analyst())
                st.rerun()
            else:
                st.error('Enter your name in the sidebar first.')
    if rec.get('omitted'):
        st.warning(f'The response never mentioned {len(rec["omitted"])} expected field(s); '
                   'they stay missing until you enter them: the extraction is INCOMPLETE.')
    un = rec.get('unrecognized') or []
    if un:
        n_num = s.uninterpreted(side)
        with st.expander(f'{len(un)} line(s) the parser did not interpret'
                         + (f' ({n_num} contain numbers)' if n_num else '')):
            _note('The offline parser understands only the supported layout. Anything it '
                  'could not interpret is listed here, never dropped silently. Terms stated '
                  'only on these lines are NOT in the analysis.')
            st.dataframe(pd.DataFrame(un), hide_index=True, width='stretch')


# ------------------------------------------------------------------ review (checkboxes)
def _key(side, rec, kind, i):
    return f'{kind}_{side}_{rec["document_meta"]["sha256"][:8]}_{i}'


def _on_confirm(s, side, i, key):
    p = s.documents[side]['provisions'][i]
    want = st.session_state[key]
    if not analyst():
        st.session_state['msg'] = 'Enter your name in the sidebar to confirm provisions.'
        st.session_state[key] = p['state'] in CONFIRMED_STATES
        return
    try:
        if want:
            mapping.confirm(p, analyst())
        else:
            mapping.revoke(p, analyst())
    except ExtractionSchemaError as e:
        st.session_state['msg'] = '; '.join(e.problems)
    st.session_state[key] = p['state'] in CONFIRMED_STATES


def _on_value(s, side, i, key):
    p = s.documents[side]['provisions'][i]
    text = st.session_state.get(key, '')
    if not text.strip():
        return
    if not analyst():
        st.session_state['msg'] = 'Enter your name in the sidebar to enter values.'
        return
    try:
        v = parse_shown(p['field'], p['unit'], text)
        (mapping.supply if p['state'] in NEEDS_VALUE or p['confirmation'] == 'flagged'
         else mapping.correct)(p, v, analyst())
        st.session_state['msg'] = ''
    except (ExtractionSchemaError, ValueError, deals.DealError) as e:
        st.session_state['msg'] = (f'{p["field"]}: not a valid value ({typed_unit(p["field"])}): '
                                   + '; '.join(getattr(e, 'problems', [str(e)])))


def review_side(s, side):
    rec = s.documents[side]
    pv = rec['provisions']
    rows = [(i, p) for i, p in enumerate(pv)
            if p['confirmation'] != 'superseded' and p['support'] == 'executable'
            or (p['scope'] == 'deal' and p['confirmation'] != 'superseded')]
    todo = [(i, p) for i, p in rows if p['state'] in NEEDS_VALUE and p['confirmation'] != 'superseded']
    dup_keys = {(d['facility'], d['field']) for d in mapping.duplicates(pv) if not d['agreed']}
    todo = [(i, p) for i, p in todo if (p['facility'], p['field']) not in dup_keys]
    st.markdown(f'#### Deal Sheet {side}: {len(rows)} provisions, '
                f'{sum(p["state"] in CONFIRMED_STATES for _, p in rows)} confirmed')
    if todo:
        st.markdown(f'**Needs your decision ({len(todo)})** - the document does not state '
                    'these clearly. Type the value to use (in the unit shown); nothing is '
                    'guessed or defaulted.')
        for i, p in todo:
            c = st.columns([3, 2, 4])
            c[0].markdown(f'**{p["facility"] or "(deal)"} / {p["field"]}**  \n'
                          f'<span class="ws-note">{STATE_TEXT[p["state"]]}'
                          + (f' - {p["ambiguity"]}' if p['ambiguity'] else '') + '</span>',
                          unsafe_allow_html=True)
            k = _key(side, rec, 'val', i)
            c[1].text_input(f'Value ({typed_unit(p["field"])})', key=k, on_change=_on_value,
                            args=(s, side, i, k), placeholder=typed_unit(p['field']))
            c[2].caption(f'{p["location"]}: "{(p["original_text"] or "(not stated)")[:90]}"')
    pending = [(i, p) for i, p in rows if p['state'] not in NEEDS_VALUE]
    with st.expander(f'Proposed values - tick to confirm ({len(pending)})', expanded=False):
        _note('Tick a box to confirm the value as shown, using the source line beside it. '
              'Only confirmed (or entered) values are applied to the financing structure.')
        for fid in sorted({p['facility'] or '' for _, p in pending}):
            st.markdown(f'**{fid or "General terms and identity"}**')
            for i, p in pending:
                if (p['facility'] or '') != fid:
                    continue
                k = _key(side, rec, 'conf', i)
                if k not in st.session_state:
                    st.session_state[k] = p['state'] in CONFIRMED_STATES
                st.checkbox(f'{p["field"].replace("_", " ")}: {show(p["field"], p["value"])}'
                            f'  [{STATE_TEXT[p["state"]]}]  - {p["location"]}',
                            key=k, on_change=_on_confirm, args=(s, side, i, k))
    c1, c2 = st.columns([2, 3])
    if c1.button(f'Confirm all clear values of Deal Sheet {side}', key=f'bulk{side}'):
        if analyst():
            n = mapping.confirm_unambiguous(pv, analyst())
            for k in [k for k in st.session_state if str(k).startswith(f'conf_{side}_')]:
                del st.session_state[k]
            st.toast(f'{n} provision(s) confirmed')
            st.rerun()
        else:
            st.error('Enter your name in the sidebar first.')
    with st.expander('Correct a Proposed Value'):
        opts = [(i, p) for i, p in rows if p['state'] not in NEEDS_VALUE]
        if opts:
            pick = st.selectbox('Provision', range(len(opts)), key=f'fixsel{side}',
                                format_func=lambda j: f'{opts[j][1]["facility"] or "(deal)"} / '
                                                      f'{opts[j][1]["field"]} '
                                                      f'({show(opts[j][1]["field"], opts[j][1]["value"])})')
            i, p = opts[pick]
            k = _key(side, rec, 'fix', i)
            st.text_input(f'New value ({typed_unit(p["field"])})', key=k, on_change=_on_value,
                          args=(s, side, i, k))


def duplicates_panel(s):
    any_ = False
    for side in ('A', 'B'):
        rec = s.documents.get(side)
        if not rec:
            continue
        pv = rec['provisions']
        for d in mapping.duplicates(pv):
            if d['agreed']:
                continue
            if not any_:
                st.subheader('Choose Between Conflicting Sources')
                _note('The document states the same provision more than once with different '
                      'values. Every source is listed; choose one explicitly. The others are '
                      'kept with their citation but never used.')
                any_ = True
            tag = f'{side}_{d["facility"]}_{d["field"]}'
            st.markdown(f'**Deal Sheet {side}: {d["facility"] or "(deal)"} / {d["field"]}**')
            labels = [f'{pv[i]["location"]}: "{(pv[i]["original_text"] or "")[:80]}" '
                      f'(proposed {show(d["field"], pv[i]["proposed_value"]) or "no value"})'
                      for i in d['indices']]
            j = st.radio('Which Source Applies?', range(len(labels)), key=f'dupr_{tag}',
                         format_func=lambda x: labels[x])
            chosen = pv[d['indices'][j]]
            val = None
            if chosen['value'] is None:
                val = st.text_input(f'Value to use ({typed_unit(d["field"])})',
                                    key=f'dupv_{tag}')
            if st.button('Use This Source', key=f'dupb_{tag}'):
                try:
                    if not analyst():
                        raise ExtractionSchemaError(['enter your name in the sidebar first'])
                    v = parse_shown(d['field'], chosen['unit'], val) if val else None
                    mapping.resolve(pv, d['field'], d['facility'], d['indices'][j], analyst(),
                                    value=v)
                    st.rerun()
                except (ExtractionSchemaError, ValueError, deals.DealError) as e:
                    st.error('; '.join(getattr(e, 'problems', [str(e)])))


def info_panel(s):
    info = [dict(deal=sd, facility=p['facility'], provision=p['field'].replace('_', ' '),
                 text=p['value'] if isinstance(p['value'], str) else p['original_text'],
                 source=mapping.source_ref(p))
            for sd in ('A', 'B') for p in mapping.live(s.documents.get(sd, {}).get('provisions', []))
            if p['support'] == 'information_only' and FIELDS[p['field']][0] != 'deal']
    if not info:
        return
    st.subheader('Provisions This Analysis Cannot Execute')
    st.error(NOT_EXECUTED_NOTE)
    with st.expander('What Does "Not Executed" Mean?'):
        st.markdown(
            'The accepted engine models payments, interest, fees, amortization, cash sweeps, '
            'refinancing and recoveries. It does **not** simulate financial covenants, '
            'equity cures, collateral rights, lender consent rights or revolver draw '
            'conditions. They are shown here so nothing is hidden, but they have no effect '
            'on any number. Every result, comparison, attribution, audit and export is '
            'labelled "executed financing provisions only", and differences in these '
            'provisions between the two deals are reported but never attributed.')
    st.dataframe(pd.DataFrame(info), width='stretch', hide_index=True)
    s.acknowledgements['unexecuted_provisions'] = st.checkbox(
        'I understand these provisions are not executed and that all results cover the '
        'executed financing terms only',
        value=s.acknowledgements.get('unexecuted_provisions', False), key='ack_info')


def apply_panel(s):
    st.subheader('Apply the Reviewed Terms')
    _note('Deterministic mapping: only confirmed or entered values are written to Deal A and '
          'Deal B; everything else stays missing and blocks execution. Applying again after '
          'any change replaces the deals from the documents and asks for the approvals again '
          '(forecast, timing, conventions).')
    stat = {sd: s.document_status(sd) for sd in ('A', 'B') if sd in s.documents}
    for sd, (code, text) in stat.items():
        icon = {'applied': '✔', 'unapplied': '○'}.get(code, '⚠')
        st.markdown(f'{icon} {text}')
    if 'A' in s.documents and 'B' in s.documents:
        st.markdown('**Same borrower and closing date?**')
        from ..extraction import mapping as mp
        chk = mp.compatibility(mp.live(s.documents['A']['provisions']),
                               mp.live(s.documents['B']['provisions']), s.forecast)
        st.dataframe(pd.DataFrame([dict(check=c['check'], ok='✔' if c['status'] == 'ok' else '⚠',
                                        detail=c['detail']) for c in chk]),
                     hide_index=True, width='stretch')
    if st.button('Apply Confirmed Terms to Deal A and Deal B', type='primary',
                 key='apply_docs'):
        try:
            s.apply_documents()
            st.session_state['ver'] = st.session_state.get('ver', 0) + 1
            st.rerun()
        except Exception as e:                      # DocumentError lists every problem
            st.error('Not applied:\n\n' + '\n'.join(f'- {x}' for x in getattr(e, 'problems',
                                                                               [str(e)])))
    for sd in ('A', 'B'):
        rep = s.documents.get(sd, {}).get('mapping_report')
        if rep:
            unm = [r for r in rep if not r['mapped']]
            st.caption(f'Deal {sd}: {sum(r["mapped"] for r in rep)} provisions applied; '
                       f'{len(unm)} not applied.')
            if unm:
                st.dataframe(pd.DataFrame([dict(facility=r['facility'], field=r['field'],
                                                reason=r['reason']) for r in unm]),
                             hide_index=True, width='stretch')
    if s.input_mode == 'document' and all(c == 'applied' for c, _ in stat.values()):
        st.success('Applied. Next: confirm the forecast (section 2), accept the timing terms '
                   'and conventions (section 3), then run.')


def render(s):
    st.header('Deal Documents')
    _note('Optional: upload two alternative deal sheets for the SAME borrower (text-readable '
          'PDF, Word, Excel or text). Scanned PDFs are not read (no OCR). Uploaded documents '
          'stay in this session and are never written to the repository. You confirm every '
          'term; nothing is applied until you press Apply.')
    if st.session_state.get('msg'):
        st.error(st.session_state['msg'])
    live = provider_panel()
    c1, c2 = st.columns(2)
    with c1:
        extract_panel(s, 'A', live)
    with c2:
        extract_panel(s, 'B', live)
    if not s.documents:
        st.info('No deal sheet read yet. Upload both sheets (or tick the synthetic samples) '
                'and press Read and Extract.')
        return
    if not analyst():
        st.warning('Enter your name in the sidebar: it is recorded with every confirmation.')
    for sd in ('A', 'B'):
        if sd in s.documents and not s.documents[sd]['error']:
            review_side(s, sd)
    duplicates_panel(s)
    info_panel(s)
    apply_panel(s)
