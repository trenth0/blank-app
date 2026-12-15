"""CV0 - executable covenant package (`covenant_package_v1`), definition profiles and refusal
gate. Declarative only: closed registries, no expressions or code are ever evaluated.

Not executed in the observational core (refused with a reason): springing activation and
liquidity (CV5), capex/fixed-charge coverage, accrued-interest items, dated analyst inputs,
EBITDA windows other than 12 months, incurrence covenants (CD19), early warnings (CD21),
consequences (CV9/CV10, V0.8), cure exercise (CV6), business-day periods."""
import datetime as _dt
import re
from collections.abc import Mapping
from types import MappingProxyType

from credit_engine.timing.identity import fingerprint

SCHEMA = 'covenant_package_v1'
SCHEMA_V2 = 'covenant_package_v2'
SCHEMAS = (SCHEMA, SCHEMA_V2)
ID = re.compile(r'^[A-Za-z][A-Za-z0-9_\-]{0,39}$')

LEVERAGE = ('gross_leverage', 'net_leverage')
COVERAGE = ('interest_coverage', 'debt_service_coverage')
LEVELS = ('minimum_ebitda', 'minimum_liquidity')
DEFINED = ('defined_ratio', 'defined_level')
METRICS = LEVERAGE + COVERAGE + LEVELS + DEFINED
V2_METRICS = ('minimum_liquidity',)
REFUSED_METRICS = {
    'minimum_cash': 'use minimum_liquidity with include_undrawn "none" (covenant_package_v2)',
    'fixed_charge_coverage': 'capex is not a line of the dated ledger; fixed-charge coverage '
                             'cannot be measured exactly',
}
MAX_OPS, MIN_OPS = ('<=', '<'), ('>=', '>')
ROUNDING_METHODS = ('half_up', 'half_even', 'truncate')
OUTCOMES = ('fail', 'pass', 'not_applicable')
DOMAIN_CLASSES = {
    'leverage': ('nonpositive_ebitda_positive_debt', 'nonpositive_ebitda_nonpositive_debt',
                 'nonpositive_numerator'),
    'coverage': ('no_obligation', 'zero_paid_with_amounts_due', 'nonpositive_numerator'),
    'defined_ratio': ('denominator_zero', 'denominator_negative'),
}

FLOW_ITEMS = ('ebitda', 'interest_paid', 'interest_due', 'commitment_fee_paid',
              'commitment_fee_due', 'scheduled_principal_due', 'scheduled_principal_paid',
              'maturity_principal_due', 'maturity_principal_paid', 'taxes_paid')
STOCK_ITEMS = ('funded_debt', 'cash')
FACILITY_ITEMS = ('interest_paid', 'interest_due', 'commitment_fee_paid', 'commitment_fee_due',
                  'scheduled_principal_due', 'scheduled_principal_paid',
                  'maturity_principal_due', 'maturity_principal_paid', 'funded_debt')
REFUSED_ITEMS = {
    'capex': 'capex is not a line of the dated ledger',
    'interest_accrued': 'accrued interest is not reconstructible exactly from dated events',
    'interest_accrued_unpaid': 'accrued unpaid interest is not reconstructible exactly',
    'revolver_commitment': 'revolver availability items are CV5',
    'revolver_drawn': 'revolver availability items are CV5',
    'revolver_effective_limit': 'revolver availability items are CV5',
    'cure_ebitda': 'cure exercise is CV6 (cash-changing mode)',
    'dated_analyst_input': 'dated analyst inputs have no input channel in the core',
}
WINDOWS = (3, 6, 9, 12)
TRIGGERS = ('on_failed_test', 'on_grace_expiry', 'on_eod_determination')
TERMINATIONS = ('on_episode_cure', 'none')
CLOCK_RULES = ('clock_from_deadline', 'silent')
SAME_DAY = ('test_before_determination', 'determination_before_test')
REFUSED_COVENANT_KEYS = {
    'activation_condition': 'legacy key: springing covenants use the "activation" block of '
                            'covenant_package_v2',
    'consequences': 'consequences are CV9/CV10 or V0.8 (observational core executes none)',
    'early_warning': 'early-warning overlays are deferred (CD21)',
    'negotiated_remedies': 'negotiated remedies, waivers and amendments are V0.8',
    'cure_exercise': 'cure exercise is CV6 (cash-changing mode)',
}

