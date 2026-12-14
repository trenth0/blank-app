"""V065 T2: historical financial observations and trailing measures (TD7, TD36).

Historical observations (actual pre-closing statements) are kept distinct from
forecast anchors: they carry their own measurement window, value and availability
date, and they are never derived from, or mixed into, the annual forecast.

A trailing measure (e.g. last-twelve-month EBITDA ending on a date) is computed only
when its window is covered EXACTLY - every day once - by contiguous, correctly dated
pieces:
  * pre-closing days by historical observations lying wholly inside the window;
  * post-closing days by allocated operating records lying wholly inside the window.
A piece that straddles the window edge cannot be split (that would be interpolation),
and a gap cannot be filled (that would be annualisation or invention). Then, in order
(TD36): an exactly matching contract-stated value; an exactly matching, explicitly
accepted and labelled analyst fallback; otherwise the measure is UNDEFINED with a
reason code. An undefined measure has no value and refuses to act as a number.
"""
import datetime as _dt
import math
from dataclasses import dataclass, field

from .calendar import Period, TimingError, add_months, parse_date
from .errors import UndefinedMetricError

HISTORY_METRICS = ('ebitda', 'revenue')
OBSERVATION_KEYS = {'metric', 'start', 'end', 'value', 'availability_date'}
OPTIONAL_OBSERVATION_KEYS = {'description'}
FALLBACK_KEYS = {'metric', 'window_end', 'months', 'value', 'label', 'accepted', 'kind'}
CONTRACT_STATED_KEYS = {'metric', 'window_end', 'months', 'value', 'source_reference'}
MEASURE_MONTHS = (3, 6, 12)

# reason codes for undefined measures
INSUFFICIENT_HISTORY = 'insufficient_history'
GRANULARITY_MISMATCH = 'history_granularity_mismatch'
BEYOND_HORIZON = 'window_beyond_horizon'
POST_CLOSING_NOT_ALIGNED = 'post_closing_window_not_on_record_boundary'
WINDOW_BEFORE_DATA = 'window_before_available_data'


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


@dataclass(frozen=True)
class HistoricalObservation:
    metric: str
    period: Period
    value: float
    availability_date: _dt.date
    source: str = 'historical_actual'


@dataclass(frozen=True)
class Measure:
    """A trailing measure. `value` is None when undefined; use `require()` or float()."""
    metric: str
    window: Period
    months: int
    defined: bool
    value: float = None
    source: str = None              # 'history_and_allocation' | 'allocation_only' |
                                    # 'contract_stated' | 'analyst_fallback'
    reason: str = None              # reason code when undefined (or why a fallback was used)
    label: str = None               # fallback label (always shown)
    pieces: tuple = field(default=())   # (source, Period, value) used
    latest_history_availability: _dt.date = None   # for the tranche II release channel

    def require(self):
        if not self.defined:
            raise UndefinedMetricError(f'{self.metric} over {self.window.start}..{self.window.end} '
                                       f'is undefined ({self.reason})')
        return self.value

    def __float__(self):
        return float(self.require())

    def __bool__(self):
        raise UndefinedMetricError('a measure has no truth value; test .defined explicitly')


# ------------------------------------------------------------------ validation (time_grid)
def _window(entry, label, errors):
    try:
        end = parse_date(entry.get('window_end'), f'{label} window_end')
    except TimingError as e:
        errors.append(str(e))
        return
    months = entry.get('months')
    if months not in MEASURE_MONTHS or isinstance(months, bool):
        errors.append(f'{label} months must be one of {MEASURE_MONTHS}, got {months!r}')
    return end


def validate_history(history, closing):
    """Problems with a list of historical observations (empty list = valid)."""
    errors = []
    if not isinstance(history, list):
        return ['history must be a list of observations']
    seen = {}
    for n, h in enumerate(history):
        label = f'history[{n}]'
        if not isinstance(h, dict):
            errors.append(f'{label} must be an object')
            continue
        for k in sorted(set(h) - OBSERVATION_KEYS - OPTIONAL_OBSERVATION_KEYS):
            errors.append(f'{label}: unknown field "{k}"')
        for k in sorted(OBSERVATION_KEYS - set(h)):
            errors.append(f'{label}: missing required field "{k}"')
        if errors and any(e.startswith(label) for e in errors):
            continue
        if h['metric'] not in HISTORY_METRICS:
            errors.append(f'{label} metric must be one of {HISTORY_METRICS}, got {h["metric"]!r}')
        if not _num(h['value']):
            errors.append(f'{label} value must be a finite number, got {h["value"]!r}')
        try:
            p = Period(parse_date(h['start'], f'{label} start'), parse_date(h['end'], f'{label} end'))
            avail = parse_date(h['availability_date'], f'{label} availability_date')
        except TimingError as e:
            errors.append(f'{label}: {e}')
            continue
        if closing is not None and p.end > closing:
            errors.append(f'{label}: historical window {p.start}..{p.end} must end on or before '
                          f'the closing date {closing} (history is pre-closing)')
        if avail < p.end:
            errors.append(f'{label}: availability_date {avail} precedes the end of its window {p.end}')
        for other_n, q in seen.get(h['metric'], []):
            if p.intersect(q):
                errors.append(f'{label} overlaps history[{other_n}] for metric {h["metric"]} '
                              '(each day may be observed once)')
        seen.setdefault(h['metric'], []).append((n, p))
    return errors


