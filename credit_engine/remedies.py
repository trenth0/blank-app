"""Remedies between a missed payment and a default (decision RMD-1).

A cash shortfall is not automatically a default. Before the default test, the engine applies the
remedies the financing terms contain, in this order, and only if every stated condition is met:

  pik_toggle           cash interest of term loans is paid in kind instead (added to principal),
                       at a premium rate, for at most `max_months` of interest
  principal_deferral   scheduled principal is deferred to maturity, for at most `max_months`, for a
                       fee added to principal
  equity_cure          the sponsor contributes exactly the cash still missing, at most `max_uses`
                       times and `max_amount` each time
  payment_grace        interest and fees may be paid up to `days` late. Taxes and principal have no
                       grace. (Dated engine only; see below.)
  maturity_extension   at a maturity that cannot be repaid or refinanced in full, every maturing
                       facility is extended by `years`, at most `max_uses` times, for a fee added
                       to principal and a higher margin, without scheduled principal

Rules:
  * Nothing is assumed to succeed. A remedy with a `max_leverage` applies only when total debt /
    EBITDA is at or below it. If EBITDA is not known or not positive, the condition fails.
    Lenders and sponsors decide at the time, so deferral, equity cure and extension must state
    that condition; a PIK toggle may be an unconditional contractual right (max_leverage null).
  * The first three are used together only if they cover the whole shortfall. Otherwise none is
    used: value is not spent on a rescue that fails.
  * Only the amount needed is used, junior facilities first (highest repayment priority number).
  * Every use, and every refusal with its reason, is recorded.
  * No `default_remedies` block means no remedies: results are identical to earlier versions.

Differences between the engines: the dated engine tests released LTM EBITDA on the payment date
and counts the months of each interest or principal period; the annual engine tests the year's
EBITDA and counts 12 months a year. The annual engine cannot see a delay of days, so it gives no
credit for payment_grace.

Simplifications (METHODOLOGY section 30): no default interest during grace, no tax deduction for remedy
premiums and fees, no paydown as a condition of an extension, no covenant reset. These are model
mechanics for stated terms, not a legal reading of a credit agreement.
"""
import math
from dataclasses import replace

TOLERANCE = 1e-9  # USD millions (as in facilities.py, which this module must not import at load)

# field: (kind, low, high, required). kind: 'int' | 'num'; low is inclusive.
SPEC = {
    'payment_grace': {'days': ('int', 1, 90, True)},
    'pik_toggle': {'max_months': ('int', 1, 120, True), 'premium': ('num', 0, 0.25, True),
                   'max_leverage': ('num', 0, 100, False)},
    'principal_deferral': {'max_months': ('int', 1, 120, True), 'fee_pct': ('num', 0, 0.25, True),
                           'max_leverage': ('num', 0, 100, True)},
    'equity_cure': {'max_uses': ('int', 1, 40, True), 'max_amount': ('num', 0, 1e9, True),
                    'max_leverage': ('num', 0, 100, True)},
    'maturity_extension': {'max_uses': ('int', 1, 5, True), 'years': ('int', 1, 5, True),
                           'fee_pct': ('num', 0, 0.25, True), 'margin': ('num', 0, 0.25, True),
                           'max_leverage': ('num', 0, 100, True)},
}
KINDS = tuple(SPEC)
LABELS = {'payment_grace': 'Payment grace period', 'pik_toggle': 'PIK toggle',
          'principal_deferral': 'Principal deferral', 'equity_cure': 'Sponsor equity cure',
          'maturity_extension': 'Maturity extension'}
# ledger event kinds written by the dated engine
EVENTS = {'interest_paid_in_kind': 'pik_toggle', 'scheduled_principal_deferred':
          'principal_deferral', 'equity_contribution': 'equity_cure',
          'grace_started': 'payment_grace', 'maturity_extended': 'maturity_extension'}


def problems(block, where='default_remedies'):
    """Every problem with a default_remedies block (empty list = valid)."""
    if not isinstance(block, dict) or not block:
        return [f'{where} must be an object with at least one remedy (leave it out for none)']
    out = []
    for kind, terms in block.items():
        if kind not in SPEC:
            out.append(f'{where}: unknown remedy {kind!r}; known: {", ".join(KINDS)}')
            continue
        if not isinstance(terms, dict):
            out.append(f'{where} {kind} must be an object')
            continue
        spec = SPEC[kind]
        out += [f'{where} {kind}: unknown field {k!r}' for k in sorted(set(terms) - set(spec))]
        for k, (t, lo, hi, required) in spec.items():
            x = terms.get(k)
            if x is None:
                if required:
                    out.append(f'{where} {kind}: "{k}" must be stated')
                continue
            ok = not isinstance(x, bool) and isinstance(x, (int, float)) and math.isfinite(x)
            if not ok or (t == 'int' and not isinstance(x, int)):
                out.append(f'{where} {kind} {k} must be a '
                           f'{"whole" if t == "int" else "finite"} number, got {x!r}')
            elif not lo <= x <= hi:
                out.append(f'{where} {kind} {k} must be between {lo} and {hi}, got {x}')
    return out


