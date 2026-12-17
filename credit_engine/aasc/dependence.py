"""AASC Tranche III (AASC-06 / AASC-07): cross-driver dependence and temporal persistence, the
mathematical layer. Standard library only, deterministic for a given seed.

What this is: a Gaussian copula over the analyst-approved MARGINAL distributions of Tranche II,
with a common-coefficient stationary vector AR(1) for the latent shocks across forecast periods,

    Z_1 = C e_1,   Z_t = phi Z_(t-1) + sqrt(1 - phi^2) C e_t,   C C' = R,   e_t ~ N(0, I) i.i.d.,
    X_(i,t) = Q_(i,t)(Phi(Z_(i,t))),

so every Z_(i,t) is exactly standard normal, the contemporaneous latent correlation is R in every
period and corr(Z_(i,t), Z_(j,s)) = R_ij phi^|t - s|. The marginal of every X_(i,t) is exactly the
approved Q_(i,t): nothing is standardised, recentred, rescaled, clipped, dropped or redrawn.

What it is not: a production credit simulation. Nothing here changes production operating
calculations, financing, PD, LGD, EAD, expected loss, lender IRR or covenants. R is a matrix of
LATENT Gaussian correlations: after the nonlinear marginal maps the operating values have
different Pearson correlations (reported separately, never claimed to equal R).
"""
import math
from array import array
from statistics import NormalDist

from .drivers import DRIVERS
from .schema import AascError

METHOD = 'gaussian_copula'
METHOD_VERSION = 1
PERSISTENCE_METHOD = 'common_ar1'
PERSISTENCE_VERSION = 1
RNG_NAME = 'python random.Random (MT19937), integer seed'
RNG_IMPL = 'aasc-latent-normal-1'
RNG_IMPL_NOTE = ('one 53-bit draw per standard normal: the low bit is the sign, the other 52 '
                 'bits give u = (k + 1/2) / 2^53 in (0, 1/2), z = -|Phi^-1(u)| signed; u is never '
                 '0, 1/2 or 1, so no probability endpoint is ever formed; draws are consumed in '
                 'the fixed order path, period, latent dimension')

# ---- numerical tolerances (justified in docs/AASC_TRANCHE_III.md section 4) --------------
EIG_TOL = 1e-10           # |eigenvalue| <= EIG_TOL is numerically zero; < -EIG_TOL indefinite
FACTOR_TOL = 1e-10        # pivoted-Cholesky pivots <= FACTOR_TOL end the factor (rank found)
RECON_TOL = 1e-10         # max |C C' - R| allowed; reported with every factor
NEAR_SINGULAR = 1e-6      # smallest eigenvalue below this (and above EIG_TOL): warning
VALIDATED_Z = 5.997807015007343   # |Phi^-1(1e-9)|: edge of the Tranche II validation grid
MAX_DRIVERS = 12
MAX_PERIODS = 10
MAX_PATHS = 20000
MAX_CELLS = 600000        # paths x periods x stochastic drivers held in memory (two arrays)
CONFIDENCE = ('low', 'medium', 'high')
SOURCES = ('analyst_judgment', 'historical_borrower_residuals', 'comparable_company_residuals',
           'industry_evidence', 'macro_financial_relationship', 'analyst_override')
_N = NormalDist()
Z975 = 1.959963984540054

# ---- driver roles and compatibility (no double counting of uncertainty) -----------------
ALTERNATIVE_REPRESENTATIONS = (
    dict(name='top-line revenue', primary=('revenue_growth',),
         alternative=('customer_retention', 'new_bookings', 'pricing_change'),
         reason='Revenue growth is the production representation of top-line performance; '
                'retention, new bookings and pricing are an alternative build-up of the SAME '
                'revenue. Randomising both counts top-line uncertainty twice, and a correlation '
                'between them cannot restore the mechanical identity revenue = f(retention, '
                'bookings, price). Select one representation.'),
)


def driver_role(driver_id):
    d = DRIVERS[driver_id]
    if d['classification'] == 'derived':
        return 'derived_output'
    return 'production_primitive' if d['engine_key'] is not None else 'extension_primitive'


