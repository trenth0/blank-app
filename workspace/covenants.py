"""Covenant inputs of the analyst workspace (UI-independent, testable; no financial formulas).

The workspace holds, for Deal A and Deal B, a structured draft of a ``covenant_package_v2``
(observational covenants only) and converts it, after explicit analyst confirmation, into the
exact backend document. Nothing is interpreted here: every field is a closed backend choice,
every blank stays blank (a missing term is never an assumed zero), and the backend's own
validators (``CovenantPackage``, ``calendar``) decide what is executable.

Scope (owner decisions WS-CV1..WS-CV2): confirmed, supported covenant provisions may enter the
observational package; unconfirmed, ambiguous, unsupported or consequence-only provisions stay
information-only. Rights, equity-cure terms and every remedy are RECORDS: no draw restriction,
acceleration, pricing step-up, cure exercise, enforcement or waiver is executed. Covenant terms
never enter the legacy financing contract (`terms.covenants` stays untouched).
"""
import copy
import datetime as _dt
from types import SimpleNamespace

from credit_engine.covenants.monitor import calendar as backend_calendar
from credit_engine.covenants.terms import (CovenantPackage, CovenantPackageRefusal,
                                           migrate_package_v1_to_v2)
from credit_engine.timing.identity import fingerprint

COV_VERSION = 'WS-COVENANTS-1'
SIDES = ('A', 'B')
SOURCES = ('analyst', 'preset', 'synthetic_example', 'document', 'imported')
NOTICE_SOURCES = {
    'explicit_unknown': 'Unknown notice (explicit analyst choice)',
    'analyst_assumption': 'Analyst notice assumption (accepted, labelled)',
    'synthetic_assumption': 'Synthetic notice assumption (synthetic example only)',
    'dated_input': 'Actual dated notice inputs',
}
SYNTHETIC_NOTICE_NOTE = ('Synthetic notice assumption: notice is assumed delivered 2 days after '
                         'the breach. Illustrative only; a real analysis must state its own.')
EXECUTION_STATES = {
    'executed_observationally': 'Executed observationally (current verified report)',
    'partially_executed': 'Partially executed',
    'confirmed_ready': 'Confirmed and ready: not yet executed',
    'financially_refused': 'Financially refused (no path completed)',
    'unsupported': 'Unsupported definition: not executed',
    'stale': 'Stale: the result it came from is no longer current',
    'conflict': 'Conflicting mapping: resolve explicitly',
    'confirmed_unsupported': 'Confirmed but not executed',
    'partial': 'Partially defined: not executed',
    'unconfirmed': 'Unconfirmed',
    'ambiguous': 'Ambiguous',
    'refused': 'Refused',
    'information_only': 'Information-only',
    'consequence_not_executed': 'Consequence not executed',
}
DISCLOSURE = ('Observational covenants: measurement, tests, breach episodes, notice, grace and '
              'cure clocks, contractual event-of-default determination and conditional rights '
              'are OBSERVED on the verified financial paths. Nothing else follows: no '
              'acceleration, draw restriction, pricing step-up, equity-cure exercise, '
              'enforcement, waiver or amendment is executed, and the financial cash flows are '
              'identical with and without covenants.')

METRICS = {
    'gross_leverage': ('Maximum gross leverage', 'maximum', 'x'),
    'net_leverage': ('Maximum net leverage', 'maximum', 'x'),
    'interest_coverage': ('Minimum interest coverage', 'minimum', 'x'),
    'debt_service_coverage': ('Minimum debt-service coverage', 'minimum', 'x'),
    'minimum_ebitda': ('Minimum EBITDA', 'minimum', 'USD m'),
    'minimum_liquidity': ('Minimum liquidity', 'minimum', 'USD m'),
    'defined_ratio': ('Custom-defined ratio', None, 'x'),
    'defined_level': ('Custom-defined level', None, 'USD m'),
}
UNSUPPORTED_DEFINITIONS = {
    'capex / fixed-charge items': 'capex is not a line of the dated ledger',
    'accrued interest items': 'accrued interest is not reconstructible exactly from dated events',
    'EBITDA windows other than 12 months': 'only trailing-12-month EBITDA is measured',
    'analyst EBITDA adjustments / add-backs': 'dated analyst inputs have no input channel',
    'business-day periods': 'calendar days only',
    'incurrence covenants': 'information-only (CD19)',
}


class CovenantInputError(ValueError):
    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('covenant input problem:\n  - ' + '\n  - '.join(self.problems))


# ------------------------------------------------------------------ presets
def _profile(metric):
    if metric == 'gross_leverage':
        return dict(debt_facilities='all', ebitda_window_months=12)
    if metric == 'net_leverage':
        return dict(debt_facilities='all', ebitda_window_months=12, cash_netting_cap=None)
    if metric == 'interest_coverage':
        return dict(interest_basis='cash_paid', interest_facilities='all',
                    include_commitment_fees=False, window_months=12)
    if metric == 'debt_service_coverage':
        return dict(interest_basis='cash_paid', interest_facilities='all',
                    include_commitment_fees=False, window_months=12, principal_basis='paid')
    if metric == 'minimum_ebitda':
        return dict(ebitda_window_months=12)
    if metric == 'minimum_liquidity':
        return dict(include_undrawn='none', revolvers='all', undrawn_permitted_use='restricted',
                    effective_limit='commitment')
    if metric == 'defined_ratio':
        return dict(numerator=[], denominator=[], direction='maximum')
    return dict(value=[], direction='minimum')