def normalized(block):
    """Canonical copy of a valid block: every field present, numbers as float or int."""
    return {kind: {k: None if block[kind].get(k) is None else
                   (int if t == 'int' else float)(block[kind][k])
                   for k, (t, *_) in SPEC[kind].items()} for kind in KINDS if kind in block}


def new_usage():
    return dict(pik_months=0, deferral_months=0, cures=0, extensions=0)


def leverage_problem(terms, debt, ebitda):
    """Why the leverage condition fails (None when it is met or not required)."""
    cap = terms.get('max_leverage')
    if cap is None:
        return None
    if ebitda is None:
        return 'leverage could not be tested: no EBITDA is known yet'
    if ebitda <= 0:
        return 'EBITDA is not positive'
    if debt / ebitda > cap + TOLERANCE:
        return f'leverage {debt / ebitda:.2f}x is above the {cap:.2f}x condition'
    return None


def shortfall_plan(remedies, usage, need, interest, scheduled, debt, ebitda, cash_deficit=0.0):
    """Combination of remedies that covers a payment shortfall.

    need          obligations due now that available cash cannot pay
    interest      {facility: (cash interest due, repayment priority, months)} that may be paid in kind
    scheduled     {facility: (scheduled principal due, repayment priority, months)}
    cash_deficit  negative cash that a sponsor contribution must fill first

    Returns dict(covered, pik={id: amount}, deferred={id: amount}, equity, pik_months,
    deferral_months, reasons). When covered is False nothing may be applied.
    """
    from .facilities import allocate             # facilities.py reads inputs.py, which reads this
    left, reasons = need, []
    plan = dict(covered=False, pik={}, deferred={}, equity=0.0, pik_months=0, deferral_months=0,
                reasons=reasons)
    for kind, pool, key, months_key in (('pik_toggle', interest, 'pik', 'pik_months'),
                                        ('principal_deferral', scheduled, 'deferred',
                                         'deferral_months')):
        terms = remedies.get(kind)
        due = {k: v for k, v in pool.items() if v[0] > TOLERANCE}
        if not terms or not due or left <= TOLERANCE:
            continue
        why = leverage_problem(terms, debt, ebitda)
        allowed = {k: v for k, v in due.items() if usage[months_key] + v[2] <= terms['max_months']}
        if why is None and not allowed:
            why = f'the limit of {terms["max_months"]} months is used up'
        if why:
            reasons.append(f'{LABELS[kind]}: {why}')
            continue
        got = allocate(left, [(k, -v[1], v[0]) for k, v in allowed.items()])   # junior first
        plan[key] = {k: x for k, x in got.items() if x > TOLERANCE}
        plan[months_key] = max(allowed[k][2] for k in plan[key])
        left -= sum(plan[key].values())
    terms = remedies.get('equity_cure')
    if left > TOLERANCE and terms:
        amount = left + max(0.0, cash_deficit)
        why = leverage_problem(terms, debt, ebitda)
        if why is None and usage['cures'] >= terms['max_uses']:
            why = f'all {terms["max_uses"]} uses are spent'
        if why is None and amount > terms['max_amount'] + TOLERANCE:
            why = f'{amount:.2f} is needed, above the {terms["max_amount"]:.2f} limit per use'
        if why:
            reasons.append(f'{LABELS["equity_cure"]}: {why}')
        else:
            plan['equity'], left = amount, 0.0
    if left > TOLERANCE:
        reasons.append(f'{left:.2f} would remain unpaid, so no remedy was used')
        plan.update(pik={}, deferred={}, equity=0.0, pik_months=0, deferral_months=0)
        return plan
    plan['covered'] = True
    return plan


def use(usage, plan):
    """Record an applied plan."""
    usage['pik_months'] += plan['pik_months']
    usage['deferral_months'] += plan['deferral_months']
    usage['cures'] += 1 if plan['equity'] else 0


def extension_problem(remedies, usage, debt, ebitda):
    """Why the maturity cannot be extended (None = it can)."""
    terms = remedies.get('maturity_extension')
    if not terms:
        return 'the terms contain no extension'
    if usage['extensions'] >= terms['max_uses']:
        return f'all {terms["max_uses"]} extensions are spent'
    return leverage_problem(terms, debt, ebitda)


def extended_terms(terms, extension, years_to_maturity):
    """FacilityTerms after an extension: later maturity, higher margin, no scheduled principal."""
    return replace(terms, maturity_year=years_to_maturity,
                   cash_spread=terms.cash_spread + extension['margin'],
                   amortization_pct=(0.0,) * len(terms.amortization_pct))


__all__ = ['EVENTS', 'KINDS', 'LABELS', 'SPEC', 'extended_terms', 'extension_problem',
           'leverage_problem', 'new_usage', 'normalized', 'problems', 'shortfall_plan', 'use']