ROLE_TEXT = dict(
    production_primitive='primitive operating input mapped to the production engine key '
                         '(preview only: the production engine is not changed)',
    extension_primitive='extension driver: recorded and previewed, NOT mapped into any '
                        'production calculation',
    derived_output='derived financial output: mechanically determined by its primitives; never '
                   'randomised independently',
    deterministic='approved deterministic treatment: a fixed value, no stochastic dimension and '
                  'no correlation')


def selection_problems(driver_ids):
    """Refusals for a driver selection: unknown, duplicate, derived outputs, alternative
    representations of the same economic driver, too many drivers."""
    out = []
    seen = set()
    for d in driver_ids:
        if d not in DRIVERS:
            out.append(f'unknown driver "{d}"')
        elif d in seen:
            out.append(f'driver "{d}" is selected twice')
        seen.add(d)
    for d in driver_ids:
        if d in DRIVERS and DRIVERS[d]['classification'] == 'derived':
            src = ', '.join(DRIVERS[d]['derived_from'])
            out.append(f'"{d}" is a derived output of {src}: randomise its primitives instead; '
                       'randomising it as well would count the same uncertainty twice')
    for rule in ALTERNATIVE_REPRESENTATIONS:
        a = [d for d in driver_ids if d in rule['primary']]
        b = [d for d in driver_ids if d in rule['alternative']]
        if a and b:
            out.append(f'{", ".join(a)} cannot be combined with {", ".join(b)} ({rule["name"]}): '
                       + rule['reason'])
    if len(set(driver_ids)) > MAX_DRIVERS:
        out.append(f'at most {MAX_DRIVERS} drivers can be selected')
    return out


# ---- linear algebra (small symmetric matrices) -----------------------------------------
def jacobi_eigen(a):
    """Eigenvalues (ascending) and unit eigenvectors (columns, same order) of a symmetric
    matrix by the cyclic Jacobi method; accurate to a few units of n * eps * ||A||."""
    n = len(a)
    a = [list(map(float, r)) for r in a]
    v = [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]
    for _ in range(100):
        off = math.fsum(a[i][j] ** 2 for i in range(n) for j in range(n) if i != j)
        if off <= 1e-30 * max(1.0, math.fsum(a[i][i] ** 2 for i in range(n))):
            break
        for p in range(n - 1):
            for q in range(p + 1, n):
                if abs(a[p][q]) < 1e-300:
                    continue
                theta = (a[q][q] - a[p][p]) / (2.0 * a[p][q])
                t = math.copysign(1.0, theta) / (abs(theta) + math.sqrt(theta * theta + 1.0))
                c = 1.0 / math.sqrt(t * t + 1.0)
                s = t * c
                for k in range(n):
                    akp, akq = a[k][p], a[k][q]
                    a[k][p], a[k][q] = c * akp - s * akq, s * akp + c * akq
                for k in range(n):
                    apk, aqk = a[p][k], a[q][k]
                    a[p][k], a[q][k] = c * apk - s * aqk, s * apk + c * aqk
                for k in range(n):
                    vkp, vkq = v[k][p], v[k][q]
                    v[k][p], v[k][q] = c * vkp - s * vkq, s * vkp + c * vkq
    order = sorted(range(n), key=lambda i: a[i][i])
    return [a[i][i] for i in order], [[v[k][i] for i in order] for k in range(n)]


