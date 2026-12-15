"""CV2 - covenant metric evaluation: items from one bound measurement snapshot, domain
classification before any division (CD2a/CD2b), contract operators with stated rounding
only (CD3), headroom divided only by a positive threshold, EBITDA cushion, and required cure
amount *records* (CD10a; no cash, no exercise). Pure functions; synthetic data only."""
import math
from decimal import ROUND_DOWN, ROUND_HALF_EVEN, ROUND_HALF_UP, Context, Decimal, localcontext

from credit_engine.covenants.terms import direction, family

TOTAL = '_total'
_METHODS = {'half_up': ROUND_HALF_UP, 'half_even': ROUND_HALF_EVEN, 'truncate': ROUND_DOWN}
# exact decimal arithmetic for any binary64 operands (exponents -324..308, 17 digits)
_DEC = Context(prec=800, Emax=10 ** 6, Emin=-10 ** 6)
DEFAULTS = {'nonpositive_ebitda_positive_debt': 'fail',
            'nonpositive_ebitda_nonpositive_debt': None,     # domain undefined
            'no_obligation': None, 'zero_paid_with_amounts_due': None}


class _Undefined(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _flow(snap, item, facilities, window):
    w = snap.content['flows'][str(window)]
    if not w['complete']:
        raise _Undefined(f'{item}: {w["reason"]} ({window}-month window)')
    sums = w['sums'][item]
    if facilities in (None, 'all'):
        return sums[TOTAL]
    return sum(sums[f] for f in facilities)


def _item(snap, basis, t):
    item = t['item']
    if item == 'ebitda':
        e = snap.content['ebitda_ttm']
        if e['value'] is None:
            raise _Undefined(f'ebitda: {e["reason"]}')
        return e['value']
    if item in ('funded_debt', 'cash'):
        st = snap.stock(basis)
        if not st['defined']:
            raise _Undefined(f'{item}: stock {st["reason"]}')
        if item == 'cash':
            return st['cash']
        f = t.get('facilities', 'all')
        return st['debt_total'] if f == 'all' else sum(st['principal'].get(x, 0.0) for x in f)
    return _flow(snap, item, t.get('facilities', 'all'), t['window_months'])


def _fin(x, what):
    """Finite or undefined: an overflowing or NaN intermediate is never used, compared or
    classified by sign."""
    if x is None or not math.isfinite(x):
        raise _Undefined(f'{what}: not representable in binary floating point (overflow)')
    return x


def _side(snap, basis, terms):
    total = 0.0
    for t in terms:
        x = _fin(_item(snap, basis, t), t['item'])
        cap = t.get('cap')
        if cap is not None:
            if 'amount' in cap:
                limit = cap['amount']
            else:
                base = _fin(sum(b['sign'] * _item(snap, basis, b) for b in cap['of']), 'cap base')
                limit = _fin(cap['percent'] * base, 'cap')
            x = min(x, limit)
        total = _fin(total + t['sign'] * x, 'signed sum')
    return total


def _interest(snap, p, kind):
    f = p['interest_facilities']
    x = _flow(snap, f'interest_{kind}', f, p['window_months'])
    if p['include_commitment_fees']:
        x += _flow(snap, f'commitment_fee_{kind}', f, p['window_months'])
    return x


def _principal(snap, p, kind):
    f = p['interest_facilities']
    return (_flow(snap, f'scheduled_principal_{kind}', f, p['window_months'])
            + _flow(snap, f'maturity_principal_{kind}', f, p['window_months']))


def _revolver_block(snap, basis):
    st = snap.stock(basis)
    if not st['defined']:
        raise _Undefined(f'revolvers: stock {st["reason"]}')
    block = st.get('revolvers')
    if block is None:
        raise _Undefined(f'measurement schema {snap.content.get("schema")} has no revolver stocks')
    return block


def _selected(block, sel):
    """Selected revolvers; an explicitly listed id that is absent is never replaced."""
    ids = sorted(block) if sel == 'all' else list(sel)
    missing = [k for k in ids if k not in block]
    if missing:
        raise _Undefined(f'selected revolver(s) {missing} not present in the measurement')
    bad = [k for k in ids if block[k]['reconstruction'] != 'verified']
    if bad:
        raise _Undefined(f'revolver reconstruction not verified for {bad}: '
                         f'{"; ".join(str(block[k]["reason"]) for k in bad)}')
    return ids


def liquidity(cov, snap, basis):
    """CV5 minimum liquidity (CD9, CD26): unrestricted cash plus eligible verified undrawn
    availability where the definition counts it and its use is unrestricted. A contractual
    quantity, not executable funding capacity (TD27)."""
    p = cov['profile']
    st = snap.stock(basis)
    if not st['defined']:
        raise _Undefined(f'cash: stock {st["reason"]}')
    cash = st['cash']
    detail = dict(cash=cash, counted_undrawn=0.0, excluded_undrawn=0.0, excluded_reason=None)
    if p['include_undrawn'] == 'eligible_available':
        block = _revolver_block(snap, basis)
        ids = _selected(block, p['revolvers'])
        undrawn = sum(block[k]['eligible_available'] for k in ids)
        if p['undrawn_permitted_use'] == 'unrestricted':
            detail['counted_undrawn'] = undrawn
        else:
            detail.update(excluded_undrawn=undrawn,
                          excluded_reason='restricted availability excluded from unrestricted '
                                          'liquidity (CD26)')
        detail['revolvers'] = ids
    return _fin(cash + detail['counted_undrawn'], 'liquidity'), detail


def activation(cov, snap, basis):
    """CV5 springing activation on the bound snapshot of M and the covenant's stated basis
    (CD7); decimal comparison of drawn principal against threshold x commitment (CD23).
    Returns dict(state=ACTIVE|INACTIVE|UNDETERMINED, ...)."""
    a = cov['activation']
    out = dict(state=None, measure=a['measure'], operator=a['operator'],
               threshold=a['threshold'], drawn=None, commitment=None, utilisation=None,
               reason=None)
    try:
        block = _revolver_block(snap, basis)
        ids = _selected(block, a['revolvers'])
    except _Undefined as e:
        out.update(state='UNDETERMINED', reason=e.reason)
        return out
    with localcontext(_DEC):
        drawn = sum((Decimal(repr(block[k]['drawn'])) for k in ids), Decimal(0))
        commit = sum((Decimal(repr(block[k]['commitment'])) for k in ids), Decimal(0))
        t = Decimal(repr(a['threshold']))
        out.update(drawn=_float(drawn), commitment=_float(commit), revolvers=ids)
        if a['measure'] == 'revolver_drawn':
            ref = t
        elif commit == 0:
            if drawn > 0:
                out.update(state='UNDETERMINED', reason='positive drawn principal with zero '
                                                        'commitment (not reconciled)')
            elif a['zero_commitment'] is None:
                out.update(state='UNDETERMINED', reason='utilisation 0/0 is undefined and the '
                                                        'contract states no zero-commitment '
                                                        'treatment')
            else:
                out.update(state=a['zero_commitment'].upper(),
                           reason='contract-stated zero-commitment treatment')
            return out
        else:
            ref = t * commit
            out['utilisation'] = _float(drawn / commit)
        on = drawn > ref if a['operator'] == '>' else drawn >= ref
    out['state'] = 'ACTIVE' if on else 'INACTIVE'
    return out


def components(cov, snap, basis):
    """(numerator, denominator, due_counterpart) for ratios; (value, None, None) for levels."""
    m, p = cov['metric'], cov['profile']
    if m in ('gross_leverage', 'net_leverage'):
        debt = _item(snap, basis, dict(item='funded_debt', facilities=p['debt_facilities']))
        if m == 'net_leverage':
            cash = _item(snap, basis, dict(item='cash'))
            cap = p['cash_netting_cap']
            debt -= cash if cap is None else min(cash, cap)
        return debt, _item(snap, basis, dict(item='ebitda')), None
    if m in ('interest_coverage', 'debt_service_coverage'):
        paid = p['interest_basis'] == 'cash_paid'
        den = _interest(snap, p, 'paid' if paid else 'due')
        due = _interest(snap, p, 'due') if paid else None
        if m == 'debt_service_coverage':
            pk = p['principal_basis']
            den += _principal(snap, p, pk)
            if paid or pk == 'paid':
                due = (_interest(snap, p, 'due') + _principal(snap, p, 'due'))
        return _item(snap, basis, dict(item='ebitda')), den, due
    if m == 'minimum_ebitda':
        return _item(snap, basis, dict(item='ebitda')), None, None
    if m == 'minimum_liquidity':
        return liquidity(cov, snap, basis)[0], None, None
    if m == 'defined_level':
        return _side(snap, basis, p['value']), None, None
    return _side(snap, basis, p['numerator']), _side(snap, basis, p['denominator']), None


def classify(cov, n, d, due):
    """Domain class and the outcome that applies to it: 'compare', 'fail', 'pass',
    'not_applicable' or None (domain undefined). Never divides."""
    fam = family(cov['metric'])
    stated = dict(cov.get('domain') or {})

    def rule(cls, default):
        return cls, stated.get(cls, default)
    if fam == 'level':
        return 'normal', 'compare'
    if fam == 'leverage':
        if d <= 0:
            return rule('nonpositive_ebitda_positive_debt', 'fail') if n > 0 else \
                rule('nonpositive_ebitda_nonpositive_debt', None)
        if n <= 0:
            return rule('nonpositive_numerator', 'compare')     # net cash: m <= 0, compared
        return 'normal', 'compare'
    if fam == 'coverage':
        if d < 0:
            return 'negative_denominator', None
        if d == 0:
            if due is not None and due > 0:
                return rule('zero_paid_with_amounts_due', None)
            return rule('no_obligation', None)
        if n <= 0:
            return rule('nonpositive_numerator', 'compare')     # m <= 0 < t: fails
        return 'normal', 'compare'
    if d == 0:
        return 'denominator_zero', stated['denominator_zero']
    if d < 0:
        return 'denominator_negative', stated['denominator_negative']
    return 'normal', 'compare'


def _round(x, rounding):
    if rounding is None:
        return Decimal(repr(x))
    q = Decimal(1).scaleb(-rounding['decimals'])
    with localcontext(_DEC):
        return Decimal(repr(x)).quantize(q, rounding=_METHODS[rounding['method']])


def _float(x):
    """Decimal -> float, or None when the value is not representable (overflow)."""
    f = float(x)
    return f if math.isfinite(f) else None


def _sanitize(rec):
    """Safety net: no NaN or infinity is ever emitted; unrepresentable diagnostics become
    None and are listed. The determination itself is never changed here."""
    bad = list(rec.get('unrepresentable') or [])

    def walk(d, prefix):
        for k, v in list(d.items()):
            if isinstance(v, float) and not math.isfinite(v):
                d[k] = None
                bad.append(prefix + k)
            elif isinstance(v, dict):
                walk(v, prefix + k + '.')
    walk(rec, '')
    rec['unrepresentable'] = sorted(set(bad))
    return rec


def _holds(op, a, b):
    return {'<=': a <= b, '<': a < b, '>=': a >= b, '>': a > b}[op]


def required_cure(cov, n, d, metric_value, threshold, outcome):
    """CD10a record of the cure amount; never a cash flow. Distinguishes the boundary
    amount from a sufficient amount and is undefined when sufficiency cannot be shown."""
    ec = cov['equity_cure']
    if not ec.get('allowed') or outcome != 'FAIL':
        return None
    mech, m, op = ec['mechanic'], cov['metric'], cov['operator']
    out = dict(mechanic=mech, boundary_amount=None, boundary_sufficient=None,
               amount_within_cap=None, reason=None)
    if cov['rounding'] is not None:
        out['reason'] = 'rounding: sufficiency of an amount is not established'
        return out
    t = threshold
    x = None
    if mech == 'ebitda_deemed':
        if m in ('gross_leverage', 'net_leverage') and n > 0:
            x = n / t - d
        elif m in ('interest_coverage', 'debt_service_coverage') and d is not None and d > 0:
            x = t * d - n
        elif m == 'minimum_ebitda' and metric_value is not None:
            x = t - metric_value
        else:
            out['reason'] = 'cure mechanic not defined for this metric or domain'
    else:
        if m == 'gross_leverage' and d is not None and d > 0:
            x = n - t * d
        else:
            out['reason'] = 'debt-repayment cure defined only for gross leverage with ' \
                            'positive EBITDA'
    if x is None:
        return out
    if not math.isfinite(x):
        out['reason'] = 'boundary amount not finite'
        return out
    strict = op in ('<', '>')
    out['boundary_amount'] = x
    out['boundary_sufficient'] = not strict
    cap = ec.get('max_amount')
    if cap is None:
        out['amount_within_cap'] = True
    else:
        out['amount_within_cap'] = (x < cap) if strict else (x <= cap)
    return out


def threshold_for(cov, measurement_date, test_date):
    th = cov['threshold']
    key = measurement_date if th['keyed_by'] == 'measurement_date' else test_date
    value = None
    for s in th['schedule']:
        if s['start'] <= key:
            value = s['value']
    return value


def evaluate(cov, snap, basis, threshold):
    """Determination of one test on one bound snapshot. Returns a plain dict; status is
    'determined' (outcome PASS/FAIL), 'not_testable', 'domain_undefined' or
    'not_applicable'."""
    rec = dict(status=None, outcome=None, domain_class=None, numerator=None, denominator=None,
               metric=None, compared_metric=None, threshold=threshold, headroom_abs=None,
               headroom_rel=None, knife_edge=False, ebitda_cushion=None, reason=None,
               cure_required=None, metric_not_finite=False, unrepresentable=[])
    if threshold is None:
        rec.update(status='not_applicable', reason='no threshold in force')
        return rec
    try:
        n, d, due = components(cov, snap, basis)
        _fin(n, 'numerator')
        if d is not None:
            _fin(d, 'denominator')
        if due is not None:
            _fin(due, 'amounts due')
    except _Undefined as e:
        rec.update(status='not_testable', reason=e.reason)
        return rec
    rec.update(numerator=n, denominator=d)
    if cov['metric'] == 'minimum_liquidity':
        rec['liquidity'] = liquidity(cov, snap, basis)[1]
    cls, how = classify(cov, n, d, due)
    rec['domain_class'] = cls
    if how is None:
        rec.update(status='domain_undefined', reason=f'domain class {cls} (contract states no '
                                                     'outcome)')
        return rec
    if how == 'not_applicable':
        rec.update(status='not_applicable', reason=f'contract: not applicable when {cls}')
        return rec
    if how in ('fail', 'pass'):
        rec.update(status='determined', outcome=how.upper(),
                   reason=f'contract/domain rule for {cls}')
        rec['cure_required'] = required_cure(cov, n, d, None, threshold, rec['outcome'])
        return _sanitize(rec)
    m = n if d is None else n / d
    if math.isnan(m):                                   # never classified by sign
        rec.update(status='not_testable', reason='metric is not a number')
        return _sanitize(rec)
    if not math.isfinite(m):
        # a tiny positive denominator overflows binary floating point: the ratio is
        # unbounded, the outcome follows its sign; no headroom or cushion is reported.
        up = m > 0
        ok = (not up) if direction(cov) == 'maximum' else up
        rec.update(status='determined', outcome='PASS' if ok else 'FAIL',
                   reason='metric not finite in binary floating point (denominator near zero)',
                   metric_not_finite=True)
        rec['cure_required'] = required_cure(cov, n, d, None, threshold, rec['outcome'])
        return _sanitize(rec)
    c = _round(m, cov['rounding'])
    t = Decimal(repr(threshold))
    ok = _holds(cov['operator'], c, t)
    with localcontext(_DEC):
        head = (t - c) if direction(cov) == 'maximum' else (c - t)
        rel = head / t if threshold > 0 else None
        gap = abs(Decimal(repr(m)) - t)
    unrep = []
    for name, v in (('compared_metric', c), ('headroom_abs', head), ('headroom_rel', rel)):
        if v is not None and _float(v) is None:
            unrep.append(name)
    rec.update(status='determined', outcome='PASS' if ok else 'FAIL', metric=m,
               compared_metric=_float(c), headroom_abs=_float(head),
               headroom_rel=_float(rel) if rel is not None else None,
               knife_edge=gap <= Decimal('1e-9') * max(Decimal(1), abs(t)),
               unrepresentable=unrep)
    if cov['metric'] in ('gross_leverage', 'net_leverage') and n > 0 and d > 0:
        cushion = 1.0 - (n / threshold) / d
        rec['ebitda_cushion'] = cushion if math.isfinite(cushion) else None
    elif cov['metric'] in ('gross_leverage', 'net_leverage') and n <= 0:
        rec['ebitda_cushion'] = 'unconstrained'
    rec['cure_required'] = required_cure(cov, n, d, m, threshold, rec['outcome'])
    return _sanitize(rec)


__all__ = ['activation', 'classify', 'components', 'evaluate', 'liquidity', 'required_cure',
           'threshold_for']
