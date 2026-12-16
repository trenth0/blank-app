"""WS-CV-R04: bounded retention of measurement populations; safe, validated restoration."""
import copy
import gc
import json
import unittest

from credit_engine.covenants.measurement import MeasurementSet
from workspace import cov_engine
from workspace import cov_export as CE
from workspace import export
from workspace.state import WorkspaceSession

N = 8


def live_measurement_sets():
    gc.collect()
    return sum(1 for o in gc.get_objects() if isinstance(o, MeasurementSet))


def session(n=N, seed=None):
    s = WorkspaceSession()
    s.load_covenant_example()
    s.settings.update(path_count=n)
    if seed is not None:
        s.settings.update(seed=seed)
    for side in 'AB':
        s.cov.confirm(side, 'analyst')
    s.execute()
    return s


class TestBoundedRetention(unittest.TestCase):
    def test_repeated_seeds_never_retain_more_than_the_limit(self):
        s = session()
        base = live_measurement_sets()
        per_population = base                          # one run: its populations
        seen = []
        for seed in (101, 102, 103, 104):
            s.settings.update(seed=seed)
            s.execute()
            d = s.engine.disclosure([x['obs'] for x in s.cov_run.sides.values()])
            seen.append((d['retained_populations'], d['retained_measurement_sets']))
            self.assertLessEqual(d['retained_populations'], cov_engine.LIMITS['measurement'])
            self.assertLessEqual(len(s.engine.layers['observation']),
                                 cov_engine.LIMITS['observation'])
            self.assertLessEqual(live_measurement_sets(), 3 * per_population)
        self.assertGreater(s.engine.evicted_dependents, 0)     # eviction actually released them

    def test_evicting_a_measurement_context_evicts_its_observations(self):
        s = session()
        eng = s.engine
        keys = lambda: {k[0] for k in eng.layers['observation'].data}
        before = keys()
        for seed in (201, 202, 203):
            s.settings.update(seed=seed)
            s.execute()
        live = set(eng.layers['measurement'].data)
        self.assertTrue(keys() <= live, 'an observation outlived its measurement context')
        self.assertFalse(before & keys() - live)

    def test_two_contract_changes_keep_at_most_two_populations(self):
        s = WorkspaceSession()
        s.load_covenant_example()
        s.settings.update(path_count=8)
        s.deal_b['facilities'][0]['commitment'] = 40.0        # B has its own contract
        for side in 'AB':
            s.cov.confirm(side, 'analyst')
        for i, commitment in enumerate((40.0, 45.0, 50.0, 55.0)):
            s.deal_b['facilities'][0]['commitment'] = commitment
            s.execute()
            self.assertEqual(s.cov_run.mode, 'different_financing')
            d = s.engine.disclosure([x['obs'] for x in s.cov_run.sides.values()])
            self.assertEqual(d['retained_populations'], 2)     # A's and the current B's, no more
            self.assertLessEqual(d['retained_populations'], cov_engine.LIMITS['measurement'])
            self.assertLessEqual(len(s.engine.layers['observation']),
                                 cov_engine.LIMITS['observation'])
        self.assertGreater(s.engine.evicted_dependents, 0)

    def test_disclosure_reports_actual_retention_not_the_layer_limit(self):
        s = session()
        d = s.engine.disclosure([x['obs'] for x in s.cov_run.sides.values()])
        for k in ('retained_populations', 'retained_measurement_sets', 'estimated_mb',
                  'evicted_dependent_observations', 'measurement_entry_limit'):
            self.assertIn(k, d)
        self.assertEqual(d['retained_measurement_sets'] % N, 0)
        self.assertIn('ESTIMATE', d['note'])
        self.assertNotIn('evict', d['note'].replace('evicting one also evicts', ''))

    def test_prototype_ceiling_is_unchanged_and_disclosed_as_not_a_memory_guarantee(self):
        self.assertEqual(cov_engine.COV_PATH_LIMIT, 2000)
        s = WorkspaceSession()
        s.load_covenant_example()
        for side in 'AB':
            s.cov.confirm(side, 'analyst')
        for n in (2001, 10000):                      # 10,000-path covenant execution stays off
            s.settings['path_count'] = n
            sides, reasons = cov_engine.plan(s, None)
            self.assertEqual(sides, {})
            self.assertIn('limited to 2,000 paths', reasons[0])


