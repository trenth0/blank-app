"""Lender cash-flow ledger, IRR and NPV (AASC-08, attachment 11). AASC-LENDER-1.

The ledger is READ from the canonical engine's facility rows; it never changes a cash flow. Sign
convention: lender view, outflows negative, inflows positive; period t = engine forecast year t
(annual), period 0 = closing. Perspectives:
  facility_total[f]   100% of facility f (all holders)
  lender_facility[f]  the modelled lender's participation in facility f (= lender_share x total)
  lender_total        the modelled lender across all facilities (= sum of lender_facility)
Original and replacement facilities are separate positions (a replacement facility is a new
investment only if the contract gives the lender a share of it).

Components per period: initial funding (period 0, original facilities), additional funding
(revolver draws and replacement funding), cash interest and fees RECEIVED (due minus unpaid),
principal received (amortization, revolver paydown, sweep, maturity repayment from cash,
maturity repayment by refinancing at par), recovery (default year, undiscounted, F6) and, only
under an explicit terminal treatment, a terminal claim value at the horizon. PIK interest is
capitalised into principal and is NOT cash: it is reported as a memo line and is received only
through later principal repayments or recovery. OID and upfront / origination fees are not
supported by the canonical contract engine (refused at the gate): they are reported as
unsupported lines, never assumed.

IRR: the annual rate r > -1 solving sum_t c_t (1 + r)^-t = 0, on the period-indexed flows
(annual periods: the IRR is an annual effective rate; no further annualisation). With
v = 1 / (1 + r) the equation is a polynomial in v > 0. One sign change in the flows (Descartes)
gives exactly one root, found by bisection. Two or more sign changes: the number of DISTINCT
positive roots is counted EXACTLY by a Sturm sequence in rational arithmetic; 0 -> no_root,
1 -> unique_nonconventional (the root is isolated by exact counting), >= 2 -> multiple_roots
(IRR undefined, roots reported). Outflows with no inflow: complete_loss, reported as -100% by
the stated convention (the limit of the return of an investment that returns nothing). No
investment: no_position. Paths whose IRR is undefined are counted with their reason, never
dropped silently.
"""
import math
from fractions import Fraction

from ...risk.aggregate import quantile, undefined, value
from ...waterfall import PRINCIPAL_RECEIVED
from .baseline import AascCreditError

LENDER_METHODOLOGY_VERSION = 'AASC-LENDER-1'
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
ZERO_REL = 1e-12            # flows below 1e-12 x the largest flow are float noise (treated as 0)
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
def npv(flows, rate):
    """sum_t c_t / (1 + rate)^t (period 0 undiscounted)."""
    if not (isinstance(rate, (int, float)) and math.isfinite(rate) and rate > -1):
        raise ValueError('rate must be a finite number > -1')
    return math.fsum(c / (1.0 + rate) ** t for t, c in enumerate(flows))


def _clean(flows):
    if any(not isinstance(c, (int, float)) or not math.isfinite(c) for c in flows):
        return None
    big = max((abs(c) for c in flows), default=0.0)
    return [0.0 if abs(c) <= ZERO_REL * big else float(c) for c in flows]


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


def _count_inf(seq, a):
    return _variations([_peval(q, a) for q in seq]) - _variations([q[-1] for q in seq])


def _positive_roots(coef):
    """Distinct roots v > 0 of sum coef[t] v^t, isolated by exact Sturm counting and refined to
    a relative width of 1e-15. Returns a sorted list of floats."""
    p = [Fraction(c) for c in coef]
    while p and p[0] == 0:          # v = 0 is not in (0, inf)
        p = p[1:]
    p = _trim(p)
    if len(p) < 2:
        return []
    seq = _sturm(p)
    total = _count_inf(seq, Fraction(0))
    if total == 0:
        return []
    bound = 1 + max(abs(c / p[-1]) for c in p[:-1])     # Cauchy bound
    stack, isolated = [(Fraction(0), bound)], []
    while stack:
        lo, hi = stack.pop()
        k = _count(seq, lo, hi)
        if k == 0:
            continue
        if k == 1:
            isolated.append((lo, hi))
            continue
        for frac in (Fraction(1, 2), Fraction(1, 3), Fraction(2, 3), Fraction(2, 5),
                     Fraction(3, 5), Fraction(3, 7)):
            mid = lo + (hi - lo) * frac      # a split point that is not itself a root
            if _peval(p, mid) != 0:
                break
        stack += [(lo, mid), (mid, hi)]
    roots = []
    for lo, hi in isolated:
        flo, fhi = float(lo), float(hi)
        for _ in range(BISECT_ITER):
            if fhi - flo <= 1e-15 * max(1.0, fhi):
                break
            mid = (flo + fhi) / 2
            m = Fraction(mid)
            if m <= lo or m >= hi:
                break
            if _count(seq, Fraction(flo) if Fraction(flo) > lo else lo, m) >= 1:
                fhi = mid
            else:
                flo = mid
        roots.append((flo + fhi) / 2)
    return sorted(roots)