COVENANT_KEYS = {'id', 'kind', 'metric', 'profile', 'operator', 'threshold', 'timing', 'breach'}
COVENANT_OPTIONAL = {'label', 'rounding', 'domain', 'rights', 'equity_cure', 'activation'}


class CovenantPackageRefusal(ValueError):
    """The package contains a construct the observational core cannot execute exactly."""

    def __init__(self, problems):
        self.problems = list(problems)
        super().__init__('; '.join(self.problems))


class _V:
    def __init__(self):
        self.p = []

    def keys(self, where, d, required, optional=()):
        if not isinstance(d, dict):
            self.p.append(f'{where} must be an object')
            return False
        for k in sorted(set(required) - set(d)):
            self.p.append(f'{where}: missing "{k}"')
        for k in sorted(set(d) - set(required) - set(optional)):
            self.p.append(f'{where}: unknown key "{k}"')
        return set(required) <= set(d)

    def choice(self, where, x, allowed):
        if x not in allowed:
            self.p.append(f'{where} must be one of {list(allowed)}, got {x!r}')
            return None
        return x

    def integer(self, where, x, lo, hi):
        if type(x) is not int or not lo <= x <= hi:
            self.p.append(f'{where} must be an integer in [{lo}, {hi}], got {x!r}')
            return None
        return x

    def number(self, where, x, positive=False, nonneg=False):
        if type(x) not in (int, float) or isinstance(x, bool) or x != x or x in (
                float('inf'), float('-inf')):
            self.p.append(f'{where} must be a finite number, got {x!r}')
            return None
        if positive and not x > 0:
            self.p.append(f'{where} must be > 0, got {x!r}')
            return None
        if nonneg and x < 0:
            self.p.append(f'{where} must be >= 0, got {x!r}')
            return None
        return float(x)

    def boolean(self, where, x):
        if type(x) is not bool:
            self.p.append(f'{where} must be true or false, got {x!r}')
            return None
        return x

    def date(self, where, x):
        try:
            return _dt.date.fromisoformat(x)
        except (TypeError, ValueError):
            self.p.append(f'{where} must be an ISO date, got {x!r}')
            return None


def family(metric, profile=None):
    if metric in LEVERAGE:
        return 'leverage'
    if metric in COVERAGE:
        return 'coverage'
    if metric in LEVELS or metric == 'defined_level':
        return 'level'
    return 'defined_ratio'


def direction(cov):
    m = cov['metric']
    if m in LEVERAGE:
        return 'maximum'
    if m in COVERAGE or m in LEVELS:
        return 'minimum'
    return cov['profile']['direction']


# ------------------------------------------------------------------ profiles
def _facilities(v, where, x, known):
    if x == 'all':
        return 'all'
    if not isinstance(x, list) or not x or any(not isinstance(f, str) for f in x):
        v.p.append(f'{where} must be "all" or a non-empty list of facility ids')
        return None
    for f in x:
        if f not in known:
            v.p.append(f'{where}: unknown facility {f!r}')
    if len(set(x)) != len(x):
        v.p.append(f'{where}: duplicate facility ids')
    return sorted(x)


