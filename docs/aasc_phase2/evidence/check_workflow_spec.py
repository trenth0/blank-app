"""Exhaustive check of the PROPOSED workflow in spec/workflow.json (a specification check: there is
no implementation). Explores every reachable combination of state and evidence.

    python docs/aasc_phase2/evidence/check_workflow_spec.py
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SPEC = json.load(open(os.path.join(HERE, '..', 'spec', 'workflow.json'), encoding='utf-8'))
ORDER = ['artifact', 'validation', 'input_approval', 'reconciliation', 'reconciliation_approval',
         'stochastic_approval', 'simulation_authorization', 'evaluation']


def explore(transitions):
    """Every (state, evidence) node, with one shortest event history each."""
    start = (SPEC['initial'], frozenset())
    seen, queue = {start: []}, [start]
    while queue:
        node = queue.pop(0)
        state, held = node
        for t in transitions:
            if state in t['from']:
                to = state if t['to'] == 'SAME' else t['to']
                new = (to, (held - set(t['removes'])) | set(t['adds']))
                if new not in seen:
                    seen[new] = seen[node] + [t['event']]
                    queue.append(new)
    return seen


def problems(transitions):
    need = {s['name']: set(s['requires']) for s in SPEC['states']}
    nodes, out = explore(transitions), []
    for (state, held), path in nodes.items():
        if state != 'HISTORICAL' and held != need[state]:
            out.append(f'{state} reached with {sorted(held)} after {path}')
        have = [k for k in ORDER if k in held]
        if have != ORDER[:len(have)]:
            out.append(f'{state}: evidence out of order after {path}')
        if state == 'HISTORICAL' and held:
            out.append(f'HISTORICAL keeps authority after {path}')
    for t in transitions:
        if t.get('edit') and 'simulation_authorization' not in t['removes']:
            out.append(f'{t["event"]} leaves a simulation authorization standing')
        if 'HISTORICAL' in t['from'] and t['to'] != 'HISTORICAL':
            out.append(f'{t["event"]} leaves HISTORICAL')
        if t['event'].endswith('_fails') and t['adds']:
            out.append(f'{t["event"]} gives evidence')
    names = {s for s, _ in nodes}
    out += [f'{s} cannot be reached' for s in need if s not in names]
    return nodes, out


def main():
    base = SPEC['transitions']
    nodes, bad = problems(base)
    print(f'{len(SPEC["states"])} states, {len(base)} transitions, {len(nodes)} reachable '
          f'(state, evidence) combinations; problems: {bad or "none"}')
    # the check itself must notice a broken specification
    faults = {
        'skip reconciliation approval': lambda ts: ts + [dict(
            event='shortcut', to='STOCHASTIC_APPROVED', adds=['stochastic_approval'], removes=[],
            **{'from': ['RECONCILED']})],
        'edit keeps the authorization': lambda ts: [
            dict(t, removes=['evaluation'], to='SAME') if t['event'] == 'change_workbook' else t
            for t in ts],
        'restore becomes current': lambda ts: ts + [dict(
            event='revive', to='SIMULATION_AUTHORIZED', adds=[], removes=[],
            **{'from': ['HISTORICAL']})],
        'failed reconciliation counts': lambda ts: [
            dict(t, to='RECONCILED', adds=['reconciliation']) if t['event'] == 'reconcile_fails'
            else t for t in ts]}
    missed = [n for n, f in faults.items() if not problems(f(base))[1]]
    print(f'{len(faults)} planted specification faults; not detected: {missed or "none"}')
    return 1 if bad or missed else 0


if __name__ == '__main__':
    sys.exit(main())
