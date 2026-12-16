"""Verified orchestration of covenant analyses for the workspace (CV11 W2).

One analysis = the financial analysis of the accepted workspace service plus, when covenant
packages exist, verified OBSERVATIONS of those packages on the very same verified financial
paths and outcomes. This module only orchestrates backend calls and remembers their results;
it computes no covenant or financial number itself.

Reuse (owner decision WS-CV3/WS-CV4):
* Identical financing economics (equal dated-contract fingerprints): the dated engine runs ONCE
  per distinct contract; both packages are observed on the SAME verified measurement sets
  (`derived_observations`), so the financial outcome set is one object and a paired covenant
  comparison is eligible.
* Different financing: each deal runs its own dated engine on the shared path set; the
  backend comparison guard is never bypassed (an isolated covenant comparison is refused).

Caches are separate, bounded layers; every key binds the identities that determine the value
(never a mutable dict or an incomplete hash). `counters` records hits, misses and the number of
actual backend service calls so reuse is MEASURED, not asserted.
"""
import collections
import time

from credit_engine.covenants import report_detail
from credit_engine.covenants.compare import (CovenantComparisonError, compare_packages,
                                             eligibility_problems)
from credit_engine.covenants.observe import MONITOR_VERSION, CovenantIntegrityError
from credit_engine.covenants.report_export import build_report
from credit_engine.covenants.terms import CovenantPackage, CovenantPackageRefusal
from credit_engine.covenants.verified import derived_observations, observe_verified
from credit_engine.timing.batch import evaluate_contract
from credit_engine.timing.identity import fingerprint

from . import WORKSPACE_VERSION
from . import covenants as cv

ENGINE_VERSION = 'WS-COV-ENGINE-1'
LAYERS = ('paths', 'outcome', 'measurement', 'observation', 'report', 'comparison',
          'attribution')
# a layer holds at most this many entries; measurement sets are the large objects (one set of
# per-date measurements per path), so that layer is the smallest
LIMITS = dict(paths=1, outcome=4, measurement=2, observation=8, report=8, comparison=4,
              attribution=4)
# one backend call executes the financing AND derives the verified measurements, so those are
# one phase; a phase that is served from a verified cache says so
# Measured (docs/V07_COVENANT_WORKSPACE_PERFORMANCE.md): the retained verified measurement sets
# of ONE financing contract take about 0.65 MB per path (about 650 MB at 1,000 paths). Above this
# many paths the covenant stage is refused (the financial analysis still runs) rather than
# exhausting memory; it is a disclosed limit, not a methodological one.
COV_PATH_LIMIT = 2000
MB_PER_PATH = 0.65            # measured per path and financing contract (see PERFORMANCE)
PHASES = ('Validating inputs', 'Generating economic paths',
          'Executing financing and deriving measurements', 'Observing covenants',
          'Aggregating reports', 'Comparing packages', 'Financial risk reports', 'Completed')


class EngineRefusal(Exception):
    """A covenant analysis cannot be executed (reasons are shown to the analyst)."""

    def __init__(self, reasons):
        self.reasons = list(reasons)
        super().__init__('; '.join(self.reasons))


class LayerCache:
    """A bounded least-recently-used map that counts hits and misses."""

    def __init__(self, name, limit, on_evict=None):
        self.name, self.limit = name, limit
        self.data = collections.OrderedDict()
        self.hits = self.misses = 0
        self.on_evict = on_evict            # called with (key, value) for every eviction

    def get(self, key):
        if key in self.data:
            self.data.move_to_end(key)
            self.hits += 1
            return self.data[key]
        self.misses += 1
        return None

    def put(self, key, value):
        self.data[key] = value
        self.data.move_to_end(key)
        while len(self.data) > self.limit:
            k, v = self.data.popitem(last=False)
            if self.on_evict:
                self.on_evict(k, v)

    def peek(self, key):
        return self.data.get(key)

    def clear(self):
        self.data.clear()

    def __len__(self):
        return len(self.data)


