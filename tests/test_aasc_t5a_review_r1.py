"""Reproduction tests for the independent review of AASC Tranche V-A (PR #26, comment 7967994722,
reviewed head 4812c9e), backend part. Written BEFORE the corrections.

R02 package membership: a saved evaluation must agree with the package's ACTUAL recorded joint
    run (every source-run identity field), its dependence approval and marginal provenance, the
    forecast snapshot of the ledger (every baseline operating value and derived level), and the
    REGENERATED operating paths (every mapped stochastic input in path order). Substitute records
    are built here with recomputed fingerprints and replay-consistent content, so that
    restore_record alone accepts them (asserted as a precondition): only the package check can
    refuse them.
R03 package size: explicit serialized size limit equal to the app's upload limit, enforced
    before a record is added and on restore; nothing is truncated.
R04 legacy comparison: the outcome set must match the supplied path set's actual seed, count,
    horizon, input fingerprint, methodology and path order; the basis is recorded.
R05 analytics: NPV populations labelled from the canonical summary, zero-default notes that do
    not cite a nonexistent interval, NPV hurdle counts with zero defined IRRs, loss distribution
    over all N paths.
"""
import copy
import json
import math
import re
import unittest
from pathlib import Path

from credit_engine.aasc.contractual import AascCreditError, evaluate, restore_record
from credit_engine.contracts.hashing import canonical_json, sha256
from tests.test_workspace_aasc_t5a import SET, evaluated_workspace
from workspace.aasc_state import AascError, AascWorkspace

ROOT = Path(__file__).resolve().parent.parent


# ------------------------------------------------------------------ forging helper
def forge(doc, mutate):
    """A self-consistent substitute record: apply ``mutate(content)`` to an exported record, then
    recompute every derived fingerprint and rebuild paths / validation / results by replaying the
    (mutated) recorded inputs through the canonical engine, exactly as restore_record does. The
    result is accepted by restore_record whenever the mutation keeps the manifest internally
    consistent."""
    from credit_engine import forecast
    from credit_engine.aasc.contractual.baseline import baseline_fingerprint
    from credit_engine.aasc.contractual.evaluate import execute
    from credit_engine.aasc.contractual.mapping import MAPPING
    from credit_engine.aasc.contractual.record import _stochastic_inputs, assemble, content_id
    d = json.loads(json.dumps(doc))
    d.pop('evaluation_id')
    mutate(d)
    m = d['manifest']
    m['baseline_fingerprint'] = baseline_fingerprint(m['baseline'])
    m['contract']['economic_inputs_fingerprint'] = m['baseline_fingerprint']
    body = {k: v for k, v in m.items() if k != 'manifest_fingerprint'}
    m['manifest_fingerprint'] = sha256(canonical_json(body))
    inputs = _stochastic_inputs(d['paths'], m)
    B, fin = m['baseline'], m['financing']
    H = B['horizon_years']
    years = [{MAPPING[x]['engine_input']: B['operating'][x][t] for x in MAPPING}
             for t in range(H)]
    paths, validation, results = execute(m, B, fin, lambda k: inputs[k], len(inputs), years,
                                         lambda doc_, name: forecast(doc_, name))
    content = json.loads(canonical_json(assemble(m, paths, validation, results)))
    content['evaluation_id'] = content_id(content)
    return content


def with_evaluation(w, rec_doc):
    """The workspace package of ``w`` with exactly this evaluation document saved."""
    from workspace.aasc_state import fingerprint
    doc = json.loads(json.dumps(w.to_document()))
    doc['contractual_evaluations'] = [rec_doc]
    body = {k: doc[k] for k in doc if k not in ('fingerprint', 'note')}
    doc['fingerprint'] = fingerprint(body)
    return doc


