"""V065 T1: contract timing terms (schema V065-CONTRACT-3) and the fail-closed gate.

A timing document is a SEPARATE, immutable document bound to one base contract
version by its version fingerprint. The base contract (V042-CONTRACT-1 /
V05-CONTRACT-2), its normalization, its fingerprints and its legacy execution are
untouched; there is no migration path from a base contract to timing terms and the
legacy contract validator refuses a timing document outright.

Every timing term has one disposition:
  contractual          stated in the document with a supported value
  accepted_convention  missing from the agreement; an analyst convention was explicitly
                       accepted for it (recorded, fingerprinted, disclosed)
  missing              required but neither stated nor accepted -> refusal
  unsupported          stated, but not representable faithfully (e.g. business-day
                       adjustment, holiday calendars) -> refusal, or an explicitly
                       acknowledged partial illustration (never exact execution)
  deferred_data_only   represented as data whose execution semantics belong to an
                       unapproved tranche (rate-reset convention TD12, PIK capitalisation
                       TD29, event order TD18)

NOTHING HERE IS EXECUTABLE. `TimingAssessment.subannual_executable` is always False
and `require_subannual_execution` always raises: the dated debt engine is tranche II,
which is not approved.
"""
import copy
import datetime as _dt
import re

from .calendar import (DAY_COUNTS, FREQUENCY_MONTHS, ROLL_RULES, STUB_KINDS, UNSPECIFIED_DAY_COUNTS,
                       Clock, TimingError, fiscal_year_label, grid_adequacy, grid_boundaries,
                       parse_date, schedule_dates)
from .errors import (IdentityMismatchError, SubannualExecutionUnavailable, TimingRefusal,
                     TimingValidationError)
from .identity import canonical, fingerprint, load, readonly
from .history import validate_contract_stated
from .operating import operating_granularity_months

TIMING_SCHEMA = 'V065-CONTRACT-3'
SHA256 = re.compile(r'^[0-9a-f]{64}$')
TOP_KEYS = {'timing_schema_version', 'contract_id', 'base_version_fingerprint', 'calendar',
            'facilities', 'reporting', 'cash_sweep', 'pre_history', 'event_order',
            'accepted_conventions'}
SWEEP_TIMING_KEYS = ('measurement_frequency_months', 'payment_lag_days')
TOP_REQUIRED = {'timing_schema_version', 'contract_id', 'base_version_fingerprint', 'calendar',
                'facilities', 'reporting'}
BUSINESS_DAY_ADJUSTMENTS = ('unadjusted', 'following', 'modified_following', 'preceding')
SCHEDULE_KEYS = ('frequency_months', 'anchor', 'roll', 'first_stub', 'final_stub')
RESET_CONVENTIONS = ('in_advance', 'in_arrears')
PIK_RULES = ('interest_payment_dates', 'schedule')
EVENT_PHASES = ('P0_contract_version', 'P1_funding', 'P2_operating_flows', 'P3_accrual_close',
                'P4_obligations', 'P5_funding_sources', 'P6_payments', 'P7_pik_capitalisation',
                'P8_default_checks', 'P9_observations')
UNSUPPORTED_REASON = {
    'business_day_adjustment': 'business-day adjustment requires a business-day calendar, which '
                               'does not exist (TD23); never presented as exact execution',
    'holiday_calendar': 'holiday calendars are not supported (TD23)',
}
# Restricted borrowing availability observes metrics on annual dates (F2 'prior_year_end',
# limit schedules by forecast year). Their subannual observation dates and meaning depend
# on unapproved decisions (TD26-TD27 and future covenant decisions): fail closed.
AVAILABILITY_UNSUPPORTED = ('restricted borrowing availability ({kind}) has no approved subannual '
                            'observation clock (deferred to tranche II decisions TD26-TD27); '
                            'refused rather than mapped')
# exact variants that may refine an under-specified day count stated in an agreement
DAY_COUNT_REFINEMENTS = {'30/360': ('30E/360_ISDA', '30/360_BOND_BASIS'),
                         '30E/360': ('30E/360_ISDA',), 'ACT/365': ('ACT/365F',), 'ACT/ACT': ()}
