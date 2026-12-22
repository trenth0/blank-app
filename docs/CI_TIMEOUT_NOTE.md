# CI timeout margin (infrastructure note; no configuration change made)

Status: **owner decision taken 2026-12-22: option 1.** The three full-suite job timeouts are raised from 15 to 25 minutes on the
infrastructure-only branch `infra/ci-timeout-25`, pending independent review. Raised during the AASC Tranche IV review cycle on PR #24.
This is not a financial-methodology issue.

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

## Change (infrastructure only; branch `infra/ci-timeout-25` from main `db7f92f`)
- `.github/workflows/tests.yml`: `timeout-minutes` goes from 15 to 25 on the `test` matrix job (Python 3.10 / 3.12 / 3.13),
  `clean-install` and `workspace`. Each has a comment giving the reason.
- Unchanged:
  - every test command (`python -m unittest -v`; the clean-install venv run; the workspace discovery and AppTest);
  - the Python version matrix;
  - dependency installation and requirements;
  - triggers, job names and steps.
  - `.github/workflows/run-model.yml` (5 minutes) is also unchanged; it runs the shipped model only and is far from its limit.
- No test, tolerance, skip condition, financial calculation or AASC methodology changed. A job still fails on any test failure, and
  now also on any run over 25 minutes.
- Margin: the slowest observed job was 14 min 59 s, which is about 40% headroom under 25 minutes. If later tranches push jobs towards
  25 minutes, the next step is measured test-runtime work or job splitting (options 2 and 3), not a further silent increase.
