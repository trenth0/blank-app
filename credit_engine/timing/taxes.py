"""V065 T2: annual taxes and NOL on a dated time grid (TD16, TD17, TD33, TD38).

The approved F1 mechanics are reused UNCHANGED (credit_engine.taxes.apply_year):
taxable income is determined per FISCAL YEAR; intra-year income and losses net
within the fiscal year; the NOL utilisation limit is the configured percentage of the
fiscal year's actual positive taxable income. For a stub fiscal year that actual
income is the owned (post-closing) income, and the percentage is NOT prorated again.

    taxable income (fiscal year) = owned EBITDA - owned other operating cash costs
                                   - owned tax D&A - financing deductions

Financing deductions (cash interest, commitment fees, PIK) depend on the contract
structure. In tranche I they are SUPPLIED as fixed inputs per fiscal year. Every input
is validated strictly on every call (there is deliberately NO tax-result cache: tax
results depend on financing and are never shared across structures). A TaxResult is
bound to the verified operating allocation, time grid, canonical deductions and
validated settings; `verify_for` re-validates its arguments before comparing.

Taxes are paid once, on the last day of each fiscal year that ends inside the horizon
(TD16; instalments are refused). A fiscal year cut by the horizon end gets a NONCASH
horizon provision. Its NOL figures are PROVISIONAL and reported separately
(provisional_nol_*); the finalized NOL movements of that year are zero and the
finalized NOL state is unchanged. Both roll-forwards reconcile:
    opening - used - expired + generated = closing.

Vintage expiry counts fiscal years, as apply_year does (forecast-year index). A first
stub fiscal year therefore counts as one year - a synthetic, explicitly accepted and
disclosed modelling convention (TD38), not a statement of tax law.
"""
import copy
import datetime as _dt
import math
import re
from dataclasses import dataclass

from ..taxes import CARRYFORWARD, LEGACY_NONE, TaxLossSettings, apply_year, opening_state
from .errors import IdentityMismatchError, StaleTaxResultError, TaxInputError
from .identity import fingerprint, readonly

STUB_VINTAGE_CONVENTION = 'stub_year_counts_as_vintage_year'
YEAR_KEY = re.compile(r'^\d{4}$')
TOLERANCE = 1e-9


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def validate_deductions(financing_deductions, fiscal_years):
    """Strictly validated {fiscal year (int): float}. Keys: int (not bool) or 'YYYY'
    strings; one entry per fiscal year (aliases such as 2027 and '2027' refused);
    amounts: finite real numbers >= 0 (bool refused); exactly the owned fiscal years."""
    if not isinstance(financing_deductions, dict):
        raise TaxInputError('financing_deductions must be a mapping {fiscal year: amount}')
    out = {}
    for k, v in financing_deductions.items():
        if isinstance(k, bool) or not (isinstance(k, int) or
                                       (isinstance(k, str) and YEAR_KEY.match(k))):
            raise TaxInputError(f'financing_deductions key {k!r} is not a fiscal year')
        key = int(k)
        if key in out:
            raise TaxInputError(f'financing_deductions has fiscal year {key} more than once')
        if not _num(v) or v < 0:
            raise TaxInputError(f'financing deduction for {key} must be a finite number >= 0, '
                                f'got {v!r}')
        out[key] = float(v)
    if sorted(out) != list(fiscal_years):
        raise TaxInputError(f'financing_deductions must cover exactly fiscal years '
                            f'{list(fiscal_years)}; got {sorted(out)} (no defaults are inserted)')
    return out