def _term(v, where, t, known, allow_cap=True):
    if not v.keys(where, t, {'item', 'sign'}, {'facilities', 'window_months', 'cap'}):
        return None
    item = t['item']
    if item in REFUSED_ITEMS:
        v.p.append(f'{where}: item {item!r} refused ({REFUSED_ITEMS[item]})')
        return None
    item = v.choice(f'{where} item', item, FLOW_ITEMS + STOCK_ITEMS)
    sign = t['sign']
    if sign not in (1, -1) or type(sign) is not int:
        v.p.append(f'{where} sign must be 1 or -1')
    out = dict(item=item, sign=sign)
    if item in FACILITY_ITEMS:
        out['facilities'] = _facilities(v, f'{where} facilities', t.get('facilities', 'all'), known)
    elif 'facilities' in t:
        v.p.append(f'{where}: item {item!r} has no facility scope')
    if item in FLOW_ITEMS:
        w = t.get('window_months', 12)
        if item == 'ebitda' and w != 12:
            v.p.append(f'{where}: EBITDA windows other than 12 months are not supported')
        out['window_months'] = v.choice(f'{where} window_months', w, WINDOWS)
    elif 'window_months' in t:
        v.p.append(f'{where}: stock item {item!r} has no window')
    if 'cap' in t:
        if not allow_cap:
            v.p.append(f'{where}: a cap base may not itself contain caps (no recursion)')
        else:
            c = t['cap']
            if isinstance(c, dict) and set(c) == {'amount'}:
                out['cap'] = dict(amount=v.number(f'{where} cap amount', c['amount'], nonneg=True))
            elif isinstance(c, dict) and set(c) == {'percent', 'of'}:
                pct = v.number(f'{where} cap percent', c['percent'], nonneg=True)
                base = _canonical_order(
                    [_term(v, f'{where} cap base[{i}]', b, known, allow_cap=False)
                     for i, b in enumerate(c['of'] if isinstance(c['of'], list) else [])])
                if not isinstance(c['of'], list) or not c['of']:
                    v.p.append(f'{where} cap "of" must be a non-empty list of terms')
                out['cap'] = dict(percent=pct, of=base)
            else:
                v.p.append(f'{where} cap must be {{"amount": x}} or {{"percent": p, "of": [...]}}')
    return out


def _side(v, where, terms, known):
    if not isinstance(terms, list) or not terms:
        v.p.append(f'{where} must be a non-empty list of terms')
        return []
    return _canonical_order([_term(v, f'{where}[{i}]', t, known) for i, t in enumerate(terms)])


def _canonical_order(terms):
    """Terms of a signed sum in a canonical order: listing order is not economically
    meaningful, and a fixed summation order keeps results and fingerprints bit-stable."""
    if any(t is None for t in terms):
        return terms
    return sorted(terms, key=lambda t: fingerprint(_plain(t)))


