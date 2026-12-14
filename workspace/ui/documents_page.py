"""Deal documents: upload, labelled extraction, side-by-side review, confirmation, mapping.
Display and input only; extraction and mapping live in workspace.extraction."""
from pathlib import Path

import pandas as pd
import streamlit as st

from ..extraction import mapping, provider
from ..extraction.schema import CONFIRMED_STATES, FIELDS, NOT_EXECUTED_NOTE, ExtractionSchemaError

SAMPLES = Path(__file__).resolve().parents[2] / 'examples' / 'deal_sheets'
SAMPLE_FILES = {'A': 'deal_sheet_A.pdf', 'B': 'deal_sheet_B.docx'}


def _note(text):
    st.markdown(f'<div class="ws-note">{text}</div>', unsafe_allow_html=True)


def _secrets():
    try:
        return {k: st.secrets[k] for k in st.secrets}     # local, git-ignored secrets file
    except Exception:                                    # no secrets file
        return {}


def provider_panel():
    live = provider.configured_live(secrets=_secrets())
    st.markdown('**Extraction modes**')
    rows = [dict(mode='Offline deterministic extraction', what='Rule-based parser of the '
                 'supported synthetic deal-sheet layout. Reads the uploaded text. NOT AI.',
                 available='yes'),
            dict(mode='Live AI extraction', what='Sends the document text to the configured '
                 'LLM provider after your explicit authorization, then validates every item.',
                 available=(f'configured: {live[0]} / {live[1]}' if live else
                            'not configured (no credentials)')),
            dict(mode='Manual entry', what='Financing structure page.', available='yes'),
            dict(mode='Synthetic example', what='Preloaded demonstration inputs (labelled).',
                 available='yes')]
    st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
    if not live:
        with st.expander('How to configure live AI extraction (optional)'):
            st.markdown(
                'Set environment variables before launching (or put the same keys in the '
                'git-ignored `.streamlit/secrets.toml`):\n\n'
                '```\nexport WORKSPACE_LLM_PROVIDER=anthropic\n'
                'export WORKSPACE_LLM_MODEL=<model id>\nexport ANTHROPIC_API_KEY=<key>\n```\n'
                'The key is never displayed, logged or exported. Each call needs your explicit '
                'authorization naming the document and provider; nothing is sent '
                'automatically. Live extraction was NOT tested with a real provider in this '
                'release (no credentials available); automated tests use a labelled mock.')
    return live


def extract_panel(s, side, live):
    st.markdown(f'**Deal Sheet {side}** ({"baseline" if side == "A" else "alternative"})')
    up = st.file_uploader(f'Upload Deal Sheet {side}', type=['pdf', 'docx', 'xlsx', 'txt'],
                          key=f'docup{side}')
    pasted = st.text_area(f'...or paste deal-sheet text for {side}', key=f'paste{side}',
                          height=90)
    use_sample = st.checkbox(f'Use the synthetic sample ({SAMPLE_FILES[side]})',
                             key=f'sample{side}')
    modes = ['Offline deterministic extraction (not AI)'] + \
        ([f'Live AI extraction ({live[0]} / {live[1]})'] if live else [])
    mode = st.radio('Extraction mode', modes, key=f'mode{side}', horizontal=True)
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
        who = st.text_input('Authorized by (your name)', key=f'authby{side}')
        ok = st.checkbox(f'I authorize sending "{name}" to {live[0]} / {live[1]} for this '
                         'extraction', key=f'auth{side}')
        if ok and who.strip():
            import hashlib
            auth = provider.Authorization(live[0], live[1], hashlib.sha256(data).hexdigest(),
                                          who.strip(), True)
    disabled = name is None or (mode.startswith('Live') and auth is None)
    if st.button(f'Read and extract Deal Sheet {side}', key=f'extract{side}', disabled=disabled):
        if mode.startswith('Live'):
            ex = provider.LiveLLMExtractor(*provider.configured_live(secrets=_secrets()))
        else:
            ex = provider.OfflineDeterministicExtractor()
        s.ingest(side, name, data, ex, auth)
        st.rerun()
    rec = s.documents.get(side)
    if rec:
        m = rec['document_meta']
        st.caption(f'{m["name"]} | {m["file_type"].upper()} | {m["size"]:,} bytes | sha256 '
                   f'{m["sha256"][:12]} | {m["segments"]} text segments | read status: '
                   f'{m["status"]} | method: {rec["provider"]}')
        for msg in m['messages']:
            st.warning(msg)
        if rec['error']:
            st.error(f'Extraction failed (nothing substituted): {rec["error"]}')
        if rec['rejected']:
            st.error(f'{len(rec["rejected"])} proposed item(s) REJECTED by schema/source '
                     'validation (not used):')
            st.json(rec['rejected'])


