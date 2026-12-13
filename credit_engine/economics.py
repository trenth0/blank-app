"""Economic-input records and fingerprints (V0.5).

The ECONOMIC INPUTS of an evaluation are the borrower and market assumptions that
are not contract terms: forecast horizon, company block (opening revenue and cash,
minimum cash, tax-loss settings - F1 tax assumptions are economic inputs, not
contract terms) and the scenario definition (operating forecast, market,
refinancing and recovery assumptions). For a stochastic path set the scenario is
its anchor scenario; the random settings are fingerprinted separately by the path
set (input_fingerprint) and the arrays by path_set_fingerprint.

Standard library only (no NumPy), so deterministic use stays NumPy-free.
"""

def economic_inputs_record(forecast_years, company, scenario):
    return dict(forecast_years=forecast_years, company=company, scenario=scenario)


def economic_inputs_fingerprint(forecast_years, company, scenario):
    from .contracts.hashing import canonical_json, sha256   # lazy: avoids an import cycle
    return sha256(canonical_json(economic_inputs_record(forecast_years, company, scenario)))


def assumptions_economic_fingerprint(prepared_assumptions, scenario_name):
    a = prepared_assumptions
    return economic_inputs_fingerprint(a['forecast_years'], a['company'],
                                       a['scenarios'][scenario_name])


def path_set_economic_fingerprint(path_set):
    inputs = path_set.metadata['inputs']
    return economic_inputs_fingerprint(inputs['forecast_years'], inputs['company'],
                                       inputs['anchor_scenario']['definition'])