def pivoted_cholesky(r, tol=FACTOR_TOL):
    """Factor C (n x rank, rows in the ORIGINAL driver order) with C C' = R up to the dropped
    pivots. Pivot = largest remaining diagonal; stops when it is <= tol (numerically singular:
    the rank is found, nothing is added to the diagonal). Returns (C, rank, max |C C' - R|)."""
    n = len(r)
    a = [list(map(float, row)) for row in r]
    piv = list(range(n))
    rank = n
    for k in range(n):
        q = max(range(k, n), key=lambda i: a[i][i])
        if a[q][q] <= tol:
            rank = k
            break
        a[k], a[q] = a[q], a[k]
        for row in a:
            row[k], row[q] = row[q], row[k]
        piv[k], piv[q] = piv[q], piv[k]
        a[k][k] = math.sqrt(a[k][k])
        for i in range(k + 1, n):
            a[i][k] /= a[k][k]
        for j in range(k + 1, n):
            for i in range(j, n):
                a[i][j] -= a[i][k] * a[j][k]
                a[j][i] = a[i][j]
    c = [[0.0] * rank for _ in range(n)]
    for i in range(n):
        for k in range(min(i + 1, rank)):
            c[piv[i]][k] = a[i][k]
    err = max((abs(math.fsum(c[i][k] * c[j][k] for k in range(rank)) - r[i][j])
               for i in range(n) for j in range(n)), default=0.0)
    return c, rank, err


def _det3(m):
    return (m[0][0] * (m[1][1] * m[2][2] - m[1][2] * m[2][1])
            - m[0][1] * (m[1][0] * m[2][2] - m[1][2] * m[2][0])
            + m[0][2] * (m[1][0] * m[2][1] - m[1][1] * m[2][0]))


def matrix_report(drivers, r):
    """Validation of an analyst correlation matrix over the ORDERED stochastic drivers. Never
    repairs: no symmetrisation, no jitter, no shrinkage, no nearest-PD projection, no clipped
    eigenvalues. status: 'ok' | 'invalid'. Exact symmetry and an exact unit diagonal are
    required (the matrix is an approved, fingerprinted artifact: a tolerance would leave it
    ambiguous which triangle is used)."""
    out = dict(status='invalid', problems=[], warnings=[], eigenvalues=None, rank=None,
               singular=False, near_singular=False, null_vectors=[], incompatible=[],
               factor=None, reconstruction_error=None, n=len(drivers))
    probs = out['problems']
    n = len(drivers)
    if len(set(drivers)) != n:
        probs.append('driver identities in the matrix must be unique')
    if n == 0:
        probs.append('at least one stochastic driver is required')
    if not isinstance(r, (list, tuple)) or len(r) != n or any(
            not isinstance(row, (list, tuple)) or len(row) != n for row in r):
        probs.append(f'the matrix must be {n} x {n} in the order {list(drivers)}')
        return out
    for i in range(n):
        for j in range(n):
            x = r[i][j]
            if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
                probs.append(f'entry ({drivers[i]}, {drivers[j]}) is not a finite number: {x!r}')
    if probs:
        return out
    for i in range(n):
        if r[i][i] != 1.0:
            probs.append(f'diagonal entry for {drivers[i]} is {r[i][i]!r}; it must be exactly 1')
        for j in range(i + 1, n):
            if r[i][j] != r[j][i]:
                probs.append(f'not symmetric: ({drivers[i]}, {drivers[j]}) = {r[i][j]!r} but '
                             f'({drivers[j]}, {drivers[i]}) = {r[j][i]!r} (no symmetrisation '
                             'is applied)')
            if not -1.0 <= r[i][j] <= 1.0:
                probs.append(f'({drivers[i]}, {drivers[j]}) = {r[i][j]!r} is outside [-1, 1]')
    if probs:
        return out
    ev, vec = jacobi_eigen(r)
    out['eigenvalues'] = ev
    if ev[0] < -EIG_TOL:
        probs.append(f'not positive semidefinite: smallest eigenvalue {ev[0]:.6g} < '
                     f'-{EIG_TOL:g}. These correlations cannot hold together; the matrix is NOT '
                     'repaired (no jitter, shrinkage or nearest-matrix projection).')
        load = sorted(range(n), key=lambda i: -abs(vec[i][0]))
        out['incompatible'] = incompatible_relationships(drivers, r)
        out['negative_direction'] = [(drivers[i], vec[i][0]) for i in load if
                                     abs(vec[i][0]) > 0.05]
        return out
    out['rank'] = sum(1 for x in ev if x > EIG_TOL)
    if out['rank'] < n:
        out['singular'] = True
        for kk in range(n - out['rank']):
            v = [vec[i][kk] for i in range(n)]
            out['null_vectors'].append([(drivers[i], v[i]) for i in range(n)
                                        if abs(v[i]) > 1e-8])
        out['warnings'].append(
            f'SINGULAR: numerical rank {out["rank"]} of {n} (eigenvalues within +-{EIG_TOL:g} '
            'of zero are treated as zero: an exact linear dependence such as a correlation of '
            'exactly +-1, or a numerically singular one). The pivoted Cholesky factor drops '
            f'pivots <= {FACTOR_TOL:g}, so the latent covariance it produces - including the '
            'latent variances - differs from the matrix by up to the reported reconstruction '
            f'error (<= {RECON_TOL:g}); marginals are preserved only within that error. '
            'Approval requires an explicit acknowledgement.')
    elif ev[0] <= NEAR_SINGULAR:
        out['near_singular'] = True
        out['warnings'].append(f'near-singular: smallest eigenvalue {ev[0]:.3g} (condition '
                               f'number {ev[-1] / ev[0]:.3g}): close to an exact linear '
                               'dependence between drivers.')
    c, rank, err = pivoted_cholesky(r)
    out['reconstruction_error'] = err
    if err > RECON_TOL or rank != out['rank']:
        probs.append(f'numerical factorisation not feasible: reconstruction error {err:.3g} '
                     f'(limit {RECON_TOL:g}), factor rank {rank}, eigenvalue rank {out["rank"]} '
                     '(an ambiguous numerical rank is refused, not resolved silently)')
        return out
    out['factor'], out['rank'] = c, rank
    out['status'] = 'ok'
    return out


