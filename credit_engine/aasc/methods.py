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
   Anchors are reproduced exactly for every nu; only the tails beyond the anchors change.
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
        interpretation='same anchors as the normal version; nu only changes how fast '
                       'probability decays beyond the anchors',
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
    """Strictly increasing map g from the open support to the real line."""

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
            return self.lower + math.exp(min(y, 700.0))
        if self.kind == 'upper':
            return self.upper - math.exp(min(-y, 700.0))
        if y >= 0:
            e = math.exp(-y)
            return self.lower + (self.upper - self.lower) / (1.0 + e)
        e = math.exp(y)
        return self.lower + (self.upper - self.lower) * e / (1.0 + e)

    def deriv(self, x):
        if self.kind == 'lower':
            return 1.0 / (x - self.lower)
        if self.kind == 'upper':
            return 1.0 / (self.upper - x)
        return (self.upper - self.lower) / ((x - self.lower) * (self.upper - x))


# ------------------------------------------------------------------------------ distributions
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
        m1 = self.k.m1
        return None if m1 is None else self.base + (self.s_up - self.s_down) * m1

    @property
    def variance(self):
        m1, m2 = self.k.m1, self.k.m2
        if m1 is None or m2 is None:
            return None
        return 0.5 * (self.s_down ** 2 + self.s_up ** 2) * m2 - ((self.s_up - self.s_down) * m1) ** 2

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
    """X = g^-1(Y), Y a two-piece NORMAL distribution in the transformed space."""
    moments_kind = 'numerical'

    def __init__(self, transform, inner):
        self.t, self.inner = transform, inner
        self.base = transform.inv(inner.base)
        self.support = (-math.inf if transform.lower is None else transform.lower,
                        math.inf if transform.upper is None else transform.upper)
        self._moments = None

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

    # -- deterministic quadrature in the kernel variable z (Y = b_y + s(z) z, s = s_d for z < 0,
    #    s_u for z >= 0), composite Simpson with QUAD_N intervals per piece; the error estimate is
    #    |S(n) - S(n/2)| / 15 (Richardson), reported with every numerical quantity.
    def _integrate(self, f, zlo=-math.inf, zhi=math.inf):
        b_y, sd, su = self.inner.base, self.inner.s_down, self.inner.s_up
        total = err = 0.0
        for a, b, s in ((max(zlo, -(12.0 + 2.5 * sd)), min(zhi, 0.0), sd),
                        (max(zlo, 0.0), min(zhi, 12.0 + 2.5 * su), su)):
            if b <= a:
                continue

            def simpson(n, a=a, b=b, s=s):
                h = (b - a) / n
                acc = 0.0
                for i in range(n + 1):
                    z = a + i * h
                    w = 1 if i in (0, n) else (4 if i % 2 else 2)
                    acc += w * f(self.t.inv(b_y + s * z)) * math.exp(-0.5 * z * z)
                return acc * h / 3 / math.sqrt(2 * math.pi)
            fine, coarse = simpson(QUAD_N), simpson(QUAD_N // 2)
            total += fine
            err += abs(fine - coarse) / 15
        return total, err

    def _compute_moments(self):
        if self._moments is None:
            m, em = self._integrate(lambda x: x)
            v, ev = self._integrate(lambda x: (x - m) ** 2)
            self._moments = (m, em, v, ev)
        return self._moments

    @property
    def mean(self):
        return self._compute_moments()[0]

    @property
    def variance(self):
        return self._compute_moments()[2]

    @property
    def numerical_error(self):
        m, em, v, ev = self._compute_moments()
        return dict(mean=em, variance=ev)

    @property
    def mode(self):
        """Numerical mode: the transformation shifts the density peak away from g^-1(mode of
        Y), so it is located by a grid search over each side of the median (where the density
        may jump), including both one-sided limits at the median, then refined by golden
        section on the winning side (each side is unimodal: log-concave density of Y times a
        log-concave Jacobian for these transforms)."""
        if getattr(self, '_mode', None) is not None:
            return self._mode
        m = self.base
        best_x, best_f = m, max(self.pdf(m), self.pdf(m - 1e-12 * max(1.0, abs(m))))
        for a, b in ((self.ppf(1e-7), m), (m, self.ppf(1 - 1e-7))):
            n = 2000
            xs = [a + (b - a) * i / n for i in range(n + 1)]
            fs = [self.pdf(min(max(x, a), b - 1e-15 * max(1.0, abs(b))) if b == m else x)
                  for x in xs]
            i = max(range(len(fs)), key=fs.__getitem__)
            lo, hi = xs[max(i - 1, 0)], xs[min(i + 1, n)]
            g = (math.sqrt(5) - 1) / 2
            for _ in range(80):
                c, d = hi - g * (hi - lo), lo + g * (hi - lo)
                if self.pdf(c) >= self.pdf(d):
                    hi = d
                else:
                    lo = c
            x = 0.5 * (lo + hi)
            fx = self.pdf(x)
            if fx > best_f:
                best_x, best_f = x, fx
        self._mode = best_x
        return best_x

    def _z(self, x):
        y = self.t.fwd(x)
        s = self.inner.s_down if y < self.inner.base else self.inner.s_up
        return (y - self.inner.base) / s

    def lower_partial(self, x):
        if not self.t.inside(x):
            return 0.0 if (self.t.lower is not None and x <= self.t.lower) else self.mean
        return self._integrate(lambda v: v, zhi=self._z(x))[0]

    def upper_partial(self, x):
        if not self.t.inside(x):
            return self.mean if (self.t.lower is not None and x <= self.t.lower) else 0.0
        return self._integrate(lambda v: v, zlo=self._z(x))[0]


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
        dist = TwoPiece.from_anchors(kernel, values['base'], lo, hi)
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
    y = {s: tr.fwd(values[s]) for s in SCENARIOS}
    inner = TwoPiece.from_anchors(NormalKernel(), y['base'], (lo[0], y[lo_s]), (hi[0], y[hi_s]))
    return dict(status='ok', dist=Bounded(tr, inner), derived=dict(
        downside_scale_transformed=inner.s_down, upside_scale_transformed=inner.s_up,
        transform=sup['kind'], source='derived exactly from the approved anchors in the '
                                      'transformed space'))


def spec_fingerprint(spec):
    return fingerprint(spec)


# ------------------------------------------------------------------------------ tail measures
def beyond(dist, x, direction):
    """P(X <= x) for direction 'below', P(X >= x) for 'above' (continuous: = P(X > x))."""
    if direction == 'below':
        return dist.cdf(x)
    if isinstance(dist, Deterministic):
        return 1.0 if dist.base >= x else 0.0
    return dist.sf(x)


def conditional_mean(dist, x, direction):
    """E[X | X <= x] ('below') or E[X | X > x] ('above'); None when undefined (zero
    probability or infinite first moment). Returns (value, kind)."""
    p = beyond(dist, x, direction)
    if p <= 0.0:
        return None, 'undefined: zero probability beyond the threshold'
    part = dist.lower_partial(x) if direction == 'below' else dist.upper_partial(x)
    if part is None:
        return None, 'undefined: the distribution has no finite mean (Student-t nu <= 1)'
    return part / p, dist.moments_kind


def tail_report(dist, values, percentiles, driver_id, thresholds=(), stress=()):
    """The extreme-tail measures of one calibrated distribution."""
    d = DRIVERS[driver_id]
    rows = []
    for label, x in thresholds:
        for direction in ('below', 'above'):
            adverse = (d['adverse_direction'] == 'lower') == (direction == 'below') \
                if d['adverse_direction'] in ('lower', 'higher') else None
            cm, kind = conditional_mean(dist, x, direction)
            rows.append(dict(label=label, threshold=x, direction=direction, adverse=adverse,
                             probability=beyond(dist, x, direction), conditional_mean=cm,
                             conditional_mean_kind=kind))
    scen = []
    for s in SCENARIOS:
        v = (values or {}).get(s)
        if v is None:
            continue
        scen.append(dict(scenario=s, value=v, probability_below=dist.cdf(v),
                         probability_above=beyond(dist, v, 'above'),
                         assigned_percentile=None if percentiles is None else percentiles[s]))
    st = [dict(label=s['label'], value=s['value'], probability_below=dist.cdf(s['value']),
               probability_above=beyond(dist, s['value'], 'above'),
               note='unweighted stress scenario: no probability is assigned to it; the '
                    'numbers are the calibrated distribution\'s tail probabilities beyond it')
          for s in stress]
    return dict(thresholds=rows, scenarios=scen, stress=st)


def summarize(dist):
    """Quantiles, moments (with their status), mode and asymmetry."""
    q = {name: dist.ppf(u) for u, name in QUANTILE_LEVELS}
    mean, var = dist.mean, dist.variance
    if isinstance(dist, Deterministic):
        ms = dict(mean='exact', variance='exact', mode='exact (the single value)')
    elif isinstance(dist, Bounded):
        ms = dict(mean='numerical (Simpson quadrature, error estimate attached)',
                  variance='numerical (Simpson quadrature, error estimate attached)',
                  mode='numerical (grid search and golden-section refinement)')
    else:
        ms = dict(mean='analytic' if mean is not None else
                  'UNDEFINED (Student-t nu <= 1: the mean does not exist)',
                  variance='analytic' if var is not None else
                  'UNDEFINED (Student-t nu <= 2: the variance is infinite or undefined)',
                  mode='exact: the median (the density is largest there; it may jump there)')
    out = dict(quantiles=q, median=dist.ppf(0.5) if not isinstance(dist, Deterministic)
               else dist.base, mode=dist.mode if isinstance(dist, Bounded) else dist.base,
               mean=mean, variance=var,
               sd=None if var is None else math.sqrt(max(var, 0.0)), moment_status=ms,
               downside_spread=q['P50'] - q['P10'], upside_spread=q['P90'] - q['P50'])
    out['asymmetry_ratio'] = (out['upside_spread'] / out['downside_spread']
                              if out['downside_spread'] > 0 else None)
    if isinstance(dist, Bounded):
        out['numerical_error'] = dist.numerical_error
    return out


# ------------------------------------------------------------------------------ comparisons
COMPARE_FIELDS = (('percentiles', 'percentile assignment'), ('method', 'distribution family'),
                  ('nu', 'tail shape (nu)'), ('support', 'economic support'))


def changed_fields(ref, alt):
    """Which assumptions differ between two (percentiles, spec) pairs."""
    out = []
    for key, label in COMPARE_FIELDS:
        a = ref['percentiles'] if key == 'percentiles' else ref['spec'][key]
        b = alt['percentiles'] if key == 'percentiles' else alt['spec'][key]
        if a != b:
            out.append(label)
    return out


def compare(driver_id, values, reference, alternatives):
    """Side-by-side calibration sensitivity holding the analyst's forecast values FIXED.
    ``reference`` and each alternative are dict(label, role, percentiles, spec). Alternatives
    are previews only: nothing is recorded, nothing overwrites the reference, and no probability
    weight is given to any specification. The spread across rows is UNCERTAINTY ABOUT THE
    STATISTICAL ASSUMPTIONS; the spread within each distribution is the randomness that the
    selected distribution generates."""
    rows = []
    for item in [reference] + list(alternatives):
        res = calibrate(driver_id, values, item['percentiles'], item['spec'])
        row = dict(label=item['label'], role=item['role'], status=res['status'],
                   problems=res.get('problems', []),
                   changed=[] if item is reference else changed_fields(reference, item),
                   method=item['spec']['method'], nu=item['spec']['nu'],
                   support=item['spec']['support'], percentiles=item['percentiles'])
        if res['status'] == 'ok':
            sm = summarize(res['dist'])
            row.update(quantiles=sm['quantiles'], mean=sm['mean'], sd=sm['sd'],
                       moment_status=sm['moment_status'],
                       below_bear=res['dist'].cdf(values['bear']) if values.get('bear')
                       is not None else None,
                       above_bull=beyond(res['dist'], values['bull'], 'above')
                       if values.get('bull') is not None else None)
        rows.append(row)
    return dict(values_fixed=dict(values), rows=rows,
                fixed=['the analyst forecast values (bear / base / bull)'] + [
                    label for key, label in COMPARE_FIELDS
                    if all(label not in r['changed'] for r in rows)],
                note='Comparison only: no specification is weighted, recorded or approved by '
                     'this view.')


def tail_shape_alternatives(spec, nus=(30.0, 10.0, 5.0, 3.0)):
    """Illustrative alternatives that keep the anchors and change ONLY the tail shape. They are
    explicit analyst-requested sensitivities, never defaults, and need a source to be approved."""
    out = []
    for nu in nus:
        alt = default_spec('piecewise_student_t_quantile', nu=nu,
                           sources=dict(nu='sensitivity only: not an approved assumption'),
                           stress=spec.get('stress', []))
        out.append(alt)
    return out
