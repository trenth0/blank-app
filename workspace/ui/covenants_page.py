"""Step 4 - Covenants: structured, observational covenant packages for Deal A and Deal B.

The page only edits the workspace's covenant drafts (`workspace.covenants`) and shows the
backend's own validation. No covenant calculation happens here."""
import json

import pandas as pd

from .. import cov_engine
from .. import covenants as cv
from .. import fmt, progress
from .. import forecast as fc
from . import kit as st

TERM_ITEMS = ('ebitda', 'interest_paid', 'interest_due', 'commitment_fee_paid',
              'commitment_fee_due', 'scheduled_principal_due', 'scheduled_principal_paid',
              'maturity_principal_due', 'maturity_principal_paid', 'taxes_paid', 'funded_debt',
              'cash')
TRIGGER_TEXT = {'on_failed_test': 'a failed test', 'on_grace_expiry': 'grace expiry',
                'on_eod_determination': 'a contractual event-of-default determination'}


def _ver():
    return st.session_state.get('ver', 0)


def key(*parts):
    return '_'.join(str(p) for p in parts) + f'_{_ver()}'


note = st.note


def _opt(label, options, current, k, fmt_=None, help_=None):
    """Select box with an explicit 'not stated' state: a blank is never a value."""
    opts = [None] + list(options)
    idx = opts.index(current) if current in opts else 0
    return st.selectbox(label, opts, index=idx, key=k, help=help_,
                        format_func=(lambda x: 'not stated' if x is None else
                                     (fmt_(x) if fmt_ else str(x))))


def _num_in(label, current, k, lo=None, hi=None, step=None, integer=False, help_=None):
    kw = dict(value=current, key=k, help=help_, step=step or (1 if integer else None))
    if lo is not None:
        kw['min_value'] = lo
    if hi is not None:
        kw['max_value'] = hi
    if integer and current is not None:
        kw['value'] = int(current)
    return st.number_input(label, **kw)


def _revolvers(s, side):
    return [f['id'] for f in s.deal(side).get('facilities', []) if f.get('type') == 'revolver']


def _all_ids(s, side):
    return [f['id'] for f in s.deal(side).get('facilities', []) if f.get('id')]


def _facility_select(label, current, options, k):
    """'all' or an explicit list (a listed facility is never replaced by all)."""
    mode = st.radio(label, ['all', 'selected'], horizontal=True, key=k + '_m',
                    index=0 if current in (None, 'all') else 1, format_func=st.option)
    if mode == 'all':
        return 'all'
    sel = [x for x in (current if isinstance(current, list) else []) if x in options]
    return st.multiselect(label + ' (select)', options, default=sel, key=k + '_l',
        format_func=st.option) or sel


