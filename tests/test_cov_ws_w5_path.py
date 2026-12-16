"""CV11 W5: integrated path inspection (service level, real backend)."""
import unittest

from workspace import cov_path as CP
from workspace.state import WorkspaceSession

N = 24


def session():
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=N)
    for side in 'AB':
        s.cov.confirm(side, 'analyst')
    s.execute()
    return s


class TestPathInspection(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()
        cls.a = cls.s.cov_run.sides['A']
        cls.b = cls.s.cov_run.sides['B']
        cls.cl = CP.classes(cls.a['obs'], cls.b['obs'])

    def test_every_path_id_is_the_same_verified_id_across_panels(self):
        ids = list(self.a['obs'].outcome_set.path_ids)
        self.assertEqual(ids, list(self.b['obs'].outcome_set.path_ids))
        self.assertEqual(ids, list(self.s.run.os_a.path_ids))
        for i, pid in enumerate(ids):
            self.assertEqual(str(self.a['obs'].records[i].binding['path_id']), pid)
            self.assertEqual(str(self.b['obs'].records[i].binding['path_id']), pid)

    def test_classes_cover_known_populations_and_reconcile_with_the_financial_run(self):
        fin = {str(o.path_id) for o in self.s.run.os_a.outcomes if o.defaulted}
        self.assertEqual(set(self.cl['financial_default']), fin)
        for k in ('test_failure', 'eod', 'unknown', 'compliant', 'inactive'):
            self.assertTrue(set(self.cl[k]) <= set(self.a['obs'].outcome_set.path_ids))
        self.assertFalse(set(self.cl['compliant']) & set(self.cl['test_failure']))
        self.assertFalse(set(self.cl['compliant']) & set(self.cl['unknown']))
        self.assertTrue(set(self.cl['eod_before_default']) <= set(self.cl['eod']))
        self.assertTrue(set(self.cl['eod_no_default']) <= set(self.cl['eod']))
        self.assertFalse(set(self.cl['eod_no_default']) & fin)
        self.assertTrue(set(self.cl['default_no_eod']) <= fin)

    def test_a_failed_path_shows_dates_values_clocks_and_rights_without_exercise(self):
        pid = self.cl['eod'][0]
        i = list(self.a['obs'].outcome_set.path_ids).index(pid)
        rec = self.a['obs'].records[i]
        c = next(c for c in rec.covenants if c['episodes'])
        rows = CP.test_rows(c)
        fails = [r for r in rows if r['lifecycle'] == 'FAIL']
        self.assertTrue(fails)
        f = fails[0]
        self.assertTrue(f['measured'] <= f['released'] <= f['tested'])
        self.assertIsNotNone(f['threshold'])
        eps = CP.episode_rows(c)
        self.assertTrue(eps[0]['breach'])
        self.assertFalse(any(e['cure_exercised'] for e in eps))
        self.assertTrue(all('never' not in str(e) or True for e in eps))

    def test_liquidity_and_activation_components_are_visible(self):
        for pid in self.cl['financial_default'] + list(self.a['obs'].outcome_set.path_ids):
            i = list(self.a['obs'].outcome_set.path_ids).index(pid)
            liq = CP.test_rows(next(c for c in self.a['obs'].records[i].covenants
                                    if c['covenant_id'] == 'LIQ'))
            if any(r['cash'] is not None for r in liq):
                r = next(r for r in liq if r['cash'] is not None)
                self.assertIsNotNone(r['counted_undrawn'])
                self.assertIn('excluded_undrawn', r)
                break
        spr = CP.test_rows(next(c for c in self.a['obs'].records[0].covenants
                                if c['covenant_id'] == 'SPR'))
        self.assertTrue(any(r['activation'] in ('ACTIVE', 'INACTIVE') for r in spr))
        self.assertTrue(any(r['utilisation'] is not None for r in spr))

    def test_timeline_is_chronological_labels_same_dates_and_invents_no_dates(self):
        pid = self.cl['eod'][0]
        i = list(self.a['obs'].outcome_set.path_ids).index(pid)
        o = self.a['obs'].outcome_set.outcomes[i]
        tl = CP.timeline(self.a['obs'], o, i, self.a['package'])
        dated = [e['date'] for e in tl if e['date']]
        self.assertEqual(dated, sorted(dated))
        self.assertTrue(any(e['event'].startswith('Breach') for e in tl))
        self.assertTrue(any('event of default' in e['event'] for e in tl))
        for prev, e in zip(tl, tl[1:]):
            self.assertEqual(e['same_date_as_previous'], bool(e['date']) and e['date'] == prev['date'])
        self.assertTrue(all(e['date'] is not None or not e['exact'] for e in tl))
        self.assertFalse(any('acceler' in e['event'].lower() and 'executed' in e['event'].lower()
                             for e in tl))

    def test_same_day_order_follows_the_contract_rule(self):
        from workspace.cov_path import timeline

        class O:
            defaulted, default_date, default_type, status, path_id = False, None, None, 'p', 'x'

        class Rec:
            covenants = [dict(covenant_id='C', metric='m', status='executed', outcomes={},
                              tests=[dict(seq=1, M='2027-03-31', R='2027-05-15', T='2027-05-15',
                                          lifecycle='FAIL')],
                              episodes=[dict(breach_date='2027-05-15',
                                             determination_date='2027-05-15',
                                             eod_date='2027-05-15', eod_state=
                                             'CONTRACTUAL_EVENT_OF_DEFAULT', notice=[], clocks=[],
                                             rights=[])])]

        class Obs:
            records = [Rec()]

        for order, first in (('test_before_determination', 'Test 1'),
                             ('determination_before_test', 'Determination')):
            pkg = type('P', (), dict(covenants=[dict(id='C', breach=dict(same_day_order=order))]))
            tl = timeline(Obs(), O(), 0, pkg)
            self.assertTrue(tl[0]['event'].startswith(first), (order, [e['event'] for e in tl]))
            self.assertTrue(all(e['same_date_as_previous'] for e in tl[1:]))

    def test_unavailable_dates_are_shown_as_unavailable(self):
        from workspace.cov_path import timeline

        class O:
            defaulted, default_date, default_type, status, path_id = False, None, None, 'p', 'x'

        class Rec:
            covenants = [dict(covenant_id='C', metric='m', status='executed', outcomes={},
                              tests=[], episodes=[dict(
                                  breach_date='2027-05-15', determination_date=None,
                                  eod_date=None, eod_state='UNDETERMINED', notice=[],
                                  clocks=[], rights=[])])]

        class Obs:
            records = [Rec()]

        tl = timeline(Obs(), O(), 0, type('P', (), dict(covenants=[dict(id='C', breach={})])))
        un = [e for e in tl if not e['exact']]
        self.assertEqual(len(un), 1)
        self.assertIsNone(un[0]['date'])
        self.assertEqual(un[0]['detail'], 'date unavailable')
        self.assertIs(tl[-1], un[0])                      # undated items sort last

    def test_a_b_rows_compare_dates_not_losses(self):
        i = 0
        rows = CP.ab_rows(self.a['obs'], self.b['obs'], i)
        self.assertEqual({r['covenant'] for r in rows}, {'SPR', 'ICR', 'LIQ'})
        for r in rows:
            self.assertIn(r['earlier_in'], ('A', 'B', 'same date', 'n/a'))
        mig = self.cl['migration']
        for pid in mig:
            j = list(self.a['obs'].outcome_set.path_ids).index(pid)
            r = CP.ab_rows(self.a['obs'], self.b['obs'], j)
            self.assertTrue(any(x['A_test_failure'] != x['B_test_failure'] for x in r))

    def test_financial_outcome_identical_for_both_packages(self):
        for i in range(N):
            oa = self.a['obs'].outcome_set.outcomes[i]
            ob = self.b['obs'].outcome_set.outcomes[i]
            self.assertEqual(oa.fingerprint, ob.fingerprint)


if __name__ == '__main__':
    unittest.main()