PRESETS = {
    'max_gross_leverage': ('Maximum gross leverage', 'gross_leverage', False),
    'max_net_leverage': ('Maximum net leverage', 'net_leverage', False),
    'min_interest_coverage': ('Minimum interest coverage', 'interest_coverage', False),
    'min_debt_service_coverage': ('Minimum debt-service coverage', 'debt_service_coverage',
                                  False),
    'min_ebitda': ('Minimum EBITDA', 'minimum_ebitda', False),
    'min_liquidity': ('Minimum liquidity', 'minimum_liquidity', False),
    'springing_leverage': ('Springing maximum gross leverage', 'gross_leverage', True),
    'custom_ratio': ('Custom-defined ratio', 'defined_ratio', False),
    'custom_level': ('Custom-defined level', 'defined_level', False),
}


def direction_of(cov):
    m = cov['metric']
    d = METRICS[m][1]
    return d or (cov['profile'] or {}).get('direction')


def new_covenant(preset, cid, label=None):
    """An editable starting point (NOT an assumed contractual term). Structure and the common
    timing convention are pre-filled; the threshold, the first measurement date and every
    breach, notice, grace and cure term are left blank for the analyst to state."""
    if preset not in PRESETS:
        raise CovenantInputError([f'unknown preset {preset!r}'])
    name, metric, springing = PRESETS[preset]
    d = direction_of(dict(metric=metric, profile=_profile(metric)))
    cov = dict(id=cid, label=label or name, kind='maintenance', metric=metric,
               profile=_profile(metric), operator=('<=' if d == 'maximum' else '>=') if d
               else None, threshold=dict(schedule=[]), rounding=None, domain={},
               timing=dict(frequency_months=3, test_date=dict(rule='on_delivery'),
                           measurement_basis='end_of_day'),
               breach={}, rights=[], equity_cure=dict(allowed=False))
    if metric == 'defined_ratio':
        cov['domain'] = {}
    if springing:
        cov['activation'] = dict(measure='revolver_utilisation', revolvers='all',
                                 on_deactivation='breach_persists')
    return cov


def synthetic_covenant(cid, preset, **fields):
    """A fully stated synthetic covenant (labelled synthetic example, never a real term)."""
    cov = new_covenant(preset, cid)
    for k, v in fields.items():
        if isinstance(v, dict) and isinstance(cov.get(k), dict):
            cov[k].update(copy.deepcopy(v))
        else:
            cov[k] = copy.deepcopy(v)
    return cov


# ------------------------------------------------------------------ completeness
def _stated(d, key):
    return isinstance(d, dict) and key in d and d[key] is not None


def missing_fields(cov):
    """Readable list of required values the analyst has not stated (never defaulted)."""
    cid = cov.get('id') or '?'
    m = []
    w = f'{cid}'
    if not cov.get('metric'):
        return [f'{w}: metric']
    prof = cov.get('profile') or {}
    fam = cov['metric']
    if fam == 'defined_ratio':
        if not prof.get('numerator'):
            m.append(f'{w}: numerator terms')
        if not prof.get('denominator'):
            m.append(f'{w}: denominator terms')
        for k in ('denominator_zero', 'denominator_negative'):
            if (cov.get('domain') or {}).get(k) is None:
                m.append(f'{w}: domain outcome for {k}')
    elif fam == 'defined_level' and not prof.get('value'):
        m.append(f'{w}: level terms')
    if direction_of(cov) is None:
        m.append(f'{w}: direction (maximum or minimum)')
    if not cov.get('operator'):
        m.append(f'{w}: comparison operator')
    sched = (cov.get('threshold') or {}).get('schedule') or []
    if not sched:
        m.append(f'{w}: threshold schedule (at least one step)')
    for i, s in enumerate(sched):
        if not s.get('from'):
            m.append(f'{w}: threshold step {i + 1} start date')
        if s.get('value') is None:
            m.append(f'{w}: threshold step {i + 1} value')
    t = cov.get('timing') or {}
    for k, label in (('first_measurement_date', 'first measurement date'),
                     ('frequency_months', 'test frequency'), ('test_date', 'test-date rule'),
                     ('measurement_basis', 'measurement-date basis')):
        if not _stated(t, k):
            m.append(f'{w}: {label}')
    b = cov.get('breach') or {}
    for k, label in (('notice_days', 'notice period (state "none" if there is no notice '
                                     'provision)'),
                     ('grace_days', 'grace period (0 only if the contract states none)'),
                     ('cure_days', 'cure period (0 only if the contract states none)')):
        if k not in b:
            m.append(f'{w}: {label}')
    if 'unresolved_is_event_of_default' not in b:
        m.append(f'{w}: whether an unresolved breach is an event of default')
    if 'cured_by_subsequent_compliance' not in b:
        m.append(f'{w}: whether subsequent compliance cures')
    if b.get('cure_days') and not b.get('cure_anchor'):
        m.append(f'{w}: cure clock anchor')
    if b.get('grace_days') and b.get('cure_days') and not b.get('composition'):
        m.append(f'{w}: serial or concurrent grace and cure')
    act = cov.get('activation')
    if act is not None:
        for k in ('measure', 'operator', 'threshold', 'revolvers'):
            if not _stated(act, k):
                m.append(f'{w}: activation {k}')
    return m


