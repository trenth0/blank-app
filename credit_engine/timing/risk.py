"""V065-RISK-1 (tranche III, T6a): integrated dated stochastic credit risk.

A DatedOutcomeSet holds one verified DatedOutcome per path, in canonical path order, all
produced by ONE dated contract on ONE verified path batch with ONE recovery setting. Its
fingerprint covers the shared basis and every outcome fingerprint; runtime metadata (worker
count, seconds) is excluded (TD31).

Population statuses (never dropped, never re-labelled):
  performing                      evaluated, no default by the horizon
  defaulted                       evaluated, default, recovery determined
  default_recovery_undetermined   known default, recovery undetermined (counts as a default)
  refused                         execution refused: default status unknown (neither)

Reporting rules:
  * any refused path -> no population PD, EL or attribution; completeness, refused counts
    and path-specific reasons are reported, plus separately labelled partial counts;
  * every default status known but some recoveries undetermined -> PD, default timing and
    conditional EAD stay defined; EL, LGD, loss-positive statistics are null with a reason;
    missing-recovery count and affected exposure are reported;
  * complete -> the approved V0.5 estimators are applied unchanged (credit_engine.risk:
    aggregate and uncertainty) to adapters whose 'year' is the FISCAL-YEAR bucket index of
    the default date (bucket 1 = the first owned fiscal year, which can be a stub); exact
    default counts are cross-checked.
    PD = defaults / N; EL = sum of path losses / N; conditional EAD = total exposure over
    the defaults / defaults; exposure-weighted LGD = total loss / total exposure on the
    same population; EL = PD x conditional EAD x LGD_EW is checked. Borrower PD is not the
    lender loss-positive frequency; both are reported separately.
Intervals describe simulation sampling uncertainty conditional on the assumptions, not the
uncertainty of the borrower forecast; deterministic (all-zero-volatility) inputs suppress
them, coincident stochastic samples do not.
"""
import datetime as _dt
from types import MappingProxyType as _MappingProxy

from ..contracts.adapter import PARTIAL
from ..risk.aggregate import aggregate, undefined, value
from ..risk.outcomes import FacilityOutcome, PathOutcome
from ..risk.uncertainty import frequency, uncertainty, validate_settings, z_value
from .calendar import fiscal_year_label
from .errors import IdentityMismatchError
from .identity import fingerprint

RISK_VERSION = 'V065-RISK-1'
PER_PATH_KEYS = {'path_id', 'feed', 'allocation', 'dated_result'}
SAMPLING_NOTE = ('Intervals describe simulation sampling uncertainty conditional on the stated '
                 'assumptions; they are not the uncertainty of the borrower forecast and not '
                 'calibrated probabilities. Default = no-grace payment/maturity proxy (TD19).')


class DatedRiskError(ValueError):
    pass