def _vintage_problems(settings):
    """The F1 contract (validation._validate_tax_loss / taxes.build_tax_loss), unchanged:
    indefinite = one (0, balance) vintage; with expiry n (1..100): generated year in
    -100..0, unique, not expired before the forecast (g + n >= 1), oldest first."""
    n, vint = settings.expiry_years, settings.opening_vintages
    if n is None:
        return [] if len(vint) == 1 and vint[0][0] == 0 else [
            'indefinite carryforward needs exactly one (0, balance) opening vintage']
    out = []
    if n > 100:
        out.append(f'expiry_years {n} above 100')
    years = [g for g, _ in vint]
    if any(not -100 <= g <= 0 for g in years):
        out.append('opening vintage generated_year outside -100..0 (future or too old)')
    if len(set(years)) != len(years):
        out.append('duplicate opening vintage generated_year')
    elif years != sorted(years):
        out.append('opening vintages not oldest first')
    if any(g + n < 1 for g in years):
        out.append('opening vintage already expired before the forecast starts')
    return out


def validate_settings(settings):
    """The settings must be a TaxLossSettings as produced from a validated F1 block."""
    if type(settings) is not TaxLossSettings:
        raise TaxInputError('settings must be credit_engine.taxes.TaxLossSettings '
                            '(build_tax_loss of a validated company block)')
    problems = []
    if settings.mode not in (LEGACY_NONE, CARRYFORWARD):
        problems.append(f'mode {settings.mode!r}')
    if not _num(settings.utilization_cap_pct) or not 0 < settings.utilization_cap_pct <= 1:
        problems.append(f'utilization_cap_pct {settings.utilization_cap_pct!r}')
    if settings.expiry_years is not None and (isinstance(settings.expiry_years, bool) or not
                                              isinstance(settings.expiry_years, int)
                                              or settings.expiry_years < 1):
        problems.append(f'expiry_years {settings.expiry_years!r}')
    if not isinstance(settings.opening_vintages, tuple) or any(
            not (isinstance(v, tuple) and len(v) == 2 and isinstance(v[0], int)
                 and not isinstance(v[0], bool) and _num(v[1]) and v[1] >= 0)
            for v in settings.opening_vintages):
        problems.append('opening_vintages')
    if settings.mode == LEGACY_NONE and settings.opening_vintages:
        problems.append('legacy mode with opening vintages')
    if not problems and settings.mode == CARRYFORWARD:
        problems.extend(_vintage_problems(settings))
    if problems:
        raise TaxInputError('invalid tax settings: ' + ', '.join(problems))
    return settings


def deductions_fingerprint(validated):
    return fingerprint({str(k): repr(v) for k, v in sorted(validated.items())})


def settings_fingerprint(settings):
    return fingerprint(dict(mode=settings.mode, cap=repr(settings.utilization_cap_pct),
                            expiry=settings.expiry_years,
                            vintages=[[y, repr(a)] for y, a in settings.opening_vintages]))


@dataclass(frozen=True)
class TaxYear:
    fiscal_year: int
    forecast_year: int
    stub: str
    status: str                       # 'finalized' | 'horizon_provision'
    pre_financing_taxable_income: float
    financing_deductions: float
    taxable_income: float
    cash_tax_rate: float
    taxes_paid: float                 # cash, on payment_date (0 for a provision)
    payment_date: _dt.date            # last day of the fiscal year, or None
    horizon_tax_provision: float      # noncash; 0 unless status == 'horizon_provision'
    # finalized NOL roll-forward (zero movements for a provision year)
    nol_opening: float
    nol_used: float
    nol_generated: float
    nol_expired: float
    nol_closing: float
    # provisional NOL roll-forward of a horizon provision (None for finalized years)
    provisional_nol_used: float = None
    provisional_nol_generated: float = None
    provisional_nol_expired: float = None
    provisional_nol_closing: float = None


