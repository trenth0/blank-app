"""V0.6.5 standardized comparison output: V06-COMPARISON-1.

compare_outcomes(baseline, alternatives, labels, settings, attributions) assembles one
JSON-able document for the future dashboard and AI agent (read-only consumers: they
display and explain these numbers, never compute them). Stable keys; undefined values
are {"value": null, "reason": code}; every document carries its own fingerprint.

Document layout (docs/METHODOLOGY.md section 15):
  format, label, perspective, multiple_comparison_note
  basis            comparison_basis(): versions, path set, scope, sides (kinds, eligibility)
  settings, decisions_in_force
  alternatives[]   label, kind, contract_relation, scope, attribution_eligible,
                   metrics (lender first, borrower alongside; Δ and reconciliation),
                   migration (borrower; lender exposure and loss-positive tables in metrics),
                   decomposition {lender, borrower} x {path_level, portfolio_shapley},
                   uncertainty {expected_loss, expected_principal_loss, frequencies},
                   incremental_loss_distribution {lender, borrower},
                   economic_loss (only with matching F6 settings), attribution (optional)
  bootstrap        shared-index paired bootstrap intervals for every alternative
  fingerprints     comparison, settings
"""
import json
from pathlib import Path

from ..contracts.hashing import canonical_json, sha256
from ..risk.aggregate import undefined, value
from ..risk.discount import path_economic_loss
from ..risk.discount import economic_loss as v05_economic_loss
from .basis import ComparisonRefused, comparison_basis
from .binding import attribution_problems
from .paired import (ComparisonInternalError, LEVELS, RECONCILE_RTOL, _close, paired_metrics,
                     path_level_decomposition, portfolio_shapley)
from .uncertainty import (MARGINAL_NOTE, incremental_distribution, paired_bootstrap,
                          paired_frequency, paired_mean, validate_comparison_settings)

FORMAT = 'V06-COMPARISON-1'
COMPARISON_METHODOLOGY_VERSION = 'V06-COMPARE-1'
LABEL = ('Model-implied, uncalibrated and horizon-limited paired comparison of financing '
         'structures on identical simulated paths under stated synthetic assumptions. NOT a '
         'forecast of real-world risk reduction, a rating or a recommendation.')
PERSPECTIVE = ('Lender economics are the primary perspective; borrower economics are always '
               'reported alongside (V6-D8).')
DECISIONS = ('V6-D1', 'V6-D2', 'V6-D3', 'V6-D4', 'V6-D5', 'V6-D6', 'V6-D7', 'V6-D8', 'V6-D9',
             'V6-D10', 'V6-D11')


class ComparisonFileError(ValueError):
    pass


def _economic_vectors(os_, s):
    delay, rate = s['recovery_delay_years'], s['discount_rate']
    out = {f'{lvl}_{k}': [] for lvl in LEVELS for k in ('at_default', 'pv')}
    for o in os_.outcomes:
        for lvl, ead, rec in (('lender', o.lender_ead, o.lender_recovery_value),
                              ('borrower', o.borrower_ead, o.recovery_value)):
            if o.defaulted:
                _, l_d, l_0 = path_economic_loss(ead, rec, o.default_year, delay, rate)
            else:
                l_d = l_0 = 0.0
            out[f'{lvl}_at_default'].append(l_d)
            out[f'{lvl}_pv'].append(l_0)
    return out


def _economic(os_a, os_b, s, conf, thr, det, identical, k, bonf):
    ea, eb = _economic_vectors(os_a, s), _economic_vectors(os_b, s)
    ra, rb = v05_economic_loss(os_a, s), v05_economic_loss(os_b, s)
    out = dict(settings=dict(s))
    for lvl in LEVELS:
        res = {}
        for key, ref in (('at_default', 'expected_economic_loss_at_default'),
                         ('pv', 'expected_pv_economic_loss')):
            st = paired_mean(ea[f'{lvl}_{key}'], eb[f'{lvl}_{key}'], conf, thr, det, identical, k, bonf)
            if not _close(st['estimate'], rb[lvl][ref] - ra[lvl][ref], 1e-10):
                raise ComparisonInternalError(f'{lvl} economic {key} ΔEL does not reconcile with V0.5')
            res[f'delta_expected_economic_loss_{key}'] = st
        out[lvl] = res
    return out


