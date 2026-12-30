"""Backend orchestration for the analyst workspace (no UI code, no financial formulas).

Every number produced here is read from credit_engine results. The service:

* prepares Deal A and Deal B as dated contracts on one time grid (backend gates);
* generates ONE verified economic path context per economic input set and reuses it
  for both structures (a financing change never regenerates paths);
* executes both contracts, the dated risk reports and the paired comparison;
* records the identity of every input so a result is labelled STALE once inputs change;
* exposes attribution, path classification and single-path audit replay.
"""
import copy
import time

from credit_engine.contracts.adapter import UnsupportedContractError
from credit_engine.contracts.changes import ContractChangeError
from credit_engine.contracts.schema import ContractValidationError
from credit_engine.timing.batch import audit_path, evaluate_contract
from credit_engine.timing.compare import (DatedComparisonRefused, attribute_dated, compare_dated,
                                          rebind_timing)
from credit_engine.timing.errors import TimingRefusal
from credit_engine.timing.identity import fingerprint
from credit_engine.timing.ledger import DatedContract
from credit_engine.timing.outcomes import validate_recovery_settings
from credit_engine.timing.returns import lender_returns as dated_returns
from credit_engine.timing.risk import dated_risk

from . import WORKSPACE_VERSION, deals, redaction
from . import simulation as sim_mod
from .forecast import ForecastError

EXECUTED_ONLY = (
    'This analysis covers ONLY the financing provisions executed by the V0.6.5 backend: '
    'facility terms, interest, fees, amortization, cash sweep, maturity funding and dated '
    'payment timing. Covenants, cure rights, collateral, lender rights and revolver draw '
    'conditions are NOT executed: no covenant test, cure, default trigger or draw '
    'restriction was simulated, and any difference between the deals in those provisions '
    'is neither analysed nor attributed. The backend scope label refers only to the terms '
    'it was given. (Temporary workspace convention D-WS1, until executable covenants are '
    'implemented.)')
DATA_ORIGIN = dict(
    synthetic_example='synthetic example shipped with the repository',
    document='user-supplied documents (not verified as synthetic)',
    manual='analyst-entered values (not verified as synthetic)')

MODEL_NOTE = ('Model-implied under the stated synthetic assumptions (default proxy: '
              'a payment or maturity missed after any default remedies in the terms). Not empirical default probabilities, not credit ratings, not '
              'calibrated.')


def recovery_settings(forecast, settings):
    r = forecast['recovery']
    val = dict(method=r['method'], multiple=float(r['multiple']),
               restructuring_cost_pct=float(r['restructuring_cost_pct']),
               priority_claims=float(r['priority_claims']))
    if r['method'] == 'normalized_ebitda':
        val['normalized_ebitda'] = float(r['normalized_ebitda'])
    return dict(valuation=val, recovery_delay_months=settings['recovery_delay_months'],
                discount_rate=settings['discount_rate'])


def _err(e):
    for attr in ('problems', 'reasons', 'errors'):
        if getattr(e, attr, None):
            return [str(x) for x in getattr(e, attr)]
    return [str(e)]