NOT_EXECUTABLE = ('subannual debt engine not implemented: dated execution belongs to V065 '
                  'tranche II, which is not approved')


def _missing(v):
    return v is None


# ------------------------------------------------------------------ term catalogue
def _schedule_terms(prefix, block):
    """(path, value) for each schedule field; absent fields are reported as None."""
    block = block if isinstance(block, dict) else {}
    return [(f'{prefix}/{k}', block.get(k)) for k in SCHEDULE_KEYS]


def _validate_schedule_value(path, key, value, errors):
    if value is None:
        return
    if key == 'frequency_months':
        if value not in FREQUENCY_MONTHS or isinstance(value, bool):
            errors.append(f'{path}: must be one of {FREQUENCY_MONTHS}, got {value!r}')
    elif key == 'anchor':
        try:
            parse_date(value, path)
        except TimingError as e:
            errors.append(str(e))
    elif key == 'roll':
        if value not in ROLL_RULES:
            errors.append(f'{path}: must be one of {ROLL_RULES}, got {value!r}')
    elif value not in STUB_KINDS:
        errors.append(f'{path}: must be one of {STUB_KINDS}, got {value!r}')


def _value_problems(path, value):
    """Validation of a single term value (also applied to accepted convention values)."""
    errors = []
    key = path.rsplit('/', 1)[-1]
    if value is None:
        return errors              # missing: decided by the gate, not a malformed value
    if key in SCHEDULE_KEYS:
        _validate_schedule_value(path, key, value, errors)
    elif key in ('funding_date', 'maturity_date'):
        try:
            parse_date(value, path)
        except TimingError as e:
            errors.append(str(e))
    elif key == 'day_count':
        if value not in DAY_COUNTS and value not in UNSPECIFIED_DAY_COUNTS:
            errors.append(f'{path}: unknown day count {value!r} (named conventions: '
                          f'{sorted(DAY_COUNTS)})')
    elif key == 'convention':
        if value not in RESET_CONVENTIONS:
            errors.append(f'{path}: must be one of {RESET_CONVENTIONS}, got {value!r}')
    elif key in ('lookback_days', 'lag_days', 'payment_lag_days'):
        if not (isinstance(value, int) and not isinstance(value, bool) and 0 <= value <= 366):
            errors.append(f'{path}: must be a whole number of calendar days 0..366, got {value!r}')
    elif key == 'measurement_frequency_months':
        if value not in (1, 3, 6, 12) or isinstance(value, bool):
            errors.append(f'{path}: must be one of (1, 3, 6, 12), got {value!r}')
    elif key == 'rule':
        if value not in PIK_RULES:
            errors.append(f'{path}: must be one of {PIK_RULES}, got {value!r}')
    elif key == 'business_day_adjustment':
        if value not in BUSINESS_DAY_ADJUSTMENTS:
            errors.append(f'{path}: must be one of {BUSINESS_DAY_ADJUSTMENTS}, got {value!r}')
    elif key == 'holiday_calendar':
        if not (value is None or isinstance(value, str)):
            errors.append(f'{path}: must be null or a calendar name')
    return errors


def _facility_requirements(base_facility):
    """Which timing blocks a base facility needs, from its (unchanged) financial terms."""
    amort = base_facility['amortization']['pct_of_original_per_year']
    amort_any = any(x > 0 for x in amort) if isinstance(amort, list) else amort > 0
    pik = (base_facility['interest']['policy'] == 'scheduled_pik'
           and base_facility['interest'].get('pik_rate', 0) > 0)
    return dict(fees=base_facility['fees'].get('commitment_fee', 0) > 0,
                amortization=amort_any, pik=pik)


def sweep_active(base_terms):
    sw = base_terms.get('cash_sweep', {})
    return sw.get('method', 'none') != 'none' and (sw.get('pct', 0) > 0
                                                   or bool(sw.get('leverage_step_downs')))


