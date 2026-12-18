"""PR #23 independent re-review (AASC-III-R06, R07). Reproduction tests written BEFORE the
corrections, from the reviewer's examples.

R06 run integrity: fixed (deterministic) values and every distribution are protected copies bound to
    the run manifest; dimensions are read-only; the constructor owns its arrays; the downstream
    hand-off validates the complete manifest against the governing ledger; verify_run cannot use
    another anchor ledger.
R07 historical authority: dependence events record the anchor-ledger event count at approval, run
    manifests record anchor and dependence event counts at simulation, and governing records are
    reconstructed exactly from those prefixes, so a withdrawal or replacement at an EARLIER
    forecast version than a claimed run is refused, while legitimate historical runs and unrelated
    carry-forward remain valid; independence runs bind their actual source specification.
"""
import copy
import json
import math
import unittest
from array import array

from credit_engine.aasc import AascError, fingerprint
from credit_engine.aasc import joint as J
from credit_engine.aasc import methods as M

from tests.test_aasc_t3_joint import ledger, spec

TAX = ('cash_tax_rate', 1)


def setup(drivers=('reference_rate', 'cash_tax_rate'), periods=(1,), matrix=None, phi=0.0):
    a = ledger(drivers, periods)
    s = spec(a, list(drivers), matrix, phi, periods)
    dl = J.DependenceLedger(a)
    dl.record(s, 'Ana', 'synthetic approval', 'approved', J.spec_fingerprint(s))
    return a, s, dl


def rehash(rec):
    rec['dependence_spec_fingerprint'] = J.spec_fingerprint(rec['dependence_spec'])
    rec['run_id'] = fingerprint({k: v for k, v in rec.items() if k != 'run_id'})
    return rec


def unrelated_edit(a, value=0.031):
    a.forecast.edit([dict(scenario_id='base', driver_id='tax_da_pct', period_index=1,
                          value=value)], 'Ana', 'unrelated synthetic edit')


class TestR06RunIntegrity(unittest.TestCase):
    def setUp(self):
        self.a, self.s, self.dl = setup()
        self.run = J.simulate(self.a, self.s, 1, 40, 'approved', self.dl)

    def test_fixed_distribution_mutation_through_cells_has_no_effect(self):
        self.assertEqual(self.run.value(0, *TAX), 0.21)
        self.run.cells[TAX]['dist'].base = 0.99                       # reviewer's example
        try:
            self.run.cells[TAX]['values']['base'] = 0.99               # a copy, or read-only
        except TypeError:
            pass
        self.assertEqual({self.run.value(k, *TAX) for k in range(self.run.n)}, {0.21})
        self.assertEqual(self.run.cells[TAX]['dist'].base, 0.21)
        self.assertEqual(J.integrity_problems(self.run), [])
        J.require_current(self.run, self.dl)

    def test_stochastic_distribution_mutation_does_not_change_diagnostics(self):
        before = J.marginal_reconciliation(self.run)
        d = self.run.cells[('reference_rate', 1)]['dist']
        d.s_up *= 10
        d.base += 1.0
        self.assertEqual(J.marginal_reconciliation(self.run), before)

    def test_dimensions_are_read_only(self):
        for name in ('n', 'N', 'T'):
            with self.assertRaises(AttributeError):
                setattr(self.run, name, 5)
        with self.assertRaises(AttributeError):
            self.run.extra = 1

    def test_constructor_owns_its_arrays_and_checks_the_digest(self):
        lat, val = array('d', self.run.latent), array('d', self.run.values)
        cells = {k: dict(v) for k, v in self.run.cells.items()}
        r2 = J.JointRun(self.run.record, lat, val, cells, self.run.spec)
        val[0] += 1.0                                                  # caller's alias
        lat[0] += 1.0
        self.assertEqual(r2.values.tobytes(), self.run.values.tobytes())
        self.assertEqual(J.integrity_problems(r2), [])
        bad = array('d', self.run.values)
        bad[0] += 1.0
        with self.assertRaises(AascError):
            J.JointRun(self.run.record, array('d', self.run.latent), bad, cells, self.run.spec)

    def test_fixed_values_are_in_the_manifest_and_checked_against_the_ledger(self):
        rec = self.run.record
        fixed = [c for c in rec['cell_manifest'] if (c['driver_id'], c['period_index']) == TAX]
        self.assertEqual(fixed[0]['distribution'], dict(type='deterministic', base=0.21))
        J.validate_run_record(rec, self.dl)
        bad = copy.deepcopy(rec)
        for c in bad['cell_manifest']:
            if (c['driver_id'], c['period_index']) == TAX:
                c['distribution']['base'] = 0.99
        rehash(bad)
        with self.assertRaises(AascError) as e:
            J.validate_run_record(bad, self.dl)
        self.assertIn('cell manifest', str(e.exception))

    def test_private_dist_tampering_is_detected_and_handoff_refused(self):
        self.run._cells[TAX]['dist'].base = 0.99                       # private corruption
        self.assertTrue(any('cell manifest' in p for p in J.integrity_problems(self.run)))
        with self.assertRaises(AascError):
            J.require_current(self.run, self.dl)

    def test_handoff_validates_the_complete_manifest(self):
        self.assertEqual(J.require_current(self.run, self.dl)['status'], 'current')
        other = J.DependenceLedger(ledger(('reference_rate', 'cash_tax_rate'), (1,)))
        with self.assertRaises(AascError):
            J.require_current(self.run, other)                         # another ledger

    def test_verify_cannot_use_another_anchor_ledger(self):
        other = ledger(('reference_rate', 'cash_tax_rate'), (1,))
        with self.assertRaises(AascError) as e:
            J.verify_run(other, self.run.record, self.dl)
        self.assertIn('anchor ledger', str(e.exception))
        ok, again = J.verify_run(self.a, self.run.record, self.dl)
        self.assertTrue(ok)

    def test_fixed_values_validated_at_simulation(self):
        bad = M.Deterministic(0.21)
        bad.base = math.nan
        with self.assertRaises(AascError):
            J.validate_fixed_cell('cash_tax_rate', 1, bad)
        J.validate_fixed_cell('cash_tax_rate', 1, M.Deterministic(0.21))


