"""V0.6 correction cycle 1 (V06-R01, V06-R02): identity of an attribution and its binding
to the comparison it is attached to.

An attribution is only meaningful for the exact baseline, alternative, verified path
set, economic inputs, execution basis and settings it was computed for. `attribute()`
records that identity in `result['basis']` and fingerprints the whole result;
`compare_outcomes()` refuses to attach an attribution unless every element of the
basis matches the comparison it is being attached to, and unless the attribution
totals reproduce the comparison's borrower and lender expected-loss differences.

Scope of the guarantee: this prevents ACCIDENTAL mismatches at composition (another
loan, seed, economic case, alternative, settings, a swapped baseline and alternative,
an edited result). It is an integrity check, not authentication: a deliberately
rewritten file with a recomputed fingerprint is outside this protection.

Semantic identity of the alternative. The full change set is rebuilt from the baseline
through the change-request machinery, so its version provenance (change log, version
number, dependency ids) can legitimately differ from a separately built alternative.
Identity is therefore established by: contract id; terms fingerprint; the execution
identity of the evaluation (scope, acknowledgements, resolved-dependency kind, method
and assumption); and bit-for-bit equality of the per-path outcome vectors on the same
verified paths.
"""
from ..contracts.hashing import canonical_json, sha256
from .paired import RECONCILE_RTOL, _close, vectors

ATTRIBUTION_FORMAT = 'V06-ATTRIBUTION-1'
ATTRIBUTION_METHODOLOGY_VERSION = 'V06-ATTR-1'
ATTRIBUTION_SETTINGS = ('confidence', 'rare_event_threshold')


def outcome_vector_fingerprint(os_):
    """Fingerprint of the per-path results an attribution depends on."""
    v = vectors(os_)
    return sha256(canonical_json(dict(
        path_ids=[o.path_id for o in os_.outcomes], default=v['default'], year=v['year'],
        lender_loss=v['lender_loss'], borrower_loss=v['borrower_loss'])))


def execution_identity(trace):
    """Execution basis of an evaluation, independent of version-provenance details."""
    resolved = sorted((r['kind'], r['method'], r.get('assumption') or '')
                      for r in trace['resolved_dependencies'])
    return dict(contract_id=trace['contract_id'],
                contract_schema_version=trace['contract_schema_version'],
                terms_fingerprint=trace['terms_fingerprint'],
                evaluation_scope=trace['evaluation_scope'],
                scope_limitations=list(trace['scope_limitations']),
                acknowledgements=dict(trace['acknowledgements']),
                unexecuted_covenants=list(trace['unexecuted_covenants']),
                acknowledged_dependencies=list(trace['acknowledged_dependencies']),
                resolved_dependencies=[list(r) for r in resolved],
                engine_model_version=trace['engine_model_version'],
                economic_inputs_fingerprint=trace.get('economic_inputs_fingerprint'))


def execution_identity_digest(trace):
    return sha256(canonical_json(execution_identity(trace)))


def attribution_fingerprint(result):
    return sha256(canonical_json({k: v for k, v in result.items() if k != 'fingerprint'}))


def attribution_settings(s):
    return {k: s[k] for k in ATTRIBUTION_SETTINGS}


def _expect(problems, what, got, want):
    if got != want:
        problems.append(f'{what} differs (attribution: {got!r}; comparison: {want!r})')


def attribution_problems(att, baseline, alt, side, settings, metrics):
    """Every reason `att` cannot be attached to the comparison of baseline -> alt."""
    if not isinstance(att, dict) or att.get('format') != ATTRIBUTION_FORMAT:
        return [f'not an attribution result of format {ATTRIBUTION_FORMAT} (use attribute())']
    if att.get('fingerprint') != attribution_fingerprint(att):
        return ['attribution fingerprint does not match its content (changed or corrupted)']
    b = att.get('basis')
    if not isinstance(b, dict):
        return ['attribution has no basis record']
    p = []
    _expect(p, 'attribution methodology version', b.get('methodology_version'),
            ATTRIBUTION_METHODOLOGY_VERSION)
    bm, am = baseline.metadata, alt.metadata
    bc, ac = bm['contract'], am['contract']
    _expect(p, 'verified path set fingerprint', b.get('path_set', {}).get('path_set_fingerprint'),
            bm['path_set']['path_set_fingerprint'])
    _expect(p, 'path-set input fingerprint', b.get('path_set', {}).get('input_fingerprint'),
            bm['path_set']['input_fingerprint'])
    _expect(p, 'path seed', b.get('path_set', {}).get('seed'), bm['path_set']['seed'])
    _expect(p, 'path count', b.get('path_set', {}).get('path_count'), bm['path_count'])
    _expect(p, 'economic inputs (baseline)', b.get('economic_inputs_fingerprint'),
            bm['economic_inputs_fingerprint'])
    _expect(p, 'economic inputs (alternative)', b.get('economic_inputs_fingerprint'),
            am['economic_inputs_fingerprint'])
    _expect(p, 'model/methodology versions', b.get('versions'), dict(
        outcome_format=bm['format_version'], risk_methodology=bm['risk_methodology_version'],
        engine_model=bm['engine_model_version'], paths_methodology=bm['path_set']['methodology_version']))
    _expect(p, 'attribution settings', b.get('settings'), attribution_settings(settings))
    _expect(p, 'covenant acknowledgement', b.get('acknowledgements'),
            dict(unexecuted_covenants=bc['acknowledgements']['unexecuted_covenants'],
                 dependencies=False))
    _expect(p, 'alternative dependency acknowledgement',
            ac['acknowledgements']['dependencies'], False)
    base, alt_b = b.get('baseline', {}), b.get('alternative', {})
    _expect(p, 'baseline contract id', base.get('contract_id'), bc['contract_id'])
    _expect(p, 'baseline version fingerprint', base.get('version_fingerprint'), bc['version_fingerprint'])
    _expect(p, 'baseline terms fingerprint', base.get('terms_fingerprint'), bc['terms_fingerprint'])
    _expect(p, 'baseline outcome set', base.get('outcome_set_fingerprint'), baseline.set_fingerprint)
    _expect(p, 'baseline execution basis', base.get('execution_identity_digest'),
            execution_identity_digest(bc))
    _expect(p, 'baseline per-path outcomes', base.get('outcome_vector_fingerprint'),
            outcome_vector_fingerprint(baseline))
    _expect(p, 'alternative contract id', alt_b.get('contract_id'), ac['contract_id'])
    _expect(p, 'alternative terms fingerprint', alt_b.get('terms_fingerprint'), ac['terms_fingerprint'])
    _expect(p, 'alternative evaluation scope', alt_b.get('evaluation_scope'), ac['evaluation_scope'])
    _expect(p, 'alternative execution basis', alt_b.get('execution_identity_digest'),
            execution_identity_digest(ac))
    _expect(p, 'alternative per-path outcomes', alt_b.get('outcome_vector_fingerprint'),
            outcome_vector_fingerprint(alt))
    for level in ('lender', 'borrower'):
        total = att.get(level, {}).get('total', {}).get('estimate')
        delta = metrics[level]['expected_loss']['delta']
        if total is None or not _close(total, delta, RECONCILE_RTOL):
            p.append(f'{level} attribution total {total!r} does not reconcile with the comparison '
                     f'expected-loss difference {delta!r}')
    return p