def _obs_identity(obs):
    return fingerprint(dict(binding=obs.binding, trust=obs.trust))


def estimator_config(config=None):
    """The validated estimator configuration and its identity (never a bare dict)."""
    cfg = report_detail.normalise_estimator_config(config)
    return cfg, fingerprint(cfg)


class CovEngine:
    """Caches and counters of one workspace session (not saved; rebuilt on demand)."""

    def __init__(self):
        self.layers = {n: LayerCache(n, LIMITS[n]) for n in LAYERS}
        # an evicted measurement context releases every observation derived from it: the
        # observation objects hold the measurement sets, so evicting only the measurement layer
        # would not free the memory (WS-CV-R04)
        self.layers['measurement'].on_evict = self._evict_measurement_dependents
        self.evicted_dependents = 0
        self.calls = collections.Counter()      # actual backend service calls
        self.timings = {}                       # last measured durations by phase [s]

    # ------------------------------------------------------------------ bookkeeping
    def note(self, name, hit):
        c = self.layers[name]
        if hit:
            c.hits += 1
        else:
            c.misses += 1

    def counters(self):
        return dict(layers={n: dict(hits=c.hits, misses=c.misses, entries=len(c))
                            for n, c in self.layers.items()},
                    calls=dict(self.calls), version=ENGINE_VERSION)

    def reset_counters(self):
        for c in self.layers.values():
            c.hits = c.misses = 0
        self.calls.clear()

    def clear(self, *names):
        for n in (names or LAYERS):
            self.layers[n].clear()

    def _evict_measurement_dependents(self, key, _value):
        obs = self.layers['observation']
        for k in [k for k in obs.data if k[0] == key]:
            del obs.data[k]
            self.evicted_dependents += 1

    def retained_populations(self, extra=()):
        """Unique verified measurement populations actually reachable from the caches and from
        the given observations (the current runs): (populations, per-path measurement sets)."""
        pops, sets = set(), set()
        objs = list(self.layers['measurement'].data.values()) + list(
            self.layers['observation'].data.values()) + list(extra)
        for obs in objs:
            ms = getattr(obs, 'measurements', None)
            if not ms:
                continue
            ids = [id(m) for m in ms if m is not None]
            if ids:
                pops.add(id(next(m for m in ms if m is not None)))
                sets.update(ids)
        return len(pops), len(sets)

    def disclosure(self, extra=()):
        """Memory disclosure: the unique measurement populations actually retained (by the
        measurement layer, the observation layer and the current runs), not the layer's
        nominal limit."""
        pops, sets = self.retained_populations(extra)
        return dict(measurement_entries=len(self.layers['measurement']),
                    measurement_entry_limit=LIMITS['measurement'],
                    observation_entries=len(self.layers['observation']),
                    retained_populations=pops, retained_measurement_sets=sets,
                    estimated_mb=round(sets * MB_PER_PATH, 1),
                    evicted_dependent_observations=self.evicted_dependents,
                    note=f'At most {LIMITS["measurement"]} verified measurement populations '
                         '(one per financing contract) are kept; evicting one also evicts the '
                         'observations derived from it. The memory figure is an ESTIMATE from '
                         'the measured benchmark, not a guarantee.')

    # ------------------------------------------------------------------ identities
    @staticmethod
    def run_identity(paths_key, dc, rs_fp):
        return fingerprint(dict(engine=ENGINE_VERSION, workspace=WORKSPACE_VERSION,
                                monitor=MONITOR_VERSION, paths=paths_key,
                                contract=dc.fingerprint, recovery=rs_fp))

    # ------------------------------------------------------------------ financial outcomes
    def outcome_set(self, dc, paths, rs, rs_fp, workers, label):
        """Verified financial outcome set of one dated contract (cached by identity)."""
        key = self.run_identity(paths.key, dc, rs_fp)
        got = self.layers['outcome'].get(key)
        if got is not None:
            return got
        base = self.layers['measurement'].peek(key)
        if base is not None:                       # the measurement layer already holds it
            self.layers['outcome'].put(key, base.outcome_set)
            return base.outcome_set
        self.calls['dated_engine'] += 1
        os_ = evaluate_contract(dc, paths.batch, rs, workers=workers, label=label)
        self.layers['outcome'].put(key, os_)
        return os_

    # ------------------------------------------------------------------ measurements
    def base_observations(self, dc, paths, rs, rs_fp, package, inputs, workers):
        """Verified observations of ONE package on a contract, with the contract's verified
        measurement sets. Cached per contract identity: any other package of the same contract
        (and any notice input) is derived from it without re-running the engine."""
        key = self.run_identity(paths.key, dc, rs_fp)
        base = self.layers['measurement'].get(key)
        if base is not None:
            return key, base
        self.calls['dated_engine'] += 1
        self.calls['measurement_derivation'] += 1
        base = observe_verified(dc, paths.batch, rs, package, inputs, workers=workers,
                                keep_measurements=True)
        self.layers['measurement'].put(key, base)
        self.layers['outcome'].put(key, base.outcome_set)
        okey = (key, package.fingerprint, base.binding['inputs'])
        self.layers['observation'].put(okey, base)
        return key, base

    def observations(self, key, base, package, inputs):
        """Observations of `package` + `inputs` on the verified measurements of `base`."""
        ifp = fingerprint(dict(inputs or {}))
        okey = (key, package.fingerprint, ifp)
        got = self.layers['observation'].get(okey)
        if got is not None:
            return got
        if package.fingerprint == base.package.fingerprint and dict(base.inputs) == dict(
                inputs or {}):
            obs = base
        else:
            self.calls['derived_observations'] += 1
            obs = derived_observations(base, package, dict(inputs or {}))
        self.layers['observation'].put(okey, obs)
        return obs

    # ------------------------------------------------------------------ reports, comparison
    def report(self, obs, config=None):
        cfg, cfp = estimator_config(config)
        rkey = (_obs_identity(obs), cfp)
        got = self.layers['report'].get(rkey)
        if got is not None:
            return got
        self.calls['report'] += 1
        rep = build_report(obs, cfg)
        self.layers['report'].put(rkey, rep)
        return rep

    def comparison(self, obs_a, obs_b, config=None):
        """(document | None, refusal reasons). Never bypasses the backend eligibility guard."""
        problems = eligibility_problems(obs_a, obs_b)
        if problems:
            return None, problems
        cfg, cfp = estimator_config(config)
        ckey = (_obs_identity(obs_a), _obs_identity(obs_b), cfp)
        got = self.layers['comparison'].get(ckey)
        if got is not None:
            return got, []
        self.calls['comparison'] += 1
        try:
            doc = compare_packages(obs_a, obs_b, cfg)
        except CovenantComparisonError as e:
            return None, list(e.problems)
        self.layers['comparison'].put(ckey, doc)
        return doc, []