def _clean(x):
    if isinstance(x, dict):
        return {k: _clean(v) for k, v in x.items() if v is not None or k in _NULLABLE}
    if isinstance(x, list):
        return [_clean(v) for v in x]
    return x


_NULLABLE = {'notice_days', 'cash_netting_cap', 'max_amount'}


def covenant_document(cov):
    """The backend covenant object for one covenant draft (blank optional values dropped)."""
    out = _clean(copy.deepcopy(cov))
    out['threshold'] = dict(schedule=[dict(s) for s in out['threshold']['schedule']])
    t = out['timing']
    out['timing'] = {k: v for k, v in t.items() if v is not None}
    b = out['breach']
    if not b.get('cure_days'):
        b.pop('cure_anchor', None)
    if not (b.get('grace_days') and b.get('cure_days')):
        b.pop('composition', None)
    if out.get('rounding') is None:
        out.pop('rounding', None)
    if not out.get('domain'):
        out.pop('domain', None)
    if not out.get('rights'):
        out.pop('rights', None)
    if (out.get('equity_cure') or {}).get('allowed') is False:
        out['equity_cure'] = dict(allowed=False)
    if 'activation' in out and out['activation'] is None:
        out.pop('activation')
    return out


# ------------------------------------------------------------------ human-readable formula
def _terms_text(terms):
    parts = []
    for t in terms or []:
        sign = '+' if t.get('sign', 1) > 0 else '−'
        w = f' over {t["window_months"]} months' if t.get('window_months') else ''
        f = t.get('facilities')
        fac = f' [{", ".join(f)}]' if isinstance(f, list) else ''
        parts.append(f'{sign} {t.get("item")}{fac}{w}')
    return ' '.join(parts).lstrip('+ ').strip() or '(no terms)'


def _sel(x, kind='facilities'):
    return f'all {kind}' if x in (None, 'all') else ', '.join(x)


def formula(cov):
    """The formula the backend will EXECUTE, derived from the actual selected profile. A
    metric named like a market ratio is described by what it measures, never by a generic
    definition."""
    m, p = cov['metric'], cov.get('profile') or {}
    op = cov.get('operator') or '?'
    if m in ('gross_leverage', 'net_leverage'):
        net = ''
        if m == 'net_leverage':
            cap = p.get('cash_netting_cap')
            net = (' − cash (uncapped)' if cap is None else f' − cash (netting capped at {cap:g})')
        return (f'funded debt of {_sel(p.get("debt_facilities"))}{net} ÷ trailing-12-month '
                f'EBITDA; passes when ≤ threshold (operator {op})')
    if m in ('interest_coverage', 'debt_service_coverage'):
        basis = 'cash interest paid' if p.get('interest_basis') == 'cash_paid' else \
            'interest due'
        fees = 'including' if p.get('include_commitment_fees') else 'excluding'
        den = f'{basis} on {_sel(p.get("interest_facilities"))} ({fees} commitment fees)'
        if m == 'debt_service_coverage':
            den += f' + scheduled principal {p.get("principal_basis", "?")}'
        return (f'trailing-12-month EBITDA ÷ [{den}] over {p.get("window_months", 12)} months; '
                f'passes when ≥ threshold (operator {op}). Capex, accrued interest and '
                'analyst adjustments are NOT part of this definition.')
    if m == 'minimum_ebitda':
        return f'trailing-12-month EBITDA; passes when ≥ threshold (operator {op})'
    if m == 'minimum_liquidity':
        inc = p.get('include_undrawn')
        use = p.get('undrawn_permitted_use')
        und = ('no undrawn availability counted' if inc == 'none' else
               f'+ eligible undrawn availability of {_sel(p.get("revolvers"), "revolving facilities")} (permitted use: '
               f'{use}; effective limit = contractual commitment)')
        return (f'cash {und}; passes when ≥ threshold (operator {op}). Contractual liquidity '
                'is NOT executable funding capacity: no availability test or borrowing '
                'condition is executed.')
    if m == 'defined_ratio':
        return (f'({_terms_text(p.get("numerator"))}) ÷ ({_terms_text(p.get("denominator"))}); '
                f'{p.get("direction", "?")} test (operator {op})')
    return f'{_terms_text(p.get("value"))}; {p.get("direction", "?")} test (operator {op})'


def activation_text(cov):
    a = cov.get('activation')
    if not a:
        return 'always tested (not springing)'
    meas = ('revolver utilisation (drawn ÷ commitment)' if a.get('measure') ==
            'revolver_utilisation' else 'revolver drawn amount')
    unit = '' if a.get('measure') == 'revolver_utilisation' else ' USD m'
    return (f'tested only when {meas} of {_sel(a.get("revolvers"), "revolving facilities")} {a.get("operator", "?")} '
            f'{a.get("threshold", "?")}{unit}; zero commitment: '
            f'{a.get("zero_commitment") or "not stated (activation undetermined)"}; on '
            f'deactivation: {a.get("on_deactivation", "breach_persists").replace("_", " ")}. '
            'An inactive covenant is NOT compliant.')


# ------------------------------------------------------------------ backend views
def contract_view(deal, fingerprint_text='unbound'):
    """Facility list of a deal in the shape the backend package validator reads (used only to
    validate before the dated contract exists; the real binding uses the dated contract)."""
    facs = [SimpleNamespace(id=f['id'], type=f['type']) for f in deal.get('facilities', [])
            if f.get('id') and f.get('type')]
    return SimpleNamespace(structure=lambda: SimpleNamespace(facilities=facs),
                           fingerprint=fingerprint_text)


