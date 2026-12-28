# 14. P2-0 specification: regression and CI running time

Status: **PROPOSED. Not authorized.** Nothing here has been applied to the repository. Measurements were made for planning.

## 14.1 Objective

Make the slowest CI job clearly faster, so that P2-1 can add tests safely. Every test, assertion, tolerance, path count, skip rule and time limit
stays exactly as it is.

**Why now.** The time limit is 25 minutes. The slowest job took 21.3 minutes on the last cleared head and 22.8 on the first proposal head, with the same
tests.

## 14.2 Baseline

Measured with `evidence/profile_tests.py`: the full suite in one process, Python 3.13, two cores, with other work running at the same time.

| | Seconds | Share |
|---|---|---|
| Whole suite | 1,718 | 100% |
| Tests that open dashboard pages (28 modules) | 820 | 48% |
| All other tests | 897 | 52% |
| of which AASC, without pages | 439 | 26% |

- The three Python jobs and `clean-install` skip page tests, because the dashboard package is not installed. For **those** jobs, only the second group matters.
- Among tests without pages, the slowest 50 take 47% of the time, and 100 take 66%. 1,269 of 1,687 take under 0.1 seconds.
- Details: `evidence/test_profile_baseline.json`. That run missed one module of 27 tests (about 6 seconds), for the reason in section 14.5.

## 14.3 Where the time goes

**Main cause: one stored text is read again and again.** `ForecastSnapshot.content` in `credit_engine/aasc/versions.py` parses its full JSON text on every
access, also for a single fact such as the version number. Checks for "is this approval still valid?" ask thousands of times.

| Test | Time under the profiler | Spent parsing JSON |
|---|---|---|
| `TestSevenPlayers` (one test) | 70 s | 48 s, in 380,478 reads |
| `test_aasc_t5b_review` | about 103 s | 88 s, in 633,231 reads |
| One dashboard page test | 32 s | 14 s, in 65,015 reads |

**Second cause: the covenant workspace tests** (`test_cov_ws_*`) build a complete session of about 5 seconds for nearly every test. Much of that time is
deliberate checking of stored results. Those checks must stay.

**Smaller:** the AASC evaluation core ran 481 times and produced 222 different results. The repeats took 71 seconds, 4% of the suite.

## 14.4 Work

### Part A — tests only (decision P10)

| Step | Change | Expected effect |
|---|---|---|
| A1 | Fix the order dependency of `test_aasc_t2_methods` (section 14.5) | none; removes a hidden fault |
| A2 | In `test_cov_ws_*`: build the expensive **immutable** inputs once per class. Each test still gets its own fresh session | the largest saving available in tests; to be measured |
| A3 | In AASC tests: share immutable evaluation records within a class where the inputs are identical | at most about 60 s in total |
| A4 | Keep a timing report as a downloadable file from a manual run | visibility |

### Part B — one read path in approved code (decision P14)

`ForecastSnapshot` would read its immutable facts once, when it is created: version, kind, parent version, and one stored text per point. `content`,
`points`, `meta` and `point()` keep returning **fresh copies**. No format, fingerprint, rule or result changes.

**Trial on a scratch copy** (not in this repository; the change was about 20 lines):

| | Before | After |
|---|---|---|
| Whole suite | 1,718 s | 874 s |
| Tests without pages | 897 s | 562 s |
| Page tests | 820 s | 312 s |
| Slowest single test (`TestSevenPlayers`) | 57.4 s | 7.9 s |
| Result | – | 1,922 tests, no failure, no skip |

Both are single runs on a busy machine, so the figures are indicative. A later run of the unchanged suite on the quiet machine took 1,742 s. The per-module table is in `evidence/test_profile_trial.json`.

If CI shrinks in the same proportion, the slowest job would fall from about 23 to about 14–15 minutes. **This is an estimate, not a promise**: CI
machines differ.

**Recommendation: B first, then measure, then only as much of A as is still useful.** B removes the main cause and touches few lines. A adds sharing between
tests, which brings its own risks.

If the owner prefers tests only, A alone is possible, but the evidence suggests a much smaller gain.

## 14.5 Shared state and test order

| Risk | Where | Rule |
|---|---|---|
| A module loads only if another one was loaded first | `tests/test_aasc_t2_methods.py` uses `importlib.util` without importing it. It works in the normal run by luck | A1: import it explicitly |
| Registries for the whole process | `_ISSUED` in `aasc/contractual/record.py`, `_ISSUED_ARTIFACTS` in `comprehensive.py`: a test could pass because an earlier test issued the same ID | Tests of "not issued" use content no other test creates, or a separate process |
| Existing shared caches | `_CACHE` in `test_risk_residual.py` and `dated_risk_helpers.py` | Keep; confirm that no test changes them |
| Ledgers | Forecast, anchor and dependence ledgers can change | **Never** shared between tests |
| Dashboard sessions | Change with every click | **Never** shared |
| Evaluation records, contract versions, snapshots | Immutable | May be shared within one class |

**Order checks.** Run the suite in the normal order, in reverse order of modules, and in two random orders with recorded seeds. Also run each changed module
alone. All must pass.

## 14.6 Procedure

1. **Baseline.** On the starting commit, on one quiet machine: three full runs with the profiler. Record all three, not the best.
2. **Inventory.** Save the list of test names, the number of assertions by module (counted by reading the source), skips, and every tolerance and path count.
3. **Change one thing.** Part B or one step of part A for each commit.
4. **Compare.** The same three runs on the same machine. Report the middle value and the spread.
5. **Same results.** Evaluation IDs, attribution fingerprints and page outputs of the shipped examples are identical to the last digit, before and after.
6. **Faults still found.** Plant at least ten faults and confirm that the same tests fail before and after. At least three concern part B: a changed point value,
   a changed parent version, and a caller who alters a returned copy.
7. **CI.** One normal run on the final head. If a runner is slow, report it. **Do not repeat runs to get a better time.**

## 14.7 Acceptance

1. Same test names, count and skips. No assertion removed or weakened; the inventory shows it.
2. No change to CI files, time limits, tolerances, path counts or numerical settings.
3. All runs of step 14.5 pass.
4. Results of step 5 identical. All planted faults still found.
5. The middle running time on the same machine falls by at least 25% for tests without pages.
6. **Performance goal, not a pass mark:** the slowest CI job at or below 18 minutes. The report states the measured time and runner differences, whatever they
   are.
7. For part B: new tests show that returned copies are independent, snapshots stay immutable, and a damaged stored text is still detected.
8. Independent review before merging. One pull request for B; a separate one for A if needed.

**Stop and ask** if a gain would need a change to any other approved module, a removed check, or shared changeable state.

## 14.8 Dependencies

None. It can start as soon as P10 is approved, and P14 for part B. It should finish before the first P2-1 milestone, which will add up to 90 seconds.