def rollforward_problems(year):
    """Both NOL roll-forwards must conserve: opening - used - expired + generated = closing."""
    out = []

    def check(label, used, generated, expired, closing):
        if None in (used, generated, expired, closing):
            out.append(f'{year.fiscal_year} {label} NOL roll-forward is incomplete')
            return
        lhs = year.nol_opening - used - expired + generated
        if abs(lhs - closing) > TOLERANCE * max(1.0, abs(closing)):
            out.append(f'{year.fiscal_year} {label} NOL roll-forward does not reconcile '
                       f'({lhs!r} != {closing!r})')
    check('finalized', year.nol_used, year.nol_generated, year.nol_expired, year.nol_closing)
    if year.status == 'horizon_provision':
        if (year.nol_used, year.nol_generated, year.nol_expired, year.taxes_paid) != (0, 0, 0, 0) \
                or year.nol_closing != year.nol_opening or year.payment_date is not None:
            out.append(f'{year.fiscal_year}: a horizon provision changed finalized taxes or NOL')
        check('provisional', year.provisional_nol_used, year.provisional_nol_generated,
              year.provisional_nol_expired, year.provisional_nol_closing)
    elif year.provisional_nol_closing is not None or year.horizon_tax_provision:
        out.append(f'{year.fiscal_year}: a finalized year carries provisional figures')
    return out


class TaxResult:
    """Annual taxes for one verified operating allocation, time grid, set of financing
    deductions and tax settings. Immutable (tuples of frozen records, read-only binding)."""

    def __init__(self, years, closing_state, conventions, binding):
        object.__setattr__(self, 'years', tuple(years))
        object.__setattr__(self, 'closing_nol_state', tuple(tuple(v) for v in closing_state))
        object.__setattr__(self, 'conventions', tuple(conventions))
        object.__setattr__(self, 'binding', readonly(binding))
        object.__setattr__(self, 'fingerprint', self._derive())

    def _derive(self):
        return fingerprint(dict(
            binding=dict(self.binding), conventions=list(self.conventions),
            closing=[[y, repr(a)] for y, a in self.closing_nol_state],
            years=[[repr(getattr(y, f)) for f in TaxYear.__dataclass_fields__] for y in self.years]))

    def __setattr__(self, name, value):
        raise AttributeError('TaxResult is immutable')

    def __delattr__(self, name):
        raise AttributeError('TaxResult is immutable')

    def verify_for(self, allocation, settings, financing_deductions, time_grid):
        """Validate the arguments exactly as compute_annual_taxes does, then require that
        this result was computed for exactly them. Raises StaleTaxResultError otherwise."""
        if self._derive() != self.fingerprint:
            raise StaleTaxResultError('tax result content does not match its fingerprint')
        try:
            allocation.verify(time_grid)
        except IdentityMismatchError as e:
            raise StaleTaxResultError(f'operating allocation / time grid mismatch: {e}') from None
        validate_settings(settings)
        ded = validate_deductions(financing_deductions, [y.fiscal_year for y in allocation.years])
        expected = dict(operating=allocation.fingerprint, time_grid=time_grid.fingerprint,
                        deductions=deductions_fingerprint(ded),
                        settings=settings_fingerprint(settings))
        diff = [k for k, v in expected.items() if self.binding.get(k) != v]
        if diff:
            raise StaleTaxResultError(f'tax result was computed for different {", ".join(diff)}; '
                                      'recompute (taxes depend on financing deductions)')
        return self

    def total_taxes_paid(self):
        return sum(y.taxes_paid for y in self.years)


def _provision_record(y, pre, deduction, ti, opening, state, settings):
    """Noncash horizon provision: F1 on a COPY of the finalized NOL state. Finalized
    movements are zero and the finalized NOL is unchanged; the NOL use, generation and
    expiry the provision assumes are reported only in the provisional_* fields."""
    taxes, f, _ = apply_year(settings, copy.deepcopy(state), y.forecast_year, ti, y.cash_tax_rate)
    return TaxYear(y.fiscal_year, y.forecast_year, y.stub, 'horizon_provision', pre, deduction, ti,
                   y.cash_tax_rate, 0.0, None, taxes, opening, 0.0, 0.0, 0.0, opening,
                   f['nol_used'], f['nol_generated'], f['nol_expired'], f['nol_closing'])