class TestRestoreValidation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.s = session()

    def bundle(self, include_excerpts=False):
        return json.loads(json.dumps(export.analysis_bundle(self.s)))

    def restore(self, b):
        t = WorkspaceSession()
        export.restore_inputs(t, b)
        return t

    def refused(self, mutate):
        b = self.bundle()
        mutate(b['covenants'])
        t = WorkspaceSession()
        before = t.current_key()
        with self.assertRaises(ValueError):
            export.restore_inputs(t, b)
        self.assertEqual(t.current_key(), before)
        self.assertFalse(t.cov.has_covenants('A'))             # atomic: nothing restored

    def test_malformed_sections_are_refused_atomically(self):
        def pk(side, key, val):
            def m(c):
                c['state']['packages'][side][key] = val
            return m
        self.refused(lambda c: c['state'].__setitem__('packages', []))
        self.refused(lambda c: c['state']['packages'].pop('B'))
        self.refused(lambda c: c['state']['packages'].__setitem__('C', {}))
        self.refused(pk('A', 'covenants', 'x'))
        self.refused(pk('A', 'notice', []))
        self.refused(pk('A', 'info_only', [1]))
        self.refused(pk('A', 'conventions', {}))
        self.refused(pk('A', 'confirmation', {'by': '', 'digest': 'x'}))
        self.refused(pk('A', 'confirmation', 'yes'))
        self.refused(lambda c: c['state']['packages']['A']['covenants'].append(
            copy.deepcopy(c['state']['packages']['A']['covenants'][0])))      # duplicate id
        self.refused(lambda c: c.__setitem__('schema', 1))
        self.refused(lambda c: c['state'].__setitem__('example', 'bogus'))

    def test_tampered_threshold_unconfirms_only_that_package(self):
        b = self.bundle()
        b['covenants']['state']['packages']['A']['covenants'][0]['threshold'][
            'schedule'][0]['value'] = 99.0
        t = self.restore(b)
        self.assertFalse(t.cov.is_confirmed('A'))
        self.assertTrue(t.cov.is_confirmed('B'))

    def test_forged_confirmation_digest_is_not_trusted(self):
        b = self.bundle()
        b['covenants']['state']['packages']['A']['confirmation']['digest'] = '0' * 64
        t = self.restore(b)
        self.assertFalse(t.cov.is_confirmed('A'))

    def test_disagreeing_confirmation_records_withdraw_it(self):
        b = self.bundle()
        b['covenants']['confirmations']['A'] = None
        t = self.restore(b)
        self.assertFalse(t.cov.is_confirmed('A'))
        self.assertTrue(any('disagree' in n for n in t.restore_notes['notes']))

    def test_self_consistent_confirmations_are_not_called_authenticated(self):
        t = self.restore(self.bundle())
        self.assertTrue(t.cov.is_confirmed('A'))
        self.assertIs(t.restore_notes['authenticated'], False)
        self.assertTrue(any('NOT independently authenticated' in n
                            for n in t.restore_notes['notes']))

    def test_redacted_source_wording_requires_reconfirmation(self):
        s = session()
        s.cov.package('A')['meta'][s.cov.ids('A')[0]]['provenance'] = dict(
            document_sha256='a' * 64, clause_id='x', wording='Maximum leverage of 5.0x',
            stated='5.0x', proposal_status='proposed')
        s.cov.confirm('A', 'analyst')
        b = json.loads(json.dumps(export.analysis_bundle(s)))        # default: redacted
        pv = b['covenants']['state']['packages']['A']['meta'][s.cov.ids('A')[0]]['provenance']
        self.assertNotEqual(pv['wording'], 'Maximum leverage of 5.0x')
        t = self.restore(b)
        self.assertFalse(t.cov.is_confirmed('A'))
        self.assertTrue(any('redacted' in n for n in t.restore_notes['notes']))
        self.assertTrue(t.cov.is_confirmed('B'))

    def test_legacy_bundle_without_covenants_restores_nothing_covenant(self):
        b = self.bundle()
        del b['covenants']
        t = self.restore(b)
        self.assertFalse(t.restore_notes['restored'])
        self.assertFalse(t.cov.has_covenants('A'))
        self.assertIsNone(t.cov_run)

    def test_non_dict_recorded_identities_are_ignored(self):
        b = self.bundle()
        b['covenants']['recorded_identities'] = 'junk'
        t = self.restore(b)
        self.assertEqual(CE.reproduction(t)['status'], 'no_record')


class TestReproductionBothSides(unittest.TestCase):
    def test_package_only_in_the_saved_record_is_a_difference(self):
        s = session()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        t = WorkspaceSession()
        export.restore_inputs(t, b)
        t.settings.update(path_count=N)
        t.execute()
        t.cov_recorded_identities['sides']['C'] = dict(package='x')
        r = CE.reproduction(t)
        self.assertEqual(r['status'], 'differs')
        self.assertTrue(any('package C' in d for d in r['differences']))

    def test_package_only_in_the_current_run_is_a_difference(self):
        s = session()
        b = json.loads(json.dumps(export.analysis_bundle(s)))
        t = WorkspaceSession()
        export.restore_inputs(t, b)
        del t.cov_recorded_identities['sides']['B']
        t.settings.update(path_count=N)
        t.execute()
        r = CE.reproduction(t)
        self.assertEqual(r['status'], 'differs')
        self.assertTrue(any('package B' in d for d in r['differences']))


if __name__ == '__main__':
    unittest.main()