def incompatible_relationships(drivers, r, limit=5):
    """Actionable diagnostics for an indefinite matrix: triples of drivers whose three
    correlations cannot hold together (negative 3 x 3 determinant), with the feasible interval
    for the third correlation given the other two."""
    n = len(drivers)
    found = []
    for i in range(n):
        for j in range(i + 1, n):
            for k in range(j + 1, n):
                sub = [[r[a][b] for b in (i, j, k)] for a in (i, j, k)]
                det = _det3(sub)
                if det < -EIG_TOL:
                    a, b = r[i][j], r[i][k]
                    w = math.sqrt(max(0.0, (1 - a * a) * (1 - b * b)))
                    found.append(dict(
                        drivers=(drivers[i], drivers[j], drivers[k]), determinant=det,
                        text=f'corr({drivers[i]}, {drivers[j]}) = {a:g} and corr({drivers[i]}, '
                             f'{drivers[k]}) = {b:g} require corr({drivers[j]}, {drivers[k]}) '
                             f'in [{a * b - w:.4f}, {a * b + w:.4f}]; it is {r[j][k]:g}'))
    found.sort(key=lambda x: x['determinant'])
    if not found:
        return [dict(drivers=tuple(drivers), determinant=None,
                     text='no three drivers conflict on their own: the inconsistency involves '
                          'four or more drivers jointly (see the eigenvector of the negative '
                          'eigenvalue)')]
    return found[:limit]


def identity(n):
    return [[1.0 if i == j else 0.0 for j in range(n)] for i in range(n)]


# ---- temporal persistence ---------------------------------------------------------------
def persistence_problems(p, require_provenance=False):
    out = []
    if not isinstance(p, dict):
        return ['the persistence specification must be an object']
    if p.get('method') != PERSISTENCE_METHOD or p.get('version') != PERSISTENCE_VERSION:
        out.append(f'persistence method must be {PERSISTENCE_METHOD} v{PERSISTENCE_VERSION} '
                   '(driver-specific persistence is a documented candidate extension, not '
                   'executable in Tranche III)')
    phi = p.get('phi')
    if phi is None:
        out.append('the persistence coefficient phi has not been set: it must be chosen '
                   'explicitly (phi = 0 is the explicit independent-period treatment); no '
                   'default is applied')
    elif isinstance(phi, bool) or not isinstance(phi, (int, float)) or not math.isfinite(phi):
        out.append(f'phi must be a finite number (got {phi!r})')
    elif not 0.0 <= phi < 1.0:
        out.append(f'phi = {phi!r} is outside [0, 1): negative (oscillating) persistence and '
                   'phi = 1 (a permanent latent deviation) are not authorised methodologies')
    if require_provenance:
        if p.get('source') not in SOURCES:
            out.append(f'the persistence source must be one of {list(SOURCES)}')
        if not str(p.get('rationale') or '').strip():
            out.append('the persistence assumption needs a rationale')
    return out