def compute_annual_taxes(allocation, settings, financing_deductions, time_grid):
    """Annual F1 taxes on the owned fiscal years of `allocation`.

    settings:             credit_engine.taxes.TaxLossSettings (build_tax_loss of the
                          unchanged, validated company tax_loss_carryforward block)
    financing_deductions: {fiscal year: amount >= 0} for EVERY owned fiscal year -
                          supplied, fixed inputs in tranche I
    time_grid:            the TimeGrid the allocation was built on
    The allocation is ALWAYS verified against the grid here (no public bypass, TIII-R02);
    the dated engine uses compute_annual_taxes_verified after its own exact verification.
    """
    try:
        allocation.verify(time_grid)
    except IdentityMismatchError as e:
        raise TaxInputError(f'operating allocation does not belong to this time grid: {e}') \
            from None
    return _annual_taxes(allocation, settings, financing_deductions, time_grid)


def compute_annual_taxes_verified(allocation, settings, financing_deductions, time_grid):
    """INTERNAL: compute_annual_taxes for an allocation the CALLER has already verified
    against THIS grid in the same call (the dated engine verifies each feed at run entry).
    Not a public entry point."""
    return _annual_taxes(allocation, settings, financing_deductions, time_grid)


def _annual_taxes(allocation, settings, financing_deductions, time_grid):
    validate_settings(settings)
    ded = validate_deductions(financing_deductions, [y.fiscal_year for y in allocation.years])
    conventions = ['taxes determined per fiscal year with F1 unchanged; paid once at fiscal '
                   'year-end (no instalments)',
                   'financing deductions supplied as fixed inputs (not computed by a debt engine)']
    has_stub = any(y.stub in ('first_stub', 'single_stub') for y in allocation.years)
    if has_stub and settings.mode == CARRYFORWARD:
        if time_grid.accepted_conventions.get(STUB_VINTAGE_CONVENTION) is not True:
            raise TaxInputError('the first fiscal year is a stub; counting it as one year for NOL '
                                f'vintage expiry requires accepting "{STUB_VINTAGE_CONVENTION}" '
                                'in time_grid.accepted_conventions (TD38)')
        conventions.append('stub fiscal year counts as one year for NOL vintage expiry '
                           '(synthetic modelling convention, not a tax-law claim)')
    state = opening_state(settings)
    out = []
    for y in allocation.years:
        pre = (y.total('ebitda') - y.total('other_operating_cash_costs')
               - y.total('tax_d_and_a'))
        ti = pre - ded[y.fiscal_year]
        opening = sum(a for _, a in state)
        if y.owned.end == y.period.end:                  # the fiscal year ends in the horizon
            taxes, f, state = apply_year(settings, state, y.forecast_year, ti, y.cash_tax_rate)
            rec = TaxYear(y.fiscal_year, y.forecast_year, y.stub, 'finalized', pre,
                          ded[y.fiscal_year], ti, y.cash_tax_rate, taxes,
                          y.period.end - _dt.timedelta(days=1), 0.0, f['nol_opening'],
                          f['nol_used'], f['nol_generated'], f['nol_expired'], f['nol_closing'])
        else:                                            # cut by the horizon: provision only
            rec = _provision_record(y, pre, ded[y.fiscal_year], ti, opening, state, settings)
            conventions.append(f'{y.fiscal_year}: fiscal year cut by the horizon; noncash horizon '
                               'tax provision on owned taxable income with provisional NOL '
                               'figures; finalized taxes and NOL state unchanged')
        problems = rollforward_problems(rec)
        if problems:                                     # defence in depth
            raise TaxInputError('; '.join(problems))
        out.append(rec)
    binding = dict(operating=allocation.fingerprint, time_grid=time_grid.fingerprint,
                   deductions=deductions_fingerprint(ded), settings=settings_fingerprint(settings))
    return TaxResult(out, state, conventions, binding)