def term_catalogue(doc, base_terms):
    """Every timing term as (path, value, kind) with kind 'required' | 'deferred' |
    'calendar'. `base_terms` are the normalized terms of the base contract. Terms that
    exist only because of another resolved term (e.g. a PIK schedule when the rule -
    stated or accepted by convention - is 'schedule') are included after resolution."""
    conv = {c.get('term'): c.get('value') for c in doc.get('accepted_conventions', [])
            if isinstance(c, dict)}
    out = [('/calendar/business_day_adjustment',
            doc['calendar'].get('business_day_adjustment'), 'calendar'),
           ('/calendar/holiday_calendar', doc['calendar'].get('holiday_calendar', None),
            'calendar'),
           ('/reporting/measurement_frequency_months',
            doc['reporting'].get('measurement_frequency_months'), 'required'),
           ('/reporting/lag_days', doc['reporting'].get('lag_days'), 'required')]
    if sweep_active(base_terms):           # timing semantics deferred (TD28): data only
        sw = doc.get('cash_sweep') if isinstance(doc.get('cash_sweep'), dict) else {}
        out += [(f'/cash_sweep/{k}', sw.get(k), 'deferred') for k in SWEEP_TIMING_KEYS]
    facilities = doc['facilities']
    for bf in base_terms['facilities']:
        fid = bf['id']
        f = facilities.get(fid, {}) if isinstance(facilities, dict) else {}
        p = f'/facilities/{fid}'
        out += [(f'{p}/funding_date', f.get('funding_date'), 'required'),
                (f'{p}/maturity_date', f.get('maturity_date'), 'required'),
                (f'{p}/day_count', f.get('day_count'), 'required')]
        out += [(path, v, 'required') for path, v in
                _schedule_terms(f'{p}/interest_payment', f.get('interest_payment'))]
        req = _facility_requirements(bf)
        if req['fees']:
            out += [(path, v, 'required') for path, v in
                    _schedule_terms(f'{p}/fee_payment', f.get('fee_payment'))]
        if req['amortization']:
            out += [(path, v, 'required') for path, v in
                    _schedule_terms(f'{p}/amortization', f.get('amortization'))]
        reset = f.get('rate_reset') if isinstance(f.get('rate_reset'), dict) else {}
        out += [(f'{p}/rate_reset/frequency_months', reset.get('frequency_months'), 'required'),
                (f'{p}/rate_reset/convention', reset.get('convention'), 'deferred'),
                (f'{p}/rate_reset/lookback_days', reset.get('lookback_days'), 'deferred')]
        if req['pik']:
            pk = f.get('pik_capitalization') if isinstance(f.get('pik_capitalization'), dict) else {}
            out.append((f'{p}/pik_capitalization/rule', pk.get('rule'), 'deferred'))
            rule = pk.get('rule') if pk.get('rule') is not None \
                else conv.get(f'{p}/pik_capitalization/rule')
            if rule == 'schedule':
                out += [(path, v, 'deferred') for path, v in
                        _schedule_terms(f'{p}/pik_capitalization/schedule', pk.get('schedule'))]
    return out


