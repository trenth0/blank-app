"""Guided-workflow status (UI-independent): which sections are complete, which need
attention and what the next step is. Computed from the real session and the backend's own
pre-execution checklist; nothing is cosmetic."""
from . import deals
from . import forecast as fc
from . import simulation as sim

MARK = {'done': '✔', 'todo': '○', 'attention': '⚠', 'optional': '–'}

PAGES = ('Home', '1. Deal documents', '2. Operating forecast', '3. Financing structure',
         '4. Covenants', '5. Simulation and run', '6. Risk comparison', '7. Attribution',
         '8. Path audit', '9. Report and save')
PAGE = dict(documents=PAGES[1], forecast=PAGES[2], financing=PAGES[3], covenants=PAGES[4],
            run=PAGES[5], results=PAGES[6], attribution=PAGES[7], audit=PAGES[8],
            export=PAGES[9])


def _prepared(s):
    """(prepared | None, problem text). Cached per input identity."""
    key = s.current_key()
    c = getattr(s, '_prep_cache', None)
    if c and c[0] == key:
        return c[1], c[2]
    try:
        p, why = s.prepare(), ''
    except (fc.ForecastError, sim.SimulationError) as e:
        p, why = None, '; '.join(getattr(e, 'problems', [str(e)]))[:160]
    except ValueError as e:
        p, why = None, str(e)[:160]
    s._prep_cache = (key, p, why)
    return p, why


def _covenant_step(s, prep):
    """Covenants (observational): optional while no package exists; a package that exists
    must be complete, valid and confirmed before it can run."""
    checks = {side: s.covenant_check(side, prep) for side in 'AB'}
    states = {side: c['state'] for side, c in checks.items()}
    if all(v == 'empty' for v in states.values()):
        return ('optional', 'no covenant package (financial analysis only)')
    for side, c in checks.items():
        if c['state'] == 'missing':
            n = len(c['missing']) + len(c['notice_issues'])
            return ('todo', f'package {side}: {n} required input(s) missing')
    for side, c in checks.items():
        if c['state'] == 'refused':
            return ('attention', f'package {side} refused: {(c["problems"] or ["see details"])[0][:90]}')
    for side, c in checks.items():
        if c['state'] in ('validated',):
            return ('attention', f'package {side}: confirm the reviewed covenant terms')
    if any(v == 'confirmed' for v in states.values()):
        return ('attention', 'financing is not ready, so the covenant binding is not verified')
    return ('done', 'covenant package(s) confirmed and ready to execute')


def workflow(s):
    """List of dict(page, state, detail), in page order (Home has no status)."""
    steps = {}
    mode = s.input_mode
    # 1 documents
    if mode == 'document':
        stt = [s.document_status(x) for x in 'AB']
        bad = [t for c, t in stt if c != 'applied']
        steps[1] = ('done', 'both deal sheets applied') if not bad else ('attention', bad[0])
    elif s.documents:
        steps[1] = ('attention', 'deal sheets read but not applied')
    else:
        steps[1] = ('optional', 'not used (example or manual inputs)')
    # 2 forecast
    miss = fc.missing_fields(s.forecast)
    if miss:
        steps[2] = ('todo', f'{len(miss)} required input(s) missing')
    elif mode != 'synthetic_example' and not s.forecast_is_confirmed():
        steps[2] = ('attention', 'confirm the shared forecast')
    else:
        steps[2] = ('done', 'forecast complete' if mode != 'synthetic_example' else
                    'synthetic example forecast')
    # 3 financing, 4 simulation
    prep, why = (None, 'complete the forecast first') if miss else _prepared(s)
    dm = len(deals.missing_fields(s.deal_a)) + len(deals.missing_fields(s.deal_b))
    if prep is None:
        steps[3] = ('todo', why or 'complete the forecast first')
        steps[5] = ('todo', 'waiting for the earlier steps')
    else:
        blocked = [c for c in prep.checklist if c['status'] == 'blocked']
        if dm:
            steps[3] = ('todo', f'{dm} required financing input(s) missing')
        elif blocked:
            steps[3] = ('attention', f'{len(blocked)} checklist item(s) blocked: '
                                     f'{blocked[0]["item"]}')
        else:
            steps[3] = ('done', 'both structures ready')
        steps[5] = (('done', 'analysis run') if s.run is not None and s.result_status()[0] ==
                    'current' else ('todo', 'ready: press Run Analysis') if prep.ready else
                    ('todo', 'resolve the financing checklist first'))
    steps[4] = _covenant_step(s, prep)
    st_, _ = s.result_status()
    steps[6] = {'none': ('todo', 'run the analysis first'),
                'current': ('done', 'results current'),
                'stale': ('attention', 'results are stale: run again')}[st_]
    if s.run is None or st_ != 'current':
        steps[7] = ('optional', 'needs a current run')
    elif s.attribution:
        steps[7] = (('done', 'attribution calculated') if s.attribution.get('status') not in
                    ('unavailable', 'refused') else ('optional', 'unavailable for these deals'))
    else:
        ok, reasons = s.run.prepared.attribution_availability()
        steps[7] = ('optional', 'available: press Calculate Attribution' if ok
                    else 'unavailable: ' + '; '.join(reasons)[:100])
    steps[8] = ('optional', 'inspect any path after a run')
    steps[9] = (('done', 'report ready to download') if st_ == 'current' else
                ('todo', 'run the analysis to create a report'))
    return [dict(page=PAGES[i], state=steps[i][0], detail=steps[i][1], mark=MARK[steps[i][0]])
            for i in range(1, 10)]


def next_step(s):
    """The first section that still needs the analyst (or None)."""
    for st_ in workflow(s):
        if st_['state'] in ('todo', 'attention') and not st_['page'].startswith(('7', '8')):
            return st_
    return None
