"""Financial decisions and conventions in force, disclosed with every risk result.

The text is a summary; DECISIONS.md and docs/METHODOLOGY.md are authoritative.
"""

RISK_METHODOLOGY_VERSION = 'V05-RISK-1'

# V0.5.1 results were labelled development results until F1 and F2 were integrated
# (owner instruction). F1 (V0.5.2) and F2 (V0.5.3) are now integrated.
RESULT_STATUS = ('V0.5 result: F1 tax-loss settings and F2 borrowing availability integrated as '
                 'specified in the economic inputs and contract; open conventions F3-F5, F7 and '
                 'K1-K7 apply (see open_conventions)')

MODEL_IMPLIED_LABEL = ('Model-implied simulated results for a synthetic borrower under stated '
                       'assumptions. NOT calibrated probabilities of default, ratings, or forecasts.')

APPROVED = {
    'F1': 'Tax losses: configurable carryforward with explicit legacy mode (V0.5.2). Interest '
          'deductibility limits and PIK tax timing deferred (PIK deducted when accrued).',
    'F2': 'Borrowing availability: full commitment, annual borrowing-limit schedules and metric '
          'draw stops on prior year-end information (V0.5.3). Mandatory prepayments, borrowing '
          'bases, collateral eligibility and covenant-linked draw stops unsupported (refused).',
    'F6': 'Nominal loss primary; optional economic loss with analyst recovery delay and fixed '
          'discount rate (V0.5.5). Dated recovery cash flows and floating-rate discounting deferred.',
    'R1': 'Revolver PIK refused (temporary supported-feature limitation); term-loan PIK supported.',
    'C1-C8': 'Contract-layer conventions (provisional): unsupported terms refused, never '
             'approximated; partial-contract illustrations labelled.',
}

OPEN_CONVENTIONS = {
    'F3': 'No term-out of a non-renewed revolver: repaid from cash or renewal only.',
    'F4': 'Renewal availability is facility-level, not scenario-dependent.',
    'F5': 'Replacement debt in a partial closing inherits the replaced rank and floor; market spread; no fees.',
    'F7': 'Refinancing coverage test applies the replacement rate to all debt.',
    'K1-K7': 'Contractual PIK variants other than term-loan scheduled PIK are refused.',
}

REPORTING_CONVENTIONS = {
    'default_definition': 'Proxy default: first payment default or maturity default (no covenant '
                          'defaults before V0.7). Paths stop at the first default (no cures).',
    'horizon': 'Frequencies are horizon-limited to the path-set forecast years; later defaults '
               'are not observed.',
    'ead': 'Drawn principal (incl. capitalised PIK and unpaid principal) + unpaid cash interest '
           'and fees at the default year-end; undrawn commitments are not exposure.',
    'loss': 'Nominal claim loss = EAD - recovery; principal loss applies recoveries to principal '
            'first; recovery valued in the default year (no delay) unless economic loss is enabled.',
    'lender': 'Lender amounts = lender share x facility amounts. A lender repaid before the '
              'borrower default has no exposure; participation in a replacement facility is a '
              'new investment.',
    'lender_hazard': 'Deferred: the annual engine cannot place intra-year exits and replacement '
                     'entries, so an exposure-at-risk denominator is not established.',
}


def decisions_in_force(tax_mode):
    return dict(risk_methodology_version=RISK_METHODOLOGY_VERSION, approved=APPROVED,
                open_conventions=OPEN_CONVENTIONS, reporting_conventions=REPORTING_CONVENTIONS,
                tax_loss_mode=tax_mode)