# ------------------------------------------------------------------ normalization
def normalize_timing_document(doc, base_version):
    """Validate a timing document against its base contract version; return a
    normalized deep copy or raise TimingValidationError (never bypassable)."""
    errors = []
    if not isinstance(doc, dict):
        raise TimingValidationError(['timing document must be an object'], 'timing document')
    for k in sorted(set(doc) - TOP_KEYS):
        errors.append(f'unknown field "{k}" (check spelling)')
    for k in sorted(TOP_REQUIRED - set(doc)):
        errors.append(f'missing required field "{k}"')
    if errors:
        raise TimingValidationError(errors, 'timing document')
    if doc['timing_schema_version'] != TIMING_SCHEMA:
        errors.append(f'timing_schema_version must be "{TIMING_SCHEMA}"')
    base_version.require_valid()
    if doc['contract_id'] != base_version.contract_id:
        errors.append(f'contract_id {doc["contract_id"]!r} does not match the base contract '
                      f'{base_version.contract_id!r}')
    fp = doc['base_version_fingerprint']
    if not (isinstance(fp, str) and SHA256.match(fp)):
        errors.append('base_version_fingerprint must be a SHA-256 hex digest')
    elif fp != base_version.version_fingerprint:
        errors.append('base_version_fingerprint does not match the base contract version '
                      '(timing terms are bound to exactly one contract version)')
    cal = doc['calendar']
    if not isinstance(cal, dict) or set(cal) - {'business_day_adjustment', 'holiday_calendar'}:
        errors.append('calendar must be an object with business_day_adjustment and optional '
                      'holiday_calendar')
    rep = doc['reporting']
    if not isinstance(rep, dict) or set(rep) - {'measurement_frequency_months', 'lag_days'}:
        errors.append('reporting must be an object with measurement_frequency_months and lag_days')
    facs = doc['facilities']
    base_ids = [f['id'] for f in base_version.terms['facilities']]
    if not isinstance(facs, dict):
        errors.append('facilities must be an object keyed by facility id')
    else:
        for fid in sorted(set(facs) - set(base_ids)):
            errors.append(f'facilities: "{fid}" is not a facility of the base contract')
        for fid in sorted(set(base_ids) - set(facs)):
            errors.append(f'facilities: base facility "{fid}" has no timing terms')
        allowed = {'funding_date', 'maturity_date', 'day_count', 'interest_payment',
                   'fee_payment', 'amortization', 'rate_reset', 'pik_capitalization'}
        for fid, f in facs.items():
            if not isinstance(f, dict):
                errors.append(f'facilities/{fid} must be an object')
                continue
            for k in sorted(set(f) - allowed):
                errors.append(f'facilities/{fid}: unknown field "{k}"')
            bf = next((b for b in base_version.terms['facilities'] if b['id'] == fid), None)
            if bf is not None:
                req = _facility_requirements(bf)
                for blk, need in (('fee_payment', req['fees']), ('amortization', req['amortization']),
                                  ('pik_capitalization', req['pik'])):
                    if blk in f and not need:
                        errors.append(f'facilities/{fid}/{blk}: the base contract has no such '
                                      'mechanic for this facility')
            for blk in ('interest_payment', 'fee_payment', 'amortization'):
                if blk in f and (not isinstance(f[blk], dict) or set(f[blk]) - set(SCHEDULE_KEYS)):
                    errors.append(f'facilities/{fid}/{blk} must be an object with fields '
                                  f'{SCHEDULE_KEYS}')
            if 'rate_reset' in f and (not isinstance(f['rate_reset'], dict) or set(f['rate_reset'])
                                      - {'frequency_months', 'convention', 'lookback_days'}):
                errors.append(f'facilities/{fid}/rate_reset has unknown fields')
            pk = f.get('pik_capitalization')
            if pk is not None and (not isinstance(pk, dict) or set(pk) - {'rule', 'schedule'}):
                errors.append(f'facilities/{fid}/pik_capitalization has unknown fields')
    sw = doc.get('cash_sweep')
    if sw is not None:
        if not isinstance(sw, dict) or set(sw) - set(SWEEP_TIMING_KEYS):
            errors.append(f'cash_sweep must be an object with fields {SWEEP_TIMING_KEYS}')
        elif not sweep_active(base_version.terms):
            errors.append('cash_sweep: the base contract has no active cash sweep')
    errors += validate_contract_stated(doc.get('pre_history', []))
    eo = doc.get('event_order')
    if eo is not None and not (isinstance(eo, list) and sorted(eo) == sorted(EVENT_PHASES)
                               and len(eo) == len(EVENT_PHASES)):
        errors.append(f'event_order must be null or a permutation of {list(EVENT_PHASES)}')
    if errors:
        raise TimingValidationError(errors, 'timing document')
    catalogue = term_catalogue(doc, base_version.terms)
    for path, value, _ in catalogue:
        errors += _value_problems(path, value)
    paths = {p: v for p, v, _ in catalogue}
    conv = doc.get('accepted_conventions', [])
    if not isinstance(conv, list):
        errors.append('accepted_conventions must be a list')
        conv = []
    seen = set()
    for n, c in enumerate(conv):
        label = f'accepted_conventions[{n}]'
        if not isinstance(c, dict) or set(c) != {'term', 'value', 'accepted_by', 'reason'}:
            errors.append(f'{label} must have exactly term, value, accepted_by, reason')
            continue
        if c['term'] in seen:
            errors.append(f'{label}: duplicate convention for {c["term"]}')
        seen.add(c['term'])
        if not (isinstance(c['accepted_by'], str) and c['accepted_by'].strip()
                and isinstance(c['reason'], str) and c['reason'].strip()):
            errors.append(f'{label}: accepted_by and reason must be non-empty text')
        if c['term'] not in paths:
            errors.append(f'{label}: {c["term"]} is not a timing term of this contract')
            continue
        stated = paths[c['term']]
        if c['term'].endswith('/day_count') and stated in UNSPECIFIED_DAY_COUNTS:
            if c['value'] not in DAY_COUNT_REFINEMENTS[stated]:
                errors.append(f'{label}: the agreement states "{stated}"; the accepted variant '
                              f'must refine it, got {c["value"]!r}')
        elif stated is not None:
            errors.append(f'{label}: {c["term"]} is stated in the agreement ({stated!r}); a '
                          'convention cannot override a contractual term')
            continue
        if c['term'].startswith('/calendar/'):
            errors.append(f'{label}: calendar terms cannot be supplied by convention (TD23)')
            continue
        if c['value'] is None or (c['term'].endswith('/day_count')
                                  and c['value'] not in DAY_COUNTS):
            errors.append(f'{label}: value must be a supported, exact value, got {c["value"]!r}')
            continue
        errors += [f'{label}: {e}' for e in _value_problems(c['term'], c['value'])]
    if errors:
        raise TimingValidationError(errors, 'timing document')
    return copy.deepcopy(doc)