def resolved_calendar(cov, lag_days, closing_date, horizon_end):
    """The contractual test calendar (measurement date M, release date R, test date T) using
    the BACKEND calendar rules. Returns (rows, refusal reason)."""
    if lag_days is None:
        return None, 'the statement release lag is not stated on the financing step'
    try:
        c = covenant_document(cov)
        import types
        from credit_engine.covenants.terms import _V, _timing
        v = _V()
        t = _timing(v, f'covenant {cov.get("id")}', c['timing'])
        if v.p or t is None:
            return None, '; '.join(v.p) or 'timing not valid'
        ms = types.SimpleNamespace(binding=dict(lag_days=int(lag_days), horizon_end=horizon_end))
        rows, why = backend_calendar(dict(timing=t), ms)
    except (KeyError, TypeError, ValueError) as e:
        return None, f'calendar cannot be resolved yet: {e}'
    if rows is None:
        return None, why
    return [dict(seq=r['seq'], measurement_date=r['M'].isoformat(),
                 release_date=r['R'].isoformat(), test_date=r['T'].isoformat())
            for r in rows], None


# ------------------------------------------------------------------ the covenant workspace
def _empty_package(label):
    return dict(label=label, covenants=[], conventions=dict(measurement_basis={}),
                convention_meta={}, notice={}, notice_meta={}, info_only=[], meta={},
                confirmation=None, source='none')


