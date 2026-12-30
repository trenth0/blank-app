"""Lender cash-flow ledger, IRR and NPV (AASC-08, attachment 11). AASC-LENDER-3 (review R03, R04;
FEE-1 closing discount and fees).

The ledger is READ from the canonical engine's facility rows; it never changes a cash flow. Sign
convention: lender view, outflows negative, inflows positive; period t = engine forecast year t
(annual), period 0 = closing. Perspectives:
  facility_total[f]   100% of facility f (all holders)
  lender_facility[f]  the modelled lender's participation in facility f (= lender_share x total)
  lender_total        the modelled lender across all facilities (= sum of lender_facility)
Original and replacement facilities are separate positions.

Components per period: initial funding (period 0, original facilities), additional funding
(revolver draws and replacement funding), cash interest and fees RECEIVED (due minus unpaid),
principal received (amortization, revolver paydown, sweep, maturity repayment from cash,
maturity repayment by refinancing at par), recovery (default year, undiscounted, F6) and, only
under the explicit book_value_at_horizon treatment, a terminal BOOK MARK at the horizon: a
valuation convention, never a repayment or receipt. PIK interest is capitalised and is NOT cash
(memo line). OID and upfront fees (credit_engine/closing.py) are the component
closing_discount_and_fees at period 0: initial_funding stays at par and the two net to the cash the
lender really funded, which is what the IRR, NPV and cash multiples use. The component is present
only when the contract has them. Period flows within the engine's own tolerance (1e-9 USD m)
of zero are netting noise: they are set to zero and disclosed (noise_zeroed).

IRR (R03): the annual rate r > -1 solving sum_t c_t (1 + r)^-t = 0 on the period-indexed flows.
Only EXACT zero flows are zero inside irr(). One sign change: exactly one root (Descartes), found
by sign bisection in u = ln v = -ln(1 + r) with log-space scaled evaluation (relative precision
in v, no overflow), r = expm1(-u). Two or more sign changes: the number of DISTINCT positive roots
is counted EXACTLY by a Sturm sequence in rational arithmetic; roots are isolated by exact
counting and refined by log-space sign bisection (odd multiplicity) or exact counting (even
multiplicity). EVERY reported rate must pass the scaled residual check (NUMERICAL_ENVELOPE);
otherwise the path is numerical_failure (counted, never complete_loss or no_root). complete_loss
(-100% by convention) requires outflows with NO receipt at all. Gross cash multiples (R04) come
from the reconciled component totals, not from netted period flows.
"""
import math
from fractions import Fraction

from ...risk.aggregate import quantile, undefined, value
from ...waterfall import PRINCIPAL_RECEIVED
from .baseline import AascCreditError

LENDER_METHODOLOGY_VERSION = 'AASC-LENDER-3'
TERMINAL_TREATMENTS = ('unresolved', 'book_value_at_horizon')
TERMINAL_TEXT = dict(
    unresolved='claims still outstanding at the horizon are UNRESOLVED: the path has no IRR, NPV '
               'or net cash result (counted as unresolved_terminal_claim); nothing is assumed '
               'about refinancing, sale or recovery after the horizon',
    book_value_at_horizon='claims still outstanding at the horizon are valued at their book '
                          'amount (closing principal including capitalised PIK, plus any unpaid '
                          'interest and fees) at the horizon: an analyst VALUATION CONVENTION, '
                          'not a modelled repayment, refinancing, sale or recovery')
DEFINED = ('unique', 'unique_nonconventional', 'complete_loss')
NOISE = 1e-9                # USD m = credit_engine.facilities.TOLERANCE (engine's own tolerance)
CHECK_RTOL = 1e-9
BISECT_ITER = 200
SETTINGS_KEYS = ('terminal_claims', 'discount_rate', 'hurdle_rate', 'risk', 'parity_audit')


def validate_return_settings(settings):
    """terminal_claims is REQUIRED (no default treatment of unresolved claims). discount_rate and
    hurdle_rate are optional; when absent the dependent metrics are 'not_requested'. risk: the
    V0.5 risk settings (confidence, bootstrap, ...). parity_audit: 'all' or an integer >= 1 (the
    first k paths are re-run through the unchanged public forecast_contract entry point)."""
    from ...risk.uncertainty import RiskSettingsError, validate_settings
    s = dict(settings or {})
    unknown = set(s) - set(SETTINGS_KEYS)
    if unknown:
        raise AascCreditError(f'unknown settings: {sorted(unknown)}')
    p = []
    if s.get('terminal_claims') not in TERMINAL_TREATMENTS:
        p.append(f'terminal_claims must be stated explicitly: one of {list(TERMINAL_TREATMENTS)}')
    for k in ('discount_rate', 'hurdle_rate'):
        v = s.get(k)
        if v is not None and (not isinstance(v, (int, float)) or isinstance(v, bool) or
                              not math.isfinite(v) or v <= -1 or v > 10):
            p.append(f'{k} must be a finite annual rate in (-1, 10] or omitted')
    audit = s.get('parity_audit', 'all')
    if audit != 'all' and (type(audit) is not int or audit < 1):
        p.append("parity_audit must be 'all' or an integer >= 1")
    try:
        risk = validate_settings(s.get('risk'))
    except RiskSettingsError as exc:
        p.append(f'risk settings: {exc}')
        risk = None
    if p:
        raise AascCreditError(p)
    return dict(terminal_claims=s['terminal_claims'],
                discount_rate=None if s.get('discount_rate') is None else float(s['discount_rate']),
                hurdle_rate=None if s.get('hurdle_rate') is None else float(s['hurdle_rate']),
                risk=risk, parity_audit=audit)