# ------------------------------------------------------------------ the covenant run record
class CovenantRun:
    """Immutable-by-convention result of one covenant analysis. `key` binds the financial run
    and both packages' content; a record whose key is not the current one is STALE and is
    neither shown as current nor exported."""

    def __init__(self, key, financial_key, mode, sides, comparison, refusal, seconds, phases,
                 counters, synthetic):
        self.key = key
        self.financial_key = financial_key
        self.mode = mode                    # same_financing | different_financing | single
        self.sides = sides                  # side -> dict(obs, report, package, inputs, ...)
        self.comparison = comparison
        self.comparison_refusal = refusal
        self.seconds = seconds
        self.phases = phases
        self.counters = counters
        self.synthetic = synthetic
        self.created = time.strftime('%Y-%m-%d %H:%M:%S')

    def side(self, side):
        return self.sides.get(side)

    def identities(self):
        out = dict(engine=ENGINE_VERSION, key=self.key, financial_key=self.financial_key,
                   mode=self.mode, sides={})
        for s, d in self.sides.items():
            out['sides'][s] = dict(
                package=d['package'].fingerprint, inputs=d['obs'].binding['inputs'],
                observation=_obs_identity(d['obs']), trust=d['obs'].trust,
                report=d['report'].fingerprint)
        out['comparison'] = (self.comparison or {}).get('fingerprint')
        return out