# ------------------------------------------------------------------ one covenant editor
def _definition(s, side, c):
    cid = c['id']
    a, b = st.columns([1, 2])
    c['label'] = a.text_input('Label', c.get('label') or '', key=key(side, cid, 'label'))
    newid = b.text_input('Identifier (Letters, Digits, - and _)', cid,
                         key=key(side, cid, 'id'))
    if newid != cid and newid.strip():
        s.cov.set_covenant(side, cid, dict(c, id=newid.strip()))
        st.rerun()
    name, d, unit = cv.METRICS[c['metric']]
    st.markdown(f'**Metric:** {name}')
    p = c['profile']
    if c['metric'] in ('gross_leverage', 'net_leverage'):
        p['debt_facilities'] = _facility_select('Debt included', p.get('debt_facilities'),
                                                _all_ids(s, side), key(side, cid, 'debt'))
        if c['metric'] == 'net_leverage':
            cap = _num_in('Cash netting cap ($m) (blank = uncapped)',
                          p.get('cash_netting_cap'), key(side, cid, 'cap'), lo=0.0)
            p['cash_netting_cap'] = cap
    elif c['metric'] in ('interest_coverage', 'debt_service_coverage'):
        x, y = st.columns(2)
        p['interest_basis'] = x.selectbox('Interest Basis', ['cash_paid', 'due'],
                                          index=['cash_paid', 'due'].index(
                                              p.get('interest_basis', 'cash_paid')),
                                          key=key(side, cid, 'ib'), format_func=st.option)
        p['include_commitment_fees'] = y.checkbox('Include Commitment Fees',
                                                  p.get('include_commitment_fees', False),
                                                  key=key(side, cid, 'cf'))
        p['interest_facilities'] = _facility_select('Interest facilities',
                                                    p.get('interest_facilities'),
                                                    _all_ids(s, side), key(side, cid, 'if'))
        if c['metric'] == 'debt_service_coverage':
            p['principal_basis'] = st.selectbox('Principal Basis', ['due', 'paid'],
                                                index=['due', 'paid'].index(
                                                    p.get('principal_basis', 'due')),
                                                key=key(side, cid, 'pb'), format_func=st.option)
    elif c['metric'] == 'minimum_liquidity':
        x, y = st.columns(2)
        p['include_undrawn'] = x.selectbox('Undrawn Availability', ['none', 'eligible_available'],
                                           index=['none', 'eligible_available'].index(
                                               p.get('include_undrawn', 'none')),
                                           key=key(side, cid, 'iu'),
                                           help='"none" counts cash only; eligible availability '
                                                'adds undrawn revolver commitments of the '
                                                'selected facilities.', format_func=st.option)
        p['undrawn_permitted_use'] = y.selectbox('Permitted Use of Undrawn Availability',
                                                 ['restricted', 'unrestricted'],
                                                 index=['restricted', 'unrestricted'].index(
                                                     p.get('undrawn_permitted_use',
                                                           'restricted')),
                                                 key=key(side, cid, 'pu'), format_func=st.option)
        p['revolvers'] = _facility_select('Revolving facilities', p.get('revolvers'),
                                          _revolvers(s, side), key(side, cid, 'rv'))
        st.caption('Contractual liquidity is not executable funding capacity: the effective '
                   'limit is the contractual commitment and no borrowing condition is tested.')
    elif c['metric'] in ('defined_ratio', 'defined_level'):
        _terms_editor(s, side, c)
    x, y = st.columns(2)
    if d is None:
        dirn = st.selectbox('Direction', ['maximum', 'minimum'], index=['maximum', 'minimum']
                            .index(p.get('direction', 'maximum')), key=key(side, cid, 'dir'),
                                format_func=st.option)
        p['direction'] = dirn
        d = dirn
    ops = ('<=', '<') if d == 'maximum' else ('>=', '>')
    c['operator'] = x.selectbox(f'Comparison operator ({d} test)', ops,
                                index=ops.index(c['operator']) if c.get('operator') in ops
                                else 0, key=key(side, cid, 'op'), format_func=st.option)
    y.caption(f'Unit: {unit}. Ratios are in multiples (x), levels in USD millions.')
    st.markdown('**Threshold schedule** (a step applies from its start date)')
    sched = c['threshold']['schedule']
    df = pd.DataFrame(sched or [dict(**{'from': ''}, value=None)])
    ed = st.data_editor(df, key=key(side, cid, 'thr'), num_rows='dynamic', hide_index=True,
                        column_config={'from': st.column_config.TextColumn('from (YYYY-MM-DD)'),
                                       'value': st.column_config.NumberColumn(
                                           f'threshold [{unit}]', format='%.4f')})
    c['threshold']['schedule'] = [dict(**{'from': (str(r['from']).strip() or None)},
                                       value=None if pd.isna(r['value']) else float(r['value']))
                                  for _, r in ed.iterrows() if str(r['from']).strip() or
                                  not pd.isna(r['value'])]
    r1, r2 = st.columns(2)
    rnd = r1.checkbox('The Contract States Rounding of the Tested Ratio',
                      c.get('rounding') is not None, key=key(side, cid, 'rnd'))
    if rnd:
        old = c.get('rounding') or dict(decimals=2, method='half_up')
        dec = int(r2.number_input('Decimals', 0, 6, int(old['decimals']),
                                  key=key(side, cid, 'rdec')))
        meth = r2.selectbox('Rounding Method', ['half_up', 'half_even', 'truncate'],
                            index=['half_up', 'half_even', 'truncate'].index(old['method']),
                            key=key(side, cid, 'rmeth'), format_func=st.option)
        c['rounding'] = dict(decimals=dec, method=meth)
    else:
        c['rounding'] = None
    if c['metric'] == 'defined_ratio':
        st.markdown('**Domain outcomes** (required for a custom ratio)')
        c['domain'] = c.get('domain') or {}
        for k_ in ('denominator_zero', 'denominator_negative'):
            c['domain'][k_] = _opt(k_.replace('_', ' '), ['fail', 'pass', 'not_applicable'],
                                   c['domain'].get(k_), key(side, cid, 'dom', k_))
    st.info('**Formula executed:** ' + cv.formula(c))