class Prepared:
    """Deal A and Deal B prepared for dated execution, with a pre-execution checklist."""

    def __init__(self, forecast, deal_a, deal_b, conventions, resolutions, acknowledgements,
                 paths, context=None):
        self.checklist = []
        ctx = dict(context or {})
        self.dc_a = self.dc_b = self.version_a = self.version_b = None
        self.timing_a = self.timing_b = None
        self.alt = None
        self.conventions = copy.deepcopy(conventions)
        acks = dict(dict(unexecuted_covenants=False, dependencies=False), **(acknowledgements or {}))
        self.input_mode = ctx.get('input_mode', 'synthetic_example')
        n = int(forecast['horizon_years'])
        closing = forecast['closing_date']
        efp = paths.economic_fingerprint
        self._check('Shared economic forecast valid', True, 'validated by credit_engine')
        mode = ctx.get('input_mode', 'synthetic_example')
        self._check('Shared economic forecast confirmed',
                    mode == 'synthetic_example' or bool(acks.get('forecast_confirmed')),
                    'synthetic example (labelled)' if mode == 'synthetic_example' else
                    ('confirmed by the analyst' if acks.get('forecast_confirmed') else
                     'confirm the shared forecast on the Operating forecast page'))
        self.ctx, self.acks, self.deal_a, self.deal_b = ctx, acks, deal_a, deal_b
        if mode == 'document':
            for side in 'AB':
                code, text = ctx.get('document_status', {}).get(side, ('none', 'no document'))
                self._check(f'Deal sheet {side}: reviewed terms applied and current',
                            code == 'applied', text)
                u = ctx.get('uninterpreted', {}).get(side, 0)
                if u:
                    self._check(f'Deal sheet {side}: every numeric line interpreted', True,
                                f'{u} line(s) containing numbers were NOT interpreted by the '
                                'parser (listed on the Deal documents page): terms stated '
                                'only there are not in the analysis', warn=True)
                n = ctx.get('overrides', {}).get(side, 0)
                if n:
                    self._check(f'Deal {side}: manual changes after mapping', True,
                                f'{n} field(s) differ from the document mapping (listed on the '
                                'Deal documents page and recorded with the result)', warn=True)
        for c in ctx.get('document_checks', []):
            self._check(f'Documents: {c["check"]}', c['status'] != 'blocked', c['detail'],
                        warn=c['status'] == 'warning')
        if mode != 'synthetic_example':
            for side, label in (('A', 'Deal A'), ('B', 'Deal B')):
                self._check(f'{label}: derived timing terms accepted',
                            bool(ctx.get('timing_accepted', {}).get(side)),
                            'accepted by the analyst' if ctx.get('timing_accepted', {}).get(side)
                            else 'review the derived maturity dates and payment timing on the '
                                 'Financing structure page and accept them (they are assumptions '
                                 'unless the document states them)')
        # In document mode each side's omitted provisions are the ones of its APPLIED
        # document mapping (authoritative; copying or editing executable terms cannot add or
        # remove them). Every distinct source clause is kept.
        by_side = ctx.get('omitted_by_side') or {}
        info = [dict(x, deal=side) for side, d in (('A', deal_a), ('B', deal_b))
                for x in ((by_side[side] if side in by_side
                           else (d.get('information_only') or [])))]
        self.unexecuted_provisions = info
        self._check('Unsupported provisions disclosed',
                    not info or bool(acks.get('unexecuted_provisions')),
                    'none' if not info else
                    (f'{len(info)} document provision(s) NOT executed, acknowledged: results '
                     'cover the executed financing terms only' if acks.get('unexecuted_provisions')
                     else f'{len(info)} document provision(s) are not executed by V0.6.5 '
                          '(covenants, cures, collateral, draw conditions...): acknowledge '
                          'on the Deal documents page'),
                    warn=bool(info and acks.get('unexecuted_provisions')))
        for label, d in (('Deal A', deal_a), ('Deal B', deal_b)):
            miss = deals.missing_fields(d)
            self._check(f'{label}: required inputs present', not miss,
                        '; '.join(miss[:8]) + (' ...' if len(miss) > 8 else ''))
        try:
            self.version_a = deals.baseline_version(deal_a, n)
            self.timing_a = deals.timing(deal_a, self.version_a, closing)
            self._check('Deal A: contract terms validated', True,
                        f'contract {self.version_a.contract_id} v{self.version_a.version_number}')
        except (deals.DealError, ContractValidationError, TimingRefusal, ValueError) as e:
            self._check('Deal A: contract terms validated', False, '; '.join(_err(e)))
            return
        try:
            self.alt = deals.derive_alternative(self.version_a, deal_b, n,
                                                resolutions_by_facility=resolutions)
            self.version_b = self.alt['version']
            self.timing_b = deals.timing(deal_b, self.version_b, closing)
            self._check('Deal B: contract terms validated', True,
                        f'child version v{self.version_b.version_number} of Deal A')
        except (deals.DealError, ContractValidationError, ContractChangeError, TimingRefusal,
                ValueError) as e:
            self._check('Deal B: contract terms validated', False, '; '.join(_err(e)))
            return
        deps = self.alt['open_dependencies']
        self._check('Financing sources and uses reconciled', not deps or acks['dependencies'],
                    'no open economic dependency' if not deps else
                    f'{len(deps)} open dependency(ies) ' + ('ACKNOWLEDGED: results are a '
                                                            'partial-contract illustration'
                                                            if acks['dependencies'] else
                                                            'need an explicit analyst resolution'),
                    warn=bool(deps and acks['dependencies']))
        for label, v, t in (('Deal A', self.version_a, self.timing_a),
                            ('Deal B', self.version_b, self.timing_b)):
            try:
                dc = DatedContract(v, t, paths.grid, conventions,
                                   acknowledge_unexecuted_covenants=acks['unexecuted_covenants'],
                                   acknowledge_dependencies=acks['dependencies'],
                                   economic_inputs_fingerprint=efp)
                setattr(self, 'dc_a' if label == 'Deal A' else 'dc_b', dc)
                scope = dc.evaluation_scope
                self._check(f'{label}: dated timing requirements satisfied', True,
                            f'scope: {scope[0]}', warn=scope[0] != 'all_contract_terms_executed')
            except (TimingRefusal, UnsupportedContractError, ContractValidationError,
                    ValueError) as e:
                self._check(f'{label}: dated timing requirements satisfied', False,
                            '; '.join(_err(e)))

    def _check(self, item, ok, detail, warn=False):
        self.checklist.append(dict(item=item, status='ok' if ok and not warn else
                                   ('warning' if ok else 'blocked'), detail=detail))

    @property
    def ready(self):
        return self.dc_a is not None and self.dc_b is not None and \
            all(c['status'] != 'blocked' for c in self.checklist)

    def attribution_availability(self):
        """(available, reasons) under the accepted identity requirements."""
        if not self.ready:
            return False, ['both deals must be prepared first']
        reasons = list(self.alt['reasons'])
        if not self.alt['attributable']:
            return False, reasons or ['Deal B is not expressible as typed provision changes']
        rebound = rebind_timing(self.timing_a, self.version_b).document()
        if rebound != self.timing_b.document():
            diff = sorted(k for k in rebound['facilities']
                          if rebound['facilities'][k] != self.timing_b.document()
                          ['facilities'].get(k))
            reasons.append('Deal B dated timing terms differ from Deal A ' +
                           (f'(facilities {", ".join(diff)})' if diff else '(reporting/sweep '
                                                                          'timing)') +
                           ': typed change requests cannot change timing terms, so the full '
                           'change set cannot reproduce Deal B')
            return False, reasons
        return True, []

    def identities(self):
        out = {}
        for k in ('a', 'b'):
            v, dc = getattr(self, f'version_{k}'), getattr(self, f'dc_{k}')
            if v is not None:
                out[f'deal_{k}'] = dict(contract_id=v.contract_id, version=v.version_number,
                                        version_fingerprint=v.version_fingerprint,
                                        terms_fingerprint=v.terms_fingerprint,
                                        dated_contract=dc.fingerprint if dc else None,
                                        evaluation_scope=list(dc.evaluation_scope[0:1])
                                        if dc else None)
        return out