def _bisect_unique(c):
    """Exactly one positive root (one sign change): float bisection on v in (0, B)."""
    nz = [i for i, x in enumerate(c) if x != 0.0]
    lead = c[nz[-1]]
    lo, hi = 0.0, 1.0 + max(abs(c[i] / lead) for i in nz)
    s_lo = math.copysign(1.0, c[nz[0]])
    for _ in range(BISECT_ITER):
        mid = (lo + hi) / 2
        f = _peval(c, mid)
        if f == 0.0:
            return mid
        if math.copysign(1.0, f) == s_lo:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-16 * max(1.0, hi):
            break
    return (lo + hi) / 2


def irr(flows):
    """IRR of period-indexed flows with an explicit status (see module doc)."""
    c = _clean(list(flows))
    if c is None:
        return dict(status='solver_failure', irr=None, roots=[], sign_changes=None,
                    reason='non-finite cash flow')
    out_ = any(x < 0 for x in c)
    in_ = any(x > 0 for x in c)
    sc = _sign_changes(c)
    if not out_:
        return dict(status='no_position', irr=None, roots=[], sign_changes=sc,
                    reason='no lender outflow (no investment)')
    if not in_:
        return dict(status='complete_loss', irr=-1.0, roots=[], sign_changes=sc,
                    reason='outflows with no inflow: -100% by convention')
    if sc == 1:
        v = _bisect_unique(c)
        if not (v > 0 and math.isfinite(v)):
            return dict(status='solver_failure', irr=None, roots=[], sign_changes=sc,
                        reason='bisection did not converge')
        r = 1.0 / v - 1.0
        return dict(status='unique', irr=r, roots=[r], sign_changes=sc, reason=None)
    roots = [1.0 / v - 1.0 for v in _positive_roots(c)]
    roots.sort()
    if not roots:
        return dict(status='no_root', irr=None, roots=[], sign_changes=sc,
                    reason='non-conventional flows with no rate r > -1 giving NPV = 0')
    if len(roots) == 1:
        return dict(status='unique_nonconventional', irr=roots[0], roots=roots,
                    sign_changes=sc, reason='non-conventional flows with exactly one root '
                                            '(exact Sturm count)')
    return dict(status='multiple_roots', irr=None, roots=roots, sign_changes=sc,
                reason=f'{len(roots)} distinct rates give NPV = 0: the IRR is undefined')


# ------------------------------------------------------------------ ledger
def _flows_from_rows(frows, H, share_mult, default_year):
    """Component arrays (length H + 1) for one facility's rows; share_mult = lender share or 1."""
    z = lambda: [0.0] * (H + 1)  # noqa: E731
    comp = dict(initial_funding=z(), additional_funding=z(), cash_interest_and_fees=z(),
                principal_received=z(), recovery=z(), terminal_claim_value=z(),
                pik_capitalised_memo=z(), cash_interest_due_memo=z(), fees_due_memo=z(),
                unpaid_interest_and_fees_memo=z())
    first = frows[0]
    if int(first['created_year']) == 0:
        comp['initial_funding'][0] = -share_mult * float(first['opening_principal'])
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


CASH_COMPONENTS = ('initial_funding', 'additional_funding', 'cash_interest_and_fees',
                   'principal_received', 'recovery', 'terminal_claim_value')


def _total(comp):
    H1 = len(comp['initial_funding'])
    return [math.fsum(comp[k][t] for k in CASH_COMPONENTS) for t in range(H1)]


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
        tot = _flows_from_rows(fr, H, 1.0, default_year)
        lend = _flows_from_rows(fr, H, share, default_year)
        last = fr[-1]
        claim = 0.0
        if default_year is None and int(last['year']) == H and not last['closed']:
            claim = float(last['closing_principal']) + float(last['unpaid_interest'])
        for comp, mult in ((tot, 1.0), (lend, share)):
            if terminal == 'book_value_at_horizon':
                comp['terminal_claim_value'][H] = mult * claim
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
    lt = {k: [math.fsum(f['lender'][k][t] for f in facilities.values()) for t in range(H + 1)]
          for k in comp_keys(next(iter(facilities.values()))['lender'])} if facilities else {}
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
    resolved = not (terminal == 'unresolved' and terminal_outstanding > ZERO_REL * max(
        1.0, outcome.lender_opening_exposure))
    flows = _total(lt)
    outflow = -math.fsum(x for x in flows if x < 0)
    inflow = math.fsum(x for x in flows if x > 0)
    return dict(flows=flows, components=lt, facilities=facilities, resolved=resolved,
                terminal_claim_outstanding=terminal_outstanding,
                irr=irr(flows) if resolved else dict(
                    status='unresolved_terminal_claim', irr=None, roots=[], sign_changes=None,
                    reason='claims outstanding at the horizon under the unresolved treatment'),
                moic=(inflow / outflow) if resolved and outflow > 0 else None)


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