def _terms_editor(s, side, c):
    p = c['profile']
    names = ('numerator', 'denominator') if c['metric'] == 'defined_ratio' else ('value',)
    for nm in names:
        st.markdown(f'**{nm.capitalize()} terms** (a signed sum of dated items; capex, accrued '
                    'interest and analyst adjustments are not available)')
        rows = [dict(item=t['item'], sign=t['sign'], window_months=t.get('window_months', 12),
                     facilities=','.join(t['facilities']) if isinstance(t.get('facilities'),
                                                                       list) else 'all')
                for t in p.get(nm, [])]
        df = pd.DataFrame(rows or [dict(item=None, sign=1, window_months=12, facilities='all')])
        ed = st.data_editor(
            df, key=key(side, c['id'], nm), num_rows='dynamic', hide_index=True,
            column_config={'item': st.column_config.SelectboxColumn(options=list(TERM_ITEMS)),
                           'sign': st.column_config.SelectboxColumn(options=[1, -1]),
                           'window_months': st.column_config.SelectboxColumn(
                               options=[3, 6, 9, 12]),
                           'facilities': st.column_config.TextColumn(
                               'facilities ("all" or comma-separated ids)')})
        terms = []
        for _, r in ed.iterrows():
            if not r['item'] or pd.isna(r['item']):
                continue
            t = dict(item=r['item'], sign=int(r['sign']))
            if r['item'] in ('ebitda', 'interest_paid', 'interest_due', 'commitment_fee_paid',
                             'commitment_fee_due', 'scheduled_principal_due',
                             'scheduled_principal_paid', 'maturity_principal_due',
                             'maturity_principal_paid', 'taxes_paid'):
                t['window_months'] = int(r['window_months'])
            fac = str(r['facilities']).strip()
            if r['item'] in ('interest_paid', 'interest_due', 'commitment_fee_paid',
                             'commitment_fee_due', 'scheduled_principal_due',
                             'scheduled_principal_paid', 'maturity_principal_due',
                             'maturity_principal_paid', 'funded_debt'):
                t['facilities'] = 'all' if fac in ('', 'all', 'nan') else \
                    [x.strip() for x in fac.split(',') if x.strip()]
            terms.append(t)
        p[nm] = terms


def _timing(s, side, c):
    cid = c['id']
    t = c['timing']
    x, y, z = st.columns(3)
    first = x.text_input('First Measurement Date (YYYY-MM-DD)', t.get('first_measurement_date')
                         or '', key=key(side, cid, 'first'),
                         help='The first fiscal period-end the covenant is measured at.')
    t['first_measurement_date'] = first.strip() or None
    last = y.text_input('Last Measurement Date (Blank = to Horizon)',
                        t.get('last_measurement_date') or '', key=key(side, cid, 'last'))
    t['last_measurement_date'] = last.strip() or None
    t['frequency_months'] = z.selectbox('Test Frequency (Months)', [3, 6, 12],
                                        index=[3, 6, 12].index(t.get('frequency_months', 3)),
                                        key=key(side, cid, 'freq'), format_func=st.option)
    x, y, z = st.columns(3)
    rule = x.selectbox('Test-Date Rule', ['on_delivery', 'offset_days'],
                       index=0 if (t.get('test_date') or {}).get('rule') == 'on_delivery'
                       or not t.get('test_date') else 1, key=key(side, cid, 'tdr'),
                       format_func=lambda v: 'on delivery of the statements' if v ==
                       'on_delivery' else 'a stated number of days after the period end')
    if rule == 'offset_days':
        days = y.number_input('Test Date: Days After the Measurement Date', 1, 3650,
                              int((t.get('test_date') or {}).get('days') or 60),
                              key=key(side, cid, 'tdd'))
        t['test_date'] = dict(rule='offset_days', days=int(days))
    else:
        t['test_date'] = dict(rule='on_delivery')
    t['measurement_basis'] = z.selectbox(
        'Measurement-Date Basis', ['end_of_day', 'start_of_day', 'contract_silent'],
        index=['end_of_day', 'start_of_day', 'contract_silent'].index(
            t.get('measurement_basis') or 'end_of_day'), key=key(side, cid, 'basis'),
        help='Which balance sheet state is read on the measurement date. If the contract is '
             'silent, an explicit analyst convention is required for the covenant to run.',
                 format_func=st.option)
    if t['measurement_basis'] == 'contract_silent':
        conv = s.cov.package(side)['conventions']['measurement_basis']
        cur = conv.get(cid)
        pick = _opt('Accepted convention for the silent basis', ['end_of_day', 'start_of_day'],
                    cur, key(side, cid, 'conv'))
        if pick and pick != cur:
            s.cov.accept_convention(side, cid, pick, st.session_state.get('analyst'))
        elif pick is None and cur:
            s.cov.clear_convention(side, cid)
        if pick is None:
            st.warning('No convention accepted: this covenant will NOT be executed.')
    st.caption('Measurement date = the fiscal period end the numbers describe; reporting date '
               '= when the statements are released (measurement date + the release lag on the '
               'financing step); test date = when the contract lets the test be performed '
               '(on delivery, or a stated offset, never before release).')
    deal = s.deal(side)
    lag = (deal.get('timing') or {}).get('reporting_lag_days')
    try:
        horizon = fc.horizon_end(s.forecast)
    except (TypeError, ValueError):
        horizon = None
    if t.get('first_measurement_date') and horizon:
        rows, why = cv.resolved_calendar(c, lag, s.forecast['closing_date'], horizon)
        with st.expander('Resolved Contractual Calendar (Backend Rules)', expanded=False):
            if rows:
                st.dataframe(pd.DataFrame(rows), hide_index=True, width='stretch')
            else:
                st.warning(why)