class CovenantWorkspace:
    """Covenant drafts of Deal A and Deal B (and their confirmations)."""

    def __init__(self):
        self.packages = {s: _empty_package(f'Package {s}') for s in SIDES}
        self.example = None            # None | 'covenant_comparison'
        self.revision = 0

    # ----------------------------------------------------------- generic helpers
    def package(self, side):
        return self.packages[side]

    def touch(self):
        self.revision += 1

    def covenant(self, side, cid):
        for c in self.packages[side]['covenants']:
            if c['id'] == cid:
                return c
        raise CovenantInputError([f'package {side} has no covenant {cid!r}'])

    def ids(self, side):
        return [c['id'] for c in self.packages[side]['covenants']]

    def next_id(self, side, stem='COV'):
        used, n = set(self.ids(side)), 1
        while f'{stem}{n}' in used:
            n += 1
        return f'{stem}{n}'

    # ----------------------------------------------------------- editing
    def add_covenant(self, side, preset, cid=None, label=None):
        cid = (cid or self.next_id(side, 'COV')).strip()
        if cid in self.ids(side):
            raise CovenantInputError([f'covenant id {cid!r} already exists in package {side}'])
        cov = new_covenant(preset, cid, label)
        p = self.packages[side]
        p['covenants'].append(cov)
        p['meta'][cid] = dict(source='preset', preset=preset,
                              note='editable starting point; not an assumed contractual term')
        self.touch()
        return cov

    def set_covenant(self, side, cid, new):
        """Replace one covenant draft (the id may change; its notice/convention records follow)."""
        p = self.packages[side]
        old = self.covenant(side, cid)
        nid = new.get('id') or cid
        if nid != cid and nid in self.ids(side):
            raise CovenantInputError([f'covenant id {nid!r} already exists in package {side}'])
        i = p['covenants'].index(old)
        p['covenants'][i] = copy.deepcopy(new)
        if nid != cid:
            for k in ('meta', 'notice', 'notice_meta', 'convention_meta'):
                if cid in p[k]:
                    p[k][nid] = p[k].pop(cid)
            mb = p['conventions']['measurement_basis']
            if cid in mb:
                mb[nid] = mb.pop(cid)
        p['meta'].setdefault(nid, dict(source='analyst'))['edited'] = True
        self.touch()

    def duplicate_covenant(self, side, cid):
        src = self.covenant(side, cid)
        new = copy.deepcopy(src)
        new['id'] = self.next_id(side, cid.rstrip('0123456789') or 'COV')
        new['label'] = (src.get('label') or cid) + ' (copy)'
        p = self.packages[side]
        p['covenants'].append(new)
        p['meta'][new['id']] = dict(source='analyst', duplicated_from=cid)
        if cid in p['notice']:
            p['notice'][new['id']] = copy.deepcopy(p['notice'][cid])
            p['notice_meta'][new['id']] = copy.deepcopy(p['notice_meta'].get(cid, {}))
        self.touch()
        return new

    def remove_covenant(self, side, cid):
        p = self.packages[side]
        p['covenants'].remove(self.covenant(side, cid))
        for k in ('meta', 'notice', 'notice_meta', 'convention_meta'):
            p[k].pop(cid, None)
        p['conventions']['measurement_basis'].pop(cid, None)
        self.touch()

    def retain_information_only(self, side, cid, reason):
        """Move a covenant the backend cannot execute into the information-only list (it is
        never executed and never silently dropped)."""
        p = self.packages[side]
        cov = self.covenant(side, cid)
        p['info_only'].append(dict(id=cid, label=cov.get('label'), metric=cov.get('metric'),
                                   reason=reason, draft=copy.deepcopy(cov)))
        self.remove_covenant(side, cid)

    def set_notice(self, side, cid, rule, days=None, source=None):
        """Notice input of one covenant: 'unknown' (explicit), 'assumed' (days within the notice
        window, accepted) or 'dated' via set_dated_notice. A blank is never defaulted."""
        p = self.packages[side]
        self.covenant(side, cid)
        if rule == 'unknown':
            p['notice'][cid] = dict(rule='unknown')
            src = 'explicit_unknown'
        elif rule == 'assumed':
            if type(days) is not int or days < 0:
                raise CovenantInputError(['assumed notice days must be a whole number >= 0'])
            p['notice'][cid] = dict(rule='assumed', days=days, accepted=True)
            src = source or 'analyst_assumption'
        else:
            raise CovenantInputError([f'unsupported notice rule {rule!r}'])
        if src not in NOTICE_SOURCES:
            raise CovenantInputError([f'unknown notice source {src!r}'])
        p['notice_meta'][cid] = dict(source=src, label=NOTICE_SOURCES[src])
        self.touch()

    def set_dated_notice(self, side, cid, deliveries):
        """Actual dated notice inputs: {breach date: delivery date | 'none'}."""
        p = self.packages[side]
        self.covenant(side, cid)
        for k, v in deliveries.items():
            _dt.date.fromisoformat(k)
            if v != 'none':
                _dt.date.fromisoformat(v)
        p['notice'][cid] = dict(rule='dated', deliveries=dict(deliveries))
        p['notice_meta'][cid] = dict(source='dated_input', label=NOTICE_SOURCES['dated_input'])
        self.touch()

    def clear_notice(self, side, cid):
        p = self.packages[side]
        p['notice'].pop(cid, None)
        p['notice_meta'].pop(cid, None)
        self.touch()

    def accept_convention(self, side, cid, basis, who=None):
        """Accepted analyst convention for a contract-silent measurement basis."""
        if basis not in ('end_of_day', 'start_of_day'):
            raise CovenantInputError([f'convention must be end_of_day or start_of_day, got '
                                      f'{basis!r}'])
        p = self.packages[side]
        self.covenant(side, cid)
        p['conventions']['measurement_basis'][cid] = basis
        p['convention_meta'][cid] = dict(by=(who or '').strip() or None,
                                         note='accepted analyst convention (contract silent)')
        self.touch()

    def clear_convention(self, side, cid):
        p = self.packages[side]
        p['conventions']['measurement_basis'].pop(cid, None)
        p['convention_meta'].pop(cid, None)
        self.touch()

    def copy_a_to_b(self):
        """Copy Package A to Package B as an editable copy. Source provenance of Package B's
        own document mapping is never transplanted; confirmations are not copied."""
        a = copy.deepcopy(self.packages['A'])
        a['label'] = 'Package B'
        a['confirmation'] = None
        a['source'] = 'copied from Package A'
        for cid in a['meta']:
            a['meta'][cid] = dict(source='analyst', copied_from='A')
        self.packages['B'] = a
        self.touch()

    def clear(self, side):
        self.packages[side] = _empty_package(f'Package {side}')
        self.touch()

    # ----------------------------------------------------------- documents (analysis inputs)
    def digest(self, side):
        """Identity of the package content the analyst confirms (covenants, conventions,
        notice inputs and their labelled sources, information-only list)."""
        p = self.packages[side]
        d = dict(side=side, covenants=p['covenants'], conventions=p['conventions'],
                 notice=p['notice'], notice_meta=p['notice_meta'],
                 info_only=p['info_only'])
        prov = {cid: m['provenance'] for cid, m in sorted(p['meta'].items())
                if m.get('provenance')}
        if prov:                                  # a changed source citation is a changed package
            d['provenance'] = prov
        return fingerprint(d)

    def confirm(self, side, who):
        if not isinstance(who, str) or not who.strip():
            raise CovenantInputError(['an analyst name is required to confirm a covenant '
                                      'package'])
        if not self.packages[side]['covenants']:
            raise CovenantInputError([f'package {side} has no covenants to confirm'])
        self.packages[side]['confirmation'] = dict(by=who.strip(), digest=self.digest(side))

    def withdraw(self, side):
        self.packages[side]['confirmation'] = None
        self.touch()

    def is_confirmed(self, side):
        c = self.packages[side]['confirmation']
        return bool(c) and c['digest'] == self.digest(side)

    def has_covenants(self, side):
        return bool(self.packages[side]['covenants'])

    def inputs(self, side):
        """Notice inputs in the backend form (only covenants that exist in the package)."""
        p = self.packages[side]
        return {cid: copy.deepcopy(p['notice'][cid]) for cid in self.ids(side)
                if cid in p['notice']}

    def document(self, side):
        """The exact covenant_package_v2 document (blank optional values dropped)."""
        p = self.packages[side]
        doc = dict(schema='covenant_package_v2',
                   covenants=[covenant_document(c) for c in p['covenants']])
        mb = {cid: b for cid, b in p['conventions']['measurement_basis'].items()
              if cid in self.ids(side)}
        if mb:
            doc['conventions'] = dict(measurement_basis=mb)
        return doc

    # ----------------------------------------------------------- import / export
    def import_package(self, side, document, who='import'):
        """Replace one package by a supported structured covenant_package_v2 (a v1 package is
        migrated explicitly). The result is UNCONFIRMED and notice inputs are NOT imported."""
        if not isinstance(document, dict):
            raise CovenantInputError(['a covenant package must be a JSON object'])
        if document.get('schema') == 'covenant_package_v1':
            document = migrate_package_v1_to_v2(document)
        if document.get('schema') != 'covenant_package_v2':
            raise CovenantInputError(['only covenant_package_v2 (or v1, migrated) is supported'])
        covs = document.get('covenants')
        if not isinstance(covs, list) or not covs:
            raise CovenantInputError(['the package has no covenants'])
        p = _empty_package(f'Package {side}')
        for c in covs:
            if not isinstance(c, dict) or not c.get('id'):
                raise CovenantInputError(['every covenant needs an id'])
            d = copy.deepcopy(c)
            d.setdefault('label', d['id'])
            d.setdefault('rights', [])
            d.setdefault('equity_cure', dict(allowed=False))
            d.setdefault('domain', {})
            d.setdefault('rounding', None)
            p['covenants'].append(d)
            p['meta'][d['id']] = dict(source='imported')
        mb = ((document.get('conventions') or {}).get('measurement_basis') or {})
        p['conventions'] = dict(measurement_basis=dict(mb))
        p['source'] = 'imported structured package'
        self.packages[side] = p
        self.touch()

    def export_package(self, side):
        """The confirmed package document and its identity (refused unless confirmed)."""
        if not self.is_confirmed(side):
            raise CovenantInputError([f'package {side} is not confirmed (or changed after '
                                      'confirmation): confirm it before export'])
        return dict(document=self.document(side), inputs=self.inputs(side),
                    notice_sources={k: v['source'] for k, v in
                                    self.packages[side]['notice_meta'].items()},
                    digest=self.digest(side), confirmed_by=self.packages[side]['confirmation'][
                        'by'], disclosure=DISCLOSURE)

    # ----------------------------------------------------------- state (save / snapshot)
    def state(self):
        return copy.deepcopy(dict(packages=self.packages, example=self.example))

    def restore(self, state):
        self.packages = copy.deepcopy(state['packages'])
        self.example = state.get('example')
        self.touch()