def _profile(v, where, metric, p, known):
    if metric in LEVERAGE:
        opt = {'cash_netting_cap'} if metric == 'net_leverage' else set()
        if not v.keys(where, p, {'debt_facilities', 'ebitda_window_months'}, opt):
            return None
        out = dict(debt_facilities=_facilities(v, f'{where} debt_facilities',
                                               p['debt_facilities'], known))
        if p['ebitda_window_months'] != 12:
            v.p.append(f'{where}: EBITDA windows other than 12 months are not supported')
        out['ebitda_window_months'] = 12
        if metric == 'net_leverage':
            cap = p.get('cash_netting_cap')
            out['cash_netting_cap'] = None if cap is None else v.number(
                f'{where} cash_netting_cap', cap, nonneg=True)
        return out
    if metric in COVERAGE:
        req = {'interest_basis', 'interest_facilities', 'include_commitment_fees',
               'window_months'}
        if metric == 'debt_service_coverage':
            req |= {'principal_basis'}
        if not v.keys(where, p, req):
            return None
        out = dict(interest_basis=v.choice(f'{where} interest_basis', p['interest_basis'],
                                           ('cash_paid', 'due')),
                   interest_facilities=_facilities(v, f'{where} interest_facilities',
                                                   p['interest_facilities'], known),
                   include_commitment_fees=v.boolean(f'{where} include_commitment_fees',
                                                     p['include_commitment_fees']))
        if p['window_months'] != 12:
            v.p.append(f'{where}: named coverage metrics use 12-month windows (TTM EBITDA)')
        out['window_months'] = 12
        if metric == 'debt_service_coverage':
            out['principal_basis'] = v.choice(f'{where} principal_basis', p['principal_basis'],
                                              ('due', 'paid'))
        return out
    if metric == 'minimum_liquidity':
        if not v.keys(where, p, {'include_undrawn', 'revolvers', 'undrawn_permitted_use',
                                 'effective_limit'}):
            return None
        el = p['effective_limit']
        if el != 'commitment':
            v.p.append(f'{where}: effective_limit {el!r} refused: the dated engine executes no F2 '
                       'borrowing limit, so a stated limit is not executable availability (CD25)')
        return dict(include_undrawn=v.choice(f'{where} include_undrawn', p['include_undrawn'],
                                             ('none', 'eligible_available')),
                    revolvers=_revolvers(v, f'{where} revolvers', p['revolvers'], known),
                    undrawn_permitted_use=v.choice(f'{where} undrawn_permitted_use',
                                                   p['undrawn_permitted_use'],
                                                   ('unrestricted', 'restricted')),
                    effective_limit='commitment')
    if metric == 'minimum_ebitda':
        if v.keys(where, p, {'ebitda_window_months'}) and p['ebitda_window_months'] != 12:
            v.p.append(f'{where}: EBITDA windows other than 12 months are not supported')
        return dict(ebitda_window_months=12)
    if metric == 'defined_ratio':
        if not v.keys(where, p, {'numerator', 'denominator', 'direction'}):
            return None
        return dict(numerator=_side(v, f'{where} numerator', p['numerator'], known),
                    denominator=_side(v, f'{where} denominator', p['denominator'], known),
                    direction=v.choice(f'{where} direction', p['direction'],
                                       ('maximum', 'minimum')))
    if not v.keys(where, p, {'value', 'direction'}):
        return None
    return dict(value=_side(v, f'{where} value', p['value'], known),
                direction=v.choice(f'{where} direction', p['direction'], ('maximum', 'minimum')))


def _revolvers(v, where, x, known):
    """Selected revolvers: "all" or an explicit list of contract revolvers. A listed id is
    never silently replaced by all revolvers."""
    if x == 'all':
        return 'all'
    if not isinstance(x, list) or not x or any(not isinstance(f, str) for f in x):
        v.p.append(f'{where} must be "all" or a non-empty list of revolver ids')
        return None
    for f in x:
        if known.get(f) != 'revolver':
            v.p.append(f'{where}: {f!r} is not a revolving facility of the contract')
    if len(set(x)) != len(x):
        v.p.append(f'{where}: duplicate revolver ids')
    return sorted(x)


def _activation(v, where, a, known):
    w = f'{where} activation'
    if not v.keys(w, a, {'measure', 'operator', 'threshold', 'revolvers'},
                  {'zero_commitment', 'on_deactivation'}):
        return None
    measure = v.choice(f'{w} measure', a['measure'], ('revolver_utilisation', 'revolver_drawn'))
    op = v.choice(f'{w} operator (must be stated, CD7)', a['operator'], ('>', '>='))
    t = v.number(f'{w} threshold', a['threshold'], nonneg=True)
    if measure == 'revolver_utilisation' and t is not None and not 0 < t <= 1:
        v.p.append(f'{w}: a utilisation threshold is a fraction in (0, 1]')
    zc = a.get('zero_commitment')
    if zc is not None:
        v.choice(f'{w} zero_commitment', zc, ('inactive', 'active'))
    return dict(measure=measure, operator=op, threshold=t,
                revolvers=_revolvers(v, f'{w} revolvers', a['revolvers'], known),
                zero_commitment=zc,
                on_deactivation=v.choice(f'{w} on_deactivation',
                                         a.get('on_deactivation', 'breach_persists'),
                                         ('breach_persists', 'cure_on_deactivation')))


