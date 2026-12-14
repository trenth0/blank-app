"""V065 T3: deterministic constrained projections (TD8, TD11).

Two exact, deterministic projections, applied row by row (one row = one path and one
fiscal year), never by rejection and redraw:

1. Euclidean projection onto the probability simplex (revenue shares, TD8 R-B):

       s = argmin ||x - v||^2   subject to   x >= 0,  sum(x) = 1

   computed by the standard sort-and-threshold algorithm: x = max(v - theta, 0) with
   the unique theta making the sum one. Months outside the active set (zero analyst
   weight) are not part of the problem and stay exactly 0.

2. Least-squares projection with box bounds and one exact weighted aggregate
   (EBITDA margins and reference rates, TD11):

       x = argmin ||x - v||^2   subject to   lower <= x <= upper,  sum(a * x) = target

   with weights a >= 0, sum(a) = 1 over the months that carry weight. The KKT
   conditions give x = clip(v - lambda * a, lower, upper); g(lambda) = sum(a * x) is
   continuous and non-increasing in lambda, so lambda is found by bisection on a
   bracket where g runs from `upper` down to `lower`, followed by one exact step on
   the final linear piece. Feasible if and only if lower <= target <= upper; otherwise
   the input is refused (never relaxed). Months with zero weight do not enter the
   constraint and are returned as NaN (their value is economically undefined).

Numerical tolerance: the aggregate must be reproduced to TOLERANCE relative to
max(1, |target|); a failure raises instead of returning an approximate answer.
"""
import numpy as np

TOLERANCE = 1e-12
BISECTION_STEPS = 200


class ProjectionInfeasible(ValueError):
    """The constrained projection has no solution (e.g. target outside the hard bounds)."""


def project_simplex(v):
    """Rows of `v` (K x n, n >= 1) projected onto {x >= 0, sum x = 1}."""
    v = np.asarray(v, dtype=np.float64)
    if v.ndim != 2 or v.shape[1] == 0:
        raise ValueError('project_simplex needs a K x n array with n >= 1')
    if not np.all(np.isfinite(v)):
        raise ProjectionInfeasible('non-finite target in simplex projection')
    n = v.shape[1]
    u = -np.sort(-v, axis=1)                          # descending
    css = np.cumsum(u, axis=1) - 1.0
    idx = np.arange(1, n + 1, dtype=np.float64)
    cond = u - css / idx > 0
    rho = n - np.argmax(cond[:, ::-1], axis=1)        # 1-based index of the last True
    theta = css[np.arange(v.shape[0]), rho - 1] / rho
    x = np.maximum(v - theta[:, None], 0.0)
    err = np.abs(x.sum(axis=1) - 1.0)
    if np.any(err > TOLERANCE):
        raise ProjectionInfeasible(f'simplex projection did not sum to one (max error {err.max()})')
    return x


def project_box_aggregate(v, a, lower, upper, target):
    """Solve the box-and-aggregate projection for every row.

    v, a: K x n; a >= 0 with each row summing to one over its positive entries;
    lower < upper scalars; target: K. Returns (x, lam, bound) where bound is -1 / 0 / +1
    for months at the lower bound / inside / at the upper bound (0 for zero-weight
    months, whose x is NaN).
    """
    v = np.asarray(v, dtype=np.float64)
    a = np.asarray(a, dtype=np.float64)
    target = np.asarray(target, dtype=np.float64)
    if v.shape != a.shape or v.ndim != 2 or target.shape != (v.shape[0],):
        raise ValueError('project_box_aggregate: shape mismatch')
    if not (np.all(np.isfinite(v)) and np.all(np.isfinite(a)) and np.all(np.isfinite(target))):
        raise ProjectionInfeasible('non-finite input to the bounded projection')
    if np.any(a < 0):
        raise ProjectionInfeasible('aggregation weights must be non-negative')
    if not lower < upper:
        raise ProjectionInfeasible(f'lower bound {lower} must be below upper bound {upper}')
    active = a > 0
    if np.any(~active.any(axis=1)):
        raise ProjectionInfeasible('a row has no month with positive aggregation weight')
    wsum = np.where(active, a, 0.0).sum(axis=1)
    if np.any(np.abs(wsum - 1.0) > 1e-9):
        raise ProjectionInfeasible('aggregation weights must sum to one')
    scale = np.maximum(1.0, np.abs(target))
    bad = (target < lower - TOLERANCE * scale) | (target > upper + TOLERANCE * scale)
    if np.any(bad):
        rows = np.flatnonzero(bad)[:5].tolist()
        raise ProjectionInfeasible(
            f'annual aggregate outside the hard bounds [{lower}, {upper}] in rows {rows}: '
            'infeasible, refused (bounds are never relaxed)')

    def g(lam):
        x = np.clip(v - lam[:, None] * a, lower, upper)
        return np.where(active, a * x, 0.0).sum(axis=1)

    k = v.shape[0]
    lam = np.zeros(k)
    resid0 = g(lam) - target
    solved = np.abs(resid0) <= TOLERANCE * scale      # lambda = 0 already exact
    if not np.all(solved):
        safe_a = np.where(active, a, 1.0)
        lo_l = np.where(active, (v - upper) / safe_a, np.inf).min(axis=1) - 1.0   # g = upper
        hi_l = np.where(active, (v - lower) / safe_a, -np.inf).max(axis=1) + 1.0  # g = lower
        for _ in range(BISECTION_STEPS):
            mid = 0.5 * (lo_l + hi_l)
            above = g(mid) > target
            lo_l = np.where(above, mid, lo_l)
            hi_l = np.where(above, hi_l, mid)
        mid = 0.5 * (lo_l + hi_l)
        # exact step on the final linear piece (free months: strictly inside the bounds)
        y = v - mid[:, None] * a
        free = active & (y > lower) & (y < upper)
        slope = np.where(free, a * a, 0.0).sum(axis=1)
        step = np.where(slope > 0, (g(mid) - target) / np.where(slope > 0, slope, 1.0), 0.0)
        cand = mid + step
        better = np.abs(g(cand) - target) <= np.abs(g(mid) - target)
        lam = np.where(solved, 0.0, np.where(better, cand, mid))
    x = np.clip(v - lam[:, None] * a, lower, upper)
    resid = np.abs(np.where(active, a * x, 0.0).sum(axis=1) - target)
    if np.any(resid > TOLERANCE * scale):
        raise ProjectionInfeasible(f'bounded projection did not reproduce the aggregate '
                                   f'(max error {resid.max()}); refused')
    bound = np.where(active, (x >= upper).astype(np.int8) - (x <= lower).astype(np.int8), 0)
    x = np.where(active, x, np.nan)
    return x, lam, bound.astype(np.int8)


__all__ = ['TOLERANCE', 'ProjectionInfeasible', 'project_simplex', 'project_box_aggregate']