def _clause_id(x):
    t = x.get('text') or x.get('value')
    return redaction.ref(t) if t is not None else None


def coverage_of(prepared):
    """The run-level coverage envelope (workspace scope, D-WS1): which deal provisions were
    NOT executed, whether the analyst acknowledged that, and which of them differ between
    the deals. Contains no clause text (hashes and lengths only), so it travels in every
    export unredacted. The backend's own reports are never altered."""
    omitted = []
    for x in prepared.unexecuted_provisions:
        omitted.append(dict(deal=x['deal'], provision=x['provision'], facility=x['facility'],
                            source=x['source'], state=x['state'],
                            confirmation=x['confirmation'],
                            text_characters=redaction.length(str(x.get('text') or x.get('value') or '')),
                            text_sha256=_clause_id(x), executed=False))
    def group(side):
        g = {}
        for x in omitted:
            if x['deal'] == side:
                g.setdefault((x['provision'], x['facility']), []).append(x['text_sha256'])
        return {k: sorted(v) for k, v in g.items()}
    a, b = group('A'), group('B')
    diffs = []
    for k in sorted(set(a) | set(b), key=str):
        if k not in b:
            diffs.append(dict(provision=k[0], facility=k[1], difference='stated only in Deal A'))
        elif k not in a:
            diffs.append(dict(provision=k[0], facility=k[1], difference='stated only in Deal B'))
        elif a[k] != b[k]:
            diffs.append(dict(provision=k[0], facility=k[1],
                              difference='stated differently in the two deals'))
    ack = bool(prepared.acks.get('unexecuted_provisions'))
    mode = prepared.input_mode
    dc_a, dc_b = prepared.dc_a, prepared.dc_b
    return dict(
        scope='executed_financing_provisions_only', statement=EXECUTED_ONLY,
        comparison_label='Deal A vs Deal B: executed financing terms only',
        backend_evaluation_scope=dict(
            deal_a=list(dc_a.evaluation_scope) if dc_a else None,
            deal_b=list(dc_b.evaluation_scope) if dc_b else None),
        omitted_provisions=omitted, omitted_count=len(omitted),
        omitted_acknowledged=ack if omitted else None,
        omitted_differences=diffs,
        omitted_difference_note=('These provisions differ between the deals but are NOT part '
                                 'of the comparison or the attribution.' if diffs else None),
        uninterpreted_document_lines=dict(prepared.ctx.get('uninterpreted', {})),
        document_overrides=dict(prepared.ctx.get('overrides', {})),
        input_mode=mode, data_origin=DATA_ORIGIN.get(mode, mode),
        synthetic_data_only=(mode == 'synthetic_example'))