def driver_specific_persistence_check(r, phis):
    """DIAGNOSTIC ONLY (not executable in Tranche III): for a diagonal persistence matrix
    A = diag(phis) and stationary contemporaneous correlation R, the innovation covariance must
    be Q = R - A R A'. Returns its eigenvalues and whether it is positive semidefinite: independent
    univariate AR(1) updates with correlated innovations do NOT preserve R in general."""
    n = len(r)
    q = [[r[i][j] - phis[i] * r[i][j] * phis[j] for j in range(n)] for i in range(n)]
    ev, _ = jacobi_eigen(q)
    return dict(q=q, eigenvalues=ev, feasible=ev[0] >= -EIG_TOL,
                text=('feasible: Q is positive semidefinite' if ev[0] >= -EIG_TOL else
                      f'INCOMPATIBLE: Q = R - A R A\' has eigenvalue {ev[0]:.4g} < 0; no '
                      'innovation covariance can keep R with these coefficients'))


def latent_correlation(r, phi, i, t, j, s):
    """corr(Z_(i,t), Z_(j,s)) under the common-coefficient AR(1): R_ij phi^|t - s|."""
    return r[i][j] * (phi ** abs(t - s))


# ---- random numbers and the latent-to-value map ------------------------------------------
class LatentRng:
    """Seeded standard normals from a PRIVATE random.Random (never the global state)."""

    def __init__(self, seed):
        import random
        if isinstance(seed, bool) or not isinstance(seed, int) or not 0 <= seed < 2 ** 63:
            raise AascError('the seed must be a whole number in [0, 2^63)')
        self._r = random.Random(seed)

    def normal(self):
        b = self._r.getrandbits(53)
        u = ((b >> 1) + 0.5) / 9007199254740992.0           # (k + 1/2) / 2^53 in (0, 1/2)
        z = _N.inv_cdf(u)                                     # z < 0
        return -z if b & 1 else z


def normal_cdf(z):
    """Phi(z) via erfc: accurate in the lower tail (no 1 + erf cancellation)."""
    return 0.5 * math.erfc(-z / math.sqrt(2.0))


def normal_sf(z):
    return 0.5 * math.erfc(z / math.sqrt(2.0))


def _kernel_from_latent(kernel, z):
    """Kernel quantile at Phi(z), formed from the TAIL probability Phi(-|z|) so that no
    probability ever rounds onto 0 or 1. Normal kernel: exactly z."""
    if kernel.name == 'normal':
        return z
    if z == 0.0:
        return 0.0
    p = normal_cdf(-abs(z))
    if not p > 0.0:
        raise AascError(f'latent shock {z!r} lies beyond the representable tail probability: '
                        'the run fails (the draw is not clipped, dropped or redrawn)')
    w = kernel.ppf(p)                                         # w < 0
    return -w if z > 0 else w


def latent_value(dist, z):
    """X = Q(Phi(z)) for an approved Tranche II distribution, exactly (no standardising,
    recentring or rescaling)."""
    from . import methods as M
    if isinstance(dist, M.Deterministic):
        return dist.base
    if isinstance(dist, M.TwoPiece):
        w = _kernel_from_latent(dist.k, z)
        return dist.base + (dist.s_down if w < 0 else dist.s_up) * w
    if isinstance(dist, M.Bounded):
        return dist.t.inv(latent_value(dist.inner, z))
    raise AascError(f'unsupported distribution type {type(dist).__name__}')