def _activation(s, side, c):
    cid = c['id']
    on = st.checkbox('Springing Covenant (Tested Only While a Revolver Trigger Holds)',
                     c.get('activation') is not None, key=key(side, cid, 'spr'))
    if not on:
        c.pop('activation', None)
        return
    a = c.get('activation') or dict(measure='revolver_utilisation', revolvers='all',
                                    on_deactivation='breach_persists')
    c['activation'] = a
    x, y, z = st.columns(3)
    a['measure'] = x.selectbox('Activation Measure', ['revolver_utilisation', 'revolver_drawn'],
                               index=['revolver_utilisation', 'revolver_drawn'].index(
                                   a.get('measure', 'revolver_utilisation')),
                               key=key(side, cid, 'am'),
                               format_func=lambda v: 'utilisation (drawn ÷ commitment)'
                               if v == 'revolver_utilisation' else 'drawn amount ($m)')
    a['operator'] = _opt('Activation operator (must be stated)', ['>', '>='],
                         a.get('operator'), key(side, cid, 'aop'))
    a['threshold'] = y.number_input('Threshold (Fraction for Utilisation, USD m for Drawn)',
                                    value=a.get('threshold'), min_value=0.0, step=0.05,
                                    key=key(side, cid, 'ath'))
    a['revolvers'] = _facility_select('Revolving facilities tested', a.get('revolvers'),
                                      _revolvers(s, side), key(side, cid, 'arv'))
    a['zero_commitment'] = _opt('Treatment of a zero commitment', ['inactive', 'active'],
                                a.get('zero_commitment'), key(side, cid, 'azc'))
    if a['zero_commitment'] is None:
        a.pop('zero_commitment', None)
    a['on_deactivation'] = z.selectbox(
        'On Deactivation', ['breach_persists', 'cure_on_deactivation'],
        index=['breach_persists', 'cure_on_deactivation'].index(
            a.get('on_deactivation', 'breach_persists')), key=key(side, cid, 'adeact'),
        format_func=lambda v: 'an existing breach persists' if v == 'breach_persists'
        else 'the contract cures an existing breach on deactivation')
    st.caption(cv.activation_text(c))


def _breach(s, side, c):
    cid = c['id']
    b = c['breach']
    st.caption('A blank is never an assumed zero: state each term the contract states. '
               '"0" is a stated "no grace/cure period".')
    x, y, z = st.columns(3)
    mode = x.radio('Notice Provision', ['not stated', 'no notice provision', 'notice within N days'],
                   index=0 if 'notice_days' not in b else (1 if b['notice_days'] is None else 2),
                   key=key(side, cid, 'nmode'), format_func=st.option)
    if mode == 'not stated':
        b.pop('notice_days', None)
    elif mode == 'no notice provision':
        b['notice_days'] = None
    else:
        b['notice_days'] = int(y.number_input('Notice Period (Days)', 0, 3650,
                                              int(b.get('notice_days') or 5),
                                              key=key(side, cid, 'nd')))
    g = _num_in('Grace period [days]', b.get('grace_days'), key(side, cid, 'grace'), 0, 3650,
                integer=True)
    cu = _num_in('Cure period [days]', b.get('cure_days'), key(side, cid, 'cure'), 0, 3650,
                 integer=True)
    for nm, v in (('grace_days', g), ('cure_days', cu)):
        if v is None:
            b.pop(nm, None)
        else:
            b[nm] = int(v)
    x, y = st.columns(2)
    for nm, label, col in (('unresolved_is_event_of_default',
                            'An unresolved breach is an event of default', x),
                           ('cured_by_subsequent_compliance',
                            'Subsequent compliance cures the breach', y)):
        cur = b.get(nm)
        pick = col.selectbox(label, [None, True, False], index=[None, True, False].index(cur),
                             key=key(side, cid, nm), format_func=lambda v: 'not stated' if v
                             is None else ('yes' if v else 'no'))
        if pick is None:
            b.pop(nm, None)
        else:
            b[nm] = pick
    if b.get('cure_days'):
        anchors = ['breach', 'notice', 'grace_end']
        b['cure_anchor'] = _opt('Cure clock starts at', anchors, b.get('cure_anchor'),
                                key(side, cid, 'canc'),
                                lambda v: {'breach': 'the breach', 'notice': 'delivery of the '
                                           'notice', 'grace_end': 'the end of the grace '
                                           'period'}[v])
        if b['cure_anchor'] is None:
            b.pop('cure_anchor', None)
    if b.get('grace_days') and b.get('cure_days'):
        b['composition'] = _opt('Grace and cure periods are', ['serial', 'concurrent'],
                                b.get('composition'), key(side, cid, 'comp'))
        if b['composition'] is None:
            b.pop('composition', None)
    x, y, z = st.columns(3)
    b['same_day_order'] = _opt('Same-day ordering of test and determination',
                               ['test_before_determination', 'determination_before_test'],
                               b.get('same_day_order'), key(side, cid, 'sdo'))
    b['late_notice_rule'] = x.selectbox('Late Notice', ['silent', 'clock_from_deadline'],
                                        index=['silent', 'clock_from_deadline'].index(
                                            b.get('late_notice_rule', 'silent')),
                                        key=key(side, cid, 'lnr'), format_func=st.option)
    b['missing_notice_rule'] = y.selectbox('Missing Notice', ['silent', 'clock_from_deadline'],
                                           index=['silent', 'clock_from_deadline'].index(
                                               b.get('missing_notice_rule', 'silent')),
                                           key=key(side, cid, 'mnr'), format_func=st.option)
    if b['same_day_order'] is None:
        b.pop('same_day_order', None)
    # actual notice input
    nd = b.get('notice_days')
    st.markdown('**Notice input** (what actually happened to the notice on a breach)')
    if type(nd) is not int:
        st.caption('No notice provision: no notice input is needed.')
        s.cov.clear_notice(side, cid)
    else:
        p = s.cov.package(side)
        spec, meta = p['notice'].get(cid), p['notice_meta'].get(cid, {})
        opts = ['not stated', 'unknown', 'assumed']
        cur = 0 if spec is None else (1 if spec['rule'] == 'unknown' else
                                      (2 if spec['rule'] == 'assumed' else 0))
        if spec and spec['rule'] == 'dated':
            st.info('Actual dated notice inputs are loaded (' + str(len(spec['deliveries'])) +
                    ' dated deliveries).')
        else:
            pick = st.radio('Notice Delivery', opts, index=cur, key=key(side, cid, 'nin'),
                            horizontal=True,
                            format_func=lambda v: {'not stated': 'not stated (blocks the run)',
                                                   'unknown': 'unknown (explicit; never '
                                                   'assumed timely)',
                                                   'assumed': 'assumed delivered after N days '
                                                   '(labelled assumption)'}[v])
            if pick == 'not stated':
                if spec is not None:
                    s.cov.clear_notice(side, cid)
            elif pick == 'unknown':
                if not spec or spec['rule'] != 'unknown':
                    s.cov.set_notice(side, cid, 'unknown')
            else:
                dflt = spec['days'] if spec and spec['rule'] == 'assumed' else 0
                n = int(st.number_input(f'Assumed delivery [days after the breach, 0-{nd}]',
                                        0, nd, min(dflt, nd), key=key(side, cid, 'nday')))
                same = spec and spec['rule'] == 'assumed' and spec['days'] == n
                if not same:
                    src = meta.get('source') if meta.get('source') == 'synthetic_assumption' \
                        and st.session_state.get('keep_syn') else None
                    s.cov.set_notice(side, cid, 'assumed', n, src)
        meta = s.cov.package(side)['notice_meta'].get(cid)
        if meta:
            st.caption('Source: ' + meta['label'] + (' - ' + meta['note'] if meta.get('note')
                                                     else ''))


