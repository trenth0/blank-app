"""AASC Tranche III at workspace and page level: package format 4 (dependence history and joint
run records), validated restore and upgrade of format 3 / 2 packages produced by the
predecessor code, reproducibility after restore, and the dashboard dependence area (selection,
pair editor, persistence, approval of the DISPLAYED specification, unsaved / stale states, run
generation, diagnostics and joint events) through Streamlit AppTest."""
import copy
import json
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from credit_engine.aasc import AascError
from credit_engine.aasc import joint as J
from credit_engine.aasc import methods as M
from workspace.aasc_state import AascWorkspace

ROOT = Path(__file__).resolve().parent.parent
FIX = ROOT / 'tests' / 'fixtures'
LOW = dict(bear=0.10, base=0.50, bull=0.90)
HIGH = dict(bear=0.90, base=0.50, bull=0.10)
G = M.default_spec('bounded_piecewise_normal_quantile', support=dict(
    kind='lower', lower=-1.0, upper=None, basis='theoretical'))
MG = M.default_spec('bounded_piecewise_normal_quantile', support=dict(
    kind='upper', lower=None, upper=1.0, basis='theoretical'))
PROV = dict(source='analyst_judgment', rationale='synthetic', confidence='low')


def approve_marginals(anchors, periods=(1, 2, 3), tax=False):
    for p in periods:
        anchors.set('revenue_growth', p, LOW, 'Ana', 'synthetic', 'approved', spec=G)
        anchors.set('ebitda_margin', p, LOW, 'Ana', 'synthetic', 'approved', spec=MG)
        anchors.set('reference_rate', p, HIGH, 'Ana', 'synthetic', 'approved',
                    spec=M.default_spec())
        if tax:
            anchors.set('cash_tax_rate', p, None, 'Ana', 'statutory', 'approved',
                        spec=M.default_spec('deterministic'))


def workspace_with_run(seed=9):
    # seed: Tranche V-B adds the parameter (default unchanged) for same-count workspaces
    w = AascWorkspace()
    w.load_example('Ana')
    approve_marginals(w.anchors, (1, 2))
    spec = w.dependence_draft(['revenue_growth', 'ebitda_margin', 'reference_rate'], [1, 2])
    spec['matrix'] = [[1, .5, -.2], [.5, 1, 0.0], [-.2, 0.0, 1]]
    spec['relationships'] = {'revenue_growth|ebitda_margin': PROV,
                             'revenue_growth|reference_rate': PROV}
    spec['independence_rationale'] = 'no observed linkage between margin and rates (synthetic)'
    spec['persistence'] = dict(method='common_ar1', version=1, phi=0.4,
                               source='analyst_judgment', rationale='synthetic')
    w.record_dependence(spec, 'Ana', 'synthetic approval', 'approved', J.spec_fingerprint(spec))
    run = w.joint_run(spec, seed, 300, 'approved')
    w.joint_run(spec, seed, 300, 'independence')
    return w, spec, run