# ------------------------------------------------------------------ validation and readiness
def _group_problems(problems, ids):
    out = {i: [] for i in ids}
    rest = []
    for p in problems:
        for i in ids:
            if p.startswith(f'covenant {i}') or f'covenant {i} ' in p:
                out[i].append(p)
                break
        else:
            rest.append(p)
    return out, rest


def check(cw, side, deal, contract=None, input_mode='manual'):
    """Validation and readiness of one package.

    Returns dict(state, confirmed, missing, problems, by_covenant, notice, conventions, ...).
    State: empty | missing | refused | validated | confirmed | partial | ready."""
    p = cw.package(side)
    ids = cw.ids(side)
    out = dict(side=side, n=len(ids), confirmed=cw.is_confirmed(side), missing=[], problems=[],
               by_covenant={}, notice_issues=[], convention_issues=[], not_executed=[],
               information_only=[dict(id=x['id'], reason=x['reason']) for x in p['info_only']],
               state='empty', package=None, binding='unbound')
    if not ids:
        return out
    for c in p['covenants']:
        out['missing'] += missing_fields(c)
    # notice inputs: an explicit choice (unknown is valid) for every covenant with a notice period
    for c in p['covenants']:
        nd = (c.get('breach') or {}).get('notice_days')
        spec = p['notice'].get(c['id'])
        meta = p['notice_meta'].get(c['id'], {})
        if type(nd) is int:
            if spec is None:
                out['notice_issues'].append(
                    f'{c["id"]}: state the notice input explicitly (an unknown notice is a '
                    'valid choice; it is never assumed timely)')
            elif spec.get('rule') == 'assumed' and spec['days'] > nd:
                out['notice_issues'].append(f'{c["id"]}: assumed notice day {spec["days"]} is '
                                            f'outside the {nd}-day notice window')
        if meta.get('source') == 'synthetic_assumption' and input_mode != 'synthetic_example':
            out['notice_issues'].append(f'{c["id"]}: a synthetic notice assumption cannot be '
                                        'used outside the synthetic example')
        if spec is not None and type(nd) is not int:
            out['notice_issues'].append(f'{c["id"]}: a notice input is given but the covenant '
                                        'has no notice period')
    for c in p['covenants']:
        if (c.get('timing') or {}).get('measurement_basis') == 'contract_silent' and \
                c['id'] not in p['conventions']['measurement_basis']:
            out['not_executed'].append(dict(id=c['id'], reason='contract-silent measurement '
                                            'basis without an accepted convention'))
    if out['missing'] or out['notice_issues']:
        out['state'] = 'missing'
        return out
    view = contract if contract is not None else contract_view(deal)
    try:
        pkg = CovenantPackage(cw.document(side), view)
    except CovenantPackageRefusal as e:
        out['problems'] = list(e.problems)
        out['by_covenant'], rest = _group_problems(e.problems, ids)
        out['package_problems'] = rest
        out['state'] = 'refused'
        return out
    out['package'] = pkg
    out['binding'] = 'bound to the dated contract' if contract is not None else 'unbound'
    if not out['confirmed']:
        out['state'] = 'validated'
    elif contract is None:
        out['state'] = 'confirmed'
    elif out['not_executed'] or out['information_only']:
        out['state'] = 'partial'
    else:
        out['state'] = 'ready'
    return out


STATE_TEXT = {
    'empty': 'No covenants (financial analysis only)',
    'missing': 'Missing required information',
    'refused': 'Refused by the backend validator',
    'validated': 'Validated, awaiting confirmation',
    'confirmed': 'Confirmed (financing not yet prepared)',
    'partial': 'Confirmed; partially supported',
    'ready': 'Ready to execute',
}


