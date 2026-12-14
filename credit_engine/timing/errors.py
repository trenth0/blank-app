"""Errors raised by the V065 timing package."""
from .calendar import TimingError  # noqa: F401  (re-exported)


class TimingValidationError(ValueError):
    """A timing document or time-grid block is malformed. `.errors` lists every problem.
    No acknowledgement can bypass an invalid document."""

    def __init__(self, errors, what='timing input'):
        self.errors = list(errors)
        super().__init__(f'invalid {what}:\n  - ' + '\n  - '.join(self.errors))


class TimingRefusal(ValueError):
    """Valid input that cannot be represented faithfully (missing or unsupported terms,
    inadequate grid) and was not acknowledged as a partial illustration."""

    def __init__(self, reasons):
        self.reasons = list(reasons)
        super().__init__('refused:\n  - ' + '\n  - '.join(self.reasons))


class SubannualExecutionUnavailable(RuntimeError):
    """The subannual (dated) debt engine does not exist: tranche II of V065-TIME is not
    approved. Raised whenever anything would execute debt mechanics on a subannual grid."""


class OperatingInputError(ValueError):
    """Subannual operating inputs conflict with the annual assumptions or are invalid."""

    def __init__(self, errors):
        self.errors = list(errors)
        super().__init__('operating inputs rejected:\n  - ' + '\n  - '.join(self.errors))


class UndefinedMetricError(ValueError):
    """An undefined measure was used as a number (it never silently becomes zero)."""


class TaxInputError(ValueError):
    """Invalid or unsupported tax inputs (e.g. instalments, missing financing deductions)."""


class StaleTaxResultError(ValueError):
    """A tax result was reused with financing deductions or inputs it was not computed for."""


class IdentityMismatchError(ValueError):
    """An object was combined with inputs other than the ones its fingerprint binds (e.g.
    an operating allocation aggregated on a different time grid), or its content no
    longer matches its fingerprint."""