class ContractTiming:
    """Validated, immutable timing terms bound to one base contract version. The
    normalized document and the base terms are stored as canonical JSON text; reads
    return fresh copies. `fingerprint` identifies the timing document (which names the
    base version fingerprint); `combined_fingerprint` binds it to the base contract's
    version and terms fingerprints."""

    def __init__(self, doc, base_version):
        normalized = normalize_timing_document(doc, base_version)
        object.__setattr__(self, '_text', canonical(normalized))
        object.__setattr__(self, '_base_text', canonical(base_version.terms))
        object.__setattr__(self, 'base_version_fingerprint', base_version.version_fingerprint)
        object.__setattr__(self, 'base_terms_fingerprint', base_version.terms_fingerprint)
        object.__setattr__(self, 'fingerprint', fingerprint(normalized))
        object.__setattr__(self, 'combined_fingerprint', fingerprint(dict(
            timing=self.fingerprint, base_version=self.base_version_fingerprint,
            base_terms=self.base_terms_fingerprint)))

    def __setattr__(self, name, value):
        raise AttributeError('ContractTiming is immutable')

    def __delattr__(self, name):
        raise AttributeError('ContractTiming is immutable')

    @property
    def _doc(self):
        return load(self._text)

    @property
    def _base_terms(self):
        return load(self._base_text)

    def verify(self, base_version=None):
        """Re-derive the fingerprints; optionally check the binding to `base_version`."""
        if fingerprint(self._doc) != self.fingerprint or \
                self._doc['base_version_fingerprint'] != self.base_version_fingerprint:
            raise IdentityMismatchError('timing document content does not match its fingerprint')
        if base_version is not None and (
                base_version.version_fingerprint != self.base_version_fingerprint
                or base_version.terms_fingerprint != self.base_terms_fingerprint
                or canonical(base_version.terms) != self._base_text):
            raise IdentityMismatchError('timing terms are bound to a different contract version')
        return self

    def document(self):
        return copy.deepcopy(self._doc)

    @property
    def pre_history(self):
        return copy.deepcopy(self._doc.get('pre_history', []))

    def resolved(self):
        """{path: (value, disposition, kind)} after applying accepted conventions."""
        doc = self._doc
        conv = {c['term']: c for c in doc.get('accepted_conventions', [])}
        out = {}
        for path, value, kind in term_catalogue(doc, self._base_terms):
            if path in conv:
                out[path] = (conv[path]['value'], 'accepted_convention', kind)
            elif path == '/calendar/holiday_calendar':
                out[path] = (value, 'contractual' if value is None else 'unsupported', kind)
            elif path == '/calendar/business_day_adjustment':
                out[path] = (value, 'missing' if value is None else
                             'contractual' if value == 'unadjusted' else 'unsupported', kind)
            elif path.endswith('/day_count') and value in UNSPECIFIED_DAY_COUNTS:
                out[path] = (value, 'missing', kind)        # variant not named
            elif value is None:
                out[path] = (value, 'missing', kind)
            elif kind == 'deferred':
                out[path] = (value, 'deferred_data_only', kind)
            else:
                out[path] = (value, 'contractual', kind)
        if doc.get('event_order') is not None:
            out['/event_order'] = (list(doc['event_order']), 'deferred_data_only', 'deferred')
        return out