def _src(p):
    if p is None:
        return ''
    return f'{p["location"]}: "{(p["original_text"] or "")[:70]}"' if p['location'] else ''


def reconciliation(s):
    pa = s.documents.get('A', {}).get('provisions', [])
    pb = s.documents.get('B', {}).get('provisions', [])
    keys = []
    for p in pa + pb:
        k = (p['facility'] or '(deal)', p['field'])
        if k not in keys:
            keys.append(k)
    idx = {('A', (p['facility'] or '(deal)', p['field'])): i for i, p in enumerate(pa)}
    idx.update({('B', (p['facility'] or '(deal)', p['field'])): i for i, p in enumerate(pb)})
    rows = []
    for k in keys:
        a = pa[idx[('A', k)]] if ('A', k) in idx else None
        b = pb[idx[('B', k)]] if ('B', k) in idx else None
        rows.append({'facility': k[0], 'field': k[1], 'unit': FIELDS[k[1]][1],
                     'support': FIELDS[k[1]][2],
                     'A value': None if a is None else repr(a['value']),
                     'A state': None if a is None else a['state'],
                     'A source': _src(a),
                     'B value': None if b is None else repr(b['value']),
                     'B state': None if b is None else b['state'], 'B source': _src(b),
                     'differs': (a is not None and b is not None and a['value'] != b['value'])})
    return rows, keys, idx


def _parse(unit, text):
    t = text.strip()
    if unit == 'bool':
        return {'true': True, 'yes': True, 'false': False, 'no': False}.get(t.lower(), t)
    if unit in ('years', 'months', 'days', 'rank'):
        return int(t)
    if unit in ('decimal', 'USD m'):
        return float(t)
    return t


def review_panel(s):
    rows, keys, idx = reconciliation(s)
    if not rows:
        return
    st.subheader('Side-by-side reconciliation of proposed provisions')
    _note('Values are PROPOSALS until confirmed. States: extracted, explicitly_absent, '
          'not_found, ambiguous, conflicting, unsupported, analyst_supplied, analyst_confirmed. '
          'Missing is not zero. Decimals: 0.045 = 4.5%.')
    only_diff = st.checkbox('Show only provisions that differ between A and B', key='onlydiff')
    df = pd.DataFrame(rows)
    st.dataframe(df[df['differs']] if only_diff else df, width='stretch', hide_index=True,
                 height=380)
    st.markdown('**Review a provision**')
    c = st.columns([1, 3, 2, 2, 2])
    side = c[0].selectbox('Deal', ['A', 'B'], key='rv_side')
    choices = [k for k in keys if (side, k) in idx]
    key = c[1].selectbox('Provision', choices, format_func=lambda k: f'{k[0]} / {k[1]}',
                         key='rv_key')
    action = c[2].selectbox('Action', ['confirm as shown', 'correct value', 'supply value',
                                       'flag ambiguity'], key='rv_action')
    value = c[3].text_input('Value (decimal / number / text)', key='rv_value')
    analyst = c[4].text_input('Analyst', key='rv_analyst')
    p = s.documents[side]['provisions'][idx[(side, key)]] if key else None
    if p:
        st.caption(f'Source: {p["document_name"]} {p["location"] or "(not found)"}; original '
                   f'text: "{p["original_text"] or ""}"; proposed {p["proposed_value"]!r} '
                   f'[{p["unit"]}]; state {p["state"]}; method {p["method"]}'
                   + (f'; ambiguity: {p["ambiguity"]}' if p['ambiguity'] else ''))
    if st.button('Record review action', key='rv_go') and p:
        try:
            if action == 'confirm as shown':
                mapping.confirm(p, analyst)
            elif action == 'flag ambiguity':
                mapping.flag(p, analyst, value or 'flagged by analyst')
            else:
                v = _parse(p['unit'], value)
                (mapping.correct if action == 'correct value' else mapping.supply)(p, v, analyst)
            st.rerun()
        except (ExtractionSchemaError, ValueError) as e:
            st.error('; '.join(getattr(e, 'problems', [str(e)])))
    b = st.columns(3)
    who = b[0].text_input('Analyst for bulk confirmation', key='bulk_who')
    for col, sd in ((b[1], 'A'), (b[2], 'B')):
        if sd in s.documents and col.button(f'Confirm all unambiguous extracted executable '
                                            f'values of Deal Sheet {sd}', key=f'bulk{sd}'):
            try:
                n = mapping.confirm_unambiguous(s.documents[sd]['provisions'], who)
                st.toast(f'{n} provisions confirmed for {sd}')
                st.rerun()
            except ExtractionSchemaError as e:
                st.error('; '.join(e.problems))


