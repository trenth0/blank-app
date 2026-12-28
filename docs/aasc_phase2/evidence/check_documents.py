"""Consistency checks over the Phase II documents (specification evidence only).

    python docs/aasc_phase2/evidence/check_documents.py
"""
import csv
import glob
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BASE = os.path.join(HERE, '..')
ROOT = os.path.abspath(os.path.join(BASE, '..', '..'))
PLANNED = ('credit_engine/transaction', 'transaction/', 'transaction_', 'workspace/ui/transaction',
           'workspace/transaction_state', 'examples/transaction', 'private/', 'research/')


def table(name):
    with open(os.path.join(BASE, 'spec', name), encoding='utf-8') as f:
        return list(csv.DictReader(f))


def expand(text, prefix, width):
    """Codes named in a text, with ranges such as 'RF-01 to RF-15' filled in."""
    out = set(re.findall(rf'\b{prefix}(\d+)\b', text))
    for a, b in re.findall(rf'\b{prefix}(\d+) to (?:{prefix})?(\d+)\b', text):
        out |= {str(i).zfill(width) for i in range(int(a), int(b) + 1)}
    return out


def main():
    bad = []
    files = sorted(glob.glob(os.path.join(BASE, '*.md')))
    docs = {os.path.basename(f): open(f, encoding='utf-8').read() for f in files}
    known = {os.path.basename(p) for p in glob.glob(os.path.join(ROOT, '**', '*.*'),
                                                    recursive=True)}
    codes = {r['code'] for r in table('message_codes.csv')}
    lines = {r['code'] for r in table('reconciliation_lines.csv')}
    for name, s in docs.items():
        for m in re.findall(r'\]\((?!http)([^)#]+)\)', s):
            if not os.path.exists(os.path.join(BASE, m)):
                bad.append(f'{name}: broken link {m}')
        for m in re.findall(r'`([^`\s]+)`', s):
            if re.match(r'^test_[a-z0-9_*]+$', m):
                if not glob.glob(os.path.join(ROOT, 'tests', m + '.py')):
                    bad.append(f'{name}: no test module {m}')
            elif re.search(r'\.(py|md|txt|csv|json|yml)$', m) and '*' not in m \
                    and not m.startswith(PLANNED):
                if os.path.basename(m) not in known:
                    bad.append(f'{name}: no file {m}')
        for m in set(re.findall(r'\b[EW]-[A-Z]+-\d\d\b', s)) - codes:
            bad.append(f'{name}: unknown message code {m}')
        for m in set(re.findall(r'\bL\d\d\b', s)) - lines:
            bad.append(f'{name}: unknown line {m}')
        for block in s.split('\n\n'):
            rows = [x for x in block.split('\n') if x.startswith('|')]
            n = {len(re.findall(r'(?<!\\)\|', x)) for x in rows}
            if len(n) > 1:
                bad.append(f'{name}: uneven table {rows[0][:50]}')
        if s.count('```') % 2:
            bad.append(f'{name}: unclosed code block')
    used = {c for r in table('field_inventory.csv')
            for c in re.findall(r'[EW]-[A-Z]+-\d\d', r['if_missing_or_invalid'])}
    bad += [f'inventory code {c} is not in the catalogue' for c in used - codes]
    # every fixture defined once is claimed by a milestone of document 15
    plan = docs['15_P2-1_IMPLEMENTATION_SPEC.md']
    plan = plan[plan.index('## 15.4'):plan.index('## 15.5')]
    for prefix, doc in (('WF-', '02_INTEGRATION_ARCHITECTURE.md'), ('RF-', '11_REFERENCE_CASES.md'),
                        ('DF-', '11_REFERENCE_CASES.md')):
        defined = set(re.findall(rf'^\| {prefix}(\d+) ', docs[doc], re.M))
        claimed = expand(plan, prefix, 2)
        print(f'{prefix} fixtures: {len(defined)} defined; without a milestone: '
              f'{sorted(defined - claimed) or "none"}; undefined but claimed: '
              f'{sorted(claimed - defined) or "none"}')
        bad += sorted(defined ^ claimed)
    # decisions: the same numbers in the register and in DECISIONS.md, none approved
    reg = set(re.findall(r'^### (P\d+) ', docs['16_DECISION_REGISTER.md'], re.M))
    main_reg = open(os.path.join(ROOT, 'DECISIONS.md'), encoding='utf-8').read()
    rows = re.findall(r'^\| AASC-P2-(P\d+) \|.*$', main_reg, re.M)
    status = re.findall(r'^\| AASC-P2-P\d+ \|[^|]*\| (\w+) \|', main_reg, re.M)
    print(f'decisions: {len(reg)} in document 16, {len(rows)} in DECISIONS.md; statuses '
          f'{sorted(set(status))}')
    if reg != set(rows) or set(status) != {'PROPOSED'}:
        bad.append('decision registers differ, or a decision is not PROPOSED')
    json.load(open(os.path.join(BASE, 'spec', 'workflow.json'), encoding='utf-8'))
    print(f'{len(docs)} documents; problems: {len(bad)}')
    for b in bad:
        print('  ', b)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main())