class TestR07HistoricalAuthority(unittest.TestCase):
    def test_withdrawal_at_an_earlier_version_refuses_a_later_claimed_run(self):
        a, s, dl = setup()
        run = J.simulate(a, s, 1, 20, 'approved', dl)                  # legitimate, version v1
        dl.withdraw('Ana')                                             # still v1
        unrelated_edit(a)                                              # v2
        v2 = a.forecast.snapshot()
        J.validate_run_record(run.record, dl)                          # historical: valid
        self.assertEqual(J.run_status(run, dl)['status'], 'historical')
        for count in (1, 2):
            forged = copy.deepcopy(run.record)
            forged['forecast_version'], forged['forecast_fingerprint'] = v2.version, \
                v2.fingerprint
            forged['dependence_event_count'] = count
            forged['anchor_event_count'] = len(a.history())
            rehash(forged)
            with self.assertRaises(AascError, msg=count):
                J.validate_run_record(forged, dl)

    def test_replacement_at_an_earlier_version_refuses_a_later_claimed_run(self):
        a, s, dl = setup(matrix=None)
        run = J.simulate(a, s, 1, 20, 'approved', dl)
        s2 = copy.deepcopy(s)
        s2['persistence']['phi'] = 0.3
        dl.record(s2, 'Ana', 'replacement', 'approved', J.spec_fingerprint(s2))
        unrelated_edit(a)
        v2 = a.forecast.snapshot()
        forged = copy.deepcopy(run.record)
        forged['forecast_version'], forged['forecast_fingerprint'] = v2.version, v2.fingerprint
        forged['dependence_event_count'] = 2
        rehash(forged)
        with self.assertRaises(AascError):
            J.validate_run_record(forged, dl)

    def test_same_version_prefix_policy(self):
        a, s, dl = setup()
        run = J.simulate(a, s, 1, 20, 'approved', dl)
        self.assertEqual(run.record['dependence_event_count'], 1)
        dl.withdraw('Ana')                                             # same version
        J.validate_run_record(run.record, dl)                          # recorded before: valid
        forged = rehash(dict(copy.deepcopy(run.record), dependence_event_count=2))
        with self.assertRaises(AascError):
            J.validate_run_record(forged, dl)                          # governing is withdrawal

    def test_unrelated_carry_forward_and_restore(self):
        a, s, dl = setup()
        unrelated_edit(a)
        run = J.simulate(a, s, 1, 20, 'approved', dl)
        J.validate_run_record(run.record, dl)
        self.assertEqual(J.run_status(run, dl)['status'], 'current')
        back = J.DependenceLedger.from_document(json.loads(json.dumps(dl.to_document())), a)
        J.validate_run_record(run.record, back)
        ok, again = J.verify_run(a, run.record, back)
        self.assertTrue(ok)

    def test_dependence_event_anchor_high_water_mark(self):
        a, s, dl = setup()
        ev = dl.history()[0]
        self.assertEqual(ev['anchor_event_count'], len(a.history()))
        doc = json.loads(json.dumps(dl.to_document()))
        doc['events'][0]['anchor_event_count'] = 1                     # before the marginals
        e = doc['events'][0]
        e['record_fingerprint'] = fingerprint({k: v for k, v in e.items()
                                               if k != 'record_fingerprint'})
        with self.assertRaises(AascError):
            J.DependenceLedger.from_document(doc, a)

    def test_same_version_anchor_replacement_is_now_provable(self):
        # approval names calibration A while a replacement B of the same cell, recorded at the
        # same forecast version, is inside the approval's anchor prefix: refused (no ambiguity)
        a, s, dl0 = setup()
        pct, sp = (dict(bear=0.85, base=0.5, bull=0.15), M.default_spec())
        a.set('reference_rate', 1, pct, 'Ana', 'B view', 'approved', spec=sp)
        doc = json.loads(json.dumps(dl0.to_document()))
        e = doc['events'][0]
        e['anchor_event_count'] = len(a.history())                    # claims B already existed
        e['record_fingerprint'] = fingerprint({k: v for k, v in e.items()
                                               if k != 'record_fingerprint'})
        with self.assertRaises(AascError) as err:
            J.DependenceLedger.from_document(doc, a)
        self.assertIn('governing', str(err.exception))

    def test_independence_binds_its_actual_source(self):
        a, s, dl = setup(drivers=('revenue_growth', 'ebitda_margin'), matrix=[[1, .4], [.4, 1]])
        run = J.simulate(a, s, 1, 20, 'independence')
        rec = run.record
        self.assertEqual(rec['source_spec'], s)
        J.validate_run_record(rec, dl)
        bad = copy.deepcopy(rec)
        bad['source_spec_fingerprint'] = 'a' * 64
        with self.assertRaises(AascError):
            J.validate_run_record(rehash(bad), dl)
        bad = copy.deepcopy(rec)
        bad['source_spec']['drivers'] = bad['source_spec']['drivers'][::-1]
        bad['source_spec_fingerprint'] = J.spec_fingerprint(bad['source_spec'])
        with self.assertRaises(AascError):
            J.validate_run_record(rehash(bad), dl)


class TestFormatRevision(unittest.TestCase):
    def test_previous_development_formats_are_refused_explicitly(self):
        a, s, dl = setup()
        for fmt in ('AASC-DEPENDENCE-LEDGER-2', 'AASC-DEPENDENCE-LEDGER-1'):
            with self.assertRaises(AascError) as e:
                J.DependenceLedger.from_document(dict(format=fmt, events=[]), a)
            self.assertIn('development format', str(e.exception))
        for fmt in ('AASC-JOINT-RUN-2', 'AASC-JOINT-RUN-1'):
            with self.assertRaises(AascError) as e:
                J.validate_run_record(dict(format=fmt), dl)
            self.assertIn('development', str(e.exception))
        run = J.simulate(a, s, 1, 5, 'approved', dl)
        self.assertEqual(run.record['format'], 'AASC-JOINT-RUN-3')
        self.assertEqual(dl.to_document()['format'], 'AASC-DEPENDENCE-LEDGER-3')


if __name__ == '__main__':
    unittest.main()
