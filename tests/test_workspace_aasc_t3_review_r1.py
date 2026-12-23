"""PR #23 independent review (AASC-III-R01 .. R05) at workspace and page level: rehashed but
inconsistent packages refused atomically; historical runs reproducible but never current; stale
results conspicuous on the page; base-only and mixed deterministic drivers, unavailable presets
and run-identity rows in the dashboard."""
import copy
import json
import unittest
from pathlib import Path

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None

from credit_engine.aasc import AascError, fingerprint
from credit_engine.aasc import joint as J
from credit_engine.aasc import methods as M
from workspace.aasc_state import AascWorkspace

from tests.test_workspace_aasc_t3 import approve_marginals, workspace_with_run

ROOT = Path(__file__).resolve().parent.parent


def repackage(doc):
    # a self-consistent forgery of the CURRENT package format: every body key is fingerprinted
    # (format 5 added contractual_evaluations in Tranche V-A), so the refusal comes from the check
    # under test and not from a fingerprint mismatch
    body = {k: doc[k] for k in doc if k not in ('fingerprint', 'note')}
    doc['fingerprint'] = fingerprint(body)
    return doc


class TestPackagesAndHistoricalRuns(unittest.TestCase):
    def test_rehashed_inconsistent_run_manifest_refused_atomically(self):
        w, spec, run = workspace_with_run()
        doc = json.loads(json.dumps(w.to_document()))
        for mutate in (lambda r: r.__setitem__('driver_order', r['driver_order'][::-1]),
                       lambda r: r.__setitem__('approval_seq', 2),
                       lambda r: r['marginal_calibrations'][0].__setitem__('anchor_seq', 999)):
            bad = copy.deepcopy(doc)
            rec = bad['joint_runs'][0]
            mutate(rec)
            rec['dependence_spec_fingerprint'] = J.spec_fingerprint(rec['dependence_spec'])
            rec['run_id'] = fingerprint({k: v for k, v in rec.items() if k != 'run_id'})
            w2 = AascWorkspace()
            w2.load_example('Ben')
            before = w2.ledger.to_document()
            with self.assertRaises(AascError):
                w2.restore(repackage(bad))
            self.assertEqual(w2.ledger.to_document(), before)

    def test_development_formats_are_refused_explicitly(self):
        w, spec, run = workspace_with_run()
        doc = json.loads(json.dumps(w.to_document()))
        doc['dependence']['format'] = 'AASC-DEPENDENCE-LEDGER-1'
        w2 = AascWorkspace()
        with self.assertRaises(AascError) as e:
            w2.restore(repackage(doc))
        self.assertIn('development', str(e.exception))

    def test_historical_run_is_reproducible_but_never_current(self):
        w, spec, run = workspace_with_run()
        self.assertEqual(w.run_status(run)['status'], 'current')
        w.ledger.edit([dict(scenario_id='bear', driver_id='ebitda_margin', period_index=2,
                            value=0.18)], 'Ana', 'bear margin revised')
        self.assertEqual(w.run_status(run)['status'], 'historical')
        w2 = AascWorkspace()
        w2.restore(json.loads(json.dumps(w.to_document())))
        rec = [r for r in w2.run_records if r['kind'] == 'approved'][0]
        ok, again = w2.verify_recorded_run(rec)
        self.assertTrue(ok)                                   # reproduced from its own events
        self.assertEqual(again.values.tobytes(), run.values.tobytes())
        st = w2.run_status(again)
        self.assertEqual(st['status'], 'historical')
        with self.assertRaises(AascError):
            J.require_current(again, w2.dependence)


