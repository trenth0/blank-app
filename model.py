"""Command-line runner for the credit model. All currency figures are USD millions.

    python model.py                                  # assumptions.json -> outputs/
    python model.py --input my.json --output my_outputs
    python model.py --financing examples/financing_unitranche.json --output outputs/unitranche

--financing replaces only the financing structure (Layer B). The operating
forecasts and market assumptions (Layer A) are taken unchanged from --input,
so results can be compared structure against structure.

The calculations live in the credit_engine package; this file loads inputs,
runs each scenario, checks reconciliation and writes results.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

from credit_engine import (MODEL_VERSION, AssumptionError, assumption_warnings, check_result,
                           forecast, load_assumptions, summarize, validate_financing)

__all__ = ['forecast', 'main', 'run']

NOTE = ('Deterministic scenario results for a synthetic borrower. Default flags are '
        'rule-based proxies, not legal defaults or calibrated probabilities of default.')


def _write_csv(path, rows):
    with path.open('w', newline='') as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)


def run(a, output_dir, financing=None):
    """Run every scenario, verify reconciliation, write CSVs and summary.json."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    summary = {'model_version': MODEL_VERSION, 'note': NOTE,
               'financing_source': 'override' if financing is not None else 'input file',
               'scenarios': {}}
    for name in a['scenarios']:
        result = forecast(a, name, financing=financing)
        errors = check_result(a, result, financing=financing)
        if errors:
            raise RuntimeError(f'Scenario {name!r} failed reconciliation:\n' + '\n'.join(errors))
        _write_csv(out / f'{name}.csv', result.rows)
        _write_csv(out / f'{name}_facilities.csv', result.facility_rows)
        summary['scenarios'][name] = summarize(result)
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description='Run the deterministic credit model.')
    parser.add_argument('--input', default='assumptions.json')
    parser.add_argument('--output', default='outputs')
    parser.add_argument('--financing', help='JSON file with an alternative "financing" block')
    args = parser.parse_args(argv)
    try:
        a = load_assumptions(args.input)
        financing = None
        if args.financing:
            data = json.loads(Path(args.financing).read_text())
            financing = data.get('financing', data) if isinstance(data, dict) else data
            validate_financing(financing, a['forecast_years'])
    except FileNotFoundError as exc:
        print(f'Error: file not found: {exc.filename}', file=sys.stderr)
        return 1
    except json.JSONDecodeError as exc:
        print(f'Error: {args.financing} is not valid JSON: {exc}', file=sys.stderr)
        return 1
    except AssumptionError as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    for message in assumption_warnings(a):
        print(f'Warning: {message}', file=sys.stderr)
    summary = run(a, args.output, financing)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