# ------------------------------------------------------------------ IRR / NPV
EPS = 2.0 ** -52
RESIDUAL_TOL = 1e-9          # |sum c_t w_t| / sum |c_t| w_t at the reported rate
MAX_ABS_FLOW = 1e15          # USD m; larger flows are outside the supported envelope
NUMERICAL_ENVELOPE = (
    'finite flows with |c_t| <= 1e15 USD m; a rate is reported only if the float value r passes '
    'the scaled residual check |sum c_t (1+r)^-t| <= 1e-9 x sum |c_t| (1+r)^-t, evaluated in log '
    'space (no overflow or underflow); roots whose float representation fails the check (in '
    'practice 1 + r below about 1e-7, i.e. r within 1e-7 of -100%) are numerical_failure, never '
    'complete_loss or no_root')


def _logw(n, r):
    """log of (1 + r)^-t for t = 0..n-1 (r > -1)."""
    L = math.log1p(r)
    return [-t * L for t in range(n)]


def _scaled(flows, r):
    """(sum c_t w_t, sum |c_t| w_t) / exp(M), with w_t = (1 + r)^-t and M the largest log weight
    among non-zero flows, so the dominating terms are O(1): no overflow or underflow."""
    ex = _logw(len(flows), r)
    idx = [t for t, c in enumerate(flows) if c != 0.0]
    if not idx:
        return 0.0, 0.0, 0.0
    m = max(ex[t] for t in idx)
    num = math.fsum(flows[t] * math.exp(ex[t] - m) for t in idx)
    den = math.fsum(abs(flows[t]) * math.exp(ex[t] - m) for t in idx)
    return num, den, m


def residual(flows, r):
    """Scaled NPV residual of a reported rate (0 = exact root), or None if r is not > -1."""
    if not (isinstance(r, float) and math.isfinite(r) and r > -1.0):
        return None
    num, den, _ = _scaled(flows, r)
    return abs(num) / den if den > 0 else None


def npv(flows, rate):
    """sum_t c_t / (1 + rate)^t (period 0 undiscounted), evaluated in log space. Raises
    ValueError if the rate is outside (-1, inf) or the value is not representable."""
    if not (isinstance(rate, (int, float)) and not isinstance(rate, bool) and
            math.isfinite(rate) and rate > -1):
        raise ValueError('rate must be a finite number > -1')
    if any(not isinstance(c, (int, float)) or not math.isfinite(c) for c in flows):
        raise ValueError('non-finite cash flow')
    num, den, m = _scaled([float(c) for c in flows], float(rate))
    if den == 0.0:
        return 0.0
    try:
        out = num * math.exp(m) if m <= 700 else num * math.exp(700) * math.exp(m - 700)
    except OverflowError:
        raise ValueError('NPV is not representable as a float at this rate') from None
    if not math.isfinite(out):
        raise ValueError('NPV is not representable as a float at this rate')
    return out


def _sign_changes(c):
    s = [x for x in c if x != 0.0]
    return sum(1 for a, b in zip(s, s[1:]) if (a < 0) != (b < 0))


def _peval(coef, v):
    """Horner evaluation of sum coef[t] v^t."""
    acc = 0 * v
    for c in reversed(coef):
        acc = acc * v + c
    return acc


def _trim(p):
    while len(p) > 1 and p[-1] == 0:
        p = p[:-1]
    return p


def _rem(a, b):
    """Remainder of polynomial a / b (ascending coefficients, Fractions)."""
    a = list(a)
    db = len(b) - 1
    while len(a) - 1 >= db and any(x != 0 for x in a):
        if a[-1] == 0:
            a.pop()
            continue
        f = a[-1] / b[-1]
        shift = len(a) - 1 - db
        for i, c in enumerate(b):
            a[shift + i] -= f * c
        a.pop()
    return _trim(a or [Fraction(0)])


def _sturm(p):
    seq = [p, _trim([i * c for i, c in enumerate(p)][1:] or [Fraction(0)])]
    while len(seq[-1]) > 1 or seq[-1][0] != 0:
        r = _rem(seq[-2], seq[-1])
        if all(x == 0 for x in r):
            break
        seq.append([-x for x in r])
    return seq


def _variations(vals):
    s = [x for x in vals if x != 0]
    return sum(1 for a, b in zip(s, s[1:]) if (a < 0) != (b < 0))


def _count(seq, a, b):
    """Distinct real roots in (a, b] (a not a root)."""
    return _variations([_peval(q, a) for q in seq]) - _variations([_peval(q, b) for q in seq])


def _bounds(p):
    """Exact rational bracket (lo, hi) containing every positive root of p (p[0] != 0): Cauchy
    bound hi = 2 (1 + max |p_i / p_n|), and lo = half the reciprocal bound."""
    mx_hi = max(abs(c) for c in p[:-1])
    mx_lo = max(abs(c) for c in p[1:])
    hi = 2 * (1 + mx_hi / abs(p[-1]))
    lo = abs(p[0]) / (abs(p[0]) + mx_lo) / 2
    return lo, hi