# ------------------------------------------------------------------ covenant
def _covenant(v, c, known, schema=SCHEMA_V2):
    where = f'covenant {c.get("id", "?") if isinstance(c, dict) else "?"}'
    if schema == SCHEMA and isinstance(c, dict) and (c.get('metric') in V2_METRICS
                                                     or 'activation' in c):
        v.p.append(f'{where}: springing activation and minimum_liquidity (CV5) require '
                   'covenant_package_v2 (migrate explicitly with migrate_package_v1_to_v2)')
        return None
    if isinstance(c, dict):
        for k, why in REFUSED_COVENANT_KEYS.items():
            if k in c:
                v.p.append(f'{where}: {k} refused ({why})')
        c = {k: x for k, x in c.items() if k not in REFUSED_COVENANT_KEYS}
    if not v.keys(where, c, COVENANT_KEYS, COVENANT_OPTIONAL):
        return None
    cid = c['id']
    if not (isinstance(cid, str) and ID.match(cid)):
        v.p.append(f'{where}: id must be a short identifier')
    if c['kind'] == 'incurrence':
        v.p.append(f'{where}: incurrence covenants are information-only (CD19)')
    v.choice(f'{where} kind', c['kind'], ('maintenance',))
    metric = c['metric']
    if metric in REFUSED_METRICS:
        v.p.append(f'{where}: metric {metric!r} refused ({REFUSED_METRICS[metric]})')
        return None
    metric = v.choice(f'{where} metric', metric, METRICS)
    if metric is None:
        return None
    out = dict(id=cid, kind='maintenance', metric=metric, label=str(c.get('label', '')))
    out['profile'] = _profile(v, f'{where} profile', metric, c['profile'], known)
    if out['profile'] is None:
        return None
    fam = family(metric)
    d = direction(out)
    op = c['operator']
    ops = MAX_OPS if d == 'maximum' else MIN_OPS
    out['operator'] = v.choice(f'{where} operator ({d} test)', op, ops)
    out['threshold'] = _threshold(v, where, c['threshold'], ratio=fam != 'level')
    r = c.get('rounding')
    if r is None:
        out['rounding'] = None
    elif v.keys(f'{where} rounding', r, {'decimals', 'method'}):
        out['rounding'] = dict(decimals=v.integer(f'{where} rounding decimals', r['decimals'], 0, 6),
                               method=v.choice(f'{where} rounding method', r['method'],
                                               ROUNDING_METHODS))
    else:
        out['rounding'] = None
    dom = c.get('domain', {})
    classes = DOMAIN_CLASSES.get(fam, ())
    if isinstance(dom, dict):
        for k in sorted(set(dom) - set(classes)):
            v.p.append(f'{where} domain: unknown class {k!r} for a {fam} metric')
        out['domain'] = {k: v.choice(f'{where} domain {k}', dom[k], OUTCOMES)
                         for k in sorted(dom) if k in classes}
    else:
        v.p.append(f'{where} domain must be an object')
        out['domain'] = {}
    if fam == 'defined_ratio':
        for k in classes:
            if k not in out['domain']:
                v.p.append(f'{where}: a defined ratio must state its domain outcome for {k}')
    out['timing'] = _timing(v, where, c['timing'])
    out['breach'] = _breach(v, where, c['breach'])
    out['rights'] = _rights(v, where, c.get('rights', []), out['breach'])
    out['equity_cure'] = _cure(v, where, c.get('equity_cure', {'allowed': False}))
    out['activation'] = _activation(v, where, c['activation'], known) if 'activation' in c \
        else None
    br = out['breach']
    needs_order = br and (br['cured_by_compliance'] or (
        out['activation'] and out['activation']['on_deactivation'] == 'cure_on_deactivation'))
    if br and needs_order and br['same_day_order'] is None:
        v.p.append(f'{where}: same_day_order is required with cure by compliance or by '
                   'deactivation')
    return out