# ---- robust aggregation ------------------------------------------------------------------
def _finite_list(xs, what):
    for x in xs:
        if not isinstance(x, (int, float)) or not math.isfinite(x):
            raise AascError(f'{what}: non-finite value {x!r} (aggregation refused)')


def robust_moments(xs):
    """Sample mean, variance, standard deviation without overflow: values are scaled by
    max |x| before summing (math.fsum). A variance beyond double range is None
    ('numerically unavailable'), never inf."""
    _finite_list(xs, 'moments')
    n = len(xs)
    if n < 2:
        return dict(n=n, mean=xs[0] if xs else None, variance=None, sd=None)
    m = max(abs(x) for x in xs)
    if m == 0.0:
        return dict(n=n, mean=0.0, variance=0.0, sd=0.0)
    ys = [x / m for x in xs]
    mu = math.fsum(ys) / n
    vs = math.fsum((y - mu) ** 2 for y in ys) / (n - 1)
    var = vs * m * m
    sd = math.sqrt(vs) * m
    return dict(n=n, mean=mu * m, variance=var if math.isfinite(var) else None,
                sd=sd if math.isfinite(sd) else None)


def pearson(xs, ys):
    """Sample Pearson correlation computed on max-abs scaled data (overflow-free); None when
    either series is constant (undefined)."""
    _finite_list(xs, 'correlation')
    _finite_list(ys, 'correlation')
    n = len(xs)
    if n != len(ys) or n < 2:
        raise AascError('correlation needs two aligned series of length >= 2')
    mx, my = max(abs(x) for x in xs), max(abs(y) for y in ys)
    if mx == 0.0 or my == 0.0:
        return None
    a = [x / mx for x in xs]
    b = [y / my for y in ys]
    ma, mb = math.fsum(a) / n, math.fsum(b) / n
    sab = math.fsum((p - ma) * (q - mb) for p, q in zip(a, b))
    saa = math.fsum((p - ma) ** 2 for p in a)
    sbb = math.fsum((q - mb) ** 2 for q in b)
    if saa <= 0.0 or sbb <= 0.0:
        return None
    return sab / math.sqrt(saa * sbb) if math.isfinite(sab) else None


def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    rk = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for kk in range(i, j + 1):
            rk[order[kk]] = (i + j) / 2.0 + 1.0
        i = j + 1
    return rk


def spearman(xs, ys):
    return pearson(ranks(xs), ranks(ys))


def spearman_reference(rho):
    """Spearman rank correlation of a bivariate normal (hence of any continuous Gaussian-copula
    pair): (6 / pi) arcsin(rho / 2)."""
    return 6.0 / math.pi * math.asin(rho / 2.0)


def empirical_quantile(sorted_xs, p):
    """Type-7 (linear interpolation) sample quantile of SORTED finite data, overflow-safe
    (AASC-III-R03): the two neighbours are combined as a convex combination when their signs
    differ (each term is finite) and as x_lo + w (x_hi - x_lo) when they share a sign (the
    difference cannot overflow); endpoints and ties return a data value exactly."""
    n = len(sorted_xs)
    if n == 0 or isinstance(p, bool) or not 0.0 <= p <= 1.0:
        raise AascError('empirical quantile needs data and a probability in [0, 1]')
    h = (n - 1) * p
    lo = min(int(math.floor(h)), n - 1)
    hi = min(lo + 1, n - 1)
    a, b, w = sorted_xs[lo], sorted_xs[hi], h - lo
    if not (math.isfinite(a) and math.isfinite(b)):
        raise AascError(f'empirical quantile: non-finite data value ({a!r}, {b!r})')
    if w == 0.0 or a == b:
        return a
    q = (1.0 - w) * a + w * b if (a < 0.0) != (b < 0.0) else a + w * (b - a)
    if not (math.isfinite(q) and a <= q <= b):
        raise AascError(f'empirical quantile not representable between {a!r} and {b!r}')
    return q


