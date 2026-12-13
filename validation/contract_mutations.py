"""Planted-defect (mutation) checks for the contract layer's safety gates.

Each mutation disables or weakens one gate in a temporary copy of the repository and
runs the contract test modules; every mutation must be DETECTED (tests fail).
Run manually (not part of CI; about a minute):

    python validation/contract_mutations.py [repo_root]

Exit status 1 if any mutation survives or a pattern no longer matches the code.
"""
import pathlib
import shutil
import subprocess
import sys
import tempfile

root = pathlib.Path(sys.argv[1] if len(sys.argv) > 1 else pathlib.Path(__file__).resolve().parent.parent)
M = [
 ('schema.py', "    for issue in normalized['issues']:\n        if issue['status'] == 'open' and issue['material']:", "    for issue in normalized['issues']:\n        if False:"),
 ('schema.py', "        notes.append(dict(covenant_id=c['id']", "        0 and notes.append(dict(covenant_id=c['id']"),
 ("adapter.py", "    if deps and acknowledge_dependencies is not True:", "    if False:"),
 ("adapter.py", "    if notes and acknowledge_unexecuted_covenants is not True:", "    if False:"),
 ('adapter.py', "rate_floor=f['interest']['rate_floor']", "rate_floor=0.0"),
 ('changes.py', "            p['superseded_in_version'] = n\n", "            pass\n"),
 ('changes.py', "            i['superseded_in_version'] = n     # kept; never auto-resolved", "            pass"),
 ('schema.py', "    out['facilities'] = [f for f in norm if f]", "    out['facilities'] = sorted([f for f in norm if f], key=lambda f: f['id'])"),
 ('version.py', "    def __setattr__(self, name, value):\n", "    def __setattr__(self, name, value):\n        return object.__setattr__(self, name, value)\n"),

 # V042-R01
 ('registry.py', "'full_commitment': dict(supported=True, required=(), optional=(),", "'full_commitment': dict(supported=True, required=(), optional=('draw_stop_condition', 'value', 'advance_rate', 'base_metric', 'cap'),"),
 ('adapter.py', "        if rule is None:\n", "        if rule is None and False:\n"),
 ('adapter.py', "     lambda x: x in ('full_commitment', 'limit_schedule', 'metric_draw_stop'),", "     lambda x: True,"),
 ('adapter.py', "    _F + r'(id|type|maturity_year|lender_participation|sweep_eligible)$',", "    _F + r'(id|type|maturity_year|lender_participation|sweep_eligible)$', _F + r'borrowing_availability/.*$',"),
 ('schema.py', "            if needs_value and 'value' not in ba:", "            if False:"),
 # V042-R02
 ('schema.py', "            out[FACILITY_ORDER_PATH] = [f.get('id') for f in obj['facilities']\n                                        if isinstance(f, dict)]", "            pass"),
 ('changes.py', "        ver['change_log'][-1]['facility_order_change'] = dict(", "        0 and dict("),
 ('schema.py', "    if path == FACILITY_ORDER_PATH:", "    if False:"),
 # V042-R03
 ('adapter.py', "    if type(value) is not bool:", "    if not isinstance(value, (bool, int, str)) and value is not None:"),
 ('adapter.py', "    _ack('acknowledge_dependencies', acknowledge_dependencies)\n", ""),
 ('adapter.py', "    return (PARTIAL if contractual or deps else COMPLETE), limitations", "    return (PARTIAL if deps else COMPLETE), limitations"),
 ('adapter.py', "    return (PARTIAL if contractual or deps else COMPLETE), limitations", "    return (PARTIAL if contractual else COMPLETE), limitations"),
 ('adapter.py', "    contractual = [n['covenant_id'] for n in notes if n['category'] != 'early_warning']", "    contractual = [n['covenant_id'] for n in notes]"),
 # V0.5.3 (F2, schema V05-CONTRACT-2)
 ('schema.py', "    if CONTRACT_SCHEMA_VERSIONS.index(v.schema) < CONTRACT_SCHEMA_VERSIONS.index(spec['min_schema']):", "    if False:"),
 ('schema.py', "    if btype == 'limit_schedule' and not reg.DEFICIENCY_TREATMENTS[ba['deficiency_treatment']]:", "    if False:"),
 ('schema.py', "    if btype == 'metric_draw_stop' and not reg.DRAW_STOP_METRICS[ba['condition']['metric']]:", "    if False:"),
 ('schema.py', "    if btype != 'full_commitment' and f['replacement'].get('renew'):", "    if False:"),
 ('adapter.py', "            availability = _engine_availability(f['borrowing_availability'])\n", "            availability = None\n"),
 ('adapter.py', "    return dict(type='draw_stop', condition=dict(ba['condition']),\n                observation=ba['observation'], first_year=dict(ba['first_year']),", "    return dict(type='draw_stop', condition=dict(ba['condition']),\n                observation=ba['observation'], first_year={'treatment': 'permit_new_draws'},"),
 ('schema.py', "                if 'value' not in first:", "                if False:"),
]
failures = 0
for fname, old, new in M:
    with tempfile.TemporaryDirectory() as tmp:
        dst = pathlib.Path(tmp) / 'r'
        shutil.copytree(root, dst, ignore=shutil.ignore_patterns('.git', '__pycache__'))
        f = dst / 'credit_engine' / 'contracts' / fname
        s = f.read_text()
        if old not in s:
            print('PATTERN MISSING', fname, old[:50])
            failures += 1
            continue
        f.write_text(s.replace(old, new, 1))
        r = subprocess.run([sys.executable, '-m', 'unittest', 'tests.test_contracts_schema',
                            'tests.test_contracts_behaviour', 'tests.test_pik_policy_reference',
                            'tests.test_contracts_review_v042',
                            'tests.test_contracts_availability'],
                           cwd=dst, capture_output=True, text=True)
        failures += r.returncode == 0
        print('DETECTED' if r.returncode else 'SURVIVED', fname, new.strip()[:60].replace('\n', ' '))

print(f'{len(M) - failures}/{len(M)} mutations detected')
sys.exit(1 if failures else 0)