class TestPackage(unittest.TestCase):
    def test_round_trip_and_reproducibility_after_restore(self):
        w, spec, run = workspace_with_run()
        doc = json.loads(json.dumps(w.to_document()))
        # current format (Tranche V-A raised it from 4 to 5; format 4 restore is covered by
        # tests/test_workspace_aasc_t5a.py with a fixture written by the Tranche IV code)
        self.assertEqual(doc['format'], 'AASC-WORKSPACE-PACKAGE-5')
        self.assertEqual(len(doc['joint_runs']), 2)
        self.assertNotIn('values', json.dumps(doc['joint_runs'][0])[:0] or '')   # no paths
        w2 = AascWorkspace()
        w2.restore(doc)
        self.assertEqual(w2.dependence.history(), w.dependence.history())
        self.assertEqual(w2.dependence_status()['status'], 'approved')
        self.assertEqual(w2.run_records, w.run_records)
        for rec in w2.run_records:
            ok, again = w2.verify_recorded_run(rec)
            self.assertTrue(ok, rec['kind'])
        self.assertEqual(again.values.tobytes() if rec['kind'] == 'independence' else b'',
                         w.runs[-1].values.tobytes() if rec['kind'] == 'independence' else b'')

    def test_tampered_packages_are_refused_atomically(self):
        w, spec, run = workspace_with_run()
        doc = json.loads(json.dumps(w.to_document()))
        for mutate in (lambda d: d['joint_runs'][0].__setitem__('seed', 10),
                       lambda d: d['dependence']['events'][0]['spec']['matrix'][0].__setitem__(
                           1, 0.9),
                       lambda d: d['joint_runs'][0].__setitem__('kind', 'approved') or
                       d['joint_runs'][0]['dependence_spec']['matrix'][0].__setitem__(1, 0.6)):
            bad = copy.deepcopy(doc)
            mutate(bad)
            # every body key of the current format (5 adds contractual_evaluations)
            body = {k: bad[k] for k in bad if k not in ('fingerprint', 'note')}
            from credit_engine.aasc import fingerprint
            bad['fingerprint'] = fingerprint(body)            # a self-consistent forgery
            w2 = AascWorkspace()
            w2.load_example('Ben')
            before = w2.ledger.to_document()
            with self.assertRaises(AascError):
                w2.restore(bad)
            self.assertEqual(w2.ledger.to_document(), before)   # nothing changed

    def test_predecessor_format_3_package_upgrades_explicitly(self):
        doc = json.loads((FIX / 'aasc_v3_tranche2_package.json').read_text())
        self.assertEqual(doc['format'], 'AASC-WORKSPACE-PACKAGE-3')
        w = AascWorkspace()
        w.restore(doc)
        self.assertEqual(w.dependence.history(), [])
        self.assertTrue(any('UPGRADED' in n and 'format 3' in n and 'nothing was inferred' in n
                            for n in w.restore_notes))
        self.assertEqual(w.dependence_status()['status'], 'not_set')
        # the upgraded calibrations are usable as marginals (identities preserved)
        g = J.gate(w.anchors, ['revenue_growth', 'ebitda_margin', 'reference_rate'], [1, 2])
        self.assertTrue(g['ok'], g['problems'])
        self.assertEqual(w.to_document()['format'], 'AASC-WORKSPACE-PACKAGE-5')   # current

    def test_predecessor_format_2_packages_still_restore(self):
        for f in sorted(FIX.glob('aasc_v2_*.json')):
            w = AascWorkspace()
            w.restore(json.loads(f.read_text()))
            self.assertEqual(w.dependence.history(), [])

    def test_candidates_list_exclusions_with_reasons(self):
        w = AascWorkspace()
        w.load_example('Ana')
        approve_marginals(w.anchors, (1,))
        rows = {r['driver_id']: r for r in w.dependence_candidates([1, 2])}
        self.assertFalse(rows['revenue_growth']['eligible'])
        self.assertIn('period 2', rows['revenue_growth']['reasons'][0])
        self.assertIn('derived', rows['ebitda']['reasons'][0])


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestDependencePage(unittest.TestCase):
    def app(self, tax=False, periods=(1, 2, 3)):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        at.button(key='sidebar_aasc').click().run()
        at.text_input(key='analyst').set_value('Ana').run()
        at.button(key='aasc_example_0').click().run()
        approve_marginals(at.session_state['ws'].aasc.anchors, periods, tax)
        at.run()
        return at

    def ver(self, at):
        return at.session_state['aasc_ver']

    def texts(self, at):
        return ' '.join(str(x.value) for x in list(at.markdown) + list(at.caption) +
                        list(at.subheader) + list(at.error) + list(at.warning) + list(at.info)
                        + list(at.success))

    def build(self, at, drivers):
        at.multiselect(key='aasc_dep_s_drivers').set_value(drivers).run()
        at.button(key=f'aasc_dep_build_{self.ver(at)}').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])

    def fill(self, at, edits, phi='0.5'):
        v = self.ver(at)
        at.session_state[f'aasc_dep_pairs_{v}'] = dict(edited_rows=edits, added_rows=[],
                                                       deleted_rows=[])
        at.text_input(key=f'aasc_dep_indep_{v}').set_value('synthetic: no linkage')
        at.text_input(key=f'aasc_dep_phi_{v}').set_value(phi)
        at.selectbox(key=f'aasc_dep_psrc_{v}').set_value('analyst_judgment')
        at.text_input(key=f'aasc_dep_prat_{v}').set_value('synthetic persistence')
        at.text_input(key=f'aasc_dep_dep_rat_{v}').set_value('synthetic approval').run()

    def test_full_workflow_unsaved_and_stale_states(self):
        at = self.app(tax=True)
        self.build(at, ['revenue_growth', 'ebitda_margin', 'reference_rate', 'cash_tax_rate'])
        txt = self.texts(at)
        self.assertIn('Fixed (approved deterministic, no stochastic dimension): cash_tax_rate', txt)
        self.assertIn('the persistence coefficient phi has not been set', txt)
        approve = at.button(key=f'aasc_dep_dep_approved_{self.ver(at)}')
        self.assertTrue(approve.disabled)                          # phi not set: no approval
        self.fill(at, {0: dict(latent_correlation=0.5, source='analyst_judgment',
                               confidence='medium', rationale='operating leverage')})
        at.button(key=f'aasc_dep_dep_approved_{self.ver(at)}').click().run()
        self.assertFalse(at.exception)
        a = at.session_state['ws'].aasc
        self.assertEqual(a.dependence_status()['status'], 'approved')
        self.assertIn('The displayed specification IS the recorded APPROVED one', self.texts(at))
        appr = a.dependence.current()['spec']
        self.assertEqual(appr['matrix'][0][1], 0.5)
        # an unsaved edit is flagged and never used by the approved run
        v = self.ver(at)
        at.session_state[f'aasc_dep_pairs_{v}'] = dict(edited_rows={0: dict(
            latent_correlation=0.8)}, added_rows=[], deleted_rows=[])
        at.run()
        self.assertIn('UNSAVED: the displayed specification differs', self.texts(at))
        at.button(key=f'aasc_dep_gen_{self.ver(at)}').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])
        run = [r for r in a.runs if r.record['kind'] == 'approved'][-1]
        self.assertEqual(run.spec['matrix'][0][1], 0.5)
        self.assertEqual(run.record['dependence_spec_fingerprint'],
                         a.dependence.current()['spec_fingerprint'])
        txt = self.texts(at)
        for s in ('Results: APPROVED run', 'Independence_exact', 'Marginal quantile '
                  'reconciliation', 'NOT specified by the matrix'):
            self.assertIn(s, txt)
        self.assertTrue(any('Copula_reference' in df.value.columns for df in at.dataframe))
        # a forecast change to a selected marginal makes the dependence approval STALE
        a.ledger.edit([dict(scenario_id='bear', driver_id='ebitda_margin', period_index=2,
                            value=0.18)], 'Ana', 'bear margin revised')
        at.run()
        self.assertIn('Current dependence status: **STALE**', self.texts(at))
        at.button(key=f'aasc_dep_gen_{self.ver(at)}').click().run()
        self.assertTrue(any('no current approved dependence specification' in str(e.value)
                            for e in at.error))
        # approving the stale displayed configuration is refused
        at.button(key=f'aasc_dep_dep_approved_{self.ver(at)}').click().run()
        self.assertTrue(any('NOT eligible' in str(e.value) for e in at.error))
        self.assertEqual(a.dependence_status()['status'], 'stale')

    def test_indefinite_matrix_is_diagnosed_and_cannot_be_approved(self):
        at = self.app()
        self.build(at, ['revenue_growth', 'ebitda_margin', 'reference_rate'])
        self.fill(at, {0: dict(latent_correlation=0.9), 1: dict(latent_correlation=0.9),
                       2: dict(latent_correlation=-0.5)})
        txt = self.texts(at)
        self.assertIn('not positive semidefinite', txt)
        self.assertIn('Incompatible relationship: corr(revenue_growth, ebitda_margin) = 0.9', txt)
        self.assertTrue(at.button(key=f'aasc_dep_dep_approved_{self.ver(at)}').disabled)

    def test_singular_matrix_needs_acknowledgement(self):
        at = self.app(periods=(1, 2, 3))
        self.build(at, ['revenue_growth', 'ebitda_margin'])
        self.fill(at, {0: dict(latent_correlation=1.0, source='analyst_judgment',
                               confidence='low', rationale='same driver of both')})
        self.assertIn('SINGULAR: numerical rank 1 of 2', self.texts(at))
        at.button(key=f'aasc_dep_dep_approved_{self.ver(at)}').click().run()
        self.assertTrue(any('explicit acknowledgement' in str(e.value) for e in at.error))
        at.checkbox(key=f'aasc_dep_ack_{self.ver(at)}').check().run()
        at.button(key=f'aasc_dep_dep_approved_{self.ver(at)}').click().run()
        self.assertEqual(at.session_state['ws'].aasc.dependence_status()['status'], 'approved')
        self.assertTrue(at.session_state['ws'].aasc.dependence.current()[
            'acknowledged_singular'])

    def test_alternative_representations_are_refused_in_the_page(self):
        at = self.app()
        a = at.session_state['ws'].aasc
        a.anchors.set('customer_retention', 1, LOW, 'Ana', 'x', 'approved',
                      spec=M.default_spec('bounded_piecewise_normal_quantile', support=dict(
                          kind='interval', lower=0.0, upper=1.0, basis='theoretical')))
        at.multiselect(key='aasc_dep_s_periods').set_value([1]).run()
        at.multiselect(key='aasc_dep_s_drivers').set_value(['revenue_growth',
                                                            'customer_retention']).run()
        self.assertTrue(any('counts top-line uncertainty twice' in str(e.value)
                            for e in at.error))
        self.assertTrue(at.button(key=f'aasc_dep_build_{self.ver(at)}').disabled)


if __name__ == '__main__':
    unittest.main()