def wilson(k, n, z=Z975):
    """Wilson score 95% interval for a binomial proportion (sensible at 0 and n)."""
    p = k / n
    den = 1 + z * z / n
    c = (p + z * z / (2 * n)) / den
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    # at k = 0 (k = n) the lower (upper) limit is exactly 0 (1); elsewhere c -+ h is in (0, 1)
    return (0.0 if k == 0 else c - h), (1.0 if k == n else c + h)


def proportion(k, n):
    p = k / n
    lo, hi = wilson(k, n)
    out = dict(count=k, n=n, frequency=p, standard_error=math.sqrt(p * (1 - p) / n),
               wilson_95=(lo, hi))
    if k == 0:
        out['note'] = (f'0 of {n} paths: NOT proof that the event is impossible; the 95% upper '
                       f'bound is {hi:.2e}')
    return out


def bivariate_normal_cdf(h, k, rho, n=4000):
    """P(Z1 <= h, Z2 <= k) for a standard bivariate normal with correlation rho (raw numerical
    routine; use bivariate_reference for a qualified value). With f(t) = exp(-(h^2 - 2 hk sin t
    + k^2) / (2 cos^2 t)) / (2 pi) and a = asin(rho):
    rho >= 0: Phi(h) Phi(k) + integral_0^a f (both terms non-negative);
    rho < 0: max(0, Phi(h) + Phi(k) - 1) + integral_(-pi/2)^a f (anchored at rho = -1, both terms
    non-negative, no cancellation). Composite Simpson; rho = +-1 in closed form."""
    if rho >= 1.0:
        return normal_cdf(min(h, k))
    if rho <= -1.0:
        return max(0.0, normal_cdf(h) - normal_sf(k))
    a = math.asin(rho)

    def f(t):
        c = math.cos(t)
        if c <= 0.0:
            return 0.0 if h + k != 0.0 else math.exp(-h * h / 2.0) / (2 * math.pi)
        return math.exp(-(h * h - 2 * h * k * math.sin(t) + k * k) / (2 * c * c)) / (2 * math.pi)
    if rho >= 0.0:
        t0, base = 0.0, normal_cdf(h) * normal_cdf(k)
    else:
        t0, base = -math.pi / 2.0, max(0.0, normal_cdf(h) - normal_sf(k))
    step = (a - t0) / n
    s = f(t0) + f(a) + math.fsum((4 if i % 2 else 2) * f(t0 + i * step) for i in range(1, n))
    return base + s * step / 3.0


BIVARIATE_TOL = 1e-10


def bivariate_reference(h, k, rho):
    """QUALIFIED Gaussian-copula reference P(Z1 <= h, Z2 <= k; rho) (AASC-III-R03). The
    numerical integral is evaluated at two resolutions; status 'ok' only when they agree within
    BIVARIATE_TOL and the value lies inside the Frechet bounds
    [max(0, Phi(h) - Phi(-k)), min(Phi(h), Phi(k))]; otherwise 'unavailable' with the reason. It is
    a numerical reference, exact only at rho = 0, +-1 and h = k = 0."""
    lo = max(0.0, normal_cdf(h) - normal_sf(k))
    hi = min(normal_cdf(h), normal_cdf(k))
    out = dict(value=None, error_estimate=None, tolerance=BIVARIATE_TOL, status='unavailable',
               bounds=(lo, hi))
    if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in (h, k, rho)) or \
            not -1.0 <= rho <= 1.0:
        out['reason'] = 'non-finite arguments or correlation outside [-1, 1]'
        return out
    if rho in (1.0, -1.0) or rho == 0.0:
        v = bivariate_normal_cdf(h, k, rho)
        out.update(value=v, error_estimate=0.0, status='ok', method='closed form')
        return out
    try:
        v1 = bivariate_normal_cdf(h, k, rho, n=4000)
        v2 = bivariate_normal_cdf(h, k, rho, n=16000)
    except (OverflowError, ValueError, ZeroDivisionError) as e:
        out['reason'] = f'numerical integration failed ({e})'
        return out
    err = abs(v2 - v1)
    out['error_estimate'] = err
    if not math.isfinite(v2):
        out['reason'] = 'the numerical integral is not finite'
    elif err > BIVARIATE_TOL:
        out['reason'] = (f'resolution check failed: |S(16000) - S(4000)| = {err:.2e} > '
                         f'{BIVARIATE_TOL:g} (near-singular correlation with h != k)')
    elif not lo - BIVARIATE_TOL <= v2 <= hi + BIVARIATE_TOL:
        out['reason'] = f'value {v2!r} outside the Frechet bounds [{lo!r}, {hi!r}]'
    else:
        out.update(value=v2, status='ok',
                   method='Simpson in the angle asin(rho), checked at two resolutions')
    return out


