"""Visual layer only: dark institutional theme (purple / blue accents), step indicator and
small HTML helpers. No state, no calculation. The same palette is set in
.streamlit/config.toml so the base theme does not depend on this stylesheet."""
import html

import streamlit as st

PALETTE = dict(bg='#0b0d12', panel='#131722', panel2='#1a2030', line='#2a3248',
               text='#e9ecf5', muted='#a3adc7', purple='#8b7cf6', blue='#4f9dff',
               ok='#4cd3a0', warn='#f2b84b', bad='#ff6b7a')

CSS = """
<style>
.block-container {padding-top: 1.1rem !important; padding-bottom: 2rem; max-width: 1560px;}
h1 {font-size: 1.5rem !important; font-weight: 650 !important; letter-spacing: .01em;}
h2 {font-size: 1.2rem !important; font-weight: 650 !important; padding-bottom: .25rem;
    border-bottom: 1px solid #2a3248; margin-top: .6rem !important;}
h3 {font-size: 1.02rem !important; font-weight: 600 !important; color: #c9d0ee;}
[data-testid="stMetricValue"] {font-size: 1.35rem; font-variant-numeric: tabular-nums;
    color: #ffffff;}
[data-testid="stMetricLabel"] {color: #a3adc7;}
[data-testid="stDataFrame"] {font-variant-numeric: tabular-nums;}
[data-testid="stSidebar"] {background: #0f1320; border-right: 1px solid #2a3248;}
[data-testid="stSidebar"] [role="radiogroup"] label {padding: .28rem .5rem; border-radius: 6px;}
[data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {
    background: linear-gradient(90deg, #3b2f8f, #1f4a8f); }
div[data-testid="stVerticalBlockBorderWrapper"] {border-color: #2a3248 !important;
    background: #131722; border-radius: 10px;}
.stButton > button[kind="primary"], .stDownloadButton > button[kind="primary"] {
    background: linear-gradient(90deg, #6d5bf0, #3f86f5); border: 0; color: #fff;
    font-weight: 600;}
.ws-header {border: 1px solid #2a3248; background: #131722; border-left: 3px solid #8b7cf6;
    padding: .5rem .9rem; font-size: .82rem; line-height: 1.55; margin-bottom: .5rem;
    border-radius: 6px; color: #c9d0ee;}
.ws-header b {color: #ffffff;}
.ws-tag {display: inline-block; padding: 0 .45rem; border: 1px solid #4f9dff; color: #9ccaff;
    font-size: .72rem; margin-left: .35rem; border-radius: 10px;}
.ws-stale {border-left: 4px solid #f2b84b; background: #2a2210; padding: .55rem .9rem;
    color: #ffe3a3; border-radius: 6px;}
.ws-note {color: #a3adc7; font-size: .8rem;}
.ws-steps {display: flex; gap: .35rem; flex-wrap: wrap; align-items: stretch;
    margin: .2rem 0 .8rem 0;}
.ws-step {flex: 1 1 0; min-width: 118px; border: 1px solid #2a3248; background: #131722;
    border-radius: 8px; padding: .35rem .55rem; font-size: .76rem; color: #a3adc7;
    line-height: 1.25;}
.ws-step .n {font-weight: 700; color: #ffffff;}
.ws-step.active {border-color: #8b7cf6; background: linear-gradient(135deg, #2a2468, #173a6e);
    color: #ffffff; box-shadow: 0 0 0 1px #8b7cf6;}
.ws-step.done .m {color: #4cd3a0;} .ws-step.attention .m {color: #f2b84b;}
.ws-step.todo .m {color: #a3adc7;}
.ws-phase {font-size: .68rem; text-transform: uppercase; letter-spacing: .09em;
    color: #7f8bb0; margin-bottom: .1rem;}
.ws-hero {border: 1px solid #2a3248; border-radius: 14px; padding: 1.4rem 1.6rem;
    background: radial-gradient(1200px 300px at 0% 0%, #2a2468 0%, #131722 55%),
                linear-gradient(135deg, #131722, #0f2347); margin-bottom: 1rem;}
.ws-hero h1 {font-size: 1.9rem !important; margin: 0 0 .35rem 0; color: #ffffff;}
.ws-hero p {color: #c9d0ee; margin: 0; max-width: 62rem; line-height: 1.5;}
.ws-first {border-left: 3px solid #4f9dff; padding: .45rem .8rem; background: #131722;
    border-radius: 6px; margin: .2rem 0 .9rem 0; color: #c9d0ee;}
.ws-banner-ok {border: 1px solid #1f6f57; border-left: 4px solid #4cd3a0; background: #0f2a22;
    border-radius: 8px; padding: .6rem .9rem; color: #c8f5e4; margin-bottom: .6rem;}
.ws-banner-bad {border: 1px solid #7a2f3a; border-left: 4px solid #ff6b7a; background: #2b1219;
    border-radius: 8px; padding: .6rem .9rem; color: #ffd0d6; margin-bottom: .6rem;}
.ws-ready {border: 1px solid #2a3248; border-radius: 8px; padding: .5rem .8rem;
    background: #131722; margin-bottom: .5rem;}
.ws-ready.go {border-left: 4px solid #4cd3a0;} .ws-ready.stop {border-left: 4px solid #f2b84b;}
.ws-card-title {font-size: 1.02rem; font-weight: 650; color: #ffffff; margin-bottom: .1rem;}
</style>
"""

PHASE = {1: 'Inputs', 2: 'Inputs', 3: 'Inputs', 4: 'Run', 5: 'Outputs', 6: 'Outputs',
         7: 'Outputs', 8: 'Outputs'}


def inject():
    st.markdown(CSS, unsafe_allow_html=True)


def stepper(steps, active):
    """Top step indicator: one chip per section (number, short title, completion mark); the
    active section is highlighted. Display only; navigation is the sidebar and the
    Back / Next buttons."""
    chips = []
    for i, stp in enumerate(steps, start=1):
        title = html.escape(stp['page'].split('. ', 1)[1])
        cls = f'ws-step {stp["state"]}' + (' active' if stp['page'] == active else '')
        chips.append(f'<div class="{cls}"><div class="ws-phase">{PHASE[i]}</div>'
                     f'<span class="m">{stp["mark"]}</span> <span class="n">{i}</span> '
                     f'{title}</div>')
    st.markdown('<div class="ws-steps">' + ''.join(chips) + '</div>', unsafe_allow_html=True)
