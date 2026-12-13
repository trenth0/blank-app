"""V065 T2: annual taxes and NOL on a dated time grid (TD16, TD17, TD33, TD38).

The approved F1 mechanics are reused UNCHANGED (credit_engine.taxes.apply_year):
taxable income is determined per FISCAL YEAR; intra-year income and losses net
within the fiscal year; the NOL utilisation limit is the configured percentage of the
fiscal year's actual positive taxable income. For a stub fiscal year that actual
income is the owned (post-closing) income, and the percentage is NOT prorated again.

    taxable income (fiscal year) = owned EBITDA - owned other operating cash costs
                                   - owned tax D&A - financing deductions

Financing deductions (cash interest, commitment fees, PIK) depend on the contract
structure. In tranche I they are SUPPLIED as fixed inputs per fiscal year; tax
results are therefore bound to the exact deductions and settings they were computed
from, and are never shared across structures (StaleTaxResultError).

Taxes are paid once, on the last day of each fiscal year that ends inside the horizon
(TD16; instalments are refused). A fiscal year cut by the horizon end gets a NONCASH
horizon provision: F1 applied to its owned taxable income on a copy of the NOL state;
the finalized taxes and the NOL state are not changed by it.

Vintage expiry counts fiscal years, as apply_year does (forecast-year index). A first
stub fiscal year therefore counts as one year - a synthetic, explicitly accepted and
disclosed modelling convention (TD38), not a statement of tax law.
"""
import copy
import datetime as _dt
import math
from dataclasses import dataclass

from ..contracts.hashing import canonical_json, sha256
from ..taxes import CARRYFORWARD, apply_year, opening_state
from .errors import StaleTaxResultError, TaxInputError

STUB_VINTAGE_CONVENTION = 'stub_year_counts_as_vintage_year'


def _num(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def deductions_fingerprint(deductions):
    return sha256(canonical_json({str(k): repr(float(v)) for k, v in sorted(
        ((int(k), v) for k, v in deductions.items()))}))


def settings_fingerprint(settings):
    return sha256(canonical_json(dict(mode=settings.mode, cap=repr(settings.utilization_cap_pct),
                                      expiry=settings.expiry_years,
                                      vintages=[[y, repr(a)] for y, a in settings.opening_vintages])))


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
    nol_opening: float
    nol_used: float
    nol_generated: float
    nol_expired: float
    nol_closing: float                # finalized NOL state after this year (unchanged by
                                      # a provision)


class TaxResult:
    """Annual taxes for one operating allocation, one set of financing deductions and
    one tax-settings record. Immutable and bound to all three."""

    def __init__(self, years, closing_state, conventions, binding):
        object.__setattr__(self, 'years', tuple(years))
        object.__setattr__(self, 'closing_nol_state', tuple(tuple(v) for v in closing_state))
        object.__setattr__(self, 'conventions', tuple(conventions))
        object.__setattr__(self, 'binding', dict(binding))
        object.__setattr__(self, 'fingerprint', sha256(canonical_json(dict(
            binding=binding, years=[[y.fiscal_year, y.status, repr(y.taxes_paid),
                                     repr(y.horizon_tax_provision), repr(y.nol_closing)]
                                    for y in years]))))

    def __setattr__(self, name, value):
        raise AttributeError('TaxResult is immutable')

    def verify_for(self, allocation, deductions, settings):
        """Raise StaleTaxResultError unless this result was computed for exactly these
        inputs. Use before reusing a result (it must never be shared across structures
        whose financing deductions differ)."""
        expected = dict(operating=allocation.fingerprint,
                        deductions=deductions_fingerprint(deductions),
                        settings=settings_fingerprint(settings))
        diff = [k for k, v in expected.items() if self.binding.get(k) != v]
        if diff:
            raise StaleTaxResultError(f'tax result was computed for different {", ".join(diff)}; '
                                      'recompute (taxes depend on financing deductions)')
        return self

    def total_taxes_paid(self):
        return sum(y.taxes_paid for y in self.years)


def compute_annual_taxes(allocation, settings, financing_deductions, time_grid):
    """Annual F1 taxes on the owned fiscal years of `allocation`.

    settings:             credit_engine.taxes.TaxLossSettings (from the unchanged
                          company tax_loss_carryforward block, build_tax_loss)
    financing_deductions: {fiscal year (int or "2027"): amount >= 0} for EVERY owned
                          fiscal year - supplied, fixed inputs in tranche I
    time_grid:            the TimeGrid the allocation was built on
    """
    if allocation.basis.get('time_grid') != time_grid.fingerprint:
        raise TaxInputError('the operating allocation was built on a different time grid')
    if not isinstance(financing_deductions, dict):
        raise TaxInputError('financing_deductions must be a mapping {fiscal year: amount}')
    ded = {}
    for k, v in financing_deductions.items():
        try:
            key = int(k)
        except (TypeError, ValueError):
            raise TaxInputError(f'financing_deductions key {k!r} is not a fiscal year') from None
        if key in ded:
            raise TaxInputError(f'financing_deductions has fiscal year {key} twice')
        if not _num(v) or v < 0:
            raise TaxInputError(f'financing deduction for {key} must be a finite number >= 0, '
                                f'got {v!r}')
        ded[key] = float(v)
    years = [y.fiscal_year for y in allocation.years]
    if sorted(ded) != years:
        raise TaxInputError(f'financing_deductions must cover exactly fiscal years {years}; got '
                            f'{sorted(ded)} (no defaults are inserted)')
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
        finalized = y.owned.end == y.period.end          # the fiscal year ends in the horizon
        if finalized:
            taxes, fields, state = apply_year(settings, state, y.forecast_year, ti,
                                              y.cash_tax_rate)
            paid, provision = taxes, 0.0
            pay_date = y.period.end - _dt.timedelta(days=1)
            closing = fields['nol_closing']
        else:
            taxes, fields, _ = apply_year(settings, copy.deepcopy(state), y.forecast_year, ti,
                                          y.cash_tax_rate)
            paid, provision, pay_date = 0.0, taxes, None
            closing = sum(a for _, a in state)              # finalized state unchanged
            conventions.append(f'{y.fiscal_year}: fiscal year cut by the horizon; noncash horizon '
                               'tax provision on owned taxable income, NOL state not updated')
        out.append(TaxYear(y.fiscal_year, y.forecast_year, y.stub,
                           'finalized' if finalized else 'horizon_provision', pre,
                           ded[y.fiscal_year], ti, y.cash_tax_rate, paid, pay_date, provision,
                           fields['nol_opening'], fields['nol_used'], fields['nol_generated'],
                           fields['nol_expired'], closing))
    binding = dict(operating=allocation.fingerprint, deductions=deductions_fingerprint(ded),
                   settings=settings_fingerprint(settings))
    return TaxResult(out, state, conventions, binding)


class TaxResultCache:
    """A cache that can only return a result for identical operating inputs, financing
    deductions and tax settings. (Operating allocations may be shared across structures;
    tax results may not.)"""

    def __init__(self):
        self._store = {}

    def get_or_compute(self, allocation, settings, financing_deductions, time_grid):
        key = (allocation.fingerprint, deductions_fingerprint(financing_deductions),
               settings_fingerprint(settings))
        if key not in self._store:
            self._store[key] = compute_annual_taxes(allocation, settings, financing_deductions,
                                                    time_grid)
        return self._store[key].verify_for(allocation, financing_deductions, settings)

    def __len__(self):
        return len(self._store)