def inputs_key(forecast, deal_a, deal_b, settings, conventions, resolutions, acks,
               binding=None):
    """Identity of every analyst input that a result depends on, including the input mode,
    document identities, reviewed records, mapping and approvals (``binding``)."""
    return fingerprint(dict(forecast=forecast, deal_a=deals.identity_view(deal_a),
                            deal_b=deals.identity_view(deal_b),
                            settings={k: v for k, v in settings.items() if k != 'workers'},
                            conventions=conventions, resolutions=resolutions,
                            acks=acks or {}, binding=binding or {}))


class RunRecord:
    """Live results of one paired run, stamped with the identities of its inputs."""

    def __init__(self, key, paths, prepared, rs, os_a, os_b, risk_a, risk_b, comparison,
                 comparison_refusal, seconds, settings, inputs=None, binding=None,
                 documents=None):
        self.key = key
        self.documents = copy.deepcopy(documents)    # reviewed document records at run time
        self.inputs = copy.deepcopy(inputs)          # immutable snapshot of the run's inputs
        self.binding = copy.deepcopy(binding)        # documents, mapping, approvals
        self.coverage = coverage_of(prepared)
        self.paths = paths
        self.prepared = prepared
        self.recovery_settings = rs
        self.os_a, self.os_b = os_a, os_b
        self.risk_a, self.risk_b = risk_a, risk_b
        self.comparison = comparison
        self.comparison_refusal = comparison_refusal
        self.seconds = seconds
        self.settings = copy.deepcopy(settings)
        self.created = time.strftime('%Y-%m-%d %H:%M:%S')

    def identities(self):
        return dict(workspace=WORKSPACE_VERSION, inputs_key=self.key,
                    paths=self.paths.identities(), contracts=self.prepared.identities(),
                    recovery_settings=validate_recovery_settings(self.recovery_settings)
                    ['fingerprint'],
                    outcome_sets=dict(deal_a=self.os_a.fingerprint, deal_b=self.os_b.fingerprint),
                    comparison=(self.comparison or {}).get('fingerprint'),
                    workspace_coverage=fingerprint(self.coverage))