def _rights(s, side, c):
    cid = c['id']
    rows = c.get('rights') or []
    st.markdown('**Conditional rights** (records only: eligibility is observed, a right is '
                'never exercised and no remedy is executed)')
    df = pd.DataFrame(rows or [dict(id='', trigger='on_failed_test',
                                    termination='on_episode_cure', preconditions='unmodelled')])
    ed = st.data_editor(df, key=key(side, cid, 'rights'), num_rows='dynamic', hide_index=True,
                        column_config={
                            'trigger': st.column_config.SelectboxColumn(
                                options=list(TRIGGER_TEXT)),
                            'termination': st.column_config.SelectboxColumn(
                                options=['on_episode_cure', 'none']),
                            'preconditions': st.column_config.SelectboxColumn(
                                options=['unmodelled', 'none'])})
    c['rights'] = [dict(id=str(r['id']).strip(), trigger=r['trigger'],
                        termination=r['termination'], preconditions=r['preconditions'])
                   for _, r in ed.iterrows() if str(r['id']).strip() and str(r['id']) != 'nan']
    ec = c.get('equity_cure') or dict(allowed=False)
    on = st.checkbox('Equity Cure Terms (Record Only)',
                     bool(ec.get('allowed')), key=key(side, cid, 'ecure'))
    if on:
        x, y, z, w = st.columns(4)
        ec = dict(allowed=True,
                  max_uses_total=int(x.number_input('Max Uses in Total', 1, 100,
                                                    int(ec.get('max_uses_total') or 4),
                                                    key=key(side, cid, 'ecu'))),
                  max_consecutive=int(y.number_input('Max Consecutive', 1, 100,
                                                     int(ec.get('max_consecutive') or 2),
                                                     key=key(side, cid, 'ecc'))),
                  max_amount=z.number_input('Max Amount ($m)', 0.0, value=ec.get('max_amount')
                                            or 5.0, key=key(side, cid, 'eca')),
                  mechanic=w.selectbox('Mechanic', ['ebitda_deemed', 'debt_repayment'],
                                       index=['ebitda_deemed', 'debt_repayment'].index(
                                           ec.get('mechanic') or 'ebitda_deemed'),
                                       key=key(side, cid, 'ecm'), format_func=st.option))
        c['equity_cure'] = ec
    else:
        c['equity_cure'] = dict(allowed=False)


