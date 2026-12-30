"""Presentation layer shared by every page (UI-PRO). Display only: no state, no calculation.

Pages use it in place of Streamlit (``from . import kit as st``). Anything not defined here is
Streamlit itself. What it changes:

* tables: readable column headings and number formats (money 2 decimals, percentages, multiples);
  the DATA behind a table is untouched, so results and downloads keep full precision;
* long explanations: collected in one collapsed "Notes" panel per section instead of blocks of
  text on the page (nothing is removed, disclosures stay one click away);
* charts: one quiet house style;
* code-like words (``payment_default``) shown as normal words in tables.
"""
import contextlib
import re
import threading

import altair as alt
import pandas as pd
import streamlit as _st

LONG = 95                       # characters; a longer explanation goes to the Notes panel
_ACR = {x.lower(): x for x in (
    'EBITDA CFADS FCF EAD LGD PD EL IRR NPV PIK NOL OID LTM EV AR JSON CSV ID USD ACT FYE SHA '
    'CV SOFR YOY MOIC').split()}
_ACR.update(usd='USD', pct='%', irr='IRR', ids='IDs', tl='Term Loan', cead='EAD',
            vs='vs', se='Std. Error', url='URL', p5='P5', p95='P95', q='Q',
            amort='Amortization', amortisation='Amortization', capitalised='Capitalized')
_SMALL = set('a an and as at but by for from in nor of on or over per the to vs via with'.split())
_HEAD = {
    'lender_ead': 'Lender EAD', 'pdf': 'PDF', 'fy': 'Fiscal Year', 'n': 'Paths',
    'cum': 'Cumulative', 'phi': 'Persistence', 'cfads': 'CFADS', 'default_type': 'Default Type',
    'conditional_ead': 'Average EAD', 'lgd_exposure_weighted': 'LGD', 'pd': 'Default Frequency',
    'expected_loss': 'Expected Loss', 'holds': 'Ties', 'opening': 'Opening ($m)',
    'capex': 'Capex', 'irr_defined': 'Paths with an IRR', 'no_single_irr': 'No Single IRR',
    'valued_at_horizon': 'Valued at Horizon', 'oat': 'Alone', 'one_at_a_time': 'Changed Alone',
    'shapley': 'Shapley Share', 'shapley_se': 'Std. Error', 'n_paths': 'Paths', 'gross_leverage': 'Gross Leverage',
    'amortization_paid': 'Amortization Paid', 'ev': 'EV',
}
_PCT = re.compile(r'(^|_)(pd|lgd|irr|frequency|probability|rate|share|spread|floor|margin|growth|'
                  r'hurdle|hazard|pct|percentile|recovery_rate)(_|$)|^pik$|^oid$|^upfront_fee$')
_CASH = re.compile(r'memo|accrued|claim|interest|fees|loss|flow|cash')
_TOKEN = re.compile(r'\b[a-z][a-z0-9]*(?:_[a-z0-9]+)+\b')
_MULT = re.compile(r'(leverage|coverage|multiple)')
_COUNT = re.compile(r'(^|_)(year|years|period|paths|count|counts|index|id|version|seed|rank|fy|'
                    r'denominator|events|month|months|changes|defaults)(_|$)')
_NAMES = ('remedy', 'metric', 'item', 'population', 'method', 'check', 'component')     # columns of short names
_CODE = re.compile(r'^[a-z][a-z0-9]*(_[a-z0-9]+)+$')


def title_case(text):
    """Headline capitalisation of a label. Codes, numbers and names already in capitals stay."""
    out, words = [], re.split(r'(\s+|(?<=\w)/(?=\w))', str(text))
    first = True
    for w in words:
        core = w.strip('()[],.:;"\'?!')
        if not core or not re.search(r'[A-Za-z]', w):
            out.append(w)
            continue
        low = core.lower()
        if low in _ACR and low not in ('a', 'b', 'tl', 'pct', 'se'):
            new = _ACR[low]
        elif any(c.isupper() for c in core[1:]) or any(c.isdigit() for c in core) or \
                '_' in core or '`' in core or '**' in core:
            new = core
        elif (low in _SMALL or (low == 'm' and core == 'm')) and not first \
                and not w.startswith('('):
            new = core
        else:
            new = '-'.join(p[:1].upper() + p[1:] if p else p for p in core.split('-'))
        out.append(w.replace(core, new, 1))
        first = w.endswith((':', '.'))
    return ''.join(out)


def label(name):
    """Readable heading for a field name (``interest_coverage`` -> ``Interest Coverage``)."""
    s = str(name)
    if s in _HEAD:
        return _HEAD[s]
    if '_' not in s and not s.islower():
        return title_case(s)
    parts = s.replace('/', ' / ').replace('_', ' ').split()
    return title_case(' '.join(w if w in _SMALL else _ACR.get(w, w) for w in parts))


