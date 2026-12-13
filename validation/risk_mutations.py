"""Planted-defect (mutation) checks for the V0.5 risk aggregation and uncertainty.

Each mutation weakens one calculation in a temporary copy of the repository and
runs the risk test modules; every mutation must be DETECTED. Run manually:

    python validation/risk_mutations.py [repo_root]

Exit status 1 if any mutation survives or a pattern no longer matches the code.
Extend M when new risk calculations are added (V0.5.2+).
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent)
TESTS = ['tests.test_risk_aggregate', 'tests.test_risk_outcomes']
M = [
    # LGD averaged by count instead of by exposure
    ('aggregate.py', "    lgd = (undefined(no_def) if k == 0 else\n           _ratio(total_loss, total_ead, 'zero_total_default_exposure'))",
     "    lgd = (undefined(no_def) if k == 0 else\n           value(sum(getattr(o, loss_key) / getattr(o, ead_key) for o in positive) / max(len(positive), 1)))"),
    # EL averaged over defaults instead of all paths
    ('aggregate.py', "    el = total_loss / n\n", "    el = total_loss / max(k, 1)\n"),
    # zero-EAD defaults excluded from conditional EAD
    ('aggregate.py', "    cead = _ratio(total_ead, k, no_def)", "    cead = _ratio(total_ead, len(positive), no_def)"),
    # identity check disabled
    ('aggregate.py', "    holds = abs(diff) <= IDENTITY_RTOL * max(abs(el), 1e-300)", "    holds = True"),
    # censored paths counted as defaults in the last year
    ('aggregate.py', "        if o.default_year is not None and pred(o):\n            counts[o.default_year - 1] += 1",
     "        if pred(o):\n            counts[(o.default_year or o.horizon_years) - 1] += 1"),
    # reliability flags driven by defaults instead of loss events
    ('uncertainty.py', "                  borrower_lgd=borrower_losses, lender_el=lender_losses,",
     "                  borrower_lgd=int(dflt.sum()), lender_el=int(dflt.sum()),"),
    # zero-width interval not flagged
    ('uncertainty.py', "    if hi - lo <= 0:\n        flags.append('zero_width_not_certainty')", "    pass"),
    # bootstrap drawn from the path-generation stream
    ('uncertainty.py', "    rng = stream(seed, STREAM_BOOTSTRAP)", "    rng = stream(seed, 0)"),
    # lender exposure counted after exit (lender EAD taken from the borrower)
    ('outcomes.py', "            principal_loss=get('principal_loss'), lender_ead=get('lender_exposure_at_default'),",
     "            principal_loss=get('principal_loss'), lender_ead=get('exposure_at_default'),"),
    # Wilson interval replaced by the normal approximation
    ('uncertainty.py', "    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den",
     "    centre, half = p, z * math.sqrt(p * (1 - p) / n)"),
]
failures = 0
for fname, old, new in M:
    with tempfile.TemporaryDirectory() as tmp:
        dst = pathlib.Path(tmp) / 'r'
        shutil.copytree(root, dst, ignore=shutil.ignore_patterns('.git', '__pycache__'))
        f = dst / 'credit_engine' / 'risk' / fname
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
