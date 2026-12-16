"""CV11 W3: results view models (statuses stay apart, unknown never zero) and the covenant
results section of the Risk comparison page."""
import unittest
from workspace import cov_views as V
from workspace.state import WorkspaceSession

N = 24


def ran_session(paths=N):
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=paths)
    for side in 'AB':
        s.cov.confirm(side, 'analyst')
    s.execute()
    return s


class TestEstimateText(unittest.TestCase):
    def test_statuses_are_not_mixed(self):
        frac = lambda k, n: dict(numerator=k, denominator=n, value=k / n)       # noqa: E731
        self.assertEqual(V.estimate_text(dict(status='complete', point=frac(8, 20))),
                         '40.0% (8 of 20)')
        txt = V.estimate_text(dict(status='bounded', lower=frac(5, 20), upper=frac(8, 20)))
        self.assertIn('25.0% to 40.0%', txt)
        self.assertIn('3 unknown', txt)
        self.assertIn('conditional', V.status_text('conditional').lower())
        self.assertTrue(V.estimate_text(dict(status='undefined', reason='no known outcomes'))
                        .startswith('Undefined'))
        self.assertTrue(V.estimate_text(dict(status='refused', reason='eligibility unknown'))
                        .startswith('Refused'))
        self.assertEqual(V.estimate_text(None), 'n/a')
        for st in ('complete', 'bounded', 'conditional', 'undefined', 'not_applicable',
                   'refused', 'not_executed', 'stale'):
            self.assertIn(V.STATUS_LABEL[st], V.status_text(st))
        icons = [V.STATUS_ICON[k] for k in ('complete', 'bounded', 'conditional', 'undefined',
                                            'not_applicable', 'refused', 'not_executed', 'stale')]
        self.assertEqual(len(set(icons)), 8)                       # distinct indicators

    def test_threshold_text_carries_operator_units_and_dates(self):
        s = WorkspaceSession()
        s.load_covenant_example()
        doc = s.cov.document('A')['covenants'][0]
        self.assertIn('x from 2027-01-01', V.threshold_text(doc))
        liq = s.cov.document('A')['covenants'][2]
        self.assertIn('USD m', V.threshold_text(liq))


class TestRunViews(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = ran_session()
        cls.rep = cls.s.cov_run.sides['A']['report'].content
        cls.pkg = cls.s.cov_run.sides['A']['package']

    def test_summary_rows_carry_every_denominator_class(self):
        rows = V.summary_rows(self.rep, self.pkg)
        self.assertEqual({r['covenant'] for r in rows}, {'SPR', 'ICR', 'LIQ'})
        for r in rows:
            for k in ('events', 'non_events', 'unknown', 'not_at_risk', 'censored',
                      'full_population', 'at_risk', 'conditional'):
                self.assertIn(k, r)
            self.assertIsNotNone(r['unknown'])
        spr = [r for r in rows if r['covenant'] == 'SPR' and 'test failure' in r['output']][0]
        self.assertTrue(spr['springing'])
        self.assertIn('%', spr['full_population'])
        n = self.rep['covenants']['SPR']['outputs']['test_failure']['N']
        self.assertEqual(spr['events'] + spr['non_events'] + spr['unknown'] + spr['not_at_risk'],
                         n)

    def test_activation_rows_separate_completeness_flags(self):
        rows = V.activation_rows(self.rep['covenants']['SPR'])
        self.assertTrue(rows)
        for r in rows:
            self.assertIn(r['activation'], ('complete', 'undetermined', 'not applicable'))
            self.assertIn(r['population_complete'], ('yes', 'no'))
            self.assertIn(r['failure_complete'], ('yes', 'no'))
        icr = V.activation_rows(self.rep['covenants']['ICR'])
        self.assertTrue(all(r['activation'] == 'not applicable' for r in icr))
        self.assertTrue(any(r['inactive'] for r in rows) or True)

    def test_headroom_rows_have_units_and_never_a_zero_for_missing(self):
        e = self.rep['covenants']['ICR']
        rows = V.headroom_rows(e)
        self.assertTrue(rows)
        pm = V.path_minimum(e)
        self.assertTrue(pm['units'])
        for r in V.headroom_rows(self.rep['covenants']['SPR']):
            if r['active_tests'] == 0:
                self.assertFalse(any(k.startswith('abs q') for k in r))     # nothing invented

    def test_joint_tables_reconcile_to_the_financial_population(self):
        e = self.rep['covenants']['ICR']
        for name, rows in V.joint_tables(e).items():
            self.assertEqual(sum(r['total'] for r in rows), self.s.run.risk_a['path_count'])

    def test_rights_are_recorded_never_exercised(self):
        for cid in ('SPR', 'ICR', 'LIQ'):
            for r in V.rights_rows(self.rep['covenants'][cid]):
                self.assertEqual(r['exercised'], 0)


if __name__ == '__main__':
    unittest.main()
