"""CV11 W6: verified covenant exports, saved analysis, restore and reproduction."""
import copy
import json
import unittest

from credit_engine.covenants.report_export import build_report
from workspace import cov_compare as CC
from workspace import cov_export as CE
from workspace import export
from workspace.state import WorkspaceSession

N = 24


def session(n=N):
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=n)
    for side in 'AB':
        s.cov.confirm(side, 'analyst')
    s.execute()
    return s


class TestVerifiedExports(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()
        changes, _ = CC.candidate_changes(cls.s.cov.document('A'), cls.s.cov.document('B'))
        assign = {c['id']: c['covenant_id'] for c in changes}
        rat = {k: 'all supported changes of this covenant' for k in set(assign.values())}
        cls.groups = CC.build_groups(changes, assign, rat)
        doc, why, dt = CC.run_attribution(cls.s.engine, cls.s, cls.s.cov_run, cls.groups)
        cls.s.cov_attribution = dict(doc=doc, problems=why, seconds=dt, groups=cls.groups,
                                     run_key=cls.s.cov_run.key)

    def test_verification_is_reused_under_unchanged_identity_and_counted(self):
        s = session()
        self.assertIsNone(CE.verification(s))
        v1 = CE.verify(s, s.engine)
        v2 = CE.verify(s, s.engine)
        self.assertIs(v1, v2)
        self.assertEqual(s.engine.calls['export_verification'], 1)
        files = CE.files(s)
        self.assertEqual(s.engine.calls['export_verification'], 1)
        self.assertEqual(v1['sides']['A']['report'], s.cov_run.sides['A']['report'].fingerprint)

    def test_files_carry_scope_identities_denominators_and_schema(self):
        f = CE.files(self.s)
        for name in ('covenant_package_A.json', 'covenant_package_B.json',
                     'covenant_report_A.json', 'covenant_summary_A.csv', 'covenant_paths_A.csv',
                     'covenant_comparison.json'):
            self.assertIn(name, f)
        rep = json.loads(f['covenant_report_A.json'])
        env = rep['envelope']
        self.assertEqual(env['inputs_key'], self.s.cov_run.key)
        self.assertEqual(env['result_status'], 'current')
        self.assertIn('OBSERVATIONAL', env['scope']['execution_scope'])
        self.assertIn('no financial outcome changes', env['scope']['execution_scope'])
        self.assertTrue(env['scope']['synthetic_assumptions'])
        self.assertIn('not calibrated', env['scope']['model_implied_note'])
        self.assertEqual(env['denominators'], {'A': N, 'B': N})
        self.assertIn('estimator', env)
        self.assertTrue(f['covenant_paths_A.csv'].startswith('# schema V07-COVENANT-PATH-CSV-2'))
        self.assertTrue(f['covenant_summary_A.csv'].startswith('# '))

    def test_attribution_export_requires_its_own_verification(self):
        self.assertNotIn('covenant_attribution.json', CE.files(self.s))
        s = self.s
        CE.verify_attribution_now(s, s.engine)
        self.assertEqual(s.engine.calls['attribution_verification'], 1)
        f = CE.files(s)
        self.assertIn('covenant_attribution.json', f)
        a = json.loads(f['covenant_attribution.json'])
        self.assertEqual(a['envelope']['inputs_key'], s.cov_run.key)
        self.assertIn('groups', a)
        CE.verify_attribution_now(s, s.engine)                       # reused
        self.assertEqual(s.engine.calls['attribution_verification'], 1)

    def test_forged_attribution_is_not_verified(self):
        s = session()
        s.cov_attribution = dict(doc=copy.deepcopy(self.s.cov_attribution['doc']),
                                 problems=[], seconds=0, groups=self.groups,
                                 run_key=s.cov_run.key)
        key = next(k for k, o in s.cov_attribution['doc']['outputs'].items()
                   if o['status'] == 'attributed')
        s.cov_attribution['doc']['outputs'][key]['total_change']['value'] += 0.5
        with self.assertRaises(CE.CovExportRefused):
            CE.verify_attribution_now(s)
        self.assertNotIn('covenant_attribution.json', CE.files(s))

    def test_forged_report_or_comparison_is_refused_before_download(self):
        s = session()
        other = build_report(s.cov_run.sides['B']['obs'])
        s.cov_run.sides['A']['report'] = other                    # a different, valid report
        with self.assertRaises(CE.CovExportRefused):
            CE.files(s)
        s2 = session()
        s2.cov_run.comparison = dict(s2.cov_run.comparison)
        s2.cov_run.comparison['covenants'] = dict(s2.cov_run.comparison['covenants'])
        cid = next(iter(s2.cov_run.comparison['covenants']))
        s2.cov_run.comparison['covenants'][cid] = {'forged': True}
        with self.assertRaises(CE.CovExportRefused):
            CE.files(s2)

    def test_stale_results_are_never_exported_as_current(self):
        s = session()
        s.cov.set_notice('A', 'SPR', 'unknown')
        for fn in (CE.files, CE.bundle, CE.verify, CE.envelope):
            with self.assertRaises(CE.CovExportRefused):
                fn(s)
        with self.assertRaises(CE.CovExportRefused):
            CE.audit_record(s, 'P000001')

    def test_unconfirmed_package_cannot_be_exported_as_a_package(self):
        s = session()
        s.cov.withdraw('A')
        with self.assertRaises(Exception):
            CE.package_record(s, 'A')

    def test_complete_bundle_and_path_audit_record(self):
        b = CE.bundle(self.s)
        self.assertEqual(set(b['packages']), {'A', 'B'})
        self.assertEqual(b['comparison']['fingerprint'], self.s.cov_run.comparison['fingerprint'])
        pid = str(self.s.cov_run.sides['A']['obs'].outcome_set.path_ids[3])
        a = CE.audit_record(self.s, pid)
        self.assertEqual(a['path_id'], pid)
        self.assertEqual(set(a['packages']), {'A', 'B'})
        self.assertEqual(a['packages']['A']['financial_outcome']['path_id'], pid)
        with self.assertRaises(CE.CovExportRefused):
            CE.audit_record(self.s, 'P-none')

    def test_no_credentials_or_raw_documents_in_any_file(self):
        blob = ' '.join(CE.files(self.s).values()).lower()
        for hint in ('api_key', 'apikey', 'password', 'authorization', 'secret'):
            self.assertNotIn(hint, blob)


class TestSavedAnalysis(unittest.TestCase):
    def test_round_trip_restores_inputs_and_reproduces_results(self):
        s = session()
        ident = s.cov_run.identities()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        self.assertEqual(b['covenants']['format'], CE.COV_STATE_FORMAT)
        self.assertEqual(b['covenants']['recorded_identities']['key'], ident['key'])
        t = WorkspaceSession()
        export.restore_inputs(t, b)
        self.assertTrue(t.cov.is_confirmed('A') and t.cov.is_confirmed('B'))
        self.assertIsNone(t.cov_run)                              # results are not stored
        self.assertEqual(CE.reproduction(t)['status'], 'not_run')
        t.settings.update(path_count=N)
        t.execute()
        r = CE.reproduction(t)
        self.assertEqual(r['status'], 'reproduced', r)

    def test_changed_recorded_identities_are_reported_as_differing(self):
        s = session()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        b['covenants']['recorded_identities']['sides']['A']['report'] = '0' * 64
        t = WorkspaceSession()
        export.restore_inputs(t, b)
        t.execute()
        r = CE.reproduction(t)
        self.assertEqual(r['status'], 'differs')
        self.assertIn('package A', r['differences'])

    def test_edited_package_loses_its_confirmation_on_restore(self):
        s = session()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        cov = b['covenants']['state']['packages']['A']['covenants'][0]
        cov['threshold']['schedule'][0]['value'] = 99.0
        t = WorkspaceSession()
        export.restore_inputs(t, b)
        self.assertFalse(t.cov.is_confirmed('A'))
        self.assertTrue(t.cov.is_confirmed('B'))
        self.assertTrue(any('withdrawn' in n for n in t.restore_notes['notes']))
        t.settings.update(path_count=N)
        t.execute()
        self.assertTrue(t.cov_blocked)                            # unconfirmed: blocked

    def test_old_bundle_without_covenants_restores_without_inheriting_any(self):
        s = session()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        del b['covenants']
        t = WorkspaceSession()
        t.load_covenant_example()
        export.restore_inputs(t, b)
        self.assertFalse(t.cov.has_covenants('A'))
        self.assertFalse(t.restore_notes['restored'])
        self.assertIn('older bundle', t.restore_notes['reason'])

    def test_invalid_covenant_section_leaves_the_session_untouched(self):
        s = session()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        b['covenants'] = dict(format='something-else')
        t = WorkspaceSession()
        before = t.current_key()
        with self.assertRaises(ValueError):
            export.restore_inputs(t, b)
        self.assertEqual(t.current_key(), before)

    def test_synthetic_notice_assumption_is_labelled_and_not_carried_to_a_manual_analysis(self):
        s = session()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        notes = [m.get('source') for p in b['covenants']['state']['packages'].values()
                 for m in p['notice_meta'].values()]
        self.assertIn('synthetic_assumption', notes)
        t = WorkspaceSession()
        export.restore_inputs(t, b)
        t.detach_documents()                                      # leaving to a manual analysis
        self.assertFalse(t.cov.has_covenants('A'))


if __name__ == '__main__':
    unittest.main()
