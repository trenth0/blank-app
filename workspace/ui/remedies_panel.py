"""Default remedies of a deal (RMD-1): what the terms allow between a missed payment and a default,
and how the shortfalls of a run were resolved. The rules are in credit_engine/remedies.py."""
import pandas as pd

from credit_engine.remedies import KINDS, LABELS, SPEC

from .. import fmt, service
from . import kit as st

# remedy: what it does, and (field, label, display factor, step) for its inputs
FORM = {
    'payment_grace': ('Interest and fees may be paid late.',
                      (('days', 'Grace (Days)', 1, 1),)),
    'pik_toggle': ('Interest that cannot be paid in cash is added to principal.',
                   (('max_months', 'Limit (Months)', 1, 1), ('premium', 'Premium (bps)', 10000, 25),
                    ('max_leverage', 'Max Leverage (x)', 1, 0.5))),
    'principal_deferral': ('Scheduled principal moves to maturity.',
                           (('max_months', 'Limit (Months)', 1, 1), ('fee_pct', 'Fee (%)', 100, 0.25),
                            ('max_leverage', 'Max Leverage (x)', 1, 0.5))),
    'equity_cure': ('The sponsor puts in the missing cash.',
                    (('max_uses', 'Uses', 1, 1), ('max_amount', 'Limit per Use ($m)', 1, 1.0),
                     ('max_leverage', 'Max Leverage (x)', 1, 0.5))),
    'maturity_extension': ('A maturity that cannot be repaid moves out.',
                           (('max_uses', 'Uses', 1, 1), ('years', 'Years', 1, 1),
                            ('fee_pct', 'Fee (%)', 100, 0.25), ('margin', 'Margin Step-Up (bps)',
                                                                10000, 25),
                            ('max_leverage', 'Max Leverage (x)', 1, 0.5))),
}
# Illustrative values so that a switched-on remedy starts filled in. Not market terms.
EXAMPLE = {
    'payment_grace': dict(days=5),
    'pik_toggle': dict(max_months=12, premium=0.0075, max_leverage=None),
    'principal_deferral': dict(max_months=12, fee_pct=0.005, max_leverage=12.0),
    'equity_cure': dict(max_uses=2, max_amount=5.0, max_leverage=12.0),
    'maturity_extension': dict(max_uses=1, years=1, fee_pct=0.01, margin=0.01, max_leverage=11.0),
}


def editor(deal, key):
    """Edit deal['structure']['default_remedies'] in place. `key` makes the widget keys."""
    s = deal['structure']
    now = s.get('default_remedies') or {}
    st.markdown('**Default Remedies**')
    status = st.empty()
    with st.expander('Edit Default Remedies'):
        out = {}
        for kind in KINDS:
            text, fields = FORM[kind]
            cols = st.columns([2.4] + [1] * 5)
            on = cols[0].checkbox(LABELS[kind].title().replace('Pik', 'PIK'), value=kind in now,
                                  key=key(f'rmd_{kind}'), help=text)
            if not on:
                continue
            have = now.get(kind) or EXAMPLE[kind]
            terms = {}
            for col, (name, lab, factor, step) in zip(cols[1:], fields):
                t, lo, hi, required = SPEC[kind][name]
                v = have.get(name)
                if t == 'int':
                    terms[name] = int(col.number_input(lab, int(lo), int(hi), int(v), int(step),
                                                       key=key(f'rmd_{kind}_{name}')))
                else:
                    x = col.number_input(
                        lab, float(lo * factor), float(hi * factor),
                        None if v is None else round(float(v) * factor, 6), float(step),
                        key=key(f'rmd_{kind}_{name}'), format='%.2f',
                        placeholder='Required' if required else 'No Condition')
                    terms[name] = None if x is None else round(x / factor, 10)
            out[kind] = terms
        st.caption('A new remedy starts with example values, not market terms. Enter the terms of '
                   'the deal. A remedy is used only if its condition holds on the day and it '
                   'covers the whole shortfall. Max Leverage is total debt / last reported EBITDA. '
                   'It stands for the decision of the lenders or the sponsor, who are not modelled.')
    status.caption(f'{len(out)} of {len(KINDS)} switched on.' if out else
                   'None switched on: any missed payment is a default.')
    if out:
        s['default_remedies'] = out
    else:
        s.pop('default_remedies', None)


def results(r):
    """How the shortfalls of both deals were resolved."""
    st.subheader('Default Remedies')
    data = service.remedy_summary(r)
    if not any(d['configured'] for d in data.values()):
        st.caption('Neither deal has remedies, so any missed payment is a default (step 3).')
        return
    rows = []
    for lab, k in (('Deal A', 'deal_a'), ('Deal B', 'deal_b')):
        d = data[k]
        rows.append(dict(deal=lab, remedies=len(d['configured']), paths_using_a_remedy=d['used'],
                         performing_at_horizon=d['performing'], defaulted_later=d['defaulted']))
    st.dataframe(pd.DataFrame(rows), hide_index=True)
    uses = [dict(deal=lab, remedy=LABELS.get(kind, 'Late at the horizon'), paths=x['paths'],
                 performing_at_horizon=x['performing'], defaulted_later=x['paths'] - x['performing'],
                 average_amount_usd=x['amount'] / x['paths'])
            for lab, k in (('Deal A', 'deal_a'), ('Deal B', 'deal_b'))
            for kind, x in data[k]['by_remedy'].items()]
    if uses:
        st.dataframe(pd.DataFrame(uses), hide_index=True,
                     column_config={'average_amount_usd': 'Average Amount ($m)'})
    st.note('A path can use several remedies. "Performing at Horizon" means no default before the '
            'horizon; the problem may only have moved past it. A remedy adds debt or time, so '
            'loss given default can rise even when defaults fall.')
    n = r.risk_a['path_count']
    late = {lab: data[k]['by_remedy'].get('late_at_horizon', {}).get('paths', 0)
            for lab, k in (('Deal A', 'deal_a'), ('Deal B', 'deal_b'))}
    if any(late.values()):
        st.warning('Interest was late but still within grace at the horizon on ' + ' and '.join(
            f'{fmt.pct(v / n, 1)} of {lab} paths' for lab, v in late.items() if v) +
            '. These paths count as performing.')