def latent_threshold(dist, x, side):
    """(latent threshold c, sign) such that the event {X <= x} is {Z <= c} (side 'below') and
    {X > x} is {-Z < -c} (side 'above'), for a continuous approved marginal; c = Phi^-1(F(x))
    formed from the smaller tail probability."""
    p_lo, p_hi = dist.cdf(x), dist.sf(x)
    if p_lo <= 0.0:
        c = -math.inf
    elif p_hi <= 0.0:
        c = math.inf
    elif p_lo <= 0.5:
        c = _N.inv_cdf(p_lo)
    else:
        c = -_N.inv_cdf(p_hi)
    return c


def residual_correlations(observations, drivers, residual_kind, min_obs=12):
    """READ-ONLY historical residual correlation calculator (a PROPOSAL, never approved
    automatically). observations: list of dict(key=<unique period label>, values={driver:
    float or None}); residual_kind: 'forecast_error' or 'innovation' (levels of trending
    financial statement items are refused: they are not residuals). Missing-data policy:
    complete cases (listwise deletion), so the estimate is a valid correlation matrix.
    Approximate 95% intervals by Fisher z assume independent, bivariate-normal observations; serial
    correlation in the residuals invalidates them."""
    if residual_kind not in ('forecast_error', 'innovation'):
        raise AascError('residual_kind must be "forecast_error" or "innovation": correlations '
                        'of trending statement LEVELS are not evidence about forecast errors')
    keys = [o.get('key') for o in observations]
    if len(set(keys)) != len(keys) or any(k is None for k in keys):
        raise AascError('every observation needs a unique key (explicit alignment)')
    rows = []
    for o in observations:
        vals = [o.get('values', {}).get(d) for d in drivers]
        if any(v is None for v in vals):
            continue
        _finite_list(vals, f'observation {o["key"]}')
        rows.append(vals)
    n = len(rows)
    out = dict(drivers=list(drivers), n_observations=len(observations), n_complete=n,
               missing_policy='complete cases (listwise deletion)', residual_kind=residual_kind,
               status='proposal (never approved automatically)', matrix=None, intervals={},
               limitations=['approximate Fisher-z intervals assume independent bivariate-normal '
                            'observations', 'serial correlation, regime changes and small '
                            'samples make the estimate unreliable', 'no statistical confidence '
                            'beyond these intervals is claimed'])
    if n < min_obs:
        raise AascError(f'only {n} complete observations (minimum {min_obs}): no correlation '
                        'is estimated')
    cols = [[row[i] for row in rows] for i in range(len(drivers))]
    m = identity(len(drivers))
    for i in range(len(drivers)):
        for j in range(i + 1, len(drivers)):
            rho = pearson(cols[i], cols[j])
            if rho is None:
                raise AascError(f'{drivers[i]} or {drivers[j]} is constant: correlation '
                                'undefined')
            m[i][j] = m[j][i] = rho
            if abs(rho) < 1.0 and n > 3:
                zf, se = math.atanh(rho), 1.0 / math.sqrt(n - 3)
                out['intervals'][f'{drivers[i]}|{drivers[j]}'] = (
                    math.tanh(zf - Z975 * se), math.tanh(zf + Z975 * se))
    out['matrix'] = m
    return out


def new_values_array(size):
    return array('d', bytes(8 * size))
