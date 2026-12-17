"""AASC Tranche II (AASC-04b / AASC-05): versioned distribution methodology registry, economic
support, extreme-tail measures and calibration sensitivity. PREVIEW ONLY: nothing here feeds a
production simulation or any credit metric (a test enforces that no production module imports
``credit_engine.aasc``). Synthetic data only; no empirical validation is claimed.

A calibration SPECIFICATION (``spec``) is the analyst's complete statistical assumption for one
driver-period, held separately from the forecast:

    dict(method=<registry id>, method_version=<int>, kernel='normal'|'student_t', nu=<float|None>,
         support=dict(kind='unbounded'|'lower'|'upper'|'interval', lower, upper,
                      basis=None|'theoretical'|'practical'),
         interpretation='median', parameter_sources={...}, stress=[{label, value}, ...])

Parameters DERIVED from the approved anchors (the two scales) are computed, never stored as
assumptions. Parameters that are ADDITIONAL ASSUMPTIONS (Student-t nu, practical bounds) must
be given explicitly with a source; none is inferred from three anchors and none has a default.

THE METHODOLOGY SET (minimal; alternatives considered are documented in docs/AASC_TRANCHE_II.md):

1. piecewise_normal_quantile (v1, Tranche I, unchanged)
   Q(u) = b + s_d z(u) for u < 1/2, b + s_u z(u) for u >= 1/2, z = Phi^-1, with
   s_d = (v_lo - b)/z(p_lo), s_u = (v_hi - b)/z(p_hi). Support: real line. Median b, mode b,
   mean b + (s_u - s_d)/sqrt(2 pi), variance (s_d^2 + s_u^2)/2 - (s_u - s_d)^2/(2 pi). Density
   discontinuous at b when s_d != s_u. Gaussian (thin) tails.

2. piecewise_student_t_quantile (v1)
   The same construction with z = T_nu^-1 (Student-t, nu an approved assumption in [1, 1000]).
   Anchors are reproduced exactly for every nu; nu changes the shape between and beyond them
   (only the three anchors stay fixed).
   Mean b + (s_u - s_d) m1(nu) for nu > 1 (undefined for nu <= 1); variance
   (s_d^2 + s_u^2)/2 * nu/(nu - 2) - ((s_u - s_d) m1)^2 for nu > 2 (undefined otherwise).
   Polynomial tails: P(X beyond x) ~ C |x|^-nu.

3. bounded_piecewise_normal_quantile (v1)
   An explicit increasing transformation g of the support (L, U) to the real line:
   lower bound only g(x) = ln(x - L); upper bound only g(x) = -ln(U - x); both
   g(x) = ln((x - L)/(U - x)). The piecewise-normal construction is applied to g(anchor values)
   and Q_X(u) = g^-1(Q_Y(u)). Because g is strictly increasing, every quantile, in particular
   every approved anchor and the median, is preserved EXACTLY; nothing is clipped and no
   probability lies outside (L, U). An anchor ON a bound cannot be a quantile of a continuous
   distribution on the open interval: refused (see the alternatives in the refusal message).
   Mean, variance and conditional tail expectations are computed by deterministic numerical
   quadrature and labelled numerical with an error estimate (exact closed forms exist for the
   one-sided cases and are used by the tests as references).

4. deterministic (v1)
   No stochastic dispersion: a point mass of 1 at the base value. For drivers the analyst does
   not intend to vary; equal bear / base / bull values are NOT given arbitrary volatility (a
   two-piece method refuses them as degenerate). Deterministic is a decision, not a missing
   calibration.

REFUSALS. A method is refused for derived drivers, for invalid or degenerate anchors, for an
unbounded method on a driver whose theoretical support is bounded on both sides or is a
non-negative amount, for anchors on or outside the chosen support, for missing or out-of-range
assumptions, and for practical bounds outside the theoretical support.
"""
import math

from .canonical import fingerprint
from .drivers import DRIVERS
from .kernels import NormalKernel, StudentTKernel
from .schema import SCENARIOS, AascError

QUANTILE_LEVELS = ((0.001, 'P0.1'), (0.01, 'P1'), (0.05, 'P5'), (0.10, 'P10'), (0.25, 'P25'),
                   (0.50, 'P50'), (0.75, 'P75'), (0.90, 'P90'), (0.95, 'P95'), (0.99, 'P99'),
                   (0.999, 'P99.9'))
SUPPORT_KINDS = ('unbounded', 'lower', 'upper', 'interval')
SPEC_KEYS = ('method', 'method_version', 'kernel', 'nu', 'support', 'interpretation',
             'parameter_sources', 'stress')
QUAD_N = 2000                          # Simpson intervals per half (numerical moments)

METHODS = {
    'piecewise_normal_quantile': dict(
        version=1, kernel='normal', bounded=False, needs_anchors=True,
        name='Piecewise normal (two scales, thin tails)',
        definition='Q(u) = b + s_d z(u) below the median, b + s_u z(u) above; z = standard '
                   'normal quantile; s_d, s_u from the approved lower and upper anchors.',
        support='the whole real line',
        moments='mean and variance always defined (closed form)',
        tails='Gaussian on each side (thin)',
        interpretation='the base is the median; dispersion on each side is set only by that '
                       "side's anchor",
        refuse_when='derived driver; degenerate or invalid anchors; driver bounded on both '
                    'sides or a non-negative amount (use the bounded method)'),
    'piecewise_student_t_quantile': dict(
        version=1, kernel='student_t', bounded=False, needs_anchors=True,
        name='Piecewise Student-t (two scales, heavier tails)',
        definition='As piecewise normal with z replaced by the Student-t quantile with nu '
                   'degrees of freedom (an approved assumption).',
        support='the whole real line',
        moments='mean defined for nu > 1, variance for nu > 2 (closed form); otherwise '
                'UNDEFINED and reported as such',
        tails='polynomial: tail probability decays like |x|^-nu (heavier for smaller nu)',
        interpretation='same three anchors as the normal version; nu changes the shape of '
                       'the whole distribution between and beyond the anchors (only the anchors '
                       'stay fixed): smaller nu means heavier tails',
        refuse_when='as piecewise normal; nu missing, not a number, or outside [1, 1000]'),
    'bounded_piecewise_normal_quantile': dict(
        version=1, kernel='normal', bounded=True, needs_anchors=True,
        name='Bounded piecewise normal (log / logit transformed)',
        definition='Piecewise normal applied to g(x): ln(x - L), -ln(U - x) or '
                   'ln((x - L)/(U - x)); Q_X(u) = g^-1(Q_Y(u)).',
        support='the open interval between the chosen bounds',
        moments='always finite; computed numerically (labelled, with error estimate)',
        tails='bounded side: approaches the bound without reaching it; open side: '
              'log-normal-like',
        interpretation='respects an economic or analyst-imposed bound exactly, without '
                       'clipping; anchors and median preserved exactly',
        refuse_when='no bound chosen; an anchor on or outside a bound; practical bound '
                    'outside the theoretical support; derived driver'),
    'deterministic': dict(
        version=1, kernel=None, bounded=False, needs_anchors=False,
        name='Deterministic (no dispersion)',
        definition='A point mass of 1 at the base value.',
        support='the single base value',
        moments='mean = base, variance 0',
        tails='none',
        interpretation='the analyst intends no stochastic variation; bear and bull remain '
                       'deterministic (unweighted) scenarios',
        refuse_when='base value missing; derived driver'),
}
DEFAULT_METHOD = 'piecewise_normal_quantile'
PREVIEW_STATUSES = ('proposed', 'approved', 'draft')