def approval_state(cw, sides, input_mode='manual'):
    """The complete approval state a covenant result depends on (WS-CV-R01): per package the
    content digest, who confirmed that exact digest (None when unconfirmed or when the content
    changed after confirmation), the information-only treatment with its content, source
    provenance, and whether every synthetic assumption is permitted under the input mode.
    Binds presentation and export eligibility; the numerical caches do NOT use it."""
    out = {}
    for s in sides:
        p = cw.package(s)
        c = p['confirmation']
        out[s] = dict(
            digest=cw.digest(s),
            confirmed_by=(c['by'] if cw.is_confirmed(s) else None),
            information_only=fingerprint(p['info_only']),
            provenance=fingerprint({cid: m['provenance'] for cid, m in sorted(p['meta'].items())
                                    if m.get('provenance')}),
            assumptions_accepted=not any(
                m.get('source') == 'synthetic_assumption' for m in p['notice_meta'].values())
            or input_mode == 'synthetic_example')
    return out


def approval_problems(cw, sides, input_mode='manual'):
    """Why a covenant result may not be presented or exported as current right now."""
    why = []
    for s, a in approval_state(cw, sides, input_mode).items():
        if a['confirmed_by'] is None:
            why.append(f'Package {s} is not confirmed (confirmation withdrawn or the terms '
                       'changed after it)')
        if not a['assumptions_accepted']:
            why.append(f'Package {s} uses a synthetic notice assumption that is not accepted '
                       'outside the synthetic example')
    return why


def covenant_key(financial_key, cw, sides, input_mode='manual'):
    """Identity of the covenant RESULT as presented and exported: the analysis inputs (content,
    notice inputs, conventions) and the approval state. The numerical caches are keyed by the
    packages and measurements, not by this key, so an approval-only change does not recompute
    anything."""
    return fingerprint(dict(engine=ENGINE_VERSION, financial=financial_key,
                            sides={s: dict(document=cw.document(s), inputs=cw.inputs(s),
                                           notice_sources={k: v['source'] for k, v in
                                                           cw.package(s)['notice_meta'].items()})
                                   for s in sides},
                            approval=approval_state(cw, sides, input_mode)))


def plan(session, prepared):
    """Which packages execute, and why not otherwise. Returns (sides, reasons)."""
    cw = session.cov
    sides, reasons = {}, []
    n = session.settings.get('path_count', 0)
    if (cw.has_covenants('A') or cw.has_covenants('B')) and n > COV_PATH_LIMIT:
        return {}, [f'covenant analysis is limited to {COV_PATH_LIMIT:,} paths (the verified '
                    f'measurement sets are kept in memory, about 0.65 MB per path); this run '
                    f'has {n:,}. Use the Quick or Standard preset, or run the financial '
                    'analysis only']
    for side in cv.SIDES:
        if not cw.has_covenants(side):
            continue
        chk = session.covenant_check(side, prepared)
        if chk['state'] in ('missing', 'refused'):
            what = chk['missing'] + chk['notice_issues'] if chk['state'] == 'missing' \
                else chk['problems']
            reasons.append(f'Package {side}: ' + ('; '.join(what[:3]) or chk['state']))
        elif chk['state'] in ('validated',):
            reasons.append(f'Package {side} is not confirmed: confirm the reviewed covenant '
                           'terms before the analysis can run')
        elif chk['state'] == 'confirmed':
            reasons.append(f'Package {side}: the financing is not ready, so the covenant '
                           'binding cannot be verified')
        else:
            sides[side] = chk
    return sides, reasons


