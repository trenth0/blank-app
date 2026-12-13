"""Planted-defect (mutation) checks for the V0.6 comparison layer.

Each mutation weakens one calculation or protection in a temporary copy of the
repository; the comparison test modules must then fail (DETECTED).

    python validation/compare_mutations.py [repo_root]
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent)
TESTS = ['tests.test_comparison_core', 'tests.test_comparison_stats', 'tests.test_comparison_attribution',
         'tests.test_comparison_output', 'tests.test_comparison_validation',
         'tests.test_comparison_review1', 'tests.test_comparison_conflicts']
R1 = ['tests.test_comparison_review1']
R2 = ['tests.test_comparison_conflicts']
M = [
    # ---- V6-D2 paired SE / normal interval
    ('uncertainty.py', "    se = _sd(d) / math.sqrt(n)\n    out['standard_error'] = value(se)",
     "    se = 2 * _sd(d) / math.sqrt(n)\n    out['standard_error'] = value(se)"),               # wrong SE
    ('uncertainty.py', "    if changed < threshold:\n        flags.append('unreliable_few_changed_paths')\n        out['interval'] = undefined(",
     "    if False:\n        flags.append('unreliable_few_changed_paths')\n        out['interval'] = undefined("),  # rule ignored
    # ---- V6-D3 Newcombe
    ('uncertainty.py', "        c = b - n / 2 if b > n / 2 else (0.0 if b >= 0 else b)", "        c = b"),  # no phi correction
    ('uncertainty.py', "    lower = d - math.sqrt(max(0.0, (p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2))",
     "    lower = l1 - u2"),                                                                   # marginal Wilson difference
    ('uncertainty.py', "    upper = d + math.sqrt(max(0.0, (p2 - l2) ** 2 - 2 * phi * (p2 - l2) * (u1 - p1) + (u1 - p1) ** 2))",
     "    upper = d + math.sqrt(max(0.0, (p1 - l1) ** 2 - 2 * phi * (p1 - l1) * (u2 - p2) + (u2 - p2) ** 2))"),  # symmetric upper
    # ---- V6-D5 shared bootstrap indices
    ('uncertainty.py', "            for k in ('lender', 'borrower', 'pd'):\n                st[k][sl] = arr[k][idx].sum(1) / n",
     "            for k in ('lender', 'borrower', 'pd'):\n                st[k][sl] = arr[k][idx[::-1] if st is not stats[0] else idx].sum(1) / n"),  # pairing broken
    # ---- V6-D7 Bonferroni
    ('uncertainty.py', "            adj = 1 - (1 - confidence) / family_size\n            za = z_for(adj)",
     "            adj = confidence\n            za = z_for(adj)"),
    # ---- V6-D9 tail
    ('uncertainty.py', "    k = max(1, math.ceil(TAIL_FRACTION * n))", "    k = max(1, int(TAIL_FRACTION * n))"),
    # ---- V0.6.1 migration / paired estimators
    ('paired.py', "                              delta=(t['n01'] - t['n10']) / n, migration=t)",
     "                              delta=(t['n10'] - t['n01']) / n, migration=t)"),
    ('paired.py', "        if da and db:\n            timing['earlier' if yb < ya else 'same_year' if yb == ya else 'later'] += 1",
     "        if da and db:\n            timing['later' if yb < ya else 'same_year' if yb == ya else 'earlier'] += 1"),
    # ---- V0.6.2 decompositions
    ('paired.py', "            avoided -= la[i]", "            avoided += la[i]"),
    ('paired.py', "            exposure += (eb - ea) * (ra + rb) / 2\n            lgd += (rb - ra) * (ea + eb) / 2",
     "            exposure += (eb - ea) * ra\n            lgd += (rb - ra) * (ea + eb) / 2"),
    ('paired.py', "            phi[k] += (prod(cur) - before) / 6", "            phi[k] += (prod(cur) - before) / 3"),
    # ---- V0.6.0 basis
    ('basis.py', "        side['attribution_eligible'] = (pair['kind'] == PURE_CONTRACT and",
     "        side['attribution_eligible'] = (True and"),
    ('basis.py', "    partial = any(s['evaluation_scope'] != COMPLETE for s in sides)", "    partial = False"),
    # ---- V0.6.4 attribution
    ('attribution.py', "            w = factorial(r) * factorial(K - r - 1) / factorial(K)", "            w = 1 / K"),
    ('attribution.py', "    if infeasible:\n        return dict(value=None,", "    if False:\n        return dict(value=None,"),
    ('attribution.py', "                    acknowledge_dependencies=False)          # V6-D10: never acknowledged here",
     "                    acknowledge_dependencies=True)"),
    ('attribution.py', "    if full_version.terms_fingerprint != alternative.terms_fingerprint:\n        p.append('applying every",
     "    if False:\n        p.append('applying every"),
    ('attribution.py', "        if overlap:", "        if False:"),
    # ---- V0.6.5 output integrity
    ('output.py', "    if not isinstance(fp, dict) or fp.get('comparison') != sha256(canonical_json(body)):",
     "    if not isinstance(fp, dict):"),
    # ---- correction cycle 1 (V06-R01..R03): checked by tests.test_comparison_review1
    ('attribution.py', "            version=version.version_fingerprint, terms=version.terms_fingerprint,",
     "            version=version.terms_fingerprint, terms=version.terms_fingerprint,", R1),          # terms-only cache identity
    ('attribution.py', "    if got != want:\n        raise AttributionError(['internal consistency", "    if False:\n        raise AttributionError(['internal consistency", R1),
    ('attribution.py', "    if problems:\n        p.append('the alternative is not executable", "    if False:\n        p.append('the alternative is not executable", R1),
    ('attribution.py', "        if ident(alternative) != ident(full_version):", "        if False:", R1),
    ('attribution.py', "    if alternative.contract_id != baseline.contract_id or full_version.contract_id != baseline.contract_id:",
     "    if False:", R1),
    ('output.py', "            if problems:\n                raise ComparisonRefused(", "            if False:\n                raise ComparisonRefused(", R1),
    ('binding.py', "    if att.get('fingerprint') != attribution_fingerprint(att):", "    if False:", R1),
    ('binding.py', "    _expect(p, 'baseline version fingerprint', base.get('version_fingerprint'), bc['version_fingerprint'])", "    pass", R1),
    ('binding.py', "    _expect(p, 'alternative terms fingerprint', alt_b.get('terms_fingerprint'), ac['terms_fingerprint'])", "    pass", R1),
    ('binding.py', "    _expect(p, 'verified path set fingerprint', b.get('path_set', {}).get('path_set_fingerprint'),\n            bm['path_set']['path_set_fingerprint'])", "    pass", R1),
    ('binding.py', "    _expect(p, 'economic inputs (baseline)', b.get('economic_inputs_fingerprint'),\n            bm['economic_inputs_fingerprint'])", "    pass", R1),
    ('binding.py', "    _expect(p, 'attribution settings', b.get('settings'), attribution_settings(settings))", "    pass", R1),
    ('binding.py', "        if total is None or not _close(total, delta, RECONCILE_RTOL):", "        if False:", R1),
    ('uncertainty.py', "    if identical:\n        state = 'identical_configuration'", "    if False:\n        state = 'identical_configuration'", R1),
    ('uncertainty.py', "    elif deterministic:\n        state = 'deterministic_sample'", "    elif False:\n        state = 'deterministic_sample'", R1),
    ('uncertainty.py', "        if len(inc) < threshold:\n            flags.append('unreliable_rare_increases')", "        if False:\n            flags.append('unreliable_rare_increases')", R1),
    ('uncertainty.py', "        if changed == 0:\n            flags.append('zero_observed_differences_not_proof_of_zero_effect')\n        if len(inc)",
     "        if False:\n            flags.append('zero_observed_differences_not_proof_of_zero_effect')\n        if len(inc)", R1),
    ('uncertainty.py', "        if same:      # structurally identical", "        if False:      # structurally identical", R1),
    ('uncertainty.py', "        if se <= 0:\n            flags.append('zero_width_interval_not_certainty')", "        if False:\n            flags.append('zero_width_interval_not_certainty')", R1),
    ('uncertainty.py', "            if changed == 0:\n                flags.append('zero_observed_differences_not_proof_of_zero_effect')\n            res[name]",
     "            if False:\n                flags.append('zero_observed_differences_not_proof_of_zero_effect')\n            res[name]", R1),
    # ---- correction cycle 2 (V06-R04): checked by tests.test_comparison_conflicts
    ('attribution.py', "        if hits:\n            reasons.append", "        if False:\n            reasons.append", R2),
    ('attribution.py', "for c in g.changes) if t is not None]", "for c in g.changes[-1:]) if t is not None]", R2),
    ('attribution.py', "    return p[:n] == q[:n]          # equal, or one is a parent of the other", "    return p == q", R2),
    ('attribution.py', "    if op == 'resolve_dependency':\n        return None", "    if op == 'resolve_dependency':\n        return ()", R2),
    ('attribution.py', "    return ()           # replace_structure and anything unknown: the whole contract", "    return None", R2),
    ('attribution.py', "        return ('facilities', ch.facility_id)\n        return ('facilities', ch.facility_id, *ch.field.split('/'))",
     "        return ('facilities', ch.facility_id, 'x')\n        return ('facilities', ch.facility_id, *ch.field.split('/'))", R2),
]
failures = 0
# `python validation/compare_mutations.py <root> new` runs only the correction-cycle-1 entries
# (and the one entry whose pattern was updated) instead of the whole list.
FILTER_NEW = len(sys.argv) > 2 and sys.argv[2] == 'new'
if FILTER_NEW:
    M = [m for m in M if len(m) > 3 or 'applying every' in m[1]]
for fname, old, new, *only in M:
    with tempfile.TemporaryDirectory() as tmp:
        dst = pathlib.Path(tmp) / 'r'
        shutil.copytree(root, dst, ignore=shutil.ignore_patterns('.git', '__pycache__', 'outputs'))
        f = dst / 'credit_engine' / 'comparison' / fname
        s = f.read_text()
        if old not in s:
            print('PATTERN MISSING', fname, old[:70])
            failures += 1
            continue
        f.write_text(s.replace(old, new, 1))
        r = subprocess.run([sys.executable, '-m', 'unittest', *(only[0] if only else TESTS)], cwd=dst, capture_output=True, text=True)
        failures += r.returncode == 0
        print('DETECTED' if r.returncode else 'SURVIVED', fname, new.strip()[:70].replace('\n', ' '))
print(f'{len(M) - failures}/{len(M)} mutations detected')
sys.exit(1 if failures else 0)