# ------------------------------------------------------------------ assessment
class TimingAssessment:
    """Outcome of the fail-closed gate. Never executable. Immutable: tuples and a
    read-only basis; `verify()` re-derives the fingerprint from the content."""
    subannual_executable = False

    def __init__(self, status, problems, missing, unsupported, deferred, conventions,
                 adequacy_reasons, legacy_mapping_notes, basis):
        values = dict(status=status, problems=tuple(problems), missing=tuple(missing),
                      unsupported=tuple(unsupported), deferred_data_only=tuple(deferred),
                      conventions_in_force=tuple(conventions),
                      adequacy_reasons=tuple(adequacy_reasons),
                      legacy_mapping_notes=tuple(legacy_mapping_notes),
                      not_executable_reason=NOT_EXECUTABLE, basis=readonly(basis))
        for k, v in values.items():
            object.__setattr__(self, k, v)
        object.__setattr__(self, 'fingerprint', self._derive())

    def _derive(self):
        return fingerprint(dict(
            status=self.status, problems=list(self.problems), missing=list(self.missing),
            unsupported=list(self.unsupported), deferred=list(self.deferred_data_only),
            conventions=list(self.conventions_in_force), adequacy=list(self.adequacy_reasons),
            notes=list(self.legacy_mapping_notes), basis=dict(self.basis)))

    def __setattr__(self, name, value):
        raise AttributeError('TimingAssessment is immutable')

    def __delattr__(self, name):
        raise AttributeError('TimingAssessment is immutable')

    def verify(self, timing=None, time_grid=None):
        if self._derive() != self.fingerprint or self.subannual_executable is not False:
            raise IdentityMismatchError('assessment content does not match its fingerprint')
        if timing is not None and self.basis['timing'] != timing.combined_fingerprint:
            raise IdentityMismatchError('assessment belongs to different timing terms')
        if time_grid is not None and self.basis['time_grid'] != time_grid.fingerprint:
            raise IdentityMismatchError('assessment belongs to a different time grid')
        return self


def _period_end_dates(time_grid, months):
    """Last days of the fiscal-year-aligned periods of `months` ending inside the
    horizon (e.g. quarter-end measurement dates)."""
    span_end = time_grid.horizon_end
    starts = grid_boundaries(time_grid.closing, span_end, months, time_grid.fiscal_year_end_month)
    return [d - _dt.timedelta(days=1) for d in starts]


def _within(dates, time_grid):
    return tuple(d for d in dates if time_grid.closing <= d < time_grid.horizon_end)


def availability_problems(base_facility):
    """Restricted borrowing availability has no approved subannual observation clock."""
    ba = base_facility.get('borrowing_availability', {}).get('type', 'full_commitment')
    if ba == 'full_commitment':
        return []
    return [f'/facilities/{base_facility["id"]}/borrowing_availability: '
            + AVAILABILITY_UNSUPPORTED.format(kind=ba)]