def _threshold(v, where, t, ratio):
    if not v.keys(f'{where} threshold', t, {'schedule'}, {'keyed_by'}):
        return None
    keyed = v.choice(f'{where} threshold keyed_by', t.get('keyed_by', 'measurement_date'),
                     ('measurement_date', 'test_date'))
    steps = []
    if not isinstance(t['schedule'], list) or not t['schedule']:
        v.p.append(f'{where} threshold schedule must be a non-empty list')
        return None
    for i, s in enumerate(t['schedule']):
        if v.keys(f'{where} threshold[{i}]', s, {'from', 'value'}):
            steps.append(dict(start=v.date(f'{where} threshold[{i}] from', s['from']),
                              value=v.number(f'{where} threshold[{i}] value', s['value'],
                                             positive=ratio)))
    starts = [s['start'] for s in steps]
    if None not in starts and starts != sorted(set(starts)):
        v.p.append(f'{where}: threshold steps must have strictly increasing "from" dates')
    return dict(keyed_by=keyed, schedule=steps)


def _timing(v, where, t):
    w = f'{where} timing'
    if not v.keys(w, t, {'first_measurement_date', 'frequency_months', 'test_date',
                         'measurement_basis'}, {'last_measurement_date', 'period_unit'}):
        return None
    if t.get('period_unit', 'calendar_days') != 'calendar_days':
        v.p.append(f'{w}: business-day periods are refused (TD23 calendar days only)')
    out = dict(first=v.date(f'{w} first_measurement_date', t['first_measurement_date']),
               last=v.date(f'{w} last_measurement_date', t['last_measurement_date'])
               if t.get('last_measurement_date') is not None else None,
               frequency_months=v.choice(f'{w} frequency_months', t['frequency_months'],
                                         (3, 6, 12)),
               basis=v.choice(f'{w} measurement_basis', t['measurement_basis'],
                              ('end_of_day', 'start_of_day', 'contract_silent')))
    if t['measurement_basis'] == 'intermediate':
        v.p.append(f'{w}: intermediate measurement points are not snapshot points (refused)')
    if out['first'] and out['last'] and out['last'] < out['first']:
        v.p.append(f'{w}: last_measurement_date precedes first_measurement_date')
    td = t['test_date']
    if isinstance(td, dict) and td.get('rule') == 'on_delivery' and set(td) == {'rule'}:
        out['test_date'] = dict(rule='on_delivery')
    elif isinstance(td, dict) and td.get('rule') == 'offset_days' and set(td) == {'rule', 'days'}:
        out['test_date'] = dict(rule='offset_days',
                                days=v.integer(f'{w} test offset days', td['days'], 1, 3650))
    else:
        v.p.append(f'{w} test_date must be {{"rule": "on_delivery"}} or '
                   '{"rule": "offset_days", "days": n}')
        out['test_date'] = None
    return out