def compare_outcomes(baseline, alternatives, labels=None, settings=None, attributions=None):
    """V06-COMPARISON-1 document for a baseline OutcomeSet and alternative OutcomeSets."""
    s = validate_comparison_settings(settings)
    basis = comparison_basis(baseline, alternatives, labels)
    labels = [side['label'] for side in basis['sides'][1:]]
    attributions = dict(attributions or {})
    unknown = set(attributions) - set(labels)
    if unknown:
        raise ValueError(f'attributions given for unknown alternatives: {sorted(unknown)}')
    conf, thr, bonf = s['confidence'], s['rare_event_threshold'], s['bonferroni']
    det = basis['deterministic_sample']
    k = len(alternatives)
    entries, vecs_b = [], []
    for side, alt in zip(basis['sides'][1:], alternatives):
        identical = side['kind'] == 'identical'
        metrics, va, vb, ga, gb = paired_metrics(baseline, alt)
        vecs_b.append(vb)
        unc = dict(expected_loss={}, expected_principal_loss={}, frequencies={})
        for lvl in LEVELS:
            unc['expected_loss'][lvl] = paired_mean(va[f'{lvl}_loss'], vb[f'{lvl}_loss'], conf, thr,
                                                    det, identical, k, bonf)
            unc['expected_principal_loss'][lvl] = paired_mean(
                va[f'{lvl}_ploss'], vb[f'{lvl}_ploss'], conf, thr, det, identical, k, bonf)
            if not _close(unc['expected_loss'][lvl]['estimate'], metrics[lvl]['expected_loss']['delta'],
                          RECONCILE_RTOL):
                raise ComparisonInternalError('paired ΔEL statistics do not match the paired metrics')
        unc['frequencies'] = dict(
            lender_exposed_at_default=paired_frequency(
                metrics['lender']['exposed_at_default_frequency']['migration'], conf, thr, det, identical, k, bonf),
            lender_loss_positive=paired_frequency(
                metrics['lender']['loss_positive_frequency']['migration'], conf, thr, det, identical, k, bonf),
            borrower_default=paired_frequency(metrics['borrower_migration']['table'], conf, thr, det,
                                              identical, k, bonf))
        entry = dict(
            label=side['label'], kind=side['kind'], contract_relation=side['contract_relation'],
            attribution_eligible=side['attribution_eligible'],
            attribution_note=side.get('attribution_note'),
            contract=dict(contract_id=side['contract_id'], version=side['contract_version'],
                          terms_fingerprint=side['terms_fingerprint'],
                          version_fingerprint=side['version_fingerprint']),
            scope=dict(evaluation_scope=side['evaluation_scope'],
                       limitations=side['scope_limitations']),
            metrics=metrics, migration=metrics['borrower_migration'],
            decomposition={lvl: dict(path_level=path_level_decomposition(va, vb, lvl),
                                     portfolio_shapley=portfolio_shapley(ga, gb, lvl)) for lvl in LEVELS},
            uncertainty=unc,
            incremental_loss_distribution={lvl: incremental_distribution(
                va[f'{lvl}_loss'], vb[f'{lvl}_loss'], conf, thr, det, identical) for lvl in LEVELS})
        if 'economic_loss' in s:
            entry['economic_loss'] = _economic(baseline, alt, s['economic_loss'], conf, thr, det,
                                               identical, k, bonf)
        if side['label'] in attributions:
            if not side['attribution_eligible']:
                raise ValueError(f'{side["label"]}: attribution is only defined for a pure contractual '
                                 f'change of the same contract ({side.get("attribution_note")})')
            problems = attribution_problems(attributions[side['label']], baseline, alt, side, s, metrics)
            if problems:
                raise ComparisonRefused([f'{side["label"]}: attribution does not belong to this '
                                         f'comparison: {x}' for x in problems])
            entry['attribution'] = attributions[side['label']]
        entries.append(entry)
    seed = s['bootstrap_seed'] if s['bootstrap_seed'] is not None else basis['seed']
    if det:
        boot = undefined('deterministic_sample')
    else:
        b = paired_bootstrap(vectors_of(baseline), vecs_b, seed, s, labels,
                             identical=[e['kind'] == 'identical' for e in entries])
        b.pop('marginal_resample_means')
        boot = value(b)
    meta = baseline.metadata
    doc = dict(format=FORMAT, comparison_methodology_version=COMPARISON_METHODOLOGY_VERSION,
               label=LABEL, perspective=PERSPECTIVE,
               multiple_comparison_note=MARGINAL_NOTE + (' Bonferroni-adjusted intervals are also '
                                                         f'given for the family of {k} alternatives.'
                                                         if bonf and k > 1 else ''),
               basis=basis, settings=s,
               decisions_in_force=dict(comparison=list(DECISIONS),
                                       risk=meta['decisions_in_force']),
               alternatives=entries, bootstrap=boot)
    doc['fingerprints'] = dict(settings=sha256(canonical_json(s)),
                               comparison=sha256(canonical_json(doc)))
    return doc


def vectors_of(os_):
    from .paired import vectors
    return vectors(os_)


REQUIRED = ('format', 'comparison_methodology_version', 'label', 'basis', 'settings',
            'alternatives', 'bootstrap', 'fingerprints')


def comparison_problems(doc):
    if not isinstance(doc, dict):
        return ['comparison document must be an object']
    p = [f'missing {k!r}' for k in REQUIRED if k not in doc]
    if p:
        return p
    if doc['format'] != FORMAT:
        p.append(f'unsupported format {doc["format"]!r}')
    if doc['comparison_methodology_version'] != COMPARISON_METHODOLOGY_VERSION:
        p.append('unsupported comparison methodology version (re-run the comparison, V6-D4)')
    body = {k: v for k, v in doc.items() if k != 'fingerprints'}
    fp = doc['fingerprints']
    if not isinstance(fp, dict) or fp.get('comparison') != sha256(canonical_json(body)):
        p.append('comparison fingerprint does not match the document (changed or corrupted)')
    elif fp.get('settings') != sha256(canonical_json(doc['settings'])):
        p.append('settings fingerprint does not match')
    return p


def save_comparison(doc, path):
    problems = comparison_problems(doc)
    if problems:
        raise ComparisonFileError('; '.join(problems))
    Path(path).write_text(json.dumps(doc, sort_keys=True, indent=1) + '\n')
    return Path(path)


def load_comparison(path):
    try:
        doc = json.loads(Path(path).read_text())
    except (OSError, ValueError) as exc:
        raise ComparisonFileError(f'cannot read comparison file: {exc!r}') from None
    problems = comparison_problems(doc)
    if problems:
        raise ComparisonFileError('; '.join(problems))
    return doc