def run_covenants(engine, session, prepared, paths, rs, rs_fp, financial_key, workers,
                  progress=None, config=None):
    """Observe every confirmed package on the verified financial paths. Returns
    (CovenantRun | None, outcome_sets) where outcome_sets maps 'A'/'B' to the verified
    financial outcome set when the covenant stage produced it (so the financial analysis does
    not execute the same contract twice)."""
    cw = session.cov
    sides, reasons = plan(session, prepared)
    if reasons:
        raise EngineRefusal(reasons)
    if not sides:
        return None, {}
    t0 = time.perf_counter()
    phases = {}

    def phase(name, since):
        phases[name] = round(time.perf_counter() - since, 3)

    def announce(name, detail=''):
        if progress:
            progress(name, detail)

    dcs = dict(A=prepared.dc_a, B=prepared.dc_b)
    same = dcs['A'].fingerprint == dcs['B'].fingerprint
    packages, inputs = {}, {}
    for side in sides:
        try:
            packages[side] = CovenantPackage(cw.document(side), dcs[side])
        except CovenantPackageRefusal as e:
            raise EngineRefusal([f'Package {side}: {p}' for p in e.problems]) from e
        inputs[side] = cw.inputs(side)
    t = time.perf_counter()
    obs, keys = {}, {}
    order = [s for s in cv.SIDES if s in sides]
    first = order[0]
    # one engine pass per distinct dated contract; the second side of an identical financing
    # structure is observed on the same verified measurement sets
    def base_for(side):
        key = engine.run_identity(paths.key, dcs[side], rs_fp)
        cached = engine.layers['measurement'].peek(key) is not None
        announce('Executing financing and deriving measurements',
                 f'Deal {side}: ' + ('reusing the verified measurements already derived for '
                                     'this financing' if cached else 'running the dated engine'))
        return engine.base_observations(dcs[side], paths, rs, rs_fp, packages[side],
                                        inputs[side], workers)
    k1, base = base_for(first)
    keys[first] = (k1, base)
    obs[first] = engine.observations(k1, base, packages[first], inputs[first])
    phase('Executing financing and deriving measurements', t)
    t = time.perf_counter()
    for side in order[1:]:
        if same:
            announce('Observing covenants', f'Package {side} on the same verified measurements '
                                            'as Package ' + first)
            keys[side] = (k1, base)
            obs[side] = engine.observations(k1, base, packages[side], inputs[side])
        else:
            k2, b2 = base_for(side)
            keys[side] = (k2, b2)
            obs[side] = engine.observations(k2, b2, packages[side], inputs[side])
    phase('Observing covenants', t)
    t = time.perf_counter()
    announce('Aggregating reports')
    out = {s: dict(obs=obs[s], package=packages[s], inputs=inputs[s], contract=dcs[s],
                   report=engine.report(obs[s], config), check=sides[s])
           for s in order}
    phase('Aggregating reports', t)
    comparison, refusal = None, None
    if len(order) == 2:
        t = time.perf_counter()
        announce('Comparing packages')
        comparison, why = engine.comparison(obs['A'], obs['B'], config)
        refusal = why or None
        phase('Comparing packages', t)
    outcome_sets = {s: obs[s].outcome_set for s in order}
    mode = 'single' if len(order) == 1 else ('same_financing' if same else
                                              'different_financing')
    synthetic = any(m.get('source') == 'synthetic_assumption'
                    for s in order for m in cw.package(s)['notice_meta'].values())
    run = CovenantRun(covenant_key(financial_key, cw, order, session.input_mode), financial_key, mode, out,
                      comparison, refusal, time.perf_counter() - t0, phases,
                      engine.counters(), synthetic)
    return run, outcome_sets


__all__ = ['CovEngine', 'CovenantRun', 'ENGINE_VERSION', 'EngineRefusal', 'LAYERS', 'LIMITS',
           'PHASES', 'COV_PATH_LIMIT', 'MB_PER_PATH', 'approval_problems', 'approval_state', 'covenant_key', 'estimator_config', 'plan', 'run_covenants']