def _breach(v, where, b):
    w = f'{where} breach'
    req = {'notice_days', 'grace_days', 'cure_days', 'unresolved_is_event_of_default',
           'cured_by_subsequent_compliance'}
    opt = {'cure_anchor', 'composition', 'late_notice_rule', 'missing_notice_rule',
           'same_day_order', 'period_unit'}
    if not v.keys(w, b, req, opt):
        return None
    if b.get('period_unit', 'calendar_days') != 'calendar_days':
        v.p.append(f'{w}: business-day periods are refused (TD23 calendar days only)')
    nd = b['notice_days']
    out = dict(notice_days=None if nd is None else v.integer(f'{w} notice_days', nd, 0, 3650),
               grace_days=v.integer(f'{w} grace_days', b['grace_days'], 0, 3650),
               cure_days=v.integer(f'{w} cure_days', b['cure_days'], 0, 3650),
               eod=v.boolean(f'{w} unresolved_is_event_of_default',
                             b['unresolved_is_event_of_default']),
               cured_by_compliance=v.boolean(f'{w} cured_by_subsequent_compliance',
                                             b['cured_by_subsequent_compliance']),
               late_notice_rule=v.choice(f'{w} late_notice_rule',
                                         b.get('late_notice_rule', 'silent'), CLOCK_RULES),
               missing_notice_rule=v.choice(f'{w} missing_notice_rule',
                                            b.get('missing_notice_rule', 'silent'), CLOCK_RULES))
    g, c = out['grace_days'], out['cure_days']
    anchor = b.get('cure_anchor')
    if c:
        anchor = v.choice(f'{w} cure_anchor', anchor, ('breach', 'notice', 'grace_end'))
        if anchor == 'notice' and out['notice_days'] is None:
            v.p.append(f'{w}: a cure anchored on notice needs notice_days')
        if anchor == 'grace_end' and not g:
            v.p.append(f'{w}: a cure anchored on grace_end needs grace_days > 0')
    elif anchor is not None:
        v.p.append(f'{w}: cure_anchor given without a cure period')
    out['cure_anchor'] = anchor if c else None
    comp = b.get('composition')
    if g and c:
        comp = v.choice(f'{w} composition (grace and cure both present)', comp,
                        ('serial', 'concurrent'))
        if comp == 'serial' and anchor != 'grace_end':
            v.p.append(f'{w}: serial composition requires cure_anchor grace_end')
        if comp == 'concurrent' and anchor == 'grace_end':
            v.p.append(f'{w}: concurrent composition cannot anchor the cure on grace_end')
    elif comp is not None:
        v.p.append(f'{w}: composition applies only when grace and cure are both present')
    out['composition'] = comp if (g and c) else None
    sdo = b.get('same_day_order')
    out['same_day_order'] = None if sdo is None else v.choice(f'{w} same_day_order', sdo, SAME_DAY)
    return out


def _rights(v, where, rights, breach):
    out = []
    if not isinstance(rights, list):
        v.p.append(f'{where} rights must be a list')
        return out
    for i, r in enumerate(rights):
        w = f'{where} rights[{i}]'
        if not v.keys(w, r, {'id', 'trigger', 'termination', 'preconditions'}):
            continue
        trig = v.choice(f'{w} trigger', r['trigger'], TRIGGERS)
        if trig == 'on_eod_determination' and breach and breach.get('eod') is False:
            v.p.append(f'{w}: trigger on_eod_determination but the breach is not an event of '
                       'default')
        out.append(dict(id=str(r['id']), trigger=trig,
                        termination=v.choice(f'{w} termination', r['termination'], TERMINATIONS),
                        preconditions=v.choice(f'{w} preconditions', r['preconditions'],
                                               ('none', 'unmodelled'))))
    ids = [r['id'] for r in out]
    if len(set(ids)) != len(ids):
        v.p.append(f'{where}: duplicate right ids')
    return sorted(out, key=lambda r: r['id'])


def _cure(v, where, ec):
    w = f'{where} equity_cure'
    if not v.keys(w, ec, {'allowed'}, {'max_uses_total', 'max_consecutive', 'max_amount',
                                       'mechanic'}):
        return dict(allowed=False)
    if v.boolean(f'{w} allowed', ec['allowed']) is not True:
        if set(ec) - {'allowed'}:
            v.p.append(f'{w}: limits given but allowed is false')
        return dict(allowed=False)
    if not v.keys(w, ec, {'allowed', 'max_uses_total', 'max_consecutive', 'mechanic'},
                  {'max_amount'}):
        return dict(allowed=False)
    ma = ec.get('max_amount')
    return dict(allowed=True,
                max_uses_total=v.integer(f'{w} max_uses_total', ec['max_uses_total'], 1, 100),
                max_consecutive=v.integer(f'{w} max_consecutive', ec['max_consecutive'], 1, 100),
                max_amount=None if ma is None else v.number(f'{w} max_amount', ma, nonneg=True),
                mechanic=v.choice(f'{w} mechanic', ec['mechanic'],
                                  ('ebitda_deemed', 'debt_repayment')))