# Economic support review (AASC-05). 'theoretical' is the mathematical / economic limit of the
# quantity; 'registry_validation' is the bound the Tranche I schema enforces on entered values;
# where they differ the difference is stated. A practical (analyst-imposed) bound must lie
# within the theoretical support and needs a source.
SUPPORT_REVIEW = {
    'revenue_growth': dict(kind='lower', lower=-1.0, upper=None,
                           note='revenue cannot fall below zero (growth >= -100%); no upper '
                                'limit'),
    'ebitda_margin': dict(kind='upper', lower=None, upper=1.0,
                          note='EBITDA cannot exceed revenue when costs are non-negative; '
                               'negative margins are possible'),
    'maintenance_capex_pct': dict(kind='lower', lower=0.0, upper=None,
                                  note='non-negative; capex can exceed 100% of revenue in a '
                                       'build-out, so the registry upper bound 1.0 is a '
                                       'practical data-entry bound, not a theoretical one'),
    'growth_capex_pct': dict(kind='lower', lower=0.0, upper=None,
                             note='as maintenance capex: theoretical support is >= 0; 1.0 is '
                                  'a practical bound'),
    'growth_capex_reduction_pct': dict(kind='interval', lower=0.0, upper=1.0,
                                       note='a fraction of planned growth capex: [0, 1]'),
    'working_capital_pct_incremental_revenue': dict(
        kind='unbounded', lower=None, upper=None,
        note='can be negative (working capital released); no theoretical bound'),
    'other_operating_cash_costs': dict(kind='lower', lower=0.0, upper=None,
                                       note='a non-negative monetary amount'),
    'cash_tax_rate': dict(kind='interval', lower=0.0, upper=1.0,
                          note='a rate in [0, 1]; a zero rate (losses carried forward) is an '
                               'exact boundary value'),
    'tax_da_pct': dict(kind='interval', lower=0.0, upper=1.0, note='a fraction in [0, 1]'),
    'reference_rate': dict(kind='unbounded', lower=None, upper=None,
                           note='benchmark rates can be negative; any floor is a practical, '
                                'analyst-imposed bound (contractual floors belong to the '
                                'financing terms, not to this distribution)'),
    'customer_retention': dict(kind='interval', lower=0.0, upper=1.0,
                               note='gross retention in [0, 1]; 100% retention is an exact '
                                    'boundary value'),
    'new_bookings': dict(kind='lower', lower=0.0, upper=None,
                         note='a non-negative monetary amount'),
    'pricing_change': dict(kind='lower', lower=-1.0, upper=None,
                           note='a price cannot fall below zero (change >= -100%)'),
    'revenue': dict(kind='lower', lower=0.0, upper=None, note='derived; not calibrated'),
    'ebitda': dict(kind='unbounded', lower=None, upper=None, note='derived; not calibrated'),
}


def theoretical_support(driver_id):
    r = SUPPORT_REVIEW[driver_id]
    d = DRIVERS[driver_id]
    return dict(r, registry_validation=dict(lower=d['lower_bound'], upper=d['upper_bound']))


def unbounded_allowed(driver_id):
    """An unbounded method is allowed only where the theoretical support is unbounded or has
    one bound at which the outside probability is reported (growth >= -100%, margin <= 100%,
    pricing change >= -100%); not for rates or fractions in [0, 1] or non-negative amounts."""
    k = SUPPORT_REVIEW[driver_id]
    if k['kind'] == 'unbounded':
        return True
    if k['kind'] == 'interval':
        return False
    return not (k['kind'] == 'lower' and k['lower'] == 0.0)


def default_spec(method=DEFAULT_METHOD, nu=None, support=None, sources=None, stress=None):
    m = METHODS[method]
    return dict(method=method, method_version=m['version'], kernel=m['kernel'],
                nu=None if nu is None else float(nu),
                support=support or dict(kind='unbounded', lower=None, upper=None, basis=None),
                interpretation='median', parameter_sources=dict(sources or {}),
                stress=list(stress or []))


# ------------------------------------------------------------------------------ transforms
class Transform:
    """Strictly increasing map g from the open support to the real line. No exponent is capped:
    an overflow gives +-inf and a rounding onto a bound gives the bound itself; both are caught
    by the numerical envelope check (calibrate), never returned as a valid quantile."""

    def __init__(self, kind, lower, upper):
        self.kind, self.lower, self.upper = kind, lower, upper

    def inside(self, x):
        return ((self.lower is None or x > self.lower) and (self.upper is None or x < self.upper))

    def fwd(self, x):
        if self.kind == 'lower':
            return math.log(x - self.lower)
        if self.kind == 'upper':
            return -math.log(self.upper - x)
        return math.log((x - self.lower) / (self.upper - x))

    def inv(self, y):
        if self.kind == 'lower':
            return self.lower + _exp(y)
        if self.kind == 'upper':
            return self.upper - _exp(-y)
        if y >= 0:
            return self.lower + (self.upper - self.lower) / (1.0 + _exp(-y))
        e = _exp(y)
        return self.lower + (self.upper - self.lower) * e / (1.0 + e)

    def deriv(self, x):
        if self.kind == 'lower':
            return 1.0 / (x - self.lower)
        if self.kind == 'upper':
            return 1.0 / (self.upper - x)
        return (self.upper - self.lower) / ((x - self.lower) * (self.upper - x))


def _exp(y):
    try:
        return math.exp(y)
    except OverflowError:
        return math.inf


def _phi_c(z):
    """Phi(z), accurate in the lower tail."""
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def _phi_s(z):
    """1 - Phi(z), accurate in the upper tail."""
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _ndiff(a, c):
    """P(a < Z <= c) for a standard normal Z, without cancellation in either tail."""
    if c <= a:
        return 0.0
    if a >= 0:
        return _phi_s(a) - _phi_s(c)
    if c <= 0:
        return _phi_c(c) - _phi_c(a)
    return 1.0 - _phi_c(a) - _phi_s(c)


class TwoPiece:
    """Two-scale quantile distribution of a symmetric kernel, anchored at the median b."""
    moments_kind = 'analytic'

    def __init__(self, kernel, base, s_down, s_up):
        if not (s_down > 0 and s_up > 0 and math.isfinite(s_down) and math.isfinite(s_up)):
            raise AascError('both scales must be positive and finite (degenerate anchors are '
                            'refused)')
        self.k, self.base, self.s_down, self.s_up = kernel, float(base), float(s_down), float(s_up)

    @classmethod
    def from_anchors(cls, kernel, base, lo, hi):
        (p_lo, v_lo), (p_hi, v_hi) = lo, hi
        return cls(kernel, base, (v_lo - base) / kernel.ppf(p_lo),
                   (v_hi - base) / kernel.ppf(p_hi))

    support = (-math.inf, math.inf)

    def _s(self, x):
        return self.s_down if x < self.base else self.s_up

    def ppf(self, u):
        z = self.k.ppf(u)
        return self.base + (self.s_down if u < 0.5 else self.s_up) * z

    def cdf(self, x):
        return self.k.cdf((x - self.base) / self._s(x))

    def sf(self, x):
        return self.k.sf((x - self.base) / self._s(x))

    def pdf(self, x):
        s = self._s(x)
        return self.k.pdf((x - self.base) / s) / s

    @property
    def mean(self):
        """None when it does not exist (nu <= 1) or cannot be represented (overflow)."""
        m1 = self.k.m1
        if m1 is None:
            return None
        v = self.base + (self.s_up - self.s_down) * m1
        return v if math.isfinite(v) else None

    @property
    def variance(self):
        """Scaled evaluation c^2 [ (a^2 + b^2)/2 m2 - ((b - a) m1)^2 ] with c = max scale,
        a = s_d / c, b = s_u / c: the bracket is O(1), so no intermediate square overflows. None
        when the variance does not exist (nu <= 2) or when the result is not a finite,
        non-negative double (never clamped to 0 or capped)."""
        m1, m2 = self.k.m1, self.k.m2
        if m1 is None or m2 is None:
            return None
        c = max(self.s_down, self.s_up)
        a, b = self.s_down / c, self.s_up / c
        inner = 0.5 * (a * a + b * b) * m2 - ((b - a) * m1) ** 2
        if not math.isfinite(inner) or inner < 0:
            return None
        r = c * math.sqrt(inner)
        v = r * r
        return v if math.isfinite(v) else None

    def moment_flags(self):
        """'ok' | 'undefined' (does not exist) | 'unavailable' (exists, not representable)."""
        return dict(mean='undefined' if self.k.m1 is None else
                    ('ok' if self.mean is not None else 'unavailable'),
                    variance='undefined' if (self.k.m1 is None or self.k.m2 is None) else
                    ('ok' if self.variance is not None else 'unavailable'))

    def lower_partial(self, x):
        """E[X 1{X <= x}] (None if E|X| is infinite)."""
        G = self.k.G
        if G(0.0) is None:
            return None
        F = self.cdf(x)
        if x <= self.base:
            z = (x - self.base) / self.s_down
            return self.base * F + self.s_down * (G(z) - 0.0)
        z = (x - self.base) / self.s_up
        return self.base * F + self.s_down * G(0.0) + self.s_up * (G(z) - G(0.0))

    def upper_partial(self, x):
        """E[X 1{X > x}]."""
        G = self.k.G
        if G(0.0) is None:
            return None
        S = self.sf(x)
        if x >= self.base:
            z = (x - self.base) / self.s_up
            return self.base * S + self.s_up * (0.0 - G(z))
        z = (x - self.base) / self.s_down
        return self.base * S + self.s_down * (G(0.0) - G(z)) + self.s_up * (0.0 - G(0.0))


