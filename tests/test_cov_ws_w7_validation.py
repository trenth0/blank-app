"""CV11 W7: targeted integrated validation (service level, real backend)."""
import unittest

from workspace import cov_export as CE
from workspace import cov_views as V
from workspace.state import WorkspaceSession

N = 24


def session(different=False, excluded=False):
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=N)
    if different:
        s.deal_b['facilities'][0]['commitment'] = 40.0
    for side in 'AB':
        s.cov.confirm(side, 'analyst')
    s.cov_excluded = excluded
    s.execute()
    return s


class TestIntegratedValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.with_cov = session()
        cls.without = session(excluded=True)

    def test_financial_identity_is_unchanged_by_observational_covenants(self):
        a, b = self.with_cov, self.without
        self.assertIsNone(b.cov_run)
        self.assertEqual(a.run.os_a.fingerprint, b.run.os_a.fingerprint)
        self.assertEqual(a.run.os_b.fingerprint, b.run.os_b.fingerprint)
        self.assertEqual(a.run.risk_a, b.run.risk_a)
        self.assertEqual(a.run.risk_b, b.run.risk_b)
        self.assertEqual(a.run.key, b.run.key)
        for x in 'AB':
            self.assertEqual(a.cov_run.sides[x]['obs'].outcome_set.fingerprint,
                             a.run.os_a.fingerprint)

    def test_covenant_packages_do_not_change_a_cash_flow_or_a_default(self):
        a = self.with_cov
        oa, ob = (a.cov_run.sides[x]['obs'].outcome_set for x in 'AB')
        self.assertEqual([o.fingerprint for o in oa.outcomes],
                         [o.fingerprint for o in ob.outcomes])
        self.assertEqual([o.status for o in oa.outcomes], [o.status for o in self.without.run
                                                           .os_a.outcomes])

    def test_identical_financing_runs_the_dated_engine_once(self):
        c = self.with_cov.engine.calls
        self.assertEqual(c['dated_engine'], 1)
        self.assertEqual(c['measurement_derivation'], 1)
        self.assertEqual(c['derived_observations'], 1)
        self.assertEqual(self.with_cov.cov_run.mode, 'same_financing')

    def test_warm_rerun_makes_no_backend_service_call(self):
        s = session()
        s.engine.calls.clear()
        s.execute()
        self.assertEqual(sum(s.engine.calls.values()), 0, dict(s.engine.calls))

    def test_different_financing_never_bypasses_the_comparison_guard(self):
        s = session(different=True)
        self.assertEqual(s.cov_run.mode, 'different_financing')
        self.assertIsNone(s.cov_run.comparison)
        self.assertTrue(s.cov_run.comparison_refusal)
        self.assertEqual(s.engine.calls['dated_engine'], 2)
        self.assertEqual(s.engine.calls['comparison'], 0)
        self.assertEqual(set(s.cov_run.sides), {'A', 'B'})            # standalone reports remain

    def test_statistical_presentation_keeps_unknowns_as_ranges(self):
        rep = self.with_cov.cov_run.sides['A']['report'].content
        icr = rep['covenants']['ICR']['outputs']['test_failure']
        self.assertGreater(icr['unknown'], 0)
        self.assertEqual(icr['full_population']['status'], 'bounded')
        self.assertIsNotNone(icr['full_population']['lower'])
        self.assertGreater(icr['full_population']['upper']['value'],
                           icr['full_population']['lower']['value'])
        txt = V.estimate_text(icr['full_population'])
        self.assertIn(' to ', txt)
        self.assertIn('unknown', txt)
        spr = rep['covenants']['SPR']['outputs']['test_failure']
        self.assertEqual(spr['full_population']['status'], 'complete')
        self.assertEqual(spr['unknown'], 0)

    def test_exports_cover_every_download_and_refuse_after_any_edit(self):
        s = session()
        self.assertEqual(len(CE.files(s)), 9)
        s.cov.set_notice('B', 'SPR', 'unknown')
        with self.assertRaises(CE.CovExportRefused):
            CE.files(s)
        self.assertEqual(s.result_status()[0], 'current')             # financial result unaffected


if __name__ == '__main__':
    unittest.main()