def info_panel(s):
    info = [dict(deal=sd, **{k: p[k] for k in ('facility', 'field', 'value', 'state', 'location',
                                               'original_text')})
            for sd in ('A', 'B') for p in s.documents.get(sd, {}).get('provisions', [])
            if p['support'] == 'information_only' and FIELDS[p['field']][0] != 'deal']
    if not info:
        return
    st.subheader('Provisions represented for information only - NOT EXECUTED')
    st.error(NOT_EXECUTED_NOTE)
    st.dataframe(pd.DataFrame(info), width='stretch', hide_index=True)
    s.acknowledgements['unexecuted_provisions'] = st.checkbox(
        'I acknowledge that these provisions are not executed and that results cover the '
        'executed financing terms only (results will be labelled)',
        value=s.acknowledgements.get('unexecuted_provisions', False), key='ack_info')


def render(s):
    st.header('Deal documents')
    _note('Upload two alternative deal sheets for the same borrower. Text-readable PDF, DOCX, '
          'XLSX or pasted text. Scanned PDFs are not OCR-processed (disclosed). Uploaded '
          'documents stay in this session only and are never written to the repository.')
    live = provider_panel()
    c1, c2 = st.columns(2)
    with c1:
        extract_panel(s, 'A', live)
    with c2:
        extract_panel(s, 'B', live)
    if not s.documents:
        return
    review_panel(s)
    info_panel(s)
    if 'A' in s.documents and 'B' in s.documents:
        st.subheader('Same borrower and closing date?')
        st.dataframe(pd.DataFrame(mapping.compatibility(s.documents['A']['provisions'],
                                                        s.documents['B']['provisions'],
                                                        s.forecast)), hide_index=True,
                     width='stretch')
    st.subheader('Map confirmed terms to the financing structures')
    _note('Deterministic mapping: only analyst_confirmed / analyst_supplied executable '
          'provisions are written to Deal A / Deal B; everything else stays missing and '
          'blocks execution. Execution conventions must then be accepted explicitly on the '
          'Financing structure page.')
    if st.button('Apply confirmed terms to Deal A and Deal B', type='primary', key='apply_docs'):
        s.apply_documents()
        st.session_state['ver'] = st.session_state.get('ver', 0) + 1
        st.rerun()
    for sd in ('A', 'B'):
        rep = s.documents.get(sd, {}).get('mapping_report')
        if rep:
            unm = [r for r in rep if not r['mapped']]
            st.caption(f'Deal {sd}: {sum(r["mapped"] for r in rep)} provisions mapped; '
                       f'{len(unm)} not mapped (need confirmation or a value).')
            if unm:
                st.dataframe(pd.DataFrame(unm), hide_index=True, width='stretch')
    conf = {sd: sum(p['state'] in CONFIRMED_STATES for p in s.documents.get(sd, {})
                    .get('provisions', [])) for sd in ('A', 'B')}
    st.caption(f'Confirmed provisions: A {conf["A"]}, B {conf["B"]}.')