def covenant_editor(s, side, c, status):
    cid = c['id']
    problems = status['by_covenant'].get(cid, []) if status else []
    miss = [m for m in (status['missing'] if status else []) if m.startswith(f'{cid}:')]
    tag = ' ⚠ incomplete' if miss else (' ✖ refused' if problems else '')
    meta = s.cov.package(side)['meta'].get(cid, {})
    with st.expander(f'{cid} - {c.get("label") or ""} ({cv.METRICS[c["metric"]][0]}){tag}',
                     expanded=bool(miss or problems)):
        if meta.get('source') == 'preset':
            st.caption('Started from a preset (an editable starting point, not an assumed '
                       'contractual term).')
        elif meta.get('source') == 'synthetic_example':
            st.caption('Synthetic example term (illustrative; not a real contract).')
        for m in miss:
            st.warning('Missing: ' + m.split(': ', 1)[1])
        for p in problems:
            st.error(p)
        t1, t2, t3, t4, t5 = st.tabs(['Definition and Threshold', 'Timing', 'Springing',
                                      'Breach, Notice, Grace, Cure', 'Rights'])
        with t1:
            _definition(s, side, c)
        with t2:
            _timing(s, side, c)
        with t3:
            _activation(s, side, c)
        with t4:
            _breach(s, side, c)
        with t5:
            _rights(s, side, c)
        a, b_, c_ = st.columns(3)
        if a.button('Duplicate', key=key(side, cid, 'dup')):
            s.cov.duplicate_covenant(side, cid)
            st.rerun()
        if b_.button('Remove', key=key(side, cid, 'rm')):
            s.cov.remove_covenant(side, cid)
            st.rerun()
        if problems and c_.button('Keep Information-Only (Not Executed)',
                                  key=key(side, cid, 'info')):
            s.cov.retain_information_only(side, cid, '; '.join(problems)[:300])
            st.rerun()


# ------------------------------------------------------------------ package tab
def status_line(side, st_):
    chips = [cv.STATE_TEXT[st_['state']]]
    if st_['confirmed']:
        chips.append('confirmed by analyst')
    return f'**Package {side}:** ' + ' · '.join(chips)


def document_clauses(s, side):
    """Covenant clauses read from the uploaded document (offline extraction). Adopting a clause
    is the analyst's source confirmation: the wording proposes a threshold and direction only;
    the definition and every date are the analyst's. Nothing here calls a provider."""
    from .. import cov_doc
    rows = cov_doc.clauses(s, side)
    if not rows:
        return
    with st.expander(f'Covenant clauses in the Deal {side} document ({len(rows)})',
                     expanded=any(r['state'] in ('unconfirmed', 'ambiguous') for r in rows)):
        st.caption('Nothing is executed from wording alone. Adopt a clause with an explicit '
                   'definition (a labelled analyst choice, not read from the document), or keep '
                   'it as unsupported. A partial covenant is never shown as implemented.')
        for r in rows:
            lab = cv.EXECUTION_STATES.get(r['state'], r['state'].replace('_', ' ').capitalize())
            st.markdown(f'**{r["kind"]}** - {r["document"]}, {r["location"]} - *{lab}*')
            st.code(r['wording'], language=None)
            st.caption(r['detail'] + (f' Proposed from the wording: {r["proposal"]["value"]} '
                                      f'{r["proposal"]["unit"]}, {r["proposal"]["direction"]}.'
                                      if (r.get('proposal') or {}).get('status') == 'proposed'
                                      else ''))
            if r['state'] in ('unconfirmed', 'ambiguous', 'conflict', 'stale') and \
                    r['field'] in cov_doc.COVENANT_FIELDS and r['covenant_id'] is None or \
                    r['state'] == 'conflict':
                prop = r.get('proposal') or {}
                review = prop.get('status') == 'unit_review'
                a, b, c_ = st.columns([2, 2, 2])
                preset = a.selectbox('Definition (Analyst Choice)',
                                     cov_doc.PRESET_CHOICES[r['field']],
                                     key=key(side, 'dp', r['index']),
                                     format_func=lambda k_: cv.PRESETS[k_][0])
                first = b.text_input('First Test Date (YYYY-MM-DD, Optional)',
                                     key=key(side, 'dd', r['index']))
                resolved = note_ = None
                if review:
                    st.warning('The unit of this threshold must be resolved explicitly: nothing '
                               'is converted automatically.')
                    resolved = st.number_input('Threshold (x or $m)',
                                               value=0.0, step=0.05, key=key(side, 'dv', r['index']))
                    note_ = st.text_input('How the Stated Unit Was Resolved',
                                          key=key(side, 'dn', r['index']))
                who = st.session_state.get('analyst')
                replace = st.checkbox('Replace an Earlier Mapping of This Clause',
                                      key=key(side, 'dr', r['index']),
                                      value=False) if r['state'] == 'conflict' or \
                    r['covenant_id'] else False
                blocked = not who or (r['state'] == 'ambiguous' and not review) or \
                    (review and not (note_ or '').strip())
                if c_.button('Adopt as Covenant', key=key(side, 'da', r['index']),
                             disabled=blocked):
                    try:
                        cov_doc.adopt(s, side, r['index'], preset, f'DOC{r["index"]}', who,
                                      first or None, resolved_value=resolved if review else None,
                                      resolution_note=note_, replace=replace)
                        st.rerun()
                    except cv.CovenantInputError as e:
                        st.error('; '.join(e.problems))
                if c_.button('Keep as Unsupported', key=key(side, 'du', r['index']),
                             disabled=not who):
                    try:
                        cov_doc.retain_unsupported(s, side, r['index'],
                                                   'analyst: definition not representable here',
                                                   who, replace=replace)
                        st.rerun()
                    except cv.CovenantInputError as e:
                        st.error('; '.join(e.problems))