_WORDS = {True: 'Yes', False: 'No', None: 'Not Set', 'interest/cash_spread': 'Cash Spread',
          'interest/rate_floor': 'Rate Floor', 'all': 'All', 'none': 'None',
          'amortization/pct_of_original_per_year': 'Amortization (% of Original per Year)',
          'maturity_year': 'Maturity Year', 'fees/oid_pct': 'OID (% of Principal)',
          'fees/origination_fee_pct': 'Upfront Fee (%)', 'opening_cash': 'Opening Cash',
          'sources_and_uses': 'Sources and Uses', 'lender_participation': 'Lender Share',
          'unresolved': 'Leave Out of Returns', 'book_value_at_horizon': 'Value at Amount Owed',
          'defaulted': 'Defaulted', 'ok': 'Passed', 'blocked': 'Blocked', 'revolver': 'Revolver',
          'base': 'Base', 'downside': 'Downside', 'severe': 'Severe', 'maturity': 'Maturity',
          'payment': 'Payment', 'performing': 'Performing', 'original': 'Original',
          'selected': 'Selected', 'edited': 'Edited', 'current': 'Current',
          'lower': 'Lower', 'higher': 'Higher', 'latest': 'Latest', 'not defaulted': 'Not Defaulted', 'legacy_none': 'None'}


def words(value):
    """A code-like value (``payment_default``) as words; anything else unchanged."""
    if isinstance(value, (bool, str, type(None))) and value in _WORDS:
        return _WORDS[value]
    if not isinstance(value, str):
        return value
    if _CODE.match(value):
        return label(value)
    text = _TOKEN.sub(lambda m: label(m.group(0)), value)
    if text[:1].islower() and not any(ch.isdigit() for ch in text.split(' ')[0]):
        first = text.split(' ')[0]                  # a sentence or name in a table cell
        text = _ACR.get(first, first[:1].upper() + first[1:]) + text[len(first):]
    return text


def sentence(text):
    """A ledger statement in reading form: codes as words, amounts to 2 decimals, short units."""
    text = _TOKEN.sub(lambda m: label(m.group(0)), str(text))
    text = re.sub(r'\d+\.\d{4}(?!\d)', lambda m: f'{float(m.group(0)):,.2f}', text)
    text = re.sub(r'\(([\d,.]+) USD m\)', r'($\1m)', text)
    return text.replace(' (USD m, from dated events)', ' ($m)').replace('USD m', '$m')


def option(value):
    """Display text of a select-box or radio option (the selected VALUE is never changed)."""
    return str(words(value))


def formatter(name, values, whole=False):
    """How a numeric column is shown, from its name and size: counts, multiples (7.01x),
    percentages (9.4%) or money (1,234.56). Small figures keep enough digits to be read."""
    s = str(name).lower().replace(' ', '_')
    v = [abs(float(x)) for x in values if abs(float(x)) != float('inf')]
    top = max(v, default=0.0)
    if whole or _COUNT.search(s) and all(x.is_integer() for x in v):
        return '{:.0f}' if 'year' in s or s in ('fy', 'seed') else '{:,.0f}'
    if _MULT.search(s) and 'rate' not in s:
        return '{:,.2f}x'
    if _PCT.search(s) and top <= 1.5 and 'usd' not in s and \
            (not _CASH.search(s) or '_rate' in s):
        return '{:.2%}' if top < 0.2 else '{:.1%}'
    if '($m)' not in s and '(%)' not in s and 0 < top < 0.05:
        if top < 1e-9:                                # rounding noise of a tie-out
            return '{:,.2f}'
        return '{:,.4f}' if top >= 1e-4 else '{:.1e}'
    return '{:,.2f}'


def _number(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool) or hasattr(x, 'dtype')


def table(df, column_config=None, at=None, **kw):
    """st.dataframe with readable headings, number formats and words. The DATA is unchanged
    (a pandas Styler sets the displayed text), so sorting and downloads use the exact values."""
    at = at or _st
    kw.setdefault('width', 'stretch')
    kw.setdefault('placeholder', '–')
    if not isinstance(df, pd.DataFrame):
        return at.dataframe(df, column_config=column_config, **kw)
    cfg, show = dict(column_config or {}), {}
    if df.index.name and not kw.get('hide_index'):
        cfg.setdefault('_index', label(df.index.name))
    for pos, c in enumerate(df.columns):
        if c in cfg:
            if isinstance(cfg[c], str):
                pass
            else:
                continue
        have = [x for x in df[c] if not (x is None or isinstance(x, float) and x != x)]
        if len(df) and not have:
            cfg[c] = None                       # an empty column says nothing: hidden
            continue
        cfg.setdefault(c, label(c))
        if have and all(_number(x) for x in have):
            show[c] = formatter(c, have, pd.api.types.is_integer_dtype(df[c]))
        elif any(isinstance(x, str) for x in have):
            say = title_case if str(c).lower() in _NAMES else str
            show[c] = lambda x, say=say: say(words(x)) if isinstance(x, str) else str(x)
    if df.columns.is_unique and df.index.is_unique and df.size <= 60000 and show:
        df = df.style.format(show, na_rep='–')
    return at.dataframe(df, column_config=cfg, **kw)


dataframe = table

# ------------------------------------------------------------------ notes
class _Page(threading.local):
    """Per script run (each Streamlit session runs in its own thread)."""
    box, depth = None, 0


_page = _Page()