def _accept_outcome_sets(prepared, paths, outcome_sets):
    """Verified outcome sets handed over by the covenant stage: each must belong to this
    deal's dated contract and to this verified path set, and be internally verified."""
    got = []
    for side, dc in (('A', prepared.dc_a), ('B', prepared.dc_b)):
        os_ = outcome_sets.get(side)
        if os_ is None:
            raise RuntimeError(f'no verified outcome set for Deal {side}')
        os_.verify()
        outs = os_.outcomes
        if list(os_.path_ids) != [str(p) for p in paths.batch.path_ids]:
            raise RuntimeError(f'outcome set of Deal {side} belongs to another path set')
        if dict(outs[0].binding).get('dated_contract') != dc.fingerprint:
            raise RuntimeError(f'outcome set of Deal {side} belongs to another dated contract')
        label = f'Deal {side}'
        if os_.label != label:
            # presentation label only: it is not part of the outcome-set identity, so the copy
            # has the SAME fingerprint (checked) and the same verified outcomes
            from credit_engine.timing.risk import DatedOutcomeSet
            fresh = DatedOutcomeSet(os_.outcomes, os_.contract, os_.grid, os_.path_ids,
                                    deterministic_sample=os_.deterministic_sample,
                                    seed=os_.seed, label=label, runtime=dict(os_.runtime),
                                    batch=paths.batch)
            if fresh.fingerprint != os_.fingerprint:
                raise RuntimeError(f'relabelled outcome set of Deal {side} changed identity')
            os_ = fresh
        got.append(os_)
    return got


def run_pair(prepared, paths, forecast, settings, key, progress=None, inputs=None,
             binding=None, documents=None, outcome_sets=None):
    """Execute both prepared contracts on the SAME verified batch and report.

    `outcome_sets` (optional, CV11): already verified dated outcome sets of Deal A and Deal B
    on exactly these paths (produced by the covenant stage when it ran the engine). They are
    accepted only if bound to this run's contracts and path set; the engine is then not run a
    second time for the same contract."""
    if not prepared.ready:
        raise RuntimeError('pre-execution checklist has blocked items')
    rs = recovery_settings(forecast, settings)
    risk_settings = dict(bootstrap_resamples=settings['bootstrap_resamples'])
    t0 = time.perf_counter()
    if outcome_sets:
        os_a, os_b = _accept_outcome_sets(prepared, paths, outcome_sets)
    else:
        if progress:
            progress(0.1, 'Executing Deal A on every path')
        os_a = evaluate_contract(prepared.dc_a, paths.batch, rs, workers=settings['workers'],
                                 label='Deal A')
        if progress:
            progress(0.45, 'Executing Deal B on the same paths')
        os_b = evaluate_contract(prepared.dc_b, paths.batch, rs, workers=settings['workers'],
                                 label='Deal B')
    if progress:
        progress(0.8, 'Risk reports and paired comparison')
    risk_a = dated_risk(os_a, risk_settings)
    risk_b = dated_risk(os_b, risk_settings)
    comparison, refusal = None, None
    try:
        comparison = compare_dated(os_a, [os_b], ['Deal B'], risk_settings)
    except DatedComparisonRefused as e:
        refusal = e.reasons
    return RunRecord(key, paths, prepared, rs, os_a, os_b, risk_a, risk_b, comparison, refusal,
                     time.perf_counter() - t0, settings, inputs=inputs, binding=binding,
                     documents=documents)


