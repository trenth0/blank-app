"""AASC Tranche II (AASC-04b / AASC-05): standard symmetric kernels for the two-piece quantile
methodology. Standard library only (no SciPy), deterministic.

A kernel is a standard distribution T, symmetric about 0, with:
  cdf(t), sf(t) = P(T > t) (computed directly so far tails do not cancel), pdf(t), ppf(u),
  G(t): an antiderivative of t * pdf(t) with G(+-inf) = 0, used for exact partial moments
        E[T 1{a < T <= c}] = G(c) - G(a) (None when E|T| is infinite),
  m1 = E[T 1{T > 0}] (None when undefined), m2 = E[T^2] (None when undefined).

NormalKernel: the standard normal. G(t) = -phi(t); m1 = 1/sqrt(2 pi); m2 = 1.

StudentTKernel(nu), nu >= 1 (the analyst's tail-shape ASSUMPTION; never inferred here):
  pdf  f(t) = Gamma((nu+1)/2) / (sqrt(nu pi) Gamma(nu/2)) * (1 + t^2/nu)^(-(nu+1)/2)
  sf   P(T > t) = 1/2 * I_{nu/(nu+t^2)}(nu/2, 1/2) for t >= 0 (regularized incomplete beta),
       by symmetry for t < 0.
  ppf  solved by a bracketed Newton / bisection iteration on sf (|step| <= 1e-14 relative).
  G(t) = -(nu + t^2)/(nu - 1) * f(t) for nu > 1 (d/dt G = t f(t)); E|T| infinite for nu <= 1.
  m1   = sqrt(nu) Gamma((nu-1)/2) / (2 sqrt(pi) Gamma(nu/2)) for nu > 1.
  m2   = nu / (nu - 2) for nu > 2; infinite for 1 < nu <= 2 (variance undefined).

NUMERICAL ACCURACY. The incomplete beta is evaluated with the modified Lentz continued fraction
(relative tolerance 1e-15, at most 600 terms; the symmetry I_x(a,b) = 1 - I_{1-x}(b,a) keeps the
fraction in its fast-converging region). Tests compare against closed forms (nu = 1, 2, 4) and
published t-table quantiles; agreement is ~1e-12 or better over the tested range, including
quantiles at 1e-9. nu is restricted to [1, 1000] (above ~1000 the kernel is normal to the
precision shown; below 1 the construction is refused as not economically interpretable).
"""
import math
from statistics import NormalDist

from .schema import AascError

NU_MIN, NU_MAX = 1.0, 1000.0
_N = NormalDist()
_SQ2 = math.sqrt(2.0)


class NormalKernel:
    name = 'normal'
    nu = None

    def cdf(self, t):
        if t == math.inf:
            return 1.0
        if t == -math.inf:
            return 0.0
        return 0.5 * math.erfc(-t / _SQ2)

    def sf(self, t):
        return self.cdf(-t)

    def pdf(self, t):
        if math.isinf(t):
            return 0.0
        return math.exp(-0.5 * t * t) / math.sqrt(2 * math.pi)

    def ppf(self, u):
        _check_u(u)
        return _N.inv_cdf(u)

    def G(self, t):
        return -self.pdf(t)

    @property
    def m1(self):
        return 1.0 / math.sqrt(2 * math.pi)

    @property
    def m2(self):
        return 1.0

    def describe(self):
        return dict(kernel='normal', nu=None)


def _check_u(u):
    if not isinstance(u, (int, float)) or isinstance(u, bool) or not 0.0 < u < 1.0:
        raise AascError(f'percentile {u!r} must be strictly between 0 and 1')


def _betacf(a, b, x):
    """Continued fraction of the incomplete beta (modified Lentz)."""
    tiny, eps = 1e-300, 1e-15
    qab, qap, qam = a + b, a + 1.0, a - 1.0
    c, d = 1.0, 1.0 - qab * x / qap
    d = 1.0 / (d if abs(d) > tiny else tiny)
    h = d
    for m in range(1, 601):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        d = 1.0 / (d if abs(d) > tiny else tiny)
        c = 1.0 + aa / c
        c = c if abs(c) > tiny else tiny
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            return h
    raise AascError('incomplete beta did not converge (numerical limit)')