def _scaled_u(c, u):
    idx = [t for t, x in enumerate(c) if x != 0.0]
    m = max(t * u for t in idx)
    return (math.fsum(c[t] * math.exp(t * u - m) for t in idx),)


def _sign_at_u(c, u):
    num = _scaled_u(c, u)[0]
    return (num > 0) - (num < 0)


def _bisect_u(c, ulo, uhi, slo):
    """Sign bisection in u = ln v on [ulo, uhi] with sign slo at ulo; relative precision in v."""
    for _ in range(400):
        mid = 0.5 * (ulo + uhi)
        if mid <= ulo or mid >= uhi:
            break
        s = _sign_at_u(c, mid)
        if s == 0:
            return mid
        if s == slo:
            ulo = mid
        else:
            uhi = mid
        if uhi - ulo <= 2 * EPS * max(1.0, abs(mid)):
            break
    return 0.5 * (ulo + uhi)


def _ln(fr):
    """Natural log of a positive Fraction without float overflow."""
    n, d = fr.numerator, fr.denominator
    return (math.log(n) if n < 2 ** 1000 else math.log(n >> (n.bit_length() - 64)) +
            (n.bit_length() - 64) * math.log(2)) - \
        (math.log(d) if d < 2 ** 1000 else math.log(d >> (d.bit_length() - 64)) +
         (d.bit_length() - 64) * math.log(2))


class _NumericalFailure(Exception):
    """Internal: a bounded numerical procedure could not complete; reported as
    numerical_failure, never as an unexpected exception."""


MAX_ISOLATION_STEPS = 10_000
MAX_IRR_PERIODS = 200            # longer flow vectors are outside the exact-counting envelope


def _split(p, a, b):
    """A rational split point strictly inside (a, b) that is NOT a root of p: the geometric mean
    first when the interval spans more than a factor 4 (log-space bisection), then distinct
    dyadic points a + (b - a) i / 2^j; p has finitely many roots, so a point is always found
    (bounded by MAX_ISOLATION_STEPS candidates)."""
    tried = 0
    if b > 4 * a:
        try:
            g = Fraction(math.exp(0.5 * (_ln(a) + _ln(b))))
        except (OverflowError, ValueError):
            g = None
        if g is not None and a < g < b:
            tried += 1
            if _peval(p, g) != 0:
                return g
    for j in range(1, 64):
        for i in range(1, 2 ** j, 2):
            m = a + (b - a) * Fraction(i, 2 ** j)
            tried += 1
            if tried > MAX_ISOLATION_STEPS:
                raise _NumericalFailure('no non-root split point found within the bound')
            if _peval(p, m) != 0:
                return m
    raise _NumericalFailure('no non-root split point found')


def _roots_u(c):
    """Distinct positive roots of sum c_t v^t as u = ln v, isolated by EXACT Sturm counting in
    rational arithmetic; each isolated root is refined by log-space sign bisection when the
    polynomial changes sign across it, otherwise (even multiplicity) by exact Sturm counting."""
    p = [Fraction(x) for x in c]
    while p and p[0] == 0:
        p = p[1:]
    p = _trim(p)
    if len(p) < 2:
        return []
    seq = _sturm(p)
    lo, hi = _bounds(p)
    total = _count(seq, lo, hi)
    if total == 0:
        return []
    stack, isolated, steps = [(lo, hi)], [], 0
    while stack:
        steps += 1
        if steps > MAX_ISOLATION_STEPS:
            raise _NumericalFailure('root isolation did not finish within its step bound')
        a, b = stack.pop()
        k = _count(seq, a, b)
        if k == 0:
            continue
        if k == 1:
            isolated.append((a, b))
            continue
        mid = _split(p, a, b)
        stack += [(a, mid), (mid, b)]
    out = []
    for a, b in isolated:
        sa, sb = _peval(p, a), _peval(p, b)
        if sb == 0:
            out.append(_ln(b))
            continue
        if (sa > 0) != (sb > 0):          # odd multiplicity: fast float bisection in u
            out.append(_bisect_u([float(x) for x in c], _ln(a), _ln(b), 1 if sa > 0 else -1))
            continue
        for i in range(401):               # even multiplicity: exact counting
            if b / a - 1 <= 4 * EPS:
                break
            if i == 400:
                raise _NumericalFailure('even-multiplicity root refinement did not converge')
            m = (a + b) / 2
            if _peval(p, m) == 0:
                a = b = m
                break
            if _count(seq, a, m) >= 1:
                b = m
            else:
                a = m
        out.append(_ln((a + b) / 2))
    return sorted(out)


def _rate(u):
    """r = 1/v - 1 = e^-u - 1 without cancellation."""
    return math.expm1(-u)


def _validated(c, u):
    """(rate, residual) if the float rate is a valid root of the flows, else (None, residual)."""
    try:
        r = _rate(u)
    except OverflowError:
        return None, None
    if not math.isfinite(r) or r <= -1.0:
        return None, None
    res = residual(c, r)
    return (r if res is not None and res <= RESIDUAL_TOL else None), res