# ------------------------------------------------------------------ difference and mode
def _flat(x, prefix=''):
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            out.update(_flat(v, f'{prefix}{k}.' if prefix else f'{k}.'))
        return out
    if isinstance(x, list):
        out = {}
        for i, v in enumerate(x):
            out.update(_flat(v, f'{prefix}{i}.'))
        return out if x else {prefix.rstrip('.'): []}
    return {prefix.rstrip('.'): x}


def difference(cw):
    """Readable difference between Package A and Package B (executable content)."""
    da, db = cw.document('A')['covenants'], cw.document('B')['covenants']
    ma, mb = {c['id']: c for c in da}, {c['id']: c for c in db}
    rows = []
    for cid in sorted(set(ma) | set(mb)):
        if cid not in mb:
            rows.append(dict(covenant=cid, field='(covenant)', a='present', b='absent'))
        elif cid not in ma:
            rows.append(dict(covenant=cid, field='(covenant)', a='absent', b='present'))
        else:
            fa, fb = _flat(ma[cid]), _flat(mb[cid])
            for k in sorted(set(fa) | set(fb)):
                if fa.get(k, '(absent)') != fb.get(k, '(absent)'):
                    rows.append(dict(covenant=cid, field=k, a=fa.get(k, '(absent)'),
                                     b=fb.get(k, '(absent)')))
    na, nb = cw.inputs('A'), cw.inputs('B')
    for cid in sorted(set(na) | set(nb)):
        if na.get(cid) != nb.get(cid):
            rows.append(dict(covenant=cid, field='notice input', a=na.get(cid, '(none)'),
                             b=nb.get(cid, '(none)')))
    ca = cw.package('A')['conventions']['measurement_basis']
    cb = cw.package('B')['conventions']['measurement_basis']
    for cid in sorted(set(ca) | set(cb)):
        if ca.get(cid) != cb.get(cid):
            rows.append(dict(covenant=cid, field='accepted measurement convention',
                             a=ca.get(cid, '(none)'), b=cb.get(cid, '(none)')))
    return rows


def comparison_mode(cw, prepared):
    """Which analysis mode the deals qualify for (WS-CV3). Identical financing economics means
    the SAME dated contract (identical contract fingerprint), so the outcome sets coincide."""
    has_a, has_b = cw.has_covenants('A'), cw.has_covenants('B')
    if prepared is None or prepared.dc_a is None or prepared.dc_b is None:
        return dict(mode='unavailable', same_financing=None, covenants_differ=None,
                    isolated_covenant_comparison=False,
                    explanation='Financing is not ready, so the comparison mode is unknown.')
    same = prepared.dc_a.fingerprint == prepared.dc_b.fingerprint
    differ = bool(difference(cw))
    if not (has_a or has_b):
        return dict(mode='financing_comparison', same_financing=same, covenants_differ=False,
                    isolated_covenant_comparison=False,
                    explanation='No covenant package is defined: the financial comparison '
                                'applies.')
    if same and (has_a and has_b):
        return dict(mode='covenant_comparison', same_financing=True, covenants_differ=differ,
                    isolated_covenant_comparison=True,
                    explanation='Deal A and Deal B have identical financing economics (the same '
                                'dated contract), so their financial outcomes are identical and '
                                'the covenant packages qualify for the paired covenant '
                                'comparison.' + ('' if differ else ' The packages are identical.'))
    if not same:
        both = differ
        return dict(mode='financing_comparison', same_financing=False, covenants_differ=differ,
                    isolated_covenant_comparison=False,
                    explanation=('The financing structures differ, so the financial comparison '
                                 'and standalone covenant reports are shown. ' +
                                 ('Because the covenant terms also differ, an isolated covenant '
                                  'comparison or attribution is unavailable: no combined '
                                  'financial-and-covenant attribution exists.' if both else
                                  'Isolated covenant attribution needs identical financing '
                                  'economics.')))
    return dict(mode='covenant_comparison_incomplete', same_financing=True, covenants_differ=differ,
                isolated_covenant_comparison=False,
                explanation='Identical financing, but only one side has a covenant package: '
                            'a standalone report is available; a paired comparison needs both.')


