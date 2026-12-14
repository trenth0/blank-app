"""Visual layer only: dark institutional theme (purple / blue accents), step indicator and
small HTML helpers. No state, no calculation. The same palette is set in
.streamlit/config.toml so the base theme does not depend on this stylesheet."""
import html

import streamlit as st

from .palette import CSS, PALETTE, PHASE  # noqa: F401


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