def irr(flows):
    """IRR of period-indexed (annual NET) flows with an explicit status (module doc and
    NUMERICAL_ENVELOPE). Only EXACT zeros are treated as zero. This function sees only the
    netted pattern: it never asserts complete loss or no position (that needs the gross
    components, see classify); flows with no negative period are no_net_outflow, flows with no
    positive period no_net_inflow, all-zero flows no_flows. Any bounded numerical procedure that
    cannot complete gives numerical_failure, never an unexpected exception."""
    try:
        return _irr(flows)
    except (_NumericalFailure, OverflowError, ZeroDivisionError, ValueError, MemoryError) as exc:
        return dict(status='numerical_failure', irr=None, roots=[], sign_changes=None,
                    residual=None, reason=f'numerical procedure did not complete: {exc}')


def _irr(flows):
    c = list(flows)
    if any(not isinstance(x, (int, float)) or isinstance(x, bool) or not math.isfinite(x)
           for x in c):
        return dict(status='numerical_failure', irr=None, roots=[], sign_changes=None,
                    residual=None, reason='non-finite or non-numeric cash flow')
    c = [float(x) for x in c]
    if any(abs(x) > MAX_ABS_FLOW for x in c) or len(c) > MAX_IRR_PERIODS:
        return dict(status='numerical_failure', irr=None, roots=[], sign_changes=None,
                    residual=None, reason='cash flows outside the supported envelope (|c| <= 1e15 '
                                          f'USD m, at most {MAX_IRR_PERIODS} periods)')
    out_ = any(x < 0 for x in c)
    in_ = any(x > 0 for x in c)
    sc = _sign_changes(c)
    base = dict(sign_changes=sc)
    if not out_ and not in_:
        return dict(base, status='no_flows', irr=None, roots=[], residual=None,
                    reason='every annual net flow is zero')
    if not out_:
        return dict(base, status='no_net_outflow', irr=None, roots=[], residual=None,
                    reason='no annual net flow is negative: the netted IRR has no root')
    if not in_:
        return dict(base, status='no_net_inflow', irr=None, roots=[], residual=None,
                    reason='no annual net flow is positive: the netted IRR has no root')
    if sc == 1:
        nz = [i for i, x in enumerate(c) if x != 0.0]
        lo, hi = _bounds([Fraction(c[i]) for i in range(nz[0], nz[-1] + 1)])
        u = _bisect_u(c, _ln(lo), _ln(hi), 1 if c[nz[0]] > 0 else -1)
        r, res = _validated(c, u)
        if r is None:
            return dict(base, status='numerical_failure', irr=None, roots=[], residual=res,
                        reason='the unique root is not representable as a float rate within the '
                               'residual tolerance (' + NUMERICAL_ENVELOPE + ')')
        return dict(base, status='unique', irr=r, roots=[r], residual=res, reason=None)
    us = _roots_u(c)
    if not us:
        return dict(base, status='no_root', irr=None, roots=[], residual=None,
                    reason='non-conventional flows with no rate r > -1 giving NPV = 0 (exact '
                           'Sturm count)')
    checked = [_validated(c, u) for u in us]
    if any(r is None for r, _ in checked):
        return dict(base, status='numerical_failure', irr=None, roots=[],
                    residual=max((x for _, x in checked if x is not None), default=None),
                    reason=f'{len(us)} root(s) counted exactly, but at least one is not '
                           'representable as a float rate within the residual tolerance')
    roots = sorted(r for r, _ in checked)
    res = max(x for _, x in checked)
    if len(roots) == 1:
        return dict(base, status='unique_nonconventional', irr=roots[0], roots=roots,
                    residual=res, reason='non-conventional flows with exactly one root (exact '
                                         'Sturm count)')
    return dict(base, status='multiple_roots', irr=None, roots=roots, residual=res,
                reason=f'{len(roots)} distinct rates give NPV = 0: the IRR is undefined')


def classify(components, flows, resolved):
    """Economic return status of one lender position (AASC-IV-R10). complete_loss and
    no_position are decided from the reconciled GROSS components, never from the netted annual
    pattern: no_position = nothing funded, nothing received and no terminal mark (exact zeros);
    complete_loss = something funded and NO receipt and no terminal mark at all (-100% by
    convention). Otherwise the netted annual flows go to irr(); its pattern statuses
    no_net_inflow / no_net_outflow / no_flows mean the NETTED IRR has no root although gross
    receipts / funding exist - they are not total losses or absent positions."""
    if not resolved:
        return dict(status='unresolved_terminal_claim', irr=None, roots=[], sign_changes=None,
                    residual=None,
                    reason='claims outstanding at the horizon under the unresolved treatment')
    f = math.fsum
    funded = -(f(components['initial_funding']) + f(components['additional_funding'])
               + f(components.get('closing_discount_and_fees', ())))
    receipts = (f(components['cash_interest_and_fees']) + f(components['principal_received'])
                + f(components['recovery']))
    mark = f(components['terminal_book_mark'])
    gross = dict(funded=funded, receipts=receipts, terminal_book_mark=mark)
    if funded == 0.0 and receipts == 0.0 and mark == 0.0:
        return dict(status='no_position', irr=None, roots=[], sign_changes=None, residual=None,
                    gross=gross, reason='no lender funding and no receipt (zero participation)')
    if funded > 0.0 and receipts == 0.0 and mark == 0.0:
        return dict(status='complete_loss', irr=-1.0, roots=[], sign_changes=None, residual=None,
                    gross=gross, reason=f'funded {funded} USD m with no receipt at all: -100% by '
                                        'convention')
    r = irr(flows)
    r['gross'] = gross
    if r['status'] in ('no_net_inflow', 'no_net_outflow', 'no_flows'):
        r['reason'] = (r['reason'] + f' (annual netting of gross funding {funded} and gross '
                       f'receipts {receipts} USD m; not a complete loss or an absent position)')
    return r