def package_tab(s, side, prepared):
    p = s.cov.package(side)
    status = s.covenant_check(side, prepared)
    st.markdown(status_line(side, status))
    if p.get('source') not in ('none', None):
        st.caption(f'Source: {p["source"]}')
    a, b, c = st.columns([2, 1, 1])
    preset = a.selectbox('Add a Covenant from a Preset', list(cv.PRESETS), key=key(side, 'preset'),
                         format_func=lambda k_: cv.PRESETS[k_][0])
    if b.button('Add Covenant', key=key(side, 'add')):
        s.cov.add_covenant(side, preset)
        st.rerun()
    if c.button('Clear Package', key=key(side, 'clear')):
        s.cov.clear(side)
        st.rerun()
    if not p['covenants']:
        st.info('No covenants: this side is analysed on its financing terms only. Add a '
                'covenant from a preset, import a structured package, or load the synthetic '
                'Covenant Comparison example on the Operating forecast page.')
    document_clauses(s, side)
    for c_ in list(p['covenants']):
        covenant_editor(s, side, c_, status)
    if p['info_only']:
        with st.expander(f'Information-only provisions ({len(p["info_only"])}) - never executed'):
            st.dataframe(pd.DataFrame([dict(id=x['id'], label=x['label'], reason=x['reason'])
                                       for x in p['info_only']]), hide_index=True)
    # readiness
    if status['missing']:
        with st.expander(f'Missing required information ({len(status["missing"])})',
                         expanded=True):
            st.write('\n'.join(f'- {m}' for m in status['missing']))
    for m in status['notice_issues']:
        st.warning(m)
    if status['not_executed']:
        for x in status['not_executed']:
            st.warning(f'{x["id"]}: {x["reason"]}: this covenant will not be executed.')
    if status['state'] in ('validated', 'confirmed', 'partial', 'ready'):
        st.success('The backend validator accepts this package.')
        who = st.session_state.get('analyst') or ''
        x, y = st.columns([3, 1])
        if not status['confirmed']:
            x.caption('Confirm that the covenant terms shown above reflect the contract '
                      f'(analyst: {who or "enter your name in the sidebar"}). Any later edit '
                      'withdraws the confirmation.')
            if y.button('Confirm Package', key=key(side, 'confirm'), type='primary',
                        disabled=not who.strip()):
                s.cov.confirm(side, who)
                st.rerun()
        else:
            x.caption(f'Confirmed by {p["confirmation"]["by"]}.')
            if y.button('Withdraw Confirmation', key=key(side, 'withdraw')):
                s.cov.withdraw(side)
                st.rerun()
            try:
                exp = s.cov.export_package(side)
                st.download_button(f'Export confirmed package {side} (JSON)',
                                   json.dumps(exp, indent=1), file_name=f'covenant_package_{side}.json',
                                   mime='application/json', key=key(side, 'dl'))
            except cv.CovenantInputError:
                pass
    up = st.file_uploader(f'Import a structured covenant package into {side} (JSON)',
                          type=['json'], key=key(side, 'imp'))
    if up is not None and st.button(f'Import into Package {side}', key=key(side, 'impgo')):
        try:
            s.cov.import_package(side, json.loads(up.getvalue().decode('utf-8')))
            st.rerun()
        except (cv.CovenantInputError, ValueError) as e:
            st.error(str(e))


def compare_tab(s, prepared):
    st.markdown('#### Package comparison')
    mode = cv.comparison_mode(s.cov, prepared)
    label = {'covenant_comparison': 'Covenant comparison (identical financing economics)',
             'financing_comparison': 'Financing comparison (different financing)',
             'covenant_comparison_incomplete': 'Covenant comparison unavailable',
             'unavailable': 'Mode unknown'}[mode['mode']]
    st.markdown(f'**Analysis mode:** {label}')
    st.write(mode['explanation'])
    rows = cv.difference(s.cov)
    if rows:
        st.dataframe(pd.DataFrame(rows).astype(str), hide_index=True, width='stretch')
    elif s.cov.has_covenants('A') or s.cov.has_covenants('B'):
        st.info('The two packages have identical executable terms.')
    cols = st.columns(2)
    for col, side in zip(cols, 'AB'):
        stt = s.covenant_check(side, prepared)
        col.markdown(status_line(side, stt))
    for side in 'AB':
        cov_rows = cv.execution_coverage(s.cov, side, *s.coverage_report(side))
        if cov_rows:
            with st.expander(f'Execution coverage, Package {side} (clause level)'):
                df = pd.DataFrame(cov_rows)
                df['status'] = df['status'].map(cv.EXECUTION_STATES)
                st.dataframe(df, hide_index=True, width='stretch')
    st.caption(cv.DISCLOSURE)