def validate_fallbacks(fallbacks):
    errors = []
    if not isinstance(fallbacks, list):
        return ['history_fallbacks must be a list']
    keys = set()
    for n, f in enumerate(fallbacks):
        label = f'history_fallbacks[{n}]'
        if not isinstance(f, dict):
            errors.append(f'{label} must be an object')
            continue
        if set(f) != FALLBACK_KEYS:
            errors.append(f'{label} must have exactly the fields {sorted(FALLBACK_KEYS)}')
            continue
        if f['kind'] != 'analyst_fallback':
            errors.append(f'{label} kind must be "analyst_fallback"')
        if f['accepted'] is not True:
            errors.append(f'{label} accepted must be the boolean true (explicit acceptance)')
        if not (isinstance(f['label'], str) and f['label'].strip()):
            errors.append(f'{label} label must be non-empty text (fallbacks are always labelled)')
        if f['metric'] not in HISTORY_METRICS:
            errors.append(f'{label} metric must be one of {HISTORY_METRICS}')
        if not _num(f['value']):
            errors.append(f'{label} value must be a finite number')
        end = _window(f, label, errors)
        key = (f['metric'], end, f['months'])
        if key in keys:
            errors.append(f'{label} duplicates another fallback for the same window')
        keys.add(key)
    return errors


def validate_contract_stated(entries):
    errors = []
    if not isinstance(entries, list):
        return ['pre_history must be a list']
    for n, f in enumerate(entries):
        label = f'pre_history[{n}]'
        if not isinstance(f, dict) or set(f) != CONTRACT_STATED_KEYS:
            errors.append(f'{label} must have exactly the fields {sorted(CONTRACT_STATED_KEYS)}')
            continue
        if f['metric'] not in HISTORY_METRICS:
            errors.append(f'{label} metric must be one of {HISTORY_METRICS}')
        if not _num(f['value']):
            errors.append(f'{label} value must be a finite number')
        if not (isinstance(f['source_reference'], str) and f['source_reference'].strip()):
            errors.append(f'{label} source_reference must be non-empty text')
        _window(f, label, errors)
    return errors


def observations(history):
    return tuple(HistoricalObservation(h['metric'],
                                       Period(parse_date(h['start']), parse_date(h['end'])),
                                       float(h['value']), parse_date(h['availability_date']))
                 for h in history)


# ------------------------------------------------------------------ trailing measures
def _cover(window, pieces):
    """Exact cover of `window` by pieces (Period, value) lying wholly inside it.
    Returns (pieces used in order, reason or None)."""
    inside = sorted((p for p in pieces if p[0].intersect(window)), key=lambda x: x[0].start)
    for p, _ in inside:
        if p.start < window.start or p.end > window.end:
            return None, GRANULARITY_MISMATCH
    cursor = window.start
    used = []
    for p, v in inside:
        if p.start != cursor:
            return None, INSUFFICIENT_HISTORY
        used.append((p, v))
        cursor = p.end
    if cursor != window.end:
        return None, INSUFFICIENT_HISTORY
    return used, None


def trailing_measure(metric, window_end, months, *, closing, horizon_end, history=(),
                     post_closing=(), contract_stated=(), fallbacks=()):
    """Trailing `months` measure of `metric` over [window_end - months, window_end).

    history:         HistoricalObservation tuple (pre-closing actuals)
    post_closing:    (Period, value) records of the allocated operating forecast for
                     `metric` (owned portions, e.g. monthly records), all >= closing
    contract_stated: validated contract pre_history entries (exact window match only)
    fallbacks:       validated, accepted analyst fallbacks (exact window match only)
    """
    if metric not in HISTORY_METRICS:
        raise TimingError(f'metric must be one of {HISTORY_METRICS}, got {metric!r}')
    if months not in MEASURE_MONTHS:
        raise TimingError(f'months must be one of {MEASURE_MONTHS}, got {months!r}')
    end = parse_date(window_end, 'window_end')
    window = Period(add_months(end, -months), end)
    reason = None
    pieces = []
    if window.end > horizon_end:
        reason = BEYOND_HORIZON
    else:
        if window.start < closing:
            pre = Period(window.start, min(window.end, closing))
            hist = [(o.period, o.value) for o in history if o.metric == metric]
            used, reason = _cover(pre, hist)
            if used:
                pieces += [('history', p, v) for p, v in used]
        if reason is None and window.end > closing:
            post = Period(max(window.start, closing), window.end)
            used, why = _cover(post, list(post_closing))
            if why:
                reason = POST_CLOSING_NOT_ALIGNED
            else:
                pieces += [('allocation', p, v) for p, v in used]
    if reason is None:
        latest = max((o.availability_date for o in history if o.metric == metric
                      and any(src == 'history' and p == o.period for src, p, _ in pieces)),
                     default=None)
        source = ('history_and_allocation' if any(s == 'history' for s, _, _ in pieces)
                  else 'allocation_only')
        return Measure(metric, window, months, True, sum(v for _, _, v in pieces), source,
                       pieces=tuple(pieces), latest_history_availability=latest)
    for kind, entries in (('contract_stated', contract_stated), ('analyst_fallback', fallbacks)):
        for e in entries:
            if (e['metric'], parse_date(e['window_end']), e['months']) == (metric, end, months):
                if kind == 'analyst_fallback' and e.get('accepted') is not True:
                    continue
                return Measure(metric, window, months, True, float(e['value']), kind,
                               reason=reason,
                               label=e.get('label') or e.get('source_reference'))
    return Measure(metric, window, months, False, None, None, reason=reason)