# ------------------------------------------------------------------ threshold policy
def threshold_side(flows, status, rate):
    """'below' / 'at' / 'above': position of the path IRR relative to a threshold rate (0 for
    negative-return counts, the hurdle for hurdle counts) under the explicit boundary policy
    (AASC-IV-R08): the IRR is AT the threshold when the threshold itself passes the same scaled
    residual test used to accept a root, |NPV(rate)| <= 1e-9 x sum |c_t| (1+rate)^-t, i.e. the
    threshold is numerically indistinguishable from a root; otherwise the side is decided by
    the sign of the scaled NPV at the threshold (for a simple root, rates above the root give
    the sign of the lowest-period non-zero flow), never by rounding the reported rate. A
    double root (no sign change) falls back to comparing the validated float rate."""
    st, r = status['status'], status['irr']
    if st == 'complete_loss':
        return 'below'
    num, den, _ = _scaled([float(x) for x in flows], float(rate))
    if den > 0 and abs(num) <= RESIDUAL_TOL * den:
        return 'at'
    nz = [x for x in flows if x != 0.0]
    low, high = nz[0], nz[-1]
    if (low > 0) != (high > 0):                     # the unique root is simple
        above_root = (num > 0) == (low > 0)
        return 'below' if above_root else 'above'
    return 'below' if r < rate else 'above'


def value_side(x, scale):
    """'below' / 'at' / 'above' zero for an amount with the same relative band (1e-9 x scale)."""
    if abs(x) <= RESIDUAL_TOL * scale:
        return 'at'
    return 'below' if x < 0 else 'above'


# ------------------------------------------------------------------ ledger
def _flows_from_rows(frows, H, share_mult, default_year, closing=None):
    """Component arrays (length H + 1) for one facility's rows; share_mult = lender share or 1."""
    z = lambda: [0.0] * (H + 1)  # noqa: E731
    comp = dict(initial_funding=z(), additional_funding=z(), cash_interest_and_fees=z(),
                principal_received=z(), recovery=z(), terminal_book_mark=z(),
                pik_capitalised_memo=z(), cash_interest_due_memo=z(), fees_due_memo=z(),
                unpaid_interest_and_fees_memo=z())
    first = frows[0]
    if int(first['created_year']) == 0:
        comp['initial_funding'][0] = -share_mult * float(first['opening_principal'])
    if closing:
        comp['closing_discount_and_fees'] = z()
        comp['closing_discount_and_fees'][0] = share_mult * (closing['oid'] + closing['upfront_fee'])
    for r in frows:
        t = int(r['year'])
        comp['additional_funding'][t] -= share_mult * (r['draw'] + r['funding'])
        comp['cash_interest_and_fees'][t] += share_mult * (r['cash_interest'] + r['commitment_fee']
                                                           - r['unpaid_interest'])
        comp['principal_received'][t] += share_mult * sum(r[k] for k in PRINCIPAL_RECEIVED)
        comp['pik_capitalised_memo'][t] += share_mult * r['pik_interest']
        comp['cash_interest_due_memo'][t] += share_mult * r['cash_interest']
        comp['fees_due_memo'][t] += share_mult * r['commitment_fee']
        comp['unpaid_interest_and_fees_memo'][t] += share_mult * r['unpaid_interest']
        if default_year is not None and t == default_year and r.get('recovery_value') is not None:
            comp['recovery'][t] += share_mult * r['recovery_value']
    return comp


CASH_COMPONENTS = ('initial_funding', 'closing_discount_and_fees', 'additional_funding', 'cash_interest_and_fees',
                   'principal_received', 'recovery', 'terminal_book_mark')


def _total(comp):
    H1 = len(comp['initial_funding'])
    return [math.fsum(comp[k][t] for k in CASH_COMPONENTS if k in comp) for t in range(H1)]


def _close(a, b):
    return abs(a - b) <= CHECK_RTOL * max(1.0, abs(a), abs(b))


