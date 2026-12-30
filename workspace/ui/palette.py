"""Colours and stylesheet text of the dark theme. No Streamlit import (testable anywhere)."""

PALETTE = dict(bg='#0b0d12', panel='#131722', panel2='#1a2030', line='#2a3248',
               text='#e9ecf5', muted='#a3adc7', purple='#8b7cf6', blue='#4f9dff',
               ok='#4cd3a0', warn='#f2b84b', bad='#ff6b7a')

CSS = """
<style>
.block-container {padding-top: 2.2rem !important; padding-bottom: 3rem; max-width: 1320px;}
[data-testid="stHeader"] {background: transparent; height: 2rem;}
h1 {font-size: 1.6rem !important; font-weight: 650 !important; letter-spacing: .01em;}
h2 {font-size: 1.35rem !important; font-weight: 650 !important; margin-top: .4rem !important;}
h3 {font-size: 1.05rem !important; font-weight: 600 !important; color: #ffffff;
    margin-top: 1.1rem !important; padding-bottom: .3rem !important;
    border-bottom: 1px solid #2a3248;}
[data-testid="stMetricValue"] {font-size: 1.35rem; font-variant-numeric: tabular-nums;
    color: #ffffff;}
[data-testid="stMetricLabel"] {color: #a3adc7;}
[data-testid="stMetric"] {background: #131722; border-color: #2a3248 !important;
    border-radius: 10px; padding: .7rem .9rem;}
[data-testid="stExpander"] details {border-color: #2a3248; border-radius: 8px;}
[data-testid="stExpander"] summary {font-size: .84rem; color: #c9d0ee; min-height: 0;}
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
.ws-header {display: flex; flex-wrap: wrap; gap: .5rem 1.5rem; align-items: center;
    border: 1px solid #2a3248; background: #131722; border-radius: 10px;
    padding: .6rem 1rem; margin-bottom: .6rem;}
.ws-item span {display: block; font-size: .7rem; color: #a3adc7;}
.ws-item b {font-size: .84rem; font-weight: 600; color: #ffffff;}
.ws-tags {margin-left: auto; display: flex; gap: .4rem;}
.ws-tag {display: inline-block; padding: .12rem .6rem; border: 1px solid #38425f;
    color: #c9d0ee; font-size: .74rem; border-radius: 12px; white-space: nowrap;}
.ws-tag.ok {border-color: #1f6f57; background: #0f2a22; color: #c8f5e4;}
.ws-tag.warn {border-color: #7a5a1c; background: #2a2210; color: #ffe3a3;}
.ws-disclosure {color: #a3adc7; font-size: .8rem; margin: -.2rem 0 .1rem 0;}
.ws-stale {border-left: 4px solid #f2b84b; background: #2a2210; padding: .55rem .9rem;
    color: #ffe3a3; border-radius: 6px;}
.ws-note {color: #a3adc7; font-size: .8rem;}
.ws-steps {display: flex; gap: .3rem; margin: 0 0 .7rem 0;}
.ws-step {flex: 1 1 auto; border-top: 3px solid #2a3248; padding: .35rem .1rem 0 .1rem;
    font-size: .74rem; color: #a3adc7; white-space: nowrap;}
.ws-step .n {font-weight: 700; margin-right: .3rem;}
.ws-step.done {border-top-color: #4cd3a0;} .ws-step.attention {border-top-color: #f2b84b;}
.ws-step.active {border-top-color: #8b7cf6; color: #ffffff; font-weight: 600;}
.ws-step.done .m {color: #4cd3a0;} .ws-step.attention .m {color: #f2b84b;}
.ws-step.todo .m {color: #a3adc7;}
.ws-phase {font-size: .68rem; color: #7f8bb0; margin-bottom: .1rem;}
.ws-hero {border: 1px solid #2a3248; border-radius: 14px; padding: 1.4rem 1.6rem;
    background: linear-gradient(120deg, #1b2140, #131722 60%); margin-bottom: 1rem;}
.ws-hero h1 {font-size: 1.9rem !important; margin: 0 0 .35rem 0; color: #ffffff;}
.ws-hero p {color: #c9d0ee; margin: 0; max-width: 62rem; line-height: 1.5;}
.ws-first {border-left: 3px solid #4f9dff; padding: .45rem .8rem; background: #131722;
    border-radius: 6px; margin: .2rem 0 .9rem 0; color: #c9d0ee;}
.ws-banner-ok {border: 1px solid #1f6f57; border-left: 4px solid #4cd3a0; background: #0f2a22;
    border-radius: 8px; padding: .6rem .9rem; color: #c8f5e4; margin-bottom: .6rem;}
.ws-banner-warn {border: 1px solid #7a5a1c; border-left: 4px solid #f2b84b; background: #2a2210;
    border-radius: 8px; padding: .6rem .9rem; color: #ffe3a3; margin-bottom: .6rem;}
.ws-banner-bad {border: 1px solid #7a2f3a; border-left: 4px solid #ff6b7a; background: #2b1219;
    border-radius: 8px; padding: .6rem .9rem; color: #ffd0d6; margin-bottom: .6rem;}
.ws-ready {border: 1px solid #2a3248; border-radius: 8px; padding: .5rem .8rem;
    background: #131722; margin-bottom: .5rem;}
.ws-ready.go {border-left: 4px solid #4cd3a0;} .ws-ready.stop {border-left: 4px solid #f2b84b;}
.ws-card-title {font-size: 1.02rem; font-weight: 650; color: #ffffff; margin-bottom: .1rem;}
</style>
"""

PHASE = {1: 'Inputs', 2: 'Inputs', 3: 'Inputs', 4: 'Inputs', 5: 'Run', 6: 'Outputs',
         7: 'Outputs', 8: 'Outputs', 9: 'Outputs'}
