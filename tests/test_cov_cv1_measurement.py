"""CV1: derived immutable measurement snapshots and exact measurement-date binding
(synthetic data only)."""
import copy
import datetime as dt
import unittest

from credit_engine.covenants.measurement import (MeasurementIntegrityError, MeasurementSet,
                                                 derive_measurements)
from credit_engine.timing.calendar import add_months
from credit_engine.timing.outcomes import evaluate_dated_outcome
from tests.dated_risk_helpers import batch, recovery, shipped_contract

D = dt.date.fromisoformat


class _View:
    """Duck-typed read-only view of a DatedResult with filtered content (test only)."""

    def __init__(self, r, last_day=None, ledger=None):
        self.basis, self.fingerprint, self.default, self.status = r.basis, r.fingerprint, \
            r.default, r.status
        keep = (lambda d: d <= last_day) if last_day else (lambda d: True)
        self.events = tuple(e for e in r.events if keep(e['date']))
        self.ledger = ledger if ledger is not None else tuple(x for x in r.ledger if keep(x['date']))
        self.snapshots = tuple(s for s in r.snapshots if keep(s.measurement_date))

    def verify(self):
        return self


def run(b, dc, i):
    return evaluate_dated_outcome(dc, b.feed(i), b.grid, b.tax_settings(), b.market(),
                                  recovery(b), keep_result=True)


class TestCV1(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.b = batch(16, anchor_scenario='downside')
        cls.dc = shipped_contract(cls.b.grid)
        cls.o, cls.r = run(cls.b, cls.dc, 0)
        cls.fp = cls.r.fingerprint
        cls.ms = derive_measurements(cls.r, cls.dc, cls.b.grid, cls.b.path_ids[0])

    def test_legacy_result_and_outcome_unchanged(self):
        self.assertEqual(self.r.verify().fingerprint, self.fp)
        o2, r2 = run(self.b, self.dc, 0)
        self.assertEqual((o2.fingerprint, r2.fingerprint), (self.o.fingerprint, self.fp))

    def test_one_snapshot_per_engine_measurement_date_and_reconciled(self):
        self.assertEqual([s.measurement_date for s in self.ms.snapshots],
                         [s.measurement_date for s in self.r.snapshots])
        for s, e in zip(self.ms.snapshots, self.r.snapshots):
            eod = s.stock('end_of_day')
            self.assertAlmostEqual(eod['debt_total'], e.debt, places=9)
            self.assertAlmostEqual(eod['cash'], e.cash, places=9)
            self.assertEqual(s.content['ebitda_ttm']['value'], e.ltm_ebitda)
            self.assertEqual(s.availability_date, e.availability_date)
            self.assertEqual(sum(eod['principal'].values()), eod['debt_total'])

    def test_start_of_day_binds_prior_closing_stock(self):
        for s in self.ms.snapshots:
            sod = s.stock('start_of_day')
            m = s.measurement_date
            self.assertEqual(sod['stock_source_date'], (m - dt.timedelta(days=1)).isoformat())
            row = [x for x in self.r.ledger if x['date'] <= m - dt.timedelta(days=1)][-1]
            self.assertEqual((sod['cash'], sod['debt_total']), (row['closing_cash'], row['debt']))
            self.assertEqual(s.content['measurement_date'], m.isoformat())   # contractual M kept

    def test_flow_windows_exact_and_incomplete_before_closing(self):
        for s in self.ms.snapshots:
            m = s.measurement_date
            for n in (3, 12):
                w = s.content['flows'][str(n)]
                start = add_months(m, -n, roll='eom')
                if start + dt.timedelta(days=1) < self.b.grid.closing:
                    self.assertFalse(w['complete'])
                    self.assertIsNone(w['sums'])
                    continue
                exp = sum(e['amount'] for e in self.r.events
                          if e['kind'] == 'interest_paid' and start < e['date'] <= m)
                self.assertAlmostEqual(w['sums']['interest_paid']['_total'], exp, places=12)
        first = self.ms.snapshots[0].content['flows']['12']
        self.assertFalse(first['complete'])                      # 2027-03-31: no 12m of events

    def test_exact_accessor_g9_g10(self):
        m = D('2027-06-30')
        late = D('2027-11-20')                                   # 09-30 also released (G9)
        s, why = self.ms.snapshot_for(m, late)
        self.assertEqual((s.measurement_date, why), (m, None))
        self.assertEqual(self.r.released_snapshot(late).measurement_date, D('2027-09-30'))
        self.assertEqual(self.ms.snapshot_for(m, D('2027-08-13')), (None, 'not_released'))
        self.assertEqual(self.ms.snapshot_for(D('2027-06-15'), late), (None, 'missing_snapshot'))

    def test_no_leakage_from_later_events(self):
        for k in (2, 5):
            m = self.ms.snapshots[k].measurement_date
            cut = derive_measurements(_View(self.r, last_day=m), self.dc, self.b.grid,
                                      self.b.path_ids[0])
            self.assertEqual(cut.snapshots[k].content_hash, self.ms.snapshots[k].content_hash)

    def test_immutability_and_tamper_detection(self):
        s = self.ms.snapshots[1]
        with self.assertRaises(AttributeError):
            s.content_hash = 'x'
        with self.assertRaises(TypeError):
            s.content['stocks']['end_of_day']['cash'] = 0.0
        doc = self.ms.to_document()
        self.assertEqual(MeasurementSet.from_document(doc).fingerprint, self.ms.fingerprint)
        bad = copy.deepcopy(doc)
        bad['snapshots'][1]['stocks']['end_of_day']['cash'] += 1.0
        with self.assertRaises(MeasurementIntegrityError):
            MeasurementSet.from_document(bad)
        swapped = copy.deepcopy(doc)
        swapped['snapshots'][1], swapped['snapshots'][2] = doc['snapshots'][2], doc['snapshots'][1]
        self.assertEqual(MeasurementSet.from_document(swapped).fingerprint, self.ms.fingerprint)

    def test_binding_to_independent_identities(self):
        self.ms.verify(dict(result=self.fp, contract=self.dc.fingerprint,
                            time_grid=self.b.grid.fingerprint, feed=self.r.basis['feed']))
        o1, r1 = run(self.b, self.dc, 1)
        with self.assertRaises(MeasurementIntegrityError):
            self.ms.verify(dict(result=r1.fingerprint))           # another path's result
        other = shipped_contract(self.b.grid, lag_days=1)
        with self.assertRaises(MeasurementIntegrityError):
            derive_measurements(self.r, other, self.b.grid, 'p')

    def test_reconciliation_failure_is_refused(self):
        rows = list(self.r.ledger)
        rows[-1] = dict(rows[-1], debt=rows[-1]['debt'] + 1.0)
        rows = tuple(rows)
        last = [s.measurement_date for s in self.r.snapshots][-1]
        if rows[-1]['date'] <= last:
            with self.assertRaises(MeasurementIntegrityError):
                derive_measurements(_View(self.r, ledger=rows), self.dc, self.b.grid, 'p')
        rows2 = tuple(dict(x, debt=x['debt'] + 1.0) for x in self.r.ledger)
        with self.assertRaises(MeasurementIntegrityError):
            derive_measurements(_View(self.r, ledger=rows2), self.dc, self.b.grid, 'p')


if __name__ == '__main__':
    unittest.main()