# ------------------------------------------------------------------ path classes and audit
def path_classes(run):
    """Path ids by class (from the backend outcomes)."""
    out = {k: [] for k in ('performing_both', 'defaulting_a', 'defaulting_b', 'avoided_defaults',
                           'new_defaults', 'common_defaults', 'refused')}
    for a, b in zip(run.os_a.outcomes, run.os_b.outcomes):
        if a.status == 'refused' or b.status == 'refused':
            out['refused'].append(a.path_id)
            continue
        if a.defaulted:
            out['defaulting_a'].append(a.path_id)
        if b.defaulted:
            out['defaulting_b'].append(a.path_id)
        if a.defaulted and b.defaulted:
            out['common_defaults'].append(a.path_id)
        elif a.defaulted:
            out['avoided_defaults'].append(a.path_id)
        elif b.defaulted:
            out['new_defaults'].append(a.path_id)
        else:
            out['performing_both'].append(a.path_id)
    return out


def audit(run, path_id):
    """Deterministic replay of one path under both deals (TD32). The replayed outcome must
    equal the batch outcome bit for bit (checked by the backend)."""
    i = run.os_a.path_ids.index(str(path_id))
    out = {}
    for k, dc, os_ in (('deal_a', run.prepared.dc_a, run.os_a),
                       ('deal_b', run.prepared.dc_b, run.os_b)):
        out[k] = audit_path(dc, run.paths.batch, run.recovery_settings, path_id,
                            expected=os_.outcomes[i])
    return out


def remedy_summary(run):
    """How often each default remedy was used and what happened to those paths (RMD-1). Read from
    the outcome records; nothing is calculated again."""
    out = {}
    for k, dc, os_ in (('deal_a', run.prepared.dc_a, run.os_a),
                       ('deal_b', run.prepared.dc_b, run.os_b)):
        by, used, performing = {}, 0, 0
        for o in os_.outcomes:
            notes = [n for n in o.notes if isinstance(n, tuple) and n[0] == 'remedy']
            ok = o.status == 'performing'
            used += bool(notes)
            performing += bool(notes) and ok
            for _, kind, _, amount in notes:
                x = by.setdefault(kind, dict(paths=0, performing=0, amount=0.0))
                x['paths'] += 1
                x['performing'] += ok
                x['amount'] += amount
        out[k] = dict(configured=sorted(dc.structure().default_remedies), used=used,
                      performing=performing, defaulted=used - performing, by_remedy=by)
    return out


def lender_returns(run, progress=None):
    """Lender IRR of both deals on the run's verified paths (each path is replayed and must
    equal its batch outcome). Kept with the run, so it is computed once."""
    if getattr(run, 'returns', None) is None:
        out = {}
        for i, (k, dc, os_) in enumerate((('deal_a', run.prepared.dc_a, run.os_a),
                                          ('deal_b', run.prepared.dc_b, run.os_b))):
            out[k] = dated_returns(dc, run.paths.batch, run.recovery_settings, os_.outcomes,
                                   (lambda p, i=i: progress((i + p) / 2)) if progress else None)
        run.returns = out
    return run.returns


def attribution(run, max_evaluations=64, progress=None):
    """Accepted V0.6.5 attribution of Deal A -> Deal B on the run's verified paths."""
    ok, reasons = run.prepared.attribution_availability()
    if not ok:
        return dict(status='unavailable', reasons=reasons)
    p = run.prepared
    s = dict(bootstrap_resamples=run.settings['bootstrap_resamples'])
    try:
        return attribute_dated(p.version_a, p.timing_a, p.alt['groups'], run.paths.batch,
                               run.recovery_settings, p.conventions, alternative=run.os_b,
                               settings=s,
                               workers=run.settings['workers'],
                               max_evaluations=max_evaluations)
    except DatedComparisonRefused as e:
        return dict(status='refused', reasons=e.reasons, basis=e.basis)


def subset_count(prepared):
    k = len(prepared.alt['groups']) if prepared.alt else 0
    from credit_engine.comparison.attribution import MAX_SHAPLEY_GROUPS
    return (2 ** k) if k <= MAX_SHAPLEY_GROUPS else 2 + k, k


__all__ = ['MODEL_NOTE', 'Prepared', 'RunRecord', 'attribution', 'audit', 'inputs_key',
           'path_classes', 'recovery_settings', 'run_pair', 'sim_mod', 'ForecastError']