def lender_ledger(result, outcome, H, terminal):
    """Ledger of one evaluated path (see module doc). Raises AssertionError if an identity fails
    (an internal inconsistency, never a data condition)."""
    default_year = outcome.default_year
    by_fac = {}
    for r in result.facility_rows:
        by_fac.setdefault(r['facility_id'], []).append(r)
    facilities = {}
    terminal_outstanding = 0.0
    for fid, fr in by_fac.items():
        share = float(fr[0]['lender_share'])
        charges = result.closing.get(fid)
        tot = _flows_from_rows(fr, H, 1.0, default_year, charges)
        lend = _flows_from_rows(fr, H, share, default_year, charges)
        last = fr[-1]
        claim = 0.0
        if default_year is None and int(last['year']) == H and not last['closed']:
            claim = float(last['closing_principal']) + float(last['unpaid_interest'])
        for comp, mult in ((tot, 1.0), (lend, share)):
            if terminal == 'book_value_at_horizon':
                comp['terminal_book_mark'][H] = mult * claim
        terminal_outstanding += share * claim
        # identities: lender = share x total, component by component; recovery = engine value
        for k in comp_keys(tot):
            for t in range(H + 1):
                if not _close(lend[k][t], share * tot[k][t]):
                    raise AssertionError(f'{fid} {k} period {t}: lender != share x facility')
        rec = sum(lend['recovery'])
        eng = sum(float(r['lender_recovery_value'] or 0.0) for r in fr
                  if default_year is not None and int(r['year']) == default_year)
        if not _close(rec, eng):
            raise AssertionError(f'{fid}: recovery does not reconcile to the engine')
        # principal roll-forward of the lender position, year by year
        for r in fr:
            lhs = share * float(r['closing_principal'])
            rhs = share * (float(r['opening_principal']) + r['draw'] + r['funding'] + r['pik_interest']
                           - sum(r[k] for k in PRINCIPAL_RECEIVED))
            if not _close(lhs, rhs):
                raise AssertionError(f'{fid} year {r["year"]}: principal roll-forward fails')
        facilities[fid] = dict(lender_share=share, created_year=int(fr[0]['created_year']),
                               cohort='replacement' if fr[0]['replaces'] else 'original',
                               total=tot, lender=lend,
                               terminal_claim_outstanding=share * claim)
    keys = [k for k in dict.fromkeys(k for f in facilities.values() for k in f['lender'])]
    lt = {k: [math.fsum(f['lender'][k][t] for f in facilities.values() if k in f['lender'])
              for t in range(H + 1)] for k in keys}
    # cross-check with the engine's own per-year lender totals
    for t in range(1, H + 1):
        got = (lt['cash_interest_and_fees'][t], lt['principal_received'][t], -lt['additional_funding'][t])
        want = [math.fsum(float(r[k]) for fr in by_fac.values() for r in fr if int(r['year']) == t)
                for k in ('lender_interest_received', 'lender_principal_received',
                          'lender_amount_funded')]
        if not all(_close(g, w) for g, w in zip(got, want)):
            raise AssertionError(f'year {t}: lender ledger does not reconcile to the engine rows')
    if not _close(-lt['initial_funding'][0], outcome.lender_opening_exposure):
        raise AssertionError('initial funding does not equal the lender opening exposure')
    resolved = not (terminal == 'unresolved' and terminal_outstanding > NOISE)
    raw = _total(lt)
    # period flows within the engine's own tolerance (1e-9 USD m) of zero are float noise from
    # netting (e.g. interest due - unpaid); they are set to 0 and disclosed, never silently
    zeroed = [t for t, x in enumerate(raw) if x != 0.0 and abs(x) <= NOISE]
    flows = [0.0 if t in zeroed else x for t, x in enumerate(raw)]
    return dict(flows=flows, components=lt, facilities=facilities, resolved=resolved,
                terminal_claim_outstanding=terminal_outstanding,
                noise_zeroed=dict(periods=zeroed, max_abs=max((abs(raw[t]) for t in zeroed),
                                                              default=0.0)),
                irr=classify(lt, flows, resolved),
                gross_multiple=gross_multiples(lt, resolved))


def gross_multiples(components, resolved=True):
    """GROSS cash multiples from the reconciled component totals (not from netted period flows):
    receipts_to_horizon = (cash interest and fees + principal + recovery) / (initial + additional
    funding, less any OID and upfront fees kept at closing), defined for every position with funding, a full-population statistic that excludes
    claims still outstanding; with_terminal_mark adds the terminal BOOK MARK (a valuation
    convention, not a receipt) and is defined only for resolved positions."""
    f = math.fsum
    funded = -(f(components['initial_funding']) + f(components['additional_funding'])
               + f(components.get('closing_discount_and_fees', ())))
    receipts = (f(components['cash_interest_and_fees']) + f(components['principal_received'])
                + f(components['recovery']))
    mark = f(components['terminal_book_mark'])
    if not funded > 0:
        return dict(funded=funded, receipts=receipts, terminal_book_mark=mark,
                    receipts_to_horizon=None, with_terminal_mark=None,
                    reason='no_position: nothing funded')
    return dict(funded=funded, receipts=receipts, terminal_book_mark=mark,
                receipts_to_horizon=receipts / funded,
                with_terminal_mark=(receipts + mark) / funded if resolved else None,
                reason=None)


def comp_keys(comp):
    return list(comp)


# ------------------------------------------------------------------ summaries
def _qci(sorted_vals, q, z):
    """Distribution-free (order-statistic, normal-approximated binomial) interval for quantile
    q: [x_(l), x_(u)] with l, u = n q -/+ z sqrt(n q (1 - q)), clipped to the sample."""
    n = len(sorted_vals)
    if n < 2:
        return undefined('fewer_than_two_values')
    half = z * math.sqrt(n * q * (1 - q))
    lo = max(0, int(math.floor(n * q - half)) - 1)
    hi = min(n - 1, int(math.ceil(n * q + half)))
    return value(dict(lower=sorted_vals[lo], upper=sorted_vals[hi],
                      method='order-statistic interval (normal approximation to the binomial)'))


def _finite_all(vals):
    return all(math.isfinite(x) for x in vals)


SAFE_DIRECT = 1e150      # below this magnitude the direct (pre-correction) reductions cannot overflow


