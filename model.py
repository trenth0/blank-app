"""Command-line runner for the credit model. All currency figures are USD millions.

    python model.py                       # uses assumptions.json, writes outputs/
    python model.py --input my.json --output my_outputs

The calculations live in the credit_engine package; this file only loads
inputs, runs each scenario, checks reconciliation and writes results.
"""
import argparse
import csv
import json
import sys
from pathlib import Path

from credit_engine import (MODEL_VERSION, AssumptionError, assumption_warnings,
                           build_financing_terms, forecast, load_assumptions,
                           reconciliation_errors, summarize)

__all__ = ['forecast', 'main', 'run']  # `from model import forecast` still works

NOTE = ('Deterministic scenario results for a synthetic borrower. Default flags are '
        'rule-based proxies, not legal defaults or calibrated probabilities of default.')


def run(a, output_dir):
    """Run every scenario, verify reconciliation, write CSVs and summary.json."""
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    financing = build_financing_terms(a)
    summary = {'model_version': MODEL_VERSION, 'note': NOTE, 'scenarios': {}}
    for name, scenario in a['scenarios'].items():
        rows = forecast(a, scenario)
        errors = reconciliation_errors(rows, financing)
        if errors:
            raise RuntimeError(f'Scenario {name!r} failed reconciliation:\n' + '\n'.join(errors))
        with (out / f'{name}.csv').open('w', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=rows[0].keys())
            writer.writeheader()
            writer.writerows(rows)
        summary['scenarios'][name] = summarize(rows)
    (out / 'summary.json').write_text(json.dumps(summary, indent=2) + '\n')
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description='Run the deterministic credit model.')
    parser.add_argument('--input', default='assumptions.json')
    parser.add_argument('--output', default='outputs')
    args = parser.parse_args(argv)
    try:
        a = load_assumptions(args.input)
    except FileNotFoundError:
        print(f'Error: assumptions file not found: {args.input}', file=sys.stderr)
        return 1
    except AssumptionError as exc:
        print(f'Error: {exc}', file=sys.stderr)
        return 1
    for message in assumption_warnings(a):
        print(f'Warning: {message}', file=sys.stderr)
    summary = run(a, args.output)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