def betainc(a, b, x):
    """Regularized incomplete beta I_x(a, b) for a, b > 0 and 0 <= x <= 1."""
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    lbt = (math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x)
           + b * math.log1p(-x))
    if x < (a + 1.0) / (a + b + 2.0):
        return math.exp(lbt) * _betacf(a, b, x) / a
    return 1.0 - math.exp(lbt) * _betacf(b, a, 1.0 - x) / b


class StudentTKernel:
    name = 'student_t'

    def __init__(self, nu):
        if isinstance(nu, bool) or not isinstance(nu, (int, float)) or not math.isfinite(nu) \
                or not NU_MIN <= nu <= NU_MAX:
            raise AascError(f'Student-t degrees of freedom must be a number in [{NU_MIN:g}, '
                            f'{NU_MAX:g}] (got {nu!r}); it is an analyst assumption, never '
                            'inferred from three anchors')
        self.nu = float(nu)
        self._logc = (math.lgamma((self.nu + 1) / 2) - math.lgamma(self.nu / 2)
                      - 0.5 * math.log(self.nu * math.pi))

    def pdf(self, t):
        if math.isinf(t):
            return 0.0
        return math.exp(self._logc - (self.nu + 1) / 2 * math.log1p(t * t / self.nu))

    def _upper(self, t):          # P(T > t) for t >= 0
        if t == math.inf:
            return 0.0
        # x = nu / (nu + t^2), written to avoid cancellation for large t
        x = 1.0 / (1.0 + t * t / self.nu)
        return 0.5 * betainc(self.nu / 2, 0.5, x)

    def sf(self, t):
        return self._upper(t) if t >= 0 else 1.0 - self._upper(-t)

    def cdf(self, t):
        return 1.0 - self._upper(t) if t >= 0 else self._upper(-t)

    def ppf(self, u):
        _check_u(u)
        if u == 0.5:
            return 0.0
        p = min(u, 1.0 - u)                     # solve P(T > t) = p for t > 0
        lo, hi = 0.0, 1.0
        while self._upper(hi) > p:
            lo, hi = hi, hi * 2.0
            if hi > 1e300:
                raise AascError('Student-t quantile outside the numerical range')
        t = 0.5 * (lo + hi)
        for _ in range(400):
            f = self._upper(t) - p
            if f > 0:
                lo = t
            else:
                hi = t
            dens = self.pdf(t)
            nt = t + f / dens if dens > 0 else 0.5 * (lo + hi)
            if not lo < nt < hi:
                nt = 0.5 * (lo + hi)
            if abs(nt - t) <= 1e-14 * max(1.0, abs(nt)) or hi - lo <= 1e-15 * max(1.0, hi):
                t = nt
                break
            t = nt
        return t if u > 0.5 else -t

    def G(self, t):
        if self.nu <= 1:
            return None
        if math.isinf(t):
            return 0.0
        return -(self.nu + t * t) / (self.nu - 1) * self.pdf(t)

    @property
    def m1(self):
        if self.nu <= 1:
            return None
        return math.exp(0.5 * math.log(self.nu) + math.lgamma((self.nu - 1) / 2)
                        - math.log(2 * math.sqrt(math.pi)) - math.lgamma(self.nu / 2))

    @property
    def m2(self):
        if self.nu <= 2:
            return None
        return self.nu / (self.nu - 2)

    def describe(self):
        return dict(kernel='student_t', nu=self.nu)


def kernel_for(spec_kernel, nu=None):
    if spec_kernel == 'normal':
        return NormalKernel()
    if spec_kernel == 'student_t':
        return StudentTKernel(nu)
    raise AascError(f'unknown kernel {spec_kernel!r}')