def _dist(vals, z):
    """Distribution summary with overflow-safe reductions (AASC-IV-R09): values up to 1e150 in
    magnitude use the direct sums; larger finite values are normalised by the largest magnitude
    first (mean, standard error and interpolated quantiles computed on x / scale, then scaled
    back). A summary that is still not representable is reported unavailable with the reason;
    no value is ever dropped."""
    if not vals:
        return undefined('no_values')
    s = sorted(vals)
    n = len(s)
    if not _finite_all(s):
        return undefined(f'numerical_failure: {sum(1 for x in s if not math.isfinite(x))} of {n} '
                         'values are not finite')
    scale = max(abs(s[0]), abs(s[-1]))
    if scale <= SAFE_DIRECT:
        mean = math.fsum(s) / n
        se = (math.sqrt(math.fsum((x - mean) ** 2 for x in s) / (n - 1) / n) if n > 1 else None)
        qs = {q: quantile(s, q) for q in (0.05, 0.25, 0.5, 0.75, 0.95)}
    else:
        y = [x / scale for x in s]
        my = math.fsum(y) / n
        mean = my * scale
        se = (math.sqrt(math.fsum((x - my) ** 2 for x in y) / (n - 1) / n) * scale
              if n > 1 else None)
        qs = {q: quantile(y, q) * scale for q in (0.05, 0.25, 0.5, 0.75, 0.95)}
    if not math.isfinite(mean) or not all(math.isfinite(v) for v in qs.values()):
        return undefined('numerical_failure: the summary is not representable as floats')
    se_note = None
    if se is not None and not math.isfinite(se):
        se, se_note = None, 'numerical_failure: standard error not representable'
    return value(dict(count=n, mean=mean, mean_standard_error=se, standard_error_note=se_note,
                      min=s[0], p5=qs[0.05], p25=qs[0.25], median=qs[0.5], p75=qs[0.75],
                      p95=qs[0.95], max=s[-1], p5_interval=_qci(s, 0.05, z),
                      median_interval=_qci(s, 0.5, z), p95_interval=_qci(s, 0.95, z)))


def _prop(k, n, z, det):
    from ...risk.uncertainty import frequency
    if n == 0:
        return undefined('no_paths_in_denominator')
    return value(frequency(k, n, z, det, 10))


def _scope(count, n, what):
    """Population label: unconditional only when the statistic covers all N paths."""
    if count == n:
        return dict(conditional=False, denominator=count,
                    label=f'UNCONDITIONAL: all {n} paths')
    return dict(conditional=True, denominator=count,
                label=f'CONDITIONAL on {count} of {n} paths ({what}); not an unconditional '
                      'expected outcome of the full population')


def _npv_all(ledgers, rate):
    out, failed = [], 0
    for L in ledgers:
        try:
            out.append(npv(L['flows'], rate))
        except ValueError:
            failed += 1
    return out, failed


BOUNDARY_POLICY = (
    'a path is AT a threshold rate (0 for negative returns, the hurdle) when the threshold passes '
    'the same scaled residual test used to accept a root, |NPV(rate)| <= 1e-9 x sum |c_t| '
    '(1+rate)^-t; AT paths are counted separately and are neither below nor above; otherwise '
    'the side follows the sign of the scaled NPV at the threshold (validated float rate for a '
    'double root). Net cash and NPV at the hurdle use the same 1e-9 relative band. Reported '
    'rates are never rounded')


def _side_counts(sides):
    out = dict(below=0, at=0, above=0)
    for x in sides:
        out[x] += 1
    return out


def _npv_side(flows, rate):
    num, den, _ = _scaled([float(x) for x in flows], float(rate))
    return value_side(num, den) if den > 0 else 'at'