def render(s):
    st.header('Covenants')
    note('Define and confirm the covenant package of each deal. Covenants are OBSERVED on the '
         'same verified financial paths as the financing: they measure, test, track breach '
         'episodes and clocks and record conditional rights. They never change a cash flow '
         '(no acceleration, draw restriction, pricing step-up, cure exercise or waiver). '
         'Covenants are optional: without them the analysis covers the financing terms only.')
    c1, c2, c3 = st.columns(3)
    if c1.button('Copy Package A to Package B', key=key('copycov')):
        s.cov.copy_a_to_b()
        st.rerun()
    if c2.button('Load Covenant Example', key='load_cov_example'):
        s.load_covenant_example()
        st.session_state['ver'] = _ver() + 1
        st.rerun()
    c3.caption('The example loads one shared financing structure and two different, fully '
               'stated synthetic covenant packages.')
    prepared = None
    if not fc.missing_fields(s.forecast):
        try:
            prepared = progress._prepared(s)[0]
        except Exception:
            prepared = None
    ta, tb, tc = st.tabs(['Package A', 'Package B', 'Compare A and B'])
    with ta:
        package_tab(s, 'A', prepared)
    with tb:
        package_tab(s, 'B', prepared)
    with tc:
        compare_tab(s, prepared)


# ------------------------------------------------------------------ run page integration
def run_status(s, prepared):
    """Covenant readiness on the Simulation page (before the run)."""
    from .. import cov_engine
    if not (s.cov.has_covenants('A') or s.cov.has_covenants('B')):
        st.caption('Covenants: none defined (financial analysis only).')
        return
    sides, reasons = cov_engine.plan(s, prepared)
    s.cov_excluded = st.checkbox('Run the Financial Analysis Only (Exclude the Covenant '
                                 'Packages)', bool(s.cov_excluded), key='cov_excluded_box')
    if s.cov_excluded:
        st.info('Covenants are excluded from this run: only the financing is analysed.')
        return
    if reasons:
        for r in reasons:
            st.warning('Covenant analysis will NOT run: ' + r)
        st.caption('The financial analysis still runs; covenant results stay unavailable until '
                   'the packages on step 4 are complete, valid and confirmed.')
    else:
        who = ' and '.join(f'Package {x}' for x in sides)
        same = prepared.dc_a.fingerprint == prepared.dc_b.fingerprint
        st.success(f'Covenants ready: {who}. ' + (
            'The financing economics of A and B are identical: the dated engine runs once and '
            'both packages are observed on the same verified measurements.' if same and
            len(sides) == 2 else 'Each deal runs on the shared verified paths.'))


def run_report(s):
    """Covenant stage outcome after a run (phases measured, reuse disclosed)."""
    if s.cov_blocked:
        for r in s.cov_blocked:
            st.warning('Covenant analysis was not executed: ' + r)
    if s.cov_error:
        st.error('The covenant observation was refused: ' + s.cov_error)
    r = s.cov_run
    if r is None:
        return
    status, why = s.cov_result_status()
    if status == 'stale':
        st.markdown(f'<div class="ws-stale">Covenant results are STALE: {why}.</div>',
                    unsafe_allow_html=True)
    mode = {'same_financing': 'identical financing economics: one dated-engine run, both '
                              'packages observed on the same verified measurements',
            'different_financing': 'different financing: each deal observed on its own '
                                   'verified financial outcomes',
            'single': 'one covenant package observed'}[r.mode]
    with st.expander(f'Covenant stage ({mode}; {r.seconds:.1f} s)', expanded=False):
        st.dataframe(pd.DataFrame([dict(phase=k, seconds=v) for k, v in r.phases.items()]),
                     hide_index=True)
        c = s.engine.counters()
        st.caption('Backend service calls so far this session: '
                   + ', '.join(f'{k} {v}' for k, v in sorted(c['calls'].items())))
        st.dataframe(pd.DataFrame([dict(layer=k, **v) for k, v in c['layers'].items()]),
                     hide_index=True)
        dsc = s.engine.disclosure([d['obs'] for d in r.sides.values()])
        st.caption(f'Retained verified measurement populations: {dsc["retained_populations"]} '
                   f'(limit {dsc["measurement_entry_limit"]}), {dsc["retained_measurement_sets"]:,}'
                   f' per-path sets, about {dsc["estimated_mb"]:,.0f} MB (estimate). '
                   + dsc['note'] + f' Covenant analysis is refused above '
                   f'{cov_engine.COV_PATH_LIMIT:,} paths: a disclosed prototype ceiling, not a '
                   'guarantee of memory safety.')