def contract_clocks(timing, time_grid):
    """Material clocks implied by the timing terms and the bound base contract (for the
    adequacy gate). Returns (clocks, problems). Clocks whose dates cannot be derived
    from what is stated are reported as problems (fail closed), never assumed."""
    res = timing.resolved()
    base = timing._base_terms
    clocks, problems = [], []
    for bf in base['facilities']:
        fid = bf['id']
        p = f'/facilities/{fid}'
        fund, mat = res[f'{p}/funding_date'][0], res[f'{p}/maturity_date'][0]
        dated = _within([parse_date(d) for d in (fund, mat) if d is not None], time_grid)
        clocks.append(Clock(f'{fid} funding/maturity', 'dated_event', None, dated))
        schedules = {}
        for blk, kind in (('interest_payment', 'interest_payment'), ('fee_payment', 'fee_payment'),
                          ('amortization', 'amortization'),
                          ('pik_capitalization/schedule', 'pik_capitalisation')):
            if f'{p}/{blk}/frequency_months' not in res:
                continue
            keys = {k: res.get(f'{p}/{blk}/{k}', (None,))[0] for k in SCHEDULE_KEYS}
            freq = keys['frequency_months']
            dates = None
            if None not in (freq, fund, mat, keys['roll'], keys['first_stub'], keys['final_stub']):
                try:
                    dates = schedule_dates(fund, mat, freq, anchor=keys['anchor'],
                                           roll=keys['roll'], first_stub=keys['first_stub'],
                                           final_stub=keys['final_stub'])
                except TimingError as e:
                    problems.append(f'{p}/{blk}: schedule cannot be generated: {e}')
            schedules[blk] = dates
            clocks.append(Clock(f'{fid} {blk}', kind, freq, _within(dates or [], time_grid)))
        # rate-reset observation dates (TD12 semantics deferred; dates derived only when the
        # stated terms determine them)
        rf, conv = res[f'{p}/rate_reset/frequency_months'][0], res[f'{p}/rate_reset/convention'][0]
        lookback = res[f'{p}/rate_reset/lookback_days'][0]
        ip_freq = res[f'{p}/interest_payment/frequency_months'][0]
        ip_dates = schedules.get('interest_payment')
        if rf is not None:
            obs = ()
            if None in (conv, lookback):
                pass                                    # reported as missing terms
            elif rf != ip_freq:
                problems.append(f'{p}/rate_reset: reset observation dates cannot be derived (reset '
                                f'every {rf} months, interest periods every {ip_freq}); a separate '
                                'reset schedule is not representable before TD12 - refused')
            elif ip_dates:
                bounds = ip_dates[:-1] if conv == 'in_advance' else ip_dates[1:]
                obs = _within([d - _dt.timedelta(days=lookback) for d in bounds], time_grid)
            clocks.append(Clock(f'{fid} rate reset observation', 'rate_reset_observation', rf, obs))
        # PIK capitalisation on interest payment dates (rule stated or accepted)
        pik_rule = res.get(f'{p}/pik_capitalization/rule', (None,))[0]
        if pik_rule == 'interest_payment_dates':
            clocks.append(Clock(f'{fid} pik capitalisation', 'pik_capitalisation', ip_freq,
                                _within(ip_dates or [], time_grid)))
        # restricted borrowing availability: no approved subannual observation clock
        problems += availability_problems(bf)
    # reporting: measurement dates and release (availability) dates
    mf, lag = res['/reporting/measurement_frequency_months'][0], res['/reporting/lag_days'][0]
    if mf is not None:
        measured = _period_end_dates(time_grid, mf)
        clocks.append(Clock('reporting measurement', 'statement_measurement', mf, tuple(measured)))
        if lag is not None:
            released = _within([d + _dt.timedelta(days=lag) for d in measured], time_grid)
            clocks.append(Clock('reporting release', 'statement_release', None, released))
    # cash sweep (TD28 semantics deferred): measurement and payment dates
    if sweep_active(base):
        sf = res['/cash_sweep/measurement_frequency_months'][0]
        slag = res['/cash_sweep/payment_lag_days'][0]
        if sf is not None:
            measured = _period_end_dates(time_grid, sf)
            clocks.append(Clock('cash sweep measurement', 'sweep_measurement', sf, tuple(measured)))
            if slag is not None:
                paid = _within([d + _dt.timedelta(days=slag) for d in measured], time_grid)
                clocks.append(Clock('cash sweep payment', 'sweep_payment', None, paid))
    g = operating_granularity_months(time_grid.operating)
    if g:
        clocks.append(Clock('operating inputs', 'operating_input', g))
    return clocks, problems