class DatedOutcomeSet:
    """Immutable, self-verifying population of per-path outcomes (TIII-R01).

    Batch-produced sets (batch=<PathBatch>) are bound to that verified batch: ids, order,
    deterministic flag, seed, path-set and grid identities and (when the batch cached them)
    per-path feed fingerprints must match it exactly; the caller cannot choose a subset or
    another flag/seed. A set built WITHOUT a batch is a labelled 'custom_reference'
    population (explicit fixtures only); it is never comparable with a batch population.
    Attributes cannot be reassigned; verify() re-derives the fingerprint from the current
    content and is called at every risk, comparison and attribution boundary."""

    def __init__(self, outcomes, contract, time_grid, path_ids, deterministic_sample, seed,
                 label=None, runtime=None, batch=None):
        outcomes = tuple(outcomes)
        ids = tuple(str(p) for p in path_ids)
        if not ids or not outcomes:
            raise IdentityMismatchError('an outcome set needs a non-empty path population')
        if len(set(ids)) != len(ids):
            raise IdentityMismatchError('duplicate path ids in the outcome population')
        if tuple(o.path_id for o in outcomes) != ids:
            raise IdentityMismatchError('outcomes are not in canonical path order / incomplete')
        if batch is not None:
            batch.verify()
            if ids != batch.path_ids:
                raise IdentityMismatchError('outcome population is not the full canonical '
                                            'population of its path batch')
            if bool(deterministic_sample) != batch.deterministic_sample or seed != batch.seed:
                raise IdentityMismatchError('deterministic flag or seed disagree with the batch')
            population = dict(kind='verified_batch', batch_key=list(batch.key),
                              path_count=len(ids))
        else:
            population = dict(kind='custom_reference', path_count=len(ids))
        shared = None
        for i, o in enumerate(outcomes):
            o.verify()
            b = {k: v for k, v in o.binding if k not in PER_PATH_KEYS}
            if shared is None:
                shared = b
            elif b != shared:
                diff = sorted(k for k in set(b) | set(shared) if b.get(k) != shared.get(k))
                raise IdentityMismatchError(f'outcomes do not share one basis: {diff}')
            if batch is not None:
                bd = dict(o.binding)
                if (bd.get('subannual_path_set'), bd.get('parent_path_set')) != batch.key[:2] \
                        or bd.get('time_grid') != batch.key[2]:
                    raise IdentityMismatchError(f'outcome {o.path_id} was not produced from '
                                                'this path batch')
                if i in batch._feed_fp and bd.get('feed') != batch._feed_fp[i]:
                    raise IdentityMismatchError(f'outcome {o.path_id} used a feed other than '
                                                'the batch feed for that path')
        if shared and (shared['dated_contract'] != contract.fingerprint
                       or shared['time_grid'] != time_grid.fingerprint):
            raise IdentityMismatchError('outcomes were produced by another contract or grid')
        s = object.__setattr__
        s(self, 'outcomes', outcomes)
        s(self, 'path_ids', ids)
        s(self, 'shared_basis', _MappingProxy(dict(shared or {})))
        s(self, 'population', _MappingProxy(population))
        s(self, 'contract', contract)
        s(self, 'grid', time_grid)
        s(self, 'fiscal_years', tuple(contract.fiscal_years))
        s(self, 'legacy', contract.phase_map == 'legacy_annual')
        s(self, 'deterministic_sample', bool(deterministic_sample))
        s(self, 'seed', seed)
        s(self, 'label', label)
        s(self, 'runtime', _MappingProxy(dict(runtime or {})))   # excluded from identity
        s(self, 'scope', contract.evaluation_scope)
        s(self, 'fingerprint', self._derive())
        s(self, '_sealed', True)

    def __setattr__(self, name, value):
        raise AttributeError(f'DatedOutcomeSet is immutable ({name} cannot be reassigned)')

    def _derive(self):
        return fingerprint(dict(
            methodology=RISK_VERSION, shared=dict(self.shared_basis),
            population=dict(self.population),
            outcomes=[o.fingerprint for o in self.outcomes], path_ids=list(self.path_ids),
            deterministic_sample=self.deterministic_sample, seed=self.seed))

    def verify(self):
        """Re-derive the set identity from its CURRENT content (catches any bypass of the
        read-only guard such as a truncated or reordered population)."""
        if not self.outcomes or len(set(self.path_ids)) != len(self.path_ids) or \
                tuple(o.path_id for o in self.outcomes) != self.path_ids:
            raise IdentityMismatchError('outcome set population is empty, duplicated or '
                                        'misordered')
        if self.population['path_count'] != len(self.outcomes):
            raise IdentityMismatchError('outcome set population was truncated')
        for o in self.outcomes:
            o.verify()
        if self._derive() != self.fingerprint:
            raise IdentityMismatchError('outcome set does not match its fingerprint')
        return self

    # ---- buckets
    def bucket(self, d):
        """Fiscal-year bucket index (1-based) of a date; H + 1 beyond the horizon."""
        if d is None:
            return None
        if d >= self.grid.horizon_end:
            return len(self.fiscal_years) + 1
        fy = fiscal_year_label(d, self.grid.fiscal_year_end_month)
        return self.fiscal_years.index(fy) + 1

    def default_bucket(self, o):
        d = o.default_date
        if d is None:
            return None
        if self.legacy:                       # legacy map settles year t on day 1 of t + 1
            d = d - _dt.timedelta(days=1)
        return self.bucket(d)

    def counts(self):
        c = {s: 0 for s in ('performing', 'defaulted', 'default_recovery_undetermined',
                            'refused')}
        for o in self.outcomes:
            c[o.status] += 1
        return c

    # ---- V0.5 adapters (only for complete, recovery-determined sets)
    def metadata(self):
        struct = self.contract.structure()
        sched = self.contract.schedules
        return dict(
            horizon_years=len(self.fiscal_years),
            opening_exposure=dict(
                borrower=sum(f.opening_principal for f in struct.facilities),
                lender=sum(f.opening_principal * f.lender_share for f in struct.facilities)),
            original_facility_maturities={f.id: self.bucket(sched[f.id].maturity)
                                          for f in struct.facilities},
            deterministic_sample=self.deterministic_sample,
            path_set=dict(seed=self.seed))

    def path_outcomes(self):
        out = []
        for o in self.outcomes:
            if o.status in ('refused', 'default_recovery_undetermined'):
                raise DatedRiskError('V0.5 adapters need every path evaluated with a determined '
                                     'recovery')
            out.append(self._adapt(o))
        return out

    def _adapt(self, o):
        H = len(self.fiscal_years)
        dflt = o.status == 'defaulted'
        facs = []
        for f in o.facilities:
            g = (lambda x: x) if dflt else (lambda x: 0.0)  # noqa: E731
            facs.append(FacilityOutcome(
                facility_id=f.facility_id, facility_type=f.facility_type, cohort=f.cohort,
                replaces=f.replaces,
                created_year=0 if f.cohort == 'original' else self.bucket(f.created_date),
                closed_year=self.bucket(f.closed_date),
                recovery_priority=f.recovery_priority, lender_share=f.lender_share,
                lender_funded=f.lender_funded, ead=f.ead, principal_at_default=f.principal,
                recovery_value=g(f.recovery or 0.0), claim_loss=g(f.claim_loss or 0.0),
                principal_loss=g(f.principal_loss or 0.0), lender_ead=f.lender_ead,
                lender_principal_at_default=f.lender_principal,
                lender_recovery_value=g(f.lender_recovery or 0.0),
                lender_claim_loss=g(f.lender_claim_loss or 0.0),
                lender_principal_loss=g(f.lender_principal_loss or 0.0)))
        lender_facs = [f for f in o.facilities if f.lender_share > 0]
        if not lender_facs:
            status = 'no_position'
        elif o.lender_exposed_at_default:
            status = 'defaulted'
        elif any(f.status_at_end == 'outstanding_at_horizon' for f in lender_facs):
            status = 'outstanding'
        else:
            status = 'repaid'
        originals = [f for f in lender_facs if f.cohort == 'original']
        exit_year = (max(self.bucket(f.lender_exit) for f in originals)
                     if originals and all(f.lender_exit for f in originals) else None)
        repl = [f for f in o.facilities if f.cohort == 'replacement' and f.lender_funded > 0]
        num = (lambda x: x) if dflt else (lambda x: 0.0)  # noqa: E731
        return PathOutcome(
            path_id=o.path_id, horizon_years=H, last_year=self.default_bucket(o) or H,
            default_year=self.default_bucket(o) if dflt else None,
            default_type=o.default_type if dflt else None,
            borrower_ead=o.borrower_ead, borrower_principal_at_default=o.borrower_principal,
            recovery_value=num(o.recovery or 0.0),
            distributable_value=num(o.distributable_value or 0.0),
            claim_loss=num(o.claim_loss or 0.0), principal_loss=num(o.principal_loss or 0.0),
            lender_opening_exposure=o.lender_opening_exposure, lender_ead=o.lender_ead,
            lender_principal_at_default=o.lender_principal,
            lender_recovery_value=num(o.lender_recovery or 0.0),
            lender_claim_loss=num(o.lender_claim_loss or 0.0),
            lender_principal_loss=num(o.lender_principal_loss or 0.0),
            lender_status=status, lender_original_exit_year=exit_year,
            lender_replacement_funded=sum(f.lender_funded for f in repl),
            lender_replacement_entry_year=min((self.bucket(f.created_date) for f in repl),
                                              default=None),
            facilities=tuple(sorted(facs, key=lambda f: (f.created_year, f.facility_id))))

    def adapter(self):
        """Object with .outcomes and .metadata in the V0.5 OutcomeSet shape."""
        class _A:
            pass
        a = _A()
        a.outcomes = self.path_outcomes()
        a.metadata = self.metadata()
        return a


