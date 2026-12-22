# CI timeout margin (infrastructure note; no configuration change made)

Status: open, owner decision required. Raised during the AASC Tranche IV review cycle on PR #24. This is not a financial-methodology
issue.

## Observation
- `.github/workflows/tests.yml` sets `timeout-minutes: 15` on the three full-suite jobs (`test` matrix, `clean-install`, `workspace`).
- On `2ca713e` (workflow run 50994832950):
  - `test (3.12)` and `clean-install` were cancelled twice by the timeout.
  - They passed on the second re-run, with clean-install at 14 min 59 s.
  - The same 1,629 pre-existing tests took 852 s on the slow runner against 600 s on an earlier run, so runner speed varies by
    about 40%.
- The margin was already thin before the Tranche IV review work: on `d1381ae`, `test (3.10)` took 14.75 min and clean-install
  14.1 min.
- Each review cycle adds tests: the Tranche IV modules add about 2–3 min of test-job time on slow runners.

## Options (each requires explicit owner authorisation)
1. A narrow CI-only change: raise `timeout-minutes` (for example to 25) on the full-suite jobs, with no test removed, skipped or
   altered.
2. Measured test-runtime work, for example shared module-level fixtures or cached evaluations in the Tranche IV tests. This needs
   evidence that coverage is unchanged.
3. Split the suite across more jobs.

The independent re-reviewer (comment 7954325484) recommends option 1 or 2 as a separate, explicitly authorised change. Until then the
CI configuration is unchanged, and timeout cancellations are re-run and reported rather than worked around.