def return_summary(ledgers, settings, z, deterministic):
    """Population return statistics over ALL evaluated paths. Every statistic names its
    population (all N, resolved paths, or paths with a defined IRR) and is labelled CONDITIONAL
    whenever that population is smaller than N."""
    n = len(ledgers)
    statuses = {}
    resolved = [L for L in ledgers if L['resolved']]
    for L in ledgers:
        st = L['irr']['status'] if L['resolved'] else 'unresolved_terminal_claim'
        statuses[st] = statuses.get(st, 0) + 1
    defined = [L for L in resolved if L['irr']['status'] in DEFINED]
    irrs = [L['irr']['irr'] for L in defined]
    nr, nd = len(resolved), len(defined)
    zero_sides = _side_counts(threshold_side(L['flows'], L['irr'], 0.0) for L in defined)
    cash_sides = _side_counts(value_side(math.fsum(L['flows']),
                                         math.fsum(abs(x) for x in L['flows'])) for L in resolved)
    marked = [L['gross_multiple']['with_terminal_mark'] for L in resolved
              if L['gross_multiple']['with_terminal_mark'] is not None]
    res_scope = _scope(nr, n, 'terminal claims resolved within the horizon')
    irr_scope = _scope(nd, n, 'IRR defined')
    positions = [L['gross_multiple']['receipts_to_horizon'] for L in ledgers
                 if L['gross_multiple']['receipts_to_horizon'] is not None]
    out = dict(
        label='Model-implied lender returns for a synthetic borrower; terminal treatment: '
              + settings['terminal_claims'],
        terminal_treatment=dict(kind=settings['terminal_claims'],
                                text=TERMINAL_TEXT[settings['terminal_claims']]),
        path_count=n, resolved_path_count=nr, irr_defined_count=nd,
        population=dict(paths=n, resolved=nr, irr_defined=nd,
                        conditional=bool(nr < n or nd < n),
                        note='IRR statistics are over paths with a defined IRR; NPV, hurdle and '
                             'net-cash statistics over resolved paths; receipts-to-horizon '
                             'multiples over every funded position'),
        status_counts=dict(sorted(statuses.items())),
        excluded_from_irr_statistics={k: v for k, v in sorted(statuses.items())
                                      if k not in DEFINED},
        numerical_envelope=NUMERICAL_ENVELOPE,
        noise_zeroed_periods=sum(len(L.get('noise_zeroed', {}).get('periods', ()))
                                 for L in ledgers),
        annualisation='annual periods: IRR is an annual effective rate; no further annualisation',
        irr=dict(_dist(irrs, z), **irr_scope),
        irr_note=('mean, median and percentiles over paths with a DEFINED IRR only (denominator '
                  'irr_defined_count); complete_loss (funded, no receipt at all, from the gross '
                  'components) counts as -100% by convention; no_net_inflow / no_net_outflow mean '
                  'the NETTED annual IRR has no root although gross receipts / funding exist (not '
                  'a total loss or an absent position); paths excluded are listed by reason, '
                  'never dropped silently. The netted IRR differs from the gross receipts-to-'
                  'horizon multiple'),
        boundary_policy=BOUNDARY_POLICY,
        irr_threshold_counts=dict(zero=zero_sides, hurdle=None),
        probability_irr_negative=dict(_prop(zero_sides['below'], nd, z, deterministic),
                                      at_threshold=zero_sides['at'], **irr_scope),
        net_cash_threshold_counts=cash_sides,
        probability_net_cash_negative=dict(_prop(cash_sides['below'], nr, z, deterministic),
                                           at_threshold=cash_sides['at'], **res_scope),
        net_cash=dict(_dist([math.fsum(L['flows']) for L in resolved], z), **res_scope),
        gross_multiple_receipts_to_horizon=dict(
            _dist(positions, z), **_scope(len(positions), n, 'funded positions'),
            note='cash received through the horizon / cash funded (gross component totals); '
                 'excludes any claim still outstanding at the horizon'),
        gross_multiple_with_terminal_mark=dict(
            _dist(marked, z), **_scope(len(marked), n, 'funded positions with terminal claims '
                                                      'resolved'),
            note='adds the terminal BOOK MARK (valuation convention, not a repayment)'),
    )
    h = settings['hurdle_rate']
    if h is None:
        out['hurdle'] = undefined('not_requested: no hurdle rate entered')
    else:
        h_sides = _side_counts(threshold_side(L['flows'], L['irr'], h) for L in defined)
        npv_sides = _side_counts(_npv_side(L['flows'], h) for L in resolved)
        out['irr_threshold_counts']['hurdle'] = h_sides
        out['hurdle'] = value(dict(
            rate=h,
            probability_irr_below=dict(_prop(h_sides['below'], nd, z, deterministic),
                                       at_threshold=h_sides['at'], **irr_scope),
            npv_at_hurdle_counts=npv_sides,
            probability_npv_at_hurdle_negative=(
                dict(undefined(f'unavailable: no resolved path (0 of {n})'), **res_scope)
                if not resolved else
                dict(_prop(npv_sides['below'], nr, z, deterministic),
                     at_threshold=npv_sides['at'], **res_scope)),
            note='for conventional flows IRR < hurdle exactly when NPV at the hurdle < 0; the NPV '
                 'form is defined for every resolved path, including undefined-IRR paths; paths '
                 'AT the hurdle under the boundary policy are counted separately, never as below'))
    d = settings['discount_rate']
    if d is None:
        out['npv'] = undefined('not_requested: no discount rate entered')
    elif not resolved:
        out['npv'] = dict(undefined(f'unavailable: no resolved path (0 of {n}); every path has a '
                                    'claim outstanding at the horizon under the unresolved '
                                    'treatment'), rate=d, **res_scope)
    else:
        nv, nfail = _npv_all(resolved, d)
        if nfail:
            out['npv'] = dict(undefined(f'numerical_failure: {nfail} path NPV(s) not '
                                        'representable at this rate'), rate=d, **res_scope)
        else:
            out['npv'] = value(dict(rate=d, distribution=_dist(nv, z), **res_scope,
                                    note='expected NPV = mean over resolved paths of the path NPV '
                                         'at the entered rate (discounted to period 0)'))
    if resolved:
        H1 = len(resolved[0]['flows'])
        mean_flows = [math.fsum(L['flows'][t] for L in resolved) / nr for t in range(H1)]
        out['irr_of_mean_cash_flows'] = dict(value(dict(flows=mean_flows, **irr(mean_flows))),
                                             **res_scope)
    else:
        out['irr_of_mean_cash_flows'] = dict(undefined(f'unavailable: no resolved path (0 of '
                                                       f'{n})'), **res_scope)
    out['mean_irr_vs_irr_of_mean_note'] = (
        'the mean of path IRRs and the IRR of the mean cash flows are different quantities '
        '(IRR is non-linear in the cash flows); neither is an expected return in the sense of an '
        'expected NPV')
    return out