def _legacy_notes(timing, time_grid):
    """Informational: where the annual engine's year-based terms would time a facility
    differently from its dated terms (no automatic reconciliation or migration)."""
    notes, res = [], timing.resolved()
    first_fy = fiscal_year_label(time_grid.closing, time_grid.fiscal_year_end_month)
    for bf in timing._base_terms['facilities']:
        mat = res[f'/facilities/{bf["id"]}/maturity_date'][0]
        if mat is None:
            continue
        fy = fiscal_year_label(parse_date(mat), time_grid.fiscal_year_end_month)
        implied = fy - first_fy + 1
        if implied != bf['maturity_year']:
            notes.append(f'{bf["id"]}: maturity_date {mat} falls in forecast year {implied} '
                         f'(fiscal {fy}); the annual base contract uses maturity_year '
                         f'{bf["maturity_year"]}')
    return notes


def assess_timing(timing, time_grid, acknowledge_partial_illustration=False):
    """Fail-closed gate over a validated ContractTiming and TimeGrid.

    Returns a TimingAssessment with status 'representation_complete' (everything stated
    or explicitly accepted, grid adequate - still NOT executable), or
    'partial_contract_illustration' when problems exist and the caller passed the literal
    True. Otherwise raises TimingRefusal listing every problem.
    """
    if type(acknowledge_partial_illustration) is not bool:
        raise TypeError('acknowledge_partial_illustration must be the boolean True or False, '
                        f'got {acknowledge_partial_illustration!r}')
    timing.verify()
    time_grid.verify()
    res = timing.resolved()
    missing = [p for p, (v, d, k) in res.items() if d == 'missing']
    unsupported = [f'{p} = {v!r}: {UNSUPPORTED_REASON.get(p.rsplit("/", 1)[-1], "unsupported")}'
                   for p, (v, d, k) in res.items() if d == 'unsupported']
    deferred = [p for p, (v, d, k) in res.items() if d == 'deferred_data_only']
    conventions = [f'{p} = {v!r} (accepted analyst convention)'
                   for p, (v, d, k) in res.items() if d == 'accepted_convention']
    problems = [f'{p}: required timing term is missing (state it, or accept an explicit '
                'analyst convention)' for p in missing] + unsupported
    # consistency with the time grid
    for bf in timing._base_terms['facilities']:
        p = f'/facilities/{bf["id"]}'
        fund, mat = res[f'{p}/funding_date'][0], res[f'{p}/maturity_date'][0]
        if fund is not None and parse_date(fund) != time_grid.closing:
            problems.append(f'{p}/funding_date {fund} differs from the closing date '
                            f'{time_grid.closing} (delayed funding is not representable)')
        if fund is not None and mat is not None and not parse_date(fund) < parse_date(mat):
            problems.append(f'{p}: maturity_date must be after funding_date')
    clocks, clock_problems = contract_clocks(timing, time_grid)
    problems += clock_problems
    ok, adequacy = grid_adequacy(time_grid.ledger_period_months, clocks,
                                 time_grid.fiscal_year_end_month)
    problems += [f'grid inadequate: {r}' for r in adequacy]
    basis = dict(timing=timing.combined_fingerprint, base_contract=timing.base_version_fingerprint,
                 base_terms=timing.base_terms_fingerprint, time_grid=time_grid.fingerprint,
                 acknowledge_partial_illustration=acknowledge_partial_illustration)
    if problems and not acknowledge_partial_illustration:
        raise TimingRefusal(problems)
    status = 'partial_contract_illustration' if problems else 'representation_complete'
    return TimingAssessment(status, problems, missing, unsupported, deferred, conventions,
                            adequacy, _legacy_notes(timing, time_grid), basis)


def require_subannual_execution(*_args, **_kwargs):
    """The only entry point that would execute dated debt mechanics. Always refuses."""
    raise SubannualExecutionUnavailable(NOT_EXECUTABLE)


__all__ = ['TIMING_SCHEMA', 'ContractTiming', 'TimingAssessment', 'assess_timing',
           'contract_clocks', 'normalize_timing_document', 'require_subannual_execution',
           'term_catalogue']