# ------------------------------------------------------------------ package
class CovenantPackage:
    """Validated, immutable executable covenant package bound to one dated contract."""

    def __init__(self, document, contract):
        v = _V()
        if v.keys('package', document, {'schema', 'covenants'}, {'conventions'}):
            if document['schema'] not in SCHEMAS:
                v.p.append(f'package schema must be one of {list(SCHEMAS)}')
            known = {f.id: f.type for f in contract.structure().facilities}
            covs = document['covenants']
            if not isinstance(covs, list) or not covs:
                v.p.append('package covenants must be a non-empty list')
                covs = []
            norm = [_covenant(v, c, known, document['schema']) for c in covs]
            ids = [c['id'] for c in norm if c]
            if len(set(ids)) != len(ids):
                v.p.append('duplicate covenant ids')
            conv = document.get('conventions', {})
            conv_out = {}
            if v.keys('package conventions', conv, set(), {'measurement_basis'}):
                mb = conv.get('measurement_basis', {})
                if not isinstance(mb, dict):
                    v.p.append('conventions measurement_basis must map covenant ids to a basis')
                    mb = {}
                for cid, basis in sorted(mb.items()):
                    c = next((x for x in norm if x and x['id'] == cid), None)
                    if c is None:
                        v.p.append(f'convention for unknown covenant {cid!r}')
                    elif c['timing'] and c['timing']['basis'] != 'contract_silent':
                        v.p.append(f'convention for {cid}: the contract states its basis; a '
                                   'convention may only fill a contract-silent basis')
                    v.choice(f'convention measurement_basis {cid}', basis,
                             ('end_of_day', 'start_of_day'))
                conv_out = dict(measurement_basis=dict(sorted(mb.items())))
        if v.p:
            raise CovenantPackageRefusal(v.p)
        covs = sorted(norm, key=lambda c: c['id'])
        schema = document['schema']
        body = dict(schema=schema, contract=contract.fingerprint, covenants=_plain(covs),
                    conventions=_plain(conv_out))
        if schema == SCHEMA:                    # v1 identities are unchanged
            for c in body['covenants']:
                c.pop('activation', None)
        object.__setattr__(self, 'schema', schema)
        object.__setattr__(self, 'fingerprint', fingerprint(body))
        object.__setattr__(self, 'covenants', _freeze(covs))
        object.__setattr__(self, 'conventions', _freeze(conv_out))
        object.__setattr__(self, 'contract_fingerprint', contract.fingerprint)

    def basis_of(self, cov):
        """Executed measurement basis, or None when contract-silent without an accepted
        convention (the covenant is then not executed, T14/CD4)."""
        b = cov['timing']['basis']
        if b != 'contract_silent':
            return b
        return self.conventions.get('measurement_basis', {}).get(cov['id'])

    def __setattr__(self, name, value):
        raise AttributeError('CovenantPackage is immutable')


def _freeze(x):
    if isinstance(x, Mapping):
        return MappingProxyType({k: _freeze(v) for k, v in x.items()})
    if isinstance(x, (list, tuple)):
        return tuple(_freeze(v) for v in x)
    return x


def _plain(x):
    if isinstance(x, Mapping):
        return {k: _plain(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_plain(v) for v in x]
    if isinstance(x, _dt.date):
        return x.isoformat()
    return x


def migrate_package_v1_to_v2(document):
    """Explicit migration: a v1 document becomes the same covenants under
    covenant_package_v2. Only the schema label changes, so the fingerprint changes and
    stored v1 records are never reinterpreted as v2 results."""
    import copy
    if not isinstance(document, dict) or document.get('schema') != SCHEMA:
        raise CovenantPackageRefusal(['only a covenant_package_v1 document can be migrated'])
    out = copy.deepcopy(document)
    out['schema'] = SCHEMA_V2
    return out


def is_springing(cov):
    return cov.get('activation') is not None


__all__ = ['CovenantPackage', 'CovenantPackageRefusal', 'SCHEMA', 'SCHEMA_V2', 'direction',
           'family', 'is_springing', 'migrate_package_v1_to_v2']