# ------------------------------------------------------------------ aggregation
def _scope(os_):
    kind, limitations = os_.scope
    return dict(kind=kind, limitations=list(limitations),
                label=('PARTIAL CONTRACT ILLUSTRATION - not a complete contract-sensitive '
                       'underwriting result' if kind == PARTIAL else
                       'all contract terms executed (subject to documented conventions)'))


def _timing(os_, defaults):
    H = len(os_.fiscal_years)
    by_bucket = [0] * H
    by_type = {k: [0] * H for k in ('payment_default', 'maturity_default')}
    by_month, days = {}, []
    for o in defaults:
        b = os_.default_bucket(o)
        by_bucket[b - 1] += 1
        by_type[o.default_type][b - 1] += 1
        key = o.default_date.strftime('%Y-%m')
        by_month[key] = by_month.get(key, 0) + 1
        days.append((o.default_date - os_.grid.closing).days)
    cum, run = [], 0
    for c in by_bucket:
        run += c
        cum.append(run)
    days.sort()
    return dict(
        bucket_basis=dict(kind='fiscal_year', fiscal_years=list(os_.fiscal_years),
                          note='bucket = fiscal year containing the default date (legacy '
                               'validation map: the fiscal year settled on that date); the '
                               'first and last buckets can be stub fiscal years; these are '
                               'not investment years or calendar years'),
        default_count_by_fiscal_year=by_bucket, cumulative_default_count=cum,
        default_type_by_fiscal_year=by_type,
        default_type_totals={k: sum(v) for k, v in by_type.items()},
        default_count_by_calendar_month=dict(sorted(by_month.items())),
        days_from_closing_to_default=(value(dict(min=days[0], median=days[len(days) // 2],
                                                 max=days[-1])) if days else
                                      undefined('no_defaults')))


def dated_risk(os_, settings=None):
    """Dated risk report (JSON-able) for a DatedOutcomeSet."""
    os_.verify()
    s = validate_settings(settings)
    n = len(os_.outcomes)
    counts = os_.counts()
    refused = [o for o in os_.outcomes if o.status == 'refused']
    defaults = [o for o in os_.outcomes if o.defaulted]
    undetermined = [o for o in defaults if o.status == 'default_recovery_undetermined']
    rec = dict(methodology=RISK_VERSION, outcome_set=os_.fingerprint, label=os_.label,
               scope=_scope(os_), path_count=n, status_counts=counts,
               complete_population=not refused, recovery_complete=not undetermined,
               deterministic_sample=os_.deterministic_sample, notes=[SAMPLING_NOTE],
               basis=dict(os_.shared_basis))
    if refused:
        rec['refused_paths'] = [dict(path_id=o.path_id, reason=o.refusal_reason) for o in refused]
        rec['population_estimates'] = undefined('refused_paths_present: default status unknown '
                                                f'for {len(refused)} of {n} paths')
        rec['partial_diagnostics'] = dict(
            label=('PARTIAL: counts over evaluated paths only; NOT a population estimate and '
                   'not to be divided by the evaluated count as a PD'),
            evaluated_paths=n - len(refused), known_defaults=len(defaults),
            known_performing=counts['performing'],
            recovery_undetermined_defaults=len(undetermined))
        return rec
    z = z_value(s['confidence'])
    det, thr = os_.deterministic_sample, s['rare_event_threshold']
    tim = _timing(os_, defaults)
    rec['default_timing'] = tim
    cum_freq = [frequency(k, n, z, det, thr) for k in tim['cumulative_default_count']]
    k = len(defaults)
    b_ead = sum(o.borrower_ead for o in defaults)
    l_ead = sum(o.lender_ead for o in defaults)
    lender_exposed = [o for o in defaults if o.lender_exposed_at_default]
    rec['borrower_default'] = dict(
        default_count=k, default_frequency=k / n,
        default_frequency_interval=frequency(k, n, z, det, thr),
        marginal_default_frequency_by_fiscal_year=[c / n for c in
                                                   tim['default_count_by_fiscal_year']],
        cumulative_default_frequency=[c / n for c in tim['cumulative_default_count']],
        cumulative_default_frequency_interval=cum_freq,
        conditional_ead=value(b_ead / k) if k else undefined('no_defaults'),
        zero_exposure_defaults=sum(1 for o in defaults if not o.borrower_exposure_positive),
        lender_conditional_ead_on_borrower_defaults=value(l_ead / k) if k else
        undefined('no_defaults'),
        lender_exposed_at_default_count=len(lender_exposed),
        lender_exposed_at_default_frequency=len(lender_exposed) / n)
    if undetermined:
        reason = 'recovery_undetermined_for_some_defaults'
        rec['losses'] = undefined(reason)
        rec['missing_recovery'] = dict(
            count=len(undetermined),
            affected_borrower_ead=sum(o.borrower_ead for o in undetermined),
            affected_lender_ead=sum(o.lender_ead for o in undetermined),
            reasons=sorted({o.recovery_reason for o in undetermined}),
            note='EL, LGD and loss-positive statistics are undetermined; no imputation and no '
                 'loss bound is applied')
        return rec
    a = os_.adapter()
    g = aggregate(a)
    if g['borrower']['default_count'] != k or g['borrower']['annual_default_count'] != \
            tim['default_count_by_fiscal_year']:
        raise AssertionError('dated default counts do not reconcile with the V0.5 aggregate')
    rec['losses'] = value(dict(borrower=g['borrower'], lender=g['lender'],
                               facilities=g['facilities'], horizon=g['horizon'],
                               bucket_note='"annual" fields in this block are fiscal-year '
                                           'buckets of the dated default date'))
    rec['uncertainty'] = uncertainty(a, g, s)
    rec['discounted'] = _discounted(os_, n)
    return rec


def _discounted(os_, n):
    d = [o for o in os_.outcomes if o.status == 'defaulted']
    with_disc = [o for o in d if o.discount is not None]
    if not d:
        return undefined('no_defaults')
    if len(with_disc) != len(d):
        return undefined('no_discount_rate_in_recovery_settings')
    out = {}
    for level, ead_key, key in (('borrower', 'borrower_ead', ''), ('lender', 'lender_ead',
                                                                    'lender_')):
        tot_ead = sum(getattr(o, ead_key) for o in d)
        l_d = sum(dict(o.discount)[f'{key}economic_loss_at_default'] for o in d)
        l_c = sum(dict(o.discount)[f'{key}economic_loss_at_closing'] for o in d)
        out[level] = dict(expected_economic_loss_at_default=l_d / n,
                          expected_economic_loss_at_closing=l_c / n,
                          economic_lgd_exposure_weighted=(value(l_d / tot_ead) if tot_ead > 0
                                                          else undefined('zero_total_default_exposure')))
    out['note'] = ('Optional TD37 view (ACT/365F, fixed rate); nominal expected loss is primary.')
    out['rate'] = dict(with_disc[0].discount)['rate']
    return value(out)


__all__ = ['DatedOutcomeSet', 'DatedRiskError', 'RISK_VERSION', 'dated_risk']