class _Pkg(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.w, cls.jrun, cls.b, cls.cv, cls.rec = evaluated_workspace()
        cls.doc = json.loads(cls.rec.to_json())

    def substitute(self, mutate):
        forged = forge(self.doc, mutate)
        r = restore_record(json.dumps(forged))          # precondition: replay-consistent
        self.assertEqual(r.origin, 'restored')
        return forged, r

    def refused(self, forged, needle):
        with self.assertRaises(AascError) as cm:
            AascWorkspace().restore(with_evaluation(self.w, forged))
        self.assertIn(needle, str(cm.exception))


# ------------------------------------------------------------------ R02 membership
class TestR02Membership(_Pkg):
    def test_genuine_record_restores_historical(self):
        w2 = AascWorkspace()
        w2.restore(with_evaluation(self.w, self.doc))
        self.assertEqual([r.evaluation_id for r in w2.evaluations], [self.rec.evaluation_id])
        self.assertEqual(w2.evaluations[0].origin, 'restored')

    def test_forge_helper_reproduces_a_genuine_record_exactly(self):
        self.assertEqual(forge(self.doc, lambda d: None)['evaluation_id'],
                         self.rec.evaluation_id)

    def test_substitute_seed_is_refused(self):
        def m(d):
            d['manifest']['source_run']['seed'] = self.jrun.record['seed'] + 1
        forged, _ = self.substitute(m)
        self.refused(forged, 'seed')

    def test_substitute_path_count_is_refused(self):
        n = self.jrun.n - 40

        def m(d):
            d['manifest']['source_run']['n_paths'] = n
            d['paths'] = d['paths'][:n]
        forged, _ = self.substitute(m)
        self.refused(forged, 'n_paths')

    def test_substitute_baseline_operating_value_is_refused(self):
        drv = self.doc['manifest']['mapping']['unselected_deterministic'][0]

        def m(d):
            d['manifest']['baseline']['operating'][drv][0] += 0.01
        forged, _ = self.substitute(m)
        self.refused(forged, drv)

    def test_substitute_approval_identity_is_refused(self):
        def m(d):
            d['manifest']['approvals']['dependence']['by'] = 'Mallory'
        forged, _ = self.substitute(m)
        self.refused(forged, 'approval')

    def test_substitute_marginal_provenance_is_refused(self):
        def m(d):
            sr = d['manifest']['source_run']
            sr['marginal_calibrations'][0]['calibration_fingerprint'] = '0' * 64
        forged, _ = self.substitute(m)
        self.refused(forged, 'marginal')

    def test_substitute_stochastic_inputs_are_refused(self):
        drv = self.doc['manifest']['mapping']['stochastic'][0]

        def m(d):
            d['paths'][7]['stochastic_inputs'][drv][0] += 0.001
        forged, _ = self.substitute(m)
        self.refused(forged, 'regenerated')

    def test_substituted_record_cannot_be_saved_either(self):
        drv = self.doc['manifest']['mapping']['stochastic'][0]

        def m(d):
            d['paths'][3]['stochastic_inputs'][drv][1] -= 0.002
        _, r = self.substitute(m)
        before = list(self.w.evaluations)
        with self.assertRaises(AascError):
            self.w.save_evaluation(r)
        self.assertEqual(self.w.evaluations, before)

    def test_membership_does_not_grant_live_authority(self):
        w2 = AascWorkspace()
        w2.restore(with_evaluation(self.w, self.doc))
        r = w2.evaluations[0]
        self.assertEqual(r.provenance['live_source_run'], 'unverified')
        st = r.status(self.jrun, self.w.dependence, self.b, self.cv, SET)
        self.assertEqual(st['status'], 'historical')


# ------------------------------------------------------------------ R03 size limits
class TestR03PackageSize(_Pkg):
    def test_limit_equals_the_app_upload_limit(self):
        from workspace.aasc_state import UPLOAD_LIMIT_BYTES
        # tomllib is Python 3.11+ (CI also runs 3.10): read the [server] maxUploadSize line
        text = (ROOT / '.streamlit' / 'config.toml').read_text()
        server = text.split('[server]', 1)[1].split('\n[', 1)[0]
        mb = int(re.search(r'^\s*maxUploadSize\s*=\s*(\d+)\s*$', server, re.M).group(1))
        self.assertEqual(UPLOAD_LIMIT_BYTES, mb * 1024 * 1024)
        self.assertEqual(AascWorkspace.max_package_bytes, UPLOAD_LIMIT_BYTES)

    def test_package_text_is_the_measured_serialisation(self):
        from workspace.aasc_state import package_text
        text = package_text(self.w.to_document())
        self.assertEqual(self.w.package_bytes(), len(text.encode('utf-8')))

    def test_boundary_and_aggregate_limits_on_save(self):
        w, run, b, cv, rec = evaluated_workspace()
        need = w.package_bytes(extra=[rec])
        w.max_package_bytes = need - 1
        with self.assertRaises(AascError) as cm:
            w.save_evaluation(rec)
        self.assertEqual(w.evaluations, [])                         # nothing added
        msg = str(cm.exception)
        self.assertIn(f'{need:,}', msg)
        self.assertIn('fewer paths', msg)
        w.max_package_bytes = need                                  # inclusive boundary
        w.save_evaluation(rec)
        self.assertEqual(len(w.evaluations), 1)
        from credit_engine.aasc.contractual import evaluate as ev
        from tests.test_aasc_t4_credit import contract, tl
        rec2 = ev(run, w.dependence, b, contract(tl(P=30.0)), SET)
        with self.assertRaises(AascError) as cm:
            w.save_evaluation(rec2)                                 # aggregate exceeds
        self.assertIn('aggregate', str(cm.exception))
        self.assertEqual(len(w.evaluations), 1)
        self.assertLessEqual(w.package_bytes(), w.max_package_bytes)

    def test_oversized_package_is_refused_on_restore_and_reported_for_download(self):
        w, run, b, cv, rec = evaluated_workspace()
        w.save_evaluation(rec)
        doc = json.loads(json.dumps(w.to_document()))
        w2 = AascWorkspace()
        w2.max_package_bytes = w.package_bytes() - 1
        with self.assertRaises(AascError) as cm:
            w2.restore(doc)
        self.assertIn('upload limit', str(cm.exception))
        self.assertIsNone(w2.ledger)                                # atomic
        w.max_package_bytes = w.package_bytes() - 1
        self.assertTrue(w.package_size_problems())


# ------------------------------------------------------------------ R04 legacy binding
class _Outcomes:
    def __init__(self, os_, **meta_changes):
        self.metadata = copy.deepcopy(os_.metadata)
        for path, v in meta_changes.items():
            node = self.metadata
            keys = path.split('__')
            for k in keys[:-1]:
                node = node[k]
            node[keys[-1]] = v
        self.outcomes = list(os_.outcomes)


class TestR04LegacyBinding(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from credit_engine.paths import generate
        from credit_engine.risk.outcome_set import evaluate_contract_outcomes
        from tests.paths_helpers import assumptions, settings
        from tests.test_aasc_t4_credit import Fixture, shipped_contract

        class F(Fixture):
            pass
        F.setUpClass()
        cls.rec = evaluate(F.jr, F.dl, F.b, shipped_contract(), dict(
            terminal_claims='book_value_at_horizon', discount_rate=0.08, hurdle_rate=0.09))
        cls.ps = generate(assumptions(), settings(path_count=60, seed=5))
        cls.ps2 = generate(assumptions(), settings(path_count=60, seed=6))
        cls.os = evaluate_contract_outcomes(cls.ps, shipped_contract())

    def check_refused(self, os_, needle, ps=None):
        from credit_engine.aasc.contractual.legacy import legacy_comparison
        with self.assertRaises(AascCreditError) as cm:
            legacy_comparison(self.rec, os_, ps or self.ps)
        self.assertIn(needle, str(cm.exception))

    def test_contradictory_seed(self):
        self.check_refused(_Outcomes(self.os, path_set__seed=99), 'seed')

    def test_contradictory_input_fingerprint(self):
        self.check_refused(_Outcomes(self.os, path_set__input_fingerprint='0' * 64),
                           'input fingerprint')

    def test_contradictory_methodology(self):
        self.check_refused(_Outcomes(self.os, path_set__methodology_version='V04-PATHS-0'),
                           'methodology')

    def test_contradictory_horizon(self):
        self.check_refused(_Outcomes(self.os, horizon_years=6), 'horizon')

    def test_contradictory_path_count(self):
        self.check_refused(_Outcomes(self.os, path_count=59), 'count')

    def test_outcomes_out_of_path_order(self):
        o = _Outcomes(self.os)
        o.outcomes[0], o.outcomes[1] = o.outcomes[1], o.outcomes[0]
        self.check_refused(o, 'order')

    def test_outcomes_of_another_path_set(self):
        self.check_refused(self.os, 'path set', ps=self.ps2)

    def test_actual_basis_is_recorded(self):
        from credit_engine.aasc.contractual.legacy import legacy_comparison
        c = legacy_comparison(self.rec, self.os, self.ps)
        lg = c['basis']['legacy']
        self.assertEqual((lg['seed'], lg['paths'], lg['horizon'], lg['input_fingerprint']),
                         (5, 60, 7, self.ps.metadata['input_fingerprint']))
        a = c['basis']['aasc']
        self.assertEqual(a['evaluation_id'], self.rec.evaluation_id)
        self.assertEqual(a['settings'], self.rec.manifest['settings'])
        self.assertEqual(c['basis']['contract']['scope_aasc'], c['basis']['contract']['scope_legacy'])


# ------------------------------------------------------------------ R05 analytics
class StandIn:
    """A read-only stand-in with the attributes the analytics read (records are immutable)."""

    def __init__(self, content, origin='restored'):
        from credit_engine.aasc.contractual.record import content_id
        self.manifest, self.paths = content['manifest'], content['paths']
        self.results, self.origin = content['results'], origin
        self.evaluation_id = content_id(content)


def variant(rec, change_paths=None, mapping_stochastic=None):
    from credit_engine.aasc.contractual.record import recompute_results
    c = json.loads(rec.to_json())
    c.pop('evaluation_id')
    for p in c['paths']:
        if change_paths:
            change_paths(p)
    if mapping_stochastic is not None:
        c['manifest']['mapping']['stochastic'] = mapping_stochastic
    c['results']['returns'] = recompute_results(c)['returns']
    return StandIn(c)


def no_root(p):
    p['lender']['irr'] = dict(p['lender']['irr'], status='no_root', irr=None, roots=[],
                              reason='no root')


class TestR05Analytics(_Pkg):
    def test_npv_population_comes_from_the_canonical_summary(self):
        from credit_engine.aasc.contractual.analytics import return_chart_data
        w, run, b, cv, _ = evaluated_workspace()
        rec = evaluate(run, w.dependence, b, cv, dict(SET, terminal_claims='unresolved'))
        r = return_chart_data(rec)
        npv = rec.results['returns']['npv']['value']
        self.assertTrue(r['npv']['conditional'])
        self.assertEqual(r['npv']['label'], npv['label'])
        self.assertIn('CONDITIONAL', r['npv']['label'])
        self.assertEqual(r['npv']['summary'], npv['distribution']['value'])

    def test_zero_defined_irr_still_gives_npv_hurdle_counts(self):
        from credit_engine.aasc.contractual.analytics import hurdle_curve, return_chart_data
        s = variant(self.rec, change_paths=no_root)
        self.assertEqual(s.results['returns']['irr_defined_count'], 0)
        pt = hurdle_curve(s, [0.09])[0]
        self.assertEqual(pt['irr_denominator'], 0)
        self.assertIsNone(pt['irr_share_at_or_above'])
        self.assertEqual(sum(pt['npv'].values()), pt['npv_denominator'])
        self.assertEqual(pt['npv'], s.results['returns']['hurdle']['value']['npv_at_hurdle_counts'])
        self.assertIn('no path has a defined IRR', pt['irr_unavailable'])
        self.assertIn('no_root', return_chart_data(s)['irr']['unavailable'])

    def test_numerical_failure_npv_is_explained(self):
        """The canonical summary reports numerical_failure when a path NPV is not representable
        (inside the validated flow envelope this does not arise at a rate > -1, so the canonical
        unavailable form is injected): the chart data must carry that reason, not values."""
        from credit_engine.aasc.contractual.analytics import return_chart_data
        from credit_engine.aasc.contractual.lender import undefined
        s = variant(self.rec)
        npv = s.results['returns']['npv']['value']
        s.results['returns']['npv'] = dict(
            undefined('numerical_failure: 1 path NPV(s) not representable at this rate'),
            rate=npv['rate'], conditional=npv['conditional'], denominator=npv['denominator'],
            label=npv['label'])
        r = return_chart_data(s)
        self.assertIsNone(r['npv']['values'])
        self.assertIn('numerical_failure', r['npv']['reason'])

    def test_zero_default_notes_do_not_cite_a_nonexistent_interval(self):
        from credit_engine.aasc.contractual.analytics import credit_chart_data
        from tests.test_aasc_t4_credit import contract, tl
        rec = evaluate(self.jrun, self.w.dependence, self.b, contract(tl(P=5.0)), SET)
        c = credit_chart_data(rec)
        self.assertEqual(c['on_default']['denominator'], 0)
        up = c['cumulative_pd'][-1]['upper']
        self.assertIn(f'{100 * up:.2f}%', c['zero_default_note'])
        det = credit_chart_data(variant(rec, mapping_stochastic=[]))
        self.assertNotIn('interval', det['zero_default_note'])
        self.assertIn('deterministic', det['zero_default_note'])
        self.assertIn('no defaulted path', det['on_default']['lgd_note'])

    def test_loss_distribution_over_all_paths(self):
        from credit_engine.aasc.contractual.analytics import credit_chart_data
        c = credit_chart_data(self.rec)
        la = c['loss_all']
        n = len(self.rec.paths)
        self.assertEqual(la['denominator'], n)
        zeros = sum(1 for p in self.rec.paths if p['outcome']['claim_loss'] == 0)
        self.assertEqual(la['zero_loss_paths'], zeros)
        self.assertEqual(len(la['values']), n)
        u = self.rec.results['credit']['unconditional']
        self.assertEqual(la['expected_loss'], u['borrower_expected_loss'])
        self.assertEqual(la['lender_expected_loss'], u['lender_expected_loss'])
        self.assertIn('ALL', la['label'])


if __name__ == '__main__':
    unittest.main()