def _dist(vals, z):
    if not vals:
        return undefined('no_values')
    s = sorted(vals)
    n = len(s)
    mean = math.fsum(s) / n
    se = (math.sqrt(math.fsum((x - mean) ** 2 for x in s) / (n - 1) / n) if n > 1 else None)
    return value(dict(count=n, mean=mean, mean_standard_error=se, min=s[0],
                      p5=quantile(s, 0.05), p25=quantile(s, 0.25), median=quantile(s, 0.5),
                      p75=quantile(s, 0.75), p95=quantile(s, 0.95), max=s[-1],
                      p5_interval=_qci(s, 0.05, z), median_interval=_qci(s, 0.5, z),
                      p95_interval=_qci(s, 0.95, z)))


def _prop(k, n, z, det):
    from ...risk.uncertainty import frequency
    if n == 0:
        return undefined('no_paths_in_denominator')
    return value(frequency(k, n, z, det, 10))


def return_summary(ledgers, settings, z, deterministic):
    """Population return statistics over ALL evaluated paths, with explicit denominators."""
    n = len(ledgers)
    statuses = {}
    resolved = [L for L in ledgers if L['resolved']]
    for L in ledgers:
        st = L['irr']['status'] if L['resolved'] else 'unresolved_terminal_claim'
        statuses[st] = statuses.get(st, 0) + 1
    defined = [L for L in resolved if L['irr']['status'] in DEFINED]
    irrs = [L['irr']['irr'] for L in defined]
    out = dict(
        label='Model-implied lender returns for a synthetic borrower; terminal treatment: '
              + settings['terminal_claims'],
        terminal_treatment=dict(kind=settings['terminal_claims'],
                                text=TERMINAL_TEXT[settings['terminal_claims']]),
        path_count=n, resolved_path_count=len(resolved), irr_defined_count=len(defined),
        status_counts=dict(sorted(statuses.items())),
        excluded_from_irr_statistics={k: v for k, v in sorted(statuses.items())
                                      if k not in DEFINED},
        annualisation='annual periods: IRR is an annual effective rate; no further annualisation',
        irr=_dist(irrs, z),
        irr_note=('mean, median and percentiles over paths with a DEFINED IRR only (denominator '
                  'irr_defined_count); complete_loss counts as -100% by convention; paths '
                  'excluded are listed by reason, never dropped silently'),
        probability_irr_negative=_prop(sum(1 for r in irrs if r < 0), len(irrs), z, deterministic),
        probability_net_cash_negative=_prop(
            sum(1 for L in resolved if math.fsum(L['flows']) < 0), len(resolved), z,
            deterministic),
        net_cash=_dist([math.fsum(L['flows']) for L in resolved], z),
        cash_multiple=_dist([L['moic'] for L in resolved if L['moic'] is not None], z),
    )
    h = settings['hurdle_rate']
    if h is None:
        out['hurdle'] = undefined('not_requested: no hurdle rate entered')
    else:
        below_npv = sum(1 for L in resolved if npv(L['flows'], h) < 0)
        out['hurdle'] = value(dict(
            rate=h,
            probability_irr_below=_prop(sum(1 for r in irrs if r < h), len(irrs), z, deterministic),
            probability_npv_at_hurdle_negative=_prop(below_npv, len(resolved), z, deterministic),
            note='for conventional flows IRR < hurdle exactly when NPV at the hurdle < 0; the NPV '
                 'form is defined for every resolved path, including undefined-IRR paths'))
    d = settings['discount_rate']
    if d is None:
        out['npv'] = undefined('not_requested: no discount rate entered')
    else:
        out['npv'] = value(dict(rate=d, distribution=_dist([npv(L['flows'], d) for L in resolved],
                                                           z),
                                note='expected NPV = mean over resolved paths of the path NPV at '
                                     'the entered rate (discounted to period 0)'))
    if resolved:
        H1 = len(resolved[0]['flows'])
        mean_flows = [math.fsum(L['flows'][t] for L in resolved) / len(resolved) for t in range(H1)]
        out['irr_of_mean_cash_flows'] = value(dict(flows=mean_flows, **irr(mean_flows)))
    else:
        out['irr_of_mean_cash_flows'] = undefined('no_resolved_paths')
    out['mean_irr_vs_irr_of_mean_note'] = (
        'the mean of path IRRs and the IRR of the mean cash flows are different quantities '
        '(IRR is non-linear in the cash flows); neither is an expected return in the sense of an '
        'expected NPV')
    return out