def begin():
    """Start of a page run or of a tab: the next long explanation opens a new Notes panel."""
    _page.box, _page.depth = None, 0


def _plain(text):
    return re.sub(r'<[^>]+>|[*`]', '', str(text))


def _explain(text, write):
    if len(_plain(text)) <= LONG or _page.depth:
        return write(_st)
    if _page.box is None:
        _page.box = _st.expander('Notes', icon=':material/info:')
    return write(_page.box)


def caption(text, **kw):
    return _explain(text, lambda at: at.caption(text, **kw))


def note(text):
    return _explain(text, lambda at: at.markdown(f'<div class="ws-note">{text}</div>',
                                                 unsafe_allow_html=True))


_LEAD = re.compile(r'^(\*\*[^*]{2,90}\*\*)(?:\s+-\s+|\s*:\s+|\s+)(.{60,})$', re.S)


def markdown(text, **kw):
    """st.markdown; "**Heading** long explanation" keeps the heading and notes the explanation."""
    m = _LEAD.match(str(text)) if not kw.get('unsafe_allow_html') else None
    if m and not m.group(1).endswith(':**') and '**' not in m.group(2) and not re.search(r'\d', m.group(2)):
        _st.markdown(m.group(1))
        return caption(m.group(2)[:1].upper() + m.group(2)[1:])
    return _st.markdown(text, **kw)


def disclosure(text, short='Synthetic data. Model estimates, not ratings or forecasts.'):
    """A mandatory disclosure: one visible line, the full wording one click away. ``short=None``
    where the page already shows that line (a tab inside the page)."""
    if short is None:
        with _st.expander('Scope of This Tab', icon=':material/info:'):
            _st.warning(text)
        return
    _st.markdown(f'<div class="ws-disclosure">{short}</div>', unsafe_allow_html=True)
    with _st.expander('About These Results', icon=':material/gavel:'):
        _st.warning(text)


# ------------------------------------------------------------------ structure
def header(text, **kw):
    begin()
    return _st.header(title_case(text), **kw)


def subheader(text, **kw):
    if not _page.depth:
        _page.box = None
    return _st.subheader(title_case(text), **kw)


@contextlib.contextmanager
def expander(text, **kw):
    """st.expander; explanations inside it are shown directly (it is already collapsed)."""
    with _st.expander(title_case(text) if len(text) < 80 else text, **kw) as box:
        _page.depth += 1
        try:
            yield box
        finally:
            _page.depth -= 1


def kpis(items):
    """A row of headline figures: (label, value[, delta[, help]])."""
    cols = _st.columns(len(items))
    for c, it in zip(cols, items):
        lab, val, delta, help_ = (tuple(it) + (None, None))[:4]
        c.metric(lab, val, delta, help=help_, delta_color='off')


# ------------------------------------------------------------------ charts
ACCENT, SECOND, GREY = '#4f9dff', '#8b7cf6', '#6b7694'


def style(chart):
    """House style of every chart."""
    return chart.configure(background='transparent').configure_view(strokeWidth=0).configure_axis(
        grid=True, gridColor='#1f2638', domainColor='#38425f', tickColor='#38425f',
        labelColor='#a3adc7', titleColor='#a3adc7', titleFontWeight='normal', labelFontSize=11,
        titleFontSize=11, titlePadding=8).configure_axisX(grid=False).configure_title(
        anchor='start', fontSize=13, fontWeight=600, color='#e9ecf5', offset=10).configure_legend(
        labelColor='#c9d0ee', titleColor='#a3adc7', titleFontWeight='normal', orient='top',
        title=None, labelFontSize=11).configure_range(
        category=[ACCENT, SECOND, '#4cd3a0', '#f2b84b', '#ff6b7a', GREY]).configure_bar(
        color=ACCENT).configure_line(strokeWidth=2.2, color=ACCENT).configure_area(
        color=ACCENT).configure_point(size=42, filled=True)


def altair_chart(chart, at=None, **kw):
    if getattr(chart, 'config', alt.Undefined) is alt.Undefined:
        chart = style(chart)
    kw.setdefault('theme', None)
    return (at or _st).altair_chart(chart, **kw)


def data_editor(df, column_config=None, at=None, **kw):
    """st.data_editor with readable headings (the column KEYS, and so the edits, are unchanged)."""
    cfg = dict(column_config or {})
    for c in getattr(df, 'columns', ()):
        if c not in cfg:
            cfg[c] = label(c)
        elif isinstance(cfg[c], dict) and cfg[c].get('label') in (None, c):
            cfg[c] = dict(cfg[c], label=label(c))
    kw.setdefault('placeholder', '–')
    return (at or _st).data_editor(df, column_config=cfg, **kw)


def usd(x, digits=2):
    """USD millions as text: -0.03 -> -$0.03m."""
    return 'n/a' if x is None else f'{"-" if x < 0 else ""}${abs(x):,.{digits}f}m'


def num(label_):
    """Input format for a figure from its label: money and percent 2 decimals, a rate 4."""
    return '%.4f' if 'decimal' in label_.lower() else '%.2f'


def __getattr__(name):
    return getattr(_st, name)