# ------------------------------------------------------------------ execution coverage
def execution_coverage(cw, side, report=None, stale=False):
    """Clause-level coverage of one package (WS-CV-R03).

    'Executed' is stated ONLY from a current verified covenant report (``report``): confirmation
    and readiness alone give 'confirmed_ready'. ``stale=True`` marks a report whose result is
    no longer current: its rows are 'stale', never 'executed'. Without a report nothing has
    been executed. Unconfirmed packages are never shown as executing."""
    p = cw.package(side)
    rows = []
    confirmed = cw.is_confirmed(side)
    for c in p['covenants']:
        cid = c['id']
        if not confirmed:
            stat, detail = 'unconfirmed', 'the package is not confirmed: nothing is executed'
        elif report is None:
            stat, detail = 'confirmed_ready', ('confirmed; it is observed when the analysis '
                                               'runs')
        elif stale:
            stat, detail = 'stale', 'the result that executed it is no longer current'
        else:
            e = (report.get('covenants') or {}).get(cid)
            if not e:
                stat, detail = 'confirmed_ready', 'not part of the current verified report'
            else:
                sc = e['scope']
                lab = sc['label']
                pop = sc.get('population') or {}
                why = '; '.join(sc.get('reasons') or []) or e.get('note') or ''
                stat = dict(executed='executed_observationally',
                            partially_executed='partially_executed',
                            refused_by_monitor='refused',
                            financially_refused='financially_refused',
                            not_executed='unsupported').get(lab, 'refused')
                detail = {'executed_observationally': 'tested and observed on every verified '
                                                      'financial path',
                          'partially_executed': f'observed on {pop.get("executed")} of '
                                                f'{pop.get("N")} paths; the rest are not '
                                                f'executed or refused ({why})',
                          }.get(stat, why or lab)
        rows.append(dict(side=side, covenant=cid, clause='covenant test and breach episodes',
                         status=stat, detail=detail))
        b = c.get('breach') or {}
        if b.get('notice_days') is not None or b.get('grace_days') or b.get('cure_days'):
            rows.append(dict(side=side, covenant=cid,
                             clause='notice, grace and cure clocks', status=stat,
                             detail='clocks and the contractual event-of-default determination '
                                    'are observed' if stat == 'executed_observationally' else
                                    detail))
        for r in c.get('rights') or []:
            rows.append(dict(side=side, covenant=cid, clause=f'right {r.get("id")} '
                             f'({r.get("trigger")})', status='consequence_not_executed',
                             detail='eligibility is recorded; the right is never exercised and '
                                    'no remedy is executed'))
        if (c.get('equity_cure') or {}).get('allowed'):
            rows.append(dict(side=side, covenant=cid, clause='equity cure terms',
                             status='consequence_not_executed',
                             detail='cure terms are records; no equity cure is exercised and no '
                                    'cash changes'))
    for x in p['info_only']:
        rows.append(dict(side=side, covenant=x['id'], clause='provision retained information-'
                         'only', status='information_only', detail=x['reason']))
    return rows


# ------------------------------------------------------------------ synthetic examples
def synthetic_package(variant):
    """Package drafts of the synthetic Covenant Comparison example (labelled synthetic).
    A is the baseline; B is the tighter, shorter-cure negotiated alternative."""
    a = variant == 'A'
    lev, op, util = (12.0, '>', 0.35) if a else (11.0, '>=', 0.25)
    icr, liq = (0.80, 10.0) if a else (0.90, 8.0)
    notice, cure = (5, 30) if a else (3, 15)
    use = 'unrestricted' if a else 'restricted'
    breach = dict(notice_days=notice, grace_days=0, cure_days=cure, cure_anchor='notice',
                  unresolved_is_event_of_default=True, cured_by_subsequent_compliance=False,
                  late_notice_rule='silent', missing_notice_rule='silent')
    timing = dict(first_measurement_date='2027-03-31', frequency_months=3,
                  test_date=dict(rule='on_delivery'), measurement_basis='end_of_day')
    rights = [dict(id='draw_stop', trigger='on_failed_test', termination='on_episode_cure',
                   preconditions='unmodelled'),
              dict(id='acceleration', trigger='on_eod_determination', termination='none',
                   preconditions='unmodelled')]
    th = lambda v: dict(schedule=[dict(**{'from': '2027-01-01'}, value=v)])      # noqa: E731
    spr = synthetic_covenant('SPR', 'springing_leverage', label='Springing maximum gross '
                             'leverage', operator='<=', threshold=th(lev), timing=timing,
                             breach=breach, rights=rights,
                             equity_cure=dict(allowed=True, max_uses_total=4, max_consecutive=2,
                                              max_amount=5.0, mechanic='ebitda_deemed'),
                             activation=dict(measure='revolver_utilisation', operator=op,
                                             threshold=util, revolvers='all',
                                             on_deactivation='breach_persists'))
    icr_c = synthetic_covenant('ICR', 'min_interest_coverage', label='Minimum interest '
                               'coverage', threshold=th(icr), timing=timing, breach=breach,
                               rights=rights)
    liq_c = synthetic_covenant('LIQ', 'min_liquidity', label='Minimum liquidity',
                               profile=dict(include_undrawn='eligible_available',
                                            undrawn_permitted_use=use),
                               threshold=th(liq), timing=timing, breach=breach, rights=rights)
    return [spr, icr_c, liq_c]


def load_synthetic_covenants(cw):
    """Fill both packages with the synthetic Covenant Comparison covenants (labelled)."""
    for side in SIDES:
        p = _empty_package(f'Package {side}')
        p['covenants'] = synthetic_package(side)
        p['source'] = 'synthetic_example'
        p['meta'] = {c['id']: dict(source='synthetic_example') for c in p['covenants']}
        for c in p['covenants']:
            p['notice'][c['id']] = dict(rule='assumed', days=2, accepted=True)
            p['notice_meta'][c['id']] = dict(source='synthetic_assumption',
                                             label=NOTICE_SOURCES['synthetic_assumption'],
                                             note=SYNTHETIC_NOTICE_NOTE)
        cw.packages[side] = p
    cw.example = 'covenant_comparison'
    cw.touch()


__all__ = ['COV_VERSION', 'CovenantInputError', 'CovenantWorkspace', 'DISCLOSURE',
           'EXECUTION_STATES', 'METRICS', 'NOTICE_SOURCES', 'PRESETS', 'STATE_TEXT',
           'activation_text', 'check', 'comparison_mode', 'contract_view', 'covenant_document',
           'difference', 'execution_coverage', 'formula', 'load_synthetic_covenants',
           'missing_fields', 'new_covenant', 'resolved_calendar', 'synthetic_covenant']