@unittest.skipIf(AppTest is None, 'streamlit not installed')
class TestPage(unittest.TestCase):
    def app(self, prepare):
        at = AppTest.from_file(str(ROOT / 'streamlit_app.py'), default_timeout=300)
        at.run()
        at.button(key='sidebar_aasc').click().run()
        at.text_input(key='analyst').set_value('Ana').run()
        at.button(key='aasc_example_0').click().run()
        prepare(at.session_state['ws'].aasc)
        at.run()
        return at

    def ver(self, at):
        return at.session_state['aasc_ver']

    def texts(self, at):
        return ' '.join(str(x.value) for x in list(at.markdown) + list(at.caption) +
                        list(at.subheader) + list(at.error) + list(at.warning) + list(at.info)
                        + list(at.success))

    def flow(self, at, drivers, periods, edits):
        at.multiselect(key='aasc_dep_s_periods').set_value(periods).run()
        at.multiselect(key='aasc_dep_s_drivers').set_value(drivers).run()
        at.button(key=f'aasc_dep_build_{self.ver(at)}').click().run()
        v = self.ver(at)
        if edits:
            at.session_state[f'aasc_dep_pairs_{v}'] = dict(edited_rows=edits, added_rows=[],
                                                           deleted_rows=[])
        at.text_input(key=f'aasc_dep_indep_{v}').set_value('synthetic: no linkage')
        at.text_input(key=f'aasc_dep_phi_{v}').set_value('0.5')
        at.selectbox(key=f'aasc_dep_psrc_{v}').set_value('analyst_judgment')
        at.text_input(key=f'aasc_dep_prat_{v}').set_value('synthetic persistence')
        at.text_input(key=f'aasc_dep_dep_rat_{v}').set_value('synthetic approval').run()
        at.button(key=f'aasc_dep_dep_approved_{self.ver(at)}').click().run()
        at.button(key=f'aasc_dep_gen_{self.ver(at)}').click().run()
        self.assertFalse(at.exception, [e.value for e in at.exception])

    def test_stale_results_are_conspicuously_historical(self):
        at = self.app(lambda a: approve_marginals(a.anchors))
        self.flow(at, ['revenue_growth', 'ebitda_margin'], [1, 2, 3],
                  {0: dict(latent_correlation=0.5, source='analyst_judgment',
                           confidence='medium', rationale='operating leverage')})
        txt = self.texts(at)
        self.assertIn('(CURRENT)', txt)
        a = at.session_state['ws'].aasc
        a.ledger.edit([dict(scenario_id='bear', driver_id='ebitda_margin', period_index=2,
                            value=0.18)], 'Ana', 'bear margin revised')
        at.run()
        txt = self.texts(at)
        self.assertIn('Results: APPROVED run', txt)
        self.assertIn('(HISTORICAL)', txt)
        self.assertIn('HISTORICAL / STALE RUN: kept for the record, NOT executable', txt)
        ev_rows = [df.value for df in at.dataframe if 'Pairing' in df.value.columns]
        self.assertTrue(ev_rows)
        self.assertEqual(len(set(ev_rows[0]['Run'])), len(ev_rows[0]))   # run identities

    def test_base_only_fixed_and_mixed_drivers(self):
        def prep(a):
            approve_marginals(a.anchors, (2, 3))
            a.ledger.edit([dict(scenario_id=sc, driver_id='cash_tax_rate', period_index=p,
                                value=None) for p in (1, 2, 3) for sc in ('bear', 'bull')],
                          'Ana', 'base only')
            for p in (1, 2, 3):
                a.anchors.set('cash_tax_rate', p, None, 'Ana', 'statutory', 'approved',
                              spec=M.default_spec('deterministic'))
            a.anchors.set('ebitda_margin', 1, None, 'Ana', 'contracted', 'approved',
                          spec=M.default_spec('deterministic'))
            a.anchors.set('reference_rate', 1, dict(bear=0.9, base=0.5, bull=0.1), 'Ana', 'x',
                          'approved', spec=M.default_spec())
        at = self.app(prep)
        self.flow(at, ['reference_rate', 'ebitda_margin', 'cash_tax_rate'], [1, 2, 3],
                  {0: dict(latent_correlation=-0.3, source='analyst_judgment',
                           confidence='low', rationale='rates squeeze margins')})
        txt = self.texts(at)
        self.assertIn('ebitda_margin: deterministic in period(s) [1]', txt)
        self.assertIn('cash_tax_rate: approved deterministic in every period', txt)
        ops = [df.value for df in at.dataframe if 'Operating_status' in df.value.columns][0]
        self.assertTrue(any('not applicable' in s for s in ops['Operating_status']))
        # every event preset is either valid or says why it is unavailable
        for label in at.selectbox(key='aasc_dep_s_event').options:
            if label.startswith('Custom'):
                continue
            at.selectbox(key='aasc_dep_s_event').set_value(label).run()
            self.assertFalse(at.exception, (label, [e.value for e in at.exception]))
            self.assertFalse([e.value for e in at.error], label)

    def test_single_period_consecutive_preset_is_unavailable(self):
        at = self.app(lambda a: approve_marginals(a.anchors, (1,)))
        self.flow(at, ['revenue_growth', 'ebitda_margin'], [1],
                  {0: dict(latent_correlation=0.4, source='analyst_judgment',
                           confidence='low', rationale='x')})
        label = [o for o in at.selectbox(key='aasc_dep_s_event').options
                 if 'consecutive' in o][0]
        at.selectbox(key='aasc_dep_s_event').set_value(label).run()
        self.assertIn('unavailable for this run: needs at least two periods', self.texts(at))
        self.assertFalse(at.exception)


if __name__ == '__main__':
    unittest.main()
