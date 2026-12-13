"""Planted-defect (mutation) checks for V0.5: risk aggregation and uncertainty,
F1 tax losses, F2 borrowing availability, F6 economic loss, derived path sets,
dependency resolution and comparison pairing.

Each mutation weakens one calculation in a temporary copy of the repository and
runs the risk test modules; every mutation must be DETECTED. Run manually:

    python validation/risk_mutations.py [repo_root]

Exit status 1 if any mutation survives or a pattern no longer matches the code.
Paths in M are relative to credit_engine/.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent)
TESTS = ['tests.test_risk_aggregate', 'tests.test_risk_outcomes', 'tests.test_adversarial_v05', 'tests.test_tax_loss',
         'tests.test_availability', 'tests.test_economic_loss', 'tests.test_path_derivation',
         'tests.test_dependency_resolution', 'tests.test_contracts_availability',
         'tests.test_review_v05', 'tests.test_review_v05_r03b']
M = [
    # LGD averaged by count instead of by exposure
    ('risk/aggregate.py', "    lgd = (undefined(no_def) if k == 0 else\n           _ratio(total_loss, total_ead, 'zero_total_default_exposure'))",
     "    lgd = (undefined(no_def) if k == 0 else\n           value(sum(getattr(o, loss_key) / getattr(o, ead_key) for o in positive) / max(len(positive), 1)))"),
    # EL averaged over defaults instead of all paths
    ('risk/aggregate.py', "    el = total_loss / n\n", "    el = total_loss / max(k, 1)\n"),
    # zero-EAD defaults excluded from conditional EAD
    ('risk/aggregate.py', "    cead = _ratio(total_ead, k, no_def)", "    cead = _ratio(total_ead, len(positive), no_def)"),
    # identity check disabled
    ('risk/aggregate.py', "    holds = abs(diff) <= IDENTITY_RTOL * max(abs(el), 1e-300)", "    holds = True"),
    # censored paths counted as defaults in the last year
    ('risk/aggregate.py', "        if o.default_year is not None and pred(o):\n            counts[o.default_year - 1] += 1",
     "        if pred(o):\n            counts[(o.default_year or o.horizon_years) - 1] += 1"),
    # reliability flags driven by defaults instead of loss events
    ('risk/uncertainty.py', "                  borrower_lgd=borrower_losses, lender_el=lender_losses,",
     "                  borrower_lgd=int(dflt.sum()), lender_el=int(dflt.sum()),"),
    # zero-width interval not flagged
    ('risk/uncertainty.py', "    if hi - lo <= 0:\n        flags.append('zero_width_not_certainty')", "    pass"),
    # bootstrap drawn from the path-generation stream
    ('risk/uncertainty.py', "    rng = stream(seed, STREAM_BOOTSTRAP)", "    rng = stream(seed, 0)"),
    # lender exposure counted after exit (lender EAD taken from the borrower)
    ('risk/outcomes.py', "            principal_loss=get('principal_loss'), lender_ead=get('lender_exposure_at_default'),",
     "            principal_loss=get('principal_loss'), lender_ead=get('exposure_at_default'),"),
    # Wilson interval replaced by the normal approximation
    ('risk/uncertainty.py', "    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den",
     "    centre, half = p, z * math.sqrt(p * (1 - p) / n)"),
    # ---- V0.5.2 F1 tax losses
    ('taxes.py', "    limit = settings.utilization_cap_pct * max(0.0, taxable_income)",
     "    limit = max(0.0, taxable_income)"),                                   # cap ignored
    ('taxes.py', "            if v[0] + settings.expiry_years <= year:",
     "            if v[0] + settings.expiry_years < year:"),                    # expiry one year late
    ('taxes.py', "    taxes = max(0.0, after) * rate", "    taxes = after * rate"),  # refunds
    ('taxes.py', "    if generated > 0.0:\n        vintages.append", "    if False:\n        vintages.append"),
    ('taxes.py', "    vintages = [list(v) for v in state]", "    vintages = state"),  # shared state
    # ---- V0.5.3 F2 availability
    ('availability.py', "        return min(commitment, av.limits[year - 1])",
     "        return av.limits[year - 1]"),                                    # limit above commitment
    ('availability.py', "        return av.undefined_treatment == BLOCK",
     "        return av.undefined_treatment != BLOCK"),
    ('availability.py', "    return prior_row[METRIC_FIELDS[av.metric]]",
     "    return av.first_year_value"),                                       # stale observation
    ('availability.py', "    return OPERATORS[av.operator](value, av.threshold)", "    return False"),
    ('waterfall.py', "            d = min(need - draws, avail[s.id][1])",
     "            d = min(need - draws, max(0.0, s.commitment - s.principal))"),  # capacity ignored
    ('reconciliation.py', "                if f['draw'] > f['draw_capacity'] + tol:", "                if False:"),
    # ---- V0.5.5 F6 economic loss
    ('risk/discount.py', "    pv_recovery = recovery / (1.0 + rate) ** delay", "    pv_recovery = recovery"),
    ('risk/discount.py', "    return pv_recovery, at_default, at_default / (1.0 + rate) ** default_year",
     "    return pv_recovery, at_default, at_default / (1.0 + rate) ** delay"),
    # ---- V0.5.4 derivation, dependency resolution, pairing
    ('paths/derive.py', "    if lineage['parent_path_set_fingerprint'] != meta.get('path_set_fingerprint'):",
     "    if False:"),
    ('paths/derive.py', "    'company.opening_cash': ('company', 'opening_cash'),",
     "    'company.opening_cash': ('company', 'opening_cash'),\n    'company.opening_revenue': ('company', 'opening_revenue'),"),
    ('contracts/schema.py', "            and r['economic_inputs_fingerprint'] == economic_inputs_fingerprint)", "            )"),
    ('risk/compare.py', "    if pa['path_set_fingerprint'] != pb['path_set_fingerprint']:", "    if False:"),
    # ---- Block 4 adversarial review: outcome-boundary invariants
    ('risk/outcome_set.py', "        if o.recovery_value > o.distributable_value + CHECK_TOL * max(1.0, o.distributable_value):",
     "        if False:"),                                                          # recovery above distributable
    ('risk/outcome_set.py', "    if o.lender_original_exit_year != exit_year:", "    if False:"),   # exit year unchecked
    ('risk/outcome_set.py', "            if seen.setdefault(f.facility_id, attrs) != attrs:", "            if False:"),  # static attrs
    ('risk/outcome_set.py', "    if lender_opening is None or any(not _close(o.lender_opening_exposure, lender_opening)\n                                     for o in outs):",
     "    if False:"),                                                          # opening exposure unchecked
    ('risk/outcome_set.py', "        elif f.ead > CHECK_TOL:", "        elif False:"),                 # closed facility with EAD
    # ---- V05-R03b: existing recovery identities at the outcome boundary
    ('risk/outcome_set.py', "    if not _close(f.principal_loss, max(0.0, f.principal_at_default - f.recovery_value)):",
     "    if False:"),                                                          # principal-first unchecked
    ('risk/outcome_set.py', "    if o.default_year is not None and not p:\n        p.extend(_allocation_problems(o))",
     "    if False:\n        p.extend(_allocation_problems(o))"),                  # waterfall allocation unchecked
    ('risk/outcome_set.py', "    if f.principal_at_default > f.ead + CHECK_TOL * max(1.0, f.ead):\n        p.append('principal at default exceeds EAD')",
     "    if False:\n        p.append('principal at default exceeds EAD')"),     # facility principal bound
    ('risk/outcome_set.py', "    if opening['lender'] > opening['borrower'] + CHECK_TOL * max(1.0, opening['borrower']):",
     "    if False:"),                                                          # lender > borrower opening
    ('risk/outcome_set.py', "    if not isinstance(opening, dict) or not all(_finite_amount(opening.get(k)) for k in ('borrower', 'lender')):",
     "    if not isinstance(opening, dict):"),                                  # NaN / negative opening accepted
    # ---- review cycle 1 (V05-R01..R03)
    ('risk/outcome_set.py', "    return all(float(v) == 0.0 for series in vol.values() for v in series)",
     "    return True"),                                      # determinism from realized paths
    ('risk/compare.py', "    if not economic and not same_inputs:", "    if False:"),
    ('risk/compare.py', "    if economic and not _linked(pa, pb):", "    if False:"),
    ('risk/compare.py', "    if [o.path_id for o in a.outcomes] != [o.path_id for o in b.outcomes]:", "    if False:"),
    ('risk/outcome_set.py', "    if not outs:\n", "    if False:\n"),
    ('risk/outcome_set.py', "    for total, field in TOTALS:\n", "    for total, field in ():\n"),
    ('risk/outcome_set.py', "        if any(abs(getattr(o, k)) > CHECK_TOL for k in AT_DEFAULT):", "        if False:"),
]
failures = 0
for fname, old, new in M:
    with tempfile.TemporaryDirectory() as tmp:
        dst = pathlib.Path(tmp) / 'r'
        shutil.copytree(root, dst, ignore=shutil.ignore_patterns('.git', '__pycache__'))
        f = dst / 'credit_engine' / fname
        s = f.read_text()
        if old not in s:
            print('PATTERN MISSING', fname, old[:60])
            failures += 1
            continue
        f.write_text(s.replace(old, new, 1))
        r = subprocess.run([sys.executable, '-m', 'unittest', *TESTS], cwd=dst,
                           capture_output=True, text=True)
        failures += r.returncode == 0
        print('DETECTED' if r.returncode else 'SURVIVED', fname, new.strip()[:60].replace('\n', ' '))
print(f'{len(M) - failures}/{len(M)} mutations detected')
sys.exit(1 if failures else 0)