class Bounded:
    """X = g^-1(Y), Y a two-piece NORMAL distribution in the transformed space (median b_y,
    scales s_d below and s_u above). W = Y - b_y.

    One-sided transforms (lower: X = L + e^Y, upper: X = U - e^-Y) have EXACT moments and partial
    moments: on each half, E[e^{kW} 1{z1 < Z <= z2}] = e^{k^2 s^2 / 2} P(z1 - ks < Z <= z2 - ks)
    (s the half's scale, W = sZ), evaluated with erfc so tails keep precision; a term whose
    exponent exceeds double precision is NUMERICALLY UNAVAILABLE (the quantity exists but cannot
    be represented), never capped.

    The two-sided (logit) transform has no closed form: expectations are computed by
    tail-conditioned quadrature, i.e. E[h(X) | Z beyond z0] with Z = z0 +- t and the weight
    exp(-|z0| t - t^2/2) normalised on [0, t_max], t_max chosen so the omitted relative weight is
    below 1e-18; as X is bounded the omitted contribution is below 2 max(|L|, |U|) 1e-18. This
    works for any threshold (no fixed truncation of z). The error estimate is the Richardson
    difference |S(n) - S(n/2)| / 15 of the normalised ratio plus that bound."""

    def __init__(self, transform, inner):
        self.t, self.inner = transform, inner
        self.base = transform.inv(inner.base)
        self.support = (-math.inf if transform.lower is None else transform.lower,
                        math.inf if transform.upper is None else transform.upper)
        self._moments = None
        self._mode = None
        self.moments_kind = 'analytic' if transform.kind in ('lower', 'upper') else 'numerical'

    def ppf(self, u):
        return self.t.inv(self.inner.ppf(u))

    def cdf(self, x):
        if not self.t.inside(x):
            return 0.0 if (self.t.lower is not None and x <= self.t.lower) else 1.0
        return self.inner.cdf(self.t.fwd(x))

    def sf(self, x):
        if not self.t.inside(x):
            return 1.0 if (self.t.lower is not None and x <= self.t.lower) else 0.0
        return self.inner.sf(self.t.fwd(x))

    def pdf(self, x):
        if not self.t.inside(x):
            return 0.0
        return self.inner.pdf(self.t.fwd(x)) * self.t.deriv(x)

    # ---- exact one-sided expectations -----------------------------------------------------
    def _ek(self, k, w1=-math.inf, w2=math.inf):
        """E[e^{kW} 1{w1 < W <= w2}] (inf when not representable)."""
        sd, su = self.inner.s_down, self.inner.s_up
        tot = 0.0
        for s, lo, hi in ((sd, w1, min(w2, 0.0)), (su, max(w1, 0.0), w2)):
            if hi <= lo:
                continue
            g = 0.5 * k * k * s * s
            if g > 700:
                return math.inf
            tot += math.exp(g) * _ndiff(lo / s - k * s, hi / s - k * s)
        return tot

    def _am1(self, k):
        """E[e^{kW}] - 1 without cancellation for small scales."""
        sd, su = self.inner.s_down, self.inner.s_up
        if 0.5 * k * k * max(sd, su) ** 2 > 700:
            return math.inf
        a, c = k * sd, k * su
        first = _ndiff(a, c) if c >= a else -_ndiff(c, a)     # Phi(k su) - Phi(k sd)
        return first + math.expm1(0.5 * a * a) * _phi_c(-a) + math.expm1(0.5 * c * c) * _phi_c(c)

    def _sign(self):
        return 1.0 if self.t.kind == 'lower' else -1.0

    def _anchor(self):
        return self.t.lower if self.t.kind == 'lower' else self.t.upper

    def _scale_log(self):
        return self.inner.base if self.t.kind == 'lower' else -self.inner.base

    def _one_sided_part(self, w1, w2):
        """E[X 1{w1 < W <= w2}] for the one-sided transforms (None if unavailable)."""
        k = self._sign()
        p = _ndiff_w(self.inner, w1, w2)
        e = self._ek(k, w1, w2)
        if math.isinf(e):
            return None
        lg = self._scale_log()
        if lg > 700:
            return None
        return self._anchor() * p + k * math.exp(lg) * e

    # ---- tail-conditioned quadrature for the logit transform -----------------------------
    def _tail_avg(self, h, z0, side, hsup=None):
        """(average, estimate, eps): E[h(X) | Z beyond z0 on this side] by Simpson on the
        normalised weight exp(-|z0| t - t^2/2), t in [0, t_max]; ``estimate`` is the Richardson
        difference |S(n) - S(n/2)| / 15 (an ESTIMATE of the discretisation error, not a
        rigorous bound); ``eps`` is a rigorous upper bound on omitted / retained weight:
        omitted <= w(t_max) / (a + t_max) and total >= 2 / (a + sqrt(a^2 + 4)) (Birnbaum's
        Mills-ratio bound). With |h| <= hsup the omitted tail moves the average by at most
        2 hsup eps."""
        s = self.inner.s_up if side > 0 else self.inner.s_down
        a = abs(z0)
        tmax = -a + math.sqrt(a * a + 2 * 41.5)
        b_y = self.inner.base

        def ratio(n):
            hstep = tmax / n
            num = den = 0.0
            for i in range(n + 1):
                t = i * hstep
                w = (1 if i in (0, n) else (4 if i % 2 else 2)) * math.exp(-a * t - 0.5 * t * t)
                num += w * h(self.t.inv(b_y + s * (z0 + side * t)))
                den += w
            return num / den
        fine, coarse = ratio(QUAD_N), ratio(QUAD_N // 2)
        omitted = math.exp(-a * tmax - 0.5 * tmax * tmax) / (a + tmax)
        total = 2.0 / (a + math.sqrt(a * a + 4.0))
        eps = omitted / (total - omitted)
        return fine, abs(fine - coarse) / 15, eps

    def _logit_moments(self):
        lo, hi = self.t.lower, self.t.upper
        h1 = max(abs(lo), abs(hi))
        m_d, e_d, p_d = self._tail_avg(lambda x: x, 0.0, -1)
        m_u, e_u, p_u = self._tail_avg(lambda x: x, 0.0, 1)
        m = 0.5 * (m_d + m_u)
        mean_est = 0.5 * (e_d + e_u)
        mean_bound = h1 * (p_d + p_u)                 # 0.5 * (2 h1 eps_d + 2 h1 eps_u)
        h2 = max((lo - m) ** 2, (hi - m) ** 2)
        v_d, f_d, q_d = self._tail_avg(lambda x: (x - m) ** 2, 0.0, -1)
        v_u, f_u, q_u = self._tail_avg(lambda x: (x - m) ** 2, 0.0, 1)
        v = 0.5 * (v_d + v_u)
        err = dict(
            mean=dict(estimate=mean_est, omitted_tail_bound=mean_bound,
                      estimate_kind='Richardson difference |S(n) - S(n/2)| / 15: an estimate, '
                                    'not a rigorous bound',
                      bound_kind='rigorous bound on the effect of the omitted tail weight '
                                 '(|h| <= max(|L|, |U|))'),
            variance=dict(estimate=0.5 * (f_d + f_u), omitted_tail_bound=h2 * (q_d + q_u),
                          propagated_mean_term=(mean_est + mean_bound) ** 2,
                          estimate_kind='Richardson difference |S(n) - S(n/2)| / 15: an '
                                        'estimate, not a rigorous bound',
                          bound_kind='rigorous bound on the effect of the omitted tail weight '
                                     '(|h| <= max((L - m)^2, (U - m)^2), units of X^2)',
                          propagated_kind='the variance is computed about the computed mean; '
                                          'it exceeds the variance about the exact mean by '
                                          '(mean error)^2, shown with the mean estimate plus '
                                          'bound (itself partly an estimate)'))
        mean = m if math.isfinite(m) else None
        var = v if (math.isfinite(v) and v >= 0) else None
        return mean, err, var

    # ---- moments ----------------------------------------------------------------------------
    def _compute_moments(self):
        if self._moments is None:
            if self.t.kind == 'interval':
                mean, err, var = self._logit_moments()
                self._moments = (mean, err, var)
            else:
                lg = self._scale_log()
                k = self._sign()
                a1 = self._am1(k)
                mean = None
                if not (math.isinf(a1) or lg > 700):
                    mv = self._anchor() + k * math.exp(lg) * (1.0 + a1)
                    mean = mv if math.isfinite(mv) else None
                a2 = self._am1(2 * k)
                var = None
                if not (math.isinf(a1) or math.isinf(a2) or 2 * lg > 700):
                    v = a2 - 2 * a1 - a1 * a1
                    if math.isfinite(v) and v >= 0:          # never clamp a negative result
                        vv = math.exp(2 * lg) * v
                        var = vv if math.isfinite(vv) else None
                self._moments = (mean, None, var)
        return self._moments

    @property
    def mean(self):
        return self._compute_moments()[0]

    @property
    def variance(self):
        return self._compute_moments()[2]

    @property
    def numerical_error(self):
        """None for the exact one-sided formulas; for the logit transform the estimate, the
        rigorous omitted-tail bounds and the propagated mean term, kept separate."""
        return self._compute_moments()[1]

    def moment_flags(self):
        """Bounded distributions always have finite moments: missing = 'unavailable'."""
        return dict(mean='ok' if self.mean is not None else 'unavailable',
                    variance='ok' if self.variance is not None else 'unavailable')

    @property
    def mode(self):
        """Mode (AASC-II-R07). One-sided transforms: ANALYTIC candidates. For X = L + e^Y the
        lower-side log-density -(y - b)^2 / (2 s_d^2) - log s_d - y is maximal at
        y = b - s_d^2 (always below the median); the upper side is decreasing, so its supremum is
        the right limit at the median; the larger of the two (in logarithms) is the mode. For
        X = U - e^-Y the mirror image (y = b + s_u^2, left limit at the median). Logit transform:
        every stationary point solves tanh(y/2) = (y - b)/s^2 and lies in [b - s^2, b + s^2];
        roots are bracketed on each side and refined by bisection, then compared with the
        one-sided limits at the median. None (NUMERICALLY UNAVAILABLE) when the mode rounds onto
        a bound or is not finite."""
        if self._mode is not None:
            return self._mode if self._mode != 'unavailable' else None
        b, sd, su = self.inner.base, self.inner.s_down, self.inner.s_up
        if self.t.kind == 'lower':
            cand, lim = 0.5 * sd * sd - math.log(sd), -math.log(su)
            y = b - sd * sd if cand > lim else None
        elif self.t.kind == 'upper':
            cand, lim = 0.5 * su * su - math.log(su), -math.log(sd)
            y = b + su * su if cand > lim else None
        else:
            y = self._logit_mode_y()
        x = self.base if y is None else self.t.inv(y)
        if not math.isfinite(x) or not self.t.inside(x):
            self._mode = 'unavailable'
            return None
        self._mode = x
        return x

    def _logit_logf(self, y, s):
        b = self.inner.base
        sp = y + math.log1p(math.exp(-y)) if y > 0 else math.log1p(math.exp(y))
        return -0.5 * ((y - b) / s) ** 2 - math.log(s) + (2 * sp - y)

    def _logit_mode_y(self):
        """y of the mode for the logit transform, or None when the mode is the median limit."""
        b, sd, su = self.inner.base, self.inner.s_down, self.inner.s_up
        best_y, best = None, max(self._logit_logf(b, sd), self._logit_logf(b, su))
        for side, s, lo, hi in ((-1, sd, b - sd * sd, b), (1, su, b, b + su * su)):
            h = lambda y, s=s: math.tanh(y / 2) - (y - b) / (s * s)
            n = 4000
            ys = [lo + (hi - lo) * i / n for i in range(n + 1)]
            c0, c1 = max(lo, -60.0), min(hi, 60.0)        # tanh bends only near y = 0
            if c0 < c1:
                ys = sorted(set(ys + [c0 + (c1 - c0) * i / 12000 for i in range(12001)]))
            hs = [h(y) for y in ys]
            for i in range(len(ys) - 1):
                if hs[i] == 0 or hs[i] * hs[i + 1] < 0:
                    a_, c_ = ys[i], ys[i + 1]
                    for _ in range(200):
                        mid = 0.5 * (a_ + c_)
                        if h(a_) * h(mid) <= 0:
                            c_ = mid
                        else:
                            a_ = mid
                    yr = 0.5 * (a_ + c_)
                    if (side < 0 and yr < b) or (side > 0 and yr >= b):
                        val = self._logit_logf(yr, s)
                        if val > best:
                            best_y, best = yr, val
        return best_y

    def _w(self, x):
        return self.t.fwd(x) - self.inner.base

    def lower_partial(self, x):
        """E[X 1{X <= x}] (None if numerically unavailable)."""
        if not self.t.inside(x):
            return 0.0 if (self.t.lower is not None and x <= self.t.lower) else self.mean
        if self.t.kind != 'interval':
            return self._one_sided_part(-math.inf, self._w(x))
        return self.mean - self.upper_partial(x) if x >= self.base else \
            self.cdf(x) * self.conditional(x, 'below')[0]

    def upper_partial(self, x):
        """E[X 1{X > x}] (None if numerically unavailable)."""
        if not self.t.inside(x):
            return self.mean if (self.t.lower is not None and x <= self.t.lower) else 0.0
        if self.t.kind != 'interval':
            return self._one_sided_part(self._w(x), math.inf)
        return self.mean - self.lower_partial(x) if x < self.base else \
            self.sf(x) * self.conditional(x, 'above')[0]

    def conditional(self, x, direction):
        """(E[X | X <= x] or E[X | X > x], kind) computed WITHOUT dividing two underflowing
        numbers: one-sided transforms use the exact ratio of erfc terms in logarithms; the logit
        transform uses tail-conditioned quadrature. None when numerically unavailable."""
        w = self._w(x)
        sd, su = self.inner.s_down, self.inner.s_up
        if self.t.kind == 'interval':
            if direction == 'above' and w >= 0:
                return self._tail_avg(lambda v: v, w / su, 1)[0], 'numerical'
            if direction == 'below' and w <= 0:
                return self._tail_avg(lambda v: v, w / sd, -1)[0], 'numerical'
            part = self.lower_partial(x) if direction == 'below' else self.upper_partial(x)
            p = self.cdf(x) if direction == 'below' else self.sf(x)
            return part / p, 'numerical'
        k = self._sign()
        # one-sided: X = A + k e^{b} e^{kW}; E[e^{kW} | W in region] as a ratio of erfc terms
        if (direction == 'above' and w >= 0) or (direction == 'below' and w <= 0):
            s, z = (su, w / su) if direction == 'above' else (sd, w / sd)
            g = 0.5 * s * s
            if direction == 'above':
                num, den = _log_phi_s(z - k * s), _log_phi_s(z)
            else:
                num, den = _log_phi_c(z - k * s), _log_phi_c(z)
            if num is None or den is None:
                return None, 'numerically unavailable: tail probability beyond double precision'
            lr = g + num - den + self._scale_log()
            if lr > 700:
                return None, 'numerically unavailable: exceeds double precision'
            return self._anchor() + k * math.exp(lr), 'analytic'
        part = self.lower_partial(x) if direction == 'below' else self.upper_partial(x)
        p = self.cdf(x) if direction == 'below' else self.sf(x)
        if part is None:
            return None, 'numerically unavailable: exceeds double precision'
        return part / p, 'analytic'


def _ndiff_w(inner, w1, w2):
    """P(w1 < W <= w2) for the two-piece normal W = Y - b_y."""
    sd, su = inner.s_down, inner.s_up
    p = 0.0
    if w1 < 0:
        p += _ndiff(w1 / sd, min(w2, 0.0) / sd)
    if w2 > 0:
        p += _ndiff(max(w1, 0.0) / su, w2 / su)
    return p


def _log_phi_c(z):
    """log Phi(z), stable deep in the lower tail (asymptotic expansion beyond erfc's range)."""
    v = _phi_c(z)
    if v > 0:
        return math.log(v)
    if z > -1e8:
        return -0.5 * z * z - math.log(-z) - 0.5 * math.log(2 * math.pi) + \
            math.log1p(-1 / (z * z) + 3 / z ** 4)
    return None


def _log_phi_s(z):
    return _log_phi_c(-z)


class Deterministic:
    moments_kind = 'exact'

    def __init__(self, value):
        self.base = float(value)
        self.support = (self.base, self.base)
        self.mean, self.variance = self.base, 0.0

    def ppf(self, u):
        return self.base

    def cdf(self, x):
        return 1.0 if x >= self.base else 0.0

    def sf(self, x):
        return 0.0 if x >= self.base else 1.0

    def pdf(self, x):
        return None

    def lower_partial(self, x):
        return self.base if x >= self.base else 0.0

    def upper_partial(self, x):
        return 0.0 if x >= self.base else self.base


# ------------------------------------------------------------------------------ validation
def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


REFUSAL_MARKERS = ('derived variable', 'theoretical support (')


def is_refusal(problem):
    """A refusal (the method does not apply to this driver) as opposed to a malformed spec.
    Refusals block approval and preview, not the recording of a proposal."""
    return any(m in problem for m in REFUSAL_MARKERS)


def spec_problems(driver_id, spec):
    """Problems with a specification itself (independent of forecast values)."""
    out = []
    if not isinstance(spec, dict) or set(spec) != set(SPEC_KEYS):
        return [f'a calibration specification needs exactly the fields {list(SPEC_KEYS)}']
    m = METHODS.get(spec['method'])
    if m is None:
        return [f'unknown method {spec["method"]!r}; supported: {list(METHODS)}']
    if not isinstance(spec['parameter_sources'], dict):
        return ['parameter sources must map text to text']
    if spec['method_version'] != m['version']:
        out.append(f'{spec["method"]} version {spec["method_version"]!r} is not supported '
                   f'(current version {m["version"]}); records are never silently migrated')
    if spec['kernel'] != m['kernel']:
        out.append(f'{spec["method"]} uses the {m["kernel"]} kernel')
    if spec['interpretation'] != 'median':
        out.append('only the median interpretation of the base case is supported')
    if m['kernel'] == 'student_t':
        if not _num(spec['nu']) or not 1.0 <= spec['nu'] <= 1000.0:
            out.append('Student-t degrees of freedom (nu) must be stated explicitly as a number '
                       'in [1, 1000]; it is an assumption needing a source, never inferred from '
                       'three anchors')
        elif not str(spec['parameter_sources'].get('nu', '')).strip():
            out.append('state the source or evidence for nu (parameter_sources["nu"])')
    elif spec['nu'] is not None:
        out.append(f'{spec["method"]} has no nu parameter')
    if not isinstance(spec['parameter_sources'], dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in spec['parameter_sources'].items()):
        out.append('parameter sources must map text to text')
    out += _stress_problems(spec['stress'])
    out += _support_problems(driver_id, spec)
    d = DRIVERS.get(driver_id)
    if d is None:
        out.insert(0, f'unknown driver {driver_id!r}')
    elif d['classification'] == 'derived':
        out.insert(0, f'{d["name"]} is a derived variable: it is not calibrated independently '
                      f'of its primitives ({", ".join(d["derived_from"])}); doing so would '
                      'double-count uncertainty')
    return out


def _stress_problems(stress):
    if not isinstance(stress, list):
        return ['stress scenarios must be a list']
    out, seen = [], set()
    for i, s in enumerate(stress, 1):
        if not isinstance(s, dict) or set(s) != {'label', 'value'} or \
                not isinstance(s['label'], str) or not s['label'].strip() or not _num(s['value']):
            out.append(f'stress scenario {i} needs a label and a finite value')
        elif s['label'] in seen:
            out.append(f'stress scenario label "{s["label"]}" is used twice')
        else:
            seen.add(s['label'])
    return out


def _support_problems(driver_id, spec):
    sup, m = spec['support'], METHODS[spec['method']]
    if not isinstance(sup, dict) or set(sup) != {'kind', 'lower', 'upper', 'basis'} or \
            sup['kind'] not in SUPPORT_KINDS:
        return ['support must be dict(kind, lower, upper, basis) with kind one of '
                f'{list(SUPPORT_KINDS)}']
    if driver_id not in SUPPORT_REVIEW:
        return []
    if not m['bounded']:
        if sup != dict(kind='unbounded', lower=None, upper=None, basis=None):
            return [f'{spec["method"]} has unbounded support; choose the bounded method to use '
                    'bounds']
        if spec['method'] != 'deterministic' and not unbounded_allowed(driver_id):
            th = SUPPORT_REVIEW[driver_id]
            return [f'{DRIVERS[driver_id]["name"]} has theoretical support '
                    f'{_fmt_support(th)}: an unbounded distribution would put probability '
                    'outside it. Use the bounded method (or deterministic); nothing is clipped.']
        return []
    out = []
    kind, lo, hi, basis = sup['kind'], sup['lower'], sup['upper'], sup['basis']
    if kind == 'unbounded':
        return ['the bounded method needs a lower bound, an upper bound or both']
    if basis not in ('theoretical', 'practical'):
        out.append('bounds must be marked as theoretical (economic limit) or practical '
                   '(analyst-imposed)')
    need_lo, need_hi = kind in ('lower', 'interval'), kind in ('upper', 'interval')
    if need_lo != (lo is not None) or need_hi != (hi is not None) or \
            (lo is not None and not _num(lo)) or (hi is not None and not _num(hi)):
        out.append(f'a "{kind}" support needs exactly '
                   + {'lower': 'a lower bound', 'upper': 'an upper bound',
                      'interval': 'a lower and an upper bound'}[kind])
        return out
    if kind == 'interval' and not lo < hi:
        out.append('the lower bound must be below the upper bound')
    th = SUPPORT_REVIEW[driver_id]
    if basis == 'theoretical':
        if (kind, lo, hi) != (th['kind'], th['lower'], th['upper']):
            out.append(f'the theoretical support of {DRIVERS[driver_id]["name"]} is '
                       f'{_fmt_support(th)}; other bounds must be marked practical')
    elif basis == 'practical':
        if th['lower'] is not None and (lo is None or lo < th['lower']):
            out.append(f'a practical lower bound must be at or above the theoretical lower bound '
                       f'{th["lower"]}')
        if th['upper'] is not None and (hi is None or hi > th['upper']):
            out.append(f'a practical upper bound must be at or below the theoretical upper bound '
                       f'{th["upper"]}')
        if not str(spec['parameter_sources'].get('support', '')).strip():
            out.append('state the source or reason for the practical bounds '
                       '(parameter_sources["support"])')
    return out


def _fmt_support(s):
    lo = '-inf' if s['lower'] is None else f'{s["lower"]:g}'
    hi = '+inf' if s['upper'] is None else f'{s["upper"]:g}'
    return f'({lo}, {hi})'


def anchor_problems(values, percentiles):
    """Ordering problems of anchors (values numeric, percentiles valid)."""
    out = []
    for name, src in (('value', values), ('percentile', percentiles)):
        if not isinstance(src, dict) or set(src) != set(SCENARIOS):
            return [f'{name}s must be given for exactly {list(SCENARIOS)}']
    for s in SCENARIOS:
        if not _num(values[s]):
            out.append(f'{s} value must be a finite number (a missing value cannot anchor)')
        p = percentiles[s]
        if not _num(p) or not 0.0 < p < 1.0:
            out.append(f'{s} percentile must be strictly between 0 and 1')
    if out:
        return out
    if percentiles['base'] != 0.5:
        out.append('the base percentile must be exactly 0.5 (the base is the median)')
    ps = sorted((percentiles[s], s) for s in SCENARIOS)
    if len({p for p, _ in ps}) < 3:
        out.append('the three percentiles must be distinct')
    elif not ps[0][0] < 0.5 < ps[2][0]:
        out.append('one scenario must be assigned a percentile below 0.5 and one above 0.5')
    if not out:
        ordered = [values[s] for _, s in ps]
        if any(a == b for a, b in zip(ordered, ordered[1:])):
            out.append('degenerate anchors: two scenarios share the same value at different '
                       'percentiles (zero dispersion). If no dispersion is intended, choose the '
                       'deterministic method; no volatility is invented')
        elif ordered != sorted(ordered):
            out.append('the anchor values are not in the same order as their percentiles: a '
                       'lower percentile must have a strictly lower value. For a driver where '
                       'the adverse case is numerically HIGHER, assign the adverse scenario the '
                       'higher percentile')
    return out


# ------------------------------------------------------------------------------ calibration
def calibrate(driver_id, values, percentiles, spec):
    """dict(status='ok', dist, derived) or dict(status='refused'|'invalid'|'incomplete',
    problems). Never adjusts anchors, values or bounds."""
    probs = spec_problems(driver_id, spec)
    if probs:
        kind = 'refused' if any(is_refusal(p) for p in probs) else 'invalid'
        return dict(status=kind, problems=probs)
    if spec['method'] == 'deterministic':
        b = (values or {}).get('base')
        if not _num(b):
            return dict(status='incomplete', problems=['the base value is missing: a '
                                                       'deterministic treatment needs it'])
        if percentiles is not None:
            return dict(status='invalid', problems=['a deterministic treatment has no '
                                                    'percentiles'])
        return dict(status='ok', dist=Deterministic(b), derived={})
    if values is None or percentiles is None or any(
            (values or {}).get(s) is None for s in SCENARIOS) or any(
            (percentiles or {}).get(s) is None for s in SCENARIOS):
        return dict(status='incomplete', problems=[
            'probability anchors or forecast values are incomplete; the driver remains '
            'deterministic-only until the analyst assigns and approves percentiles'])
    probs = anchor_problems(values, percentiles)
    if probs:
        return dict(status='invalid', problems=probs)
    m = METHODS[spec['method']]
    kernel = StudentTKernel(spec['nu']) if m['kernel'] == 'student_t' else NormalKernel()
    by_p = sorted(SCENARIOS, key=lambda s: percentiles[s])
    lo_s, hi_s = by_p[0], by_p[2]
    lo, hi = (percentiles[lo_s], values[lo_s]), (percentiles[hi_s], values[hi_s])
    if not m['bounded']:
        try:
            dist = TwoPiece.from_anchors(kernel, values['base'], lo, hi)
        except (AascError, OverflowError, ValueError, ZeroDivisionError) as e:
            return dict(status='numerically_unsupported', problems=[
                'outside the supported numerical envelope: the scales implied by the anchors '
                f'cannot be represented ({getattr(e, "problems", [e])[0]}); nothing is capped'])
        env = envelope_problems(dist)
        if env:
            return dict(status='numerically_unsupported', problems=env)
        return dict(status='ok', dist=dist, derived=dict(
            downside_scale=dist.s_down, upside_scale=dist.s_up,
            source='derived exactly from the approved anchors'))
    sup = spec['support']
    tr = Transform(sup['kind'], sup['lower'], sup['upper'])
    outside = [s for s in SCENARIOS if not tr.inside(values[s])]
    if outside:
        return dict(status='refused', problems=[
            f'the {", ".join(outside)} value(s) lie ON or outside the chosen support '
            f'{_fmt_support(sup)}. A continuous distribution on the open interval cannot have a '
            'quantile on a bound. Options: the deterministic method; practical bounds that '
            'strictly enclose all anchors; or a probability mass at the bound, which is NOT '
            'supported in Tranche II (it would need an explicit economic meaning and approval). '
            'Nothing is clipped.'])
    try:
        y = {s: tr.fwd(values[s]) for s in SCENARIOS}
        inner = TwoPiece.from_anchors(NormalKernel(), y['base'], (lo[0], y[lo_s]),
                                      (hi[0], y[hi_s]))
        dist = Bounded(tr, inner)
    except (AascError, OverflowError, ValueError, ZeroDivisionError) as e:
        return dict(status='numerically_unsupported', problems=[
            'outside the supported numerical envelope: the transformed anchors cannot be '
            f'represented ({getattr(e, "problems", [e])[0]}); nothing is capped or clipped'])
    env = envelope_problems(dist)
    if env:
        return dict(status='numerically_unsupported', problems=env)
    return dict(status='ok', dist=dist, derived=dict(
        downside_scale_transformed=inner.s_down, upside_scale_transformed=inner.s_up,
        transform=sup['kind'], source='derived exactly from the approved anchors in the '
                                      'transformed space'))


def spec_fingerprint(spec):
    return fingerprint(spec)


# ------------------------------------------------------------------------------ tail measures
CONVENTION = 'below: X <= x (inclusive); above: X > x (strict)'
ENVELOPE_U = (1e-9, 1e-6, 1e-3, 0.01, 0.1, 0.25, 0.5, 0.75, 0.9, 0.99, 0.999, 1 - 1e-6, 1 - 1e-9)
ENVELOPE_TOL = 1e-6


def envelope_problems(dist):
    """The SUPPORTED NUMERICAL ENVELOPE (AASC-II-R02): for every u in ENVELOPE_U the quantile
    must be finite, strictly inside the support, strictly increasing in u, and the tail
    probability recomputed from it must match min(u, 1 - u) to ENVELOPE_TOL relative. Outside it
    the calibration is refused as numerically unsupported (it may exist mathematically; it
    cannot be represented or inverted reliably in double precision).

    ENVELOPE_U is a finite validation grid (13 probabilities), not a proof of invertibility at
    every probability: between and beyond the grid points the quantile and tail functions are
    trusted only through their construction. Hence any sampler (Tranche III) must still check
    each realised draw (validate_draws): finite, inside the support, explicit failure, never
    clipping, dropping or resampling, and no silent truncation of the distribution's tails."""
    lo, hi = dist.support
    qs, out = [], []
    for u in ENVELOPE_U:
        try:
            q = dist.ppf(u)
        except (OverflowError, ValueError, ZeroDivisionError):
            q = math.nan
        if not math.isfinite(q) or not lo < q < hi:
            out.append(f'the {u:.9g} quantile is {q!r}: not a finite value strictly inside the '
                       f'support ({lo}, {hi})')
            break
        if qs and q <= qs[-1]:
            out.append(f'quantiles are not strictly increasing at u = {u:.9g} (precision lost)')
            break
        tail = dist.cdf(q) if u < 0.5 else dist.sf(q)
        target = min(u, 1 - u)
        if abs(tail - target) > ENVELOPE_TOL * target:
            out.append(f'the distribution cannot be inverted reliably at u = {u:.9g} '
                       f'(recovered tail probability {tail:.6g} for {target:.6g})')
            break
        qs.append(q)
    if out:
        return ['outside the supported numerical envelope: ' + out[0] + '. The anchors imply a '
                'transformed dispersion too large (or values too close to a bound) for double '
                'precision; nothing is capped or clipped. Review the anchors or percentiles, or '
                'choose another treatment.']
    return []


def beyond(dist, x, direction):
    """P(X <= x) for 'below' (inclusive) and P(X > x) for 'above' (strict); one convention
    for every distribution, including a point mass (CONVENTION)."""
    return dist.cdf(x) if direction == 'below' else dist.sf(x)


def probability_at(dist, x):
    """P(X = x): 1 for a point mass at x, 0 for continuous distributions."""
    return 1.0 if isinstance(dist, Deterministic) and dist.base == x else 0.0


def conditional_mean(dist, x, direction):
    """E[X | X <= x] ('below') or E[X | X > x] ('above'); returns (value, kind). value is None
    when the conditioning event has zero probability or the mean does not exist (UNDEFINED), or
    when it exists but cannot be computed reliably (NUMERICALLY UNAVAILABLE). The result is
    checked to lie inside the conditioning event."""
    p = beyond(dist, x, direction)
    if isinstance(dist, Bounded):
        if not dist.t.inside(x):
            if p <= 0.0:
                return None, 'undefined: zero probability beyond the threshold'
            m = dist.mean
            return (m, dist.moments_kind) if m is not None else (
                None, 'numerically unavailable: exceeds double precision')
        val, kind = dist.conditional(x, direction)
    else:
        if p <= 0.0:
            if isinstance(dist, TwoPiece):
                return None, ('numerically unavailable: the tail probability is positive but '
                              'below double precision')
            return None, 'undefined: zero probability beyond the threshold'
        part = dist.lower_partial(x) if direction == 'below' else dist.upper_partial(x)
        if part is None:
            return None, 'undefined: the distribution has no finite mean (Student-t nu <= 1)'
        val, kind = part / p, dist.moments_kind
    if val is None:
        return None, kind
    if (direction == 'below' and val > x) or (direction == 'above' and val <= x):
        return None, ('numerically unavailable: the computed conditional mean fell outside the '
                      'conditioning event')
    return val, kind


def domain_report(driver_id, spec):
    """Hard economic domain, schema validation bounds and this specification's practical bounds,
    reported separately (AASC-II-R05)."""
    th = SUPPORT_REVIEW[driver_id]
    d = DRIVERS[driver_id]
    sup = spec.get('support') if isinstance(spec, dict) else None
    practical = (dict(lower=sup['lower'], upper=sup['upper']) if isinstance(sup, dict) and
                 sup.get('basis') == 'practical' else None)
    hard = dict(lower=th['lower'], upper=th['upper'])
    schema = dict(lower=d['lower_bound'], upper=d['upper_bound'])
    note = th['note']
    if hard != schema:
        note += ('. The schema validation bounds differ from the hard economic domain; any change '
                 'needs a coordinated change of the forecast schema, the canonical engine inputs '
                 'and the documentation (not part of this correction cycle)')
    return dict(hard=hard, schema=schema, practical=practical, note=note)


def in_hard_domain(driver_id, x):
    th = SUPPORT_REVIEW[driver_id]
    return (th['lower'] is None or x >= th['lower']) and (th['upper'] is None or x <= th['upper'])


def tail_report(dist, values, percentiles, driver_id, thresholds=(), stress=()):
    """The extreme-tail measures of one calibrated distribution (CONVENTION throughout)."""
    d = DRIVERS[driver_id]
    rows = []
    for label, x in thresholds:
        for direction in ('below', 'above'):
            adverse = (d['adverse_direction'] == 'lower') == (direction == 'below') \
                if d['adverse_direction'] in ('lower', 'higher') else None
            cm, kind = conditional_mean(dist, x, direction)
            rows.append(dict(label=label, threshold=x, direction=direction, adverse=adverse,
                             probability=beyond(dist, x, direction), conditional_mean=cm,
                             conditional_mean_kind=kind,
                             probability_at_threshold=probability_at(dist, x)))
    scen = []
    for s in SCENARIOS:
        v = (values or {}).get(s)
        if v is None:
            continue
        scen.append(dict(scenario=s, value=v, probability_below=beyond(dist, v, 'below'),
                         probability_above=beyond(dist, v, 'above'),
                         probability_at=probability_at(dist, v),
                         assigned_percentile=None if percentiles is None else percentiles[s]))
    st = []
    for s in stress:
        ok = in_hard_domain(driver_id, s['value'])
        st.append(dict(label=s['label'], value=s['value'], feasible=ok,
                       probability_below=beyond(dist, s['value'], 'below'),
                       probability_above=beyond(dist, s['value'], 'above'),
                       note=('unweighted stress scenario: no probability is assigned to it; the '
                             'numbers are the calibrated distribution\'s tail probabilities '
                             'beyond it') if ok else
                       ('INFEASIBLE: the value lies outside the hard economic domain '
                        f'{_fmt_support(SUPPORT_REVIEW[driver_id])}; it is not a financial '
                        'scenario')))
    return dict(thresholds=rows, scenarios=scen, stress=st, convention=CONVENTION)


def summarize(dist):
    """Quantiles, moments with their status ('analytic', 'numerical ...', 'exact', 'UNDEFINED'
    = does not exist, 'NUMERICALLY UNAVAILABLE' = exists but not representable here), mode and
    asymmetry."""
    q = {name: dist.ppf(u) for u, name in QUANTILE_LEVELS}
    mean, var = dist.mean, dist.variance
    if isinstance(dist, Deterministic):
        ms = dict(mean='exact', variance='exact', mode='exact (the single value)')
        mode = dist.base
    elif isinstance(dist, Bounded):
        unav = ('NUMERICALLY UNAVAILABLE (finite, but not representable as a finite, '
                'non-negative double for these anchors)')
        kind = ('analytic (exact one-sided log-transform formulas)' if dist.moments_kind ==
                'analytic' else 'numerical (tail-conditioned Simpson quadrature; Richardson '
                'error ESTIMATE and rigorous omitted-tail bound attached)')
        mode = dist.mode
        mkind = ('analytic (stationary point of the one-sided log-density, compared with the '
                 'one-sided limits at the median)' if dist.t.kind != 'interval' else
                 'numerical (bracketed roots of the stationarity equation tanh(y/2) = '
                 '(y - b)/s^2, compared with the one-sided limits at the median)')
        ms = dict(mean=kind if mean is not None else unav,
                  variance=kind if var is not None else unav,
                  mode=mkind if mode is not None else
                  'NUMERICALLY UNAVAILABLE (the mode rounds onto the bound or is not finite)')
    else:
        flags = dist.moment_flags()
        unav = ('NUMERICALLY UNAVAILABLE (exists, but overflows double precision for these '
                'anchors)')
        ms = dict(mean=dict(ok='analytic', unavailable=unav,
                            undefined='UNDEFINED (Student-t nu <= 1: the mean does not exist)'
                            )[flags['mean']],
                  variance=dict(ok='analytic', unavailable=unav,
                                undefined='UNDEFINED (Student-t nu <= 2: the variance is '
                                          'infinite or undefined)')[flags['variance']],
                  mode='exact: the median (the density is largest there; it may jump there)')
        mode = dist.base
    sd = None
    if var is not None and math.isfinite(var) and var >= 0:     # never max(var, 0)
        sd = math.sqrt(var)
    out = dict(quantiles=q, median=dist.ppf(0.5) if not isinstance(dist, Deterministic)
               else dist.base, mode=mode, mean=mean, variance=var, sd=sd, moment_status=ms,
               downside_spread=q['P50'] - q['P10'], upside_spread=q['P90'] - q['P50'])
    out['asymmetry_ratio'] = (out['upside_spread'] / out['downside_spread']
                              if out['downside_spread'] > 0 else None)
    if isinstance(dist, Bounded):
        out['numerical_error'] = dist.numerical_error
    return out


# ------------------------------------------------------------------------------ comparisons
COMPARE_FIELDS = (('percentiles', 'percentile assignment'), ('method', 'distribution family'),
                  ('method_version', 'method version'), ('kernel', 'kernel'),
                  ('nu', 'tail shape (nu)'), ('support', 'economic support'),
                  ('interpretation', 'base interpretation'),
                  ('parameter_sources', 'parameter sources'), ('stress', 'stress scenarios'))


def changed_fields(ref, alt):
    """Every material assumption that differs between two (percentiles, spec) pairs."""
    out = []
    for key, label in COMPARE_FIELDS:
        a = ref['percentiles'] if key == 'percentiles' else (ref['spec'] or {}).get(key)
        b = alt['percentiles'] if key == 'percentiles' else (alt['spec'] or {}).get(key)
        if a != b:
            out.append(label)
    return out


def direction_columns(driver_id, dist, values):
    """Probabilities beyond the original scenarios, in the driver's ECONOMIC direction, plus
    the unambiguous numerical inequalities (CONVENTION)."""
    adv = DRIVERS[driver_id]['adverse_direction']
    bear, bull = values.get('bear'), values.get('bull')
    num = dict(p_le_bear=None if bear is None else beyond(dist, bear, 'below'),
               p_gt_bear=None if bear is None else beyond(dist, bear, 'above'),
               p_le_bull=None if bull is None else beyond(dist, bull, 'below'),
               p_gt_bull=None if bull is None else beyond(dist, bull, 'above'))
    if adv == 'lower':
        return dict(num, adverse_beyond_bear=num['p_le_bear'],
                    favourable_beyond_bull=num['p_gt_bull'],
                    adverse_definition='lower is adverse: P(X <= bear) and P(X > bull)')
    if adv == 'higher':
        return dict(num, adverse_beyond_bear=num['p_gt_bear'],
                    favourable_beyond_bull=num['p_le_bull'],
                    adverse_definition='higher is adverse: P(X > bear) and P(X <= bull)')
    return dict(num, adverse_beyond_bear=None, favourable_beyond_bull=None,
                adverse_definition='adverse direction is analyst defined: see the numerical '
                                   'inequalities')


def compare(driver_id, values, reference, alternatives):
    """Side-by-side calibration sensitivity holding the analyst's forecast values FIXED.
    ``reference`` and each alternative are dict(label, role, percentiles, spec). Nothing is
    recorded, nothing overwrites the reference, and no specification receives a probability
    weight. Rows that change several assumptions are flagged: their differences cannot be
    attributed to one assumption. The spread across rows is UNCERTAINTY ABOUT THE STATISTICAL
    ASSUMPTIONS; the spread within each distribution is the randomness that it generates."""
    rows = []
    for item in [reference] + list(alternatives):
        res = calibrate(driver_id, values, item['percentiles'], item['spec'])
        changed = [] if item is reference else changed_fields(reference, item)
        row = dict(label=item['label'], role=item['role'], status=res['status'],
                   problems=res.get('problems', []), changed=changed,
                   multiple_changes=len(changed) > 1,
                   attribution_note=('several assumptions changed together: the differences '
                                     'cannot be attributed to any one of them')
                   if len(changed) > 1 else '',
                   method=(item['spec'] or {}).get('method'), nu=(item['spec'] or {}).get('nu'),
                   support=(item['spec'] or {}).get('support'), percentiles=item['percentiles'])
        if res['status'] == 'ok':
            sm = summarize(res['dist'])
            row.update(quantiles=sm['quantiles'], mean=sm['mean'], sd=sm['sd'],
                       moment_status=sm['moment_status'],
                       **direction_columns(driver_id, res['dist'], values))
        rows.append(row)
    return dict(values_fixed=dict(values), rows=rows,
                fixed=['the analyst forecast values (bear / base / bull)'] + [
                    label for key, label in COMPARE_FIELDS
                    if all(label not in r['changed'] for r in rows)],
                note='Comparison only: no specification is weighted, recorded or approved by '
                     'this view.')


def tail_shape_alternatives(spec, nus=(30.0, 10.0, 5.0, 3.0)):
    """Alternatives that keep the anchors AND the support of ``spec`` and change the tail shape
    (Student-t nu). Returns (alternatives, reason). Note that nu changes the whole shape between
    and beyond the anchors (only the three anchors stay fixed), not literally the tails only.
    No same-support alternative exists for the bounded or deterministic methods (bounded
    heavy-tail families are not authorized), so none is offered there."""
    if not isinstance(spec, dict) or spec.get('method') not in (
            'piecewise_normal_quantile', 'piecewise_student_t_quantile'):
        return [], ('no tail-shape alternative with the same support exists for this method '
                    '(bounded heavy-tail families are not authorized; deterministic has no '
                    'tails)')
    out = []
    for nu in nus:
        out.append(default_spec('piecewise_student_t_quantile', nu=nu, support=dict(
            spec['support']), sources=dict(nu='sensitivity only: not an approved assumption'),
            stress=spec.get('stress', [])))
    return out, None


def moment_problems(dist):
    """AASC-II-R06: the numerical gate's moment test, applied to the VALUES themselves: a
    finite mean and a finite, non-negative variance are required. None (undefined or
    unavailable), inf, nan and negative values all fail; nothing is clamped or capped."""
    out = []
    try:
        m, v = dist.mean, dist.variance
    except (OverflowError, ValueError, ZeroDivisionError) as e:
        return [f'no finite mean or variance: the moment calculation failed ({e})']
    if m is None or not isinstance(m, (int, float)) or not math.isfinite(m):
        out.append(f'no finite mean (value: {m})')
    if v is None or not isinstance(v, (int, float)) or not math.isfinite(v):
        out.append(f'no finite variance (value: {v})')
    elif v < 0:
        out.append(f'negative variance {v:.6g}: numerically unavailable (never clamped to 0)')
    return out


def validate_draws(dist, draws):
    """AASC-II-R06, contract for any future sampler (Tranche III): every realised draw must be
    finite and inside the support (strictly inside an open bound). Any violation fails the run
    EXPLICITLY with AascError; draws are never clipped, dropped or resampled."""
    lo, hi = dist.support
    bad = []
    for i, x in enumerate(draws):
        if not isinstance(x, (int, float)) or not math.isfinite(x):
            bad.append(f'draw {i} is not finite ({x})')
        elif lo is not None and lo == hi:
            if x != lo:
                bad.append(f'draw {i} = {x!r} differs from the deterministic value {lo!r}')
        elif (lo is not None and x <= lo) or (hi is not None and x >= hi):
            bad.append(f'draw {i} = {x!r} is outside the open support '
                       f'({lo}, {hi})')
        if len(bad) >= 5:
            break
    if bad:
        raise AascError([b + '; the run fails: invalid draws are never clipped, dropped or '
                         'resampled' for b in bad])
    return True


def eligibility(driver_id, values, percentiles, spec, approval, legacy=False):
    """Separate approval from ECONOMIC and NUMERICAL eligibility for any future joint or
    production simulation (AASC-II-R05). Nothing in Tranche II samples these distributions;
    this is the gate a future sampler must apply (AnchorLedger.require_eligible)."""
    res = calibrate(driver_id, values, percentiles, spec) if isinstance(spec, dict) else \
        dict(status='invalid', problems=['no specification'])
    econ, numer = [], []
    if res['status'] != 'ok':
        numer += [f'the specification cannot be calibrated ({res["status"]}): '] + \
            res.get('problems', [])
    else:
        dist = res['dist']
        th = SUPPORT_REVIEW[driver_id]
        if isinstance(dist, Deterministic):
            if not in_hard_domain(driver_id, dist.base):
                econ.append(f'the deterministic value {dist.base} lies outside the hard economic '
                            f'domain {_fmt_support(th)}')
        else:
            out = (dist.cdf(th['lower']) if th['lower'] is not None else 0.0) + \
                (dist.sf(th['upper']) if th['upper'] is not None else 0.0)
            # an unbounded method on a bounded quantity is ineligible by construction, even when
            # the outside probability underflows to 0 in double precision
            if out > 0.0 or (isinstance(dist, TwoPiece) and th['kind'] != 'unbounded'):
                econ.append(f'probability {out:.3g} lies outside the hard economic domain '
                            f'{_fmt_support(th)} (an unbounded method on a bounded quantity); '
                            'use an economically coherent support treatment')
            try:
                sm = summarize(dist)
                status = sm['moment_status']
            except (OverflowError, ValueError, ZeroDivisionError) as e:
                status = dict(mean=f'summary failed ({e})', variance=f'summary failed ({e})')
            for p_ in moment_problems(dist):
                key = 'variance' if 'variance' in p_ else 'mean'
                numer.append(f'{p_}: {status.get(key, "")}')
    reasons = []
    if approval != 'approved':
        reasons.append(f'not an approved, current calibration (status: {approval}); previews '
                       'are illustrative and cannot be used as executable calibrations')
    if legacy:
        reasons.append('Tranche I approval (historical evidence, recorded before eligibility '
                       'existed): a fresh calibration approval is required')
    reasons += econ + numer
    return dict(approval=approval, legacy=legacy,
                economic=dict(eligible=not econ, reasons=econ),
                numerical=dict(eligible=not numer, reasons=numer),
                joint_simulation_eligible=not reasons, reasons=reasons)
